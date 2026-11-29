"""Write protection, operator sign-in check, rate limits, hidden docs and production resource
limits, exercised through the real application (SQLite)."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine

import app.models  # noqa: F401  (register tables)
from app.core.config import Environment, Settings, TaskMode
from app.database.base import Base
from app.main import create_app
from tests.integration.helpers import V1, error_code, ok

pytestmark = pytest.mark.integration

TOKEN = "current-admin-token-0123456789-abcdef"
PREVIOUS = "previous-admin-token-0123456789-abcdef"
ORIGIN = "https://smartport-web.example"


@contextmanager
def _client(tmp_path: Path, **kw) -> Iterator[TestClient]:
    settings = Settings(
        _env_file=None,
        app_env=Environment.TEST,
        database_url=f"sqlite:///{(tmp_path / 'sec.db').as_posix()}",
        models_dir=str(tmp_path / "models"),
        task_mode=TaskMode.SYNC,
        log_level="WARNING",
        cors_origins=ORIGIN,
        **kw,
    )
    engine = create_engine(settings.database_url)
    Base.metadata.create_all(engine)
    engine.dispose()
    with TestClient(create_app(settings)) as client:
        yield client


@pytest.fixture
def guarded(tmp_path: Path) -> Iterator[TestClient]:
    with _client(
        tmp_path, write_protection=True, admin_token=TOKEN, admin_token_previous=PREVIOUS
    ) as client:
        yield client


def bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def test_reads_are_public_and_writes_need_the_token(guarded: TestClient) -> None:
    assert ok(guarded.get(f"{V1}/datasets"))["items"] == []
    resp = guarded.post(f"{V1}/datasets", json={"name": "x"})
    assert error_code(resp, 401) == "admin_token_required"
    assert resp.headers["WWW-Authenticate"] == "Bearer"
    assert "read-only" in resp.json()["error"]["message"]
    assert error_code(
        guarded.post(f"{V1}/datasets", json={"name": "x"}, headers=bearer("nope" * 9)), 403
    ) == ("admin_token_invalid")
    created = ok(guarded.post(f"{V1}/datasets", json={"name": "x"}, headers=bearer(TOKEN)), 201)
    # rotation: the previous token is still accepted
    ok(
        guarded.patch(
            f"{V1}/datasets/{created['id']}", json={"description": "d"}, headers=bearer(PREVIOUS)
        )
    )
    # destructive operations are protected too
    assert (
        error_code(guarded.delete(f"{V1}/datasets/{created['id']}"), 401) == "admin_token_required"
    )
    assert (
        guarded.delete(f"{V1}/datasets/{created['id']}", headers=bearer(TOKEN)).status_code == 204
    )


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("POST", "/data-generation"),
        ("POST", "/data-generation/preview"),
        ("POST", "/simulations"),
        ("POST", "/optimizations"),
        ("POST", "/predictions/models/train"),
        ("POST", "/predictions/models/1/activate"),
        ("POST", "/datasets/1/validate"),
        ("PATCH", "/berths/1"),
        ("DELETE", "/vessels/1"),
        ("DELETE", "/simulations/1"),
    ],
)
def test_every_write_group_is_protected(guarded: TestClient, method: str, path: str) -> None:
    resp = guarded.request(method, f"{V1}{path}", json={})
    assert error_code(resp, 401) == "admin_token_required"


def test_twin_playback_stays_public(guarded: TestClient) -> None:
    # no run 99: the request reaches the endpoint (404), it is not refused for lack of a token
    assert (
        error_code(guarded.post(f"{V1}/digital-twin/sessions", json={"run_id": 99}), 404)
        == "not_found"
    )
    assert (
        guarded.post(f"{V1}/digital-twin/sessions/abc/control", json={"action": "play"}).status_code
        == 404
    )
    assert guarded.delete(f"{V1}/digital-twin/sessions/abc").status_code == 404


def test_refusals_carry_cors_headers_and_request_id(guarded: TestClient) -> None:
    resp = guarded.post(f"{V1}/datasets", json={"name": "x"}, headers={"Origin": ORIGIN})
    assert resp.status_code == 401
    assert resp.headers["access-control-allow-origin"] == ORIGIN
    assert resp.json()["error"]["request_id"] == resp.headers["X-Request-ID"]
    pre = guarded.options(
        f"{V1}/datasets",
        headers={"Origin": ORIGIN, "Access-Control-Request-Method": "POST",
                 "Access-Control-Request-Headers": "authorization,content-type"},
    )  # fmt: skip
    assert (
        pre.status_code == 200
        and "authorization" in pre.headers["access-control-allow-headers"].lower()
    )


def test_session_check(guarded: TestClient) -> None:
    anon = ok(guarded.get(f"{V1}/auth/session"))
    assert anon["write_protection"] is True and anon["authenticated"] is False
    assert ok(guarded.get(f"{V1}/auth/session", headers=bearer(TOKEN)))["authenticated"] is True
    assert (
        error_code(guarded.get(f"{V1}/auth/session", headers=bearer("x" * 40)), 403)
        == "admin_token_invalid"
    )


def test_repeated_bad_tokens_are_throttled(guarded: TestClient) -> None:
    for _ in range(5):
        error_code(
            guarded.post(f"{V1}/datasets", json={"name": "x"}, headers=bearer("y" * 40)), 403
        )
    resp = guarded.post(f"{V1}/datasets", json={"name": "x"}, headers=bearer(TOKEN))
    assert error_code(resp, 429) == "too_many_auth_failures"  # even the right token, for a minute
    assert (
        error_code(guarded.get(f"{V1}/auth/session", headers=bearer(TOKEN)), 429)
        == "too_many_auth_failures"
    )


def test_development_mode_is_unchanged(api: TestClient) -> None:
    assert ok(api.get(f"{V1}/auth/session")) == {
        "write_protection": False, "authenticated": False,
        "max_solver_time_s": None, "max_training_episodes": None,
    }  # fmt: skip
    ok(api.post(f"{V1}/datasets", json={"name": "open"}), 201)
    assert api.get(f"{V1}/docs").status_code == 200


def test_rate_limits(tmp_path: Path) -> None:
    with _client(tmp_path, rate_limit_enabled=True, rate_limit_reads_per_minute=3,
                 rate_limit_writes_per_minute=1) as client:  # fmt: skip
        _check_rate_limits(client)


def _check_rate_limits(client: TestClient) -> None:
    for _ in range(3):
        ok(client.get(f"{V1}/datasets"))
    resp = client.get(f"{V1}/datasets")
    assert error_code(resp, 429) == "rate_limited" and int(resp.headers["Retry-After"]) >= 1
    ok(client.get(f"{V1}/health/ready"))  # platform health checks are never throttled
    ok(client.post(f"{V1}/datasets", json={"name": "a"}), 201)
    assert error_code(client.post(f"{V1}/datasets", json={"name": "b"}), 429) == "rate_limited"


def test_docs_can_be_hidden(tmp_path: Path) -> None:
    with _client(tmp_path, docs_enabled=False) as client:
        _check_hidden_docs(client)


def _check_hidden_docs(client: TestClient) -> None:
    assert client.get(f"{V1}/docs").status_code == 404
    assert client.get(f"{V1}/openapi.json").status_code == 404
    ok(client.get(f"{V1}/health"))


def test_production_resource_limits_are_refused_not_shortened(tmp_path: Path) -> None:
    with _client(tmp_path, max_solver_time_s=60, max_training_episodes=40) as client:
        _check_limits(client)


def _check_limits(client: TestClient) -> None:
    assert ok(client.get(f"{V1}/auth/session"))["max_solver_time_s"] == 60
    config = ok(client.get(f"{V1}/data-generation/profiles"))["normal"]
    config["demand"]["n_visits"] = 6
    ds = ok(
        client.post(f"{V1}/data-generation", json={"name": "s", "config": config, "seed": 3}), 201
    )
    body = {"dataset_id": ds["dataset"]["id"], "method": "BAP", "parameters": {"time_limit_s": 61}}
    resp = client.post(f"{V1}/optimizations", json=body)
    assert error_code(resp, 422) == "business_rule_violation"
    assert "MAX_SOLVER_TIME_S" in resp.json()["error"]["message"]
    assert ok(client.get(f"{V1}/optimizations"))["total"] == 0  # nothing started
    body["parameters"] = {"time_limit_s": 5, "deterministic": True}
    run = ok(client.post(f"{V1}/optimizations", json=body), 201)
    assert run["solver_status"] in {"OPTIMAL", "FEASIBLE", "TIME_LIMIT"} and run["runtime_s"] > 0
    resp = client.post(f"{V1}/predictions/models/train", json={"episodes": 41})
    assert error_code(resp, 422) == "business_rule_violation"
    assert "MAX_TRAINING_EPISODES" in resp.json()["error"]["message"]
