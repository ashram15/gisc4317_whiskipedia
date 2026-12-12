#!/usr/bin/env bash
# Double-clickable launcher for the GISC 4317 Whiskipedia cookbook.
set -u
APP_DIR="$(cd "$(dirname "$(readlink -f "$0")")" && pwd)"
cd "$APP_DIR" || exit 1

LOG_DIR="${XDG_CACHE_HOME:-$HOME/.cache}"
mkdir -p "$LOG_DIR"
LOG="$LOG_DIR/whiskipedia-launch.log"

if [ ! -x .venv/bin/python ]; then
    msg="Whiskipedia's Python environment is missing. In $APP_DIR run:
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt"
    printf '%s\n' "$msg" >>"$LOG"
    command -v notify-send >/dev/null 2>&1 && notify-send "Whiskipedia" "$msg"
    exit 1
fi

exec ./.venv/bin/python app.py "$@" >>"$LOG" 2>&1
