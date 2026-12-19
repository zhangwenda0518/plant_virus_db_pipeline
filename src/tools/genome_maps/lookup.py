#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Look up generated genome-map SVGs by virus name, slug, or accession.

Other modules should import this or read data/site/genome_maps/index.json
directly.  Paths in the manifest are relative to the genome_maps directory.

Examples
--------
python src/tools/genome_maps/lookup.py "Cucumovirus CMV"
python src/tools/genome_maps/lookup.py NC_001440
python src/tools/genome_maps/lookup.py --list "Begomovirus"
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1].parent.parent
DEFAULT_INDEX = ROOT / "data" / "site" / "genome_maps" / "index.json"


def _norm(s: str) -> str:
    s = (s or "").lower().replace("_", " ")
    s = re.sub(r"[^a-z0-9\[\]().,\s-]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def _base(s: str) -> str:
    s = _norm(s)
    for _ in range(4):
        before = s
        s = re.sub(r"\s*\[[^\]]*\]\s*$", "", s)
        s = re.sub(r"\s*\([^)]*\)\s*$", "", s)
        s = re.sub(r"\s+-\s*[a-z0-9].*$", "", s)
        s = re.sub(r"\s+(?:strain|isolate|variant)\s+.*$", "", s)
        s = s.strip(" ,;:")
        if s == before:
            break
    return s


def load(index_path: Path | str | None = None) -> dict:
    path = Path(index_path or DEFAULT_INDEX)
    return json.loads(path.read_text(encoding="utf-8"))


def find(name: str, index: dict | None = None) -> dict | None:
    """Resolve a species name / slug / virus_page slug to one manifest entry."""
    idx = index or load()
    species = idx.get("species") or {}
    q = (name or "").strip()
    if not q:
        return None
    if q in species:
        return species[q]
    nq = _norm(q)
    bq = _base(q)
    for ent in species.values():
        if nq in (_norm(ent.get("name")), _norm(ent.get("display")),
                  _norm(ent.get("virus_page") or "")):
            return ent
        if bq and bq in (_base(ent.get("name")), _base(ent.get("display"))):
            return ent
    # accession lookup
    acc = q.split(".")[0].upper()
    for ent in species.values():
        for seg in ent.get("segments", []):
            if (seg.get("accession") or "").split(".")[0].upper() == acc:
                return ent
    return None


def maps_for(name: str, index: dict | None = None) -> list[dict]:
    """Return segment entries with an `svg_abs` absolute path added."""
    idx = index or load()
    ent = find(name, idx)
    if not ent:
        return []
    base = Path(DEFAULT_INDEX).parent
    out = []
    for seg in ent.get("segments", []):
        item = dict(seg)
        item["species"] = ent.get("name")
        item["species_slug"] = ent.get("slug")
        item["svg_abs"] = str((base / seg["svg"]).resolve())
        out.append(item)
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("query", nargs="?", help="species name, slug, or accession")
    ap.add_argument("--index", default=None, help="path to index.json")
    ap.add_argument("--list", action="store_true", help="list matching species")
    args = ap.parse_args(argv)
    idx = load(args.index)
    if args.list:
        q = _norm(args.query or "")
        hits = [e for e in idx.get("species", {}).values()
                if q in _norm(e.get("name")) or q in _norm(e.get("display"))]
        for e in sorted(hits, key=lambda x: x.get("name", "")):
            print("%-52s %-4s %d segment(s)  %s"
                  % (e.get("name", "")[:52], e.get("topology", ""),
                     len(e.get("segments", [])), e.get("slug", "")))
        print("%d match(es)" % len(hits))
        return 0
    if not args.query:
        ap.print_help()
        return 2
    ent = find(args.query, idx)
    if not ent:
        print("not found: %s" % args.query, file=sys.stderr)
        return 1
    print(json.dumps(ent, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
