#!/usr/bin/env bash
set -euo pipefail

# Switch to the project root directory
cd "$(dirname "$0")"

# Ensure the local virtual environment exists
if [ ! -x .venv/bin/python ]; then
  echo "No .venv found - run ./setup.sh first." >&2
  exit 1
fi

# Launch Whiskipedia inside the virtual environment
exec ./.venv/bin/python main.py "$@"
