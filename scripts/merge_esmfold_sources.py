#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""scripts/merge_esmfold_sources.py

Record the ESMFold models in the merged structure index.

Background
----------
`src/tools/uniprot_structures/structures_esmfold2{,_batch2}/` holds 286
models folded with the free ESM Atlas API (scripts/predict_missing_esmfold.py).
The merged index only has a single `src` per protein, so those models were
invisible: 239 proteins are labelled AF3 only, 47 are missing entirely.

This script keeps one record per protein but adds a `srcs` list (the schema the
/statistics/coverage/ overview already assumes: "one record can carry several sources"):
    existing protein  -> append "ESMFold2" to srcs
    absent protein    -> new record, src=srcs=["ESMFold2"], species resolved by
                         the genome accession prefix of the protein id

    python3 scripts/merge_esmfold_sources.py --dry
    python3 scripts/merge_esmfold_sources.py --apply
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MOD = ROOT / "src/tools/uniprot_structures"
REF_CDS = ROOT / "src/db_builder/orf_annotation" / "static_data" / "reference_cds.tsv"
INDEX = MOD / "webapp" / "data" / "structures_index_merged.json"
DIRS = [("structures_esmfold2", "../structures_esmfold2/"),
        ("structures_esmfold2_batch2", "../structures_esmfold2_batch2/"),
        ("structures_esmfold2_batch3", "../structures_esmfold2_batch3/")]


def load_meta() -> dict:
    """id -> {plddt, plen} from each batch's results.tsv."""
    meta = {}
    for dirname, _ in DIRS:
        tsv = MOD / dirname / "results.tsv"
        if not tsv.exists():
            continue
        with open(tsv, encoding="utf-8", errors="ignore") as f:
            head = f.readline().rstrip("\n").split("\t")
            for line in f:
                parts = line.rstrip("\n").split("\t")
                if len(parts) < len(head):
                    continue
                row = dict(zip(head, parts))
                pid = row.get("id")
                if not pid:
                    continue
                meta[pid] = {
                    "plddt": float(row["plddt"]) if row.get("plddt") else None,
                    "plen": int(row["len"]) if row.get("len", "").isdigit() else None,
                }
    return meta


def models() -> dict:
    """protein id -> (dirname, url prefix)."""
    out = {}
    for dirname, prefix in DIRS:
        d = MOD / dirname
        if not d.is_dir():
            continue
        for f in os.listdir(d):
            if f.endswith(".pdb"):
                out[f[:-4]] = (dirname, prefix)
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--dry", action="store_true")
    args = ap.parse_args()

    doc = json.loads(INDEX.read_text(encoding="utf-8"))
    meta = load_meta()
    files = models()

    # fallback species for protein ids whose genome prefix is not in the index
    ref_species = {}
    if REF_CDS.exists():
        import csv as _csv
        with open(REF_CDS, encoding="utf-8", errors="ignore", newline="") as fh:
            for r in _csv.DictReader(fh, delimiter="	"):
                pid = (r.get("protein_id") or "").strip()
                sp = (r.get("species") or "").strip()
                if pid and sp:
                    ref_species.setdefault(pid, sp)

    by_fas = {}
    prefix_species = {}
    for sp in doc["species"]:
        for p in sp.get("proteins") or []:
            fas = p.get("fas") or ""
            by_fas[fas] = (sp, p)
            head = fas.split("_prot_")[0]
            prefix_species.setdefault(head, set()).add(sp["name"])

    added_src = added_new = unresolved = 0
    for pid, (dirname, url_prefix) in sorted(files.items()):
        m = meta.get(pid, {})
        if pid in by_fas:
            _, p = by_fas[pid]
            srcs = p.get("srcs") or ([p["src"]] if p.get("src") else [])
            if "ESMFold2" not in srcs:
                p["srcs"] = srcs + ["ESMFold2"]
                added_src += 1
            continue
        heads = prefix_species.get(pid.split("_prot_")[0]) or set()
        sp = next((s for s in doc["species"] if s["name"] in heads), None) if len(heads) == 1 else None
        if sp is None:
            acc = re.sub(r"_\d+$", "", pid.split("_prot_", 1)[1])
            fallback = ref_species.get(acc)
            if fallback:
                sp = next((s for s in doc["species"] if s["name"] == fallback), None)
                if sp is None:
                    sp = {"name": fallback, "family": "", "abbrev": "",
                          "proteins": [], "count": 0}
                    doc["species"].append(sp)
        if sp is None:
            unresolved += 1
            continue
        sp.setdefault("proteins", []).append({
            "fas": pid,
            "acc": pid.split("_prot_", 1)[1],
            "product": "",
            "url": url_prefix + pid + ".pdb",
            "fmt": "pdb",
            "src": "ESMFold2",
            "srcs": ["ESMFold2"],
            "plen": m.get("plen"),
            "plddt": m.get("plddt"),
        })
        added_new += 1
        by_fas[pid] = (sp, sp["proteins"][-1])

    # keep the bookkeeping fields consistent
    total = 0
    for sp in doc["species"]:
        sp["count"] = len(sp.get("proteins") or [])
        total += sp["count"]
    doc["count_proteins"] = total
    doc["updated"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    note = "ESMFold2 merged from structures_esmfold2{,_batch2} (%d models)" % len(files)
    if note not in doc.get("sources", []):
        doc.setdefault("sources", []).append(note)

    print(f"models {len(files)} · appended src {added_src} · new proteins {added_new} · "
          f"unresolved {unresolved} · count_proteins {total}")

    if not args.apply or args.dry:
        print("dry run: nothing written")
        return 0

    bak = INDEX.with_suffix(".json.bak_before_esmfold")
    if not bak.exists():
        shutil.copy2(INDEX, bak)
    tmp = INDEX.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(doc, ensure_ascii=False, separators=(",", ":")),
                   encoding="utf-8")
    os.replace(tmp, INDEX)
    print(f"wrote {INDEX} ({INDEX.stat().st_size} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
