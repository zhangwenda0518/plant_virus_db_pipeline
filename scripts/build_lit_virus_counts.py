#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Build docs/data/lit_virus_counts.json — per-virus literature claim counts.

The /diseases/ table shows Impact / Resistance / Vector counts per disease
(docs/data/disease_lit_counts.json). Record rows are virus-level, so they need
the same counts keyed by virus: disease_lit_claims.json is already keyed that
way (normalised virus key -> {i:[], r:[], v:[]}).

Output: {generated, count, viruses:{<virus key>:{i,r,v}}}
"""
from __future__ import annotations

import json
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "docs", "data")
SRC = os.path.join(DATA, "disease_lit_claims.json")
OUT = os.path.join(DATA, "lit_virus_counts.json")


def main():
    doc = json.load(open(SRC, encoding="utf-8"))
    claims = doc.get("claims") or {}
    out = {}
    for vk, bucket in claims.items():
        if not isinstance(bucket, dict):
            continue
        row = {k: len(bucket.get(k) or []) for k in ("i", "r", "v")}
        if row["i"] or row["r"] or row["v"]:
            out[vk] = row
    payload = {
        "generated": doc.get("generated") or "",
        "count": len(out),
        "viruses": out,
    }
    with open(OUT, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, ensure_ascii=False, separators=(",", ":"))
    print("wrote %s (%.1f KB) | viruses with claims %d | i/r/v totals %d/%d/%d"
          % (OUT, os.path.getsize(OUT) / 1024, len(out),
             sum(x["i"] for x in out.values()),
             sum(x["r"] for x in out.values()),
             sum(x["v"] for x in out.values())))


if __name__ == "__main__":
    main()
