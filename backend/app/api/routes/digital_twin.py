"""Digital twin endpoints (/digital-twin): layout, state at time, timeline, playback sessions."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request, Response, status
from sqlalchemy.orm import Session

from app.api.deps import get_db_session
from app.core.errors import NotFoundError
from app.schemas.digital_twin import (
    LayoutOut,
    SessionControl,
    SessionCreate,
    SessionOut,
    TimelineOut,
    TwinStateOut,
)
from app.services import digital_twin_service as twin
from intelligence.digital_twin.synchronization.playback import PlaybackManager, PlaybackSession

DbSession = Annotated[Session, Depends(get_db_session)]
router = APIRouter(prefix="/digital-twin", tags=["digital-twin"])
RunId = Annotated[int, Query(ge=1, description="COMPLETED simulation run to replay")]


def _cache(request: Request) -> twin.TwinCache:
    return request.app.state.twin_cache


def _manager(request: Request) -> PlaybackManager:
    return request.app.state.playback


Cache = Annotated[twin.TwinCache, Depends(_cache)]
Manager = Annotated[PlaybackManager, Depends(_manager)]


def _session(manager: PlaybackManager, session_id: str) -> PlaybackSession:
    session = manager.get(session_id)
    if session is None:
        raise NotFoundError(
            f"playback session {session_id} not found (expired, or kept by another server "
            "process: TWIN_SESSION_STORE)"
        )
    return session


def _session_out(
    db: Session, cache: twin.TwinCache, manager: PlaybackManager, s: PlaybackSession
) -> SessionOut:
    loaded = twin.load_run(db, cache, s.run_id)
    playing = s.playing
    state = twin.state_at(loaded, manager.current_time(s))
    if s.playing != playing:  # reached the end while playing: keep it stopped there
        manager.save(s)
    return SessionOut(
        id=s.id,
        run_id=s.run_id,
        playing=s.playing,
        speed=s.speed,
        end_h=s.end_h,
        state=twin.state_out(loaded, state),
    )


@router.get("/layout", response_model=LayoutOut, summary="Static schematic layout of a run")
def layout(run_id: RunId, db: DbSession, cache: Cache) -> LayoutOut:
    return LayoutOut(**twin.load_run(db, cache, run_id).layout)


@router.get(
    "/state",
    response_model=TwinStateOut,
    summary="Twin state at a simulated time (default: end of the run)",
)
def state(
    run_id: RunId,
    db: DbSession,
    cache: Cache,
    time_h: Annotated[float | None, Query(ge=0, description="Simulated hours")] = None,
) -> TwinStateOut:
    loaded = twin.load_run(db, cache, run_id)
    return twin.state_out(loaded, twin.state_at(loaded, time_h))


@router.get("/timeline", response_model=TimelineOut, summary="Key events for the time slider")
def timeline(run_id: RunId, db: DbSession, cache: Cache) -> TimelineOut:
    return TimelineOut(**twin.timeline(twin.load_run(db, cache, run_id)))


@router.post(
    "/sessions",
    response_model=SessionOut,
    status_code=status.HTTP_201_CREATED,
    summary="Start a playback session (paused at t=0)",
)
def create_session(
    payload: SessionCreate, db: DbSession, cache: Cache, manager: Manager
) -> SessionOut:
    loaded = twin.load_run(db, cache, payload.run_id)
    session = manager.create(payload.run_id, loaded.replayer.end_h, payload.speed)
    return _session_out(db, cache, manager, session)


@router.get(
    "/sessions/{session_id}",
    response_model=SessionOut,
    summary="Current playback state (state at the session's simulated time)",
)
def get_session(session_id: str, db: DbSession, cache: Cache, manager: Manager) -> SessionOut:
    return _session_out(db, cache, manager, _session(manager, session_id))


@router.post(
    "/sessions/{session_id}/control",
    response_model=SessionOut,
    summary="play | pause | step | step_back | seek | speed",
)
def control_session(
    session_id: str, payload: SessionControl, db: DbSession, cache: Cache, manager: Manager
) -> SessionOut:
    session = _session(manager, session_id)
    loaded = twin.load_run(db, cache, session.run_id)
    twin.control(manager, session, loaded, payload.action, payload.time_h, payload.speed)
    manager.save(session)
    return _session_out(db, cache, manager, session)


@router.delete("/sessions/{session_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_session(session_id: str, manager: Manager) -> Response:
    if not manager.delete(session_id):
        raise NotFoundError(f"playback session {session_id} not found")
    return Response(status_code=status.HTTP_204_NO_CONTENT)
