"""Shared pytest fixtures.

Backends
--------
* SQLite: every test gets an isolated database file in a temporary directory.
* PostgreSQL: enabled when ``TEST_POSTGRES_URL`` is set (e.g.
  ``postgresql+psycopg://smartport@127.0.0.1:54329/smartport_test``). The schema is
  rebuilt ONCE per session *through the Alembic migrations* (so the migration itself
  is under test), then every test starts from emptied tables.
  The database named in TEST_POSTGRES_URL is wiped: never point it at real data.

Tests using the ``api`` fixture run on both backends.
"""

from __future__ import annotations

import logging
import os
from collections.abc import Iterator
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

import app.models  # noqa: F401  (register tables)
from app.core.config import Environment, Settings, TaskMode
from app.database.base import Base
from app.main import create_app

ROOT = Path(__file__).resolve().parents[1]
ALEMBIC_INI = ROOT / "backend" / "alembic.ini"
PG_URL = os.environ.get("TEST_POSTGRES_URL")

BACKENDS = [
    "sqlite",
    pytest.param(
        "postgresql",
        marks=pytest.mark.skipif(not PG_URL, reason="TEST_POSTGRES_URL not set"),
    ),
]


def alembic_config(url: str) -> Config:
    cfg = Config(str(ALEMBIC_INI))
    cfg.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
    return cfg


def _settings(url: str, models_dir: Path | None = None) -> Settings:
    return Settings(
        _env_file=None,
        app_env=Environment.TEST,
        database_url=url,
        models_dir=str(models_dir) if models_dir else "data/models-test-unused",
        task_mode=TaskMode.SYNC,
        log_level="WARNING",
    )


@pytest.fixture(autouse=True)
def _quiet_request_logs() -> None:
    logging.getLogger("app").setLevel(logging.WARNING)


@pytest.fixture
def test_settings(tmp_path: Path) -> Settings:
    return _settings(f"sqlite:///{(tmp_path / 'test.db').as_posix()}", tmp_path / "models")


@pytest.fixture
def client(test_settings: Settings) -> Iterator[TestClient]:
    app = create_app(test_settings)
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture(scope="session")
def pg_migrated() -> str:
    """Reset the PostgreSQL test schema and migrate it to head (once per session)."""
    assert PG_URL
    engine = create_engine(PG_URL)
    with engine.begin() as conn:
        conn.execute(text("DROP SCHEMA public CASCADE"))
        conn.execute(text("CREATE SCHEMA public"))
    engine.dispose()
    cfg = alembic_config(PG_URL)
    command.upgrade(cfg, "head")
    command.downgrade(cfg, "base")  # the downgrade path is exercised too
    command.upgrade(cfg, "head")
    return PG_URL


@pytest.fixture(params=BACKENDS)
def backend(request: pytest.FixtureRequest, tmp_path: Path) -> Iterator[Settings]:
    if request.param == "sqlite":
        settings = _settings(f"sqlite:///{(tmp_path / 'api.db').as_posix()}", tmp_path / "models")
        engine = create_engine(settings.database_url)
        Base.metadata.create_all(engine)
        engine.dispose()
        yield settings
    else:
        url = request.getfixturevalue("pg_migrated")
        engine = create_engine(url)
        with engine.begin() as conn:
            conn.execute(
                text("TRUNCATE datasets, ml_models, ml_artifacts RESTART IDENTITY CASCADE")
            )
        engine.dispose()
        yield _settings(url, tmp_path / "models")


@pytest.fixture
def api(backend: Settings) -> Iterator[TestClient]:
    app = create_app(backend)
    with TestClient(app) as test_client:
        test_client.backend_name = backend.database_backend  # type: ignore[attr-defined]
        yield test_client
