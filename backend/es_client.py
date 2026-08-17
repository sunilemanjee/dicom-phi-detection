import os
import re
from elasticsearch import Elasticsearch

DICOM_INDEX = "dicom-images"
PERCOLATOR_INDEX = "dicom-phi-percolator"
TERMS_INDEX = "dicom-phi-terms"
VLM_CACHE_INDEX = "dicom-vlm-cache"
NER_MODEL = "d4data__biomedical-ner-all"
ZERO_SHOT_MODEL = "moritzlaurer__deberta-v3-base-mnli-fever-anli"
QA_MODEL = "deepset__electra-base-squad2"
QA_QUESTION = "What PHI or PII information such as patient name, date of birth, social security number, or medical record number is present in this text?"


def get_es():
    url = os.environ.get("ES_URL", "")
    key = os.environ.get("API_KEY", "")
    return Elasticsearch(url, api_key=key)


def get_all_images(es: Elasticsearch):
    resp = es.search(
        index=DICOM_INDEX,
        body={
            "size": 100,
            "_source": {
                "excludes": ["image", "ocr_blocks.phi_detections"]
            },
            "sort": [{"file_name": "asc"}],
        },
    )
    return [{"id": h["_id"], **h["_source"]} for h in resp["hits"]["hits"]]


def get_image_doc(es: Elasticsearch, doc_id: str):
    resp = es.get(index=DICOM_INDEX, id=doc_id, source_excludes=["image"])
    return {"id": resp["_id"], **resp["_source"]}


def update_image_doc(es: Elasticsearch, doc_id: str, fields: dict):
    es.update(index=DICOM_INDEX, id=doc_id, body={"doc": fields})


def _load_all_patterns(es: Elasticsearch) -> list[dict]:
    """Fetch all percolator pattern docs (cached in module-level dict)."""
    if not hasattr(_load_all_patterns, "_cache"):
        try:
            resp = es.search(
                index=PERCOLATOR_INDEX,
                body={"size": 50, "_source": ["label", "category", "description", "severity", "original_pattern"]},
            )
            _load_all_patterns._cache = [{"id": h["_id"], **h["_source"]} for h in resp["hits"]["hits"]]
        except Exception:
            _load_all_patterns._cache = []
    return _load_all_patterns._cache


def percolate_text(es: Elasticsearch, text: str) -> list[dict]:
    """
    Run text against PHI percolator patterns.
    Architecture:
      1. ES percolate query (Lucene-converted patterns) — fast, distributed
      2. Python re validates each ES hit with original PCRE (removes false positives)
      3. Python re also catches any patterns ES missed (full PCRE precision)
    Returns verified matching pattern docs.
    """
    if not text.strip():
        return []

    all_patterns = _load_all_patterns(es)
    pattern_by_label = {p.get("label", ""): p for p in all_patterns}

    # 1. ES percolate — broad first pass
    percolate_candidates: set[str] = set()
    try:
        resp = es.search(
            index=PERCOLATOR_INDEX,
            body={
                "query": {"percolate": {"field": "query", "document": {"percolate_text": text}}},
                "_source": ["label"],
                "size": 50,
            },
        )
        for h in resp["hits"]["hits"]:
            percolate_candidates.add(h["_source"].get("label", ""))
    except Exception:
        pass

    # 2. Python re: validate percolate candidates + find anything ES missed
    matched: dict[str, dict] = {}
    for pat in all_patterns:
        label = pat.get("label", "")
        raw_pat = pat.get("original_pattern", "")
        if not raw_pat:
            continue
        try:
            if re.search(raw_pat, text, re.IGNORECASE):
                matched[label] = pat
        except re.error:
            # Fallback: accept the percolate result if Python re fails to compile
            if label in percolate_candidates:
                matched[label] = pat

    return list(matched.values())


def percolate_terms(es: Elasticsearch, text: str) -> list[dict]:
    """
    Percolate text against dicom-phi-terms (keyword/phrase match queries).
    Returns matched terms sorted by relevance score descending.
    No regex — pure text match. Run against OCR text or image_description.
    """
    if not text.strip():
        return []
    try:
        resp = es.search(
            index=TERMS_INDEX,
            body={
                "query": {
                    "percolate": {
                        "field": "query",
                        "document": {"terms_text": text},
                    }
                },
                "_source": ["term", "label", "category", "severity"],
                "size": 50,
            },
        )
        return [
            {
                "term": h["_source"].get("term", ""),
                "label": h["_source"].get("label", ""),
                "category": h["_source"].get("category", ""),
                "severity": h["_source"].get("severity", ""),
                "score": round(h["_score"], 4),
            }
            for h in resp["hits"]["hits"]
        ]
    except Exception:
        return []


def run_ner(es: Elasticsearch, text: str) -> dict:
    """Run NER inference on text, return entity dict."""
    if not text.strip():
        return {}
    try:
        resp = es.ml.infer_trained_model(
            model_id=NER_MODEL,
            body={"docs": [{"text_field": text}]},
        )
        results = resp.get("inference_results", [])
        if not results:
            return {}
        entities = results[0].get("entities", [])
        out = {}
        for ent in entities:
            safe_entity = re.sub(r"[.\s]+", "_", ent.get("entity", "")).strip("_") or "unknown"
            key = f"{ent.get('class_name', 'UNKNOWN')}_{safe_entity}"
            score = float(ent.get("class_probability", 0))
            if key not in out or out[key] < score:
                out[key] = score
        return out
    except Exception:
        return {}


def run_zero_shot(es: Elasticsearch, text: str) -> dict:
    """Run zero-shot classification. Returns label→score dict."""
    if not text.strip():
        return {}
    try:
        resp = es.ml.infer_trained_model(
            model_id=ZERO_SHOT_MODEL,
            body={
                "docs": [{"text_field": text}],
                "inference_config": {
                    "zero_shot_classification": {
                        "labels": ["PHI", "PII", "Patient Name", "Date of Birth", "Medical Record", "Clinical Data", "Sensitive"]
                    }
                },
            },
        )
        results = resp.get("inference_results", [])
        if not results:
            return {}
        top_classes = results[0].get("top_classes", [])
        return {c["class_name"]: float(c["class_probability"]) for c in top_classes}
    except Exception:
        return {}


def run_qa(es: Elasticsearch, text: str) -> tuple[str, float]:
    """Run QA model. Returns (answer, score)."""
    if not text.strip():
        return ("", 0.0)
    try:
        resp = es.ml.infer_trained_model(
            model_id=QA_MODEL,
            body={
                "docs": [{"text_field": text}],
                "inference_config": {
                    "question_answering": {"question": QA_QUESTION}
                },
            },
        )
        results = resp.get("inference_results", [])
        if not results:
            return ("", 0.0)
        r = results[0]
        return (r.get("predicted_value", ""), float(r.get("prediction_probability", 0)))
    except Exception:
        return ("", 0.0)


def _ensure_vlm_cache_index(es: Elasticsearch):
    if not es.indices.exists(index=VLM_CACHE_INDEX):
        es.indices.create(
            index=VLM_CACHE_INDEX,
            body={
                "mappings": {
                    "properties": {
                        "doc_id":     {"type": "keyword"},
                        "question":   {"type": "keyword"},
                        "answer":     {"type": "text", "index": False},
                        "created_at": {"type": "date"},
                    }
                }
            },
        )


def get_vlm_cache(es: Elasticsearch, doc_id: str, question: str) -> str | None:
    """Exact match on (doc_id, question). Both must match — hard filter on keyword fields."""
    try:
        _ensure_vlm_cache_index(es)
        resp = es.search(
            index=VLM_CACHE_INDEX,
            body={
                "query": {
                    "bool": {
                        "filter": [
                            {"term": {"doc_id": doc_id}},
                            {"term": {"question": question.strip().lower()}},
                        ]
                    }
                },
                "size": 1,
                "_source": ["answer"],
            },
        )
        hits = resp["hits"]["hits"]
        return hits[0]["_source"]["answer"] if hits else None
    except Exception as e:
        print(f"[vlm_cache] get failed: {e}")
        return None


def set_vlm_cache(es: Elasticsearch, doc_id: str, question: str, answer: str):
    """Store (doc_id, question, answer). Question stored lowercase for consistent lookup."""
    import datetime
    try:
        _ensure_vlm_cache_index(es)
        es.index(
            index=VLM_CACHE_INDEX,
            body={
                "doc_id":     doc_id,
                "question":   question.strip().lower(),
                "answer":     answer,
                "created_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
            },
        )
    except Exception as e:
        print(f"[vlm_cache] set failed: {e}")


