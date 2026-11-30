"""FastAPI application factory.

Run locally (from the repository root, virtualenv activated)::

    uvicorn app.main:app --reload --port 8000
"""

from __future__ import annotations

import logging
import time
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware

from app import __version__
from app.api.router import api_router
from app.core.config import Settings, TaskMode, TwinSessionStore, get_settings
from app.core.errors import REQUEST_ID_HEADER, register_exception_handlers
from app.core.frontend import mount_frontend
from app.core.logging import configure_logging
from app.core.security import AccessGuard
from app.database.session import Database
from app.services.digital_twin_service import TwinCache
from app.services.playback_store import DatabasePlaybackManager
from intelligence.digital_twin.synchronization.playback import PlaybackManager

logger = logging.getLogger("app")


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    configure_logging(settings.log_level)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        logger.info(
            "startup env=%s db_backend=%s task_mode=%s model_storage=%s twin_sessions=%s",
            settings.app_env.value,
            settings.database_backend,
            settings.task_mode.value,
            settings.model_storage.value,
            settings.twin_session_store.value,
        )
        logger.info(
            "security write_protection=%s rate_limits=%s docs=%s solver_cap_s=%s episodes_cap=%s",
            settings.protect_writes,
            settings.apply_rate_limits,
            settings.show_docs,
            settings.solver_time_cap_s,
            settings.training_episodes_cap,
        )
        if settings.task_mode is TaskMode.CELERY:
            logger.warning(
                "TASK_MODE=celery is reserved: no Celery worker is implemented, jobs run "
                "in-process; only the Redis health check is enabled"
            )
        yield
        app.state.database.dispose()
        logger.info("shutdown")

    app = FastAPI(
        title=settings.app_name,
        version=__version__,
        description=(
            "Decision-support API for a **synthetic** container terminal inspired by the "
            "Port of Casablanca. All data is synthetic; this is not a live connection to "
            "Marsa Maroc systems."
        ),
        # documentation is public in development, off by default in production (DOCS_ENABLED)
        openapi_url=f"{settings.api_v1_prefix}/openapi.json" if settings.show_docs else None,
        docs_url=f"{settings.api_v1_prefix}/docs" if settings.show_docs else None,
        redoc_url=f"{settings.api_v1_prefix}/redoc" if settings.show_docs else None,
        lifespan=lifespan,
        debug=False,  # never render debug tracebacks to clients
    )
    app.state.settings = settings
    app.state.database = Database(settings)
    app.state.twin_cache = TwinCache()  # per-instance replay cache (in memory)
    if settings.twin_session_store is TwinSessionStore.DATABASE:  # shared by every instance
        app.state.playback = DatabasePlaybackManager(app.state.database.session_factory)
    else:
        app.state.playback = PlaybackManager()  # per-instance playback sessions (in memory)

    # Write protection and rate limits. Registered before CORS, so CORS wraps it: a refused
    # request still carries the CORS headers and the browser can read the explanation.
    app.state.access_guard = AccessGuard(settings)
    app.middleware("http")(app.state.access_guard)

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=[REQUEST_ID_HEADER],
    )

    @app.middleware("http")
    async def request_context(request: Request, call_next):
        request_id = request.headers.get(REQUEST_ID_HEADER) or str(uuid.uuid4())
        request.state.request_id = request_id
        start = time.perf_counter()
        response = await call_next(request)
        elapsed_ms = (time.perf_counter() - start) * 1000
        response.headers[REQUEST_ID_HEADER] = request_id
        logger.info(
            "request method=%s path=%s status=%s duration_ms=%.1f request_id=%s",
            request.method,
            request.url.path,
            response.status_code,
            elapsed_ms,
            request_id,
        )
        return response

    register_exception_handlers(app)
    app.include_router(api_router, prefix=settings.api_v1_prefix)
    if settings.frontend_dist:  # local desktop use (Tkinter launcher); registered after the API
        mount_frontend(app, settings.frontend_dist, settings.api_v1_prefix)
    return app


app = create_app()
