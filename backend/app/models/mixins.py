"""Reusable column helpers."""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum

from sqlalchemy import Enum, ForeignKey, Integer
from sqlalchemy.orm import Mapped, declared_attr, mapped_column

from app.database.types import UTCDateTime


def utcnow() -> datetime:
    return datetime.now(UTC)


def enum_type(enum_cls: type[StrEnum], name: str) -> Enum:
    """Portable enum stored as VARCHAR + CHECK constraint (no native PG enum type).

    Avoids ALTER TYPE migrations when values are added later.
    """
    return Enum(
        enum_cls,
        name=name,
        native_enum=False,
        create_constraint=True,
        validate_strings=True,
        length=32,
        values_callable=lambda e: [m.value for m in e],
    )


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        UTCDateTime(), default=utcnow, onupdate=utcnow, nullable=False
    )


class DatasetScopedMixin:
    """Every terminal entity belongs to exactly one dataset (deleted with it)."""

    id: Mapped[int] = mapped_column(Integer, primary_key=True)

    @declared_attr
    def dataset_id(cls) -> Mapped[int]:  # noqa: N805
        return mapped_column(
            ForeignKey("datasets.id", ondelete="CASCADE"), nullable=False, index=True
        )
