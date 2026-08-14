import os
import json
from pathlib import Path
from elasticsearch import Elasticsearch

ES_URL = os.environ.get("ES_URL", "")
API_KEY = os.environ.get("API_KEY", "")
INDEX_NAME = "dicom-phi-patterns"

ROOT_DIR = Path(__file__).parent.parent
MAPPING_FILE = ROOT_DIR / "index" / "phi_patterns_mapping.json"
DOCS_FILE = ROOT_DIR / "index" / "phi_patterns_docs.json"


def main():
    es = Elasticsearch(ES_URL, api_key=API_KEY)

    mapping = json.loads(MAPPING_FILE.read_text())
    if es.indices.exists(index=INDEX_NAME):
        es.indices.delete(index=INDEX_NAME)
        print(f"Deleted existing index: {INDEX_NAME}")

    es.indices.create(index=INDEX_NAME, body=mapping)
    print(f"Created index: {INDEX_NAME}")

    docs = json.loads(DOCS_FILE.read_text())
    for doc in docs:
        resp = es.index(index=INDEX_NAME, document=doc)
        print(f"Indexed [{doc['label']}] -> {resp['result']} ({resp['_id']})")

    print(f"\nDone. {len(docs)} patterns ingested into {INDEX_NAME}.")


if __name__ == "__main__":
    main()
