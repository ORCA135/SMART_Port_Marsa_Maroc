"""Dataset lifecycle and synthetic generation through the API (SQLite + PostgreSQL)."""

from __future__ import annotations

import csv
import io

import pytest
from fastapi.testclient import TestClient

from tests.integration.helpers import V1, error_code, generate, ok

pytestmark = pytest.mark.integration


def test_generate_stores_a_valid_traceable_dataset(api: TestClient) -> None:
    body = generate(api, "normal-7", "normal", 7)
    ds = body["dataset"]
    assert body["validation"]["status"] == "VALID"
    assert ds["kind"] == "SYNTHETIC" and ds["profile"] == "normal"
    assert ds["random_seed"] == 7 and ds["generator_version"].startswith("synthetic-generator/")
    detail = ok(api.get(f"{V1}/datasets/{ds['id']}"))
    assert detail["counts"]["berths"] == 3
    assert detail["counts"]["cranes"] == 6
    assert detail["counts"]["vessel_visits"] == 30
    assert detail["counts"]["berth_assignments"] == 30
    assert detail["config"]["seed"] == 7  # full configuration snapshot is stored
    assert detail["validation_report"]["stats"]["visits"] == 30


def test_persisted_dataset_revalidates_identically(api: TestClient) -> None:
    ds = generate(api, "disruption", "disruption", 3)["dataset"]["id"]
    detail = ok(api.post(f"{V1}/datasets/{ds}/validate"))
    assert detail["validation_status"] == "VALID"
    assert detail["validation_report"]["error_count"] == 0


def test_same_seed_reproduces_identical_rows(api: TestClient) -> None:
    a = generate(api, "a", "normal", 11)["dataset"]["id"]
    b = generate(api, "b", "normal", 11)["dataset"]["id"]

    def visits(ds: int) -> list[dict]:
        text = api.get(f"{V1}/datasets/{ds}/export/vessel-visits.csv").text
        drop = {"id", "dataset_id", "vessel_id", "created_at", "updated_at"}
        return [
            {k: v for k, v in r.items() if k not in drop} for r in csv.DictReader(io.StringIO(text))
        ]

    assert visits(a) == visits(b)


def test_preview_stores_nothing(api: TestClient) -> None:
    body = ok(api.post(f"{V1}/data-generation/preview", json={"name": "x", "profile": "peak"}))
    assert body["validation"]["stats"]["visits"] == 42
    assert ok(api.get(f"{V1}/datasets"))["total"] == 0


def test_invalid_generation_is_rejected_and_not_stored(api: TestClient) -> None:
    profiles = ok(api.get(f"{V1}/data-generation/profiles"))
    config = profiles["normal"]
    config["yard"]["zones"] = [{"code": "Y1", "name": "Tiny yard", "capacity": 300}]
    resp = api.post(f"{V1}/data-generation", json={"name": "tiny", "config": config})
    assert error_code(resp, 422) == "dataset_invalid"
    assert any(d["code"] == "yard_capacity_exceeded" for d in resp.json()["error"]["details"])
    assert ok(api.get(f"{V1}/datasets"))["total"] == 0


def test_custom_config_is_labelled_custom(api: TestClient) -> None:
    config = ok(api.get(f"{V1}/data-generation/profiles"))["normal"]
    config["demand"]["n_visits"] = 10
    body = ok(
        api.post(f"{V1}/data-generation", json={"name": "c", "config": config, "seed": 5}), 201
    )
    assert body["dataset"]["profile"] == "custom"
    assert body["dataset"]["random_seed"] == 5
    assert body["validation"]["stats"]["visits"] == 10


def test_invalid_config_is_a_validation_error(api: TestClient) -> None:
    config = ok(api.get(f"{V1}/data-generation/profiles"))["normal"]
    config["cranes"]["count"] = 0
    resp = api.post(f"{V1}/data-generation", json={"name": "bad", "config": config})
    assert error_code(resp, 422) == "validation_error"


def test_duplicate_dataset_name_conflicts(api: TestClient) -> None:
    generate(api, "dup")
    resp = api.post(f"{V1}/data-generation", json={"name": "dup"})
    assert error_code(resp, 409) == "conflict"


def test_baseline_is_locked_and_protected(api: TestClient) -> None:
    ds = generate(api, "baseline")["dataset"]["id"]
    detail = ok(api.patch(f"{V1}/datasets/{ds}", json={"is_baseline": True}))
    assert detail["is_baseline"] and detail["is_locked"]

    vessel = ok(api.get(f"{V1}/vessels", params={"dataset_id": ds, "limit": 1}))["items"][0]
    assert (
        error_code(api.patch(f"{V1}/vessels/{vessel['id']}", json={"name": "X"}), 409)
        == "dataset_locked"
    )
    assert error_code(api.delete(f"{V1}/vessels/{vessel['id']}"), 409) == "dataset_locked"
    assert error_code(api.delete(f"{V1}/datasets/{ds}"), 409) == "dataset_locked"
    assert (
        error_code(api.patch(f"{V1}/datasets/{ds}", json={"is_locked": False}), 409) == "conflict"
    )
    # metadata stays editable
    assert ok(api.patch(f"{V1}/datasets/{ds}", json={"description": "reference"}))["description"]
    # explicit two-step release
    ok(api.patch(f"{V1}/datasets/{ds}", json={"is_baseline": False}))
    assert ok(api.patch(f"{V1}/datasets/{ds}", json={"is_locked": False}))["is_locked"] is False


def test_edit_marks_synthetic_dataset_as_modified(api: TestClient) -> None:
    ds = generate(api, "edit")["dataset"]["id"]
    crane = ok(api.get(f"{V1}/cranes", params={"dataset_id": ds, "limit": 1}))["items"][0]
    ok(api.patch(f"{V1}/cranes/{crane['id']}", json={"name": "Renamed crane"}))
    detail = ok(api.get(f"{V1}/datasets/{ds}"))
    assert detail["modified_after_generation"] is True
    assert detail["validation_status"] == "NOT_VALIDATED"


def test_delete_dataset_cascades(api: TestClient) -> None:
    ds = generate(api, "gone")["dataset"]["id"]
    keep = generate(api, "kept", seed=8)["dataset"]["id"]
    assert api.delete(f"{V1}/datasets/{ds}").status_code == 204
    assert api.get(f"{V1}/datasets/{ds}").status_code == 404
    for path in (
        "vessels",
        "vessel-visits",
        "berth-assignments",
        "crane-assignments",
        "yard-events",
    ):
        assert ok(api.get(f"{V1}/{path}", params={"dataset_id": ds}))["total"] == 0
    assert ok(api.get(f"{V1}/vessel-visits", params={"dataset_id": keep}))["total"] == 30


def test_dataset_listing_filters_and_sorting(api: TestClient) -> None:
    generate(api, "n1", "normal", 1)
    ok(api.post(f"{V1}/datasets", json={"name": "m1"}), 201)
    synthetic = ok(api.get(f"{V1}/datasets", params={"kind": "SYNTHETIC"}))
    assert synthetic["total"] == 1 and synthetic["items"][0]["name"] == "n1"
    by_name = ok(api.get(f"{V1}/datasets", params={"sort": "name"}))
    assert [d["name"] for d in by_name["items"]] == ["m1", "n1"]
