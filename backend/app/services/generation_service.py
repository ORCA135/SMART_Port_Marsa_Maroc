"""Generate -> validate -> persist synthetic datasets (single transaction).

An invalid dataset is never stored: the API returns 422 with the validation report.
"""

from __future__ import annotations

import logging
import time
from datetime import UTC, datetime

from sqlalchemy import insert
from sqlalchemy.orm import Session

from app.core.errors import DatasetValidationError, UnprocessableError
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
from app.schemas.dataset import GenerationRequest
from app.services.dataset_service import ensure_unique_name
from intelligence.domain.enums import (
    AssignmentSource,
    DatasetKind,
    DatasetProfile,
    ResourceType,
)
from intelligence.domain.records import TerminalDataset
from intelligence.synthetic import GENERATOR_VERSION
from intelligence.synthetic.config import TerminalConfig, profile_config
from intelligence.synthetic.generator import GenerationError, generate_dataset
from intelligence.synthetic.validation import ValidationReport, ValidationRules, validate_dataset

logger = logging.getLogger("app.generation")


def resolve_config(request: GenerationRequest) -> TerminalConfig:
    """Preset of ``profile`` or, when a full config is supplied, that config labelled CUSTOM
    (a user-edited configuration is never presented as one of the named presets)."""
    if request.config is not None:
        overrides: dict = {"profile": DatasetProfile.CUSTOM}
        if request.seed is not None:
            overrides["seed"] = request.seed
        return TerminalConfig.model_validate({**request.config.model_dump(), **overrides})
    return profile_config(request.profile, seed=request.seed)


def build(config: TerminalConfig) -> tuple[TerminalDataset, ValidationReport]:
    try:
        ds = generate_dataset(config)
    except GenerationError as exc:
        raise UnprocessableError(f"synthetic generation failed: {exc}") from exc
    return ds, validate_dataset(ds, ValidationRules.from_config(config))


def generate_and_store(db: Session, request: GenerationRequest) -> tuple[Dataset, ValidationReport]:
    ensure_unique_name(db, request.name)
    config = resolve_config(request)
    started = time.perf_counter()
    ds, report = build(config)
    if not report.is_valid:
        raise DatasetValidationError(
            f"generated dataset failed validation with {sum(report.error_counts.values())} "
            "error(s); nothing was stored",
            details=[e.__dict__ for e in report.errors],
        )
    dataset = Dataset(
        name=request.name,
        description=request.description,
        kind=DatasetKind.SYNTHETIC,
        profile=config.profile,
        random_seed=config.seed,
        generator_version=GENERATOR_VERSION,
        config=config.model_dump(mode="json"),
        start_time=config.start_time,
        horizon_hours=ds.horizon_h,
        validation_status=report.status,
        validation_report=report.to_dict(),
        validated_at=datetime.now(UTC),
    )
    db.add(dataset)
    db.flush()
    persist_records(db, dataset.id, ds, source=AssignmentSource.GENERATED_FIFO)
    db.commit()
    db.refresh(dataset)
    logger.info(
        "dataset_generated id=%s profile=%s seed=%s visits=%s duration_ms=%.0f",
        dataset.id,
        dataset.profile,
        dataset.random_seed,
        len(ds.visits),
        (time.perf_counter() - started) * 1000,
    )
    return dataset, report


def persist_records(
    db: Session, dataset_id: int, ds: TerminalDataset, source: AssignmentSource
) -> None:
    """Insert all records of ``ds`` into ``dataset_id`` (caller commits)."""
    at = ds.to_datetime

    def add_all(objs: list) -> list:
        db.add_all(objs)
        db.flush()
        return objs

    berths = add_all(
        [
            Berth(
                dataset_id=dataset_id,
                code=b.code,
                name=b.name,
                length_m=b.length_m,
                depth_m=b.depth_m,
                position_m=b.position_m,
                status=b.status,
            )
            for b in ds.berths
        ]
    )
    cranes = add_all(
        [
            Crane(
                dataset_id=dataset_id,
                code=c.code,
                name=c.name,
                productivity_moves_per_hour=c.productivity_moves_per_hour,
                status=c.status,
            )
            for c in ds.cranes
        ]
    )
    zones = add_all(
        [
            YardZone(
                dataset_id=dataset_id,
                code=z.code,
                name=z.name,
                zone_type=z.zone_type,
                capacity=z.capacity,
                initial_occupancy=z.initial_occupancy,
                status=z.status,
            )
            for z in ds.yard_zones
        ]
    )
    vessels = add_all(
        [
            Vessel(
                dataset_id=dataset_id,
                code=v.code,
                name=v.name,
                vessel_class=v.vessel_class,
                length_m=v.length_m,
                beam_m=v.beam_m,
                draft_m=v.draft_m,
                capacity_teu=v.capacity_teu,
                priority=v.priority,
            )
            for v in ds.vessels
        ]
    )
    berth_id = {b.code: b.id for b in berths}
    crane_id = {c.code: c.id for c in cranes}
    zone_id = {z.code: z.id for z in zones}
    vessel_id = {v.code: v.id for v in vessels}

    def opt(h: float | None) -> datetime | None:
        return None if h is None else at(h)

    visits = add_all(
        [
            VesselVisit(
                dataset_id=dataset_id,
                vessel_id=vessel_id[v.vessel_code],
                visit_code=v.code,
                status=v.status,
                eta=at(v.eta_h),
                ata=opt(v.ata_h),
                berthing_time=opt(v.berthing_h),
                handling_start=opt(v.handling_start_h),
                handling_end=opt(v.handling_end_h),
                departure_time=opt(v.departure_h),
                import_moves=v.import_moves,
                export_moves=v.export_moves,
            )
            for v in ds.visits
        ]
    )
    visit_id = {v.visit_code: v.id for v in visits}

    now = datetime.now(UTC)
    bulk = [
        (
            BerthAssignment,
            [
                dict(
                    dataset_id=dataset_id,
                    visit_id=visit_id[a.visit_code],
                    berth_id=berth_id[a.berth_code],
                    start_time=at(a.start_h),
                    end_time=at(a.end_h),
                    position_m=a.position_m,
                    source=source,
                    created_at=now,
                    updated_at=now,
                )
                for a in ds.berth_assignments
            ],
        ),
        (
            CraneAssignment,
            [
                dict(
                    dataset_id=dataset_id,
                    visit_id=visit_id[a.visit_code],
                    crane_id=crane_id[a.crane_code],
                    start_time=at(a.start_h),
                    end_time=at(a.end_h),
                    moves_handled=a.moves_handled,
                    source=source,
                    created_at=now,
                    updated_at=now,
                )
                for a in ds.crane_assignments
            ],
        ),
        (
            MaintenanceEvent,
            [
                dict(
                    dataset_id=dataset_id,
                    resource_type=m.resource_type,
                    crane_id=crane_id[m.resource_code]
                    if m.resource_type is ResourceType.CRANE
                    else None,
                    berth_id=berth_id[m.resource_code]
                    if m.resource_type is ResourceType.BERTH
                    else None,
                    event_type=m.event_type,
                    start_time=at(m.start_h),
                    end_time=at(m.end_h),
                    description=m.description,
                    created_at=now,
                    updated_at=now,
                )
                for m in ds.maintenance
            ],
        ),
        (
            YardEvent,
            [
                dict(
                    dataset_id=dataset_id,
                    yard_zone_id=zone_id[e.zone_code],
                    visit_id=visit_id[e.visit_code] if e.visit_code else None,
                    event_type=e.event_type,
                    event_time=at(e.time_h),
                    container_count=e.container_count,
                    source=source,
                )
                for e in ds.yard_events
            ],
        ),
    ]
    for model, rows in bulk:
        if rows:
            db.execute(insert(model), rows)
    db.flush()
