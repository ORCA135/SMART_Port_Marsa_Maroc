"""Playback sessions: play / pause / step / seek / speed over simulated time.

A session maps real elapsed time to simulated time:
``sim_time = cursor + (clock() - anchor) * speed`` while playing (speed = simulated hours per
real second), clamped to [0, end]. The clock is injectable for deterministic tests.
Sessions are in memory and bounded (oldest evicted), adequate for a single-process prototype.
A subclass may persist them elsewhere: callers invoke :meth:`PlaybackManager.save` after
changing a session (a no-op here, where the session object itself is the stored state).
"""

from __future__ import annotations

import time
import uuid
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass

MAX_SPEED = 720.0  # simulated hours per real second


@dataclass
class PlaybackSession:
    id: str
    run_id: int
    end_h: float
    cursor_h: float = 0.0
    speed: float = 6.0
    playing: bool = False
    anchor: float = 0.0


class PlaybackManager:
    def __init__(self, clock: Callable[[], float] = time.monotonic, max_sessions: int = 64) -> None:
        self.clock = clock
        self.max_sessions = max_sessions
        self.sessions: OrderedDict[str, PlaybackSession] = OrderedDict()

    def create(self, run_id: int, end_h: float, speed: float = 6.0) -> PlaybackSession:
        session = PlaybackSession(uuid.uuid4().hex, run_id, end_h, speed=self._speed(speed))
        self.sessions[session.id] = session
        while len(self.sessions) > self.max_sessions:
            self.sessions.popitem(last=False)
        return session

    def get(self, session_id: str) -> PlaybackSession | None:
        session = self.sessions.get(session_id)
        if session is not None:
            self.sessions.move_to_end(session_id)
        return session

    def delete(self, session_id: str) -> bool:
        return self.sessions.pop(session_id, None) is not None

    def save(self, session: PlaybackSession) -> None:
        """Persist a changed session (in memory: nothing to do)."""

    def current_time(self, s: PlaybackSession) -> float:
        if not s.playing:
            return s.cursor_h
        t = s.cursor_h + (self.clock() - s.anchor) * s.speed
        if t >= s.end_h:  # reached the end: stop there
            s.cursor_h, s.playing = s.end_h, False
            return s.end_h
        return max(0.0, t)

    def play(self, s: PlaybackSession) -> None:
        if s.cursor_h >= s.end_h:
            s.cursor_h = 0.0  # replay from the start
        s.cursor_h = self.current_time(s)
        s.anchor, s.playing = self.clock(), True

    def pause(self, s: PlaybackSession) -> None:
        s.cursor_h, s.playing = self.current_time(s), False

    def seek(self, s: PlaybackSession, time_h: float) -> None:
        s.cursor_h = max(0.0, min(time_h, s.end_h))
        s.anchor = self.clock()

    def set_speed(self, s: PlaybackSession, speed: float) -> None:
        s.cursor_h = self.current_time(s)
        s.anchor = self.clock()
        s.speed = self._speed(speed)

    def step_to(self, s: PlaybackSession, time_h: float) -> None:
        """Pause and move to ``time_h`` (typically the next event time)."""
        self.pause(s)
        self.seek(s, time_h)

    @staticmethod
    def _speed(speed: float) -> float:
        if not 0 < speed <= MAX_SPEED:
            raise ValueError(f"speed must be in (0, {MAX_SPEED}] simulated hours per second")
        return speed
