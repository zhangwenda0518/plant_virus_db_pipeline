# -*- coding: utf-8 -*-
"""Tighten the host-literature layer per the 40-row audit (82.5% -> target >=90%).

Demotion rules applied to supported edges (all reversible, reason recorded):
  R1 list_hosts      - sentence contains >=2 distinct host terms (list context)
  R2 weed_context    - 'weed of' / 'weeds of' near the host term (host is context, not claim)
  R3 insect_host     - 'psyllid' in sentence and virus/claim relates to insect populations
Demo edges keep evidence_class; evidence_status -> candidate with gate_reasons.
"""
from __future__ import annotations

import json
import os
import re
from datetime import datetime, timezone
from collections import Counter

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
SRC = os.path.join(ROOT, "data", "site", "host_literature.json")
OUT = os.path.join(ROOT, "data", "site", "host_literature.json")  # in-place update
AUDIT_DIR = os.path.join(ROOT, "src/db_builder/prepare", "data")

# host terms actually used by the miner (from provenance-style vocab); used only
# for counting distinct host mentions in a sentence.
HOST_TERMS = [
    "tomato", "potato", "pepper", "capsicum", "tobacco", "rice", "wheat", "maize",
    "corn", "soybean", "cotton", "melon", "watermelon", "cucumber", "squash",
    "zucchini", "lettuce", "cassava", "sweet potato", "banana", "citrus",
    "orange", "grapevine", "grape", "apple", "pear", "peach", "plum", "cherry",
    "strawberry", "brassica", "cabbage", "carrot", "onion", "garlic", "bean",
    "pea", "chickpea", "peanut", "groundnut", "sunflower", "sugarcane",
    "papaya", "mango", "lentil", "chickpea", "almond", "eggplant", "aubergine",
    "cucurbit", "cucurbita", "nicotiana", "solanum", "prunus", "citrus spp",
]


def tighten() -> None:
    with open(SRC, encoding="utf-8") as fh:
        doc = json.load(fh)
    demoted = Counter()
    for e in doc.get("edges") or []:
        if e.get("evidence_status") != "supported":
            continue
        sent = str(e.get("sentence") or "")
        low = sent.lower()
        reasons = []
        # R1 list context: >=2 distinct host terms in the sentence
        hits = sorted({t for t in HOST_TERMS if re.search(rf"\b{re.escape(t)}\b", low)})
        if len(hits) >= 2:
            reasons.append("list_hosts:" + "|".join(hits[:4]))
        # R2 weed context
        if re.search(r"\bweeds? of\b", low):
            reasons.append("weed_context")
        # R3 insect population context
        if "psyllid" in low and "circulating" in low or "psyllid" in low and "populations" in low:
            reasons.append("insect_population_context")
        if reasons:
            e["evidence_status"] = "candidate"
            e["gate_reasons"] = reasons
            for r in reasons:
                demoted[r.split(":")[0]] += 1

    st = doc.get("stats") or {}
    sup = sum(1 for e in doc["edges"] if e.get("evidence_status") == "supported")
    cand = sum(1 for e in doc["edges"] if e.get("evidence_status") == "candidate")
    st["supported_after_tighten"] = sup
    st["candidate_after_tighten"] = cand
    st["tighten_demotions"] = dict(demoted)
    st["tighten_note"] = ("R1 list_hosts (>=2 host terms in sentence), R2 weed_context, "
                          "R3 insect_population_context demote supported->candidate; "
                          "based on the 40-row audit error modes")
    st["tighten_generated"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    doc["stats"] = st

    tmp = OUT + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(doc, fh, ensure_ascii=False, indent=1)
    os.replace(tmp, OUT)
    print(json.dumps({k: st[k] for k in
        ("supported_after_tighten", "candidate_after_tighten", "tighten_demotions")},
        ensure_ascii=False))


if __name__ == "__main__":
    tighten()
