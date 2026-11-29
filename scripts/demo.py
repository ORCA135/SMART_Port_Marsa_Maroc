"""Reproducible demonstration: builds a complete, labelled-synthetic demo through the public API.

Usage (API running, e.g. `docker compose up` or uvicorn):
    python scripts/demo.py                        # http://127.0.0.1:8000/api/v1
    python scripts/demo.py --api URL --reset      # delete the demo datasets first and rebuild
    docker compose exec backend python scripts/demo.py

Against a deployment with write protection (production), give the operator token through the
environment variable SMARTPORT_ADMIN_TOKEN or type it at the hidden prompt of --ask-token. It is
never accepted as a command-line value (shell history, process list), never printed, and only
sent over HTTPS, or to localhost.

What it creates (fixed seeds -> the same datasets and simulation runs every time):
* three synthetic datasets: demo-normal-42 (made the locked baseline), demo-peak-7,
  demo-disruption-3;
* per dataset: FIFO, PRIORITY and CP-SAT INTEGRATED plans, then FIFO / PRIORITY / OPTIMIZED
  simulations over 5 common seeds with arrival noise and extra crane failures;
* ML models trained on synthetic episodes, and predictions for one simulation run.
It prints a comparison table computed from the stored KPIs. CP-SAT uses a wall-clock time limit
with parallel workers, so plans can differ slightly between machines; everything else is seeded.
Only the standard library is used, so it runs inside the backend container as well.
"""

from __future__ import annotations

import argparse
import getpass
import json
import os
import statistics as st
import sys
import time
import urllib.error
import urllib.request
from typing import Any
from urllib.parse import urlparse

DATASETS = (("demo-normal-42", "normal", 42), ("demo-peak-7", "peak", 7),
            ("demo-disruption-3", "disruption", 3))  # fmt: skip
SEEDS = (101, 102, 103, 104, 105)
DISTURBED = {
    "arrival_mode": "scheduled_with_noise",
    "arrival_noise_sd_h": 3.0,
    "failure_mtbf_h": 150.0,
}


class Api:
    def __init__(self, base: str, token: str | None = None) -> None:
        self.base = base.rstrip("/")
        self._token = token

    def call(self, method: str, path: str, body: Any = None) -> Any:
        data = None if body is None else json.dumps(body).encode()
        headers = {"Content-Type": "application/json", "Accept": "application/json"}
        if self._token and method != "GET":
            headers["Authorization"] = f"Bearer {self._token}"
        req = urllib.request.Request(self.base + path, data=data, method=method, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=900) as resp:
                raw = resp.read()
                return json.loads(raw) if raw else None
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode(errors="replace")[:600]
            sys.exit(f"{method} {path} -> HTTP {exc.code}: {detail}")
        except urllib.error.URLError as exc:
            sys.exit(f"API not reachable at {self.base} ({exc.reason}). Is the backend running?")

    def get(self, path: str) -> Any:
        return self.call("GET", path)

    def post(self, path: str, body: Any = None) -> Any:
        return self.call("POST", path, body)


def step(msg: str) -> None:
    print(f"\n== {msg}", flush=True)


def reset(api: Api) -> None:
    names = {name for name, _, _ in DATASETS}
    for d in api.get("/datasets?limit=200")["items"]:
        if d["name"] in names:
            if d["is_baseline"]:
                api.call("PATCH", f"/datasets/{d['id']}", {"is_baseline": False})
            if d["is_locked"] or d["is_baseline"]:
                api.call("PATCH", f"/datasets/{d['id']}", {"is_locked": False})
            api.call("DELETE", f"/datasets/{d['id']}")
            print(f"deleted dataset #{d['id']} {d['name']}")


def mean_kpi(runs: list[dict], metric: str) -> float | None:
    values = [k["value"] for r in runs for k in r["kpis"] if k["metric"] == metric]
    values = [v for v in values if v is not None]
    return st.fmean(values) if values else None


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--api", default="http://127.0.0.1:8000/api/v1")
    parser.add_argument("--reset", action="store_true", help="delete the demo datasets first")
    parser.add_argument("--episodes", type=int, default=24, help="ML training episodes (>= 12)")
    parser.add_argument("--time-limit", type=float, default=20.0, help="CP-SAT seconds per phase")
    parser.add_argument(
        "--ask-token", action="store_true", help="prompt (hidden) for the operator token"
    )
    args = parser.parse_args()
    token = os.environ.get("SMARTPORT_ADMIN_TOKEN") or None
    if args.ask_token:
        token = getpass.getpass("Operator token (input hidden): ").strip() or None
    url = urlparse(args.api)
    if token and url.scheme != "https" and url.hostname not in ("localhost", "127.0.0.1", "::1"):
        sys.exit("refusing to send the operator token over plain HTTP to a remote host")
    api = Api(args.api, token)
    started = time.perf_counter()

    health = api.get("/health")
    print(f"API {health['status']} · {health['data_notice']}")
    if args.reset:
        step("removing previous demo datasets")
        reset(api)
    existing = {d["name"] for d in api.get("/datasets?limit=200")["items"]}
    clash = [name for name, _, _ in DATASETS if name in existing]
    if clash:
        sys.exit(f"demo datasets already exist ({', '.join(clash)}); rerun with --reset")

    table = []
    last_run = None
    for name, profile, seed in DATASETS:
        step(f"dataset {name} (profile {profile}, seed {seed})")
        gen = api.post("/data-generation", {"name": name, "profile": profile, "seed": seed,
                                            "description": "Demo dataset (synthetic)"})  # fmt: skip
        ds = gen["dataset"]
        print(f"#{ds['id']} validation {ds['validation_status']}")
        plans = {}
        for method in ("FIFO", "PRIORITY", "INTEGRATED"):
            run = api.post("/optimizations", {"dataset_id": ds["id"], "method": method,
                                              "parameters": {"time_limit_s": args.time_limit}})  # fmt: skip
            plans[method] = run
            print(
                f"plan {method:10s} #{run['id']} {run['solver_status']:10s} Z = {run['objective_value']}"
            )
        sims: dict[str, list[dict]] = {"FIFO": [], "PRIORITY": [], "OPTIMIZED": []}
        for s in SEEDS:
            for strategy in sims:
                body: dict[str, Any] = {"dataset_id": ds["id"], "strategy": strategy, "seed": s,
                                        "parameters": DISTURBED}  # fmt: skip
                if strategy == "OPTIMIZED":
                    if not plans["INTEGRATED"]["result"]["has_solution"]:
                        continue
                    body["optimization_run_id"] = plans["INTEGRATED"]["id"]
                run = api.post("/simulations", body)
                sims[strategy].append(run)
                last_run = run
        print(f"{sum(len(v) for v in sims.values())} simulation runs stored")
        for strategy, runs in sims.items():
            table.append((name, strategy, len(runs), mean_kpi(runs, "avg_waiting_time_h"),
                          mean_kpi(runs, "avg_turnaround_time_h"),
                          mean_kpi(runs, "berth_occupancy_rate_pct")))  # fmt: skip
        if profile == "normal":
            api.call("PATCH", f"/datasets/{ds['id']}", {"is_baseline": True})
            print("made the locked baseline")

    step(f"training prediction models ({args.episodes} synthetic episodes)")
    trained = api.post("/predictions/models/train", {"episodes": args.episodes})
    active = [m for m in trained["models"] if m["is_active"]]
    for m in active:
        print(f"active {m['task']:16s} {m['algorithm']}")
    if last_run is not None:
        pred = api.post(f"/predictions/simulation-runs/{last_run['id']}")
        agreement = pred["agreement_with_simulation"]
        print(f"predictions for run #{last_run['id']}: MAE vs that run {agreement.get('mae_h')} h, "
              f"risk accuracy {agreement.get('risk_accuracy')}")  # fmt: skip

    step("simulated outcomes (mean over 5 common seeds; synthetic model, not real port data)")
    print(
        f"{'dataset':18s} {'strategy':10s} {'runs':>4s} {'wait h':>8s} {'turn h':>8s} {'berth %':>8s}"
    )
    for name, strategy, n, wait, turn, occ in table:
        fmt = lambda v: "—" if v is None else f"{v:8.2f}"  # noqa: E731
        print(f"{name:18s} {strategy:10s} {n:4d} {fmt(wait)} {fmt(turn)} {fmt(occ)}")
    print(f"\ndone in {time.perf_counter() - started:.0f} s. Open the UI (Executive Overview, "
          f"Analytics, Digital Twin) to explore the runs.")  # fmt: skip


if __name__ == "__main__":
    main()
