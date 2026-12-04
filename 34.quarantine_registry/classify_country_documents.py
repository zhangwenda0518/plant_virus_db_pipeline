# -*- coding: utf-8 -*-
"""Classify what the mirrored country documents actually contain (beyond pest lists).

For every ok document in docs/data/country_files_mirror.json:
  - extract text (PDF/DOCX/HTML)
  - score content categories by keyword hits
  - keep one evidence snippet per matched category

Outputs
-------
docs/data/country_document_content_types.json
    per-document categories + evidence, aggregate counts

Usage:
    python 34.quarantine_registry/classify_country_documents.py
"""
from __future__ import annotations

import json
import re
import sys
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "34.quarantine_registry"))

from extract_country_virus_mentions import read_text  # noqa: E402

MANIFEST = ROOT / "docs" / "data" / "country_files_mirror.json"
OUT = ROOT / "docs" / "data" / "country_document_content_types.json"
MIRROR = Path("D:/acdrun/country_mirror")

CATEGORIES = {
    "pest_list": r"list of (quarantine |regulated )?(pests?|harmful organisms?)|quarantine pest list|"
                 r"regulated pests?|A1 list|A2 list|list of harmful",
    "import_requirements": r"import permit|phytosanitary certificate|importation of|import requirements?|"
                           r"consignment|prior authori[sz]ation|import licence|import license",
    "treatment": r"fumigat|methyl bromide|cold treatment|hot water treatment|irradiation|"
                 r"disinfest|disinfect|phytosanitary treatment",
    "inspection_sampling": r"inspection|sampling|sample|visual examination|laboratory test|"
                           r"diagnostic|testing",
    "fees_forms": r"\bfees?\b|\bforms?\b|application form|penalt|fine|charge",
    "institutions": r"ministry|department|authority|director|officer|service|agency",
    "legal_framework": r"\bact\b|decree|regulation|ordinance|article|section|law no|"
                       r"statutory instrument",
    "seeds_propagation": r"\bseeds?\b|nursery|propagating material|planting material|"
                         r"propagules|budwood|rootstock",
    "outbreak_control": r"outbreak|eradication|containment|surveillance|emergency measures|"
                        r"official control|monitoring",
    "transit_storage_packaging": r"transit|storage|warehouse|packaging|wood packaging|"
                                 r"packing material|container",
    "definitions_scope": r"definition|interpretation|scope|application of this|"
                         r"for the purposes of",
    "certification_market_access": r"certification scheme|market access|export certification|"
                                   r"equivalence|free from|pest free area|area freedom",
}


def snippet(text: str, m: re.Match) -> str:
    left = max(text.rfind(".", 0, m.start()), text.rfind("\n", 0, m.start()))
    right = [i for i in (text.find(".", m.end()), text.find("\n", m.end())) if i != -1]
    end = min(right) if right else min(len(text), m.end() + 180)
    return re.sub(r"\s+", " ", text[left + 1:end + 1]).strip()[:280]


def main() -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    docs = [d for d in manifest["documents"] if d["status"] == "ok"]
    print("documents:", len(docs), flush=True)

    per_doc = []
    cat_docs = Counter()
    cat_examples = defaultdict(list)
    for i, d in enumerate(docs):
        path = MIRROR / d["local_path"]
        if not path.exists():
            continue
        text = read_text(path)[:300000]
        if not text.strip():
            continue
        cats = {}
        for name, pat in CATEGORIES.items():
            m = re.search(pat, text, re.I)
            if not m:
                continue
            cats[name] = snippet(text, m)
            cat_docs[name] += 1
            if len(cat_examples[name]) < 5:
                cat_examples[name].append({
                    "country": d["country"], "file": d["local_path"],
                    "evidence": cats[name],
                })
        per_doc.append({
            "country": d["country"], "file": d["local_path"],
            "kind": d["kind"], "chars": len(text), "categories": cats,
        })
        if (i + 1) % 50 == 0:
            print("classified", i + 1, flush=True)

    payload = {
        "generated": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "note": ("Keyword-based content classification of the mirrored national regulation "
                 "documents. A document can fall into several categories; evidence snippets "
                 "are illustrative, not exhaustive."),
        "documents": len(per_doc),
        "category_counts": dict(sorted(cat_docs.items(), key=lambda kv: -kv[1])),
        "examples": dict(cat_examples),
        "per_document": per_doc,
    }
    OUT.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    print("categories:", payload["category_counts"], flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
