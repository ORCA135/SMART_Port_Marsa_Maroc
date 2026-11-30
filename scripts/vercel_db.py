"""Controlled database operations for the Vercel deployment (run from a workstation).

    python scripts/vercel_db.py counts  --env-file .env.vercel.production
    python scripts/vercel_db.py migrate --env-file .env.vercel.production
    python scripts/vercel_db.py import-sqlite --env-file .env.vercel.production \
        --sqlite data/dev.db --models-dir data/models [--dry-run]

The target connection string is read from an environment file written by
``vercel env pull`` (or from the process environment with ``--env-file -``): the direct,
unpooled URL ``DATABASE_URL_UNPOOLED`` when present (migrations and bulk loads should not go
through a transaction pooler), else ``DATABASE_URL``. It is never printed; output names only
the database host's first label and table counts.

import-sqlite copies every row of a SQLite database (opened READ-ONLY, never modified) into an
EMPTY PostgreSQL database that is already migrated to the same Alembic revision, plus the
trained-model files referenced by ``ml_models`` (into ``ml_artifacts``). Order of operations:

1. the target must be at the latest revision and every target table empty; the source may be
   at the same or an earlier revision, provided each of its tables has exactly the columns of
   the current model (later migrations only added tables), else nothing is copied;
2. the target is backed up first (every table as JSON lines, in ``--backup-dir``);
3. all rows are inserted in ONE transaction, foreign keys respected, ids preserved, sequences
   advanced past the copied ids;
4. row counts are compared table by table, and every artefact checksum, inside that
   transaction; any difference rolls everything back. ``--dry-run`` always rolls back.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import sys
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "backend"), str(ROOT)]

from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from alembic.script import ScriptDirectory  # noqa: E402
from dotenv import dotenv_values  # noqa: E402
from sqlalchemy import Engine, create_engine, func, insert, inspect, select, text  # noqa: E402
from sqlalchemy.engine import make_url  # noqa: E402

import app.models  # noqa: E402,F401  (registers every table)
from app.core.config import Settings  # noqa: E402
from app.database.base import Base  # noqa: E402
from app.models import MLArtifact, MLModel  # noqa: E402

ALEMBIC_INI = ROOT / "backend" / "alembic.ini"
URL_KEYS = ("DATABASE_URL_UNPOOLED", "DATABASE_URL")
BATCH = 2000


class Refused(SystemExit):
    def __init__(self, message: str) -> None:
        super().__init__(f"refused: {message}")


# ------------------------------------------------------------------------------ connection
def target_url(env_file: str) -> str:
    import os

    values = dict(os.environ) if env_file == "-" else dotenv_values(env_file)
    for key in URL_KEYS:
        if values.get(key):
            # same normalisation as the application (postgres:// -> postgresql+psycopg://)
            url = Settings(_env_file=None, database_url=values[key]).database_url
            if not url.startswith("postgresql+psycopg://"):
                raise Refused(f"{key} is not a PostgreSQL URL")
            print(f"target: {key} (host {make_url(url).host.split('.')[0]}...)")
            return url
    raise Refused(f"none of {', '.join(URL_KEYS)} found in {env_file}")


def pg_engine(url: str) -> Engine:
    return create_engine(url, connect_args={"connect_timeout": 15}, pool_pre_ping=True)


def sqlite_engine(path: Path) -> Engine:
    if not path.is_file():
        raise Refused(f"SQLite file {path} not found")
    # mode=ro: SQLite itself refuses any write; the source file can never be modified
    uri = f"file:{path.resolve().as_posix()}?mode=ro"
    return create_engine("sqlite+pysqlite:///" + uri + "&uri=true")


def revision(engine: Engine) -> str | None:
    with engine.connect() as conn:
        try:
            return conn.scalar(text("SELECT version_num FROM alembic_version"))
        except Exception:  # no alembic_version table yet
            return None


def data_tables():
    return list(Base.metadata.sorted_tables)  # parents before children


def counts(engine: Engine) -> dict[str, int]:
    """Rows per table; a table the database does not have yet counts as 0."""
    present = set(inspect(engine).get_table_names())
    with engine.connect() as conn:
        return {
            t.name: (conn.scalar(select(func.count()).select_from(t)) or 0)
            if t.name in present
            else 0
            for t in data_tables()
        }


def check_source_schema(source: Engine, src_rev: str | None, tgt_rev: str) -> list:
    """Tables to copy. Refuses unless the source revision is the target's or an ancestor and
    each source table has exactly the model's columns."""
    script = ScriptDirectory.from_config(Config(str(ALEMBIC_INI)))
    if tgt_rev != script.get_current_head():
        raise Refused(f"target revision {tgt_rev} is not the latest: run 'migrate' first")
    chain = [r.revision for r in script.iterate_revisions(tgt_rev, "base")]
    if src_rev not in chain:
        raise Refused(f"source revision {src_rev} is not part of the target's history")
    insp = inspect(source)
    present = set(insp.get_table_names())
    tables = []
    for t in data_tables():
        if t.name not in present:
            continue
        cols = {c["name"] for c in insp.get_columns(t.name)}
        if cols != set(t.columns.keys()):
            raise Refused(f"source table {t.name} columns differ from the current model")
        tables.append(t)
    return tables


def print_counts(title: str, *columns: tuple[str, dict[str, int]]) -> None:
    print(f"\n{title}")
    print(f"  {'table':<26}" + "".join(f"{name:>12}" for name, _ in columns))
    for t in data_tables():
        print(f"  {t.name:<26}" + "".join(f"{c.get(t.name, 0):>12}" for _, c in columns))


# ------------------------------------------------------------------------------ commands
def cmd_counts(args: argparse.Namespace) -> None:
    engine = pg_engine(target_url(args.env_file))
    try:
        print(f"alembic revision: {revision(engine)}")
        print_counts("rows", ("target", counts(engine)))
    finally:
        engine.dispose()


def cmd_migrate(args: argparse.Namespace) -> None:
    url = target_url(args.env_file)
    cfg = Config(str(ALEMBIC_INI))
    cfg.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
    engine = pg_engine(url)
    try:
        print(f"revision before: {revision(engine)}")
        command.upgrade(cfg, "head")  # forward-only; existing migrations, never create_all()
        print(f"revision after:  {revision(engine)}")
    finally:
        engine.dispose()


def _jsonable(value):
    if isinstance(value, bytes | memoryview):
        return {"base64": base64.b64encode(bytes(value)).decode()}
    if isinstance(value, datetime | date):
        return value.isoformat()
    if isinstance(value, Decimal):
        return str(value)
    return value


def backup(engine: Engine, folder: Path) -> None:
    folder.mkdir(parents=True, exist_ok=False)
    with engine.connect() as conn:
        for t in data_tables():
            with (folder / f"{t.name}.jsonl").open("w", encoding="utf-8") as fh:
                for row in conn.execute(select(t)).mappings():
                    fh.write(json.dumps({k: _jsonable(v) for k, v in row.items()}) + "\n")
        (folder / "alembic_version.txt").write_text(str(revision(engine)), encoding="utf-8")
    print(f"target backed up to {folder}")


def artefact_rows(source: Engine, models_dir: Path) -> list[dict]:
    with source.connect() as conn:
        models = conn.execute(select(MLModel.artifact_path, MLModel.training_run)).all()
    files = {(path, run) for path, run in models}
    files |= {(f"{run}/report.json", run) for _, run in models}
    root = models_dir.resolve()
    rows, missing = [], []
    for rel, run in sorted(files):
        path = (root / rel).resolve()
        if root not in path.parents or not path.is_file():
            missing.append(rel)
            continue
        content = path.read_bytes()
        rows.append(
            {
                "path": rel,
                "training_run": run,
                "content": content,
                "size_bytes": len(content),
                "sha256": hashlib.sha256(content).hexdigest(),
                "created_at": datetime.now(UTC),
            }
        )
    if missing:
        raise Refused(f"{len(missing)} model file(s) referenced by ml_models are missing: "
                      + ", ".join(missing[:5]))  # fmt: skip
    return rows


def cmd_import(args: argparse.Namespace) -> None:
    source = sqlite_engine(Path(args.sqlite))
    target = pg_engine(target_url(args.env_file))
    try:
        src_rev, tgt_rev = revision(source), revision(target)
        print(f"alembic revision: source {src_rev}, target {tgt_rev}")
        if tgt_rev is None:
            raise Refused("target is not migrated: run the 'migrate' command first")
        tables = check_source_schema(source, src_rev, tgt_rev)
        src_counts, tgt_counts = counts(source), counts(target)
        print_counts("before import", ("source", src_counts), ("target", tgt_counts))
        if any(tgt_counts.values()):
            raise Refused("the target database is not empty; nothing was changed")

        artefacts = artefact_rows(source, Path(args.models_dir)) if args.models_dir else []
        if src_counts.get(MLArtifact.__tablename__):
            artefacts = []  # the source already stores its artefacts in the database
        expected = dict(src_counts)
        expected[MLArtifact.__tablename__] = src_counts.get(MLArtifact.__tablename__, 0) + len(
            artefacts
        )

        if not args.dry_run:
            stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
            backup(target, Path(args.backup_dir) / f"target-before-import-{stamp}")

        with source.connect() as src, target.connect() as dst:
            trans = dst.begin()
            try:
                for t in tables:
                    rows = src.execute(select(t)).mappings()
                    batch: list[dict] = []
                    for row in rows:
                        batch.append(dict(row))
                        if len(batch) >= BATCH:
                            dst.execute(insert(t), batch)
                            batch = []
                    if batch:
                        dst.execute(insert(t), batch)
                if artefacts:
                    dst.execute(insert(MLArtifact.__table__), artefacts)
                # advance identity/serial sequences past the copied ids
                for t in data_tables():
                    pk = list(t.primary_key.columns)
                    if len(pk) == 1 and pk[0].name == "id" and pk[0].type.python_type is int:
                        dst.execute(
                            text(
                                f"SELECT setval(pg_get_serial_sequence('{t.name}', 'id'), "
                                f"COALESCE((SELECT MAX(id) FROM {t.name}), 0) + 1, false)"
                            )
                        )
                # verification, inside the transaction
                got = {
                    t.name: dst.scalar(select(func.count()).select_from(t)) or 0
                    for t in data_tables()
                }
                print_counts("verification", ("expected", expected), ("imported", got))
                diff = [name for name in expected if expected[name] != got.get(name)]
                for a in artefacts:
                    stored = dst.scalar(
                        select(MLArtifact.content).where(MLArtifact.path == a["path"])
                    )
                    if stored is None or hashlib.sha256(stored).hexdigest() != a["sha256"]:
                        diff.append(f"artefact {a['path']}")
                if diff:
                    raise Refused("verification failed for " + ", ".join(diff))
                if args.dry_run:
                    trans.rollback()
                    print("\ndry run: verified, then rolled back (target unchanged)")
                else:
                    trans.commit()
                    print("\nimport committed and verified")
            except BaseException:
                if trans.is_active:
                    trans.rollback()
                    print("rolled back: the target database is unchanged")
                raise
    finally:
        source.dispose()
        target.dispose()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    for name in ("counts", "migrate", "import-sqlite"):
        p = sub.add_parser(name)
        p.add_argument("--env-file", required=True, help="file from `vercel env pull`, or '-'")
        if name == "import-sqlite":
            p.add_argument("--sqlite", default="data/dev.db")
            p.add_argument("--models-dir", default="data/models")
            p.add_argument("--backup-dir", default="data/backups")
            p.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    {"counts": cmd_counts, "migrate": cmd_migrate, "import-sqlite": cmd_import}[args.cmd](args)


if __name__ == "__main__":
    main()
