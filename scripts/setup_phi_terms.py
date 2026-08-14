"""
Create dicom-phi-terms percolator index.
Each term is stored as a match/match_phrase query.
Percolating OCR text or image description returns matching terms with relevance scores.
"""
import os, json
from pathlib import Path
from elasticsearch import Elasticsearch

ROOT = Path(__file__).parent.parent
ES_URL = os.environ["ES_URL"]
API_KEY = os.environ["API_KEY"]
INDEX = "dicom-phi-terms"
MAPPING_FILE = ROOT / "index" / "phi_terms_mapping.json"
DOCS_FILE = ROOT / "index" / "phi_terms_docs.json"


def build_query(term: str) -> dict:
    """
    Single-token abbreviations (DOB, SSN, MRN, ACC, NPI, DEA, DOS) →
    match with operator AND + case-insensitive.
    Multi-word phrases → match_phrase.
    """
    words = term.split()
    if len(words) == 1:
        return {"match": {"terms_text": {"query": term, "operator": "and"}}}
    return {"match_phrase": {"terms_text": term}}


def main():
    es = Elasticsearch(ES_URL, api_key=API_KEY)
    mapping = json.loads(MAPPING_FILE.read_text())

    if es.indices.exists(index=INDEX):
        es.indices.delete(index=INDEX)
        print(f"Deleted {INDEX}")

    es.indices.create(index=INDEX, body=mapping)
    print(f"Created {INDEX}")

    docs = json.loads(DOCS_FILE.read_text())
    seen_terms = {}  # dedupe by term

    for doc in docs:
        term = doc["term"]
        if term in seen_terms:
            continue
        seen_terms[term] = True

        percolator_doc = {
            "query": build_query(term),
            "term": term,
            "label": doc["label"],
            "category": doc["category"],
            "severity": doc["severity"],
        }
        resp = es.index(index=INDEX, document=percolator_doc)
        print(f"  [{doc['category']}] \"{term}\" ({doc['severity']}) -> {resp['result']}")

    print(f"\nDone. {len(seen_terms)} term patterns ingested into {INDEX}.")


if __name__ == "__main__":
    main()
