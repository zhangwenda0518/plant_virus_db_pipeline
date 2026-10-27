# -*- coding: utf-8 -*-
"""把"非植物病毒"剔除出物种主分母（2026-10-27 用户决策）。

依据：analysis/audit_20261027/nonplant_review.tsv 的 verdict=exclude 行（人工+规则复核，
71 条：动物/人畜共患、真菌/卵菌/藻类/线虫携带者、昆虫特异性、苔藓/软体/噬菌体）。
**不机械按 host_domain=unknown 剔除** —— 那 137 条里多数是带植物名的植物病毒
（Alphaendornavirus vitis 葡萄、Alphanucleorhabdovirus oryzae 水稻、
Begomovirus cucurbitamaximae 葫芦科…），剔除会丢真数据。

动作：
  1. docs/data/nonplant_species.tsv            权威剔除清单（产品/审计共用）
  2. docs/data/species_crosswalk.tsv           删掉这些行（5,177 -> 5,106），其余列与行序不动
  3. docs/data/species_crosswalk_excluded.tsv  被删行原样留档（可逆）
两份被改文件都写 .bak_before_scope。
"""
from __future__ import annotations

import csv
import pathlib
import shutil
import sys

ROOT = pathlib.Path(".")
REVIEW = ROOT / "analysis/audit_20261027/nonplant_review.tsv"
CANON = ROOT / "docs/data/nonplant_species.tsv"
CW = ROOT / "docs/data/species_crosswalk.tsv"
EXC = ROOT / "docs/data/species_crosswalk_excluded.tsv"


def read_tsv(p: pathlib.Path):
    with p.open(encoding="utf-8", newline="") as f:
        r = csv.DictReader(f, delimiter="\t")
        return list(r.fieldnames or []), list(r)


def write_tsv(p: pathlib.Path, cols, rows):
    with p.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols, delimiter="\t",
                           extrasaction="ignore", lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


def main() -> int:
    _rc, review = read_tsv(REVIEW)
    drop = [r for r in review if r["verdict"] == "exclude"]
    names = {r["ictv_name"] for r in drop}
    print(f"剔除清单 {len(drop)} 条（review verdict=exclude）")

    if not CANON.exists():
        write_tsv(CANON, ["ictv_name", "family", "host_domain", "reason"],
                  [{"ictv_name": r["ictv_name"], "family": r["family"],
                    "host_domain": r["host_domain"],
                    "reason": r["reason"]} for r in drop])
        print(f"[write] {CANON}")
    else:
        print(f"[skip] {CANON} 已存在")

    cols, rows = read_tsv(CW)
    n_before = len(rows)
    keep, gone = [], []
    for r in rows:
        key = (r.get("Species") or r.get("ictv_name") or r.get("ICTV_Name") or "").strip()
        (gone if key in names else keep).append(r)
    print(f"crosswalk {n_before} -> {len(keep)}（移除 {len(gone)}）")
    if len(gone) != len(names):
        miss = names - {(r.get("Species") or "").strip() for r in gone}
        print(f"!! 有 {len(miss)} 条剔除清单名字在 crosswalk 里找不到：{sorted(miss)[:8]}")

    for p in (CW, EXC):
        if not p.exists():
            continue
        bak = p.with_suffix(p.suffix + ".bak_before_scope")
        if not bak.exists():
            shutil.copy2(p, bak)
    write_tsv(CW, cols, keep)
    write_tsv(EXC, cols, gone)
    print(f"[write] {CW} ({len(keep)} rows)")
    print(f"[write] {EXC} ({len(gone)} rows, provenance)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
