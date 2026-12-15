#!/usr/bin/env bash
set -euo pipefail

# Switch to the project root directory
cd "$(dirname "$0")"

find_python() {
  if [ -n "${PYTHON:-}" ]; then
    if command -v "$PYTHON" >/dev/null 2>&1 && \
       "$PYTHON" -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)' >/dev/null 2>&1; then
      printf '%s\n' "$PYTHON"
      return 0
    fi
    echo "Error: PYTHON='$PYTHON' was not found or is older than Python 3.10." >&2
    return 1
  fi

  local candidate
  for candidate in python3 python3.14 python3.13 python3.12 python3.11 python3.10 python; do
    if command -v "$candidate" >/dev/null 2>&1 && \
       "$candidate" -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)' >/dev/null 2>&1; then
      printf '%s\n' "$candidate"
      return 0
    fi
  done

  echo "Error: Python 3.10 or newer not found on PATH." >&2
  return 1
}

PY="$(find_python)"

if [ ! -x .venv/bin/python ] || ! ./.venv/bin/python -m pip --version >/dev/null 2>&1; then
  echo "== creating .venv ($("$PY" --version))"
  if ! "$PY" -m venv --clear .venv; then
    echo "Error: Failed to create .venv. On Debian/Ubuntu, install python3-venv and try again." >&2
    exit 1
  fi
fi

echo "== installing requirements"
./.venv/bin/python -m pip install --upgrade pip
./.venv/bin/python -m pip install -r requirements.txt

for launcher in LinuxRun.sh AppleRun.command Whiskipedia.app/Contents/MacOS/Whiskipedia; do
  if [ -f "$launcher" ]; then
    chmod +x "$launcher"
  fi
done

echo
if [ "$(uname -s)" = "Darwin" ]; then
  echo "Done. Start Whiskipedia by double-clicking Whiskipedia.app or running ./AppleRun.command."
else
  echo "Done. Start Whiskipedia by running ./LinuxRun.sh."
fi
