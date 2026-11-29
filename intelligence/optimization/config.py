"""Planning / optimisation parameters."""

from __future__ import annotations

from enum import StrEnum
from typing import Any, Self

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from intelligence.synthetic.config import TerminalConfig


class Method(StrEnum):
    FIFO = "FIFO"  # heuristic baseline
    PRIORITY = "PRIORITY"  # heuristic baseline
    BAP = "BAP"  # CP-SAT, berths + nominal crane capacity
    BAP_QCAP = "BAP_QCAP"  # CP-SAT BAP, then CP-SAT QCAP on the BAP berths
    INTEGRATED = "INTEGRATED"  # CP-SAT, berths and cranes together


class ArrivalBasis(StrEnum):
    ETA = "eta"  # planning before arrival (default)
    ATA = "ata"  # replanning with actual arrivals (falls back to ETA when absent)


class ObjectiveWeights(BaseModel):
    """Z = alpha*Σ w_i W_i + beta*Σ T_i + gamma*crane-hours + delta*Σ lateness (all hours)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    alpha: float = Field(1.0, ge=0, le=1000, description="priority-weighted waiting (vessel-h)")
    beta: float = Field(0.2, ge=0, le=1000, description="turnaround (vessel-h)")
    gamma: float = Field(0.05, ge=0, le=1000, description="crane-hours (operational cost proxy)")
    delta: float = Field(2.0, ge=0, le=1000, description="lateness beyond the due time (vessel-h)")

    @model_validator(mode="after")
    def _not_all_zero(self) -> Self:
        if self.alpha == self.beta == self.gamma == self.delta == 0:
            raise ValueError("at least one objective weight must be > 0")
        return self


class PlanningConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    weights: ObjectiveWeights = ObjectiveWeights()
    priority_weights: dict[int, float] = Field(
        default_factory=lambda: {1: 3.0, 2: 2.0, 3: 1.0, 4: 1.0, 5: 1.0}
    )
    arrival_basis: ArrivalBasis = ArrivalBasis.ETA
    slot_minutes: int = Field(15, ge=5, le=120, description="time discretisation")
    planning_horizon_h: float | None = Field(
        None, gt=0, description="None = FIFO baseline makespan + 24 h (>= dataset horizon)"
    )
    hard_horizon: bool = Field(True, description="every vessel must depart within the horizon")
    due_allowance_h: float = Field(36.0, gt=0, description="due time = arrival + allowance")

    # Physical rules (defaults copied from the dataset configuration)
    length_margin_m: float = Field(10.0, ge=0)
    under_keel_clearance_m: float = Field(1.0, ge=0)
    berthing_duration_h: float = Field(1.0, ge=0)
    unberthing_duration_h: float = Field(0.5, ge=0)
    min_cranes_per_vessel: int = Field(1, ge=1)
    max_cranes_per_vessel: int = Field(3, ge=1)
    crane_spacing_m: float = Field(70.0, gt=0)
    efficiency_by_crane_count: list[float] = Field(default_factory=lambda: [1.0, 0.95, 0.9, 0.85])
    productivity_multiplier: float = Field(1.0, gt=0, le=2)
    use_dataset_downtime: bool = True

    # Solver
    time_limit_s: float = Field(20.0, gt=0, le=600)
    num_workers: int = Field(8, ge=1, le=32)
    deterministic: bool = Field(
        False,
        description="single worker + deterministic time limit: reproducible, usually slower",
    )
    random_seed: int = Field(0, ge=0, le=2**31 - 1)
    use_baseline_hint: bool = Field(True, description="warm-start CP-SAT with the FIFO plan")

    @field_validator("priority_weights")
    @classmethod
    def _weights(cls, value: dict[int, float]) -> dict[int, float]:
        if any(w < 0 for w in value.values()):
            raise ValueError("priority weights must be >= 0")
        return value

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        if self.min_cranes_per_vessel > self.max_cranes_per_vessel:
            raise ValueError("min_cranes_per_vessel must be <= max_cranes_per_vessel")
        if not self.efficiency_by_crane_count or any(
            not 0 < e <= 1 for e in self.efficiency_by_crane_count
        ):
            raise ValueError("efficiency factors must lie in (0, 1]")
        return self

    @property
    def slot_h(self) -> float:
        return self.slot_minutes / 60.0

    @classmethod
    def from_terminal_config(cls, cfg: TerminalConfig, **overrides: Any) -> PlanningConfig:
        base = {
            "length_margin_m": cfg.safety.length_margin_m,
            "under_keel_clearance_m": cfg.safety.under_keel_clearance_m,
            "berthing_duration_h": cfg.operations.berthing_duration_h,
            "unberthing_duration_h": cfg.operations.unberthing_duration_h,
            "min_cranes_per_vessel": cfg.cranes.min_cranes_per_vessel,
            "max_cranes_per_vessel": cfg.cranes.max_cranes_per_vessel,
            "crane_spacing_m": cfg.cranes.crane_spacing_m,
            "efficiency_by_crane_count": list(cfg.cranes.efficiency_by_crane_count),
            "productivity_multiplier": cfg.cranes.productivity_multiplier,
        }
        return cls.model_validate({**base, **overrides})
