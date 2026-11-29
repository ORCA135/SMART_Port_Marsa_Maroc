"""Small helpers for API integration tests."""

from __future__ import annotations

from typing import Any

from fastapi.testclient import TestClient

V1 = "/api/v1"


def ok(resp, status: int = 200) -> Any:
    assert resp.status_code == status, resp.text
    return resp.json() if resp.content else None


def error_code(resp, status: int) -> str:
    assert resp.status_code == status, resp.text
    return resp.json()["error"]["code"]


def generate(api: TestClient, name: str = "ds", profile: str = "normal", seed: int = 7) -> dict:
    body = ok(
        api.post(f"{V1}/data-generation", json={"name": name, "profile": profile, "seed": seed}),
        201,
    )
    return body


def manual_dataset(api: TestClient, name: str = "manual") -> int:
    return ok(api.post(f"{V1}/datasets", json={"name": name}), 201)["id"]


def create(api: TestClient, path: str, payload: dict, status: int = 201) -> dict:
    return ok(api.post(f"{V1}/{path}", json=payload), status)


def seed_terminal(api: TestClient, ds: int) -> dict[str, int]:
    """Minimal manual terminal: one berth, two cranes, one yard zone, two vessels."""
    ids = {
        "berth": create(api, "berths", {"dataset_id": ds, "code": "B1", "name": "Berth 1",
                                         "length_m": 300, "depth_m": 13, "position_m": 0})["id"],
        "crane1": create(api, "cranes", {"dataset_id": ds, "code": "QC1", "name": "Crane 1",
                                          "productivity_moves_per_hour": 25})["id"],
        "crane2": create(api, "cranes", {"dataset_id": ds, "code": "QC2", "name": "Crane 2",
                                          "productivity_moves_per_hour": 28})["id"],
        "zone": create(api, "yard-zones", {"dataset_id": ds, "code": "Y1", "name": "Yard 1",
                                            "capacity": 500, "initial_occupancy": 100})["id"],
        "small": create(api, "vessels", {"dataset_id": ds, "code": "V1", "name": "SYN Small",
                                          "length_m": 200, "beam_m": 30, "draft_m": 10})["id"],
        "big": create(api, "vessels", {"dataset_id": ds, "code": "V2", "name": "SYN Big",
                                        "length_m": 295, "beam_m": 40, "draft_m": 12})["id"],
    }  # fmt: skip
    ids["visit"] = create(
        api,
        "vessel-visits",
        {"dataset_id": ds, "vessel_id": ids["small"], "visit_code": "VIS1",
         "eta": "2026-03-01T08:00:00Z", "import_moves": 200, "export_moves": 100},
    )["id"]  # fmt: skip
    ids["visit2"] = create(
        api,
        "vessel-visits",
        {"dataset_id": ds, "vessel_id": ids["small"], "visit_code": "VIS2",
         "eta": "2026-03-01T10:00:00Z", "import_moves": 50, "export_moves": 50},
    )["id"]  # fmt: skip
    return ids
