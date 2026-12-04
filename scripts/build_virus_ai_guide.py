#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Build full-page AI guides for /viruspage/ from existing bundles.

The guide is a presentation layer, not a new LLM call:
  * key facts come from docs/data/virus_pages/<slug>.json
  * narrative sections come from a cached AI summary when available
  * missing sections fall back to deterministic database facts
  * every section carries deep links into the five viruspage modules

Output: docs/data/virus_ai_guides/<slug>.<lang>.json
"""
from __future__ import annotations

import argparse
import datetime as dt
import gzip
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "docs" / "data"
PAGES = DATA / "virus_pages"
SUMMARIES = DATA / "virus_ai_summaries"
OUT = DATA / "virus_ai_guides"
OVERLAYS = ROOT / "content" / "overlays"
EVIDENCE_DIRS = (ROOT / "data" / "virus_evidence", DATA / "virus_evidence")

SECTION_TITLES = {
    "zh": [
        ("overview", "概览与关键事实", ("概览", "速览", "overview")),
        ("taxonomy", "分类地位", ("分类", "taxonomy")),
        ("genome", "基因组与蛋白", ("基因组", "基因", "genome", "protein")),
        ("hosts_symptoms", "寄主与症状", ("寄主", "症状", "host", "symptom")),
        ("transmission", "传播与介体", ("传播", "介体", "transmission", "vector")),
        ("epidemiology", "流行与分布", ("流行", "分布", "epidemiolog", "distribution")),
        ("detection", "检测与诊断", ("检测", "引物", "diagnos", "detection", "primer")),
        ("control", "防控与管理", ("防控", "管理", "control", "management")),
        ("research", "研究与经济意义", ("研究", "经济", "research", "importance")),
    ],
    "en": [
        ("overview", "Overview and key facts", ("overview", "quick")),
        ("taxonomy", "Taxonomy", ("taxonom", "classif")),
        ("genome", "Genome and proteins", ("genome", "protein")),
        ("hosts_symptoms", "Hosts and symptoms", ("host", "symptom")),
        ("transmission", "Transmission and vectors", ("transmission", "vector")),
        ("epidemiology", "Epidemiology and distribution", ("epidemiolog", "distribution")),
        ("detection", "Detection and diagnosis", ("detection", "diagnos", "primer")),
        ("control", "Management and control", ("control", "management", "prevention")),
        ("research", "Research and economic importance",
         ("research", "importance", "significance", "economic")),
    ],
}

MODULES = [
    ("overview", "Overview", "总览", "?v="),
    ("sequence", "Sequence", "序列", "sequence.html?v="),
    ("dossier", "Dossier", "档案", "dossier.html?v="),
    ("regulation", "Regulation", "法规", "regulation.html?v="),
    ("control", "Control", "防控", "control.html?v="),
]


def fmt(n):
    try:
        return format(int(n), ",")
    except Exception:
        return str(n or "")


def top_names(rows, key, n=4):
    out = []
    for row in (rows or [])[:n]:
        value = row.get(key)
        if value:
            out.append(str(value))
    return out


def section_links(section_id, slug, name):
    base = "/viruspage/"
    if section_id == "taxonomy":
        return [("Overview", base + "?v=" + slug),
                ("Sequence · Genome", base + "sequence.html?v=" + slug + "#genome")]
    if section_id == "genome":
        return [("Sequence · Genome map", base + "sequence.html?v=" + slug + "#genome"),
                ("Sequence · CDS/PEP", base + "sequence.html?v=" + slug + "#cds"),
                ("Sequence · Structures", base + "sequence.html?v=" + slug + "#structures")]
    if section_id == "hosts_symptoms":
        return [("Dossier · Hosts", base + "dossier.html?v=" + slug + "#hosts"),
                ("Dossier · Symptoms", base + "dossier.html?v=" + slug + "#symptoms"),
                ("Dossier · Photos", base + "dossier.html?v=" + slug + "#photos")]
    if section_id == "transmission":
        return [("Dossier · Transmission", base + "dossier.html?v=" + slug + "#transmission"),
                ("Dossier · Vectors", base + "dossier.html?v=" + slug + "#vectors")]
    if section_id == "epidemiology":
        return [("Dossier · Diseases", base + "dossier.html?v=" + slug + "#diseases"),
                ("Regulation · Outbreaks", base + "regulation.html?v=" + slug + "#outbreaks")]
    if section_id == "detection":
        return [("Control · Primers", base + "control.html?v=" + slug + "#primers"),
                ("Dossier · Symptoms", base + "dossier.html?v=" + slug + "#symptoms")]
    if section_id == "control":
        return [("Control · Measures", base + "control.html?v=" + slug + "#control"),
                ("Control · Primers", base + "control.html?v=" + slug + "#primers"),
                ("Regulation · Status", base + "regulation.html?v=" + slug + "#regulations")]
    if section_id == "research":
        return [("Literature", "/literature/?q=" + name),
                ("Litmin", "/litmin/?virus=" + name)]
    return [("Overview", base + "?v=" + slug)]


def parse_ai_sections(answer, lang="zh"):
    blocks = []
    current = None
    for line in (answer or "").splitlines():
        match = re.match(r"^(#{2,4})\s+(.*\S)\s*$", line)
        if match:
            current = {"level": len(match.group(1)),
                       "heading": match.group(2), "lines": []}
            blocks.append(current)
            continue
        if current is not None:
            current["lines"].append(line)
    sections = {}
    last_target = None
    for block in blocks:
        heading = block["heading"].lower()
        target = None
        for sid, _title, keys in SECTION_TITLES[lang]:
            if any(key.lower() in heading for key in keys):
                target = sid
                break
        if target:
            last_target = target
        elif block["level"] > 2 and last_target:
            # A subsection such as "### Mechanisms" belongs to the preceding
            # numbered section; do not dump it into the overview.
            target = last_target
        else:
            target = "overview"
            last_target = "overview"
        text = "\n".join(block["lines"]).strip()
        if not text:
            continue
        if target in sections:
            sections[target] += "\n\n" + text
        else:
            sections[target] = text
    return sections


def fallback_sections(bundle, lang="zh"):
    g = bundle.get("genome") or {}
    c = bundle.get("counts") or {}
    tax = bundle.get("taxonomy") or {}
    hosts = bundle.get("hosts") or {}
    vectors = bundle.get("vectors") or {}
    countries = bundle.get("countries_top") or []
    control = bundle.get("control") or {}
    detection = bundle.get("detection") or {}
    literature = bundle.get("literature") or {}
    if lang == "en":
        country_bits = []
        for item in countries[:5]:
            if isinstance(item, dict):
                label = item.get("country") or item.get("name") or item.get("iso3") or ""
                count = item.get("count")
                country_bits.append(("%s (%s)" % (label, fmt(count))).strip()
                                    if count is not None else str(label))
            else:
                country_bits.append(str(item))
        return {
            "overview": ("No pre-generated AI summary is available for this page; "
                         "this is a data-driven guide assembled from the local database. "
                         "Verify against DPV/EPPO records, module tables and literature below."),
            "taxonomy": "- Family: %s\n- Genus: %s\n- ICTV: %s" % (
                tax.get("family") or "—", tax.get("genus") or "—",
                bundle.get("ictv") or bundle.get("name") or "—"),
            "genome": ("- Genome type: %s\n- Topology: %s\n- Length: %s\n"
                       "- Complete genome records: %s\n- Structure records: %s") % (
                g.get("type") or "—", g.get("topology") or "—", g.get("length") or "—",
                fmt(g.get("n_full")), fmt(c.get("structures"))),
            "hosts_symptoms": ("- Hosts: %s\n- Representative hosts: %s\n- Symptom records: %s") % (
                fmt(hosts.get("total") or c.get("hosts")),
                ", ".join(top_names(hosts.get("rows"), "host")) or "—",
                fmt((bundle.get("symptoms") or {}).get("total") or c.get("symptoms"))),
            "transmission": ("- Vectors: %s\n- Transmission modes: %s\n- Routes: %s") % (
                fmt(vectors.get("total") or c.get("vectors")),
                ", ".join((vectors.get("modes") or [])[:4]) or "—",
                ", ".join((vectors.get("routes") or [])[:4]) or "—"),
            "epidemiology": ("- Countries/territories: %s\n- Top countries by records: %s") % (
                fmt(c.get("countries")), ", ".join(country_bits) or "—"),
            "detection": ("- Primers: %s\n- LAMP: %s\n- Detection records: %s") % (
                fmt(c.get("primers")), fmt(c.get("lamp")), fmt(c.get("detection_records"))),
            "control": ("- Control strategies: %s\n- Control records: %s") % (
                fmt(len(control.get("strategies") or [])), fmt(len(control.get("records") or []))),
            "research": ("- Literature records: %s\n- Europe PMC: %s") % (
                fmt(literature.get("papers") or c.get("papers")), fmt(literature.get("epmc"))),
        }
    out = {}
    out["overview"] = (
        "本页暂无预生成 AI 综述；以下为基于库内结构化数据生成的导读。"
        "请结合下方 DPV/EPPO 记录、模块表格和文献核对。"
    )
    out["taxonomy"] = "- 科：%s\n- 属：%s\n- ICTV：%s" % (
        tax.get("family") or "—", tax.get("genus") or "—",
        bundle.get("ictv") or bundle.get("name") or "—")
    out["genome"] = ("- 基因组类型：%s\n- 拓扑：%s\n- 长度：%s\n"
                     "- 完整基因组记录：%s\n- 结构记录：%s") % (
        g.get("type") or "—", g.get("topology") or "—",
        g.get("length") or "—", fmt(g.get("n_full")), fmt(c.get("structures")))
    out["hosts_symptoms"] = ("- 寄主：%s\n- 代表寄主：%s\n- 症状记录：%s") % (
        fmt(hosts.get("total") or c.get("hosts")),
        "、".join(top_names(hosts.get("rows"), "host")) or "—",
        fmt((bundle.get("symptoms") or {}).get("total") or c.get("symptoms")))
    out["transmission"] = ("- 介体：%s\n- 传播方式：%s\n- 传播途径：%s") % (
        fmt(vectors.get("total") or c.get("vectors")),
        "、".join((vectors.get("modes") or [])[:4]) or "—",
        "、".join((vectors.get("routes") or [])[:4]) or "—")
    country_bits = []
    for item in countries[:5]:
        if isinstance(item, dict):
            label = item.get("country") or item.get("name") or item.get("iso3") or ""
            count = item.get("count")
            country_bits.append(("%s (%s)" % (label, fmt(count))).strip() if count is not None else str(label))
        else:
            country_bits.append(str(item))
    out["epidemiology"] = ("- 国家/地区：%s\n- 记录最多的国家：%s") % (
        fmt(c.get("countries")), "、".join(country_bits) or "—")
    out["detection"] = ("- 引物：%s\n- LAMP：%s\n- 检测记录：%s") % (
        fmt(c.get("primers")), fmt(c.get("lamp")), fmt(c.get("detection_records")))
    out["control"] = ("- 防治策略：%s\n- 防治记录：%s") % (
        fmt(len(control.get("strategies") or [])),
        fmt(len(control.get("records") or [])))
    out["research"] = ("- 文献：%s\n- Europe PMC：%s") % (
        fmt(literature.get("papers") or c.get("papers")),
        fmt(literature.get("epmc")))
    return out


VALID_SECTIONS = {sid for sid, _title, _keys in SECTION_TITLES["zh"]}


def apply_overlay(out, slug, lang):
    path = OVERLAYS / ("%s.%s.json" % (slug, lang))
    if not path.exists():
        return out
    try:
        overlay = json.load(open(path, encoding="utf-8"))
    except Exception:
        return out
    sections = overlay.get("sections") or {}
    by_id = {section["id"]: section for section in out.get("sections", [])}
    for sid, markdown in sections.items():
        if sid in VALID_SECTIONS and isinstance(markdown, str):
            if sid in by_id:
                by_id[sid]["markdown"] = markdown
                by_id[sid]["has_ai"] = False
    facts = overlay.get("key_facts") or []
    if facts:
        current = {fact.get("label"): fact for fact in out.get("key_facts", [])}
        for fact in facts:
            label = fact.get("label")
            value = fact.get("value")
            if label and value is not None:
                current[label] = {"label": label, "value": str(value)}
        out["key_facts"] = list(current.values())
    for gap in overlay.get("gaps") or []:
        if isinstance(gap, str) and gap not in out.get("gaps", []):
            out.setdefault("gaps", []).append(gap)
    out["status"] = "community"
    out["community"] = {
        "editor": overlay.get("editor", ""),
        "updated_at": overlay.get("updated_at", ""),
        "summary": overlay.get("summary", ""),
        "sources": overlay.get("sources", []),
        "base_version": overlay.get("base_version", ""),
        "reviewed_by": overlay.get("reviewed_by", []),
        "reviewed": bool(overlay.get("reviewed_by")),
        "file": "content/overlays/%s.%s.json" % (slug, lang),
    }
    return out


def load_evidence(slug):
    """Load the compact evidence source list used by [E#] citations."""
    for directory in EVIDENCE_DIRS:
        for suffix in (".zh.json.gz", ".zh.json", ".json.gz", ".json"):
            path = directory / (slug + suffix)
            if not path.exists():
                continue
            try:
                if path.suffix == ".gz":
                    with gzip.open(path, "rt", encoding="utf-8") as fh:
                        pack = json.load(fh)
                else:
                    pack = json.load(open(path, encoding="utf-8"))
            except Exception:
                continue
            rows = []
            for source in pack.get("sources") or []:
                rows.append({
                    "id": source.get("id") or "",
                    "type": source.get("type") or "",
                    "subtype": source.get("subtype") or "",
                    "title": source.get("title") or "",
                    "section": source.get("section") or "",
                    "text": (source.get("text") or "")[:600],
                    "url": source.get("url") or "",
                    "doi": source.get("doi") or "",
                    "pmid": source.get("pmid") or "",
                    "license": source.get("license") or "",
                })
            return rows
    return []


def build(slug, lang):
    bundle_path = PAGES / (slug + ".json")
    if not bundle_path.exists():
        raise SystemExit("missing bundle: " + str(bundle_path))
    b = json.load(open(bundle_path, encoding="utf-8"))
    ai_path = SUMMARIES / (slug + "." + lang + ".json")
    ai = json.load(open(ai_path, encoding="utf-8")) if ai_path.exists() else None
    answer = (ai or {}).get("answer") or ""
    parsed = parse_ai_sections(answer, lang)
    fallback = fallback_sections(b, lang)
    status = "cached" if parsed else "template"
    c = b.get("counts") or {}
    g = b.get("genome") or {}
    tax = b.get("taxonomy") or {}

    sections = []
    for sid, title, _keys in SECTION_TITLES[lang]:
        markdown = parsed.get(sid) or fallback.get(sid) or ""
        sections.append({
            "id": sid,
            "title": title,
            "markdown": markdown,
            "links": [{"label": label, "href": href}
                      for label, href in section_links(sid, slug, b.get("name") or slug)],
            "has_ai": bool(parsed.get(sid)),
        })

    module_counts = {
        "overview": 1,
        "sequence": (g.get("n_full") or 0) + (c.get("structures") or 0),
        "dossier": (c.get("hosts") or 0) + (c.get("vectors") or 0) +
                   (c.get("symptoms") or 0) + (c.get("photos") or 0),
        "regulation": (c.get("regulations") or 0) + (c.get("outbreaks") or 0),
        "control": (c.get("control_strategies") or 0) + (c.get("primers") or 0) +
                   (c.get("lamp") or 0),
    }
    modules = []
    for mid, en, zh, href_suffix in MODULES:
        modules.append({
            "id": mid, "label": en, "zh": zh,
            "href": "/viruspage/" + href_suffix + slug,
            "available": module_counts[mid] > 0,
            "count": module_counts[mid],
        })

    if lang == "en":
        key_facts = [
            {"label": "Family", "value": tax.get("family") or "—"},
            {"label": "Genus", "value": tax.get("genus") or "—"},
            {"label": "Genome", "value": g.get("type") or "—"},
            {"label": "Hosts", "value": fmt(c.get("hosts"))},
            {"label": "Countries", "value": fmt(c.get("countries"))},
            {"label": "Vectors", "value": fmt(c.get("vectors"))},
            {"label": "DPV / EPPO", "value": "%s / %s" % (
                "yes" if c.get("dpv") else "no",
                "yes" if (c.get("eppo") or b.get("eppo")) else "no")},
        ]
        gaps = []
        if not (c.get("dpv") or b.get("dpv")):
            gaps.append("no DPV full text")
        if not (c.get("eppo") or b.get("eppo")):
            gaps.append("no EPPO datasheet")
        if not c.get("vectors"):
            gaps.append("no vector records")
        if not c.get("symptoms"):
            gaps.append("no symptom records")
        if not c.get("primers"):
            gaps.append("no primer records")
        if not parsed:
            gaps.append("AI Summary not pre-generated; data-driven template")
    else:
        key_facts = [
            {"label": "科 / Family", "value": tax.get("family") or "—"},
            {"label": "属 / Genus", "value": tax.get("genus") or "—"},
            {"label": "基因组 / Genome", "value": g.get("type") or "—"},
            {"label": "寄主 / Hosts", "value": fmt(c.get("hosts"))},
            {"label": "国家 / Countries", "value": fmt(c.get("countries"))},
            {"label": "介体 / Vectors", "value": fmt(c.get("vectors"))},
            {"label": "DPV / EPPO", "value": "%s / %s" % (
                "有" if c.get("dpv") else "无", "有" if (c.get("eppo") or b.get("eppo")) else "无")},
        ]
        gaps = []
        if not (c.get("dpv") or b.get("dpv")):
            gaps.append("无 DPV 全文")
        if not (c.get("eppo") or b.get("eppo")):
            gaps.append("无 EPPO datasheet")
        if not c.get("vectors"):
            gaps.append("无介体记录")
        if not c.get("symptoms"):
            gaps.append("无症状记录")
        if not c.get("primers"):
            gaps.append("无引物记录")
        if not parsed:
            gaps.append("AI Summary 未预生成，本页为数据驱动模板")

    out = {
        "schema": "pvdb-virus-ai-guide/1",
        "slug": slug,
        "name": b.get("name") or slug,
        "ictv": b.get("ictv") or "",
        "lang": lang,
        "generated": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "status": status,
        "data_version": (ai or {}).get("data_version") or b.get("generated", "")[:10],
        "ai": {
            "model": (ai or {}).get("model"),
            "generated": (ai or {}).get("generated"),
            "prompt_ver": (ai or {}).get("prompt_ver"),
            "quality": (ai or {}).get("quality"),
            "translated_from": (ai or {}).get("translated_from") or "",
            "translation_engine": ((ai or {}).get("translation") or {}).get("engine") or "",
            "sources": (ai or {}).get("sources") or [],
        },
        "key_facts": key_facts,
        "modules": modules,
        "sections": sections,
        "evidence": load_evidence(slug),
        "gaps": gaps,
    }
    return apply_overlay(out, slug, lang)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--slugs", default="", help="comma-separated slugs")
    ap.add_argument("--slugs-file", default="",
                    help="newline-separated slugs")
    ap.add_argument("--all", action="store_true",
                    help="every virus_pages entity (template fallback allowed)")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--lang", choices=("zh", "en"), default="zh")
    ap.add_argument("--out", default=str(OUT))
    args = ap.parse_args()
    outdir = Path(args.out)
    outdir.mkdir(parents=True, exist_ok=True)
    if args.slugs_file:
        with open(args.slugs_file, encoding="utf-8") as fh:
            extra = [line.strip() for line in fh
                     if line.strip() and not line.lstrip().startswith("#")]
        args.slugs = ",".join([x for x in (args.slugs, ",".join(extra)) if x])
    if args.slugs:
        slugs = [x.strip() for x in args.slugs.split(",") if x.strip()]
    elif args.all:
        # Only real entities from the manifest.  Do not glob *.json: that
        # would treat virus_pages/index.json as a virus and generate a bogus
        # guide called "index".
        manifest = json.load(open(PAGES / "index.json", encoding="utf-8"))
        slugs = [row.get("s") for row in manifest.get("entities", [])
                 if isinstance(row, dict) and row.get("s")]
    else:
        slugs = [p.stem for p in sorted(SUMMARIES.glob("*." + args.lang + ".json"))]
    if args.limit:
        slugs = slugs[: args.limit]
    index_path = outdir / "index.json"
    by_slug = {}
    if index_path.exists():
        try:
            old = json.load(open(index_path, encoding="utf-8"))
            for item in old.get("guides", []):
                if item.get("slug"):
                    by_slug[item["slug"]] = item
        except Exception:
            by_slug = {}
    built = 0
    for slug in slugs:
        try:
            guide = build(slug, args.lang)
        except SystemExit as exc:
            print("skip", slug, exc)
            continue
        path = outdir / (slug + "." + args.lang + ".json")
        path.write_text(json.dumps(guide, ensure_ascii=False, indent=1), encoding="utf-8")
        entry = by_slug.get(slug) or {"slug": slug, "name": guide["name"]}
        entry["name"] = guide["name"]
        entry[args.lang] = guide["status"]
        by_slug[slug] = entry
        built += 1
        if built % 250 == 0:
            print("built", built, "/", len(slugs), flush=True)
    if args.all:
        # Drop stale manifest entries (e.g. the old bogus "index" slug).
        by_slug = {key: by_slug[key] for key in slugs if key in by_slug}
    guides = [by_slug[key] for key in sorted(by_slug)]
    index_path.write_text(
        json.dumps({"schema": "pvdb-virus-ai-guide-index/1",
                    "generated": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
                    "guides": guides}, ensure_ascii=False, indent=1),
        encoding="utf-8")
    print("done", built, "guides; index", len(guides), flush=True)


if __name__ == "__main__":
    main()
