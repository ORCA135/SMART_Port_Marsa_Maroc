"""FRONTEND_DIST: the API process also serves the built interface (Tkinter launcher mode)."""

from __future__ import annotations

from collections.abc import Iterator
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


@pytest.fixture
def dist(tmp_path: Path) -> Path:
    root = tmp_path / "dist"
    (root / "assets").mkdir(parents=True)
    (root / "index.html").write_text("<!doctype html><title>Smart Port</title>", encoding="utf-8")
    (root / "assets" / "index-abc.js").write_text("console.log(1)", encoding="utf-8")
    (root / "favicon.svg").write_text("<svg/>", encoding="utf-8")
    (tmp_path / "secret.txt").write_text("outside the build", encoding="utf-8")
    return root


def _client(tmp_path: Path, frontend_dist: str | None) -> TestClient:
    settings = Settings(
        _env_file=None,
        app_env=Environment.TEST,
        database_url=f"sqlite:///{(tmp_path / 'f.db').as_posix()}",
        models_dir=str(tmp_path / "models"),
        task_mode=TaskMode.SYNC,
        log_level="WARNING",
        frontend_dist=frontend_dist,
    )
    engine = create_engine(settings.database_url)
    Base.metadata.create_all(engine)
    engine.dispose()
    return TestClient(create_app(settings))


@pytest.fixture
def served(tmp_path: Path, dist: Path) -> Iterator[TestClient]:
    with _client(tmp_path, str(dist)) as client:
        yield client


def test_interface_and_api_share_one_address(served: TestClient) -> None:
    home = served.get("/")
    assert home.status_code == 200 and "Smart Port" in home.text
    # React Router deep links get the app, not a 404
    assert "Smart Port" in served.get("/digital-twin").text
    assert served.get("/assets/index-abc.js").text == "console.log(1)"
    assert served.get("/favicon.svg").text == "<svg/>"
    # the API is untouched and keeps its JSON errors
    assert ok(served.get(f"{V1}/health"))["status"] in {"ok", "degraded"}
    assert error_code(served.get(f"{V1}/no-such-endpoint"), 404) == "not_found"
    assert served.get("/api").status_code == 404


def test_paths_cannot_leave_the_build_folder(served: TestClient) -> None:
    for path in ("/../secret.txt", "/assets/../../secret.txt", "/%2e%2e/secret.txt"):
        resp = served.get(path)
        assert "outside the build" not in resp.text


def test_off_by_default_and_tolerates_a_missing_build(tmp_path: Path) -> None:
    with _client(tmp_path, None) as client:
        assert client.get("/").status_code == 404
    with _client(tmp_path, str(tmp_path / "not-built")) as client:
        assert client.get("/").status_code == 404  # warning logged, API still starts
        ok(client.get(f"{V1}/health"))
