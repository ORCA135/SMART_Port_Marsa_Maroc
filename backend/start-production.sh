#!/bin/sh
# Production start command (Render: dockerCommand "sh backend/start-production.sh").
# Migrations are NOT run here: on Render they run once as the pre-deploy command, before the
# new version receives traffic. Docker compose keeps the Dockerfile CMD (migrate, then serve).
set -eu

MODELS_DIR="${MODELS_DIR:-data/models}"

# Trained-model files must live on the persistent disk. Check that this process can write there,
# and say so clearly if not: reads keep working, but training would fail.
if mkdir -p "$MODELS_DIR" 2>/dev/null && touch "$MODELS_DIR/.write-check" 2>/dev/null; then
    rm -f "$MODELS_DIR/.write-check"
    echo "start: model storage $MODELS_DIR is writable"
else
    echo "start: ERROR model storage $MODELS_DIR is NOT writable by uid $(id -u):" \
         "training will fail. Check the disk mount path and ownership (docs/deployment)." >&2
fi

# One process on purpose: Digital Twin sessions and rate limits are kept in memory.
exec uvicorn app.main:app \
    --host 0.0.0.0 \
    --port "${PORT:-10000}" \
    --timeout-graceful-shutdown 30 \
    --no-server-header
