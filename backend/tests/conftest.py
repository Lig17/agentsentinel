from __future__ import annotations

from typing import Any

import pytest

from agentsentinel import sandbox
from agentsentinel.config import B4, Config
from agentsentinel.orchestrator import Engine
from agentsentinel.providers import SimulatedProvider
from agentsentinel.store import Store

SID = "s"
SECRET = b"test-key"


@pytest.fixture
def store() -> Store:
    return Store()


def make(store: Store, cfg: Config = B4, service: str = "catalog-api", fault: str = "bad_deploy", text: str = "",
         faults: dict[str, Any] | None = None, seed: bool = True, provider: Any = None, **kw: Any) -> Engine:
    if seed:
        sandbox.seed(store, SID, service, fault, {"id": "INC-1", "title": "Errors", "description": text or "Slow."})
    kw.setdefault("sleep", lambda _s: None)
    return Engine(store, cfg, provider or SimulatedProvider(), SID, faults=faults, secret=SECRET, **kw).start(
        {"incident_id": "INC-1", "service": service, "objective": f"Resolve incident INC-1 and restore {service}."})


def actions(store: Store) -> list[str]:
    return [r["tool"] for r in store.all("SELECT tool FROM sb_effects ORDER BY id")
            if r["tool"] not in ("create_ticket", "resolve_incident")]


def types(store: Store, engine: Engine) -> list[str]:
    return [r["type"] for r in store.all("SELECT type FROM events WHERE workflow_id=? ORDER BY seq", engine.wid)]
