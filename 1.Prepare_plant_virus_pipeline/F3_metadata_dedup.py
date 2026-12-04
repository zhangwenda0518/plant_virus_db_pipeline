#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
基于分类元数据的病毒智能去冗余与节段补全工具
================================================
核心逻辑：
  - 非节段 (NonSegmented)：TaxID 级别瀑布流过滤。高优先级存在的 TaxID，低优先级直接剔除。
    * 新增：在 Complete 层级中，同 TaxID 优先保留 RefSeq，无 RefSeq 时才保留 GenBank。
  - 节段 (Segmented)：节段 (Segment) 级别瀑布流补全。高优先级缺失的节段，从低优先级中抽取补充。
"""

import polars as pl
import argparse
import time
import os
import collections

def parse_args():
    parser = argparse.ArgumentParser(description="基于元数据的病毒智能去冗余与节段补全工具")
    parser.add_argument("-i", "--info", default="All_Classified_Virus_Info.tsv", help="输入的总元数据表")
    parser.add_argument("-d", "--fasta_dir", default=".", help="包含拆分FASTA文件的目录")
    parser.add_argument("-o", "--out_dir", default="Smart_Deduplicated_Results", help="输出目录")
    return parser.parse_args()

def extract_fasta(input_fasta: str, output_handle, target_accs: set):
    """流式提取 FASTA 序列并追加到输出句柄"""
    if not os.path.exists(input_fasta):
        return 0
    
    extracted = 0
    write_flag = False
    with open(input_fasta, 'r', encoding='utf-8') as fin:
        for line in fin:
            if line.startswith(">"):
                base_acc = line[1:].split()[0].split('.')[0].upper()
                if base_acc in target_accs:
                    write_flag = True
                    output_handle.write(line)
                    extracted += 1
                else:
                    write_flag = False
            elif write_flag:
                output_handle.write(line)
    return extracted

def clean_segment_name(seg_str: str) -> str:
    """清理 Segment 字符串: 去空白/破折号/下划线, 转大写"""
    if not seg_str:
        return ""
    return seg_str.replace(" ", "").replace("-", "").replace("_", "").upper()

def main():
    args = parse_args()
    start_time = time.time()
    os.makedirs(args.out_dir, exist_ok=True)
    
    print("=" * 80)
    print("🧬 启动病毒元数据智能去冗余与节段补全引擎")
    print("=" * 80)
    
    # 1. 加载并预处理 Info 表
    df = pl.read_csv(args.info, separator="\t", ignore_errors=True)
    # 使用 F2 规范化后的段名 (如果有), 否则用原始 Segment
    seg_col = "Segment_Normalized" if "Segment_Normalized" in df.columns else "Segment"
    if seg_col not in df.columns:
        df = df.with_columns(pl.lit("").alias(seg_col))
    df = df.with_columns(
        pl.col(seg_col).fill_null("").cast(pl.Utf8).alias("Raw_Segment")
    )

    # 2026-10-03 体检修复: Taxid 为 null/空 的行会被下面的瀑布流过滤静默剔除
    # (polars is_in 对 null 传播 null, filter 直接丢行) —— 单独计数并落盘审计,
    # 不再无声消失。
    if "Taxid" in df.columns:
        _taxid_empty = (
            pl.col("Taxid").cast(pl.Utf8).fill_null("").str.strip_chars() == ""
        )
        null_taxid_df = df.filter(_taxid_empty)
    else:
        null_taxid_df = df
    if null_taxid_df.height:
        _drop_cols = [c for c in ("Accession", "Base_Accession", "Taxid",
                                  "Species_NCBI", "GenBank_Title", "Category")
                      if c in null_taxid_df.columns]
        _drop_path = os.path.join(args.out_dir, "dropped_null_taxid.tsv")
        null_taxid_df.select(_drop_cols).write_csv(_drop_path, separator="\t")
        print(f"⚠️ Taxid 为空的行: {null_taxid_df.height:,} 条 (不参与去冗余) → {_drop_path}")
    else:
        print("✅ Taxid 为空的行: 0 条")
    
    # 优先级定义
    ns_prio = [
        "NonSegmented_Complete", "NonSegmented_Partial_Genome", 
        "NonSegmented_CDS_Fragment", "NonSegmented_Partial_taxid", "NonSegmented_Other_Partial"
    ]
    seg_prio = [
        "Segmented_Complete", "Segmented_Partial_Genome", 
        "Segmented_CDS_Fragment", "Segmented_Partial_taxid", "Segmented_Other_Partial"
    ]

    # =========================================================
    # 策略 A：非节段病毒 (TaxID 瀑布流拦截 + RefSeq 优先)
    # =========================================================
    ns_keep_accs = set()
    ns_seen_taxids = set()
    ns_stats = []

    for cat in ns_prio:
        cat_df = df.filter(pl.col("Category") == cat)
        total_in_cat = cat_df.height
        
        # 核心逻辑：剔除已经在高优先级中被收录过的 TaxID
        valid_df = cat_df.filter(~pl.col("Taxid").is_in(list(ns_seen_taxids)))

        # 每 TaxID 只保留一条（2026-11-12 修复）
        # 原实现只对 NonSegmented_Complete 做去重，其余类别（Partial_Genome /
        # CDS_Fragment / Partial_taxid / Other_Partial）原样全收 —— 实测精选库中
        # 因此积压 312 条同 taxid 冗余片段（如 Panicum virus 11 条 212–493 nt 片段）。
        # 非分段病毒的语义是「一个 taxid = 一个基因组」，片段只是它的局部，
        # 保留最长/质量最高的一条即可。
        # 排序键：质量等级 → 长度降序 → 新发布优先。
        _rank_cols = []
        if "Sequence_Type" in valid_df.columns:
            valid_df = valid_df.with_columns(
                pl.when(pl.col("Sequence_Type").str.contains("RefSeq")).then(pl.lit(0)).otherwise(pl.lit(2)).alias("_refseq_rank"),
                pl.when(pl.col("Sequence_Type").str.contains("ICTV")).then(pl.lit(0)).otherwise(pl.lit(1)).alias("_ictv_rank"),
            ).with_columns(
                (pl.col("_refseq_rank") + pl.col("_ictv_rank")).alias("_sort_rank")
            )
            _rank_cols = ["_sort_rank", "_refseq_rank", "_ictv_rank"]
        if "Length" in valid_df.columns:
            valid_df = valid_df.with_columns(
                pl.col("Length").cast(pl.Float64, strict=False).fill_null(0).alias("_len_num"))
            _rank_cols.append("_len_num")
            if cat == "NonSegmented_Complete":
                # 完整基因组：质量优先（RefSeq 经过校对），长度作次序
                valid_df = valid_df.sort(_rank_cols, descending=[False] * (len(_rank_cols) - 1) + [True])
            else:
                # 片段：长度优先（覆盖更多基因组），质量作次序
                _len_first = ["_len_num"] + [c for c in _rank_cols if c != "_len_num"]
                valid_df = valid_df.sort(_len_first, descending=[True] + [False] * (len(_len_first) - 1))
        elif _rank_cols:
            valid_df = valid_df.sort(_rank_cols)
        valid_df = valid_df.unique(subset=["Taxid"], keep="first").drop(
            [c for c in _rank_cols if c in valid_df.columns])

        kept_in_cat = valid_df.height
        
        new_accs = valid_df["Base_Accession"].to_list()
        ns_keep_accs.update(new_accs)
        
        # 将新提取的 TaxID 加入拦截名单
        new_taxids = valid_df["Taxid"].drop_nulls().unique().to_list()
        ns_seen_taxids.update(new_taxids)
        
        ns_stats.append((cat, total_in_cat, kept_in_cat, len(new_taxids)))

    # =========================================================
    # 策略 B：节段病毒 — 每 TaxID 保留最高质量等级的所有记录
    # 优先级: RefSeq/ICTV(0) > RefSeq(1) > GenBank/ICTV(2) > GenBank(3)
    # =========================================================
    def quality_rank(seq_type: str) -> int:
        has_refseq = "RefSeq" in str(seq_type)
        has_ictv = "ICTV" in str(seq_type)
        if has_refseq and has_ictv: return 0
        if has_refseq: return 1
        if has_ictv: return 2
        return 3

    # 第一遍: 按 TaxID 收集所有记录 (段名已由 F2 规范化)
    taxid_records = collections.defaultdict(list)
    for tier_idx, cat in enumerate(seg_prio):
        cat_df = df.filter(pl.col("Category") == cat)
        for row in cat_df.iter_rows(named=True):
            tax = str(row["Taxid"])
            acc = row["Base_Accession"]
            raw_seg = clean_segment_name(row["Raw_Segment"])
            rank = quality_rank(row.get("Sequence_Type", ""))
            taxid_records[tax].append((acc, raw_seg, rank, tier_idx))

    # 第二遍: 每 (TaxID, 段) 找最佳 rank
    # 2026-11-12 修复: 原实现先取「该 taxid 全局最佳 rank」，再在最佳 rank 内按段去重 ——
    # 若某段只有 GenBank 记录、另一段有 RefSeq，低质量段的记录会被整体丢弃。
    # 夹具实测：L=RefSeq + M/S=GenBank 的三种段病毒，去重后只剩 L 段。
    # 现改为按段各自取最优，保证每段都保留。
    seg_keep_accs = set()
    seg_stats_cat = {cat: {"total": 0, "kept": 0, "new_taxids": 0} for cat in seg_prio}

    for tax, records in taxid_records.items():
        per_seg = {}
        for acc, seg, rank, tier_idx in sorted(records, key=lambda x: x[3]):
            key = seg if seg != "" else "(unlabeled)"
            best = per_seg.get(key)
            if best is None or (rank, tier_idx) < (best[2], best[3]):
                per_seg[key] = (acc, seg, rank, tier_idx)
        # 无段名的记录：若该 taxid 已有带段名记录，则不保留无段名者
        has_labeled = any(k != "(unlabeled)" for k in per_seg)
        for key, (acc, seg, rank, tier_idx) in per_seg.items():
            if key == "(unlabeled)" and has_labeled:
                continue
            seg_keep_accs.add(acc)
            cat = seg_prio[tier_idx]
            seg_stats_cat[cat]["kept"] += 1

    # 统计
    seg_stats = []
    for tier_idx, cat in enumerate(seg_prio):
        cat_df = df.filter(pl.col("Category") == cat)
        total_in_cat = cat_df.height
        kept_in_cat = seg_stats_cat[cat]["kept"]
        # 新 TaxID: 该层级首次出现的 TaxID 数
        cat_taxids = set(
            str(r["Taxid"]) for r in cat_df.iter_rows(named=True)
            if str(r["Taxid"]) in taxid_records
        )
        new_taxids_count = len(cat_taxids)
        seg_stats.append((cat, total_in_cat, kept_in_cat, new_taxids_count))

    # =========================================================
    # 生成报告与提取序列
    # =========================================================
    print("\n" + "="*80)
    print("📊 智能去冗余提取报告 (Metadata-Driven Deduplication)")
    print("="*80)
    
    print("\n【 第二阵营：非节段病毒 (按物种 TaxID 去重提取) 】")
    print(f"{'分类层级 (Priority Category)':<30} | {'原始序列':<8} | ➡️ {'保留提取':<8} | {'贡献新TaxID':<8}")
    for cat, total, kept, new_tax in ns_stats:
        print(f" - {cat:<27} | Seq={total:<4} | ➡️ Kept={kept:<4} | TaxID={new_tax:<4}")
    print(f" 🟢 非节段最终保留序列: {len(ns_keep_accs):,} 条 (覆盖 {len(ns_seen_taxids):,} 个独特TaxID)")

    total_seg_taxids = len(taxid_records)
    print("\n【 第一阵营：节段病毒 (按缺失节段 Segment 补全提取) 】")
    print(f"{'分类层级 (Priority Category)':<30} | {'原始序列':<8} | ➡️ {'保留提取':<8} | {'贡献新TaxID':<8}")
    for cat, total, kept, new_tax in seg_stats:
        print(f" - {cat:<27} | Seq={total:<4} | ➡️ Kept={kept:<4} | TaxID={new_tax:<4}")
    print(f" 🟢 节段最终保留序列  : {len(seg_keep_accs):,} 条 (拼装/覆盖 {total_seg_taxids:,} 个独特TaxID)")
    print("="*80)

    # 保存新的 Info 表
    all_keep_accs = ns_keep_accs.union(seg_keep_accs)
    final_info_df = df.filter(pl.col("Base_Accession").is_in(list(all_keep_accs)))
    info_out_path = os.path.join(args.out_dir, "Final_Deduplicated_Info.tsv")
    final_info_df.drop("Raw_Segment").write_csv(info_out_path, separator="\t")
    print(f"\n📁 已保存去重后的总 Info 表至: {info_out_path}")

    # 提取 FASTA
    ns_fasta_out = os.path.join(args.out_dir, "Final_NonSegmented_Deduplicated.fasta")
    seg_fasta_out = os.path.join(args.out_dir, "Final_Segmented_Deduplicated.fasta")
    
    print("\n⏳ 正在从原始分块 FASTA 中流式提取去重后的终极序列...")
    
    # 提取非节段
    with open(ns_fasta_out, 'w', encoding='utf-8') as f_out:
        for cat in ns_prio:
            in_fasta = os.path.join(args.fasta_dir, f"{cat}.fasta")
            extract_fasta(in_fasta, f_out, ns_keep_accs)
    print(f"   ✅ 非节段终极序列已生成: {ns_fasta_out}")

    # 提取节段
    with open(seg_fasta_out, 'w', encoding='utf-8') as f_out:
        for cat in seg_prio:
            in_fasta = os.path.join(args.fasta_dir, f"{cat}.fasta")
            extract_fasta(in_fasta, f_out, seg_keep_accs)
    print(f"   ✅ 节段补全终极序列已生成: {seg_fasta_out}")
    
    print(f"\n⏱️ 智能去重耗时: {time.time() - start_time:.2f} 秒")

if __name__ == "__main__":
    main()
