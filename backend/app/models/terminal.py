"""Terminal master data: berths, quay cranes, yard zones, vessels and vessel visits.

Integrity strategy:
* ``UNIQUE (dataset_id, id)`` on every parent table lets children use *composite*
  foreign keys ``(dataset_id, parent_id)``. The database therefore guarantees that a
  visit, assignment or event can only reference entities of the *same* dataset.
* Physical invariants (positive dimensions, capacities, timeline ordering) are CHECK
  constraints, duplicated by Pydantic validation for friendly error messages.
"""

from __future__ import annotations

from datetime import datetime, timedelta

from sqlalchemy import (
    CheckConstraint,
    Float,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base
from app.database.types import UTCDateTime
from app.models.mixins import DatasetScopedMixin, TimestampMixin, enum_type
from intelligence.domain.enums import (
    BerthStatus,
    CraneStatus,
    VesselClass,
    VisitStatus,
    YardZoneStatus,
    YardZoneType,
)


def _hours(delta: timedelta) -> float:
    return round(delta.total_seconds() / 3600.0, 4)


class Berth(DatasetScopedMixin, TimestampMixin, Base):
    __tablename__ = "berths"
    __table_args__ = (
        UniqueConstraint("dataset_id", "code"),
        UniqueConstraint("dataset_id", "id"),
        CheckConstraint("length_m > 0", name="length_positive"),
        CheckConstraint("depth_m > 0", name="depth_positive"),
        CheckConstraint("position_m >= 0", name="position_non_negative"),
    )

    code: Mapped[str] = mapped_column(String(16), nullable=False)
    name: Mapped[str] = mapped_column(String(64), nullable=False)
    length_m: Mapped[float] = mapped_column(Float, nullable=False)
    depth_m: Mapped[float] = mapped_column(Float, nullable=False)
    position_m: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    status: Mapped[BerthStatus] = mapped_column(
        enum_type(BerthStatus, "berth_status"), nullable=False, default=BerthStatus.AVAILABLE
    )


class Crane(DatasetScopedMixin, TimestampMixin, Base):
    __tablename__ = "cranes"
    __table_args__ = (
        UniqueConstraint("dataset_id", "code"),
        UniqueConstraint("dataset_id", "id"),
        CheckConstraint("productivity_moves_per_hour > 0", name="productivity_positive"),
    )

    code: Mapped[str] = mapped_column(String(16), nullable=False)
    name: Mapped[str] = mapped_column(String(64), nullable=False)
    productivity_moves_per_hour: Mapped[float] = mapped_column(Float, nullable=False)
    status: Mapped[CraneStatus] = mapped_column(
        enum_type(CraneStatus, "crane_status"), nullable=False, default=CraneStatus.OPERATIONAL
    )


class YardZone(DatasetScopedMixin, TimestampMixin, Base):
    __tablename__ = "yard_zones"
    __table_args__ = (
        UniqueConstraint("dataset_id", "code"),
        UniqueConstraint("dataset_id", "id"),
        CheckConstraint("capacity > 0", name="capacity_positive"),
        CheckConstraint(
            "initial_occupancy >= 0 AND initial_occupancy <= capacity",
            name="initial_occupancy_within_capacity",
        ),
    )

    code: Mapped[str] = mapped_column(String(16), nullable=False)
    name: Mapped[str] = mapped_column(String(64), nullable=False)
    zone_type: Mapped[YardZoneType] = mapped_column(
        enum_type(YardZoneType, "yard_zone_type"), nullable=False, default=YardZoneType.MIXED
    )
    capacity: Mapped[int] = mapped_column(Integer, nullable=False)
    initial_occupancy: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    status: Mapped[YardZoneStatus] = mapped_column(
        enum_type(YardZoneStatus, "yard_zone_status"),
        nullable=False,
        default=YardZoneStatus.ACTIVE,
    )


class Vessel(DatasetScopedMixin, TimestampMixin, Base):
    __tablename__ = "vessels"
    __table_args__ = (
        UniqueConstraint("dataset_id", "code"),
        UniqueConstraint("dataset_id", "id"),
        CheckConstraint("length_m > 0", name="length_positive"),
        CheckConstraint("beam_m > 0", name="beam_positive"),
        CheckConstraint("draft_m > 0", name="draft_positive"),
        CheckConstraint("capacity_teu >= 0", name="capacity_non_negative"),
        CheckConstraint("priority BETWEEN 1 AND 5", name="priority_range"),
    )

    code: Mapped[str] = mapped_column(String(32), nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    vessel_class: Mapped[VesselClass] = mapped_column(
        enum_type(VesselClass, "vessel_class"), nullable=False, default=VesselClass.OTHER
    )
    length_m: Mapped[float] = mapped_column(Float, nullable=False)
    beam_m: Mapped[float] = mapped_column(Float, nullable=False)
    draft_m: Mapped[float] = mapped_column(Float, nullable=False)
    capacity_teu: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    priority: Mapped[int] = mapped_column(Integer, nullable=False, default=3)


class VesselVisit(DatasetScopedMixin, TimestampMixin, Base):
    """One port call. Waiting/turnaround times are derived, never stored (no drift)."""

    __tablename__ = "vessel_visits"
    __table_args__ = (
        UniqueConstraint("dataset_id", "visit_code"),
        UniqueConstraint("dataset_id", "id"),
        ForeignKeyConstraint(["dataset_id", "vessel_id"], ["vessels.dataset_id", "vessels.id"]),
        CheckConstraint("import_moves >= 0 AND export_moves >= 0", name="moves_non_negative"),
        CheckConstraint(
            "berthing_time IS NULL OR ata IS NULL OR berthing_time >= ata",
            name="berthing_after_ata",
        ),
        CheckConstraint(
            "handling_start IS NULL OR berthing_time IS NULL OR handling_start >= berthing_time",
            name="handling_after_berthing",
        ),
        CheckConstraint(
            "handling_end IS NULL OR handling_start IS NULL OR handling_end >= handling_start",
            name="handling_end_after_start",
        ),
        CheckConstraint(
            "departure_time IS NULL OR handling_end IS NULL OR departure_time >= handling_end",
            name="departure_after_handling",
        ),
        Index("ix_vessel_visits_dataset_eta", "dataset_id", "eta"),
        Index("ix_vessel_visits_dataset_status", "dataset_id", "status"),
    )

    vessel_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    visit_code: Mapped[str] = mapped_column(String(32), nullable=False)
    status: Mapped[VisitStatus] = mapped_column(
        enum_type(VisitStatus, "visit_status"), nullable=False, default=VisitStatus.SCHEDULED
    )
    eta: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)
    ata: Mapped[datetime | None] = mapped_column(UTCDateTime())
    berthing_time: Mapped[datetime | None] = mapped_column(UTCDateTime())
    handling_start: Mapped[datetime | None] = mapped_column(UTCDateTime())
    handling_end: Mapped[datetime | None] = mapped_column(UTCDateTime())
    departure_time: Mapped[datetime | None] = mapped_column(UTCDateTime())
    import_moves: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    export_moves: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    @property
    def container_volume(self) -> int:
        return self.import_moves + self.export_moves

    @property
    def waiting_time_h(self) -> float | None:
        """ATA -> berthing (time spent waiting for a berth)."""
        if self.ata is None or self.berthing_time is None:
            return None
        return _hours(self.berthing_time - self.ata)

    @property
    def service_time_h(self) -> float | None:
        """Handling start -> handling end."""
        if self.handling_start is None or self.handling_end is None:
            return None
        return _hours(self.handling_end - self.handling_start)

    @property
    def turnaround_time_h(self) -> float | None:
        """ATA -> departure."""
        if self.ata is None or self.departure_time is None:
            return None
        return _hours(self.departure_time - self.ata)
