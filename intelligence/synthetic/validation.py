"""Dataset validation: physical, temporal, capacity and conservation checks.

The validator is independent of the generator. It is applied:
* to every generated dataset *before* it is stored (invalid datasets are rejected);
* to persisted datasets on demand (after manual edits or CSV imports).

Errors make a dataset INVALID. Warnings flag plausible-but-notable situations.
Statistics describe the dataset itself (e.g. waiting times of the generator's FIFO
log). They are not KPIs of an optimised or simulated plan.
"""

from __future__ import annotations

import statistics
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass, field
from typing import Any

from intelligence.domain.enums import (
    CraneStatus,
    MaintenanceType,
    ResourceType,
    ValidationStatus,
    VisitStatus,
    YardEventType,
)
from intelligence.domain.records import TerminalDataset
from intelligence.domain.rules import berth_fits_vessel, visit_timeline_issues
from intelligence.synthetic.config import TerminalConfig

EPS_H = 1e-6  # tolerance (hours) for float comparisons of timestamps
MAX_ISSUES_PER_CODE = 25
LONG_WAIT_WARNING_H = 7 * 24.0

_SERVED = {VisitStatus.BERTHED, VisitStatus.IN_SERVICE, VisitStatus.COMPLETED, VisitStatus.DEPARTED}
_HANDLED = {VisitStatus.IN_SERVICE, VisitStatus.COMPLETED, VisitStatus.DEPARTED}
_FINISHED = {VisitStatus.COMPLETED, VisitStatus.DEPARTED}


@dataclass(frozen=True)
class ValidationRules:
    length_margin_m: float
    under_keel_clearance_m: float
    min_cranes_per_vessel: int
    max_cranes_per_vessel: int
    allow_yard_overflow: bool = False

    @classmethod
    def from_config(cls, config: TerminalConfig) -> ValidationRules:
        return cls(
            length_margin_m=config.safety.length_margin_m,
            under_keel_clearance_m=config.safety.under_keel_clearance_m,
            min_cranes_per_vessel=config.cranes.min_cranes_per_vessel,
            max_cranes_per_vessel=config.cranes.max_cranes_per_vessel,
            allow_yard_overflow=config.yard.allow_overflow,
        )


@dataclass
class Issue:
    code: str
    message: str
    entity: str | None = None


@dataclass
class ValidationReport:
    errors: list[Issue] = field(default_factory=list)
    warnings: list[Issue] = field(default_factory=list)
    stats: dict[str, Any] = field(default_factory=dict)
    suppressed: dict[str, int] = field(default_factory=dict)
    error_counts: Counter = field(default_factory=Counter)
    warning_counts: Counter = field(default_factory=Counter)

    @property
    def status(self) -> ValidationStatus:
        if self.errors:
            return ValidationStatus.INVALID
        if self.warnings:
            return ValidationStatus.VALID_WITH_WARNINGS
        return ValidationStatus.VALID

    @property
    def is_valid(self) -> bool:
        return not self.errors

    def _add(
        self, bucket: list[Issue], counts: Counter, code: str, message: str, entity: str | None
    ) -> None:
        counts[code] += 1
        if counts[code] <= MAX_ISSUES_PER_CODE:
            bucket.append(Issue(code, message, entity))
        else:
            self.suppressed[code] = counts[code] - MAX_ISSUES_PER_CODE

    def error(self, code: str, message: str, entity: str | None = None) -> None:
        self._add(self.errors, self.error_counts, code, message, entity)

    def warn(self, code: str, message: str, entity: str | None = None) -> None:
        self._add(self.warnings, self.warning_counts, code, message, entity)

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": self.status.value,
            "error_count": sum(self.error_counts.values()),
            "warning_count": sum(self.warning_counts.values()),
            "errors": [asdict(e) for e in self.errors],
            "warnings": [asdict(w) for w in self.warnings],
            "suppressed": dict(self.suppressed),
            "stats": self.stats,
        }


def _duplicates(codes: list[str]) -> list[str]:
    return [c for c, n in Counter(codes).items() if n > 1]


def _overlaps(intervals: list[tuple[float, float, str]]) -> list[tuple[str, str]]:
    """Pairs of overlapping half-open intervals (sweep after sorting by start)."""
    clashes: list[tuple[str, str]] = []
    ordered = sorted(intervals)
    active: list[tuple[float, str]] = []  # (end, label)
    for start, end, label in ordered:
        active = [(e, lab) for e, lab in active if e > start + EPS_H]
        clashes.extend((lab, label) for _, lab in active)
        active.append((end, label))
    return clashes


def validate_dataset(ds: TerminalDataset, rules: ValidationRules) -> ValidationReport:
    r = ValidationReport()
    berths = {b.code: b for b in ds.berths}
    cranes = {c.code: c for c in ds.cranes}
    zones = {z.code: z for z in ds.yard_zones}
    vessels = {v.code: v for v in ds.vessels}
    visits = {v.code: v for v in ds.visits}

    # ---- identity -----------------------------------------------------------------
    for label, codes in (
        ("berth", [b.code for b in ds.berths]),
        ("crane", [c.code for c in ds.cranes]),
        ("yard zone", [z.code for z in ds.yard_zones]),
        ("vessel", [v.code for v in ds.vessels]),
        ("visit", [v.code for v in ds.visits]),
    ):
        for dup in _duplicates(codes):
            r.error("duplicate_code", f"duplicate {label} code {dup!r}", dup)

    # ---- infrastructure -------------------------------------------------------------
    for z in ds.yard_zones:
        if z.initial_occupancy < 0 or z.initial_occupancy > z.capacity:
            r.error(
                "yard_initial_occupancy",
                f"zone {z.code} initial occupancy outside [0, capacity]",
                z.code,
            )

    def fits(berth_code: str, vessel_code: str) -> bool:
        b, v = berths[berth_code], vessels[vessel_code]
        return berth_fits_vessel(
            berth_length_m=b.length_m,
            berth_depth_m=b.depth_m,
            vessel_length_m=v.length_m,
            vessel_draft_m=v.draft_m,
            length_margin_m=rules.length_margin_m,
            under_keel_clearance_m=rules.under_keel_clearance_m,
        )

    for v in ds.vessels:
        if not any(fits(b, v.code) for b in berths):
            r.error(
                "vessel_fits_no_berth",
                f"vessel {v.code} fits no berth with the safety margins",
                v.code,
            )

    # ---- visits ---------------------------------------------------------------------
    for visit in ds.visits:
        if visit.vessel_code not in vessels:
            r.error(
                "unknown_reference", f"visit {visit.code} references unknown vessel", visit.code
            )
        if visit.import_moves < 0 or visit.export_moves < 0:
            r.error("negative_moves", f"visit {visit.code} has negative moves", visit.code)
        to_dt = ds.to_datetime
        for issue in visit_timeline_issues(
            status=visit.status.value,
            ata=None if visit.ata_h is None else to_dt(visit.ata_h),
            berthing_time=None if visit.berthing_h is None else to_dt(visit.berthing_h),
            handling_start=None
            if visit.handling_start_h is None
            else to_dt(visit.handling_start_h),
            handling_end=None if visit.handling_end_h is None else to_dt(visit.handling_end_h),
            departure_time=None if visit.departure_h is None else to_dt(visit.departure_h),
        ):
            r.error("visit_timeline", f"visit {visit.code}: {issue}", visit.code)

    # ---- berth assignments ------------------------------------------------------------
    per_berth: dict[str, list[tuple[float, float, str]]] = defaultdict(list)
    ba_by_visit: dict[str, list] = defaultdict(list)
    for a in ds.berth_assignments:
        label = f"{a.visit_code}@{a.berth_code}"
        if a.visit_code not in visits or a.berth_code not in berths:
            r.error("unknown_reference", f"berth assignment {label} has unknown references", label)
            continue
        if a.end_h <= a.start_h:
            r.error(
                "non_positive_duration", f"berth assignment {label} ends before it starts", label
            )
        visit = visits[a.visit_code]
        if visit.vessel_code in vessels and not fits(a.berth_code, visit.vessel_code):
            r.error(
                "incompatible_berth",
                f"vessel of {a.visit_code} does not fit berth {a.berth_code} (margins)",
                label,
            )
        if visit.berthing_h is not None and abs(a.start_h - visit.berthing_h) > EPS_H:
            r.error(
                "berth_assignment_mismatch",
                f"{label} start differs from visit berthing time",
                label,
            )
        if visit.departure_h is not None and abs(a.end_h - visit.departure_h) > EPS_H:
            r.error(
                "berth_assignment_mismatch", f"{label} end differs from visit departure time", label
            )
        per_berth[a.berth_code].append((a.start_h, a.end_h, label))
        ba_by_visit[a.visit_code].append(a)

    for code, intervals in per_berth.items():
        for first, second in _overlaps(intervals):
            r.error("berth_overlap", f"berth {code} double-booked: {first} and {second}", code)

    closures = [m for m in ds.maintenance if m.resource_type is ResourceType.BERTH]
    for m in closures:
        for s, e, label in per_berth.get(m.resource_code, []):
            if s < m.end_h - EPS_H and m.start_h < e - EPS_H:
                r.error(
                    "berth_unavailable",
                    f"{label} overlaps a closure of berth {m.resource_code}",
                    label,
                )

    for visit in ds.visits:
        n = len(ba_by_visit.get(visit.code, []))
        if visit.status in _SERVED and n != 1:
            r.error(
                "missing_berth_assignment",
                f"visit {visit.code} ({visit.status}) has {n} berth assignments",
                visit.code,
            )
        if visit.status not in _SERVED and n:
            r.warn(
                "unexpected_assignment",
                f"visit {visit.code} ({visit.status}) already has a berth assignment",
                visit.code,
            )

    # ---- crane assignments --------------------------------------------------------------
    per_crane: dict[str, list[tuple[float, float, str]]] = defaultdict(list)
    ca_by_visit: dict[str, list] = defaultdict(list)
    for a in ds.crane_assignments:
        label = f"{a.visit_code}@{a.crane_code}"
        if a.visit_code not in visits or a.crane_code not in cranes:
            r.error("unknown_reference", f"crane assignment {label} has unknown references", label)
            continue
        if a.end_h <= a.start_h:
            r.error(
                "non_positive_duration", f"crane assignment {label} ends before it starts", label
            )
        if a.moves_handled < 0:
            r.error("negative_moves", f"crane assignment {label} has negative moves", label)
        visit = visits[a.visit_code]
        if visit.handling_start_h is not None and a.start_h < visit.handling_start_h - EPS_H:
            r.error("crane_outside_handling", f"{label} starts before handling starts", label)
        if visit.handling_end_h is not None and a.end_h > visit.handling_end_h + EPS_H:
            r.error("crane_outside_handling", f"{label} ends after handling ends", label)
        if cranes[a.crane_code].status is not CraneStatus.OPERATIONAL:
            r.warn(
                "crane_status", f"{label}: crane is currently {cranes[a.crane_code].status}", label
            )
        per_crane[a.crane_code].append((a.start_h, a.end_h, label))
        ca_by_visit[a.visit_code].append(a)

    for code, intervals in per_crane.items():
        for first, second in _overlaps(intervals):
            r.error("crane_overlap", f"crane {code} double-booked: {first} and {second}", code)

    crane_down = [m for m in ds.maintenance if m.resource_type is ResourceType.CRANE]
    for m in crane_down:
        for s, e, label in per_crane.get(m.resource_code, []):
            if s < m.end_h - EPS_H and m.start_h < e - EPS_H:
                r.error(
                    "crane_unavailable",
                    f"{label} overlaps {m.event_type.value} of crane {m.resource_code}",
                    label,
                )

    for visit in ds.visits:
        assigned = ca_by_visit.get(visit.code, [])
        if visit.status in _HANDLED and visit.moves > 0:
            # peak concurrency of cranes on this vessel
            points = sorted(
                [(a.start_h, 1) for a in assigned] + [(a.end_h, -1) for a in assigned],
                key=lambda p: (p[0], p[1]),
            )
            level = peak = 0
            for _, d in points:
                level += d
                peak = max(peak, level)
            if peak < rules.min_cranes_per_vessel:
                r.error(
                    "crane_count", f"visit {visit.code} has {peak} cranes (< minimum)", visit.code
                )
            if peak > rules.max_cranes_per_vessel:
                r.error(
                    "crane_count",
                    f"visit {visit.code} has {peak} simultaneous cranes (> maximum)",
                    visit.code,
                )
        if visit.status in _FINISHED and assigned:
            handled = sum(a.moves_handled for a in assigned)
            if handled != visit.moves:
                r.error(
                    "moves_conservation",
                    f"visit {visit.code}: cranes handled {handled} of {visit.moves} moves",
                    visit.code,
                )

    # ---- maintenance ----------------------------------------------------------------------
    for m in ds.maintenance:
        label = f"{m.event_type.value}:{m.resource_code}@{m.start_h:.2f}"
        if m.end_h <= m.start_h:
            r.error("non_positive_duration", f"maintenance {label} ends before it starts", label)
        known = cranes if m.resource_type is ResourceType.CRANE else berths
        if m.resource_code not in known:
            r.error("unknown_reference", f"maintenance {label} references unknown resource", label)
        if m.resource_type is ResourceType.BERTH and m.event_type is not MaintenanceType.CLOSURE:
            r.warn("maintenance_type", f"berth event {label} is not a CLOSURE", label)

    # ---- yard ---------------------------------------------------------------------------------
    _validate_yard(ds, r, zones, visits, rules)

    # ---- statistics -------------------------------------------------------------------------
    waits = [
        v.berthing_h - v.ata_h
        for v in ds.visits
        if v.berthing_h is not None and v.ata_h is not None
    ]
    for v in ds.visits:
        if (
            v.berthing_h is not None
            and v.ata_h is not None
            and v.berthing_h - v.ata_h > LONG_WAIT_WARNING_H
        ):
            r.warn(
                "long_wait",
                f"visit {v.code} waits {(v.berthing_h - v.ata_h) / 24:.1f} days: demand may exceed "
                "berth/crane capacity under the FIFO rule",
                v.code,
            )
    departures = [v.departure_h for v in ds.visits if v.departure_h is not None]
    r.stats.update(
        {
            "berths": len(ds.berths),
            "cranes": len(ds.cranes),
            "yard_zones": len(ds.yard_zones),
            "yard_capacity": sum(z.capacity for z in ds.yard_zones),
            "vessels": len(ds.vessels),
            "visits": len(ds.visits),
            "total_moves": sum(v.moves for v in ds.visits),
            "berth_assignments": len(ds.berth_assignments),
            "crane_assignments": len(ds.crane_assignments),
            "maintenance_events": len(ds.maintenance),
            "crane_failures": sum(
                1 for m in ds.maintenance if m.event_type is MaintenanceType.FAILURE
            ),
            "yard_events": len(ds.yard_events),
            "horizon_h": ds.horizon_h,
            "last_departure_h": max(departures) if departures else None,
            "log_mean_waiting_h": round(statistics.fmean(waits), 3) if waits else None,
            "log_max_waiting_h": round(max(waits), 3) if waits else None,
            "statistics_note": "Descriptive statistics of the dataset's own operations log "
            "(greedy FIFO dispatch for generated data). Not optimisation or simulation KPIs.",
        }
    )
    return r


def _validate_yard(ds, r: ValidationReport, zones, visits, rules: ValidationRules) -> None:
    if not ds.yard_events:
        return
    order = {
        YardEventType.GATE_OUT: 0,
        YardEventType.LOAD: 1,
        YardEventType.DISCHARGE: 2,
        YardEventType.GATE_IN: 3,
    }
    occupancy = {z.code: z.initial_occupancy for z in ds.yard_zones}
    peak = dict(occupancy)
    exceeded: set[str] = set()
    negative: set[str] = set()
    per_visit: dict[tuple[str, YardEventType], int] = defaultdict(int)

    for ev in sorted(ds.yard_events, key=lambda e: (e.time_h, order[e.event_type])):
        if ev.zone_code not in zones:
            r.error(
                "unknown_reference",
                f"yard event references unknown zone {ev.zone_code}",
                ev.zone_code,
            )
            continue
        if ev.container_count <= 0:
            r.error(
                "non_positive_count", f"yard event in {ev.zone_code} has count <= 0", ev.zone_code
            )
        if ev.visit_code is not None and ev.visit_code not in visits:
            r.error(
                "unknown_reference",
                f"yard event references unknown visit {ev.visit_code}",
                ev.visit_code,
            )
        delta = ev.container_count if ev.event_type.is_inbound else -ev.container_count
        occupancy[ev.zone_code] += delta
        peak[ev.zone_code] = max(peak[ev.zone_code], occupancy[ev.zone_code])
        if occupancy[ev.zone_code] < 0 and ev.zone_code not in negative:
            negative.add(ev.zone_code)
            r.error(
                "yard_negative_occupancy",
                f"zone {ev.zone_code} occupancy < 0 at t={ev.time_h:.2f}h",
                ev.zone_code,
            )
        cap = zones[ev.zone_code].capacity
        if occupancy[ev.zone_code] > cap and ev.zone_code not in exceeded:
            exceeded.add(ev.zone_code)
            msg = f"zone {ev.zone_code} exceeds its capacity {cap} at t={ev.time_h:.2f}h"
            if rules.allow_yard_overflow:
                r.warn(
                    "yard_capacity_exceeded", msg + " (overflow explicitly allowed)", ev.zone_code
                )
            else:
                r.error("yard_capacity_exceeded", msg, ev.zone_code)
        if ev.visit_code is not None:
            per_visit[(ev.visit_code, ev.event_type)] += ev.container_count

    for visit in ds.visits:
        if visit.status not in _FINISHED:
            continue
        for etype, expected in (
            (YardEventType.DISCHARGE, visit.import_moves),
            (YardEventType.LOAD, visit.export_moves),
        ):
            got = per_visit.get((visit.code, etype), 0)
            if got != expected:
                r.error(
                    "yard_conservation",
                    f"visit {visit.code}: {etype.value} total {got} != expected {expected}",
                    visit.code,
                )

    total_cap = sum(z.capacity for z in ds.yard_zones)
    r.stats["yard_peak_occupancy_by_zone"] = peak
    r.stats["yard_peak_occupancy_ratio_max_zone"] = (
        round(max(peak[z] / zones[z].capacity for z in peak), 4) if peak else None
    )
    r.stats["yard_final_occupancy"] = sum(occupancy.values())
    r.stats["yard_total_capacity"] = total_cap
