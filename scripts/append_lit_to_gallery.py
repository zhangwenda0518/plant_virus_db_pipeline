"""append_lit_to_gallery.py

Add the reviewed literature figures to the live gallery without rebuilding it.

build_unified_gallery.py is not the generator of the current docs/data/unified_gallery.json:
the file holds 3,482 Bugwood, 524 Plantwise and 96 Web records that the script never emits, so
running it silently drops 4,102 records. This script appends instead, which is safe because it
touches only records whose source is Literature.

Idempotent: existing Literature records are removed before the new ones go in, so re-running
after another review pass does not duplicate anything. photo_index.json gains entries for new
species only; existing keys are left untouched.

Usage:
    python append_lit_to_gallery.py            # dry run
    python append_lit_to_gallery.py --apply
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "docs" / "data"
GALLERY = DATA / "unified_gallery.json"
INDEX = DATA / "photo_index.json"
LIT = DATA / "lit_gapfill_gallery.json"
STAMP = datetime.now().strftime("%Y%m%d_%H%M%S")


def norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (s or "").lower())


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    args = ap.parse_args()

    if not LIT.exists():
        print(f"missing {LIT}; run import_gapfill_photos.py --apply first")
        return

    gallery = json.loads(GALLERY.read_text(encoding="utf-8"))
    lit = json.loads(LIT.read_text(encoding="utf-8"))
    before = len(gallery)

    kept = [x for x in gallery if (x.get("source") or "") != "Literature"]
    removed = before - len(kept)
    merged = kept + lit
    print(f"gallery before      : {before}")
    print(f"previous Literature : {removed} (replaced)")
    print(f"new Literature      : {len(lit)}")
    print(f"gallery after       : {len(merged)}")

    index = json.loads(INDEX.read_text(encoding="utf-8"))
    by_virus = index.get("by_virus") or {}
    before_species = len(by_virus)
    added = 0
    for item in lit:
        name = item.get("virus") or ""
        if not name:
            continue
        key = norm(name)
        if not key:
            continue
        if key not in by_virus:
            by_virus[key] = {"n": 0, "t": item.get("thumb", ""), "v": name}
            added += 1
        by_virus[key]["n"] = by_virus[key].get("n", 0) + 1
    print(f"photo_index species : {before_species} -> {len(by_virus)} (+{added})")

    if not args.apply:
        print("\ndry run: nothing written.")
        return

    shutil.copy2(GALLERY, GALLERY.with_suffix(f".json.bak_{STAMP}"))
    shutil.copy2(INDEX, INDEX.with_suffix(f".json.bak_{STAMP}"))

    GALLERY.write_text(json.dumps(merged, ensure_ascii=False), encoding="utf-8")
    index["n_photos"] = len(merged)
    index["n_viruses"] = len(by_virus)
    index["by_virus"] = by_virus
    index["generated"] = f"append_lit_to_gallery {STAMP}"
    INDEX.write_text(json.dumps(index, ensure_ascii=False, indent=1), encoding="utf-8")

    print(f"\nwrote {GALLERY.name} and {INDEX.name}")
    print("backups keep the previous state under .bak_" + STAMP)


if __name__ == "__main__":
    main()
