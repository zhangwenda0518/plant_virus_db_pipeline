#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""scripts/build_kb_sources.py

Enumerate every corpus in the retrieval index, so the overview lists what is
actually there instead of a hand-kept list of metric ids.

The ledger carries kb.passages.<source> entries for the sources we know about.
If a source is missing from a host (CNKI / VirusHostDB on production) or a new
one is added (an EPPO harvest), the fixed list cannot show it. This dump can.

Output: docs/data/kb_sources.json
    {"generated": ..., "total": n, "sources": {"Papers": 67074, ...}}
"""
from __future__ import annotations

import json
import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "docs" / "data" / "kb_sources.json"
CANDIDATES = [
    os.environ.get("PVDB_KB_SQLITE"),
    "/opt/plant_virus_db/kb_sag2.sqlite",
    "D:/acdrun/kb_sag2.sqlite",
    str(ROOT / "kb_sag2.sqlite"),
]


def main() -> int:
    db = next((p for p in CANDIDATES if p and Path(p).exists()), None)
    if not db:
        print("kb sqlite not found; skipped")
        return 0
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    try:
        rows = con.execute("""
            SELECT source, COUNT(*) AS n, COUNT(DISTINCT title) AS docs,
                   ROUND(AVG(LENGTH(text))) AS avg_len
            FROM passages GROUP BY source ORDER BY n DESC
        """).fetchall()
        bins = [("0-300", 0, 300), ("300-600", 300, 600), ("600-900", 600, 900),
                ("900-1200", 900, 1200), ("1200-1600", 1200, 1600),
                ("1600-2200", 1600, 2300)]
        hist = {lab: 0 for lab, _, _ in bins}
        for (ln,) in con.execute("SELECT LENGTH(text) FROM passages"):
            for lab, lo, hi in bins:
                if lo <= ln < hi:
                    hist[lab] += 1
                    break
        sections = con.execute("""
            SELECT section, COUNT(*) FROM passages WHERE section != ''
            GROUP BY section ORDER BY 2 DESC LIMIT 10
        """).fetchall()
    finally:
        con.close()
    sources = {str(s or "Unknown"): int(n) for s, n, _, _ in rows}
    detail = {str(s or "Unknown"): {"passages": int(n), "documents": int(docs),
                                    "avg_len": int(avg or 0)}
              for s, n, docs, avg in rows}
    payload = {
        "generated": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "db": db,
        "total": sum(sources.values()),
        "sources": sources,
        "detail": detail,
        "length_hist": hist,
        "sections": {str(k): int(v) for k, v in sections},
    }
    tmp = OUT.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, OUT)
    print(f"wrote {OUT} · {len(sources)} sources · {payload['total']:,} passages")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
