# Production architecture (Render)

Status: **prepared, not deployed.** Everything below is configured in the repository
(`render.yaml`, `backend/start-production.sh`, production settings), but no Render resource
exists yet. All terminal data is synthetic; this is not a Marsa Maroc system.

## 1. What the repository actually needs

| Component | Implemented? | In production |
|---|---|---|
| React + TypeScript + Vite + Tailwind | yes | static site (CDN) |
| FastAPI + Pydantic + SQLAlchemy + Alembic | yes | Docker web service |
| PostgreSQL | yes (3 Alembic revisions) | Render managed PostgreSQL |
| SimPy, OR-Tools CP-SAT, scikit-learn, XGBoost | yes, run inside the API process | same API service |
| Celery | **no** (`TASK_MODE=celery` is reserved, no worker or task exists) | **not deployed** |
| Redis | only used by the health check of the reserved mode | **not deployed** (no Key Value instance) |
| Docker / Compose | Dockerfiles + a development compose file | the backend Dockerfile is reused; compose is **not** used in production |

## 2. Architecture

```
                         ┌──────────────────────────────────────────────┐
 Browser ──HTTPS──────►  │ smartport-web   Render Static Site (CDN)      │
   │                     │ frontend/dist, rewrite /* → /index.html       │
   │                     └──────────────────────────────────────────────┘
   │  fetch  https://smartport-api.onrender.com/api/v1/…   (CORS: only the web origin)
   ▼
 ┌────────────────────────────────────────────────────────────────────────┐
 │ smartport-api   Render Web Service (Docker, Frankfurt, 1c-2g, 1 inst.)  │
 │  uvicorn, 1 process → FastAPI                                           │
 │   ├ AccessGuard middleware: public reads, admin-token writes, limits    │
 │   ├ SimPy simulation, CP-SAT planning, ML training / prediction         │
 │   │  (synchronous, inside the request, bounded by production limits)    │
 │   └ Digital Twin playback sessions + rate-limit windows (in memory)     │
 │  disk smartport-models (1 GB) at /srv/data → MODELS_DIR=/srv/data/models │
 └───────────────────────────────┬────────────────────────────────────────┘
                                 │ private network (internal connection string)
                                 ▼
 ┌────────────────────────────────────────────────────────────────────────┐
 │ smartport-db    Render PostgreSQL 17 (Frankfurt), no public access       │
 │  (ipAllowList: []), point-in-time recovery on paid plans                │
 └────────────────────────────────────────────────────────────────────────┘
```

All three resources are in the same region (Frankfurt, the closest Render region to
Casablanca). The API reaches the database over Render's private network; the database
accepts no connection from the internet. The browser necessarily reaches the API over the
public internet, with HTTPS (TLS is terminated by Render).

### Services and responsibilities

| Service | Type / plan | Responsibility | Build / start |
|---|---|---|---|
| `smartport-web` | Static Site (free) | Serves the React build. All data comes from the API. | `npm ci && npm run build` in `frontend/`, publishes `dist/` |
| `smartport-api` | Web Service, Docker, `1c-2g`, 1 instance, 1 GB disk | REST API, access control, simulation, optimisation, ML, digital twin | image from `backend/Dockerfile`; pre-deploy `alembic -c backend/alembic.ini upgrade head`; start `sh backend/start-production.sh` |
| `smartport-db` | PostgreSQL, `0.1c-256mb` | Every stored entity, run, KPI, event and the model registry | managed by Render |

### Why the API plan is `1c-2g` and not the 512 MB plan

The local demo (training plus CP-SAT planning) peaked at **513 MB** of process memory, measured
on the development machine. A 512 MB instance would be killed by the memory limit under that
load, so the smallest safe size is the 2 GB plan.

### Why one instance and one process

Two pieces of state are kept in memory on purpose:
* Digital Twin playback sessions (`PlaybackManager`, at most 64);
* the rate-limit windows.

A second instance or `--workers 2` would not share them: a replay could jump between
processes, and limits would be per process. Render also cannot scale a service that has a
disk. One process still serves users concurrently: FastAPI runs synchronous endpoints in a
thread pool, so a running simulation does not block reads.

### Long-running work

Simulation, planning and training run inside the HTTP request (`TASK_MODE=sync`). This is
acceptable here because the work is bounded:

| Work | Production bound | Render HTTP limit |
|---|---|---|
| CP-SAT planning | `MAX_SOLVER_TIME_S=60` per solver phase. BAP and INTEGRATED have one phase; BAP_QCAP has two, so at most about 2 minutes of solver time plus model building. | 100 minutes |
| ML training | `MAX_TRAINING_EPISODES=40` simulated 30-day episodes, then baseline, linear, random-forest and XGBoost candidates per task | 100 minutes |
| One simulation run | a single SimPy run of the dataset horizon: about 0.6 s for 1,000 visits (experiment M8-2) | 100 minutes |

A request over a limit is **refused with HTTP 422 and the reason**, never silently shortened.
A background queue (Celery with Redis, and a Render Background Worker) would only be needed if
these limits were raised far beyond the request timeout. It is not implemented, and none is
deployed.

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
resource limit: they determine the simulation time and the size of the training set. No
artificial notion of episodes was introduced.

## 3. Security

| Measure | Where | Behaviour in production |
|---|---|---|
| Public read-only access | `app/core/security.py` (`AccessGuard`) | GET / HEAD / OPTIONS are open: dashboards, KPIs, runs, analytics, twin replay |
| Protected writes | same | POST / PUT / PATCH / DELETE need `Authorization: Bearer <ADMIN_TOKEN>`. Missing: 401 `admin_token_required`. Wrong: 403 `admin_token_invalid`. This covers data generation, datasets, CRUD, CSV import, simulations, optimisations, training, model activation, predictions and every delete. |
| Open playback | same | only the Digital Twin playback session endpoints accept writes without the token. They control in-memory replays and change no stored data. |
| Token handling | server: `ADMIN_TOKEN` (generated by Render), `ADMIN_TOKEN_PREVIOUS` for rotation; browser: `store/accessStore.ts` | The token is compared in constant time and never logged or returned. In the browser it is held in memory only (no storage, no cookie, no `VITE_` variable), sent only on writes, and only over HTTPS or to localhost. |
| Rate limits | `AccessGuard` | Per client IP: 600 reads, 30 unauthenticated writes, 240 operator writes, 5 failed sign-ins per minute. Over the limit: 429 with `Retry-After`. Health probes are exempt. |
| Client IP | `TRUSTED_PROXY_HOPS=1` | read from the right-hand end of `X-Forwarded-For`, so a client cannot spoof it |
| Start-up guards | `Settings._production_guards` | refuses SQLite, a missing or wildcard CORS origin, a missing or short (< 32 characters) admin token, and `APP_DEBUG=true`. Only setting names are reported, never values. |
| API documentation | `DOCS_ENABLED` | hidden in production (`/docs`, `/redoc` and `/openapi.json` return 404) |
| CORS | `CORS_ORIGINS` | only the static site's origin |
| Errors | `app/core/errors.py` | JSON envelope with a request id; stack traces stay in the server logs |
| Input validation | Pydantic schemas | unknown fields rejected, ranges enforced; business rules give 422 |
| Database exposure | `ipAllowList: []` | no public network access to PostgreSQL |
| Static-site headers | `render.yaml` | `X-Frame-Options: DENY`, `nosniff`, `Referrer-Policy`, `Permissions-Policy` |

**Limits of this design.** It uses one shared operator secret, not user accounts: there are no
per-user audit trails and no roles. Anyone holding the token is an administrator. That is
proportionate to a single-operator academic demonstration on synthetic data. A multi-user
deployment would need an identity provider (OIDC) and per-user authorisation.

## 4. Data, persistence and backups

* **PostgreSQL is the only store of record.** Local SQLite (`data/dev.db`) is development data
  and is never copied to production. Production starts empty, and the demo data is generated
  again with `scripts/demo.py` (see the deployment guide).
* **Model files** (joblib, about 7 MB per training run) live on the persistent disk
  `/srv/data/models`. The database registry stores their paths. If the disk were lost, the
  models would have to be retrained; nothing else depends on the disk.
* **Backups.** Render's paid PostgreSQL plans include point-in-time recovery: 3 days on Hobby
  workspaces, 7 on Pro. Recovery creates a new database. In addition, take a logical export
  from the Render Dashboard before every migration and once a month, and keep a copy off
  Render. Procedures: [database-migration.md](database-migration.md).

## 5. Expected cost (indicative, November 2026)

Check render.com/pricing before buying: plans and prices change.

| Item | Plan | Indicative monthly cost |
|---|---|---|
| `smartport-web` | Static Site | $0 |
| `smartport-api` | Web Service 2 GB / 1 CPU | about $25 |
| disk | 1 GB × $0.25 | about $0.25 |
| `smartport-db` | smallest paid PostgreSQL (256 MB) plus storage | about $6–7 |
| Render workspace | Hobby | $0 |
| **Total** | | **about $32 per month** |

An all-free setup is **not viable** for this application:
* the free web service has 512 MB, below the measured 513 MB peak;
* it sleeps after 15 minutes without traffic;
* it cannot have a disk, so trained models would be lost;
* the free PostgreSQL database expires after 30 days.

To stop most costs between demonstrations, suspend `smartport-api` in the Dashboard. The
database keeps billing as long as it exists.

**Alternative considered: Railway.** Usage-based pricing would probably cost less (roughly
$8–15/month at this load), but its 15-minute HTTP limit is too short for the synchronous jobs
if the limits are raised, and PostgreSQL there is a template on a volume rather than a managed
service with point-in-time recovery.

## 6. Known limitations and open points

* **The Docker image has never been built.** Docker was not available on the development
  machine, so Render's first build will be the first real build. Every pinned Python
  dependency was checked earlier to have a Linux wheel for CPython 3.14.
* **Disk ownership is unverified.** The API runs as the unprivileged user `uid 10001`. If
  Render mounts the disk owned by root, model training cannot write there. The start script
  logs `model storage … is NOT writable` in that case; the remedy is in the deployment guide,
  §7.
* **One proxy hop is assumed.** `TRUSTED_PROXY_HOPS=1` assumes Render's load balancer appends
  exactly one `X-Forwarded-For` entry. Verify it after the first deploy (deployment guide, §7).
* **Single instance.** No horizontal scaling and no zero-downtime deploys (because of the
  disk): each deploy causes a short interruption.

Sources for the platform facts:
* [Render pricing](https://render.com/pricing)
* [Render free tier](https://render.com/docs/free)
* [Render Postgres backups](https://render.com/docs/postgresql-backups)
* [Render Blueprint reference](https://render.com/docs/blueprint-spec)
* [Render persistent disks](https://render.com/docs/disks)
* [Railway pricing](https://docs.railway.com/pricing/plans)
