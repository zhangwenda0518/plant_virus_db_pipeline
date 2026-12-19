#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""scripts/add_af3_library.py

Register AF Server (AlphaFold3) models that were downloaded as *_fold.zip into
the merged structure index.

The browser download library keeps the archive for each job; the model file
inside is named `fold_<genome>_<n>_prot_<acc>_<n>_model_0.cif`. Models are
staged as `structures_af3_afserver/<genome>_prot_<acc>_1.cif` so the same
genome-prefix rule as the rest of the index applies.

    python3 scripts/add_af3_library.py --dry
    python3 scripts/add_af3_library.py --apply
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
DIR = MOD / "structures_af3_afserver"
INDEX = MOD / "webapp" / "data" / "structures_index_merged.json"
REF_CDS = ROOT / "src/db_builder/orf_annotation" / "static_data" / "reference_cds.tsv"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    args = ap.parse_args()
    if not DIR.is_dir():
        print("no structures_af3_afserver directory")
        return 0

    meta = {}
    with open(REF_CDS, encoding="utf-8", errors="ignore", newline="") as f:
        for r in csv.DictReader(f, delimiter="\t"):
            pid = (r.get("protein_id") or "").strip()
            if pid:
                meta[pid.upper()] = {"species": (r.get("species") or "").strip(),
                                     "family": (r.get("family") or "").strip()}

    doc = json.loads(INDEX.read_text(encoding="utf-8"))
    by_species = {sp["name"]: sp for sp in doc["species"]}
    prefix_sp = {}
    for sp in doc["species"]:
        for pr in sp.get("proteins") or []:
            head = (pr.get("fas") or "").split("_prot_")[0]
            if head:
                prefix_sp.setdefault(head.split(".")[0], sp["name"])
    have = {(sp["name"], (p.get("acc") or "").strip())
            for sp in doc["species"] for p in sp.get("proteins") or []}

    added = present = no_sp = 0
    for p in sorted(DIR.glob("*.cif")):
        m = re.match(r"(.+)_prot_(.+)_1$", p.stem)
        if not m:
            continue
        genome, pid = m.group(1), m.group(2).upper()
        info = meta.get(pid, {})
        sp = by_species.get(info.get("species", ""))
        if sp is None:
            sp = by_species.get(prefix_sp.get(genome.split(".")[0], ""))
        if sp is None and info.get("species"):
            sp = {"name": info["species"], "family": info.get("family", ""),
                  "abbrev": "", "proteins": [], "count": 0}
            doc["species"].append(sp)
            by_species[info["species"]] = sp
        if sp is None:
            no_sp += 1
            continue
        if (sp["name"], pid) in have:
            present += 1
            continue
        sp.setdefault("proteins", []).append({
            "fas": p.stem, "acc": pid, "product": "",
            "url": f"../structures_af3_afserver/{p.name}", "fmt": "cif",
            "src": "AF3", "srcs": ["AF3"], "plen": None, "plddt": None})
        have.add((sp["name"], pid))
        added += 1

    total = 0
    for sp in doc["species"]:
        sp["count"] = len(sp.get("proteins") or [])
        total += sp["count"]
    doc["count_proteins"] = total
    doc["updated"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    print(f"af3 models {len(list(DIR.glob('*.cif')))} · added {added} · already present "
          f"{present} · no species {no_sp} · count_proteins {total:,}")
    if not args.apply:
        print("dry run: nothing written")
        return 0
    tmp = INDEX.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(doc, ensure_ascii=False, separators=(",", ":")),
                   encoding="utf-8")
    os.replace(tmp, INDEX)
    print(f"wrote {INDEX}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
