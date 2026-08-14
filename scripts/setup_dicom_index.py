"""
Recreate dicom-images with the optimized v2 mapping.
Migrates existing docs (skips the heavy image field, preserves all other data).
"""
import os, json
from pathlib import Path
from elasticsearch import Elasticsearch, helpers

ROOT = Path(__file__).parent.parent
ES_URL = os.environ["ES_URL"]
API_KEY = os.environ["API_KEY"]
INDEX = "dicom-images"
MAPPING_FILE = ROOT / "index" / "dicom_images_v2_mapping.json"


def migrate(es):
    tmp = INDEX + "-tmp"
    mapping = json.loads(MAPPING_FILE.read_text())

    # Backup existing data (minus image field)
    existing = []
    if es.indices.exists(index=INDEX):
        resp = es.search(
            index=INDEX,
            body={"size": 1000, "_source": {"excludes": ["image", "image_description_semantic", "mode"]}},
        )
        for hit in resp["hits"]["hits"]:
            existing.append({"_id": hit["_id"], **hit["_source"]})
        print(f"Backed up {len(existing)} docs from {INDEX}")

    # Delete and recreate
    if es.indices.exists(index=INDEX):
        es.indices.delete(index=INDEX)
        print(f"Deleted {INDEX}")

    es.indices.create(index=INDEX, body=mapping)
    print(f"Created {INDEX} with v2 mapping")

    # Re-index migrated docs
    if existing:
        actions = [
            {"_index": INDEX, "_id": doc.pop("_id", None), "_source": {**doc, "processed": False}}
            for doc in existing
        ]
        ok, errors = helpers.bulk(es, actions)
        print(f"Re-indexed {ok} docs, {len(errors)} errors")

    print("Migration complete.")


def main():
    es = Elasticsearch(ES_URL, api_key=API_KEY)
    migrate(es)


if __name__ == "__main__":
    main()
