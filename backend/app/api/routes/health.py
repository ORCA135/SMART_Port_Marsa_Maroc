"""Health endpoints.

* ``GET /health``        — full report (database + task queue), always HTTP 200
                           so dashboards can display a degraded state.
* ``GET /health/live``   — liveness: process is up, no dependency checks.
* ``GET /health/ready``  — readiness: HTTP 503 when the database is unreachable
                           (used by load balancer / orchestrator health checks).
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Response, status

from app.api.deps import get_app_settings, get_database
from app.core.config import Settings
from app.database.session import Database
from app.schemas.health import HealthReport, LivenessReport
from app.services.health_service import build_report

router = APIRouter(prefix="/health", tags=["health"])

SettingsDep = Annotated[Settings, Depends(get_app_settings)]
DatabaseDep = Annotated[Database, Depends(get_database)]


@router.get("", response_model=HealthReport, summary="Full health report")
def health(settings: SettingsDep, database: DatabaseDep) -> HealthReport:
    return build_report(settings, database)


@router.get("/live", response_model=LivenessReport, summary="Liveness probe")
def live() -> LivenessReport:
    return LivenessReport()


@router.get(
    "/ready",
    response_model=HealthReport,
    summary="Readiness probe (503 if the database is down)",
    responses={503: {"model": HealthReport}},
)
def ready(settings: SettingsDep, database: DatabaseDep, response: Response) -> HealthReport:
    report = build_report(settings, database)
    if report.status == "down":
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return report
