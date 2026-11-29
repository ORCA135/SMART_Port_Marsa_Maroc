"""Immutable simulation outputs (framework-independent)."""

from __future__ import annotations

from dataclasses import dataclass, field

from analytics.kpi_engine import KPIInput, VisitTimes
from intelligence.simulation.config import SimulationConfig
from intelligence.simulation.entities.vessel import SimVessel
from intelligence.simulation.events import SimEvent


def round_largest_remainder(values: list[float], total: int) -> list[int]:
    """Round non-negative floats to integers that sum exactly to ``total``."""
    if not values:
        return []
    base = [int(v) for v in values]
    remainder = total - sum(base)
    order = sorted(range(len(values)), key=lambda i: (-(values[i] - base[i]), i))
    for i in order[: max(0, remainder)]:
        base[i] += 1
    return base


@dataclass(frozen=True, slots=True)
class ResourceInterval:
    resource: str
    start_h: float
    end_h: float
    visit_code: str | None = None
    moves: int | None = None
    kind: str | None = None


@dataclass(frozen=True, slots=True)
class VisitOutcome:
    visit_code: str
    vessel_code: str
    priority: int
    import_moves: int
    export_moves: int
    eta_h: float
    arrival_h: float
    berth_code: str | None
    berth_start_h: float | None
    berthed_h: float | None
    handling_start_h: float | None
    handling_end_h: float | None
    departure_h: float | None
    moves_done: int
    yard_blocked_h: float
    export_wait_h: float
    crane_wait_h: float

    @classmethod
    def from_vessel(cls, v: SimVessel) -> VisitOutcome:
        return cls(
            v.visit_code, v.vessel_code, v.priority, v.import_moves, v.export_moves, v.eta_h,
            v.arrival_h, v.berth_code, v.berth_start_h, v.berthed_h, v.handling_start_h,
            v.handling_end_h, v.departure_h, v.moves_done, v.yard_blocked_h, v.export_wait_h,
            v.crane_wait_h,
        )  # fmt: skip

    @property
    def moves(self) -> int:
        return self.import_moves + self.export_moves

    @property
    def completed(self) -> bool:
        return self.departure_h is not None

    @property
    def waiting_h(self) -> float | None:
        return None if self.berth_start_h is None else self.berth_start_h - self.arrival_h


@dataclass
class SimulationResult:
    config: SimulationConfig
    model_version: str
    end_h: float
    ended_by: str  # "completed" | "cutoff"
    berth_codes: list[str]
    crane_codes: list[str]
    visits: list[VisitOutcome]
    berth_occupations: list[ResourceInterval]
    crane_assignments: list[ResourceInterval]
    crane_downtime: list[ResourceInterval]
    berth_closures: list[ResourceInterval]
    closure_overruns: list[tuple[str, str, float]]
    yard_capacity: int
    yard_initial: int
    yard_series: list[tuple[float, int]]
    yard_inflow: dict[str, int]
    yard_outflow: dict[str, int]
    yard_final: int
    queue_series: list[tuple[float, int]]
    events: list[SimEvent] = field(repr=False)

    def to_kpi_input(self) -> KPIInput:
        return KPIInput(
            window_h=self.end_h,
            berths=self.berth_codes,
            cranes=self.crane_codes,
            visits=[
                VisitTimes(
                    arrival_h=v.arrival_h,
                    berth_start_h=v.berth_start_h,
                    handling_start_h=v.handling_start_h,
                    handling_end_h=v.handling_end_h,
                    departure_h=v.departure_h,
                    moves_done=v.moves_done,
                    yard_blocked_h=v.yard_blocked_h,
                )
                for v in self.visits
            ],
            berth_busy=[(i.resource, i.start_h, i.end_h) for i in self.berth_occupations],
            berth_unavailable=[(i.resource, i.start_h, i.end_h) for i in self.berth_closures],
            crane_busy=[(i.resource, i.start_h, i.end_h) for i in self.crane_assignments],
            crane_unavailable=[(i.resource, i.start_h, i.end_h) for i in self.crane_downtime],
            yard_capacity=self.yard_capacity,
            yard_series=self.yard_series,
            queue_series=self.queue_series,
            congestion_threshold=self.config.congestion_queue_threshold,
        )
