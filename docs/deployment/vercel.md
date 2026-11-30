# Deploying on Vercel (frontend + FastAPI + PostgreSQL, one origin)

The whole platform runs as **one Vercel project** using **Vercel Services** (Beta on all plans):

| Service | Root | What it is | Public paths |
|---|---|---|---|
| `web` | `frontend/` | the Vite build (static files on Vercel's CDN) | everything except `/api` |
| `api` | repository root | the real FastAPI app (`backend/app/main.py`), one Python Function | `/api`, `/api/*` |

Browser → `https://<project>.vercel.app/...` → top-level rewrites in `vercel.json`:
`/api/(.*)` goes to `api` (FastAPI receives the original path, `/api/v1/...`); everything else
goes to `web`, whose own catch-all rewrite returns `index.html` for React Router deep links.
An unknown `/api/...` path is answered by FastAPI (JSON 404), never by `index.html`. The
frontend calls the same origin (`/api/v1`), so **`VITE_API_BASE_URL` is not set**.

The database is **PostgreSQL from Neon, provisioned through the Vercel Marketplace**. It is
provider-managed infrastructure (Neon runs it, in AWS Frankfurt), connected to the Vercel project
through environment variables; it is not a database hosted by Vercel itself.

## Files

| File | Purpose |
|---|---|
| `vercel.json` | services, public rewrites, security headers, region `fra1`, function `maxDuration` 300 s |
| `vercel_app.py` | Vercel entrypoint: puts `backend/` on `sys.path`, exposes `app.main:app` (unchanged app) |
| `pyproject.toml` | dependencies (dynamic, read from `backend/requirements/base.txt` + `intelligence.txt`) |
| `.python-version` | Python 3.14 (same as local development) |
| `.vercelignore` | allowlist of uploaded files: never `.env*`, `data/` (SQLite, models), venvs, `node_modules` |
| `scripts/vercel_db.py` | `counts`, `migrate` (Alembic), `import-sqlite` (verified SQLite → PostgreSQL copy) |

Local development and the desktop launcher keep their defaults (SQLite or a local PostgreSQL,
model files on disk, in-memory sessions). Architecture and security model:
[production-architecture.md](production-architecture.md); migrations, backups and restore:
[database-migration.md](database-migration.md).

## Vercel project settings

| Setting | Value |
|---|---|
| Root Directory | *(empty: repository root)* |
| Framework Preset | `Services` (the `services` key of `vercel.json` defines each service's build) |
| Build / Install / Output | not set at project level; per service in `vercel.json` (`web`: `npm ci`, `npm run build`, `dist`) |
| Node.js | 26.x (frontend build only) |
| Python | 3.14 (`.python-version`) |
| Fluid Compute | on (default) |
| Function region | `fra1` (`vercel.json`), same region as the database |
| Deployment Protection | Standard (previews require Vercel login; the production domain is public) |
| Database connection | Neon `smartport-db` → Production only |

## Environment variables (names only; values live in Vercel)

Set for **Production** and **Preview** separately (different secrets). Never in `VITE_*`.

| Variable | Production | Preview | Notes |
|---|---|---|---|
| `DATABASE_URL`, `DATABASE_URL_UNPOOLED`, `PG*`, `POSTGRES_*` | injected by the Neon integration | **not set** (the database is connected to Production only, see below) | App uses `DATABASE_URL` (pooled); scripts use `DATABASE_URL_UNPOOLED` |
| `APP_ENV` | `production` | `production` | enables write protection, rate limits, caps, start-up guards |
| `ADMIN_TOKEN` | secret, ≥ 32 chars (sensitive) | a *different* secret | operator sign-in; typed in the browser, never built into the bundle |
| `CORS_ORIGINS` | `https://<project>.vercel.app` (+ custom domain if any) | same value | same-origin calls need no CORS; the guard only refuses empty or `*` |
| `MODEL_STORAGE` | `database` | `database` | trained models in `ml_artifacts` (required on Vercel, enforced) |
| `TWIN_SESSION_STORE` | `database` | `database` | Digital Twin playback sessions in `twin_playback_sessions` (enforced) |
| `TRUSTED_PROXY_HOPS` | `1` | `1` | client IP = right-most `X-Forwarded-For` entry, set by Vercel |
| `DB_POOL_SIZE` / `DB_MAX_OVERFLOW` | `2` / `3` | `2` / `3` | small pool per function instance |
| `DB_PREPARED_STATEMENTS` | `false` | `false` | the pooled Neon endpoint is PgBouncer (transaction mode) |
| `DB_CONNECT_TIMEOUT_S` | `10` | `10` | a scaled-to-zero Neon compute takes ~1 s to wake |
| `DB_POOL_RECYCLE_S` | `240` | `240` | drop idle connections before Neon/PgBouncer does |
| `MAX_SOLVER_TIME_S` | `60` (default) | `60` | 2 solver phases × 60 s fits the 300 s function limit |
| `MAX_TRAINING_EPISODES` | `40` (default) | `40` | measured ~1 s per episode on one core; 40 fits 300 s |

`VERCEL=1` is set by Vercel itself. With it, the API refuses to start unless `MODEL_STORAGE` and
`TWIN_SESSION_STORE` are `database`, so a deployment can never silently lose state.

The Neon integration is connected to **Production only**
(`vercel integration resource connect smartport-db -e production`). Preview and Development
receive no connection string; local development keeps SQLite (`.env`).

**Preview deployments have no database (by design).** Connected to Production and Preview, the
integration gave CLI previews the *production* connection string, even with Neon preview
branching enabled (verified 2026-11-30: a playback session created on a preview was readable
from production). Preview was therefore disconnected. On a preview, the frontend builds and
loads, and the API refuses to start (`DATABASE_URL must point to PostgreSQL`; HTTP 500), so a
preview can never change production data. To test the API on a preview, give Preview its own
database (for example a separate Neon branch or resource with its own `DATABASE_URL`, connected
with `-e preview`), deploy a preview and check isolation: create a session on the preview
(`POST /api/v1/digital-twin/sessions`), `GET` it on production → must be 404, then delete it.

**Network:** migrations and imports connect from a workstation to Neon on TCP **5432**. Some
networks block outgoing 5432 (Neon does not accept PostgreSQL on 443); use another network
(e.g. a phone hotspot) for those commands only.

## First deployment (in order)

1. **Database**: Vercel → Storage → Neon (or `vercel integration add neon --name smartport-db
   --billing-plan free_v3 --meta region=fra1 --meta auth=false -e production`).
2. **Variables**: add the table above with `vercel env add NAME production` / `preview`
   (`--sensitive` for `ADMIN_TOKEN`).
3. **Migrations** (controlled, from a workstation, never at request time, never `create_all()`):
   ```powershell
   vercel env pull .env.vercel.production --environment=production   # git-ignored (.env*); delete after use
   .venv\Scripts\python.exe scripts\vercel_db.py migrate --env-file .env.vercel.production
   ```
4. **Optional data import** from the local SQLite file (opened read-only, never modified):
   ```powershell
   .venv\Scripts\python.exe scripts\vercel_db.py import-sqlite --env-file .env.vercel.production --dry-run
   .venv\Scripts\python.exe scripts\vercel_db.py import-sqlite --env-file .env.vercel.production
   .venv\Scripts\python.exe scripts\vercel_db.py counts --env-file .env.vercel.production
   ```
   It refuses a non-empty target, writes a JSON-lines backup of the target to `data/backups/`,
   copies all tables and the model files referenced by `ml_models` in one transaction,
   compares every table's row count and every artefact checksum before committing.
5. **Deploy**: `vercel deploy --prod` (or push to the production branch once it contains this
   configuration). Then delete the pulled file: `Remove-Item .env.vercel.production`.

## Redeploying

The project is connected to the GitHub repository; `master` is the production branch.

* Code change: work on a branch and open a pull request. Each push builds a preview (frontend
  only: previews have no database, see above). **Merging into `master` deploys production.**
* New Alembic migration: run step 3 against production **before** merging code that needs it
  (migrations here are additive), then merge.
* Environment variable change: takes effect on the next deployment (`vercel deploy --prod`, or
  Redeploy in the dashboard).
* Rollback: `vercel rollback` or *Instant Rollback* in the dashboard (the schema is not rolled
  back; keep migrations additive).

## Rotating the admin token (no lock-out)

1. Generate a new value locally:
   `.\.venv\Scripts\python.exe -c "import secrets; print(secrets.token_urlsafe(32))"`
   and store it in a password manager.
2. In Vercel (Settings → Environment Variables, Production):
   * set `ADMIN_TOKEN_PREVIOUS` to the **current** token (sensitive);
   * replace `ADMIN_TOKEN` with the **new** token (sensitive);
   * redeploy production.
3. Sign in with the new token. The old token still works during the transition.
4. Once nobody uses the old token, delete `ADMIN_TOKEN_PREVIOUS` and redeploy.

If a token leaks, skip the transition: replace `ADMIN_TOKEN` immediately, without setting
`ADMIN_TOKEN_PREVIOUS`, and redeploy. Browsers holding the old token get 403 on their next
write and forget it. When adding a value from a shell, make sure no trailing newline is stored
(surrounding whitespace is ignored by the app, but not by other tools).

## Operations

* **Logs:** Vercel dashboard → project → Logs (short retention on Hobby). There is one line
  per request: method, path, status, duration and request id. Tokens and bodies are never
  logged. Use the request id shown in an error banner to find the matching line.
* **Health:** `/api/v1/health/ready` (503 while the database is unreachable);
  `/api/v1/health` gives the full report.
* **Database usage:** Vercel → Storage → `smartport-db` (Neon Free: 1 GB storage, 100
  compute-unit hours per month).

## Verification checklist

* `GET /api/v1/health/ready` → 200, `components.database.status = "up"`, backend `postgresql`.
* The site loads; the header shows the API online; a deep link (`/digital-twin?run=1`) loads.
* A read (`GET /api/v1/datasets`) returns the stored data on repeated calls.
* `POST /api/v1/datasets/generate` without a token → **401** `admin_token_required`.
* Operator sign-in with the admin token → `GET /api/v1/auth/session` says `authenticated: true`.

## Platform limits that apply (Hobby plan; checked against Vercel's limits page)

| Limit | Value | How the app handles it |
|---|---|---|
| Function duration | 300 s max on Hobby (800 s on Pro) | solver and training caps above refuse larger jobs with 422 before they start |
| Memory / CPU | 2 GB / 1 vCPU (fixed on Hobby) | measured peak ~0.5 GB during training + planning |
| Python bundle | 500 MB uncompressed (5 GB with the Large Functions beta) | measured 399.8 MB: Linux uses `xgboost-cpu` (no 220 MB NVIDIA NCCL) |
| Request / response body | 4.5 MB | CSV imports and API responses are well below; larger uploads would get 413 |
| Cold start | ~7 s measured on a preview (imports OR-Tools, SciPy, pandas, scikit-learn, XGBoost) | first request after idle is slow; later ones 0.3–1 s measured in production |
| Hobby usage | personal, non-commercial projects only | use Pro for anything commercial |

### What does not carry over from a single long-lived server

* **Rate limits are per function instance** (in-memory sliding windows). They still bound each
  instance, but concurrent instances do not share counters, so the effective limit is higher.
  For a hard global limit, add a Vercel Firewall rate-limit rule on `/api/` writes.
* **The Digital Twin replay cache** (`TwinCache`) is per instance: a cache miss only re-reads the
  run from the database (correctness unaffected).
* Long jobs are synchronous within one request (no background worker). A job that would exceed
  300 s is refused by the caps; if the caps are raised beyond what fits, the request ends with
  Vercel's `504 FUNCTION_INVOCATION_TIMEOUT`. Simulation and optimisation runs commit a
  `RUNNING` row first (traceability), so a killed run stays visible as `RUNNING`; a killed
  training run stores nothing (models and files are committed together at the end).
