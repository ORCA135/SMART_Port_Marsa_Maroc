"""Experiment M3-1: verify the simulation over 120 runs and summarise KPIs.

Usage (repository root, venv active):  python scripts/experiments/m3_simulation_verification.py
Results are documented in docs/experiments/m3_simulation_verification.md.
"""

import statistics as st
import time
from collections import Counter, defaultdict

from analytics.kpi_engine import compute_kpis
from intelligence.simulation.config import ArrivalMode, SimulationConfig
from intelligence.simulation.engine import simulate
from intelligence.simulation.verification import verify
from intelligence.synthetic.config import profile_config
from intelligence.synthetic.generator import generate_dataset

checks = Counter()
fails = Counter()
runs = 0
times = []
events = []
agg = defaultdict(list)
for prof in ("normal", "peak", "disruption"):
    for seed in range(10):
        tc = profile_config(prof, seed=seed)
        ds = generate_dataset(tc)
        for strat in ("FIFO", "PRIORITY"):
            for label, extra in (
                ("dataset", {}),
                (
                    "stress",
                    {"failure_mtbf_h": 60.0, "arrival_mode": ArrivalMode.SCHEDULED_WITH_NOISE},
                ),
            ):
                cfg = SimulationConfig.from_terminal_config(tc, strategy=strat, seed=seed, **extra)
                t = time.perf_counter()
                r = simulate(ds, cfg)
                times.append((time.perf_counter() - t) * 1000)
                events.append(len(r.events))
                runs += 1
                for c in verify(r, ds):
                    checks[c.name] += 1
                    fails[c.name] += not c.passed
                if label == "dataset":
                    k = {x.metric: x.value for x in compute_kpis(r.to_kpi_input())}
                    for m in (
                        "avg_waiting_time_h",
                        "avg_turnaround_time_h",
                        "berth_occupancy_rate_pct",
                        "crane_utilization_pct",
                        "crane_productivity_moves_per_hour",
                        "yard_occupancy_avg_pct",
                        "yard_occupancy_peak_pct",
                        "yard_blocking_time_h",
                        "congestion_duration_h",
                    ):
                        agg[(prof, strat, m)].append(k[m])
print("runs", runs, "check evaluations", sum(checks.values()), "failures", sum(fails.values()))
print("checks:", sorted(checks))
print(
    f"runtime ms median {st.median(times):.1f} max {max(times):.1f}; "
    f"events median {st.median(events):.0f} max {max(events)}"
)
for prof in ("normal", "peak", "disruption"):
    for strat in ("FIFO", "PRIORITY"):
        row = [
            f"{m.replace('_pct', '%').replace('_h', '')}={st.fmean(agg[(prof, strat, m)]):.2f}"
            for m in (
                "avg_waiting_time_h",
                "avg_turnaround_time_h",
                "berth_occupancy_rate_pct",
                "crane_utilization_pct",
                "crane_productivity_moves_per_hour",
                "yard_occupancy_avg_pct",
                "yard_occupancy_peak_pct",
                "yard_blocking_time_h",
                "congestion_duration_h",
            )
        ]
        print(prof, strat, " ".join(row))
