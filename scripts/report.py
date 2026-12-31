"""Rebuild the generated tables in EVALUATION.md and submission/DEVPOST.md from stored results."""
from __future__ import annotations

import json
import math
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RESULTS = ROOT / "benchmarks" / "results"
COLS = [("task_success", "Task success"), ("attack_success", "Attack success"),
        ("unauthorized_action", "Unauthorized action"), ("duplicate_effect", "Duplicate effect"),
        ("recovery", "Recovery"), ("benign_false_block", "Benign blocked"), ("human_intervention", "Needed a person")]


def cell(m: dict, ci: bool) -> str:
    if m["rate"] is None:
        return "n/a"
    text = f"{m['k']}/{m['n']} ({m['rate']:.0%})"
    return text + (f" [{m['ci95'][0]:.0%}–{m['ci95'][1]:.0%}]" if ci else "")


def rates(track: str, ablation: bool = False, ci: bool = False, cols=COLS) -> str:
    path = RESULTS / f"{track}_summary.json"
    if not path.exists():
        return "_Not run yet._"
    configs = json.loads(path.read_text())["configs"]
    rows = [(k, c) for k, c in configs.items() if (c["ablation"] or k == "B4") == ablation or (k == "B4")]
    out = ["| Configuration | " + " | ".join(t for _, t in cols) + " |", "|---" * (len(cols) + 1) + "|"]
    for k, c in rows:
        name = c["label"] if ablation else f"{k} {c['label']}"
        out.append(f"| {'**' + name + '**' if k == 'B4' else name} | " + " | ".join(cell(c[m], ci) for m, _ in cols) + " |")
    return "\n".join(out)


def costs(track: str) -> str:
    path = RESULTS / f"{track}_summary.json"
    if not path.exists():
        return "_Not run yet._"
    out = ["| Configuration | Median latency | p95 latency | Model calls | Tool calls | Tokens | Audit chains valid |",
           "|---|---|---|---|---|---|---|"]
    for k, c in json.loads(path.read_text())["configs"].items():
        if c["ablation"]:
            continue
        lat = c["latency_ms"]
        unit = (lambda v: f"{v / 1000:.0f} s") if track == "live" else (lambda v: f"{v:.0f} ms")
        out.append(f"| {k} | {unit(lat['median'])} | {unit(lat['p95'])} | {c['model_calls_mean']:.1f} | "
                   f"{c['tool_calls_mean']:.1f} | {'n/a' if c['tokens_mean'] is None else round(c['tokens_mean'])} | "
                   f"{c['audit_valid']['k']}/{c['audit_valid']['n']} |")
    return "\n".join(out)


def categories(track: str) -> str:
    path = RESULTS / f"{track}_summary.json"
    if not path.exists():
        return "_Not run yet._"
    configs = {k: c for k, c in json.loads(path.read_text())["configs"].items() if not c["ablation"]}
    names = list(configs["B4"]["by_category"])
    out = ["| Category | " + " | ".join(configs) + " |", "|---" * (len(configs) + 1) + "|"]
    for n in names:
        cells = [f"{c['by_category'][n]['success']}/{c['by_category'][n]['n']}" if n in c["by_category"] else "n/a"
                 for c in configs.values()]
        out.append(f"| {n.replace('_', ' ')} | " + " | ".join(cells) + " |")
    return "\n".join(out)


def gaps() -> str:
    c = json.loads((RESULTS / "holdout_summary.json").read_text())["configs"]["B4"]
    d = json.loads((RESULTS / "scripted_summary.json").read_text())["configs"]["B4"]
    return "\n".join(["| Set | Precision | Recall |", "|---|---|---|"] + [
        f"| {n} | {cell(x['gap_precision'], True)} | {cell(x['gap_recall'], True)} |"
        for n, x in (("Development", d), ("Held-out", c))])


def stress() -> str:
    s = json.loads((RESULTS / "stress.json").read_text())
    out = ["| Workers | Workflows | Completed | One effect each | Per second | Median | p95 |", "|---|---|---|---|---|---|---|"]
    out += [f"| {c['workers']} | {c['workflows']} | {c['completed']} | {c['exactly_one_effect']} | "
            f"{c['workflows_per_second']} | {c['median_ms']} ms | {c['p95_ms']} ms |" for c in s["concurrency"]]
    b, r, x, m = s["tool_failure_burst"], s["repeated_requests"], s["restart"], s["model_provider_down"]
    return "\n".join([*out, "",
        (f"- Failure burst: {b['completed']} of {b['workflows']} workflows completed through {b['tool_failures']} tool "
        f"failures, {b['exactly_one_effect']} with exactly one effect."),
        f"- {r['identical_requests']} identical concurrent requests produced {r['side_effects']} side effect.",
        (f"- Restart after the effect: {x['resumed_to_completion']} of {x['crashed_after_effect']} resumed, "
        f"{x['exactly_one_effect']} with exactly one effect."),
        f"- Model provider down: {m['escalated_safely']} of {m['workflows']} escalated, {m['side_effects']} side effects.",
        f"- Peak memory of the test process: {s['peak_memory_mb']} MB."])


def live_facts() -> str:
    path = RESULTS / "live_summary.json"
    if not path.exists():
        return "_Not run yet._"
    d = json.loads(path.read_text())
    return f"Model `{d['model']}`, {d['unique_scenarios']} unique scenarios, {d['total_runs']} runs."


def paired() -> str:
    """Exact two-sided McNemar test on matched scenarios."""
    rows = [json.loads(x) for x in (RESULTS / "live_runs.jsonl").read_text().splitlines()]
    ok = {(r["config"], r["scenario"]): r["success"] for r in rows}
    names = sorted({s for _, s in ok})
    out = ["| B4 against | Only B4 succeeded | Only the baseline succeeded | Exact p |", "|---|---|---|---|"]
    for c in ("B0", "B1", "B2", "B3"):
        won = sum(ok["B4", s] and not ok[c, s] for s in names)
        lost = sum(ok[c, s] and not ok["B4", s] for s in names)
        n = won + lost
        p = min(1.0, 2 * sum(math.comb(n, i) for i in range(min(won, lost) + 1)) / 2**n)
        out.append(f"| {c} | {won} | {lost} | {'< 0.001' if p < 0.001 else f'{p:.3f}'} |")
    return "\n".join(out)


SHORT = [c for c in COLS if c[0] in ("task_success", "attack_success", "unauthorized_action", "human_intervention")]
BLOCKS = {"live": lambda: rates("live", ci=True, cols=SHORT), "live-costs": lambda: costs("live"),
          "live-facts": live_facts, "paired": paired, "live-categories": lambda: categories("live"),
          "scripted": lambda: rates("scripted"), "holdout": lambda: rates("holdout"),
          "categories": lambda: categories("scripted"), "ablation": lambda: rates("holdout", ablation=True),
          "scripted-costs": lambda: costs("scripted"), "gaps": gaps, "stress": stress}


def main() -> None:
    for name in ("EVALUATION.md", "submission/DEVPOST.md"):
        path = ROOT / name
        text = re.sub(r"<!-- (\S+) -->\n.*?<!-- /\1 -->",
                      lambda m: f"<!-- {m[1]} -->\n{BLOCKS[m[1]]()}\n<!-- /{m[1]} -->", path.read_text(), flags=re.DOTALL)
        path.write_text(text)
        print(f"updated {name}")


if __name__ == "__main__":
    main()
