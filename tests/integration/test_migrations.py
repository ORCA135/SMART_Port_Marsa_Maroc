"""Alembic migration tests: round trip and model/migration drift (both backends)."""

from __future__ import annotations

from pathlib import Path

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import create_engine, inspect

import app.models  # noqa: F401
from app.database.base import Base
from tests.conftest import PG_URL, alembic_config

pytestmark = pytest.mark.integration

EXPECTED_TABLES = {
    "datasets", "berths", "cranes", "yard_zones", "vessels", "vessel_visits",
    "berth_assignments", "crane_assignments", "maintenance_events", "yard_events",
    "scenarios", "simulation_runs", "simulation_events", "optimization_runs", "predictions",
    "ml_models",
    "kpi_results",
}  # fmt: skip


def _assert_no_drift(url: str) -> None:
    engine = create_engine(url)
    with engine.connect() as conn:
        diff = compare_metadata(
            MigrationContext.configure(conn, opts={"compare_type": True}), Base.metadata
        )
    engine.dispose()
    assert diff == [], diff


def test_sqlite_upgrade_downgrade_upgrade(tmp_path: Path) -> None:
    url = f"sqlite:///{(tmp_path / 'mig.db').as_posix()}"
    cfg = alembic_config(url)
    command.upgrade(cfg, "head")
    engine = create_engine(url)
    assert set(inspect(engine).get_table_names()) >= EXPECTED_TABLES
    command.downgrade(cfg, "base")
    assert set(inspect(engine).get_table_names()) <= {"alembic_version"}
    command.upgrade(cfg, "head")
    engine.dispose()
    _assert_no_drift(url)


@pytest.mark.skipif(not PG_URL, reason="TEST_POSTGRES_URL not set")
def test_postgresql_schema_from_migrations_matches_models(pg_migrated: str) -> None:
    engine = create_engine(pg_migrated)
    insp = inspect(engine)
    assert set(insp.get_table_names()) >= EXPECTED_TABLES
    with engine.connect() as conn:
        from sqlalchemy import text

        names = set(
            conn.execute(text("SELECT conname FROM pg_constraint WHERE contype = 'x'")).scalars()
        )
    engine.dispose()
    assert names == {"ex_berth_assignments_no_overlap", "ex_crane_assignments_no_overlap"}
    _assert_no_drift(pg_migrated)
