"""Discrete berth allocation with a strategy-ordered waiting queue.

Rules (documented simplifications):
* One vessel per berth at a time; a vessel only uses berths it fits
  (length + margin <= berth length, draft + UKC <= depth).
* When a berth frees up (or a vessel arrives, or a closure ends) the queue is scanned in
  strategy order (FIFO: arrival time; PRIORITY: priority then arrival). Each vessel takes the
  smallest free compatible berth. A vessel that fits no free berth does not block smaller
  vessels behind it (first-fit, non-preemptive).
* Planned closures are known: a berth is not allocated if its next closure would start
  before the vessel's *expected* departure (berthing + nominal handling + unberthing).
  If actual handling overruns into a closure, the closure starts late (logged).
* Plan-following (OPTIMIZED strategy): a planned visit may only take its planned berth, and only
  when every visit planned before it on that berth has berthed (sequence-preserving, earliest
  start). Disturbances therefore shift the plan to the right but never reorder it.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

import simpy

from intelligence.domain.records import BerthRec
from intelligence.domain.rules import berth_fits_vessel
from intelligence.simulation.entities.vessel import SimVessel
from intelligence.simulation.events import EventLog, EventType


@dataclass
class _BerthState:
    rec: BerthRec
    occupant: SimVessel | None = None
    closed: bool = False
    closures: list[tuple[float, float]] = field(default_factory=list)
    occupied_since: float | None = None


@dataclass
class _Request:
    vessel: SimVessel
    event: simpy.Event
    key: tuple


class BerthDispatcher:
    def __init__(
        self,
        env: simpy.Environment,
        log: EventLog,
        berths: list[BerthRec],
        *,
        length_margin_m: float,
        under_keel_clearance_m: float,
        order_key: Callable[[SimVessel], tuple],
        expected_occupation_h: Callable[[SimVessel], float],
        on_queue_change: Callable[[float, int], None],
        plan: dict[str, tuple[str, int]] | None = None,
    ) -> None:
        self.env = env
        self.log = log
        self.berths = {b.code: _BerthState(b) for b in sorted(berths, key=lambda b: b.code)}
        self.margin = length_margin_m
        self.ukc = under_keel_clearance_m
        self.order_key = order_key
        self.expected = expected_occupation_h
        self.on_queue_change = on_queue_change
        self.queue: list[_Request] = []
        self.occupations: list[tuple[str, str, float, float]] = []  # berth, visit, start, end
        self.closure_overruns: list[tuple[str, str, float]] = []
        self.plan = plan  # visit -> (berth code, rank on that berth)
        self.next_rank = {code: 0 for code in self.berths}

    # ------------------------------------------------------------------ queries
    def fits(self, berth: BerthRec, vessel: SimVessel) -> bool:
        return berth_fits_vessel(
            berth_length_m=berth.length_m,
            berth_depth_m=berth.depth_m,
            vessel_length_m=vessel.length_m,
            vessel_draft_m=vessel.draft_m,
            length_margin_m=self.margin,
            under_keel_clearance_m=self.ukc,
        )

    def fits_any(self, vessel: SimVessel) -> bool:
        return any(self.fits(s.rec, vessel) for s in self.berths.values())

    def _closure_safe(self, state: _BerthState, vessel: SimVessel) -> bool:
        now = self.env.now
        until = now + self.expected(vessel)
        return not any(s < until and now < e for s, e in state.closures)

    def _plan_allows(self, state: _BerthState, vessel: SimVessel) -> bool:
        if self.plan is None:
            return True
        berth, rank = self.plan[vessel.visit_code]
        return state.rec.code == berth and self.next_rank[berth] == rank

    # ------------------------------------------------------------------ protocol
    def request(self, vessel: SimVessel) -> simpy.Event:
        event = self.env.event()
        self.queue.append(_Request(vessel, event, self.order_key(vessel)))
        self._dispatch()
        if not event.triggered:
            self.log.add(self.env.now, EventType.WAITING_FOR_BERTH, visit=vessel.visit_code,
                         queue_length=len(self.queue))  # fmt: skip
            self.on_queue_change(self.env.now, len(self.queue))
        return event

    def release(self, berth_code: str, vessel: SimVessel) -> None:
        state = self.berths[berth_code]
        assert state.occupant is vessel
        start = state.occupied_since
        assert start is not None
        self.occupations.append((berth_code, vessel.visit_code, start, self.env.now))
        state.occupant, state.occupied_since = None, None
        self._dispatch()

    def close(self, berth_code: str) -> None:
        state = self.berths[berth_code]
        state.closed = True
        overrun = state.occupant.visit_code if state.occupant else None
        if overrun:
            self.closure_overruns.append((berth_code, overrun, self.env.now))
        self.log.add(self.env.now, EventType.BERTH_CLOSED, berth=berth_code,
                     occupied_by=overrun)  # fmt: skip

    def reopen(self, berth_code: str) -> None:
        self.berths[berth_code].closed = False
        self.log.add(self.env.now, EventType.BERTH_REOPENED, berth=berth_code)
        self._dispatch()

    def _dispatch(self) -> None:
        before = len(self.queue)
        for req in sorted(self.queue, key=lambda r: r.key):
            free = [
                s
                for s in self.berths.values()
                if s.occupant is None
                and not s.closed
                and self.fits(s.rec, req.vessel)
                and self._closure_safe(s, req.vessel)
                and self._plan_allows(s, req.vessel)
            ]
            if not free:
                continue
            chosen = min(free, key=lambda s: (s.rec.length_m, s.rec.depth_m, s.rec.code))
            if self.plan is not None:
                self.next_rank[chosen.rec.code] += 1
            chosen.occupant = req.vessel
            chosen.occupied_since = self.env.now
            self.queue.remove(req)
            req.event.succeed(chosen.rec)
        if len(self.queue) != before:
            self.on_queue_change(self.env.now, len(self.queue))
