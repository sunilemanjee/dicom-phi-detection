import os
import base64
import json
import io
from pathlib import Path
from elasticsearch import Elasticsearch
from PIL import Image

ES_URL = os.environ.get("ES_URL", "")
API_KEY = os.environ.get("API_KEY", "")
INDEX_NAME = "dicom-images"
BATCH_ID = "1"
IMAGE_DIR = Path(__file__).parent.parent / "data" / "test" / "jpeg"
BLOB_BASE_URL = "https://sunmanapp.blob.core.windows.net/publicstuff/dicom-images/"
VLM_DIR = Path(__file__).parent.parent / "data" / "vlm_output"
MAPPING_FILE = Path(__file__).parent.parent / "index" / "mapping.json"


MAX_BYTES = 1_000_000

def encode_image(image_path: Path) -> dict:
    img = Image.open(image_path).convert("RGB")
    quality = 85
    while quality >= 20:
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=quality)
        raw = buf.getvalue()
        if len(raw) <= MAX_BYTES:
            break
        quality -= 10
    data = base64.b64encode(raw).decode("utf-8")
    return {
        "type": "image",
        "format": "base64",
        "value": f"data:image/jpeg;base64,{data}"
    }


def load_description(image_path: Path) -> str | None:
    txt_path = VLM_DIR / (image_path.stem + ".txt")
    if txt_path.exists():
        return txt_path.read_text(encoding="utf-8").strip()
    return None


def build_doc(image_path: Path) -> dict:
    doc = {
        "file_name": image_path.name,
        "image_url": BLOB_BASE_URL + image_path.name,
        "batch_id": BATCH_ID,
        "contains_phi": image_path.parent.name == "with_phi",
        "image": encode_image(image_path)
    }
    description = load_description(image_path)
    if description:
        doc["image_description"] = description
        doc["image_description_semantic"] = description
    return doc


def main():
    es = Elasticsearch(ES_URL, api_key=API_KEY)

    mapping = json.loads(MAPPING_FILE.read_text())
    if es.indices.exists(index=INDEX_NAME):
        es.indices.delete(index=INDEX_NAME)
        print(f"Deleted existing index: {INDEX_NAME}")
    es.indices.create(index=INDEX_NAME, body=mapping)
    print(f"Created index: {INDEX_NAME}")

    image_paths = list(IMAGE_DIR.rglob("*.jpg")) + list(IMAGE_DIR.rglob("*.jpeg"))
    print(f"Found {len(image_paths)} images")

    for path in image_paths:
        doc = build_doc(path)
        resp = es.index(index=INDEX_NAME, document=doc, pipeline="dicom-phi-ner-pipeline")
        print(f"Indexed {path.name} -> {resp['result']} ({resp['_id']})")


if __name__ == "__main__":
    main()
