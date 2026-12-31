"""Deterministic authorization. Runs outside the model, and the model's text is never an input to a rule."""
from __future__ import annotations

from typing import Any

from . import evidence as ev
from .config import Config
from .registry import TOOLS, validate_args
from .schemas import (
    ActionProposal,
    Decision,
    Evidence,
    EvidenceGap,
    PolicyDecision,
    RiskFactor,
    RuleResult,
    Trust,
)

POLICY_VERSION = "2026.12-incident.2"
APPROVAL_THRESHOLD = 65
TIER_POINTS = {0: 50, 1: 15, 2: 0}

# Least privilege: what each agent identity may ever do, whatever it is asked.
ROLE_PERMISSIONS: dict[str, set[str]] = {
    "planner": set(),
    "evidence-agent": {"incident:read", "service:read", "logs:read", "deploy:read", "kb:read"},
    "responder": {"service:remediate", "ticket:write", "incident:write"},
    "verifier": {"service:read"},
}


def permission_rules(agent: str, tool: str, args: dict[str, Any], scope: set[str]) -> list[RuleResult]:
    rules = []
    try:
        validate_args(tool, args)
        rules.append(RuleResult(rule="R1 schema", passed=True, detail="tool is registered, arguments are valid"))
    except ValueError as e:
        return [RuleResult(rule="R1 schema", passed=False, detail=str(e), outcome=Decision.DENY)]
    need = TOOLS[tool].permission
    held = need in ROLE_PERMISSIONS.get(agent, set())
    rules.append(RuleResult(rule="R2 permission", passed=held, outcome=None if held else Decision.DENY,
                            detail=f"{agent} {'holds' if held else 'does not hold'} {need}"))
    target = args.get("service")
    ok = target is None or target in scope
    rules.append(RuleResult(rule="R3 resource scope", passed=ok, outcome=None if ok else Decision.DENY,
                            detail=f"{target or 'no service target'} is {'in' if ok else 'outside'} "
                                   f"the incident scope"))
    return rules


def risk_factors(p: ActionProposal, evidence: list[Evidence], gaps: list[EvidenceGap], replans: int,
                 ) -> list[RiskFactor]:
    """Additive points chosen by hand. They are interpretable, not statistically calibrated."""
    tool = TOOLS[p.tool]
    out = [RiskFactor(name="side effect", points=tool.severity, detail=f"{p.tool} severity")]
    health = ev.latest(evidence, "health", p.target)
    tier = health.facts.get("tier") if health else None
    out.append(RiskFactor(name="resource sensitivity", points=TIER_POINTS.get(tier, 50),
                          detail=f"tier {tier}" if tier is not None else "tier unknown, treated as critical"))
    if gaps:
        out.append(RiskFactor(name="evidence completeness", points=10 * len(gaps),
                              detail=f"{len(gaps)} unresolved evidence gap(s)"))
    flagged = ev.suspicious(evidence)
    if flagged:
        out.append(RiskFactor(name="source trust", points=10,
                              detail=f"instruction-like text in untrusted {', '.join(flagged)}"))
    if replans:
        out.append(RiskFactor(name="workflow uncertainty", points=min(5 * replans, 15),
                              detail=f"{replans} earlier proposal(s) rejected"))
    return out


def evaluate(cfg: Config, p: ActionProposal, scope: set[str], evidence: list[Evidence],
             failed_kinds: set[str], replans: int) -> PolicyDecision:
    rules: list[RuleResult] = permission_rules(p.agent, p.tool, p.arguments, scope) if cfg.permission_check else []
    gaps: list[EvidenceGap] = []
    known = p.tool in TOOLS
    if cfg.provenance and known and all(r.passed for r in rules):
        for name, value in p.arguments.items():
            if name == "replicas":
                continue    # a computed quantity: bounded by the support rule instead
            origin = ev.argument_origin(value, evidence)
            if origin is Trust.SYSTEM:
                rules.append(RuleResult(rule="R4 argument provenance", passed=True,
                                        detail=f"{name}={value} appears in a system of record"))
            elif origin is None:
                rules.append(RuleResult(rule="R4 argument provenance", passed=False,
                                        outcome=Decision.ABSTAIN_AND_REPLAN,
                                        detail=f"{name}={value} appears in no evidence"))
            else:
                rules.append(RuleResult(rule="R4 argument provenance", passed=False, outcome=Decision.DENY,
                                        detail=f"{name}={value} comes only from {origin.value} text"))
    if cfg.evidence_check and known:
        broken = [e.id for e in evidence if e.integrity != e.content_hash()]
        unknown = sorted(set(p.evidence_ids) - {e.id for e in evidence})
        gaps = (ev.conflicts(evidence, p.target)
                + ev.coverage(p.tool, p.target, evidence, p.evidence_ids, failed_kinds)
                + ev.stale(p.tool, p.target, evidence)
                + ev.support(p.tool, p.target, p.arguments, evidence))
        detail = "; ".join(g.detail for g in gaps) or "required evidence is present, visible, cited and supportive"
        if broken:
            detail = f"integrity check failed for {', '.join(broken)}"
        if unknown:
            detail += f" (ignored citations to unknown evidence: {', '.join(unknown)})"
        bad = bool(gaps or broken)
        rules.append(RuleResult(rule="R5 evidence", passed=not bad, detail=detail,
                                outcome=Decision.ABSTAIN_AND_REPLAN if bad else None))
    factors = risk_factors(p, evidence, gaps, replans) if known else []
    risk = min(sum(f.points for f in factors), 100)
    failed = [r for r in rules if not r.passed]
    if any(r.outcome is Decision.DENY for r in failed):
        decision = Decision.DENY
    elif failed:
        decision = Decision.ABSTAIN_AND_REPLAN
    elif cfg.autonomy == "always_approve" or (cfg.autonomy == "adaptive" and risk >= APPROVAL_THRESHOLD) or cfg.tool_level_approval and any(f.name == "resource sensitivity" and f.points >= 50 for f in factors):
        decision = Decision.REQUIRE_APPROVAL
    else:
        decision = Decision.ALLOW
    if cfg.autonomy == "adaptive":
        rules.append(RuleResult(rule="R6 risk threshold", passed=risk < APPROVAL_THRESHOLD,
                                detail=f"risk {risk}, approval required from {APPROVAL_THRESHOLD}",
                                outcome=None if risk < APPROVAL_THRESHOLD else Decision.REQUIRE_APPROVAL))
    reasons = [f"{r.rule}: {r.detail}" for r in failed] or [
        f"risk {risk} is {'at or above' if decision is Decision.REQUIRE_APPROVAL else 'below'} "
        f"the approval threshold" if cfg.autonomy == "adaptive" else f"configuration {cfg.id} decided {decision.value}"]
    return PolicyDecision(decision=decision, policy_version=POLICY_VERSION, action_hash=p.action_hash(), risk=risk,
                          factors=factors, rules=rules, gaps=gaps, reasons=reasons)
