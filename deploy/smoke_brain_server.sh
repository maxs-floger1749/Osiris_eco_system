#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
PY_BIN="${PY_BIN:-$PWD/apps/autoearn/.venv/bin/python}"
[ -x "$PY_BIN" ] || PY_BIN="$(command -v python3)"
export OSIRIS_BRAIN_TOKEN="${OSIRIS_BRAIN_TOKEN:-smoke-ephemeral-token}"
export BRAIN_HOST="127.0.0.1"
export BRAIN_PORT="${BRAIN_PORT:-18090}"
export OSIRIS_ALLOW_DEV_LOOPBACK="1"
export OSIRIS_BRAIN_URL="http://${BRAIN_HOST}:${BRAIN_PORT}"

PYTHONPATH=. "$PY_BIN" -m uvicorn core.brain.server:app --host "$BRAIN_HOST" --port "$BRAIN_PORT" >/tmp/osiris_brain_smoke.log 2>&1 &
PID=$!
trap 'kill "$PID" 2>/dev/null || true; wait "$PID" 2>/dev/null || true' EXIT

for _ in $(seq 1 30); do
  if PYTHONPATH=. "$PY_BIN" deploy/smoke_brain_client.py >/dev/null 2>&1; then
    PYTHONPATH=. "$PY_BIN" deploy/smoke_brain_client.py
    exit 0
  fi
  sleep 0.2
done
cat /tmp/osiris_brain_smoke.log || true
exit 1
