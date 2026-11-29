"""Optimisation API: methods, statuses, persistence, infeasibility (SQLite + PostgreSQL)."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from tests.integration.helpers import V1, error_code, ok

pytestmark = pytest.mark.integration

FAST = {"deterministic": True, "time_limit_s": 3}


def _small_dataset(api: TestClient, name: str = "small", n: int = 8, seed: int = 4) -> int:
    config = ok(api.get(f"{V1}/data-generation/profiles"))["disruption"]
    config["demand"]["n_visits"] = n
    body = ok(
        api.post(f"{V1}/data-generation", json={"name": name, "config": config, "seed": seed}), 201
    )
    return body["dataset"]["id"]


def _run(api: TestClient, ds: int, method: str, **params) -> dict:
    body = {"dataset_id": ds, "method": method, "parameters": {**FAST, **params}}
    return ok(api.post(f"{V1}/optimizations", json=body), 201)


@pytest.mark.parametrize("method", ["FIFO", "PRIORITY", "BAP", "BAP_QCAP", "INTEGRATED"])
def test_every_method_returns_a_verified_plan(api: TestClient, method: str) -> None:
    ds = _small_dataset(api)
    run = _run(api, ds, method)
    assert run["status"] == "COMPLETED", run["error_message"]
    assert run["method"] == method
    result = run["result"]
    assert result["feasibility"]["passed"] is True
    assert len(result["plan"]) == 8
    allowed = (
        {"FEASIBLE"} if method in ("FIFO", "PRIORITY", "BAP_QCAP") else {"OPTIMAL", "TIME_LIMIT"}
    )
    if method == "BAP_QCAP":
        allowed |= {"TIME_LIMIT"}
    assert run["solver_status"] in allowed
    kpis = {k["metric"]: k["value"] for k in run["kpis"]}
    assert kpis["objective_z"] == pytest.approx(run["objective_value"])
    assert result["evaluation"]["objective"] == pytest.approx(run["objective_value"])
    assert result["baseline_fifo"]["feasibility"]["passed"] is True
    assert result["comparison"]["fifo_objective"] == pytest.approx(
        result["baseline_fifo"]["objective"]
    )
    if method in ("BAP_QCAP", "INTEGRATED", "FIFO", "PRIORITY"):
        assert result["crane_identities"] is True
        assert all(len(row["cranes"]) == row["n_cranes"] for row in result["plan"])
    else:
        assert result["crane_identities"] is False and result["comparison"]["comparable"] is False
    if method != "FIFO" and method != "PRIORITY":
        assert run["solver"].startswith("OR-Tools CP-SAT")
        assert all(p["status"] in {"OPTIMAL", "FEASIBLE", "TIME_LIMIT"} for p in result["phases"])


def test_integrated_optimum_is_not_worse_than_fifo(api: TestClient) -> None:
    ds = _small_dataset(api, n=6)
    run = _run(api, ds, "INTEGRATED", time_limit_s=60)
    assert run["solver_status"] == "OPTIMAL"
    assert run["result"]["comparison"]["improvement_pct"] >= -1e-6
    assert run["result"]["phases"][0]["gap"] == 0


def test_infeasible_request_is_reported_with_diagnostics(api: TestClient) -> None:
    ds = _small_dataset(api)
    run = _run(api, ds, "INTEGRATED", planning_horizon_h=1.0)
    assert run["status"] == "COMPLETED"  # the run itself worked
    assert run["solver_status"] == "INFEASIBLE"
    assert run["objective_value"] is None and run["kpis"] == []
    assert run["result"]["plan"] == [] and run["result"]["has_solution"] is False
    assert run["result"]["diagnostics"], "infeasibility must be explained"


def test_parameters_are_validated(api: TestClient) -> None:
    ds = _small_dataset(api)
    bad = {"dataset_id": ds, "parameters": {"min_cranes_per_vessel": 4, "max_cranes_per_vessel": 2}}
    assert error_code(api.post(f"{V1}/optimizations", json=bad), 422) == "business_rule_violation"
    zero = {
        "dataset_id": ds,
        "parameters": {"weights": {"alpha": 0, "beta": 0, "gamma": 0, "delta": 0}},
    }
    assert error_code(api.post(f"{V1}/optimizations", json=zero), 422) == "validation_error"
    unknown = {"dataset_id": ds, "parameters": {"magic": 1}}
    assert error_code(api.post(f"{V1}/optimizations", json=unknown), 422) == "validation_error"
    assert error_code(api.post(f"{V1}/optimizations", json={"dataset_id": 999}), 404) == "not_found"


def test_runs_are_listed_filtered_deleted_and_never_touch_the_dataset(api: TestClient) -> None:
    ds = _small_dataset(api)
    before = ok(api.get(f"{V1}/datasets/{ds}"))
    first = _run(api, ds, "FIFO")
    _run(api, ds, "BAP")
    listing = ok(api.get(f"{V1}/optimizations", params={"dataset_id": ds, "method": "BAP"}))
    assert listing["total"] == 1 and listing["items"][0]["method"] == "BAP"
    after = ok(api.get(f"{V1}/datasets/{ds}"))
    assert after["counts"] == before["counts"] and after["updated_at"] == before["updated_at"]
    assert len(ok(api.get(f"{V1}/optimizations/{first['id']}/kpis"))) == len(first["kpis"])
    assert api.delete(f"{V1}/optimizations/{first['id']}").status_code == 204
    assert api.get(f"{V1}/optimizations/{first['id']}").status_code == 404
    assert api.delete(f"{V1}/datasets/{ds}").status_code == 204
    assert ok(api.get(f"{V1}/optimizations", params={"dataset_id": ds}))["total"] == 0
