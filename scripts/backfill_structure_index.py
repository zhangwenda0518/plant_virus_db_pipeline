#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""scripts/backfill_structure_index.py

Link structures that already exist on disk to the reference protein they cover.

The homology scan found 818 of the 1,896 long missing proteins have an
identical / near-identical model under a different genome accession. Nothing
needs folding — the index just never recorded the link. This script inserts
those records (and, with --include-new, any freshly modelled ones) into
structures_index_merged.json.

    python3 scripts/backfill_structure_index.py --dry
    python3 scripts/backfill_structure_index.py --apply
    python3 scripts/backfill_structure_index.py --apply --include-new
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import shutil
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MOD = ROOT / "src/tools/uniprot_structures"
INDEX = MOD / "webapp" / "data" / "structures_index_merged.json"
PLAN = ROOT / "data" / "site" / "homology_plan.json"
REF_CDS = ROOT / "src/db_builder/orf_annotation" / "static_data" / "reference_cds.tsv"
NEW_MODELS = MOD / "structures_homology_batch2"

DIRS = [
    ("structures_homology", ".pdb", "Modeller", "../structures_homology/"),
    ("structures_homology_batch2", ".pdb", "Modeller", "../structures_homology_batch2/"),
    ("structures_af3", ".cif", "AF3", "../structures_af3/"),
    ("structures_esmfold2", ".pdb", "ESMFold2", "../structures_esmfold2/"),
    ("structures_alphafold", ".pdb", "AFDB", "../structures_alphafold/"),
    ("structures_pdb", ".pdb", "PDB", "../structures_pdb/"),
    ("structures_selffold", ".cif", "SELF", "../structures_selffold/"),
]


def find_template(stem: str):
    for d, ext, src, prefix in DIRS:
        p = MOD / d / f"{stem}{ext}"
        if p.exists():
            return d, p, src, prefix
    return None


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--include-new", action="store_true",
                    help="also link models this run produced in structures_homology_batch2")
    args = ap.parse_args()

    plan = {r["query"]: r for r in json.loads(PLAN.read_text(encoding="utf-8"))["plan"]}

    meta = {}
    with open(REF_CDS, encoding="utf-8", errors="ignore", newline="") as f:
        for r in csv.DictReader(f, delimiter="\t"):
            pid = (r.get("protein_id") or "").strip()
            if pid:
                meta[pid] = {"genome": (r.get("genome") or "").strip(),
                             "species": (r.get("species") or "").strip(),
                             "family": (r.get("family") or "").strip(),
                             "genus": (r.get("genus") or "").strip(),
                             "type": (r.get("canonical_function") or "").strip()}

    doc = json.loads(INDEX.read_text(encoding="utf-8"))
    by_species = {sp["name"]: sp for sp in doc["species"]}
    # fallback: species of the genome accession already present in the index
    prefix_sp = {}
    for sp in doc["species"]:
        for pr in sp.get("proteins") or []:
            head = (pr.get("fas") or "").split("_prot_")[0]
            if head:
                prefix_sp.setdefault(head.split(".")[0], sp["name"])
    have = {(sp["name"], (p.get("acc") or "").strip())
            for sp in doc["species"] for p in sp.get("proteins") or []}

    added = skipped = missing_tpl = missing_sp = 0
    for pid, row in sorted(plan.items()):
        bucket = row.get("bucket")
        if bucket != "reuse_existing" and not (args.include_new and bucket == "homology_model"):
            continue
        m = meta.get(pid)
        if not m or not m["species"]:
            missing_sp += 1
            continue
        sp = by_species.get(m["species"])
        if sp is None:
            sp = by_species.get(prefix_sp.get(m["genome"].split(".")[0], ""))
        if sp is None and m["species"]:
            sp = {"name": m["species"], "family": m.get("family", ""),
                  "abbrev": "", "proteins": [], "count": 0}
            doc["species"].append(sp)
            by_species[m["species"]] = sp
        if sp is None:
            missing_sp += 1
            continue
        if (sp["name"], pid) in have:
            skipped += 1
            continue
        hit = find_template(row.get("template") or "")
        if not hit:
            missing_tpl += 1
            continue
        _, path, src, prefix = hit
        fas = f'{m["genome"]}_prot_{pid}_1'
        rec = {"fas": fas, "acc": pid, "product": m["type"],
               "url": prefix + path.name, "fmt": path.suffix.lstrip("."),
               "src": src, "srcs": [src], "plen": None, "plddt": None}
        sp.setdefault("proteins", []).append(rec)
        have.add((sp["name"], pid))
        added += 1

    total = 0
    for sp in doc["species"]:
        sp["count"] = len(sp.get("proteins") or [])
        total += sp["count"]
    doc["count_proteins"] = total
    doc["updated"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    print(f"linked {added} · already present {skipped} · no template {missing_tpl} "
          f"· no species {missing_sp} · count_proteins {total:,}")
    if not args.apply:
        print("dry run: nothing written")
        return 0
    bak = INDEX.with_suffix(".json.bak_before_backfill")
    if not bak.exists():
        shutil.copy2(INDEX, bak)
    tmp = INDEX.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(doc, ensure_ascii=False, separators=(",", ":")),
                   encoding="utf-8")
    os.replace(tmp, INDEX)
    print(f"wrote {INDEX}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
