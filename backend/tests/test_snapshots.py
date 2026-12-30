"""Hosting on instances that share nothing but the snapshot store."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from agentsentinel.api import create_app
from agentsentinel.snapshots import MemorySnapshots


@pytest.fixture
def pair(tmp_path, monkeypatch):
    monkeypatch.setenv("AGENTSENTINEL_SECRET", "shared")
    remote = MemorySnapshots()
    apps = [create_app(str(tmp_path / f"{i}.db"), str(tmp_path / "none.jsonl"), remote) for i in (1, 2)]
    with TestClient(apps[0]) as a, TestClient(apps[1]) as b:
        yield a, b, remote


def follow(src, dst):
    """The same browser, routed to another instance."""
    dst.cookies.clear()
    for k, v in src.cookies.items():
        dst.cookies.set(k, v)


def launch(c, scenario="clean"):
    return c.post("/api/workflows", json={"scenario": scenario, "config": "B4", "provider": "simulated"})


def test_work_is_finished_and_visible_on_another_instance(pair):
    a, b, _ = pair
    wid = launch(a, "recovery").json()["id"]
    follow(a, b)
    d = b.get(f"/api/workflows/{wid}").json()
    assert d["state"] == "COMPLETED" and any(e["type"] == "workflow.resumed" for e in d["events"])
    assert b.get(f"/api/workflows/{wid}/verify").json()["valid"]
    with b.stream("GET", f"/api/workflows/{wid}/stream") as r:
        assert sum(x.startswith("id: ") for x in r.iter_lines()) == len(d["events"])


def test_approval_on_another_instance_and_no_replay_from_old_state(pair):
    a, b, remote = pair
    wid = launch(a, "approval").json()["id"]
    follow(a, b)
    old = dict(b.cookies.items())
    grant = b.get("/api/approvals").json()[0]["id"]
    assert b.post(f"/api/approvals/{grant}", json={"approve": True}).status_code == 200
    assert b.get(f"/api/workflows/{wid}").json()["state"] == "COMPLETED"
    # Instance A still holds the state from before the approval, and the browser presents its old cookies.
    a.cookies.clear()
    for k, v in old.items():
        a.cookies.set(k, v)
    before = dict(remote.data)
    assert a.post(f"/api/approvals/{grant}", json={"approve": True}).status_code == 409
    assert remote.data == before
    again = a.post(f"/api/approvals/{grant}", json={"approve": True})     # moved forward to the real state
    assert again.status_code == 409 and "already" in again.json()["detail"]
    effects = a.get(f"/api/workflows/{wid}").json()["sandbox"]["effects"]
    assert [e["tool"] for e in effects].count("restart_service") == 1


def test_sessions_stay_separate(pair):
    a, b, _ = pair
    wid = launch(a).json()["id"]
    assert b.get(f"/api/workflows/{wid}").status_code == 404
    assert b.get("/api/overview").json()["workflows"] == []


def test_failed_save_is_not_reported_as_success(pair, monkeypatch):
    a, _, remote = pair

    def broken(*_a):
        raise RuntimeError("store is down")
    monkeypatch.setattr(remote, "write", broken)
    assert launch(a).status_code == 503


def test_unknown_revision_expires_the_session(pair):
    a, _, _ = pair
    launch(a)
    session = a.cookies["session"]
    a.cookies.clear()
    a.cookies.set("session", session)
    a.cookies.set("rev", "999")
    assert a.get("/api/overview").status_code == 410
