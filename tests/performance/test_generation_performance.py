"""Generation / persistence timing checks (generous bounds; timings are printed with -s)."""

from __future__ import annotations

import time

import pytest
from fastapi.testclient import TestClient

from intelligence.synthetic.config import TerminalConfig, profile_config
from intelligence.synthetic.generator import generate_dataset
from intelligence.synthetic.validation import ValidationRules, validate_dataset
from tests.integration.helpers import V1, ok

pytestmark = pytest.mark.performance


def _large_config(n_visits: int, days: float) -> TerminalConfig:
    data = profile_config("normal", seed=1).model_dump()
    data["demand"].update(n_visits=n_visits, horizon_days=days)
    data["yard"]["allow_overflow"] = True  # timing test, not a capacity test
    return TerminalConfig.model_validate(data)


def test_generator_scales_to_the_maximum_size() -> None:
    cfg = _large_config(2000, 365)
    start = time.perf_counter()
    ds = generate_dataset(cfg)
    report = validate_dataset(ds, ValidationRules.from_config(cfg))
    elapsed = time.perf_counter() - start
    print(f"\n2000 visits: generate+validate {elapsed:.2f}s, {len(ds.yard_events)} yard events")
    assert report.is_valid
    assert elapsed < 10.0


def test_api_generation_and_persistence_time(api: TestClient) -> None:
    payloads = [
        {"name": "normal", "profile": "normal", "seed": 1},
        {"name": "large", "config": _large_config(500, 180).model_dump(mode="json")},
    ]
    for payload in payloads:
        start = time.perf_counter()
        body = ok(api.post(f"{V1}/data-generation", json=payload), 201)
        elapsed = time.perf_counter() - start
        print(
            f"\n[{api.backend_name}] {payload['name']}: {body['validation']['stats']['visits']} visits, "  # type: ignore[attr-defined]
            f"{body['validation']['stats']['yard_events']} yard events stored in {elapsed:.2f}s"
        )
        assert elapsed < 30.0


def test_simulation_scales_to_500_visits() -> None:
    from intelligence.simulation.config import SimulationConfig
    from intelligence.simulation.engine import simulate
    from intelligence.simulation.verification import verify

    cfg = _large_config(500, 180)
    ds = generate_dataset(cfg)
    start = time.perf_counter()
    result = simulate(ds, SimulationConfig.from_terminal_config(cfg, failure_mtbf_h=100.0))
    checks = verify(result, ds)
    elapsed = time.perf_counter() - start
    print(f"\n500 visits: simulate+verify {elapsed:.2f}s, {len(result.events)} events")
    assert all(c.passed for c in checks)
    assert elapsed < 30.0


def test_api_simulation_persistence_time(api: TestClient) -> None:
    ds = ok(
        api.post(
            f"{V1}/data-generation",
            json={"name": "large", "config": _large_config(500, 180).model_dump(mode="json")},
        ),
        201,
    )
    start = time.perf_counter()
    run = ok(api.post(f"{V1}/simulations", json={"dataset_id": ds["dataset"]["id"]}), 201)
    elapsed = time.perf_counter() - start
    print(
        f"\n[{api.backend_name}] simulate 500 visits + store {run['summary']['events']} events: {elapsed:.2f}s"
    )  # type: ignore[attr-defined]
    assert run["status"] == "COMPLETED"
    assert elapsed < 60.0
