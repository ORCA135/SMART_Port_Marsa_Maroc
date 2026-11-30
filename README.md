# Smart Port Digital Twin & Intelligent Congestion Management Platform

Decision-support prototype for a **synthetic** container terminal inspired by the
operational context of the Port of Casablanca (Morocco) and Marsa Maroc.

> **Data disclaimer.** All terminal data, parameters and results produced by this platform
> are **synthetic**. They are configurable modelling assumptions, *not* actual capacity or
> operational figures of the Port of Casablanca or Marsa Maroc. The digital twin is an
> experimental virtual model; it is **not** connected to any live industrial system.

Target workflow:
`Synthetic data → validation → PostgreSQL → feature engineering → ML prediction →
optimisation (OR-Tools CP-SAT) → discrete-event simulation (SimPy) → digital-twin state →
KPI engine → scenario comparison → React dashboard → human decision.`

## Milestone status

| # | Milestone | Status |
|---|-----------|--------|
| 0 | Repository inspection, architecture & risks | Done |
| 1 | Skeleton, dependencies, Docker Compose, env config, React shell, FastAPI health endpoint | **Done (tested)** |
| 2 | Database models, migrations, synthetic data generator, validation, CRUD APIs | **Done (tested on SQLite + PostgreSQL 16)** |
| 3 | SimPy terminal model, event log, KPI engine | **Done (tested on SQLite + PostgreSQL 16)** |
| 4 | FIFO / priority baselines, BAP & QCAP with CP-SAT | **Done (tested on SQLite + PostgreSQL 16)** |
| 5 | Leakage-safe ML datasets, training, evaluation, prediction API | **Done (tested on SQLite + PostgreSQL 16)** |
| 6 | Digital-twin state manager, 2D terminal view | **Done (tested on SQLite + PostgreSQL 16)** |
| 7 | Full React pages (CRUD, Gantt, scenario lab, analytics, predictions, configuration) | **Done (tested; live-checked on PostgreSQL 16)** |
| 8 | Integration (plan execution in the simulation), strategy comparison, end-to-end tests, performance | **Done (tested on SQLite + PostgreSQL 16; E2E in Edge)** |
| 9 | Docker deployment, reproducible demo, PFE technical documentation | **Done** (Docker stack not executed: Docker unavailable here, inputs verified; see [deployment](docs/deployment.md#verification-status)) |

## Quick start

### Desktop launcher (Windows, recommended for demonstrations)

Double-click **`Smart Port Digital Twin.bat`** in the project folder. A small Tkinter window
opens. Click **Start** and the platform opens in your browser at `http://127.0.0.1:8765`.

* It applies the database migrations, then runs one local server that serves both the API and
  the built interface (`FRONTEND_DIST`). Everything stays on this computer (`127.0.0.1`).
* It uses the project's own configuration (`.env`; by default the SQLite file `data/dev.db`).
* Buttons: **Start**, **Stop**, **Open in browser**, **Build interface** (runs `npm run build`;
  only needed after a frontend change), **Load demo data** (`scripts/demo.py`).
* If port 8765 is busy, the next free port is used. Closing the window stops the server.
* Requirements: the `.venv` from [Local development](#local-development-windows-powershell);
  Node.js only to (re)build the interface.
* Headless self-test: `.venv\Scripts\python.exe launcher\smart_port_launcher.py --check`.

### Docker

```bash
cp .env.example .env                 # set POSTGRES_PASSWORD
docker compose up --build -d         # http://localhost:8080
docker compose exec backend python scripts/demo.py   # reproducible demo data (~1–2 min)
```

Without Docker, see [Local development](#local-development-windows-powershell), then run
`python scripts/demo.py`. A guided walkthrough is in [docs/demo.md](docs/demo.md).

## Documentation

| Topic | Document |
|---|---|
| PFE technical report (start here) | [docs/pfe/technical_report.md](docs/pfe/technical_report.md) |
| Architecture, decisions, API, data model, frontend, twin | [docs/architecture/](docs/architecture/) |
| Mathematical models (BAP/QCAP, simulation, KPIs) | [docs/mathematical_models/](docs/mathematical_models/) |
| Assumptions, generator, ML pipeline | [docs/requirements/](docs/requirements/) |
| Experiments M2–M8 (with raw results) | [docs/experiments/](docs/experiments/) |
| Deployment, demo, testing | [deployment.md](docs/deployment.md) (Docker, local), [demo.md](docs/demo.md), [testing.md](docs/testing.md) |
| Public deployment (Render, prepared, not deployed) | [architecture](docs/deployment/production-architecture.md), [guide](docs/deployment/deployment-guide.md), [environment variables](docs/deployment/environment-variables.md), [database and migrations](docs/deployment/database-migration.md) |

**Main result of Milestone 8** ([m8_strategy_comparison.md](docs/experiments/m8_strategy_comparison.md)):

* CP-SAT plans beat FIFO plans by 2–72% in the planning model.
* Executed in the stochastic simulation, where FIFO reallocates cranes dynamically, they are
  significantly better on 1 of 9 datasets, worse on 2, and not significantly different on 6.
* Turnaround is longer on 8 of 9 datasets.

The optimised plan is only as good as the model it was computed in; rolling-horizon
re-planning is the next step.

All eight pages are implemented (Milestone 7) and read or write the real API only. Pages
show empty states until data exists; no KPI, chart or table is filled with sample values.
See [docs/architecture/frontend.md](docs/architecture/frontend.md) for the page → endpoint
map, the alert rules and the statistics used.

## Repository layout

```
backend/            FastAPI app (imported as package `app`), Alembic, Dockerfile, requirements
  app/api/          versioned routers (/api/v1) and DI dependencies
  app/core/         settings, logging, error envelope
  app/database/     engine, sessions, declarative base
  app/models/       ORM models (datasets, terminal, operations, run foundations)
  app/repositories/ generic data access (pagination, whitelisted sorting)
  app/schemas/      Pydantic schemas
  app/services/     datasets, generation, integrity rules, CSV
  alembic/          migrations
intelligence/       framework-independent engines
  domain/           enums, plain records, physical rules (berth fit, handling time, timelines)
  synthetic/        config + profiles, seeded generator, FIFO dispatcher, yard model, validator
  simulation/       SimPy engine: berths, cranes (failures), yard blocking, event log, verification
  optimization/     baselines, CP-SAT BAP / QCAP / integrated model, checker, evaluator (M4)
  prediction/       point-in-time features, time-aware training, baselines/LR/RF/XGBoost (M5)
  digital_twin/     state machines, event replay + checkpoints, playback sessions (M6)
analytics/          KPI engine (M3), time series (M7), strategy comparison with paired CIs (M8)
frontend/           React + TypeScript + Vite + Tailwind dashboard; e2e/ = Playwright end-to-end test
data/               raw / processed / synthetic / models  (generated artefacts, git-ignored)
tests/              unit / integration / performance  (pytest)
docs/               requirements, architecture, mathematical_models, experiments, pfe, deployment, demo, testing
scripts/            demo.py (reproducible demo), experiments/ (M3–M8), dev-postgres.ps1 (private PostgreSQL cluster)
```

Key documents: [data model](docs/architecture/data_model.md) ·
[API](docs/architecture/api.md) ·
[synthetic generator](docs/requirements/synthetic_data_generator.md) ·
[yard calibration experiment](docs/experiments/m2_yard_calibration.md) ·
[simulation model](docs/mathematical_models/simulation_model.md) ·
[KPI definitions](docs/mathematical_models/kpi_definitions.md) ·
[simulation verification experiment](docs/experiments/m3_simulation_verification.md) ·
[BAP/QCAP formulation](docs/mathematical_models/bap.md) ·
[optimisation benchmark](docs/experiments/m4_optimization_benchmark.md) ·
[ML pipeline](docs/requirements/ml_pipeline.md) ·
[ML evaluation](docs/experiments/m5_ml_evaluation.md) ·
[digital twin](docs/architecture/digital_twin.md)

See [docs/architecture/overview.md](docs/architecture/overview.md) for layering rules and
the documented deviations from the initial specification.

## Prerequisites

| Tool | Version used | Needed for |
|------|--------------|------------|
| Python | 3.14 (≥ 3.12 supported) | backend, engines, tests |
| Node.js | ≥ 22.22 (24 used) | frontend |
| PostgreSQL | 16+ (16.14 tested; 17 in Docker) | target database (optional locally: see SQLite fallback) |
| Redis | 8 | optional; only health-checked in the reserved `TASK_MODE=celery` (no worker yet) |
| Docker + Compose | recent | full-stack containers (optional) |

## Local development (Windows PowerShell)

### Backend

```powershell
# from the repository root
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r backend\requirements\dev.txt
pip install -e . --no-deps

Copy-Item .env.example .env
# The template uses SQLite (data/dev.db). For PostgreSQL, uncomment one DATABASE_URL line in
# .env; use a database dedicated to this platform, never one of another application.

alembic -c backend/alembic.ini upgrade head
uvicorn app.main:app --reload --port 8000
```

#### Local PostgreSQL without Docker

If any PostgreSQL binaries are installed (they only need to provide `initdb`, `pg_ctl` and
`createdb`), create a private cluster in `data/postgres` on port 54329. Existing clusters
are not touched:

```powershell
.\scripts\dev-postgres.ps1 -Action init  -PgBin "C:\Program Files\PostgreSQL\16\bin"
.\scripts\dev-postgres.ps1 -Action start -PgBin "C:\Program Files\PostgreSQL\16\bin"   # after a reboot
# then in .env:
#   DATABASE_URL=postgresql+psycopg://smartport@127.0.0.1:54329/smartport
alembic -c backend/alembic.ini upgrade head
```

#### Demonstration data

```powershell
python scripts/demo.py            # 3 datasets, plans, 45 verified runs, ML models (docs/demo.md)
python scripts/demo.py --reset    # rebuild
```

Every dataset is validated before it is stored (HTTP 422 with the list of violations
otherwise) and keeps its seed, configuration snapshot and generator version.

#### Running simulations

```powershell
$b = "http://localhost:8000/api/v1"
# FIFO and PRIORITY on dataset 1 with the same seed (common random numbers)
foreach ($s in "FIFO", "PRIORITY") {
  Invoke-RestMethod -Method Post "$b/simulations" -ContentType "application/json" `
    -Body (@{ dataset_id = 1; strategy = $s; seed = 42 } | ConvertTo-Json)
}
# Stress test: extra stochastic crane failures and noisy arrivals
Invoke-RestMethod -Method Post "$b/simulations" -ContentType "application/json" `
  -Body '{"dataset_id": 1, "seed": 7, "parameters": {"failure_mtbf_h": 60, "arrival_mode": "scheduled_with_noise"}}'
Invoke-RestMethod "$b/simulations/1/kpis"
Invoke-RestMethod "$b/simulations/1/events?event_type=YARD_BLOCKED"
# Execute a stored CP-SAT plan (optimization run 3 of dataset 1) under the same seed
Invoke-RestMethod -Method Post "$b/simulations" -ContentType "application/json" `
  -Body '{"dataset_id": 1, "strategy": "OPTIMIZED", "optimization_run_id": 3, "seed": 42}'
```

#### Planning berths and cranes (Milestone 4)

```powershell
# Methods: FIFO, PRIORITY (heuristics), BAP, BAP_QCAP, INTEGRATED (OR-Tools CP-SAT)
Invoke-RestMethod -Method Post "$b/optimizations" -ContentType "application/json" `
  -Body '{"dataset_id": 1, "method": "INTEGRATED", "parameters": {"time_limit_s": 20, "weights": {"alpha": 1, "beta": 0.2, "gamma": 0.05, "delta": 2}}}'
```

The response contains the plan (berth, times, crane identities), the solver status
(OPTIMAL / FEASIBLE / TIME_LIMIT / INFEASIBLE / UNKNOWN) and each phase's bound and gap.
It also contains the objective recomputed from the plan with its four terms, the
comparison with the FIFO baseline, and an explanation when the problem is infeasible.
Every plan is re-checked by an independent feasibility checker.

#### Waiting-time and congestion-risk prediction (Milestone 5)

```powershell
# Simulate 80 synthetic 30-day episodes, train and evaluate all models (~15-30 s);
# the model selected on validation becomes active per task.
Invoke-RestMethod -Method Post "$b/predictions/models/train" -ContentType "application/json" -Body '{"episodes": 80}'
# Predict for every visit of a stored simulation run, from its state at arrival
Invoke-RestMethod -Method Post "$b/predictions/simulation-runs/1"
```

Models are trained on synthetic data only. Every response repeats this limitation.

#### Web interface (Milestone 7)

A typical session at <http://localhost:5173>:

1. **Data & Configuration**: generate a dataset (profile + seed, or an edited configuration
   stored as `custom`), preview its validation, lock it or make it the baseline, export/import CSV.
2. **Port Operations**: browse and edit vessels, visits, berths, cranes, yard zones, assignments
   and maintenance. The server enforces every business rule and the page shows its explanation.
3. **Simulation & What-if Lab**: run scenario A (and B) over *n* seeds; differences are reported
   as paired 95% t-intervals (common random numbers).
4. **Optimization Center**: run FIFO / PRIORITY / BAP / BAP_QCAP / INTEGRATED, read solver
   status, gap and objective terms, and inspect the berth and crane Gantt charts.
5. **Performance Analytics**, **AI Congestion Prediction** and **Digital Twin** read the
   stored runs; the **Executive Overview** shows the latest run, rule-based alerts and the
   daily throughput trend.

The dataset selected in any page is remembered in the browser (local storage) and shared by
all pages.

#### Digital twin (Milestone 6)

Open <http://localhost:5173/digital-twin>, choose a completed simulation run, and use
play/pause, next/previous event, speed and the time slider. A specific moment can be linked
directly, e.g. `http://localhost:5173/digital-twin?run=3&t=440`. API:
`GET /api/v1/digital-twin/state?run_id=3&time_h=440`. The twin replays simulation events
(simulated time). It is not a live connection to a real terminal.

Each simulation run is checked by 14 verification checks (15 for OPTIMIZED runs) (resource exclusivity, downtime, crane
limits, conservation of moves, containers and vessels). A run that fails a check is stored
as FAILED, and its KPIs are not stored.

- Health report: <http://localhost:8000/api/v1/health>
- Readiness (HTTP 503 if the DB is down): <http://localhost:8000/api/v1/health/ready>
- OpenAPI docs: <http://localhost:8000/api/v1/docs>

### Frontend

```powershell
cd frontend
npm install
npm run dev            # http://localhost:5173  (proxies /api to http://localhost:8000)
```

(macOS/Linux: use `source .venv/bin/activate` and `cp` instead of `Copy-Item`.)

## Tests and checks

```powershell
# backend (repository root, venv active)
pytest                 # unit + integration + performance (SQLite)
ruff check .

# also run every integration test against PostgreSQL (schema is dropped and re-migrated!)
$env:TEST_POSTGRES_URL = "postgresql+psycopg://smartport@127.0.0.1:54329/smartport_test"
pytest
pytest -m performance -s   # prints generation / persistence timings
python scripts/experiments/m3_simulation_verification.py   # 120-run verification experiment
python scripts/experiments/m4_optimization_benchmark.py 20 3   # heuristics vs CP-SAT (~10 min)
python scripts/experiments/m5_ml_evaluation.py               # ML metrics, leakage ablation, shift (~1 min)
python scripts/experiments/m8_strategy_comparison.py 10 3 30  # FIFO / PRIORITY / OPTIMIZED (~4 min)
python scripts/experiments/m8_summarize.py                    # tables from the raw results
python scripts/experiments/m8_performance.py                  # engine timings (+ --api URL)

# frontend
cd frontend
npm test               # Vitest + React Testing Library
npm run typecheck
npm run build
npm run test:e2e       # Playwright, installed Microsoft Edge; starts its own backend (fresh SQLite) + Vite
```

Test strategy and current results: [docs/testing.md](docs/testing.md).

## Docker Compose (full stack)

```bash
cp .env.example .env   # set POSTGRES_PASSWORD
docker compose up --build
```

| Service | URL |
|---------|-----|
| Frontend (nginx) | http://localhost:8080 |
| Backend API | http://localhost:8000/api/v1/docs |
| PostgreSQL | localhost:5432 |
| Redis | localhost:6379 |

The backend container applies Alembic migrations on start-up and reports healthy only when
`/api/v1/health/ready` returns 200 (database reachable). Volumes, operations, backup and the
verification status are described in [docs/deployment.md](docs/deployment.md).

## Configuration

All settings come from environment variables (see [.env.example](.env.example)). No secret is
stored in the code. Key variables:

| Variable | Default | Meaning |
|----------|---------|---------|
| `DATABASE_URL` | `sqlite:///./data/dev.db` | SQLAlchemy URL; PostgreSQL (`postgresql+psycopg://…`) is the target |
| `TASK_MODE` | `sync` | `sync`: jobs run in-process (the only implemented mode). `celery` is reserved: no worker exists, jobs still run in-process, only a Redis health check is added |
| `REDIS_URL` | `redis://localhost:6379/0` | health-checked only when `TASK_MODE=celery` |
| `CORS_ORIGINS` | Vite dev origins | comma-separated list |
| `LOG_LEVEL` | `INFO` | logging level |

Synthetic terminal parameters (berths, cranes, vessels, horizon, …) live in a validated
configuration model stored with each dataset (`GET /data-generation/profiles`), never
hard-coded. The full variable list is in [docs/deployment.md](docs/deployment.md#3-configuration-environment-variables).
