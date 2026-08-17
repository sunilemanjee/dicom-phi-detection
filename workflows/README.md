# Kibana Workflows

Four workflows power the DICOM PHI detection pipeline. All are triggered manually via the Kibana Workflows API (`POST /api/workflows/workflow/{id}/run`). The Python backend (`backend/workflow_client.py`) calls this API directly.

## dicom-phi-block-analysis

**File:** `dicom-phi-block-analysis.yml`

Core per-block ML pipeline. Called once per OCR text block for every image processed.

**Inputs:** `group_id`, `block_index`, `block_text`, `doc_id`

**Flow:**
1. Creates a placeholder doc in `dicom-phi-blocks` with `complete: false`
2. Runs 4 ML steps in **parallel** (`ml_parallel`):
   - `regex` — percolates block text against `dicom-phi-percolator` (regex pattern matching)
   - `ner` — runs biomedical NER (`d4data__biomedical-ner-all`) to extract named entities
   - `zero_shot` — classifies block as PHI/PII using zero-shot classifier (`moritzlaurer__deberta-v3-base-mnli-fever-anli`)
   - `qa` — extracts PHI via QA model (`deepset__electra-base-squad2`)
   - Each branch writes its result directly to `dicom-phi-blocks` via partial update
3. Sets `complete: true` on the block doc so Python can stop polling

**Writes to:** `dicom-phi-blocks` index (keyed by `{group_id}_{block_index}`)

**Python consumer:** `workflow_client.execute_block_workflow()` triggers and polls until `complete: true`

---

## dicom-phi-detection-pipeline

**File:** `dicom-phi-detection-pipeline.yml`

Document-level term percolation pipeline. Called once per image, concurrently with block ML.

**Inputs:** `doc_id`, `ocr_text`, `image_description` (optional)

**Flow:**
1. Runs 3 percolation queries in **parallel** (`percolate_parallel`):
   - `term_ocr` — percolates full OCR text against `dicom-phi-terms` keyword index, writes `term_evidence.ocr_hits_json`
   - `term_desc` — percolates VLM image description against `dicom-phi-terms`, writes `term_evidence.description_hits_json`
   - `regex` — percolates OCR text against `dicom-phi-percolator` regex patterns, writes `term_evidence.regex_hits_json`
   - Each branch writes its JSON hits directly to `dicom-images` via partial update
2. Sets `term_evidence.complete: true`

**Writes to:** `dicom-images` index (keyed by `doc_id`)

**Python consumer:** `workflow_client.trigger_percolate_workflow()` fires and forgets; `poll_term_evidence()` polls until `complete: true`

---

## dicom-phi-ml-test

**File:** `dicom-phi-ml-test.yml`

Developer utility for testing all ML steps against arbitrary text. Not called by the demo backend.

**Inputs:** `text`

**Flow:** Runs regex percolation, term percolation, NER, zero-shot, and QA sequentially, then outputs a summary via `workflow.output`.

**Use:** Test or debug PHI detection against a specific text string from the Kibana Workflows UI.

---

## dicom-phi-pattern-matcher

**File:** `dicom-phi-pattern-matcher.yml`

Developer utility that iterates over all patterns in `dicom-phi-patterns` and tests each regex against input text using `data.regexExtract`. Outputs matched patterns to the console.

**Inputs:** `text`

**Use:** Verify that PHI regex patterns are correctly defined and matching as expected.
