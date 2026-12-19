"""fill_unmapped_names.py

Give a species name to gallery records whose stored name is not a species at all — a disease
('Apple chat fruit agent'), a generic tag ('mosaic viruses'), or nothing.

The only evidence these records still carry is the caption, so the rule is strict: a caption is
used only when it mentions exactly one known species. Captions naming two or more viruses are
left alone, because picking one of them is a coin flip. The record is marked with
name_source='caption_unique' so every inference stays visible and reversible.

Usage:
    python fill_unmapped_names.py            # dry run with samples
    python fill_unmapped_names.py --apply
"""

from __future__ import annotations

import argparse
import collections
import csv
import json
import re
import shutil
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data" / "site"
GALLERY = DATA / "unified_gallery.json"
MATRIX = ROOT / "src/tools/coverage_audit" / "out" / "coverage_matrix.tsv"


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
    ap.add_argument("--min-key-len", type=int, default=12)
    args = ap.parse_args()

    valid = load_valid()
    alias = load_alias(valid)
    long_keys = sorted((k for k in alias if len(k) >= args.min_key_len), key=len, reverse=True)
    print(f"species {len(valid)}  alias keys {len(alias)}  usable scan keys {len(long_keys)}")

    gallery = json.loads(GALLERY.read_text(encoding="utf-8"))
    unresolved = [x for x in gallery
                  if (x.get("virus") or "") not in valid]
    print(f"records without a species name: {len(unresolved)}")

    filled = []
    ambiguous = 0
    empty = 0
    for item in unresolved:
        text = " ".join(str(item.get(f) or "")
                        for f in ("caption", "symptoms", "virus", "virus_raw"))
        nt = norm(text)
        if not nt:
            empty += 1
            continue
        hits: set[str] = set()
        for key in long_keys:
            if key in nt:
                hits.add(alias[key])
                if len(hits) > 1:
                    break
        if len(hits) == 1:
            filled.append((item, hits.pop()))
        elif len(hits) > 1:
            ambiguous += 1
        else:
            empty += 1

    print(f"  unambiguous caption       : {len(filled)}")
    print(f"  caption names 2+ viruses  : {ambiguous}")
    print(f"  nothing usable            : {empty}")
    print(f"  species newly reachable   : {len({sp for _, sp in filled})}")

    print("\nsamples:")
    for item, sp in filled[:10]:
        print(f"  [{item.get('source','')[:9]:9s}] {str(item.get('virus'))[:26]:26s} -> {sp}")
        print(f"      {str(item.get('caption'))[:110]}")

    if not args.apply:
        print("\ndry run: nothing written.")
        return

    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    shutil.copy2(GALLERY, GALLERY.with_suffix(f".json.bak_fillnames_{stamp}"))
    for item, sp in filled:
        item["virus"] = sp
        item["virus_latin"] = sp
        item["virus_ictv"] = sp
        item["name_source"] = "caption_unique"
    GALLERY.write_text(json.dumps(gallery, ensure_ascii=False), encoding="utf-8")
    print(f"\nnamed {len(filled)} records in {GALLERY.name}")


if __name__ == "__main__":
    main()
