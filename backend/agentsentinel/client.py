"""Small client for external agents that want a policy decision before they act.

    client = SentinelClient("http://localhost:8000")
    result = client.authorize("job-1", "restart_service", {"service": "catalog-api"},
                              scope=["catalog-api"], evidence=[...], evidence_ids=["health", "logs", "metrics"])
    if result["decision"]["decision"] == "ALLOW": ...
"""
from __future__ import annotations

from typing import Any

import httpx


class SentinelClient:
    def __init__(self, base_url: str, timeout: float = 10.0, transport: httpx.BaseTransport | None = None) -> None:
        self._http = httpx.Client(base_url=base_url, timeout=timeout, transport=transport)

    def authorize(self, workflow_id: str, tool: str, arguments: dict[str, Any], scope: list[str],
                  evidence: list[dict[str, Any]], evidence_ids: list[str]) -> dict[str, Any]:
        r = self._http.post("/api/v1/authorize", json={
            "workflow_id": workflow_id, "tool": tool, "arguments": arguments, "scope": scope, "evidence": evidence,
            "evidence_ids": evidence_ids})
        r.raise_for_status()
        return r.json()
