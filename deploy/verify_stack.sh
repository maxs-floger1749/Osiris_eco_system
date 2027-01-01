#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
PY_BIN="${PY_BIN:-$PWD/apps/autoearn/.venv/bin/python}"
[ -x "$PY_BIN" ] || PY_BIN="$(command -v python3)"

echo "=== PY_COMPILE ==="
"$PY_BIN" -m compileall -q core/brain tests/brain tests/contracts

echo "=== PYTEST BRAIN & CONTRACTS ==="
PYTHONPATH=. "$PY_BIN" -m pytest -q tests/contracts tests/brain

echo "=== PYTEST AUTOEARN ==="
env -C apps/autoearn "$PY_BIN" -m pytest -q

echo "=== FORBIDDEN PATH CHECK ==="
if git rev-parse --verify origin/main >/dev/null 2>&1; then
  git diff --name-only origin/main..HEAD | grep -E '(^|/)\.osiris_data(/|$)|OSIRIS-CORE|TitanOS' && exit 1 || true
fi
echo "OK: stack verified"
