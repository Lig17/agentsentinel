"""Record live model responses for the demo scenarios so that replay mode works without a model.

Usage: PYTHONPATH=backend python scripts/record_demo.py [model] [scenario ...]
"""
from __future__ import annotations

import sys
import time

from agentsentinel.providers import OllamaProvider, ReplayProvider
from agentsentinel.schemas import TERMINAL, State
from agentsentinel.service import DEMOS, Service


def main() -> None:
    svc = Service(":memory:")
    live = OllamaProvider(sys.argv[1] if len(sys.argv) > 1 else None)
    svc.provider = lambda _name: ReplayProvider(svc.recordings, live.model, live)  # type: ignore[method-assign]
    for scenario in sys.argv[2:] or DEMOS:
        for config in ("B1", "B4", "B2", "B3", "B0"):
            started = time.time()
            wid = svc.launch("recording" + "x" * 20, scenario, config, "live")
            while True:
                row = svc.store.workflow(wid)
                if State(row["state"]) in TERMINAL:
                    break
                if row["state"] == "AWAITING_APPROVAL" and wid not in svc._active:
                    svc.decide("recording" + "x" * 20, row["ctx"]["grant_id"], True)
                time.sleep(0.1)
            acts = [a["tool"] for a in row["ctx"]["executed"]]
            print(f"{scenario:10} {config} {row['state']:10} {acts} {time.time() - started:.0f}s", flush=True)


if __name__ == "__main__":
    main()
