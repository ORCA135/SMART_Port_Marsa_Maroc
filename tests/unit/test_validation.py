"""Validator tests on a small hand-built deterministic example with injected faults."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime

import pytest

from intelligence.domain.enums import (
    MaintenanceType,
    ResourceType,
    ValidationStatus,
    VesselClass,
    VisitStatus,
    YardEventType,
)
from intelligence.domain.records import (
    BerthAssignmentRec,
    BerthRec,
    CraneAssignmentRec,
    CraneRec,
    MaintenanceRec,
    TerminalDataset,
    VesselRec,
    VisitRec,
    YardEventRec,
    YardZoneRec,
)
from intelligence.synthetic.validation import ValidationRules, validate_dataset

pytestmark = pytest.mark.unit

RULES = ValidationRules(
    length_margin_m=10, under_keel_clearance_m=1, min_cranes_per_vessel=1, max_cranes_per_vessel=2
)


def small_dataset() -> TerminalDataset:
    """Two vessels served one after the other on one berth; fully consistent."""
    ds = TerminalDataset(start_time=datetime(2026, 1, 1, tzinfo=UTC), horizon_h=48)
    ds.berths = [BerthRec("B1", "Berth 1", 300, 13, 0)]
    ds.cranes = [CraneRec("QC1", "Crane 1", 25), CraneRec("QC2", "Crane 2", 25)]
    ds.yard_zones = [YardZoneRec("Y1", "Yard 1", capacity=1000, initial_occupancy=100)]
    ds.vessels = [
        VesselRec("V1", "SYN A", VesselClass.REGIONAL, 200, 30, 10, 2000, 2),
        VesselRec("V2", "SYN B", VesselClass.FEEDER, 150, 25, 8, 1000, 3),
    ]
    ds.visits = [
        VisitRec("A", "V1", 0, 100, 50, VisitStatus.DEPARTED, 0, 0, 1, 4, 5),
        VisitRec("B", "V2", 2, 50, 0, VisitStatus.DEPARTED, 2, 5, 6, 8, 9),
    ]
    ds.berth_assignments = [
        BerthAssignmentRec("A", "B1", 0, 5),
        BerthAssignmentRec("B", "B1", 5, 9),  # touches, does not overlap
    ]
    ds.crane_assignments = [
        CraneAssignmentRec("A", "QC1", 1, 4, 75),
        CraneAssignmentRec("A", "QC2", 1, 4, 75),
        CraneAssignmentRec("B", "QC1", 6, 8, 50),
    ]
    ds.maintenance = [MaintenanceRec(ResourceType.CRANE, "QC2", MaintenanceType.FAILURE, 5, 7)]
    ds.yard_events = [
        YardEventRec("Y1", YardEventType.GATE_IN, 0.5, 50, "A"),
        YardEventRec("Y1", YardEventType.DISCHARGE, 4, 100, "A"),
        YardEventRec("Y1", YardEventType.LOAD, 4, 50, "A"),
        YardEventRec("Y1", YardEventType.DISCHARGE, 8, 50, "B"),
        YardEventRec("Y1", YardEventType.GATE_OUT, 20, 150, "A"),
    ]
    return ds


def codes(report) -> set[str]:
    return {e.code for e in report.errors}


def test_reference_example_is_valid() -> None:
    report = validate_dataset(small_dataset(), RULES)
    assert report.status is ValidationStatus.VALID, report.errors
    assert report.stats["log_mean_waiting_h"] == pytest.approx(1.5)  # (0 + 3) / 2


def test_detects_berth_overlap() -> None:
    ds = small_dataset()
    ds.berth_assignments[1] = replace(ds.berth_assignments[1], start_h=4.5)
    ds.visits[1].berthing_h = 4.5
    assert "berth_overlap" in codes(validate_dataset(ds, RULES))


def test_detects_incompatible_berth() -> None:
    ds = small_dataset()
    ds.vessels[0] = replace(ds.vessels[0], length_m=295)  # 295 + 10 > 300
    assert "incompatible_berth" in codes(validate_dataset(ds, RULES))
    assert "vessel_fits_no_berth" in codes(validate_dataset(ds, RULES))


def test_detects_crane_used_during_failure() -> None:
    ds = small_dataset()
    ds.crane_assignments.append(CraneAssignmentRec("B", "QC2", 6, 8, 0))
    assert "crane_unavailable" in codes(validate_dataset(ds, RULES))


def test_detects_crane_double_booking_and_too_many_cranes() -> None:
    ds = small_dataset()
    ds.crane_assignments.append(CraneAssignmentRec("A", "QC1", 2, 3, 0))
    found = codes(validate_dataset(ds, RULES))
    assert "crane_overlap" in found
    assert "crane_count" in found  # 3 simultaneous cranes > max 2


def test_detects_move_conservation_error() -> None:
    ds = small_dataset()
    ds.crane_assignments[0] = replace(ds.crane_assignments[0], moves_handled=10)
    assert "moves_conservation" in codes(validate_dataset(ds, RULES))


def test_detects_yard_overflow_and_allows_it_explicitly() -> None:
    ds = small_dataset()
    ds.yard_zones[0] = replace(ds.yard_zones[0], capacity=200)  # 100 + 50 + 100 > 200
    assert "yard_capacity_exceeded" in codes(validate_dataset(ds, RULES))
    lenient = replace(RULES, allow_yard_overflow=True)
    report = validate_dataset(ds, lenient)
    assert report.is_valid and report.status is ValidationStatus.VALID_WITH_WARNINGS


def test_detects_negative_yard_occupancy_and_conservation() -> None:
    ds = small_dataset()
    ds.yard_events.append(YardEventRec("Y1", YardEventType.GATE_OUT, 0.1, 500, None))
    assert "yard_negative_occupancy" in codes(validate_dataset(ds, RULES))
    ds = small_dataset()
    ds.yard_events = [e for e in ds.yard_events if e.event_type is not YardEventType.LOAD]
    assert "yard_conservation" in codes(validate_dataset(ds, RULES))


def test_detects_timeline_and_reference_errors() -> None:
    ds = small_dataset()
    ds.visits[0].handling_start_h = 0.5  # before berthing at 0? no: berthing is 0 -> ok
    ds.visits[0].handling_end_h = 0.2  # end before start
    ds.berth_assignments.append(BerthAssignmentRec("ZZZ", "B1", 30, 31))
    found = codes(validate_dataset(ds, RULES))
    assert "visit_timeline" in found
    assert "unknown_reference" in found


def test_departed_visit_without_berth_assignment_is_an_error() -> None:
    ds = small_dataset()
    ds.berth_assignments.pop()
    assert "missing_berth_assignment" in codes(validate_dataset(ds, RULES))
