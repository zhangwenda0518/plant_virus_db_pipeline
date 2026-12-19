#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Retry PubMed cache entries whose status is ``error`` at a slower rate.

NCBI 429s during a parallel harvest leave a handful of species without a
result.  This script re-runs only those slugs with a 1.2 s interval and updates
the same cache files used by build_literature_backfill.py.

Usage
-----
    python -I scripts/retry_pubmed_errors.py
"""
from __future__ import annotations

import glob
import importlib.util
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SPEC = importlib.util.spec_from_file_location(
    "blb", ROOT / "scripts" / "build_literature_backfill.py")
blb = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(blb)


def main() -> int:
    bundles = blb.load_bundles()
    aliases = (blb.read_json(blb.ALIASES) or {}).get("aliases") or {}
    rev = blb.reverse_aliases(aliases)
    limiter = blb.RateLimiter(1.2)

    error_slugs = []
    for path in glob.glob(str(blb.CACHE / "pubmed" / "*.json")):
        try:
            doc = json.load(open(path, encoding="utf-8"))
        except Exception:  # noqa: BLE001
            continue
        if doc.get("status") == "error":
            error_slugs.append(Path(path).stem)

    print(f"error caches: {len(error_slugs)}", flush=True)
    fixed = 0
    for slug in error_slugs:
        bundle = bundles.get(slug)
        if not bundle:
            print(f"{slug}: bundle missing, skip", flush=True)
            continue
        names = blb.collect_names(bundle, rev)
        res = blb.pubmed_search(slug, names, limiter)
        status = res.get("status")
        if status == "ok":
            fixed += 1
        print(f"{slug}: {status} count={res.get('count', '-')}", flush=True)
    print(f"fixed {fixed}/{len(error_slugs)}", flush=True)
    return 0 if fixed == len(error_slugs) else 1


if __name__ == "__main__":
    sys.exit(main())
