"""Simulation parameters.

Defaults are taken from the dataset's TerminalConfig (``from_terminal_config``) so that a
simulation uses the same physical assumptions as the dataset it runs on. Any field can be
overridden per run, and every run stores its full configuration.
"""

from __future__ import annotations

from enum import StrEnum
from typing import Any, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from intelligence.synthetic.config import FloatRange, TerminalConfig


class Strategy(StrEnum):
    FIFO = "FIFO"  # berths and cranes served in order of arrival
    PRIORITY = "PRIORITY"  # lower priority number first, then arrival order
    OPTIMIZED = "OPTIMIZED"  # follow a stored berth plan (berth + sequence + crane count)


class PlanStep(BaseModel):
    """One visit of an optimised plan, as executed by the OPTIMIZED strategy.

    Execution rules (documented simplifications): each berth serves its planned visits in the
    planned order, each as early as possible (no waiting for the planned clock time). The visit
    requests the planned number of cranes and gets its planned cranes when they are idle
    (otherwise the most productive idle ones). The berth's closure check uses the planned
    occupation, which the planner verified against known closures; an actual overrun delays the
    closure and is logged, as for the other strategies.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    visit_code: str = Field(min_length=1, max_length=64)
    berth_code: str = Field(min_length=1, max_length=32)
    berth_start_h: float
    n_cranes: int = Field(ge=1, le=20)
    cranes: list[str] = Field(default_factory=list, description="planned crane identities")
    occupation_h: float | None = Field(
        None, gt=0, description="planned berth occupation (mooring to departure)"
    )


def plan_from_rows(rows: list[dict[str, Any]]) -> list[PlanStep]:
    """PlanSteps from the plan rows stored with an optimisation run (``result.plan``)."""
    return [
        PlanStep(
            visit_code=r["visit_code"],
            berth_code=r["berth_code"],
            berth_start_h=float(r["berth_start_h"]),
            n_cranes=int(r["n_cranes"]),
            cranes=list(r.get("cranes") or []),
            occupation_h=(
                float(r["departure_h"]) - float(r["berth_start_h"]) if "departure_h" in r else None
            ),
        )
        for r in rows
    ]


class ArrivalMode(StrEnum):
    ACTUAL = "actual"  # ATA when the dataset has it, otherwise ETA
    SCHEDULED = "scheduled"  # ETA only (deterministic arrivals)
    SCHEDULED_WITH_NOISE = "scheduled_with_noise"  # ETA + N(0, sd), drawn by the simulation


class SimulationConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    strategy: Strategy = Strategy.FIFO
    seed: int = Field(42, ge=0, le=2**32 - 1)
    plan: list[PlanStep] | None = Field(
        None, description="Berth plan executed by the OPTIMIZED strategy (required for it only)"
    )
    plan_source: str | None = Field(
        None, max_length=200, description="Provenance of the plan, e.g. optimization run id"
    )
    arrival_mode: ArrivalMode = ArrivalMode.ACTUAL
    arrival_noise_sd_h: float = Field(3.0, ge=0)

    # Berths
    length_margin_m: float = Field(10.0, ge=0)
    under_keel_clearance_m: float = Field(1.0, ge=0)
    berthing_duration_h: float = Field(1.0, ge=0)
    unberthing_duration_h: float = Field(0.5, ge=0)

    # Cranes and handling
    min_cranes_per_vessel: int = Field(1, ge=1)
    max_cranes_per_vessel: int = Field(3, ge=1)
    crane_spacing_m: float = Field(70.0, gt=0)
    efficiency_by_crane_count: list[float] = Field(default_factory=lambda: [1.0, 0.95, 0.90, 0.85])
    productivity_multiplier: float = Field(1.0, gt=0, le=2)
    productivity_noise_cv: float = Field(0.10, ge=0, le=1)
    handling_batch_moves: int = Field(
        50, ge=1, le=2000, description="Moves per yard-transfer batch (event granularity)"
    )

    # Downtime
    use_dataset_downtime: bool = Field(
        True, description="Apply the dataset's maintenance/failure/closure events"
    )
    failure_mtbf_h: float | None = Field(
        None, gt=0, description="Additional stochastic crane failures drawn by the simulation"
    )
    failure_mttr_h: float = Field(4.0, gt=0)

    # Yard
    yard_capacity: int | None = Field(
        None, gt=0, description="None = sum of the dataset's active yard zones"
    )
    initial_backlog_ratio: float = Field(0.25, ge=0, le=1)
    initial_clearance_days: float = Field(4.0, gt=0)
    import_dwell_days: FloatRange = FloatRange(min=1.0, max=4.0)
    export_lead_days: FloatRange = FloatRange(min=0.5, max=2.5)
    gate_batches_per_lot: int = Field(3, ge=1, le=24)
    allow_yard_overflow: bool = False

    # Run control and KPIs
    max_time_h: float | None = Field(None, gt=0, description="Cut-off; None = 3 x dataset horizon")
    congestion_queue_threshold: int = Field(
        2, ge=1, description="Congestion = at least this many vessels waiting for a berth"
    )

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        if self.min_cranes_per_vessel > self.max_cranes_per_vessel:
            raise ValueError("min_cranes_per_vessel must be <= max_cranes_per_vessel")
        if not self.efficiency_by_crane_count or any(
            not 0 < e <= 1 for e in self.efficiency_by_crane_count
        ):
            raise ValueError("efficiency factors must lie in (0, 1]")
        if self.import_dwell_days.min <= 0 or self.export_lead_days.min < 0:
            raise ValueError("dwell must be > 0 and export lead >= 0")
        if (self.strategy is Strategy.OPTIMIZED) != (self.plan is not None):
            raise ValueError("a plan is required by, and only allowed with, strategy OPTIMIZED")
        if self.plan is not None:
            codes = [p.visit_code for p in self.plan]
            if len(set(codes)) != len(codes):
                raise ValueError("each visit may appear only once in the plan")
            if any(p.n_cranes > self.max_cranes_per_vessel for p in self.plan):
                raise ValueError("a planned crane count exceeds max_cranes_per_vessel")
        return self

    @classmethod
    def from_terminal_config(cls, cfg: TerminalConfig, **overrides: Any) -> SimulationConfig:
        base = {
            "seed": cfg.seed,
            "arrival_noise_sd_h": cfg.demand.eta_deviation_sd_h,
            "length_margin_m": cfg.safety.length_margin_m,
            "under_keel_clearance_m": cfg.safety.under_keel_clearance_m,
            "berthing_duration_h": cfg.operations.berthing_duration_h,
            "unberthing_duration_h": cfg.operations.unberthing_duration_h,
            "min_cranes_per_vessel": cfg.cranes.min_cranes_per_vessel,
            "max_cranes_per_vessel": cfg.cranes.max_cranes_per_vessel,
            "crane_spacing_m": cfg.cranes.crane_spacing_m,
            "efficiency_by_crane_count": list(cfg.cranes.efficiency_by_crane_count),
            "productivity_multiplier": cfg.cranes.productivity_multiplier,
            "productivity_noise_cv": cfg.cranes.productivity_noise_cv,
            "initial_backlog_ratio": cfg.yard.initial_occupancy_ratio,
            "initial_clearance_days": cfg.yard.initial_clearance_days,
            "import_dwell_days": cfg.yard.import_dwell_days,
            "export_lead_days": cfg.yard.export_arrival_days_before,
            "gate_batches_per_lot": cfg.yard.gate_batches_per_lot,
            "allow_yard_overflow": cfg.yard.allow_overflow,
        }
        return cls.model_validate({**base, **overrides})
