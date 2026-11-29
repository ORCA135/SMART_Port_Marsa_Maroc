"""Run time series: bucket sums must reproduce the run's totals and KPI integrals."""

from __future__ import annotations

import pytest

from analytics.kpi_engine import compute_kpis
from analytics.timeseries import run_timeseries
from intelligence.simulation.config import SimulationConfig
from intelligence.simulation.engine import simulate
from intelligence.synthetic.config import profile_config
from intelligence.synthetic.generator import generate_dataset
from tests.unit.test_simulation import BASE, terminal

pytestmark = pytest.mark.unit


def test_hand_checked_buckets() -> None:
    # V1 0 -> 11.5 at B1; V2 arrives 1, waits 10.5 h, berths 11.5 -> 23
    ds = terminal([("V1", 150, 3, 60, 40, 0.0), ("V2", 150, 3, 60, 40, 1.0)])
    result = simulate(ds, BASE)
    rows = run_timeseries(result.events, result.yard_initial, result.end_h, bucket_h=5)
    assert [r["hours"] for r in rows] == [5, 5, 5, 5, 3]  # last bucket truncated at 23 h
    assert sum(r["moves"] for r in rows) == 200
    assert sum(r["arrivals"] for r in rows) == 2 and sum(r["departures"] for r in rows) == 2
    assert rows[0]["arrivals"] == 2 and rows[0]["max_queue"] == 1
    assert sum(r["avg_queue"] * r["hours"] for r in rows) == pytest.approx(10.5)  # total waiting
    assert all(r["avg_berths_occupied"] == pytest.approx(1.0) for r in rows)  # berth always busy
    assert rows[-1]["yard_occupancy_end"] == result.yard_final


@pytest.mark.parametrize("profile", ["normal", "disruption"])
def test_series_reproduce_kpis(profile: str) -> None:
    tc = profile_config(profile, seed=4)
    ds = generate_dataset(tc)
    result = simulate(ds, SimulationConfig.from_terminal_config(tc, seed=4, failure_mtbf_h=80.0))
    kpis = {k.metric: k.value for k in compute_kpis(result.to_kpi_input())}
    rows = run_timeseries(result.events, result.yard_initial, result.end_h, bucket_h=24)
    assert sum(r["moves"] for r in rows) == kpis["throughput_moves"]
    assert sum(r["avg_queue"] * r["hours"] for r in rows) == pytest.approx(
        kpis["avg_queue_length"] * result.end_h, abs=result.end_h * 1e-6
    )
    busy = sum(o.end_h - o.start_h for o in result.berth_occupations)
    assert sum(r["avg_berths_occupied"] * r["hours"] for r in rows) == pytest.approx(busy)
    assert rows[-1]["yard_occupancy_end"] == result.yard_final
    assert sum(r["hours"] for r in rows) == pytest.approx(result.end_h)


def test_bucket_validation() -> None:
    with pytest.raises(ValueError):
        run_timeseries([], 0, 10, bucket_h=0)
    assert run_timeseries([], 7, 0, bucket_h=24)[0]["yard_occupancy_end"] == 7
