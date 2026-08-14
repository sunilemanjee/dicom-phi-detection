"""
Full OCR + PHI detection pipeline for a single image.
Orchestrates: OCR → percolate (regex) → percolate (terms) → NER → zero-shot → QA → ES update.
Term percolation runs against both OCR text and image_description.
"""
from __future__ import annotations
from pathlib import Path
from elasticsearch import Elasticsearch
from ocr import extract_text_blocks
from es_client import (
    percolate_text,
    percolate_terms,
    run_ner,
    run_zero_shot,
    run_qa,
    update_image_doc,
)

IMAGE_BASE = Path(__file__).parent.parent / "data" / "test" / "jpeg"
PHI_ZERO_SHOT_THRESHOLD = 0.5
PHI_QA_THRESHOLD = 0.05
TERM_SCORE_HIGH = 5.0   # score above this → high-confidence term hit
TERM_SCORE_MED  = 1.5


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

    # 1. OCR
    raw_blocks = extract_text_blocks(img_path)

    enriched_blocks = []
    all_matched_labels: set[str] = set()
    all_sources: set[str] = set()
    total_detections = 0

    for block in raw_blocks:
        text = block["text"]
        phi_detections = []

        # 2. Regex percolator — which PHI patterns match?
        phi_matches = percolate_text(es, text)
        for match in phi_matches:
            phi_detections.append({
                "label": match.get("label", ""),
                "category": match.get("category", ""),
                "severity": match.get("severity", ""),
                "description": match.get("description", ""),
                "source": "regex",
            })
            all_matched_labels.add(match.get("label", ""))
            all_sources.add("regex")

        # 3. NER
        ner_entities = run_ner(es, text)
        phi_ner_keys = {k for k in ner_entities if any(
            t in k for t in ["PATIENT", "NAME", "DATE", "AGE", "ID", "LOCATION", "PERSON"]
        )}
        if phi_ner_keys:
            all_sources.add("ner")
            for k in phi_ner_keys:
                phi_detections.append({
                    "label": k,
                    "category": "ner",
                    "severity": "medium",
                    "description": f"Named entity detected: {k.replace('_', ' ')}",
                    "source": "ner",
                })
                all_matched_labels.add(k)

        # 4. Zero-shot
        zs_scores = run_zero_shot(es, text)
        phi_zs_score = max(
            (v for k, v in zs_scores.items() if k in ("PHI", "PII", "Patient Name", "Date of Birth")),
            default=0.0,
        )
        if phi_zs_score >= PHI_ZERO_SHOT_THRESHOLD:
            all_sources.add("zero_shot")
            phi_detections.append({
                "label": "High PHI/PII Probability",
                "category": "classification",
                "severity": "high" if phi_zs_score > 0.8 else "medium",
                "description": f"Zero-shot classifier scored {phi_zs_score:.2f} confidence this text contains PHI/PII.",
                "source": "zero_shot",
            })
            all_matched_labels.add("zero_shot_phi")

        # 5. Q&A
        qa_answer, qa_score = run_qa(es, text)
        if qa_score >= PHI_QA_THRESHOLD and qa_answer:
            all_sources.add("qa")
            phi_detections.append({
                "label": f'QA: "{qa_answer}"',
                "category": "qa",
                "severity": "high" if qa_score > 0.7 else "medium",
                "description": f"QA model identified '{qa_answer}' as potential PHI with {qa_score:.2f} confidence.",
                "source": "qa",
            })
            all_matched_labels.add("qa_phi")

        total_detections += len(phi_detections)
        enriched_blocks.append({
            **block,
            "phi_detections": phi_detections,
            "ner_entities": ner_entities,
            "zero_shot_phi_score": round(phi_zs_score, 4),
            "qa_answer": qa_answer,
            "qa_score": round(qa_score, 4),
        })

    # 6. Term percolation — run against full OCR text
    ocr_text = " | ".join(b["text"] for b in raw_blocks)
    ocr_term_hits = percolate_terms(es, ocr_text)
    if ocr_term_hits:
        all_sources.add("terms")

    # 7. Term percolation — run against image_description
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

    # If terms detected but no other signal → still flag as detected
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
