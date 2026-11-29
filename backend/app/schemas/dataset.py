"""Dataset and data-generation schemas."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import Field

from app.schemas.common import ApiModel, ReadModel
from intelligence.domain.enums import DatasetKind, DatasetProfile, ValidationStatus
from intelligence.synthetic.config import TerminalConfig


class DatasetCreate(ApiModel):
    """Create an empty MANUAL dataset (to be filled through CRUD or CSV import)."""

    name: str = Field(min_length=1, max_length=120)
    description: str | None = Field(None, max_length=2000)
    config: TerminalConfig | None = Field(
        None, description="Rules/margins snapshot; defaults to the NORMAL profile assumptions"
    )


class DatasetUpdate(ApiModel):
    name: str | None = Field(None, min_length=1, max_length=120)
    description: str | None = Field(None, max_length=2000)
    is_locked: bool | None = None
    is_baseline: bool | None = None


class DatasetRead(ReadModel):
    id: int
    name: str
    description: str | None
    kind: DatasetKind
    profile: DatasetProfile | None
    random_seed: int | None
    generator_version: str | None
    start_time: datetime
    horizon_hours: float
    is_baseline: bool
    is_locked: bool
    modified_after_generation: bool
    validation_status: ValidationStatus
    validated_at: datetime | None
    created_at: datetime
    updated_at: datetime


class DatasetDetail(DatasetRead):
    config: dict[str, Any]
    validation_report: dict[str, Any] | None
    counts: dict[str, int] = Field(description="Number of rows per entity in this dataset")


class GenerationRequest(ApiModel):
    name: str = Field(min_length=1, max_length=120)
    description: str | None = Field(None, max_length=2000)
    profile: DatasetProfile = DatasetProfile.NORMAL
    seed: int | None = Field(None, ge=0, le=2**32 - 1, description="Overrides the config seed")
    config: TerminalConfig | None = Field(
        None,
        description="Full configuration. When omitted, the preset of `profile` is used.",
    )


class GenerationPreview(ApiModel):
    profile: DatasetProfile
    seed: int
    generator_version: str
    validation: dict[str, Any]


class GenerationResult(ApiModel):
    dataset: DatasetRead
    validation: dict[str, Any]
