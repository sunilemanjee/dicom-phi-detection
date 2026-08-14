#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="$(dirname "$SCRIPT_DIR")"
VENV_DIR="$PROJECT_DIR/venv"

# Load env vars
set -a
source "$PROJECT_DIR/variables.env"
set +a

echo "==> Creating virtual environment..."
python3.12 -m venv "$VENV_DIR"
source "$VENV_DIR/bin/activate"

echo "==> Upgrading pip..."
pip install --upgrade pip --quiet

echo "==> Installing eland with PyTorch (CPU) and transformers..."
pip install "eland[pytorch,sklearn]" transformers --quiet

echo "==> Deploying obi/deid_roberta_i2b2 to Elasticsearch Serverless..."
eland_import_hub_model \
  --url "$ES_URL" \
  --es-api-key "$API_KEY" \
  --hub-model-id d4data/biomedical-ner-all \
  --task-type ner \
  --start

echo "==> Done. Model deployed and started."
