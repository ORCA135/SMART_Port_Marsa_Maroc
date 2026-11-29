"""Application settings loaded from environment variables (and an optional `.env`).

Secrets (database password, etc.) are only ever read from the environment;
no credential is hard-coded in the code base.
"""

from __future__ import annotations

from enum import StrEnum
from functools import lru_cache
from typing import Annotated

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


class Environment(StrEnum):
    DEVELOPMENT = "development"
    TEST = "test"
    PRODUCTION = "production"


class TaskMode(StrEnum):
    """How long-running jobs (optimisation, simulation, training) are executed."""

    SYNC = "sync"  # in-process execution, no broker required (development)
    CELERY = "celery"  # reserved: no worker implemented; jobs run in-process, /health pings Redis


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    app_name: str = "Smart Port Digital Twin"
    app_env: Environment = Environment.DEVELOPMENT
    app_debug: bool = False
    log_level: str = "INFO"
    api_v1_prefix: str = "/api/v1"
    cors_origins: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: ["http://localhost:5173", "http://127.0.0.1:5173"]
    )

    database_url: str = "sqlite:///./data/dev.db"
    db_echo: bool = False

    models_dir: str = Field(
        "data/models", description="Directory of trained ML artefacts (joblib + reports)"
    )

    task_mode: TaskMode = TaskMode.SYNC
    redis_url: str = "redis://localhost:6379/0"

    @field_validator("cors_origins", mode="before")
    @classmethod
    def _split_origins(cls, value: object) -> object:
        if isinstance(value, str):
            return [origin.strip() for origin in value.split(",") if origin.strip()]
        return value

    @field_validator("log_level")
    @classmethod
    def _valid_log_level(cls, value: str) -> str:
        level = value.upper()
        if level not in {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}:
            raise ValueError(f"invalid LOG_LEVEL: {value!r}")
        return level

    @field_validator("api_v1_prefix")
    @classmethod
    def _valid_prefix(cls, value: str) -> str:
        if not value.startswith("/") or value.endswith("/"):
            raise ValueError("API_V1_PREFIX must start with '/' and not end with '/'")
        return value

    @property
    def database_backend(self) -> str:
        """Dialect name only (never the full URL, which may contain credentials)."""
        return self.database_url.split(":", 1)[0].split("+", 1)[0]


@lru_cache
def get_settings() -> Settings:
    """Cached settings instance (overridable in tests through dependency overrides)."""
    return Settings()
