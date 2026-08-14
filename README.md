# DICOM PHI Detection

Automated PHI/PII detection and redaction in medical images, powered by Elasticsearch.

OCR extracts text from DICOM-exported JPEGs. A five-layer detection pipeline flags protected health information. A React UI shows bounding-box overlays, detection evidence, and a full redaction + export workflow including:
- Confirm and apply black-rectangle redactions
- Export redacted images as valid DICOM files
- Ask the Jina VLM questions about any image (streamed, cached in ES)

---

## Architecture

```
┌──────────────────────────────────────────────────────────────────┐
│                         Browser (React)                          │
│  Sidebar · Bounding-box overlay · Detection panel                │
│  Original / Redacted / Compare tabs · VLM Q&A panel             │
│  Download Redacted JPEG · Export as DICOM                        │
└─────────────────────────┬────────────────────────────────────────┘
                          │ HTTP
┌─────────────────────────▼────────────────────────────────────────┐
│                   FastAPI backend (port 8000)                     │
│  GET  /api/images                   list all images              │
│  GET  /api/images/{id}              image document               │
│  POST /api/images/{id}/process      run detection pipeline       │
│  GET  /api/images/{id}/file         serve original JPEG          │
│  GET  /api/images/{id}/redacted-file  serve redacted JPEG        │
│  POST /api/images/{id}/confirm      redact + store in ES         │
│  GET  /api/images/{id}/export-dicom download as DICOM file       │
│  POST /api/images/{id}/ask          stream VLM answer (SSE)      │
│  POST /api/reset                    reset demo state             │
└─────────────────────────┬────────────────────────────────────────┘
                          │
┌─────────────────────────▼────────────────────────────────────────┐
│                    Detection pipeline                             │
│  1. EasyOCR          text + bounding boxes per block             │
│  2. Regex percolator  dicom-phi-percolator (Lucene + Python re)  │
│  3. Term percolator   dicom-phi-terms (64 keyword/phrase queries) │
│  4. NER               d4data/biomedical-ner-all (ES ML)          │
│  5. Zero-shot         moritzlaurer/deberta-v3-base-mnli (ES ML)  │
│  6. Q&A               deepset/electra-base-squad2 (ES ML)        │
│  7. Pillow redaction  black rectangles over selected blocks      │
└─────────────────────────┬────────────────────────────────────────┘
                          │
┌─────────────────────────▼────────────────────────────────────────┐
│              Elasticsearch (Serverless or hosted)                 │
│  dicom-images          image docs + ocr_blocks (nested)          │
│  dicom-phi-percolator  17 regex PHI patterns                     │
│  dicom-phi-terms       64 keyword/phrase percolator docs         │
│  dicom-vlm-cache       VLM Q&A cache keyed by (image_id, question)│
└──────────────────────────────────────────────────────────────────┘
```

### Detection sources

| Source | Index / Model | What it catches |
|--------|--------------|-----------------|
| Regex percolator | `dicom-phi-percolator` | SSN, DOB, phone, MRN, accession, dates, names, addresses, credit cards |
| Term percolator | `dicom-phi-terms` | 64 PHI indicator keywords/phrases in OCR text and image description |
| NER | `d4data__biomedical-ner-all` | Biomedical named entities per OCR block |
| Zero-shot | `moritzlaurer__deberta-v3-base-mnli-fever-anli` | Semantic PHI/PII classification |
| Q&A | `deepset__electra-base-squad2` | Extractive answer to "What PHI is present?" |
| Jina VLM | `api-beta-vlm.jina.ai` (external) | Visual understanding + natural-language Q&A |

---

## Prerequisites

| Requirement | Notes |
|-------------|-------|
| Python 3.10+ | `python3 --version` |
| Node.js 18+ | `node --version` |
| Elasticsearch Serverless (or hosted 8.x+) | Cloud endpoint + API key |
| Jina AI account | Free tier available at [jina.ai](https://jina.ai) — needed for VLM Q&A feature |
| Git | For cloning |

---

## Quick start

### 1. Clone the repo

```bash
git clone <repo-url>
cd dicom-phi-detection
```

### 2. Configure credentials

```bash
cp variables.env.example variables.env
```

Edit `variables.env` and fill in:

```bash
ES_URL=https://<your-deployment>.es.<region>.aws.elastic.cloud
API_KEY=<your-elasticsearch-api-key>
JINA_API_KEY=<your-jina-api-key>
```

> `variables.env` is gitignored and must never be committed.

### 3. Create Python virtual environment

```bash
python3 -m venv venv
source venv/bin/activate   # Windows: venv\Scripts\activate
pip install -r requirements.txt
```

> First install takes several minutes — PyTorch and EasyOCR are large.

### 4. Install frontend dependencies

```bash
cd frontend && npm install && cd ..
```

### 5. Set up Elasticsearch indices + ingest images

```bash
bash scripts/setup_all.sh
```

This script:
- Creates `dicom-phi-percolator` with 17 regex PHI patterns
- Creates `dicom-phi-terms` with 64 keyword/phrase percolator docs
- Creates/migrates `dicom-images` with the v2 mapping
- Ingests all 10 JPEG test images into `dicom-images`

The `dicom-vlm-cache` index is created automatically on first use.

### 6. (Optional) Upload ML models — one-time, takes 5–15 min each

The NER, zero-shot, and Q&A models run inside Elasticsearch ML. Upload them once with Eland:

```bash
source venv/bin/activate

# Biomedical NER (required for NER detections)
bash scripts/deploy_ner_model.sh

# Q&A model — deepset/electra-base-squad2 (~476 MB)
python scripts/upload_qa_model.py

# Zero-shot classifier — moritzlaurer/deberta-v3-base-mnli (~700 MB)
python scripts/upload_deberta_qa_model.py
```

> The pipeline degrades gracefully — if a model is unavailable that detection layer is skipped.

### 7. Run the demo

```bash
bash start.sh
```

Open **http://localhost:8000**

---

## Development mode (hot reload)

```bash
# Terminal 1 — backend (auto-reload on save)
source venv/bin/activate
python backend/main.py

# Terminal 2 — frontend (Vite on port 5173, proxies /api to 8000)
cd frontend && npm run dev
```

Open http://localhost:5173

---

## Using the demo

1. **Select an image** from the left sidebar.
2. Click **Run PHI Detection** — runs OCR + all five detection layers.
3. The **Original** tab shows the image with colored bounding-box overlays on each OCR block.
4. The **Detection Results** panel shows per-block pattern matches, NER entities, zero-shot scores, Q&A answers, and keyword evidence.
5. Check any blocks containing PHI and click **Confirm & Redact**.
6. Switch to the **Redacted** tab — verify the black-rectangle redactions.
7. **Download Redacted JPEG** saves the redacted image.
8. **Export as DICOM** converts the redacted JPEG to a valid DICOM file for download.

### VLM Q&A (Original tab)

Below the image on the Original tab:

- Click a suggestion chip ("Describe this image in detail." / "Does this image contain PHI data?") or type a custom question.
- Click **Ask** — the Jina VLM response streams token-by-token.
- Repeated identical questions on the same image are served from the `dicom-vlm-cache` ES index instantly (exact string match on image ID + question).

---

## Project structure

```
dicom-phi-detection/
├── backend/
│   ├── main.py            FastAPI app — endpoints, VLM streaming, DICOM export
│   ├── es_client.py       ES helpers: percolate, NER, zero-shot, QA, VLM cache
│   ├── ocr.py             EasyOCR wrapper (text + bounding boxes)
│   ├── pipeline.py        Full detection pipeline orchestrator
│   ├── redaction.py       Pillow black-rectangle redaction
│   └── dicom_export.py    JPEG → DICOM conversion (pydicom)
├── frontend/
│   └── src/
│       ├── App.jsx                 Root component — state, tabs, VLM panel
│       ├── api.js                  API client (fetch + SSE streaming)
│       └── components/
│           ├── ImageList.jsx       Sidebar with status badges
│           ├── ImageViewer.jsx     Image + SVG bounding-box overlay
│           └── DetectionPanel.jsx  Per-block + keyword evidence panel
├── index/
│   ├── dicom_images_v2_mapping.json   Image index mapping
│   ├── percolator_mapping.json        Regex percolator mapping
│   ├── phi_patterns_docs.json         17 PHI regex pattern documents
│   ├── phi_terms_mapping.json         Keyword term percolator mapping
│   └── phi_terms_docs.json            64 PHI keyword/phrase documents
├── scripts/
│   ├── setup_percolator.py      Create dicom-phi-percolator
│   ├── setup_phi_terms.py       Create dicom-phi-terms
│   ├── setup_dicom_index.py     Create/migrate dicom-images (v2)
│   ├── setup_all.sh             One-shot: all indices + ingest
│   ├── deploy_ner_model.sh      Upload biomedical NER via Eland
│   ├── upload_qa_model.py       Upload Q&A model via Eland
│   ├── upload_deberta_qa_model.py  Upload zero-shot model via Eland
│   ├── jina_vlm_extract.py      Batch VLM extraction (offline pre-processing)
│   ├── run_vlm_detection.py     Run VLM on all images, save responses
│   └── generate_test_dataset.py Generate test dataset from DICOMs
├── ingest/
│   ├── ingest_images.py         Index JPEG images into dicom-images
│   ├── ingest_phi_patterns.py   (Legacy) Index into old dicom-phi-patterns index
│   ├── run_image_ingest.sh      Shell wrapper for ingest_images.py
│   └── run_ingest_phi_patterns.sh  (Legacy) Shell wrapper
├── data/
│   └── test/
│       └── jpeg/
│           ├── with_phi/        5 JPEG images with synthetic PHI burned in
│           └── without_phi/     5 clean JPEG images
├── variables.env.example    Credentials template — copy to variables.env
├── requirements.txt         Python dependencies
├── start.sh                 Build frontend + start backend (production)
└── architecture.html        Interactive architecture diagram
```

---

## Elasticsearch indices

| Index | Purpose |
|-------|---------|
| `dicom-images` | One doc per JPEG — stores file name, OCR blocks (nested), PHI summary, term evidence, redaction state |
| `dicom-phi-percolator` | 17 `regexp` percolator queries (SSN, DOB, MRN, phone, etc.) |
| `dicom-phi-terms` | 64 `match` / `match_phrase` percolator queries (DOB, SSN, MRN abbreviations, clinical phrases) |
| `dicom-vlm-cache` | VLM Q&A cache — `keyword` fields on `doc_id` + `question`, exact-match lookup, `text` answer |

### VLM cache design

Questions are stored and retrieved with exact string match (`keyword` field type + `bool` filter `term` queries). Two identical questions on two different images never share a cache hit. Two different questions on the same image also never share a hit. Case is normalized to lowercase before storing and querying.

---

## Percolator design

### Regex percolator (`dicom-phi-percolator`)

Each doc stores a Lucene `regexp` query **and** the original PCRE pattern. The pipeline:
1. ES executes Lucene regexp across all shards (fast, distributed)
2. Python `re` validates each ES hit against the original PCRE (eliminates false positives from Lucene simplification)
3. Python `re` also runs every pattern directly (catches anything the Lucene conversion missed)

### Term percolator (`dicom-phi-terms`)

Each doc is a `match` (single token) or `match_phrase` (multi-word) query. Run against:
- Full concatenated OCR text
- `image_description` field (populated by VLM or pre-extraction)

Relevance score signals strength of evidence.
