# -*- coding: utf-8 -*-
"""Recompute fact_type for the P2 batch from local TSVs (no network, no search).

Rules (per coordinator):
  1) fact_type derived from dimension: host->host_taxon, vector->transmission/
     vector_taxon, detection->assay, genotype->genotype, management->management.
  2) a management-labelled row whose value/quote mentions accession/isolate/
     segment/strain/genotype/lineage/AJ<digits>/NC_/... is actually a genotype
     fact: set fact_type=genotype and dimension=genotype.
"""
import csv
import json
import re
import shutil
from collections import Counter
from pathlib import Path

BASE = Path(__file__).resolve().parent
GENO_RE = re.compile(
    r"accession|isolate|segment|strain|genotype|lineage|AJ[0-9]|NC_|MW_|MN_|"
    r"KX_|KY_|MT_|OL_|OK_|PP_", re.I)


def load(name):
    p = BASE / name
    if not p.exists():
        return [], []
    with open(p, encoding="utf-8", errors="replace", newline="") as fh:
        rd = csv.DictReader(fh, delimiter="\t")
        return list(rd), list(rd.fieldnames or [])


def save(name, rows, cols):
    with open(BASE / name, "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=cols, delimiter="\t", extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)


def map_fact_type(r):
    dim = r.get("dimension", "")
    if dim == "host":
        return "host_taxon"
    if dim == "vector":
        return "transmission" if (r.get("transmission_mode") or "").strip() else "vector_taxon"
    if dim == "detection":
        return "assay"
    if dim == "genotype":
        return "genotype"
    return "management"


def reclassify(rows):
    changed = 0
    for r in rows:
        old_ft = r.get("fact_type", "")
        ft = map_fact_type(r)
        if ft == "management":
            blob = f'{r.get("value", "")} {r.get("quote", "")}'
            if GENO_RE.search(blob):
                ft = "genotype"
                r["dimension"] = "genotype"
        if old_ft == "management" and ft != "management":
            changed += 1
        r["fact_type"] = ft
    return changed


def main():
    assert_rows, assert_cols = load("extracted_assertions.tsv")
    rej_rows, rej_cols = load("extracted_rejected.tsv")
    facts_rows, facts_cols = load("facts_structured.tsv")

    for name in ("extracted_assertions.tsv", "extracted_rejected.tsv",
                 "facts_structured.tsv", "needs_review.tsv", "run_summary.json"):
        src = BASE / name
        bak = BASE / (name + ".bak_pre_facttype_fix")
        if src.exists() and not bak.exists():
            shutil.copy2(src, bak)

    flips_a = reclassify(assert_rows)
    flips_r = reclassify(rej_rows)
    flips_f = reclassify(facts_rows)

    save("extracted_assertions.tsv", assert_rows, assert_cols)
    save("extracted_rejected.tsv", rej_rows, rej_cols)
    save("facts_structured.tsv", facts_rows, facts_cols)

    need = [r for r in assert_rows if r.get("review_status") == "need_review"]
    save("needs_review.tsv", need, assert_cols)

    summary_path = BASE / "run_summary.json"
    summary = json.loads(summary_path.read_text(encoding="utf-8"))
    by_dim = Counter(r.get("dimension", "") for r in assert_rows)
    by_ft = Counter(r.get("fact_type", "") for r in assert_rows)
    facts_ft = Counter(r.get("fact_type", "") for r in facts_rows)
    summary["extraction"] = {
        "assertions": len(assert_rows),
        "rejected": len(rej_rows),
        "auto_ok": sum(1 for r in assert_rows if r.get("review_status") == "auto_ok"),
        "need_review": len(need),
        "by_dimension": dict(sorted(by_dim.items())),
        "by_fact_type": dict(sorted(by_ft.items())),
        "facts_structured": len(facts_rows),
        "facts_by_fact_type": dict(sorted(facts_ft.items())),
    }
    summary["reclassification"] = {
        "rule": ("fact_type from dimension; management rows whose value/quote match "
                 "accession|isolate|segment|strain|genotype|lineage|AJ<digits>|"
                 "NC_/MW_/MN_/KX_/KY_/MT_/OL_/OK_/PP_ -> genotype"),
        "assertions_management_to_genotype": flips_a,
        "rejected_management_to_genotype": flips_r,
        "facts_management_to_genotype": flips_f,
    }
    summary_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2),
                            encoding="utf-8")

    print("assertions", len(assert_rows), "by_dim", dict(by_dim), "by_ft", dict(by_ft))
    print("rejected", len(rej_rows), "flips", flips_r)
    print("facts", len(facts_rows), "by_ft", dict(facts_ft), "flips", flips_f)
    print("needs_review", len(need))
    print("management assertions:",
          [r["species"] for r in assert_rows if r.get("dimension") == "management"])


if __name__ == "__main__":
    main()
