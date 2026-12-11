#!/usr/bin/env bash
set -eu
cd "$(dirname "$0")"
test -s web/dist/index.html || { echo 'Build the frontend first: cd web && npm ci && npm run build' >&2; exit 1; }
export PYTHONDONTWRITEBYTECODE=1
exec "${PYTHON:-python3}" backend/app.py
