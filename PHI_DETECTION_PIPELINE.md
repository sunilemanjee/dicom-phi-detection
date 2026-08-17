# PHI Detection Pipeline — Full Technical Description

> **Purpose:** Complete reference for replicating this pipeline as an Elasticsearch Workflow (or any orchestration system). Every step, data structure, threshold, model call, and ES query is documented exactly as implemented in `backend/pipeline.py` and `backend/es_client.py`.

---

## Entry Point

**HTTP trigger:** `POST /api/images/{doc_id}/process`

The endpoint (`backend/main.py`) fetches the image document from ES, then calls `process_image(es, doc_id, doc)`.

**Input:** An image document from the `dicom-images` index. The two fields consumed at the start are:
- `file_name` — e.g. `CR_000_phi.jpg`
- `image_description` — optional pre-computed VLM text description (used later in term percolation)

**Output written back to ES:** `ocr_blocks`, `ocr_text`, `phi_summary`, `term_evidence`, `processed: true`

---

## Pipeline Overview

```
JPEG on disk
    │
    ▼ Step 1: EasyOCR
List of OCR blocks [{text, x, y, w, h, confidence}]
    │
    ├─ For each block ──────────────────────────────────────────────────────────
    │       │
    │       ▼ Step 2: Regex Percolator (ES + Python re)
    │       List of matched PHI pattern docs
    │       │
    │       ▼ Step 3: Biomedical NER (ES ML inference)
    │       Dict of {entity_key: probability}
    │       │
    │       ▼ Step 4: Zero-shot Classification (ES ML inference)
    │       Dict of {label: probability}
    │       │
    │       ▼ Step 5: Extractive Q&A (ES ML inference)
    │       (answer: str, score: float)
    │       │
    │       → Enriched block with phi_detections[], ner_entities, scores
    │
    ├─ Step 6: Term Percolator — against full concatenated OCR text
    ├─ Step 7: Term Percolator — against image_description field
    │
    ▼ Step 8: Assemble phi_summary + term_evidence
    ▼ Step 9: ES Update (upsert results into dicom-images doc)
```

---

## Step 1 — OCR (EasyOCR)

**Library:** `easyocr` (CPU mode, English only)  
**Code:** `backend/ocr.py` → `extract_text_blocks(image_path)`

EasyOCR runs on the JPEG at `data/test/jpeg/{with_phi|without_phi}/{file_name}`. The reader is module-level singleton (initialized once per process).

**Call:**
```python
reader = easyocr.Reader(["en"], gpu=False, verbose=False)
results = reader.readtext(image_path, detail=1, paragraph=False)
```

**Output per detected text region:**
```json
{
  "text": "JOHN DOE",
  "x": 142,
  "y": 38,
  "w": 210,
  "h": 24,
  "confidence": 0.9871
}
```

Bounding box from EasyOCR is four corner points `[TL, TR, BR, BL]`. Normalized to `{x, y, w, h}` (top-left origin, pixel coordinates):
- `x = min(all x-coords)`
- `y = min(all y-coords)`
- `w = max(x) - min(x)`
- `h = max(y) - min(y)`

Empty text strings are dropped. No minimum confidence threshold is applied — all detected blocks pass through.

---

## Step 2 — Regex Percolator

**Code:** `es_client.py` → `percolate_text(es, text)`  
**ES Index:** `dicom-phi-percolator`

This is a two-pass hybrid: ES Lucene regexp for speed + Python `re` (PCRE) for precision.

### Pass 1 — ES Percolate (broad first pass)

```json
{
  "query": {
    "percolate": {
      "field": "query",
      "document": { "percolate_text": "<block text>" }
    }
  },
  "_source": ["label"],
  "size": 50
}
```

Each doc in `dicom-phi-percolator` stores a Lucene `regexp` query. ES evaluates the input text against all stored queries and returns the matching pattern labels. Results are collected into `percolate_candidates` (a set of label strings).

### Pass 2 — Python PCRE (validate + catch misses)

All 20 patterns are loaded from the index once (cached in memory). For each pattern:
1. Run `re.search(original_pattern, text, re.IGNORECASE)` against the block text
2. If matches → include in results (regardless of whether ES found it)
3. If `re.error` (invalid PCRE) → fall back to accepting the ES percolate result

This means Python `re` is the **authoritative** decision-maker. ES percolate is a fast pre-filter; Python catches anything ES missed due to Lucene's simplified regexp syntax (no `\d`, `\b`, `\s`, lookaheads).

### The 20 PHI Regex Patterns

| Label | Category | Severity |
|-------|----------|----------|
| SSN | identity | high |
| Phone Number | contact | high |
| Email Address | contact | high |
| Date of Birth | identity | high |
| Medical Record Number | identity | high |
| Patient Name | identity | high |
| US ZIP Code | location | medium |
| Street Address | location | medium |
| IP Address | network | medium |
| URL | network | medium |
| Driver License Number | identity | high |
| Credit Card Number | financial | high |
| Bank Account Number | financial | high |
| NPI Number | clinical | high |
| DEA Number | clinical | high |
| Health Plan Beneficiary Number | clinical | high |
| Accession Number | clinical | medium |
| Passport Number | identity | high |
| Date of Service | clinical | medium |
| Age | clinical | low |

### Output per matched pattern

```json
{
  "label": "Date of Birth",
  "category": "identity",
  "severity": "high",
  "description": "Dates in common formats near DOB/born/birthdate labels...",
  "source": "regex"
}
```

---

## Step 3 — Biomedical NER

**Code:** `es_client.py` → `run_ner(es, text)`  
**ES ML Model:** `d4data__biomedical-ner-all`

```python
es.ml.infer_trained_model(
    model_id="d4data__biomedical-ner-all",
    body={"docs": [{"text_field": text}]}
)
```

Returns `inference_results[0]["entities"]` — a list of detected named entities. Each entity has:
- `class_name` — entity type (e.g. `PATIENT`, `DATE`, `LOCATION`, `AGE`)
- `entity` — the matched text span
- `class_probability` — confidence 0–1

**Key building:**
```
{class_name}_{entity.replace(" ", "_")}  →  score
```
Example: `"PATIENT_John_Doe" → 0.973`

If the same key appears multiple times, only the highest probability is kept.

**PHI filter — which entity types trigger a detection:**

An entity is flagged as PHI if its `class_name` contains any of:
`PATIENT`, `NAME`, `DATE`, `AGE`, `ID`, `LOCATION`, `PERSON`

If any PHI entities found → `"ner"` added to `all_sources`.

### Output per block

```json
{
  "ner_entities": {
    "PATIENT_John_Doe": 0.973,
    "DATE_1985-03-22": 0.891
  }
}
```

Each PHI entity generates a detection entry:
```json
{
  "label": "PATIENT_John_Doe",
  "category": "ner",
  "severity": "medium",
  "description": "Named entity detected: PATIENT John Doe",
  "source": "ner"
}
```

---

## Step 4 — Zero-shot Classification

**Code:** `es_client.py` → `run_zero_shot(es, text)`  
**ES ML Model:** `moritzlaurer__deberta-v3-base-mnli-fever-anli`

```python
es.ml.infer_trained_model(
    model_id="moritzlaurer__deberta-v3-base-mnli-fever-anli",
    body={
        "docs": [{"text_field": text}],
        "inference_config": {
            "zero_shot_classification": {
                "labels": [
                    "PHI", "PII", "Patient Name", "Date of Birth",
                    "Medical Record", "Clinical Data", "Sensitive"
                ]
            }
        }
    }
)
```

Returns `top_classes` — each with `class_name` and `class_probability`.

**PHI score:** Maximum probability across `PHI`, `PII`, `Patient Name`, `Date of Birth` labels only.

**Threshold:** `PHI_ZERO_SHOT_THRESHOLD = 0.5`

If `phi_zs_score >= 0.5` → detection triggered.  
Severity: `"high"` if score > 0.8, else `"medium"`.

### Detection entry

```json
{
  "label": "High PHI/PII Probability",
  "category": "classification",
  "severity": "high",
  "description": "Zero-shot classifier scored 0.87 confidence this text contains PHI/PII.",
  "source": "zero_shot"
}
```

The raw score `zero_shot_phi_score` (rounded to 4 decimals) is stored on every enriched block regardless of whether it crosses the threshold.

---

## Step 5 — Extractive Q&A

**Code:** `es_client.py` → `run_qa(es, text)`  
**ES ML Model:** `deepset__electra-base-squad2`

```python
es.ml.infer_trained_model(
    model_id="deepset__electra-base-squad2",
    body={
        "docs": [{"text_field": text}],
        "inference_config": {
            "question_answering": {
                "question": "What PHI or PII information such as patient name, date of birth, social security number, or medical record number is present in this text?"
            }
        }
    }
)
```

Returns:
- `predicted_value` — the extracted answer span (substring of the input text)
- `prediction_probability` — confidence 0–1

**Threshold:** `PHI_QA_THRESHOLD = 0.05`

Both conditions must hold to trigger a detection:
1. `qa_score >= 0.05`
2. `qa_answer` is non-empty

Severity: `"high"` if score > 0.7, else `"medium"`.

### Detection entry

```json
{
  "label": "QA: \"John Doe\"",
  "category": "qa",
  "severity": "high",
  "description": "QA model identified 'John Doe' as potential PHI with 0.82 confidence.",
  "source": "qa"
}
```

Both `qa_answer` and `qa_score` (rounded to 4 decimals) are stored on every block.

---

## Per-block Enriched Output Structure

After all four detection layers, each OCR block becomes:

```json
{
  "text": "DOB: 03/22/1985",
  "x": 142,
  "y": 38,
  "w": 210,
  "h": 24,
  "confidence": 0.9871,
  "phi_detections": [
    {
      "label": "Date of Birth",
      "category": "identity",
      "severity": "high",
      "description": "Dates in common formats near DOB/born/birthdate labels...",
      "source": "regex"
    },
    {
      "label": "QA: \"03/22/1985\"",
      "category": "qa",
      "severity": "high",
      "description": "QA model identified '03/22/1985' as potential PHI with 0.91 confidence.",
      "source": "qa"
    }
  ],
  "ner_entities": {
    "DATE_03/22/1985": 0.923
  },
  "zero_shot_phi_score": 0.762,
  "qa_answer": "03/22/1985",
  "qa_score": 0.9142
}
```

---

## Step 6 — Term Percolation (OCR text)

**Code:** `es_client.py` → `percolate_terms(es, text)`  
**ES Index:** `dicom-phi-terms`

OCR text is concatenated from all blocks with ` | ` separator:
```
"JOHN DOE | DOB: 03/22/1985 | MRN: A123456 | ..."
```

ES Query:
```json
{
  "query": {
    "percolate": {
      "field": "query",
      "document": { "terms_text": "<concatenated OCR text>" }
    }
  },
  "_source": ["term", "label", "category", "severity"],
  "size": 50
}
```

Each doc in `dicom-phi-terms` stores either a `match` query (single token, `operator: "and"`) or `match_phrase` query (multi-word). ES evaluates the input text against all 64 stored queries and returns hits with BM25 relevance scores.

### The 64 PHI Term Indicators (by category)

**Identity:** DOB, date of birth, birth date, birthdate, born on, SSN, social security, social security number, patient id, patient name, patient identifier, age, years old, sex, gender, race, ethnicity

**Clinical:** MRN, medical record, medical record number, chart number, ACC, accession, accession number, NPI, national provider, DEA, DEA number, DOS, date of service, study date, exam date, attending physician, referring physician, treating physician, prescriber, admission date, admit date, discharge date, facility, ward, department, diagnosis, procedure code, CPT, ICD, lab result, medication, prescription, allergies, immunization

**Contact:** phone, telephone, cell phone, mobile, fax, email, e-mail, address, zip code, postal code

**Financial:** insurance, member id, policy number, beneficiary, group number, credit card, bank account, account number

**Location:** room number, bed number

### Return value

```json
[
  {
    "term": "DOB",
    "label": "Date of Birth Indicator",
    "category": "identity",
    "severity": "high",
    "score": 7.2341
  },
  {
    "term": "MRN",
    "label": "Medical Record Number Indicator",
    "category": "clinical",
    "severity": "high",
    "score": 6.1892
  }
]
```

Sorted descending by ES relevance score. Score reflects how strongly the term matched (BM25 — higher = rarer/more significant term in context).

**Score thresholds (defined in pipeline.py):**
- `TERM_SCORE_HIGH = 5.0` — high-confidence hit
- `TERM_SCORE_MED = 1.5` — minimum to include label in `phi_summary.matched_labels`

If any term hits → `"terms"` added to `all_sources`.

---

## Step 7 — Term Percolation (image_description)

Same query as Step 6, but document is `image_description` from the ES doc (pre-computed VLM text, if available).

Results stored separately as `desc_term_hits`. These do NOT trigger `all_sources.add("terms")` — only OCR hits drive that flag. Both sets are returned in `term_evidence`.

---

## Step 8 — Assemble Results

### phi_summary

```json
{
  "detected": true,
  "detection_count": 4,
  "sources": ["ner", "qa", "regex", "terms"],
  "matched_labels": ["Date of Birth", "PATIENT_John_Doe", "SSN", "Date of Birth Indicator"]
}
```

- `detected`: `true` if `total_detections > 0` OR any OCR term hits (step 6)
- `detection_count`: total count of `phi_detections` entries across all blocks (not unique)
- `sources`: sorted list of which layers fired
- `matched_labels`: union of all regex labels + NER keys + zero-shot/QA sentinel keys + term labels with score ≥ 1.5

### term_evidence

```json
{
  "ocr_hits": [
    {"term": "DOB", "label": "Date of Birth Indicator", "category": "identity", "severity": "high", "score": 7.23},
    {"term": "MRN", "label": "Medical Record Number Indicator", "category": "clinical", "severity": "high", "score": 6.19}
  ],
  "description_hits": [
    {"term": "patient name", "label": "Patient Name Indicator", "category": "identity", "severity": "high", "score": 4.11}
  ]
}
```

---

## Step 9 — ES Update

```python
es.update(
    index="dicom-images",
    id=doc_id,
    body={
        "doc": {
            "ocr_blocks": enriched_blocks,    # list of enriched block objects (nested)
            "ocr_text": ocr_text,             # concatenated plain text from all blocks
            "phi_summary": phi_summary,       # detection summary object
            "term_evidence": term_evidence,   # term hits from OCR text + image_description
            "processed": True
        }
    }
)
```

Partial update — only these five fields are written. All other fields (`file_name`, `image`, `contains_phi`, `image_description`, etc.) are untouched.

---

## Graceful Degradation

Each detection layer is wrapped in try/except. If a model is not deployed or an ES call fails:

| Layer | Failure behavior |
|-------|-----------------|
| Regex percolator | ES percolate skipped; Python re still runs all patterns against block text — full regex coverage maintained |
| NER | Returns `{}` — block gets `ner_entities: {}`, no NER detections |
| Zero-shot | Returns `{}` — `zero_shot_phi_score: 0.0`, no zero-shot detection |
| Q&A | Returns `("", 0.0)` — `qa_answer: ""`, no QA detection |
| Term percolator (either call) | Returns `[]` — no term hits, does not set `"terms"` source |

The pipeline never raises — it always writes back to ES with whatever results were obtained.

---

## Execution Characteristics

| Characteristic | Detail |
|----------------|--------|
| Trigger | Synchronous HTTP request (blocking) |
| Parallelism | None — all steps run sequentially per block, blocks processed sequentially |
| OCR runtime | ~3–15 sec per image (CPU, depends on image size and text density) |
| NER / Zero-shot / QA | ~200–500 ms per block per model (ES ML inference) |
| Total runtime | ~10–60 sec per image (dominated by OCR + N_blocks × 3 ML calls) |
| Pattern cache | `_load_all_patterns` cached in Python module memory after first call |
| ES reads | 1 GET (image doc) + 1 percolate per block + 3 ML infer per block + 2 percolate (terms) |
| ES writes | 1 UPDATE at the end |
| Idempotent | Yes — re-running overwrites all five fields with fresh results |

---

## Key Constants

```python
# pipeline.py
PHI_ZERO_SHOT_THRESHOLD = 0.5    # minimum zero-shot score to flag a block
PHI_QA_THRESHOLD        = 0.05   # minimum QA score to flag a block
TERM_SCORE_HIGH         = 5.0    # BM25 score for high-confidence term hit
TERM_SCORE_MED          = 1.5    # minimum BM25 score to include term label in phi_summary

# es_client.py
NER_MODEL        = "d4data__biomedical-ner-all"
ZERO_SHOT_MODEL  = "moritzlaurer__deberta-v3-base-mnli-fever-anli"
QA_MODEL         = "deepset__electra-base-squad2"
QA_QUESTION      = "What PHI or PII information such as patient name, date of birth, social security number, or medical record number is present in this text?"
PERCOLATOR_INDEX = "dicom-phi-percolator"
TERMS_INDEX      = "dicom-phi-terms"
DICOM_INDEX      = "dicom-images"

# NER PHI entity class filter
PHI_NER_TYPES = ["PATIENT", "NAME", "DATE", "AGE", "ID", "LOCATION", "PERSON"]

# Zero-shot PHI label subset (scored for phi_zs_score)
PHI_ZS_LABELS = ["PHI", "PII", "Patient Name", "Date of Birth"]

# All zero-shot candidate labels passed to the model
ZS_ALL_LABELS = ["PHI", "PII", "Patient Name", "Date of Birth", "Medical Record", "Clinical Data", "Sensitive"]
```

---

## Notes for Elasticsearch Workflow Migration

1. **OCR is external** — EasyOCR runs in Python, not in ES. In a workflow, this would need to be an external processor step (e.g. a script processor or an Elastic Serverless forwarder calling a Python service) that populates `ocr_blocks` before the ES-native steps begin.

2. **Regex percolator already runs in ES** — Step 2's ES percolate call is pure ES and maps directly to a workflow enrich/percolate processor. The Python `re` validation pass is the only non-ES part.

3. **ML inference is already ES-native** — Steps 3, 4, 5 use `_ml/trained_models/{model}/_infer` — these map directly to ES inference processors in an ingest pipeline.

4. **Term percolator already runs in ES** — Steps 6 and 7 are pure ES percolate queries, identical to Step 2.

5. **The per-block loop is the main orchestration challenge** — a workflow would need to iterate over `ocr_blocks` (a nested array) and run 4 operations on each element. ES ingest pipelines support `foreach` processor for exactly this.

6. **The final ES update is trivial** — already just an `update` API call with `doc: {...}`.
