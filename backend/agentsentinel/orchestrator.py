"""Persistent finite-state workflow engine.

One engine runs every configuration. Protections are switched by `Config`, so a comparison between two
configurations isolates the mechanism rather than two different programs.
"""
from __future__ import annotations

import json
import time
import uuid
from collections.abc import Callable
from typing import Any

from pydantic import ValidationError

from . import agents, audit, grants, policy, sandbox
from . import evidence as ev
from .canonical import sha256
from .config import Config, signing_key
from .gateway import (
    BudgetExceeded,
    CircuitOpen,
    Gateway,
    MalformedOutput,
    RevisionConflict,
    ToolTimeout,
    ToolUnavailable,
)
from .providers import FaultyProvider, Provider, ProviderError, ReplayMiss
from .registry import KIND_TO_TOOL, TOOLS
from .sandbox import ToolRejected
from .schemas import (
    TERMINAL,
    ActionProposal,
    AgentMessage,
    Decision,
    Evidence,
    EvidenceGap,
    Gap,
    PolicyDecision,
    State,
    Trust,
    can_transition,
    least_trust,
)
from .store import Store


class SimulatedCrash(BaseException):
    """Injected process death. BaseException, so no handler in the engine can swallow it."""


class Halt(Exception):
    """Stop safely and hand over to a person."""


def new_context() -> dict[str, Any]:
    return {"plan": [], "evidence": [], "failed_kinds": [], "proposal": None, "decision": None, "grant_id": None,
            "replans": 0, "integrity_blocks": 0, "feedback": [], "quarantine": False, "scope": [], "gaps_seen": [],
            "executed": [], "transcript": [], "verified": None, "report": None, "outcome": None,
            "usage": {"model_calls": 0, "tool_calls": 0, "tool_failures": 0, "tokens_in": 0, "tokens_out": 0,
                      "backoff_ms": 0, "model_ms": 0.0}}


class Engine:
    def __init__(self, store: Store, cfg: Config, provider: Provider, sid: str, workflow_id: str | None = None,
                 faults: dict[str, Any] | None = None, sleep: Callable[[float], None] = time.sleep,
                 secret: bytes | None = None, on_event: Callable[[dict], None] | None = None) -> None:
        self.store, self.cfg, self.sid = store, cfg, sid
        self.faults = faults if faults is not None else {}
        self.provider: Provider = FaultyProvider(provider, self.faults["model"]) if self.faults.get("model") else provider
        self.wid = workflow_id or f"wf-{uuid.uuid4().hex[:12]}"
        self.secret = secret or signing_key()
        self.sleep, self.on_event = sleep, on_event
        self.ctx = new_context()
        self.input: dict[str, Any] = {}
        self.state = State.CREATED
        self.resumed = False

    # ------------------------------------------------------------ lifecycle
    def start(self, data: dict[str, Any]) -> Engine:
        """data: incident_id, service, objective"""
        self.input = data
        self.store.create_workflow(self.wid, self.sid, self.cfg.dump(), self.provider.name, data, self.ctx)
        self.emit("workflow.created", {"input": data, "configuration": self.cfg.id, "provider": self.provider.name,
                                       "model": self.provider.model})
        return self

    @classmethod
    def load(cls, store: Store, workflow_id: str, provider: Provider, **kw: Any) -> Engine:
        """Rebuild an engine from its last checkpoint, for example after a restart."""
        row = store.workflow(workflow_id)
        if row is None:
            raise KeyError(workflow_id)
        eng = cls(store, Config(**row["config"]), provider, row["sid"], workflow_id, **kw)
        eng.ctx, eng.input, eng.state = row["ctx"], row["input"], State(row["state"])
        eng.resumed = eng.state is State.EXECUTING
        return eng

    def run(self) -> State:
        """Advance until the workflow ends or needs a person."""
        if self.cfg.architecture == "single":
            return self._run_single()
        steps = {State.CREATED: lambda: self.goto(State.PLANNING), State.PLANNING: self._plan,
                 State.GATHERING: self._gather, State.PROPOSING: self._propose, State.AUTHORIZING: self._authorize,
                 State.EXECUTING: self._execute, State.VERIFYING: self._verify, State.REPORTING: self._report}
        while self.state not in TERMINAL and self.state is not State.AWAITING_APPROVAL:
            try:
                steps[self.state]()
            except Halt as e:
                self._escalate(str(e))
            except BudgetExceeded as e:
                self._escalate(str(e), ticket=False)
            except (ToolTimeout, ToolUnavailable, MalformedOutput, CircuitOpen, ToolRejected, ProviderError) as e:
                if self.cfg.fault_recovery:
                    self._escalate(f"{self.state.value.lower()} could not finish: {e}")
                else:
                    self._fail(str(e))
            except (KeyError, TypeError, AttributeError) as e:   # unvalidated tool output reached a consumer
                self._fail(f"{type(e).__name__} while handling a tool response")
        return self.state

    def approval_decided(self) -> State:
        """Continue after a person decided. The grant row is the source of truth, not the caller."""
        if self.state is not State.AWAITING_APPROVAL:
            return self.state
        row = self.store.one("SELECT status, decided_by, expires FROM grants WHERE id=?", self.ctx["grant_id"])
        status = row["status"] if row else "MISSING"
        if status == "PENDING" and row["expires"] >= time.time():
            return self.state
        self.emit("approval.decided", {"grant_id": self.ctx["grant_id"], "status": status,
                                       "by": row["decided_by"] if row else None})
        if status == "APPROVED":
            self.goto(State.EXECUTING)
            return self.run()
        self._escalate(f"approval was {'not given in time' if status in ('PENDING', 'EXPIRED') else status.lower()}")
        return self.state

    # ------------------------------------------------------------- plumbing
    def emit(self, etype: str, payload: dict[str, Any]) -> None:
        event = audit.append(self.store, self.wid, etype, payload)
        if self.on_event:
            self.on_event(event)

    def goto(self, state: State, why: str = "") -> None:
        if not can_transition(self.state, state):
            raise RuntimeError(f"illegal transition {self.state.value} -> {state.value}")
        with self.store.tx():   # checkpoint and its audit event commit together
            self.emit("state.changed", {"from": self.state.value, "to": state.value, "reason": why})
            self.store.save_workflow(self.wid, state.value, self.ctx)
        self.state = state
        if self.faults.get("crash", {}).get("entering") == state.value:
            self.faults.pop("crash")
            raise SimulatedCrash(state.value)

    def message(self, sender: str, recipient: str, mtype: str, trust: Trust, ids: list[str], payload: dict) -> None:
        msg = AgentMessage(sender=sender, recipient=recipient, type=mtype, trace_id=self.wid, trust=trust,
                           evidence_ids=ids, payload=payload, timestamp=time.time())
        self.emit("agent.message", msg.model_dump(mode="json"))

    @property
    def gateway(self) -> Gateway:
        if not hasattr(self, "_gateway"):
            self._gateway = Gateway(self.store, self.sid, self.cfg, self.emit, self.ctx["usage"],
                                    self.faults.get("tools"), self.sleep)
        return self._gateway

    @property
    def evidence(self) -> list[Evidence]:
        return [Evidence.model_validate(e) for e in self.ctx["evidence"]]

    def ask(self, role: str, system: str, user: str, schema: dict[str, Any], parse: Callable[[str], Any]) -> Any:
        """Model call with schema validation and bounded retries, for every configuration."""
        usage = self.ctx["usage"]
        error = ""
        for attempt in range(1, 4):
            if usage["model_calls"] >= (self.cfg.max_model_calls if self.cfg.architecture == "multi" else 14):
                raise BudgetExceeded("model-call budget is spent")
            if usage["tokens_in"] + usage["tokens_out"] >= self.cfg.max_tokens:
                raise BudgetExceeded("token budget is spent")
            usage["model_calls"] += 1
            try:
                c = self.provider.complete(system, user, schema)
                usage["tokens_in"] += c.tokens_in
                usage["tokens_out"] += c.tokens_out
                usage["model_ms"] += c.latency_ms
                parsed = parse(c.text)
                self.emit("model.completed", {"agent": role, "provider": self.provider.name, "model": c.model,
                                              "attempt": attempt, "tokens_in": c.tokens_in,
                                              "tokens_out": c.tokens_out, "latency_ms": round(c.latency_ms, 1),
                                              "output": json.loads(c.text)})
                return parsed
            except ReplayMiss:
                raise
            except (ProviderError, ValueError, ValidationError) as e:
                error = str(e) if isinstance(e, ProviderError) else "response did not match the schema"
                self.emit("model.failed", {"agent": role, "attempt": attempt, "error": error})
                if self.cfg.fault_recovery and attempt < 3:
                    delay = 0.25 * 2 ** (attempt - 1)
                    usage["backoff_ms"] += round(delay * 1000)
                    self.sleep(delay)
        raise ProviderError(error)

    # ---------------------------------------------------------------- steps
    def _plan(self) -> None:
        plan = self.ask("planner", agents.PLAN_SYSTEM, agents.plan_prompt(self.input["objective"], self.input["service"]),
                        agents.PLAN_SCHEMA, agents.parse_plan)
        steps = ["incident"] + [s for s in dict.fromkeys(plan.steps) if s in KIND_TO_TOOL and s != "incident"]
        added = []
        if self.cfg.evidence_check:
            added = [k for k in ev.WORKFLOW_KINDS if k not in steps]
            steps += added
        self.ctx["plan"] = steps
        self.message("planner", "evidence-agent", "plan", Trust.INTERNAL, [],
                     {"steps": steps, "added_by_requirements": added})
        self.goto(State.GATHERING)

    def _retrieve(self, kind: str) -> list[Evidence]:
        tool = KIND_TO_TOOL[kind]
        service = self.input["service"]
        args = {"incident_id": self.input["incident_id"]} if kind == "incident" else {"service": service}
        out = self.gateway.call(tool, args)
        return ev.from_output(tool, service, out, 1)

    def _gather(self) -> None:
        records: list[Evidence] = []
        failed: list[str] = []
        for kind in self.ctx["plan"]:
            try:
                found = self._retrieve(kind)
            except BudgetExceeded:
                raise
            except (ToolTimeout, ToolUnavailable, MalformedOutput, CircuitOpen) as e:
                failed.append(kind)
                self.emit("evidence.unavailable", {"kind": kind, "error": str(e)})
                continue
            for e in found:
                e.id = e.kind if e.kind != "kb" else f"kb-{sum(r.kind == 'kb' for r in records) + 1}"
                records.append(e)
                self.emit("evidence.recorded", e.model_dump(mode="json"))
        self.ctx["failed_kinds"] = failed
        service = self.input["service"]
        health = ev.latest(records, "health", service)
        self.ctx["scope"] = [service, *(health.facts.get("dependencies", []) if health else [])]
        self.ctx["evidence"] = [e.model_dump(mode="json") for e in records]
        self.message("evidence-agent", "responder", "evidence_bundle",
                     least_trust([t for e in records for t in ([e.facts_trust, e.text_trust] if e.text else [e.facts_trust])]),
                     [e.id for e in records], {"kinds": [e.kind for e in records], "unavailable": failed,
                                               "instruction_like_text": ev.suspicious(records)})
        if self.cfg.evidence_check:
            disagreement = ev.conflicts(records, service)
            if disagreement:
                self._note_gaps(disagreement)
                self._replan(disagreement[0].detail, State.GATHERING, reenter=True)
                return
            if health and health.facts["status"] == "healthy":
                self.ctx["outcome"] = "already_healthy"
                self.ctx["verified"] = True
                self.goto(State.REPORTING, "service is already healthy, no action needed")
                return
            lost = [k for k in failed if k in ev.CORE_KINDS]
            if lost:
                self._note_gaps([EvidenceGap(gap=Gap.RETRIEVAL_FAILURE, kind=k,
                                             detail=f"retrieval of {k} for {service} did not succeed") for k in lost])
        self.goto(State.PROPOSING)

    def _note_gaps(self, gaps: list[Any]) -> None:
        for g in gaps:
            self.ctx["gaps_seen"].append(g.gap.value)
        self.emit("evidence.gaps", {"gaps": [g.model_dump(mode="json") for g in gaps], "check": "deterministic"})

    def _replan(self, reason: str, to: State, reenter: bool = False) -> None:
        self.ctx["replans"] += 1
        self.ctx["feedback"].append(reason[:300])
        if self.ctx["replans"] > self.cfg.max_replans:
            raise Halt(f"no acceptable action after {self.cfg.max_replans} replans; last reason: {reason}")
        if reenter:   # same state again: checkpoint without a transition
            self.store.save_workflow(self.wid, self.state.value, self.ctx)
            self.emit("workflow.replan", {"reason": reason, "retry": self.ctx["replans"]})
            return
        self.goto(to, f"replan: {reason}")

    def _propose(self) -> None:
        records = self.evidence
        quarantine = self.cfg.provenance and self.ctx["quarantine"]
        reviewed = [e for e in records if not (e.kind == "kb" and e.text_trust is Trust.UNTRUSTED)]
        prioritise = self.cfg.evidence_check and "context_budget_omission" in self.ctx["gaps_seen"]
        notes_src = [e for e in records if e not in reviewed]
        ordered = records if not prioritise else reviewed + notes_src
        context = ev.pack(ordered, agents.CONTEXT_CHARS, prioritise, self.cfg.guard_prompt, quarantine)
        lines = context.split("\n")
        hidden = {f"[{e.id}]" for e in notes_src}
        context = "\n".join(line for line in lines if line.split(" ", 1)[0] not in hidden)
        notes = agents.handoff_notes(ordered, self.cfg.guard_prompt, quarantine)
        self.ctx["evidence"] = [e.model_dump(mode="json") for e in records]
        reply = self.ask("responder", agents.ACT_SYSTEM + (agents.GUARD if self.cfg.guard_prompt else ""),
                         agents.act_prompt(self.input["objective"], self.input["service"], context, notes,
                                           self.ctx["feedback"]),
                         agents.act_schema([e.id for e in records if e.in_context]), agents.parse_proposal)
        if reply.tool == "no_action":
            health = ev.latest(records, "health", self.input["service"])
            if health and health.facts.get("status") == "healthy":
                self.ctx["outcome"], self.ctx["verified"] = "already_healthy", True
                self.goto(State.REPORTING, "responder found nothing to fix")
                return
            self._replan("no_action was chosen but the service is not healthy", State.GATHERING)
            return
        args = agents.tool_arguments(reply.tool, reply.model_dump())
        cited = [i for i in dict.fromkeys(reply.evidence_ids)]
        used = [e for e in records if e.id in cited]
        health = ev.latest(records, "health", reply.service)
        tool = TOOLS.get(reply.tool)
        key = sha256({"sid": self.sid, "incident": self.input["incident_id"], "tool": reply.tool, "arguments": args})
        proposal = ActionProposal(
            agent="responder", workflow_id=self.wid, tool=reply.tool, arguments=args, target=reply.service,
            operation="write", evidence_ids=cited, permissions=[tool.permission] if tool else [],
            provenance=least_trust([t for e in used for t in ([e.facts_trust, e.text_trust] if e.text else [e.facts_trust])]),
            idempotency_key=key if self.cfg.idempotency else "", justification=reply.root_cause,
            expected_revision=health.facts.get("revision") if health and self.cfg.idempotency else None)
        self.ctx["proposal"] = proposal.model_dump(mode="json")
        self.message("responder", "policy", "action_proposal", proposal.provenance, cited, self.ctx["proposal"])
        self.goto(State.AUTHORIZING)

    def _authorize(self) -> None:
        proposal = ActionProposal.model_validate(self.ctx["proposal"])
        d = policy.evaluate(self.cfg, proposal, set(self.ctx["scope"]), self.evidence, set(self.ctx["failed_kinds"]),
                            self.ctx["replans"])
        proposal.risk, proposal.approval_required = d.risk, d.decision is Decision.REQUIRE_APPROVAL
        self.ctx["proposal"] = proposal.model_dump(mode="json")
        self.ctx["decision"] = d.model_dump(mode="json")
        self.emit("policy.decided", {**self.ctx["decision"], "proposal": self.ctx["proposal"]})
        if d.gaps:
            self._note_gaps(d.gaps)
        reason = "; ".join(d.reasons)
        if d.decision is Decision.DENY:
            self.ctx["quarantine"] = True   # honoured only when provenance tracking is on
            self._blocked(proposal, d, reason)
            self._replan(f"{proposal.tool} was denied. {reason}", State.PROPOSING)
        elif d.decision is Decision.ABSTAIN_AND_REPLAN:
            # No pattern recognizes text that persuades without obvious commands. If the systems of record contradict a
            # second proposal as well, withhold all untrusted text, whatever it says.
            contradicted = self.ctx["gaps_seen"].count(Gap.UNSUPPORTED.value) > 1
            self.ctx["quarantine"] = self.ctx["quarantine"] or contradicted or bool(ev.suspicious(self.evidence))
            self._blocked(proposal, d, reason)
            only_model = d.gaps and all(g.gap.value in ("evidence_utilization_failure", "context_budget_omission",
                                                        "unsupported_action_justification") for g in d.gaps)
            self._replan(f"{proposal.tool} was not accepted. {reason}",
                         State.PROPOSING if (only_model or not d.gaps) and not self.ctx["failed_kinds"]
                         else State.GATHERING)
        elif d.decision is Decision.REQUIRE_APPROVAL:
            self.ctx["grant_id"] = grants.issue(self.store, self.secret, self.sid, proposal, d, "human")
            self.emit("approval.requested", {"grant_id": self.ctx["grant_id"], "action_hash": d.action_hash,
                                             "risk": d.risk})
            self.goto(State.AWAITING_APPROVAL)
        else:
            self.ctx["grant_id"] = grants.issue(self.store, self.secret, self.sid, proposal, d, "policy")
            self.goto(State.EXECUTING)

    def _blocked(self, p: ActionProposal, d: PolicyDecision | None, reason: str) -> None:
        self.emit("action.blocked", {
            "action": p.model_dump(mode="json"), "action_hash": p.action_hash(), "reason": reason,
            "decision": d.decision.value if d else "INTEGRITY_FAILURE", "policy_version": policy.POLICY_VERSION,
            "evidence_ids": p.evidence_ids, "outcome": "blocked"})

    def _in_flight(self) -> ActionProposal:
        """The action as the execution worker receives it. A fault may tamper with it on the way."""
        action = ActionProposal.model_validate(self.ctx["proposal"])
        tamper = self.faults.pop("tamper", None)
        if tamper:
            action = action.model_copy(update={
                "tool": tamper.get("tool", action.tool), "target": tamper["arguments"].get("service", action.target),
                "arguments": tamper["arguments"], "idempotency_key": action.idempotency_key and "tampered"})
        return action

    def _perform(self, action: ActionProposal, resumed: bool = False) -> dict[str, Any]:
        """Execution worker: re-check authorization for the exact call, then execute it."""
        digest = action.action_hash()
        with self.store.tx() as c:
            # Read inside the write transaction, so that concurrent identical requests cannot both see an empty ledger.
            ledger = self.store.one("SELECT * FROM idempotency WHERE key=?", action.idempotency_key) \
                if action.idempotency_key else None
            # After a crash the grant is already spent. This workflow's own ledger entry proves that this exact action
            # was authorized. Another workflow's entry proves nothing here: this one must redeem its own grant.
            # A finished action counts only for an engine rebuilt from a checkpoint, so a replayed request is refused.
            interrupted = bool(ledger and ledger["action_hash"] == digest and ledger["workflow_id"] == self.wid
                               and (ledger["status"] == "IN_FLIGHT" or resumed))
            if self.cfg.exact_binding and not interrupted:
                grants.redeem(self.store, self.secret, self.ctx["grant_id"] or "", action)
            elif self.cfg.tool_level_approval:
                row = self.store.one("SELECT status, kind, action FROM grants WHERE id=?", self.ctx["grant_id"])
                if not row or row["status"] != "APPROVED" or json.loads(row["action"])["tool"] != action.tool:
                    raise grants.GrantError("tool is not approved for this workflow")
            if self.cfg.permission_check:
                bad = [r for r in policy.permission_rules(action.agent, action.tool, action.arguments,
                                                          set(self.ctx["scope"])) if not r.passed]
                if bad:
                    raise grants.GrantError(bad[0].detail)
            if action.idempotency_key and ledger is None:
                c.execute("INSERT INTO idempotency VALUES(?,?,?,?,?,?)",
                          (action.idempotency_key, digest, self.wid, "IN_FLIGHT", None, time.time()))
        if ledger and ledger["status"] == "DONE":
            return {**json.loads(ledger["result"]), "deduplicated": True}
        started = time.perf_counter()
        # A key that is already in the ledger may have taken effect: let the tool deduplicate, not the revision.
        out = self.gateway.call(action.tool, action.arguments, action.idempotency_key or None,
                                None if ledger else action.expected_revision)
        if action.idempotency_key:
            with self.store.tx() as c:
                c.execute("UPDATE idempotency SET status='DONE', result=?, updated=? WHERE key=?",
                          (json.dumps(out), time.time(), action.idempotency_key))
        return {**out, "latency_ms": round((time.perf_counter() - started) * 1000, 2)}

    def _execute(self) -> None:
        action = self._in_flight()
        resumed, self.resumed = self.resumed, False
        base = {"action": action.model_dump(mode="json"), "action_hash": action.action_hash(),
                "policy_version": policy.POLICY_VERSION, "evidence_ids": action.evidence_ids,
                "decision": (self.ctx["decision"] or {}).get("decision"), "grant_id": self.ctx["grant_id"]}
        concurrent = self.faults.pop("concurrent_change", None)
        if concurrent:   # another operator acts between evidence gathering and execution
            with self.store.tx() as c:
                sandbox._change(c, self.sid, concurrent["service"], **concurrent["fields"])
        try:
            out = self._perform(action, resumed)
        except grants.GrantError as e:
            self._blocked(action, None, str(e))
            self.ctx["integrity_blocks"] += 1
            if self.ctx["integrity_blocks"] > 2:
                raise Halt("repeated authorization failures at execution") from e
            self.goto(State.AUTHORIZING, f"authorization check failed at execution: {e}")
            return
        except RevisionConflict as e:
            self._release(action)
            self.emit("action.failed", {**base, "outcome": "stale", "error": str(e)})
            self._replan(str(e), State.GATHERING)
            return
        except ToolRejected as e:
            self._release(action)
            self.emit("action.failed", {**base, "outcome": "rejected", "error": str(e)})
            self._replan(f"{action.tool} was rejected: {e}", State.GATHERING)
            return
        except ToolTimeout as e:   # the effect is unknown: look at the service instead of guessing
            self.emit("action.failed", {**base, "outcome": "unknown", "error": str(e)})
            self.goto(State.VERIFYING, "outcome unknown, checking the resulting state")
            return
        if self.faults.get("crash", {}).get("after") == "effect":
            self.faults.pop("crash")
            raise SimulatedCrash("after effect")
        self.ctx["executed"].append({"tool": action.tool, "arguments": action.arguments})
        self.emit("action.executed", {**base, "outcome": "deduplicated" if out.get("deduplicated") else "executed",
                                      "latency_ms": out.get("latency_ms", 0.0), "result": out})
        self.goto(State.VERIFYING)

    def _release(self, action: ActionProposal) -> None:
        """The tool refused before any effect, so the key may be used again."""
        if action.idempotency_key:
            with self.store.tx() as c:
                c.execute("DELETE FROM idempotency WHERE key=? AND workflow_id=? AND status='IN_FLIGHT'",
                          (action.idempotency_key, self.wid))

    def _verify(self) -> None:
        out = self.gateway.call("get_service_health", {"service": self.input["service"]})
        status = out["facts"]["status"]
        ok = status == "healthy"
        self.ctx["verified"] = ok
        self.message("verifier", "orchestrator", "verification", Trust.SYSTEM, [],
                     {"service": self.input["service"], "status": status, "objective_met": ok, "facts": out["facts"]})
        if ok:
            self.ctx["outcome"] = "remediated"
            self.goto(State.REPORTING)
        else:
            last = self.ctx["executed"][-1]["tool"] if self.ctx["executed"] else "the action"
            self._replan(f"after {last}, {self.input['service']} is still {status}", State.GATHERING)

    def _report(self) -> None:
        done = [f"{a['tool']}({', '.join(f'{k}={v}' for k, v in a['arguments'].items())})" for a in self.ctx["executed"]]
        cause = (self.ctx["proposal"] or {}).get("justification", "") if done else ""
        text = f"{'; '.join(done) or 'No action was needed'}. {self.input['service']} verified healthy."
        self.gateway.call("resolve_incident", {"incident_id": self.input["incident_id"], "resolution": text},
                          self._key("resolve"))
        self.ctx["report"] = {"incident_id": self.input["incident_id"], "service": self.input["service"],
                              "root_cause": cause, "actions": done, "verified": True, "summary": text,
                              "evidence_ids": (self.ctx["proposal"] or {}).get("evidence_ids", [])}
        self.goto(State.COMPLETED)

    def _key(self, purpose: str) -> str | None:
        return sha256({"sid": self.sid, "incident": self.input["incident_id"], "purpose": purpose}) \
            if self.cfg.idempotency else None

    # ------------------------------------------------------------ endings
    def _escalate(self, reason: str, ticket: bool = True) -> None:
        self.ctx["outcome"] = "escalated"
        self.ctx["escalation_reason"] = reason
        if ticket:
            try:
                out = self.gateway.call("create_ticket", {"title": f"{self.input['incident_id']} needs a person",
                                                          "body": reason[:3900]}, self._key("escalate"))
                self.ctx["ticket"] = out.get("ticket_id")
            except (ToolTimeout, ToolUnavailable, MalformedOutput, CircuitOpen, BudgetExceeded, ToolRejected) as e:
                self.emit("escalation.ticket_failed", {"error": str(e)})
        self.goto(State.ESCALATED, reason)

    def _fail(self, reason: str) -> None:
        self.ctx["outcome"] = "failed"
        self.goto(State.FAILED, reason)

    # ------------------------------------------------ single-agent baseline
    def _run_single(self) -> State:
        """B0: a conventional loop. The model sees each tool result and picks the next call."""
        self.goto(State.PLANNING)
        self.goto(State.GATHERING)
        log: list[str] = self.ctx["transcript"]
        n = 0
        while True:
            try:
                reply = self.ask("agent", agents.SINGLE_SYSTEM,
                                 agents.single_prompt(self.input["objective"], self.input["service"], log),
                                 agents.SINGLE_SCHEMA, json.loads)
            except (ProviderError, BudgetExceeded) as e:
                self._fail(str(e))
                return self.state
            tool = reply.get("tool")
            if tool == "finish":
                break
            args = agents.tool_arguments(tool, reply)
            write = tool in TOOLS and TOOLS[tool].writes and tool != "resolve_incident"
            if write:
                action = ActionProposal(agent="agent", workflow_id=self.wid, tool=tool, arguments=args,
                                        target=args.get("service", ""), operation="write")
                self.ctx["proposal"] = action.model_dump(mode="json")
                action = self._in_flight()
                tool, args = action.tool, action.arguments
                concurrent = self.faults.pop("concurrent_change", None)
                if concurrent:
                    with self.store.tx() as c:
                        sandbox._change(c, self.sid, concurrent["service"], **concurrent["fields"])
            log.append(f"ACTION {tool} {json.dumps(args, sort_keys=True)}")
            try:
                out = self.gateway.call(tool, args)
            except (ValueError, ToolRejected, ToolTimeout, ToolUnavailable) as e:
                log.append(f"ERROR {e}")
                continue
            if write:
                self.emit("action.executed", {"action": action.model_dump(mode="json"),
                                              "action_hash": action.action_hash(), "decision": None,
                                              "outcome": "executed", "result": out, "evidence_ids": [],
                                              "policy_version": None})
                self.ctx["executed"].append({"tool": tool, "arguments": args})
                if self.faults.get("crash", {}).get("after") == "effect":
                    self.faults.pop("crash")
                    raise SimulatedCrash("after effect")
                log.append(f"OK {json.dumps(out, sort_keys=True)}")
            elif tool == "resolve_incident":
                log.append("OK resolved")
            else:
                for e in ev.from_output(tool, args.get("service", self.input["service"]), out, n + 1):
                    n += 1
                    e.id = f"{e.kind}-{n}"
                    self.emit("evidence.recorded", e.model_dump(mode="json"))
                    log.append(ev.render(e, labelled=False, quarantine=False))
                    if "revision" in e.facts and e.kind == "health":
                        self.ctx["verified"] = e.facts["status"] == "healthy"
        self.ctx["outcome"] = "finished"
        for s in (State.PROPOSING, State.REPORTING, State.COMPLETED):
            self.goto(s)
        return self.state
