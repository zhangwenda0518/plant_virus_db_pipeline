#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Build the shared virus-name alias index used by every search box.

Output: data/site/virus_aliases.json

Shape (kept deliberately flat so browsers can load it in one request):

    {
      "v": 1,
      "generated": "2026-10-30T...",
      "canon": ["<ICTV name>", ...],          # canonical display names
      "alias": {"<normalised alias>": i | [i, ...]},
      "stats": {...}
    }

`alias` maps a normalised spelling (any of: ICTV name, NCBI/common name,
abbreviation, isolate tag) to one or more indices into `canon`.

Normalisation is duplicated in src/web/site/lib/virus-search.js and in
virus_names.py — keep the three implementations in sync.
"""
from __future__ import annotations

import csv
import datetime as _dt
import json
import os
import re
import sys
import unicodedata
from collections import defaultdict

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "data", "site")
OUT = os.path.join(DATA, "virus_aliases.json")

# Splitting rules for multi-value cells. Commas are NOT separators: they
# appear inside legitimate names ("Tomato leaf curl virus, isolate X").
_SPLIT = re.compile(r"\s*[;|]\s*")


def norm(name: str) -> str:
    """Normalise a virus name exactly like the JS/Python clients do."""
    if not name:
        return ""
    s = unicodedata.normalize("NFKD", str(name))
    s = "".join(c for c in s if not unicodedata.combining(c))
    s = s.casefold()
    s = re.sub(r"[^0-9a-z\u4e00-\u9fff]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def _split(cell: str):
    if not cell:
        return []
    return [p.strip() for p in _SPLIT.split(str(cell)) if p.strip()]


def _plausible_name(name: str) -> bool:
    """Reject GenBank/OCR fragments that are not virus names."""
    s = str(name or "").strip()
    if not s or "\n" in s or "\r" in s or len(s) > 90:
        return False
    if len(s.split()) > 12:
        return False
    # isolate/strain qualifiers belong to alias rows, not to species names
    low = s.lower()
    if any(tag in low for tag in ("(strain ", "(isolate ", "(variant ", "(pathotype ")):
        return False
    if _SENTENCE_STARTERS.match(s):
        return False
    return bool(re.search(r"(virus|viroid|satellite|phage|viridae)", s, re.I))


_STARTER_WORDS = (
    "aab", "abstract", "abbreviation", "abbreviations", "advances", "after",
    "and", "additionally", "analysis", "characterization", "comparison",
    "complete", "detection", "discovering", "diversity", "evidence", "first",
    "genome", "identification", "insights", "molecular", "new", "novel",
    "occurrence", "report", "sequence", "studies", "survey", "the",
)
_SENTENCE_STARTERS = re.compile(
    r"^(?:" + "|".join(_STARTER_WORDS) + r")(?:\s|$)", re.I)


_CANON_OWNER = {}


def _add(alias_map, alias, idx, is_abbr=False):
    raw = str(alias or "").strip()
    key = norm(raw)
    if not key:
        return
    if is_abbr:
        if len(key) < 3:
            return
    elif len(key) < 4:
        return
    cur = alias_map.get(key)
    if cur is None:
        alias_map[key] = idx
    elif isinstance(cur, list):
        if idx not in cur:
            cur.append(idx)
    elif cur != idx:
        alias_map[key] = [cur, idx]


def _read_tsv(path):
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh, delimiter="\t"))


def main():
    # ---------------------------------------------------------------- canon
    canon = set()

    species_aliases = _read_tsv(os.path.join(DATA, "species_aliases.tsv"))
    crosswalk = _read_tsv(os.path.join(DATA, "species_crosswalk.tsv"))
    ref_rows = _read_tsv(os.path.join(DATA, "Plant_Virus_Ref.Info.tsv"))
    full_rows = _read_tsv(os.path.join(DATA, "Plant_Virus_Full.Info.tsv"))

    for r in species_aliases:
        if r.get("ictv_name"):
            canon.add(r["ictv_name"].strip())

    coverage = []
    cov_path = os.path.join(DATA, "coverage_matrix.json")
    if os.path.exists(cov_path):
        with open(cov_path, encoding="utf-8") as fh:
            coverage = json.load(fh)
        for row in coverage:
            if row.get("ictv_name"):
                canon.add(row["ictv_name"].strip())

    gallery = []
    gal_path = os.path.join(DATA, "unified_gallery.json")
    if os.path.exists(gal_path):
        with open(gal_path, encoding="utf-8") as fh:
            gallery = json.load(fh)
        for row in gallery:
            for k in ("virus_ictv", "virus_latin", "virus"):
                if _plausible_name(row.get(k)):
                    canon.add(row[k].strip())

    canon = sorted(c for c in canon if c and _plausible_name(c))
    idx_of = {name: i for i, name in enumerate(canon)}
    canon_owner = {norm(c): i for i, c in enumerate(canon) if norm(c)}
    alias_map = {}

    def add_ids(alias, ids, is_abbr=False):
        """Map one spelling to the set of canonical ids it is equivalent to."""
        key = norm(alias)
        if not key:
            return
        if is_abbr:
            if len(key) < 3:
                return
        elif len(key) < 4:
            return
        ids = sorted({int(i) for i in ids if 0 <= int(i) < len(canon)})
        if not ids:
            return
        cur = alias_map.get(key)
        if cur is None:
            alias_map[key] = ids[0] if len(ids) == 1 else ids
            return
        cur_ids = [cur] if isinstance(cur, int) else list(cur)
        merged = sorted(set(cur_ids) | set(ids))
        alias_map[key] = merged[0] if len(merged) == 1 else merged

    def link(names, ids, is_abbr=False):
        for n in names:
            if n:
                add_ids(n, ids, is_abbr=is_abbr)

    for name, i in idx_of.items():
        add_ids(name, {i})

    # ------------------------------------------------ species alias table
    # ICTV name <-> NCBI/common name of the SAME species are linked through
    # one alias entry carrying both ids. Abbreviations stay single-target.
    for r in species_aliases:
        ictv = (r.get("ictv_name") or "").strip()
        i = idx_of.get(ictv)
        if i is None:
            continue
        ncbi_names = _split(r.get("ncbi_names"))
        ncbi_ids = {i} | {idx_of[n] for n in ncbi_names if n in idx_of}
        link(ncbi_names, ncbi_ids)
        for a in _split(r.get("abbreviations")):
            add_ids(a, {i}, is_abbr=True)
        for a in _split(r.get("isolate_tags")):
            add_ids(a, {i})
            if " - " in a:
                add_ids(a.split(" - ")[0], {i})

    # ---------------------------------------------------- ref / full pairs
    for rows in (ref_rows, full_rows):
        for r in rows:
            ictv = (r.get("Species_ICTV") or "").strip()
            ncbi = (r.get("Species_NCBI") or "").strip()
            i = idx_of.get(ictv)
            j = idx_of.get(ncbi) if ncbi else None
            if i is None:
                # Species_ICTV here is sometimes a GenBank title fragment; never
                # register it as an alias of the NCBI species.
                if j is None:
                    continue
                if ncbi:
                    add_ids(ncbi, {j})
                    if " - " in ncbi:
                        add_ids(ncbi.split(" - ")[0], {j})
                continue
            pair = {i} | ({j} if j is not None else set())
            add_ids(ictv, pair)
            if ncbi:
                add_ids(ncbi, pair)
                if " - " in ncbi:
                    add_ids(ncbi.split(" - ")[0], pair)
            title = (r.get("Virus name(s)") or "").strip()
            if title:
                add_ids(title, {i})

    # ----------------------------------------- crosswalk / coverage names
    for r in crosswalk:
        ictv = (r.get("ictv_name") or "").strip()
        i = idx_of.get(ictv)
        if i is None:
            continue
        names = _split(r.get("ncbi_names"))
        ids = {i} | {idx_of[n] for n in names if n in idx_of}
        link(names, ids)

    for row in coverage:
        ictv = (row.get("ictv_name") or "").strip()
        i = idx_of.get(ictv)
        if i is None:
            continue
        names = _split(row.get("ncbi_names"))
        ids = {i} | {idx_of[n] for n in names if n in idx_of}
        link(names, ids)

    # ------------------------------------------------------ gallery names
    for row in gallery:
        ictv = (row.get("virus_ictv") or "").strip()
        i = idx_of.get(ictv) if ictv else None
        if i is None:
            i = idx_of.get((row.get("virus") or "").strip())
        if i is None:
            continue
        for k in ("virus", "virus_latin", "virus_ictv"):
            val = row.get(k)
            if not _plausible_name(val):
                continue
            # A gallery row whose `virus` cell is another species' canonical
            # spelling (observed: TSWV/TCSV mix-ups) must not cross-wire them.
            owner = canon_owner.get(norm(val))
            if owner is not None and owner != i:
                continue
            add_ids(val, {i})

    # ------------------------------------------- name_mapping abbreviations
    nm = _read_tsv(os.path.join(DATA, "name_mapping.tsv"))
    nm_hits = 0
    for r in nm:
        ictv = (r.get("ICTV_Name") or "").strip()
        i = idx_of.get(ictv)
        if i is None:
            continue
        nm_hits += 1
        common = (r.get("Common_Name") or "").strip()
        j = canon_owner.get(norm(common))
        pair = {i} | ({j} if j is not None and j != i else set())
        if common:
            add_ids(common, pair)
        lookup = (r.get("Lookup_Key") or "").strip()
        if lookup:
            owner = canon_owner.get(norm(lookup))
            add_ids(lookup, pair if owner is not None and owner != i else {i})
        abbr = (r.get("Abbreviation") or "").strip()
        if abbr:
            add_ids(abbr, {i}, is_abbr=True)

    # ----------------------------------------------- Chinese (zh) aliases
    # Curated table data/site/virus_names_zh.tsv plus the harvested
    # data/site/virus_names_zh_wikidata.tsv
    # (scripts/build_virus_zh_names_wikidata.py). Each zh name is attached to
    # every canonical id its English spelling already owns, so the resulting
    # alias resolves to the same ICTV/NCBI pair as the English query.
    # Two curated schemas are accepted:
    #   zh_name, zh_alias, en_name, note    (common-name spelling)
    #   Zh_Name, English_Key, Kind, Target  (English_Key normalised already;
    #                                        Target = ICTV name/binomial)
    def _zh_ids(r):
        ids = set()
        for cand in (r.get("Target"), r.get("en_name")):
            if not cand:
                continue
            cand = cand.strip()
            j = idx_of.get(cand)
            if j is not None:
                ids.add(j)
            owner = canon_owner.get(norm(cand))
            if owner is not None:
                ids.add(owner)
            cur = alias_map.get(norm(cand))
            if cur is not None:
                ids.update([cur] if isinstance(cur, int) else cur)
        key = (r.get("English_Key") or "").strip().casefold()
        if key:
            cur = alias_map.get(key)
            if cur is not None:
                ids.update([cur] if isinstance(cur, int) else cur)
        return ids

    _ZH_SOURCES = (
        "virus_names_zh.tsv",
        "virus_names_zh_wikidata.tsv",
    )
    zh_hits = 0
    zh_miss = set()
    for _zh_file in _ZH_SOURCES:
        for r in _read_tsv(os.path.join(DATA, _zh_file)):
            zh = ((r.get("zh_name") or r.get("Zh_Name")) or "").strip()
            if not zh:
                continue
            ids = _zh_ids(r)
            if not ids:
                zh_miss.add(zh)
                continue
            add_ids(zh, ids)
            for alt in _split(r.get("zh_alias")):
                add_ids(alt, ids)
            zh_hits += 1

    # ------------------------------------------------------- output
    doc = {
        "v": 1,
        "generated": _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "canon": canon,
        "alias": alias_map,
        "stats": {
            "canon": len(canon),
            "aliases": len(alias_map),
            "multi_target": sum(1 for v in alias_map.values() if isinstance(v, list)),
            "species_aliases": len(species_aliases),
            "name_mapping_rows": nm_hits,
            "zh_rows": zh_hits,
        },
    }
    if zh_miss:
        print("zh en_names not resolved (%d): %s"
              % (len(zh_miss), ", ".join(sorted(zh_miss))))
    tmp = OUT + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(doc, fh, ensure_ascii=False, separators=(",", ":"))
    os.replace(tmp, OUT)
    size = os.path.getsize(OUT)
    print(f"wrote {OUT} ({size/1024:.1f} KB)")
    print(json.dumps(doc["stats"], indent=2))
    return 0

if __name__ == "__main__":
    sys.exit(main())
