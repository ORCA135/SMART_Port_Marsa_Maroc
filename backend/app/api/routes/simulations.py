"""Simulation endpoints (/simulations)."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from analytics.timeseries import run_timeseries
from app.api.crud import ListParams, list_params
from app.api.deps import get_db_session
from app.models import SimulationEvent, SimulationRun
from app.repositories.base import Repository
from app.schemas.common import Page
from app.schemas.simulation import (
    KPIRead,
    SimulationEventRead,
    SimulationRequest,
    SimulationRunDetail,
    SimulationRunRead,
)
from app.services import simulation_service
from intelligence.domain.enums import RunStatus
from intelligence.simulation.config import Strategy
from intelligence.simulation.events import EventType, SimEvent

DbSession = Annotated[Session, Depends(get_db_session)]
router = APIRouter(prefix="/simulations", tags=["simulations"])


def _detail(db: Session, run: SimulationRun) -> SimulationRunDetail:
    base = SimulationRunRead.model_validate(run).model_dump()
    return SimulationRunDetail(
        **base,
        configuration=run.configuration,
        summary=run.summary,
        kpis=[KPIRead.model_validate(k) for k in simulation_service.kpis_of(db, run.id)],
    )


@router.post(
    "",
    response_model=SimulationRunDetail,
    status_code=status.HTTP_201_CREATED,
    summary="Run a simulation on a dataset (synchronous), verify it and store events + KPIs",
)
def create_run(payload: SimulationRequest, db: DbSession) -> SimulationRunDetail:
    return _detail(db, simulation_service.run_simulation(db, payload))


@router.get("", response_model=Page[SimulationRunRead], summary="List simulation runs")
def list_runs(
    db: DbSession,
    params: Annotated[ListParams, Depends(list_params)],
    dataset_id: Annotated[int | None, Query(ge=1)] = None,
    run_status: Annotated[RunStatus | None, Query(alias="status")] = None,
    strategy: Strategy | None = None,
) -> Page[SimulationRunRead]:
    conds = []
    if dataset_id is not None:
        conds.append(SimulationRun.dataset_id == dataset_id)
    if run_status is not None:
        conds.append(SimulationRun.status == run_status)
    if strategy is not None:
        conds.append(SimulationRun.strategy == strategy.value)
    items, total = Repository(db, SimulationRun, "simulation run").list(
        conditions=conds,
        sort=params.sort or "-id",
        sortable=["id", "created_at", "dataset_id", "strategy", "random_seed", "status"],
        limit=params.limit,
        offset=params.offset,
    )
    return Page[SimulationRunRead](
        items=[SimulationRunRead.model_validate(i) for i in items],
        total=total,
        limit=params.limit,
        offset=params.offset,
    )


@router.get("/{run_id}", response_model=SimulationRunDetail, summary="Run details with KPIs")
def get_run(run_id: int, db: DbSession) -> SimulationRunDetail:
    return _detail(db, simulation_service.get_run(db, run_id))


@router.get("/{run_id}/kpis", response_model=list[KPIRead], summary="KPI results of a run")
def get_kpis(run_id: int, db: DbSession) -> list[KPIRead]:
    simulation_service.get_run(db, run_id)
    return [KPIRead.model_validate(k) for k in simulation_service.kpis_of(db, run_id)]


@router.get(
    "/{run_id}/events",
    response_model=Page[SimulationEventRead],
    summary="Event log of a run (ordered by sequence number)",
)
def get_events(
    run_id: int,
    db: DbSession,
    params: Annotated[ListParams, Depends(list_params)],
    event_type: EventType | None = None,
    visit_code: Annotated[str | None, Query(max_length=32)] = None,
    from_h: Annotated[float | None, Query(ge=0, description="sim_hours >=")] = None,
    to_h: Annotated[float | None, Query(ge=0, description="sim_hours <")] = None,
) -> Page[SimulationEventRead]:
    simulation_service.get_run(db, run_id)
    conds = [SimulationEvent.run_id == run_id]
    if event_type is not None:
        conds.append(SimulationEvent.event_type == event_type.value)
    if visit_code is not None:
        conds.append(SimulationEvent.visit_code == visit_code)
    if from_h is not None:
        conds.append(SimulationEvent.sim_hours >= from_h)
    if to_h is not None:
        conds.append(SimulationEvent.sim_hours < to_h)
    items, total = Repository(db, SimulationEvent, "simulation event").list(
        conditions=conds,
        sort=params.sort or "seq",
        sortable=["seq", "sim_hours", "event_type"],
        limit=params.limit,
        offset=params.offset,
    )
    return Page[SimulationEventRead](
        items=[SimulationEventRead.model_validate(i) for i in items],
        total=total,
        limit=params.limit,
        offset=params.offset,
    )


@router.get(
    "/{run_id}/timeseries",
    summary="Per-bucket series of a run (moves, arrivals, departures, queue, berths, yard)",
)
def get_timeseries(
    run_id: int,
    db: DbSession,
    bucket_h: Annotated[float, Query(gt=0, le=168, description="Bucket length (hours)")] = 24.0,
) -> dict:
    run = simulation_service.get_run(db, run_id)
    if not run.summary:
        return {"run_id": run_id, "bucket_h": bucket_h, "rows": []}
    rows = db.scalars(
        select(SimulationEvent)
        .where(SimulationEvent.run_id == run_id)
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
    series = run_timeseries(events, run.summary["yard"]["initial"], run.summary["end_h"], bucket_h)
    return {
        "run_id": run_id,
        "bucket_h": bucket_h,
        "yard_capacity": run.summary["yard"]["capacity"],
        "rows": series,
        "note": "Measured from the stored event log of this simulated run (simulated time).",
    }


@router.delete("/{run_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Delete a run")
def delete_run(run_id: int, db: DbSession) -> Response:
    simulation_service.delete_run(db, simulation_service.get_run(db, run_id))
    return Response(status_code=status.HTTP_204_NO_CONTENT)
