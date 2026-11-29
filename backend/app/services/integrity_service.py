"""Business-rule checks applied to every CRUD create/update (both DB backends).

Each check receives the *fully merged and schema-validated* entity state and the
existing row (``None`` on create). Violations raise ``UnprocessableError`` (HTTP 422)
with an explanation. On PostgreSQL, overlap rules are also enforced by GiST exclusion
constraints, as a second line of defence.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import UnprocessableError
from app.models import (
    Berth,
    BerthAssignment,
    Crane,
    CraneAssignment,
    Dataset,
    MaintenanceEvent,
    Vessel,
    VesselVisit,
    YardEvent,
    YardZone,
)
from app.services.dataset_service import dataset_config, validation_rules
from intelligence.domain.enums import CraneStatus, ResourceType, YardEventType
from intelligence.domain.rules import berth_fits_vessel

_EVENT_ORDER = {
    YardEventType.GATE_OUT: 0,
    YardEventType.LOAD: 1,
    YardEventType.DISCHARGE: 2,
    YardEventType.GATE_IN: 3,
}


def _fmt(t: datetime) -> str:
    return t.strftime("%Y-%m-%d %H:%M UTC")


def require_in_dataset(db: Session, model, obj_id: int, dataset_id: int, label: str):
    obj = db.get(model, obj_id)
    if obj is None or obj.dataset_id != dataset_id:
        raise UnprocessableError(f"{label} {obj_id} does not exist in dataset {dataset_id}")
    return obj


def _exclude_self(stmt, model, existing):
    return stmt if existing is None else stmt.where(model.id != existing.id)


def _fits(dataset: Dataset, berth: Berth, vessel: Vessel) -> bool:
    rules = validation_rules(dataset)
    return berth_fits_vessel(
        berth_length_m=berth.length_m,
        berth_depth_m=berth.depth_m,
        vessel_length_m=vessel.length_m,
        vessel_draft_m=vessel.draft_m,
        length_margin_m=rules.length_margin_m,
        under_keel_clearance_m=rules.under_keel_clearance_m,
    )


def _fit_message(dataset: Dataset, berth: Berth, vessel: Vessel) -> str:
    rules = validation_rules(dataset)
    return (
        f"vessel {vessel.code} (length {vessel.length_m} m, draft {vessel.draft_m} m) does not fit "
        f"berth {berth.code} (length {berth.length_m} m, depth {berth.depth_m} m) with safety "
        f"margins length +{rules.length_margin_m} m / under-keel clearance "
        f"{rules.under_keel_clearance_m} m"
    )


# --------------------------------------------------------------------------- master data
def check_vessel(db: Session, dataset: Dataset, data: Any, existing: Vessel | None) -> None:
    if existing is None:
        return
    probe = Vessel(code=data.code, length_m=data.length_m, draft_m=data.draft_m)
    stmt = (
        select(BerthAssignment, Berth)
        .join(VesselVisit, VesselVisit.id == BerthAssignment.visit_id)
        .join(Berth, Berth.id == BerthAssignment.berth_id)
        .where(VesselVisit.vessel_id == existing.id)
    )
    for _assignment, berth in db.execute(stmt).all():
        if not _fits(dataset, berth, probe):
            raise UnprocessableError(
                "new dimensions conflict with an existing berth assignment: "
                + _fit_message(dataset, berth, probe)
            )


def check_berth(db: Session, dataset: Dataset, data: Any, existing: Berth | None) -> None:
    if existing is None:
        return
    probe = Berth(code=data.code, length_m=data.length_m, depth_m=data.depth_m)
    stmt = (
        select(Vessel)
        .join(VesselVisit, VesselVisit.vessel_id == Vessel.id)
        .join(BerthAssignment, BerthAssignment.visit_id == VesselVisit.id)
        .where(BerthAssignment.berth_id == existing.id)
    )
    for vessel in db.scalars(stmt).unique():
        if not _fits(dataset, probe, vessel):
            raise UnprocessableError(
                "new dimensions conflict with an existing berth assignment: "
                + _fit_message(dataset, probe, vessel)
            )


def check_crane(db: Session, dataset: Dataset, data: Any, existing: Crane | None) -> None:
    """Crane status is the *current* state; historical assignments remain valid."""


def check_visit(db: Session, dataset: Dataset, data: Any, existing: VesselVisit | None) -> None:
    require_in_dataset(db, Vessel, data.vessel_id, dataset.id, "vessel")


def check_yard_zone(db: Session, dataset: Dataset, data: Any, existing: YardZone | None) -> None:
    if existing is None:
        return
    _check_zone_timeline(
        db, dataset, existing.id, data.capacity, data.initial_occupancy, extra=None, skip_id=None
    )


# --------------------------------------------------------------------------- assignments
def check_berth_assignment(
    db: Session, dataset: Dataset, data: Any, existing: BerthAssignment | None
) -> None:
    visit = require_in_dataset(db, VesselVisit, data.visit_id, dataset.id, "vessel visit")
    berth = require_in_dataset(db, Berth, data.berth_id, dataset.id, "berth")
    vessel = db.get(Vessel, visit.vessel_id)
    if not _fits(dataset, berth, vessel):
        raise UnprocessableError(_fit_message(dataset, berth, vessel))

    other = db.scalar(
        _exclude_self(
            select(BerthAssignment).where(BerthAssignment.visit_id == visit.id),
            BerthAssignment,
            existing,
        )
    )
    if other is not None:
        raise UnprocessableError(
            f"visit {visit.visit_code} already has berth assignment {other.id}"
        )

    clash = db.scalar(
        _exclude_self(
            select(BerthAssignment).where(
                BerthAssignment.berth_id == berth.id,
                BerthAssignment.start_time < data.end_time,
                BerthAssignment.end_time > data.start_time,
            ),
            BerthAssignment,
            existing,
        )
    )
    if clash is not None:
        raise UnprocessableError(
            f"berth {berth.code} is already occupied from {_fmt(clash.start_time)} to "
            f"{_fmt(clash.end_time)} (assignment {clash.id})"
        )
    closure = db.scalar(
        select(MaintenanceEvent).where(
            MaintenanceEvent.berth_id == berth.id,
            MaintenanceEvent.start_time < data.end_time,
            MaintenanceEvent.end_time > data.start_time,
        )
    )
    if closure is not None:
        raise UnprocessableError(
            f"berth {berth.code} is unavailable ({closure.event_type.value}) from "
            f"{_fmt(closure.start_time)} to {_fmt(closure.end_time)}"
        )


def check_crane_assignment(
    db: Session, dataset: Dataset, data: Any, existing: CraneAssignment | None
) -> None:
    visit = require_in_dataset(db, VesselVisit, data.visit_id, dataset.id, "vessel visit")
    crane = require_in_dataset(db, Crane, data.crane_id, dataset.id, "crane")
    if crane.status is not CraneStatus.OPERATIONAL:
        raise UnprocessableError(f"crane {crane.code} is unavailable (status {crane.status.value})")
    if visit.handling_start is not None and data.start_time < visit.handling_start:
        raise UnprocessableError("crane assignment starts before the visit's handling start")
    if visit.handling_end is not None and data.end_time > visit.handling_end:
        raise UnprocessableError("crane assignment ends after the visit's handling end")

    clash = db.scalar(
        _exclude_self(
            select(CraneAssignment).where(
                CraneAssignment.crane_id == crane.id,
                CraneAssignment.start_time < data.end_time,
                CraneAssignment.end_time > data.start_time,
            ),
            CraneAssignment,
            existing,
        )
    )
    if clash is not None:
        raise UnprocessableError(
            f"crane {crane.code} is already assigned from {_fmt(clash.start_time)} to "
            f"{_fmt(clash.end_time)} (assignment {clash.id})"
        )
    down = db.scalar(
        select(MaintenanceEvent).where(
            MaintenanceEvent.crane_id == crane.id,
            MaintenanceEvent.start_time < data.end_time,
            MaintenanceEvent.end_time > data.start_time,
        )
    )
    if down is not None:
        raise UnprocessableError(
            f"crane {crane.code} is unavailable ({down.event_type.value}) from "
            f"{_fmt(down.start_time)} to {_fmt(down.end_time)}"
        )
    # Conservative bound on simultaneous cranes per vessel.
    concurrent = db.scalars(
        _exclude_self(
            select(CraneAssignment).where(
                CraneAssignment.visit_id == visit.id,
                CraneAssignment.start_time < data.end_time,
                CraneAssignment.end_time > data.start_time,
            ),
            CraneAssignment,
            existing,
        )
    ).all()
    max_cranes = dataset_config(dataset).cranes.max_cranes_per_vessel
    if len(concurrent) + 1 > max_cranes:
        raise UnprocessableError(
            f"visit {visit.visit_code} would have more than {max_cranes} cranes at the same time"
        )


def check_maintenance(
    db: Session, dataset: Dataset, data: Any, existing: MaintenanceEvent | None
) -> None:
    if data.resource_type is ResourceType.CRANE:
        crane = require_in_dataset(db, Crane, data.crane_id, dataset.id, "crane")
        conflict = db.scalar(
            select(CraneAssignment).where(
                CraneAssignment.crane_id == crane.id,
                CraneAssignment.start_time < data.end_time,
                CraneAssignment.end_time > data.start_time,
            )
        )
        label = f"crane {crane.code}"
    else:
        berth = require_in_dataset(db, Berth, data.berth_id, dataset.id, "berth")
        conflict = db.scalar(
            select(BerthAssignment).where(
                BerthAssignment.berth_id == berth.id,
                BerthAssignment.start_time < data.end_time,
                BerthAssignment.end_time > data.start_time,
            )
        )
        label = f"berth {berth.code}"
    if conflict is not None:
        raise UnprocessableError(
            f"{label} has assignment {conflict.id} during this window; remove or move it first"
        )


def check_yard_event(db: Session, dataset: Dataset, data: Any, existing: YardEvent | None) -> None:
    zone = require_in_dataset(db, YardZone, data.yard_zone_id, dataset.id, "yard zone")
    if data.visit_id is not None:
        require_in_dataset(db, VesselVisit, data.visit_id, dataset.id, "vessel visit")
    _check_zone_timeline(
        db,
        dataset,
        zone.id,
        zone.capacity,
        zone.initial_occupancy,
        extra=(data.event_time, data.event_type, data.container_count),
        skip_id=existing.id if existing is not None else None,
    )


def _check_zone_timeline(
    db: Session,
    dataset: Dataset,
    zone_id: int,
    capacity: int,
    initial: int,
    *,
    extra: tuple[datetime, YardEventType, int] | None,
    skip_id: int | None,
) -> None:
    """Replay the zone's events and verify 0 <= occupancy <= capacity at all times."""
    stmt = select(YardEvent.event_time, YardEvent.event_type, YardEvent.container_count).where(
        YardEvent.yard_zone_id == zone_id
    )
    if skip_id is not None:
        stmt = stmt.where(YardEvent.id != skip_id)
    events = [tuple(r) for r in db.execute(stmt).all()]
    if extra is not None:
        events.append(extra)
    events.sort(key=lambda e: (e[0], _EVENT_ORDER[e[1]]))
    allow_overflow = dataset_config(dataset).yard.allow_overflow
    occupancy = initial
    for t, etype, count in events:
        occupancy += count if etype.is_inbound else -count
        if occupancy < 0:
            raise UnprocessableError(f"yard zone occupancy would become negative at {_fmt(t)}")
        if occupancy > capacity and not allow_overflow:
            raise UnprocessableError(
                f"yard zone occupancy would reach {occupancy} > capacity {capacity} at {_fmt(t)}"
            )
