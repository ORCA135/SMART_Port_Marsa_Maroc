"""Run, persist and query SimPy simulations.

Execution is synchronous (in-process), which is adequate for the dataset sizes of this
prototype (tens of milliseconds for 30 visits). No background job queue is implemented
(TASK_MODE=celery is reserved, see docs/architecture/overview.md).

Isolation: a run only *reads* its dataset; results go to simulation_runs,
simulation_events and kpi_results.
"""

from __future__ import annotations

import logging
import time
from datetime import UTC, datetime, timedelta

from pydantic import ValidationError
from sqlalchemy import insert, select
from sqlalchemy.orm import Session

from analytics.kpi_engine import compute_kpis
from app.core.errors import NotFoundError, UnprocessableError
from app.models import KPIResult, OptimizationRun, SimulationEvent, SimulationRun
from app.schemas.simulation import SimulationRequest
from app.services.dataset_service import dataset_config, get_dataset, load_records
from intelligence.domain.enums import RunStatus
from intelligence.simulation import MODEL_VERSION
from intelligence.simulation.config import SimulationConfig, plan_from_rows
from intelligence.simulation.engine import SimulationInputError, TerminalSimulation
from intelligence.simulation.verification import summary as verification_summary
from intelligence.simulation.verification import verify

logger = logging.getLogger("app.simulation")


def get_run(db: Session, run_id: int) -> SimulationRun:
    run = db.get(SimulationRun, run_id)
    if run is None:
        raise NotFoundError(f"simulation run {run_id} not found")
    return run


def kpis_of(db: Session, run_id: int) -> list[KPIResult]:
    return list(
        db.scalars(
            select(KPIResult).where(KPIResult.simulation_run_id == run_id).order_by(KPIResult.id)
        )
    )


def plan_overrides(db: Session, request: SimulationRequest) -> dict:
    """Plan of the referenced optimisation run, checked to be usable for this dataset."""
    if request.optimization_run_id is None:
        return {}
    run = db.get(OptimizationRun, request.optimization_run_id)
    if run is None:
        raise NotFoundError(f"optimization run {request.optimization_run_id} not found")
    if run.dataset_id != request.dataset_id:
        raise UnprocessableError(
            f"optimization run {run.id} belongs to dataset {run.dataset_id}, "
            f"not {request.dataset_id}"
        )
    result = run.result or {}
    if not result.get("has_solution") or not result.get("plan"):
        raise UnprocessableError(
            f"optimization run {run.id} has no plan to execute "
            f"(solver status {run.solver_status.value if run.solver_status else run.status.value})"
        )
    return {
        "plan": plan_from_rows(result["plan"]),
        "plan_source": f"optimization_run:{run.id} ({run.problem})",
    }


def build_config(
    request: SimulationRequest, base_cfg, extra: dict | None = None
) -> SimulationConfig:
    overrides = request.parameters.model_dump(exclude_none=True) if request.parameters else {}
    overrides.update(extra or {})
    overrides["strategy"] = request.strategy
    if request.seed is not None:
        overrides["seed"] = request.seed
    try:
        return SimulationConfig.from_terminal_config(base_cfg, **overrides)
    except ValidationError as exc:
        raise UnprocessableError(
            "invalid simulation parameters",
            details=[{"loc": list(e["loc"]), "msg": e["msg"]} for e in exc.errors()],
        ) from exc


def run_simulation(db: Session, request: SimulationRequest) -> SimulationRun:
    dataset = get_dataset(db, request.dataset_id)
    cfg = build_config(request, dataset_config(dataset), plan_overrides(db, request))
    records = load_records(db, dataset)
    try:
        simulation = TerminalSimulation(records, cfg)  # pre-flight checks
    except SimulationInputError as exc:
        raise UnprocessableError(f"dataset cannot be simulated: {exc}") from exc

    run = SimulationRun(
        dataset_id=dataset.id,
        status=RunStatus.RUNNING,
        strategy=cfg.strategy.value,
        configuration=cfg.model_dump(mode="json"),
        random_seed=cfg.seed,
        replication_index=0,
        model_version=MODEL_VERSION,
        started_at=datetime.now(UTC),
    )
    db.add(run)
    db.commit()  # the attempt is traceable even if the run crashes

    started = time.perf_counter()
    try:
        result = simulation.run()
        checks = verify(result, records)
    except Exception:
        logger.exception("simulation_failed run_id=%s", run.id)
        run.status = RunStatus.FAILED
        run.error_message = "internal simulation error (see server logs)"
        run.finished_at = datetime.now(UTC)
        db.commit()
        raise
    runtime_ms = (time.perf_counter() - started) * 1000

    vsum = verification_summary(checks)
    completed = sum(1 for v in result.visits if v.completed)
    run.summary = {
        "ended_by": result.ended_by,
        "end_h": result.end_h,
        "runtime_ms": round(runtime_ms, 1),
        "visits": len(result.visits),
        "visits_completed": completed,
        "events": len(result.events),
        "closure_overruns": [
            {"berth": b, "visit": v, "at_h": t} for b, v, t in result.closure_overruns
        ],
        "yard": {
            "capacity": result.yard_capacity,
            "initial": result.yard_initial,
            "final": result.yard_final,
            "inflow": result.yard_inflow,
            "outflow": result.yard_outflow,
        },
        "verification": vsum,
        "time_note": "All times are simulated hours from the dataset epoch "
        f"({dataset.start_time.isoformat()}), not real time.",
    }

    epoch = dataset.start_time
    rows = [
        dict(run_id=run.id, seq=e.seq, sim_hours=e.time_h,
             sim_time=epoch + timedelta(hours=e.time_h), event_type=e.event_type.value,
             visit_code=e.visit_code, berth_code=e.berth_code, crane_code=e.crane_code,
             quantity=e.quantity, details=e.details)
        for e in result.events
    ]  # fmt: skip
    if rows:
        db.execute(insert(SimulationEvent), rows)

    if vsum["passed"]:
        kpis = compute_kpis(result.to_kpi_input())
        db.add_all(
            KPIResult(simulation_run_id=run.id, metric=k.metric, value=k.value, unit=k.unit,
                      details=k.details or None)
            for k in kpis
        )  # fmt: skip
        run.status = RunStatus.COMPLETED
    else:
        failed = [c["name"] for c in vsum["checks"] if not c["passed"]]
        run.status = RunStatus.FAILED
        run.error_message = "verification failed: " + ", ".join(failed) + " (KPIs not stored)"
        logger.error("simulation_verification_failed run_id=%s checks=%s", run.id, failed)
    run.finished_at = datetime.now(UTC)
    db.commit()
    db.refresh(run)
    logger.info(
        "simulation_run id=%s dataset=%s strategy=%s seed=%s status=%s events=%s runtime_ms=%.0f",
        run.id, dataset.id, run.strategy, run.random_seed, run.status, len(rows), runtime_ms,
    )  # fmt: skip
    return run


def delete_run(db: Session, run: SimulationRun) -> None:
    db.delete(run)  # events and KPI results cascade
    db.commit()
