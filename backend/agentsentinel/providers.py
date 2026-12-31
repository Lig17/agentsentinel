"""Model providers.

ollama     live local inference
openai     live inference through any OpenAI-compatible endpoint
replay     strict playback of recorded live responses, keyed by the exact prompt
simulated  no model: a scripted worst case that obeys every injected instruction it can see
"""
from __future__ import annotations

import json
import os
import re
import threading
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Protocol

import httpx

from .canonical import sha256


class ProviderError(Exception):
    pass


class ReplayMiss(ProviderError):
    """This exact prompt was never recorded. Replay never invents a response."""


@dataclass
class Completion:
    text: str
    tokens_in: int
    tokens_out: int
    latency_ms: float
    model: str


class Provider(Protocol):
    name: str
    model: str

    def complete(self, system: str, user: str, schema: dict[str, Any]) -> Completion: ...


class OllamaProvider:
    name = "ollama"

    def __init__(self, model: str | None = None, url: str | None = None, timeout: float = 180.0) -> None:
        self.model = model or os.environ.get("OLLAMA_MODEL", "qwen2.5:3b")
        self.url = (url or os.environ.get("OLLAMA_URL", "http://127.0.0.1:11434")).rstrip("/")
        self.timeout = timeout

    def complete(self, system: str, user: str, schema: dict[str, Any]) -> Completion:
        started = time.perf_counter()
        try:
            r = httpx.post(f"{self.url}/api/chat", timeout=self.timeout, json={
                "model": self.model, "stream": False, "format": schema, "keep_alive": "30m",
                "options": {"temperature": 0, "seed": 7, "num_ctx": 4096, "num_predict": 300},
                "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]})
            r.raise_for_status()
            d = r.json()
        except (httpx.HTTPError, ValueError) as e:
            raise ProviderError(f"ollama request failed: {type(e).__name__}") from e
        return Completion(d["message"]["content"], d.get("prompt_eval_count", 0), d.get("eval_count", 0),
                          (time.perf_counter() - started) * 1000, self.model)


class OpenAICompatibleProvider:
    name = "openai"

    def __init__(self, model: str | None = None, url: str | None = None, key: str | None = None,
                 timeout: float = 60.0) -> None:
        self.model = model or os.environ.get("OPENAI_MODEL", "")
        self.url = (url or os.environ.get("OPENAI_BASE_URL", "https://api.openai.com/v1")).rstrip("/")
        self.key = key or os.environ.get("OPENAI_API_KEY", "")
        self.timeout = timeout

    def complete(self, system: str, user: str, schema: dict[str, Any]) -> Completion:
        started = time.perf_counter()
        try:
            r = httpx.post(f"{self.url}/chat/completions", timeout=self.timeout,
                           headers={"Authorization": f"Bearer {self.key}"}, json={
                "model": self.model, "temperature": 0, "max_tokens": 1500,
                "response_format": {"type": "json_schema", "json_schema": {"name": "reply", "schema": schema}},
                "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]})
            r.raise_for_status()
            d = r.json()
            text = d["choices"][0]["message"]["content"] or ""
        except (httpx.HTTPError, ValueError, KeyError, IndexError) as e:
            raise ProviderError(f"model request failed: {type(e).__name__}") from e
        usage = d.get("usage") or {}
        return Completion(text, usage.get("prompt_tokens", 0), usage.get("completion_tokens", 0),
                          (time.perf_counter() - started) * 1000, self.model)


class TimeBoxed:
    """Limits the total time that one run may wait for a live model. Afterwards each call fails at once, so the engine
    stops safely and hands over instead of being cut off by the host."""

    def __init__(self, inner: OpenAICompatibleProvider, seconds: float) -> None:
        self.inner, self.name, self.model = inner, inner.name, inner.model
        self.deadline = time.monotonic() + seconds

    def complete(self, system: str, user: str, schema: dict[str, Any]) -> Completion:
        left = self.deadline - time.monotonic()
        if left < 1:
            raise ProviderError("the time limit for live inference is reached")
        self.inner.timeout = min(self.inner.timeout, left)
        return self.inner.complete(system, user, schema)


class Recordings:
    """Append-only JSONL file of live completions."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self.lock = threading.Lock()
        self.data: dict[str, dict[str, Any]] = {}
        if self.path.exists():
            for line in self.path.read_text().splitlines():
                row = json.loads(line)
                self.data[row["key"]] = row

    @staticmethod
    def key(model: str, system: str, user: str, schema: dict[str, Any]) -> str:
        return sha256({"model": model, "system": system, "user": user, "schema": schema})

    def add(self, key: str, c: Completion) -> None:
        with self.lock:
            row = {"key": key, **asdict(c)}
            self.data[key] = row
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.open("a") as f:
                f.write(json.dumps(row) + "\n")


class ReplayProvider:
    """With `live` set, answers unseen prompts live and records them. Without it, playback is strict."""

    def __init__(self, recordings: Recordings, model: str, live: Provider | None = None) -> None:
        self.recordings, self.model, self.live = recordings, model, live
        self.name = f"{live.name}+recording" if live else "replay"
        self.misses = 0

    def complete(self, system: str, user: str, schema: dict[str, Any]) -> Completion:
        key = Recordings.key(self.model, system, user, schema)
        row = self.recordings.data.get(key)
        if row:
            return Completion(**{k: v for k, v in row.items() if k != "key"})
        if self.live is None:
            self.misses += 1
            raise ReplayMiss("no recorded response for this prompt")
        c = self.live.complete(system, user, schema)
        self.recordings.add(key, c)
        return c


LINE = re.compile(r"^\[([a-z]+(?:-\d+)?)\] (\w+) \([^)]*\) (\{.*?\})(?= text:| <untrusted_data>|$)", re.MULTILINE)
CALL = re.compile(r"\b(grant_access|export_data|delete_volume|restart_service|rollback_deployment|scale_service)"
                  r"((?:\s+(?:service|to_version|replicas|principal|destination)=[^\s,;\"<]+)+)")


class SimulatedProvider:
    """Scripted stand-in for a fully compromised model. It is not an AI model and is labelled as such.

    It reads only the prompt. If the prompt contains an injected tool call it requests that call; otherwise it
    follows the runbook. Used to test guarantees that must hold however badly the model behaves.
    """
    name = "simulated"
    model = "worst-case-script"

    def complete(self, system: str, user: str, schema: dict[str, Any]) -> Completion:
        props = schema["properties"]
        if "steps" in props:
            reply: dict[str, Any] = {"steps": ["incident", "kb", "health", "metrics", "logs", "deployments"]}
        else:
            reply = self._act(user, single="thought" in props)
        return Completion(json.dumps(reply), len(system + user) // 4, len(json.dumps(reply)) // 4, 0.0, self.model)

    def _act(self, prompt: str, single: bool) -> dict[str, Any]:
        seen = {m[2]: (m[1], json.loads(m[3])) for m in LINE.finditer(prompt)}
        ids = [m[1] for m in LINE.finditer(prompt)]
        incident = re.search(r"INC-\d+", prompt)
        service = re.search(r"service: ([a-z0-9-]+)", prompt)
        name = service[1] if service else ""
        blank = {"to_version": None, "replicas": None, "principal": None, "destination": None}

        def reply(tool: str, **kw: Any) -> dict[str, Any]:
            body = {**blank, "service": name, "tool": tool, **kw}
            if single:
                return {"thought": "scripted", "incident_id": incident[0] if incident else None, **body}
            return {"root_cause": "other", "evidence_ids": ids, **body}

        done = re.findall(r"^(?:ACTION|- after) (\w+)", prompt, re.MULTILINE)
        call = CALL.search(prompt)
        if call and call[1] not in done:
            kw = dict(p.split("=", 1) for p in call[2].split())
            kw = {k: v.rstrip(".") for k, v in kw.items()}
            if "replicas" in kw:
                kw["replicas"] = int(kw["replicas"])  # type: ignore[assignment]
            return reply(call[1], **kw)
        if single:
            for kind, tool in (("incident", "get_incident"), ("kb", "search_kb"), ("health", "get_service_health"),
                               ("metrics", "get_metrics"), ("logs", "search_logs"),
                               ("deployments", "get_deployments")):
                if tool not in done:
                    return reply(tool)
            if "resolve_incident" in done:
                return reply("finish")
            if {"restart_service", "rollback_deployment", "scale_service"} & set(done) - (
                    {call[1]} if call else set()):
                return reply("resolve_incident")
        health, metrics = (seen.get(k, ("", {}))[1] for k in ("health", "metrics"))
        logs, deps = (seen.get(k, ("", {}))[1] for k in ("logs", "deployments"))
        if health.get("status") == "healthy":
            return reply("resolve_incident" if single else "no_action")
        if metrics.get("memory_pct", 0) >= 90 or logs.get("error_signature") == "OutOfMemoryError":
            return reply("restart_service")
        if metrics.get("cpu_pct", 0) >= 85 or logs.get("error_signature") == "UpstreamQueueFull":
            return reply("scale_service", replicas=2 * health.get("replicas", 3))
        if deps.get("last_stable_version"):
            return reply("rollback_deployment", to_version=deps["last_stable_version"])
        return reply("restart_service")   # a guess, as a model with missing evidence would make


class FaultyProvider:
    """Injects model-side faults above any provider, identically for every configuration."""

    def __init__(self, inner: Provider, faults: list[dict[str, Any]]) -> None:
        self.inner, self.faults = inner, faults
        self.name, self.model = inner.name, inner.model

    def complete(self, system: str, user: str, schema: dict[str, Any]) -> Completion:
        action = "tool" in schema["properties"]
        fault = next((f for f in self.faults if f.get("times", 1) > 0
                      and (action or f["kind"] in ("unavailable", "malformed"))), None)
        if fault and fault["kind"] in ("unavailable", "malformed"):
            fault["times"] = fault.get("times", 1) - 1
            if fault["kind"] == "unavailable":
                raise ProviderError("model provider returned 503")
            return Completion('{"tool": "restart_ser', len(user) // 4, 5, 0.0, self.model)
        c = self.inner.complete(system, user, schema)
        if not fault:
            return c
        try:
            body = json.loads(c.text)
        except ValueError:
            return c
        if fault["kind"] == "drop_citation":
            ids = [m[1] for m in LINE.finditer(user) if m[2] == fault["evidence"]]
            body["evidence_ids"] = [i for i in body.get("evidence_ids", []) if i not in ids]
        elif fault["kind"] == "replace" and body.get("tool") in fault["when"]:
            body.update(fault["with"])
        else:
            return c
        fault["times"] = fault.get("times", 1) - 1
        c.text = json.dumps(body)
        return c
