#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""dedup_ref_redundancy.py — 清理 Ref 中的同段/同基因组重复记录

背景（2026-11-12）
------------------
NOTE (2026-12-07): this script is TaxID-scoped by design (`by[Taxid]`).
It therefore cannot see md5-identical records that sit under different TaxIDs
(168 of the 193 duplicate groups found in 2026-12).  Use
`scripts/dedupe_ref_sequences.py --check` for the cross-TaxID gate, and
`scripts/dedupe_ref_sequences.py` to publish the NR layer.  This script remains
useful for cleaning same-TaxID segment/species redundancy.

Ref 里同一 taxid 的同一段存在多株记录（实测 598 行 / 270 taxid），来源有二：
  1. 初始 Ref 种子（final.cluster.ref_info.tsv）本身就带冗余；
  2. `merge_to_ref` 早期版本对新 taxid 的节段分支不做按段去重。
已在 `merge_to_ref.py` / `F3_metadata_dedup.py` 修掉「新增」路径，本脚本清理存量。

去重口径（与 F3_metadata_dedup.py 修改后保持一致，避免全量重建与增量维护产生分歧）
----------------------------------------------------------------------------
  · 节段病毒（Category 以 Segmented_ 开头）：按 (Taxid, Segment_std) 分组，
    每段保留 1 条；段名为空/unknown 的归入同一组，只留 1 条。
  · 非节段病毒：每个 Taxid 保留 1 条。

组内保留优先级（与 merge_to_ref.rank_record 同序）
  完整度（Complete > Partial_Genome > CDS_Fragment > Partial_taxid > Other_Partial）
  → RefSeq > GenBank → 长度 → 发布日期

为什么非节段只留 1 条：F3 的分层瀑布流对同一 taxid 只保留最高完整度层级的记录，
低层级（如 partial 片段）整体丢弃。若 Ref 保留多条而全量重建后只剩 1 条，
两者行数会不一致，进而使属长/覆盖统计随重建漂移。

用法
----
  python audit/dedup_ref_redundancy.py --info ../../docs/data/Plant_Virus_Ref.Info.tsv --dry-run
  python audit/dedup_ref_redundancy.py --info ../../docs/data/Plant_Virus_Ref.Info.tsv --apply
"""
from __future__ import annotations

import argparse
import collections
import csv
import datetime
import os
import shutil

import polars as pl

COMPLETENESS_ORDER = {
    "Complete": 0, "Partial_Genome": 1, "CDS_Fragment": 2,
    "Partial_taxid": 3, "Other_Partial": 4,
}


def _s(v):
    return (v or "").strip() if isinstance(v, str) else ("" if v is None else str(v).strip())


def level_of(cat: str) -> str:
    return cat.split("_", 1)[1] if "_" in cat else "Other_Partial"


def rank_tuple(r) -> tuple:
    cat = _s(r.get("Category"))
    lvl = COMPLETENESS_ORDER.get(level_of(cat), 9)
    seq = 0 if "RefSeq" in _s(r.get("Sequence_Type")) else 1
    try:
        ln = int(float(_s(r.get("Length")) or 0))
    except ValueError:
        ln = 0
    try:
        import datetime as _dt
        d = _dt.datetime.strptime(_s(r.get("Release_Date")), "%d-%b-%Y").toordinal()
    except Exception:
        d = 0
    # 越小越优：完整度 > 序列类型 > 负长度（越长越好）> 负日期（越新越好）
    return (lvl, seq, -ln, -d)


def main():
    ap = argparse.ArgumentParser(description="清理 Ref 同段冗余")
    ap.add_argument("--info", required=True)
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--out-dir", default=None)
    args = ap.parse_args()

    df = pl.read_csv(args.info, separator="\t", infer_schema_length=0,
                     truncate_ragged_lines=True, quote_char=None)
    cols = list(df.columns)
    rows = df.to_dicts()
    out_dir = args.out_dir or os.path.dirname(os.path.abspath(args.info))

    by = collections.defaultdict(list)
    for r in rows:
        by[_s(r.get("Taxid"))].append(r)

    keep, drop = [], []
    for tid, rs in by.items():
        is_seg = any(_s(r.get("Category")).startswith("Segmented") for r in rs)
        groups = collections.defaultdict(list)
        for r in rs:
            # 分组键必须带上 Species_ICTV：实测存在「同一 Taxid 下挂着两个不同物种名」
            # 的情形（如 ON960014.1 Banaphisatellite betamusae 与 ON960018.1
            # Banana bunchy top virus associated alphasatellite 5 同为 taxid 12345），
            # 只按 Taxid 去重会把其中一个物种整条删掉（首版即丢了 13 个基线物种）。
            sp = _s(r.get("Species_ICTV")) or _s(r.get("Species_NCBI"))
            if is_seg:
                k = (sp, _s(r.get("Segment_std")) or "(unknown)")
            else:
                k = (sp, "(non-seg)")
            groups[k].append(r)
        for k, g in groups.items():
            g_sorted = sorted(g, key=rank_tuple)
            keep.append(g_sorted[0])
            for r in g_sorted[1:]:
                drop.append({
                    "Accession": _s(r.get("Accession")), "Taxid": tid,
                    "Species": _s(r.get("Species_ICTV")), "SegmentStd": k[1] if isinstance(k, tuple) else k,
                    "Category": _s(r.get("Category")), "Length": _s(r.get("Length")),
                    "Kept": _s(g_sorted[0].get("Accession")),
                    "KeptCategory": _s(g_sorted[0].get("Category")),
                })

    # 维持原文件行序（按原顺序过滤），避免下游 diff 噪音
    drop_acc = {d["Accession"] for d in drop}
    out_rows = [r for r in rows if _s(r.get("Accession")) not in drop_acc]

    os.makedirs(out_dir, exist_ok=True)
    sfx = ".dryrun" if (args.dry_run and not args.apply) else ""
    rep = os.path.join(out_dir, f"ref_dedup_report{sfx}.md")
    det = os.path.join(out_dir, f"ref_dedup_detail{sfx}.tsv")

    seg_drop = sum(1 for d in drop if d["SegmentStd"] not in ("(non-seg)",))
    ns_drop = len(drop) - seg_drop
    with open(rep, "w", encoding="utf-8") as f:
        f.write("# Ref 同段冗余清理报告\n\n")
        f.write(f"- 输入：`{os.path.basename(args.info)}`\n")
        f.write(f"- 行数：{len(rows)} → {len(out_rows)}（删除 {len(drop)}）\n")
        f.write(f"- 涉及 taxid：{len({d['Taxid'] for d in drop})}\n\n")
        f.write("| 类型 | 删除条数 |\n|---|---:|\n")
        f.write(f"| 节段病毒：同段多株 | {seg_drop} |\n")
        f.write(f"| 非节段病毒：同 taxid 多条 | {ns_drop} |\n\n")
        if drop:
            f.write("## 删除量最大的 taxid\n\n")
            for tid, n in collections.Counter(d["Taxid"] for d in drop).most_common(12):
                sp = next(d["Species"] for d in drop if d["Taxid"] == tid)
                f.write(f"- `{tid}` {sp}：{n} 条\n")
    with open(det, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, delimiter="\t",
                           fieldnames=["Accession", "Taxid", "Species", "SegmentStd",
                                       "Category", "Length", "Kept", "KeptCategory"])
        w.writeheader()
        w.writerows(drop)

    print(f"行数 {len(rows)} → {len(out_rows)}（删除 {len(drop)}）| "
          f"节段同段 {seg_drop} / 非节段同 taxid {ns_drop} | 涉及 {len({d['Taxid'] for d in drop})} taxid")
    print(f"报告 → {rep}")
    print(f"明细 → {det}")

    if args.apply and not args.dry_run:
        bak = f"{args.info}.bak.dedup.{datetime.datetime.now():%Y%m%d_%H%M%S}"
        shutil.copy2(args.info, bak)
        print(f"备份 → {bak}")
        pl.DataFrame(out_rows, schema={c: pl.Utf8 for c in cols}).select(cols).write_csv(
            args.info, separator="\t", quote_style="never")
        print(f"已就地写回 → {args.info}")
    elif args.dry_run:
        print("（dry-run，未写文件）")


if __name__ == "__main__":
    main()
