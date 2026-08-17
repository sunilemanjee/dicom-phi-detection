"""
Full OCR + PHI detection pipeline for a single image.

Orchestrates:
  OCR → (percolate workflow + block ML workflows in parallel) → poll results → ES update.

Block ML (regex/NER/zero-shot/QA) runs via Kibana workflow dicom-phi-block-analysis,
all blocks dispatched concurrently via ThreadPoolExecutor.
Term percolation runs via Kibana workflow dicom-phi-percolate (fire-and-forget),
which writes term_evidence directly to dicom-images; pipeline polls for it.
Bounding boxes (x, y, w, h, confidence) come from OCR and are preserved per block.
"""
from __future__ import annotations
import os
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from elasticsearch import Elasticsearch
from ocr import extract_text_blocks
from es_client import update_image_doc
from workflow_client import execute_block_workflow, trigger_percolate_workflow, poll_term_evidence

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
    ocr_text = " | ".join(b["text"] for b in raw_blocks)
    image_description = doc.get("image_description", "")

    # ── 2a. Trigger percolate workflow early (runs concurrently with block ML) ─
    trigger_percolate_workflow(
        kibana_url=kibana_url,
        api_key=api_key,
        doc_id=doc_id,
        ocr_text=ocr_text,
        image_description=image_description,
    )

    all_matched_labels: set[str] = set()
    all_sources: set[str] = set()
    total_detections = 0

    # ── 2. Per-block ML — all blocks in parallel ───────────────────────────────
    def _run_block(args):
        block_index, block = args
        return block_index, execute_block_workflow(
            es=es,
            kibana_url=kibana_url,
            api_key=api_key,
            group_id=group_id,
            block_index=block_index,
            block_text=block["text"],
            doc_id=doc_id,
        )

    ml_results: list[dict | None] = [None] * len(raw_blocks)
    with ThreadPoolExecutor(max_workers=min(len(raw_blocks), 16)) as pool:
        futures = {pool.submit(_run_block, (i, b)): i for i, b in enumerate(raw_blocks)}
        for future in as_completed(futures):
            block_index, ml_result = future.result()
            ml_results[block_index] = ml_result

    enriched_blocks: list[dict] = []
    for block_index, (block, ml_result) in enumerate(zip(raw_blocks, ml_results)):
        phi_detections: list[dict] = ml_result["phi_detections"]
        zero_shot_phi_score: float = ml_result["zero_shot_phi_score"]
        qa_answer: str = ml_result["qa_answer"]
        qa_score: float = ml_result["qa_score"]

        for det in phi_detections:
            all_sources.add(det["source"])
            all_matched_labels.add(det["label"])

        total_detections += len(phi_detections)

        enriched_blocks.append({
            **block,
            "phi_detections": phi_detections,
            "zero_shot_phi_score": zero_shot_phi_score,
            "qa_answer": qa_answer,
            "qa_score": qa_score,
        })

    # ── 3. Poll for term_evidence written by percolate workflow ────────────────
    term_evidence = poll_term_evidence(es, doc_id)
    ocr_term_hits = term_evidence.get("ocr_hits", [])
    desc_term_hits = term_evidence.get("description_hits", [])

    if ocr_term_hits:
        all_sources.add("terms")

    top_term_labels = sorted(
        {h["label"] for h in ocr_term_hits + desc_term_hits
         if h.get("score", 0) >= TERM_SCORE_MED},
        key=str,
    )
    if top_term_labels:
        all_matched_labels.update(top_term_labels)

    # ── 4. Build phi_summary ───────────────────────────────────────────────────
    phi_detected = total_detections > 0 or bool(ocr_term_hits)

    phi_summary = {
        "detected": phi_detected,
        "detection_count": total_detections,
        "sources": sorted(all_sources),
        "matched_labels": sorted(all_matched_labels),
    }

    # ── 5. Write back to dicom-images ─────────────────────────────────────────
    update_image_doc(es, doc_id, {
        "ocr_blocks": enriched_blocks,
        "ocr_text": ocr_text,
        "phi_summary": phi_summary,
        "processed": True,
    })

    return {
        "ocr_blocks": enriched_blocks,
        "phi_summary": phi_summary,
        "ocr_text": ocr_text,
        "term_evidence": term_evidence,
    }
