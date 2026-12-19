"""import_dpv_extra.py

Index the DPV figures that are already on disk but never made it into the gallery.

data/site/dpv_images holds 3,286 files; the gallery references 1,230 of them. The rest were
downloaded, named "<virus>_d373f01.jpg", and then dropped somewhere in the pipeline. Naming is
the only metadata they carry, so the name is resolved through the same alias table as
everything else, and a figure whose name does not resolve to a species is left out rather than
guessed at.

Records are appended with source DPV (same source as the existing ones) plus a batch tag, so
re-running is idempotent and any later review can tell which records came from this pass.

Usage:
    python import_dpv_extra.py            # dry run
    python import_dpv_extra.py --apply
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import shutil
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data" / "site"
IMGS = DATA / "dpv_images"
GALLERY = DATA / "unified_gallery.json"
MATRIX = ROOT / "src/tools/coverage_audit" / "out" / "coverage_matrix.tsv"
BATCH = "dpv_extra_20261212"
DPV_SUFFIX = re.compile(r"_d\d+f\d+.*$", re.I)


def norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (s or "").lower())


def load_valid() -> tuple[set[str], dict[str, str]]:
    valid: set[str] = set()
    fam: dict[str, str] = {}
    with MATRIX.open(encoding="utf-8", errors="replace", newline="") as fh:
        for row in csv.DictReader(fh, delimiter="\t"):
            n = row.get("ictv_name") or ""
            if n:
                valid.add(n)
                fam[n] = row.get("family", "")
    return valid, fam


def load_alias(valid: set[str]) -> dict[str, str]:
    alias: dict[str, str] = {}
    with (DATA / "species_crosswalk.tsv").open(encoding="utf-8", errors="replace", newline="") as fh:
        for row in csv.DictReader(fh, delimiter="\t"):
            ictv = (row.get("ictv_name") or "").strip()
            if ictv in valid:
                alias[norm(ictv)] = ictv
            for part in (row.get("ncbi_names") or "").split(";"):
                a = re.sub(r"\[[^\]]*\]", " ", part).strip()
                if a and ictv in valid:
                    alias.setdefault(norm(a), ictv)
    with (DATA / "name_mapping.tsv").open(encoding="utf-8", errors="replace", newline="") as fh:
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
    ap.add_argument("--apply", action="store_true")
    args = ap.parse_args()

    valid, fam = load_valid()
    alias = load_alias(valid)
    gallery = json.loads(GALLERY.read_text(encoding="utf-8"))
    referenced = {(x.get("full") or "").split("/")[-1] for x in gallery}

    files = sorted(f for f in IMGS.iterdir()
                   if f.is_file() and f.suffix.lower() in (".jpg", ".jpeg", ".png", ".gif"))
    fresh = [f for f in files if f.name not in referenced]
    print(f"files on disk       : {len(files)}")
    print(f"already referenced  : {len(files) - len(fresh)}")
    print(f"candidates to add   : {len(fresh)}")

    records = []
    unresolved = 0
    for f in fresh:
        stem = DPV_SUFFIX.sub("", f.stem)
        name = stem.replace("_", " ").strip()
        sp = alias.get(norm(name)) or (name if name in valid else None)
        if not sp:
            unresolved += 1
            continue
        records.append({
            "code": f"DPVX{len(records) + 1:04d}",
            "virus": sp,
            "virus_latin": sp,
            "virus_ictv": sp,
            "photo_id": f.stem,
            "thumb": f"data/dpv_images/{f.name}",
            "full": f"data/dpv_images/{f.name}",
            "caption": "",
            "photographer": "",
            "hosts": [],
            "hosts_latin": [],
            "hosts_cn": "",
            "symptoms": [],
            "parts": [],
            "family": fam.get(sp, ""),
            "page": "",
            "source": "DPV",
            "batch": BATCH,
            "name_in_file": name,
        })

    species = {r["virus"] for r in records}
    have = {norm(x.get("virus") or "") for x in gallery}
    new_species = {s for s in species if norm(s) not in have}
    print(f"resolved figures    : {len(records)}  (unresolved names: {unresolved})")
    print(f"species touched     : {len(species)}")
    print(f"species not yet in gallery: {len(new_species)}")

    if not args.apply:
        print("\ndry run: nothing written.")
        print("sample:", json.dumps(records[:2], ensure_ascii=False)[:260] if records else "-")
        return

    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    shutil.copy2(GALLERY, GALLERY.with_suffix(f".json.bak_dpvextra_{stamp}"))
    merged = [x for x in gallery if x.get("batch") != BATCH] + records
    GALLERY.write_text(json.dumps(merged, ensure_ascii=False), encoding="utf-8")

    src = DATA / "lit_gapfill_gallery.json"
    print(f"\nwrote {GALLERY.name}: {len(gallery)} -> {len(merged)}")
    print("next: rebuild photo_index and rerun the audit")


if __name__ == "__main__":
    main()
