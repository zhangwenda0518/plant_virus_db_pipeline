"""rebuild_dpv_extra.py

Re-do the DPV extra pass properly: a file being on disk does not make it a symptom photograph.

extract_dpv.py keeps a plate only when its caption scores as a symptom figure, so plates without
a caption never entered dpv_gallery.json. Re-adding them by name alone was wrong: a spot check of
Tobacco_etch_virus_d055f07.jpg found an electron micrograph of a cell inclusion, not a diseased
plant. The plant classifier that already exists in this project (classify_plant.py, 94% precise)
keys on green leaf pixels, which is exactly the signal a micrograph lacks.

So this pass:
    1. drops every record added by the earlier batch
    2. scores each remaining unreferenced file for green-pixel share
    3. keeps only files that look like photographs of plants
    4. writes them back with the classifier score recorded

Usage:
    python rebuild_dpv_extra.py                # dry run, prints the distribution
    python rebuild_dpv_extra.py --apply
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
BATCH = "dpv_extra_plantonly_20261212"
OLD_BATCH = "dpv_extra_20261212"
DPV_SUFFIX = re.compile(r"_d\d+f\d+.*$", re.I)

GREEN_H_MIN, GREEN_H_MAX = 50, 170
GREEN_S_MIN = 20
GREEN_V_MIN = 20
GREEN_RATIO = 0.08
SAMPLE_MAX = 5000


def norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (s or "").lower())


def green_share(path: Path) -> float:
    from PIL import Image

    with Image.open(path) as img:
        img = img.convert("RGB")
        img.thumbnail((220, 220))
        pixels = list(img.getdata())
    if not pixels:
        return 0.0
    green = 0
    for r, g, b in pixels:
        rn, gn, bn = r / 255.0, g / 255.0, b / 255.0
        mx, mn = max(rn, gn, bn), min(rn, gn, bn)
        if mx == 0:
            continue
        s = 0.0 if mx == 0 else (mx - mn) / mx
        v = mx
        if mx == mn:
            h = 0.0
        elif mx == rn:
            h = (60 * ((gn - bn) / (mx - mn)) + 360) % 360
        elif mx == gn:
            h = 60 * ((bn - rn) / (mx - mn)) + 120
        else:
            h = 60 * ((rn - gn) / (mx - mn)) + 240
        if GREEN_H_MIN <= h <= GREEN_H_MAX and s * 100 >= GREEN_S_MIN and v * 100 >= GREEN_V_MIN:
            green += 1
    return green / len(pixels)


def load_valid() -> tuple[set[str], dict[str, str]]:
    valid, fam = set(), {}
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
    ap.add_argument("--min-green", type=float, default=GREEN_RATIO)
    args = ap.parse_args()

    valid, fam = load_valid()
    alias = load_alias(valid)
    gallery = json.loads(GALLERY.read_text(encoding="utf-8"))
    cleaned = [x for x in gallery if x.get("batch") not in (BATCH, OLD_BATCH)]
    removed = len(gallery) - len(cleaned)
    print(f"records removed from earlier batch: {removed}")

    referenced = {(x.get("full") or "").split("/")[-1] for x in cleaned}
    files = sorted(f for f in IMGS.iterdir()
                   if f.is_file() and f.suffix.lower() in (".jpg", ".jpeg", ".png", ".gif"))
    fresh = [f for f in files if f.name not in referenced]
    print(f"unreferenced files to score       : {len(fresh)}")

    kept, dropped = [], 0
    for f in fresh:
        try:
            share = green_share(f)
        except Exception:
            dropped += 1
            continue
        if share < args.min_green:
            dropped += 1
            continue
        stem = DPV_SUFFIX.sub("", f.stem)
        name = stem.replace("_", " ").strip()
        sp = alias.get(norm(name)) or (name if name in valid else None)
        if not sp:
            dropped += 1
            continue
        kept.append({
            "code": f"DPVG{len(kept) + 1:04d}",
            "virus": sp, "virus_latin": sp, "virus_ictv": sp,
            "photo_id": f.stem,
            "thumb": f"data/dpv_images/{f.name}",
            "full": f"data/dpv_images/{f.name}",
            "caption": "", "photographer": "",
            "hosts": [], "hosts_latin": [], "hosts_cn": "",
            "symptoms": [], "parts": [],
            "family": fam.get(sp, ""), "page": "",
            "source": "DPV", "batch": BATCH,
            "name_in_file": name,
            "green_share": round(share, 3),
        })

    print(f"kept as plant photographs : {len(kept)}")
    print(f"dropped                   : {dropped}")
    print(f"species touched           : {len({r['virus'] for r in kept})}")

    if not args.apply:
        print("\ndry run: nothing written.")
        return

    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    shutil.copy2(GALLERY, GALLERY.with_suffix(f".json.bak_dpvrebuild_{stamp}"))
    merged = cleaned + kept
    GALLERY.write_text(json.dumps(merged, ensure_ascii=False), encoding="utf-8")
    print(f"\nwrote {GALLERY.name}: {len(gallery)} -> {len(merged)}")


if __name__ == "__main__":
    main()
