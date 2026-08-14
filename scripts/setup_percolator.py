"""
Migrate dicom-phi-patterns → dicom-phi-percolator (percolator queries).

ES Serverless uses Lucene regexp (no PCRE \d,\b,\s). We convert patterns
to Lucene syntax best-effort. The backend pipeline ALSO runs Python regex
for high-precision matching — percolator gives distributed/scalable coverage.
"""
import os, json, re
from pathlib import Path
from elasticsearch import Elasticsearch

ROOT = Path(__file__).parent.parent
ES_URL = os.environ["ES_URL"]
API_KEY = os.environ["API_KEY"]
PERCOLATOR_INDEX = "dicom-phi-percolator"
DOCS_FILE = ROOT / "index" / "phi_patterns_docs.json"
MAPPING_FILE = ROOT / "index" / "percolator_mapping.json"


def to_lucene_regexp(pattern: str) -> str:
    """
    Convert PCRE pattern → Lucene regexp (best-effort).
    Lucene does not support: \d \w \s \b lookaheads inline-flags \t \n \r.
    We accept false positives; Python regex in pipeline adds precision.
    """
    p = pattern
    # Remove inline flags (?i) etc.
    p = re.sub(r"\(\?[imsxu]+\)", "", p)
    # Remove lookaheads/lookbehinds (no Lucene equivalent)
    p = re.sub(r"\(\?[!<=][^)]*\)", "", p)
    # Non-capturing group → capturing group
    p = p.replace("(?:", "(")
    # Whitespace → space (OCR text is single-line)
    p = p.replace("\\s", " ")
    p = p.replace("\\S", "[^ ]")
    p = p.replace("\\t", " ")
    p = p.replace("\\n", " ")
    p = p.replace("\\r", " ")
    # Digit / word shorthands
    p = p.replace("\\d", "[0-9]")
    p = p.replace("\\D", "[^0-9]")
    p = p.replace("\\w", "[a-zA-Z0-9_]")
    p = p.replace("\\W", "[^a-zA-Z0-9_]")
    # Word boundary → nothing
    p = p.replace("\\b", "")
    # Escaped parens → char-class form (avoids group-counting issues)
    p = p.replace("\\(", "[(]")
    p = p.replace("\\)", "[)]")
    # Remove chars that confuse Lucene inside char classes: ' and #
    p = re.sub(r"\[([^\]]*)'([^\]]*)\]", r"[\1\2]", p)
    p = re.sub(r"\[([^\]]*)#([^\]]*)\]", r"[\1\2]", p)
    # Strip now-empty groups
    p = re.sub(r"\(\)", "", p)
    # Wrap so partial match works (Lucene regexp is full-string by default)
    return f".*({p}).*"


# Simplified Lucene-compatible fallback patterns for complex PCRE cases
FALLBACK_LUCENE = {
    "Phone Number": ".*([0-9]{3}[ .-][0-9]{3}[ .-][0-9]{4}).*",
    "Street Address": ".*([0-9]{1,5} [a-zA-Z]+ (Street|St|Ave|Avenue|Blvd|Boulevard|Drive|Dr|Road|Rd|Lane|Ln|Court|Ct|Place|Pl|Way|Parkway|Pkwy)).*",
    "Credit Card Number": ".*([0-9]{4}[ -]?[0-9]{4}[ -]?[0-9]{4}[ -]?[0-9]{4}).*",
}


def main():
    es = Elasticsearch(ES_URL, api_key=API_KEY)

    mapping = json.loads(MAPPING_FILE.read_text())
    if es.indices.exists(index=PERCOLATOR_INDEX):
        es.indices.delete(index=PERCOLATOR_INDEX)
        print(f"Deleted {PERCOLATOR_INDEX}")

    es.indices.create(index=PERCOLATOR_INDEX, body=mapping)
    print(f"Created {PERCOLATOR_INDEX}")

    docs = json.loads(DOCS_FILE.read_text())
    for doc in docs:
        label = doc["label"]
        lucene_pattern = FALLBACK_LUCENE.get(label) or to_lucene_regexp(doc["pattern"])
        percolator_doc = {
            "query": {
                "regexp": {
                    "percolate_text": {
                        "value": lucene_pattern,
                        "case_insensitive": True,
                        "max_determinized_states": 100000,
                    }
                }
            },
            "label": label,
            "category": doc["category"],
            "description": doc["description"],
            "severity": doc["severity"],
            "original_pattern": doc["pattern"],
        }
        try:
            resp = es.index(index=PERCOLATOR_INDEX, document=percolator_doc)
            print(f"  [{label}] -> {resp['result']} ({resp['_id']})")
        except Exception as e:
            print(f"  [{label}] FAILED: {e}")

    print(f"\nDone. {len(docs)} percolator patterns ingested.")


if __name__ == "__main__":
    main()
