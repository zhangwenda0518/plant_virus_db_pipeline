#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Validate the literature backfill outputs and (optionally) the applied patches.

Usage
-----
    python -I scripts/validate_literature_backfill.py
    python -I scripts/validate_literature_backfill.py --check-applied
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PAGES = ROOT / "data" / "site" / "virus_pages"
OUT = ROOT / "data" / "site" / "literature_backfill"


def load(path: Path, default=None):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return default


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--check-applied", action="store_true")
    args = ap.parse_args()

    doc = load(OUT / "species_pmid_map.json")
    patch = load(OUT / "bundle_literature_patch.json") or {}
    if not doc:
        print("missing species_pmid_map.json")
        return 2

    species = doc.get("species") or {}
    inputs = doc.get("inputs") or {}
    target = int(inputs.get("target") or len(species))
    zero = int(inputs.get("zero_literature") or 0)
    problems: list[str] = []

    if len(species) != target:
        problems.append(f"map species {len(species)} != target {target}")

    n_papers = 0
    for slug, row in species.items():
        for p in row.get("papers") or []:
            n_papers += 1
            if not p.get("pmid") and not p.get("doi"):
                problems.append(f"{slug}: paper without pmid/doi")
            doi = str(p.get("doi") or "")
            if doi.startswith("http"):
                problems.append(f"{slug}: DOI still a URL: {doi}")

    for slug, lit in patch.items():
        if not (PAGES / f"{slug}.json").exists():
            problems.append(f"patch slug missing bundle: {slug}")
        if int(lit.get("epmc") or 0) < 1 and not lit.get("top_pmid") and not lit.get("top_doi"):
            problems.append(f"patch empty: {slug}")
        if str(lit.get("top_doi") or "").startswith("http"):
            problems.append(f"patch DOI still a URL: {slug}")

    print(f"target species: {target}")
    print(f"zero-literature input: {zero}")
    print(f"map records: {len(species)} species / {n_papers} paper rows")
    print(f"patch entries: {len(patch)}")
    print(f"problems: {len(problems)}")
    for p in problems[:20]:
        print("  -", p)

    if args.check_applied:
        manifest = load(OUT / "manifest_before_apply.json") or {}
        changed = []
        for name, old in manifest.items():
            path = PAGES / name
            if not path.exists():
                problems.append(f"missing after apply: {name}")
                continue
            if sha(path) != old:
                changed.append(name[:-5] if name.endswith(".json") else name)
        backup = OUT / "backfill_backup"
        backed = {p.stem for p in backup.glob("*.json")} if backup.exists() else set()
        patched = set(patch)
        print(f"changed bundle files: {len(changed)}")
        print(f"backups: {len(backed)}")
        extra = set(changed) - patched
        missing = patched - set(changed)
        if extra:
            problems.append(f"unexpected changed bundles: {sorted(extra)[:10]}")
        if missing:
            problems.append(f"patched but not changed: {sorted(missing)[:10]}")
        if backed != patched:
            problems.append(
                f"backup set mismatch: backed={len(backed)} patched={len(patched)}")
        for p in problems[-10:]:
            print("  -", p)

    return 0 if not problems else 1


if __name__ == "__main__":
    sys.exit(main())
