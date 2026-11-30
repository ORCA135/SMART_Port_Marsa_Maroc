"""Digital Twin playback sessions kept in the database (``TWIN_SESSION_STORE=database``).

Same behaviour as :class:`PlaybackManager`, but sessions live in ``twin_playback_sessions`` so
that any application instance can serve them (serverless functions, several workers). The clock
is wall time (``time.time``), shared by all instances, instead of a per-process monotonic clock.
Each call uses its own short transaction; the route calls :meth:`save` after changing a session.
"""

from __future__ import annotations

import time
import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session, sessionmaker

from app.models import TwinPlaybackSession
from intelligence.digital_twin.synchronization.playback import PlaybackManager, PlaybackSession

#: sessions not used for this long are deleted (they hold no business data)
IDLE_TTL = timedelta(hours=12)


class DatabasePlaybackManager(PlaybackManager):
    def __init__(
        self,
        session_factory: sessionmaker[Session],
        clock: Callable[[], float] = time.time,
        max_sessions: int = 1000,
    ) -> None:
        super().__init__(clock=clock, max_sessions=max_sessions)
        self.session_factory = session_factory

    # ------------------------------------------------------------------ storage
    def create(self, run_id: int, end_h: float, speed: float = 6.0) -> PlaybackSession:
        session = PlaybackSession(uuid.uuid4().hex, run_id, end_h, speed=self._speed(speed))
        with self.session_factory() as db:
            self._prune(db)
            db.add(TwinPlaybackSession(**_columns(session)))
            db.commit()
        return session

    def get(self, session_id: str) -> PlaybackSession | None:
        with self.session_factory() as db:
            row = db.get(TwinPlaybackSession, session_id)
            if row is None:
                return None
            return PlaybackSession(
                id=row.id,
                run_id=row.run_id,
                end_h=row.end_h,
                cursor_h=row.cursor_h,
                speed=row.speed,
                playing=row.playing,
                anchor=row.anchor,
            )

    def delete(self, session_id: str) -> bool:
        with self.session_factory() as db:
            deleted = db.execute(
                delete(TwinPlaybackSession).where(TwinPlaybackSession.id == session_id)
            ).rowcount
            db.commit()
        return bool(deleted)

    def save(self, session: PlaybackSession) -> None:
        with self.session_factory() as db:
            row = db.get(TwinPlaybackSession, session.id)
            if row is None:  # deleted meanwhile (or its run was deleted): nothing to keep
                return
            for name, value in _columns(session).items():
                setattr(row, name, value)
            row.updated_at = datetime.now(UTC)
            db.commit()

    def _prune(self, db: Session) -> None:
        """Delete idle sessions, then the oldest ones beyond ``max_sessions``."""
        db.execute(
            delete(TwinPlaybackSession).where(
                TwinPlaybackSession.updated_at < datetime.now(UTC) - IDLE_TTL
            )
        )
        count = db.scalar(select(func.count()).select_from(TwinPlaybackSession)) or 0
        excess = count - self.max_sessions + 1
        if excess > 0:
            oldest = (
                select(TwinPlaybackSession.id)
                .order_by(TwinPlaybackSession.updated_at)
                .limit(excess)
            )
            db.execute(delete(TwinPlaybackSession).where(TwinPlaybackSession.id.in_(oldest)))


def _columns(s: PlaybackSession) -> dict:
    return {
        "id": s.id,
        "run_id": s.run_id,
        "end_h": s.end_h,
        "cursor_h": s.cursor_h,
        "speed": s.speed,
        "playing": s.playing,
        "anchor": s.anchor,
    }
