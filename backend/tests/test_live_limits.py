"""Hosted live inference: off without a key, limited in runs and time, and never silently replaced."""
from __future__ import annotations

import json

import httpx
import pytest
from fastapi.testclient import TestClient
from test_api import wait

from agentsentinel import providers
from agentsentinel.api import create_app
from agentsentinel.providers import OpenAICompatibleProvider, ProviderError, SimulatedProvider, TimeBoxed
from agentsentinel.snapshots import DailyBudget, MemorySnapshots

KEY = "test-key-that-must-not-leak"


@pytest.fixture
def hosted(monkeypatch):
    """A hosted endpoint played by the script. Returns the list of request bodies it received."""
    seen: list[dict] = []

    def post(url, **kw):
        assert kw["headers"]["Authorization"] == f"Bearer {KEY}"
        body = kw["json"]
        seen.append(body)
        system, user = (m["content"] for m in body["messages"])
        text = SimulatedProvider().complete(system, user, body["response_format"]["json_schema"]["schema"]).text
        return httpx.Response(200, json={"choices": [{"message": {"content": text}}]}, request=httpx.Request("POST", url))
    monkeypatch.setattr(providers.httpx, "post", post)
    for k, v in {"AGENTSENTINEL_LIVE": "openai", "OPENAI_API_KEY": KEY, "OPENAI_MODEL": "some-model",
                 "OPENAI_BASE_URL": "https://provider.example/v1"}.items():
        monkeypatch.setenv(k, v)
    return seen


def run(c):
    return c.post("/api/workflows", json={"scenario": "clean", "provider": "live"})


def test_live_run_names_its_model_and_hides_the_key(hosted, tmp_path):
    with TestClient(create_app(str(tmp_path / "t.db"), str(tmp_path / "none.jsonl"))) as c:
        d = wait(c, run(c).json()["id"])
        assert d["state"] == "COMPLETED" and d["provider"] == "live"
        assert {e["payload"]["model"] for e in d["events"] if e["type"] == "model.completed"} == {"some-model"}
        assert all(b["max_tokens"] <= 1500 for b in hosted)
        assert KEY not in json.dumps(d) + c.get("/api/meta").text + c.get("/healthz").text


def test_off_without_a_key(hosted, monkeypatch, tmp_path):
    monkeypatch.setenv("OPENAI_API_KEY", "")
    with TestClient(create_app(str(tmp_path / "t.db"), str(tmp_path / "none.jsonl"))) as c:
        assert not c.get("/api/meta").json()["providers"][0]["available"]
        assert run(c).status_code == 409 and hosted == []


def test_daily_and_visitor_limits(hosted, monkeypatch, tmp_path):
    monkeypatch.setenv("AGENTSENTINEL_LIVE_PER_DAY", "2")
    monkeypatch.setenv("AGENTSENTINEL_LIVE_PER_10_MINUTES", "3")
    with TestClient(create_app(str(tmp_path / "t.db"), str(tmp_path / "none.jsonl"))) as c:
        codes = [run(c) for _ in range(4)]
        assert [r.status_code for r in codes] == [201, 201, 409, 429]
        assert [wait(c, r.json()["id"])["state"] for r in codes[:2]] == ["COMPLETED"] * 2
        assert all("replay still works" in r.json()["detail"] for r in codes[2:])
        assert c.post("/api/workflows", json={"scenario": "clean", "provider": "simulated"}).status_code == 201


def test_budget_is_shared_between_instances_and_fails_closed():
    remote = MemorySnapshots()
    a, b = DailyBudget(3, remote), DailyBudget(3, remote)
    assert [x.claim() for x in (a, b, a, b, a)] == [True, True, True, False, False]

    class Broken(MemorySnapshots):
        def write(self, *_a):
            raise RuntimeError("store is down")
    with pytest.raises(RuntimeError):
        DailyBudget(3, Broken()).claim()


def test_uncounted_use_is_refused(hosted, tmp_path):
    app = create_app(str(tmp_path / "t.db"), str(tmp_path / "none.jsonl"))

    def broken():
        raise RuntimeError("store is down")
    app.state.service.claim_live = broken
    with TestClient(app) as c:
        r = run(c)
        assert r.status_code == 409 and "replay still works" in r.json()["detail"] and hosted == []


def test_time_limit_stops_safely(hosted):
    p = TimeBoxed(OpenAICompatibleProvider(), 0)
    with pytest.raises(ProviderError, match="time limit"):
        p.complete("s", "u", {"properties": {"steps": {}}})
    assert hosted == []
