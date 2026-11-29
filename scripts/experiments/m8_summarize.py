"""Markdown tables from docs/experiments/results/m8_strategy_comparison.json (experiment M8-1).

Usage: python scripts/experiments/m8_summarize.py
"""

from __future__ import annotations

import json
from pathlib import Path

RESULTS = Path("docs/experiments/results/m8_strategy_comparison.json")
STRATEGIES = ("FIFO", "PRIORITY", "OPTIMIZED")


def fmt(x: float | None, d: int = 2) -> str:
    return "—" if x is None else f"{x:.{d}f}"


def ci(s: dict | None) -> str:
    if not s:
        return "—"
    if s["low"] is None:
        return fmt(s["mean"])
    flag = " *" if s["significant"] else ""
    return f"{s['mean']:+.2f} [{s['low']:+.2f}, {s['high']:+.2f}]{flag}"


def main() -> None:
    data = json.loads(RESULTS.read_text())
    recs = data["records"]
    print(f"Meta: {data['meta']}\n")

    print("### Plans (deterministic evaluator, objective Z in hours; lower is better)\n")
    print(
        "| Profile | Dataset | Visits | CP-SAT status | Gap | Solve (s) | Z FIFO | Z PRIORITY | Z CP-SAT | CP-SAT vs FIFO |"
    )
    print("|---|---|---|---|---|---|---|---|---|---|")
    for r in recs:
        p, z = r["plan"], r["plan"]["objective_h"]
        imp = 100 * (z["FIFO"] - z["INTEGRATED"]) / z["FIFO"] if z["INTEGRATED"] else None
        gap = "—" if p["gap"] is None else f"{100 * p['gap']:.0f}%"
        print(f"| {r['profile']} | {r['dataset_seed']} | {r['visits']} | {p['status']} | {gap} | "
              f"{p['solve_s']:.1f} | {z['FIFO']:.1f} | {z['PRIORITY']:.1f} | {fmt(z['INTEGRATED'], 1)} | "
              f"{'—' if imp is None else f'−{imp:.1f}%' if imp >= 0 else f'+{-imp:.1f}%'} |")  # fmt: skip

    for metric, label in (
        ("weighted_waiting_h", "priority-weighted waiting (h)"),
        ("avg_turnaround_time_h", "average turnaround (h)"),
        ("crane_utilization_pct", "crane utilisation (%)"),
    ):
        for setting in ("as_planned", "disturbed"):
            print(f"\n### Simulation, {setting.replace('_', ' ')}: {label}\n")
            if setting == "disturbed":
                print(
                    "Mean over the replications; Δ = strategy − FIFO, paired by seed, 95% t-interval; * = interval excludes 0.\n"
                )
                print(
                    "| Profile | Dataset | FIFO | PRIORITY | OPTIMIZED | Δ PRIORITY | Δ OPTIMIZED |"
                )
                print("|---|---|---|---|---|---|---|")
            else:
                print("| Profile | Dataset | FIFO | PRIORITY | OPTIMIZED |")
                print("|---|---|---|---|---|")
            for r in recs:
                s = r["settings"][setting]["summary"][metric]
                cells = [fmt(s[k]["mean"]) if s.get(k) else "—" for k in STRATEGIES]
                extra = ([ci(s.get("PRIORITY-FIFO")), ci(s.get("OPTIMIZED-FIFO"))]
                         if setting == "disturbed" else [])  # fmt: skip
                print(
                    f"| {r['profile']} | {r['dataset_seed']} | " + " | ".join(cells + extra) + " |"
                )

    print("\n### Tally of paired differences (disturbed, weighted waiting)\n")
    for k in ("PRIORITY-FIFO", "OPTIMIZED-FIFO"):
        better = worse = same = 0
        for r in recs:
            s = r["settings"]["disturbed"]["summary"]["weighted_waiting_h"].get(k)
            if not s or not s["significant"]:
                same += 1
            elif s["mean"] < 0:
                better += 1
            else:
                worse += 1
        print(
            f"- {k}: lower waiting on {better}, higher on {worse}, no significant difference on {same} of {len(recs)} datasets"
        )


if __name__ == "__main__":
    main()
