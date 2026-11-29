"""Simulation event types and the append-only event log."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any


class EventType(StrEnum):
    # Vessel flow (specification order)
    VESSEL_ARRIVAL = "VESSEL_ARRIVAL"
    WAITING_FOR_BERTH = "WAITING_FOR_BERTH"
    BERTHING_START = "BERTHING_START"  # berth allocated, mooring begins
    BERTHING_COMPLETE = "BERTHING_COMPLETE"  # moored, ready for cranes
    CRANE_ASSIGNED = "CRANE_ASSIGNED"
    CRANE_RELEASED = "CRANE_RELEASED"
    HANDLING_START = "HANDLING_START"  # first crane starts working
    YARD_TRANSFER = "YARD_TRANSFER"  # batch of moves (details.direction = DISCHARGE | LOAD)
    YARD_BLOCKED = "YARD_BLOCKED"  # discharge waits for yard space (downstream blocking)
    YARD_UNBLOCKED = "YARD_UNBLOCKED"
    EXPORT_WAIT = "EXPORT_WAIT"  # loading waits for export containers to reach the yard
    EXPORT_READY = "EXPORT_READY"
    HANDLING_COMPLETE = "HANDLING_COMPLETE"
    VESSEL_DEPARTURE = "VESSEL_DEPARTURE"
    # Resources
    CRANE_DOWN = "CRANE_DOWN"
    CRANE_UP = "CRANE_UP"
    BERTH_CLOSED = "BERTH_CLOSED"
    BERTH_REOPENED = "BERTH_REOPENED"
    # Land side
    GATE_IN = "GATE_IN"
    GATE_IN_BLOCKED = "GATE_IN_BLOCKED"
    GATE_OUT = "GATE_OUT"
    # Run
    SIMULATION_END = "SIMULATION_END"


@dataclass(frozen=True, slots=True)
class SimEvent:
    seq: int
    time_h: float
    event_type: EventType
    visit_code: str | None = None
    berth_code: str | None = None
    crane_code: str | None = None
    quantity: int | None = None
    details: dict[str, Any] | None = None


@dataclass
class EventLog:
    events: list[SimEvent] = field(default_factory=list)

    def add(
        self,
        time_h: float,
        event_type: EventType,
        *,
        visit: str | None = None,
        berth: str | None = None,
        crane: str | None = None,
        quantity: int | None = None,
        **details: Any,
    ) -> None:
        self.events.append(
            SimEvent(
                seq=len(self.events),
                time_h=time_h,
                event_type=event_type,
                visit_code=visit,
                berth_code=berth,
                crane_code=crane,
                quantity=quantity,
                details=details or None,
            )
        )
