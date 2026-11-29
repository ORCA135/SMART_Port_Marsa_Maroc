"""Strategy comparison under common random numbers (Milestone 8).

FIFO, PRIORITY and OPTIMIZED (a stored CP-SAT plan executed by the simulation) are run on the
same dataset with the same seeds, so replication *i* of every strategy sees the same arrival
noise, productivity noise and crane failures. Differences are summarised as paired means with
Student-t 95% confidence intervals.

All numbers are simulated outcomes of a synthetic terminal: they compare strategies inside
this model and are not forecasts for a real port.
"""

from __future__ import annotations

import math
import statistics as st
from dataclasses import dataclass, field
from typing import Any

from scipy.stats import t as student_t

from analytics.kpi_engine import compute_kpis
from intelligence.domain.records import TerminalDataset
from intelligence.simulation.config import SimulationConfig, Strategy, plan_from_rows
from intelligence.simulation.engine import simulate
from intelligence.simulation.verification import verify

METRICS = (
    "avg_waiting_time_h",
    "weighted_waiting_h",
    "max_waiting_time_h",
    "avg_turnaround_time_h",
    "berth_occupancy_rate_pct",
    "crane_utilization_pct",
    "yard_blocking_time_h",
    "vessels_completed",
)


def run_metrics(ds: TerminalDataset, cfg: SimulationConfig, weights: dict[int, float]) -> dict:
    """Simulate once, verify, and return the comparison metrics (raises if a check fails)."""
    result = simulate(ds, cfg)
    failed = [c.name for c in verify(result, ds) if not c.passed]
    if failed:
        raise RuntimeError(f"verification failed for {cfg.strategy} seed {cfg.seed}: {failed}")
    kpis = {k.metric: k.value for k in compute_kpis(result.to_kpi_input())}
    berthed = [v for v in result.visits if v.berth_start_h is not None]
    num = sum(weights.get(v.priority, 1.0) * (v.berth_start_h - v.arrival_h) for v in berthed)
    den = sum(weights.get(v.priority, 1.0) for v in berthed)
    out = {m: kpis.get(m) for m in METRICS if m != "weighted_waiting_h"}
    out["weighted_waiting_h"] = num / den if den else None
    return out


@dataclass
class Paired:
    n: int
    mean: float
    low: float | None
    high: float | None

    @property
    def significant(self) -> bool:
        return self.low is not None and self.high is not None and (self.low > 0 or self.high < 0)

    def to_dict(self) -> dict[str, Any]:
        return {"n": self.n, "mean": self.mean, "low": self.low, "high": self.high,
                "significant": self.significant}  # fmt: skip


def t_interval(values: list[float], level: float = 0.95) -> Paired:
    """Mean and Student-t interval (None bounds when n < 2)."""
    n = len(values)
    if n == 0:
        raise ValueError("no values")
    mean = st.fmean(values)
    if n < 2:
        return Paired(n, mean, None, None)
    sd = st.stdev(values)
    half = float(student_t.ppf(0.5 + level / 2, n - 1)) * sd / math.sqrt(n)
    return Paired(n, mean, mean - half, mean + half)


def paired(a: list[float | None], b: list[float | None]) -> Paired | None:
    """Interval of b - a over replications where both are defined."""
    diffs = [y - x for x, y in zip(a, b, strict=True) if x is not None and y is not None]
    return t_interval(diffs) if diffs else None


@dataclass
class Comparison:
    """Replicated metrics per strategy for one dataset and one disturbance setting."""

    seeds: list[int]
    runs: dict[str, list[dict]] = field(default_factory=dict)

    def summary(self, metric: str) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for strategy, rows in self.runs.items():
            values = [r[metric] for r in rows if r[metric] is not None]
            out[strategy] = t_interval(values).to_dict() if values else None
        base = [r[metric] for r in self.runs["FIFO"]]
        for strategy in self.runs:
            if strategy != "FIFO":
                d = paired(base, [r[metric] for r in self.runs[strategy]])
                out[f"{strategy}-FIFO"] = d.to_dict() if d else None
        return out


def _with(base: SimulationConfig, **update: Any) -> SimulationConfig:
    """Copy with full re-validation (model_copy would skip the plan/strategy checks)."""
    data = base.model_dump()
    data.update(update)
    return SimulationConfig.model_validate(data)


def compare_strategies(
    ds: TerminalDataset,
    base: SimulationConfig,
    plan_rows: list[dict] | None,
    seeds: list[int],
    weights: dict[int, float],
) -> Comparison:
    """Run FIFO, PRIORITY and (when a plan is given) OPTIMIZED for every seed."""
    comparison = Comparison(seeds=list(seeds))
    strategies: list[tuple[str, dict]] = [
        ("FIFO", {"strategy": Strategy.FIFO}),
        ("PRIORITY", {"strategy": Strategy.PRIORITY}),
    ]
    if plan_rows is not None:
        strategies.append(
            ("OPTIMIZED", {"strategy": Strategy.OPTIMIZED, "plan": plan_from_rows(plan_rows)})
        )
    for name, update in strategies:
        comparison.runs[name] = [
            run_metrics(ds, _with(base, **update, seed=seed), weights) for seed in seeds
        ]
    return comparison
