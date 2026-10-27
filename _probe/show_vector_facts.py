# -*- coding: utf-8 -*-
"""打印 facts_reconciled.tsv 的 vector 事实，供人工/规则复核。"""
import csv
import sys

P = "20.coverage_audit/out/deepseek/facts_reconciled.tsv"
with open(P, encoding="utf-8", newline="") as f:
    rows = list(csv.DictReader(f, delimiter="\t"))

vec = [(i, r) for i, r in enumerate(rows, 1) if r.get("dimension") == "vector"]
print("vector facts", len(vec), "of", len(rows))
for i, r in vec:
    flag = "%s/%s" % ((r.get("species_in_quote") or "?")[:1], (r.get("value_in_quote") or "?")[:1])
    print("%3d %-9s %-13s %-3s %-6s | %-34s | %-22s | %s" % (
        i, (r.get("recon_status") or "")[:9], (r.get("fact_type") or "")[:13], flag,
        (r.get("confidence") or "")[:6], (r.get("species") or "")[:34],
        (r.get("vector_taxon") or "")[:22], (r.get("transmission_mode") or "")[:18]))
