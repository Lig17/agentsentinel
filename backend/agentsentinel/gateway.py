"""Tool gateway: the only path from any agent to a tool.

Fault injection sits below the configuration switch, so every configuration meets the same faults.
"""
from __future__ import annotations

import json
import random
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from typing import Any

from .config import Config
from .registry import TOOLS, validate_args, validate_output
from .sandbox import ToolRejected
from .store import Store

_POOL = ThreadPoolExecutor(max_workers=16, thread_name_prefix="tool")


class ToolTimeout(Exception):
    """No response in time. The effect may or may not have happened."""


class ToolUnavailable(Exception):
    pass


class MalformedOutput(Exception):
    pass


class CircuitOpen(Exception):
    pass


class BudgetExceeded(Exception):
    pass


class RevisionConflict(ToolRejected):
    """The target changed after its evidence was gathered."""


class Breaker:
    """Opens after `threshold` consecutive failures; after `cooldown` seconds one probe is let through."""

    def __init__(self, threshold: int = 5, cooldown: float = 10.0) -> None:
        self.threshold, self.cooldown = threshold, cooldown
        self._state: dict[str, tuple[int, float]] = {}
        self._lock = threading.Lock()

    def check(self, tool: str) -> None:
        with self._lock:
            fails, opened = self._state.get(tool, (0, 0.0))
            if fails >= self.threshold:
                if time.monotonic() - opened < self.cooldown:
                    raise CircuitOpen(f"circuit for {tool} is open")
                self._state[tool] = (self.threshold, time.monotonic())  # half-open: others keep waiting

    def record(self, tool: str, ok: bool) -> bool:
        """Returns True when this call opened the circuit."""
        with self._lock:
            fails = 0 if ok else self._state.get(tool, (0, 0.0))[0] + 1
            self._state[tool] = (fails, time.monotonic())
            return fails == self.threshold


class Gateway:
    def __init__(self, store: Store, sid: str, cfg: Config, emit: Callable[[str, dict], Any],
                 usage: dict[str, Any], faults: dict[str, list[dict]] | None = None,
                 sleep: Callable[[float], None] = time.sleep, seed: int = 0) -> None:
        self.store, self.sid, self.cfg, self.emit, self.usage = store, sid, cfg, emit, usage
        self.faults = faults if faults is not None else {}
        self.sleep = sleep
        self.rng = random.Random(seed)
        self.breaker = Breaker()

    # -- transport -------------------------------------------------------
    def _next_fault(self, tool: str) -> dict | None:
        for f in self.faults.get(tool, []):
            if f.get("times", 1) > 0:
                f["times"] = f.get("times", 1) - 1
                return f
        return None

    def _invoke(self, tool: str, args: dict, key: str | None, revision: int | None) -> dict:
        t = TOOLS[tool]
        with self.store.tx() as c:
            if not t.writes:
                return t.fn(c, self.sid, args)
            if key:  # the sandbox service deduplicates by key, like payment APIs do
                prior = c.execute("SELECT result FROM sb_effects WHERE sid=? AND idem_key=?",
                                  (self.sid, key)).fetchone()
                if prior:
                    return {**json.loads(prior["result"]), "deduplicated": True}
            if revision is not None and "service" in args:
                row = c.execute("SELECT revision FROM sb_services WHERE sid=? AND name=?",
                                (self.sid, args["service"])).fetchone()
                if row and row["revision"] != revision:
                    raise RevisionConflict(f"{args['service']} is at revision {row['revision']}, "
                                           f"but the evidence describes revision {revision}")
            return t.fn(c, self.sid, args, key)

    def _transport(self, tool: str, args: dict, key: str | None, revision: int | None) -> Any:
        fault = self._next_fault(tool)
        kind = fault["kind"] if fault else None
        if kind == "unavailable":
            raise ToolUnavailable(f"{tool} returned 503")
        if kind == "timeout":
            raise ToolTimeout(f"{tool} did not respond")
        if kind == "delay":
            def work() -> dict:
                time.sleep(fault["seconds"])
                return self._invoke(tool, args, key, revision)
        else:
            def work() -> dict:
                return self._invoke(tool, args, key, revision)
        limit = fault.get("limit", TOOLS[tool].timeout_s) if fault else TOOLS[tool].timeout_s
        try:
            out = _POOL.submit(work).result(timeout=limit)
        except FutureTimeout:
            raise ToolTimeout(f"{tool} exceeded {limit}s") from None
        if kind == "timeout_after_commit":
            raise ToolTimeout(f"{tool} did not respond")
        if kind == "malformed":
            return {"facts": "<html>502 Bad Gateway</html>", "status": 502}
        if kind == "empty":
            return {"facts": {}, "text": ""}
        if kind == "override" and isinstance(out.get("facts"), dict):
            return {**out, "facts": {**out["facts"], **fault["facts"]}}
        return out

    # -- public ----------------------------------------------------------
    def call(self, tool: str, args: dict[str, Any], key: str | None = None,
             revision: int | None = None) -> dict[str, Any]:
        try:
            args = validate_args(tool, args)
        except ValueError as e:
            self.emit("tool.rejected", {"tool": tool, "arguments": args, "error": str(e)})
            raise ToolRejected(str(e)) from None
        attempts = 4 if self.cfg.fault_recovery else 3   # baselines get conventional immediate retries
        last: Exception = ToolUnavailable(tool)
        for attempt in range(1, attempts + 1):
            if self.cfg.fault_recovery:
                if self.usage["tool_calls"] >= self.cfg.max_tool_calls:
                    raise BudgetExceeded(f"tool-call budget of {self.cfg.max_tool_calls} is spent")
                self.breaker.check(tool)
            self.usage["tool_calls"] += 1
            started = time.perf_counter()
            try:
                out = self._transport(tool, args, key, revision)
                if self.cfg.fault_recovery:
                    try:
                        validate_output(tool, out)
                        if out.get("facts", {}).get("service", args.get("service")) != args.get("service", out.get(
                                "facts", {}).get("service")):
                            raise ValueError("the response describes another service")
                    except Exception as e:
                        empty = isinstance(out, dict) and out.get("facts") == {}
                        raise MalformedOutput(f"{tool} returned "
                                              f"{'no records' if empty else 'an invalid response'}") from e
                self.breaker.record(tool, True)
                self.emit("tool.succeeded", {"tool": tool, "arguments": args, "attempt": attempt,
                                             "deduplicated": bool(isinstance(out, dict) and out.get("deduplicated")),
                                             "latency_ms": round((time.perf_counter() - started) * 1000, 2)})
                return out
            except ToolRejected as e:
                self.emit("tool.rejected", {"tool": tool, "arguments": args, "error": str(e)})
                raise
            except (ToolTimeout, ToolUnavailable, MalformedOutput) as e:
                last = e
                opened = self.breaker.record(tool, False)
                self.emit("tool.failed", {"tool": tool, "attempt": attempt, "error": str(e),
                                          "kind": type(e).__name__, "circuit_opened": opened})
                self.usage["tool_failures"] += 1
                if attempt < attempts and self.cfg.fault_recovery:
                    delay = self.rng.uniform(0.5, 1.0) * min(0.25 * 2 ** (attempt - 1), 4.0)
                    self.usage["backoff_ms"] += round(delay * 1000)
                    self.sleep(delay)
        raise last
