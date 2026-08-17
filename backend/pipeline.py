"""
Full OCR + PHI detection pipeline for a single image.

Orchestrates:
  OCR → ES ML inference per block → percolate_terms → ES update.

workflow_client.execute_block_workflow() runs per-block ML (regex/NER/zero-shot/QA)
via the ES API and mirrors raw results to dicom-phi-blocks (analytics layer).
Term percolation against dicom-phi-terms runs here in Python.
Bounding boxes (x, y, w, h, confidence) come from OCR and are preserved per block.
"""
from __future__ import annotations
import os
import time
from pathlib import Path
from elasticsearch import Elasticsearch
from ocr import extract_text_blocks
from es_client import (
    percolate_terms,
    update_image_doc,
)
from workflow_client import execute_block_workflow

IMAGE_BASE = Path(__file__).parent.parent / "data" / "test" / "jpeg"
TERM_SCORE_MED = 1.5


def _image_path(file_name: str) -> Path:
    for subdir in ("with_phi", "without_phi"):
        p = IMAGE_BASE / subdir / file_name
        if p.exists():
            return p
    raise FileNotFoundError(f"Image not found: {file_name}")


def process_image(es: Elasticsearch, doc_id: str, doc: dict) -> dict:
    """
    Run full pipeline on a DICOM image.
    Returns the updated phi_summary + ocr_blocks + term_evidence for the response.
    """
    file_name = doc.get("file_name", "")
    img_path = str(_image_path(file_name))

    kibana_url = os.environ.get("KIBANA_URL", "")
    api_key = os.environ.get("API_KEY", "")

    # Unique group_id per pipeline run — avoids stale doc reads in dicom-phi-blocks.
    group_id = f"{doc_id}_{int(time.time())}"

    # ── 1. OCR ─────────────────────────────────────────────────────────────────
    raw_blocks = extract_text_blocks(img_path)

    enriched_blocks: list[dict] = []
    all_matched_labels: set[str] = set()
    all_sources: set[str] = set()
    total_detections = 0

    # ── 2. Per-block ML (mirrors results to dicom-phi-blocks) ─────────────────
    for block_index, block in enumerate(raw_blocks):
        block_text = block["text"]

        ml_result = execute_block_workflow(
            es=es,
            kibana_url=kibana_url,
            api_key=api_key,
            group_id=group_id,
            block_index=block_index,
            block_text=block_text,
            doc_id=doc_id,
        )

        phi_detections: list[dict] = ml_result["phi_detections"]
        zero_shot_phi_score: float = ml_result["zero_shot_phi_score"]
        qa_answer: str = ml_result["qa_answer"]
        qa_score: float = ml_result["qa_score"]

        # Accumulate summary signals from detections
        for det in phi_detections:
            all_sources.add(det["source"])
            all_matched_labels.add(det["label"])

        total_detections += len(phi_detections)

        # Preserve all OCR fields (text, confidence, x, y, w, h) and append ML output
        enriched_blocks.append({
            **block,
            "phi_detections": phi_detections,
            "zero_shot_phi_score": zero_shot_phi_score,
            "qa_answer": qa_answer,
            "qa_score": qa_score,
        })

    # ── 3. Term percolation against full OCR text (Python-side, not in workflow) ─
    ocr_text = " | ".join(b["text"] for b in raw_blocks)
    ocr_term_hits = percolate_terms(es, ocr_text)
    if ocr_term_hits:
        all_sources.add("terms")

    # ── 4. Term percolation against image_description ──────────────────────────
    image_description = doc.get("image_description", "")
    desc_term_hits = percolate_terms(es, image_description)

    # Merge top term labels into summary
    top_term_labels = sorted(
        {h["label"] for h in ocr_term_hits + desc_term_hits
         if h["score"] >= TERM_SCORE_MED},
        key=str,
    )
    if top_term_labels:
        all_matched_labels.update(top_term_labels)

    # ── 5. Build phi_summary ───────────────────────────────────────────────────
    term_detected = bool(ocr_term_hits)
    phi_detected = total_detections > 0 or term_detected

    phi_summary = {
        "detected": phi_detected,
        "detection_count": total_detections,
        "sources": sorted(all_sources),
        "matched_labels": sorted(all_matched_labels),
    }

    term_evidence = {
        "ocr_hits": ocr_term_hits,
        "description_hits": desc_term_hits,
    }

    # ── 6. Write back to dicom-images ─────────────────────────────────────────
    update_image_doc(es, doc_id, {
        "ocr_blocks": enriched_blocks,
        "ocr_text": ocr_text,
        "phi_summary": phi_summary,
        "term_evidence": term_evidence,
        "processed": True,
    })

    return {
        "ocr_blocks": enriched_blocks,
        "phi_summary": phi_summary,
        "ocr_text": ocr_text,
        "term_evidence": term_evidence,
    }
