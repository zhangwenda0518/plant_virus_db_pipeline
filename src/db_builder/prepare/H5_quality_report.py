#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""H5_quality_report.py — 注释层月度体检（"注释率摊薄"监控）

背景：每月都有新病毒入库，新记录的注释质量普遍低于历史记录
（ANNOTATION_REPORT_20261029：2020 年后提交的 CDS 假定蛋白比例明显升高）。
只看"总注释率"会被新数据拖低却看不出原因，所以本报告固定输出：

  1) 整体：CDS 总数 / 假定蛋白数 / 假定蛋白率 / 规范注释覆盖率 / 冲突数
  2) 分档：evidence_tier 分布、function_source 分布（新方法贡献了多少）
  3) 42 科基线（crosswalk In_strict_baseline=1）逐科：CDS 数、假定率、规范覆盖率，
     并与上一份 audit 报告对比（每科 ±pp）；42 科内 vs 科外的假定率对比
  4) 分类覆盖：42 科 / 200 属 / 2,637 种（Ref 级 98.x% 口径，取自 crosswalk 自己的
     Ref_records 列，不靠名字 join——见下方"改名物种"说明）
  5) 新族：families.tsv 里 ICTV 科标签为空的 cluster（新族候选）+ H2 本轮 novel_cluster
  6) 结论：假定率上升 >2pp / 规范覆盖下降 >1pp / 冲突增长 >10% 时给 WARN

产出（reports/）
   protein_annotation_audit_<date>.tsv   机器可读（section/scope/key/value/prev/delta）
   protein_annotation_audit_<date>.md    人读（含判读与阈值）
退出码：0（warn-only；加 --strict 且有 FAIL 才返回 1）——月度作业永不因此中断。

数据源优先级：analysis/protein_annotation/cds_annot.tsv（Agent B 规范层）
              → 缺失时退回 analysis/hyp_protein/pv_cds_meta.tsv（老口径，标注 legacy）
"""
from __future__ import annotations

import argparse
import csv
import glob
import os
import re
import sys
from datetime import datetime
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent.parent.parent
PIPE = REPO / "src/db_builder/prepare"
DATA = Path(os.environ.get("PVDB_DATA", str(REPO / "data" / "site")))
PA_DIR = Path(os.environ.get("PA_ANNOT_DIR", str(REPO / "analysis" / "protein_annotation")))
STAGE = Path(os.environ.get("PA_STAGE", str(PIPE / "stage")))
REPORTS = Path(os.environ.get("PA_REPORTS", str(PIPE / "reports")))

CROSSWALK = DATA / "plant_virus_taxonomy_crosswalk.tsv"
LEGACY_META = REPO / "analysis" / "hyp_protein" / "pv_cds_meta.tsv"

HYP_PAT = re.compile(r"(hypothetical|uncharacteri[sz]ed|^unknown$|unknown protein|"
                     r"protein of unknown function)", re.I)

WARN_HYP_UP_PP = float(os.environ.get("PA_WARN_HYP_UP", "2.0"))
WARN_CANON_DOWN_PP = float(os.environ.get("PA_WARN_CANON_DOWN", "1.0"))
WARN_CONFLICT_GROWTH = float(os.environ.get("PA_WARN_CONFLICT_GROWTH", "0.10"))


def log(msg: str) -> None:
    print(f"[H5 {datetime.now().strftime('%H:%M:%S')}] {msg}", flush=True)


def read_tsv(path: Path) -> list:
    if not path.exists():
        return []
    with open(path, encoding="utf-8", errors="replace", newline="") as fh:
        return list(csv.DictReader(fh, delimiter="\t"))


def named(s: str) -> bool:
    s = (s or "").strip()
    return bool(s) and not HYP_PAT.search(s)


def pct(a: float, b: float) -> float:
    return round(100.0 * a / b, 2) if b else 0.0


# ═══════════════════════════════════════════════════════════
#  数据装载
# ═══════════════════════════════════════════════════════════

def load_cds(pa: Path) -> tuple:
    """→ (records, source_tag)。规范化成统一字段，兼容 Agent B 与老 meta 两种 schema。"""
    p = pa / "cds_annot.tsv"
    if p.exists():
        rows = read_tsv(p)
        recs = []
        for r in rows:
            recs.append({
                "key": r.get("key", ""),
                "accession": r.get("accession", ""),
                "family": (r.get("family") or "").strip(),
                "in_42fam": (r.get("in_42fam") or "").strip(),
                "verbatim": r.get("verbatim_function", ""),
                "canonical": r.get("canonical_function", ""),
                "source": (r.get("function_source") or "").strip(),
                "tier": (r.get("evidence_tier") or "").strip(),
                "family_id": (r.get("family_id") or "").strip(),
                "conflict": str(r.get("conflict", "0")).strip(),
            })
        return recs, "canonical(cds_annot.tsv)"
    if LEGACY_META.exists():
        rows = read_tsv(LEGACY_META)
        recs = []
        for r in rows:
            pid = (r.get("protein_id") or "").strip()
            acc = (r.get("accession") or "").strip()
            hyp = (r.get("hyp") or "").strip() == "1"
            prod = (r.get("product") or "").strip()
            recs.append({
                "key": f"{acc}|{pid}", "accession": acc,
                "family": (r.get("family") or "").strip(),
                "in_42fam": "",
                "verbatim": prod,
                "canonical": "" if hyp else prod,
                "source": "legacy_verbatim" if prod and not hyp else "none",
                "tier": "legacy",
                "family_id": "", "conflict": "0",
            })
        return recs, "legacy(pv_cds_meta.tsv)"
    return [], "none"


def load_families(pa: Path) -> list:
    return read_tsv(pa / "families.tsv")


def load_conflicts(pa: Path) -> list:
    return read_tsv(pa / "conflicts.tsv")


def load_crosswalk() -> list:
    return read_tsv(CROSSWALK)


def prev_audit(reports: Path, today_report: Path = None) -> dict:
    """读最近一份 audit TSV → {(section, scope, key): value}

    scope 必须进 key：`overall/all/cds_total` 与 `overall/in42/cds_total`
    同名不同义，只按 (section,key) 存会互相覆盖（曾把 8407 条基线外 CDS 当成全体）。
    """
    cands = [p for p in glob.glob(str(reports / "protein_annotation_audit_*.tsv"))
             if not today_report or Path(p).resolve() != today_report.resolve()]
    if not cands:
        return {}
    latest = max(cands, key=lambda p: os.path.getmtime(p))
    out = {}
    for r in read_tsv(Path(latest)):
        try:
            out[(r.get("section", ""), r.get("scope", ""), r.get("key", ""))] = \
                float(r.get("value", ""))
        except (TypeError, ValueError):
            continue
    out[("__meta__", "", "file")] = latest  # type: ignore[assignment]
    return out


# ═══════════════════════════════════════════════════════════
#  统计
# ═══════════════════════════════════════════════════════════

def compute(recs: list, families: list, conflicts: list, baseline_fams: list,
            baseline_genera: list, baseline_species: list, crosswalk: list) -> dict:
    top = lambda s: s.split(";")[0].strip() if s else ""  # noqa: E731
    total = len(recs)
    hyp = sum(1 for r in recs if HYP_PAT.search(r["verbatim"] or ""))
    canon = sum(1 for r in recs if (r["canonical"] or "").strip())
    conf = sum(1 for r in recs if r["conflict"] == "1") or max(0, len(conflicts))
    tiers, sources = {}, {}
    for r in recs:
        t = r["tier"] or "(none)"
        tiers[t] = tiers.get(t, 0) + 1
        s = r["source"] or "(none)"
        sources[s] = sources.get(s, 0) + 1

    fams = {}
    for r in recs:
        f = top(r["family"])
        if not f:
            continue
        d = fams.setdefault(f, {"cds": 0, "hyp": 0, "canon": 0})
        d["cds"] += 1
        if HYP_PAT.search(r["verbatim"] or ""):
            d["hyp"] += 1
        if (r["canonical"] or "").strip():
            d["canon"] += 1

    in42 = [r for r in recs if (r["in_42fam"] == "1") or (top(r["family"]) in baseline_fams)]
    out42 = [r for r in recs if r not in in42] if False else \
        [r for r in recs if not ((r["in_42fam"] == "1") or (top(r["family"]) in baseline_fams))]

    def rate(rs):
        return pct(sum(1 for r in rs if HYP_PAT.search(r["verbatim"] or "")), len(rs))

    fam_ids = {r["family_id"] for r in recs if r["family_id"].startswith("F") or
               re.match(r"^F\d{6}$", r["family_id"])}
    unlabeled = sum(1 for f in families
                    if not (f.get("families") or "").strip())
    fam_named = sum(1 for f in families
                    if named(f.get("consensus_function") or ""))

    cov = {"baseline_species": len(baseline_species),
           "species_ref_covered": sum(1 for r in crosswalk
                                      if r.get("In_strict_baseline") == "1"
                                      and r.get("Ref_records", "0") not in ("", "0")),
           "species_full_covered": sum(1 for r in crosswalk
                                       if r.get("In_strict_baseline") == "1"
                                       and r.get("Full_records", "0") not in ("", "0")),
           "species_complete_covered": sum(1 for r in crosswalk
                                           if r.get("In_strict_baseline") == "1"
                                           and r.get("Complete_records", "0") not in ("", "0")),
           "renamed_name_mismatch": sum(1 for r in crosswalk
                                        if r.get("In_strict_baseline") == "1"
                                        and (r.get("NCBI_Names") or "") != (r.get("Species_ICTV") or "")),
           "multi_taxid_rows": sum(1 for r in crosswalk
                                   if r.get("In_strict_baseline") == "1"
                                   and ";" in (r.get("NCBI_Taxids") or "")),
           }
    return {"total": total, "hyp": hyp, "canon": canon, "conf": conf,
            "tiers": tiers, "sources": sources, "fams": fams,
            "in42": {"n": len(in42), "hyp": rate(in42)},
            "out42": {"n": len(out42), "hyp": rate(out42)},
            "fam_ids": len(fam_ids), "families_rows": len(families),
            "families_unlabeled": unlabeled, "families_named": fam_named,
            "cov": cov,
            "baseline_fams": len(baseline_fams), "baseline_genera": len(baseline_genera)}


def new_family_candidates() -> dict:
    """H2 本轮 novel_cluster 统计（若 H2 跑过）。"""
    p = STAGE / "new_families.tsv"
    if not p.exists():
        return {"available": False, "novel_clusters": 0, "proteins": 0}
    rows = read_tsv(p)
    novel = {(r.get("family_id") or "") for r in rows
             if (r.get("family_source") or "") == "novel_cluster"}
    novel.discard("")
    return {"available": True, "novel_clusters": len(novel), "proteins": len(rows),
            "sources": _count(rows, "family_source")}


def _count(rows: list, col: str) -> dict:
    out = {}
    for r in rows:
        k = (r.get(col) or "(empty)")
        out[k] = out.get(k, 0) + 1
    return out


# ═══════════════════════════════════════════════════════════
#  输出
# ═══════════════════════════════════════════════════════════

def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="H5: 注释层月度体检（假定率摊薄监控）")
    p.add_argument("--annot-dir", default=str(PA_DIR))
    p.add_argument("--date", default=datetime.now().strftime("%Y%m%d"))
    p.add_argument("--reports-dir", default=str(REPORTS))
    p.add_argument("--strict", action="store_true", help="有 WARN 升级为 FAIL 时返回 1")
    args = p.parse_args(argv)
    annot = Path(args.annot_dir)
    reports = Path(args.reports_dir)
    reports.mkdir(parents=True, exist_ok=True)

    recs, src_tag = load_cds(annot)
    if not recs:
        log(f"SKIP 没有可审计的注释数据（{annot} 与 legacy meta 都不存在）")
        return 0
    families = load_families(annot)
    conflicts = load_conflicts(annot)
    crosswalk = load_crosswalk()

    base = [r for r in crosswalk if r.get("In_strict_baseline") == "1"]
    bfams = sorted({r["Family"] for r in base})
    bgenera = sorted({r["Genus"] for r in base if r.get("Genus")})
    bspecies = sorted({r["Species_ICTV"] for r in base if r.get("Species_ICTV")})
    log(f"数据源={src_tag} CDS={len(recs)} families={len(families)} 冲突行={len(conflicts)} "
        f"基线={len(bfams)}科/{len(bgenera)}属/{len(bspecies)}种")

    st = compute(recs, families, conflicts, bfams, bgenera, bspecies, crosswalk)
    prev = prev_audit(reports)
    prev_file = prev.pop(("__meta__", "", "file"), "") if prev else ""
    novel = new_family_candidates()

    rows = []

    def add(section, scope, key, value, unit="", note="", prev_override=None):
        pv = prev.get((section, scope, key), "") if prev_override is None else prev_override
        delta = ""
        try:
            if str(pv) != "":
                delta = round(float(value) - float(pv), 4)
        except (TypeError, ValueError):
            delta = ""
        rows.append({"section": section, "scope": scope, "key": key, "value": value,
                     "prev_value": pv, "delta": delta, "unit": unit, "note": note})

    # ── 1. 整体 ────────────────────────────────────────
    add("overall", "all", "cds_total", st["total"], "count", f"数据源={src_tag}")
    add("overall", "all", "hyp_total", st["hyp"], "count", "verbatim 命中假定蛋白正则")
    add("overall", "all", "hyp_rate_pct", pct(st["hyp"], st["total"]), "%",
        "假定蛋白率（本月）")
    add("overall", "all", "canonical_total", st["canon"], "count")
    add("overall", "all", "canonical_coverage_pct", pct(st["canon"], st["total"]), "%")
    add("overall", "all", "conflicts", st["conf"], "count")
    add("overall", "in42", "cds_total", st["in42"]["n"], "count",
        f"{st['baseline_fams']} 科基线内 CDS")
    add("overall", "in42", "hyp_rate_pct", st["in42"]["hyp"], "%", "42 科内（应稳定）")
    add("overall", "outside42", "cds_total", st["out42"]["n"], "count",
        "基线外（新类群/未定科，摊薄主要来源）")
    add("overall", "outside42", "hyp_rate_pct", st["out42"]["hyp"], "%")

    # ── 2. 分档 / 来源 ────────────────────────────────
    for t, n in sorted(st["tiers"].items(), key=lambda kv: -kv[1]):
        add("tier", "cds", t, n, "count", "evidence_tier 分布")
    for s, n in sorted(st["sources"].items(), key=lambda kv: -kv[1]):
        add("function_source", "cds", s, n, "count")

    # ── 3. 42 科逐科 ──────────────────────────────────
    for f in bfams:
        d = st["fams"].get(f)
        if not d:
            add("family_hyp_rate", "42fam", f, "", "%", "本月无 CDS")
            continue
        add("family_hyp_rate", "42fam", f, pct(d["hyp"], d["cds"]), "%",
            f"cds={d['cds']} canon_cov={pct(d['canon'], d['cds'])}%")

    # ── 4. 分类覆盖 ───────────────────────────────────
    add("coverage", "taxonomy", "baseline_families", st["baseline_fams"], "count",
        "crosswalk In_strict_baseline=1")
    add("coverage", "taxonomy", "baseline_genera", st["baseline_genera"], "count")
    add("coverage", "taxonomy", "baseline_species", st["cov"]["baseline_species"], "count")
    add("coverage", "species_ref", "coverage_pct",
        pct(st["cov"]["species_ref_covered"], st["cov"]["baseline_species"]), "%",
        f"Ref 级（{st['cov']['species_ref_covered']}/{st['cov']['baseline_species']}）；"
        "取自 crosswalk 自带 Ref_records 列")
    add("coverage", "species_full", "coverage_pct",
        pct(st["cov"]["species_full_covered"], st["cov"]["baseline_species"]), "%")
    add("coverage", "species_complete", "coverage_pct",
        pct(st["cov"]["species_complete_covered"], st["cov"]["baseline_species"]), "%")
    add("coverage", "artifact", "renamed_species_rows", st["cov"]["renamed_name_mismatch"],
        "count", "Species_ICTV≠NCBI_Names（改名物种）：按名字 join 会漏，故一律用 crosswalk 列")
    add("coverage", "artifact", "multi_taxid_rows", st["cov"]["multi_taxid_rows"], "count",
        "NCBI_Taxids 为多值（;分隔）：按单值 join 会漏约 169–400 种")

    # ── 5. 新族 ───────────────────────────────────────
    add("new_family", "clusters", "families_rows", st["families_rows"], "count")
    add("new_family", "clusters", "families_unlabeled_ictv", st["families_unlabeled"], "count",
        "families.tsv 里 ICTV 科标签为空的簇（新族候选）")
    add("new_family", "clusters", "families_named_consensus", st["families_named"], "count")
    add("new_family", "this_run", "novel_cluster_families", novel["novel_clusters"], "count",
        "H2 本轮判为 NEWF 的簇" if novel["available"] else "H2 未运行/无暂存蛋白")

    # ── 6. 判读 ───────────────────────────────────────
    verdicts = []
    hyp_now = pct(st["hyp"], st["total"])
    hyp_prev = prev.get(("overall", "all", "hyp_rate_pct"))
    canon_now = pct(st["canon"], st["total"])
    canon_prev = prev.get(("overall", "all", "canonical_coverage_pct"))
    conf_prev = prev.get(("overall", "all", "conflicts"))
    if hyp_prev is not None:
        d = round(hyp_now - float(hyp_prev), 2)
        verdicts.append(("WARN" if d > WARN_HYP_UP_PP else "PASS",
                         f"假定蛋白率 {hyp_now}% vs 上期 {hyp_prev}% (Δ{d:+.2f}pp, 阈值 +{WARN_HYP_UP_PP}pp)"))
    else:
        verdicts.append(("INFO", f"假定蛋白率 {hyp_now}%（无上期报告，首次基线）"))
    if canon_prev is not None:
        d = round(canon_now - float(canon_prev), 2)
        verdicts.append(("WARN" if d < -WARN_CANON_DOWN_PP else "PASS",
                         f"规范覆盖率 {canon_now}% vs 上期 {canon_prev}% (Δ{d:+.2f}pp, 阈值 -{WARN_CANON_DOWN_PP}pp)"))
    else:
        verdicts.append(("INFO", f"规范覆盖率 {canon_now}%（首次基线）"))
    if conf_prev not in (None, ""):
        growth = (st["conf"] - float(conf_prev)) / float(conf_prev) if float(conf_prev) else 0.0
        verdicts.append(("WARN" if growth > WARN_CONFLICT_GROWTH else "PASS",
                         f"冲突 {st['conf']} vs 上期 {int(float(conf_prev))} "
                         f"({growth * 100:+.1f}%, 阈值 +{WARN_CONFLICT_GROWTH * 100:.0f}%)"))
    else:
        verdicts.append(("INFO", f"冲突 {st['conf']}（首次基线）"))
    if st["families_unlabeled"]:
        verdicts.append(("INFO", f"{st['families_unlabeled']} 个簇尚无 ICTV 科标签（新族候选，非错误）"))
    if novel["available"] and novel["novel_clusters"]:
        verdicts.append(("INFO", f"本轮 H2 新增 {novel['novel_clusters']} 个 NEWF 簇"))

    # ── 写 TSV ────────────────────────────────────────
    out_tsv = reports / f"protein_annotation_audit_{args.date}.tsv"
    cols = ["section", "scope", "key", "value", "prev_value", "delta", "unit", "note"]
    tmp = out_tsv.with_suffix(".tsv.tmp")
    with open(tmp, "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=cols, delimiter="\t")
        w.writeheader()
        for r in rows:
            w.writerow(r)
        for level, text in verdicts:
            w.writerow({"section": "verdict", "scope": "", "key": level,
                        "value": "", "prev_value": "", "delta": "", "unit": "", "note": text})
    os.replace(tmp, out_tsv)

    # ── 写 MD ─────────────────────────────────────────
    out_md = reports / f"protein_annotation_audit_{args.date}.md"
    _write_md(out_md, args.date, src_tag, st, novel, verdicts, prev_file, bfams, rows)
    log(f"OK {out_tsv} + {out_md}")
    n_fail = sum(1 for lv, _ in verdicts if lv == "FAIL")
    n_warn = sum(1 for lv, _ in verdicts if lv == "WARN")
    log(f"判读：WARN={n_warn} FAIL={n_fail}（无上期报告时全部记 INFO）")
    if args.strict and n_fail:
        return 1
    return 0


def _write_md(path: Path, date: str, src_tag: str, st: dict, novel: dict,
              verdicts: list, prev_file, bfams: list, rows: list) -> None:
    L = []
    a = L.append
    a(f"# 注释层月度体检 {date}\n")
    a(f"- 数据源：`{src_tag}`")
    a(f"- 对比基线：`{prev_file or '无（首次基线）'}`")
    a(f"- CDS：**{st['total']}** 条；假定蛋白 **{st['hyp']}**（{pct(st['hyp'], st['total'])}%）；"
      f"规范注释覆盖 **{pct(st['canon'], st['total'])}%**；冲突 **{st['conf']}**")
    a("")
    a("## 判读\n")
    a("| 级别 | 说明 |\n|---|---|")
    for lv, text in verdicts:
        a(f"| {lv} | {text} |")
    a("")
    a("## 42 科基线 vs 基线外（摊薄来源）\n")
    a("| 范围 | CDS | 假定率 |\n|---|---|---|")
    a(f"| 42 科基线内 | {st['in42']['n']} | {st['in42']['hyp']}% |")
    a(f"| 基线外 | {st['out42']['n']} | {st['out42']['hyp']}% |")
    a(f"| 全体 | {st['total']} | {pct(st['hyp'], st['total'])}% |")
    a("")
    a("## 分档（evidence_tier）\n")
    a("| tier | CDS |\n|---|---|")
    for t, n in sorted(st["tiers"].items(), key=lambda kv: -kv[1]):
        a(f"| {t} | {n} |")
    a("")
    a("## 42 科逐科假定率（↑=变差）\n")
    a("| Family | CDS | 假定率 | 上期 | Δpp | 规范覆盖 |\n|---|---|---|---|---|---|")
    prevmap = {(r["section"], r["key"]): r for r in rows if r["section"] == "family_hyp_rate"}
    for f in bfams:
        r = prevmap.get(("family_hyp_rate", f))
        if not r or r["value"] == "":
            a(f"| {f} | 0 | — | — | — | — |")
            continue
        pv = r["prev_value"] if r["prev_value"] != "" else "—"
        a(f"| {f} | {r['note'].split('cds=')[1].split()[0] if 'cds=' in r['note'] else '?'} "
          f"| {r['value']}% | {pv} | {r['delta'] if r['delta'] != '' else '—'} | "
          f"{r['note'].split('canon_cov=')[1].split('%')[0] + '%' if 'canon_cov=' in r['note'] else '—'} |")
    a("")
    a("## 分类覆盖（crosswalk In_strict_baseline=1）\n")
    a(f"- 科：**{st['baseline_fams']}**；属：**{st['baseline_genera']}**；"
      f"种：**{st['cov']['baseline_species']}**")
    a(f"- 种级覆盖：Ref **{pct(st['cov']['species_ref_covered'], st['cov']['baseline_species'])}%**"
      f"（{st['cov']['species_ref_covered']}/{st['cov']['baseline_species']}）、"
      f"Full {pct(st['cov']['species_full_covered'], st['cov']['baseline_species'])}%、"
      f"Complete {pct(st['cov']['species_complete_covered'], st['cov']['baseline_species'])}%")
    a(f"- **改名物种说明**：{st['cov']['renamed_name_mismatch']} 条基线种的 "
      f"`Species_ICTV≠NCBI_Names`，{st['cov']['multi_taxid_rows']} 条 `NCBI_Taxids` 是多值（`;`分隔）。"
      "按名字或单 taxid 去 join 会凭空丢 169–400 个种（历史报告里的\"187 改名种\"就是这样产生的），"
      "所以本报告的覆盖率一律用 crosswalk 自带的 `Ref_records`/`Full_records` 列，不做名字 join。")
    a("")
    a("## 新族候选\n")
    a(f"- families.tsv 共 {st['families_rows']} 簇，其中 **{st['families_unlabeled']}** 簇无 ICTV 科标签、"
      f"{st['families_named']} 簇已有非假定 consensus")
    a(f"- 本轮 H2：NEWF 簇 **{novel['novel_clusters']}**（暂存蛋白 {novel['proteins']} 条）"
      if novel["available"] else "- 本轮 H2 未运行（无暂存蛋白或跳过）")
    a("")
    a("## 阈值\n")
    a(f"- 假定率上升 > **{WARN_HYP_UP_PP}pp** → WARN")
    a(f"- 规范覆盖率下降 > **{WARN_CANON_DOWN_PP}pp** → WARN")
    a(f"- 冲突增长 > **{WARN_CONFLICT_GROWTH * 100:.0f}%** → WARN")
    a("- 退出码恒为 0（warn-only）；`--strict` 且出现 FAIL 才返回 1")
    a("")
    path.write_text("\n".join(L) + "\n", encoding="utf-8")


if __name__ == "__main__":
    sys.exit(main())
