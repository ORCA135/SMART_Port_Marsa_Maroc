"""Optimisation request/response schemas."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import AliasChoices, ConfigDict, Field, create_model

from app.schemas.common import ApiModel, ReadModel
from app.schemas.simulation import KPIRead
from intelligence.domain.enums import RunStatus, SolverStatus
from intelligence.optimization.config import Method, PlanningConfig

# Every PlanningConfig field as an optional override; the merged result is validated by
# PlanningConfig itself (ranges, consistency).
PlanningParameters = create_model(
    "PlanningParameters",
    __config__=ConfigDict(extra="forbid"),
    **{
        name: (field.annotation | None, Field(None, description=field.description))
        for name, field in PlanningConfig.model_fields.items()
    },
)


class OptimizationRequest(ApiModel):
    dataset_id: int
    method: Method = Method.INTEGRATED
    parameters: PlanningParameters | None = Field(  # type: ignore[valid-type]
        None, description="Overrides of the dataset-derived planning configuration"
    )


class OptimizationRunRead(ReadModel):
    id: int
    dataset_id: int
    method: str = Field(validation_alias=AliasChoices("problem", "method"))
    status: RunStatus
    solver: str
    solver_status: SolverStatus | None
    objective_value: float | None = Field(description="Z recomputed from the plan (hours)")
    runtime_s: float | None
    algorithm_version: str
    random_seed: int | None
    started_at: datetime | None
    finished_at: datetime | None
    error_message: str | None
    created_at: datetime


class OptimizationRunDetail(OptimizationRunRead):
    objective_weights: dict[str, Any]
    parameters: dict[str, Any]
    result: dict[str, Any] | None
    kpis: list[KPIRead]
