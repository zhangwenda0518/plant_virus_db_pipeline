#!/usr/bin/env python3
"""
R2_repair_completeness.py — 完整度字段双向矫正 (2026-12-07)

背景
----
R1 (2026-09-27) 只修了「complete 误标 → 降级」方向，且只在字段为空时升级；
既没有处理「字段 partial、标题明确 complete sequence/genome/segment」的记录
（本次实测 Full 层 5,260 条），也没有处理标题写 nearly/truncated、或长度
明显截短却仍标 complete 的记录。结果是同一个物种里 complete / partial 两种
标记互相矛盾，页面筛选和 n_complete 统计都不可靠。

本脚本按「标题声明 + 序列长度一致性」做双向矫正，规则按优先级执行：

  1) 降级 BAD      : field=complete 且标题含 partial / incomplete / nearly /
                     almost / "truncated genome|segment|sequence|dna|rna"
                     → partial
  2) 降级 fragment : field=complete 且 Category=*_CDS_Fragment（F2 已判定基因级），
                     标题不含 BAD，且不是 RefSeq(NC_) → ""（未知/基因级片段）
                     NC_ 护栏与 R1/F2 一致：RefSeq 小型病毒/卫星的
                     "gene, complete cds" 标题不代表基因组不完整，不降级。
  3) 升级 complete : field ∈ {partial, ""} 且标题含 "complete genome|sequence|segment"，
                     不含 BAD，且：
                       - 标题不是基因级（或含 genome/genomic 等基因组信号），或
                       - 基因级标题但长度 ≥ 同 (Taxid, Segment_std) 完整记录中位数 90%
                     → complete
                     基因级标题且长度不匹配者保持 partial（如
                     "coat protein gene, complete sequence" 859 nt）。
  4) 长度降级      : 经过 1-3 后 field=complete，但长度 < 同 (Taxid, Segment_std)
                     完整记录中位数的 80%，且该组完整记录 ≥3 条、中位数 ≥800 nt、
                     且组内 ≥3 条记录落在中位数 80% 以上（存在稳定完整簇）
                     → partial
                     用于抓标题写 "complete sequence"、实际只有全长 1/5 的
                     截短/缺陷分子（如 Tomato chlorosis virus RNA2 642 nt vs 8,242 nt）。
                     误伤护栏（2026-12-07）：
                       - 原本就是 complete 且 Segment_std 为空 → 不自动降级。
                         不分节段物种可能把多组分（idaeovirus RNA1=5,447 /
                         RNA2=2,234；tospovirus S/M）混成一组，按组中位数降级
                         会把完整的 RNA2/S 节段误判为截短。此类样本写入
                         review 表供人工复核，不自动改。
                       - 原始 Field=partial 的记录不在此限：它们已有 NCBI
                         "partial" + 长度不足两个独立信号，可安全降级。
                       - 组内完整簇不足 3 条（gsup<3）时跳过，避免小样本误判。

只改 Nuc_Completeness 一列；写盘用「行级替换 + 临时文件 + os.replace」，
其余字节原样保留。默认干跑，`--apply` 才写盘，写前备份 `<file>.bak.<stamp>`。
可选 `--old-from <修复前备份>` 在 Nuc_Completeness 右侧新增对照列
Nuc_Completeness_Old（逐行填入修复前值），列已存在且值一致时跳过写盘。

默认加载 `data/completeness_exclusions.tsv`：Accession → force_partial /
force_complete，用于锁定人工或 BLAST 复核结论（例如 2026-12-07 节段病毒
末端截短降级、内部缺失变体保留 complete），这些行不再参与标题/长度规则。
`--no-exclusions` 可忽略该表。

用法
----
  python R2_repair_completeness.py                 # 干跑，打印每文件改动
  python R2_repair_completeness.py --apply         # 备份后写盘
  python R2_repair_completeness.py --apply --keep-nearly   # 不降级 nearly/almost
  python R2_repair_completeness.py --files data/site/Plant_Virus_Full.Info.tsv --apply
  # 新增对照列（一次一个文件；--old-from 为修复前备份）
  python R2_repair_completeness.py --files data/site/Plant_Virus_Full.Info.tsv \
      --old-from data/site/Plant_Virus_Full.Info.tsv.bak.20261207_193354 --apply
  python R2_repair_completeness.py --no-exclusions      # 忽略复核结论表
"""
from __future__ import annotations

import argparse
import os
import re
import shutil
import sys
import tempfile
from datetime import datetime

import polars as pl

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_DATA_DIR = os.path.join(HERE, "..", "..", "..", "data", "site")
EXCLUSIONS_DEFAULT = os.path.join(HERE, "data", "completeness_exclusions.tsv")

DEFAULT_FILES = [
    "Plant_Virus_Full.Info.tsv",
    "Plant_Virus_Ref.Info.tsv",
    "Plant_Virus_Ref.nr.Info.tsv",
    "Plant_Virus_Ref.species_rep.Info.tsv",
    "Plant_Virus.complete_ref_info.tsv",
]

# 标题中的「非完整」限定词。truncated 只匹配修饰 genome/segment/sequence/dna/rna 的
# 用法；"truncated gene"（基因注释被截短，但序列是完整基因组）不在此列。
BAD_QUALIFIER = re.compile(
    r"\bpartial\b|incomplete|\bnearly\b|\balmost\b|"
    r"truncat\w*\s+(?:genome|segment|sequence|dna|rna)",
    re.IGNORECASE,
)
COMPLETE_OK = re.compile(r"\bcomplete\s+(?:genome|sequence|segment)", re.IGNORECASE)
GENE_LEVEL = re.compile(r"\bgenes?\b|\bcds\b|complete\s+coding", re.IGNORECASE)
GENOME_SIGNAL = re.compile(
    r"complete\s+genome|genomic\s+(?:rna|dna|sequence|segment)|\bgenome\b|"
    r"complete\s+sequence\s+of\s+(?:rna|dna)",
    re.IGNORECASE,
)

RULE_LABELS = {
    "demote_bad": "1:complete→partial (标题 partial/nearly/truncated)",
    "demote_fragment": "2:complete→\"\" (基因级 CDS fragment)",
    "promote": "3:\"\"→complete (标题 complete genome/sequence/segment)",
    "length_demote": "4:complete→partial (长度<80%同组中位数)",
    "force_partial": "BLAST/人工: 锁定 partial",
    "force_complete": "BLAST/人工: 锁定 complete",
}


def _backup_path(path: str) -> str:
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    candidate = f"{path}.bak.{stamp}"
    n = 1
    while os.path.exists(candidate):
        candidate = f"{path}.bak.{stamp}_{n}"
        n += 1
    return candidate


def load_exclusions(path: str | None) -> dict:
    """读取人工/BLAST 复核结论：Accession → force_partial / force_complete。"""
    if not path or not os.path.exists(path):
        return {}
    df = pl.read_csv(path, separator="\t", infer_schema_length=0)
    for col in ("Accession", "Action"):
        if col not in df.columns:
            raise SystemExit(f"排除表缺少 {col} 列: {path}")
    out = {}
    for acc, action in zip(df["Accession"].to_list(), df["Action"].to_list()):
        acc = str(acc or "").strip()
        action = str(action or "").strip().lower()
        if action in ("partial", "complete"):
            action = "force_" + action
        if acc and action in ("force_partial", "force_complete"):
            out[acc] = action
    return out


def compute_repair(
    df: pl.DataFrame,
    length_ratio: float = 0.8,
    gene_length_ratio: float = 0.9,
    min_group: int = 3,
    min_median: int = 800,
    keep_nearly: bool = False,
    demote_unlabeled: bool = False,
    exclusions: dict | None = None,
) -> tuple[pl.DataFrame, dict]:
    """在工作表上计算 new_status / rule；返回带辅助列的 DataFrame 与统计。"""
    if "Nuc_Completeness" not in df.columns or "GenBank_Title" not in df.columns:
        raise SystemExit("缺少 Nuc_Completeness 或 GenBank_Title 列，无法修复")

    work = df.with_columns(
        pl.col("Nuc_Completeness").fill_null("").cast(pl.Utf8).str.strip_chars().str.to_lowercase().alias("_c"),
        pl.col("GenBank_Title").fill_null("").cast(pl.Utf8).str.to_lowercase().alias("_t"),
        pl.col("Accession").cast(pl.Utf8).fill_null("").str.starts_with("NC_").alias("_is_refseq"),
        pl.col("Category").cast(pl.Utf8).fill_null("").alias("_cat") if "Category" in df.columns
        else pl.lit("").alias("_cat"),
        pl.col("Length").cast(pl.Utf8).fill_null("").alias("_len_raw") if "Length" in df.columns
        else pl.lit("").alias("_len_raw"),
        pl.col("Taxid").cast(pl.Utf8).fill_null("").alias("_taxid") if "Taxid" in df.columns
        else pl.lit("").alias("_taxid"),
        pl.col("Segment_std").cast(pl.Utf8).fill_null("").alias("_seg") if "Segment_std" in df.columns
        else pl.lit("").alias("_seg"),
    ).with_columns(
        # 两段 cast 兼容整数与 "1234.0" 两种写法；不用 map_elements，
        # 以便在服务器较老的 polars（python3.8 环境）上也能跑。
        pl.col("_len_raw").cast(pl.Float64, strict=False)
        .cast(pl.Int64, strict=False).alias("_len")
    )

    # 人工/BLAST/CheckV 复核结论（可选）：force_partial / force_complete 的 accession
    # 不再参与标题或长度规则，直接锁定状态。用于保住 2026-12-07 的复核结论
    # （节段病毒 BLAST 末端审计 + 植物专用 CheckV）。
    # 按「去版本号」匹配：FASTA 头与 Info 的 Accession 版本号不一定一致。
    if exclusions:
        ex = pl.DataFrame({
            "Accession": [str(k) for k in exclusions],
            "_force": [str(v).strip().lower() for v in exclusions.values()],
        }).with_columns(
            pl.col("Accession").str.split(".").list.first().alias("_acc_base")
        )
        conflict = ex.group_by("_acc_base").agg(pl.col("_force").n_unique().alias("u")).filter(pl.col("u") > 1)
        if conflict.height:
            raise SystemExit(f"排除表存在同一 accession 的冲突结论: {conflict['_acc_base'].to_list()[:10]}")
        ex = ex.unique("_acc_base", keep="first").select(["_acc_base", "_force"])
        work = work.with_columns(
            pl.col("Accession").cast(pl.Utf8).fill_null("").str.split(".").list.first().alias("_acc_base")
        ).join(ex, on="_acc_base", how="left").with_columns(
            pl.col("_force").fill_null("")
        )
    else:
        work = work.with_columns(pl.lit("").alias("_force"))
    not_forced = ~pl.col("_force").is_in(["force_partial", "force_complete"])

    bad = pl.col("_t").str.contains(BAD_QUALIFIER.pattern)
    ok = pl.col("_t").str.contains(COMPLETE_OK.pattern)
    gene = pl.col("_t").str.contains(GENE_LEVEL.pattern)
    genome_signal = pl.col("_t").str.contains(GENOME_SIGNAL.pattern)
    gene_only = gene & ~genome_signal
    # keep_nearly 只影响规则 1（是否把 nearly/almost 降级），不影响规则 3：
    # "nearly complete" 永远不能升级为 complete。
    bad_demote = bad
    if keep_nearly:
        bad_demote = pl.col("_t").str.contains(
            r"\bpartial\b|incomplete|truncat\w*\s+(?:genome|segment|sequence|dna|rna)"
        )

    # 组统计基准：用「标题含 complete genome/sequence/segment、不含非完整限定词、
    # 且不是基因级标题」的记录，而不是当前 field=complete 的集合。
    #   - 标题不随本脚本改变 → 基准稳定，连续运行结果一致；
    #   - 排除基因级标题，避免某个物种只有 "N gene, complete sequence" 类记录时
    #     把 700-1,000 nt 的基因长度当成"完整基因组中位数"（否则会把基因误升为
    #     complete，实测 TSWV N 基因 / ICMV AC1 基因会被误升）。
    base = work.filter(ok & ~bad & ~gene_only & pl.col("_len").is_not_null())
    group = base.group_by(["_taxid", "_seg"]).agg(
        pl.len().alias("_gn"),
        pl.col("_len").median().alias("_gmed"),
    ).with_columns(pl.col("_gmed").cast(pl.Float64))
    work = work.join(group, on=["_taxid", "_seg"], how="left")

    # 稳定完整簇：组内落在中位数 80% 以上的记录数（用于排除小样本/多组分混组）
    support = (
        base.join(group, on=["_taxid", "_seg"], how="left")
        .filter(pl.col("_len").cast(pl.Float64) >= length_ratio * pl.col("_gmed"))
        .group_by(["_taxid", "_seg"]).len().rename({"len": "_gsup"})
    )
    work = work.join(support, on=["_taxid", "_seg"], how="left")

    ratio = pl.when(pl.col("_gmed").is_not_null() & (pl.col("_gmed") > 0)) \
        .then(pl.col("_len").cast(pl.Float64) / pl.col("_gmed")).otherwise(None)

    # 规则 1：标题明确非完整 → partial
    r1 = (pl.col("_c") == "complete") & bad_demote & not_forced
    # 规则 2：基因级 complete → ""（NC_ 护栏）
    r2 = (
        (pl.col("_c") == "complete") & ~bad & not_forced
        & pl.col("_cat").str.contains("CDS_Fragment")
        & ~pl.col("_is_refseq")
    )
    # 规则 3：标题完整 → complete（基因级标题需长度匹配）
    r3_gene_ok = (pl.col("_gn") >= 2) & (ratio >= gene_length_ratio)
    r3 = (pl.col("_c").is_in(["partial", ""]) & ok & ~bad & not_forced
          & (~gene_only | r3_gene_ok))

    new = (
        pl.when(r1).then(pl.lit("partial"))
        .when(r2).then(pl.lit(""))
        .when(r3).then(pl.lit("complete"))
        .otherwise(pl.col("_c"))
        .alias("_new")
    )
    work = work.with_columns(new)

    # 规则 4：长度明显低于同组完整记录中位数 → partial
    # 误伤护栏：原本 complete + Segment_std 为空 → 只复核不自动改（见 docstring）
    length_outlier = (
        (pl.col("_new") == "complete")
        & pl.col("_len").is_not_null()
        & (pl.col("_gn") >= min_group)
        & (pl.col("_gmed") >= min_median)
        & (pl.col("_gsup") >= min_group)
        & (pl.col("_len").cast(pl.Float64) < length_ratio * pl.col("_gmed"))
    )
    length_eligible = (pl.col("_c") != "complete") | (pl.col("_seg") != "")
    if demote_unlabeled:
        # 显式选择严格口径：无节段标签的多组分混组风险由使用者承担
        length_eligible = pl.lit(True)
    r4 = length_outlier & length_eligible & not_forced
    review = length_outlier & ~length_eligible & not_forced

    # 人工/BLAST 复核结论优先：force_partial → partial，force_complete → complete
    work = work.with_columns(
        pl.when(pl.col("_force") == "force_partial").then(pl.lit("partial"))
        .when(pl.col("_force") == "force_complete").then(pl.lit("complete"))
        .otherwise(pl.when(r4).then(pl.lit("partial")).otherwise(pl.col("_new")))
        .alias("_final"),
        review.alias("_review"),
    )

    stats = {
        "rows": work.height,
        "demote_bad": int(work.filter(r1).height),
        "demote_fragment": int(work.filter(r2 & ~r1).height),
        "promote": int(work.filter(r3).height),
        "length_demote": int(work.filter(r4).height),
        "force_partial": int(work.filter(pl.col("_force") == "force_partial").height),
        "force_complete": int(work.filter(pl.col("_force") == "force_complete").height),
        "review": int(work.filter(review).height),
        "changed": int(work.filter(pl.col("_c") != pl.col("_final")).height),
    }
    # 规则 4 中「原始 field=complete → partial」的实际净降级数（不含复核锁定）
    stats["length_demote_net"] = int(
        work.filter(r4 & (pl.col("_c") == "complete")).height
    )
    # rule 标签：以「原始状态 → 最终状态」的实际变化为准；人工/BLAST 结论优先
    rule = (
        pl.when((pl.col("_force") == "force_partial") & (pl.col("_c") != "partial"))
        .then(pl.lit("force_partial"))
        .when((pl.col("_force") == "force_complete") & (pl.col("_c") != "complete"))
        .then(pl.lit("force_complete"))
        .when((pl.col("_c") == "complete") & (pl.col("_final") == "partial") & r1)
        .then(pl.lit("demote_bad"))
        .when((pl.col("_c") == "complete") & (pl.col("_final") == "") & r2)
        .then(pl.lit("demote_fragment"))
        .when((pl.col("_c").is_in(["partial", ""])) & (pl.col("_final") == "complete"))
        .then(pl.lit("promote"))
        .when((pl.col("_c") == "complete") & (pl.col("_final") == "partial"))
        .then(pl.lit("length_demote"))
        .otherwise(pl.lit(""))
        .alias("_rule")
    )
    work = work.with_columns(rule)
    return work, stats


def _read_tsv_column(path: str, column: str):
    """读取 TSV 的一列（按表头名）。返回 (header, values)；列不存在时 values=None。"""
    with open(path, "r", encoding="utf-8", newline="") as handle:
        first = handle.readline()
        header = first.rstrip("\r\n").split("\t")
        if column not in header:
            return header, None
        idx = header.index(column)
        values = []
        for line in handle:
            fields = line.rstrip("\r\n").split("\t")
            values.append(fields[idx] if idx < len(fields) else "")
    return header, values


def write_line_preserving(path: str, new_values: list[str], extra: dict | None = None) -> None:
    """按行替换 Nuc_Completeness 列，可同时新增/替换对照列；其余字节原样保留，原子写盘。

    extra: {列名: 值列表}。列已存在则原位替换；不存在则插到 Nuc_Completeness 右侧。
    """
    extra = extra or {}
    with open(path, "r", encoding="utf-8", newline="") as handle:
        lines = handle.readlines()
    if not lines:
        raise SystemExit(f"空文件: {path}")

    header_line = lines[0]
    header_body = header_line.rstrip("\r\n")
    header_ending = header_line[len(header_body):]
    header = header_body.split("\t")
    if "Nuc_Completeness" not in header:
        raise SystemExit(f"未找到 Nuc_Completeness 列: {path}")
    col = header.index("Nuc_Completeness")
    data_lines = lines[1:]
    if len(data_lines) != len(new_values):
        raise SystemExit(
            f"行数不一致: {path} 数据行 {len(data_lines)} vs 计算行 {len(new_values)}；"
            "拒绝按行替换（可能含多行字段），请改用 polars 路径。"
        )
    for name, values in extra.items():
        if len(values) != len(new_values):
            raise SystemExit(f"对照列 {name} 行数不一致: {len(values)} vs {len(new_values)}")

    existing = {name: header.index(name) for name in extra if name in header}
    to_insert = [name for name in extra if name not in header]
    new_header = list(header)
    for name in to_insert:
        if name in new_header:
            raise SystemExit(f"对照列重名: {name}")
        new_header.insert(col + 1, name)

    fd, tmp = tempfile.mkstemp(prefix=".r2_repair_", suffix=".tsv", dir=os.path.dirname(path))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as out:
            out.write("\t".join(new_header) + header_ending)
            for i, line in enumerate(data_lines):
                body = line.rstrip("\r\n")
                ending = line[len(body):]
                fields = body.split("\t")
                if len(fields) != len(header):
                    raise SystemExit(
                        f"列数不一致: {path} 期望 {len(header)} 实际 {len(fields)}；"
                        f"行内容前 120 字符: {body[:120]!r}"
                    )
                fields[col] = new_values[i]
                # 先替换已有列（位置基于原表头），再插入新列，避免索引偏移
                for name, idx in existing.items():
                    value = extra[name][i]
                    if "\t" in value or "\n" in value or "\r" in value:
                        raise SystemExit(f"对照列 {name} 含制表符/换行: {value!r}")
                    fields[idx] = value
                for name in to_insert:
                    value = extra[name][i]
                    if "\t" in value or "\n" in value or "\r" in value:
                        raise SystemExit(f"对照列 {name} 含制表符/换行: {value!r}")
                    fields.insert(col + 1, value)
                out.write("\t".join(fields) + ending)
        os.replace(tmp, path)
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def repair_file(
    path: str,
    apply: bool,
    audit_dir: str,
    old_from: str | None = None,
    exclusions: dict | None = None,
    **kwargs,
) -> dict:
    df = pl.read_csv(path, separator="\t", infer_schema_length=0)
    work, stats = compute_repair(df, exclusions=exclusions, **kwargs)
    stats["file"] = os.path.basename(path)

    changed = work.filter(pl.col("_c") != pl.col("_final"))
    stats["up"] = int(changed.filter((pl.col("_c") != "complete") & (pl.col("_final") == "complete")).height)
    stats["down"] = int(changed.filter((pl.col("_c") == "complete") & (pl.col("_final") != "complete")).height)

    print(f"\n== {os.path.basename(path)} ({stats['rows']:,} 行) ==")
    print(f"   规则1 标题非完整 → partial : {stats['demote_bad']:,}")
    print(f"   规则2 基因级 → 片段(\"\")    : {stats['demote_fragment']:,}")
    print(f"   规则3 标题完整 → complete  : {stats['promote']:,}")
    print(f"   规则4 长度截短 → partial   : {stats['length_demote']:,} "
          f"(其中原始 complete 净降级 {stats['length_demote_net']:,})")
    if stats.get("force_partial") or stats.get("force_complete"):
        print(f"   复核结论锁定               : partial {stats['force_partial']:,} / "
              f"complete {stats['force_complete']:,}")
    if stats["review"]:
        print(f"   待复核（不自动改）         : {stats['review']:,} "
              f"(原始 complete + 无节段标签 + 长度极端)")
    print(f"   净变化: {stats['changed']:,} 行 (complete↑ {stats['up']:,} / complete↓ {stats['down']:,})")

    dist = work.filter(pl.col("_c") != pl.col("_final")).group_by("_rule").len().sort("len", descending=True)
    for row in dist.iter_rows(named=True):
        if row["_rule"]:
            print(f"     - {RULE_LABELS.get(row['_rule'], row['_rule'])}: {row['len']:,}")

    # 可选：从修复前备份/旧文件取 Nuc_Completeness，写成对照列 Nuc_Completeness_Old。
    # 列已存在且值完全一致时不重写（保证 --old-from 重跑幂等）。
    extra = None
    if old_from:
        _, old_values = _read_tsv_column(old_from, "Nuc_Completeness")
        if old_values is None:
            raise SystemExit(f"--old-from 文件缺少 Nuc_Completeness 列: {old_from}")
        if len(old_values) != stats["rows"]:
            raise SystemExit(
                f"--old-from 行数不一致: {len(old_values)} vs {stats['rows']} ({old_from})"
            )
        _, target_acc = _read_tsv_column(path, "Accession")
        _, source_acc = _read_tsv_column(old_from, "Accession")
        if target_acc is not None and source_acc is not None and target_acc != source_acc:
            raise SystemExit(f"--old-from 行顺序/Accession 不一致: {old_from}")
        _, existing_old = _read_tsv_column(path, "Nuc_Completeness_Old")
        if existing_old == old_values:
            print("   对照列 Nuc_Completeness_Old 已是最新，跳过新增")
        else:
            extra = {"Nuc_Completeness_Old": old_values}
            print("   新增对照列: Nuc_Completeness_Old（修复前值）")

    needs_write = bool(stats["changed"]) or extra is not None
    if apply and needs_write:
        if stats["changed"]:
            os.makedirs(audit_dir, exist_ok=True)
            stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            audit_path = os.path.join(audit_dir, f"completeness_repair_{stats['file']}_{stamp}.tsv")
            audit_cols = [
                c for c in [
                    "Accession", "Taxid", "Species_ICTV", "Segment_std", "Category",
                    "Length", "GenBank_Title",
                ] if c in work.columns
            ]
            changed.select(
                audit_cols
                + [
                    pl.col("_c").alias("Old_Completeness"),
                    pl.col("_final").alias("New_Completeness"),
                    pl.col("_rule").alias("Rule"),
                    pl.col("_gmed").alias("Group_Median_Length"),
                    pl.col("_gn").alias("Group_N"),
                ]
            ).write_csv(audit_path, separator="\t")
            print(f"   审计表: {audit_path}")

            if stats["review"]:
                review_path = os.path.join(
                    audit_dir, f"completeness_review_{stats['file']}_{stamp}.tsv"
                )
                work.filter(pl.col("_review")).select(
                    audit_cols
                    + [
                        pl.col("_c").alias("Completeness"),
                        pl.lit("complete + 无节段标签 + 长度<80%组中位数；可能是多组分混组，需人工确认")
                        .alias("Review_Reason"),
                        pl.col("_gmed").alias("Group_Median_Length"),
                        pl.col("_gn").alias("Group_N"),
                    ]
                ).sort("Length").write_csv(review_path, separator="\t")
                print(f"   复核表: {review_path}")

        # 服务器上 data/site/Plant_Virus_Full.Info.tsv 可能是 run_all.sh 建的软链接
        # （→ E-metadata/Plant_Virus_Full.Info.tsv）。os.replace 会替换软链接本身，
        # 先 realpath 解析到真实文件，避免把链接写坏、真实数据没更新。
        target = os.path.realpath(path)
        bak = _backup_path(target)
        shutil.copy2(target, bak)
        write_line_preserving(target, work["_final"].to_list(), extra=extra)
        print(f"   备份: {bak}")
        print(f"   已写盘: {target}" + (f" (symlink: {path})" if target != os.path.abspath(path) else ""))
    elif apply:
        print("   无改动，跳过写盘")

    return stats


def main() -> int:
    ap = argparse.ArgumentParser(
        description="完整度字段双向矫正（默认干跑；--apply 先备份再写盘）"
    )
    ap.add_argument("--data-dir", default=DEFAULT_DATA_DIR)
    ap.add_argument("--files", nargs="*", default=None,
                    help="要处理的 TSV；默认在 data-dir 下处理 5 个 Full/Ref 层文件")
    ap.add_argument("--apply", action="store_true", help="写盘（先备份 .bak.<stamp>）")
    ap.add_argument("--keep-nearly", action="store_true",
                    help="不降级标题含 nearly/almost 的记录（仍降级 partial/incomplete/truncated）")
    ap.add_argument("--no-length-audit", action="store_true", help="关闭规则4（长度截短降级）")
    ap.add_argument("--demote-unlabeled", action="store_true",
                    help="严格口径：无节段标签的原始 complete 也按长度降级（默认只写复核表）")
    ap.add_argument("--length-ratio", type=float, default=0.8,
                    help="规则4 长度阈值：低于同组中位数的比例（默认 0.8）")
    ap.add_argument("--gene-length-ratio", type=float, default=0.9,
                    help="规则3 基因级标题的长度匹配阈值（默认 0.9）")
    ap.add_argument("--min-group", type=int, default=3, help="规则4 组内最少完整记录数（默认 3）")
    ap.add_argument("--min-median", type=int, default=800,
                    help="规则4 组中位数下限 nt（默认 800，排除类病毒等小基因组）")
    ap.add_argument("--audit-dir", default=None,
                    help="审计表目录（默认 src/db_builder/prepare/reports）")
    ap.add_argument("--old-from", default=None,
                    help="从修复前文件读取 Nuc_Completeness，新增对照列 Nuc_Completeness_Old "
                         "（要求行数/Accession 顺序一致；配合单个 --files 使用）")
    ap.add_argument("--exclusions", default=EXCLUSIONS_DEFAULT,
                    help="人工/BLAST 复核结论表（默认 data/completeness_exclusions.tsv；"
                         "Accession + Action=force_partial/force_complete）")
    ap.add_argument("--no-exclusions", action="store_true", help="忽略复核结论表")
    args = ap.parse_args()

    if args.files:
        paths = [f if os.path.isabs(f) else os.path.join(args.data_dir, f) for f in args.files]
    else:
        paths = [os.path.join(args.data_dir, f) for f in DEFAULT_FILES]

    audit_dir = args.audit_dir or os.path.join(HERE, "reports")
    kwargs = dict(
        length_ratio=args.length_ratio,
        gene_length_ratio=args.gene_length_ratio,
        min_group=args.min_group,
        min_median=args.min_median,
        keep_nearly=args.keep_nearly,
        demote_unlabeled=args.demote_unlabeled,
    )
    if args.no_length_audit:
        kwargs["length_ratio"] = 0.0

    if args.old_from and len(paths) != 1:
        raise SystemExit("--old-from 一次只能配一个 --files 目标（行数/Accession 需一一对应）")

    exclusions = {} if args.no_exclusions else load_exclusions(args.exclusions)
    if exclusions:
        print(f"复核结论表: {len(exclusions)} 条 ({args.exclusions})")

    total = {"changed": 0, "up": 0, "down": 0}
    missing = []
    for path in paths:
        if not os.path.exists(path):
            missing.append(path)
            continue
        st = repair_file(path, args.apply, audit_dir, old_from=args.old_from,
                         exclusions=exclusions, **kwargs)
        for key in total:
            total[key] += st.get(key, 0)

    if missing:
        print("\n-- 跳过（不存在）:")
        for path in missing:
            print(f"   {path}")

    print(
        f"\n完成: 净变化 {total['changed']:,} 行 "
        f"(complete↑ {total['up']:,} / complete↓ {total['down']:,})。"
        + ("" if args.apply else " [干跑模式，未写盘；加 --apply 生效]")
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
