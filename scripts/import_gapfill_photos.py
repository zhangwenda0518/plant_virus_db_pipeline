"""import_gapfill_photos.py

Turn the reviewed literature figures into a gallery source, the same way EPPO, DPV, Book,
PDF and PVDive are already sources in src/tools/virus_photos/build_unified_gallery.py.

What it does:
    1. reads review/review.tsv and keeps only rows the reviewer marked keep
    2. copies each figure to data/site/lit_gapfill_images/ with a stable name
    3. copies a small preview to data/site/lit_gapfill_thumbs/
    4. writes data/site/lit_gapfill_gallery.json in the common gallery schema

Building unified_gallery.json is deliberately left to build_unified_gallery.py, so this source
behaves like every other one instead of being spliced into the output by hand.

A figure shared by several species becomes one image and several gallery records, one per
species, because the gallery is keyed by virus.

Default is a dry run.

Usage:
    python import_gapfill_photos.py
    python import_gapfill_photos.py --apply
    python import_gapfill_photos.py --apply --only-own   # skip figures borrowed from another species
"""

from __future__ import annotations

import argparse
import csv
import json
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
GAP = ROOT / "src/knowledge/literature_gapfill"
REVIEW = GAP / "review" / "review.tsv"
ASSETS = GAP / "review" / "assets"
THUMBS = GAP / "review" / "thumbs"
MATRIX = ROOT / "src/tools/coverage_audit" / "out" / "coverage_matrix.tsv"

DATA = ROOT / "data" / "site"
IMG_DIR = DATA / "lit_gapfill_images"
THUMB_DIR = DATA / "lit_gapfill_thumbs"
OUT_JSON = DATA / "lit_gapfill_gallery.json"


def load_family() -> dict[str, str]:
    fam: dict[str, str] = {}
    with MATRIX.open(encoding="utf-8", errors="replace", newline="") as fh:
        for row in csv.DictReader(fh, delimiter="\t"):
            if row.get("ictv_name"):
                fam[row["ictv_name"]] = row.get("family", "")
    return fam


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--only-own", action="store_true",
                    help="skip species that only borrow another species' figure")
    args = ap.parse_args()

    if not REVIEW.exists():
        print(f"missing {REVIEW}")
        return
    rows = [r for r in csv.DictReader(REVIEW.open(encoding="utf-8", newline=""), delimiter="\t")
            if r.get("decision") == "keep" and r.get("image")]
    print(f"kept review rows : {len(rows)}")

    family = load_family()
    records: list[dict] = []
    missing = 0
    copied = 0

    for i, r in enumerate(rows, 1):
        src = ASSETS / r["image"]
        if not src.exists():
            missing += 1
            continue
        stem = Path(r["image"]).stem
        img_name = Path(r["image"]).name
        thumb_src = THUMBS / (stem + ".jpg")
        virus = r["ictv_name"]
        also = [x.strip() for x in (r.get("also") or "").split("/") if x.strip()]
        targets = [virus] + ([] if args.only_own else also)

        for t in targets:
            records.append({
                "code": f"LIT{len(records) + 1:04d}",
                "virus": t,
                "virus_latin": t,
                "virus_ictv": t,
                "photo_id": r.get("figure", ""),
                "thumb": f"data/lit_gapfill_thumbs/{stem}.jpg"
                         if thumb_src.exists() else f"data/lit_gapfill_images/{img_name}",
                "full": f"data/lit_gapfill_images/{img_name}",
                "caption": (r.get("caption") or "")[:300],
                "photographer": "",
                "hosts": [],
                "hosts_latin": [],
                "hosts_cn": "",
                "symptoms": [],
                "parts": [],
                "family": family.get(t, ""),
                "page": "",
                "source": "Literature",
                "doi": r.get("doi", ""),
                "journal": r.get("journal", ""),
                "license": r.get("license", ""),
                "tier": r.get("tier", ""),
                "shared_with": " / ".join(x for x in also if x != t),
            })

        if args.apply:
            IMG_DIR.mkdir(parents=True, exist_ok=True)
            dst = IMG_DIR / img_name
            if not dst.exists():
                shutil.copy2(src, dst)
                copied += 1
            if thumb_src.exists():
                THUMB_DIR.mkdir(parents=True, exist_ok=True)
                tdst = THUMB_DIR / (stem + ".jpg")
                if not tdst.exists():
                    shutil.copy2(thumb_src, tdst)

    species = {x["virus"] for x in records}
    print(f"images to copy   : {len(rows) - missing}  (missing: {missing})")
    print(f"species covered  : {len(species)}")
    print(f"gallery records  : {len(records)}")

    if args.apply:
        OUT_JSON.write_text(json.dumps(records, ensure_ascii=False), encoding="utf-8")
        print(f"copied images    : {copied}")
        print(f"wrote {OUT_JSON.relative_to(ROOT)}")
        print("\nnext: add this source to src/tools/virus_photos/build_unified_gallery.py and rerun it")
    else:
        print("\ndry run: nothing written. Re-run with --apply.")


if __name__ == "__main__":
    main()
