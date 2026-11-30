# Database: migrations, data, backups (Neon PostgreSQL)

## Principles

* Production uses **only** the Neon PostgreSQL database `smartport-db`, connected to the Vercel
  project for the **Production** environment only. Preview and Development receive no
  connection string.
* The schema is changed **only** by Alembic migrations (`backend/alembic/versions`), run as a
  controlled step from a workstation: never at request time, never with `create_all()`.
* Migrations are **additive**: new tables and nullable columns first; removing anything waits
  for a later release. A rolled-back deployment then still works with the newer schema.
* Local databases are never written by these procedures. The development SQLite file
  (`data/dev.db`) is only ever opened read-only (by the import below).

## Migrations in the repository

| Revision | File | Content |
|---|---|---|
| `89e9104c2b39` | `20261128_89e9104c2b39_initial_terminal_schema.py` | Terminal entities, datasets, constraints (GiST exclusion constraints on PostgreSQL, extension `btree_gist`) |
| `99fc56002679` | `20261128_99fc56002679_simulation_events_and_run_summary.py` | Simulation events, run summaries |
| `9a805aecef78` | `20261128_9a805aecef78_ml_model_registry.py` | ML model registry and predictions |
| `da8e3386dc6c` (head) | `20261129_da8e3386dc6c_serverless_shared_state.py` | `ml_artifacts` (model files) and `twin_playback_sessions`; additive |

The test suite runs each revision upgrade → downgrade → upgrade on PostgreSQL
(`tests/integration/test_migrations.py`, with `TEST_POSTGRES_URL`).

## Connecting from a workstation

All commands read the connection string from a file pulled from Vercel, prefer the direct
(unpooled) URL, and never print it:

```powershell
vercel env pull .env.vercel.production --environment=production   # git-ignored (.env*)
# ... commands below ...
Remove-Item .env.vercel.production                                 # delete after use
```

They connect to Neon on TCP **5432**. Some networks block outgoing 5432 (Neon does not accept
PostgreSQL on 443); use another network, for example a phone hotspot, for these commands.

## Applying migrations

```powershell
.venv\Scripts\python.exe scripts\vercel_db.py counts  --env-file .env.vercel.production   # before
.venv\Scripts\python.exe scripts\vercel_db.py migrate --env-file .env.vercel.production
.venv\Scripts\python.exe scripts\vercel_db.py counts  --env-file .env.vercel.production   # after
```

`migrate` runs `alembic upgrade head` through the application settings, so the URL conversion
(`postgresql+psycopg://`) applies. Run it **before** merging code that needs the new schema;
because migrations are additive, the code still running keeps working.

## Importing the local SQLite data (done once, 2026-11-30)

```powershell
.venv\Scripts\python.exe scripts\vercel_db.py import-sqlite --env-file .env.vercel.production --dry-run
.venv\Scripts\python.exe scripts\vercel_db.py import-sqlite --env-file .env.vercel.production
```

The import refuses a non-empty target, writes a JSON-lines backup of the target to
`data/backups/` first, copies every table and the model files referenced by `ml_models` in
one transaction, and compares every table's row count and every file checksum before
committing; any difference rolls everything back. Production was filled this way: 19 tables
(about 82,000 rows) and 22 model files, all verified. It cannot run twice on the same database.

## Synthetic demo data (alternative to the import)

On an empty production database, the demo can be built through the public API instead, with
the operator token (no direct database access):

```powershell
# hidden prompt: the token never appears on the command line, in history or on screen
.\.venv\Scripts\python.exe scripts\demo.py --api https://smart-port-marsa-maroc.vercel.app/api/v1 --ask-token
```

The script refuses to send the token over plain HTTP to a remote host. Its defaults
(24 training episodes, 20 s per solver phase) are within the production limits (40 and 60). It
refuses to run twice; `--reset` deletes and recreates only the three `demo-*` datasets.

## Changing the schema later

1. Locally: change the models, then `alembic -c backend/alembic.ini revision --autogenerate -m "…"`,
   and review the generated file by hand. Write a working `downgrade()`.
2. Run the test suite on SQLite **and** on a disposable PostgreSQL test database
   (`TEST_POSTGRES_URL`; its schema is dropped, so never point it at real data).
   `scripts/dev-postgres.ps1` starts a private cluster for that.
3. Keep the change additive (see Principles).
4. Take a logical export of production (next section).
5. Run `migrate` against production, then merge the code to `master` (Vercel deploys it).
   Check `/api/v1/health/ready` afterwards.

## Backups and restore

| Mechanism | What | How |
|---|---|---|
| Point-in-time restore (Neon) | continuous history; the restore window depends on the Neon plan | Neon console (Vercel → Storage → `smartport-db` → Open in Neon) → Backup & Restore. A restore can go to a new branch first, to inspect before switching. |
| Logical export | `pg_dump` from a workstation, PostgreSQL client tools of the same or a newer major version | `pg_dump --format=custom --no-owner` with the unpooled URL from the pulled file. Keep the file off the machine as well. |
| Import backup | the target's contents before the 2026-11-30 import | `data/backups/target-before-import-…` (the target was empty) |

**Restoring after a bad migration or a data loss:**
1. Restore in the Neon console to a moment before the problem (to a new branch, then check it).
2. Make the restored state the one the Production connection string points to (Neon restores
   the branch in place, or reconnect the integration to the restored branch).
3. If the old code is needed, roll back the deployment (`vercel rollback`).
4. Check `/api/v1/health/ready` and a few pages.

**Rolling back a migration without restoring.** Possible only if `downgrade()` is safe for the
data, after an export: `alembic -c backend/alembic.ini downgrade -1` with `DATABASE_URL` set to
the unpooled production URL in that shell only. A downgrade that drops a table loses its data.

## Connection settings

* The app uses the **pooled** URL (`DATABASE_URL`, PgBouncer in transaction mode), so psycopg
  prepared statements are off (`DB_PREPARED_STATEMENTS=false`).
* Each function instance keeps a small pool: `DB_POOL_SIZE=2`, `DB_MAX_OVERFLOW=3`,
  `DB_POOL_RECYCLE_S=240`, `pool_pre_ping` on (`backend/app/database/session.py`).
* `DB_CONNECT_TIMEOUT_S=10`: a scaled-to-zero Neon compute takes about a second to wake.
* Scripts and migrations use the **direct** URL (`DATABASE_URL_UNPOOLED`).
