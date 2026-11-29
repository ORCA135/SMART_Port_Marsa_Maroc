"""Event synchronisation: rebuild the twin state at any simulated time.

The replayer applies the run's events in sequence order (strict mode). It keeps deep-copied
checkpoints every ``checkpoint_every`` events, so the state at time t is obtained from the
nearest checkpoint without replaying the whole log. Semantics: the state at time t includes
every event with ``time_h <= t``.
"""

from __future__ import annotations

import bisect
import copy
from collections.abc import Sequence

from intelligence.digital_twin.events.apply import apply_event
from intelligence.digital_twin.state.model import TwinState
from intelligence.simulation.events import SimEvent


class TwinReplayer:
    def __init__(
        self, initial: TwinState, events: Sequence[SimEvent], checkpoint_every: int = 250
    ) -> None:
        if checkpoint_every < 1:
            raise ValueError("checkpoint_every must be >= 1")
        self.events = sorted(events, key=lambda e: e.seq)
        self.times = [e.time_h for e in self.events]
        self.initial = copy.deepcopy(initial)
        self.step = checkpoint_every
        self.checkpoints: list[TwinState] = [copy.deepcopy(initial)]
        state = copy.deepcopy(initial)
        for i, event in enumerate(self.events, start=1):
            apply_event(state, event, strict=True)  # validates the whole run once
            if i % checkpoint_every == 0:
                self.checkpoints.append(copy.deepcopy(state))
        self.final = state

    @property
    def end_h(self) -> float:
        return self.times[-1] if self.times else 0.0

    def __len__(self) -> int:
        return len(self.events)

    def state_after(self, n_events: int) -> TwinState:
        """State after applying the first ``n_events`` events."""
        n = max(0, min(n_events, len(self.events)))
        base = min(n // self.step, len(self.checkpoints) - 1)
        state = copy.deepcopy(self.checkpoints[base])
        for event in self.events[base * self.step : n]:
            apply_event(state, event, strict=True)
        return state

    def index_at(self, time_h: float) -> int:
        """Number of events with time <= time_h."""
        return bisect.bisect_right(self.times, time_h)

    def state_at(self, time_h: float) -> TwinState:
        t = max(0.0, min(time_h, self.end_h))
        state = self.state_after(self.index_at(t))
        state.time_h = t  # the clock may sit between two events
        return state

    def next_event_time(self, time_h: float) -> float:
        """Time of the first event strictly after ``time_h`` (or the end)."""
        i = bisect.bisect_right(self.times, time_h)
        return self.times[i] if i < len(self.times) else self.end_h

    def events_until(self, time_h: float, limit: int = 10) -> list[SimEvent]:
        i = self.index_at(time_h)
        return self.events[max(0, i - limit) : i]

    def previous_event_time(self, time_h: float) -> float:
        """Time of the last event strictly before ``time_h`` (or 0)."""
        i = bisect.bisect_left(self.times, time_h)
        return self.times[i - 1] if i > 0 else 0.0
