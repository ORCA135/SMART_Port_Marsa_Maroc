"""Optimisation endpoints (/optimizations)."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy.orm import Session

from app.api.crud import ListParams, list_params
from app.api.deps import get_app_settings, get_db_session
from app.core.config import Settings
from app.models import OptimizationRun
from app.repositories.base import Repository
from app.schemas.common import Page
from app.schemas.optimization import (
    OptimizationRequest,
    OptimizationRunDetail,
    OptimizationRunRead,
)
from app.schemas.simulation import KPIRead
from app.services import optimization_service
from intelligence.domain.enums import SolverStatus
from intelligence.optimization.config import Method

DbSession = Annotated[Session, Depends(get_db_session)]
AppSettings = Annotated[Settings, Depends(get_app_settings)]
router = APIRouter(prefix="/optimizations", tags=["optimizations"])


def _detail(db: Session, run: OptimizationRun) -> OptimizationRunDetail:
    base = OptimizationRunRead.model_validate(run).model_dump()
    return OptimizationRunDetail(
        **base,
        objective_weights=run.objective_weights,
        parameters=run.parameters,
        result=run.result,
        kpis=[KPIRead.model_validate(k) for k in optimization_service.kpis_of(db, run.id)],
    )


@router.post(
    "",
    response_model=OptimizationRunDetail,
    status_code=status.HTTP_201_CREATED,
    summary="Plan berths and cranes (heuristics or CP-SAT BAP / BAP_QCAP / INTEGRATED)",
)
def create_run(
    payload: OptimizationRequest, db: DbSession, settings: AppSettings
) -> OptimizationRunDetail:
    return _detail(db, optimization_service.run_optimization(db, payload, settings))


@router.get("", response_model=Page[OptimizationRunRead], summary="List optimisation runs")
def list_runs(
    db: DbSession,
    params: Annotated[ListParams, Depends(list_params)],
    dataset_id: Annotated[int | None, Query(ge=1)] = None,
    method: Method | None = None,
    solver_status: SolverStatus | None = None,
) -> Page[OptimizationRunRead]:
    conds = []
    if dataset_id is not None:
        conds.append(OptimizationRun.dataset_id == dataset_id)
    if method is not None:
        conds.append(OptimizationRun.problem == method.value)
    if solver_status is not None:
        conds.append(OptimizationRun.solver_status == solver_status)
    items, total = Repository(db, OptimizationRun, "optimization run").list(
        conditions=conds,
        sort=params.sort or "-id",
        sortable=["id", "created_at", "dataset_id", "problem", "objective_value", "runtime_s"],
        limit=params.limit,
        offset=params.offset,
    )
    return Page[OptimizationRunRead](
        items=[OptimizationRunRead.model_validate(i) for i in items],
        total=total,
        limit=params.limit,
        offset=params.offset,
    )


@router.get("/{run_id}", response_model=OptimizationRunDetail, summary="Run details with plan")
def get_run(run_id: int, db: DbSession) -> OptimizationRunDetail:
    return _detail(db, optimization_service.get_run(db, run_id))


@router.get("/{run_id}/kpis", response_model=list[KPIRead], summary="Plan metrics of a run")
def get_kpis(run_id: int, db: DbSession) -> list[KPIRead]:
    optimization_service.get_run(db, run_id)
    return [KPIRead.model_validate(k) for k in optimization_service.kpis_of(db, run_id)]


@router.delete("/{run_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Delete a run")
def delete_run(run_id: int, db: DbSession) -> Response:
    optimization_service.delete_run(db, optimization_service.get_run(db, run_id))
    return Response(status_code=status.HTTP_204_NO_CONTENT)
