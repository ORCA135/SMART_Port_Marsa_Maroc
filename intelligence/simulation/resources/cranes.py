"""Quay crane pool: allocation, release, failures and repairs.

Rules (documented simplifications):
* A berthed vessel requests ``desired = clamp(floor(length / spacing), min, max)`` cranes.
  Idle, working cranes are allocated immediately (most productive first). A vessel with
  fewer than desired cranes stays in a deficit list, served in strategy order whenever a
  crane becomes idle (vessel release or repair).
* Cranes are not taken away from a vessel to serve another (non-preemptive), except by a
  failure or maintenance, which removes the crane at the exact start of the downtime.
* Crane travel time between berths and non-crossing constraints are not modelled.
* OPTIMIZED strategy: a vessel's planned cranes are taken first when idle (``preferred``).
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

import simpy

from intelligence.domain.records import CraneRec
from intelligence.simulation.entities.vessel import SimVessel
from intelligence.simulation.events import EventLog, EventType


@dataclass
class _CraneState:
    rec: CraneRec
    up: bool = True
    vessel: SimVessel | None = None
    since: float | None = None


@dataclass
class CraneInterval:
    crane_code: str
    visit_code: str
    start_h: float
    end_h: float
    moves: float = 0.0  # attributed work (fractional during the run)
    reason_end: str = "RELEASED"


@dataclass
class CranePool:
    env: simpy.Environment
    log: EventLog
    cranes_in: list[CraneRec]
    order_key: Callable[[SimVessel], tuple]
    preferred: Callable[[SimVessel], tuple[str, ...]] | None = None
    states: dict[str, _CraneState] = field(init=False)
    deficit: list[SimVessel] = field(default_factory=list)
    intervals: list[CraneInterval] = field(default_factory=list)
    open_intervals: dict[str, CraneInterval] = field(default_factory=dict)
    downtime: list[tuple[str, float, float, str]] = field(default_factory=list)
    _down_since: dict[str, tuple[float, str]] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.states = {c.code: _CraneState(c) for c in sorted(self.cranes_in, key=lambda c: c.code)}

    def productivity(self, code: str) -> float:
        return self.states[code].rec.productivity_moves_per_hour

    @property
    def mean_productivity(self) -> float:
        values = [s.rec.productivity_moves_per_hour for s in self.states.values()]
        return sum(values) / len(values)

    # ------------------------------------------------------------------ vessels
    def register(self, vessel: SimVessel) -> None:
        self.deficit.append(vessel)
        self._allocate()

    def unregister(self, vessel: SimVessel) -> None:
        for code in list(vessel.cranes):
            self._detach(code, "RELEASED")
        if vessel in self.deficit:
            self.deficit.remove(vessel)
        self._allocate()

    def attribute_work(self, vessel: SimVessel, moves: int) -> None:
        """Split completed moves among the cranes currently working (by productivity)."""
        if not moves or not vessel.cranes:
            return
        total = sum(self.productivity(c) for c in vessel.cranes)
        for code in vessel.cranes:
            self.open_intervals[code].moves += moves * self.productivity(code) / total

    # ------------------------------------------------------------------ downtime
    def go_down(self, code: str, kind: str) -> None:
        state = self.states[code]
        if not state.up:  # overlapping windows are merged upstream; be defensive
            return
        if state.vessel is not None:
            self._detach(code, kind)
        state.up = False
        self._down_since[code] = (self.env.now, kind)
        self.log.add(self.env.now, EventType.CRANE_DOWN, crane=code, kind=kind)
        self._allocate()  # an idle spare crane may replace the lost one

    def go_up(self, code: str) -> None:
        state = self.states[code]
        if state.up:
            return
        start, kind = self._down_since.pop(code)
        self.downtime.append((code, start, self.env.now, kind))
        state.up = True
        self.log.add(self.env.now, EventType.CRANE_UP, crane=code)
        self._allocate()

    def close_open_downtime(self) -> None:
        for code, (start, kind) in sorted(self._down_since.items()):
            self.downtime.append((code, start, self.env.now, kind))
        self._down_since.clear()

    # ------------------------------------------------------------------ internals
    def _idle(self, vessel: SimVessel | None = None) -> list[str]:
        idle = [c for c, s in self.states.items() if s.up and s.vessel is None]
        wanted = self.preferred(vessel) if self.preferred and vessel is not None else ()
        return sorted(idle, key=lambda c: (c not in wanted, -self.productivity(c), c))

    def _allocate(self) -> None:
        for vessel in sorted(self.deficit, key=self.order_key):
            while len(vessel.cranes) < vessel.desired_cranes:
                idle = self._idle(vessel)
                if not idle:
                    return
                self._attach(idle[0], vessel)
            self.deficit.remove(vessel)

    def _attach(self, code: str, vessel: SimVessel) -> None:
        state = self.states[code]
        state.vessel, state.since = vessel, self.env.now
        vessel.cranes.append(code)
        interval = CraneInterval(code, vessel.visit_code, self.env.now, self.env.now)
        self.open_intervals[code] = interval
        self.log.add(self.env.now, EventType.CRANE_ASSIGNED, visit=vessel.visit_code,
                     berth=vessel.berth_code, crane=code)  # fmt: skip
        vessel.notify_change()

    def _detach(self, code: str, reason: str) -> None:
        state = self.states[code]
        vessel = state.vessel
        assert vessel is not None
        interval = self.open_intervals.pop(code)
        interval.end_h, interval.reason_end = self.env.now, reason
        if interval.end_h > interval.start_h:
            self.intervals.append(interval)
        vessel.cranes.remove(code)
        state.vessel, state.since = None, None
        self.log.add(self.env.now, EventType.CRANE_RELEASED, visit=vessel.visit_code,
                     berth=vessel.berth_code, crane=code, reason=reason)  # fmt: skip
        if reason != "RELEASED" and vessel not in self.deficit:
            self.deficit.append(vessel)  # it will try to get a replacement crane
        vessel.notify_change()
