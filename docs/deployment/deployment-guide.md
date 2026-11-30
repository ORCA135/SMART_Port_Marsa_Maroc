# Deployment guide (Render)

> **Vercel:** the single-project Vercel deployment (frontend + FastAPI + Neon PostgreSQL on one
> origin) is described in [vercel.md](vercel.md). This guide covers the Render deployment.

Prepared, **not yet executed**. These steps create paid cloud resources (about $32 per month,
see [production-architecture.md](production-architecture.md#5-expected-cost-indicative-november-2026)).
Nothing here touches a local database: the local SQLite file, the private test cluster and any
Odoo PostgreSQL installation are left alone.

## 0. Prerequisites (owner actions)

* A GitHub repository containing this project. Render deploys from Git: push the branch you
  want to deploy (for example `master`) yourself.
* A Render account with a payment method (the API and database plans are paid).
* Locally, for the demo data: the project virtualenv (`.venv`) and Python 3.14.

Check before pushing:

```powershell
git status                         # nothing unexpected; no .env, no data/*.db, no data/models
git ls-files | Select-String -Pattern '\.env$|\.db$|models/'   # must print nothing
```

## 1. Production files in the repository

| File | Purpose |
|---|---|
| `render.yaml` | Blueprint: `smartport-db`, `smartport-api`, `smartport-web` (Frankfurt) |
| `backend/Dockerfile` | API image (Python 3.14 slim, unprivileged `uid 10001`, listens on `$PORT`) |
| `backend/start-production.sh` | Production start command: checks the model disk, then runs one uvicorn process |
| `.gitattributes` | Keeps `*.sh` with LF line endings |
| `frontend/.env.example` | Documents `VITE_API_BASE_URL` (public, not secret) |
| `.env.example` | Documents all backend variables, including the deployment ones |
| `docker-compose.yml` | **Development only.** Not used by Render. |

## 2. Build and start commands (as Render runs them)

| Service | Build | Pre-deploy | Start | Health check |
|---|---|---|---|---|
| `smartport-api` | `docker build -f backend/Dockerfile .` (context: repository root) | `alembic -c backend/alembic.ini upgrade head` | `sh backend/start-production.sh` → `uvicorn app.main:app --host 0.0.0.0 --port $PORT --timeout-graceful-shutdown 30 --no-server-header` | `GET /api/v1/health/ready` (503 while the database is unreachable) |
| `smartport-web` | `npm ci && npm run build` in `frontend/` | none | none (static files from `frontend/dist`) | none |

## 3. Create the services (Blueprint)

1. Render Dashboard → **New → Blueprint** → select the repository and branch. Render reads
   `render.yaml`.
2. Render asks for the `sync: false` values. Service URLs follow the service name; if a name is
   already taken, Render appends a suffix, so check the real URLs after creation (step 4).
   * `smartport-api` → `CORS_ORIGINS` = `https://smartport-web.onrender.com`
   * `smartport-web` → `VITE_API_BASE_URL` = `https://smartport-api.onrender.com/api/v1`
3. Apply. Render creates the database, then builds both services. The API's pre-deploy step
   creates the schema.
4. If the actual URLs differ from the ones you entered, correct `CORS_ORIGINS` (the API
   redeploys) and `VITE_API_BASE_URL` (start a manual deploy of the static site, because Vite
   compiles the value in).

Both services use `autoDeployTrigger: off`: a push to GitHub does **not** deploy. Deploy
deliberately with **Manual Deploy → Deploy latest commit**.

## 4. Verify the deployment

Replace the URLs with yours. Each check must give the stated result.

```powershell
$api = "https://smartport-api.onrender.com/api/v1"
Invoke-RestMethod "$api/health/ready"                    # status ok, database up
Invoke-RestMethod "$api/auth/session"                    # write_protection: true, limits 60 / 40
(Invoke-WebRequest "$api/docs" -SkipHttpErrorCheck).StatusCode            # 404 (docs hidden; PowerShell 7)
Invoke-RestMethod -Method Post "$api/datasets" -ContentType application/json -Body '{"name":"x"}'
# -> error 401 admin_token_required: public writes are refused
```

In the browser (`https://smartport-web.onrender.com`):
* every page loads, and the *Synthetic data* badge and *API online* are shown;
* **Operator sign-in** appears in the top bar;
* a refused action shows the 401 explanation;
* a reload on a deep link (for example `/digital-twin`) still serves the app (the rewrite rule).

## 5. Initialise the demo data

See [database-migration.md](database-migration.md#synthetic-demo-data-once-after-the-first-deploy):

```powershell
.\.venv\Scripts\python.exe scripts\demo.py --api https://smartport-api.onrender.com/api/v1 --ask-token
```

Then sign in as operator in the browser (top bar) to run simulations, plans or training from
the UI. The token is kept in the tab's memory only; reloading or **Sign out** forgets it.

## 6. Deploy a new version and roll back

* **Deploy:** push to GitHub, then *Manual Deploy* on `smartport-api` (the pre-deploy step
  migrates first) and, if the frontend changed, on `smartport-web`.
* **Roll back the code:** Dashboard → service → Events / Deploys → **Rollback** to the
  previous successful deploy. If that deploy's migration changed the schema, check that the
  older code still works with it (see [database-migration.md](database-migration.md) on
  backwards-compatible migrations). If not, restore the database as described there.
* With a disk attached, deploys are **not** zero-downtime: expect a short interruption, and
  schedule deploys outside demonstrations.

## 7. Things to verify after the first deploy

1. **Model disk is writable.** API logs at start-up: `start: model storage /srv/data/models is
   writable`. If the log says `NOT writable` instead, the disk was mounted owned by root while
   the API runs as the unprivileged `uid 10001`. Reads keep working; only training fails.
   A Render Shell runs as the same unprivileged user, so it cannot fix the ownership. Remedies:
   * ask Render support how disks are mounted for non-root Docker users; or
   * a small prepared change, **not applied** (it needs approval): the image starts as root,
     the start script runs `chown` on the mount point, then switches to `uid 10001` with
     `setpriv` (part of Debian's util-linux, already in the base image) before starting
     uvicorn.
2. **Client IP for rate limits.** Make one request from your own machine, then read the API
   log of a refused write (`admin_auth_failed … client=…`, produced by a wrong token). The
   client must be your public IP. If it shows a Render-internal address, set
   `TRUSTED_PROXY_HOPS` to `2` and check again. If it is still wrong, use `0`: rate limits then
   apply per load-balancer address, which is coarser but safe.
3. **Memory.** Dashboard → smartport-api → Metrics during a training run. The memory peak should
   stay well below 2 GB; the local peak was 513 MB.
4. **Timing.** Run one INTEGRATED plan (60 s limit) and one training run (40 episodes), and
   note their durations for the report.

## 8. Rotate the admin token (no lock-out)

1. Generate a new value locally:
   `.\.venv\Scripts\python.exe -c "import secrets; print(secrets.token_urlsafe(48))"`.
2. In the Dashboard (smartport-api → Environment):
   * set `ADMIN_TOKEN_PREVIOUS` to the **current** token;
   * set `ADMIN_TOKEN` to the **new** token;
   * save (the API redeploys).
3. Sign in with the new token. Old tokens still work during the transition.
4. Once nobody uses the old token, **delete** `ADMIN_TOKEN_PREVIOUS` and save.

If a token leaks, skip the transition: replace `ADMIN_TOKEN` immediately, without setting
`ADMIN_TOKEN_PREVIOUS`. Sessions holding the old token are dropped on their next write
(403, and the browser forgets it).

## 9. Operations

* **Logs:** Dashboard → service → Logs. There is one line per request: method, path, status,
  duration and request id. Tokens and bodies are never logged. Use the request id shown in an
  error banner to find the matching log line.
* **Health:** Render probes `/api/v1/health/ready`. `/api/v1/health` gives the full report.
* **Costs:** suspend `smartport-api` between demonstrations. The database keeps billing while
  it exists, and deleting it deletes its backups.
* **Never** scale `smartport-api` above one instance and never add `--workers` (in-memory
  playback sessions and rate limits; see the architecture document).

## 10. Deployment checklist

- [ ] Tests green locally: `pytest`, `npm test`, `npm run typecheck`, `npm run build`, `npm run test:e2e`
- [ ] `git status` clean; no `.env`, `data/*.db` or `data/models` tracked
- [ ] Branch pushed to GitHub (by the owner)
- [ ] Render account and payment method ready (owner)
- [ ] Blueprint created in Frankfurt; `CORS_ORIGINS` and `VITE_API_BASE_URL` set to the real URLs
- [ ] `/health/ready` 200; `/auth/session` shows `write_protection: true`; `/docs` 404
- [ ] An unauthenticated POST returns 401; operator sign-in works in the browser
- [ ] Model disk writable (log line); client IP correct in the logs (§7)
- [ ] Demo data created with `scripts/demo.py`; dashboards show it
- [ ] First logical database export downloaded and stored off Render
- [ ] Admin token stored in a password manager, nowhere else
