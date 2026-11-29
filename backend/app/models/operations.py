"""Operational records: berth/crane assignments, maintenance and yard events.

On PostgreSQL, GiST exclusion constraints (extension ``btree_gist``) make it
*impossible* to store two overlapping assignments of the same berth or crane:

    EXCLUDE USING gist (berth_id WITH =, tstzrange(start_time, end_time, '[)') WITH &&)

On SQLite (development fallback) the same rule is enforced by the service layer.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    DDL,
    CheckConstraint,
    ForeignKeyConstraint,
    Index,
    Integer,
    Text,
    UniqueConstraint,
    event,
    func,
    literal,
)
from sqlalchemy.dialects.postgresql import ExcludeConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base
from app.database.types import UTCDateTime
from app.models.mixins import DatasetScopedMixin, TimestampMixin, enum_type
from intelligence.domain.enums import (
    AssignmentSource,
    MaintenanceType,
    ResourceType,
    YardEventType,
)


class BerthAssignment(DatasetScopedMixin, TimestampMixin, Base):
    __tablename__ = "berth_assignments"
    __table_args__ = (
        UniqueConstraint("visit_id"),  # one berth per visit (no shifting modelled)
        ForeignKeyConstraint(
            ["dataset_id", "visit_id"], ["vessel_visits.dataset_id", "vessel_visits.id"]
        ),
        ForeignKeyConstraint(["dataset_id", "berth_id"], ["berths.dataset_id", "berths.id"]),
        CheckConstraint("end_time > start_time", name="positive_duration"),
        Index("ix_berth_assignments_berth_start", "berth_id", "start_time"),
    )

    visit_id: Mapped[int] = mapped_column(Integer, nullable=False)
    berth_id: Mapped[int] = mapped_column(Integer, nullable=False)
    start_time: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)
    end_time: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)
    position_m: Mapped[float | None] = mapped_column()
    source: Mapped[AssignmentSource] = mapped_column(
        enum_type(AssignmentSource, "assignment_source"),
        nullable=False,
        default=AssignmentSource.MANUAL,
    )


class CraneAssignment(DatasetScopedMixin, TimestampMixin, Base):
    __tablename__ = "crane_assignments"
    __table_args__ = (
        ForeignKeyConstraint(
            ["dataset_id", "visit_id"], ["vessel_visits.dataset_id", "vessel_visits.id"]
        ),
        ForeignKeyConstraint(["dataset_id", "crane_id"], ["cranes.dataset_id", "cranes.id"]),
        CheckConstraint("end_time > start_time", name="positive_duration"),
        CheckConstraint("moves_handled >= 0", name="moves_non_negative"),
        Index("ix_crane_assignments_crane_start", "crane_id", "start_time"),
        Index("ix_crane_assignments_visit", "visit_id"),
    )

    visit_id: Mapped[int] = mapped_column(Integer, nullable=False)
    crane_id: Mapped[int] = mapped_column(Integer, nullable=False)
    start_time: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)
    end_time: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)
    moves_handled: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    source: Mapped[AssignmentSource] = mapped_column(
        enum_type(AssignmentSource, "assignment_source"),
        nullable=False,
        default=AssignmentSource.MANUAL,
    )


class MaintenanceEvent(DatasetScopedMixin, TimestampMixin, Base):
    __tablename__ = "maintenance_events"
    __table_args__ = (
        ForeignKeyConstraint(["dataset_id", "crane_id"], ["cranes.dataset_id", "cranes.id"]),
        ForeignKeyConstraint(["dataset_id", "berth_id"], ["berths.dataset_id", "berths.id"]),
        CheckConstraint("end_time > start_time", name="positive_duration"),
        CheckConstraint(
            "(resource_type = 'CRANE' AND crane_id IS NOT NULL AND berth_id IS NULL) OR "
            "(resource_type = 'BERTH' AND berth_id IS NOT NULL AND crane_id IS NULL)",
            name="single_resource",
        ),
        Index("ix_maintenance_events_dataset_start", "dataset_id", "start_time"),
    )

    resource_type: Mapped[ResourceType] = mapped_column(
        enum_type(ResourceType, "resource_type"), nullable=False
    )
    crane_id: Mapped[int | None] = mapped_column(Integer, index=True)
    berth_id: Mapped[int | None] = mapped_column(Integer, index=True)
    event_type: Mapped[MaintenanceType] = mapped_column(
        enum_type(MaintenanceType, "maintenance_type"), nullable=False
    )
    start_time: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)
    end_time: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)


class YardEvent(DatasetScopedMixin, Base):
    """Batched container movement into or out of a yard zone."""

    __tablename__ = "yard_events"
    __table_args__ = (
        ForeignKeyConstraint(
            ["dataset_id", "yard_zone_id"], ["yard_zones.dataset_id", "yard_zones.id"]
        ),
        ForeignKeyConstraint(
            ["dataset_id", "visit_id"], ["vessel_visits.dataset_id", "vessel_visits.id"]
        ),
        CheckConstraint("container_count > 0", name="count_positive"),
        Index("ix_yard_events_dataset_time", "dataset_id", "event_time"),
        Index("ix_yard_events_zone_time", "yard_zone_id", "event_time"),
    )

    yard_zone_id: Mapped[int] = mapped_column(Integer, nullable=False)
    visit_id: Mapped[int | None] = mapped_column(Integer, index=True)
    event_type: Mapped[YardEventType] = mapped_column(
        enum_type(YardEventType, "yard_event_type"), nullable=False
    )
    event_time: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)
    container_count: Mapped[int] = mapped_column(Integer, nullable=False)
    source: Mapped[AssignmentSource] = mapped_column(
        enum_type(AssignmentSource, "assignment_source"),
        nullable=False,
        default=AssignmentSource.MANUAL,
    )


# --- PostgreSQL-only overlap exclusion constraints --------------------------------------

event.listen(
    Base.metadata,
    "before_create",
    DDL("CREATE EXTENSION IF NOT EXISTS btree_gist").execute_if(dialect="postgresql"),
)

for _model, _resource in ((BerthAssignment, "berth_id"), (CraneAssignment, "crane_id")):
    _table = _model.__table__
    _model.__table__.append_constraint(
        ExcludeConstraint(
            (_table.c[_resource], "="),
            (func.tstzrange(_table.c.start_time, _table.c.end_time, literal("[)")), "&&"),
            using="gist",
            name=f"ex_{_table.name}_no_overlap",
        ).ddl_if(dialect="postgresql")
    )
