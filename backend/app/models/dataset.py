"""Dataset: the unit of isolation, provenance and reproducibility."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import BigInteger, Boolean, CheckConstraint, Float, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base
from app.database.types import JSONType, UTCDateTime
from app.models.mixins import TimestampMixin, enum_type
from intelligence.domain.enums import DatasetKind, DatasetProfile, ValidationStatus


class Dataset(TimestampMixin, Base):
    """A self-contained terminal world: infrastructure, traffic and operations.

    All terminal entities belong to one dataset and are deleted with it. Generated
    datasets keep the exact configuration snapshot, seed and generator version, so
    they can be regenerated bit-for-bit. A baseline dataset is always locked.
    """

    __tablename__ = "datasets"
    __table_args__ = (
        CheckConstraint("horizon_hours > 0", name="horizon_positive"),
        CheckConstraint("NOT is_baseline OR is_locked", name="baseline_locked"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(120), unique=True, nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    kind: Mapped[DatasetKind] = mapped_column(
        enum_type(DatasetKind, "dataset_kind"), nullable=False
    )
    profile: Mapped[DatasetProfile | None] = mapped_column(
        enum_type(DatasetProfile, "dataset_profile")
    )
    random_seed: Mapped[int | None] = mapped_column(BigInteger)
    generator_version: Mapped[str | None] = mapped_column(String(64))
    config: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False)
    start_time: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)
    horizon_hours: Mapped[float] = mapped_column(Float, nullable=False)
    is_baseline: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_locked: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    modified_after_generation: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    validation_status: Mapped[ValidationStatus] = mapped_column(
        enum_type(ValidationStatus, "validation_status"),
        default=ValidationStatus.NOT_VALIDATED,
        nullable=False,
    )
    validation_report: Mapped[dict[str, Any] | None] = mapped_column(JSONType)
    validated_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
