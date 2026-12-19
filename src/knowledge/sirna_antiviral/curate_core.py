#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Curated core set + a deterministic audit sample for manual verification.

The full edge table (data/sirna_virus_edges.tsv) is deliberately permissive: it
records every virus found in a siRNA/RNAi paper, at the paper's evidence tier.
This script narrows it to rows where the *same sentence* that names the virus
also carries an siRNA/RNAi modality or an effect on virus accumulation, i.e.
rows a curator can check without opening the paper.

Output:
    out/sirna_core_edges.tsv   curated edges (sentence-level evidence, high conf.)
    out/core_by_virus.tsv      per-virus counts inside the curated set
    out/audit_sample.tsv       deterministic sample with automatic checks for
                               manual spot-checking
    out/summary_core.json      counts + selection rules (machine readable)
"""
from __future__ import annotations

import csv
import json
import os
import random
import re
import sys
from collections import Counter, defaultdict
from datetime import datetime, timezone

MODULE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(MODULE, "data")
OUT = os.path.join(MODULE, "out")
EDGES = os.path.join(DATA, "sirna_virus_edges.tsv")

SIRNA_RX = re.compile(
    r"\bsiRNA|small interfering|vsiRNA|hpRNA|hairpin|amiRNA|artificial microRNA|"
    r"dsRNA|double[- ]stranded RNA|RNAi|RNA interference|RNA silenc|silencing suppress|"
    r"gene silenc|post-?transcriptional|PTGS|VIGS|RSS|"
    r"SIGS|spray[- ]induced|tasirna|syn-tasiRNA", re.I)
EFFECT_RX = re.compile(
    r"resist|toleran|protect|reduc|attenuat|decreas|suppress|silenc|interfer|"
    r"no detect|undetect|abolish|impair|inhibit|block", re.I)
KEEP_TIERS = {"experimental_intervention", "mechanistic", "profiling"}


def main() -> int:
    if not os.path.exists(EDGES):
        print(f"missing {EDGES}; run build_edges.py first", file=sys.stderr)
        return 2
    rows = list(csv.DictReader(open(EDGES, encoding="utf-8"), delimiter="\t"))
    core = []
    for r in rows:
        if r["evidence_scope"] != "sentence":
            continue
        if r["evidence_tier"] not in KEEP_TIERS:
            continue
        if r["confidence"] != "high":
            continue
        core.append(r)

    def write_tsv(path, rows_, fields):
        with open(path, "w", encoding="utf-8", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=fields, delimiter="\t",
                               extrasaction="ignore")
            w.writeheader()
            for r in rows_:
                w.writerow(r)

    core_fields = ["edge_id", "pmid", "doi", "year", "journal", "virus_species",
                   "virus_common", "virus_abbrev", "virus_family", "virus_genus",
                   "host", "axis", "siRNA_modality", "pathway_genes",
                   "vsr_proteins", "effect", "evidence_tier", "matched_name",
                   "evidence_quote"]
    write_tsv(os.path.join(OUT, "sirna_core_edges.tsv"), core, core_fields)

    by_virus = defaultdict(lambda: {"n": 0, "common": "", "family": "",
                                    "axes": Counter(), "tiers": Counter(),
                                    "hosts": set(), "modalities": Counter()})
    for r in core:
        v = by_virus[r["virus_species"]]
        v["n"] += 1
        v["common"] = v["common"] or r["virus_common"]
        v["family"] = v["family"] or r["virus_family"]
        v["axes"][r["axis"]] += 1
        v["tiers"][r["evidence_tier"]] += 1
        v["hosts"].update(h for h in r["host"].split(";") if h and h != "unspecified")
        for m in r["siRNA_modality"].split(";"):
            if m:
                v["modalities"][m] += 1
    roll = []
    for sp, v in sorted(by_virus.items(), key=lambda kv: -kv[1]["n"]):
        roll.append({
            "virus_species": sp,
            "virus_common": v["common"],
            "virus_family": v["family"],
            "n_core_edges": v["n"],
            "n_distinct_pmids": len({r["pmid"] for r in core if r["virus_species"] == sp}),
            "top_axis": v["axes"].most_common(1)[0][0],
            "n_experimental": v["tiers"].get("experimental_intervention", 0),
            "n_mechanistic": v["tiers"].get("mechanistic", 0),
            "modalities": ";".join(m for m, _ in v["modalities"].most_common()),
            "hosts": ";".join(sorted(v["hosts"])),
        })
    write_tsv(os.path.join(OUT, "core_by_virus.tsv"), roll,
              list(roll[0].keys()) if roll else [])

    random.seed(42)
    sample = random.sample(core, min(40, len(core)))
    audit = []
    for r in sample:
        q = r["evidence_quote"]
        audit.append({
            **{k: r[k] for k in ("edge_id", "pmid", "year", "virus_common",
                                 "virus_species", "host", "axis",
                                 "siRNA_modality", "effect", "evidence_tier")},
            "quote_has_sirna_term": "yes" if SIRNA_RX.search(q) else "no",
            "quote_has_effect_term": "yes" if EFFECT_RX.search(q) else "no",
            "quote_len": len(q),
            "manual_verdict": "",
            "manual_note": "",
            "evidence_quote": q,
        })
    write_tsv(os.path.join(OUT, "audit_sample.tsv"), audit,
              list(audit[0].keys()) if audit else [])

    summary = {
        "generated_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "source_edges": os.path.relpath(EDGES, MODULE),
        "total_edges": len(rows),
        "core_edges": len(core),
        "core_distinct_papers": len({r["pmid"] or r["doi"] for r in core}),
        "core_distinct_viruses": len(by_virus),
        "selection_rules": {
            "evidence_scope": "sentence (quote names the virus and carries an RNAi/silencing term)",
            "evidence_tier": sorted(KEEP_TIERS),
            "confidence": "high (virus full/common name matched, not abbreviation-only)",
        },
        "core_by_axis": dict(Counter(r["axis"] for r in core)),
        "core_by_tier": dict(Counter(r["evidence_tier"] for r in core)),
        "audit_sample_size": len(audit),
        "audit_auto_checks": {
            "quote_has_sirna_term": sum(1 for a in audit if a["quote_has_sirna_term"] == "yes"),
            "quote_has_effect_term": sum(1 for a in audit if a["quote_has_effect_term"] == "yes"),
        },
    }
    with open(os.path.join(OUT, "summary_core.json"), "w", encoding="utf-8") as fh:
        json.dump(summary, fh, ensure_ascii=False, indent=2)
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
