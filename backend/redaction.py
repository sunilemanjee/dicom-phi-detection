"""
Redact PHI regions from an image using Pillow.
Draws filled black rectangles over bounding boxes.
"""
from __future__ import annotations
from pathlib import Path
from PIL import Image, ImageDraw


def redact_image(image_path: str, blocks: list[dict], output_path: str) -> str:
    """
    blocks: list of {x, y, w, h} — only blocks marked for redaction.
    Saves redacted image to output_path. Returns output_path.
    """
    img = Image.open(image_path).convert("RGB")
    draw = ImageDraw.Draw(img)
    padding = 4
    for b in blocks:
        x0 = max(0, b["x"] - padding)
        y0 = max(0, b["y"] - padding)
        x1 = b["x"] + b["w"] + padding
        y1 = b["y"] + b["h"] + padding
        draw.rectangle([x0, y0, x1, y1], fill=(0, 0, 0))
    img.save(output_path, format="JPEG", quality=90)
    return output_path
