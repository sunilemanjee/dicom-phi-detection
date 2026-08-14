#!/usr/bin/env bash
# One-shot ES setup: indices, patterns, ingest images.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="$(dirname "$SCRIPT_DIR")"
VENV="$PROJECT_DIR/venv"

set -a
source "$PROJECT_DIR/variables.env"
set +a

source "$VENV/bin/activate"

echo "==> Setting up regex percolator index..."
python "$SCRIPT_DIR/setup_percolator.py"

echo ""
echo "==> Setting up PHI terms percolator index..."
python "$SCRIPT_DIR/setup_phi_terms.py"

echo ""
echo "==> Migrating dicom-images to v2 mapping..."
python "$SCRIPT_DIR/setup_dicom_index.py"

echo ""
echo "==> Ingesting JPEG images into Elasticsearch..."
python "$PROJECT_DIR/ingest/ingest_images.py"

echo ""
echo "==> Done!"
echo ""
echo "==> (Optional) Upload ML models — one-time, requires Eland, takes 5–15 min each:"
echo "    bash $SCRIPT_DIR/deploy_ner_model.sh        # NER: d4data/biomedical-ner-all"
echo "    python $SCRIPT_DIR/upload_qa_model.py       # QA:  deepset/electra-base-squad2"
echo "    python $SCRIPT_DIR/upload_deberta_qa_model.py  # Zero-shot: moritzlaurer/deberta-v3-base-mnli"
echo ""
echo "==> Run the demo:"
echo "    bash $PROJECT_DIR/start.sh"
