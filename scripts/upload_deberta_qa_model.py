"""
Upload deepset/deberta-v3-base-squad2 (extractive QA) to Elasticsearch via Eland.
More accurate than roberta-base-squad2. Run once; replaces the prior QA model.
"""
import os, subprocess, sys
from pathlib import Path

ROOT = Path(__file__).parent.parent


def load_env(path):
    result = {}
    for line in Path(path).read_text().splitlines():
        line = line.strip()
        if "=" in line and not line.startswith("#"):
            k, v = line.split("=", 1)
            result[k.strip()] = v.strip()
    return result


env = load_env(ROOT / "variables.env")
ES_URL = env.get("ES_URL") or os.environ.get("ES_URL", "")
API_KEY = env.get("API_KEY") or os.environ.get("API_KEY", "")
HUB_MODEL = "deepset/electra-base-squad2"

eland_bin = os.path.join(os.path.dirname(sys.executable), "eland_import_hub_model")
cmd = [
    eland_bin,
    "--url", ES_URL,
    "--es-api-key", API_KEY,
    "--hub-model-id", HUB_MODEL,
    "--task-type", "question_answering",
    "--start",
]

print(f"Uploading {HUB_MODEL} ...")
print("Takes 5-15 min on first run.")
result = subprocess.run(cmd, text=True)
if result.returncode == 0:
    print("Model deployed successfully.")
    print(f"Update QA_MODEL in backend/es_client.py to: deepset__deberta-v3-base-squad2")
else:
    print(f"Error (exit {result.returncode})")
    sys.exit(1)
