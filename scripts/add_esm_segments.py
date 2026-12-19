#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""scripts/add_esm_segments.py

Register ESM predictions that were folded as **domains of polyproteins**.

The `esm_results` library split long polyproteins at domain boundaries, folded
each segment separately and named the output

    <genome>_prot_<acc>_<idx>_seg<N>_<label>_<start>-<end>.pdb

For a 3,000 aa potyvirus polyprotein this yields 11 segments that tile the
whole chain, so the parent protein does have a structural model — it is just
distributed over several files instead of a single full-chain PDB.

This script writes one index record per parent protein carrying:
    model_kind      "esm-segmented"
    segments        [{seg,label,start,end,file,url}, ...]
    segment_count   number of segment files
    covered_residues / coverage_frac  how much of the chain is tiled

`url` points at the largest segment so the 3D viewer opens something real.

    python3 scripts/add_esm_segments.py --dry
    python3 scripts/add_esm_segments.py --apply
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import re
import shutil
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MOD = ROOT / "src/tools/uniprot_structures"
DIR = MOD / "structures_esm_segments"
INDEX = MOD / "webapp" / "data" / "structures_index_merged.json"
MANIFEST = ROOT / "scripts" / "esm_segments_manifest.json"
REF_CDS = ROOT / "src/db_builder/orf_annotation" / "static_data" / "reference_cds.tsv"
PLAN = ROOT / "data" / "site" / "homology_plan.json"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    args = ap.parse_args()
    if not MANIFEST.exists():
        print("no esm_segments_manifest.json")
        return 0

    man = json.loads(MANIFEST.read_text(encoding="utf-8"))
    # proteins already queued for full-chain Modeller models are left to that run:
    # a segmented ESM record would mark them covered and the better model would
    # never be linked. If Modeller fails they stay missing and are picked up on
    # the next run of this script.
    homology = set()
    if PLAN.exists():
        for r in json.loads(PLAN.read_text(encoding="utf-8")).get("plan", []):
            if r.get("bucket") == "homology_model":
                homology.add((r.get("query") or "").upper())
    meta = {}
    with open(REF_CDS, encoding="utf-8", errors="ignore", newline="") as f:
        for r in csv.DictReader(f, delimiter="\t"):
            pid = (r.get("protein_id") or "").strip().upper()
            if pid:
                meta[pid] = {"species": (r.get("species") or "").strip(),
                             "family": (r.get("family") or "").strip()}

    doc = json.loads(INDEX.read_text(encoding="utf-8"))
    by_species = {sp["name"]: sp for sp in doc["species"]}
    prefix_sp = {}
    for sp in doc["species"]:
        for pr in sp.get("proteins") or []:
            head = (pr.get("fas") or "").split("_prot_")[0]
            if head:
                prefix_sp.setdefault(head.split(".")[0], sp["name"])
    have = {re.sub(r"_\d+$", "", (p.get("acc") or "").strip().upper())
            for sp in doc["species"] for p in sp.get("proteins") or []}

    added = present = no_sp = no_file = deferred = 0
    for acc, row in sorted(man.items()):
        up = acc.upper()
        if up in have:
            present += 1
            continue
        if up in homology:
            deferred += 1
            continue
        info = meta.get(up, {})
        sp = by_species.get(info.get("species", ""))
        if sp is None:
            sp = by_species.get(prefix_sp.get(row["genome"].split(".")[0], ""))
        if sp is None and info.get("species"):
            sp = {"name": info["species"], "family": info.get("family", ""),
                  "abbrev": "", "proteins": [], "count": 0}
            doc["species"].append(sp)
            by_species[info["species"]] = sp
        if sp is None:
            no_sp += 1
            continue
        segs = [s for s in row["segments"] if (DIR / s["file"]).exists()]
        if not segs:
            no_file += 1
            continue
        main_seg = max(segs, key=lambda s: s["end"] - s["start"])
        sp.setdefault("proteins", []).append({
            "fas": f'{row["genome"]}_prot_{acc}_1', "acc": acc, "product": "",
            "url": f'../structures_esm_segments/{main_seg["file"]}', "fmt": "pdb",
            "src": "ESMFold2", "srcs": ["ESMFold2"], "plen": row["plen"],
            "plddt": None, "model_kind": "esm-segmented",
            "segment_count": len(segs), "covered_residues": row["covered_residues"],
            "coverage_frac": row["coverage_frac"],
            "segments": [{"seg": s["seg"], "label": s["label"], "start": s["start"],
                          "end": s["end"], "url": f'../structures_esm_segments/{s["file"]}'}
                         for s in segs]})
        have.add(up)
        added += 1

    total = 0
    for sp in doc["species"]:
        sp["count"] = len(sp.get("proteins") or [])
        total += sp["count"]
    doc["count_proteins"] = total
    doc["updated"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    print(f"segment parents {len(man)} · added {added} · already present {present} "
          f"· no species {no_sp} · missing files {no_file} · deferred to Modeller {deferred} "
          f"· count_proteins {total:,}")
    if not args.apply:
        print("dry run: nothing written")
        return 0
    bak = INDEX.with_suffix(".json.bak_before_segments")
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
