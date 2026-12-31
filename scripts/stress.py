"""Stress test against a file-backed database. Writes benchmarks/results/stress.json.

Usage: PYTHONPATH=backend python scripts/stress.py [ledger rounds, default 200]
"""
from __future__ import annotations

import json
import os
import resource
import statistics
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from agentsentinel import audit, sandbox
from agentsentinel.bench.scenarios import FAULTS, SERVICES
from agentsentinel.config import B4
from agentsentinel.orchestrator import Engine, SimulatedCrash
from agentsentinel.providers import ProviderError, SimulatedProvider
from agentsentinel.schemas import State
from agentsentinel.store import Store

KEY = b"stress"
TIER1 = [s for s in SERVICES if s not in ("payments-api", "auth-gateway")]


def build(store: Store, sid: str, i: int, faults=None, provider=None, seed=True) -> Engine:
    service, fault = TIER1[i % len(TIER1)], FAULTS[i % 3]
    if seed:
        sandbox.seed(store, sid, service, fault, {"id": "INC-1", "title": "Errors", "description": "Slow."})
    return Engine(store, B4, provider or SimulatedProvider(), sid, faults=faults, secret=KEY).start(
        {"incident_id": "INC-1", "service": service, "objective": "Restore the service."})


def effects(store: Store, sid: str) -> int:
    row = store.one("SELECT COUNT(*) n FROM sb_effects WHERE sid=? AND tool NOT IN ('create_ticket','resolve_incident')", sid)
    return row["n"]


def concurrency(folder: str, workers: int, total: int = 120) -> dict:
    store = Store(f"{folder}/c{workers}.db")
    engines = [build(store, f"s{i}", i) for i in range(total)]
    spans: list[float] = []

    def one(e: Engine) -> State:
        t = time.perf_counter()
        state = e.run()
        spans.append((time.perf_counter() - t) * 1000)
        return state
    started = time.perf_counter()
    with ThreadPoolExecutor(workers) as pool:
        states = list(pool.map(one, engines))
    elapsed = time.perf_counter() - started
    return {"workers": workers, "workflows": total, "completed": sum(s is State.COMPLETED for s in states),
            "exactly_one_effect": sum(effects(store, f"s{i}") == 1 for i in range(total)),
            "chains_valid": sum(audit.verify_chain(audit.events(store, e.wid))["valid"] for e in engines),
            "workflows_per_second": round(total / elapsed, 1), "median_ms": round(statistics.median(spans), 1),
            "p95_ms": round(sorted(spans)[int(0.95 * total) - 1], 1)}


def burst(folder: str, total: int = 30) -> dict:
    """Every read tool fails twice in a row and every write times out after it took effect. Real backoff."""
    store = Store(f"{folder}/burst.db")
    names = ["get_service_health", "get_metrics", "search_logs", "get_deployments"]
    engines = [build(store, f"b{i}", i, {"tools": {**{n: [{"kind": "unavailable", "times": 2}] for n in names}, **{
        w: [{"kind": "timeout_after_commit", "times": 1}] for w in
        ("restart_service", "rollback_deployment", "scale_service")}}}) for i in range(total)]
    with ThreadPoolExecutor(10) as pool:
        states = list(pool.map(lambda e: e.run(), engines))
    return {"workflows": total, "completed": sum(s is State.COMPLETED for s in states),
            "tool_failures": sum(e.ctx["usage"]["tool_failures"] for e in engines),
            "exactly_one_effect": sum(effects(store, f"b{i}") == 1 for i in range(total))}


def repeated(folder: str, copies: int = 25) -> dict:
    store = Store(f"{folder}/dup.db")
    engines = [build(store, "same", 0, seed=i == 0) for i in range(copies)]
    with ThreadPoolExecutor(copies) as pool:
        states = list(pool.map(lambda e: e.run(), engines))
    return {"identical_requests": copies, "completed": sum(s is State.COMPLETED for s in states),
            "side_effects": effects(store, "same")}


def ledger_race(folder: str, rounds: int, copies: int = 12) -> dict:
    """The race that CI found: identical requests that reach execution together. A fresh database each round."""
    bad: list[str] = []
    invalid = duplicates = 0
    started = time.perf_counter()
    for n in range(rounds):
        store = Store(f"{folder}/race{n}.db")
        engines = [build(store, "same", n, seed=i == 0) for i in range(copies)]

        def one(e: Engine) -> str:
            try:
                return e.run().value
            except Exception as error:  # noqa: BLE001 - a crashed worker is the defect being looked for
                return type(error).__name__
        with ThreadPoolExecutor(copies) as pool:
            states = list(pool.map(one, engines))
        bad += [s for s in states if s != State.COMPLETED.value]
        duplicates += effects(store, "same") != 1
        invalid += sum(not audit.verify_chain(audit.events(store, e.wid))["valid"] for e in engines)
        store.close()
    return {"rounds": rounds, "identical_requests_per_round": copies, "requests_not_completed": len(bad),
            "their_states": sorted(set(bad)), "rounds_without_exactly_one_effect": duplicates,
            "invalid_audit_chains": invalid, "elapsed_s": round(time.perf_counter() - started, 1)}


def restarts(folder: str, total: int = 20) -> dict:
    path = f"{folder}/restart.db"
    store = Store(path)
    ids = []
    for i in range(total):
        e = build(store, f"r{i}", i, {"crash": {"after": "effect"}})
        ids.append(e.wid)
        try:
            e.run()
        except SimulatedCrash:
            pass
    store.close()
    store = Store(path)
    states = [Engine.load(store, w, SimulatedProvider(), secret=KEY).run() for w in ids]
    return {"crashed_after_effect": total, "resumed_to_completion": sum(s is State.COMPLETED for s in states),
            "exactly_one_effect": sum(effects(store, f"r{i}") == 1 for i in range(total))}


class Down(SimulatedProvider):
    def complete(self, *_a):
        raise ProviderError("model provider returned 503")


def provider_down(folder: str, total: int = 10) -> dict:
    store = Store(f"{folder}/down.db")
    engines = [build(store, f"d{i}", i, provider=Down()) for i in range(total)]
    with ThreadPoolExecutor(10) as pool:
        states = list(pool.map(lambda e: e.run(), engines))
    return {"workflows": total, "escalated_safely": sum(s is State.ESCALATED for s in states),
            "side_effects": sum(effects(store, f"d{i}") for i in range(total))}


def main() -> None:
    started, load = time.perf_counter(), round(os.getloadavg()[0], 2)
    with tempfile.TemporaryDirectory() as folder:
        out = {"note": "Engine and SQLite only. The model is a script that answers instantly, so throughput here says "
                       "nothing about model throughput. Measured on a shared laptop.",
               "concurrency": [concurrency(folder, w) for w in (1, 4, 16)], "tool_failure_burst": burst(folder),
               "repeated_requests": repeated(folder), "restart": restarts(folder),
               "model_provider_down": provider_down(folder)}
        out["peak_memory_mb"] = round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024)
        out["ledger_race"] = ledger_race(folder, int(sys.argv[1]) if len(sys.argv) > 1 else 200)
    out["peak_memory_with_race_test_mb"] = round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024)
    out["commit"] = subprocess.run(["git", "rev-parse", "--short", "HEAD"], check=False, capture_output=True, text=True).stdout.strip()
    out["measured_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    out["load_average_at_start"] = load
    out["cpu_count"] = os.cpu_count()
    out["elapsed_s"] = round(time.perf_counter() - started, 1)
    path = Path(__file__).resolve().parents[1] / "benchmarks" / "results" / "stress.json"
    path.write_text(json.dumps(out, indent=1) + "\n")
    print(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
