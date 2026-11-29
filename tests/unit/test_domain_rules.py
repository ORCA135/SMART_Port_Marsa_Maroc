"""Unit tests for the physical / logical domain rules."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from intelligence.domain.rules import (
    berth_fits_vessel,
    crane_efficiency,
    desired_crane_count,
    handling_duration_h,
    intervals_overlap,
    visit_timeline_issues,
)

pytestmark = pytest.mark.unit


@pytest.mark.parametrize(
    ("length", "draft", "expected"),
    [
        (290.0, 11.5, True),  # exactly on both margins (300 - 10, 12.5 - 1)
        (290.1, 11.5, False),  # too long by 0.1 m
        (290.0, 11.6, False),  # too deep by 0.1 m
        (100.0, 5.0, True),
    ],
)
def test_berth_fits_vessel_respects_both_margins(
    length: float, draft: float, expected: bool
) -> None:
    assert (
        berth_fits_vessel(
            berth_length_m=300,
            berth_depth_m=12.5,
            vessel_length_m=length,
            vessel_draft_m=draft,
            length_margin_m=10,
            under_keel_clearance_m=1.0,
        )
        is expected
    )


def test_handling_duration_formula() -> None:
    # 600 moves, two cranes at 25 mv/h, interference 0.95 -> 600 / (50 * 0.95) h
    d = handling_duration_h(
        moves=600, crane_productivities=[25, 25], efficiency_by_count=[1.0, 0.95, 0.9]
    )
    assert d == pytest.approx(600 / 47.5)


def test_handling_duration_with_multiplier_and_noise() -> None:
    d = handling_duration_h(
        moves=300,
        crane_productivities=[30],
        efficiency_by_count=[1.0],
        productivity_multiplier=0.5,
        noise_factor=2.0,
    )
    assert d == pytest.approx(10.0)


def test_handling_duration_edge_cases() -> None:
    assert handling_duration_h(moves=0, crane_productivities=[25], efficiency_by_count=[1]) == 0
    with pytest.raises(ValueError):
        handling_duration_h(moves=10, crane_productivities=[], efficiency_by_count=[1])
    with pytest.raises(ValueError):
        handling_duration_h(moves=-1, crane_productivities=[25], efficiency_by_count=[1])


def test_crane_efficiency_reuses_last_factor() -> None:
    assert crane_efficiency(1, [1.0, 0.9]) == 1.0
    assert crane_efficiency(5, [1.0, 0.9]) == 0.9
    with pytest.raises(ValueError):
        crane_efficiency(0, [1.0])


@pytest.mark.parametrize(("length", "expected"), [(100, 1), (150, 2), (230, 3), (330, 3), (40, 1)])
def test_desired_crane_count_is_clamped(length: float, expected: int) -> None:
    assert (
        desired_crane_count(vessel_length_m=length, crane_spacing_m=70, min_cranes=1, max_cranes=3)
        == expected
    )


def test_intervals_are_half_open() -> None:
    assert intervals_overlap(0, 10, 5, 15)
    assert not intervals_overlap(0, 10, 10, 20)  # touching is not overlapping
    t0 = datetime(2026, 1, 1, tzinfo=UTC)
    assert intervals_overlap(
        t0, t0 + timedelta(hours=2), t0 + timedelta(hours=1), t0 + timedelta(hours=3)
    )


def _t(h: float) -> datetime:
    return datetime(2026, 1, 1, tzinfo=UTC) + timedelta(hours=h)


def test_visit_timeline_valid_departed() -> None:
    assert (
        visit_timeline_issues(
            status="DEPARTED",
            ata=_t(0),
            berthing_time=_t(2),
            handling_start=_t(3),
            handling_end=_t(10),
            departure_time=_t(11),
        )
        == []
    )


def test_visit_timeline_detects_ordering_gap_and_status() -> None:
    issues = visit_timeline_issues(
        status="SCHEDULED",
        ata=_t(5),
        berthing_time=_t(2),  # before ATA
        handling_start=None,
        handling_end=_t(10),  # set although handling_start missing
        departure_time=None,
    )
    text = " | ".join(issues)
    assert "berthing_time must not be earlier than ata" in text
    assert "handling_end is set but handling_start is missing" in text
    assert "status SCHEDULED is inconsistent with ata being set" in text


def test_visit_timeline_status_requirements() -> None:
    issues = visit_timeline_issues(
        status="IN_SERVICE",
        ata=_t(0),
        berthing_time=None,
        handling_start=None,
        handling_end=None,
        departure_time=None,
    )
    assert "status IN_SERVICE requires berthing_time" in issues
