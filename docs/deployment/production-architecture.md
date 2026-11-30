# Production architecture (Vercel + Neon PostgreSQL)

Status: **deployed** at https://smart-port-marsa-maroc.vercel.app (production branch `master`).
How to deploy, configure and verify it: [vercel.md](vercel.md). All terminal data is synthetic;
this is not a Marsa Maroc system.

## 1. What the repository actually needs

| Component | Implemented? | In production |
|---|---|---|
| React + TypeScript + Vite + Tailwind | yes | static files on Vercel's CDN (service `web`) |
| FastAPI + Pydantic + SQLAlchemy + Alembic | yes | one Vercel Python Function (service `api`) |
| PostgreSQL | yes (4 Alembic revisions) | Neon, provisioned through the Vercel Marketplace |
| SimPy, OR-Tools CP-SAT, scikit-learn, XGBoost | yes, run inside the API process | same API function |
| Celery | **no** (`TASK_MODE=celery` is reserved, no worker or task exists) | **not deployed** |
| Redis | only used by the health check of the reserved mode | **not deployed** |

## 2. Architecture

```
 Browser ──HTTPS──► smart-port-marsa-maroc.vercel.app   (one origin, vercel.json rewrites)
                      │
                      ├── /api, /api/*  ──► service "api": Vercel Python Function (fra1)
                      │                       FastAPI (backend/app/main.py via vercel_app.py)
                      │                        ├ AccessGuard: public reads, admin-token writes, limits
                      │                        ├ SimPy, CP-SAT, ML training / prediction
                      │                        │  (synchronous, inside the request, bounded)
                      │                        └ model files + twin sessions → PostgreSQL tables
                      │                                │ TLS, pooled connection string (PgBouncer)
                      │                                ▼
                      │                       Neon PostgreSQL (AWS Frankfurt), resource smartport-db
                      │
                      └── everything else ──► service "web": Vite build on the CDN,
                                              index.html fallback for React Router deep links
```

The function runs in `fra1` (Frankfurt), the same region as the database. The frontend calls
the API on the same origin (`/api/v1`), so no CORS request is needed and `VITE_API_BASE_URL`
is not set. Neon is provider-managed infrastructure connected through environment variables;
it is not a database hosted by Vercel.

### Why shared state lives in the database

A Vercel Function has no persistent filesystem, and concurrent requests may run on different,
short-lived instances. Two things that a single long-lived server keeps locally are therefore
stored in PostgreSQL (migration `da8e3386dc6c`, additive):

| State | Locally (default) | On Vercel (enforced at start-up) |
|---|---|---|
| Trained-model files (joblib) | `MODELS_DIR` on disk | table `ml_artifacts` (`MODEL_STORAGE=database`), checked by SHA-256 when loaded |
| Digital Twin playback sessions | process memory | table `twin_playback_sessions` (`TWIN_SESSION_STORE=database`), idle sessions pruned after 12 h |

With `VERCEL=1` (set by the platform) and `APP_ENV=production`, the API refuses to start unless
both settings are `database`, so a deployment can never silently lose models or sessions.

### Long-running work

Simulation, planning and training run inside the HTTP request (`TASK_MODE=sync`). The function
may run for at most **300 s** (Hobby plan; `maxDuration` in `vercel.json`). The work is bounded
to fit:

| Work | Production bound | Fits in 300 s because |
|---|---|---|
| CP-SAT planning | `MAX_SOLVER_TIME_S=60` per solver phase. BAP and INTEGRATED have one phase; BAP_QCAP has two. | at most about 2 minutes of solver time plus model building |
| ML training | `MAX_TRAINING_EPISODES=40` simulated 30-day episodes, then baseline, linear, random-forest and XGBoost candidates per task | measured about 1 s per episode on one core |
| One simulation run | a single SimPy run of the dataset horizon: about 0.6 s for 1,000 visits (experiment M8-2) | far below the limit |

A request over a limit is **refused with HTTP 422 and the reason**, never silently shortened.
If the limits were raised beyond what fits, Vercel would end the request with
`504 FUNCTION_INVOCATION_TIMEOUT`. Simulation and optimisation runs commit a `RUNNING` row first,
so a killed run stays visible as `RUNNING`; a killed training run stores nothing (models and
files are committed together at the end). A background queue is not implemented.

**Solver outcomes are reported exactly.** The CP-SAT status is mapped in
`intelligence/optimization/solvers/cpsat.py`:
* `OPTIMAL`: optimality proven.
* `FEASIBLE`: a solution was found and the search ended before the time limit.
* `TIME_LIMIT`: the time limit was reached. **If a solution was found, the plan is returned,
  verified by the independent feasibility checker and stored**, with its gap. It is a valid
  plan whose optimality is not proven.
* `INFEASIBLE` / `UNKNOWN` / `MODEL_INVALID`: no plan, with diagnostics where available.

Every run stores `runtime_s`, `solver_status`, and each phase's status, gap and `wall_time_s`.
They are visible in `GET /optimizations/{id}` and in the Optimization Center.

**ML training limit.** The training pipeline really is episode-based: `episodes` is the number
of synthetic 30-day terminal scenarios that are simulated to build the leakage-safe training
set (`TrainingDataSpec`). The models themselves (baselines, linear models, random forest,
XGBoost) are ordinary scikit-learn / XGBoost estimators. Episodes are therefore the natural
resource limit: they determine the simulation time and the size of the training set.

## 3. Security

| Measure | Where | Behaviour in production |
|---|---|---|
| Public read-only access | `app/core/security.py` (`AccessGuard`) | GET / HEAD / OPTIONS are open: dashboards, KPIs, runs, analytics, twin replay |
| Protected writes | same | POST / PUT / PATCH / DELETE need `Authorization: Bearer <ADMIN_TOKEN>`. Missing: 401 `admin_token_required`. Wrong: 403 `admin_token_invalid`. This covers data generation, datasets, CRUD, CSV import, simulations, optimisations, training, model activation, predictions and every delete. |
| Open playback | same | only the Digital Twin playback session endpoints accept writes without the token. They control replays and change no terminal data, run or model. |
| Token handling | server: `ADMIN_TOKEN` (sensitive Vercel variable), `ADMIN_TOKEN_PREVIOUS` for rotation; browser: `store/accessStore.ts` | The token is compared in constant time and never logged or returned. In the browser it is held in memory only (no storage, no cookie, no `VITE_` variable), sent only on writes, and only over HTTPS or to localhost. Production and Preview have different tokens. |
| Rate limits | `AccessGuard` | Per client IP and per function instance: 600 reads, 30 unauthenticated writes, 240 operator writes, 5 failed sign-ins per minute. Over the limit: 429 with `Retry-After`. Health probes are exempt. |
| Client IP | `TRUSTED_PROXY_HOPS=1` | read from the right-hand end of `X-Forwarded-For`, which Vercel sets, so a client cannot spoof it |
| Start-up guards | `Settings._production_guards` | refuses SQLite, a missing or wildcard CORS origin, a missing or short (< 32 characters) admin token, `APP_DEBUG=true`, and on Vercel any non-database model or session store. Only setting names are reported, never values. |
| API documentation | `DOCS_ENABLED` | hidden in production (`/docs`, `/redoc` and `/openapi.json` return 404) |
| CORS | `CORS_ORIGINS` | the production origin only (the site itself is same-origin) |
| Errors | `app/core/errors.py` | JSON envelope with a request id; stack traces stay in the server logs |
| Input validation | Pydantic schemas | unknown fields rejected, ranges enforced; business rules give 422 |
| Database access | Neon | TLS required; credentials only in Vercel environment variables, connected to **Production only** (previews have no database) |
| Response headers | `vercel.json` | `X-Frame-Options: DENY`, `nosniff`, `Referrer-Policy`, `Permissions-Policy`; immutable caching of hashed `/assets` |
| Uploaded files | `.vercelignore` (allowlist) | `.env*`, `data/` (SQLite, model files), tests and tooling are never uploaded |

**Limits of this design.** It uses one shared operator secret, not user accounts: there are no
per-user audit trails and no roles. Anyone holding the token is an administrator. That is
proportionate to a single-operator academic demonstration on synthetic data. A multi-user
deployment would need an identity provider (OIDC) and per-user authorisation.

## 4. Data, persistence and backups

* **PostgreSQL (Neon) is the only store of record** in production: terminal data, runs, KPIs,
  events, the model registry, model files and playback sessions.
* The production database was filled once from the local SQLite file `data/dev.db` with the
  verified import of `scripts/vercel_db.py` (all 19 tables and 22 model files checked by count
  and checksum). The SQLite file was opened read-only and is unchanged.
* **Backups:** Neon's point-in-time restore (window depends on the Neon plan), plus a logical
  export before every migration. Procedures: [database-migration.md](database-migration.md).

## 5. Cost

| Item | Plan | Monthly cost |
|---|---|---|
| Vercel project (frontend + API function) | Hobby | $0 |
| Neon PostgreSQL `smartport-db` | Free (`free_v3`): 1 GB storage, 100 compute-unit hours per project | $0 |
| **Total** | | **$0** |

Hobby is for personal, non-commercial projects only. A commercial use needs Vercel Pro (which
also raises the function limit to 800 s). Neon's free compute scales to zero when idle; the
first query afterwards waits about a second for it to wake (`DB_CONNECT_TIMEOUT_S=10`).

## 6. Known limitations

* **Rate limits are per function instance.** Concurrent instances do not share counters, so the
  effective limit is higher. For a hard global limit, add a Vercel Firewall rate-limit rule on
  `/api/` writes.
* **Cold starts.** The first request after an idle period imports OR-Tools, SciPy, pandas,
  scikit-learn and XGBoost: about 7 s measured. Later requests take 0.3–1 s.
* **Previews have no database** (by design, see [vercel.md](vercel.md)): their API refuses to
  start, so a preview can never change production data.
* **Schema migrations run from a workstation** over TCP 5432 ([database-migration.md](database-migration.md)),
  never at request time.

Sources for the platform facts:
* [Vercel Functions limits](https://vercel.com/docs/functions/limitations)
* [Vercel Services](https://vercel.com/docs/services)
* [Neon pricing](https://neon.com/pricing)
