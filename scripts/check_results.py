"""Compare fresh scripted results with the committed ones, ignoring timings. Fails on any difference."""
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
NAME = "benchmarks/results/scripted_runs.jsonl"
TIMING = {"wall_ms", "model_ms", "backoff_ms"}


def load(text: str) -> list[dict]:
    return [{k: v for k, v in json.loads(line).items() if k not in TIMING} for line in text.splitlines()]


fresh = load((ROOT / NAME).read_text())
stored = load(subprocess.run(["git", "show", f"HEAD:{NAME}"], cwd=ROOT, capture_output=True, text=True, check=True).stdout)
different = sum(a != b for a, b in zip(fresh, stored, strict=False)) + abs(len(fresh) - len(stored))
print(f"{len(fresh)} runs compared, {different} differ")
sys.exit(1 if different else 0)
