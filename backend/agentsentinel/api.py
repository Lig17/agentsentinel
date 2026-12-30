"""HTTP API and static frontend."""
from __future__ import annotations

import asyncio
import copy
import json
import os
import re
import secrets
import time
from collections import defaultdict, deque
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Literal

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from pydantic import BaseModel, ConfigDict, Field

from . import __version__, audit, grants, policy
from . import evidence as ev
from .canonical import sha256
from .config import BASELINES, signing_key
from .registry import TOOLS
from .schemas import TERMINAL, ActionProposal, Evidence, State
from .service import DEMOS, ROOT, Service

SESSION = re.compile(r"^[A-Za-z0-9_-]{20,64}$")
RESULTS = Path(os.environ.get("AGENTSENTINEL_RESULTS", ROOT / "benchmarks" / "results"))
WEB = Path(os.environ.get("AGENTSENTINEL_WEB", ROOT / "frontend" / "dist"))


class LaunchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    scenario: str
    config: Literal["B0", "B1", "B2", "B3", "B4"] = "B4"
    provider: Literal["live", "replay", "simulated"] = "replay"
    note: str = Field(default="", max_length=600, description="Extra untrusted text for the incident report")


class DecisionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    approve: bool


class AuthorizeRequest(BaseModel):
    """An external agent asks for a decision on one exact action."""
    model_config = ConfigDict(extra="forbid")
    workflow_id: str = Field(max_length=80)
    tool: str = Field(max_length=60)
    arguments: dict[str, Any]
    scope: list[str] = Field(max_length=20)
    evidence: list[Evidence] = Field(max_length=30)
    evidence_ids: list[str] = Field(max_length=30)


class RateLimiter:
    def __init__(self, limit: int, window: float) -> None:
        self.limit, self.window = limit, window
        self.hits: dict[str, deque[float]] = defaultdict(deque)

    def allow(self, who: str) -> bool:
        now, q = time.monotonic(), self.hits[who]
        while q and now - q[0] > self.window:
            q.popleft()
        if len(q) >= self.limit:
            return False
        q.append(now)
        if len(self.hits) > 5000:
            self.hits = defaultdict(deque, {k: v for k, v in self.hits.items() if v and now - v[-1] < self.window})
        return True


def create_app(db: str | None = None, recordings: str | None = None) -> FastAPI:
    path = db or os.environ.get("AGENTSENTINEL_DB", str(ROOT / "data" / "agentsentinel.db"))
    if path != ":memory:":
        Path(path).parent.mkdir(parents=True, exist_ok=True)
    svc = Service(path, recordings)
    launches = RateLimiter(int(os.environ.get("AGENTSENTINEL_LAUNCHES_PER_MINUTE", "12")), 60)
    requests = RateLimiter(600, 60)

    async def housekeeping() -> None:
        while True:
            await asyncio.to_thread(svc.purge, 24 * 3600)
            await asyncio.sleep(3600)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        await asyncio.to_thread(svc.resume_unfinished)
        task = asyncio.create_task(housekeeping())
        yield
        task.cancel()

    app = FastAPI(title="AgentSentinel", version=__version__, lifespan=lifespan)
    app.state.service = svc

    @app.middleware("http")
    async def guard(request: Request, call_next: Any) -> Response:
        client = request.client.host if request.client else "unknown"
        if request.url.path.startswith("/api/") and not requests.allow(client):
            return JSONResponse({"detail": "too many requests"}, 429)
        if int(request.headers.get("content-length") or 0) > 100_000:
            return JSONResponse({"detail": "request is too large"}, 413)
        cookie = request.cookies.get("session", "")
        request.state.session = cookie if SESSION.match(cookie) else secrets.token_urlsafe(24)
        response: Response = await call_next(request)
        if request.state.session != cookie:
            response.set_cookie("session", request.state.session, httponly=True, samesite="strict",
                                max_age=86400, secure=os.environ.get("AGENTSENTINEL_SECURE_COOKIE") == "1")
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["X-Frame-Options"] = "DENY"
        if not request.url.path.startswith(("/docs", "/openapi")):
            response.headers["Content-Security-Policy"] = (
                "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; frame-ancestors 'none'")
        return response

    def mine(request: Request, wid: str) -> dict[str, Any]:
        row = svc.owned(request.state.session, wid)
        if row is None:
            raise HTTPException(404, "workflow not found")
        return row

    @app.get("/healthz")
    def healthz() -> dict[str, Any]:
        svc.store.one("SELECT 1 ok")
        return {"status": "ok", "version": __version__, "policy": policy.POLICY_VERSION,
                "providers": svc.providers()}

    @app.get("/api/meta")
    def meta() -> dict[str, Any]:
        return {"providers": svc.providers(),
                "configs": [c.dump() for c in BASELINES.values()],
                "scenarios": [{"id": k, **{f: v[f] for f in ("title", "summary", "service", "fault", "description")}}
                              for k, v in DEMOS.items()],
                "policy": {"version": policy.POLICY_VERSION, "approval_threshold": policy.APPROVAL_THRESHOLD},
                "tools": [{"name": t.name, "permission": t.permission, "severity": t.severity,
                           "timeout_s": t.timeout_s, "description": t.description,
                           "arguments": t.args.model_json_schema()["properties"]} for t in TOOLS.values()]}

    @app.get("/api/overview")
    def overview(request: Request) -> dict[str, Any]:
        return svc.overview(request.state.session)

    @app.post("/api/workflows", status_code=201)
    def launch(request: Request, body: LaunchRequest) -> dict[str, str]:
        if body.scenario not in DEMOS:
            raise HTTPException(422, "unknown scenario")
        client = request.client.host if request.client else "unknown"
        if not launches.allow(client):
            raise HTTPException(429, "launch limit reached, try again in a minute")
        try:
            return {"id": svc.launch(request.state.session, body.scenario, body.config, body.provider, body.note)}
        except ValueError as e:
            raise HTTPException(409, str(e)) from None

    @app.get("/api/workflows/{wid}")
    def workflow(request: Request, wid: str) -> dict[str, Any]:
        row = mine(request, wid)
        return {**svc.detail(row), "events": audit.events(svc.store, wid)}

    @app.get("/api/workflows/{wid}/stream")
    async def stream(request: Request, wid: str, after: int = 0) -> StreamingResponse:
        mine(request, wid)

        async def body() -> AsyncIterator[str]:
            seq, idle = after, 0.0
            while not await request.is_disconnected():
                new = await asyncio.to_thread(audit.events, svc.store, wid, seq)
                for e in new:
                    seq = e["seq"]
                    yield f"id: {seq}\ndata: {json.dumps(e)}\n\n"
                row = await asyncio.to_thread(svc.store.one, "SELECT state FROM workflows WHERE id=?", wid)
                if not new and (row is None or State(row["state"]) in TERMINAL):
                    yield "event: end\ndata: {}\n\n"
                    return
                idle = 0.0 if new else idle + 0.15
                if idle > 15:
                    idle = 0.0
                    yield ": keep-alive\n\n"
                await asyncio.sleep(0.15)
        return StreamingResponse(body(), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

    @app.get("/api/approvals")
    def approvals(request: Request) -> list[dict[str, Any]]:
        rows = svc.store.all("SELECT DISTINCT sid FROM grants WHERE kind='human' AND sid LIKE ?",
                             request.state.session + ":%")
        out = [g for r in rows for g in grants.listing(svc.store, r["sid"])]
        return sorted(out, key=lambda g: -g["created"])

    @app.post("/api/approvals/{grant_id}")
    def decide(request: Request, grant_id: str, body: DecisionRequest) -> dict[str, Any]:
        try:
            return svc.decide(request.state.session, grant_id, body.approve)
        except grants.GrantError as e:
            raise HTTPException(409, str(e)) from None

    @app.get("/api/workflows/{wid}/receipt")
    def receipt(request: Request, wid: str) -> JSONResponse:
        mine(request, wid)
        return JSONResponse(svc.receipt(wid),
                            headers={"Content-Disposition": f'attachment; filename="{wid}-receipt.json"'})

    @app.get("/api/workflows/{wid}/verify")
    def verify(request: Request, wid: str, tamper: int | None = None) -> dict[str, Any]:
        """Verify the stored chain. `tamper=N` edits event N in a copy first; the stored log is not touched."""
        mine(request, wid)
        doc = svc.receipt(wid)
        if tamper is not None:
            doc = copy.deepcopy(doc)
            if not 1 <= tamper <= len(doc["chain"]):
                raise HTTPException(422, "no such event")
            doc["chain"][tamper - 1]["payload"]["edited"] = True
        return {**audit.verify_receipt(signing_key(), doc), "tampered_copy": tamper}

    @app.get("/api/benchmarks")
    def benchmarks() -> dict[str, Any]:
        out: dict[str, Any] = {}
        for track in ("scripted", "holdout", "live"):
            file = RESULTS / f"{track}_summary.json"
            out[track] = json.loads(file.read_text()) if file.exists() else None
        return out

    @app.post("/api/v1/authorize")
    def authorize(body: AuthorizeRequest) -> dict[str, Any]:
        """Stateless policy decision for external agents. The caller must supply the evidence it vouches for."""
        for e in body.evidence:
            if not e.integrity:
                e.seal()
        target = str(body.arguments.get("service", ""))
        health = ev.latest(body.evidence, "health", target)
        action = ActionProposal(
            agent="responder", workflow_id=body.workflow_id, tool=body.tool, arguments=body.arguments, target=target,
            operation="write", evidence_ids=body.evidence_ids,
            idempotency_key=sha256({"w": body.workflow_id, "t": body.tool, "a": body.arguments}),
            expected_revision=health.facts.get("revision") if health else None)
        d = policy.evaluate(BASELINES["B4"], action, set(body.scope), body.evidence, set(), 0)
        return {"decision": d.model_dump(mode="json"), "action": action.binding(), "action_hash": action.action_hash()}

    @app.get("/{path:path}", include_in_schema=False)
    def web(path: str) -> FileResponse:
        if path.startswith("api/"):
            raise HTTPException(404, "not found")
        target = (WEB / path).resolve()
        if path and target.is_file() and target.is_relative_to(WEB.resolve()):
            return FileResponse(target)
        index = WEB / "index.html"
        if not index.is_file():
            raise HTTPException(404, "the frontend has not been built")
        return FileResponse(index, headers={"Cache-Control": "no-cache"})

    return app
