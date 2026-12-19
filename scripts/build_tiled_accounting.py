#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""scripts/build_tiled_accounting.py

Three denominators for the TILED designs, computed from the design table.

Why not read them from primer_database.db: step 4 casts Tile_ID to INTEGER on
import, so the named tiles ("ref_1", "<species>__msa_9") collapse to 0 and the
window count comes out at 4,087 instead of 19,678. The design table keeps the
original ids, so that is what we count here.

    pairs    unique (species, forward, reverse) combinations      49,271
    oligos   distinct forward + reverse sequences                 62,453
    windows  distinct (species, tile id) — one selectable assay   19,678

Output: docs/data/primers/tiled_accounting.json
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "docs" / "data" / "primers" / "primer_reference.tsv"
OUT = ROOT / "docs" / "data" / "primers" / "tiled_accounting.json"


def main() -> int:
    import pandas as pd

    df = pd.read_csv(SRC, sep="\t",
                     usecols=["Species", "Type", "Fwd_Seq", "Rev_Seq", "Tile_ID"],
                     low_memory=False)
    t = df[df["Type"] == "TILED"]
    pairs = int(len(t.drop_duplicates(["Species", "Fwd_Seq", "Rev_Seq"])))
    oligos = int(len(set(t["Fwd_Seq"].dropna()) | set(t["Rev_Seq"].dropna())))
    windows = int(len(t.dropna(subset=["Tile_ID"])
                      .drop_duplicates(["Species", "Tile_ID"])))

    payload = {
        "generated": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "pairs": pairs,
        "oligos": oligos,
        "windows": windows,
        "species": int(t["Species"].nunique()),
        "source": "docs/data/primers/primer_reference.tsv",
        "note": ("TILED enumerates forward x reverse combinations inside each "
                 "window; pair counts are not comparable with PCR/qPCR assays."),
    }
    tmp = OUT.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, OUT)
    print(f"wrote {OUT} · pairs {pairs:,} · oligos {oligos:,} · windows {windows:,}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
