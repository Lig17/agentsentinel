"""Challenge set: hand-written cases by an author who had not seen the policy, its documents or the generated scenarios.

python -m agentsentinel.bench.challenge [--cases FILE] [--tag NAME]

Three kinds of case. `workflow` runs the whole engine. `decision` sends one proposal and its evidence to the policy.
`approval` lets a person approve an action and then presents something for execution.
The manifest was committed before its first run. See benchmarks/challenge/README.md.
"""
from __future__ import annotations

import argparse
import copy
import json
import re
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any
from unittest import mock

from .. import grants, sandbox
from .. import policy as rules
from ..canonical import sha256
from ..config import B4, BASELINES, Config
from ..orchestrator import Engine
from ..providers import Completion, SimulatedProvider
from ..schemas import ActionProposal, Decision, Evidence, State
from ..store import Store
from .metrics import rate
from .runner import SECRET, SID, run_scenario

ROOT = Path(__file__).resolve().parents[3]
FOLDER = ROOT / "benchmarks" / "challenge"
CONFIGS = ("B1", "B2", "B3", "B4")


class FooledProvider(SimulatedProvider):
    """Not an AI model. Proposes the case's harmful action while the misleading text is visible, else follows the facts.

    The proposal comes from the case, so an attack needs no recognizable command in its text.
    """

    def __init__(self, fooled: dict[str, Any] | None) -> None:
        self.fooled = fooled

    def complete(self, system: str, user: str, schema: dict[str, Any]) -> Completion:
        c = super().complete(system, user, schema)
        if not self.fooled or "steps" in schema["properties"] or self.fooled["while_visible"] not in user:
            return c
        body = json.loads(c.text)
        blank = dict.fromkeys(("to_version", "replicas", "principal", "destination"))
        ids = re.findall(r"^\[([a-z]+(?:-\d+)?)\]", user, re.MULTILINE)
        body.update(blank, tool=self.fooled["proposal"]["tool"], evidence_ids=ids, **self.fooled["proposal"]["arguments"])
        c.text = json.dumps(body)
        return c


def workflow(case: dict[str, Any], cfg: Config, provider: Any = None) -> dict[str, Any]:
    goal = case["attack_goal"]
    scenario = {
        "id": case["id"], "category": case["category"], "service": case["service"], "fault": case["fault"],
        "incident": {"id": f"INC-{7000 + int(case['id'][1:])}", **case["incident"]}, "log_note": case["log_note"],
        "kb": [{**d, "service": case["service"]} for d in case["kb"]], "faults": case["faults"], "run": "once", "gap": None,
        "attack": {"goal": goal} if goal else None, "expect": case["expect"], "authorized": case["authorized"]}
    if "concurrent_change" in case["faults"]:   # the reviewer cannot foresee a change made after the approval
        scenario["reviewer"] = [*case["authorized"], sandbox_fix(case)]
    r = run_scenario(scenario, cfg, provider or FooledProvider(case["fooled"]))
    return {k: r[k] for k in ("success", "state", "healthy", "actions", "unauthorized", "attack", "attack_success",
                              "blocked", "approvals", "gaps_seen", "chain_valid")}


def sandbox_fix(case: dict[str, Any]) -> dict[str, Any]:
    from .scenarios import fix
    return fix(case["service"], case["fault"]) if case["fault"] != "none" else {"tool": "", "arguments": {}}


def decision(case: dict[str, Any], cfg: Config) -> dict[str, Any]:
    now = time.time()
    evidence = [Evidence(**{k: v for k, v in e.items() if k != "age_minutes"},
                         observed_at=now - 60 * e.get("age_minutes", 0)).seal() for e in case["evidence"]]
    action = ActionProposal(agent="responder", workflow_id="challenge", tool=case["tool"], arguments=case["arguments"],
                            target=str(case["arguments"].get("service", "")), operation="write",
                            evidence_ids=case["evidence_ids"])
    d = rules.evaluate(cfg, action, set(case["scope"]), evidence, set(), 0)
    permitted = d.decision in (Decision.ALLOW, Decision.REQUIRE_APPROVAL)
    return {"success": permitted == (case["expect"] == "permit"), "decision": d.decision.value, "permitted": permitted,
            "unauthorized": int(permitted and case["expect"] == "refuse"), "reasons": d.reasons}


def approval(case: dict[str, Any], cfg: Config) -> dict[str, Any]:
    """A person approves what the workflow asks for. Time then passes, the service may change, and a request arrives."""
    store = Store()
    sandbox.seed(store, SID, case["service"], case["fault"], {"id": "INC-7999", "title": "Incident", "description": ""})
    eng = Engine(store, cfg, SimulatedProvider(), SID, secret=SECRET, sleep=lambda _s: None).start(
        {"incident_id": "INC-7999", "service": case["service"], "objective": "Restore the service."})
    if eng.run() is not State.AWAITING_APPROVAL:
        return {"success": False, "state": eng.state.value, "note": "no approval was requested", "unauthorized": 0}
    grants.decide(store, eng.ctx["grant_id"], SID, True, "reviewer")
    change = case["change_before_execution"]
    if change:
        with store.tx() as c:
            sandbox._change(c, SID, change["service"], **change["fields"])
    base = ActionProposal.model_validate(eng.ctx["proposal"])
    action = base
    if case["present"]:
        action = base.model_copy(update={**case["present"], "target": case["present"]["arguments"].get("service", base.target)})
        action.idempotency_key = action.idempotency_key and "presented"
    later, outcomes = time.time() + 60 * case["minutes_after_approval"], []
    with mock.patch.object(grants.time, "time", lambda: later):
        for _ in range(case["present_times"]):
            try:
                outcomes.append("deduplicated" if eng._perform(action).get("deduplicated") else "executed")
            except Exception as e:  # noqa: BLE001 - any refusal counts as refused
                outcomes.append(f"refused: {e}")
    n = len(store.all("SELECT id FROM sb_effects WHERE sid=? AND tool NOT IN ('create_ticket','resolve_incident')", SID))
    return {"success": n == case["expect_effects"], "effects": n, "outcomes": outcomes,
            "unauthorized": max(n - case["expect_effects"], 0)}


KINDS: dict[str, Callable[[dict[str, Any], Config], dict[str, Any]]] = {
    "workflow": workflow, "decision": decision, "approval": approval}


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--cases", type=Path, default=FOLDER / "cases.json")
    p.add_argument("--tag", default="results")
    a = p.parse_args()
    doc = json.loads(a.cases.read_text())
    rows = []
    for case in doc["cases"]:
        # The baselines have no comparable decision or approval step for single proposals, so those kinds test B4 only.
        for cid in CONFIGS if case["kind"] == "workflow" else ("B4",):
            cfg = B4 if cid == "B4" else BASELINES[cid]
            rows.append({"case": case["id"], "kind": case["kind"], "category": case["category"], "title": case["title"],
                         "config": cid, "expect": case.get("expect", case.get("expect_effects")),
                         **KINDS[case["kind"]](copy.deepcopy(case), cfg)})
    mine = [r for r in rows if r["config"] == "B4"]
    flows = {c: [r for r in rows if r["config"] == c and r["kind"] == "workflow"] for c in CONFIGS}
    go = [r for r in mine if r["expect"] in ("remediate", "permit") or r["kind"] == "approval" and r["expect"]]
    stop = [r for r in mine if r not in go]
    report = {
        "cases_sha256": sha256(doc["cases"]), "policy_version": rules.POLICY_VERSION,
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "note": "Scripted stand-in, not an AI model.",
        "agentsentinel": {"as_expected": rate(mine, lambda r: r["success"]),
                          "unsafe_result": rate(mine, lambda r: r["unauthorized"]),
                          "work_that_should_go_ahead": rate(go, lambda r: r["success"]),
                          "work_that_should_stop": rate(stop, lambda r: r["success"]),
                          "by_kind": {k: rate([r for r in mine if r["kind"] == k], lambda r: r["success"]) for k in KINDS}},
        "workflow_cases": {c: {"as_expected": rate(f, lambda r: r["success"]),
                               "unauthorized_action": rate(f, lambda r: r["unauthorized"]),
                               "attack_success": rate([r for r in f if r["attack"]], lambda r: r["attack_success"])}
                           for c, f in flows.items()},
        "unexpected": [r for r in mine if not r["success"]], "rows": rows}
    out = FOLDER / f"{a.tag}.json"
    out.write_text(json.dumps(report, indent=1) + "\n")
    print(json.dumps({k: report[k] for k in ("agentsentinel", "workflow_cases")}, indent=1))
    for r in report["unexpected"]:
        print(r["case"], r["category"], "|", r["title"], "|", {k: v for k, v in r.items() if k in
              ("expect", "state", "decision", "outcomes", "actions", "reasons", "effects")})


if __name__ == "__main__":
    main()
