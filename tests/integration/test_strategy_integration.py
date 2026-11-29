"""Cross-module integration: optimisation plan -> stochastic simulation -> KPIs / twin / ML."""

from __future__ import annotations

from fastapi.testclient import TestClient

from tests.integration.helpers import V1, error_code, ok

FAST = {"time_limit_s": 5, "slot_minutes": 30}


def _small_dataset(api: TestClient, name: str, n: int = 10, seed: int = 4) -> int:
    config = ok(api.get(f"{V1}/data-generation/profiles"))["normal"]
    config["demand"]["n_visits"] = n
    body = ok(
        api.post(f"{V1}/data-generation", json={"name": name, "config": config, "seed": seed}), 201
    )
    return body["dataset"]["id"]


def _optimize(api: TestClient, ds: int, method: str, **params) -> dict:
    body = {"dataset_id": ds, "method": method, "parameters": {**FAST, **params}}
    return ok(api.post(f"{V1}/optimizations", json=body), 201)


def _simulate(api: TestClient, ds: int, **body) -> dict:
    return ok(api.post(f"{V1}/simulations", json={"dataset_id": ds, **body}), 201)


def test_optimized_plan_runs_in_the_simulation_with_common_seeds(api: TestClient) -> None:
    ds = _small_dataset(api, "integration")
    opt = _optimize(api, ds, "INTEGRATED")
    assert opt["result"]["has_solution"]
    params = {"failure_mtbf_h": 80}
    fifo = _simulate(api, ds, strategy="FIFO", seed=5, parameters=params)
    planned = _simulate(
        api, ds, strategy="OPTIMIZED", seed=5, optimization_run_id=opt["id"], parameters=params
    )
    assert planned["status"] == "COMPLETED", planned["error_message"]
    assert planned["strategy"] == "OPTIMIZED"
    checks = {c["name"]: c for c in planned["summary"]["verification"]["checks"]}
    assert checks["plan_followed"]["passed"]
    assert planned["configuration"]["plan_source"].startswith(f"optimization_run:{opt['id']}")
    assert len(planned["configuration"]["plan"]) == 10
    # same seed -> same disturbances; both runs are complete and comparable
    kpi = {k["metric"]: k["value"] for k in planned["kpis"]}
    kfifo = {k["metric"]: k["value"] for k in fifo["kpis"]}
    assert kpi["vessels_completed"] == kfifo["vessels_completed"] == 10
    assert kpi["throughput_moves"] == kfifo["throughput_moves"]

    # downstream modules accept the OPTIMIZED run
    ts = ok(api.get(f"{V1}/simulations/{planned['id']}/timeseries"))
    assert sum(r["moves"] for r in ts["rows"]) == kpi["throughput_moves"]
    state = ok(api.get(f"{V1}/digital-twin/state", params={"run_id": planned["id"], "time_h": 1e6}))
    assert state["summary"]["vessels_departed"] == 10


def test_optimized_strategy_rejects_unusable_plans(api: TestClient) -> None:
    ds = _small_dataset(api, "a")
    other = _small_dataset(api, "b", seed=5)
    opt = _optimize(api, ds, "BAP")
    infeasible = _optimize(api, ds, "INTEGRATED", planning_horizon_h=1.0)
    assert infeasible["result"]["has_solution"] is False

    # strategy and plan reference must go together (request validation)
    assert error_code(
        api.post(f"{V1}/simulations", json={"dataset_id": ds, "strategy": "OPTIMIZED"}), 422
    )
    assert error_code(
        api.post(f"{V1}/simulations", json={"dataset_id": ds, "strategy": "FIFO", "optimization_run_id": opt["id"]}),
        422,
    )  # fmt: skip
    # the plan is never accepted from the client
    body = {"dataset_id": ds, "strategy": "FIFO", "parameters": {"plan": []}}
    assert error_code(api.post(f"{V1}/simulations", json=body), 422)
    # plan of another dataset, plan without a solution, unknown run
    for run_id, status in ((opt["id"], 422), (infeasible["id"], 422), (99999, 404)):
        body = {"dataset_id": other if run_id == opt["id"] else ds, "strategy": "OPTIMIZED",
                "optimization_run_id": run_id}  # fmt: skip
        r = api.post(f"{V1}/simulations", json=body)
        assert r.status_code == status, r.text
    assert (
        "belongs to dataset"
        in api.post(
            f"{V1}/simulations",
            json={"dataset_id": other, "strategy": "OPTIMIZED", "optimization_run_id": opt["id"]},
        ).json()["error"]["message"]
    )
