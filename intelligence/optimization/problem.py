"""Planning problem instance built from a dataset (see docs/mathematical_models/bap.md)."""

from __future__ import annotations

import math
from dataclasses import dataclass, field, replace
from datetime import datetime

from intelligence.domain.enums import (
    BerthStatus,
    CraneStatus,
    ResourceType,
    VisitStatus,
)
from intelligence.domain.records import TerminalDataset
from intelligence.domain.rules import berth_fits_vessel, crane_efficiency
from intelligence.optimization.config import ArrivalBasis, PlanningConfig

SCALE = 1000  # work units: 1 move = SCALE units (keeps capacities integral)


@dataclass(frozen=True)
class Diagnostic:
    code: str
    message: str
    entity: str | None = None


@dataclass(frozen=True)
class PVessel:
    code: str  # visit code
    vessel_code: str
    arrival_h: float
    arrival_slot: int
    length_m: float
    draft_m: float
    priority: int
    weight: float
    moves: int
    due_h: float
    berths: tuple[str, ...]  # compatible berth codes
    q_min: int
    q_max: int

    @property
    def crane_counts(self) -> range:
        return range(self.q_min, self.q_max + 1)


@dataclass(frozen=True)
class PBerth:
    code: str
    length_m: float
    depth_m: float
    position_m: float
    closures: tuple[tuple[int, int], ...] = ()


@dataclass(frozen=True)
class PCrane:
    code: str
    productivity: float  # moves/h
    downtime: tuple[tuple[int, int], ...] = ()


def _merge(windows: list[tuple[int, int]]) -> tuple[tuple[int, int], ...]:
    out: list[tuple[int, int]] = []
    for s, e in sorted(windows):
        if e <= s:
            continue
        if out and s <= out[-1][1]:
            out[-1] = (out[-1][0], max(out[-1][1], e))
        else:
            out.append((s, e))
    return tuple(out)


@dataclass
class Problem:
    config: PlanningConfig
    start_time: datetime
    slot_h: float
    sigma: int  # mooring slots
    upsilon: int  # unmooring slots
    vessels: list[PVessel]
    berths: list[PBerth]
    cranes: list[PCrane]
    horizon_slots: int = 0
    infeasible_vessels: list[Diagnostic] = field(default_factory=list)

    # ------------------------------------------------------------------ work rule
    def efficiency(self, q: int) -> float:
        return crane_efficiency(q, self.config.efficiency_by_crane_count)

    def rate(self, crane: PCrane, q: int) -> int:
        """Integer work units crane ``crane`` delivers per slot when q cranes work together."""
        return math.floor(
            SCALE
            * crane.productivity
            * self.config.productivity_multiplier
            * self.slot_h
            * self.efficiency(q)
        )

    @property
    def mean_productivity(self) -> float:
        return sum(c.productivity for c in self.cranes) / len(self.cranes)

    def nominal_rate(self, q: int) -> int:
        return math.floor(
            SCALE
            * self.mean_productivity
            * self.config.productivity_multiplier
            * self.slot_h
            * self.efficiency(q)
        )

    @staticmethod
    def slots_for(capacity_per_slot: int, moves: int) -> int:
        """Smallest p with capacity_per_slot * p >= SCALE * moves."""
        if moves <= 0:
            return 0
        if capacity_per_slot <= 0:
            raise ValueError("crane capacity per slot must be > 0")
        return -(-(SCALE * moves) // capacity_per_slot)

    def handling_slots(self, v: PVessel, cranes: list[PCrane]) -> int:
        q = len(cranes)
        return self.slots_for(sum(self.rate(c, q) for c in cranes), v.moves)

    def nominal_slots(self, v: PVessel) -> int:
        return self.slots_for(v.q_max * self.nominal_rate(v.q_max), v.moves)

    def fastest_slots(self, v: PVessel) -> int:
        best = None
        ranked = sorted(self.cranes, key=lambda c: -c.productivity)
        for q in v.crane_counts:
            p = self.handling_slots(v, ranked[:q])
            best = p if best is None else min(best, p)
        assert best is not None
        return best

    def slowest_slots(self, v: PVessel) -> int:
        """Upper bound on handling time: q_min slowest cranes."""
        ranked = sorted(self.cranes, key=lambda c: c.productivity)
        return max(self.handling_slots(v, ranked[:q]) for q in v.crane_counts if q <= len(ranked))

    def to_slot_ceil(self, hours: float) -> int:
        return max(0, math.ceil(hours / self.slot_h - 1e-9))

    def with_horizon(self, horizon_h: float) -> Problem:
        return replace(self, horizon_slots=self.to_slot_ceil(horizon_h))

    @property
    def horizon_h(self) -> float:
        return self.horizon_slots * self.slot_h


def build_problem(ds: TerminalDataset, cfg: PlanningConfig) -> Problem:
    slot_h = cfg.slot_h

    def floor_slot(h: float) -> int:
        return max(0, math.floor(h / slot_h + 1e-9))

    def ceil_slot(h: float) -> int:
        return max(0, math.ceil(h / slot_h - 1e-9))

    berth_windows: dict[str, list[tuple[int, int]]] = {}
    crane_windows: dict[str, list[tuple[int, int]]] = {}
    if cfg.use_dataset_downtime:
        for m in ds.maintenance:
            target = crane_windows if m.resource_type is ResourceType.CRANE else berth_windows
            # outward rounding: a resource is unavailable in every slot touched by the window
            target.setdefault(m.resource_code, []).append(
                (floor_slot(m.start_h), ceil_slot(m.end_h))
            )

    berths = [
        PBerth(b.code, b.length_m, b.depth_m, b.position_m, _merge(berth_windows.get(b.code, [])))
        for b in sorted(ds.berths, key=lambda b: b.code)
        if b.status is BerthStatus.AVAILABLE
    ]
    cranes = [
        PCrane(c.code, c.productivity_moves_per_hour, _merge(crane_windows.get(c.code, [])))
        for c in sorted(ds.cranes, key=lambda c: c.code)
        if c.status is CraneStatus.OPERATIONAL
    ]
    vessels_by_code = {v.code: v for v in ds.vessels}
    out: list[PVessel] = []
    for visit in sorted(ds.visits, key=lambda v: v.code):
        if visit.status is VisitStatus.CANCELLED:
            continue
        vessel = vessels_by_code[visit.vessel_code]
        arrival = visit.eta_h
        if cfg.arrival_basis is ArrivalBasis.ATA and visit.ata_h is not None:
            arrival = visit.ata_h
        arrival = max(0.0, arrival)
        compatible = tuple(
            b.code
            for b in berths
            if berth_fits_vessel(
                berth_length_m=b.length_m,
                berth_depth_m=b.depth_m,
                vessel_length_m=vessel.length_m,
                vessel_draft_m=vessel.draft_m,
                length_margin_m=cfg.length_margin_m,
                under_keel_clearance_m=cfg.under_keel_clearance_m,
            )
        )
        by_length = math.floor(vessel.length_m / cfg.crane_spacing_m)
        q_max = max(
            cfg.min_cranes_per_vessel, min(cfg.max_cranes_per_vessel, by_length, len(cranes))
        )
        out.append(
            PVessel(
                code=visit.code,
                vessel_code=vessel.code,
                arrival_h=arrival,
                arrival_slot=ceil_slot(arrival),
                length_m=vessel.length_m,
                draft_m=vessel.draft_m,
                priority=vessel.priority,
                weight=cfg.priority_weights.get(vessel.priority, 1.0),
                moves=visit.import_moves + visit.export_moves,
                due_h=arrival + cfg.due_allowance_h,
                berths=compatible,
                q_min=cfg.min_cranes_per_vessel,
                q_max=q_max,
            )
        )
    return Problem(
        config=cfg,
        start_time=ds.start_time,
        slot_h=slot_h,
        sigma=ceil_slot(cfg.berthing_duration_h),
        upsilon=ceil_slot(cfg.unberthing_duration_h),
        vessels=out,
        berths=berths,
        cranes=cranes,
    )


def prechecks(problem: Problem) -> list[Diagnostic]:
    """Structural infeasibility, detectable without a solver."""
    issues: list[Diagnostic] = []
    if not problem.berths:
        issues.append(Diagnostic("no_berth", "no AVAILABLE berth"))
    if len(problem.cranes) < problem.config.min_cranes_per_vessel:
        issues.append(
            Diagnostic(
                "not_enough_cranes",
                f"{len(problem.cranes)} OPERATIONAL crane(s) < minimum per vessel "
                f"({problem.config.min_cranes_per_vessel})",
            )
        )
        return issues
    for v in problem.vessels:
        if not v.berths:
            issues.append(
                Diagnostic(
                    "vessel_fits_no_berth",
                    f"{v.code}: length {v.length_m} m / draft {v.draft_m} m fits no berth",
                    v.code,
                )
            )
            continue
        if problem.config.hard_horizon and problem.horizon_slots:
            earliest = v.arrival_slot + problem.sigma + problem.fastest_slots(v) + problem.upsilon
            if earliest > problem.horizon_slots:
                issues.append(
                    Diagnostic(
                        "horizon_too_short",
                        f"{v.code}: earliest possible departure {earliest * problem.slot_h:.2f} h "
                        f"exceeds the planning horizon {problem.horizon_h:.2f} h",
                        v.code,
                    )
                )
    return issues
