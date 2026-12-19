#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""scripts/build_protein_accounting.py

Reconcile the protein counts that keep looking inconsistent:

    29,059  full-layer proteins          (Plant_Virus_proteins.faa)
    22,110  reference CDS                (src/db_builder/orf_annotation reference_cds.tsv)
    ~19,970 reference proteins with >=1 structure
    53,240  structure records            (structures_index_merged.json)
    ~31,485 of those sit outside the reference protein IDs (UniProt universe)

The join key is the protein accession: reference rows carry `protein_id`
(YP_/NP_...), structure rows carry `acc` with a trailing segment suffix
(`_5`), which is stripped before matching.

    PVDB_STRUCT_INDEX=... python3 scripts/build_protein_accounting.py
"""
from __future__ import annotations

import csv
import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
D = ROOT / "data" / "site"
OUT = D / "protein_accounting.json"

REF_CDS = ROOT / "src/db_builder/orf_annotation" / "static_data" / "reference_cds.tsv"
STRUCT = Path(os.environ.get(
    "PVDB_STRUCT_INDEX",
    ROOT / "src/tools/uniprot_structures" / "webapp" / "data" /
    "structures_index_merged.json"))
FAA = D / "Plant_Virus_proteins.faa"


def _faa_count(path: Path) -> int:
    with open(path, "rb") as f:
        return sum(1 for ln in f if ln[:1] == b">")


def main() -> int:
    full = _faa_count(FAA) if FAA.exists() else 0

    ref_ids = set()
    cds = 0
    no_pid = 0
    genomes = set()
    if REF_CDS.exists():
        with open(REF_CDS, encoding="utf-8", errors="ignore", newline="") as f:
            for r in csv.DictReader(f, delimiter="\t"):
                cds += 1
                g = (r.get("genome") or "").strip()
                if g:
                    genomes.add(g)
                pid = (r.get("protein_id") or "").strip()
                if pid:
                    ref_ids.add(pid)
                else:
                    no_pid += 1

    struct_total = 0
    matched_records = 0
    covered = set()
    if STRUCT.exists():
        doc = json.loads(STRUCT.read_text(encoding="utf-8"))
        for sp in doc.get("species", []):
            for p in sp.get("proteins") or []:
                struct_total += 1
                pid = re.sub(r"_\d+$", "", (p.get("acc") or "").strip())
                if pid and pid in ref_ids:
                    matched_records += 1
                    covered.add(pid)

    # reference records vs ORF genomes: overlap, ref-only, orf-only
    ref_acc = set()
    ref_info = D / "Plant_Virus_Ref.Info.tsv"
    if ref_info.exists():
        with open(ref_info, encoding="utf-8", errors="ignore", newline="") as f:
            for r in csv.DictReader(f, delimiter="\t"):
                a = re.sub(r"\.\d+$", "", (r.get("Accession") or "").strip())
                if a:
                    ref_acc.add(a)
    gen_base = {re.sub(r"\.\d+$", "", g) for g in genomes}
    ref_with_cds = ref_acc & gen_base
    ref_without_cds = ref_acc - gen_base
    orf_only = gen_base - ref_acc

    payload = {
        "generated": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "full_proteins": full,
        "reference_records": len(ref_acc),
        "reference_with_cds": len(ref_with_cds),
        "reference_without_cds": len(ref_without_cds),
        "orf_genomes_outside_ref": len(orf_only),
        "reference_genomes": len(genomes),
        "reference_cds": cds,
        "reference_cds_without_pid": no_pid,
        "reference_without_model": len(ref_ids) - len(covered),
        "reference_distinct_ids": len(ref_ids),
        "reference_with_model": len(covered),
        "reference_model_records": matched_records,
        "structure_records_total": struct_total,
        "structure_records_unmatched": struct_total - matched_records,
        "sources": {
            "full": "data/site/Plant_Virus_proteins.faa",
            "reference": "src/db_builder/orf_annotation/static_data/reference_cds.tsv",
            "structures": str(STRUCT.relative_to(ROOT)) if STRUCT.is_absolute() else str(STRUCT),
        },
        "note": ("Join key = protein accession, trailing segment suffix stripped. "
                 "Structure rows outside the reference IDs belong to the UniProt/EMBL "
                 "universe, so the two totals are not subtractable."),
    }
    tmp = OUT.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, OUT)
    print(f"wrote {OUT} · genomes {len(genomes):,} · cds {cds:,} (no pid {no_pid}) "
          f"· proteins {len(ref_ids):,} · with model {len(covered):,} "
          f"· struct {struct_total:,} (matched {matched_records:,})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
