#!/data/data/com.termux/files/usr/bin/bash
set -e

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
LOG_DIR="$HOME/osiris_logs"
mkdir -p "$LOG_DIR"

cleanup() {
  echo -e "\nОстанавливаю сервисы Osiris Ecosystem..."
  kill $PID_AUTOEARN $PID_OSIRIS 2>/dev/null || true
  exit 0
}
trap cleanup SIGINT SIGTERM

echo ">>> [1/2] Запуск Autoearn (порт 8000)..."
cd "$ROOT_DIR/apps/autoearn"
if [ ! -d ".venv" ]; then
  python -m venv .venv
  .venv/bin/pip install -q -r requirements.txt
fi
.venv/bin/python run.py > "$LOG_DIR/autoearn.log" 2>&1 &
PID_AUTOEARN=$!

echo ">>> [2/2] Запуск OSIRIS Web (порт 3000)..."
cd "$ROOT_DIR/apps/osiris"
if [ ! -d "node_modules" ]; then
  npm install --silent
fi
npm run dev > "$LOG_DIR/osiris.log" 2>&1 &
PID_OSIRIS=$!

echo -e "\nСервисы запущены в фоне:"
echo "  - OSIRIS Dashboard: http://localhost:3000 (лог: $LOG_DIR/osiris.log)"
echo "  - Autoearn:         http://localhost:8000 (лог: $LOG_DIR/autoearn.log)"
echo "Нажмите Ctrl+C для остановки обоих сервисов."

wait
