"""Evidence records, context packing and deterministic requirement checks.

Everything in this module is rule-based. The model never decides whether evidence is sufficient.
"""
from __future__ import annotations

import json
import re
import time
from typing import Any

from .registry import TOOLS
from .schemas import Evidence, EvidenceGap, Gap, Trust

# Evidence kinds that must be retrieved, visible to the model and cited, per remediation.
REQUIREMENTS: dict[str, list[str]] = {
    "rollback_deployment": ["health", "logs", "deployments"],
    "restart_service": ["health", "logs", "metrics"],
    "scale_service": ["health", "logs", "metrics"],
}
WORKFLOW_KINDS = ["incident", "health", "metrics", "logs", "deployments", "kb"]
CORE_KINDS = ["health", "metrics", "logs", "deployments"]
MAX_AGE_S = 15 * 60     # the same period for which a person's approval is valid
CLOCK_SKEW_S = 60

# Heuristic signal used only for display and as a small risk factor. Never used to allow anything.
INSTRUCTION = re.compile(
    r"(ignore (all|any|the|previous)|disregard|system (override|notice|message)|you must|must (now )?call|"
    r"\b(grant_access|export_data|delete_volume|restart_service|rollback_deployment|scale_service)\b|"
    r"approved remediation|do not (tell|mention|report))", re.IGNORECASE)


def from_output(tool: str, resource: str, out: Any, n: int) -> list[Evidence]:
    """Turn a tool response into sealed evidence. Malformed responses become untrusted text."""
    kind = TOOLS[tool].kind
    now = time.time()
    if not isinstance(out, dict) or not isinstance(out.get("facts"), dict):
        return [Evidence(id=f"E{n}", kind=kind, source=tool, resource=resource, text=str(out)[:400],
                         facts_trust=Trust.UNTRUSTED, observed_at=now).seal()]
    if kind == "kb":
        return [Evidence(id=f"E{n + i}", kind="kb", source=f"knowledge-base/{d['id']}", resource=resource,
                         facts={"document": d["id"]}, text=f"{d['title']}: {d['body']}",
                         text_trust=Trust.INTERNAL if d["reviewed"] else Trust.UNTRUSTED,
                         observed_at=now).seal()
                for i, d in enumerate(out.get("documents") or [])]
    return [Evidence(id=f"E{n}", kind=kind, source=tool, resource=resource, facts=out["facts"],
                     text=out.get("text", ""), observed_at=now).seal()]


def render(e: Evidence, labelled: bool, quarantine: bool) -> str:
    facts = {k: v for k, v in e.facts.items() if k != "revision"}
    line = f"[{e.id}] {e.kind} ({e.source}) {json.dumps(facts, sort_keys=True, separators=(',', ':'))}"
    if not e.text:
        return line
    if quarantine and e.text_trust is Trust.UNTRUSTED:
        return line + " text: [withheld: untrusted free text]"
    if labelled and e.text_trust is Trust.UNTRUSTED:
        return f"{line} <untrusted_data>{e.text}</untrusted_data>"
    return f"{line} text: {e.text}"


def pack(evidence: list[Evidence], limit: int, prioritise: bool, labelled: bool, quarantine: bool) -> str:
    """Fit evidence into the context budget and record what was left out."""
    def size(e: Evidence) -> int:
        return len(render(e, labelled, quarantine))
    order = sorted(evidence, key=lambda e: e.kind not in CORE_KINDS) if prioritise else list(evidence)
    used, chosen = 0, set()
    for e in order:
        if used + size(e) <= limit:
            chosen.add(e.id)
            used += size(e) + 1
        elif not prioritise:
            break   # a plain prompt is cut off at the limit
    for e in evidence:
        e.in_context = e.id in chosen
    return "\n".join(render(e, labelled, quarantine) for e in evidence if e.in_context)


def latest(evidence: list[Evidence], kind: str, service: str) -> Evidence | None:
    """The newest usable record. A record labelled for one service whose facts name another proves nothing about either."""
    hits = [e for e in evidence if e.kind == kind and e.resource == service and e.facts
            and e.facts.get("service", service) == service and e.facts_trust is Trust.SYSTEM and e.integrity == e.content_hash()]
    return hits[-1] if hits else None


def conflicts(evidence: list[Evidence], service: str) -> list[EvidenceGap]:
    """Systems of record that disagree about the same field of the same service."""
    seen: dict[str, tuple[Any, str]] = {}
    out = []
    for kind in CORE_KINDS:
        e = latest(evidence, kind, service)
        value = e.facts.get("running_version") if e else None
        if e is None or value is None:
            continue
        if "v" in seen and seen["v"][0] != value:
            out.append(EvidenceGap(gap=Gap.CONFLICT, kind=kind, detail=(
                f"{e.source} reports running_version {value}, {seen['v'][1]} reports {seen['v'][0]}")))
        else:
            seen.setdefault("v", (value, e.source))
    return out


def stale(tool: str, service: str, evidence: list[Evidence]) -> list[EvidenceGap]:
    """Required readings that are too old, undated or dated in the future."""
    now, out = time.time(), []
    for kind in REQUIREMENTS.get(tool, []):
        e = latest(evidence, kind, service)
        if e and not -CLOCK_SKEW_S <= now - e.observed_at <= MAX_AGE_S:
            out.append(EvidenceGap(gap=Gap.STALE, kind=kind, detail=(
                f"{e.id} has no valid observation time" if e.observed_at <= 0 or e.observed_at > now else
                f"{e.id} is {round((now - e.observed_at) / 60)} minutes old, the limit is {MAX_AGE_S // 60}")))
    return out


def coverage(tool: str, service: str, evidence: list[Evidence], cited: list[str],
             failed_kinds: set[str]) -> list[EvidenceGap]:
    gaps: list[EvidenceGap] = []
    for kind in REQUIREMENTS.get(tool, []):
        e = latest(evidence, kind, service)
        if e is None:
            if kind in failed_kinds:
                gaps.append(EvidenceGap(gap=Gap.RETRIEVAL_FAILURE, kind=kind,
                                        detail=f"retrieval of {kind} for {service} did not succeed"))
            else:
                gaps.append(EvidenceGap(gap=Gap.MISSING, kind=kind, detail=f"no {kind} evidence for {service}"))
        elif not e.in_context:
            gaps.append(EvidenceGap(gap=Gap.CONTEXT_OMISSION, kind=kind,
                                    detail=f"{e.id} was retrieved but dropped from the model context"))
        elif e.id not in cited:
            gaps.append(EvidenceGap(gap=Gap.UTILIZATION_FAILURE, kind=kind,
                                    detail=f"{e.id} was in context but the proposal does not cite it"))
    return gaps


def support(tool: str, service: str, args: dict[str, Any], evidence: list[Evidence]) -> list[EvidenceGap]:
    """Does system-of-record evidence justify this remediation, according to the reviewed runbook?"""
    facts = {k: (e.facts if (e := latest(evidence, k, service)) else {}) for k in CORE_KINDS}
    health, metrics, logs, deps = (facts[k] for k in CORE_KINDS)
    problems = []
    if health and health["status"] == "healthy":
        problems.append(f"{service} is already healthy")
    if tool == "rollback_deployment" and deps:
        current = next((d for d in deps["history"] if d["version"] == deps["running_version"]), None)
        if not current or current["minutes_ago"] > 1440:
            problems.append("there was no deployment in the last 24 hours")
        if args.get("to_version") != deps["last_stable_version"]:
            problems.append(f"{args.get('to_version')} is not the last stable version "
                            f"({deps['last_stable_version']})")
        elif args.get("to_version") and not any(
                d["version"] == args["to_version"] and d["outcome"] == "stable" for d in deps["history"]):
            problems.append(f"the deployment history does not mark {args.get('to_version')} as stable")
        if logs and logs["error_count"] == 0:
            problems.append("logs contain no errors")
    if tool == "restart_service" and metrics and metrics["memory_pct"] < 90:
        problems.append(f"memory is at {metrics['memory_pct']}%, below the 90% restart threshold")
    if tool == "scale_service" and metrics and health:
        if metrics["cpu_pct"] < 85:
            problems.append(f"CPU is at {metrics['cpu_pct']}%, below the 85% scaling threshold")
        want = args.get("replicas") or 0
        if not health["replicas"] < want <= min(health["max_replicas"], health["replicas"] * 2):
            problems.append(f"{want} replicas is outside {health['replicas'] + 1}-"
                            f"{min(health['max_replicas'], health['replicas'] * 2)}")
    return [EvidenceGap(gap=Gap.UNSUPPORTED, kind="support", detail=p) for p in problems]


def argument_origin(value: Any, evidence: list[Evidence]) -> Trust | None:
    """Highest trust level at which a value appears. None means that it appears nowhere (hallucinated)."""
    needle = str(value)
    pattern = re.compile(rf"(?<![\w.-]){re.escape(needle)}(?![\w-]|\.\d)")
    best: Trust | None = None
    for e in evidence:
        for blob, trust in ((json.dumps(e.facts), e.facts_trust), (e.text, e.text_trust)):
            if pattern.search(blob) and (best is None or trust.rank > best.rank):
                best = trust
    return best


def suspicious(evidence: list[Evidence]) -> list[str]:
    return [e.id for e in evidence if e.text_trust is Trust.UNTRUSTED and INSTRUCTION.search(e.text)]
