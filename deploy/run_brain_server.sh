#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
: "${OSIRIS_BRAIN_TOKEN:?Set OSIRIS_BRAIN_TOKEN before starting server}"
export BRAIN_HOST="${BRAIN_HOST:-127.0.0.1}"
export BRAIN_PORT="${BRAIN_PORT:-8090}"
export OSIRIS_ALLOW_DEV_LOOPBACK="${OSIRIS_ALLOW_DEV_LOOPBACK:-0}"
PY_BIN="${PY_BIN:-$PWD/apps/autoearn/.venv/bin/python}"
[ -x "$PY_BIN" ] || PY_BIN="$(command -v python3)"
exec env PYTHONPATH=. "$PY_BIN" -m uvicorn core.brain.server:app --host "$BRAIN_HOST" --port "$BRAIN_PORT"
