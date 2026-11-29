# Database: production setup, migrations, demo data, backups

## Principles

* Production uses **only** the managed Render PostgreSQL database `smartport-db`. It is not
  reachable from the internet (`ipAllowList: []`); only services on Render's private network
  can connect.
* **No local database is ever involved.** The development SQLite file (`data/dev.db`), the
  private test cluster (port 54329) and any other PostgreSQL server on the developer's machine
  (for example an Odoo installation on port 5432) are neither read, copied, migrated nor
  modified by this procedure. Production starts empty and gets its synthetic demo data from
  `scripts/demo.py`.
* The schema is changed **only** by Alembic migrations (`backend/alembic/versions`), never by
  hand or with `create_all`.

## Migrations in the repository

| Revision | File | Content |
|---|---|---|
| `89e9104c2b39` | `20261128_89e9104c2b39_initial_terminal_schema.py` | Terminal entities, datasets, constraints (GiST exclusion constraints on PostgreSQL) |
| `99fc56002679` | `20261128_99fc56002679_simulation_events_and_run_summary.py` | Simulation events, run summaries |
| `9a805aecef78` (head) | `20261128_9a805aecef78_ml_model_registry.py` | ML model registry and predictions |

Each revision was tested upgrade → downgrade → upgrade on PostgreSQL 16 by the test suite
(`tests/integration/test_migrations.py`).

## How migrations run on Render

`render.yaml` sets for `smartport-api`:

```yaml
preDeployCommand: alembic -c backend/alembic.ini upgrade head
```

Render runs the pre-deploy command once per deploy, after the image is built and **before** the
new version receives traffic. If the migration fails, the deploy stops and the previous version
keeps serving. Alembic reads `DATABASE_URL` through the application settings, so the URL
conversion and the production guards apply. The pre-deploy step therefore fails fast if
`CORS_ORIGINS` or `ADMIN_TOKEN` is missing.

The API start command (`backend/start-production.sh`) deliberately does **not** migrate.
Docker compose keeps the old behaviour (migrate, then serve) for local use.

## First deployment

1. Create the Blueprint (see [deployment-guide.md](deployment-guide.md)). Render creates
   `smartport-db` first, then injects its internal connection string into `smartport-api`.
2. The first API deploy runs `upgrade head` on the empty database: the three revisions are
   applied in order.
3. Verify: `GET https://<api>/api/v1/health/ready` returns 200 with `"database": {"status": "up"}`.

## Synthetic demo data (once, after the first deploy)

From your own machine, against the public API, with the operator token from the Render
Dashboard. The script uses only the API: no direct database access is needed or possible.

```powershell
# hidden prompt: the token never appears on the command line, in history or on screen
.\.venv\Scripts\python.exe scripts\demo.py --api https://smartport-api.onrender.com/api/v1 --ask-token
```

Non-interactive alternative (Windows PowerShell 5.1), through an environment variable:

```powershell
$s = Read-Host "Operator token" -AsSecureString
$env:SMARTPORT_ADMIN_TOKEN = [System.Net.NetworkCredential]::new("", $s).Password
.\.venv\Scripts\python.exe scripts\demo.py --api https://smartport-api.onrender.com/api/v1
Remove-Item Env:SMARTPORT_ADMIN_TOKEN
```

The script refuses
to send the token over plain HTTP to a remote host. Its defaults (24 training episodes, 20 s per
solver phase) are within the production limits (40 and 60). It refuses to run twice; to rebuild,
use `--reset`, which deletes and recreates only the three `demo-*` datasets.

## Changing the schema later

1. Locally: change the models, then `alembic -c backend/alembic.ini revision --autogenerate -m "…"`,
   and review the generated file by hand. Write a working `downgrade()`.
2. Run the test suite on SQLite **and** on a disposable PostgreSQL test database
   (`TEST_POSTGRES_URL`; its schema is dropped, so never point it at real data).
3. Prefer additive, backwards-compatible changes: new nullable columns and new tables first;
   remove old columns in a later release. The previous version of the code then still works
   if you have to roll back.
4. **Before deploying:** take a logical export of `smartport-db` (next section).
5. Deploy. The pre-deploy step migrates; check `/health/ready` and the logs.

## Backups and restore

| Mechanism | What | How |
|---|---|---|
| Point-in-time recovery (Render, paid plans) | continuous; 3-day window on a Hobby workspace, 7 days on Pro | Dashboard → smartport-db → Recovery: creates a **new** database at the chosen time (not within the last 10 minutes) |
| Logical export (Render) | a `pg_dump` taken on demand, kept 7 days | Dashboard → smartport-db → Backups / Export. Download it and keep a copy off Render (3-2-1 rule). |
| Demo data | can be regenerated | `scripts/demo.py --reset` (only the `demo-*` datasets) |

Render keeps **no backup of a deleted database**. Export before deleting anything.

**Restoring after a bad migration or a data loss:**
1. Suspend `smartport-api`, so nothing writes during the operation.
2. Create the recovered database with point-in-time recovery (to a moment before the problem),
   or create a new database and restore the logical export into it with `pg_restore`.
3. Point `smartport-api`'s `DATABASE_URL` to the recovered database, keeping the
   `fromDatabase` link in `render.yaml` consistent. If the old code is needed, roll back the
   API to its previous deploy (deployment guide, §6).
4. Resume the API and check `/health/ready` and a few pages.

**Rolling back a migration without restoring.** Possible only if `downgrade()` is safe for the
data: open a Render Shell on `smartport-api` and run
`alembic -c backend/alembic.ini downgrade -1`. Do this only after an export, because a
downgrade that drops columns loses their data.

## Connection settings

* SQLAlchemy engine for PostgreSQL: `pool_pre_ping=True`, `pool_size=5`, `max_overflow=10`,
  `connect_timeout=3` (`backend/app/database/session.py`). That is at most 15 connections
  from the single API process, well below the connection limit of the smallest plan.
* The internal connection string stays on Render's private network. Only an external tool
  (for example `psql` from your machine) would need a temporary `ipAllowList` entry for your
  IP; remove it afterwards.
