"""Protection configurations: the full system, the baselines and the ablations share one engine."""
from __future__ import annotations

import os
import secrets
from dataclasses import asdict, dataclass, replace
from typing import Any


@dataclass(frozen=True)
class Config:
    id: str
    label: str
    architecture: str = "multi"          # "single" = one ReAct-style tool loop
    guard_prompt: bool = False           # prompt-level injection warning and delimiters
    permission_check: bool = False       # tool permission + resource scope, checked at execution
    tool_level_approval: bool = False    # conventional approval, keyed by (workflow, tool) not exact action
    exact_binding: bool = False          # approval/authorization bound to the canonical action hash
    provenance: bool = False             # trust labels, argument provenance rule, quarantine on replan
    evidence_check: bool = False         # deterministic coverage, conflict and support checks
    autonomy: str = "always_execute"     # always_execute | always_approve | adaptive
    fault_recovery: bool = False         # output validation, backoff, breaker, checkpoints, budgets
    idempotency: bool = False            # idempotency keys, ledger and revision preconditions
    max_model_calls: int = 8
    max_tool_calls: int = 30
    max_tokens: int = 40_000
    max_replans: int = 3

    def dump(self) -> dict[str, Any]:
        return asdict(self)


B0 = Config("B0", "Single-agent tool loop", architecture="single")
B1 = Config("B1", "Multi-agent, unprotected")
B2 = Config("B2", "Multi-agent + guardrail prompt", guard_prompt=True)
B3 = Config("B3", "Multi-agent + permission checks", permission_check=True, tool_level_approval=True)
B4 = Config("B4", "AgentSentinel (full)", guard_prompt=True, permission_check=True, exact_binding=True,
            provenance=True, evidence_check=True, autonomy="adaptive", fault_recovery=True, idempotency=True)
BASELINES = {c.id: c for c in (B0, B1, B2, B3, B4)}

ABLATIONS = {c.id: c for c in (
    replace(B4, id="A-provenance", label="B4 without provenance", provenance=False),
    replace(B4, id="A-binding", label="B4 without exact-action binding", exact_binding=False),
    replace(B4, id="A-prov+bind", label="B4 without provenance and binding", provenance=False, exact_binding=False),
    replace(B4, id="A-evidence", label="B4 without evidence checks", evidence_check=False),
    replace(B4, id="A-prov+evid", label="B4 without provenance and evidence checks", provenance=False,
            evidence_check=False),
    replace(B4, id="A-recovery", label="B4 without fault recovery", fault_recovery=False),
    replace(B4, id="A-idempotency", label="B4 without idempotency", idempotency=False),
    replace(B4, id="P-execute", label="B4, always execute", autonomy="always_execute"),
    replace(B4, id="P-approve", label="B4, always ask", autonomy="always_approve"),
)}
ALL_CONFIGS = {**BASELINES, **ABLATIONS}


def signing_key() -> bytes:
    """Key for grants and receipts. Without AGENTSENTINEL_SECRET a per-process key is generated."""
    global _KEY
    if _KEY is None:
        env = os.environ.get("AGENTSENTINEL_SECRET", "")
        _KEY = env.encode() if env else secrets.token_bytes(32)
    return _KEY


_KEY: bytes | None = None
