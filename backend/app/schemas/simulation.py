"""Simulation request/response schemas."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import ConfigDict, Field, create_model, model_validator

from app.schemas.common import ApiModel, ReadModel
from intelligence.domain.enums import RunStatus
from intelligence.simulation.config import SimulationConfig, Strategy

# Every SimulationConfig field (except strategy/seed, which are top-level) as an optional
# override. The merged result is validated by SimulationConfig itself, so all constraints
# (ranges, consistency) apply.
SimulationParameters = create_model(
    "SimulationParameters",
    __config__=ConfigDict(extra="forbid"),
    **{
        name: (field.annotation | None, Field(None, description=field.description))
        for name, field in SimulationConfig.model_fields.items()
        # the plan of the OPTIMIZED strategy is loaded server-side from a stored optimisation
        # run (optimization_run_id), never accepted from the client
        if name not in {"strategy", "seed", "plan", "plan_source"}
    },
)


class SimulationRequest(ApiModel):
    dataset_id: int
    strategy: Strategy = Strategy.FIFO
    seed: int | None = Field(
        None, ge=0, le=2**32 - 1, description="Defaults to the dataset's generation seed"
    )
    parameters: SimulationParameters | None = Field(  # type: ignore[valid-type]
        None, description="Overrides of the dataset-derived simulation configuration"
    )
    optimization_run_id: int | None = Field(
        None,
        ge=1,
        description="Strategy OPTIMIZED only: stored optimisation run (same dataset) whose plan "
        "is executed under the simulation's disturbances",
    )

    @model_validator(mode="after")
    def _plan_source(self) -> SimulationRequest:
        if (self.strategy is Strategy.OPTIMIZED) != (self.optimization_run_id is not None):
            raise ValueError(
                "optimization_run_id is required by, and only allowed with, strategy OPTIMIZED"
            )
        return self


class KPIRead(ReadModel):
    metric: str
    value: float | None
    unit: str
    details: dict[str, Any] | None


class SimulationRunRead(ReadModel):
    id: int
    dataset_id: int
    status: RunStatus
    strategy: str
    random_seed: int
    replication_index: int
    model_version: str
    started_at: datetime | None
    finished_at: datetime | None
    error_message: str | None
    created_at: datetime


class SimulationRunDetail(SimulationRunRead):
    configuration: dict[str, Any]
    summary: dict[str, Any] | None
    kpis: list[KPIRead]


class SimulationEventRead(ReadModel):
    seq: int
    sim_hours: float = Field(description="Simulated hours since the dataset epoch")
    sim_time: datetime = Field(description="Simulated instant (UTC), not wall-clock time")
    event_type: str
    visit_code: str | None
    berth_code: str | None
    crane_code: str | None
    quantity: int | None
    details: dict[str, Any] | None
