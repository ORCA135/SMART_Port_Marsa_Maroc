"""Dataset lifecycle: creation, locking/baseline rules, deletion, validation, loading.

Rules:
* A baseline dataset is always locked. A locked dataset rejects every data mutation
  and deletion (409); only its name/description metadata stay editable.
* To unlock a baseline, first clear ``is_baseline``. Baselines are never modified in place.
* Any mutation of a SYNTHETIC dataset sets ``modified_after_generation`` (it can then no
  longer be regenerated from its seed) and resets the validation status.
"""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.errors import ConflictError, LockedError, NotFoundError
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
from app.schemas.dataset import DatasetCreate, DatasetUpdate
from intelligence.domain.enums import DatasetKind, DatasetProfile, ValidationStatus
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
from intelligence.synthetic.config import TerminalConfig, profile_config
from intelligence.synthetic.validation import ValidationReport, ValidationRules, validate_dataset

ENTITY_MODELS = {
    "berths": Berth,
    "cranes": Crane,
    "yard_zones": YardZone,
    "vessels": Vessel,
    "vessel_visits": VesselVisit,
    "berth_assignments": BerthAssignment,
    "crane_assignments": CraneAssignment,
    "maintenance_events": MaintenanceEvent,
    "yard_events": YardEvent,
}


def get_dataset(db: Session, dataset_id: int) -> Dataset:
    dataset = db.get(Dataset, dataset_id)
    if dataset is None:
        raise NotFoundError(f"dataset {dataset_id} not found")
    return dataset


def ensure_mutable(dataset: Dataset) -> None:
    if dataset.is_locked:
        raise LockedError(
            f"dataset {dataset.id} ({dataset.name!r}) is locked"
            + (" because it is the baseline" if dataset.is_baseline else "")
            + "; its data cannot be modified"
        )


def mark_modified(dataset: Dataset) -> None:
    if dataset.kind is DatasetKind.SYNTHETIC:
        dataset.modified_after_generation = True
    dataset.validation_status = ValidationStatus.NOT_VALIDATED
    dataset.validated_at = None


def dataset_config(dataset: Dataset) -> TerminalConfig:
    return TerminalConfig.model_validate(dataset.config)


def validation_rules(dataset: Dataset) -> ValidationRules:
    return ValidationRules.from_config(dataset_config(dataset))


def ensure_unique_name(db: Session, name: str, exclude_id: int | None = None) -> None:
    stmt = select(Dataset.id).where(Dataset.name == name)
    if exclude_id is not None:
        stmt = stmt.where(Dataset.id != exclude_id)
    if db.scalar(stmt) is not None:
        raise ConflictError(f"a dataset named {name!r} already exists")


def create_manual(db: Session, payload: DatasetCreate) -> Dataset:
    ensure_unique_name(db, payload.name)
    config = payload.config or profile_config(DatasetProfile.CUSTOM)
    dataset = Dataset(
        name=payload.name,
        description=payload.description,
        kind=DatasetKind.MANUAL,
        profile=None,
        random_seed=None,
        generator_version=None,
        config=config.model_dump(mode="json"),
        start_time=config.start_time,
        horizon_hours=config.demand.horizon_h,
    )
    db.add(dataset)
    db.commit()
    db.refresh(dataset)
    return dataset


def update(db: Session, dataset: Dataset, payload: DatasetUpdate) -> Dataset:
    changes = payload.model_dump(exclude_unset=True)
    if "name" in changes and changes["name"] != dataset.name:
        ensure_unique_name(db, changes["name"], exclude_id=dataset.id)
    if changes.get("is_baseline") is True:
        changes["is_locked"] = True  # a baseline is always locked
    is_baseline = changes.get("is_baseline", dataset.is_baseline)
    if changes.get("is_locked") is False and is_baseline:
        raise ConflictError("a baseline dataset cannot be unlocked; clear is_baseline first")
    # Name/description are metadata: editable even when locked (the lock protects data).
    for key, value in changes.items():
        setattr(dataset, key, value)
    db.commit()
    db.refresh(dataset)
    return dataset


def delete(db: Session, dataset: Dataset) -> None:
    ensure_mutable(dataset)
    db.delete(dataset)  # ON DELETE CASCADE removes every scoped row
    db.commit()


def entity_counts(db: Session, dataset_id: int) -> dict[str, int]:
    return {
        name: db.scalar(
            select(func.count()).select_from(model).where(model.dataset_id == dataset_id)
        )
        or 0
        for name, model in ENTITY_MODELS.items()
    }


def load_records(db: Session, dataset: Dataset) -> TerminalDataset:
    """Rebuild the in-memory domain representation of a persisted dataset."""
    ds = TerminalDataset(start_time=dataset.start_time, horizon_h=dataset.horizon_hours)
    hours = ds.to_hours

    def rows(model):
        return db.scalars(
            select(model).where(model.dataset_id == dataset.id).order_by(model.id)
        ).all()

    berths = rows(Berth)
    cranes = rows(Crane)
    zones = rows(YardZone)
    vessels = rows(Vessel)
    visits = rows(VesselVisit)
    berth_code = {b.id: b.code for b in berths}
    crane_code = {c.id: c.code for c in cranes}
    zone_code = {z.id: z.code for z in zones}
    vessel_code = {v.id: v.code for v in vessels}
    visit_code = {v.id: v.visit_code for v in visits}

    ds.berths = [
        BerthRec(b.code, b.name, b.length_m, b.depth_m, b.position_m, b.status) for b in berths
    ]
    ds.cranes = [CraneRec(c.code, c.name, c.productivity_moves_per_hour, c.status) for c in cranes]
    ds.yard_zones = [
        YardZoneRec(z.code, z.name, z.capacity, z.initial_occupancy, z.zone_type, z.status)
        for z in zones
    ]
    ds.vessels = [
        VesselRec(
            v.code,
            v.name,
            v.vessel_class,
            v.length_m,
            v.beam_m,
            v.draft_m,
            v.capacity_teu,
            v.priority,
        )
        for v in vessels
    ]

    def opt(t: datetime | None) -> float | None:
        return None if t is None else hours(t)

    ds.visits = [
        VisitRec(
            code=v.visit_code,
            vessel_code=vessel_code[v.vessel_id],
            eta_h=hours(v.eta),
            import_moves=v.import_moves,
            export_moves=v.export_moves,
            status=v.status,
            ata_h=opt(v.ata),
            berthing_h=opt(v.berthing_time),
            handling_start_h=opt(v.handling_start),
            handling_end_h=opt(v.handling_end),
            departure_h=opt(v.departure_time),
        )
        for v in visits
    ]
    ds.berth_assignments = [
        BerthAssignmentRec(
            visit_code[a.visit_id],
            berth_code[a.berth_id],
            hours(a.start_time),
            hours(a.end_time),
            a.position_m,
            a.source,
        )
        for a in rows(BerthAssignment)
    ]
    ds.crane_assignments = [
        CraneAssignmentRec(
            visit_code[a.visit_id],
            crane_code[a.crane_id],
            hours(a.start_time),
            hours(a.end_time),
            a.moves_handled,
            a.source,
        )
        for a in rows(CraneAssignment)
    ]
    ds.maintenance = [
        MaintenanceRec(
            m.resource_type,
            crane_code[m.crane_id] if m.crane_id is not None else berth_code[m.berth_id],
            m.event_type,
            hours(m.start_time),
            hours(m.end_time),
            m.description or "",
        )
        for m in rows(MaintenanceEvent)
    ]
    ds.yard_events = [
        YardEventRec(
            zone_code[e.yard_zone_id],
            e.event_type,
            hours(e.event_time),
            e.container_count,
            visit_code.get(e.visit_id) if e.visit_id is not None else None,
        )
        for e in rows(YardEvent)
    ]
    return ds


def validate_persisted(db: Session, dataset: Dataset) -> ValidationReport:
    report = validate_dataset(load_records(db, dataset), validation_rules(dataset))
    dataset.validation_status = report.status
    dataset.validation_report = report.to_dict()
    dataset.validated_at = datetime.now(UTC)
    db.commit()
    db.refresh(dataset)
    return report
