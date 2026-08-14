#!/usr/bin/env python3
import base64
import json
import os
import time
import requests
from pathlib import Path

# Load from variables.env if present
_env = Path(__file__).parent.parent / "variables.env"
if _env.exists():
    for _line in _env.read_text().splitlines():
        _line = _line.strip()
        if "=" in _line and not _line.startswith("#"):
            _k, _v = _line.split("=", 1)
            os.environ.setdefault(_k.strip(), _v.strip())

JINA_API_KEY = os.environ.get("JINA_API_KEY", "")
if not JINA_API_KEY:
    raise SystemExit("Error: JINA_API_KEY not set. Add it to variables.env or export it.")

URL = "https://api-beta-vlm.jina.ai/v1/chat/completions"
HEADERS = {
    "Content-Type": "application/json",
    "Authorization": f"Bearer {JINA_API_KEY}",
}

DATA_DIR = Path(__file__).parent.parent / "data"
OUTPUT_DIR = Path(__file__).parent.parent / "data" / "vlm_output"
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)


def call_jina_vlm(image_path: Path) -> str:
    with open(image_path, "rb") as f:
        b64 = base64.b64encode(f.read()).decode("utf-8")

    payload = {
        "model": "jina-vlm",
        "stream": False,
        "messages": [
            {
                "role": "user",
                "content": [
                    {
                        "type": "text",
                        "text": "describe this image and extract all text or burned in text",
                    },
                    {
                        "type": "image_url",
                        "image_url": {"url": f"data:image/jpeg;base64,{b64}"},
                    },
                ],
            }
        ],
    }

    for attempt in range(3):
        try:
            response = requests.post(URL, headers=HEADERS, json=payload, timeout=120)
            response.raise_for_status()
            return response.text
        except requests.exceptions.Timeout:
            if attempt < 2:
                print(f"timeout, retry {attempt + 1}/3 ... ", end="", flush=True)
                time.sleep(5)
            else:
                raise


def main():
    jpeg_files = list(DATA_DIR.rglob("*.jpg")) + list(DATA_DIR.rglob("*.jpeg"))
    # exclude vlm_output dir from search
    jpeg_files = [f for f in jpeg_files if "vlm_output" not in str(f)]

    print(f"Found {len(jpeg_files)} JPEG files\n")

    results = {}

    for img_path in sorted(jpeg_files):
        rel_path = img_path.relative_to(DATA_DIR)
        print(f"Processing: {rel_path} ... ", end="", flush=True)

        try:
            raw = call_jina_vlm(img_path)
            parsed = json.loads(raw)
            content = parsed["choices"][0]["message"]["content"]
            results[str(rel_path)] = {"status": "ok", "content": content, "raw": parsed}
            print("done")
        except Exception as e:
            results[str(rel_path)] = {"status": "error", "error": str(e)}
            print(f"ERROR: {e}")

        # save as .txt matching the jpeg filename
        out_file = OUTPUT_DIR / (img_path.stem + ".txt")
        with open(out_file, "w") as f:
            entry = results[str(rel_path)]
            f.write(entry.get("content", entry.get("error", "")))

    print(f"\nResults saved to {OUTPUT_DIR}")


if __name__ == "__main__":
    main()
