"""
Run each JPEG through Jina VLM and store raw text response per image.
Outputs: data/test/vlm_responses/<image_name>.txt
"""
import os, glob, base64, json, requests
from pathlib import Path
from dotenv import dotenv_values

config = dotenv_values("variables.env")
API_KEY = config["JINA_API_KEY"]

URL = "https://api-beta-vlm.jina.ai/v1/chat/completions"
HEADERS = {
    "Content-Type": "application/json",
    "Authorization": f"Bearer {API_KEY}",
}
PROMPT = "Describe this image and extract all text or burned-in text visible in the image."

OUT_DIR = Path("data/test/vlm_responses")
OUT_DIR.mkdir(parents=True, exist_ok=True)

jpeg_files = sorted(glob.glob("data/test/jpeg/**/*.jpg", recursive=True))
print(f"Processing {len(jpeg_files)} images...\n")

for img_path in jpeg_files:
    p = Path(img_path)
    out_file = OUT_DIR / f"{p.parent.name}__{p.stem}.txt"

    with open(img_path, "rb") as f:
        b64 = base64.b64encode(f.read()).decode("utf-8")

    payload = {
        "model": "jina-vlm",
        "stream": False,
        "messages": [
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": PROMPT},
                    {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64}"}},
                ],
            }
        ],
    }

    print(f"  {p.parent.name}/{p.name} ...", end=" ", flush=True)
    resp = requests.post(URL, headers=HEADERS, data=json.dumps(payload), timeout=120)

    if resp.status_code == 200:
        result = resp.json()
        text = result["choices"][0]["message"]["content"]
        out_file.write_text(text)
        print(f"OK -> {out_file.name}")
    else:
        out_file.write_text(f"ERROR {resp.status_code}: {resp.text}")
        print(f"ERROR {resp.status_code}")

print(f"\nDone. Responses in {OUT_DIR}/")
