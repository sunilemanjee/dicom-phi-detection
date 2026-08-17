"""
Client for executing the Kibana workflow `dicom-phi-block-analysis` per OCR block.

Flow per block:
  1. POST {KIBANA_URL}/api/workflows/workflow/dicom-phi-block-analysis/run  →  async execution
  2. Poll dicom-phi-blocks ES index until the result doc appears
  3. Transform raw JSON-string fields into phi_detections + scalar scores

Falls back to empty results on any failure so the pipeline always gets a
consistent dict back.
"""
from __future__ import annotations

import json
import time
import ssl
import urllib.request
import urllib.error
from elasticsearch import Elasticsearch

WORKFLOW_ID = "dicom-phi-block-analysis"
PERCOLATE_WORKFLOW_ID = "dicom-phi-detection-pipeline"
BLOCKS_INDEX = "dicom-phi-blocks"

PHI_NER_CLASSES = {"PATIENT", "PERSON", "NAME", "DATE", "AGE", "ID", "LOCATION", "HOSPITAL", "DOCTOR"}
PHI_ZERO_SHOT_LABELS = {"PHI", "PII", "Patient Name", "Date of Birth", "Medical Record"}

_EMPTY_RESULT: dict = {
    "phi_detections": [],
    "zero_shot_phi_score": 0.0,
    "qa_answer": "",
    "qa_score": 0.0,
}

_ssl_ctx = ssl._create_unverified_context()


# ── Kibana trigger ──────────────────────────────────────────────────────────────

def _trigger_workflow(
    kibana_url: str,
    api_key: str,
    group_id: str,
    block_index: int,
    block_text: str,
    doc_id: str,
) -> bool:
    """POST to Kibana workflow run API. Returns True on HTTP 2xx."""
    url = f"{kibana_url.rstrip('/')}/api/workflows/workflow/{WORKFLOW_ID}/run"
    body = json.dumps({
        "inputs": {
            "group_id": group_id,
            "block_index": block_index,
            "block_text": block_text,
            "doc_id": doc_id,
        }
    }).encode()
    req = urllib.request.Request(
        url, data=body, method="POST",
        headers={
            "Authorization": f"ApiKey {api_key}",
            "kbn-xsrf": "true",
            "Content-Type": "application/json",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=30, context=_ssl_ctx) as r:
            return 200 <= r.status < 300
    except urllib.error.HTTPError as e:
        print(f"[workflow_client] trigger HTTP {e.code}: {e.read(300).decode()}")
        return False
    except Exception as e:
        print(f"[workflow_client] trigger failed: {e}")
        return False


# ── ES polling ─────────────────────────────────────────────────────────────────

def _poll_block_doc(
    es: Elasticsearch,
    block_key: str,
    retries: int = 20,
    delay: float = 2.0,
) -> dict | None:
    """Poll dicom-phi-blocks until complete:true is set by mark_complete step."""
    for attempt in range(retries):
        try:
            resp = es.get(index=BLOCKS_INDEX, id=block_key, ignore=[404])
            if resp.get("found") and resp["_source"].get("complete"):
                return resp["_source"]
        except Exception as e:
            print(f"[workflow_client] poll {attempt + 1}/{retries} error: {e}")
        time.sleep(delay)
    return None


# ── Helpers ────────────────────────────────────────────────────────────────────

def _safe_json(raw, fallback):
    if not raw:
        return fallback
    try:
        return json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        return fallback


# ── Transformation ─────────────────────────────────────────────────────────────

def _transform_block_doc(block_doc: dict) -> dict:
    """
    Convert a raw dicom-phi-blocks document (JSON-string fields) into the shape
    expected by each ocr_blocks entry in dicom-images:

      phi_detections:      list[{label, severity, source, description}]
      zero_shot_phi_score: float
      qa_answer:           str
      qa_score:            float
    """
    phi_detections: list[dict] = []

    # Regex matches
    hits = _safe_json(block_doc.get("regex_matches"), [])
    for hit in hits:
        src = hit.get("_source", {})
        label = src.get("label", "")
        if label:
            phi_detections.append({
                "label": label,
                "severity": src.get("severity", "medium"),
                "source": "regex",
                "description": src.get("category", ""),
            })

    # NER entities
    ner_results = _safe_json(block_doc.get("ner_entities"), [])
    if ner_results:
        for ent in ner_results[0].get("entities", []):
            class_name = ent.get("class_name", "")
            prob = float(ent.get("class_probability", 0))
            if prob >= 0.5 and any(k in class_name.upper() for k in PHI_NER_CLASSES):
                entity_text = ent.get("entity", "")
                phi_detections.append({
                    "label": f"{class_name}: {entity_text}" if entity_text else class_name,
                    "severity": "high" if prob >= 0.8 else "medium",
                    "source": "ner",
                    "description": f"confidence: {prob:.0%}",
                })

    # Zero-shot classification
    zero_shot_phi_score = 0.0
    top_phi_label = "PHI"
    zs_results = _safe_json(block_doc.get("zero_shot_scores"), [])
    if zs_results:
        for cls in zs_results[0].get("top_classes", []):
            name = cls.get("class_name", "")
            prob = float(cls.get("class_probability", 0))
            if name in PHI_ZERO_SHOT_LABELS and prob > zero_shot_phi_score:
                zero_shot_phi_score = prob
                top_phi_label = name
        if zero_shot_phi_score >= 0.5:
            phi_detections.append({
                "label": top_phi_label,
                "severity": "high",
                "source": "zero_shot",
                "description": f"confidence: {zero_shot_phi_score:.0%}",
            })

    # QA model
    qa_answer = block_doc.get("qa_answer", "") or ""
    try:
        qa_score = float(block_doc.get("qa_score", 0) or 0)
    except (TypeError, ValueError):
        qa_score = 0.0

    if qa_score >= 0.05 and qa_answer:
        phi_detections.append({
            "label": f"QA: {qa_answer}",
            "severity": "medium",
            "source": "qa",
            "description": f"confidence: {qa_score:.0%}",
        })

    return {
        "phi_detections": phi_detections,
        "zero_shot_phi_score": round(zero_shot_phi_score, 4),
        "qa_answer": qa_answer,
        "qa_score": round(qa_score, 4),
    }


# ── Public entry point ─────────────────────────────────────────────────────────

def execute_block_workflow(
    es: Elasticsearch,
    kibana_url: str,
    api_key: str,
    group_id: str,
    block_index: int,
    block_text: str,
    doc_id: str,
) -> dict:
    """
    Trigger the Kibana workflow `dicom-phi-block-analysis` for one OCR block,
    wait for the result doc in dicom-phi-blocks, and return the transformed
    phi_detections shape expected by the React UI.

    Returns:
        {
          "phi_detections":      list[{label, severity, source, description}],
          "zero_shot_phi_score": float,
          "qa_answer":           str,
          "qa_score":            float,
        }
    """
    if not block_text.strip():
        return dict(_EMPTY_RESULT)

    block_key = f"{group_id}_{block_index}"

    ok = _trigger_workflow(kibana_url, api_key, group_id, block_index, block_text, doc_id)
    if not ok:
        print(f"[workflow_client] skipping block {block_index} — trigger failed")
        return dict(_EMPTY_RESULT)

    block_doc = _poll_block_doc(es, block_key)
    if block_doc is None:
        print(f"[workflow_client] timeout waiting for {block_key} in {BLOCKS_INDEX}")
        return dict(_EMPTY_RESULT)

    return _transform_block_doc(block_doc)


# ── Percolate workflow ──────────────────────────────────────────────────────────

def trigger_percolate_workflow(
    kibana_url: str,
    api_key: str,
    doc_id: str,
    ocr_text: str,
    image_description: str,
) -> bool:
    """
    Fire-and-forget trigger for `dicom-phi-percolate` workflow.
    The workflow writes term_evidence directly to dicom-images[doc_id].
    Returns True if the trigger HTTP call succeeded.
    """
    url = f"{kibana_url.rstrip('/')}/api/workflows/workflow/{PERCOLATE_WORKFLOW_ID}/run"
    body = json.dumps({
        "inputs": {
            "doc_id": doc_id,
            "ocr_text": ocr_text,
            "image_description": image_description or "",
        }
    }).encode()
    req = urllib.request.Request(
        url, data=body, method="POST",
        headers={
            "Authorization": f"ApiKey {api_key}",
            "kbn-xsrf": "true",
            "Content-Type": "application/json",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=30, context=_ssl_ctx) as r:
            return 200 <= r.status < 300
    except urllib.error.HTTPError as e:
        print(f"[workflow_client] percolate trigger HTTP {e.code}: {e.read(300).decode()}")
        return False
    except Exception as e:
        print(f"[workflow_client] percolate trigger failed: {e}")
        return False


def _hits_to_term_list(raw_hits: list) -> list[dict]:
    """Transform raw ES percolate hits into {term, label, category, severity, score} list."""
    return [
        {
            "term": h.get("_source", {}).get("term", ""),
            "label": h.get("_source", {}).get("label", ""),
            "category": h.get("_source", {}).get("category", ""),
            "severity": h.get("_source", {}).get("severity", ""),
            "score": round(float(h.get("_score", 0)), 4),
        }
        for h in raw_hits
    ]


def poll_term_evidence(
    es: Elasticsearch,
    doc_id: str,
    retries: int = 20,
    delay: float = 2.0,
) -> dict:
    """
    Poll dicom-images[doc_id] until term_evidence is populated by dicom-phi-detection-pipeline.
    The workflow stores hits as JSON strings under term_evidence.{ocr,description,regex}_hits_json.
    Returns {ocr_hits, description_hits} or empty fallback on timeout.
    """
    for attempt in range(retries):
        try:
            resp = es.get(index="dicom-images", id=doc_id, source_includes=["term_evidence"], ignore=[404])
            if resp.get("found"):
                te = resp["_source"].get("term_evidence")
                if te and te.get("complete"):
                    ocr_hits = _hits_to_term_list(_safe_json(te.get("ocr_hits_json"), []))
                    desc_hits = _hits_to_term_list(_safe_json(te.get("description_hits_json"), []))
                    return {"ocr_hits": ocr_hits, "description_hits": desc_hits}
        except Exception as e:
            print(f"[workflow_client] poll term_evidence {attempt + 1}/{retries} error: {e}")
        time.sleep(delay)
    print(f"[workflow_client] timeout waiting for term_evidence on {doc_id}")
    return {"ocr_hits": [], "description_hits": []}
