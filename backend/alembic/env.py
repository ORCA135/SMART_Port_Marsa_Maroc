"""Alembic migration environment wired to the application settings and metadata."""

from __future__ import annotations

from logging.config import fileConfig

from alembic import context

import app.models  # noqa: F401  (registers ORM models on Base.metadata)
from app.core.config import get_settings
from app.database.base import Base
from app.database.session import build_engine
from app.database.types import UTCDateTime

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name, disable_existing_loggers=False)

settings = get_settings()
# Programmatic callers (tests) may target another database via
# ``Config.set_main_option("sqlalchemy.url", ...)``; otherwise DATABASE_URL is used.
_override_url = config.get_main_option("sqlalchemy.url")
if _override_url:
    settings = settings.model_copy(update={"database_url": _override_url})
target_metadata = Base.metadata


def render_item(type_, obj, autogen_context):
    """Render app-level column types as plain SQLAlchemy types so migrations never
    import application code (UTCDateTime is a Python-side wrapper over timestamptz)."""
    if type_ == "type" and isinstance(obj, UTCDateTime):
        return "sa.DateTime(timezone=True)"
    return False


def run_migrations_offline() -> None:
    context.configure(
        url=settings.database_url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
        render_item=render_item,
        render_as_batch=settings.database_backend == "sqlite",
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    engine = build_engine(settings)
    with engine.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            compare_type=True,
            render_item=render_item,
            # SQLite cannot ALTER most constraints; batch mode recreates tables.
            render_as_batch=connection.dialect.name == "sqlite",
        )
        with context.begin_transaction():
            context.run_migrations()
    engine.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
