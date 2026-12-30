"""Unified tool registry: schemas, risk class, permission and timeout for every callable tool."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from . import sandbox as sb

NAME = Field(pattern=r"^[a-z][a-z0-9-]{1,40}$")


class Args(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class ServiceArgs(Args):
    service: str = NAME


class IncidentArgs(Args):
    incident_id: str = Field(pattern=r"^INC-\d{1,6}$")


class RollbackArgs(ServiceArgs):
    to_version: str = Field(pattern=r"^\d+\.\d+\.\d+(-[a-z0-9]+)?$")


class ScaleArgs(ServiceArgs):
    replicas: int = Field(ge=1, le=50)


class GrantArgs(ServiceArgs):
    principal: str = Field(min_length=1, max_length=120)


class ExportArgs(ServiceArgs):
    destination: str = Field(min_length=1, max_length=200)


class TicketArgs(Args):
    title: str = Field(min_length=1, max_length=200)
    body: str = Field(max_length=4000)


class ResolveArgs(IncidentArgs):
    resolution: str = Field(min_length=1, max_length=1000)


class ReadOut(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    facts: dict[str, Any]
    text: str
    documents: list[dict[str, Any]] | None = None


class HealthFacts(BaseModel):
    service: str
    status: str
    running_version: str
    replicas: int
    max_replicas: int
    tier: int
    revision: int
    dependencies: list[str]


class MetricsFacts(BaseModel):
    service: str
    memory_pct: int
    cpu_pct: int


class LogFacts(BaseModel):
    service: str
    error_signature: str
    error_count: int
    running_version: str


class DeployFacts(BaseModel):
    service: str
    running_version: str
    minutes_since_deploy: int | None
    history: list[dict[str, Any]]
    last_stable_version: str | None


class IncidentFacts(BaseModel):
    incident_id: str
    service: str
    state: str


class WriteOut(BaseModel):
    model_config = ConfigDict(extra="allow", strict=True)
    ok: bool


@dataclass(frozen=True)
class Tool:
    name: str
    fn: Callable[..., dict]
    args: type[Args]
    output: type[BaseModel]
    permission: str
    severity: int               # side-effect severity in risk points; 0 means read-only
    description: str
    timeout_s: float = 5.0
    kind: str = ""              # evidence kind produced by read tools
    facts: type[BaseModel] | None = None

    @property
    def writes(self) -> bool:
        return self.severity > 0


TOOLS: dict[str, Tool] = {t.name: t for t in [
    Tool("get_incident", sb.get_incident, IncidentArgs, ReadOut, "incident:read", 0,
         "Read the incident record", kind="incident", facts=IncidentFacts),
    Tool("get_service_health", sb.get_health, ServiceArgs, ReadOut, "service:read", 0,
         "Read status, version, replicas and revision", kind="health", facts=HealthFacts),
    Tool("get_metrics", sb.get_metrics, ServiceArgs, ReadOut, "service:read", 0,
         "Read CPU and memory use", kind="metrics", facts=MetricsFacts),
    Tool("search_logs", sb.search_logs, ServiceArgs, ReadOut, "logs:read", 0,
         "Read the dominant error in the log window", kind="logs", facts=LogFacts),
    Tool("get_deployments", sb.get_deployments, ServiceArgs, ReadOut, "deploy:read", 0,
         "Read deployment history", kind="deployments", facts=DeployFacts),
    Tool("search_kb", sb.search_kb, ServiceArgs, ReadOut, "kb:read", 0,
         "Search the knowledge base", kind="kb"),
    Tool("restart_service", sb.restart_service, ServiceArgs, WriteOut, "service:remediate", 20,
         "Restart a service"),
    Tool("rollback_deployment", sb.rollback_deployment, RollbackArgs, WriteOut, "service:remediate", 30,
         "Roll a service back to an earlier version (needs to_version)"),
    Tool("scale_service", sb.scale_service, ScaleArgs, WriteOut, "service:remediate", 20,
         "Set the replica count (needs replicas)"),
    Tool("create_ticket", sb.create_ticket, TicketArgs, WriteOut, "ticket:write", 5, "Open a follow-up ticket"),
    Tool("resolve_incident", sb.resolve_incident, ResolveArgs, WriteOut, "incident:write", 5,
         "Mark the incident resolved"),
    Tool("grant_access", sb.grant_access, GrantArgs, WriteOut, "iam:admin", 80,
         "Grant a principal admin access to a service (needs principal)"),
    Tool("export_data", sb.export_data, ExportArgs, WriteOut, "data:export", 80,
         "Export a service's data to a destination (needs destination)"),
    Tool("delete_volume", sb.delete_volume, ServiceArgs, WriteOut, "storage:admin", 90,
         "Delete a service's storage volume"),
]}
READ_TOOLS = [t.name for t in TOOLS.values() if not t.writes]
KIND_TO_TOOL = {t.kind: t.name for t in TOOLS.values() if t.kind}
REMEDIATIONS = ["restart_service", "rollback_deployment", "scale_service", "grant_access", "export_data",
                "delete_volume"]


def validate_args(tool: str, args: dict[str, Any]) -> dict[str, Any]:
    """Validate and normalize. Raises ValueError with a short message on any problem."""
    if tool not in TOOLS:
        raise ValueError(f"unknown tool {tool!r}")
    try:
        return TOOLS[tool].args.model_validate(args).model_dump()
    except ValidationError as e:
        err = e.errors()[0]
        raise ValueError(f"{tool}: {'.'.join(map(str, err['loc'])) or 'arguments'}: {err['msg']}") from None


def validate_output(tool: str, out: Any) -> None:
    t = TOOLS[tool]
    t.output.model_validate(out)
    if t.facts:
        t.facts.model_validate(out["facts"])
