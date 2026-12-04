#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""build_skeleton.py — generate wiki/viruses/<slug>.md for every virus in
ref_lit_batch/out2 summary. Skips existing pages that are NOT skeleton
(marked by '<!-- skeleton v1 -->'); real pages are preserved."""
import argparse, csv, json, re, sys
from collections import Counter
from datetime import date
from pathlib import Path

TODAY = date.today().isoformat()
SKELETON_MARK = "<!-- skeleton v1 -->"

def slugify(name):
    s = re.sub(r"[^A-Za-z0-9\u4e00-\u9fff()-]+", "-", name.strip())
    s = re.sub(r"-{2,}", "-", s).strip("-")
    return s[:100] or "untitled"

def load_zh(path):
    zh = {}
    p = Path(path)
    if not p.exists():
        return zh
    with open(p, encoding="utf-8") as f:
        for row in csv.DictReader(f, delimiter="\t"):
            k = (row.get("English_Key") or "").strip().lower()
            if k:
                zh[k] = (row.get("Zh_Name") or "").strip()
    return zh

def load_crosswalk(path):
    """taxid -> (family, genus, genome); NCBI_Taxids may hold several."""
    m = {}
    p = Path(path)
    if not p.exists():
        return m
    with open(p, encoding="utf-8") as f:
        for row in csv.DictReader(f, delimiter="\t"):
            fam = (row.get("Family") or "").strip()
            gen = (row.get("Genus") or "").strip()
            genome = (row.get("Genome") or "").strip()
            for t in re.split(r"[|;, ]+", (row.get("NCBI_Taxids") or "")):
                if t.strip():
                    m[t.strip()] = (fam, gen, genome)
    return m

def load_aliases(path):
    """name(lower, ictv or ncbi) -> abbreviations string."""
    m = {}
    p = Path(path)
    if not p.exists():
        return m
    with open(p, encoding="utf-8") as f:
        for row in csv.DictReader(f, delimiter="\t"):
            abbr = (row.get("abbreviations") or "").strip()
            if not abbr:
                continue
            for key in [(row.get("ictv_name") or ""), (row.get("ncbi_names") or "")]:
                for nm in re.split(r"[|;,]+", key):
                    if nm.strip():
                        m.setdefault(nm.strip().lower(), abbr)
    return m

def load_abstract_ids(path):
    """ext_ids having non-empty abstract."""
    ids = set()
    with open(path, encoding="utf-8") as f:
        f.readline()
        for line in f:
            parts = line.rstrip("\n").split("\t", 2)
            if len(parts) == 3 and parts[2].strip():
                ids.add(parts[0].strip())
    return ids

def main():
    ap = argparse.ArgumentParser()
    ref = Path(__file__).resolve().parent.parent / "ref_lit_batch"
    ap.add_argument("--refdir", default=str(ref))
    ap.add_argument("--outdir", default=str(Path(__file__).resolve().parent))
    a = ap.parse_args()
    refdir = Path(a.refdir)
    wdir = Path(a.outdir)
    vdir = wdir / "wiki" / "viruses"
    vdir.mkdir(parents=True, exist_ok=True)

    zh = load_zh(wdir.parent.parent / "docs" / "data" / "virus_names_zh.tsv")
    cw = load_crosswalk(wdir.parent.parent / "docs" / "data" / "plant_virus_taxonomy_crosswalk.tsv")
    aliases = load_aliases(wdir.parent.parent / "docs" / "results" / "data" / "species_aliases.tsv")
    if not aliases:
        aliases = load_aliases(wdir.parent.parent / "docs" / "data" / "species_aliases.tsv")
    abs_ids = load_abstract_ids(refdir / "out2" / "abstracts.tsv")
    print(f"join tables: zh={len(zh)} crosswalk={len(cw)} aliases={len(aliases)} abstracts={len(abs_ids)}")

    n_gen = n_skip = 0
    seen_slugs = {}
    index_rows = []
    with open(refdir / "out2" / "ref_virus_lit_summary.tsv", encoding="utf-8") as f:
        rows = list(csv.DictReader(f, delimiter="\t"))
    print(f"summary rows: {len(rows)}")

    for row in rows:
        name = (row.get("virus_name") or "").strip()
        taxid = (row.get("taxid") or "").strip()
        if not name or row.get("status") != "ok":
            continue
        slug = slugify(name)
        if slug.lower() in seen_slugs and seen_slugs[slug.lower()] != taxid:
            slug = slug[:100] + "-" + taxid
        seen_slugs[slug.lower()] = taxid
        path = vdir / (slug + ".md")
        if path.exists() and SKELETON_MARK not in path.read_text(encoding="utf-8", errors="replace")[:400]:
            n_skip += 1
            fam, gen, genome = cw.get(taxid, ("", "", ""))
            index_rows.append((fam, name, slug, row))
            continue
        if path.exists():
            pass  # skeleton rewrite ok
        fam, gen, genome = cw.get(taxid, ("", "", ""))
        n_papers = int(row.get("n_union") or 0)
        # 统计摘要覆盖与年代（从 results json）
        n_abs = 0
        years = Counter()
        rpath = refdir / "out2" / "results" / (taxid + ".json")
        if rpath.exists():
            try:
                rec = json.loads(rpath.read_text(encoding="utf-8"))
            except Exception:
                rec = {"papers": []}
            for p in rec.get("papers", []):
                eid = str(p.get("pmid") or p.get("ext_id") or "")
                if eid and eid in abs_ids:
                    n_abs += 1
                y = str(p.get("year") or "")
                if y.isdigit():
                    years[y] += 1
        else:
            n_abs = 0
        zh_name = zh.get(name.lower(), "")
        abbr = aliases.get(name.lower(), "")
        search_names = [x for x in dict.fromkeys(
            [(row.get("epmc_names_used") or ""), name, abbr]) if x]
        tags = [x for x in [gen, fam] if x]
        body = f"""{SKELETON_MARK}
---
type: virus
title: "{name}"
zh_name: "{zh_name}"
created: {TODAY}
updated: {TODAY}
tags: [{", ".join(t.replace(" ", "-").lower() for t in tags)}]
taxid: {taxid}
ictv_species: "{(row.get('name_ictv') or '')}"
family: "{fam}"
genus: "{gen}"
genome: "{genome}"
search_names: [{", ".join('"' + x.replace('"', "") + '"' for x in search_names)}]
related: []
sources: []
n_papers: {n_papers}
n_papers_with_abstract: {n_abs}
data_date: {TODAY}
---

# {name}{'（' + zh_name + '）' if zh_name else ''}

**一句话**：{('属 ' + gen + '（' + fam + '）' if gen else '分类待补充')}，
{'文献 ' + str(n_papers) + ' 篇（含摘要 ' + str(n_abs) + '，数据日期 ' + TODAY + '）。' if n_papers else '暂无命中文献（截至 ' + TODAY + ' 检索批次）。'}

## 分类

<!-- TODO(LLM): NCBI/ICTV 名称差异、分类变动史 -->

## 宿主与症状

<!-- TODO(LLM): 宿主列表链接 hosts/ 页；症状按宿主对应；文献冲突并列记载各自给 PMID，禁止仲裁 -->

## 流行与传播

<!-- TODO(LLM): 介体、地理分布 -->

## 检测与防治

<!-- TODO(LLM): 检测方法、抗性基因/防治概念链接 concepts/ -->

## 文献概览

- 检索名：{('、'.join(search_names)) if search_names else '-'}
- 文献 {n_papers} 篇 / 带摘要 {n_abs}{'；年代峰值 ' + '、'.join(y for y, _ in years.most_common(3)) if years else ''}
- 明细数据：`ref_lit_batch/out2/ref_virus_literature.tsv`（taxid={taxid}）

## 开放问题

<!-- TODO(LLM/lint): 矛盾、缺口、值得补检索的问题（如缩写检索补充） -->
"""
        path.write_text(body, encoding="utf-8", newline="\n")
        n_gen += 1
        index_rows.append((fam, name, slug, row))

    # index.md
    by_fam = {}
    no_fam = []
    for fam, name, slug, row in index_rows:
        key = fam or "（未归类）"
        by_fam.setdefault(key, []).append((name, slug, int(row.get("n_union") or 0)))
    lines = [
        "# Index",
        "",
        "> 自动生成于 " + TODAY + "（build_skeleton.py）。查询先读本页定位，再进具体页。",
        f"> 共 {len(index_rows)} 病毒页（骨架或实页）；按 Family 分组。",
        "",
    ]
    for fam in sorted(by_fam, key=lambda k: (-len(by_fam[k]), k)):
        lines.append(f"## {fam}（{len(by_fam[fam])}）")
        lines.append("")
        for name, slug, n in sorted(by_fam[fam], key=lambda x: (-x[2], x[0])):
            lines.append(f"- [[{slug}|{name}]] — {n} 篇")
        lines.append("")
    for sec in ["## hosts", "## concepts", "## sources"]:
        lines += [sec, "", "（待建）", ""]
    (wdir / "wiki" / "index.md").write_text("\n".join(lines), encoding="utf-8", newline="\n")

    # log.md append
    log = wdir / "wiki" / "log.md"
    entry = (
        "\n## [" + TODAY + "] ingest | 批量骨架页生成\n"
        "- 生成 " + str(n_gen) + " 个骨架页，保留既有实页 " + str(n_skip) + " 个；index.md 重建\n")
    with open(log, "a", encoding="utf-8", newline="\n") as f:
        f.write(entry)
    print("generated:", n_gen, "| skipped real pages:", n_skip,
          "| index groups:", len(by_fam))

if __name__ == "__main__":
    main()
