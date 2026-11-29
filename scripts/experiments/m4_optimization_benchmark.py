"""Experiment M4-1: heuristics vs CP-SAT planning on synthetic datasets.

Usage (repository root, venv active):
    python scripts/experiments/m4_optimization_benchmark.py [time_limit_s] [seeds]

Prints one line per (profile, seed, method) and a summary. Results are documented in
docs/experiments/m4_optimization_benchmark.md. Wall-clock time limits with parallel
workers are not bit-reproducible; statuses and gaps are reported as observed.
"""

from __future__ import annotations

import statistics as st
import sys
from collections import defaultdict

from intelligence.optimization.config import Method, PlanningConfig
from intelligence.optimization.runner import optimize
from intelligence.synthetic.config import TerminalConfig, profile_config
from intelligence.synthetic.generator import generate_dataset

LIMIT = float(sys.argv[1]) if len(sys.argv) > 1 else 20.0
SEEDS = int(sys.argv[2]) if len(sys.argv) > 2 else 3
METHODS = (Method.FIFO, Method.PRIORITY, Method.BAP_QCAP, Method.INTEGRATED)


def run(n_visits: int | None, label: str) -> None:
    improvements: dict[tuple[str, str], list[float]] = defaultdict(list)
    statuses: dict[tuple[str, str], list[str]] = defaultdict(list)
    gaps: dict[tuple[str, str], list[float]] = defaultdict(list)
    times: dict[tuple[str, str], list[float]] = defaultdict(list)
    for profile in ("normal", "peak", "disruption"):
        for seed in range(SEEDS):
            data = profile_config(profile, seed=seed).model_dump()
            if n_visits is not None:
                data["demand"]["n_visits"] = n_visits
            tc = TerminalConfig.model_validate(data)
            ds = generate_dataset(tc)
            cfg = PlanningConfig.from_terminal_config(tc, time_limit_s=LIMIT)
            for method in METHODS:
                out = optimize(ds, cfg, method)
                assert out.feasibility["passed"], (profile, seed, method, out.feasibility)
                key = (profile, method.value)
                improvements[key].append(out.comparison["improvement_pct"])
                statuses[key].append(out.status.value)
                times[key].append(out.runtime_s)
                if out.phases:
                    gaps[key].append(out.phases[-1]["gap"])
                print(
                    f"[{label}] {profile:10s} seed={seed} "
                    f"{method.value:10s} {out.status.value:10s} "
                    f"Z={out.evaluation.objective:9.2f} "
                    f"vsFIFO={out.comparison['improvement_pct']:7.2f}% "
                    f"avg_wait={out.evaluation.metrics['avg_waiting_h']:.2f}h "
                    f"crane_h={out.evaluation.terms_h['crane_hours']:.1f} t={out.runtime_s:.1f}s "
                    + " | ".join(f"{p['mode']}:{p['status']} gap={p['gap']}" for p in out.phases),
                    flush=True,
                )
    print(f"\n== summary [{label}] (mean over {SEEDS} seeds) ==")
    for key in sorted(improvements):
        g = f"{st.fmean(gaps[key]):.4f}" if gaps[key] else "-"
        print(
            f"{key[0]:10s} {key[1]:10s} improvement vs FIFO {st.fmean(improvements[key]):7.2f}% "
            f"(min {min(improvements[key]):.2f}, max {max(improvements[key]):.2f}) "
            f"statuses={dict((s, statuses[key].count(s)) for s in set(statuses[key]))} "
            f"mean_gap={g} mean_time={st.fmean(times[key]):.1f}s"
        )


if __name__ == "__main__":
    run(10, "10 visits")
    run(None, "30-42 visits")
