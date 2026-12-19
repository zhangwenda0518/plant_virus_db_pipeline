#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把 BPfold 全库接触概率投影到全长 2D 记录上，供 /features/ 弧图按置信度着色。

输入
  ../../data/full/bp/bpfold_full.jsonl   84,984 个 500nt 滑窗（step 450），
                                         每行 {win, len, n_pairs, pairs:[[i,j,p],...]}，
                                         i/j 是窗口内 0-based 坐标。
  data/site/rna_2d_structures.json       2,147 条全长 dot-bracket。

输出
  data/site/rna_2d_pairprob.json
    {"generated","stats","prob": {acc: [[i,j,p], ...]}}
  只保留"整对落在同一个 500nt 窗口内"的配对——跨窗的碱基对无法给出概率，
  前端按"无概率"处理（细虚线），不猜。

用法
  python -I src/tools/rna_structure/build_pairprob.py
"""
from __future__ import annotations

import json
import re
import sys
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent.parent
BP = HERE / "data" / "full" / "bp" / "bpfold_full.jsonl"
STRUCT = ROOT / "data" / "site" / "rna_2d_structures.json"
OUT = ROOT / "data" / "site" / "rna_2d_pairprob.json"

WIN_RX = re.compile(r"#w(\d+)-(\d+)$")


def dbn_pairs(dbn: str):
    st, out = [], []
    for i, c in enumerate(dbn):
        if c == "(":
            st.append(i)
        elif c == ")" and st:
            out.append((st.pop(), i))
    return out


def main() -> int:
    windows = defaultdict(list)  # acc -> [(off, pairs)]
    with open(BP, encoding="utf-8") as fh:
        for line in fh:
            if not line.strip():
                continue
            rec = json.loads(line)
            win = rec.get("win") or ""
            m = WIN_RX.search(win)
            if not m:
                continue
            acc = win.split("|")[1] if "|" in win else ""
            if not acc:
                continue
            off = int(m.group(1))
            windows[acc].append((off, rec.get("pairs") or []))

    doc = json.load(open(STRUCT, encoding="utf-8"))
    rows = doc.get("rows") or []
    prob = {}
    n_pairs_total = n_pairs_cov = 0
    rec_cov = 0
    for row in rows:
        acc = row.get("acc") or ""
        dbn = row.get("dbn") or ""
        if not acc or not dbn:
            continue
        wins = windows.get(acc)
        if not wins:
            continue
        pairs = dbn_pairs(dbn)
        n_pairs_total += len(pairs)
        got = []
        for i, j in pairs:
            best = None
            for off, wp in wins:
                if off <= i and j < off + 500:
                    for a, b, p in wp:
                        if a + off == i and b + off == j:
                            if best is None or p > best:
                                best = p
            if best is not None:
                got.append([i, j, round(float(best), 3)])
        if got:
            prob[acc] = got
            rec_cov += 1
            n_pairs_cov += len(got)

    stats = {
        "records": len(rows),
        "records_with_prob": rec_cov,
        "pairs_total": n_pairs_total,
        "pairs_covered": n_pairs_cov,
        "pair_coverage": round(n_pairs_cov / n_pairs_total, 4) if n_pairs_total else 0,
        "windows_indexed": sum(len(v) for v in windows.values()),
    }
    with open(OUT, "w", encoding="utf-8") as fh:
        json.dump({"generated": "2026-11-27", "stats": stats, "prob": prob},
                  fh, ensure_ascii=False, separators=(",", ":"))
    print(json.dumps(stats, ensure_ascii=False))
    print("size MB", round(OUT.stat().st_size / 1e6, 2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
