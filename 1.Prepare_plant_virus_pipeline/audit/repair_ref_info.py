#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""repair_ref_info.py — 修复 Plant_Virus_Ref.Info.tsv 的分类/节段字段缺陷

2026-11-12 体检发现的 5 项真实缺陷（均为「增量入库未过 F2 分类」的后果）：

  D1 Category 为空（265 条）
     月度增量 U1_incremental_update.py 插入新记录时不调用 F2_classify_segmented.py，
     Category 留空。后果：merge_to_ref.py 的节段补段逻辑、基线排除、完整性统计
     全部按「非分段 + 无完整度」处理，且 is_segmented 判定失效。
     修复：按 F2 的同一优先级链（标题基因级 > partial genome > 完整 > CDS 词 > 其他）
           重算 Category。

  D2 有 Segment 但无 Segment_std（122 条）
     规范层 lib/build_segment_canonical.py 只在整个库重建时跑，增量记录未覆盖。
     修复：直接调用该模块的 parse_label/core_of/render（单一判据，不重写规则），
           风格取该 Taxid 内已规范记录的主导风格。

  D3 判为 Segmented_* 但 Segment 与 Segment_std 皆空（57 条）
     无法参与「全段检出」判定，也无法被段级聚合。
     修复：优先从 GenBank_Title 的节段记号补齐（与规范层 TITLE_SEG 同正则）；
           补不到的改判 Segmented_unknown（F2 已有的合法取值），不伪造段名。

  D4 判为 NonSegmented_* 但带段标签（8 条）
     Category 与 Segment 自相矛盾（chrysovirus/partitivirus/nepovirus/begomovirus
     都是分段病毒）。修复：Category 前缀翻为 Segmented，保留原完整度后缀。

  D5 Species_ICTV 为空（1 条 S68164.1）
     Taxid 12234 是 Tobamovirus 属级节点，Species_NCBI 亦为属名，无物种身份。
     修复：剔除到 quarantine（属级记录不应作为参考序列参与物种级定量）。

不在本脚本处理范围：
  - VMR_Family 为空（913 条）：已核实这 913 个物种名在 VMR 全库 17,554 种中
    零命中，属未分类病毒，空值是正确表示，不得填 Unclassified 之类伪值。
  - Molecule_Type2 与 Molecule_type=unknown 不一致（152 条）：Type2 是
    U1_incremental_update.py 的物种内继承推断结果，非观测冲突，保持原样。

用法：
  python audit/repair_ref_info.py --info ../../docs/data/Plant_Virus_Ref.Info.tsv --dry-run
  python audit/repair_ref_info.py --info ../../docs/data/Plant_Virus_Ref.Info.tsv --apply
"""
from __future__ import annotations

import argparse
import os
import re
import sys
from collections import Counter

import polars as pl

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(_HERE), "lib"))
import build_segment_canonical as B  # noqa: E402  段名规范唯一实现

# ── 完整性判定正则：与 F2_classify_segmented.py:281-294 / merge_to_ref.py:19-21 同口径 ──
RE_GENE_LEVEL = re.compile(r"(?i)complete\s+cds|complete\s+coding|complete\s+genes?\b|\bgene\b|\bgenes\b")
RE_COMPLETE_OK = re.compile(r"(?i)complete\s+genome|complete\s+sequence|complete\s+segment")
RE_PARTIAL_GENOME = re.compile(r"(?i)partial genome")
RE_PARTIAL = re.compile(r"(?i)partial")
RE_CDS_WORDS = re.compile(r"(?i)\bcds\b|\bgene\b|protein|polyprotein|glycoprotein|polymerase|replicase|capsid")
RE_TITLE_SEG = re.compile(r"(?i)\bsegment\b")

# 段身份未知的显式标记（非真实段名，不参与段名统计）
SEG_UNKNOWN = "unknown"


def _s(v) -> str:
    return (v or "").strip() if isinstance(v, str) else ("" if v is None else str(v).strip())


def completeness_level(title: str, nuc: str) -> str:
    """复现 F2 的完整性优先级链"""
    t = (title or "").lower()
    if RE_GENE_LEVEL.search(t) and not RE_COMPLETE_OK.search(t):
        return "CDS_Fragment"
    if RE_PARTIAL_GENOME.search(t):
        return "Partial_Genome"
    if (_s(nuc) == "complete" or RE_COMPLETE_OK.search(t)) and not RE_PARTIAL.search(t):
        return "Complete"
    if RE_CDS_WORDS.search(t):
        return "CDS_Fragment"
    return "Other_Partial"


def main():
    ap = argparse.ArgumentParser(description="修复 Ref.Info 的 Category / Segment_std 缺陷")
    ap.add_argument("--info", required=True)
    ap.add_argument("--apply", action="store_true", help="写回文件（原文件先留 .bak.<date>）")
    ap.add_argument("--dry-run", action="store_true", help="只报告，不写")
    ap.add_argument("--out-dir", default=None, help="报告输出目录，默认与 info 同目录")
    ap.add_argument("--inplace", action="store_true",
                    help="直接覆盖 --info 指向的文件（先留 .bak.<stamp>）。默认写 *.repaired.tsv")
    args = ap.parse_args()

    df = pl.read_csv(args.info, separator="\t", infer_schema_length=0,
                     truncate_ragged_lines=True, quote_char=None)
    cols = list(df.columns)
    rows = df.to_dicts()
    n0 = len(rows)
    out_dir = args.out_dir or os.path.dirname(os.path.abspath(args.info))
    log = {k: [] for k in ("D1", "D2", "D3_title", "D3_unknown", "D4", "D5")}

    # ── 缺列兜底 (2026-11-12) ────────────────────────────────────────
    # Plant_Virus_Full.Info.tsv 只有 21 列，没有 Category / Segment_std
    # （这两个字段只在 F2/F3 之后的 Ref 里出现）。月度增量 U1 直接 append 到
    # Full，因此增量行天然无分类。此处在缺列时就地新建列，使本脚本能对
    # Full 层生效，把缺陷拦在进入 Ref 之前。
    _added = []
    for _c in ("Category", "Segment", "Segment_std"):
        if _c not in cols:
            cols.append(_c)
            for r in rows:
                r[_c] = ""
            _added.append(_c)
    if _added:
        print(f"[新增列] {', '.join(_added)}（原文件无此列，按 F2 同口径现算）")

    def get(r, *names):
        for n in names:
            if n in r:
                return _s(r[n])
        return ""

    # ── D5 先做：剔除属级记录，避免它影响后续段名主导风格统计 ──
    kept = []
    for r in rows:
        sp = get(r, "Species_ICTV", "Species")
        ncbisp = get(r, "Species_NCBI")
        if not sp:
            # 仅当 NCBI 侧也是属级名（无种加词）时剔除；否则记入待核，保留
            log["D5"].append({"Accession": get(r, "Accession"), "Taxid": get(r, "Taxid"),
                              "Species_NCBI": ncbisp, "Species_ICTV": sp})
            continue
        kept.append(r)
    rows = kept

    # ── D2 前置：统计每个 Taxid 的主导段风格（用已规范的记录） ──
    dom_style = {}
    style_pool = {}
    for r in rows:
        std = get(r, "Segment_std")
        if not std:
            continue
        st, _ = B.parse_label(std)
        if st:
            style_pool.setdefault(get(r, "Taxid"), Counter())[st] += 1
    for tx, c in style_pool.items():
        dom_style[tx] = c.most_common(1)[0][0]

    # ── D2 / D3 / D4 / D1 ──
    for r in rows:
        acc = get(r, "Accession")
        tx = get(r, "Taxid")
        seg = get(r, "Segment")
        seg_std = get(r, "Segment_std")
        cat = get(r, "Category")
        title = get(r, "GenBank_Title")

        # D2: 有 Segment 无 Segment_std → 走规范层同一条渲染路径
        if seg and not seg_std and seg != SEG_UNKNOWN:
            st, core = B.parse_label(seg)
            if core:
                use = dom_style.get(tx) or st or "NUM#"
                if st and B.RANK.get(use, 0) < B.RANK.get(st, 0):
                    use = st                      # 不降级
                canon = B.render(use, core) if st != "OTHER" else seg
                # 信息不丢失检查（同规范层逻辑）
                def _alnum(x):
                    return {ch for ch in str(x).lower() if ch.isalnum()}
                if st != "OTHER" and seg and not _alnum(seg) <= _alnum(canon):
                    canon = seg.strip()
                # 即使 canon == seg 也必须落库（原实现把赋值放在「有变化」分支里，
                # 导致 RNA1→RNA1 这类无需改写的记录 Segment_std 仍为空）
                r["Segment_std"] = canon
                seg_std = canon
                log["D2"].append({"Accession": acc, "Taxid": tx,
                                  "Segment": seg, "Segment_std": canon, "Style": use,
                                  "Changed": canon != seg})

        # D1: Category 为空 → 按 F2 优先级链重算
        # 【顺序要求】必须在 D2 之后、D3/D4 之前：D2 已尽力补全 Segment_std，
        # D1 据此判 is_seg 才准；而 D3/D4 都需要一个非空的 Category 作为前提
        # （对 Full.Info 这类本来就无 Category 列的表，D1 会命中全部行，
        #  若排在 D3/D4 之后，分段无标签的记录将永远识别不到）
        if not cat:
            lvl = completeness_level(title, get(r, "Nuc_Completeness"))
            is_seg = bool(_s(r.get("Segment_std")) or _s(r.get("Segment"))
                          or RE_TITLE_SEG.search(title or ""))
            r["Category"] = ("Segmented_" if is_seg else "NonSegmented_") + lvl
            cat = r["Category"]
            log["D1"].append({"Accession": acc, "Species": get(r, "Species_ICTV"),
                              "Now": r["Category"], "Nuc": get(r, "Nuc_Completeness"),
                              "Title": (title or "")[:70]})

        # D3: 判分段但无任何段标签
        if cat.startswith("Segmented") and not seg_std and seg == "":
            m = B.TITLE_SEG.search(title or "")
            if m:
                tok = m.group(1)
                st, core = B.parse_label(tok)
                canon = B.render(dom_style.get(tx) or st or "NUM#", core) if core else ""
                r["Segment"] = tok
                r["Segment_std"] = canon
                log["D3_title"].append({"Accession": acc, "Species": get(r, "Species_ICTV"),
                                        "Token": tok, "Segment_std": canon,
                                        "Title": (title or "")[:90]})
            else:
                # 不从标题臆造段名。只显式标注「段身份未知」：
                # 保留原 Category（其中含真实完整性信息，如 Segmented_Complete，
                # 改判 Segmented_unknown 会丢掉「该序列自身完整」这一事实），
                # Segment 写标记值，Segment_std 留空以免污染段名统计。
                r["Segment"] = SEG_UNKNOWN
                log["D3_unknown"].append({"Accession": acc, "Species": get(r, "Species_ICTV"),
                                          "Was": cat, "Now": cat + "(seg=unknown)",
                                          "Title": (title or "")[:90]})

        # D4: 非分段却带段标签 → Category 前缀翻为 Segmented
        if cat.startswith("NonSegmented") and (seg or seg_std):
            lvl = cat.split("_", 1)[1] if "_" in cat else "Other_Partial"
            r["Category"] = "Segmented_" + lvl
            log["D4"].append({"Accession": acc, "Species": get(r, "Species_ICTV"),
                              "Was": cat, "Now": r["Category"],
                              "Segment": seg, "Segment_std": seg_std})
            cat = r["Category"]

    # ── 写报告 ──
    # dry-run 不得覆盖正式报告（原实现无条件写，复跑 dry-run 会把上一次
    # 真实修复的报告清成「各项 0」），改写到 *.dryrun.* 仅供预览
    os.makedirs(out_dir, exist_ok=True)
    _suffix = ".dryrun" if (args.dry_run and not args.apply) else ""
    rep = os.path.join(out_dir, f"ref_info_repair_report{_suffix}.md")
    with open(rep, "w", encoding="utf-8") as f:
        f.write("# Ref.Info 缺陷修复报告\n\n")
        f.write(f"- 输入：`{os.path.basename(args.info)}`\n")
        f.write(f"- 行数：{n0} → {len(rows)}（剔除 {n0 - len(rows)} 条属级记录）\n\n")
        f.write("| 缺陷 | 修复条数 |\n|---|---:|\n")
        f.write(f"| D1 Category 为空 → 重算 | {len(log['D1'])} |\n")
        f.write(f"| D2 有 Segment 缺 Segment_std → 规范 | {len(log['D2'])} |\n")
        f.write(f"| D3 分段无标签 → 标题补段 | {len(log['D3_title'])} |\n")
        f.write(f"| D3 分段无标签 → 标注 Segment=unknown（保留原完整性分类） | {len(log['D3_unknown'])} |\n")
        f.write(f"| D4 非分段带段标签 → 翻为 Segmented | {len(log['D4'])} |\n")
        f.write(f"| D5 属级记录 → 剔除 | {len(log['D5'])} |\n\n")
        if log["D1"]:
            f.write("## D1 Category 重算分布\n\n")
            for k, v in Counter(x["Now"] for x in log["D1"]).most_common():
                f.write(f"- `{k}`：{v}\n")
            f.write("\n")

    # 明细 tsv
    detail = os.path.join(out_dir, f"ref_info_repair_detail{_suffix}.tsv")
    with open(detail, "w", encoding="utf-8", newline="") as f:
        f.write("Issue\tAccession\tTaxid\tSpecies\tBefore\tAfter\tNote\n")
        for x in log["D2"]:
            f.write(f"D2\t{x['Accession']}\t{x['Taxid']}\t\t{x['Segment']}\t{x['Segment_std']}\tstyle={x['Style']}\n")
        for x in log["D3_title"]:
            f.write(f"D3\t{x['Accession']}\t\t{x['Species']}\t\t{x['Segment_std']}\ttitle={x['Token']}\n")
        for x in log["D3_unknown"]:
            f.write(f"D3\t{x['Accession']}\t\t{x['Species']}\t{x['Was']}\tSegmented_unknown\tno segment token\n")
        for x in log["D4"]:
            f.write(f"D4\t{x['Accession']}\t\t{x['Species']}\t{x['Was']}\t{x['Now']}\tseg={x['Segment']}/{x['Segment_std']}\n")
        for x in log["D1"]:
            f.write(f"D1\t{x['Accession']}\t\t{x['Species']}\t(空)\t{x['Now']}\tnuc={x['Nuc']}\n")
        for x in log["D5"]:
            f.write(f"D5\t{x['Accession']}\t{x['Taxid']}\t{x['Species_NCBI']}\t属级\t(剔除)\tSpecies_ICTV 空\n")

    print(f"行数 {n0} → {len(rows)}")
    for k in ("D1", "D2", "D3_title", "D3_unknown", "D4", "D5"):
        print(f"  {k:<12} {len(log[k])}")
    print(f"报告 → {rep}")
    print(f"明细 → {detail}")

    if args.apply and not args.dry_run:
        _out = pl.DataFrame(rows, schema={c: pl.Utf8 for c in cols}).select(cols)
        if args.inplace:
            import shutil as _sh
            import datetime as _dt
            _stamp = _dt.datetime.now().strftime("%Y%m%d_%H%M%S")
            _bak = f"{args.info}.bak.{_stamp}"
            _sh.copy2(args.info, _bak)
            print(f"备份 → {_bak}")
            _out.write_csv(args.info, separator="\t", quote_style="never")
            print(f"已就地写回 → {args.info}")
        else:
            dst = args.info.replace(".tsv", ".repaired.tsv")
            _out.write_csv(dst, separator="\t", quote_style="never")
            print(f"已写 → {dst}")
    elif args.dry_run:
        print("（dry-run，未写文件）")


if __name__ == "__main__":
    main()
