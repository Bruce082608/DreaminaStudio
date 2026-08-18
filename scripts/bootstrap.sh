#!/usr/bin/env bash
# Bootstrap a local development environment for Dreamina Studio (macOS / Linux).
# Creates backend/.venv, installs pinned backend dependencies and npm packages.
set -euo pipefail

cd "$(dirname "$0")/.."

if ! command -v python3 >/dev/null 2>&1; then
    echo "error: python3 is required (3.10+ recommended to match the Docker image)" >&2
    exit 1
fi

if ! command -v npm >/dev/null 2>&1; then
    echo "error: npm is required (Node 20.19+ recommended)" >&2
    exit 1
fi

if [ ! -d backend/.venv ]; then
    echo ">> creating backend/.venv"
    python3 -m venv backend/.venv
fi

echo ">> installing backend dependencies"
backend/.venv/bin/python -m pip install --quiet --upgrade pip
backend/.venv/bin/python -m pip install --quiet -r backend/requirements.txt

if [ ! -d node_modules ]; then
    echo ">> installing frontend dependencies"
    npm ci
fi

echo ""
echo "Bootstrap complete."
echo "  Activate the backend venv:  source backend/.venv/bin/activate"
echo "  Run backend tests:          make test-backend"
echo "  Run the full gate:          make verify"
