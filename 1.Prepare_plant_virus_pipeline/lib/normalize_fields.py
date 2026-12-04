#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""normalize_fields.py — 字段规范层：节段名 / 非节段 / 分子类型

范围限定（2026-11-12 用户指定）：
  只规范这三项，不触碰 Category 判定、基线、属长、merge 闸门等其他逻辑。

一、节段名（Segment_std）
  在 lib/build_segment_canonical.py 已有的「core 身份 + 不降级 + 信息不丢失」
  基础上，补一条它没有的规则：**按属统一风格**（原实现按 物种/Taxid 统一，
  导致同一属内并存两套写法，如 Fijivirus fijiense 用 RNA1-10、Fijivirus boryzae
  用 S1-S10）。

  只做「core 可保全」的合并，跨族语义映射（如 Tospovirus RNA1→L）不自动改，仅报告：
    - NUM# → 属内主导风格（3 → RNA3 / S3 / DNA-? ）
    - RNA# ↔ S#（数字 core 相同，如 RNA7 ↔ S7）
    - 裸字母 A/B/I/C… → 属内主导为 DNA# 时补前缀（A → DNA-A）
    - dsRNA# → 属内主导为 dsRNA# 或 RNA#（数字 core 相同）
  明确不处理（进报告待人工）：
    - OTHER 里的注释性标签（CP、RA11、含 ; 或 ( 的值）→ 视为非段名，置空并记录
    - LETTER ↔ RNA#/S# 这类需要「第几段」语义的跨族映射
    - 卫星组分（SAT#/DNA-U#）与主基因组组分并存，二者不互相归一

二、非节段（NonSegmented_*）
  规范表达 = Category 前缀为 NonSegmented_ 且 Segment 与 Segment_std 均为空。
  本脚本只校验并报告违例（不修改 Category，避免越界）。

三、分子类型（Molecule_Type2）
  唯一派生函数：Molecule_type → DNA/RNA。原实现分散在
  U1_incremental_update.py:_norm_mol_type2 与 V1_vmr_directed_collect.py:norm_mol，
  且 Type2 还会被「物种内继承」覆写，实测 23 条与原始值冲突
  （如 ssRNA(-) 被标成 DNA）。本脚本以 Molecule_type 为准重算；
  Molecule_type 为 unknown/空时保留现值并标 inherited。

用法：
  python lib/normalize_fields.py --info ../../docs/data/Plant_Virus_Ref.Info.tsv --dry-run
  python lib/normalize_fields.py --info ../../docs/data/Plant_Virus_Ref.Info.tsv --apply
"""
from __future__ import annotations

import argparse
import collections
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import build_segment_canonical as B  # noqa: E402  段名文法唯一实现

# 属内允许互相合并的风格族（core 数字/字母可原样保留）
FAMILY_SAFE = [{"NUM#", "RNA#", "S#", "dsRNA#", "DNA#"}]

# 明确是非段名的注释性标签（大小写不敏感，整串匹配）
NOT_A_SEGMENT = {"cp", "hsp70", "pathogroup", "rep", "mp", "coat protein",
                 "polyprotein", "replicase", "movement protein"}

# 裸字母的确认别名（同 merge_to_ref._seg_key 与 ICTV 组分写法）
BARE_LETTER_ALIAS = {"A": "DNA-A", "B": "DNA-B", "I": "DNA-A"}

# accession 样式（NC_002050.1 / AB123456 / KX1234567）
_ACC_STYLE = re.compile(r"^[A-Z]{1,2}[_ ]?\d{4,}")


def mol_type2(raw: str) -> str:
    """Molecule_type → DNA/RNA。与 U1._norm_mol_type2 同口径，但作为唯一实现。"""
    v = (raw or "").strip()
    if not v or v.lower() == "unknown":
        return ""
    if "DNA" in v:
        return "DNA"
    if "RNA" in v.upper():
        return "RNA"
    return ""


def core_style(value: str):
    st, core = B.parse_label(value)
    return st, core


def main():
    ap = argparse.ArgumentParser(description="节段名 / 非节段 / 分子类型 规范层")
    ap.add_argument("--info", required=True)
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--out-dir", default=None)
    args = ap.parse_args()

    import polars as pl

    df = pl.read_csv(args.info, separator="\t", infer_schema_length=0,
                     truncate_ragged_lines=True, quote_char=None)
    cols = list(df.columns)
    rows = df.to_dicts()
    out_dir = args.out_dir or os.path.dirname(os.path.abspath(args.info))

    def g(r, k):
        return (r.get(k) or "").strip()

    # ── 1. 属内主导风格（仅统计可解析、非注释标签的写法） ──
    gen_style = collections.defaultdict(collections.Counter)
    for r in rows:
        ge, s = g(r, "VMR_Genus"), g(r, "Segment_std")
        if not ge or not s:
            continue
        st, _ = core_style(s)
        if st and st != "OTHER":
            gen_style[ge][st] += 1
    dom = {ge: c.most_common(1)[0][0] for ge, c in gen_style.items() if c}

    fix_seg, drop_seg, report_cross, viol_nonseg = [], [], [], []
    for r in rows:
        acc = g(r, "Accession")
        ge = g(r, "VMR_Genus")
        cat = g(r, "Category")
        s = g(r, "Segment_std")
        raw = g(r, "Segment")

        # ── 二、非节段校验 ──
        if cat.startswith("NonSegmented") and (s or raw):
            viol_nonseg.append({"Accession": acc, "Species": g(r, "Species_ICTV"),
                                "Category": cat, "Segment": raw, "Segment_std": s})
            continue  # 不越界改 Category，仅记录

        if not s:
            continue

        st, core = core_style(s)

        # 防线：Segment_std 被写成了 accession（如 NC_002050.1）而 Segment 是正常段名时，
        # 以 Segment 为准重建。实测 Ref 里曾出现 3 条（Orthotospovirus tomatomaculae 的 L/M/S）。
        if _ACC_STYLE.match(s) and raw and not _ACC_STYLE.match(raw):
            r["Segment_std"] = raw
            fix_seg.append({"Accession": acc, "Genus": ge, "Before": s,
                            "After": raw, "Rule": "accession-like→Segment"})
            continue

        # 注释性标签 → 非段名
        if s.strip().lower() in NOT_A_SEGMENT or ";" in s or "(" in s:
            r["Segment_std"] = ""
            drop_seg.append({"Accession": acc, "Species": g(r, "Species_ICTV"),
                             "Segment_std": s, "Reason": "annotation-label"})
            continue

        # 裸字母（无 DNA/RNA 前缀）→ 属内主导为 DNA# 时补前缀
        # 只对已确认的别名做映射：A→DNA-A、B→DNA-B、I→DNA-A
        # （I 是 begomovirus DNA-A 的旧写法，同 merge_to_ref._seg_key 的约定）。
        # 其余字母不猜，转人工。
        if st == "OTHER" and len(s) == 1 and s.isalpha():
            if dom.get(ge) == "DNA#" and s.upper() in BARE_LETTER_ALIAS:
                new = BARE_LETTER_ALIAS[s.upper()]
                r["Segment_std"] = new
                fix_seg.append({"Accession": acc, "Genus": ge, "Before": s,
                                "After": new, "Rule": "bare-letter→DNA#"})
                continue
            report_cross.append({"Accession": acc, "Genus": ge, "Segment_std": s,
                                 "Dominant": dom.get(ge, ""),
                                 "Reason": "bare-letter 无确认别名/属主导非 DNA#"})
            continue

        if st == "OTHER":
            report_cross.append({"Accession": acc, "Genus": ge, "Segment_std": s,
                                 "Dominant": dom.get(ge, ""), "Reason": "无法解析为段名"})
            continue

        d = dom.get(ge)
        if not d or d == st:
            continue
        # 跨族（如 LETTER ↔ RNA#）需要「第几段」语义，不自动改
        same_family = any(st in fam and d in fam for fam in FAMILY_SAFE)
        if not same_family:
            report_cross.append({"Accession": acc, "Genus": ge, "Segment_std": s,
                                 "Dominant": d, "Reason": "跨族映射需人工"})
            continue
        # 沿用 build_segment_canonical 的「不降级」原则：只允许平级或升级改写。
        # 例：dsRNA1(rank 4) → RNA1(rank 3) 会丢掉 dsRNA 这一信息，必须拦。
        if B.RANK.get(d, 0) < B.RANK.get(st, 0):
            report_cross.append({"Accession": acc, "Genus": ge, "Segment_std": s,
                                 "Dominant": d,
                                 "Reason": f"降级改写被拒({st} rank{B.RANK.get(st,0)} > {d} rank{B.RANK.get(d,0)})"})
            continue
        new = B.render(d, core)
        if new and new != s:
            r["Segment_std"] = new
            fix_seg.append({"Accession": acc, "Genus": ge, "Before": s,
                            "After": new, "Rule": f"{st}→{d}"})

    # ── 3. 分子类型重算 ──
    fix_mol, keep_inherited = [], []
    for r in rows:
        raw = g(r, "Molecule_type")
        cur = g(r, "Molecule_Type2")
        exp = mol_type2(raw)
        if not exp:
            if cur:
                keep_inherited.append({"Accession": g(r, "Accession"),
                                       "Molecule_type": raw or "(空)", "Kept": cur})
            continue
        if cur != exp:
            r["Molecule_Type2"] = exp
            fix_mol.append({"Accession": g(r, "Accession"), "Molecule_type": raw,
                            "Before": cur, "After": exp})

    # ── 报告 ──
    os.makedirs(out_dir, exist_ok=True)
    sfx = ".dryrun" if (args.dry_run and not args.apply) else ""
    rep = os.path.join(out_dir, f"field_normalize_report{sfx}.md")
    det = os.path.join(out_dir, f"field_normalize_detail{sfx}.tsv")
    with open(rep, "w", encoding="utf-8") as f:
        f.write("# 字段规范层报告（节段名 / 非节段 / 分子类型）\n\n")
        f.write(f"- 输入：`{os.path.basename(args.info)}`，{len(rows)} 行 × {len(cols)} 列\n")
        f.write(f"- 属内主导风格：{len(dom)} 个属有段名\n\n")
        f.write("| 项目 | 条数 |\n|---|---:|\n")
        f.write(f"| 节段名按属统一 | {len(fix_seg)} |\n")
        f.write(f"| 注释性标签置空（非段名） | {len(drop_seg)} |\n")
        f.write(f"| 跨族/无法解析（待人工） | {len(report_cross)} |\n")
        f.write(f"| 非节段却带段名（违例，仅报告） | {len(viol_nonseg)} |\n")
        f.write(f"| 分子类型重算 | {len(fix_mol)} |\n")
        f.write(f"| 分子类型保留继承值（raw=unknown/空） | {len(keep_inherited)} |\n\n")
        if fix_seg:
            f.write("## 节段名统一分布\n\n")
            for k, v in collections.Counter(x["Rule"] for x in fix_seg).most_common():
                f.write(f"- `{k}`：{v}\n")
            f.write("\n## 按属统计\n\n")
            for k, v in collections.Counter(x["Genus"] for x in fix_seg).most_common(15):
                f.write(f"- {k}：{v}\n")
            f.write("\n")
        if report_cross:
            f.write("## 待人工确认（跨族映射/无法解析）\n\n")
            for k, v in collections.Counter((x["Genus"], x["Reason"]) for x in report_cross).most_common(15):
                f.write(f"- {k[0]}｜{k[1]}：{v}\n")
            f.write("\n")
    with open(det, "w", encoding="utf-8", newline="") as f:
        f.write("Issue\tAccession\tGenus\tBefore\tAfter\tRule\n")
        for x in fix_seg:
            f.write(f"segment\t{x['Accession']}\t{x['Genus']}\t{x['Before']}\t{x['After']}\t{x['Rule']}\n")
        for x in drop_seg:
            f.write(f"drop\t{x['Accession']}\t\t{x['Segment_std']}\t\t{x['Reason']}\n")
        for x in report_cross:
            f.write(f"review\t{x['Accession']}\t{x['Genus']}\t{x['Segment_std']}\t\t{x['Reason']}|dom={x['Dominant']}\n")
        for x in fix_mol:
            f.write(f"moltype\t{x['Accession']}\t\t{x['Molecule_type']}:{x['Before']}\t{x['After']}\t3→2 归一\n")

    print(f"节段名统一 {len(fix_seg)} | 注释标签置空 {len(drop_seg)} | "
          f"待人工 {len(report_cross)} | 非节段违例 {len(viol_nonseg)} | "
          f"分子类型重算 {len(fix_mol)} | 保留继承 {len(keep_inherited)}")
    print(f"报告 → {rep}")
    print(f"明细 → {det}")

    if args.apply and not args.dry_run:
        import shutil, datetime
        bak = f"{args.info}.bak.fields.{datetime.datetime.now():%Y%m%d_%H%M%S}"
        shutil.copy2(args.info, bak)
        pl.DataFrame(rows, schema={c: pl.Utf8 for c in cols}).select(cols).write_csv(
            args.info, separator="\t", quote_style="never")
        print(f"备份 → {bak}")
        print(f"已就地写回 → {args.info}")
    elif args.dry_run:
        print("（dry-run，未写文件）")


if __name__ == "__main__":
    main()
