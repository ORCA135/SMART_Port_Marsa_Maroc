"""Integration tests for /api/v1/health and the error envelope."""

from __future__ import annotations

import pytest
from fastapi import APIRouter
from fastapi.testclient import TestClient

from app.core.config import Settings, TaskMode
from app.main import create_app

pytestmark = pytest.mark.integration


def test_health_reports_database_up_with_real_latency(client: TestClient) -> None:
    resp = client.get("/api/v1/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert body["environment"] == "test"
    db = body["components"]["database"]
    assert db["status"] == "up"
    assert db["latency_ms"] is not None and db["latency_ms"] >= 0
    assert "SYNTHETIC" in body["data_notice"]


def test_task_queue_disabled_in_sync_mode(client: TestClient) -> None:
    body = client.get("/api/v1/health").json()
    assert body["components"]["task_queue"]["status"] == "disabled"


def test_liveness(client: TestClient) -> None:
    resp = client.get("/api/v1/health/live")
    assert resp.status_code == 200
    assert resp.json() == {"status": "alive"}


def test_readiness_ok(client: TestClient) -> None:
    assert client.get("/api/v1/health/ready").status_code == 200


def test_request_id_is_echoed(client: TestClient) -> None:
    resp = client.get("/api/v1/health/live", headers={"X-Request-ID": "abc-123"})
    assert resp.headers["X-Request-ID"] == "abc-123"


def test_readiness_503_when_database_unreachable(test_settings: Settings) -> None:
    # Port 1 on localhost: connection refused immediately -> real failure path.
    settings = test_settings.model_copy(
        update={"database_url": "postgresql+psycopg://u:p@127.0.0.1:1/none"}
    )
    with TestClient(create_app(settings)) as c:
        ready = c.get("/api/v1/health/ready")
        assert ready.status_code == 503
        body = ready.json()
        assert body["status"] == "down"
        assert body["components"]["database"]["status"] == "down"
        # Credentials from the URL must never appear in the response.
        assert "u:p@" not in ready.text
        # The full report endpoint stays 200 so the dashboard can render it.
        assert c.get("/api/v1/health").status_code == 200


def test_redis_unreachable_reports_degraded(test_settings: Settings) -> None:
    settings = test_settings.model_copy(
        update={"task_mode": TaskMode.CELERY, "redis_url": "redis://127.0.0.1:1/0"}
    )
    with TestClient(create_app(settings)) as c:
        body = c.get("/api/v1/health").json()
        assert body["components"]["task_queue"]["status"] == "down"
        assert body["status"] == "degraded"
        # Readiness only depends on the database.
        assert c.get("/api/v1/health/ready").status_code == 200


def test_reserved_celery_mode_warns_that_jobs_run_in_process(
    test_settings: Settings, caplog: pytest.LogCaptureFixture
) -> None:
    settings = test_settings.model_copy(
        update={"task_mode": TaskMode.CELERY, "redis_url": "redis://127.0.0.1:1/0"}
    )
    with caplog.at_level("WARNING"), TestClient(create_app(settings)):
        pass
    assert any("no Celery worker is implemented" in r.getMessage() for r in caplog.records)


def test_unknown_route_uses_error_envelope(client: TestClient) -> None:
    resp = client.get("/api/v1/does-not-exist")
    assert resp.status_code == 404
    err = resp.json()["error"]
    assert err["code"] == "not_found"
    assert err["request_id"]


def test_unhandled_exception_hides_internals(test_settings: Settings) -> None:
    app = create_app(test_settings)
    boom = APIRouter()

    @boom.get("/boom")
    def _boom() -> None:
        raise RuntimeError("secret-internal-detail")

    app.include_router(boom, prefix="/api/v1")
    with TestClient(app, raise_server_exceptions=False) as c:
        resp = c.get("/api/v1/boom")
    assert resp.status_code == 500
    assert resp.json()["error"]["code"] == "internal_error"
    assert "secret-internal-detail" not in resp.text
    assert "Traceback" not in resp.text


def test_openapi_is_versioned(client: TestClient) -> None:
    resp = client.get("/api/v1/openapi.json")
    assert resp.status_code == 200
    assert "/api/v1/health" in resp.json()["paths"]
