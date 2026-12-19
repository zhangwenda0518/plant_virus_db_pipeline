#!/usr/bin/env python
"""Split extracted assertions into merge-ready tiers.

Tier A: review_status=auto_ok and confidence=high      -> merge-ready candidates
Tier B: review_status=auto_ok and confidence!=high     -> merge after a quick look
Tier C: review_status=need_review                      -> human queue
"""
from __future__ import annotations

import csv
import sys
from pathlib import Path

OUT = Path(__file__).resolve().parents[1] / "out" / "deepseek"
SRC = OUT / "extracted_assertions.tsv"


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    rows = list(csv.DictReader(SRC.open(encoding="utf-8"), delimiter="\t"))
    if not rows:
        print("no rows")
        return 1
    cols = list(rows[0].keys())
    tiers = {"A": [], "B": [], "C": []}
    for r in rows:
        if r.get("review_status") == "auto_ok":
            tiers["A" if r.get("confidence") == "high" else "B"].append(r)
        else:
            tiers["C"].append(r)
    for name, rs in tiers.items():
        p = OUT / f"tier_{name}.tsv"
        with p.open("w", encoding="utf-8", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=cols, delimiter="\t")
            w.writeheader()
            w.writerows(rs)
        print(f"[write] {p} ({len(rs)} rows, {len({r['species'] for r in rs})} species)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
