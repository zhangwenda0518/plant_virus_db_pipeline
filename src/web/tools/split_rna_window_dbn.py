#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Split data/site/rna_window_dbn.json into one small file per accession.

The virus profile sequence page needs the 5'/3' terminal-window dot-brackets of
the one or two accessions it displays, not the 14 MB library-wide bundle. Each
file is ~2 KB and is fetched with force-cache; the bundle stays as the fallback
for a rolling deploy.

tools/build_rna_figure_index.py writes the same files at the end of a full build.

Usage
-----
  python tools/split_rna_window_dbn.py
"""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1].parent.parent
SRC = ROOT / "data" / "site" / "rna_window_dbn.json"
OUT = ROOT / "data" / "site" / "rna_window"
SCHEMA = "pvdb-rna-window/1"


def split_records(records: dict, out_dir: Path) -> int:
    out_dir.mkdir(parents=True, exist_ok=True)
    keep = set()
    for acc, row in records.items():
        payload = {
            "schema": SCHEMA,
            "accession": acc,
            "l": row.get("l"),
            "w": row.get("w") or {},
        }
        name = acc + ".json"
        (out_dir / name).write_text(
            json.dumps(payload, ensure_ascii=False, separators=(",", ":")),
            encoding="utf-8",
        )
        keep.add(name)
    for old in out_dir.glob("*.json"):
        if old.name not in keep:
            old.unlink()
    return len(keep)


def main() -> int:
    doc = json.loads(SRC.read_text(encoding="utf-8"))
    n = split_records(doc.get("records") or {}, OUT)
    print("Wrote %d per-accession files under %s" % (n, OUT))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
