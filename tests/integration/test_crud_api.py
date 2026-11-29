"""CRUD endpoints and business-rule enforcement (SQLite + PostgreSQL).

Covers the specification's constraint tests at the API level: no incompatible berth,
no berth overlap, no unavailable crane assignment, no resource capacity violation,
yard occupancy within capacity.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.exc import IntegrityError

from tests.integration.helpers import V1, create, error_code, manual_dataset, ok, seed_terminal

pytestmark = pytest.mark.integration

T = "2026-03-01T{:02d}:00:00Z".format


def test_full_crud_cycle_for_vessels(api: TestClient) -> None:
    ds = manual_dataset(api)
    v = create(api, "vessels", {"dataset_id": ds, "code": "V9", "name": "SYN Nine",
                                 "length_m": 180, "beam_m": 28, "draft_m": 9, "priority": 2})  # fmt: skip
    assert ok(api.get(f"{V1}/vessels/{v['id']}"))["code"] == "V9"
    patched = ok(api.patch(f"{V1}/vessels/{v['id']}", json={"draft_m": 9.5}))
    assert patched["draft_m"] == 9.5 and patched["length_m"] == 180
    assert api.delete(f"{V1}/vessels/{v['id']}").status_code == 204
    assert error_code(api.get(f"{V1}/vessels/{v['id']}"), 404) == "not_found"


def test_list_pagination_filters_and_sort(api: TestClient) -> None:
    ds = manual_dataset(api)
    for i, length in enumerate([150, 250, 200], start=1):
        create(api, "vessels", {"dataset_id": ds, "code": f"V{i}", "name": f"SYN {i}",
                                "length_m": length, "beam_m": 30, "draft_m": 9,
                                "priority": 1 if i == 2 else 3})  # fmt: skip
    page = ok(api.get(f"{V1}/vessels", params={"dataset_id": ds, "sort": "-length_m", "limit": 2}))
    assert page["total"] == 3 and [v["length_m"] for v in page["items"]] == [250, 200]
    page2 = ok(
        api.get(f"{V1}/vessels", params={"dataset_id": ds, "sort": "-length_m", "offset": 2})
    )
    assert [v["length_m"] for v in page2["items"]] == [150]
    assert ok(api.get(f"{V1}/vessels", params={"dataset_id": ds, "priority": 1}))["total"] == 1
    assert ok(api.get(f"{V1}/vessels", params={"dataset_id": ds, "q": "syn 3"}))["total"] == 1
    resp = api.get(f"{V1}/vessels", params={"sort": "password"})
    assert error_code(resp, 422) == "business_rule_violation"


def test_input_validation_errors(api: TestClient) -> None:
    ds = manual_dataset(api)
    bad_vessel = {
        "dataset_id": ds,
        "code": "V1",
        "name": "X",
        "length_m": -5,
        "beam_m": 1,
        "draft_m": 1,
    }
    assert error_code(api.post(f"{V1}/vessels", json=bad_vessel), 422) == "validation_error"
    ids = seed_terminal(api, ds)
    naive = {
        "dataset_id": ds,
        "vessel_id": ids["small"],
        "visit_code": "N",
        "eta": "2026-03-01T08:00:00",
    }
    assert error_code(api.post(f"{V1}/vessel-visits", json=naive), 422) == "validation_error"
    inconsistent = {"dataset_id": ds, "vessel_id": ids["small"], "visit_code": "I",
                    "eta": T(8), "status": "DEPARTED", "ata": T(8)}  # fmt: skip
    assert error_code(api.post(f"{V1}/vessel-visits", json=inconsistent), 422) == "validation_error"
    over = {"dataset_id": ds, "code": "Y9", "name": "Y", "capacity": 10, "initial_occupancy": 11}
    assert error_code(api.post(f"{V1}/yard-zones", json=over), 422) == "validation_error"


def test_patch_is_revalidated_against_merged_state(api: TestClient) -> None:
    ds = manual_dataset(api)
    ids = seed_terminal(api, ds)
    resp = api.patch(f"{V1}/vessel-visits/{ids['visit']}", json={"status": "BERTHED"})
    assert error_code(resp, 422) == "business_rule_violation"  # BERTHED requires ata/berthing
    ok(api.patch(f"{V1}/vessel-visits/{ids['visit']}",
                 json={"status": "BERTHED", "ata": T(8), "berthing_time": T(9)}))  # fmt: skip
    visit = ok(api.get(f"{V1}/vessel-visits/{ids['visit']}"))
    assert visit["waiting_time_h"] == 1.0 and visit["container_volume"] == 300


def test_cross_dataset_references_are_rejected(api: TestClient) -> None:
    ds1, ds2 = manual_dataset(api, "one"), manual_dataset(api, "two")
    ids = seed_terminal(api, ds1)
    resp = api.post(f"{V1}/vessel-visits", json={"dataset_id": ds2, "vessel_id": ids["small"],
                                                 "visit_code": "X", "eta": T(8)})  # fmt: skip
    assert error_code(resp, 422) == "business_rule_violation"
    assert "does not exist in dataset" in resp.json()["error"]["message"]


def test_berth_assignment_rules(api: TestClient) -> None:
    ds = manual_dataset(api)
    ids = seed_terminal(api, ds)
    big_visit = create(api, "vessel-visits", {"dataset_id": ds, "vessel_id": ids["big"],
                                              "visit_code": "BIG", "eta": T(6)})["id"]  # fmt: skip

    # incompatible: 295 m + 10 m margin > 300 m berth
    resp = api.post(f"{V1}/berth-assignments", json={"dataset_id": ds, "visit_id": big_visit,
                    "berth_id": ids["berth"], "start_time": T(6), "end_time": T(12)})  # fmt: skip
    assert error_code(resp, 422) == "business_rule_violation"
    assert "does not fit" in resp.json()["error"]["message"]

    first = {"dataset_id": ds, "visit_id": ids["visit"], "berth_id": ids["berth"],
             "start_time": T(8), "end_time": T(14)}  # fmt: skip
    create(api, "berth-assignments", first)
    # overlap on the same berth
    resp = api.post(f"{V1}/berth-assignments", json={**first, "visit_id": ids["visit2"],
                                                     "start_time": T(12), "end_time": T(16)})  # fmt: skip
    assert error_code(resp, 422) == "business_rule_violation"
    assert "already occupied" in resp.json()["error"]["message"]
    # touching intervals are allowed ([start, end) semantics)
    create(
        api,
        "berth-assignments",
        {**first, "visit_id": ids["visit2"], "start_time": T(14), "end_time": T(16)},
    )
    # closure window
    resp = api.post(f"{V1}/maintenance-events", json={"dataset_id": ds, "resource_type": "BERTH",
                    "berth_id": ids["berth"], "event_type": "CLOSURE",
                    "start_time": T(9), "end_time": T(10)})  # fmt: skip
    assert error_code(resp, 422) == "business_rule_violation"  # conflicts with an assignment


def test_crane_assignment_rules(api: TestClient) -> None:
    ds = manual_dataset(api)
    ids = seed_terminal(api, ds)
    base = {"dataset_id": ds, "visit_id": ids["visit"], "crane_id": ids["crane1"],
            "start_time": T(8), "end_time": T(12), "moves_handled": 150}  # fmt: skip
    create(api, "crane-assignments", base)
    # same crane, overlapping time
    resp = api.post(f"{V1}/crane-assignments", json={**base, "visit_id": ids["visit2"],
                                                     "start_time": T(10), "end_time": T(13)})  # fmt: skip
    assert "already assigned" in resp.json()["error"]["message"]
    # crane under maintenance
    create(api, "maintenance-events", {"dataset_id": ds, "resource_type": "CRANE",
                                       "crane_id": ids["crane2"], "event_type": "FAILURE",
                                       "start_time": T(13), "end_time": T(15)})  # fmt: skip
    resp = api.post(f"{V1}/crane-assignments", json={**base, "visit_id": ids["visit2"],
                    "crane_id": ids["crane2"], "start_time": T(12), "end_time": T(14)})  # fmt: skip
    assert error_code(resp, 422) == "business_rule_violation"
    assert "FAILURE" in resp.json()["error"]["message"]
    # crane with a non-operational status
    ok(api.patch(f"{V1}/cranes/{ids['crane2']}", json={"status": "OUT_OF_SERVICE"}))
    resp = api.post(f"{V1}/crane-assignments", json={**base, "visit_id": ids["visit2"],
                    "crane_id": ids["crane2"], "start_time": T(16), "end_time": T(18)})  # fmt: skip
    assert "unavailable" in resp.json()["error"]["message"]


def test_max_cranes_per_vessel(api: TestClient) -> None:
    ds = manual_dataset(api)
    ids = seed_terminal(api, ds)
    extra = [create(api, "cranes", {"dataset_id": ds, "code": f"QX{i}", "name": f"X{i}",
                                    "productivity_moves_per_hour": 25})["id"] for i in range(2)]  # fmt: skip
    for crane in (ids["crane1"], ids["crane2"], extra[0]):  # default maximum = 3
        create(api, "crane-assignments", {"dataset_id": ds, "visit_id": ids["visit"], "crane_id": crane,
                                          "start_time": T(8), "end_time": T(12)})  # fmt: skip
    resp = api.post(f"{V1}/crane-assignments", json={"dataset_id": ds, "visit_id": ids["visit"],
                    "crane_id": extra[1], "start_time": T(8), "end_time": T(12)})  # fmt: skip
    assert "more than 3 cranes" in resp.json()["error"]["message"]


def test_yard_capacity_is_enforced(api: TestClient) -> None:
    ds = manual_dataset(api)
    ids = seed_terminal(api, ds)  # zone capacity 500, initial occupancy 100
    event = {"dataset_id": ds, "yard_zone_id": ids["zone"], "event_type": "DISCHARGE",
             "event_time": T(9), "container_count": 400}  # fmt: skip
    create(api, "yard-events", event)  # reaches exactly 500
    resp = api.post(f"{V1}/yard-events", json={**event, "container_count": 1, "event_time": T(10)})
    assert "capacity" in resp.json()["error"]["message"]
    resp = api.post(f"{V1}/yard-events", json={**event, "event_type": "GATE_OUT",
                                               "container_count": 600, "event_time": T(11)})  # fmt: skip
    assert "negative" in resp.json()["error"]["message"]
    # shrinking the zone below the occupancy it reached is rejected too
    resp = api.patch(f"{V1}/yard-zones/{ids['zone']}", json={"capacity": 450})
    assert error_code(resp, 422) == "business_rule_violation"


def test_dimension_changes_cannot_break_existing_assignments(api: TestClient) -> None:
    ds = manual_dataset(api)
    ids = seed_terminal(api, ds)
    create(api, "berth-assignments", {"dataset_id": ds, "visit_id": ids["visit"], "berth_id": ids["berth"],
                                      "start_time": T(8), "end_time": T(14)})  # fmt: skip
    assert api.patch(f"{V1}/vessels/{ids['small']}", json={"length_m": 299}).status_code == 422
    assert api.patch(f"{V1}/berths/{ids['berth']}", json={"depth_m": 10.5}).status_code == 422
    assert api.patch(f"{V1}/berths/{ids['berth']}", json={"name": "Quay A"}).status_code == 200


def test_referenced_rows_cannot_be_deleted(api: TestClient) -> None:
    ds = manual_dataset(api)
    ids = seed_terminal(api, ds)
    assert error_code(api.delete(f"{V1}/vessels/{ids['small']}"), 409) == "conflict"
    assert ok(api.get(f"{V1}/vessels/{ids['small']}"))["id"] == ids["small"]


def test_database_rejects_overlap_even_without_the_service_layer(api: TestClient) -> None:
    """PostgreSQL-only second line of defence: GiST exclusion constraint."""
    if api.backend_name != "postgresql":  # type: ignore[attr-defined]
        pytest.skip("exclusion constraints exist on PostgreSQL only")
    ds = manual_dataset(api)
    ids = seed_terminal(api, ds)
    create(api, "berth-assignments", {"dataset_id": ds, "visit_id": ids["visit"], "berth_id": ids["berth"],
                                      "start_time": T(8), "end_time": T(14)})  # fmt: skip
    engine = create_engine(api.app.state.settings.database_url)
    with (
        pytest.raises(IntegrityError, match="ex_berth_assignments_no_overlap"),
        engine.begin() as conn,
    ):
        conn.execute(
            text(
                "INSERT INTO berth_assignments (dataset_id, visit_id, berth_id, start_time, end_time, "
                "source, created_at, updated_at) VALUES (:d, :v, :b, :s, :e, 'MANUAL', now(), now())"
            ),
            {
                "d": ds,
                "v": ids["visit2"],
                "b": ids["berth"],
                "s": "2026-03-01T10:00:00Z",
                "e": "2026-03-01T12:00:00Z",
            },  # fmt: skip
        )
    engine.dispose()
