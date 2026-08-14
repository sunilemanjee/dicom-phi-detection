#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(dirname "$SCRIPT_DIR")"

set -a; source "$ROOT_DIR/variables.env"; set +a
source "$ROOT_DIR/venv/bin/activate"

python "$SCRIPT_DIR/ingest_phi_patterns.py"
