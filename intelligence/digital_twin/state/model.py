"""Virtual terminal state (pure data, serialisable)."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from enum import StrEnum
from typing import Any

from intelligence.domain.enums import BerthStatus, CraneStatus, VisitStatus
from intelligence.domain.records import TerminalDataset


class VesselPhase(StrEnum):
    EXPECTED = "EXPECTED"  # scheduled (ETA known), not arrived yet
    ARRIVED = "ARRIVED"  # arrived, berth request being processed
    WAITING = "WAITING"  # at anchorage, waiting for a berth
    BERTHING = "BERTHING"  # berth allocated, mooring in progress
    MOORED = "MOORED"  # moored, waiting for cranes / first batch
    HANDLING = "HANDLING"  # cargo handling in progress
    UNBERTHING = "UNBERTHING"  # handling complete, leaving the berth
    DEPARTED = "DEPARTED"


class CranePhase(StrEnum):
    IDLE = "IDLE"
    WORKING = "WORKING"
    DOWN = "DOWN"  # maintenance or failure


@dataclass
class VesselTwin:
    visit_code: str
    vessel_code: str
    name: str
    vessel_class: str
    length_m: float
    priority: int
    eta_h: float
    import_moves: int
    export_moves: int
    phase: VesselPhase = VesselPhase.EXPECTED
    arrival_h: float | None = None
    berth: str | None = None
    berth_start_h: float | None = None
    handling_start_h: float | None = None
    handling_end_h: float | None = None
    departure_h: float | None = None
    cranes: list[str] = field(default_factory=list)
    discharged: int = 0
    loaded: int = 0
    blocked_by_yard: bool = False
    waiting_for_exports: bool = False

    @property
    def moves_total(self) -> int:
        return self.import_moves + self.export_moves

    @property
    def moves_done(self) -> int:
        return self.discharged + self.loaded


@dataclass
class BerthTwin:
    code: str
    name: str
    length_m: float
    depth_m: float
    position_m: float
    occupant: str | None = None
    closed: bool = False


@dataclass
class CraneTwin:
    code: str
    name: str
    productivity: float
    phase: CranePhase = CranePhase.IDLE
    vessel: str | None = None
    down_kind: str | None = None


@dataclass
class YardTwin:
    capacity: int
    occupancy: int
    discharged: int = 0
    loaded: int = 0
    gate_in: int = 0
    gate_out: int = 0


@dataclass
class TwinState:
    time_h: float
    event_index: int  # number of events applied
    vessels: dict[str, VesselTwin]
    berths: dict[str, BerthTwin]
    cranes: dict[str, CraneTwin]
    yard: YardTwin
    queue: list[str] = field(default_factory=list)  # waiting visits, in order of joining
    arrived: int = 0
    departed: int = 0
    ended: bool = False

    # ------------------------------------------------------------------ derived views
    def summary(self) -> dict[str, Any]:
        working = sum(1 for c in self.cranes.values() if c.phase is CranePhase.WORKING)
        down = sum(1 for c in self.cranes.values() if c.phase is CranePhase.DOWN)
        return {
            "queue_length": len(self.queue),
            "berths_occupied": sum(1 for b in self.berths.values() if b.occupant),
            "berths_closed": sum(1 for b in self.berths.values() if b.closed),
            "berths_total": len(self.berths),
            "cranes_working": working,
            "cranes_down": down,
            "cranes_idle": len(self.cranes) - working - down,
            "yard_occupancy": self.yard.occupancy,
            "yard_capacity": self.yard.capacity,
            "yard_occupancy_ratio": round(self.yard.occupancy / self.yard.capacity, 4)
            if self.yard.capacity
            else None,
            "vessels_arrived": self.arrived,
            "vessels_departed": self.departed,
            "vessels_in_port": self.arrived - self.departed,
            "vessels_blocked_by_yard": sum(1 for v in self.vessels.values() if v.blocked_by_yard),
            "moves_handled": self.yard.discharged + self.yard.loaded,
        }

    def to_dict(self) -> dict[str, Any]:
        def vessel(v: VesselTwin) -> dict[str, Any]:
            d = asdict(v)
            d["moves_total"], d["moves_done"] = v.moves_total, v.moves_done
            return d

        return {
            "time_h": self.time_h,
            "event_index": self.event_index,
            "ended": self.ended,
            "summary": self.summary(),
            "queue": list(self.queue),
            "vessels": [
                vessel(v) for v in sorted(self.vessels.values(), key=lambda v: v.visit_code)
            ],
            "berths": [asdict(b) for b in sorted(self.berths.values(), key=lambda b: b.position_m)],
            "cranes": [asdict(c) for c in sorted(self.cranes.values(), key=lambda c: c.code)],
            "yard": asdict(self.yard),
        }


def initial_state(ds: TerminalDataset, yard_capacity: int, yard_initial: int) -> TwinState:
    """State at t=0: every visit EXPECTED, berths free, cranes idle, yard at its initial level."""
    vessels = {v.code: v for v in ds.vessels}
    twins = {}
    for visit in ds.visits:
        if visit.status is VisitStatus.CANCELLED:
            continue
        vessel = vessels[visit.vessel_code]
        twins[visit.code] = VesselTwin(
            visit_code=visit.code,
            vessel_code=vessel.code,
            name=vessel.name,
            vessel_class=vessel.vessel_class.value,
            length_m=vessel.length_m,
            priority=vessel.priority,
            eta_h=visit.eta_h,
            import_moves=visit.import_moves,
            export_moves=visit.export_moves,
        )
    berths = {
        b.code: BerthTwin(b.code, b.name, b.length_m, b.depth_m, b.position_m)
        for b in ds.berths
        if b.status is BerthStatus.AVAILABLE
    }
    cranes = {
        c.code: CraneTwin(c.code, c.name, c.productivity_moves_per_hour)
        for c in ds.cranes
        if c.status is CraneStatus.OPERATIONAL
    }
    return TwinState(0.0, 0, twins, berths, cranes, YardTwin(yard_capacity, yard_initial))
