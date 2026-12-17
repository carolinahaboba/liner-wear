#!/bin/bash
# Double-click on a Mac (or run ./start.command): updates the code, installs what is
# needed the first time, and opens the liner-wear app in the browser.
cd "$(dirname "$0")"
git pull --ff-only 2>/dev/null || echo "(could not update the code with git pull; using the local copy)"
PY=$(command -v python3.12 || command -v python3.11 || command -v python3)
if [ ! -x .venv/bin/python ]; then
  echo "First start: setting up (a few minutes)..."
  "$PY" -m venv .venv || { echo "Python 3.10+ is needed: https://www.python.org/downloads/"; read -r; exit 1; }
fi
.venv/bin/python -m pip install -q --upgrade pip >/dev/null
.venv/bin/python -m pip install -q -e . || { echo "Installing the requirements failed"; read -r; exit 1; }
exec .venv/bin/python -m liner_wear.cli app "$@"
