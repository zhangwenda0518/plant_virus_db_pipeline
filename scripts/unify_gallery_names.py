"""unify_gallery_names.py

Rewrite every gallery record onto the standard species name used by the coverage matrix.

The gallery stores 9,020 photos under a mix of standard names, common names, abbreviations and
caption fragments — 7,109 records do not currently carry a name the matrix recognises. That is
why photo coverage reads 12–17% while the gallery holds nine thousand images: the images are
there, the names do not join. This is the mapping step, and it is the whole point of the
exercise, so it is conservative in a specific way:

    1. a name the matrix already knows is kept as is
    2. otherwise the stored fields are resolved through the alias table
       (crosswalk ICTV names and NCBI synonyms, name_mapping common names and abbreviations,
       EPPO species codes)
    3. otherwise the caption is used, but only when it names exactly one known species
    4. anything still unresolved keeps its original value and is marked, never guessed

Every rewrite records how it was decided in name_source, and the original string is preserved in
virus_orig, so the whole step can be audited or undone.

Usage:
    python unify_gallery_names.py            # dry run
    python unify_gallery_names.py --apply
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
MIN_KEY = 12


def norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (s or "").lower())


def strip_isolate(s: str) -> str:
    s = re.sub(r"\[[^\]]*\]", " ", s or "")
    return re.sub(r"\s*[-–]\s*$", "", s).strip()


def load_valid() -> set[str]:
    out = set()
    with MATRIX.open(encoding="utf-8", errors="replace", newline="") as fh:
        for row in csv.DictReader(fh, delimiter="\t"):
            if row.get("ictv_name"):
                out.add(row["ictv_name"])
    return out


def build_alias(valid: set[str]) -> dict[str, str]:
    alias: dict[str, str] = {}

    def add(raw: str, target: str) -> None:
        key = norm(raw)
        if not key or len(key) < 4 or key in alias:
            return
        if target in valid:
            alias[key] = target

    with (DATA / "species_crosswalk.tsv").open(encoding="utf-8", errors="replace", newline="") as fh:
        for row in csv.DictReader(fh, delimiter="\t"):
            ictv = (row.get("ictv_name") or "").strip()
            if not ictv:
                continue
            add(ictv, ictv)
            for part in (row.get("ncbi_names") or "").split(";"):
                add(strip_isolate(part), ictv)

    with (DATA / "name_mapping.tsv").open(encoding="utf-8", errors="replace", newline="") as fh:
        for row in csv.DictReader(fh, delimiter="\t"):
            ictv = (row.get("ICTV_Name") or "").strip()
            if not ictv:
                continue
            for f in ("Common_Name", "Abbreviation", "Lookup_Key"):
                add(row.get(f, ""), ictv)

    p = DATA / "eppo_taxonomy.json"
    if p.exists():
        data = json.loads(p.read_text(encoding="utf-8"))
        for node in data.get("nodes", []):
            if node.get("level") == "Species":
                add(node.get("title", ""), alias.get(norm(node.get("title", "")), ""))
    return alias


def build_eppo(valid: set[str], alias: dict[str, str]) -> dict[str, str]:
    p = DATA / "eppo_taxonomy.json"
    if not p.exists():
        return {}
    data = json.loads(p.read_text(encoding="utf-8"))
    out: dict[str, str] = {}
    for node in data.get("nodes", []):
        if node.get("level") != "Species":
            continue
        code = (node.get("eppocode") or "").strip()
        title = (node.get("title") or "").strip()
        if not code or not title:
            continue
        if title in valid:
            out[code] = title
        else:
            hit = alias.get(norm(title))
            if hit:
                out[code] = hit
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    args = ap.parse_args()

    valid = load_valid()
    alias = build_alias(valid)
    eppo = build_eppo(valid, alias)
    long_keys = sorted((k for k in alias if len(k) >= MIN_KEY), key=len, reverse=True)
    print(f"species {len(valid)}  aliases {len(alias)}  eppo codes {len(eppo)}")

    gallery = json.loads(GALLERY.read_text(encoding="utf-8"))
    print(f"records {len(gallery)}")

    via = collections.Counter()
    for item in gallery:
        current = item.get("virus") or ""
        if current in valid:
            item["name_source"] = item.get("name_source") or "already_standard"
            via["already_standard"] += 1
            continue
        target = None
        for field in ("virus", "virus_ictv", "virus_latin", "virus_raw"):
            raw = item.get(field) or ""
            for cand in (raw, strip_isolate(raw)):
                if not cand:
                    continue
                if cand in valid:
                    target = cand
                    break
                hit = alias.get(norm(cand))
                if hit:
                    target = hit
                    break
            if target:
                via["field"] += 1
                break
        if not target:
            code = (item.get("code") or "").strip()
            if code in eppo:
                target = eppo[code]
                via["eppo_code"] += 1
        if not target:
            text = " ".join(str(item.get(f) or "") for f in ("caption", "symptoms"))
            nt = norm(text)
            hits: set[str] = set()
            for key in long_keys:
                if key in nt:
                    hits.add(alias[key])
                    if len(hits) > 1:
                        break
            if len(hits) == 1:
                target = hits.pop()
                via["caption_unique"] += 1
        if target:
            item.setdefault("virus_orig", current)
            item["virus"] = target
            item["virus_latin"] = target
            item["virus_ictv"] = target
            item.setdefault("name_source", "unified")
        else:
            via["unresolved"] += 1
            item.setdefault("name_source", "unresolved")

    print("\nhow each record was named:")
    for k, v in via.most_common():
        print(f"  {k:18s} {v}")
    named = len({x.get("virus") for x in gallery if x.get("virus") in valid})
    print(f"\ndistinct species now named: {named}")

    if not args.apply:
        print("\ndry run: nothing written.")
        return

    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    shutil.copy2(GALLERY, GALLERY.with_suffix(f".json.bak_unify_{stamp}"))
    GALLERY.write_text(json.dumps(gallery, ensure_ascii=False), encoding="utf-8")
    print(f"\nwrote {GALLERY.name}")


if __name__ == "__main__":
    main()
