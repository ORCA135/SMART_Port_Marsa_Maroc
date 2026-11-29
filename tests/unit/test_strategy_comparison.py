"""Statistics and orchestration of the FIFO / PRIORITY / OPTIMIZED comparison."""

from __future__ import annotations

import pytest

from analytics.strategy_comparison import METRICS, compare_strategies, paired, t_interval
from intelligence.optimization.config import Method, PlanningConfig
from intelligence.optimization.runner import optimize
from intelligence.simulation.config import ArrivalMode, SimulationConfig
from intelligence.synthetic.config import TerminalConfig, profile_config
from intelligence.synthetic.generator import generate_dataset


def test_t_interval_matches_hand_computation() -> None:
    # n = 5, mean 3, sd = 1.5811, t(0.975, 4) = 2.7764 -> half-width 1.9632
    r = t_interval([1, 2, 3, 4, 5])
    assert r.mean == 3
    assert r.low == pytest.approx(3 - 1.9632, abs=1e-4)
    assert r.high == pytest.approx(3 + 1.9632, abs=1e-4)
    assert r.significant  # [1.04, 4.96] excludes 0
    single = t_interval([2.0])
    assert single.low is None and single.high is None


def test_significance_means_the_interval_excludes_zero() -> None:
    assert t_interval([1.0, 1.1, 0.9, 1.0]).significant
    assert not t_interval([1.0, -1.0, 0.5, -0.5]).significant


def test_paired_differences_skip_undefined_values() -> None:
    d = paired([1.0, None, 3.0], [2.0, 5.0, 3.5])
    assert d is not None and d.n == 2 and d.mean == pytest.approx(0.75)
    assert paired([None], [1.0]) is None


def test_compare_strategies_uses_common_seeds_and_verified_runs() -> None:
    data = profile_config("normal", seed=2).model_dump()
    data["demand"]["n_visits"] = 10
    tc = TerminalConfig.model_validate(data)
    ds = generate_dataset(tc)
    pcfg = PlanningConfig.from_terminal_config(tc, time_limit_s=5, deterministic=True)
    plan = optimize(ds, pcfg, Method.INTEGRATED)
    base = SimulationConfig.from_terminal_config(
        tc, arrival_mode=ArrivalMode.SCHEDULED_WITH_NOISE, failure_mtbf_h=100.0
    )
    cmp = compare_strategies(ds, base, plan.plan_rows, [1, 2, 3], pcfg.priority_weights)
    assert set(cmp.runs) == {"FIFO", "PRIORITY", "OPTIMIZED"}
    assert all(len(rows) == 3 for rows in cmp.runs.values())
    assert all(set(r) == set(METRICS) for rows in cmp.runs.values() for r in rows)
    assert all(r["vessels_completed"] == 10 for rows in cmp.runs.values() for r in rows)
    s = cmp.summary("avg_waiting_time_h")
    assert set(s) == {"FIFO", "PRIORITY", "OPTIMIZED", "PRIORITY-FIFO", "OPTIMIZED-FIFO"}
    assert s["OPTIMIZED-FIFO"]["n"] == 3
