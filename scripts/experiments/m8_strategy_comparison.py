"""Experiment M8-1: FIFO vs PRIORITY vs OPTIMIZED (CP-SAT plan) inside the simulation.

Usage (repository root, venv active):
    python scripts/experiments/m8_strategy_comparison.py [replications] [dataset_seeds] [limit_s]

For each profile (normal, peak, disruption) and dataset seed:
1. CP-SAT INTEGRATED plans berths + crane counts on ETAs (8 workers, wall-clock limit). The
   plan itself is not bit-reproducible, so every plan is stored in the results file; given
   the stored plans, the simulations are exactly reproducible (seeded). FIFO and PRIORITY
   plans are evaluated with the same evaluator.
2. "as planned": the simulation runs every strategy with ETA arrivals, no productivity noise
   and no extra failures (dataset maintenance still applies), one run.
3. "disturbed": ETA + N(0, 3 h) arrivals, 10% lognormal productivity noise and extra crane
   failures (MTBF 150 h, MTTR 4 h); R replications with common seeds across strategies.

Raw results are written to docs/experiments/results/m8_strategy_comparison.json and
discussed in docs/experiments/m8_strategy_comparison.md. Synthetic data only.
"""

from __future__ import annotations

import json
import platform
import sys
import time
from pathlib import Path

from analytics.strategy_comparison import METRICS, compare_strategies
from intelligence.optimization.config import Method, PlanningConfig
from intelligence.optimization.runner import optimize
from intelligence.simulation.config import ArrivalMode, SimulationConfig
from intelligence.synthetic import GENERATOR_VERSION
from intelligence.synthetic.config import profile_config
from intelligence.synthetic.generator import generate_dataset

REPS = int(sys.argv[1]) if len(sys.argv) > 1 else 10
DATASET_SEEDS = int(sys.argv[2]) if len(sys.argv) > 2 else 3
LIMIT = float(sys.argv[3]) if len(sys.argv) > 3 else 30.0
OUT = Path("docs/experiments/results/m8_strategy_comparison.json")

SETTINGS = {
    "as_planned": dict(
        arrival_mode=ArrivalMode.SCHEDULED, productivity_noise_cv=0.0, failure_mtbf_h=None
    ),
    "disturbed": dict(
        arrival_mode=ArrivalMode.SCHEDULED_WITH_NOISE,
        arrival_noise_sd_h=3.0,
        productivity_noise_cv=0.10,
        failure_mtbf_h=150.0,
        failure_mttr_h=4.0,
    ),
}


def main() -> None:
    started = time.perf_counter()
    records = []
    for profile in ("normal", "peak", "disruption"):
        for ds_seed in range(DATASET_SEEDS):
            tc = profile_config(profile, seed=ds_seed)
            ds = generate_dataset(tc)
            pcfg = PlanningConfig.from_terminal_config(tc, time_limit_s=LIMIT)
            plans = {m.value: optimize(ds, pcfg, m) for m in (Method.FIFO, Method.PRIORITY)}
            t0 = time.perf_counter()
            opt = optimize(ds, pcfg, Method.INTEGRATED)
            solve_s = time.perf_counter() - t0
            rec = {
                "profile": profile,
                "dataset_seed": ds_seed,
                "visits": len(ds.visits),
                "plan": {
                    "status": opt.status.value,
                    "gap": opt.phases[-1]["gap"] if opt.phases else None,
                    "solve_s": round(solve_s, 2),
                    "rows": opt.plan_rows,
                    "objective_h": {
                        "FIFO": plans["FIFO"].evaluation.objective,
                        "PRIORITY": plans["PRIORITY"].evaluation.objective,
                        "INTEGRATED": opt.evaluation.objective if opt.evaluation else None,
                    },
                },
                "settings": {},
            }
            for name, overrides in SETTINGS.items():
                base = SimulationConfig.from_terminal_config(tc, **overrides)
                seeds = [0] if name == "as_planned" else list(range(1000, 1000 + REPS))
                cmp = compare_strategies(
                    ds,
                    base,
                    opt.plan_rows if opt.has_solution else None,
                    seeds,
                    pcfg.priority_weights,
                )
                rec["settings"][name] = {
                    "seeds": seeds,
                    "runs": cmp.runs,
                    "summary": {m: cmp.summary(m) for m in METRICS},
                }
                s = rec["settings"][name]["summary"]["weighted_waiting_h"]
                print(
                    f"{profile:10s} ds={ds_seed} {name:10s} plan={opt.status.value:10s} "
                    + " ".join(f"{k}={v['mean']:.2f}" for k, v in s.items() if v and "-" not in k)
                    + "  dOPT="
                    + (
                        f"{s['OPTIMIZED-FIFO']['mean']:+.2f} "
                        f"[{s['OPTIMIZED-FIFO']['low']}, {s['OPTIMIZED-FIFO']['high']}]"
                        if s.get("OPTIMIZED-FIFO") and s["OPTIMIZED-FIFO"]["low"] is not None
                        else "n/a"
                    ),
                    flush=True,
                )
            records.append(rec)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    meta = {
        "experiment": "M8-1 strategy comparison",
        "data": f"synthetic ({GENERATOR_VERSION})",
        "replications": REPS,
        "dataset_seeds": DATASET_SEEDS,
        "solver_time_limit": LIMIT,
        "solver_mode": "8 parallel workers, wall-clock limit (plans stored in records)",
        "settings": {k: {kk: str(vv) for kk, vv in v.items()} for k, v in SETTINGS.items()},
        "python": platform.python_version(),
        "machine": platform.platform(),
        "wall_time_s": round(time.perf_counter() - started, 1),
    }
    OUT.write_text(json.dumps({"meta": meta, "records": records}, indent=1, default=str))
    print(f"\nwritten {OUT} in {meta['wall_time_s']} s")


if __name__ == "__main__":
    main()
