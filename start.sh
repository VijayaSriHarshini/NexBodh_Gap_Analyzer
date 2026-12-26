#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")"

if [ ! -d ".venv" ]; then
  echo "Creating Python virtual environment..."
  python3 -m venv .venv
fi

# shellcheck disable=SC1091
source .venv/bin/activate
pip install --quiet --upgrade pip
pip install --quiet -r requirements.txt

PORT="${PORT:-8000}"
echo "Starting Nexbodh on http://localhost:${PORT}"
exec uvicorn backend.main:app --host 0.0.0.0 --port "${PORT}"
