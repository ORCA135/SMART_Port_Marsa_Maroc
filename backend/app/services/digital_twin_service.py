"""Digital twin service: replay stored simulation runs into twin states.

Replayers (validated event logs + checkpoints) are cached per application instance; playback
sessions are held by a per-instance ``PlaybackManager``. Both are in memory: adequate for a
single-process prototype, documented as such.
"""

from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import ConflictError, NotFoundError, UnprocessableError
from app.models import Dataset, SimulationEvent, SimulationRun
from app.schemas.digital_twin import TwinEventOut, TwinStateOut
from app.services.dataset_service import load_records
from intelligence.digital_twin.events.apply import TransitionError
from intelligence.digital_twin.state.model import TwinState, initial_state
from intelligence.digital_twin.synchronization.playback import PlaybackManager, PlaybackSession
from intelligence.digital_twin.synchronization.replayer import TwinReplayer
from intelligence.domain.enums import BerthStatus, CraneStatus, RunStatus, YardZoneStatus
from intelligence.simulation.events import EventType, SimEvent

MARKER_TYPES = {
    EventType.VESSEL_ARRIVAL: "arrival",
    EventType.VESSEL_DEPARTURE: "departure",
    EventType.CRANE_DOWN: "crane down",
    EventType.CRANE_UP: "crane up",
    EventType.BERTH_CLOSED: "berth closed",
    EventType.BERTH_REOPENED: "berth reopened",
    EventType.YARD_BLOCKED: "yard blocked",
}


@dataclass
class LoadedRun:
    run: SimulationRun
    dataset: Dataset
    replayer: TwinReplayer
    layout: dict[str, Any]


class TwinCache:
    def __init__(self, capacity: int = 8) -> None:
        self.capacity = capacity
        self.items: OrderedDict[int, LoadedRun] = OrderedDict()

    def get(self, run_id: int) -> LoadedRun | None:
        item = self.items.get(run_id)
        if item is not None:
            self.items.move_to_end(run_id)
        return item

    def put(self, run_id: int, item: LoadedRun) -> None:
        self.items[run_id] = item
        while len(self.items) > self.capacity:
            self.items.popitem(last=False)

    def invalidate(self, run_id: int) -> None:
        self.items.pop(run_id, None)


def load_run(db: Session, cache: TwinCache, run_id: int) -> LoadedRun:
    run = db.get(SimulationRun, run_id)
    cached = cache.get(run_id)
    if cached is not None:
        # never serve a deleted run, or a new run that reused the id of a deleted one
        if run is not None and run.finished_at == cached.run.finished_at:
            return cached
        cache.invalidate(run_id)
    if run is None:
        raise NotFoundError(f"simulation run {run_id} not found")
    if run.status is not RunStatus.COMPLETED or not run.summary:
        raise UnprocessableError("the digital twin replays COMPLETED simulation runs only")
    dataset = db.get(Dataset, run.dataset_id)
    records = load_records(db, dataset)
    rows = db.scalars(
        select(SimulationEvent)
        .where(SimulationEvent.run_id == run.id)
        .order_by(SimulationEvent.seq)
    )
    events = [
        SimEvent(
            r.seq,
            r.sim_hours,
            EventType(r.event_type),
            r.visit_code,
            r.berth_code,
            r.crane_code,
            r.quantity,
            r.details,
        )
        for r in rows
    ]
    yard = run.summary["yard"]
    try:
        replayer = TwinReplayer(initial_state(records, yard["capacity"], yard["initial"]), events)
    except (TransitionError, KeyError) as exc:
        raise ConflictError(
            f"the event log of run {run_id} is inconsistent with the current dataset "
            f"(was the dataset edited after the run?): {exc}"
        ) from exc
    berths = sorted(
        (b for b in records.berths if b.status is BerthStatus.AVAILABLE), key=lambda b: b.position_m
    )
    layout = {
        "run_id": run.id,
        "dataset_id": dataset.id,
        "dataset_name": dataset.name,
        "strategy": run.strategy,
        "seed": run.random_seed,
        "epoch": dataset.start_time,
        "end_h": replayer.end_h,
        "quay_length_m": max((b.position_m + b.length_m for b in berths), default=0.0),
        "berths": [
            {
                "code": b.code,
                "name": b.name,
                "length_m": b.length_m,
                "depth_m": b.depth_m,
                "position_m": b.position_m,
            }
            for b in berths
        ],
        "cranes": [
            {"code": c.code, "name": c.name, "productivity": c.productivity_moves_per_hour}
            for c in records.cranes
            if c.status is CraneStatus.OPERATIONAL
        ],
        "yard": {
            "capacity": yard["capacity"],
            "zones": [
                {"code": z.code, "name": z.name, "capacity": z.capacity}
                for z in records.yard_zones
                if z.status is YardZoneStatus.ACTIVE
            ],
            "note": "The simulation models the yard as one aggregate capacity; zones are shown "
            "for reference only, occupancy is not split per zone.",
        },
    }
    loaded = LoadedRun(run, dataset, replayer, layout)
    cache.put(run_id, loaded)
    return loaded


def _event_out(e: SimEvent) -> TwinEventOut:
    return TwinEventOut(
        seq=e.seq,
        time_h=e.time_h,
        event_type=e.event_type.value,
        visit_code=e.visit_code,
        berth_code=e.berth_code,
        crane_code=e.crane_code,
        quantity=e.quantity,
        details=e.details,
    )


def state_out(loaded: LoadedRun, state: TwinState) -> TwinStateOut:
    data = state.to_dict()
    epoch: datetime = loaded.dataset.start_time
    return TwinStateOut(
        run_id=loaded.run.id,
        time_h=round(state.time_h, 6),
        sim_time=epoch + timedelta(hours=state.time_h),
        end_h=loaded.replayer.end_h,
        event_index=state.event_index,
        ended=state.ended,
        summary=data["summary"],
        queue=data["queue"],
        vessels=data["vessels"],
        berths=data["berths"],
        cranes=data["cranes"],
        yard=data["yard"],
        recent_events=[_event_out(e) for e in loaded.replayer.events_until(state.time_h, 10)],
    )


def state_at(loaded: LoadedRun, time_h: float | None) -> TwinState:
    return loaded.replayer.state_at(loaded.replayer.end_h if time_h is None else time_h)


def _subject(e: SimEvent) -> str:
    return e.visit_code or e.crane_code or e.berth_code or ""


def timeline(loaded: LoadedRun) -> dict[str, Any]:
    markers = [
        {
            "time_h": e.time_h,
            "event_type": e.event_type.value,
            "label": f"{MARKER_TYPES[e.event_type]} {_subject(e)}".strip(),
        }
        for e in loaded.replayer.events
        if e.event_type in MARKER_TYPES
    ]
    return {
        "run_id": loaded.run.id,
        "end_h": loaded.replayer.end_h,
        "event_count": len(loaded.replayer),
        "markers": markers,
    }


def control(
    manager: PlaybackManager,
    session: PlaybackSession,
    loaded: LoadedRun,
    action: str,
    time_h: float | None,
    speed: float | None,
) -> None:
    now = manager.current_time(session)
    if action == "play":
        manager.play(session)
    elif action == "pause":
        manager.pause(session)
    elif action == "step":
        manager.step_to(session, loaded.replayer.next_event_time(now))
    elif action == "step_back":
        manager.step_to(session, loaded.replayer.previous_event_time(now))
    elif action == "seek":
        if time_h is None:
            raise UnprocessableError("'seek' requires time_h")
        manager.seek(session, time_h)
    elif action == "speed":
        if speed is None:
            raise UnprocessableError("'speed' requires speed")
        manager.set_speed(session, speed)
