#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Merge the RAG supplement into gap_supplement.json.

Priority: DPV_text > RAG_postgres > DeepSeek_search.
- DPV profiles are kept untouched.
- If a name has a RAG profile but only DeepSeek otherwise, the two are merged
  field-wise and the result is tagged RAG_postgres (local corpus).
- RAG-only names are added.
"""
from __future__ import annotations

import json
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "docs", "data")


def load(path):
    if not os.path.exists(path):
        return {}
    return (json.load(open(path, encoding="utf-8")).get("viruses") or {})


def main():
    gap_path = os.path.join(DATA, "gap_supplement.json")
    rag_path = os.path.join(DATA, "rag_supplement.json")
    gap = load(gap_path)
    rag = load(rag_path)
    added = merged = kept = 0
    for k, r in rag.items():
        cur = gap.get(k)
        if not cur:
            gap[k] = r
            added += 1
            continue
        if cur.get("source") == "DPV_text":
            kept += 1
            continue
        # DeepSeek (or other) -> union fields, keep RAG provenance
        for field in ("hosts", "symptoms", "parts"):
            vals = list(cur.get(field) or [])
            for x in r.get(field) or []:
                if x not in vals:
                    vals.append(x)
            cur[field] = vals
        cur["source"] = "RAG_postgres"
        cur["confidence"] = "medium"
        cur["url"] = r.get("url") or cur.get("url") or ""
        cur["urls"] = (r.get("urls") or []) + (cur.get("urls") or [])
        cur["quotes"] = (r.get("quotes") or []) + (cur.get("quotes") or [])
        cur["quotes"] = cur["quotes"][:2]
        cur["rag_chunks"] = r.get("rag_chunks")
        merged += 1

    meta = {
        "gap_names": 1057,
        "dpv": sum(1 for x in gap.values() if x.get("source") == "DPV_text"),
        "rag": sum(1 for x in gap.values() if x.get("source") == "RAG_postgres"),
        "deepseek": sum(1 for x in gap.values() if x.get("source") == "DeepSeek_search"),
        "rag_added": added,
        "rag_merged": merged,
        "rag_skipped_dpv": kept,
        "total_profiles": len(gap),
    }
    with open(gap_path + ".tmp", "w", encoding="utf-8") as fh:
        json.dump({"meta": meta, "viruses": gap}, fh, ensure_ascii=False,
                  separators=(",", ":"))
    os.replace(gap_path + ".tmp", gap_path)
    print("merged: added %d, merged %d, DPV kept %d | total %d"
          % (added, merged, kept, len(gap)))
    print("meta:", meta)


if __name__ == "__main__":
    main()
