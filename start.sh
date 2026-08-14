#!/usr/bin/env bash
# Start backend (serves frontend at http://localhost:8000).
# For dev mode with hot reload: run "cd frontend && npm run dev" separately.
set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
VENV="$PROJECT_DIR/venv"

echo "[build] Building frontend..."
cd "$PROJECT_DIR/frontend" && npm run build --silent
cd "$PROJECT_DIR"

if [ -f "$PROJECT_DIR/variables.env" ]; then
  set -a
  source "$PROJECT_DIR/variables.env"
  set +a
fi

source "$VENV/bin/activate"
echo "[backend] Starting at http://localhost:8000"
python backend/main.py
