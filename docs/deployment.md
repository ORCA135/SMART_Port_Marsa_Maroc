# Deployment guide

The platform runs in two ways:

* **Production on Vercel**: the React frontend and the FastAPI API on one origin, with Neon
  PostgreSQL. Live at https://smart-port-marsa-maroc.vercel.app.
* **Locally**: the desktop launcher or uvicorn + Vite, on SQLite or a local PostgreSQL.

Every job runs inside the request (`TASK_MODE=sync`, the only implemented mode). Redis is not
needed; it is only health-checked in the reserved `celery` mode. All data is synthetic.

## 1. Production (Vercel + Neon)

| Document | Content |
|---|---|
| [deployment/vercel.md](deployment/vercel.md) | project settings, variables, first deployment, redeploys, token rotation, limits |
| [deployment/production-architecture.md](deployment/production-architecture.md) | architecture, shared state, job bounds, security model, cost, limitations |
| [deployment/database-migration.md](deployment/database-migration.md) | migrations, SQLite import, demo data, backups and restore |
| [deployment/environment-variables.md](deployment/environment-variables.md) | every setting, local default and production value |

Merging into `master` deploys production. Schema migrations run from a workstation before the
merge, never at request time.

## 2. Locally

### Desktop launcher (Windows)

Double-click `Smart Port Digital Twin.bat`. It applies the migrations and serves the API and
the built interface on one port (`http://127.0.0.1:8765`). See the [README](../README.md#quick-start).

### Development servers

Requirements: Python 3.14, Node 24, and SQLite (default) or PostgreSQL 16+.

```powershell
python -m venv .venv; .\.venv\Scripts\Activate.ps1
pip install -r backend/requirements/dev.txt; pip install -e . --no-deps
copy .env.example .env      # SQLite by default; set DATABASE_URL for PostgreSQL
alembic -c backend/alembic.ini upgrade head
uvicorn app.main:app --port 8000

cd frontend; npm ci; npm run dev            # http://localhost:5173, proxies /api to :8000
```

`scripts/dev-postgres.ps1` starts a private PostgreSQL cluster on port 54329 from any local
PostgreSQL binaries, without touching an existing installation.

Demonstration data: `python scripts/demo.py` (see [demo.md](demo.md)).

Run **one** uvicorn process: with the local defaults, Digital Twin playback sessions and the
rate limits are kept in memory, so extra `--workers` would not share them. Requests run in a
thread pool, so one process still serves other users while a simulation or a plan is computed.
(On Vercel, sessions and model files are stored in the database instead.)

## 3. Configuration (environment variables)

| Variable | Default | Meaning |
|---|---|---|
| `DATABASE_URL` | `sqlite:///./data/dev.db` | SQLAlchemy URL. PostgreSQL in production. |
| `APP_ENV` | `development` | `development`, `test` or `production` |
| `LOG_LEVEL` | `INFO` | Python log level |
| `CORS_ORIGINS` | Vite dev URLs | Comma-separated browser origins allowed to call the API |
| `MODELS_DIR` | `data/models` | Where trained model files (joblib) are written (`MODEL_STORAGE=filesystem`) |
| `TASK_MODE` | `sync` | `sync` (in-process, implemented). `celery` is reserved: no worker exists, jobs still run in-process, `/health` checks Redis, and a warning is logged |
| `REDIS_URL` | `redis://localhost:6379/0` | Redis, health-checked in `celery` mode only |
| `VITE_API_PROXY_TARGET` | `http://localhost:8000` | Dev server only: where `/api` is proxied |

Production, security and serverless settings: [deployment/environment-variables.md](deployment/environment-variables.md).
Secrets live only in `.env` (git-ignored) locally and in Vercel environment variables in
production. `.env.example` contains placeholders.

## 4. Security notes

* Input validation: Pydantic models validate every request (ranges, enums, unknown fields are
  rejected). Business rules return 422 (rule violated) or 409 (conflict, locked dataset) with
  explanations. Unexpected errors return a generic message with a request id; stack traces are
  only logged server side.
* Locally (the default `APP_ENV=development`) there is no authentication. With
  `APP_ENV=production` the API becomes publicly read-only: every write needs the operator
  token (`ADMIN_TOKEN`), clients are rate-limited, the OpenAPI docs are hidden, and unsafe
  settings stop the start-up. See
  [deployment/production-architecture.md](deployment/production-architecture.md#3-security).
  This is a shared operator secret, not user accounts.
* Uploaded CSV files are parsed as text and validated row by row. Model files are only ever
  written by the server, never uploaded.
