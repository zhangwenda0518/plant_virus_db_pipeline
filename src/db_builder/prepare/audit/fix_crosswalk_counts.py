#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""fix_crosswalk_counts.py — 重算 plant_virus_taxonomy_crosswalk.tsv 的三个计数列

2026-11-12 体检发现：`Complete_records` 只统计了 `NonSegmented_Complete`，
把 `Segmented_Complete` 整类漏掉。后果是分段病毒物种被误判为「无完整基因组」，
在覆盖率报告里得出 509 个假缺口（实际 302，再叠加 Category 空值问题后为 247）。

修复：三个计数列全部按当前 Ref.Info / Full.Info 重算，口径写死为
  Ref_records      = 该物种在 Plant_Virus_Ref.Info.tsv 的记录数
  Full_records     = 该物种在 Plant_Virus_Full.Info.tsv 的记录数
  Complete_records = Ref 中 Category 以 `_Complete` 结尾（含 Segmented_Complete）
                     或 Category 空但 Nuc_Completeness=complete 的记录数

用法：
  python src/db_builder/prepare/audit/fix_crosswalk_counts.py --dry-run
  python src/db_builder/prepare/audit/fix_crosswalk_counts.py --apply
"""
from __future__ import annotations

import argparse
import csv
import os
import shutil
from collections import Counter, defaultdict

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))))
DATA = os.path.join(REPO, "data", "site")


def _g(r, *names):
    for n in names:
        v = r.get(n)
        if v and str(v).strip():
            return str(v).strip()
    return ""


def is_complete(r) -> bool:
    cat = _g(r, "Category")
    if cat.endswith("_Complete"):
        return True
    # 增量入库遗留：Category 未打但字段为 complete
    return (not cat) and _g(r, "Nuc_Completeness") == "complete"


def count(path, pred=None):
    c = Counter()
    if not os.path.isfile(path):
        return c
    with open(path, newline="", encoding="utf-8", errors="replace") as f:
        for r in csv.DictReader(f, delimiter="\t"):
            sp = _g(r, "Species_ICTV") or _g(r, "Species")
            if not sp:
                continue
            if pred is None or pred(r):
                c[sp] += 1
    return c


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    cw_path = os.path.join(DATA, "plant_virus_taxonomy_crosswalk.tsv")
    with open(cw_path, newline="", encoding="utf-8", errors="replace") as f:
        rd = csv.DictReader(f, delimiter="\t")
        cols = list(rd.fieldnames)
        rows = list(rd)

    ref = count(os.path.join(DATA, "Plant_Virus_Ref.Info.tsv"))
    ref_complete = count(os.path.join(DATA, "Plant_Virus_Ref.Info.tsv"), is_complete)
    full = count(os.path.join(DATA, "Plant_Virus_Full.Info.tsv"))

    changed = 0
    for r in rows:
        sp = _g(r, "Species_ICTV")
        new = {
            "Ref_records": ref.get(sp, 0),
            "Full_records": full.get(sp, 0),
            "Complete_records": ref_complete.get(sp, 0),
        }
        for k, v in new.items():
            if k in r and str(r[k]).strip() != str(v):
                r[k] = str(v)
                changed += 1

    base = [r for r in rows if _g(r, "In_strict_baseline") == "1"]
    no_rec = [r for r in base if int(r.get("Ref_records") or 0) == 0]
    no_cmp = [r for r in base if int(r.get("Ref_records") or 0) > 0
              and int(r.get("Complete_records") or 0) == 0]
    print(f"基线物种 {len(base)} | 无记录 {len(no_rec)} | 有记录无完整 {len(no_cmp)} "
          f"| 有完整 {len(base) - len(no_rec) - len(no_cmp)}")
    print(f"计数列改动单元格: {changed}")

    if args.apply and not args.dry_run:
        bak = cw_path + ".bak.20261112"
        if not os.path.exists(bak):
            shutil.copy2(cw_path, bak)
            print(f"备份 → {bak}")
        with open(cw_path, "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=cols, delimiter="\t", lineterminator="\n")
            w.writeheader()
            w.writerows(rows)
        print(f"已写 → {cw_path}")
    else:
        print("（dry-run，未写文件）")


if __name__ == "__main__":
    main()
