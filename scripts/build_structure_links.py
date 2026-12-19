#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Build the protein -> 3D structure link index for the protein browser.

Input
-----
src/tools/rvpsd_structures/webapp/data/structures_best.json
    RVPSD / AlphaFold2 library, best model per protein (species -> proteins ->
    variants). 53k models over ~3.8k plant-virus species.

Output
------
src/db_builder/orf_annotation/static_data/structure_links.json
    Minimal lookup that the Flask app needs to deep-link a protein row into
    /structures3d/rvpsd.html?species=<name>[&acc=<protein accession>]:

        sp   {normalised species -> display name}
        spn  {normalised species -> number of protein models}
        acc  {protein accession -> species display name}

    Exact accession matches open that very model; everything else falls back
    to the species viewer.  Rebuild whenever the RVPSD library is regenerated.

    NOTE: the production copy of structures_best.json can be newer than the
    checkout (it is regenerated on the server).  Prefer building from the copy
    the live /structures3d/ viewer actually loads:

        scp root@39.106.101.94:/opt/plant_virus_db/plant_virus_db_pipeline/            src/tools/rvpsd_structures/webapp/data/structures_best.json /tmp/
        python scripts/build_structure_links.py --src /tmp/structures_best.json

    With the 2026-11-22 production library: 22,110 reference proteins ->
    12,473 exact models (56.4%) + 6,939 species fallback = 14,331 (64.8%).

Usage:
    python scripts/build_structure_links.py            # write the index
    python scripts/build_structure_links.py --check    # print coverage only
"""
from __future__ import annotations

import argparse
import json
import os
import re
import tempfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src/tools/rvpsd_structures" / "webapp" / "data" / "structures_best.json"
OUT = ROOT / "src/db_builder/orf_annotation" / "static_data" / "structure_links.json"
REF_TSV = ROOT / "src/db_builder/orf_annotation" / "static_data" / "reference_cds.tsv"


def norm(value: object) -> str:
    text = re.sub(r"[^a-z0-9]+", " ", str(value or "").lower())
    return re.sub(r"\s+", " ", text).strip()


def build(src: Path):
    data = json.loads(src.read_text(encoding="utf-8"))
    sp: dict[str, str] = {}
    spn: dict[str, int] = {}
    acc: dict[str, str] = {}
    for species in data.get("species") or []:
        name = (species.get("name") or "").strip()
        if not name:
            continue
        key = norm(name)
        if not key:
            continue
        sp[key] = name
        proteins = species.get("proteins") or []
        spn[key] = len(proteins)
        for protein in proteins:
            pid = (protein.get("acc") or "").strip()
            if pid:
                acc.setdefault(pid, name)
            for variant in protein.get("variants") or []:
                vid = (variant.get("acc") or "").strip()
                if vid:
                    acc.setdefault(vid, name)
    try:
        source_label = str(src.relative_to(ROOT)).replace("\\", "/")
    except ValueError:
        source_label = src.name
    payload = {
        "generated_at": datetime.now(timezone.utc).replace(microsecond=0)
        .isoformat().replace("+00:00", "Z"),
        "source": source_label,
        "viewer": "/structures3d/rvpsd.html",
        "n_species": len(sp),
        "n_acc": len(acc),
        "sp": sp,
        "spn": spn,
        "acc": acc,
    }
    return payload


def coverage(payload: dict) -> str:
    import csv

    if not REF_TSV.is_file():
        return "reference_cds.tsv not found; coverage skipped"
    rows = list(csv.DictReader(open(REF_TSV, encoding="utf-8"), delimiter="\t"))
    sp = payload["sp"]
    acc = payload["acc"]
    exact = sum(1 for r in rows if (r.get("protein_id") or "").strip() in acc)
    by_sp = sum(1 for r in rows if norm(r.get("species")) in sp)
    either = sum(1 for r in rows
                 if (r.get("protein_id") or "").strip() in acc
                 or norm(r.get("species")) in sp)
    return ("reference proteins %d · exact model %d (%.1f%%) · "
            "species fallback %d (%.1f%%) · any link %d (%.1f%%)"
            % (len(rows), exact, 100.0 * exact / max(1, len(rows)),
               by_sp, 100.0 * by_sp / max(1, len(rows)),
               either, 100.0 * either / max(1, len(rows))))


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--src", default=str(SRC))
    parser.add_argument("--out", default=str(OUT))
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args(argv)

    src = Path(args.src)
    if not src.is_file():
        raise SystemExit("structure library not found: %s" % src)
    payload = build(src)
    print("%d species · %d accessions" % (payload["n_species"], payload["n_acc"]))
    print(coverage(payload))
    if args.check:
        return 0

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    fd, tmp = tempfile.mkstemp(dir=str(out.parent), prefix=out.name + ".", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
            fh.write("\n")
        os.replace(tmp, out)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    print("wrote %s (%.1f MB)" % (out, out.stat().st_size / 1024 / 1024))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
