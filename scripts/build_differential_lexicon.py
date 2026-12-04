#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Build docs/data/differential_lexicon.json for the /diseases/ differential mode.

The /differential/ page loaded a 6 MB index (records + indices) just to render a
51-tag symptom lexicon, a host datalist and the alias map. /diseases/ already has
the records (docs/data/symptom_records.json), so only the small lookup layer is
needed here.

Input : docs/data/symptom_differential.json
Output: docs/data/differential_lexicon.json
  {meta, lexicon:[{key,zh,en,category,zh_aliases,en_aliases,count}],
   categories:[{key,zh,en,count}], hosts:[top 500], host_aliases}
"""
from __future__ import annotations

import json
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "docs", "data")
SRC = os.path.join(DATA, "symptom_differential.json")
OUT = os.path.join(DATA, "differential_lexicon.json")

CAT_LABEL = {
    "leaf": ("叶部", "Leaf"),
    "stem": ("茎 / 枝条", "Stem"),
    "fruit": ("果实 / 种子", "Fruit / seed"),
    "whole_plant": ("整株", "Whole plant"),
    "latent": ("潜伏 / 无症状", "Latent"),
}


def main():
    src = json.load(open(SRC, encoding="utf-8"))
    idx = src.get("symptom_index") or {}
    lexicon = []
    for item in src.get("lexicon") or []:
        row = dict(item)
        row["count"] = len(idx.get(row.get("key") or "", []))
        lexicon.append(row)

    cats = []
    seen = set()
    for item in lexicon:
        c = item.get("category") or "other"
        if c in seen:
            continue
        seen.add(c)
        zh, en = CAT_LABEL.get(c, (c, c))
        cats.append({"key": c, "zh": zh, "en": en,
                     "count": sum(x["count"] for x in lexicon if x.get("category") == c)})

    out = {
        "meta": src.get("meta") or {},
        "lexicon": lexicon,
        "categories": cats,
        "hosts": (src.get("hosts") or [])[:500],
        "host_aliases": src.get("host_aliases") or {},
    }
    with open(OUT, "w", encoding="utf-8") as fh:
        json.dump(out, fh, ensure_ascii=False, separators=(",", ":"))
    print("wrote %s (%.1f KB) | tags %d | categories %d | hosts %d | aliases %d"
          % (OUT, os.path.getsize(OUT) / 1024, len(lexicon), len(cats),
             len(out["hosts"]), len(out["host_aliases"])))


if __name__ == "__main__":
    main()
