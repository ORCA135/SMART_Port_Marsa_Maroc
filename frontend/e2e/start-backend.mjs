// Starts a throw-away backend for the end-to-end tests: fresh SQLite database, migrations
// applied with the same command as the Docker image, then uvicorn on port 8001.
import { spawn, spawnSync } from "node:child_process";
import { existsSync, rmSync } from "node:fs";
import { join, resolve } from "node:path";

const root = resolve(import.meta.dirname, "..", "..");
const python =
  process.env.PYTHON ??
  [join(root, ".venv", "Scripts", "python.exe"), join(root, ".venv", "bin", "python")].find(existsSync) ??
  "python";
const env = {
  ...process.env,
  DATABASE_URL: "sqlite:///./data/e2e.db",
  MODELS_DIR: "data/e2e-models",
  APP_ENV: "test",
  TASK_MODE: "sync",
};
for (const p of ["data/e2e.db", "data/e2e-models"]) rmSync(join(root, p), { recursive: true, force: true });

const migrate = spawnSync(python, ["-m", "alembic", "-c", "backend/alembic.ini", "upgrade", "head"], {
  cwd: root, env, stdio: "inherit",
});
if (migrate.status !== 0) process.exit(migrate.status ?? 1);

const server = spawn(python, ["-m", "uvicorn", "app.main:app", "--port", "8001", "--log-level", "warning"], {
  cwd: root, env, stdio: "inherit",
});
const stop = () => server.kill();
process.on("SIGTERM", stop);
process.on("SIGINT", stop);
server.on("exit", (code) => process.exit(code ?? 0));
