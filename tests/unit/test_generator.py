"""Unit tests for the synthetic generator: reproducibility, consistency, constraints.

The constraint tests implement the scientific checks required by the specification
(section 15) on generated data: no incompatible berth, no berth overlap, no unavailable
crane assignment, no capacity violation, yard occupancy within capacity.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import asdict

import pytest

from intelligence.domain.enums import (
    MaintenanceType,
    ResourceType,
    ValidationStatus,
    VisitStatus,
)
from intelligence.domain.rules import berth_fits_vessel, handling_duration_h
from intelligence.synthetic.config import TerminalConfig, profile_config
from intelligence.synthetic.generator import generate_dataset
from intelligence.synthetic.validation import ValidationRules, validate_dataset
from intelligence.synthetic.yard import EVENT_ORDER

pytestmark = pytest.mark.unit


def _snapshot(ds) -> dict:
    return {
        k: [asdict(x) for x in getattr(ds, k)]
        for k in (
            "berths",
            "cranes",
            "yard_zones",
            "vessels",
            "visits",
            "berth_assignments",
            "crane_assignments",
            "maintenance",
            "yard_events",
        )
    }


# ------------------------------------------------------------------ reproducibility
def test_same_seed_gives_identical_dataset() -> None:
    cfg = profile_config("disruption", seed=99)
    assert _snapshot(generate_dataset(cfg)) == _snapshot(generate_dataset(cfg))


def test_different_seed_gives_different_dataset() -> None:
    a = generate_dataset(profile_config("normal", seed=1))
    b = generate_dataset(profile_config("normal", seed=2))
    assert [v.eta_h for v in a.visits] != [v.eta_h for v in b.visits]


def test_independent_streams_keep_arrivals_when_yard_changes() -> None:
    """Common random numbers: yard parameters do not perturb arrivals or vessels."""
    base = profile_config("normal", seed=5)
    data = base.model_dump()
    data["yard"]["initial_occupancy_ratio"] = 0.1
    data["yard"]["import_dwell_days"] = {"min": 1.0, "max": 2.0}
    other = TerminalConfig.model_validate(data)
    a, b = generate_dataset(base), generate_dataset(other)
    assert [asdict(v) for v in a.vessels] == [asdict(v) for v in b.vessels]
    assert [(v.eta_h, v.ata_h) for v in a.visits] == [(v.eta_h, v.ata_h) for v in b.visits]
    assert [asdict(x) for x in a.berth_assignments] == [asdict(x) for x in b.berth_assignments]


# ------------------------------------------------------------------ validity across seeds
@pytest.mark.parametrize("profile", ["normal", "peak", "disruption"])
def test_profiles_validate_for_many_seeds(profile: str) -> None:
    for seed in range(20):
        cfg = profile_config(profile, seed=seed)
        report = validate_dataset(generate_dataset(cfg), ValidationRules.from_config(cfg))
        assert report.is_valid, (profile, seed, report.errors[:3])
        if profile != "peak":  # peak is the explicit yard-overflow scenario
            assert report.status is ValidationStatus.VALID, (profile, seed, report.warnings[:3])


# ------------------------------------------------------------------ constraint checks
@pytest.fixture(scope="module", params=["normal", "peak", "disruption"])
def generated(request: pytest.FixtureRequest):
    cfg = profile_config(request.param, seed=2026)
    return cfg, generate_dataset(cfg)


def test_demand_matches_configuration(generated) -> None:
    cfg, ds = generated
    assert len(ds.visits) == cfg.demand.effective_visits
    assert all(0 <= v.eta_h <= cfg.demand.horizon_h for v in ds.visits)
    lo = min(vc.moves_per_call.min for vc in cfg.vessel_classes)
    hi = max(vc.moves_per_call.max for vc in cfg.vessel_classes)
    assert all(lo <= v.moves <= hi for v in ds.visits)
    pr = cfg.cranes.productivity_moves_per_hour
    assert all(pr.min <= c.productivity_moves_per_hour <= pr.max for c in ds.cranes)


def test_every_visit_is_served_once_on_a_compatible_berth(generated) -> None:
    cfg, ds = generated
    vessels = {v.code: v for v in ds.vessels}
    berths = {b.code: b for b in ds.berths}
    visits = {v.code: v for v in ds.visits}
    assert sorted(a.visit_code for a in ds.berth_assignments) == sorted(visits)
    for a in ds.berth_assignments:
        vessel, berth = vessels[visits[a.visit_code].vessel_code], berths[a.berth_code]
        assert berth_fits_vessel(
            berth_length_m=berth.length_m,
            berth_depth_m=berth.depth_m,
            vessel_length_m=vessel.length_m,
            vessel_draft_m=vessel.draft_m,
            length_margin_m=cfg.safety.length_margin_m,
            under_keel_clearance_m=cfg.safety.under_keel_clearance_m,
        )
    assert all(v.status is VisitStatus.DEPARTED for v in ds.visits)
    assert all(v.berthing_h >= v.ata_h for v in ds.visits)  # waiting time >= 0


def _assert_no_overlap(intervals: list[tuple[float, float]]) -> None:
    intervals.sort()
    for (_, e1), (s2, _) in zip(intervals, intervals[1:], strict=False):
        assert s2 >= e1 - 1e-9


def test_no_berth_or_crane_double_booking(generated) -> None:
    _, ds = generated
    per_berth, per_crane = defaultdict(list), defaultdict(list)
    for a in ds.berth_assignments:
        per_berth[a.berth_code].append((a.start_h, a.end_h))
    for a in ds.crane_assignments:
        per_crane[a.crane_code].append((a.start_h, a.end_h))
    for intervals in (*per_berth.values(), *per_crane.values()):
        _assert_no_overlap(intervals)


def test_no_assignment_during_downtime_or_closure(generated) -> None:
    _, ds = generated
    for m in ds.maintenance:
        if m.resource_type is ResourceType.CRANE:
            busy = [
                (a.start_h, a.end_h)
                for a in ds.crane_assignments
                if a.crane_code == m.resource_code
            ]
        else:
            busy = [
                (a.start_h, a.end_h)
                for a in ds.berth_assignments
                if a.berth_code == m.resource_code
            ]
        for s, e in busy:
            assert not (s < m.end_h and m.start_h < e), (m, s, e)


def test_crane_counts_and_move_conservation(generated) -> None:
    cfg, ds = generated
    by_visit = defaultdict(list)
    for a in ds.crane_assignments:
        by_visit[a.visit_code].append(a)
    for visit in ds.visits:
        assigned = by_visit[visit.code]
        assert cfg.cranes.min_cranes_per_vessel <= len(assigned) <= cfg.cranes.max_cranes_per_vessel
        assert sum(a.moves_handled for a in assigned) == visit.moves
        assert all(
            a.start_h == visit.handling_start_h and a.end_h == visit.handling_end_h
            for a in assigned
        )


def test_yard_conservation_and_capacity(generated) -> None:
    cfg, ds = generated
    occupancy = {z.code: z.initial_occupancy for z in ds.yard_zones}
    capacity = {z.code: z.capacity for z in ds.yard_zones}
    discharged, loaded = defaultdict(int), defaultdict(int)
    for e in sorted(ds.yard_events, key=lambda e: (e.time_h, EVENT_ORDER[e.event_type])):
        occupancy[e.zone_code] += (
            e.container_count if e.event_type.is_inbound else -e.container_count
        )
        assert occupancy[e.zone_code] >= 0
        if not cfg.yard.allow_overflow:
            assert occupancy[e.zone_code] <= capacity[e.zone_code]
        if e.event_type.value == "DISCHARGE":
            discharged[e.visit_code] += e.container_count
        if e.event_type.value == "LOAD":
            loaded[e.visit_code] += e.container_count
    for v in ds.visits:
        assert discharged[v.code] == v.import_moves
        assert loaded[v.code] == v.export_moves
    assert sum(occupancy.values()) == 0  # every container eventually leaves


def test_disruption_profile_contains_failures_and_closure() -> None:
    ds = generate_dataset(profile_config("disruption", seed=3))
    types = {m.event_type for m in ds.maintenance}
    assert MaintenanceType.FAILURE in types and MaintenanceType.CLOSURE in types


def test_handling_time_follows_the_formula_without_noise() -> None:
    data = profile_config("normal", seed=4).model_dump()
    data["cranes"]["productivity_noise_cv"] = 0.0
    cfg = TerminalConfig.model_validate(data)
    ds = generate_dataset(cfg)
    prod = {c.code: c.productivity_moves_per_hour for c in ds.cranes}
    by_visit = defaultdict(list)
    for a in ds.crane_assignments:
        by_visit[a.visit_code].append(prod[a.crane_code])
    for v in ds.visits:
        expected = handling_duration_h(
            moves=v.moves,
            crane_productivities=by_visit[v.code],
            efficiency_by_count=cfg.cranes.efficiency_by_crane_count,
            productivity_multiplier=cfg.cranes.productivity_multiplier,
        )
        # timestamps are rounded to whole minutes
        assert abs((v.handling_end_h - v.handling_start_h) - expected) <= 1 / 60 + 1e-9


def test_demand_only_mode_produces_scheduled_visits() -> None:
    data = profile_config("normal", seed=8).model_dump()
    data["operations"]["include_operations"] = False
    cfg = TerminalConfig.model_validate(data)
    ds = generate_dataset(cfg)
    assert all(v.status is VisitStatus.SCHEDULED and v.ata_h is None for v in ds.visits)
    assert not ds.berth_assignments and not ds.crane_assignments and not ds.yard_events
    assert validate_dataset(ds, ValidationRules.from_config(cfg)).status is ValidationStatus.VALID
