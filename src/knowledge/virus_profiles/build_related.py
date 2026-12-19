#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Rebuild data/site/virus_pages/related/*.json from index.json.

The Overview page reads one small per-virus file for its Related Viruses
section instead of downloading the full 1.2 MB index. build_profiles.py runs
the same code at the end of a full build; this script refreshes the files
without rebuilding every profile bundle.

Usage
-----
  python src/knowledge/virus_profiles/build_related.py
  python src/knowledge/virus_profiles/build_related.py --index data/site/virus_pages/index.json
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1].parent.parent
DEFAULT_INDEX = ROOT / "data" / "site" / "virus_pages" / "index.json"


def load_builder():
    path = Path(__file__).with_name("build_profiles.py")
    spec = importlib.util.spec_from_file_location("pvdb_build_profiles", path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["pvdb_build_profiles"] = mod
    spec.loader.exec_module(mod)
    return mod


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--index", type=Path, default=DEFAULT_INDEX,
                    help="virus_pages/index.json to derive the related lists from")
    args = ap.parse_args(argv)
    doc = json.loads(args.index.read_text(encoding="utf-8"))
    entities = doc.get("entities") or []
    if not entities:
        raise SystemExit("No entities in %s" % args.index)
    builder = load_builder()
    n = builder.write_related_files(args.index.parent, entities)
    print("Wrote %d related files under %s" % (n, args.index.parent / "related"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
