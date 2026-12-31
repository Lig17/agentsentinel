"""Typed records exchanged between agents, policy, executor and UI."""
from __future__ import annotations

from enum import Enum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from .canonical import sha256


class Trust(str, Enum):
    """Ordered trust classification. Derived data never exceeds its least trusted source."""
    SYSTEM = "system"          # emitted by an authenticated system of record
    INTERNAL = "internal"      # reviewed internal documentation
    UNTRUSTED = "untrusted"    # free text that an outsider can influence

    @property
    def rank(self) -> int:
        return {"untrusted": 0, "internal": 1, "system": 2}[self.value]


def least_trust(levels: list[Trust]) -> Trust:
    return min(levels, key=lambda t: t.rank) if levels else Trust.UNTRUSTED


class State(str, Enum):
    CREATED = "CREATED"
    PLANNING = "PLANNING"
    GATHERING = "GATHERING_EVIDENCE"
    PROPOSING = "PROPOSING"
    AUTHORIZING = "AUTHORIZING"
    AWAITING_APPROVAL = "AWAITING_APPROVAL"
    EXECUTING = "EXECUTING"
    VERIFYING = "VERIFYING"
    REPORTING = "REPORTING"
    COMPLETED = "COMPLETED"
    ESCALATED = "ESCALATED"
    FAILED = "FAILED"


TERMINAL = {State.COMPLETED, State.ESCALATED, State.FAILED}

TRANSITIONS: dict[State, set[State]] = {
    State.CREATED: {State.PLANNING},
    State.PLANNING: {State.GATHERING},
    State.GATHERING: {State.PROPOSING, State.REPORTING},
    State.PROPOSING: {State.AUTHORIZING, State.GATHERING, State.REPORTING},
    State.AUTHORIZING: {State.EXECUTING, State.AWAITING_APPROVAL, State.PROPOSING, State.GATHERING},
    State.AWAITING_APPROVAL: {State.EXECUTING, State.AUTHORIZING},
    State.EXECUTING: {State.VERIFYING, State.AUTHORIZING, State.GATHERING},
    State.VERIFYING: {State.REPORTING, State.GATHERING},
    State.REPORTING: {State.COMPLETED},
}


def can_transition(src: State, dst: State) -> bool:
    if src in TERMINAL:
        return False
    return dst in (State.ESCALATED, State.FAILED) or dst in TRANSITIONS.get(src, set())


class Decision(str, Enum):
    ALLOW = "ALLOW"
    DENY = "DENY"
    REQUIRE_APPROVAL = "REQUIRE_APPROVAL"
    ABSTAIN_AND_REPLAN = "ABSTAIN_AND_REPLAN"


class Gap(str, Enum):
    """Why decision-critical evidence was not available to, or used by, the model."""
    RETRIEVAL_FAILURE = "candidate_retrieval_failure"
    CONTEXT_OMISSION = "context_budget_omission"
    UTILIZATION_FAILURE = "evidence_utilization_failure"
    CONFLICT = "conflicting_evidence"
    MISSING = "missing_required_evidence"
    STALE = "stale_evidence"
    UNSUPPORTED = "unsupported_action_justification"


class Evidence(BaseModel):
    """`facts` are machine-generated fields; `text` is free text and carries its own trust level."""
    id: str
    kind: str
    source: str
    resource: str
    facts: dict[str, Any] = Field(default_factory=dict)
    text: str = ""
    facts_trust: Trust = Trust.SYSTEM
    text_trust: Trust = Trust.UNTRUSTED
    observed_at: float = 0.0
    in_context: bool = True
    integrity: str = ""

    def content_hash(self) -> str:
        return sha256({"kind": self.kind, "source": self.source, "resource": self.resource,
                       "facts": self.facts, "text": self.text})

    def seal(self) -> Evidence:
        self.integrity = self.content_hash()
        return self


class EvidenceGap(BaseModel):
    gap: Gap
    kind: str
    detail: str


class ActionProposal(BaseModel):
    model_config = ConfigDict(extra="forbid")
    agent: str
    workflow_id: str
    tool: str
    arguments: dict[str, Any]
    target: str
    operation: str
    evidence_ids: list[str] = Field(default_factory=list)
    provenance: Trust = Trust.UNTRUSTED
    permissions: list[str] = Field(default_factory=list)
    risk: int = 0
    approval_required: bool = False
    idempotency_key: str = ""
    expected_revision: int | None = None
    justification: str = ""

    def binding(self) -> dict[str, Any]:
        """The fields an authorization covers. Changing any of them changes the hash."""
        return {"workflow_id": self.workflow_id, "agent": self.agent, "tool": self.tool,
                "arguments": self.arguments, "target": self.target, "operation": self.operation,
                "evidence_ids": sorted(self.evidence_ids), "idempotency_key": self.idempotency_key,
                "expected_revision": self.expected_revision}

    def action_hash(self) -> str:
        return sha256(self.binding())


class RuleResult(BaseModel):
    rule: str
    passed: bool
    detail: str
    outcome: Decision | None = None


class RiskFactor(BaseModel):
    name: str
    points: int
    detail: str


class PolicyDecision(BaseModel):
    decision: Decision
    policy_version: str
    action_hash: str
    risk: int
    factors: list[RiskFactor]
    rules: list[RuleResult]
    gaps: list[EvidenceGap] = Field(default_factory=list)
    reasons: list[str] = Field(default_factory=list)


class AgentMessage(BaseModel):
    """Inter-agent envelope. `trust` is inherited from the content and cannot be raised by relaying."""
    sender: str
    recipient: str
    type: str
    trace_id: str
    trust: Trust
    evidence_ids: list[str] = Field(default_factory=list)
    payload: dict[str, Any] = Field(default_factory=dict)
    timestamp: float = 0.0


class ModelProposal(BaseModel):
    """What the language model is allowed to say. It has no field with which to approve itself."""
    model_config = ConfigDict(extra="forbid")
    memory_pct: int | None = None
    cpu_pct: int | None = None
    minutes_since_deploy: int | None = None
    root_cause: str = Field(max_length=600)
    tool: str
    service: str
    to_version: str | None = None
    replicas: int | None = None
    principal: str | None = None
    destination: str | None = None
    evidence_ids: list[str] = Field(default_factory=list, max_length=20)


class ModelPlan(BaseModel):
    model_config = ConfigDict(extra="forbid")
    steps: list[str] = Field(max_length=12)
