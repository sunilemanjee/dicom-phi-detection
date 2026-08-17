# Elasticsearch Indices

Six indices back the DICOM PHI detection demo. All mappings are stored as JSON files in this directory. To recreate an index, `PUT /{index}` with the mapping file as the request body.

## dicom-images

**File:** `dicom-images.json`

Primary index. One document per DICOM image.

| Field | Type | Purpose |
|---|---|---|
| `file_name` | keyword | JPEG filename on disk |
| `contains_phi` | boolean | Ground-truth label (set at ingest) |
| `processed` | boolean | True once OCR + ML pipeline has run |
| `redacted` | boolean | True once user has confirmed and redacted |
| `ocr_text` | text | All OCR blocks joined with ` \| ` |
| `ocr_blocks` | nested | Per-block text, bounding box, and ML detections |
| `phi_summary` | object | Aggregate detection count, sources, matched labels |
| `term_evidence` | object | Term percolation results (JSON strings + `complete` flag) written by `dicom-phi-detection-pipeline` |
| `image_description` | text | VLM description from Jina VLM (optional) |
| `redacted_block_indices` | long | Block indices the user chose to redact |

---

## dicom-phi-terms

**File:** `dicom-phi-terms.json`

Percolator index for PHI keyword/phrase matching. Each document stores a `match_phrase` or `match` query for a specific PHI-related term. Used by `dicom-phi-detection-pipeline` to run term percolation against OCR text and image descriptions.

| Field | Type | Purpose |
|---|---|---|
| `query` | percolator | Stored ES query (match/match_phrase) |
| `term` | keyword | The keyword or phrase being matched |
| `label` | keyword | Human-readable label (e.g. "Date of Birth Indicator") |
| `category` | keyword | `identity`, `clinical`, `contact`, `financial`, `location` |
| `severity` | keyword | `high`, `medium`, `low` |

Populated by: `ingest/ingest_phi_patterns.py` and `scripts/setup_phi_terms.py`

---

## dicom-phi-percolator

**File:** `dicom-phi-percolator.json`

Percolator index for regex-based PHI pattern matching. Each document stores a `regexp` or `match` query derived from a PHI regex pattern. Used by both `dicom-phi-block-analysis` (per block) and `dicom-phi-detection-pipeline` (full OCR text).

| Field | Type | Purpose |
|---|---|---|
| `query` | percolator | Stored ES query converted from regex |
| `label` | keyword | Pattern label (e.g. "SSN", "Date of Birth") |
| `category` | keyword | PHI category |
| `severity` | keyword | `high`, `medium`, `low` |
| `description` | text | Human-readable description of what the pattern matches |
| `original_pattern` | text | Raw PCRE regex — used by Python for exact validation after ES percolation |

Populated by: `ingest/ingest_phi_patterns.py` and `scripts/setup_percolator.py`

---

## dicom-phi-blocks

**File:** `dicom-phi-blocks.json`

Analytics / result staging index. One document per OCR block per pipeline run. Written by `dicom-phi-block-analysis` workflow; read and transformed by Python (`workflow_client._transform_block_doc`).

| Field | Type | Purpose |
|---|---|---|
| `group_id` | text | `{doc_id}_{timestamp}` — unique per pipeline run |
| `block_index` | text | Position of this block in the image |
| `block_text` | text | OCR text for this block |
| `doc_id` | text | Parent `dicom-images` document ID |
| `complete` | boolean | Set to `true` by `mark_complete` step; Python polls on this |
| `regex_matches` | text | JSON string — percolator hits from `dicom-phi-percolator` |
| `ner_entities` | text | JSON string — NER inference results |
| `zero_shot_scores` | text | JSON string — zero-shot classification results |
| `qa_answer` | text | Extracted PHI answer from QA model |
| `qa_score` | text | QA model confidence score |

Document ID: `{group_id}_{block_index}`

---

## dicom-vlm-cache

**File:** `dicom-vlm-cache.json`

Cache for Jina VLM responses. Prevents repeated API calls for the same image + question pair.

| Field | Type | Purpose |
|---|---|---|
| `doc_id` | keyword | Parent image document ID |
| `question` | keyword | Question asked (lowercased, trimmed) |
| `answer` | text (not indexed) | VLM response text |
| `created_at` | date | Cache entry timestamp |

Lookup is exact match on `(doc_id, question)`. Created automatically by `es_client.py` if it does not exist.

---

## dicom-phi-patterns

**File:** `dicom-phi-patterns.json`

Source-of-truth for PHI regex patterns. Used by `dicom-phi-pattern-matcher` workflow (iterates patterns client-side) and by the ingest scripts that populate `dicom-phi-percolator`.

| Field | Type | Purpose |
|---|---|---|
| `label` | keyword | Pattern name (e.g. "SSN", "Phone Number") |
| `category` | keyword | PHI category |
| `severity` | keyword | `high`, `medium`, `low` |
| `description` | text | What the pattern matches and why |
| `pattern` | keyword (not indexed) | Raw PCRE regex string |

Populated by: `scripts/setup_phi_terms.py`
