"""remap_photo_names.py

Point every gallery photo at a standard ICTV species name instead of whatever string the
source happened to use.

The gallery has 7,273 photos stored under 1,730 distinct names. Many of those names are
abbreviations ("Alfamovirus AMV"), old synonyms ("Ageratum yellow vein Singapore alphasatellite"),
isolate tags ("... virus - [Barrackpore]"), or text pulled out of a caption that is not a virus
at all ("abbreviation of virus", "then measured catalase activity in virus"). That is why
coverage reports only 641 species with a photo while the gallery holds 7,273 images.

Mapping goes through three alias sources in order: the crosswalk (ICTV name plus its NCBI
synonyms), name_mapping.tsv (lookup keys, common names, abbreviations), and the canonical list.
A photo is only rewritten when the alias resolves to one of the 5,072 species in the coverage
matrix; anything else is reported and left alone rather than guessed at.

Default is a dry run. Use --apply to write gallery_unified_names.json and photo_index_v2.json.

Usage:
    python remap_photo_names.py
    python remap_photo_names.py --apply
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


def norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (s or "").lower())


def strip_isolate(s: str) -> str:
    """'Acalypha yellow mosaic virus - [Barrackpore]' -> 'Acalypha yellow mosaic virus'."""
    s = re.sub(r"\[[^\]]*\]", " ", s or "")
    s = re.sub(r"\s*[-–]\s*$", "", s)
    return s.strip()


def load_species() -> set[str]:
    out = set()
    with MATRIX.open(encoding="utf-8", errors="replace", newline="") as fh:
        for row in csv.DictReader(fh, delimiter="\t"):
            if row.get("ictv_name"):
                out.add(row["ictv_name"])
    return out


def build_alias(valid: set[str]) -> tuple[dict[str, str], dict[str, int]]:
    """alias (normalised) -> standard name, plus how many aliases each source contributed."""
    alias: dict[str, str] = {}
    stats: dict[str, int] = collections.Counter()

    def add(raw: str, target: str, source: str) -> None:
        key = norm(raw)
        if not key or len(key) < 4 or key in alias:
            return
        alias[key] = target
        stats[source] += 1

    cross = DATA / "species_crosswalk.tsv"
    if cross.exists():
        with cross.open(encoding="utf-8", errors="replace", newline="") as fh:
            for row in csv.DictReader(fh, delimiter="\t"):
                ictv = (row.get("ictv_name") or "").strip()
                if not ictv:
                    continue
                add(ictv, ictv, "crosswalk_self")
                for part in (row.get("ncbi_names") or "").split(";"):
                    add(strip_isolate(part), ictv, "crosswalk_ncbi")

    alias_file = DATA / "name_mapping.tsv"
    if alias_file.exists():
        with alias_file.open(encoding="utf-8", errors="replace", newline="") as fh:
            for row in csv.DictReader(fh, delimiter="\t"):
                ictv = (row.get("ICTV_Name") or "").strip()
                if not ictv:
                    continue
                add(row.get("Lookup_Key", ""), ictv, "name_mapping_key")
                add(row.get("Common_Name", ""), ictv, "name_mapping_common")
                add(row.get("Abbreviation", ""), ictv, "name_mapping_abbr")

    canon_file = DATA / "virus_aliases.json"
    if canon_file.exists():
        data = json.loads(canon_file.read_text(encoding="utf-8"))
        for name in data.get("canon", []):
            add(name, name, "canon_self")

    # Only aliases that land on a real species are trustworthy enough to rewrite a photo.
    alias = {k: v for k, v in alias.items() if v in valid}
    stats["kept_after_filter"] = len(alias)
    return alias, dict(stats)


def load_eppo(valid: set[str], alias: dict[str, str]) -> dict[str, str]:
    """EPPO code -> a standard species name, when the code points at a species we know.

    Bugwood, Plantwise and the book plates keep an EPPO code on nearly every photo even when
    the stored name is a disease ('Apple chat fruit agent'). The taxonomy explorer dump holds
    1,878 species-level titles, so the code is a second route into the same name space.
    """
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
            continue
        hit = alias.get(norm(title))
        if hit and hit in valid:
            out[code] = hit
    return out


def resolve_from_text(text: str, long_keys: list[str], alias: dict[str, str]) -> str | None:
    """Find a virus name in free text, but only when exactly one species is mentioned.

    A caption that names three viruses cannot tell us which one the photograph shows, and the
    earlier version of this function picked whichever match happened to be longest: a figure of
    Desmodium yellow mottle virus was filed under Tymovirus brassicae because the caption also
    mentioned turnip yellow mosaic virus. Ambiguous captions are now refused outright.
    """
    nt = norm(text)
    if not nt:
        return None
    hits: set[str] = set()
    for key in long_keys:
        if key in nt:
            hit = alias[key]
            hits.add(hit)
            if len(hits) > 1:
                return None
    return hits.pop() if len(hits) == 1 else None


def resolve(name: str, alias: dict[str, str], valid: set[str]) -> str | None:
    for candidate in (name, strip_isolate(name)):
        if not candidate:
            continue
        if candidate in valid:
            return candidate
        hit = alias.get(norm(candidate))
        if hit:
            return hit
    return None


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    args = ap.parse_args()

    valid = load_species()
    alias, stats = build_alias(valid)
    eppo = load_eppo(valid, alias)
    long_keys = sorted((k for k in alias if len(k) >= 12), key=len, reverse=True)
    print(f"species in matrix : {len(valid)}")
    print(f"alias keys usable : {len(alias)}  (long enough for text scan: {len(long_keys)})")
    print(f"eppo codes usable : {len(eppo)}")
    for k, v in sorted(stats.items()):
        print(f"  {k:22s} {v}")

    gallery = json.loads((DATA / "unified_gallery.json").read_text(encoding="utf-8"))
    resolved: collections.Counter = collections.Counter()
    unmatched: collections.Counter = collections.Counter()
    species_hit: set[str] = set()
    new_gallery = []

    for item in gallery:
        target = None
        via = ""
        for field in ("virus", "virus_ictv", "virus_raw", "virus_latin"):
            target = resolve(item.get(field, ""), alias, valid)
            if target:
                resolved[field] += 1
                via = "field"
                break
        if not target:
            code = (item.get("code") or "").strip()
            if code and code in eppo:
                target = eppo[code]
                os_ = "eppo_code"
                resolved[os_] += 1
                via = os_
        if not target:
            text = " ".join(str(item.get(f) or "")
                            for f in ("caption", "virus", "virus_raw", "symptoms"))
            hit = resolve_from_text(text, long_keys, alias)
            if hit:
                target = hit
                resolved["caption_text"] += 1
                via = "caption_text"
        if target:
            species_hit.add(target)
            item2 = dict(item)
            item2["virus_std"] = target
            item2["virus_std_via"] = via
            new_gallery.append(item2)
        else:
            unmatched[(item.get("virus") or "")[:40]] += 1
            item2 = dict(item)
            item2["virus_std"] = ""
            new_gallery.append(item2)

    print(f"\ngallery items          : {len(gallery)}")
    print(f"  resolved to a species: {sum(resolved.values())}")
    print(f"  unresolved           : {sum(unmatched.values())}")
    print(f"  distinct species hit : {len(species_hit)}")
    print(f"  (coverage currently reports 641 species with a photo)")

    print("\ntop unresolved names:")
    for name, n in unmatched.most_common(12):
        print(f"  {n:3d}  {name}")

    if args.apply:
        (DATA / "unified_gallery.named.json").write_text(
            json.dumps(new_gallery, ensure_ascii=False), encoding="utf-8")
        idx: dict[str, dict] = {}
        for item in new_gallery:
            std = item.get("virus_std")
            if not std:
                continue
            slot = idx.setdefault(norm(std), {"n": 0, "t": item.get("thumb", ""), "v": std})
            slot["n"] += 1
        (DATA / "photo_index_v2.json").write_text(
            json.dumps({"generated": "remap_photo_names", "n_photos": len(new_gallery),
                        "n_viruses": len(idx), "by_virus": idx}, ensure_ascii=False, indent=1),
            encoding="utf-8")
        print("\nwrote unified_gallery.named.json and photo_index_v2.json")
    else:
        print("\ndry run: nothing written. Re-run with --apply to write the new index.")


if __name__ == "__main__":
    main()
