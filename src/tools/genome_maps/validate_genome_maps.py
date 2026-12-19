#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Validate a generated genome_maps tree against index.json.

Checks
------
- every segments[].svg / panel path exists, is >500 bytes, and contains <svg>
- drawing mode equals the record topology (circular vs linear is never mixed)
- no duplicate output paths
- catalog.tsv row count matches the manifest
- reports unreferenced SVG files (orphans from older runs)

Usage
-----
python src/tools/genome_maps/validate_genome_maps.py
python src/tools/genome_maps/validate_genome_maps.py --root .tmp_genome_maps
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1].parent.parent
DEFAULT_ROOT = ROOT / "data" / "site" / "genome_maps"
MIN_BYTES = 500


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    ap.add_argument("--allow-orphans", action="store_true",
                    help="do not fail on unreferenced SVG files")
    args = ap.parse_args(argv)
    root: Path = args.root
    index_path = root / "index.json"
    if not index_path.exists():
        print("ERROR: missing %s" % index_path, file=sys.stderr)
        return 2
    idx = json.loads(index_path.read_text(encoding="utf-8"))
    species = idx.get("species") or {}
    errors: list[str] = []
    referenced: set[str] = set()
    n_seg = 0
    n_panel = 0
    modes = {"circular": 0, "linear": 0}
    n_override = 0

    for slug, ent in species.items():
        if ent.get("slug") != slug:
            errors.append("%s: slug mismatch (%r)" % (slug, ent.get("slug")))
        for seg in ent.get("segments", []):
            n_seg += 1
            rel = seg.get("svg") or ""
            if not rel:
                errors.append("%s/%s: empty svg path" % (slug, seg.get("segment")))
                continue
            if rel in referenced:
                errors.append("duplicate svg path: %s" % rel)
            referenced.add(rel)
            p = root / rel
            if not p.exists():
                errors.append("missing: %s" % rel)
            elif p.stat().st_size < MIN_BYTES:
                errors.append("too small: %s (%d bytes)" % (rel, p.stat().st_size))
            else:
                head = p.read_text(encoding="utf-8", errors="replace")[:4000]
                if "<svg" not in head:
                    errors.append("not svg: %s" % rel)
            mode = (seg.get("mode") or "").lower()
            topo = (seg.get("topology") or "").lower()
            override = bool(seg.get("topology_override"))
            if mode not in ("circular", "linear"):
                errors.append("%s/%s: bad mode %r" % (slug, seg.get("segment"), mode))
            elif topo != mode and not override:
                errors.append("%s/%s: mode %s != topology %s (no override)"
                              % (slug, seg.get("segment"), mode, topo))
            elif override:
                n_override += 1
                if mode != (ent.get("topology") or "").lower():
                    errors.append("%s/%s: override mode %s != species topology %s"
                                  % (slug, seg.get("segment"), mode, ent.get("topology")))
                modes[mode] += 1
            else:
                modes[mode] += 1
        panel = ent.get("panel")
        if panel:
            n_panel += 1
            referenced.add(panel)
            p = root / panel
            if not p.exists():
                errors.append("missing panel: %s" % panel)
            elif p.stat().st_size < MIN_BYTES:
                errors.append("too small panel: %s" % panel)

    catalog = root / "catalog.tsv"
    n_cat = 0
    if catalog.exists():
        with catalog.open(encoding="utf-8", errors="replace", newline="") as fh:
            n_cat = sum(1 for _ in csv.DictReader(fh, delimiter="\t"))
        if n_cat != n_seg:
            errors.append("catalog rows %d != manifest segments %d" % (n_cat, n_seg))
    else:
        errors.append("missing catalog.tsv")

    all_svg = {str(p.relative_to(root)).replace("\\", "/")
               for p in (root / "svg").rglob("*.svg")} if (root / "svg").exists() else set()
    orphans = sorted(all_svg - referenced)

    print("species: %d" % len(species))
    print("segments: %d (circular %d / linear %d)" % (n_seg, modes["circular"], modes["linear"]))
    print("panels: %d; topology overrides: %d" % (n_panel, n_override))
    print("catalog rows: %d" % n_cat)
    print("svg files on disk: %d; unreferenced: %d" % (len(all_svg), len(orphans)))
    if orphans:
        for rel in orphans[:20]:
            print("  orphan: %s" % rel)
    if errors:
        print("ERRORS: %d" % len(errors))
        for e in errors[:50]:
            print("  - %s" % e)
        return 1
    if orphans and not args.allow_orphans:
        print("ERROR: unreferenced SVG files (use --allow-orphans to ignore)")
        return 1
    print("OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
