# Environment variables

The backend reads its settings from the environment (`backend/app/core/config.py`, Pydantic
Settings, case-insensitive). A local `.env` is read in development only and is git-ignored.
**Every unset variable keeps the local development behaviour.** `APP_ENV=production` switches
the defaults marked *prod default*, and the API refuses to start on an unsafe combination.

## Backend (`smartport-api`)

| Variable | Secret | Local default | Production (`render.yaml`) | Meaning |
|---|---|---|---|---|
| `APP_ENV` | no | `development` | `production` | Turns on the production defaults and start-up guards |
| `DATABASE_URL` | **yes** (contains the password) | `sqlite:///./data/dev.db` | from `smartport-db`, property `connectionString` (internal URL) | `postgres://` and `postgresql://` are converted to `postgresql+psycopg://` (psycopg 3). Production refuses SQLite. |
| `ADMIN_TOKEN` | **yes** | unset | `generateValue: true` (256-bit random) | Operator secret for writes. At least 32 characters in production. |
| `ADMIN_TOKEN_PREVIOUS` | **yes** | unset | unset (only during a rotation) | Old token, still accepted while a rotation is in progress |
| `CORS_ORIGINS` | no | Vite dev URLs | `sync: false`: e.g. `https://smartport-web.onrender.com` | Comma-separated browser origins. Production refuses an empty value or a wildcard. |
| `WRITE_PROTECTION` | no | off | *prod default*: on | Writes need the admin token |
| `DOCS_ENABLED` | no | on | `false` | `/api/v1/docs`, `/redoc`, `/openapi.json` |
| `MAX_SOLVER_TIME_S` | no | no limit (the request schema allows up to 600) | `60` (*prod default* 60) | Larger CP-SAT `time_limit_s` values (per solver phase) are refused with 422 |
| `MAX_TRAINING_EPISODES` | no | no limit (the request schema allows up to 200) | `40` (*prod default* 40) | Larger values of `episodes` (simulated 30-day training scenarios) are refused with 422 |
| `RATE_LIMIT_ENABLED` | no | off | *prod default*: on | Per-client-IP sliding windows |
| `RATE_LIMIT_READS_PER_MINUTE` | no | 600 | 600 | Reads, plus twin-playback controls |
| `RATE_LIMIT_WRITES_PER_MINUTE` | no | 30 | 30 | Writes without protection, or without a valid token |
| `RATE_LIMIT_ADMIN_WRITES_PER_MINUTE` | no | 240 | 240 | Writes with a valid token (Lab batches, demo script) |
| `RATE_LIMIT_AUTH_FAILURES_PER_MINUTE` | no | 5 | 5 | Then 429 for a minute, even with the right token |
| `TRUSTED_PROXY_HOPS` | no | 0 (direct peer) | `1` | Which `X-Forwarded-For` entry is the client IP (counted from the right) |
| `MODELS_DIR` | no | `data/models` | `/srv/data/models` (persistent disk) | Trained model files (joblib) |
| `TASK_MODE` | no | `sync` | `sync` | `celery` is reserved and not implemented |
| `REDIS_URL` | no | `redis://localhost:6379/0` | unset (unused) | Only for the reserved `celery` mode |
| `LOG_LEVEL` | no | `INFO` | `INFO` | Python log level |
| `APP_DEBUG` | no | `false` | `false` (production refuses `true`) | Never renders tracebacks to clients either way |
| `DB_ECHO` | no | `false` | `false` | SQL logging, development only |
| `API_V1_PREFIX` | no | `/api/v1` | `/api/v1` | API path prefix |
| `PORT` | no | 8000 (Dockerfile) | set by Render | Port uvicorn listens on (`start-production.sh`) |

### Serverless (Vercel) settings

Defaults keep the local / Docker / Render behaviour. Values for Vercel are in
[vercel.md](vercel.md#environment-variables-names-only-values-live-in-vercel).

| Variable | Secret | Default | Meaning |
|---|---|---|---|
| `MODEL_STORAGE` | no | `filesystem` | `database`: trained model files in table `ml_artifacts` instead of `MODELS_DIR` |
| `TWIN_SESSION_STORE` | no | `memory` | `database`: Digital Twin playback sessions in `twin_playback_sessions` |
| `VERCEL` | no | unset (set to `1` by Vercel) | with `APP_ENV=production`, both settings above must be `database` |
| `DB_POOL_SIZE` / `DB_MAX_OVERFLOW` | no | `5` / `10` | SQLAlchemy pool per process (PostgreSQL) |
| `DB_POOL_RECYCLE_S` | no | `-1` (never) | recycle older connections |
| `DB_CONNECT_TIMEOUT_S` | no | `3` | PostgreSQL connect timeout |
| `DB_PREPARED_STATEMENTS` | no | `true` | `false` behind a transaction pooler (PgBouncer, Neon pooled URL) |

Only used by the development `docker-compose.yml`: `POSTGRES_USER`, `POSTGRES_PASSWORD`,
`POSTGRES_DB`, `POSTGRES_HOST_PORT`, `REDIS_HOST_PORT`.

## Frontend (`smartport-web`), build time

Every `VITE_*` value is compiled into the **public** JavaScript bundle, so none of them may be
secret. The admin token is never a build variable: the operator types it in the browser, and
it stays in memory.

| Variable | Production value | Meaning |
|---|---|---|
| `VITE_API_BASE_URL` | `sync: false`: e.g. `https://smartport-api.onrender.com/api/v1` | Where the browser calls the API. Unset locally (same-origin `/api/v1` through the Vite proxy). |
| `NODE_VERSION` | `24` | Node version used by Render to build |
| `VITE_API_PROXY_TARGET` | not used | Dev server proxy target only |

## Rules

* Secrets live **only** in the Render Dashboard (or a local, git-ignored `.env`). `render.yaml`
  contains no secret: `ADMIN_TOKEN` is generated by Render, and `DATABASE_URL` is injected from
  the database.
* Never paste the admin token into a ticket, chat, commit, screenshot or URL. To read it, open
  Render Dashboard → smartport-api → Environment.
* Changing a variable in the Dashboard triggers a redeploy of that service. For the static
  site, a changed `VITE_API_BASE_URL` takes effect only after a rebuild.
