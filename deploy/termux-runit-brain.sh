#!/data/data/com.termux/files/usr/bin/sh
set -eu
export HOME="${HOME:-/data/data/com.termux/files/home}"
ENV_FILE="${OSIRIS_BRAIN_ENV_FILE:-$HOME/.config/osiris/brain.env}"
if [ -f "$ENV_FILE" ]; then
  set -a
  . "$ENV_FILE"
  set +a
fi
exec "$HOME/Osiris_eco_system/deploy/run_brain_server.sh"
