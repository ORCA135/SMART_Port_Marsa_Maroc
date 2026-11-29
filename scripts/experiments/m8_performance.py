"""Experiment M8-2: performance of the engines and of the HTTP API.

Usage (repository root, venv active):
    python scripts/experiments/m8_performance.py                 # engines only (in-process)
    python scripts/experiments/m8_performance.py --api http://127.0.0.1:8000/api/v1 [--repeat 30]

Engines: wall-clock time of generation + validation, simulation, KPI computation, verification,
twin replay (build + state lookup) and planning, for growing instance sizes (synthetic
"normal" profile with a fixed seed; the horizon grows with the number of visits so the load stays
comparable).
API: latency percentiles of representative requests on a running server (database included).
Results are written to docs/experiments/results/m8_performance.json. Timings depend on the
machine; the file records it.
"""

from __future__ import annotations

import argparse
import json
import platform
import statistics as st
import time
from pathlib import Path
from typing import Any

from analytics.kpi_engine import compute_kpis
from intelligence.digital_twin.state.model import initial_state
from intelligence.digital_twin.synchronization.replayer import TwinReplayer
from intelligence.optimization.config import Method, PlanningConfig
from intelligence.optimization.runner import optimize
from intelligence.simulation.config import SimulationConfig
from intelligence.simulation.engine import simulate
from intelligence.simulation.verification import verify
from intelligence.synthetic.config import TerminalConfig, profile_config
from intelligence.synthetic.generator import generate_dataset
from intelligence.synthetic.validation import ValidationRules, validate_dataset

OUT = Path("docs/experiments/results/m8_performance.json")
SIZES = (30, 100, 300, 1000)


def _timed(fn, *args, **kwargs) -> tuple[Any, float]:
    t0 = time.perf_counter()
    out = fn(*args, **kwargs)
    return out, time.perf_counter() - t0


def _config(n: int) -> TerminalConfig:
    data = profile_config("normal", seed=1).model_dump()
    # 30 visits / 30 days (the normal profile's load) up to 365 days, then denser
    data["demand"].update(n_visits=n, horizon_days=min(365.0, float(n)))
    data["yard"]["allow_overflow"] = True  # timing, not capacity
    return TerminalConfig.model_validate(data)


def engines() -> list[dict]:
    rows = []
    for n in SIZES:
        tc = _config(n)
        ds, t_gen = _timed(generate_dataset, tc)
        _, t_val = _timed(validate_dataset, ds, ValidationRules.from_config(tc))
        cfg = SimulationConfig.from_terminal_config(tc, seed=1, failure_mtbf_h=150.0)
        result, t_sim = _timed(simulate, ds, cfg)
        _, t_kpi = _timed(compute_kpis, result.to_kpi_input())
        checks, t_ver = _timed(verify, result, ds)
        assert all(c.passed for c in checks)
        twin, t_twin = _timed(
            TwinReplayer,
            initial_state(ds, result.yard_capacity, result.yard_initial),
            result.events,
        )
        _, t_state = _timed(twin.state_at, result.end_h / 2)
        row = {
            "visits": n,
            "horizon_days": tc.demand.horizon_days,
            "events": len(result.events),
            "generate_s": round(t_gen, 3),
            "validate_s": round(t_val, 3),
            "simulate_s": round(t_sim, 3),
            "kpis_s": round(t_kpi, 4),
            "verify_s": round(t_ver, 3),
            "twin_build_s": round(t_twin, 3),
            "twin_state_s": round(t_state, 4),
        }
        if n <= 100:
            pcfg = PlanningConfig.from_terminal_config(tc, time_limit_s=30)
            fifo, t_fifo = _timed(optimize, ds, pcfg, Method.FIFO)
            integ, t_int = _timed(optimize, ds, pcfg, Method.INTEGRATED)
            row.update(
                plan_fifo_s=round(t_fifo, 3),
                plan_integrated_s=round(t_int, 2),
                plan_integrated_status=integ.status.value,
                plan_integrated_gap=integ.phases[-1]["gap"] if integ.phases else None,
            )
        print(row, flush=True)
        rows.append(row)
    return rows


def api(base: str, repeat: int) -> dict[str, Any]:
    import httpx

    c = httpx.Client(base_url=base, timeout=600)

    def ok(r: httpx.Response) -> Any:
        r.raise_for_status()
        return r.json() if r.content else None

    name = f"perf-{int(time.time())}"
    ds = ok(c.post("/data-generation", json={"name": name, "profile": "normal", "seed": 3}))
    ds_id = ds["dataset"]["id"]
    run = ok(c.post("/simulations", json={"dataset_id": ds_id, "seed": 1}))

    def measure(label: str, fn) -> dict[str, float]:
        samples = []
        for _ in range(repeat):
            t0 = time.perf_counter()
            fn()
            samples.append((time.perf_counter() - t0) * 1000)
        samples.sort()
        out = {
            "n": repeat,
            "p50_ms": round(st.median(samples), 1),
            "p95_ms": round(samples[max(0, int(0.95 * repeat) - 1)], 1),
            "max_ms": round(samples[-1], 1),
        }
        print(label, out, flush=True)
        return out

    results = {
        "GET /health": measure("health", lambda: ok(c.get("/health"))),
        "GET /datasets (list)": measure("datasets", lambda: ok(c.get("/datasets"))),
        "GET /vessels?dataset_id (page of 50)": measure(
            "vessels", lambda: ok(c.get("/vessels", params={"dataset_id": ds_id, "limit": 50}))
        ),
        "POST /simulations (30 visits, run+verify+store)": measure(
            "simulate", lambda: ok(c.post("/simulations", json={"dataset_id": ds_id, "seed": 2}))
        ),
        "GET /simulations/{id}": measure("run", lambda: ok(c.get(f"/simulations/{run['id']}"))),
        "GET /simulations/{id}/timeseries": measure(
            "timeseries", lambda: ok(c.get(f"/simulations/{run['id']}/timeseries"))
        ),
        "GET /digital-twin/state (cached replay)": measure(
            "twin",
            lambda: ok(c.get("/digital-twin/state", params={"run_id": run["id"], "time_h": 300})),
        ),
        "POST /optimizations FIFO": measure(
            "opt-fifo",
            lambda: ok(c.post("/optimizations", json={"dataset_id": ds_id, "method": "FIFO"})),
        ),
    }
    ok(c.delete(f"/datasets/{ds_id}"))  # leave the database as it was
    return results


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--api", help="base URL of a running API, e.g. http://127.0.0.1:8000/api/v1"
    )
    parser.add_argument("--repeat", type=int, default=30)
    parser.add_argument("--skip-engines", action="store_true")
    args = parser.parse_args()
    previous = json.loads(OUT.read_text()) if OUT.exists() else {}
    report = {
        "machine": platform.platform(),
        "processor": platform.processor(),
        "python": platform.python_version(),
        "engines": previous.get("engines") if args.skip_engines else engines(),
        "api": api(args.api, args.repeat) if args.api else previous.get("api"),
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(report, indent=1))
    print(f"written {OUT}")


if __name__ == "__main__":
    main()
