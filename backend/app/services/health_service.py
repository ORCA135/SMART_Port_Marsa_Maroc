"""Health probes for the backend's infrastructure dependencies.

Each probe performs a *real* round-trip (``SELECT 1`` / Redis ``PING``) and
reports its measured latency. Nothing here is simulated.
"""

from __future__ import annotations

import logging
import time
from datetime import UTC, datetime

from sqlalchemy import text

from app import __version__
from app.core.config import Settings, TaskMode
from app.database.session import Database
from app.schemas.health import ComponentHealth, ComponentStatus, HealthReport

logger = logging.getLogger("app.health")


def check_database(database: Database) -> ComponentHealth:
    backend = database.engine.dialect.name
    start = time.perf_counter()
    try:
        with database.engine.connect() as conn:
            conn.execute(text("SELECT 1"))
    except Exception as exc:  # any driver/network error means "down"
        logger.warning("database_health_failed error=%s", type(exc).__name__)
        return ComponentHealth(
            status=ComponentStatus.DOWN,
            detail=f"{backend} unreachable ({type(exc).__name__})",
        )
    latency = round((time.perf_counter() - start) * 1000, 2)
    detail = backend
    if backend == "sqlite":
        detail = "sqlite (development fallback — PostgreSQL is the target database)"
    return ComponentHealth(status=ComponentStatus.UP, latency_ms=latency, detail=detail)


def check_task_queue(settings: Settings) -> ComponentHealth:
    if settings.task_mode is TaskMode.SYNC:
        return ComponentHealth(
            status=ComponentStatus.DISABLED,
            detail="synchronous development mode — jobs run in-process, Redis not required",
        )
    try:
        import redis

        start = time.perf_counter()
        client = redis.Redis.from_url(
            settings.redis_url, socket_connect_timeout=2, socket_timeout=2
        )
        client.ping()
        latency = round((time.perf_counter() - start) * 1000, 2)
        return ComponentHealth(status=ComponentStatus.UP, latency_ms=latency, detail="redis")
    except Exception as exc:
        logger.warning("redis_health_failed error=%s", type(exc).__name__)
        return ComponentHealth(
            status=ComponentStatus.DOWN, detail=f"redis unreachable ({type(exc).__name__})"
        )


def build_report(settings: Settings, database: Database) -> HealthReport:
    components = {
        "database": check_database(database),
        "task_queue": check_task_queue(settings),
    }
    critical_down = components["database"].status is ComponentStatus.DOWN
    any_down = any(c.status is ComponentStatus.DOWN for c in components.values())
    overall = "down" if critical_down else ("degraded" if any_down else "ok")
    return HealthReport(
        status=overall,
        app=settings.app_name,
        version=__version__,
        environment=settings.app_env.value,
        server_time_utc=datetime.now(UTC),
        components=components,
    )
