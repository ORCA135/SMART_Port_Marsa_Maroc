"""Deployment settings: database URL normalisation, production guards, effective defaults,
the sliding-window rate limiter and the client-IP rule behind a load balancer."""

from __future__ import annotations

import pytest
from starlette.requests import Request

from app.core.config import Environment, Settings, UnsafeConfigurationError
from app.core.security import SlidingWindowLimiter, client_ip, token_matches

TOKEN = "t" * 40
PG = "postgresql+psycopg://u:p@db.internal:5432/smartport"


def make(**kw) -> Settings:
    return Settings(_env_file=None, **kw)


def prod(**kw) -> Settings:
    base = {
        "app_env": Environment.PRODUCTION,
        "database_url": PG,
        "cors_origins": "https://smartport-web.onrender.com",
        "admin_token": TOKEN,
    }
    return make(**{**base, **kw})


@pytest.mark.parametrize(
    ("given", "expected"),
    [
        ("postgres://u:p@h:5432/db", "postgresql+psycopg://u:p@h:5432/db"),
        ("postgresql://u:p@h/db?sslmode=require", "postgresql+psycopg://u:p@h/db?sslmode=require"),
        ("postgresql+psycopg://u:p@h/db", "postgresql+psycopg://u:p@h/db"),
        ("sqlite:///./data/dev.db", "sqlite:///./data/dev.db"),
    ],
)
def test_platform_database_urls_use_psycopg3(given: str, expected: str) -> None:
    assert make(database_url=given).database_url == expected


def test_development_defaults_are_unchanged() -> None:
    s = make()
    assert s.database_backend == "sqlite"
    assert not s.protect_writes and not s.apply_rate_limits and s.show_docs
    assert s.solver_time_cap_s is None and s.training_episodes_cap is None


def test_production_defaults() -> None:
    s = prod()
    assert s.protect_writes and s.apply_rate_limits and not s.show_docs
    assert s.solver_time_cap_s == 60 and s.training_episodes_cap == 40
    assert prod(max_solver_time_s=90, max_training_episodes=12, docs_enabled=True).show_docs
    assert prod(max_solver_time_s=90).solver_time_cap_s == 90


@pytest.mark.parametrize(
    ("override", "message"),
    [
        ({"database_url": "sqlite:///./x.db"}, "PostgreSQL"),
        ({"cors_origins": "*"}, "no wildcard"),
        ({"cors_origins": ""}, "CORS_ORIGINS"),
        ({"admin_token": None}, "ADMIN_TOKEN is required"),
        ({"admin_token": "short"}, "at least 32"),
        ({"admin_token_previous": "short"}, "ADMIN_TOKEN_PREVIOUS must be"),
        ({"app_debug": True}, "APP_DEBUG"),
    ],
)
def test_unsafe_production_configuration_is_refused(override: dict, message: str) -> None:
    with pytest.raises(UnsafeConfigurationError, match=message) as exc:
        prod(**override)
    text = str(exc.value) + repr(exc.value)
    # never echo a value: not the token, not the database password, not the input dict
    assert TOKEN not in text and "u:p@" not in text and "input_value" not in text


def test_vercel_requires_shared_state_in_the_database() -> None:
    """Vercel Functions have no persistent filesystem and no shared process memory."""
    with pytest.raises(UnsafeConfigurationError, match="MODEL_STORAGE") as exc:
        prod(vercel=True)
    assert "TWIN_SESSION_STORE" in str(exc.value)
    ok = prod(vercel=True, model_storage="database", twin_session_store="database")
    assert ok.model_storage.value == "database" and ok.twin_session_store.value == "database"
    # locally and in Docker the defaults stay filesystem + memory
    assert make().model_storage.value == "filesystem"
    assert make().twin_session_store.value == "memory"


def test_serverless_pool_settings_reach_the_engine() -> None:
    from app.database.session import build_engine

    engine = build_engine(prod(db_pool_size=2, db_max_overflow=3, db_prepared_statements=False))
    try:
        assert engine.pool.size() == 2 and engine.pool._max_overflow == 3
    finally:
        engine.dispose()


def test_refusal_does_not_leak_even_partial_secrets() -> None:
    with pytest.raises(UnsafeConfigurationError) as exc:
        prod(cors_origins="*", admin_token_previous="s3cr3t-previous")
    assert "s3cr3t" not in str(exc.value) and "postgresql" not in str(exc.value)


def test_tokens_are_secret_and_rotation_accepts_both() -> None:
    s = prod(admin_token_previous="o" * 40)
    assert TOKEN not in repr(s) and TOKEN not in str(s.model_dump())
    assert token_matches(s, TOKEN) and token_matches(s, "o" * 40)
    assert not token_matches(s, "x" * 40) and not token_matches(s, "")
    assert make(admin_token="   ").admin_token is None
    # a token stored with a trailing newline (piped into a secret store) still matches
    assert token_matches(prod(admin_token=TOKEN + "\r\n"), TOKEN)


def test_sliding_window_limiter() -> None:
    now = [0.0]
    lim = SlidingWindowLimiter(window_s=60, clock=lambda: now[0])
    assert all(lim.hit("k", 3) is None for _ in range(3))
    assert lim.hit("k", 3) == pytest.approx(60)
    assert lim.hit("other", 3) is None
    now[0] = 61
    assert lim.hit("k", 3) is None


def _request(xff: str | None, peer: str = "10.0.0.9") -> Request:
    headers = [(b"x-forwarded-for", xff.encode())] if xff else []
    return Request({"type": "http", "headers": headers, "client": (peer, 1234), "app": None})


def test_client_ip_trusts_only_the_proxy_hops() -> None:
    assert client_ip(_request("1.1.1.1, 203.0.113.5"), 0) == "10.0.0.9"  # direct peer
    # behind one proxy: the entry it appended, not the spoofable left-most one
    assert client_ip(_request("1.1.1.1, 203.0.113.5"), 1) == "203.0.113.5"
    assert client_ip(_request(None), 1) == "10.0.0.9"
