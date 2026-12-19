#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Merge the CNKI species map into species_pmid_map.json.

Adds a ``cnki`` block to each species row (count, top DOI/title/year/url) and a
``counts.cnki`` counter, without touching the English ``papers`` records.

Usage
-----
    python -I scripts/merge_cnki_into_literature.py
"""
from __future__ import annotations

import csv
import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MAIN = ROOT / "docs" / "data" / "literature_backfill" / "species_pmid_map.json"
CNKI = ROOT / "docs" / "data" / "cnki_literature" / "cnki_species_map.json"
COMBINED = ROOT / "docs" / "data" / "literature_backfill" / "species_literature_combined.tsv"


def main() -> int:
    if not MAIN.exists() or not CNKI.exists():
        print("missing species_pmid_map.json or cnki_species_map.json")
        return 2
    main = json.loads(MAIN.read_text(encoding="utf-8"))
    cnki = json.loads(CNKI.read_text(encoding="utf-8"))
    backup = MAIN.with_suffix(".json.bak_before_cnki")
    if not backup.exists():
        shutil.copy2(MAIN, backup)

    added = 0
    for slug, data in cnki.items():
        records = data.get("records") or []
        if not records:
            continue
        top = sorted(records, key=lambda x: (-(x.get("year") or 0),
                                            (x.get("title") or "")))[0]
        row = main["species"].get(slug)
        if row is None:
            row = main["species"][slug] = {
                "name": data.get("name") or slug,
                "ictv": "",
                "names": [],
                "accessions": [],
                "counts": {},
                "papers": [],
            }
            added += 1
        row["cnki"] = {
            "count": int(data.get("count") or len(records)),
            "top_doi": top.get("doi") or "",
            "top_title": top.get("title") or "",
            "top_year": top.get("year") or 0,
            "top_url": top.get("url") or "",
        }
        row.setdefault("counts", {})["cnki"] = row["cnki"]["count"]

    MAIN.write_text(json.dumps(main, ensure_ascii=False,
                               separators=(",", ":")), encoding="utf-8")

    rows = []
    for slug, row in main["species"].items():
        c = row.get("counts") or {}
        cn = row.get("cnki") or {}
        rows.append({
            "slug": slug,
            "name": row.get("name") or "",
            "english_records": c.get("merged") or 0,
            "cnki_records": cn.get("count") or 0,
            "top_pmid": row.get("top_pmid") or "",
            "top_doi": row.get("top_doi") or "",
            "cnki_top_doi": cn.get("top_doi") or "",
            "cnki_top_title": cn.get("top_title") or "",
        })
    rows.sort(key=lambda r: (-(r["cnki_records"] or 0),
                             -(r["english_records"] or 0), r["slug"]))
    with open(COMBINED, "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, delimiter="\t", fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)

    n_cnki = sum(1 for r in rows if r["cnki_records"])
    print(f"CNKI matches: {len(cnki)} species; main map rows: {len(rows)}")
    print(f"cross-covered by CNKI: {n_cnki}; new rows added: {added}")
    print(f"wrote {MAIN} (backup {backup.name})")
    print(f"wrote {COMBINED}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
