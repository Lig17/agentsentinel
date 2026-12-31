"""Kill a persistent local server with SIGKILL while it works, restart it, and check every workflow.

This tests a normal server with a database file. It says nothing about the Vercel deployment, where an interrupted run is
lost. Usage, from the repository root: python scripts/restart_test.py   Writes benchmarks/results/restart.json.
"""
from __future__ import annotations

import collections
import json
import os
import signal
import sqlite3
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
URL = "http://127.0.0.1:8130"
KILLS = 10


def start(env: dict[str, str]) -> subprocess.Popen:
    p = subprocess.Popen([sys.executable, "-m", "uvicorn", "--factory", "agentsentinel.api:create_app", "--port", "8130",
                          "--log-level", "warning"], env=env)
    for _ in range(100):
        try:
            httpx.get(f"{URL}/healthz")
            return p
        except httpx.HTTPError:
            time.sleep(0.1)
    raise SystemExit("the server did not start")


def main() -> None:
    with tempfile.TemporaryDirectory() as folder:
        db = f"{folder}/restart.db"
        env = {**os.environ, "AGENTSENTINEL_DB": db, "AGENTSENTINEL_SECRET": "restart-test", "PYTHONPATH": str(ROOT / "backend"),
               "AGENTSENTINEL_LAUNCHES_PER_MINUTE": "1000", "AGENTSENTINEL_SNAPSHOTS": ""}
        server, ids, interrupted = start(env), [], 0
        client = httpx.Client(base_url=URL, timeout=20)
        for n in range(KILLS):
            for scenario in ("recovery", "clean", "document", "recovery"):
                r = client.post("/api/workflows", json={"scenario": scenario, "config": "B4", "provider": "simulated"})
                ids.append(r.json()["id"])
            time.sleep(0.05 + 0.09 * n)     # a different moment each time
            server.send_signal(signal.SIGKILL)
            server.wait()
            with sqlite3.connect(db) as c:
                interrupted += c.execute("SELECT COUNT(*) FROM workflows WHERE state NOT IN "
                                         "('COMPLETED','ESCALATED','FAILED')").fetchone()[0]
            server = start(env)
        time.sleep(6)
        runs = [client.get(f"/api/workflows/{w}").json() for w in ids]
        out = {
            "note": "Local persistent server with a database file. Scripted model. Not the Vercel deployment.",
            "kills": KILLS, "workflows": len(ids), "interrupted": interrupted,
            "resumed_after_restart": sum(any(e["type"] == "workflow.resumed" and e["payload"].get("cause") for e in d["events"])
                                         for d in runs),
            "states": dict(collections.Counter(d["state"] for d in runs)),
            "exactly_one_effect": sum(sum(e["tool"] not in ("create_ticket", "resolve_incident")
                                          for e in d["sandbox"]["effects"]) == 1 for d in runs),
            "chains_valid": sum(client.get(f"/api/workflows/{w}/verify").json()["valid"] for w in ids),
            "measured_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
        server.terminate()
        server.wait()
    (ROOT / "benchmarks" / "results" / "restart.json").write_text(json.dumps(out, indent=1) + "\n")
    print(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
