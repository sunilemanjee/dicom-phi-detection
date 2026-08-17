"""
FastAPI backend for DICOM PHI detection.
Serves the React frontend + provides REST API.
"""
import os, sys, base64, json
from pathlib import Path
from fastapi import FastAPI, HTTPException, BackgroundTasks
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from pydantic import BaseModel
import requests as http_requests

# Load env from variables.env — always override so uvicorn reload children pick it up
_env_file = Path(__file__).parent.parent / "variables.env"
if _env_file.exists():
    for _line in _env_file.read_text().splitlines():
        _line = _line.strip()
        if "=" in _line and not _line.startswith("#"):
            _k, _v = _line.split("=", 1)
            os.environ[_k.strip()] = _v.strip()

from es_client import get_es, get_all_images, get_image_doc, update_image_doc, DICOM_INDEX, get_vlm_cache, set_vlm_cache
from pipeline import process_image, _image_path
from redaction import redact_image
from dicom_export import jpeg_to_dicom

app = FastAPI(title="DICOM PHI Detection")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

ROOT = Path(__file__).parent.parent
IMAGE_BASE = ROOT / "data" / "test" / "jpeg"
REDACTED_DIR = ROOT / "data" / "redacted"
REDACTED_DIR.mkdir(exist_ok=True)

FRONTEND_DIST = ROOT / "frontend" / "dist"


# ── Images ─────────────────────────────────────────────────────────────────────

@app.get("/api/images")
def list_images():
    es = get_es()
    return get_all_images(es)


@app.get("/api/images/{doc_id}")
def get_image(doc_id: str):
    es = get_es()
    try:
        return get_image_doc(es, doc_id)
    except Exception as e:
        raise HTTPException(404, str(e))


@app.post("/api/images/{doc_id}/process")
def process(doc_id: str):
    """Trigger OCR + ML pipeline on an image."""
    es = get_es()
    try:
        doc = get_image_doc(es, doc_id)
    except Exception as e:
        raise HTTPException(404, str(e))

    result = process_image(es, doc_id, doc)
    return result


# ── File serving ───────────────────────────────────────────────────────────────

@app.get("/api/images/{doc_id}/file")
def serve_image(doc_id: str):
    es = get_es()
    doc = get_image_doc(es, doc_id)
    file_name = doc.get("file_name", "")
    img_path = _image_path(file_name)
    return FileResponse(str(img_path), media_type="image/jpeg")


@app.get("/api/images/{doc_id}/redacted-file")
def serve_redacted_image(doc_id: str):
    es = get_es()
    doc = get_image_doc(es, doc_id)
    file_name = doc.get("file_name", "")
    redacted_path = REDACTED_DIR / file_name
    if not redacted_path.exists():
        raise HTTPException(404, "Redacted image not found")
    return FileResponse(str(redacted_path), media_type="image/jpeg")


JINA_VLM_URL = "https://api-beta-vlm.jina.ai/v1/chat/completions"
JINA_VLM_MODEL = "jina-vlm"
DEFAULT_VLM_QUESTION = "Describe this image in detail."


class ConfirmRequest(BaseModel):
    block_indices: list[int]


class AskRequest(BaseModel):
    question: str = DEFAULT_VLM_QUESTION


# ── VLM Image Q&A ─────────────────────────────────────────────────────────────

@app.post("/api/images/{doc_id}/ask")
def ask_vlm(doc_id: str, req: AskRequest):
    """
    Stream Jina VLM answer as SSE.
    Each event: data: {"content": "<chunk>"}  |  Final: data: [DONE]
    """
    api_key = os.environ.get("JINA_API_KEY", "")
    if not api_key:
        raise HTTPException(500, "JINA_API_KEY not configured")

    es = get_es()
    question = (req.question or DEFAULT_VLM_QUESTION).strip()

    # Exact cache hit: same doc_id + same question → return instantly
    cached = get_vlm_cache(es, doc_id, question)
    if cached:
        def stream_cached():
            yield f"data: {json.dumps({'content': cached})}\n\n"
            yield "data: [DONE]\n\n"
        return StreamingResponse(stream_cached(), media_type="text/event-stream")

    doc = get_image_doc(es, doc_id)
    file_name = doc.get("file_name", "")
    img_path = _image_path(file_name)

    from PIL import Image as PILImage
    import io as _io
    pil_img = PILImage.open(str(img_path)).convert("RGB")
    pil_img.thumbnail((1024, 1024), PILImage.LANCZOS)
    buf = _io.BytesIO()
    pil_img.save(buf, format="JPEG", quality=85)
    img_b64 = base64.b64encode(buf.getvalue()).decode("utf-8")

    payload = {
        "model": JINA_VLM_MODEL,
        "stream": True,
        "messages": [
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": question},
                    {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{img_b64}"}},
                ],
            }
        ],
    }

    def generate():
        full_answer = []
        try:
            with http_requests.post(
                JINA_VLM_URL,
                headers={"Content-Type": "application/json", "Authorization": f"Bearer {api_key}"},
                json=payload,
                stream=True,
                timeout=90,
            ) as resp:
                resp.raise_for_status()
                for raw_line in resp.iter_lines():
                    if not raw_line:
                        continue
                    line = raw_line.decode("utf-8") if isinstance(raw_line, bytes) else raw_line
                    if not line.startswith("data: "):
                        continue
                    data = line[6:]
                    if data.strip() == "[DONE]":
                        break
                    try:
                        chunk = json.loads(data)
                        content = chunk["choices"][0]["delta"].get("content", "")
                        if content:
                            full_answer.append(content)
                            yield f"data: {json.dumps({'content': content})}\n\n"
                    except Exception:
                        continue
        except Exception as e:
            yield f"data: {json.dumps({'error': str(e)})}\n\n"
            return

        if full_answer:
            answer_text = "".join(full_answer)
            set_vlm_cache(es, doc_id, question, answer_text)
            if question.lower().startswith("describe"):
                try:
                    update_image_doc(es, doc_id, {"image_description": answer_text})
                except Exception:
                    pass

        yield "data: [DONE]\n\n"

    return StreamingResponse(generate(), media_type="text/event-stream")


# ── Confirmation & Redaction ───────────────────────────────────────────────────

@app.post("/api/images/{doc_id}/confirm")
def confirm_and_redact(doc_id: str, req: ConfirmRequest):
    """
    Redacts selected OCR blocks. Merges with any previously-redacted blocks so
    incremental redaction is supported — caller may invoke multiple times.
    Always re-applies all accumulated indices to the original image.
    """
    es = get_es()
    try:
        doc = get_image_doc(es, doc_id)
    except Exception as e:
        raise HTTPException(404, str(e))

    file_name = doc.get("file_name", "")
    img_path = str(_image_path(file_name))
    ocr_blocks = doc.get("ocr_blocks", [])

    # Merge new indices with previously stored ones (deduplicated, sorted)
    existing = set(doc.get("redacted_block_indices", []))
    merged = sorted(existing | {i for i in req.block_indices if i < len(ocr_blocks)})
    if not merged:
        raise HTTPException(400, "No valid blocks to redact")

    # Always re-derive redacted image from original + full merged set
    all_blocks_to_redact = [ocr_blocks[i] for i in merged]
    output_path = str(REDACTED_DIR / file_name)
    redact_image(img_path, all_blocks_to_redact, output_path)

    update_image_doc(es, doc_id, {
        "user_confirmed": True,
        "redacted": True,
        "redacted_block_indices": merged,
    })

    return {"redacted": True, "redacted_blocks": len(merged), "redacted_block_indices": merged}


@app.get("/api/images/{doc_id}/export-dicom")
def export_dicom(doc_id: str):
    """Convert the redacted JPEG to a DICOM file and return it for download."""
    es = get_es()
    doc = get_image_doc(es, doc_id)
    if not doc.get("redacted"):
        raise HTTPException(400, "Image has not been redacted yet")
    file_name = doc.get("file_name", "")
    redacted_path = REDACTED_DIR / file_name
    if not redacted_path.exists():
        raise HTTPException(404, "Redacted image file not found")
    dcm_bytes = jpeg_to_dicom(redacted_path, source_file_name=file_name)
    dcm_name = Path(file_name).stem + "_redacted.dcm"
    return Response(
        content=dcm_bytes,
        media_type="application/dicom",
        headers={"Content-Disposition": f'attachment; filename="{dcm_name}"'},
    )


@app.post("/api/reset")
def reset_demo():
    """
    Reset all images to unprocessed/unredacted state for a fresh demo run.
    Deletes all redacted files and clears ES processing fields on every doc.
    """
    es = get_es()

    # Delete all redacted JPEG files
    deleted_files = 0
    for f in REDACTED_DIR.glob("*.jpg"):
        f.unlink()
        deleted_files += 1
    for f in REDACTED_DIR.glob("*.jpeg"):
        f.unlink()
        deleted_files += 1

    # Reset every image doc in ES
    reset_fields = {
        "processed": False,
        "redacted": False,
        "user_confirmed": False,
        "ocr_text": None,
        "ocr_blocks": [],
        "phi_summary": None,
        "term_evidence": None,
        "redacted_block_indices": [],
    }
    docs = es.search(index=DICOM_INDEX, body={"size": 200, "_source": ["file_name"]})
    updated = 0
    for hit in docs["hits"]["hits"]:
        es.update(index=DICOM_INDEX, id=hit["_id"], body={"doc": reset_fields})
        updated += 1

    # Clear all dicom-phi-blocks — rebuilt on next process run
    try:
        es.delete_by_query(
            index="dicom-phi-blocks",
            body={"query": {"match_all": {}}},
            ignore_unavailable=True,
        )
    except Exception:
        pass

    return {"reset": True, "files_deleted": deleted_files, "docs_reset": updated}


# ── Serve React frontend ────────────────────────────────────────────────────────

if FRONTEND_DIST.exists():
    app.mount("/assets", StaticFiles(directory=str(FRONTEND_DIST / "assets")), name="assets")

    @app.get("/", include_in_schema=False)
    @app.get("/{path:path}", include_in_schema=False)
    def spa_fallback(path: str = ""):
        index = FRONTEND_DIST / "index.html"
        if index.exists():
            return FileResponse(str(index))
        return JSONResponse({"error": "Frontend not built. Run: cd frontend && npm run build"}, status_code=503)
else:
    @app.get("/", include_in_schema=False)
    def root():
        return {"message": "Frontend not built. Run: cd frontend && npm run build"}


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host="0.0.0.0", port=8000, reload=True)
