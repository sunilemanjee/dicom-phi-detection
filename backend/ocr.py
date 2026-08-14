"""
EasyOCR wrapper. Returns list of OCR blocks with text and bounding box.
Each block: {text, x, y, w, h, confidence}
"""
from __future__ import annotations
import easyocr

_reader: easyocr.Reader | None = None


def get_reader() -> easyocr.Reader:
    global _reader
    if _reader is None:
        _reader = easyocr.Reader(["en"], gpu=False, verbose=False)
    return _reader


def extract_text_blocks(image_path: str) -> list[dict]:
    """
    Run EasyOCR on image_path.
    Returns list of {text, x, y, w, h, confidence}.
    Bounding box is [top-left, top-right, bottom-right, bottom-left] points.
    We normalize to {x, y, w, h} (top-left origin, pixel coords).
    """
    reader = get_reader()
    results = reader.readtext(image_path, detail=1, paragraph=False)
    blocks = []
    for bbox, text, confidence in results:
        text = text.strip()
        if not text:
            continue
        xs = [p[0] for p in bbox]
        ys = [p[1] for p in bbox]
        x = int(min(xs))
        y = int(min(ys))
        w = int(max(xs) - x)
        h = int(max(ys) - y)
        blocks.append({
            "text": text,
            "x": x,
            "y": y,
            "w": w,
            "h": h,
            "confidence": round(float(confidence), 4),
        })
    return blocks
