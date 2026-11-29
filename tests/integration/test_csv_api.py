"""CSV export / import round trip (SQLite + PostgreSQL)."""

from __future__ import annotations

import csv
import io

import pytest
from fastapi.testclient import TestClient

from tests.integration.helpers import V1, error_code, generate, manual_dataset, ok

pytestmark = pytest.mark.integration

CORE_VISIT_FIELDS = ["visit_code", "vessel_code", "status", "eta", "ata", "berthing_time",
                     "handling_start", "handling_end", "departure_time", "import_moves", "export_moves"]  # fmt: skip


def _rows(text: str) -> list[dict[str, str]]:
    return list(csv.DictReader(io.StringIO(text)))


def _post_csv(api: TestClient, ds: int, entity: str, content: str):
    return api.post(
        f"{V1}/datasets/{ds}/import/{entity}",
        content=content.encode(),
        headers={"Content-Type": "text/csv"},
    )


def test_every_entity_exports(api: TestClient) -> None:
    ds = generate(api)["dataset"]["id"]
    for entity in ("berths", "cranes", "yard-zones", "vessels", "vessel-visits",
                   "berth-assignments", "crane-assignments", "maintenance-events", "yard-events"):  # fmt: skip
        resp = api.get(f"{V1}/datasets/{ds}/export/{entity}.csv")
        assert resp.status_code == 200 and resp.headers["content-type"].startswith("text/csv")
        assert len(_rows(resp.text)) > 0, entity
    assert api.get(f"{V1}/datasets/{ds}/export/secrets.csv").status_code == 422


def test_export_import_round_trip(api: TestClient) -> None:
    src = generate(api)["dataset"]["id"]
    vessels_csv = api.get(f"{V1}/datasets/{src}/export/vessels.csv").text
    visits_csv = api.get(f"{V1}/datasets/{src}/export/vessel-visits.csv").text

    dst = manual_dataset(api, "copy")
    res = ok(_post_csv(api, dst, "vessels", vessels_csv))
    assert res["inserted"] == 30 and "id" in res["ignored_columns"]
    assert ok(_post_csv(api, dst, "vessel-visits", visits_csv))["inserted"] == 30

    again = _rows(api.get(f"{V1}/datasets/{dst}/export/vessel-visits.csv").text)
    original = _rows(visits_csv)
    project = lambda rows: [{k: r[k] for k in CORE_VISIT_FIELDS} for r in rows]  # noqa: E731
    assert sorted(project(again), key=lambda r: r["visit_code"]) == sorted(
        project(original), key=lambda r: r["visit_code"]
    )
    detail = ok(api.get(f"{V1}/datasets/{dst}"))
    assert detail["kind"] == "MANUAL" and detail["counts"]["vessel_visits"] == 30


def test_invalid_rows_reject_the_whole_file(api: TestClient) -> None:
    ds = manual_dataset(api)
    content = (
        "code,name,length_m,beam_m,draft_m\n"
        "V1,SYN One,200,30,10\n"
        "V2,SYN Two,-3,30,10\n"  # invalid length (line 3)
        "V1,SYN Dup,150,25,8\n"  # duplicate code (line 4)
    )
    resp = _post_csv(api, ds, "vessels", content)
    assert error_code(resp, 422) == "business_rule_violation"
    lines = sorted({d["line"] for d in resp.json()["error"]["details"]})
    assert lines == [3, 4]
    assert ok(api.get(f"{V1}/vessels", params={"dataset_id": ds}))["total"] == 0


def test_import_into_locked_dataset_is_refused(api: TestClient) -> None:
    ds = manual_dataset(api)
    ok(api.patch(f"{V1}/datasets/{ds}", json={"is_locked": True}))
    resp = _post_csv(api, ds, "vessels", "code,name,length_m,beam_m,draft_m\nV1,A,100,20,7\n")
    assert error_code(resp, 409) == "dataset_locked"


def test_unsupported_import_entity(api: TestClient) -> None:
    ds = manual_dataset(api)
    assert _post_csv(api, ds, "yard-events", "a,b\n1,2\n").status_code == 422
