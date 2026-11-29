# Deployment guide

The platform runs as four services: PostgreSQL, FastAPI (backend), nginx serving the React build
(frontend), and Redis. Every job runs inside the request (`TASK_MODE=sync`, the only implemented
mode). Redis is started for a future job queue but unused, except for a health check in the
reserved `celery` mode. All data is synthetic.

## 1. Docker Compose (recommended)

Requirements: Docker Engine 24+ with Compose v2, about 3 GB of disk for the images, and
ports 8080, 8000, 5432 and 6379 free. If a local PostgreSQL already uses 5432 (for example an
Odoo installation), set `POSTGRES_HOST_PORT=5433` in `.env`; `REDIS_HOST_PORT` works the same
way. The backend always reaches the database on the internal compose network, so this only
changes the port exposed to the host.

```bash
cp .env.example .env            # then set a real POSTGRES_PASSWORD (never commit .env)
docker compose up --build -d
docker compose ps               # wait until backend and frontend are "healthy"
```

| URL | What |
|---|---|
| http://localhost:8080 | Web interface (nginx serves the build and proxies `/api` to the backend) |
| http://localhost:8000/api/v1/docs | OpenAPI documentation |
| http://localhost:8000/api/v1/health | Health report (database, task queue) |

What happens at start-up:

1. `db` starts. Its health check (`pg_isready`) gates the backend.
2. `backend` runs `alembic -c backend/alembic.ini upgrade head` (idempotent), then uvicorn. Its
   health check calls `/api/v1/health/ready`, which returns 503 while the database is unreachable.
3. `frontend` starts once the backend is healthy.

Data is kept in two named volumes:

* `pgdata`: the database.
* `appdata`: `/srv/data`, i.e. the trained model files.

A named volume is used rather than a bind mount because the backend runs as the unprivileged
user `uid 10001`.

### Demonstration data

```bash
docker compose exec backend python scripts/demo.py            # about 1–2 minutes
docker compose exec backend python scripts/demo.py --reset    # rebuild from scratch
```

See [demo.md](demo.md) for what it creates and a walkthrough.

### Operations

```bash
docker compose logs -f backend                 # structured logs, one line per request / run
docker compose exec db pg_dump -U smartport smartport > backup.sql
docker compose down                            # stop (volumes kept)
docker compose down -v                         # stop and DELETE all data
```

Upgrading: `git pull && docker compose up --build -d`. Migrations run automatically.

### Verification status

Docker was **not available** on the development machine, so the compose stack has not been
started end to end. What was verified instead:

* The compose file parses, and the service, volume and health-check definitions were reviewed.
* Every pinned Python requirement resolves to a binary wheel for Linux x86-64 and CPython 3.14
  (`pip install --dry-run --only-binary=:all: --platform manylinux…`), so the `pip install`
  step of the backend image has no source builds.
* The exact start-up command of the backend image, `alembic -c backend/alembic.ini upgrade head`
  followed by uvicorn and run from the repository root, was run on a fresh PostgreSQL database.
  The demo script then ran successfully against it.
* `frontend/.dockerignore` keeps the host's `node_modules` out of the image (`npm ci` installs
  the Linux build).

Run `docker compose up --build` once on the target machine before a defence or demo.

## 2. Without Docker (development or a single server)

Requirements: Python 3.14, Node 24, and PostgreSQL 16+ (or SQLite for a quick look).

```powershell
python -m venv .venv; .\.venv\Scripts\Activate.ps1
pip install -r backend/requirements/dev.txt; pip install -e .
copy .env.example .env      # set DATABASE_URL
alembic -c backend/alembic.ini upgrade head
uvicorn app.main:app --port 8000

cd frontend; npm ci; npm run dev            # http://localhost:5173, proxies /api to :8000
```

On a server, run `npm run build` and serve `frontend/dist` with any static web server that
proxies `/api/` to the backend (see `frontend/nginx.conf`). Run **one** uvicorn process and
one instance: Digital Twin playback sessions and the rate limits are kept in memory, so extra
`--workers` or replicas would not share them. Requests run in a thread pool, so one process
still serves other users while a simulation or a plan is computed.

For the public internet deployment on Render (managed PostgreSQL, protected writes, rate
limits), see [deployment/production-architecture.md](deployment/production-architecture.md)
and [deployment/deployment-guide.md](deployment/deployment-guide.md).

`scripts/dev-postgres.ps1` starts a private PostgreSQL cluster on port 54329 from any local
PostgreSQL binaries, without touching an existing installation.

## 3. Configuration (environment variables)

| Variable | Default | Meaning |
|---|---|---|
| `DATABASE_URL` | `sqlite:///./data/dev.db` | SQLAlchemy URL. PostgreSQL in Docker and production. |
| `APP_ENV` | `development` | `development`, `test` or `production` |
| `LOG_LEVEL` | `INFO` | Python log level |
| `CORS_ORIGINS` | Vite dev URLs | Comma-separated browser origins allowed to call the API |
| `MODELS_DIR` | `data/models` | Where trained model files (joblib) are written |
| `TASK_MODE` | `sync` | `sync` (in-process, implemented). `celery` is reserved: no worker exists, jobs still run in-process, `/health` checks Redis, and a warning is logged |
| `REDIS_URL` | `redis://localhost:6379/0` | Redis, health-checked in `celery` mode only |
| `POSTGRES_USER` / `POSTGRES_PASSWORD` / `POSTGRES_DB` | — | Used by the `db` container only |
| `POSTGRES_HOST_PORT` / `REDIS_HOST_PORT` | `5432` / `6379` | Host ports published by docker-compose |
| `VITE_API_PROXY_TARGET` | `http://localhost:8000` | Dev server only: where `/api` is proxied |

Secrets live only in `.env`, which git ignores. `.env.example` contains placeholders.

## 4. Security notes

* Input validation: Pydantic models validate every request (ranges, enums, unknown fields are
  rejected). Business rules return 422 (rule violated) or 409 (conflict, locked dataset) with explanations. Unexpected errors return a
  generic message with a request id; stack traces are only logged server side.
* Locally (the default `APP_ENV=development`) there is no authentication. With
  `APP_ENV=production` the API becomes publicly read-only: every write needs the operator
  token (`ADMIN_TOKEN`), clients are rate-limited, the OpenAPI docs are hidden, and unsafe
  settings stop the start-up. See
  [deployment/production-architecture.md](deployment/production-architecture.md#security).
  This is a shared operator secret, not user accounts.
* Uploaded CSV files are parsed as text and validated row by row. Model files are only ever
  written by the server, never uploaded.
