#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Audit species-level Wikipedia matches and drop obvious false positives.

A high-confidence name match can still land on a host plant, a generic list
page or an unrelated article.  This script checks the page title and lead
summary against the species' ICTV/NCBI/synonym names, removes implausible
species mappings, and prunes unreferenced page entries from index.json.

Usage:
  python scripts/audit_wikipedia_species.py           # dry run
  python scripts/audit_wikipedia_species.py --apply   # write index + missing
"""
from __future__ import annotations

import argparse
import json
import re
import unicodedata
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TAXA = ROOT / "docs" / "data" / "taxa"
WIKI = TAXA / "wiki"

DISEASE_WORDS = (
    "disease", "pox", "dwarf", "leafroll", "mosaic", "curl", "cadang",
    "exocortis", "blotch", "stunt", "necrosis", "ringspot", "mottle",
    "chlorosis", "yellow", "wilt", "streak",
)


def norm(value):
    value = unicodedata.normalize("NFC", value or "")
    value = value.replace("_", " ")
    value = re.sub(r"\s+", " ", value).strip()
    return value.casefold()


def name_tokens(row):
    names = row.get("names") or {}
    values = [row.get("name"), names.get("ictv"), names.get("ncbi")]
    values += list(names.get("ictv_all") or [])
    values += list(names.get("ncbi_all") or [])
    values += list(row.get("synonyms") or [])
    tokens = set()
    for value in values:
        if not isinstance(value, str):
            continue
        value = re.sub(r"\s*-\s*\[[^\]]*\]\s*$", "", value).strip()
        value = re.sub(r"\s*\([^)]*\)\s*", " ", value)
        value = re.sub(r"\s+", " ", value).strip()
        key = norm(value)
        if len(key) >= 8 and " " in key:
            tokens.add(key)
    return tokens


def plausible(title, summary, tokens):
    t = norm(title)
    s = norm(summary)
    if not t:
        return False, "empty title"
    if t.startswith("list of"):
        return False, "list page"
    if any(token in t for token in tokens):
        return True, "name in title"
    if "virus" in t or "viroid" in t:
        # Abbreviation-only matches are already excluded upstream.  A title
        # that itself names a virus is accepted even if the lead is empty.
        return True, "virus title"
    if any(word in t for word in DISEASE_WORDS):
        if ("virus" in s or "viroid" in s or "viral" in s
                or any(token in s for token in tokens)):
            return True, "disease page with virus evidence"
        return False, "disease title without virus evidence"
    if any(token in s for token in tokens) and ("virus" in s or "viroid" in s):
        return True, "name in summary"
    return False, "no virus evidence"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    args = ap.parse_args()

    index_path = WIKI / "index.json"
    index = json.load(open(index_path, encoding="utf-8"))
    missing_path = WIKI / "missing_species.json"
    missing = json.load(open(missing_path, encoding="utf-8")) if missing_path.exists() else []
    missing_slugs = {item.get("slug") for item in missing}

    keep = {}
    dropped = []
    for key, entry in list(index.get("taxa", {}).items()):
        if not key.startswith("species/"):
            keep[key] = entry
            continue
        slug = key.split("/", 1)[1]
        row_path = TAXA / "species" / (slug + ".json")
        if not row_path.exists():
            keep[key] = entry
            continue
        row = json.load(open(row_path, encoding="utf-8"))
        page_path = WIKI / "pages" / (str(entry["pageid"]) + ".json")
        if not page_path.exists():
            dropped.append((key, "missing page file"))
            continue
        page = json.load(open(page_path, encoding="utf-8"))
        ok, reason = plausible(page.get("title", entry.get("title", "")),
                               page.get("summary", ""), name_tokens(row))
        if ok:
            keep[key] = entry
        else:
            dropped.append((key, reason + " | " + page.get("title", "")))
            if slug not in missing_slugs:
                missing.append({"rank": "species", "name": row.get("name", slug),
                                "slug": slug, "reason": reason})
                missing_slugs.add(slug)

    # prune page entries no taxon references
    used = {str(item["pageid"]) for item in keep.values() if item.get("pageid")}
    before_pages = len(index.get("pages", {}))
    index["pages"] = {pid: value for pid, value in index.get("pages", {}).items()
                      if pid in used}
    index["taxa"] = keep

    print("species kept", sum(1 for k in keep if k.startswith("species/")),
          "dropped", len(dropped), flush=True)
    for key, reason in dropped[:40]:
        print("  DROP", key, "|", reason, flush=True)
    print("pages", before_pages, "->", len(index["pages"]), flush=True)

    if args.apply:
        backup = index_path.with_suffix(".json.bak_before_species_audit")
        backup.write_text(index_path.read_text(encoding="utf-8"), encoding="utf-8")
        index_path.write_text(json.dumps(index, ensure_ascii=False, indent=1),
                              encoding="utf-8")
        missing_path.write_text(json.dumps(missing, ensure_ascii=False, indent=1),
                                encoding="utf-8")
        print("written; backup", backup.name, flush=True)


if __name__ == "__main__":
    main()
