"""Run and persist berth/crane planning (heuristics and CP-SAT).

Runs are synchronous, bounded by ``time_limit_s`` per solver phase (BAP_QCAP has two
phases). A run only reads its dataset. Plans, objective breakdown, solver phases and
diagnostics go to ``optimization_runs.result``; plan metrics go to ``kpi_results``.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.errors import NotFoundError, UnprocessableError
from app.models import KPIResult, OptimizationRun
from app.schemas.optimization import OptimizationRequest
from app.services.dataset_service import dataset_config, get_dataset, load_records
from intelligence.domain.enums import RunStatus
from intelligence.optimization import ALGORITHM_VERSION
from intelligence.optimization.config import PlanningConfig
from intelligence.optimization.runner import PlanVerificationError, optimize

logger = logging.getLogger("app.optimization")

_METRIC_UNITS = {
    "avg_waiting_h": "h",
    "max_waiting_h": "h",
    "avg_turnaround_h": "h",
    "late_vessels": "vessels",
    "makespan_h": "h",
    "avg_cranes_per_vessel": "cranes",
    "vessels": "vessels",
}


def get_run(db: Session, run_id: int) -> OptimizationRun:
    run = db.get(OptimizationRun, run_id)
    if run is None:
        raise NotFoundError(f"optimization run {run_id} not found")
    return run


def kpis_of(db: Session, run_id: int) -> list[KPIResult]:
    return list(
        db.scalars(
            select(KPIResult).where(KPIResult.optimization_run_id == run_id).order_by(KPIResult.id)
        )
    )


def build_config(request: OptimizationRequest, base_cfg) -> PlanningConfig:
    overrides = request.parameters.model_dump(exclude_none=True) if request.parameters else {}
    try:
        return PlanningConfig.from_terminal_config(base_cfg, **overrides)
    except ValidationError as exc:
        raise UnprocessableError(
            "invalid planning parameters",
            details=[{"loc": list(e["loc"]), "msg": e["msg"]} for e in exc.errors()],
        ) from exc


def enforce_solver_cap(cfg: PlanningConfig, settings: Settings | None) -> None:
    """Refuse (never silently shorten) a time limit above this deployment's cap."""
    cap = settings.solver_time_cap_s if settings is not None else None
    if cap is not None and cfg.time_limit_s > cap:
        raise UnprocessableError(
            f"time_limit_s {cfg.time_limit_s:g} s exceeds this deployment's limit of {cap:g} s "
            "per solver phase (MAX_SOLVER_TIME_S)",
            details=[{"loc": ["parameters", "time_limit_s"], "msg": f"must be <= {cap:g}"}],
        )


def run_optimization(
    db: Session, request: OptimizationRequest, settings: Settings | None = None
) -> OptimizationRun:
    dataset = get_dataset(db, request.dataset_id)
    cfg = build_config(request, dataset_config(dataset))
    enforce_solver_cap(cfg, settings)
    records = load_records(db, dataset)

    run = OptimizationRun(
        dataset_id=dataset.id,
        problem=request.method.value,
        status=RunStatus.RUNNING,
        solver="pending",
        objective_weights=cfg.weights.model_dump(),
        parameters=cfg.model_dump(mode="json"),
        algorithm_version=ALGORITHM_VERSION,
        random_seed=cfg.random_seed,
        started_at=datetime.now(UTC),
    )
    db.add(run)
    db.commit()

    try:
        outcome = optimize(records, cfg, request.method)
    except PlanVerificationError as exc:
        logger.error("optimization_plan_rejected run_id=%s error=%s", run.id, exc)
        run.status = RunStatus.FAILED
        run.error_message = f"solver plan rejected by the feasibility checker: {exc}"
        run.finished_at = datetime.now(UTC)
        db.commit()
        db.refresh(run)
        return run
    except Exception:
        logger.exception("optimization_failed run_id=%s", run.id)
        run.status = RunStatus.FAILED
        run.error_message = "internal optimisation error (see server logs)"
        run.finished_at = datetime.now(UTC)
        db.commit()
        raise

    run.solver = outcome.solver
    run.solver_status = outcome.status
    run.runtime_s = round(outcome.runtime_s, 4)
    run.objective_value = outcome.evaluation.objective if outcome.evaluation else None
    run.result = outcome.result_dict()
    run.status = RunStatus.COMPLETED
    run.finished_at = datetime.now(UTC)
    if outcome.evaluation is not None:
        ev = outcome.evaluation
        rows = [("objective_z", ev.objective, "h", {"weights": cfg.weights.model_dump()})]
        rows += [(name, value, "h", {"term": True}) for name, value in ev.terms_h.items()]
        rows += [
            (name, value, _METRIC_UNITS.get(name, ""), None) for name, value in ev.metrics.items()
        ]
        db.add_all(
            KPIResult(optimization_run_id=run.id, metric=m, value=v, unit=u, details=d)
            for m, v, u, d in rows
        )
    db.commit()
    db.refresh(run)
    logger.info(
        "optimization_run id=%s dataset=%s method=%s solver_status=%s objective=%s runtime_s=%.2f",
        run.id,
        dataset.id,
        run.problem,
        run.solver_status,
        run.objective_value,
        outcome.runtime_s,
    )
    return run


def delete_run(db: Session, run: OptimizationRun) -> None:
    db.delete(run)  # KPI results cascade
    db.commit()
