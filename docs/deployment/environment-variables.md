# Environment variables

The backend reads its settings from the environment (`backend/app/core/config.py`, Pydantic
Settings, case-insensitive). A local `.env` is read in development only and is git-ignored.
**Every unset variable keeps the local development behaviour.** `APP_ENV=production` switches
the defaults marked *prod default*, and the API refuses to start on an unsafe combination.

Production values live in the Vercel project (Settings → Environment Variables, or
`vercel env`), separately for Production and Preview. The exact list for Vercel is in
[vercel.md](vercel.md#environment-variables-names-only-values-live-in-vercel).

## Backend

| Variable | Secret | Local default | Production (Vercel) | Meaning |
|---|---|---|---|---|
| `APP_ENV` | no | `development` | `production` | Turns on the production defaults and start-up guards |
| `DATABASE_URL` | **yes** (contains the password) | `sqlite:///./data/dev.db` | injected by the Neon integration (pooled URL) | `postgres://` and `postgresql://` are converted to `postgresql+psycopg://` (psycopg 3). Production refuses SQLite. |
| `DATABASE_URL_UNPOOLED` | **yes** | unset | injected by the Neon integration | Direct URL, used by `scripts/vercel_db.py` (migrations, import), not by the app |
| `ADMIN_TOKEN` | **yes** | unset | sensitive variable, different for Production and Preview | Operator secret for writes. At least 32 characters in production. Surrounding whitespace is ignored. |
| `ADMIN_TOKEN_PREVIOUS` | **yes** | unset | unset (only during a rotation) | Old token, still accepted while a rotation is in progress |
| `CORS_ORIGINS` | no | Vite dev URLs | `https://smart-port-marsa-maroc.vercel.app` | Comma-separated browser origins. Production refuses an empty value or a wildcard. |
| `WRITE_PROTECTION` | no | off | *prod default*: on | Writes need the admin token |
| `DOCS_ENABLED` | no | on | *prod default*: off | `/api/v1/docs`, `/redoc`, `/openapi.json` |
| `MAX_SOLVER_TIME_S` | no | no limit (the request schema allows up to 600) | *prod default* 60 | Larger CP-SAT `time_limit_s` values (per solver phase) are refused with 422 |
| `MAX_TRAINING_EPISODES` | no | no limit (the request schema allows up to 200) | *prod default* 40 | Larger values of `episodes` (simulated 30-day training scenarios) are refused with 422 |
| `RATE_LIMIT_ENABLED` | no | off | *prod default*: on | Per-client-IP sliding windows (per function instance) |
| `RATE_LIMIT_READS_PER_MINUTE` | no | 600 | 600 | Reads, plus twin-playback controls |
| `RATE_LIMIT_WRITES_PER_MINUTE` | no | 30 | 30 | Writes without protection, or without a valid token |
| `RATE_LIMIT_ADMIN_WRITES_PER_MINUTE` | no | 240 | 240 | Writes with a valid token (Lab batches, demo script) |
| `RATE_LIMIT_AUTH_FAILURES_PER_MINUTE` | no | 5 | 5 | Then 429 for a minute, even with the right token |
| `TRUSTED_PROXY_HOPS` | no | 0 (direct peer) | `1` | Which `X-Forwarded-For` entry is the client IP (counted from the right) |
| `MODEL_STORAGE` | no | `filesystem` | `database` (enforced on Vercel) | `database`: trained model files in table `ml_artifacts` instead of `MODELS_DIR` |
| `TWIN_SESSION_STORE` | no | `memory` | `database` (enforced on Vercel) | `database`: Digital Twin playback sessions in `twin_playback_sessions` |
| `MODELS_DIR` | no | `data/models` | unused | Trained model files (joblib) with `MODEL_STORAGE=filesystem` |
| `DB_POOL_SIZE` / `DB_MAX_OVERFLOW` | no | `5` / `10` | `2` / `3` | SQLAlchemy pool per process (PostgreSQL) |
| `DB_POOL_RECYCLE_S` | no | `-1` (never) | `240` | Recycle older connections |
| `DB_CONNECT_TIMEOUT_S` | no | `3` | `10` | PostgreSQL connect timeout (a scaled-to-zero Neon compute takes about 1 s to wake) |
| `DB_PREPARED_STATEMENTS` | no | `true` | `false` | `false` behind a transaction pooler (PgBouncer, Neon pooled URL) |
| `VERCEL` | no | unset | `1` (set by Vercel) | With `APP_ENV=production`, requires both stores above to be `database` |
| `FRONTEND_DIST` | no | unset | unset | Serve a Vite build from the API too (desktop launcher only) |
| `TASK_MODE` | no | `sync` | `sync` | `celery` is reserved and not implemented |
| `REDIS_URL` | no | `redis://localhost:6379/0` | unset (unused) | Only for the reserved `celery` mode |
| `LOG_LEVEL` | no | `INFO` | `INFO` | Python log level |
| `APP_DEBUG` | no | `false` | `false` (production refuses `true`) | Never renders tracebacks to clients either way |
| `DB_ECHO` | no | `false` | `false` | SQL logging, development only |
| `API_V1_PREFIX` | no | `/api/v1` | `/api/v1` | API path prefix |

The Neon integration also injects `PG*` and `POSTGRES_*` variables; the app does not read them.

## Frontend, build time

Every `VITE_*` value is compiled into the **public** JavaScript bundle, so none of them may be
secret. The admin token is never a build variable: the operator types it in the browser, and
it stays in memory.

| Variable | Production value | Meaning |
|---|---|---|
| `VITE_API_BASE_URL` | **not set** | Where the browser calls the API. Unset means same-origin `/api/v1` (Vercel rewrites; locally, the Vite proxy). Only for a frontend hosted on another origin than the API. |
| `VITE_API_PROXY_TARGET` | not used | Dev server proxy target only (default `http://localhost:8000`) |

## Rules

* Secrets live **only** in Vercel environment variables (or a local, git-ignored `.env`).
  Files pulled with `vercel env pull` are git-ignored (`.env*`); delete them after use.
* Never paste the admin token into a ticket, chat, commit, screenshot or URL. Keep it in a
  password manager. Sensitive Vercel variables cannot be read back from the dashboard.
* A changed variable takes effect on the next deployment.
