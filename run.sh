#!/usr/bin/env bash
# Start BhavSetu on http://localhost:8000.
# Creates the virtual environment the first time, and installs (or repairs) the packages whenever any are missing.
set -euo pipefail
cd "$(dirname "$0")/backend"
PY=./.venv/bin/python

if [ ! -x "$PY" ]; then
  echo "Creating virtual environment..."
  "${PYTHON:-python3}" -m venv .venv
fi

if ! "$PY" -c "import importlib.util as u, sys; sys.exit(0 if all(u.find_spec(m) for m in ['fastapi', 'uvicorn', 'pydantic', 'httpx', 'multipart']) else 1)"; then
  echo "Installing packages into backend/.venv (the first time takes a minute or two)..."
  "$PY" -m pip install --disable-pip-version-check --no-cache-dir -r requirements.txt pytest
fi

PORT=${PORT:-8000}
echo "BhavSetu is starting. Open http://localhost:${PORT}"
exec "$PY" -m uvicorn bhavsetu.agent.app:app --host 127.0.0.1 --port "$PORT"
