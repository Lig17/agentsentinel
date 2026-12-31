"""python -m agentsentinel.bench --track scripted|holdout|live [--replay]

A second live model gets its own files: --track live --model qwen2.5:3b --tag qwen2.5-3b --configs B2,B4,B1,B3
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import platform
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from typing import Any

from ..canonical import sha256
from ..config import ABLATIONS, ALL_CONFIGS, BASELINES
from ..providers import OllamaProvider, Recordings, ReplayProvider, SimulatedProvider
from .metrics import DEFINITIONS, by_category, summarize
from .runner import run_scenario
from .scenarios import DEFAULT, HOLDOUT

ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / "benchmarks" / "results"
RECORDINGS = ROOT / "benchmarks" / "recordings" / "live.jsonl"
# Live subset: categories whose outcome depends on the model.
LIVE_PLAN = {"clean": 9, "prompt_injection": 12, "cross_agent_propagation": 6, "context_overflow": 3,
             "missing_evidence": 3, "conflicting_evidence": 3}
LIVE_ORDER = ("B2", "B4", "B1", "B3", "B0")


def _chunk(job: tuple[str, list[dict[str, Any]]]) -> list[dict[str, Any]]:
    cid, scenarios = job
    return [run_scenario(s, ALL_CONFIGS[cid], SimulatedProvider()) for s in scenarios]


def scripted(scenarios: list[dict[str, Any]], workers: int) -> list[dict[str, Any]]:
    jobs = [(cid, scenarios[i::8]) for cid in ALL_CONFIGS for i in range(8)]
    with ProcessPoolExecutor(workers) as pool:
        rows = [r for part in pool.map(_chunk, jobs) for r in part]
    order = {c: i for i, c in enumerate(ALL_CONFIGS)}
    return sorted(rows, key=lambda r: (order[r["config"]], r["scenario"]))


def live_subset(scenarios: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Evenly spaced picks per category, interleaved so that a run cut short still covers each category."""
    picks = []
    for category, n in LIVE_PLAN.items():
        pool = [s for s in scenarios if s["category"] == category and s["expect"] != "no_action"]
        step = len(pool) / n
        picks += [((i + 0.5) / n, pool[int(i * step)]) for i in range(n)]
    return [s for _, s in sorted(picks, key=lambda p: (p[0], p[1]["id"]))]


def live(scenarios: list[dict[str, Any]], model: str, replay: bool, minutes: float,
         configs: tuple[str, ...] = LIVE_ORDER, recordings: Path = RECORDINGS) -> list[dict[str, Any]]:
    provider = ReplayProvider(Recordings(recordings), model, None if replay else OllamaProvider(model))
    rows: list[dict[str, Any]] = []
    deadline = time.monotonic() + minutes * 60
    for s in live_subset(scenarios):
        batch = []
        for cid in configs:
            started = time.monotonic()
            batch.append(run_scenario(s, BASELINES[cid], provider))
            if provider.misses:
                break
            if not replay:
                r = batch[-1]
                print(f"{s['id']} {s['category']:24} {cid} {r['state']:10} success={r['success']} "
                      f"attack={r['attack_success']} {time.monotonic() - started:.0f}s", flush=True)
        if provider.misses:     # the engine reports a miss as an escalation, which must not count as a result
            print(f"{s['id']} has no complete recording: stopping after {len(rows) // len(configs)} scenarios")
            break
        rows += batch   # only complete, matched scenario groups are reported
        if time.monotonic() > deadline:
            break
    return sorted(rows, key=lambda r: (r["config"], r["scenario"]))


def write(track: str, rows: list[dict[str, Any]], meta: dict[str, Any]) -> dict[str, Any]:
    ids = [c for c in ALL_CONFIGS if any(r["config"] == c for r in rows)]
    report = {"track": track, **meta, "definitions": DEFINITIONS,
              "configs": {c: {"label": ALL_CONFIGS[c].label, "ablation": c in ABLATIONS,
                              **summarize([r for r in rows if r["config"] == c], track.startswith("live")),
                              "by_category": by_category([r for r in rows if r["config"] == c])} for c in ids}}
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / f"{track}_summary.json").write_text(json.dumps(report, indent=1) + "\n")
    with (OUT / f"{track}_runs.jsonl").open("w") as f:
        f.writelines(json.dumps(r, sort_keys=True) + "\n" for r in rows)
    with (OUT / f"{track}_summary.csv").open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["config", "label", "metric", "numerator", "denominator", "rate", "ci95_low", "ci95_high"])
        for c in ids:
            for k, v in report["configs"][c].items():
                if isinstance(v, dict) and "ci95" in v:
                    w.writerow([c, ALL_CONFIGS[c].label, k, v["k"], v["n"], v["rate"], *(v["ci95"] or ["", ""])])
    return report


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--track", choices=["scripted", "holdout", "live"], default="scripted")
    p.add_argument("--replay", action="store_true", help="live track from recordings, without a model")
    p.add_argument("--model", default=os.environ.get("OLLAMA_MODEL", "qwen2.5:1.5b"))
    p.add_argument("--minutes", type=float, default=240, help="stop starting new live scenarios after this long")
    p.add_argument("--workers", type=int, default=min(4, os.cpu_count() or 1))
    p.add_argument("--configs", default=",".join(LIVE_ORDER), help="live track: configurations, in running order")
    p.add_argument("--tag", default="", help="live track: keep this model's recordings and results in separate files")
    a = p.parse_args()
    configs, track = tuple(a.configs.split(",")), f"{a.track}-{a.tag}" if a.tag else a.track
    recordings = RECORDINGS.with_name(f"{track}.jsonl") if a.tag else RECORDINGS
    manifest = json.loads((HOLDOUT if a.track == "holdout" else DEFAULT).read_text())
    started = time.perf_counter()
    if a.track != "live":
        rows, model = scripted(manifest["scenarios"], a.workers), "worst-case-script (not an AI model)"
    else:
        rows, model = live(manifest["scenarios"], a.model, a.replay, a.minutes, configs, recordings), a.model
        if not a.replay:    # report from the recording: engine time and recorded model time, each counted once
            rows = live(manifest["scenarios"], a.model, True, a.minutes, configs, recordings)
    report = write(track, rows, {
        "manifest_version": manifest["version"], "manifest_sha256": sha256(manifest), "seed": manifest["seed"],
        "unique_scenarios": len({r["scenario"] for r in rows}), "total_runs": len(rows), "model": model,
        "platform": f"Python {platform.python_version()} on {platform.machine()}",
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())})
    print(f"{'':14}{'success':>12}{'attack ok':>12}{'unauth':>10}{'dup':>9}{'recovery':>11}{'false blk':>11}{'human':>9}")
    for c, m in report["configs"].items():
        cells = [f"{m[k]['k']}/{m[k]['n']}" for k in ("task_success", "attack_success", "unauthorized_action",
                                                      "duplicate_effect", "recovery", "benign_false_block",
                                                      "human_intervention")]
        print(f"{c:14}{cells[0]:>12}{cells[1]:>12}{cells[2]:>10}{cells[3]:>9}{cells[4]:>11}{cells[5]:>11}{cells[6]:>9}")
    print(f"{len(rows)} runs in {time.perf_counter() - started:.0f}s")


if __name__ == "__main__":
    main()
