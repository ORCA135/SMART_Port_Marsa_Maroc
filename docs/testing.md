# Testing strategy and results

## Levels

| Level | Tool | Where | What it guarantees |
|---|---|---|---|
| Unit | pytest | `tests/unit` | Engines in isolation: generator, validation, domain rules, simulation (hand-computed examples, invariants, determinism), KPIs, time series, CP-SAT models (statuses, gaps, infeasibility cores), plan execution, statistics, ML (leakage tests, splits, metrics), twin state machines |
| Integration | pytest + FastAPI TestClient | `tests/integration` | Every endpoint group on **SQLite and PostgreSQL** (`TEST_POSTGRES_URL`), migrations up → down → up, error envelopes, locks, CSV import/export, plan → simulation → twin/timeseries |
| Performance | pytest `-m performance` | `tests/performance` | Generous time bounds for generation and persistence at maximum size (2,000 visits) |
| Component | Vitest + Testing Library | `frontend/src/**/*.test.ts(x)` | Every page inside the real router, with a URL-routed fetch mock that returns the backend's error envelope: request bodies, displayed values, dashes for undefined KPIs, errors, locks, confirmations; pure helpers (statistics, alerts, Gantt geometry, CSV) |
| End-to-end | Playwright (installed Microsoft Edge) | `frontend/e2e` | The full workflow in a real browser against a real backend on a fresh database; fails on any HTTP 5xx or application console error |
| Experiments | scripts | `scripts/experiments` | Verification at scale (M3), solver benchmark (M4), ML evaluation (M5), strategy comparison (M8-1), performance (M8-2) |

## Commands

```powershell
# backend, repository root, venv active
pytest                                   # SQLite (PostgreSQL tests are skipped)
$env:TEST_POSTGRES_URL = "postgresql+psycopg://smartport@127.0.0.1:54329/smartport_test"
pytest                                   # SQLite + PostgreSQL (that database's schema is dropped!)
ruff check . ; ruff format --check .

# frontend
cd frontend
npm test ; npm run typecheck ; npm run build
npm run test:e2e                         # starts its own backend (port 8001, fresh SQLite) and Vite (5174)
```

Stop any running `npm run dev` first: Vite refuses a second dev server for the same project.

`scripts/dev-postgres.ps1 start -PgBin <bin> -DataDir <dir>` provides a throw-away PostgreSQL
cluster on port 54329.

## Results at the end of Milestone 8

| Suite | Result |
|---|---|
| Backend (SQLite + PostgreSQL 16) | **317 passed, 1 skipped**. The skip is the PostgreSQL-only exclusion-constraint test, in its SQLite variant. |
| Frontend component tests | **60 passed** (13 files) |
| Frontend typecheck / build | clean / OK |
| End-to-end (Edge) | **1 passed**: the full workflow in about 32 s |
| Python lint / format | clean |

## Results after the deployment preparation (access control, production settings)

| Suite | Result |
|---|---|
| Backend (SQLite + PostgreSQL) | **353 passed, 1 skipped** (the same SQLite variant as above). New: `tests/unit/test_deployment_config.py`, `tests/integration/test_access_control.py` |
| Frontend component tests | **64 passed** (14 files). New: `OperatorAccess.test.tsx` |
| Frontend typecheck / build | clean / OK |
| End-to-end (Edge) | **1 passed** (development mode, write protection off) |
| Production rehearsal (local) | `APP_ENV=production` API on a separate PostgreSQL database plus a production frontend build, cross-origin: migrations on an empty database; docs 404; anonymous write 401 with CORS headers; wrong token 403; `demo.py` with the token completed in 83 s without any 429; limits refused with 422; browser sign-in, write, sign-out; token absent from logs, bundle and web storage |

## Bugs found by the Milestone 8 integration work (all fixed, each with a regression test)

| Found by | Bug | Fix |
|---|---|---|
| Strategy experiment (M8-1) | The plan executor re-checked closure fits with the *mean* crane productivity and ignored planned cranes, so an OPTIMAL plan visit waited 80 h for a closure to end | Use the plan's occupation window for the closure check, prefer planned cranes (`test_plan_fit_before_a_closure_is_executed_with_the_planned_crane`) |
| End-to-end test | Training with too few episodes for a time-aware split returned **HTTP 500** | Converted to 422 with the explanation (`test_too_few_episodes_is_a_clear_422_not_a_server_error`); UI minimum raised to 12 |
| Documentation review | Analytics group labels printed the whole plan of OPTIMIZED runs | Label by `plan_source` |
| Docker review | No `frontend/.dockerignore` (host `node_modules` would overwrite the image's); host bind mount not writable by the container user; nginx timeout shorter than training and planning requests; `scipy` imported but not pinned | `.dockerignore`, named volume, 600 s proxy timeout, `scipy` pinned |

## Not covered

* The Docker stack itself was not started: Docker is unavailable on the development machine.
  See [deployment.md](deployment.md#verification-status).
* No load or concurrency tests. Latency was measured with sequential requests only.
* Visual regression is checked by screenshots during development, not automated.
