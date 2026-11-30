"""Stateless (serverless) mode: model files and Digital Twin sessions live in the database.

Each test uses TWO independent application instances on the same database, the way two
Vercel Function invocations may land on different instances: state written through one must
be visible through the other, and nothing may depend on the local filesystem.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, func, select

from app.core.config import ModelStorage, Settings, TwinSessionStore
from app.main import create_app
from app.models import MLArtifact, MLModel, TwinPlaybackSession
from tests.integration.helpers import V1, generate, ok
from tests.integration.test_predictions_api import FEATURES

pytestmark = pytest.mark.integration


@pytest.fixture
def stateless(backend: Settings, tmp_path: Path) -> Settings:
    return backend.model_copy(
        update={
            "model_storage": ModelStorage.DATABASE,
            "twin_session_store": TwinSessionStore.DATABASE,
            "models_dir": str(tmp_path / "must-not-be-created"),
        }
    )


@pytest.fixture
def two_instances(stateless: Settings) -> Iterator[tuple[TestClient, TestClient]]:
    with TestClient(create_app(stateless)) as a, TestClient(create_app(stateless)) as b:
        yield a, b


def test_models_trained_on_one_instance_predict_on_another(
    stateless: Settings, two_instances: tuple[TestClient, TestClient]
) -> None:
    a, b = two_instances
    trained = ok(a.post(f"{V1}/predictions/models/train", json={"episodes": 12}), 201)
    assert len(trained["models"]) == 10
    assert not Path(stateless.models_dir).exists()  # nothing written outside the database

    engine = create_engine(stateless.database_url)
    try:
        with engine.connect() as conn:
            run = trained["training_run"]
            paths = set(conn.scalars(select(MLArtifact.path).where(MLArtifact.training_run == run)))
            model_paths = set(
                conn.scalars(select(MLModel.artifact_path).where(MLModel.training_run == run))
            )
            assert model_paths <= paths and f"{run}/report.json" in paths
            sizes = conn.scalars(select(MLArtifact.size_bytes)).all()
            assert all(size > 0 for size in sizes)
    finally:
        engine.dispose()

    body = ok(b.post(f"{V1}/predictions", json={"features": FEATURES}), 201)
    assert body["congestion_risk"] in {"LOW", "MEDIUM", "HIGH"}


def test_twin_sessions_are_shared_between_instances(
    stateless: Settings, two_instances: tuple[TestClient, TestClient]
) -> None:
    a, b = two_instances
    ds = generate(a, "twin-shared", "disruption", 9)["dataset"]["id"]
    rid = ok(a.post(f"{V1}/simulations", json={"dataset_id": ds, "seed": 9}), 201)["id"]

    session = ok(a.post(f"{V1}/digital-twin/sessions", json={"run_id": rid, "speed": 6}), 201)
    sid = session["id"]
    assert ok(b.get(f"{V1}/digital-twin/sessions/{sid}"))["state"]["time_h"] == 0

    sought = ok(b.post(f"{V1}/digital-twin/sessions/{sid}/control",
                       json={"action": "seek", "time_h": 48}))  # fmt: skip
    assert sought["state"]["time_h"] == pytest.approx(48)
    assert ok(a.get(f"{V1}/digital-twin/sessions/{sid}"))["state"]["time_h"] == pytest.approx(48)

    playing = ok(a.post(f"{V1}/digital-twin/sessions/{sid}/control", json={"action": "play"}))
    assert playing["playing"] is True
    assert ok(b.get(f"{V1}/digital-twin/sessions/{sid}"))["playing"] is True
    paused = ok(b.post(f"{V1}/digital-twin/sessions/{sid}/control", json={"action": "pause"}))
    assert paused["playing"] is False and paused["state"]["time_h"] >= 48

    # past the end while playing: stopped at the end, for every instance
    ok(a.post(f"{V1}/digital-twin/sessions/{sid}/control",
              json={"action": "seek", "time_h": session["end_h"]}))  # fmt: skip
    ended = ok(b.get(f"{V1}/digital-twin/sessions/{sid}"))
    assert ended["playing"] is False and ended["state"]["time_h"] == pytest.approx(ended["end_h"])

    assert b.delete(f"{V1}/digital-twin/sessions/{sid}").status_code == 204
    assert a.get(f"{V1}/digital-twin/sessions/{sid}").status_code == 404

    engine = create_engine(stateless.database_url)
    try:
        with engine.connect() as conn:
            assert conn.scalar(select(func.count()).select_from(TwinPlaybackSession)) == 0
    finally:
        engine.dispose()
