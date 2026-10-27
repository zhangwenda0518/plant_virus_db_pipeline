# -*- coding: utf-8 -*-
"""从 20.coverage_audit/out/ 重算 COVERAGE_REPORT.md 里的两张表（科级 + Top25）。"""
from __future__ import annotations

import collections
import csv

MATRIX = "20.coverage_audit/out/coverage_matrix.tsv"
GAP = "20.coverage_audit/out/gap_priority.tsv"

FAMILIES = [
    "Geminiviridae", "Potyviridae", "Betaflexiviridae", "Secoviridae",
    "Tolecusatellitidae", "Rhabdoviridae", "Solemoviridae", "Tombusviridae",
    "Caulimoviridae", "Partitiviridae", "Alphasatellitidae", "Closteroviridae",
    "Alphaflexiviridae", "Virgaviridae",
]

# 列名 -> 判定方式（bool 列直接看真值，计数列看 >0）
BOOL_COLS = ("has_vector", "has_dpv", "has_photo", "has_symptom")
COUNT_COLS = ("primers_count", "structure_proteins", "n_papers")


def yes(row: dict, col: str) -> bool:
    if col in COUNT_COLS:
        try:
            return int(float(row.get(col) or 0)) > 0
        except ValueError:
            return False
    return str(row.get(col, "")).strip() in ("1", "True", "true")


def main() -> None:
    rows = list(csv.DictReader(open(MATRIX, encoding="utf-8"), delimiter="\t"))
    fam: dict[str, list[dict]] = collections.defaultdict(list)
    for r in rows:
        fam[(r.get("family") or "").strip() or "Unassigned"].append(r)

    def pct(rs: list[dict], col: str) -> str:
        return f"{round(100 * sum(1 for r in rs if yes(r, col)) / len(rs))}%"

    print("| Family | Species | Vector | Primer | Structure | DPV | Literature | Photo |")
    print("|---|---:|---:|---:|---:|---:|---:|---:|")
    for f in FAMILIES + ["Unassigned"]:
        rs = fam.get(f) or []
        if not rs:
            print(f"| {f} | 0 | - | - | - | - | - | - |")
            continue
        cells = [pct(rs, c) for c in
                 ("has_vector", "primers_count", "structure_proteins", "has_dpv", "n_papers", "has_photo")]
        print(f"| {f} | {len(rs)} | " + " | ".join(cells) + " |")

    print()
    gaps = list(csv.DictReader(open(GAP, encoding="utf-8"), delimiter="\t"))
    gaps.sort(key=lambda r: -float(r.get("priority_score") or 0))
    print("| Species | Full seqs | Hosts | Vector | Primers | Structures | DPV | Papers | Missing dims |")
    print("|---|---:|---:|:--:|---:|---:|:--:|---:|---:|")
    for r in gaps[:25]:
        print("| {s} | {full} | {host} | {vec} | {pri} | {st} | {dpv} | {lit} | {miss} |".format(
            s=r["ictv_name"], full=r["n_full"], host=r["n_hosts_metadata"],
            vec=r["has_vector"], pri=r["primers_count"], st=r["structure_proteins"],
            dpv=r["has_dpv"], lit=r["n_papers"], miss=r["missing_dims"]))


if __name__ == "__main__":
    main()
