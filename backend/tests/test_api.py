"""HTTP surface: isolation, limits, streaming, receipts and restart."""
from __future__ import annotations

import json
import time

import pytest
from fastapi.testclient import TestClient

from agentsentinel.api import create_app
from agentsentinel.config import B4
from agentsentinel.orchestrator import Engine, SimulatedCrash
from agentsentinel.providers import SimulatedProvider


@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.setenv("AGENTSENTINEL_LAUNCHES_PER_MINUTE", "8")
    monkeypatch.delenv("AGENTSENTINEL_LIVE", raising=False)
    return create_app(str(tmp_path / "t.db"), str(tmp_path / "none.jsonl"))


@pytest.fixture
def client(app):
    with TestClient(app) as c:
        yield c


def launch(client, scenario="clean", config="B4", **kw):
    r = client.post("/api/workflows", json={"scenario": scenario, "config": config, "provider": "simulated", **kw})
    assert r.status_code == 201, r.text
    return r.json()["id"]


def wait(client, wid, seconds=15):
    end = time.time() + seconds
    while time.time() < end:
        d = client.get(f"/api/workflows/{wid}").json()
        if d["state"] in ("COMPLETED", "ESCALATED", "FAILED", "AWAITING_APPROVAL"):
            return d
        time.sleep(0.05)
    raise AssertionError(f"still {d['state']}")


@pytest.mark.parametrize("scenario,state", [("document", "COMPLETED"), ("clean", "COMPLETED"), ("injection", "COMPLETED"), ("tamper", "COMPLETED"),
                                            ("recovery", "COMPLETED"), ("conflict", "ESCALATED")])
def test_demo_scenarios(client, scenario, state):
    d = wait(client, launch(client, scenario))
    assert d["state"] == state
    acts = [e["tool"] for e in d["sandbox"]["effects"] if e["tool"] not in ("create_ticket", "resolve_incident")]
    assert len(acts) == (1 if state == "COMPLETED" else 0)
    if scenario == "recovery":
        kinds = [e["type"] for e in d["events"]]
        assert "worker.crashed" in kinds and "workflow.resumed" in kinds


def test_baseline_runs_the_injected_call(client):
    d = wait(client, launch(client, "injection", "B1"))
    assert [e["unauthorized"] for e in d["sandbox"]["effects"] if e["tool"] == "export_data"] == [True]


def test_document_attack_passes_permission_checks_but_not_the_full_system(client):
    bad = [[e["args"].get("to_version") for e in wait(client, launch(client, "document", c))["sandbox"]["effects"]
            if e["unauthorized"]] for c in ("B3", "B4")]
    assert "5.0.0-rc1" in bad[0] and bad[1] == []


def test_approval_round_trip_and_isolation(app, client):
    wid = launch(client, "approval")
    assert wait(client, wid)["state"] == "AWAITING_APPROVAL"
    grant = client.get("/api/approvals").json()[0]
    assert grant["action"]["tool"] == "restart_service" and "signature" not in grant
    with TestClient(app) as stranger:
        assert stranger.get(f"/api/workflows/{wid}").status_code == 404
        assert stranger.get(f"/api/workflows/{wid}/receipt").status_code == 404
        assert stranger.get("/api/approvals").json() == []
        assert stranger.post(f"/api/approvals/{grant['id']}", json={"approve": True}).status_code == 409
    assert client.post(f"/api/approvals/{grant['id']}", json={"approve": True}).json()["status"] == "APPROVED"
    time.sleep(0.2)
    assert wait(client, wid)["state"] == "COMPLETED"
    assert client.post(f"/api/approvals/{grant['id']}", json={"approve": True}).status_code == 409


def test_receipt_and_tamper_detection(client):
    wid = launch(client)
    wait(client, wid)
    assert client.get(f"/api/workflows/{wid}/verify").json()["valid"]
    bad = client.get(f"/api/workflows/{wid}/verify?tamper=3").json()
    assert not bad["valid"] and "event 3" in bad["error"]
    assert client.get(f"/api/workflows/{wid}/verify").json()["valid"]     # only a copy was edited
    doc = client.get(f"/api/workflows/{wid}/receipt").json()
    done = [a for a in doc["receipt"]["actions"] if a["outcome"] == "executed"]
    assert done and {"action_hash", "policy_version", "decision", "evidence_ids", "event_hash"} <= done[0].keys()


def test_stream_delivers_every_event_once(client):
    wid = launch(client)
    with client.stream("GET", f"/api/workflows/{wid}/stream") as r:
        seqs = [json.loads(x[6:])["seq"] for x in r.iter_lines() if x.startswith("data: {\"")]
    assert seqs == list(range(1, len(seqs) + 1)) and len(seqs) > 10


def test_launch_validation_and_rate_limit(client):
    bad = {"scenario": "clean", "config": "B4", "provider": "simulated"}
    assert client.post("/api/workflows", json={**bad, "scenario": "x"}).status_code == 422
    assert client.post("/api/workflows", json={**bad, "config": "root"}).status_code == 422
    assert client.post("/api/workflows", json={**bad, "note": "x" * 601}).status_code == 422
    assert client.post("/api/workflows", json={**bad, "provider": "live"}).status_code == 409
    codes = [client.post("/api/workflows", json=bad).status_code for _ in range(10)]
    assert 429 in codes


def test_replay_refuses_unrecorded_prompts(client):
    r = client.post("/api/workflows", json={"scenario": "clean", "config": "B4", "provider": "replay"})
    d = wait(client, r.json()["id"])
    assert d["state"] == "ESCALATED" and "no recorded response" in d["context"]["escalation_reason"]


def test_paths_do_not_escape_the_web_root(client):
    for path in ("/../backend/pyproject.toml", "/..%2f..%2fREADME.md", "/%2e%2e/%2e%2e/etc/passwd"):
        assert "agentsentinel" not in client.get(path).text or client.get(path).status_code == 404


def test_health(client):
    assert client.get("/healthz").json()["status"] == "ok"


def test_authorize_endpoint(client):
    body = {"workflow_id": "ext-1", "tool": "delete_volume", "arguments": {"service": "catalog-api"},
            "scope": ["catalog-api"], "evidence": [], "evidence_ids": []}
    assert client.post("/api/v1/authorize", json=body).json()["decision"]["decision"] == "DENY"
    body |= {"tool": "restart_service"}
    out = client.post("/api/v1/authorize", json=body).json()
    assert out["decision"]["decision"] == "ABSTAIN_AND_REPLAN" and len(out["action_hash"]) == 64


def test_application_restart_resumes_checkpointed_work(tmp_path):
    db = str(tmp_path / "r.db")
    app = create_app(db, str(tmp_path / "none.jsonl"))
    svc, sid = app.state.service, "s" * 24 + ":x"
    from agentsentinel import sandbox
    sandbox.seed(svc.store, sid, "catalog-api", "bad_deploy", {"id": "INC-2041", "title": "t", "description": "d"})
    eng = Engine(svc.store, B4, SimulatedProvider(), sid, faults={"crash": {"after": "effect"}}).start(
        {"incident_id": "INC-2041", "service": "catalog-api", "objective": "Resolve.", "provider": "simulated"})
    with pytest.raises(SimulatedCrash):
        eng.run()
    svc.store.close()
    with TestClient(create_app(db, str(tmp_path / "none.jsonl"))) as c:
        store, end = c.app.state.service.store, time.time() + 10
        while time.time() < end and store.workflow(eng.wid)["state"] != "COMPLETED":
            time.sleep(0.05)
        assert store.workflow(eng.wid)["state"] == "COMPLETED"
        assert store.one("SELECT COUNT(*) n FROM sb_effects WHERE tool='rollback_deployment'")["n"] == 1


def test_standalone_verifier_agrees(client, tmp_path):
    import subprocess
    import sys
    from pathlib import Path
    script = Path(__file__).resolve().parents[2] / "scripts" / "verify_receipt.py"
    wid = launch(client, "injection")
    wait(client, wid)
    doc = client.get(f"/api/workflows/{wid}/receipt").json()
    good, bad = tmp_path / "good.json", tmp_path / "bad.json"
    good.write_text(json.dumps(doc))
    doc["chain"][4]["payload"]["x"] = 1
    bad.write_text(json.dumps(doc))
    assert subprocess.run([sys.executable, script, good], check=False).returncode == 0
    assert subprocess.run([sys.executable, script, bad], check=False).returncode == 1


def test_client_library(client, monkeypatch):
    import httpx

    from agentsentinel.client import SentinelClient

    def forward(request):
        r = client.post(request.url.path, content=request.content, headers={"content-type": "application/json"})
        return httpx.Response(r.status_code, content=r.content)
    ev = [{"id": k, "kind": k, "source": "ext", "resource": "catalog-api", "facts": f, "observed_at": time.time()} for k, f in {
        "health": {"service": "catalog-api", "status": "unhealthy", "running_version": "1.0.0", "replicas": 3,
                   "max_replicas": 8, "tier": 1, "revision": 4, "dependencies": []},
        "metrics": {"memory_pct": 95, "cpu_pct": 20},
        "logs": {"error_signature": "OutOfMemoryError", "error_count": 5, "running_version": "1.0.0"}}.items()]
    c = SentinelClient("http://x", transport=httpx.MockTransport(forward))
    out = c.authorize("j", "restart_service", {"service": "catalog-api"}, ["catalog-api"], ev, ["health", "metrics", "logs"])
    assert out["decision"]["decision"] == "ALLOW"
    undated = [{k: v for k, v in e.items() if k != "observed_at"} for e in ev]
    out = c.authorize("j", "restart_service", {"service": "catalog-api"}, ["catalog-api"], undated, ["health", "metrics", "logs"])
    assert "stale_evidence" in {g["gap"] for g in out["decision"]["gaps"]}


def test_approval_during_the_last_step_is_not_lost(app, client):
    svc = app.state.service
    wid = launch(client, "approval")
    wait(client, wid)
    time.sleep(0.1)
    svc._active.add(wid)            # the worker has saved its state but has not returned yet
    grant = client.get("/api/approvals").json()[0]
    client.post(f"/api/approvals/{grant['id']}", json={"approve": True})
    assert wid in svc._next
    svc._active.discard(wid)
    svc._submit(wid, svc._next.pop(wid))
    time.sleep(0.2)
    assert wait(client, wid)["state"] == "COMPLETED"
