"""Unit tests for environment-driven settings."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from app.core.config import Environment, Settings, TaskMode

pytestmark = pytest.mark.unit


def test_defaults_are_safe_for_development() -> None:
    settings = Settings(_env_file=None)
    assert settings.app_env is Environment.DEVELOPMENT
    assert settings.task_mode is TaskMode.SYNC
    assert settings.api_v1_prefix == "/api/v1"
    assert settings.app_debug is False


def test_cors_origins_parsed_from_comma_separated_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CORS_ORIGINS", "http://a.test, http://b.test ,")
    settings = Settings(_env_file=None)
    assert settings.cors_origins == ["http://a.test", "http://b.test"]


def test_env_overrides_database_and_task_mode(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://u:secret@db:5432/x")
    monkeypatch.setenv("TASK_MODE", "celery")
    settings = Settings(_env_file=None)
    assert settings.task_mode is TaskMode.CELERY
    # The dialect helper must never leak credentials.
    assert settings.database_backend == "postgresql"
    assert "secret" not in settings.database_backend


@pytest.mark.parametrize("bad", ["api/v1", "/api/v1/"])
def test_invalid_api_prefix_rejected(bad: str) -> None:
    with pytest.raises(ValidationError):
        Settings(_env_file=None, api_v1_prefix=bad)


def test_invalid_log_level_rejected() -> None:
    with pytest.raises(ValidationError):
        Settings(_env_file=None, log_level="LOUD")


def test_invalid_task_mode_rejected() -> None:
    with pytest.raises(ValidationError):
        Settings(_env_file=None, task_mode="threads")
