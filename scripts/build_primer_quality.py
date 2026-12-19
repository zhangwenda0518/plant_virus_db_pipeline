#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""scripts/build_primer_quality.py

Dump the primer QC verdicts to a small static file the overview can read.

The verdicts live in primer_database.db (validation table), which is owned by
the primer web service, not by this repo. This script reads it read-only and
writes:

    docs/data/primers/primer_quality.json
    {
      "pairs": {"RECOMMENDED": n, "USABLE": n, "NOT_RECOMMENDED": n},
      "by_type": {"PCR": {...}, "qPCR": {...}, ...},
      "lamp": {...}, "lamp_by_method": {"single": {...}, "mafft": {...}}
    }

    PVDB_PRIMER_DB=/path/to/primer_database.db python3 scripts/build_primer_quality.py
"""
from __future__ import annotations

import json
import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "docs" / "data" / "primers" / "primer_quality.json"
DEFAULT_DB = "/opt/plant_virus_db/primer_design_server/primer_database.db"
DB = Path(os.environ.get("PVDB_PRIMER_DB", DEFAULT_DB))

ORDER = ("RECOMMENDED", "USABLE", "NOT_RECOMMENDED")


def ordered(counts: dict) -> dict:
    return {k: int(counts.get(k, 0)) for k in ORDER}


def main() -> int:
    if not DB.exists():
        print(f"primer DB not found at {DB}; skipped")
        return 0
    con = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
    try:
        pairs = ordered({r[0]: r[1] for r in con.execute(
            "SELECT recommendation, COUNT(*) FROM validation GROUP BY recommendation")})
        by_type = {}
        for t, rec, n in con.execute("""
                SELECT p.primer_type, v.recommendation, COUNT(*)
                FROM primers p JOIN validation v ON v.primer_id = p.primer_id
                GROUP BY p.primer_type, v.recommendation"""):
            by_type.setdefault(t, {})[rec] = n
        by_type = {t: ordered(v) for t, v in sorted(by_type.items())}

        lamp = {}
        lamp_method = {}
        try:
            lamp = ordered({r[0]: r[1] for r in con.execute(
                "SELECT recommendation, COUNT(*) FROM lamp_primers GROUP BY recommendation")})
            for m, rec, n in con.execute("""
                    SELECT method, recommendation, COUNT(*)
                    FROM lamp_primers GROUP BY method, recommendation"""):
                base = "single" if str(m).startswith("single") else (
                    "mafft" if str(m).startswith("mafft") else str(m))
                lamp_method.setdefault(base, {})
                lamp_method[base][rec] = lamp_method[base].get(rec, 0) + n
            lamp_method = {k: ordered(v) for k, v in sorted(lamp_method.items())}
        except sqlite3.OperationalError:
            pass
    finally:
        con.close()

    payload = {
        "generated": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "source": str(DB),
        "pairs": pairs,
        "by_type": by_type,
        "lamp": lamp,
        "lamp_by_method": lamp_method,
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    tmp = OUT.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, OUT)
    total = sum(pairs.values())
    print(f"wrote {OUT} · {total:,} pairs · "
          f"REC {pairs['RECOMMENDED']:,} / USABLE {pairs['USABLE']:,} / "
          f"NOT {pairs['NOT_RECOMMENDED']:,} · LAMP {sum(lamp.values()):,}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
