"""Aggregate yard capacity with reservations and FIFO blocking.

* Inbound flows (vessel discharge, export gate-in) must *reserve* space before moving
  containers. If space is short, the request waits in a FIFO queue: a discharging vessel
  is then blocked (downstream blocking), a truck at the gate waits.
* Outbound flows (vessel load, import gate-out) free space immediately.
* Export containers are tracked per visit: a vessel can only load containers that have
  actually arrived in the yard.
* Simplification: yard zones are aggregated into one capacity (per-zone stacking is not
  modelled in the simulation).
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field

import simpy


@dataclass
class _Waiter:
    quantity: int
    event: simpy.Event


@dataclass
class Yard:
    env: simpy.Environment
    capacity: int
    allow_overflow: bool
    occupancy: int = 0
    reserved: int = 0
    initial: int = 0
    waiting: list[_Waiter] = field(default_factory=list)
    series: list[tuple[float, int]] = field(default_factory=list)
    inflow: dict[str, int] = field(default_factory=lambda: defaultdict(int))
    outflow: dict[str, int] = field(default_factory=lambda: defaultdict(int))
    export_stock: dict[str, int] = field(default_factory=lambda: defaultdict(int))
    export_events: dict[str, simpy.Event] = field(default_factory=dict)

    def set_initial(self, quantity: int) -> None:
        self.occupancy = self.initial = quantity
        self.series = [(0.0, quantity)]

    @property
    def free(self) -> int:
        return self.capacity - self.occupancy - self.reserved

    def reserve(self, quantity: int) -> simpy.Event:
        event = self.env.event()
        if self.allow_overflow or (not self.waiting and self.free >= quantity):
            self.reserved += quantity
            event.succeed()
        else:
            self.waiting.append(_Waiter(quantity, event))
        return event

    def commit_in(self, done: int, reserved: int, kind: str) -> None:
        self.reserved -= reserved
        self.occupancy += done
        self.inflow[kind] += done
        self._record()
        self._serve()

    def remove(self, quantity: int, kind: str) -> None:
        self.occupancy -= quantity
        self.outflow[kind] += quantity
        self._record()
        self._serve()

    # ------------------------------------------------------------------ export stock
    def add_export(self, visit: str, quantity: int) -> None:
        self.export_stock[visit] += quantity
        event = self.export_events.pop(visit, None)
        if event is not None and not event.triggered:
            event.succeed()

    def wait_export(self, visit: str) -> simpy.Event:
        event = self.env.event()
        self.export_events[visit] = event
        return event

    # ------------------------------------------------------------------ internals
    def _record(self) -> None:
        self.series.append((self.env.now, self.occupancy))

    def _serve(self) -> None:
        while self.waiting and self.free >= self.waiting[0].quantity:
            waiter = self.waiting.pop(0)
            self.reserved += waiter.quantity
            waiter.event.succeed()
