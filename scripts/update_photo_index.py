"""update_photo_index.py

Add newly gallery-indexed viruses to data/site/photo_index.json without disturbing the keys
that are already there.

The existing index mixes standard species names with abbreviations and caption fragments, and
some site views may rely on those keys, so this never removes or rewrites an entry. It only
appends species that are absent, and refreshes the per-virus photo count.

Usage:
    python update_photo_index.py            # dry run
    python update_photo_index.py --apply
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data" / "site"
GALLERY = DATA / "unified_gallery.json"
INDEX = DATA / "photo_index.json"


def norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (s or "").lower())


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--rebuild", action="store_true",
                    help="discard the old key set and rebuild from the gallery alone")
    args = ap.parse_args()

    gallery = json.loads(GALLERY.read_text(encoding="utf-8"))
    index = json.loads(INDEX.read_text(encoding="utf-8"))
    by_virus = {} if args.rebuild else (index.get("by_virus") or {})
    before = len(index.get("by_virus") or {})
    if args.rebuild:
        print(f"rebuilding: dropping {before} existing keys")

    counts: dict[str, int] = {}
    first: dict[str, dict] = {}
    for item in gallery:
        key = norm(item.get("virus") or "")
        if not key:
            continue
        counts[key] = counts.get(key, 0) + 1
        if key not in first:
            first[key] = item

    added = 0
    refreshed = 0
    for key, n in counts.items():
        if key in by_virus:
            if by_virus[key].get("n") != n:
                by_virus[key]["n"] = n
                refreshed += 1
            continue
        item = first[key]
        by_virus[key] = {"n": n, "t": item.get("thumb", ""), "v": item.get("virus", "")}
        added += 1

    print(f"gallery records     : {len(gallery)}")
    print(f"index keys before   : {before}")
    print(f"  newly added       : {added}")
    print(f"  counts refreshed  : {refreshed}")
    print(f"index keys after    : {len(by_virus)}")

    if not args.apply:
        print("\ndry run: nothing written.")
        return

    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    shutil.copy2(INDEX, INDEX.with_suffix(f".json.bak_idx_{stamp}"))
    index["by_virus"] = by_virus
    index["n_photos"] = len(gallery)
    index["n_viruses"] = len(by_virus)
    index["generated"] = f"update_photo_index {stamp}"
    INDEX.write_text(json.dumps(index, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"\nwrote {INDEX.name}")


if __name__ == "__main__":
    main()
