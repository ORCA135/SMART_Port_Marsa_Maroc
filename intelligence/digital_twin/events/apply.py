"""Event -> state transitions with explicit state machines.

Vessel:  EXPECTED -> ARRIVED -> [WAITING] -> BERTHING -> MOORED -> [HANDLING] -> UNBERTHING
         -> DEPARTED   (flags: blocked_by_yard, waiting_for_exports while MOORED/HANDLING)
Crane:   IDLE <-> WORKING ;  IDLE <-> DOWN   (a working crane is always released first)
Berth:   free <-> occupied ;  closed flag independent (a closure may start while occupied)

In strict mode, an event violating these machines raises ``TransitionError``: the twin never
silently diverges from the event stream. Strict mode is always used for simulation events.
"""

from __future__ import annotations

from intelligence.digital_twin.state.model import CranePhase, TwinState, VesselPhase
from intelligence.simulation.events import EventType, SimEvent

EPS = 1e-9

_ALLOWED: dict[EventType, set[VesselPhase]] = {
    EventType.VESSEL_ARRIVAL: {VesselPhase.EXPECTED},
    EventType.WAITING_FOR_BERTH: {VesselPhase.ARRIVED},
    EventType.BERTHING_START: {VesselPhase.ARRIVED, VesselPhase.WAITING},
    EventType.BERTHING_COMPLETE: {VesselPhase.BERTHING},
    EventType.CRANE_ASSIGNED: {VesselPhase.MOORED, VesselPhase.HANDLING},
    EventType.CRANE_RELEASED: {VesselPhase.MOORED, VesselPhase.HANDLING},
    EventType.HANDLING_START: {VesselPhase.MOORED},
    EventType.YARD_TRANSFER: {VesselPhase.HANDLING},
    EventType.YARD_BLOCKED: {VesselPhase.MOORED, VesselPhase.HANDLING},
    EventType.YARD_UNBLOCKED: {VesselPhase.MOORED, VesselPhase.HANDLING},
    EventType.EXPORT_WAIT: {VesselPhase.MOORED, VesselPhase.HANDLING},
    EventType.EXPORT_READY: {VesselPhase.MOORED, VesselPhase.HANDLING},
    EventType.HANDLING_COMPLETE: {VesselPhase.MOORED, VesselPhase.HANDLING},
    EventType.VESSEL_DEPARTURE: {VesselPhase.UNBERTHING},
}


class TransitionError(ValueError):
    """An event is inconsistent with the current twin state."""


def _fail(state: TwinState, event: SimEvent, reason: str) -> None:
    raise TransitionError(
        f"event #{event.seq} {event.event_type.value} at t={event.time_h:.3f} h: {reason}"
    )


def apply_event(state: TwinState, event: SimEvent, strict: bool = True) -> TwinState:
    """Apply one event to ``state`` in place and return it."""
    if strict and event.time_h < state.time_h - EPS:
        _fail(state, event, f"time goes backwards (state at {state.time_h:.3f} h)")
    et = event.event_type
    state.time_h = max(state.time_h, event.time_h)
    state.event_index += 1

    vessel = None
    if et in _ALLOWED:
        vessel = state.vessels.get(event.visit_code or "")
        if vessel is None:
            _fail(state, event, f"unknown visit {event.visit_code!r}")
        if strict and vessel.phase not in _ALLOWED[et]:
            _fail(state, event, f"{vessel.visit_code} is {vessel.phase.value}")

    if et is EventType.VESSEL_ARRIVAL:
        vessel.phase, vessel.arrival_h = VesselPhase.ARRIVED, event.time_h
        state.arrived += 1
    elif et is EventType.WAITING_FOR_BERTH:
        vessel.phase = VesselPhase.WAITING
        state.queue.append(vessel.visit_code)
    elif et is EventType.BERTHING_START:
        berth = state.berths.get(event.berth_code or "")
        if berth is None:
            _fail(state, event, f"unknown berth {event.berth_code!r}")
        if strict and berth.occupant is not None:
            _fail(state, event, f"berth {berth.code} already occupied by {berth.occupant}")
        berth.occupant = vessel.visit_code
        vessel.phase, vessel.berth, vessel.berth_start_h = (
            VesselPhase.BERTHING,
            berth.code,
            event.time_h,
        )
        if vessel.visit_code in state.queue:
            state.queue.remove(vessel.visit_code)
    elif et is EventType.BERTHING_COMPLETE:
        vessel.phase = VesselPhase.MOORED
    elif et is EventType.CRANE_ASSIGNED:
        crane = _crane(state, event)
        if strict and crane.phase is not CranePhase.IDLE:
            _fail(state, event, f"crane {crane.code} is {crane.phase.value}")
        crane.phase, crane.vessel = CranePhase.WORKING, vessel.visit_code
        vessel.cranes.append(crane.code)
    elif et is EventType.CRANE_RELEASED:
        crane = _crane(state, event)
        if strict and (crane.phase is not CranePhase.WORKING or crane.vessel != vessel.visit_code):
            _fail(state, event, f"crane {crane.code} does not work on {vessel.visit_code}")
        crane.phase, crane.vessel = CranePhase.IDLE, None
        if crane.code in vessel.cranes:
            vessel.cranes.remove(crane.code)
    elif et is EventType.HANDLING_START:
        vessel.phase, vessel.handling_start_h = VesselPhase.HANDLING, event.time_h
    elif et is EventType.YARD_TRANSFER:
        qty = event.quantity or 0
        if (event.details or {}).get("direction") == "DISCHARGE":
            vessel.discharged += qty
            state.yard.occupancy += qty
            state.yard.discharged += qty
        else:
            vessel.loaded += qty
            state.yard.occupancy -= qty
            state.yard.loaded += qty
        if strict and (
            vessel.discharged > vessel.import_moves or vessel.loaded > vessel.export_moves
        ):
            _fail(state, event, f"{vessel.visit_code} handled more moves than planned")
    elif et is EventType.YARD_BLOCKED:
        vessel.blocked_by_yard = True
    elif et is EventType.YARD_UNBLOCKED:
        vessel.blocked_by_yard = False
    elif et is EventType.EXPORT_WAIT:
        vessel.waiting_for_exports = True
    elif et is EventType.EXPORT_READY:
        vessel.waiting_for_exports = False
    elif et is EventType.HANDLING_COMPLETE:
        if strict and vessel.cranes:
            _fail(state, event, f"{vessel.visit_code} still holds cranes {vessel.cranes}")
        vessel.phase, vessel.handling_end_h = VesselPhase.UNBERTHING, event.time_h
        vessel.blocked_by_yard = vessel.waiting_for_exports = False
    elif et is EventType.VESSEL_DEPARTURE:
        berth = state.berths[vessel.berth] if vessel.berth else None
        if strict and (berth is None or berth.occupant != vessel.visit_code):
            _fail(state, event, f"{vessel.visit_code} is not at berth {vessel.berth}")
        berth.occupant = None
        vessel.phase, vessel.departure_h = VesselPhase.DEPARTED, event.time_h
        state.departed += 1
    elif et is EventType.CRANE_DOWN:
        crane = _crane(state, event)
        if strict and crane.phase is not CranePhase.IDLE:
            _fail(state, event, f"crane {crane.code} must be released before going down")
        crane.phase, crane.down_kind = CranePhase.DOWN, (event.details or {}).get("kind")
    elif et is EventType.CRANE_UP:
        crane = _crane(state, event)
        if strict and crane.phase is not CranePhase.DOWN:
            _fail(state, event, f"crane {crane.code} is not down")
        crane.phase, crane.down_kind = CranePhase.IDLE, None
    elif et in (EventType.BERTH_CLOSED, EventType.BERTH_REOPENED):
        berth = state.berths.get(event.berth_code or "")
        if berth is None:
            _fail(state, event, f"unknown berth {event.berth_code!r}")
        berth.closed = et is EventType.BERTH_CLOSED
    elif et is EventType.GATE_IN:
        state.yard.occupancy += event.quantity or 0
        state.yard.gate_in += event.quantity or 0
    elif et is EventType.GATE_OUT:
        state.yard.occupancy -= event.quantity or 0
        state.yard.gate_out += event.quantity or 0
    elif et is EventType.SIMULATION_END:
        state.ended = True
    # GATE_IN_BLOCKED carries no state change (a truck waits at the gate)
    return state


def _crane(state: TwinState, event: SimEvent):
    crane = state.cranes.get(event.crane_code or "")
    if crane is None:
        _fail(state, event, f"unknown crane {event.crane_code!r}")
    return crane


def check_invariants(state: TwinState, allow_yard_overflow: bool = False) -> list[str]:
    """Cross-entity consistency of a twin state (empty list = consistent)."""
    problems: list[str] = []
    for b in state.berths.values():
        if b.occupant is not None:
            v = state.vessels.get(b.occupant)
            if (
                v is None
                or v.berth != b.code
                or v.phase
                not in (
                    VesselPhase.BERTHING,
                    VesselPhase.MOORED,
                    VesselPhase.HANDLING,
                    VesselPhase.UNBERTHING,
                )
            ):
                problems.append(f"berth {b.code} occupant {b.occupant} inconsistent")
    at_berth = [
        v
        for v in state.vessels.values()
        if v.phase
        in (VesselPhase.BERTHING, VesselPhase.MOORED, VesselPhase.HANDLING, VesselPhase.UNBERTHING)
    ]
    for v in at_berth:
        if v.berth is None or state.berths[v.berth].occupant != v.visit_code:
            problems.append(f"{v.visit_code} believes it is at {v.berth}, berth disagrees")
    for c in state.cranes.values():
        if c.phase is CranePhase.WORKING:
            v = state.vessels.get(c.vessel or "")
            if v is None or c.code not in v.cranes:
                problems.append(f"crane {c.code} works on {c.vessel} but the vessel disagrees")
        elif c.vessel is not None:
            problems.append(f"crane {c.code} is {c.phase.value} but linked to {c.vessel}")
    for v in state.vessels.values():
        for code in v.cranes:
            if state.cranes[code].vessel != v.visit_code:
                problems.append(f"{v.visit_code} lists crane {code} that works elsewhere")
    for code in state.queue:
        if state.vessels[code].phase is not VesselPhase.WAITING:
            problems.append(f"{code} in queue but {state.vessels[code].phase.value}")
    waiting = {v.visit_code for v in state.vessels.values() if v.phase is VesselPhase.WAITING}
    if waiting != set(state.queue) or len(state.queue) != len(set(state.queue)):
        problems.append("queue differs from the set of WAITING vessels")
    if state.yard.occupancy < 0:
        problems.append(f"negative yard occupancy {state.yard.occupancy}")
    if not allow_yard_overflow and state.yard.occupancy > state.yard.capacity:
        problems.append(f"yard occupancy {state.yard.occupancy} > capacity {state.yard.capacity}")
    phases = [v.phase for v in state.vessels.values()]
    if state.arrived != sum(1 for p in phases if p is not VesselPhase.EXPECTED):
        problems.append("arrival counter differs from vessel phases")
    if state.departed != sum(1 for p in phases if p is VesselPhase.DEPARTED):
        problems.append("departure counter differs from vessel phases")
    return problems
