"""Prediction API: training, registry, feature and simulation-run predictions (SQLite + PG)."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from tests.integration.helpers import V1, error_code, generate, ok

pytestmark = pytest.mark.integration

TRAIN = {"episodes": 12, "base_seed": 500}

FEATURES = {
    "length_m": 220, "draft_m": 10.5, "moves": 900, "import_share": 0.5, "priority": 2,
    "compatible_berths": 2, "desired_cranes": 3, "eta_hour": 14.5, "eta_weekday": 2,
    "arrival_delay_h": 1.2, "queue_length": 2, "queue_moves": 1600,
    "queue_higher_or_equal_priority": 1, "occupied_berths": 3, "free_compatible_berths": 0,
    "closed_berths": 0, "remaining_moves_at_berths": 1800, "cranes_down": 1, "cranes_idle": 0,
    "yard_occupancy_ratio": 0.6, "throughput_moves_24h": 1100, "berth_utilization_24h": 0.9,
    "arrivals_24h": 3, "planned_arrivals_24h": 2, "planned_moves_24h": 1500,
    "planned_maintenance_24h": 1, "vessel_class": "REGIONAL",
}  # fmt: skip


@pytest.fixture
def trained(api: TestClient) -> dict:
    return ok(api.post(f"{V1}/predictions/models/train", json=TRAIN), 201)


def test_prediction_requires_a_trained_model(api: TestClient) -> None:
    resp = api.post(f"{V1}/predictions", json={"features": FEATURES})
    assert error_code(resp, 409) == "conflict"
    assert "train models first" in resp.json()["error"]["message"]


def test_model_lifecycle(api: TestClient, trained: dict) -> None:
    """One training, then: registry, activation, feature prediction, storage, validation."""
    # registry
    assert len(trained["models"]) == 10
    assert "synthetic" in trained["limitations"].lower()
    assert [s["split"] for s in trained["report"]["splits"]] == ["train", "validation", "test"]
    for task in ("WAITING_TIME_H", "CONGESTION_RISK"):
        active = ok(api.get(f"{V1}/predictions/models", params={"task": task, "active": True}))
        assert active["total"] == 1
        model = active["items"][0]
        assert model["selected_on_validation"] is True
        assert {"validation", "test"} <= set(model["metrics"])
        assert model["training_spec"]["fingerprint"] and model["features"]
    assert ok(api.get(f"{V1}/predictions/models"))["total"] == 10

    # prediction from point-in-time features, stored with the model version
    body = ok(api.post(f"{V1}/predictions", json={"features": FEATURES}), 201)
    assert body["waiting_time_h"] >= 0
    assert body["congestion_risk"] in {"LOW", "MEDIUM", "HIGH"}
    assert sum(body["risk_probabilities"].values()) == pytest.approx(1.0, abs=1e-3)
    assert "not been validated" in body["limitations"]
    stored = ok(
        api.get(f"{V1}/predictions", params={"model_version": body["waiting_model"]["version"]})
    )
    assert stored["total"] == 1 and stored["items"][0]["target"] == "WAITING_TIME_H"
    assert stored["items"][0]["features"]["queue_length"] == 2

    # input validation
    for bad in ({**FEATURES, "length_m": -10}, {**FEATURES, "vessel_class": "SPACESHIP"},
                {**FEATURES, "secret_label": 3}, {k: v for k, v in FEATURES.items() if k != "moves"}):  # fmt: skip
        assert (
            error_code(api.post(f"{V1}/predictions", json={"features": bad}), 422)
            == "validation_error"
        )
    wait_model = ok(
        api.get(f"{V1}/predictions/models", params={"task": "WAITING_TIME_H", "active": True})
    )["items"][0]
    wrong = api.post(
        f"{V1}/predictions", json={"features": FEATURES, "risk_model_id": wait_model["id"]}
    )
    assert error_code(wrong, 422) == "business_rule_violation"

    # activation switches the model used by default
    other = next(
        m for m in trained["models"] if m["task"] == "WAITING_TIME_H" and not m["is_active"]
    )
    ok(api.post(f"{V1}/predictions/models/{other['id']}/activate"))
    active = ok(
        api.get(f"{V1}/predictions/models", params={"task": "WAITING_TIME_H", "active": True})
    )
    assert active["total"] == 1 and active["items"][0]["id"] == other["id"]
    assert (
        ok(api.post(f"{V1}/predictions", json={"features": FEATURES}), 201)["waiting_model"]["id"]
        == other["id"]
    )


def test_predictions_for_a_simulation_run(api: TestClient, trained: dict) -> None:
    ds = generate(api, "sim", "peak", 77)["dataset"]["id"]
    run = ok(api.post(f"{V1}/simulations", json={"dataset_id": ds, "seed": 77}), 201)
    body = ok(api.post(f"{V1}/predictions/simulation-runs/{run['id']}"), 201)
    assert body["dataset_id"] == ds and len(body["items"]) == 42
    assert all(i["simulated_waiting_h"] is not None for i in body["items"])
    agreement = body["agreement_with_simulation"]
    assert agreement["visits_compared"] == 42 and agreement["mae_h"] >= 0
    stored = ok(api.get(f"{V1}/predictions", params={"dataset_id": ds, "limit": 500}))
    assert stored["total"] == 84  # one waiting + one risk prediction per visit
    assert all(p["visit_id"] is not None for p in stored["items"])
    assert error_code(api.post(f"{V1}/predictions/simulation-runs/9999"), 404) == "not_found"

    # the models were trained on FIFO-policy simulations: other policies are flagged
    assert agreement["run_strategy"] == "FIFO"
    assert "out of the training distribution" not in agreement["note"]
    prio = ok(
        api.post(f"{V1}/simulations", json={"dataset_id": ds, "seed": 77, "strategy": "PRIORITY"}),
        201,
    )
    other = ok(api.post(f"{V1}/predictions/simulation-runs/{prio['id']}"), 201)
    assert other["agreement_with_simulation"]["run_strategy"] == "PRIORITY"
    assert "out of the training distribution" in other["agreement_with_simulation"]["note"]


def test_training_request_validation(api: TestClient) -> None:
    resp = api.post(f"{V1}/predictions/models/train", json={"episodes": 3})
    assert error_code(resp, 422) == "validation_error"


def test_too_few_episodes_is_a_clear_422_not_a_server_error(api: TestClient) -> None:
    """Regression (found by the M8 end-to-end test): 8 episodes passed request validation but
    the time-aware split then failed inside the service with an HTTP 500."""
    r = api.post(f"{V1}/predictions/models/train", json={"episodes": 8})
    assert error_code(r, 422) == "business_rule_violation"
    assert "regime cycle" in r.json()["error"]["details"][0]["msg"]
