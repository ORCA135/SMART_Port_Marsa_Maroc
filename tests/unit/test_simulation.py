"""Deterministic tests of the SimPy terminal model.

Small hand-built terminals with zero noise make every timestamp computable by hand:
the expected values are written next to each assertion.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime

import pytest

from analytics.kpi_engine import compute_kpis
from intelligence.domain.enums import MaintenanceType, ResourceType, VesselClass, VisitStatus
from intelligence.domain.records import (
    BerthRec,
    CraneRec,
    MaintenanceRec,
    TerminalDataset,
    VesselRec,
    VisitRec,
    YardZoneRec,
)
from intelligence.simulation.config import ArrivalMode, SimulationConfig, Strategy
from intelligence.simulation.engine import SimulationInputError, simulate
from intelligence.simulation.events import EventType
from intelligence.simulation.verification import verify
from intelligence.synthetic.config import FloatRange, profile_config
from intelligence.synthetic.generator import generate_dataset

pytestmark = pytest.mark.unit

BASE = SimulationConfig(
    arrival_mode=ArrivalMode.SCHEDULED,
    productivity_noise_cv=0.0,
    efficiency_by_crane_count=[1.0],
    berthing_duration_h=1.0,
    unberthing_duration_h=0.5,
    initial_backlog_ratio=0.0,
    gate_batches_per_lot=1,
    export_lead_days=FloatRange(min=0.5, max=0.5),
    import_dwell_days=FloatRange(min=1.0, max=1.0),
    handling_batch_moves=50,
    congestion_queue_threshold=1,
)


def terminal(
    vessels: list[tuple[str, float, int, int, int, float]],
    *,
    berths: list[tuple[str, float, float]] = (("B1", 300, 13),),
    cranes: list[tuple[str, float]] = (("QC1", 10.0),),
    capacity: int = 10_000,
    maintenance: list[MaintenanceRec] = (),
) -> TerminalDataset:
    """vessels: (code, length_m, priority, import, export, eta_h)."""
    ds = TerminalDataset(start_time=datetime(2026, 1, 1, tzinfo=UTC), horizon_h=48)
    ds.berths = [BerthRec(c, c, length, depth, 0) for c, length, depth in berths]
    ds.cranes = [CraneRec(c, c, p) for c, p in cranes]
    ds.yard_zones = [YardZoneRec("Y1", "Yard", capacity, 0)]
    ds.vessels = [
        VesselRec(c, c, VesselClass.OTHER, length, 30, 9, 1000, prio)
        for c, length, prio, _, _, _ in vessels
    ]
    ds.visits = [
        VisitRec(f"VIS-{c}", c, eta, imp, exp, VisitStatus.SCHEDULED)
        for c, _, _, imp, exp, eta in vessels
    ]
    ds.maintenance = list(maintenance)
    return ds


def outcome(result, code: str):
    return next(v for v in result.visits if v.visit_code == f"VIS-{code}")


def kpis(result) -> dict[str, float | None]:
    return {k.metric: k.value for k in compute_kpis(result.to_kpi_input())}


def assert_verified(result, ds) -> None:
    failed = [c for c in verify(result, ds) if not c.passed]
    assert not failed, failed


# ------------------------------------------------------------------ reference example
def test_two_vessels_one_berth_one_crane_by_hand() -> None:
    # V1: arrives 0, berths 0, moored 1, handles 100 moves at 10/h -> 11, departs 11.5
    # V2: arrives 1, waits until 11.5, moored 12.5, handles to 22.5, departs 23.0
    ds = terminal([("V1", 150, 3, 60, 40, 0.0), ("V2", 150, 3, 60, 40, 1.0)])
    r = simulate(ds, BASE)
    v1, v2 = outcome(r, "V1"), outcome(r, "V2")
    assert (v1.berth_start_h, v1.handling_start_h, v1.handling_end_h, v1.departure_h) == (
        0,
        1,
        11,
        11.5,
    )
    assert (v2.berth_start_h, v2.handling_start_h, v2.handling_end_h, v2.departure_h) == (
        11.5,
        12.5,
        22.5,
        23,
    )
    assert r.end_h == 23 and r.ended_by == "completed"
    assert_verified(r, ds)

    k = kpis(r)
    assert k["avg_waiting_time_h"] == pytest.approx(5.25)  # (0 + 10.5) / 2
    assert k["max_waiting_time_h"] == pytest.approx(10.5)
    assert k["waiting_vessel_count"] == 1
    assert k["avg_turnaround_time_h"] == pytest.approx(16.75)  # (11.5 + 22) / 2
    assert k["avg_service_time_h"] == pytest.approx(10)
    assert k["berth_occupancy_rate_pct"] == pytest.approx(100.0)  # 23 / (1 x 23)
    assert k["crane_utilization_pct"] == pytest.approx(100 * 20 / 23)
    assert k["crane_productivity_moves_per_hour"] == pytest.approx(10)
    assert k["throughput_moves"] == 200
    assert k["avg_queue_length"] == pytest.approx(10.5 / 23)
    assert k["congestion_duration_h"] == pytest.approx(10.5)  # threshold 1


def test_event_flow_follows_the_specified_sequence() -> None:
    ds = terminal([("V1", 150, 3, 60, 40, 0.0), ("V2", 150, 3, 60, 40, 1.0)])
    r = simulate(ds, BASE)
    flow = [e.event_type for e in r.events if e.visit_code == "VIS-V2" and e.event_type in {
        EventType.VESSEL_ARRIVAL, EventType.WAITING_FOR_BERTH, EventType.BERTHING_START,
        EventType.BERTHING_COMPLETE, EventType.CRANE_ASSIGNED, EventType.HANDLING_START,
        EventType.YARD_TRANSFER, EventType.HANDLING_COMPLETE, EventType.VESSEL_DEPARTURE}]  # fmt: skip
    dedup = [t for i, t in enumerate(flow) if i == 0 or t != flow[i - 1]]
    assert dedup == [
        EventType.VESSEL_ARRIVAL, EventType.WAITING_FOR_BERTH, EventType.BERTHING_START,
        EventType.BERTHING_COMPLETE, EventType.CRANE_ASSIGNED, EventType.HANDLING_START,
        EventType.YARD_TRANSFER, EventType.HANDLING_COMPLETE, EventType.VESSEL_DEPARTURE,
    ]  # fmt: skip
    transfers = [(e.quantity, e.details["direction"]) for e in r.events
                 if e.visit_code == "VIS-V2" and e.event_type is EventType.YARD_TRANSFER]  # fmt: skip
    assert transfers == [(50, "DISCHARGE"), (10, "DISCHARGE"), (40, "LOAD")]  # discharge first


# ------------------------------------------------------------------ strategies
def test_priority_strategy_reorders_the_queue_but_fifo_does_not() -> None:
    vessels = [("V1", 150, 3, 50, 0, 0.0), ("V2", 150, 3, 50, 0, 1.0), ("V3", 150, 1, 50, 0, 2.0)]
    fifo = simulate(terminal(vessels), BASE)
    prio = simulate(terminal(vessels), BASE.model_copy(update={"strategy": Strategy.PRIORITY}))
    order = lambda r: [v.visit_code for v in sorted(r.visits, key=lambda v: v.berth_start_h)]  # noqa: E731
    assert order(fifo) == ["VIS-V1", "VIS-V2", "VIS-V3"]
    assert order(prio) == ["VIS-V1", "VIS-V3", "VIS-V2"]  # V3 (priority 1) overtakes V2
    assert outcome(prio, "V1").berth_start_h == 0  # non-preemptive: V1 is never displaced


def test_berth_compatibility_and_first_fit() -> None:
    berths = [("SMALL", 200, 10), ("BIG", 350, 14)]
    vessels = [
        ("BIG1", 300, 3, 50, 0, 0.0),  # only BIG fits
        ("BIG2", 300, 3, 50, 0, 1.0),  # waits for BIG although SMALL is free
        ("SM1", 150, 3, 50, 0, 2.0),  # takes SMALL immediately (not blocked by BIG2)
    ]
    ds = terminal(vessels, berths=berths, cranes=[("QC1", 10), ("QC2", 10)])
    r = simulate(ds, BASE)
    assert outcome(r, "BIG1").berth_code == "BIG"
    # BIG1 (300 m) gets both cranes: 50 moves at 20/h -> moored 1, done 3.5, departs 4.0
    assert outcome(r, "BIG2").berth_code == "BIG" and outcome(
        r, "BIG2"
    ).berth_start_h == pytest.approx(4.0)
    assert outcome(r, "SM1").berth_code == "SMALL" and outcome(r, "SM1").berth_start_h == 2
    assert_verified(r, ds)


def test_best_fit_berth_choice() -> None:
    ds = terminal([("SM", 150, 3, 50, 0, 0.0)], berths=[("BIG", 350, 14), ("SMALL", 200, 10)])
    assert outcome(simulate(ds, BASE), "SM").berth_code == "SMALL"


# ------------------------------------------------------------------ failures and repairs
def test_crane_failure_interrupts_handling_exactly() -> None:
    # 100 moves at 10/h from t=1; crane down [3, 5): 20 moves done, resumes at 5, ends 13
    down = [MaintenanceRec(ResourceType.CRANE, "QC1", MaintenanceType.FAILURE, 3, 5)]
    ds = terminal([("V1", 150, 3, 100, 0, 0.0)], maintenance=down)
    r = simulate(ds, BASE)
    v = outcome(r, "V1")
    assert v.handling_end_h == pytest.approx(13) and v.departure_h == pytest.approx(13.5)
    spans = [(a.start_h, a.end_h, a.moves) for a in r.crane_assignments]
    assert spans == [(1, 3, 20), (5, 13, 80)]
    assert v.crane_wait_h == pytest.approx(2)
    assert_verified(r, ds)


def test_spare_crane_replaces_a_failed_one() -> None:
    cranes = [("QA", 10), ("QB", 10), ("QC", 10)]
    down = [MaintenanceRec(ResourceType.CRANE, "QA", MaintenanceType.PLANNED_MAINTENANCE, 3, 50)]
    cfg = BASE.model_copy(update={"efficiency_by_crane_count": [1.0, 1.0]})
    ds = terminal([("V1", 150, 3, 100, 0, 0.0)], cranes=cranes, maintenance=down)  # wants 2 cranes
    r = simulate(ds, cfg)
    spans = sorted((a.resource, a.start_h, a.end_h) for a in r.crane_assignments)
    assert spans == [("QA", 1, 3), ("QB", 1, 6), ("QC", 3, 6)]  # 100 moves at 20/h -> ends at 6
    assert outcome(r, "V1").handling_end_h == pytest.approx(6)
    assert_verified(r, ds)


def test_berth_closure_is_known_in_advance() -> None:
    closure = [MaintenanceRec(ResourceType.BERTH, "B1", MaintenanceType.CLOSURE, 5, 10)]
    # Long call (1 + 10 + 0.5 h) cannot finish before 5 -> waits until reopening at 10
    long_call = simulate(terminal([("V1", 150, 3, 100, 0, 0.0)], maintenance=closure), BASE)
    assert outcome(long_call, "V1").berth_start_h == 10
    # Short call (1 + 2 + 0.5 h) fits before the closure -> berths immediately
    short_call = simulate(terminal([("V1", 150, 3, 20, 0, 0.0)], maintenance=closure), BASE)
    assert outcome(short_call, "V1").berth_start_h == 0
    assert not short_call.closure_overruns


# ------------------------------------------------------------------ yard
def test_yard_capacity_blocks_discharge_until_space_frees() -> None:
    # Capacity 100 with a 90-container backlog leaving at t=24: the 50-move discharge batch
    # needs 50 slots, so it is blocked from 1 to 24, then takes 24 -> 29.
    cfg = BASE.model_copy(update={"initial_backlog_ratio": 0.9, "initial_clearance_days": 1.0})
    ds = terminal([("V1", 150, 3, 50, 0, 0.0)], capacity=100)
    r = simulate(ds, cfg)
    v = outcome(r, "V1")
    assert v.yard_blocked_h == pytest.approx(23)
    assert v.handling_end_h == pytest.approx(29)
    blocked = [
        e.time_h
        for e in r.events
        if e.event_type in (EventType.YARD_BLOCKED, EventType.YARD_UNBLOCKED)
    ]
    assert blocked == [1, 24]
    assert max(o for _, o in r.yard_series) <= 100
    assert kpis(r)["yard_blocking_time_h"] == pytest.approx(23)
    assert_verified(r, ds)


def test_loading_waits_for_export_containers() -> None:
    # Arrives at 0 but the export lot (ETA 48, lead 0.5 day) only gates in at t = 36
    ds = terminal([("V1", 150, 3, 0, 50, 48.0)])
    ds.visits[0] = replace(ds.visits[0], ata_h=0.0, status=VisitStatus.ARRIVED)
    r = simulate(ds, BASE.model_copy(update={"arrival_mode": ArrivalMode.ACTUAL}))
    v = outcome(r, "V1")
    assert v.arrival_h == 0 and v.export_wait_h == pytest.approx(35)
    assert v.handling_end_h == pytest.approx(41)  # 36 + 50 / 10
    assert_verified(r, ds)


# ------------------------------------------------------------------ run control
def test_cutoff_reports_an_incomplete_horizon() -> None:
    ds = terminal([("V1", 150, 3, 60, 40, 0.0), ("V2", 150, 3, 60, 40, 1.0)])
    r = simulate(ds, BASE.model_copy(update={"max_time_h": 5.0}))
    assert r.ended_by == "cutoff" and r.end_h == 5
    k = {x.metric: x for x in compute_kpis(r.to_kpi_input())}
    assert k["vessels_in_system_at_end"].value == 2
    assert (
        k["avg_turnaround_time_h"].value is None and "reason" in k["avg_turnaround_time_h"].details
    )
    assert k["avg_waiting_time_h"].details["censored_still_waiting"] == 1
    assert_verified(r, ds)


def test_invalid_inputs_are_rejected() -> None:
    with pytest.raises(SimulationInputError, match="fit no available berth"):
        simulate(terminal([("HUGE", 400, 3, 10, 0, 0.0)]), BASE)
    with pytest.raises(SimulationInputError, match="OPERATIONAL crane"):
        simulate(terminal([("V1", 150, 3, 10, 0, 0.0)], cranes=[]), BASE)


# ------------------------------------------------------------------ reproducibility
def _signature(r) -> list[tuple]:
    return [
        (e.time_h, e.event_type, e.visit_code, e.berth_code, e.crane_code, e.quantity)
        for e in r.events
    ]


def test_runs_are_reproducible_and_isolated() -> None:
    tc = profile_config("disruption", seed=4)
    ds = generate_dataset(tc)
    cfg = SimulationConfig.from_terminal_config(tc, seed=9, failure_mtbf_h=80.0)
    first = simulate(ds, cfg)
    simulate(ds, cfg.model_copy(update={"seed": 10}))  # unrelated run in between
    again = simulate(ds, cfg)
    assert _signature(first) == _signature(again)
    other = simulate(ds, cfg.model_copy(update={"seed": 10}))
    assert _signature(first) != _signature(other)


def test_strategies_share_common_random_numbers() -> None:
    tc = profile_config("peak", seed=2)
    ds = generate_dataset(tc)
    cfg = SimulationConfig.from_terminal_config(
        tc, seed=3, arrival_mode=ArrivalMode.SCHEDULED_WITH_NOISE
    )
    a = simulate(ds, cfg)
    b = simulate(ds, cfg.model_copy(update={"strategy": Strategy.PRIORITY}))
    assert [v.arrival_h for v in a.visits] == [v.arrival_h for v in b.visits]


# ------------------------------------------------------------------ verification at scale
@pytest.mark.parametrize("profile", ["normal", "peak", "disruption"])
@pytest.mark.parametrize("strategy", ["FIFO", "PRIORITY"])
def test_generated_datasets_pass_every_check(profile: str, strategy: str) -> None:
    for seed in range(5):
        tc = profile_config(profile, seed=seed)
        ds = generate_dataset(tc)
        for extra in (
            {},
            {"failure_mtbf_h": 60.0, "arrival_mode": ArrivalMode.SCHEDULED_WITH_NOISE},
        ):
            cfg = SimulationConfig.from_terminal_config(tc, strategy=strategy, seed=seed, **extra)
            r = simulate(ds, cfg)
            assert r.ended_by == "completed"
            assert_verified(r, ds)


def test_verification_detects_injected_violations() -> None:
    ds = terminal([("V1", 150, 3, 60, 40, 0.0), ("V2", 150, 3, 60, 40, 1.0)])
    r = simulate(ds, BASE)
    first = r.crane_assignments[0]
    r.crane_assignments.append(replace(first, visit_code="VIS-V2", start_h=first.start_h + 1))
    r.berth_occupations.append(replace(r.berth_occupations[0], visit_code="VIS-V2"))
    r.yard_series.append((5.0, 20_000))
    failed = {c.name for c in verify(r, ds) if not c.passed}
    assert {"crane_exclusive", "berth_exclusive", "yard_capacity", "moves_conservation"} <= failed


# ------------------------------------------------------------------ conservation laws
@pytest.mark.parametrize("profile", ["normal", "peak", "disruption"])
def test_littles_law_and_occupation_identities(profile: str) -> None:
    """Area under the queue curve = sum of waits (Little's law, exact over a closed run);
    berth busy time = sum(departure - berth start)."""
    for seed in range(5):
        tc = profile_config(profile, seed=seed)
        ds = generate_dataset(tc)
        r = simulate(ds, SimulationConfig.from_terminal_config(tc, seed=seed, failure_mtbf_h=100.0))
        k = kpis(r)
        waits = sum(v.waiting_h for v in r.visits)
        # KPI values are stored with 6 decimals: tolerance scales with the window length
        assert k["avg_queue_length"] * r.end_h == pytest.approx(waits, abs=r.end_h * 1e-6)
        busy = sum(o.end_h - o.start_h for o in r.berth_occupations)
        assert busy == pytest.approx(sum(v.departure_h - v.berth_start_h for v in r.visits))
        assert k["berth_occupancy_rate_pct"] == pytest.approx(
            100 * busy / (len(r.berth_codes) * r.end_h), abs=1e-4
        )
