"""Validated configuration of the synthetic terminal and its demand.

The defaults are the *initial demonstration assumptions* from the project
specification (3 berths, 6 quay cranes, 30 vessel visits over 30 days, 300-1500
moves per call, 20-30 moves/h per crane, 5000-container yard). They are NOT facts
about the Port of Casablanca. They live only here and can be overridden per dataset.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Literal, Self

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, field_validator, model_validator

from intelligence.domain.enums import DatasetProfile, VesselClass
from intelligence.domain.rules import berth_fits_vessel

MAX_VISITS = 2000
MAX_HORIZON_DAYS = 365


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class FloatRange(_Strict):
    min: float
    max: float

    @model_validator(mode="after")
    def _ordered(self) -> Self:
        if self.min > self.max:
            raise ValueError(f"range min ({self.min}) must be <= max ({self.max})")
        return self


class IntRange(_Strict):
    min: int
    max: int

    @model_validator(mode="after")
    def _ordered(self) -> Self:
        if self.min > self.max:
            raise ValueError(f"range min ({self.min}) must be <= max ({self.max})")
        return self


class BerthSpec(_Strict):
    code: str = Field(min_length=1, max_length=16)
    name: str = Field(min_length=1, max_length=64)
    length_m: float = Field(gt=0, le=2000)
    depth_m: float = Field(gt=0, le=30)
    position_m: float = Field(ge=0, description="Start chainage along the quay (schematic)")


class VesselClassSpec(_Strict):
    vessel_class: VesselClass
    probability: float = Field(gt=0, le=1)
    length_m: FloatRange
    beam_m: FloatRange
    draft_m: FloatRange
    capacity_teu: IntRange
    moves_per_call: IntRange = Field(description="Container moves (import + export) per call")


class SafetyConfig(_Strict):
    length_margin_m: float = Field(10.0, ge=0, description="Berth length >= vessel length + margin")
    under_keel_clearance_m: float = Field(1.0, ge=0, description="Berth depth >= draft + UKC")


class DemandConfig(_Strict):
    n_visits: int = Field(30, ge=1, le=MAX_VISITS)
    horizon_days: float = Field(30.0, gt=0, le=MAX_HORIZON_DAYS)
    demand_multiplier: float = Field(
        1.0, gt=0, le=5, description="Scales the number of visits (e.g. 1.2 = +20% demand)"
    )
    arrival_process: Literal["poisson", "uniform"] = Field(
        "poisson",
        description="poisson: Poisson process conditioned on the visit count "
        "(sorted uniform arrival times); uniform: evenly spaced with jitter",
    )
    burst_fraction: float = Field(
        0.0, ge=0, le=1, description="Share of arrivals pulled into arrival bursts (peak demand)"
    )
    burst_window_h: float = Field(12.0, gt=0, description="Spread (≈ ±2σ) of an arrival burst")
    eta_deviation_sd_h: float = Field(
        3.0, ge=0, description="Std. dev. of actual arrival time around ETA (hours)"
    )
    import_share: FloatRange = FloatRange(min=0.4, max=0.6)
    priority_probabilities: dict[int, float] = Field(
        default_factory=lambda: {1: 0.15, 2: 0.35, 3: 0.50},
        description="Probability of each priority level (1 = highest)",
    )

    @field_validator("priority_probabilities")
    @classmethod
    def _valid_priorities(cls, value: dict[int, float]) -> dict[int, float]:
        if not value or any(p not in (1, 2, 3, 4, 5) for p in value):
            raise ValueError("priority levels must be within 1..5")
        if any(v < 0 for v in value.values()) or abs(sum(value.values()) - 1.0) > 1e-6:
            raise ValueError("priority probabilities must be >= 0 and sum to 1")
        return value

    @model_validator(mode="after")
    def _share_bounds(self) -> Self:
        if not (self.import_share.min >= 0 and self.import_share.max <= 1):
            raise ValueError("import_share must lie within [0, 1]")
        if round(self.n_visits * self.demand_multiplier) > MAX_VISITS:
            raise ValueError(f"n_visits x demand_multiplier must not exceed {MAX_VISITS}")
        return self

    @property
    def effective_visits(self) -> int:
        return max(1, round(self.n_visits * self.demand_multiplier))

    @property
    def horizon_h(self) -> float:
        return self.horizon_days * 24.0


class CraneConfig(_Strict):
    count: int = Field(6, ge=1, le=100)
    productivity_moves_per_hour: FloatRange = FloatRange(min=20.0, max=30.0)
    productivity_multiplier: float = Field(
        1.0, gt=0, le=2, description="Scenario-level productivity factor (e.g. 0.85 = -15%)"
    )
    productivity_noise_cv: float = Field(
        0.10, ge=0, le=1, description="Coefficient of variation of the per-visit lognormal noise"
    )
    efficiency_by_crane_count: list[float] = Field(
        default_factory=lambda: [1.0, 0.95, 0.90, 0.85],
        description="Interference factor for 1, 2, 3, 4+ cranes on the same vessel",
    )
    min_cranes_per_vessel: int = Field(1, ge=1)
    max_cranes_per_vessel: int = Field(3, ge=1)
    crane_spacing_m: float = Field(
        70.0, gt=0, description="Minimum vessel length per working crane (physical limit)"
    )

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        if self.productivity_moves_per_hour.min <= 0:
            raise ValueError("crane productivity must be > 0")
        if self.min_cranes_per_vessel > self.max_cranes_per_vessel:
            raise ValueError("min_cranes_per_vessel must be <= max_cranes_per_vessel")
        if self.min_cranes_per_vessel > self.count:
            raise ValueError("min_cranes_per_vessel exceeds the number of cranes")
        if not self.efficiency_by_crane_count or any(
            not 0 < e <= 1 for e in self.efficiency_by_crane_count
        ):
            raise ValueError("efficiency factors must lie in (0, 1]")
        return self


class BerthClosureSpec(_Strict):
    berth_code: str
    start_h: float = Field(ge=0, description="Hours after the dataset start time")
    duration_h: float = Field(gt=0)


class MaintenanceConfig(_Strict):
    planned_interval_days: float | None = Field(
        10.0, gt=0, description="Planned crane maintenance every N days (None = none)"
    )
    planned_duration_h: float = Field(6.0, gt=0)
    failure_mtbf_h: float | None = Field(
        None, gt=0, description="Mean time between crane failures (None = no random failures)"
    )
    failure_mttr_h: float = Field(4.0, gt=0, description="Mean time to repair (exponential)")
    berth_closures: list[BerthClosureSpec] = Field(default_factory=list)


class YardZoneSpec(_Strict):
    code: str = Field(min_length=1, max_length=16)
    name: str = Field(min_length=1, max_length=64)
    capacity: int = Field(gt=0, description="Capacity in containers")


class YardConfig(_Strict):
    zones: list[YardZoneSpec] = Field(
        default_factory=lambda: [
            YardZoneSpec(code=f"Y{i}", name=f"Yard block {i}", capacity=1250) for i in range(1, 5)
        ]
    )
    initial_occupancy_ratio: float = Field(
        0.25,
        ge=0,
        le=1,
        description="Pre-horizon import backlog at t=0 (share of capacity), cleared via the gate. "
        "Export containers of early vessels whose gate-in precedes t=0 are added on top.",
    )
    initial_clearance_days: float = Field(
        4.0, gt=0, description="Initial backlog leaves the yard (gate-out) over this period"
    )
    # Calibrated so that the NORMAL profile fits a 5000-container yard for 50/50 tested
    # seeds (see docs/experiments/m2_yard_calibration.md). Assumptions, not port data.
    import_dwell_days: FloatRange = FloatRange(min=1.0, max=4.0)
    export_arrival_days_before: FloatRange = FloatRange(min=0.5, max=2.5)
    gate_batches_per_lot: int = Field(3, ge=1, le=24)
    handling_batch_h: float = Field(2.0, gt=0, description="Granularity of discharge/load events")
    allow_overflow: bool = Field(
        False, description="Only for explicit overflow scenarios: allow occupancy > capacity"
    )

    @model_validator(mode="after")
    def _positive_dwell(self) -> Self:
        # At least one hour ensures a lot is in the yard before it can leave it.
        if self.import_dwell_days.min < 1 / 24 or self.export_arrival_days_before.min < 1 / 24:
            raise ValueError("import dwell and export lead times must be >= 1 hour (1/24 day)")
        return self

    @property
    def total_capacity(self) -> int:
        return sum(z.capacity for z in self.zones)


class OperationsConfig(_Strict):
    include_operations: bool = Field(
        True,
        description="True: also generate a synthetic operations log (berthing, crane "
        "assignments, yard events) with a greedy FIFO dispatcher. False: demand only "
        "(visits SCHEDULED with ETA), e.g. as input to optimisation.",
    )
    berthing_duration_h: float = Field(1.0, ge=0)
    unberthing_duration_h: float = Field(0.5, ge=0)


def _default_berths() -> list[BerthSpec]:
    return [
        BerthSpec(code="B1", name="Berth 1", length_m=350, depth_m=14.0, position_m=0),
        BerthSpec(code="B2", name="Berth 2", length_m=300, depth_m=12.5, position_m=370),
        BerthSpec(code="B3", name="Berth 3", length_m=250, depth_m=11.0, position_m=690),
    ]


def _default_vessel_classes() -> list[VesselClassSpec]:
    return [
        VesselClassSpec(
            vessel_class=VesselClass.FEEDER,
            probability=0.35,
            length_m=FloatRange(min=120, max=180),
            beam_m=FloatRange(min=20, max=28),
            draft_m=FloatRange(min=7.0, max=9.0),
            capacity_teu=IntRange(min=800, max=1800),
            moves_per_call=IntRange(min=300, max=600),
        ),
        VesselClassSpec(
            vessel_class=VesselClass.REGIONAL,
            probability=0.35,
            length_m=FloatRange(min=180, max=240),
            beam_m=FloatRange(min=28, max=32),
            draft_m=FloatRange(min=9.0, max=11.0),
            capacity_teu=IntRange(min=1800, max=4000),
            moves_per_call=IntRange(min=500, max=1000),
        ),
        VesselClassSpec(
            vessel_class=VesselClass.MAINLINE,
            probability=0.30,
            length_m=FloatRange(min=240, max=330),
            beam_m=FloatRange(min=32, max=45),
            draft_m=FloatRange(min=11.0, max=13.0),
            capacity_teu=IntRange(min=4000, max=9000),
            moves_per_call=IntRange(min=900, max=1500),
        ),
    ]


class TerminalConfig(_Strict):
    """Complete, self-contained description of a synthetic terminal + demand scenario."""

    profile: DatasetProfile = DatasetProfile.NORMAL
    seed: int = Field(42, ge=0, le=2**32 - 1)
    start_time: AwareDatetime = Field(
        default_factory=lambda: datetime(2026, 1, 5, tzinfo=UTC),
        description="Dataset epoch (UTC). Simulated hours are measured from here.",
    )
    berths: list[BerthSpec] = Field(default_factory=_default_berths, min_length=1, max_length=50)
    vessel_classes: list[VesselClassSpec] = Field(
        default_factory=_default_vessel_classes, min_length=1
    )
    safety: SafetyConfig = SafetyConfig()
    demand: DemandConfig = DemandConfig()
    cranes: CraneConfig = CraneConfig()
    maintenance: MaintenanceConfig = MaintenanceConfig()
    yard: YardConfig = YardConfig()
    operations: OperationsConfig = OperationsConfig()

    @field_validator("start_time")
    @classmethod
    def _to_utc(cls, value: datetime) -> datetime:
        return value.astimezone(UTC)

    @model_validator(mode="after")
    def _cross_checks(self) -> Self:
        codes = [b.code for b in self.berths]
        if len(set(codes)) != len(codes):
            raise ValueError("berth codes must be unique")
        zone_codes = [z.code for z in self.yard.zones]
        if len(set(zone_codes)) != len(zone_codes):
            raise ValueError("yard zone codes must be unique")
        if not self.yard.zones:
            raise ValueError("at least one yard zone is required")
        total_p = sum(c.probability for c in self.vessel_classes)
        if abs(total_p - 1.0) > 1e-6:
            raise ValueError(f"vessel class probabilities must sum to 1 (got {total_p:.4f})")
        for closure in self.maintenance.berth_closures:
            if closure.berth_code not in codes:
                raise ValueError(f"berth closure references unknown berth {closure.berth_code!r}")
        # Every vessel class, at its largest dimensions, must fit at least one berth.
        for vc in self.vessel_classes:
            if not any(
                berth_fits_vessel(
                    berth_length_m=b.length_m,
                    berth_depth_m=b.depth_m,
                    vessel_length_m=vc.length_m.max,
                    vessel_draft_m=vc.draft_m.max,
                    length_margin_m=self.safety.length_margin_m,
                    under_keel_clearance_m=self.safety.under_keel_clearance_m,
                )
                for b in self.berths
            ):
                raise ValueError(
                    f"vessel class {vc.vessel_class} (max length {vc.length_m.max} m, "
                    f"max draft {vc.draft_m.max} m) fits no berth with the safety margins"
                )
        return self


def profile_config(profile: DatasetProfile | str, seed: int | None = None) -> TerminalConfig:
    """Preset configurations. Each is an assumption set, documented in docs/requirements."""
    profile = DatasetProfile(profile)
    base = TerminalConfig()
    if profile is DatasetProfile.NORMAL or profile is DatasetProfile.CUSTOM:
        cfg = base.model_copy(update={"profile": profile})
    elif profile is DatasetProfile.PEAK:
        # Stress dataset: +40% visits with arrival bursts. With a 5000-container yard this
        # overflows for a sizeable share of seeds, so it is an EXPLICIT overflow scenario:
        # overflow is kept visible and reported as validation warnings.
        cfg = base.model_copy(
            update={
                "profile": profile,
                "demand": base.demand.model_copy(
                    update={"demand_multiplier": 1.4, "burst_fraction": 0.3}
                ),
                "yard": base.yard.model_copy(update={"allow_overflow": True}),
            }
        )
    elif profile is DatasetProfile.DISRUPTION:
        cfg = base.model_copy(
            update={
                "profile": profile,
                "cranes": base.cranes.model_copy(update={"productivity_multiplier": 0.85}),
                "maintenance": base.maintenance.model_copy(
                    update={
                        "failure_mtbf_h": 150.0,
                        "failure_mttr_h": 8.0,
                        "berth_closures": [
                            BerthClosureSpec(berth_code="B2", start_h=240.0, duration_h=48.0)
                        ],
                    }
                ),
            }
        )
    else:  # pragma: no cover - exhaustive enum
        raise ValueError(f"unknown profile {profile}")
    if seed is not None:
        cfg = cfg.model_copy(update={"seed": seed})
    # Re-validate the assembled model (model_copy skips validation).
    return TerminalConfig.model_validate(cfg.model_dump())
