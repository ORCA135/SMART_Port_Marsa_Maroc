"""Application settings loaded from environment variables (and an optional `.env`).

Secrets (database password, etc.) are only ever read from the environment;
no credential is hard-coded in the code base.
"""

from __future__ import annotations

from enum import StrEnum
from functools import lru_cache
from typing import Annotated

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

#: Production defaults that apply only when APP_ENV=production and the variable is not set.
PRODUCTION_MAX_SOLVER_TIME_S = 60.0
PRODUCTION_MAX_TRAINING_EPISODES = 40
MIN_ADMIN_TOKEN_LENGTH = 32


class UnsafeConfigurationError(RuntimeError):
    """Production start-up refused. Deliberately not a ValueError: Pydantic would wrap a
    ValueError together with a (truncated) copy of every setting value, secrets included.
    This message names settings and rules only, never a value."""


class Environment(StrEnum):
    DEVELOPMENT = "development"
    TEST = "test"
    PRODUCTION = "production"


class TaskMode(StrEnum):
    """How long-running jobs (optimisation, simulation, training) are executed."""

    SYNC = "sync"  # in-process execution, no broker required (development)
    CELERY = "celery"  # reserved: no worker implemented; jobs run in-process, /health pings Redis


class ModelStorage(StrEnum):
    """Where trained-model files are kept."""

    FILESYSTEM = "filesystem"  # MODELS_DIR (local development, desktop launcher)
    DATABASE = "database"  # table ml_artifacts (serverless: no persistent filesystem)


class TwinSessionStore(StrEnum):
    """Where Digital Twin playback sessions are kept."""

    MEMORY = "memory"  # process memory (one long-lived server process)
    DATABASE = "database"  # table twin_playback_sessions (any instance can serve a session)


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
    # Connection pool (PostgreSQL only). Defaults suit one long-lived server; on serverless
    # functions use a small pool: many instances may run at once (docs/deployment/vercel.md).
    db_pool_size: int = Field(5, ge=1, le=50)
    db_max_overflow: int = Field(10, ge=0, le=100)
    db_pool_recycle_s: int = Field(-1, ge=-1, description="Recycle connections older than this")
    db_connect_timeout_s: int = Field(3, ge=1, le=60)
    db_prepared_statements: bool = Field(
        True, description="psycopg server-side prepared statements; false behind PgBouncer"
    )

    models_dir: str = Field(
        "data/models", description="Directory of trained ML artefacts (joblib + reports)"
    )

    model_storage: ModelStorage = ModelStorage.FILESYSTEM
    twin_session_store: TwinSessionStore = TwinSessionStore.MEMORY
    #: set to "1" by the Vercel runtime itself (read-only, ephemeral filesystem)
    vercel: bool = False

    frontend_dist: str | None = Field(
        None, description="Serve this Vite build (index.html) from the API too (local launcher)"
    )

    task_mode: TaskMode = TaskMode.SYNC
    redis_url: str = "redis://localhost:6379/0"

    # --- deployment / security (development defaults keep the local behaviour unchanged) ---
    docs_enabled: bool | None = Field(
        None, description="OpenAPI docs; default: on, except in production"
    )
    write_protection: bool | None = Field(
        None, description="Admin token required for write requests; default: on in production"
    )
    admin_token: SecretStr | None = Field(None, description="Current admin secret (server-side)")
    admin_token_previous: SecretStr | None = Field(
        None, description="Previous admin secret, still accepted while a rotation is in progress"
    )
    max_solver_time_s: float | None = Field(
        None, gt=0, description="Cap on CP-SAT time_limit_s per phase; default: 60 in production"
    )
    max_training_episodes: int | None = Field(
        None, ge=1, description="Cap on simulated training episodes; default: 40 in production"
    )
    rate_limit_writes_per_minute: int = Field(30, ge=1, description="Per client IP")
    rate_limit_admin_writes_per_minute: int = Field(
        240, ge=1, description="Per client IP, writes with a valid admin token"
    )
    rate_limit_auth_failures_per_minute: int = Field(5, ge=1, description="Per client IP")
    rate_limit_reads_per_minute: int = Field(600, ge=1, description="Per client IP")
    rate_limit_enabled: bool | None = Field(None, description="Default: on in production")
    trusted_proxy_hops: int = Field(
        0, ge=0, le=5, description="Load-balancer hops that append to X-Forwarded-For (Vercel: 1)"
    )

    @field_validator("cors_origins", mode="before")
    @classmethod
    def _split_origins(cls, value: object) -> object:
        if isinstance(value, str):
            return [origin.strip() for origin in value.split(",") if origin.strip()]
        return value

    @field_validator("database_url")
    @classmethod
    def _normalise_database_url(cls, value: str) -> str:
        """Accept the URL form that hosting platforms provide.

        Neon and most hosting platforms give ``postgres://`` or ``postgresql://``. SQLAlchemy maps
        both to psycopg2, which is not installed; this project uses psycopg 3.
        """
        for prefix in ("postgres://", "postgresql://"):
            if value.startswith(prefix):
                return "postgresql+psycopg://" + value[len(prefix) :]
        return value

    @field_validator("admin_token", "admin_token_previous", mode="before")
    @classmethod
    def _blank_token_is_none(cls, value: object) -> object:
        # Surrounding whitespace is never part of a token: it comes from pasting or piping the
        # value (a trailing newline). Presented tokens are stripped the same way (bearer_token).
        if isinstance(value, str):
            return value.strip() or None
        return value

    @model_validator(mode="after")
    def _production_guards(self) -> Settings:
        """Refuse to start a production instance with an unsafe configuration."""
        if self.app_env is not Environment.PRODUCTION:
            return self
        problems: list[str] = []
        if self.database_backend == "sqlite":
            problems.append("DATABASE_URL must point to PostgreSQL (SQLite is development only)")
        if not self.cors_origins or any("*" in o for o in self.cors_origins):
            problems.append("CORS_ORIGINS must list the deployed frontend origin(s), no wildcard")
        if self.protect_writes:
            if self.admin_token is None:
                problems.append("ADMIN_TOKEN is required when write protection is on")
            for name, token in (
                ("ADMIN_TOKEN", self.admin_token),
                ("ADMIN_TOKEN_PREVIOUS", self.admin_token_previous),
            ):
                if token is not None and len(token.get_secret_value()) < MIN_ADMIN_TOKEN_LENGTH:
                    problems.append(f"{name} must be at least {MIN_ADMIN_TOKEN_LENGTH} characters")
        if self.app_debug:
            problems.append("APP_DEBUG must be false in production")
        if self.vercel:
            # Serverless: files and process memory do not survive between invocations.
            if self.model_storage is not ModelStorage.DATABASE:
                problems.append("MODEL_STORAGE must be 'database' on Vercel")
            if self.twin_session_store is not TwinSessionStore.DATABASE:
                problems.append("TWIN_SESSION_STORE must be 'database' on Vercel")
        if problems:
            # Only names and rules are reported, never a value.
            raise UnsafeConfigurationError(
                "unsafe production configuration: " + "; ".join(problems)
            )
        return self

    # ------------------------------------------------------------------ effective values
    @property
    def is_production(self) -> bool:
        return self.app_env is Environment.PRODUCTION

    @property
    def show_docs(self) -> bool:
        return self.docs_enabled if self.docs_enabled is not None else not self.is_production

    @property
    def protect_writes(self) -> bool:
        return self.write_protection if self.write_protection is not None else self.is_production

    @property
    def apply_rate_limits(self) -> bool:
        return (
            self.rate_limit_enabled if self.rate_limit_enabled is not None else self.is_production
        )

    @property
    def solver_time_cap_s(self) -> float | None:
        if self.max_solver_time_s is not None:
            return self.max_solver_time_s
        return PRODUCTION_MAX_SOLVER_TIME_S if self.is_production else None

    @property
    def training_episodes_cap(self) -> int | None:
        if self.max_training_episodes is not None:
            return self.max_training_episodes
        return PRODUCTION_MAX_TRAINING_EPISODES if self.is_production else None

    def accepted_admin_tokens(self) -> list[str]:
        return [t.get_secret_value() for t in (self.admin_token, self.admin_token_previous) if t]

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
