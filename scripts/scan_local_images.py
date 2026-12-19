"""scan_local_images.py

Count what is already on disk but not yet in the gallery.

Several image folders hold far more files than the gallery references: dpv_images has 3,286
files while DPV contributes 1,230 records, book_images has 1,130 while Book contributes 325.
Those are downloaded, curated figures that never made it into the index — the cheapest coverage
there is, because nothing has to be fetched.

The count that matters is not files but species: how many species with no photo today would
gain one if these folders were indexed. Names come from the file name (DPV names its figures
"<virus>_d373f01.jpg"), so they are matched through the same alias table as everything else.

Read-only. Usage:
    python scan_local_images.py
    python scan_local_images.py --tsv local_image_opportunity.tsv
"""

from __future__ import annotations

import argparse
import collections
import csv
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data" / "site"
MATRIX = ROOT / "src/tools/coverage_audit" / "out" / "coverage_matrix.tsv"
GALLERY = DATA / "unified_gallery.json"

# folder -> how to recover a candidate virus name from the file name
FOLDERS = {
    "dpv_images": "filename",
    "book_images": "book_gallery",
    "pdf_images": "pdf_meta",
    "mined_images": "filename",
    "photo_v2": "filename",
    "lit_figures": "filename",
}

DPV_SUFFIX = re.compile(r"_(?:d\d+)?f\d+.*$", re.I)


def norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (s or "").lower())


def load_valid() -> set[str]:
    out = set()
    with MATRIX.open(encoding="utf-8", errors="replace", newline="") as fh:
        for row in csv.DictReader(fh, delimiter="\t"):
            if row.get("ictv_name"):
                out.add(row["ictv_name"])
    return out


def load_alias(valid: set[str]) -> dict[str, str]:
    alias: dict[str, str] = {}
    p = DATA / "species_crosswalk.tsv"
    if p.exists():
        with p.open(encoding="utf-8", errors="replace", newline="") as fh:
            for row in csv.DictReader(fh, delimiter="\t"):
                ictv = (row.get("ictv_name") or "").strip()
                if ictv in valid:
                    alias[norm(ictv)] = ictv
                for part in (row.get("ncbi_names") or "").split(";"):
                    a = re.sub(r"\[[^\]]*\]", " ", part).strip()
                    if a and ictv in valid:
                        alias.setdefault(norm(a), ictv)
    p = DATA / "name_mapping.tsv"
    if p.exists():
        with p.open(encoding="utf-8", errors="replace", newline="") as fh:
            for row in csv.DictReader(fh, delimiter="\t"):
                ictv = (row.get("ICTV_Name") or "").strip()
                if ictv not in valid:
                    continue
                for f in ("Common_Name", "Abbreviation", "Lookup_Key"):
                    v = norm(row.get(f, ""))
                    if v:
                        alias.setdefault(v, ictv)
    return alias


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tsv", default="")
    args = ap.parse_args()

    valid = load_valid()
    alias = load_alias(valid)
    gallery = json.loads(GALLERY.read_text(encoding="utf-8"))
    have = {norm(x.get("virus") or "") for x in gallery}
    have_species = {x.get("virus") for x in gallery if x.get("virus")}

    print(f"species in matrix : {len(valid)}")
    print(f"gallery records   : {len(gallery)}  distinct names {len(have)}")
    print()

    rows_out = []
    for folder, mode in FOLDERS.items():
        p = DATA / folder
        if not p.exists():
            continue
        files = [f for f in p.rglob("*") if f.is_file()
                 and f.suffix.lower() in (".jpg", ".jpeg", ".png", ".gif", ".webp")]
        if not files:
            continue
        hit: collections.Counter = collections.Counter()
        unknown = 0
        for f in files:
            if mode == "filename":
                stem = DPV_SUFFIX.sub("", f.stem)
                name = stem.replace("_", " ").strip()
            else:
                continue  # handled through its own metadata file
            key = norm(name)
            sp = alias.get(key) or (name if name in valid else None)
            if sp:
                hit[sp] += 1
            else:
                unknown += 1
        new_species = [s for s in hit if norm(s) not in have]
        print(f"{folder:16s} files {len(files):5d}  named {sum(hit.values()):5d}  "
              f"species {len(hit):4d}  not yet in gallery {len(new_species):4d}  "
              f"unnamed {unknown}")
        for s in new_species:
            rows_out.append((folder, s, hit[s]))

    print(f"\ntotal species recoverable from disk: {len(rows_out)}")
    if rows_out:
        print("examples:")
        for folder, sp, n in rows_out[:12]:
            print(f"  {folder:14s} {sp:44s} {n} fig(s)")

    if args.tsv:
        out = ROOT / args.tsv
        with out.open("w", encoding="utf-8", newline="") as fh:
            w = csv.writer(fh, delimiter="\t")
            w.writerow(["folder", "species", "figures"])
            w.writerows(sorted(rows_out, key=lambda r: -r[2]))
        print(f"\nwrote {out.name}")


if __name__ == "__main__":
    main()
