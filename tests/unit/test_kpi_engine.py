"""KPI formulas on hand-made inputs (denominators, time bases, edge cases)."""

from __future__ import annotations

import pytest

from analytics.kpi_engine import (
    KPIInput,
    VisitTimes,
    compute_kpis,
    duration_at_least,
    time_weighted_mean,
)

pytestmark = pytest.mark.unit


def _input(**overrides) -> KPIInput:
    base = dict(
        window_h=10.0,
        berths=["B1", "B2"],
        cranes=["Q1", "Q2"],
        visits=[
            VisitTimes(0, 0, 1, 5, 6, moves_done=100),
            VisitTimes(1, 3, 4, 8, 9, moves_done=60, yard_blocked_h=0.5),
        ],
        berth_busy=[("B1", 0, 6), ("B2", 3, 9)],
        berth_unavailable=[("B2", 9, 10)],
        crane_busy=[("Q1", 1, 5), ("Q2", 4, 8)],
        crane_unavailable=[("Q2", 0, 2), ("Q2", 1, 4)],  # overlapping windows are merged
        yard_capacity=100,
        yard_series=[(0, 50), (5, 70), (8, 40)],
        queue_series=[(0, 0), (1, 1), (3, 0)],
        congestion_threshold=1,
    )
    base.update(overrides)
    return KPIInput(**base)


def _k(inp: KPIInput) -> dict:
    return {k.metric: k for k in compute_kpis(inp)}


def test_helpers() -> None:
    assert time_weighted_mean([(0, 0), (2, 10)], 4) == pytest.approx(5)
    assert time_weighted_mean([], 4) is None
    assert duration_at_least([(0, 0), (1, 2), (3, 1), (6, 3)], 2, 8) == pytest.approx(4)


def test_reference_values() -> None:
    k = _k(_input())
    assert k["avg_waiting_time_h"].value == pytest.approx(1.0)  # (0 + 2) / 2
    assert k["waiting_vessel_count"].value == 1
    assert k["avg_turnaround_time_h"].value == pytest.approx(7.0)  # (6 + 8) / 2
    assert k["avg_service_time_h"].value == pytest.approx(4.0)
    assert k["berth_occupancy_rate_pct"].value == pytest.approx(60.0)  # 12 / (2 x 10)
    assert k["berth_occupancy_available_pct"].value == pytest.approx(100 * 12 / 19)
    # cranes: busy 8 h; Q2 downtime merged = [0, 4) = 4 h -> available 16 h
    assert k["crane_utilization_pct"].value == pytest.approx(50.0)
    assert k["crane_utilization_calendar_pct"].value == pytest.approx(40.0)
    assert k["crane_productivity_moves_per_hour"].value == pytest.approx(20.0)  # 160 / 8
    assert k["berth_productivity_moves_per_hour"].value == pytest.approx(20.0)  # 160 / 8
    assert k["throughput_moves"].value == 160
    # yard: (50*5 + 70*3 + 40*2) / 10 = 54 -> 54 %
    assert k["yard_occupancy_avg_pct"].value == pytest.approx(54.0)
    assert k["yard_occupancy_peak_pct"].value == pytest.approx(70.0)
    assert k["yard_blocking_time_h"].value == pytest.approx(0.5)
    assert k["avg_queue_length"].value == pytest.approx(0.2)
    assert k["congestion_duration_h"].value == pytest.approx(2.0)


def test_zero_window_gives_undefined_rates_not_zero() -> None:
    k = _k(
        _input(
            window_h=0.0, visits=[], berth_busy=[], crane_busy=[], yard_series=[], queue_series=[]
        )
    )
    for metric in ("berth_occupancy_rate_pct", "crane_utilization_pct", "yard_occupancy_avg_pct",
                   "avg_waiting_time_h", "crane_productivity_moves_per_hour"):  # fmt: skip
        assert k[metric].value is None, metric
        assert k[metric].details["reason"]


def test_all_cranes_down_gives_undefined_utilization() -> None:
    k = _k(_input(crane_busy=[], crane_unavailable=[("Q1", 0, 10), ("Q2", 0, 10)]))
    assert k["crane_utilization_pct"].value is None
    assert k["crane_utilization_calendar_pct"].value == 0.0


def test_incomplete_horizon() -> None:
    visits = [
        VisitTimes(0, 0, 1, None, None, moves_done=30),
        VisitTimes(2, None, None, None, None, 0),
    ]
    k = _k(_input(visits=visits))
    assert k["vessels_completed"].value == 0
    assert k["vessels_in_system_at_end"].value == 2
    assert k["avg_turnaround_time_h"].value is None
    assert k["avg_waiting_time_h"].details["censored_still_waiting"] == 1
    assert k["waiting_vessel_count"].value == 1  # the one still waiting counts


def test_intervals_are_clipped_to_the_window() -> None:
    k = _k(_input(berth_busy=[("B1", -5, 20)], berth_unavailable=[]))
    assert k["berth_occupancy_rate_pct"].value == pytest.approx(50.0)  # 10 / (2 x 10)
