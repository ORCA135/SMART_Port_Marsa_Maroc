"""Mutable per-run state of a vessel visit inside the simulation."""

from __future__ import annotations

from dataclasses import dataclass, field

import simpy


@dataclass(eq=False)
class SimVessel:
    visit_code: str
    vessel_code: str
    length_m: float
    draft_m: float
    priority: int
    import_moves: int
    export_moves: int
    eta_h: float
    arrival_h: float
    noise: float  # per-visit productivity factor (mean 1)
    order: int  # tie-breaker: position in the input list

    desired_cranes: int = 1
    cranes: list[str] = field(default_factory=list)  # codes of cranes currently assigned
    change: simpy.Event | None = None  # triggered when the crane set changes

    # Timeline (hours); None until reached
    berth_code: str | None = None
    berth_start_h: float | None = None
    berthed_h: float | None = None
    handling_start_h: float | None = None
    handling_end_h: float | None = None
    departure_h: float | None = None

    moves_done: int = 0
    yard_blocked_h: float = 0.0
    export_wait_h: float = 0.0
    crane_wait_h: float = 0.0

    @property
    def moves(self) -> int:
        return self.import_moves + self.export_moves

    def notify_change(self) -> None:
        if self.change is not None and not self.change.triggered:
            self.change.succeed()
