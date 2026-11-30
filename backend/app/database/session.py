"""Engine / session factory and the FastAPI session dependency."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

from sqlalchemy import Engine, create_engine, event
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings


def build_engine(settings: Settings) -> Engine:
    url = make_url(settings.database_url)
    kwargs: dict = {"echo": settings.db_echo, "future": True}

    if url.get_backend_name() == "sqlite":
        # Development / test fallback only. Ensure the parent directory exists.
        if url.database and url.database != ":memory:":
            Path(url.database).parent.mkdir(parents=True, exist_ok=True)
        kwargs["connect_args"] = {"check_same_thread": False}
    else:
        kwargs.update(
            pool_pre_ping=True,  # also revives connections closed by a scaled-to-zero server
            pool_size=settings.db_pool_size,
            max_overflow=settings.db_max_overflow,
            pool_recycle=settings.db_pool_recycle_s,
        )
        # Fail fast instead of hanging when PostgreSQL is unreachable.
        connect_args: dict = {"connect_timeout": settings.db_connect_timeout_s}
        if not settings.db_prepared_statements:
            # Transaction-mode poolers (PgBouncer, Neon's "-pooler" endpoint) may hand each
            # transaction a different server connection: do not prepare statements.
            connect_args["prepare_threshold"] = None
        kwargs["connect_args"] = connect_args

    engine = create_engine(url, **kwargs)

    if url.get_backend_name() == "sqlite":

        @event.listens_for(engine, "connect")
        def _sqlite_fk_on(dbapi_conn, _record) -> None:  # pragma: no cover - trivial
            cursor = dbapi_conn.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.close()

    return engine


class Database:
    """Owns the engine and session factory for one application instance."""

    def __init__(self, settings: Settings) -> None:
        self.engine = build_engine(settings)
        self.session_factory = sessionmaker(
            bind=self.engine, autoflush=False, expire_on_commit=False
        )

    def session(self) -> Iterator[Session]:
        """Yield a session; commit is explicit in services, rollback on error."""
        db = self.session_factory()
        try:
            yield db
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()

    def dispose(self) -> None:
        self.engine.dispose()
