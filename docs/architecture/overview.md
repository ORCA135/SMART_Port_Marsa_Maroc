# Architecture overview

## Style

A **modular monolith**: one deployable backend process plus one static frontend.
Modules communicate through typed Python interfaces and Pydantic schemas, not over the
network. Microservices would add operational cost without benefit at this scale.

```
React (frontend/)  ──HTTP /api/v1──►  FastAPI routers (app/api)
                                           │  Pydantic schemas (app/schemas)
                                           ▼
                                     Services (app/services)  ── orchestrate ──►  intelligence/*, analytics/*
                                           │                                     (pure Python, no web/DB imports)
                                           ▼
                                     Repositories (app/repositories) ─► SQLAlchemy ─► PostgreSQL
```

### Layering rules

1. `intelligence/` and `analytics/` must **not** import `fastapi`, `starlette` or `app`.
   This is enforced by `tests/unit/test_architecture.py`.
2. Routers stay thin: validate input, call a service, return a schema.
3. Services own transactions (explicit `commit`); the session dependency rolls back on error.
4. Server state in the frontend lives in TanStack Query. Zustand holds client-only UI state.
5. Every error response uses one envelope:
   `{"error": {"code", "message", "request_id", "details"}}`. Unexpected exceptions are logged
   with a traceback server-side. The client only receives a generic message and the request id.

## Time strategy

- All persisted timestamps are **UTC** (`timestamptz` on PostgreSQL).
- **Real system time** (`server_time_utc` in `/health`, `created_at`/`updated_at`, run
  timestamps) is kept strictly separate from **simulated time**.
- Simulated/operational time is anchored on each dataset's epoch (`datasets.start_time`, UTC).
  The domain engines work in hours from that epoch (floats, rounded to whole minutes by the
  generator). Persisted operational timestamps are `epoch + hours`.
- The API accepts only timezone-aware timestamps. The `UTCDateTime` column type rejects naive
  values.

## Background jobs

`TASK_MODE=sync` (default) runs long jobs in-process, so development needs no Redis.
`TASK_MODE=celery` is **reserved and not implemented**: no Celery dependency, task or worker
exists. Selecting it changes only one thing: `/api/v1/health` checks Redis. Jobs still run
in-process, and a warning is logged at start-up. Every job is bounded (simulation in
milliseconds, planning by `time_limit_s`, training about 25 s), so the synchronous mode was
kept for this prototype. A real queue is future work.

## Health endpoints

| Endpoint | Purpose | HTTP status |
|----------|---------|-------------|
| `GET /api/v1/health` | full report: DB `SELECT 1` latency, Redis `PING` (celery mode) | always 200 (`status`: ok / degraded / down) |
| `GET /api/v1/health/live` | liveness, no dependency checks | 200 |
| `GET /api/v1/health/ready` | readiness for orchestrators | 503 when the DB is down |

## Documented deviations from the initial specification

| Topic | Decision | Justification |
|-------|----------|---------------|
| Backend package path | Code lives in `backend/app/` and is imported as `app`. The repository root is an installable project (`pip install -e .`) that also exposes `intelligence` and `analytics`. | Domain engines must live outside `backend/` (per the spec) yet be importable by the API, tests and Alembic without `sys.path` hacks. |
| Local database | PostgreSQL is the target. SQLite (`sqlite:///./data/dev.db`) is allowed for local development and tests only. | PostgreSQL was not installed on the development machine. The SQLAlchemy models will stay portable, and Alembic uses batch mode on SQLite. Production always uses PostgreSQL. |
| Frontend routing package | `react-router` v8 (the package formerly named `react-router-dom`). | Current stable major. `react-router-dom` is now a re-export shim. |
| Charts / maps / Gantt libraries (M7) | Recharts for time series; the terminal map (M6) and the Gantt charts are custom SVG. No Plotly. | Recharts covers the line charts with a small API. A dedicated Gantt library would not show the berth-occupation / handling split or the crane identities. Pages are lazy-loaded so the chart library is only downloaded when needed. |
| HTTP test client | `httpx` plus `httpx2` pinned in dev requirements. | Starlette 1.x's `TestClient` deprecates plain `httpx` in favour of `httpx2`. |
| Linting | `ruff` for Python. No ESLint. | `tsc --strict` (unused locals/parameters, `noUncheckedIndexedAccess`, `erasableSyntaxOnly`) is the frontend gate. |
| Data isolation (M2) | Every terminal entity belongs to a `dataset`. Composite FKs `(dataset_id, id)` forbid cross-dataset references. Baselines are locked. | Reproducibility and traceability: a scenario never overwrites its source data, and each dataset carries its seed, configuration snapshot and generator version. See [data_model.md](data_model.md). |
| `container_volume` (M2) | Stored per **visit** as `import_moves` + `export_moves`, not per vessel. Vessels carry `capacity_teu`. | Volume handled depends on the call, not on the ship. |
| Waiting / turnaround times (M2) | Derived from timestamps when read, never stored | Stored copies could drift from the timestamps |
| Enums (M2) | `VARCHAR` + `CHECK`, no native PostgreSQL enum types | Adding a value requires no `ALTER TYPE` migration and works on SQLite |
| Overlap prevention (M2) | PostgreSQL GiST exclusion constraints plus service checks; service checks only on SQLite | Defence in depth on the target database |
| Synthetic operations log (M2) | Generated datasets include a greedy FIFO dispatch log | The specification requires consistent handling durations, yard events and departures. Clearly separated from the M3 simulation and M4 optimiser. |
| Simulation execution (M3) | Synchronous, in-process (`POST /simulations` returns the finished run) | A 30-visit run takes about 12 ms. A job queue would add complexity without benefit until replications and optimisation (M4/M8). |
| Simulation yard (M3) | Aggregate capacity (zones summed) with FIFO reservation and blocking | Per-zone stacking is not needed for the M3 KPIs and is documented as a simplification |
| Bottleneck detection (M7) | Transparent threshold rules applied to the KPIs of one stored run (`frontend/src/lib/alerts.ts`); each alert quotes the KPI it comes from | No learned or causal bottleneck model exists. Rules are labelled as rules, and their thresholds are documented in [frontend.md](frontend.md). |
| Replications (M7, M8) | The Simulation Lab loops over `POST /simulations` from the browser (one request per seed and scenario, at most 30 per scenario). Large comparisons (experiment M8-1) run as scripts on the same engines. | A run takes milliseconds to a few seconds, and every replication is stored and auditable. Server-side batch jobs and persisted scenario objects were **not** built: the `scenarios` table is still unused. A scenario is described by the stored configuration of its runs. |
| Optimisation execution (M4) | Synchronous, bounded by `time_limit_s` per solver phase (default 20 s; BAP_QCAP has two phases) | Explicit bound on response time; Celery jobs can wrap the same runner later |
| BAP_QCAP status (M4) | An OPTIMAL QCAP phase gives a *FEASIBLE* run | A decomposition never proves global optimality |
| ML training (M5) | Synchronous, ~15–30 s for 80 episodes | Bounded and fast enough for a request; can move to a job queue later |
| ML artefacts (M5) | joblib files in `MODELS_DIR` (default `data/models`) + `ml_models` registry | Versioned and traceable; pickle files never come from clients |
| Digital twin state (M6) | Replayed from stored simulation events with strict state machines; replay cache and playback sessions in memory per app instance | No live data source exists. In-memory state is enough for a single-process prototype and is documented as such. |
| Run/result tables (M2) | `scenarios`, `simulation_runs`, `optimization_runs`, `predictions` and `kpi_results` created in M2 | The engines fill all of them since M3–M5, except `scenarios`, which remains reserved and unused (see Replications). |
| Optimised plan execution (M8) | New simulation strategy `OPTIMIZED`: a stored CP-SAT plan is executed sequence-preserving with earliest start, with planned crane counts and preferred crane identities; the closure check uses the planned occupation | Optimised plans can only be judged fairly under the same disturbances as the dispatching rules (common random numbers). The plan is loaded on the server by `optimization_run_id`, never accepted from the client. See [simulation_model.md](../mathematical_models/simulation_model.md#optimized-strategy). |
| Deployment (M9) | One Vercel project (Services: Vite frontend + FastAPI function) with Neon PostgreSQL; trained-model files and twin playback sessions stored in PostgreSQL there (`MODEL_STORAGE`, `TWIN_SESSION_STORE`). The earlier Docker Compose and Render configurations were removed. | Serverless functions have no persistent disk and no shared memory; one origin needs no CORS or build-time API URL. See [production-architecture.md](../deployment/production-architecture.md). |
| End-to-end tests (M8) | Playwright drives the locally installed Microsoft Edge (`channel: msedge`) | No browser download is needed. Use `PW_CHANNEL=chrome` or `chromium` elsewhere. |

## Toolchain versions verified (Milestone 1)

Python 3.14.5 · FastAPI 0.165 · Starlette 1.10 · Pydantic 2.14 · SQLAlchemy 2.1 · Alembic 1.20 ·
psycopg 3.3 · OR-Tools 9.15 · SimPy 4.1 · NumPy 2.5 · pandas 3.1 · scikit-learn 1.9 · XGBoost 3.4 ·
Node 24.16 · React 19.3 · TypeScript 7.0 · Vite 8.4 · Tailwind CSS 4.3 · TanStack Query 5.108 ·
Zustand 5.1 · Vitest 5.1.

All Python wheels (including OR-Tools and XGBoost) were installed and imported successfully on
Python 3.14/Windows. The Vercel function also runs Python 3.14 (`.python-version`).
