"""Simulation API: run, persist, query, reproducibility, isolation (SQLite + PostgreSQL)."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from tests.integration.helpers import V1, error_code, generate, manual_dataset, ok, seed_terminal

pytestmark = pytest.mark.integration


def _run(api: TestClient, dataset_id: int, **body) -> dict:
    return ok(api.post(f"{V1}/simulations", json={"dataset_id": dataset_id, **body}), 201)


def test_run_is_verified_and_stores_events_and_kpis(api: TestClient) -> None:
    ds = generate(api, "normal", "normal", 7)["dataset"]["id"]
    run = _run(api, ds, strategy="FIFO", seed=7)
    assert run["status"] == "COMPLETED", run["error_message"]
    assert run["model_version"].startswith("terminal-des/")
    assert run["summary"]["verification"]["passed"] is True
    assert run["summary"]["visits_completed"] == 30
    assert run["configuration"]["strategy"] == "FIFO" and run["random_seed"] == 7
    kpis = {k["metric"]: k for k in run["kpis"]}
    assert kpis["vessels_completed"]["value"] == 30
    assert kpis["throughput_moves"]["value"] > 0
    assert kpis["avg_waiting_time_h"]["unit"] == "h"
    assert 0 <= kpis["berth_occupancy_rate_pct"]["value"] <= 100
    assert kpis["crane_utilization_pct"]["details"]["time_basis"] == "available"

    events = ok(api.get(f"{V1}/simulations/{run['id']}/events", params={"limit": 500}))
    assert events["total"] == run["summary"]["events"]
    seqs = [e["seq"] for e in events["items"]]
    assert seqs == sorted(seqs) and events["items"][0]["event_type"] in {
        "GATE_OUT",
        "VESSEL_ARRIVAL",
        "CRANE_DOWN",
        "GATE_IN",
    }
    arrivals = ok(
        api.get(f"{V1}/simulations/{run['id']}/events", params={"event_type": "VESSEL_ARRIVAL"})
    )
    assert arrivals["total"] == 30
    one = ok(api.get(f"{V1}/simulations/{run['id']}/events", params={"visit_code": "VIS-0001"}))
    # gate events of the visit's cargo may follow the departure (yard dwell)
    types = [e["event_type"] for e in one["items"] if not e["event_type"].startswith("GATE")]
    assert types[0] == "VESSEL_ARRIVAL" and types[-1] == "VESSEL_DEPARTURE"
    assert one["items"][0]["sim_time"].endswith("Z")  # simulated instant, UTC


def test_same_seed_same_kpis_different_strategy_same_arrivals(api: TestClient) -> None:
    ds = generate(api, "peak", "peak", 3)["dataset"]["id"]
    a = _run(api, ds, strategy="FIFO", seed=11)
    b = _run(api, ds, strategy="FIFO", seed=11)
    assert [(k["metric"], k["value"]) for k in a["kpis"]] == [
        (k["metric"], k["value"]) for k in b["kpis"]
    ]
    c = _run(api, ds, strategy="PRIORITY", seed=11)
    assert c["status"] == "COMPLETED"
    arrivals = lambda r: [(e["visit_code"], e["sim_hours"]) for e in ok(api.get(  # noqa: E731
        f"{V1}/simulations/{r['id']}/events", params={"event_type": "VESSEL_ARRIVAL", "limit": 100}))["items"]]  # fmt: skip
    assert sorted(arrivals(a)) == sorted(arrivals(c))  # common random numbers


def test_simulation_never_modifies_the_dataset(api: TestClient) -> None:
    ds = generate(api, "base", "disruption", 5)["dataset"]["id"]
    ok(api.patch(f"{V1}/datasets/{ds}", json={"is_baseline": True}))  # locked baseline is usable
    before = ok(api.get(f"{V1}/datasets/{ds}"))
    run = _run(api, ds, parameters={"failure_mtbf_h": 50.0})
    assert run["status"] == "COMPLETED"
    after = ok(api.get(f"{V1}/datasets/{ds}"))
    assert after["counts"] == before["counts"]
    assert after["updated_at"] == before["updated_at"]
    assert after["modified_after_generation"] is False


def test_parameters_are_validated(api: TestClient) -> None:
    ds = generate(api)["dataset"]["id"]
    resp = api.post(
        f"{V1}/simulations",
        json={
            "dataset_id": ds,
            "parameters": {"min_cranes_per_vessel": 5, "max_cranes_per_vessel": 2},
        },
    )
    assert error_code(resp, 422) == "business_rule_violation"
    resp = api.post(f"{V1}/simulations", json={"dataset_id": ds, "parameters": {"warp_speed": 9}})
    assert error_code(resp, 422) == "validation_error"
    assert error_code(api.post(f"{V1}/simulations", json={"dataset_id": 9999}), 404) == "not_found"


def test_unsimulatable_dataset_is_rejected_without_a_run(api: TestClient) -> None:
    ds = manual_dataset(api)
    seed_terminal(api, ds)  # one berth 300 m / 13 m; vessel "V2" is 295 m -> fits nothing
    big = ok(api.get(f"{V1}/vessels", params={"dataset_id": ds, "q": "big"}))["items"][0]
    ok(
        api.post(
            f"{V1}/vessel-visits",
            json={
                "dataset_id": ds,
                "vessel_id": big["id"],
                "visit_code": "BIG",
                "eta": "2026-03-01T06:00:00Z",
            },
        ),
        201,
    )
    resp = api.post(f"{V1}/simulations", json={"dataset_id": ds})
    assert error_code(resp, 422) == "business_rule_violation"
    assert "fit no available berth" in resp.json()["error"]["message"]
    assert ok(api.get(f"{V1}/simulations", params={"dataset_id": ds}))["total"] == 0


def test_manual_dataset_simulation(api: TestClient) -> None:
    ds = manual_dataset(api)
    seed_terminal(api, ds)  # two SCHEDULED visits of a 200 m vessel, 2 cranes, 500-slot yard
    run = _run(api, ds, seed=1, parameters={"productivity_noise_cv": 0.0})
    assert run["status"] == "COMPLETED", run["summary"]
    kpis = {k["metric"]: k["value"] for k in run["kpis"]}
    assert kpis["vessels_completed"] == 2 and kpis["throughput_moves"] == 400


def test_list_filter_and_delete_runs(api: TestClient) -> None:
    ds = generate(api)["dataset"]["id"]
    first = _run(api, ds, strategy="FIFO")
    _run(api, ds, strategy="PRIORITY")
    listing = ok(api.get(f"{V1}/simulations", params={"dataset_id": ds, "strategy": "PRIORITY"}))
    assert listing["total"] == 1
    assert len(ok(api.get(f"{V1}/simulations/{first['id']}/kpis"))) == len(first["kpis"])
    assert api.delete(f"{V1}/simulations/{first['id']}").status_code == 204
    assert api.get(f"{V1}/simulations/{first['id']}").status_code == 404
    assert api.get(f"{V1}/simulations/{first['id']}/events").status_code == 404


def test_deleting_a_dataset_deletes_its_runs(api: TestClient) -> None:
    ds = generate(api)["dataset"]["id"]
    run = _run(api, ds)
    assert api.delete(f"{V1}/datasets/{ds}").status_code == 204
    assert api.get(f"{V1}/simulations/{run['id']}").status_code == 404


def test_run_timeseries(api: TestClient) -> None:
    ds = generate(api, "ts", "normal", 3)["dataset"]["id"]
    run = _run(api, ds, seed=3)
    body = ok(api.get(f"{V1}/simulations/{run['id']}/timeseries", params={"bucket_h": 24}))
    kpis = {k["metric"]: k["value"] for k in run["kpis"]}
    assert sum(r["moves"] for r in body["rows"]) == kpis["throughput_moves"]
    assert sum(r["arrivals"] for r in body["rows"]) == 30
    assert body["rows"][-1]["yard_occupancy_end"] == run["summary"]["yard"]["final"]
    assert error_code(
        api.get(f"{V1}/simulations/{run['id']}/timeseries", params={"bucket_h": 0}), 422
    )
