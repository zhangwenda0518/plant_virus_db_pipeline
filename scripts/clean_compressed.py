#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""scripts/clean_compressed.py

Delete precompressed siblings (*.json.gz / *.json.br / *.tsv.gz / *.tsv.br)
that are older than the file they compress.

Why: nginx has gzip_static/brotli_static on. When a builder rewrites
foo.json but leaves the old foo.json.gz in place, browsers get the stale
compressed copy while curl sees the fresh json — the page "does not update"
even though the deploy succeeded. Dropping the stale sibling makes nginx fall
back to on-the-fly gzip/brotli.

    python3 scripts/clean_compressed.py          # remove stale siblings
    python3 scripts/clean_compressed.py --dry    # report only
"""
from __future__ import annotations

import argparse
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
D = ROOT / "data" / "site"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry", action="store_true")
    args = ap.parse_args()

    removed = kept = 0
    for dirpath, _, files in os.walk(D):
        for f in files:
            if not f.endswith((".gz", ".br")):
                continue
            src = os.path.join(dirpath, f.rsplit(".", 1)[0])
            if not os.path.exists(src):
                continue
            p = os.path.join(dirpath, f)
            if os.path.getmtime(src) > os.path.getmtime(p):
                if not args.dry:
                    os.remove(p)
                removed += 1
            else:
                kept += 1
    print(f"{'would remove' if args.dry else 'removed'} {removed} stale siblings, kept {kept}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
