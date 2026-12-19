#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""从 data/site/genus_length_summary.tsv 重建 metabuli 的 genus_lens 表。

背景：genus_lens 原先直接沿用 MMPV v1 的属长表（口径为"最短完整段组/min"，
且 Caulimovirus 等个别属的值被历史上游污染成 936,740 bp，约 118 倍）。
本脚本以本仓库的权威口径重建：

  - 非节段属：NonSeg_AvgLen（complete 记录的平均全基因组长度）
  - 节段属：  Seg_Genome_AvgLen（每物种按段求和后的属内平均全基因组长度；
              缺失时退化到 Seg_AvgSegLen）

输出格式与 identify_api._load_genus_lens 兼容：`g__<Genus>\\t<avg_len>`，
genus 使用 ICTV/VMR 属名。没有 complete 记录的属不写入（页面显示空值，
避免继续用过时/错误数值）。

用法：
  python src/tools/identify/build_genus_lens.py \
      --summary data/site/genus_length_summary.tsv \
      --out src/tools/identify/genus_lens
"""
import argparse
import csv
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent


def pick_avg(row):
    """按节段口径选取属平均全基因组长度；返回 float 或 None。"""
    seg = (row.get("Segmentation") or "").strip() == "Segmented"
    nonseg_avg = (row.get("NonSeg_AvgLen") or "").strip()
    seg_genome = (row.get("Seg_Genome_AvgLen") or "").strip()
    seg_seg = (row.get("Seg_AvgSegLen") or "").strip()
    order = (seg_genome, seg_seg, nonseg_avg) if seg else (nonseg_avg, seg_genome)
    for v in order:
        if not v:
            continue
        try:
            return float(v)
        except ValueError:
            continue
    return None


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--summary", default=str(HERE.parent.parent.parent / "data/site/genus_length_summary.tsv"))
    ap.add_argument("--out", default=str(HERE / "genus_lens"))
    args = ap.parse_args()

    summary = Path(args.summary)
    if not summary.is_file():
        sys.exit(f"summary not found: {summary}")

    rows = list(csv.DictReader(summary.open(encoding="utf-8"), delimiter="\t"))
    table = {}
    for row in rows:
        genus = (row.get("Genus") or "").strip()
        if not genus:
            continue
        avg = pick_avg(row)
        if avg is None:
            continue
        table[genus] = avg

    out = Path(args.out)
    tmp = out.with_suffix(out.suffix + ".tmp")
    with tmp.open("w", encoding="utf-8", newline="\n") as f:
        f.write("genus\tavg_len\n")
        for genus in sorted(table, key=str.lower):
            f.write(f"g__{genus}\t{table[genus]:.2f}\n")
    tmp.replace(out)
    print(f"wrote {out} ({len(table)} genera from {len(rows)} summary rows)")


if __name__ == "__main__":
    main()
