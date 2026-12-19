#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
src/tools/coverage_audit/supplement/fix_host_range_schema.py

把列名错位的 virus_host_range.tsv 转成正确 schema：
  species    family    host_count    host_list

当前文件真实结构（2026-10-25 实测）：
  Species, Family, <host_count>, <host_list>, <host_list>

输出：
  out/supplement/virus_host_range.fixed.tsv
  out/supplement/host_range_schema_report.json
"""
from __future__ import annotations

import csv
import json
import re
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2].parent.parent
SRC = ROOT / "data" / "site" / "host_analysis" / "virus_host_range.tsv"
OUT = ROOT / "src/tools/coverage_audit" / "out" / "supplement"
OUT.mkdir(parents=True, exist_ok=True)


def split_hosts(s: str) -> list[str]:
    return [x.strip() for x in re.split(r"[,;；]", s or "") if x.strip()]


def main():
    with open(SRC, encoding="utf-8", errors="replace", newline="") as fh:
        rows = list(csv.reader(fh, delimiter="\t"))
    if not rows:
        raise SystemExit("empty source")
    header = rows[0]
    data = [r for r in rows[1:] if r]

    fixed = []
    mismatches = []
    for r in data:
        # pad
        r = r + [""] * (5 - len(r))
        species, family, count_s, list_a, list_b = r[:5]
        try:
            count = int(float(count_s))
        except ValueError:
            count = 0
        hosts = split_hosts(list_a) or split_hosts(list_b)
        if count != len(hosts):
            mismatches.append({
                "species": species, "declared": count_s,
                "parsed": len(hosts), "host_list": list_a[:200],
            })
        fixed.append({
            "species": species,
            "family": family,
            "host_count": len(hosts) if hosts else count,
            "host_list": "; ".join(hosts),
        })

    out_path = OUT / "virus_host_range.fixed.tsv"
    with open(out_path, "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=["species", "family", "host_count", "host_list"],
                           delimiter="\t")
        w.writeheader()
        w.writerows(fixed)

    report = {
        "source": str(SRC.relative_to(ROOT)),
        "source_header": header,
        "rows": len(fixed),
        "mismatch_count": len(mismatches),
        "mismatch_examples": mismatches[:50],
        "host_count_distribution": dict(Counter(
            "0" if x["host_count"] == 0 else "1" if x["host_count"] == 1
            else "2-5" if x["host_count"] <= 5 else "6-20" if x["host_count"] <= 20
            else "20+" for x in fixed)),
    }
    (OUT / "host_range_schema_report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[write] {out_path} ({len(fixed)} rows)")
    print(f"[mismatch] {len(mismatches)} rows where declared != parsed")
    print(json.dumps(report["host_count_distribution"], ensure_ascii=False))


if __name__ == "__main__":
    main()
