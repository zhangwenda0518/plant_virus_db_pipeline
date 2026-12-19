#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""scripts/build_overview.py

Builds data/site/overview.json — the dataset-overview panels (all modules
except coverage quality and platform scale) as data, so the page draws it from
the files the site actually ships instead of from numbers typed into a figure.

Run it on the host that owns the data:

    python3 scripts/build_overview.py            # writes data/site/overview.json

Every panel carries its own source list. A panel whose source is missing is
written as {"available": false, "reason": ...}; the page then says so instead
of drawing a zero. Nothing here invents a number.
"""
from __future__ import annotations

import csv
import json
import os
import re
import sys
from collections import Counter, OrderedDict
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
D = ROOT / "data" / "site"
OUT = D / "overview.json"

YEAR_MIN, YEAR_MAX = 2006, 2025
MOL_ORDER = ["ssRNA(+)", "dsRNA", "ssDNA", "ssRNA(-)", "Other"]
PART_ORDER = ["leaf", "fruit", "stem", "root", "flower", "seed", "whole plant", "other"]


def jload(path: Path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def tsv_rows(path: Path):
    with open(path, "r", encoding="utf-8", errors="ignore", newline="") as f:
        yield from csv.DictReader(f, delimiter="\t")


def fasta_headers(path: Path) -> int:
    n = 0
    with open(path, "rb") as f:
        for line in f:
            if line[:1] == b">":
                n += 1
    return n


def panel(name, title, data, sources, note="", kind="", sub="", sub_zh="",
          nav=""):
    return {"id": name, "title": title, "data": data, "sources": sources,
            "note": note, "available": data is not None,
            "type": kind, "sub": sub, "sub_zh": sub_zh, "nav": nav}


def missing(name, title, reason, sources):
    return {"id": name, "title": title, "data": None, "sources": sources,
            "available": False, "reason": reason}


# ---------------------------------------------------------------- A
def panel_a():
    src = D / "Plant_Virus_Full.Info.tsv"
    if not src.exists():
        return missing("A", "Sequences by release year", "Plant_Virus_Full.Info.tsv not found", [str(src)])
    per_year = {}
    mol_seen = Counter()
    mon = {m: i + 1 for i, m in enumerate(
        ["JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"])}
    n = 0
    for row in tsv_rows(src):
        raw = (row.get("Release_Date") or "").strip()
        mol = (row.get("Molecule_type") or "").strip() or "Other"
        # collapse the long tail of GenBank molecule labels into five groups
        if mol in ("ssRNA(+)",):
            mol = "ssRNA(+)"
        elif mol.startswith("ssDNA"):
            mol = "ssDNA"
        elif mol == "dsRNA":
            mol = "dsRNA"
        elif mol in ("ssRNA(-)",):
            mol = "ssRNA(-)"
        else:
            mol = "Other"
        m = re.match(r"^(\d{4})-(\d{2})-(\d{2})$", raw)          # 2026-11-25
        if m:
            y = int(m.group(1))
        else:
            m = re.match(r"^(\d{1,2})-([A-Za-z]{3})-(\d{4})$", raw)  # 25-NOV-2026
            if not m or m.group(2).upper() not in mon:
                continue
            y = int(m.group(3))
        if not (YEAR_MIN <= y <= YEAR_MAX):
            continue
        per_year.setdefault(y, Counter())[mol] += 1
        mol_seen[mol] += 1
        n += 1
    types = [t for t in MOL_ORDER if t in mol_seen] + \
            [t for t in mol_seen if t not in MOL_ORDER]
    return panel("A", "Sequences by release year",
                 {"years": list(range(YEAR_MIN, YEAR_MAX + 1)),
                  "types": types,
                  "series": {t: [per_year.get(y, Counter()).get(t, 0)
                                 for y in range(YEAR_MIN, YEAR_MAX + 1)] for t in types},
                  "total": n},
                 ["data/site/Plant_Virus_Full.Info.tsv"],
                 f"{n:,} records with a parseable release date, {YEAR_MIN}-{YEAR_MAX}")


# ---------------------------------------------------------------- B
def panel_b():
    out = OrderedDict()
    srcs = []
    try:
        ps = jload(D / "platform_stats.json")["stats"]
        out["Proteins with 3D model"] = ps.get("reference_protein_models")
        srcs.append("data/site/platform_stats.json")
    except Exception:
        pass
    try:
        out["RNA2D records"] = jload(D / "rna_record_index.json")["stats"]["records"]
        srcs.append("data/site/rna_record_index.json")
    except Exception:
        pass
    for label, fname in [
        ("Clustered records", "Plant_Virus_Ref.fasta"),
        ("Ref seq (non-redundant)", "Plant_Virus_Ref.nr.fasta")]:
        p = D / fname
        if p.exists():
            out[label] = fasta_headers(p)
            srcs.append(f"data/site/{fname}")
    ird = D / "Plant_Virus_Ref.nr.Info.tsv"
    if ird.exists():
        tax = set()
        for row in tsv_rows(ird):
            if row.get("Taxid"):
                tax.add(row["Taxid"])
        out["Taxids"] = len(tax)
        srcs.append("data/site/Plant_Virus_Ref.nr.Info.tsv")
    try:
        led = jload(D / "metrics.json")
        for m in led["metrics"]:
            if m["id"] == "ref.proteins" and m.get("value"):
                out["Reference proteins"] = m["value"]
                srcs.append("data/site/metrics.json#ref.proteins")
    except Exception:
        pass
    if not out:
        return missing("B", "Reference resources", "no reference artefacts found", srcs)
    order = ["Ref seq (non-redundant)", "Clustered records", "Taxids",
             "RNA2D records", "Reference proteins", "Proteins with 3D model"]
    labels = [k for k in order if k in out]
    return panel("B", "Reference resources",
                 {"labels": labels, "values": [out[k] for k in labels]},
                 srcs)


# ---------------------------------------------------------------- C
def panel_c():
    src = D / "primers" / "primer_reference.tsv"
    counts = OrderedDict()
    if src.exists():
        c = Counter()
        for row in tsv_rows(src):
            c[(row.get("Type") or "Unknown").strip()] += 1
        for k in ["TILED", "PCR", "qPCR", "DEGENERATE"]:
            if c.get(k):
                counts[{"TILED": "Tiled", "DEGENERATE": "Degenerate"}.get(k, k)] = c[k]
    lamp = ROOT / "src/tools/virus_primer" / "designed_lamp" / "lamp_sets_display.tsv"
    if lamp.exists():
        n = 0
        with open(lamp, encoding="utf-8", errors="ignore", newline="") as f:
            n = max(0, sum(1 for _ in csv.reader(f, delimiter="\t")) - 1)
        counts["LAMP"] = n
    if not counts:
        return missing("C", "Primer and LAMP catalogue", "primer tables not found", [str(src)])
    return panel("C", "Primer and LAMP catalogue",
                 {"labels": list(counts.keys()), "values": list(counts.values())},
                 ["data/site/primers/primer_reference.tsv",
                  "src/tools/virus_primer/designed_lamp/lamp_sets_display.tsv"],
                 "Rows per design type; LAMP counted from the served set table")


# ---------------------------------------------------------------- D
def panel_d():
    genes = D.parent / "genes" / "data" / "all_genes_classified.json"
    out = OrderedDict()
    srcs = []
    if genes.exists():
        try:
            g = jload(genes)
            for k, label in [("nlr", "NLR"), ("srna", "sRNA"), ("ups", "UPS"), ("mirna", "miRNA pathway")]:
                if isinstance(g.get(k), list):
                    out[label] = len(g[k])
            srcs.append("src/web/site/genes/data/all_genes_classified.json")
        except Exception:
            pass
    comp = D / "compound_index.json"
    if comp.exists():
        try:
            ci = jload(comp)["compounds"]
            out["Compounds"] = sum(1 for c in ci if c.get("entry_kind") == "chemical")
            srcs.append("data/site/compound_index.json")
        except Exception:
            pass
    if not out:
        return missing("D", "Immunity genes and antiviral compounds", "gene tables not found", srcs)
    return panel("D", "Immunity genes and antiviral compounds",
                 {"labels": list(out.keys()), "values": list(out.values())}, srcs,
                 "Counts of curated gene classes, not expression measurements")


# ---------------------------------------------------------------- E
def panel_e():
    out = OrderedDict()
    srcs = []
    ht = D / "host_tree.json"
    if ht.exists():
        try:
            h = jload(ht)
            out["Host–virus links"] = h.get("n_virus_links")
            out["Viruses with a host"] = h.get("n_viruses")
            out["Host plants"] = h.get("n_hosts")
            srcs.append("data/site/host_tree.json")
        except Exception:
            pass
    ps = D / "platform_stats.json"
    if ps.exists():
        try:
            s = jload(ps)["stats"]
            for k, label in [("vector_merged_relationships", "Vector entries"),
                             ("vector_triplets", "Vector triplets"),
                             ("vector_routes_viruses", "Transmission routes"),
                             ("vector_lit_links", "Literature links")]:
                if s.get(k) is not None:
                    out[label] = s[k]
            srcs.append("data/site/platform_stats.json")
        except Exception:
            pass
    if not out:
        return missing("E", "Virus–host–vector–transmission", "host/vector tables not found", srcs)
    return panel("E", "Virus–host–vector–transmission",
                 {"labels": list(out.keys()), "values": list(out.values())}, srcs)


# ---------------------------------------------------------------- F
def panel_f():
    src = D / "unified_gallery.json"
    if not src.exists():
        return missing("F", "Symptom photographs", "unified_gallery.json not found", [str(src)])
    recs = jload(src)
    parts = Counter()
    hosts, sources = set(), set()
    for r in recs:
        for h in (r.get("hosts") or []):
            if h:
                hosts.add(str(h))
        if r.get("source"):
            sources.add(str(r.get("source")))
        keys = r.get("parts_std") or r.get("parts") or []
        seen = set()
        for p in keys:
            p = str(p).strip().lower()
            if not p:
                continue
            # parts_std carries mixed labels ("叶 leaf", "种子 seed"); fold both
            if "leaf" in p or "叶" in p:
                p = "leaf"
            elif "fruit" in p or "果" in p:
                p = "fruit"
            elif "stem" in p or "茎" in p:
                p = "stem"
            elif "root" in p or "根" in p:
                p = "root"
            elif "flower" in p or "花" in p:
                p = "flower"
            elif "seed" in p or "种子" in p:
                p = "seed"
            elif "plant" in p or "整株" in p or "whole" in p:
                p = "whole plant"
            else:
                p = "other"
            if p in seen:
                continue
            seen.add(p)
            parts[p] += 1
    known = [p for p in PART_ORDER if p in parts]
    other = sum(v for k, v in parts.items() if k not in PART_ORDER)
    labels = known + (["other"] if other else [])
    values = [parts[p] for p in known] + ([other] if other else [])
    return panel("F", "Symptom photographs",
                 {"labels": labels, "values": values,
                  "photos": len(recs), "hosts": len(hosts), "sources": len(sources)},
                 ["data/site/unified_gallery.json"],
                 "Photos may show several plant parts, so bars overlap")


# ---------------------------------------------------------------- G
def panel_g():
    out = OrderedDict()
    srcs = []
    reg = D / "virus_regulatory_summary.json"
    if reg.exists():
        try:
            r = jload(reg)
            out["Quarantine entries"] = r.get("total_entries")
            out["Quarantine viruses"] = r.get("total_viruses")
            out["Jurisdictions"] = r.get("jurisdictions_registered")
            srcs.append("data/site/virus_regulatory_summary.json")
        except Exception:
            pass
    dis = D / "disease_index_curated_v5.json"
    if dis.exists():
        try:
            s = jload(dis).get("stats", {})
            out["Disease entities"] = s.get("diseases")
            out["Disease links"] = s.get("curated_links")
            out["Disease viruses"] = s.get("viruses")
            srcs.append("data/site/disease_index_curated_v5.json")
        except Exception:
            pass
    if not out:
        return missing("G", "Quarantine and disease", "regulatory/disease summaries not found", srcs)
    return panel("G", "Quarantine and disease",
                 {"labels": list(out.keys()), "values": list(out.values())}, srcs)


# ---------------------------------------------------------------- H
def panel_h():
    src = D / "control_strategies.json"
    if not src.exists():
        return missing("H", "Control measures", "control_strategies.json not found", [str(src)])
    doc = jload(src)
    strat = doc.get("strategies") or []
    rows = []
    for s in strat:
        rows.append({"name": s.get("name_en") or s.get("name_zh") or s.get("key"),
                     "zh": s.get("name_zh") or "",
                     "viruses": s.get("virus_count"),
                     "relations": s.get("relation_count") or s.get("rel_count")})
    rows.sort(key=lambda r: (r["viruses"] or 0), reverse=True)
    return panel("H", "Control measures",
                 {"labels": [r["name"] for r in rows],
                  "zh": [r["zh"] for r in rows],
                  "values": [r["viruses"] for r in rows],
                  "relations": [r["relations"] for r in rows],
                  "summary": doc.get("summary", {})},
                 ["data/site/control_strategies.json"])


# ---------------------------------------------------------------- I
def panel_i():
    src = D / "coverage_summary.json"
    if not src.exists():
        return missing("I", "Species resource coverage", "coverage_summary.json not found", [str(src)])
    s = jload(src)
    total = s.get("species_total") or 0
    dims = [("Sequence", "has_ref_sequence"), ("Primer", "has_primer"),
            ("Host range", "has_any_host"), ("Complete genome", "has_complete_genome"),
            ("Structure", "has_structure"), ("Vector", "has_vector"),
            ("Literature", "has_literature"), ("Symptom", "has_symptom"),
            ("Photo", "has_photo"), ("DPV", "has_dpv")]
    labels, vals, pcts = [], [], []
    for label, key in dims:
        if s.get(key) is not None and total:
            labels.append(label)
            vals.append(s[key])
            pcts.append(round(s[key] / total * 100, 1))
    if not vals:
        return missing("I", "Species resource coverage", "no dimension counts in summary", [str(src)])
    return panel("I", "Species resource coverage",
                 {"labels": labels, "values": vals, "pct": pcts,
                  "species_total": total},
                 ["data/site/coverage_summary.json"],
                 f"Species with at least one record per dimension, out of {total:,}")


# ---------------------------------------------------------------- J..S
def _dash(layer="full"):
    return jload(D / "dashboard_stats.json")[layer]


def panel_j():
    try:
        k = _dash()["kpis"]
    except Exception:
        return missing("J", "Taxonomy composition", "dashboard_stats.json not found",
                       ["data/site/dashboard_stats.json"])
    vals = [k.get("species"), k.get("genera"), k.get("families")]
    return panel("J", "Taxonomy composition",
                 {"labels": ["Species", "Genera", "Families"], "values": vals},
                 ["data/site/dashboard_stats.json"], kind="barLogH",
                 sub="Distinct ranks in the complete layer; species includes pending names.",
                 sub_zh="全量层里的各级数量；物种含尚未被 ICTV 收录的名称。",
                 nav="/taxa/")


def panel_k():
    try:
        rows = _dash()["moleculeTypes"]
    except Exception:
        return missing("K", "Genome molecule types", "dashboard_stats.json not found",
                       ["data/site/dashboard_stats.json"])
    return panel("K", "Genome molecule types",
                 {"labels": [r[0] for r in rows], "values": [r[1] for r in rows]},
                 ["data/site/dashboard_stats.json"], kind="barLog",
                 sub="Records per molecule type; viroids and RT genomes are kept separate.",
                 sub_zh="各分子型的记录数；类病毒与逆转录基因组单列。",
                 nav="/full/")


def panel_l():
    try:
        rows = _dash()["lengthBins"]
    except Exception:
        return missing("L", "Sequence length distribution", "dashboard_stats.json not found",
                       ["data/site/dashboard_stats.json"])
    return panel("L", "Sequence length distribution",
                 {"labels": [r[0] for r in rows], "values": [r[1] for r in rows]},
                 ["data/site/dashboard_stats.json"], kind="barLog",
                 sub="Records per 1 kb length bin; the 0-999 peak is mostly partial CDS.",
                 sub_zh="按 1 kb 区间的记录数；0-999 峰值多来自部分 CDS 片段。",
                 nav="/full/")


def _top(key, limit):
    rows = _dash()[key][:limit]
    return [r[0] for r in rows], [r[1] for r in rows]


def panel_m():
    try:
        labels, vals = _top("topHosts", 12)
    except Exception:
        return missing("M", "Top host plants", "dashboard_stats.json not found",
                       ["data/site/dashboard_stats.json"])
    return panel("M", "Top host plants", {"labels": labels, "values": vals},
                 ["data/site/dashboard_stats.json"], kind="barH",
                 sub="Records per host species, top 12 of the complete layer.",
                 sub_zh="各宿主物种的记录数，全量层前 12。", nav="/relations/")


def panel_n():
    try:
        labels, vals = _top("topCountries", 12)
    except Exception:
        return missing("N", "Top countries", "dashboard_stats.json not found",
                       ["data/site/dashboard_stats.json"])
    return panel("N", "Top countries", {"labels": labels, "values": vals},
                 ["data/site/dashboard_stats.json"], kind="barH",
                 sub="Records by reported country of origin, top 12.",
                 sub_zh="按报告来源国的记录数，前 12。", nav="/country/")


def panel_o():
    try:
        labels, vals = _top("topFamilies", 12)
    except Exception:
        return missing("O", "Top virus families", "dashboard_stats.json not found",
                       ["data/site/dashboard_stats.json"])
    return panel("O", "Top virus families", {"labels": labels, "values": vals},
                 ["data/site/dashboard_stats.json"], kind="barH",
                 sub="Records per family, top 12; Potyviridae and Geminiviridae lead.",
                 sub_zh="各科记录数前 12；Potyviridae 与 Geminiviridae 居前。", nav="/taxa/")


def panel_p():
    try:
        rows = _dash()["topology"]
    except Exception:
        return missing("P", "Genome topology", "dashboard_stats.json not found",
                       ["data/site/dashboard_stats.json"])
    return panel("P", "Genome topology",
                 {"labels": [r[0] for r in rows], "values": [r[1] for r in rows]},
                 ["data/site/dashboard_stats.json"], kind="barLog",
                 sub="Linear vs circular genomes; 'Not found' means the source is silent.",
                 sub_zh="线性与环状基因组；Not found 表示源数据未给出。", nav="/full/")


def panel_q():
    src = D / "coverage_matrix.json"
    if not src.exists():
        return missing("Q", "Structures by source", "coverage_matrix.json not found", [str(src)])
    agg = Counter()
    for r in jload(src):
        raw = r.get("structure_sources") or ""
        for part in raw.split(";"):
            if ":" not in part:
                continue
            name, _, n = part.rpartition(":")
            try:
                agg[name.strip()] += int(n)
            except ValueError:
                continue
    if not agg:
        return missing("Q", "Structures by source", "no structure_sources in matrix", [str(src)])
    items = agg.most_common(12)
    return panel("Q", "Structures by source",
                 {"labels": [k for k, _ in items], "values": [v for _, v in items]},
                 ["data/site/coverage_matrix.json"], kind="barLogH",
                 sub="Protein models per pipeline; one record can carry several sources.",
                 sub_zh="各建模管线的蛋白模型数；一条记录可含多个来源。",
                 nav="/virus-structure/")


def panel_r():
    # Prefer the live enumeration of corpora in the index: a fixed id list hides
    # sources that are absent on this host and never shows a new one.
    try:
        kb = jload(D / "kb_sources.json")
        sources = kb.get("sources") or {}
        if sources:
            items = sorted(sources.items(), key=lambda x: -x[1])
            return panel("R", "Knowledge base passages",
                         {"labels": [k for k, _ in items],
                          "values": [v for _, v in items]},
                         ["data/site/kb_sources.json"], kind="barLogH",
                         sub=f"{len(items)} corpora · {sum(sources.values()):,} passages in the retrieval index.",
                         sub_zh=f"检索索引里的 {len(items)} 个语料 · 共 {sum(sources.values()):,} 段。",
                         nav="/numbers/")
    except Exception:
        pass
    try:
        led = jload(D / "metrics.json")
    except Exception:
        return missing("R", "Knowledge base passages", "metrics.json not found",
                       ["data/site/metrics.json"])
    by = {m["id"]: m.get("value") for m in led["metrics"]}
    rows = [(k.split(".", 2)[2].capitalize(), v) for k, v in by.items()
            if k.startswith("kb.passages.") and v]
    if not rows:
        return missing("R", "Knowledge base passages", "no kb.* metrics", ["data/site/metrics.json"])
    rows.sort(key=lambda x: -x[1])
    return panel("R", "Knowledge base passages",
                 {"labels": [k for k, _ in rows], "values": [v for _, v in rows]},
                 ["data/site/metrics.json"], kind="barLogH",
                 sub="Retrieval passages per corpus behind the AI answer layer.",
                 sub_zh="AI 回答层检索索引中各语料的段落数。", nav="/numbers/")


def panel_s():
    try:
        st = jload(D / "platform_stats.json")["stats"]
    except Exception:
        return missing("S", "Platform scale", "platform_stats.json not found",
                       ["data/site/platform_stats.json"])
    pairs = [("Papers tracked", st.get("papers_tracked")),
             ("AI-curated papers", st.get("ai_curated_papers")),
             ("EVE loci", st.get("eve_loci")),
             ("EVE host families", st.get("eve_host_families")),
             ("OneKP samples", st.get("onekp_samples")),
             ("OneKP screened", st.get("onekp_screened")),
             ("Immune genes", st.get("immune_genes")),
             ("Compounds", st.get("compounds")),
             ("miRNA predictions", st.get("pv_mirna_predictions")),
             ("Primer designs", st.get("primer_designs")),
             ("Full sequences", st.get("full_sequences")),
             ("Unique protein models", st.get("unique_protein_models"))]
    pairs = [(k, v) for k, v in pairs if v]
    return panel("S", "Platform scale",
                 {"labels": [k for k, _ in pairs], "values": [v for _, v in pairs]},
                 ["data/site/platform_stats.json"], kind="barLogH",
                 sub="Cross-module totals that do not belong to one sequence layer.",
                 sub_zh="跨模块的规模数字，不属于单一序列层。", nav="/numbers/")


def panel_t():
    try:
        led = jload(D / "metrics.json")
    except Exception:
        return missing("T", "TILED design accounting", "metrics.json not found",
                       ["data/site/metrics.json"])
    by = {m["id"]: m.get("value") for m in led["metrics"]}
    vals = [by.get("primer.tiled.pairs"), by.get("primer.tiled.oligos"),
            by.get("primer.tiled.tiles")]
    if not all(vals):
        return missing("T", "TILED design accounting", "TILED metrics missing",
                       ["data/site/metrics.json"])
    return panel("T", "TILED design accounting",
                 {"labels": ["Candidate pairs", "Distinct oligos",
                             "Windows with a pair"], "values": vals},
                 ["data/site/metrics.json"], kind="barLog",
                 sub="TILED enumerates forward x reverse combinations per window; "
                     "pair counts are not comparable with PCR/qPCR assays.",
                 sub_zh="TILED 在每个窗口内穷举正反引物组合，对数不能与 PCR/qPCR 直接比较。",
                 nav="/primers/")


# ---------------------------------------------------------------- U..AD
GAP_LABEL = [
    ("gap_seq", "Sequence"), ("gap_host", "Host range"), ("gap_vector", "Vector"),
    ("gap_primer", "Primer"), ("gap_structure", "Structure"),
    ("gap_photo", "Photo"), ("gap_symptom", "Symptom text"), ("gap_dpv", "DPV"),
    ("gap_literature", "Literature"), ("gap_geo", "Geography"),
    ("gap_meta", "Metadata"),
]


def _quality(kind):
    try:
        q = jload(D / "primers" / "primer_quality.json")
    except Exception:
        return None
    return q.get(kind) or None


def panel_u():
    d = _quality("pairs")
    if not d:
        return missing("U", "Primer pair QC", "primer_quality.json not found",
                       ["data/site/primers/primer_quality.json"])
    return panel("U", "Primer pair QC",
                 {"labels": ["Recommended", "Usable", "Not recommended"],
                  "values": [d.get("RECOMMENDED"), d.get("USABLE"),
                             d.get("NOT_RECOMMENDED")]},
                 ["data/site/primers/primer_quality.json"], kind="barLog",
                 sub="Verdict per pair from the delivery QC (score bands).",
                 sub_zh="按交付质检分数带给出的每对判定。", nav="/primers/")


def panel_v():
    d = _quality("lamp")
    if not d:
        return missing("V", "LAMP set QC", "primer_quality.json not found",
                       ["data/site/primers/primer_quality.json"])
    return panel("V", "LAMP set QC",
                 {"labels": ["Recommended", "Usable", "Not recommended"],
                  "values": [d.get("RECOMMENDED"), d.get("USABLE"),
                             d.get("NOT_RECOMMENDED")]},
                 ["data/site/primers/primer_quality.json"], kind="barLog",
                 sub="LAMP sets judged on score, coverage and cross-reactivity.",
                 sub_zh="按分数、覆盖度与交叉反应判定的 LAMP 套。", nav="/primers/")


def panel_w():
    try:
        rows = _dash()["sequenceTypes"]
    except Exception:
        return missing("W", "Record source", "dashboard_stats.json not found",
                       ["data/site/dashboard_stats.json"])
    return panel("W", "Record source",
                 {"labels": [r[0] for r in rows], "values": [r[1] for r in rows]},
                 ["data/site/dashboard_stats.json"], kind="barLog",
                 sub="GenBank submissions vs RefSeq-curated records.",
                 sub_zh="GenBank 提交记录与 RefSeq 策展记录。", nav="/full/")


def panel_x():
    try:
        doc = jload(D / "dashboard_stats.json")
        full = doc["full"]["kpis"]
        ref = doc["ref"]["kpis"]
    except Exception:
        return missing("X", "Segmented genome split", "dashboard_stats.json not found",
                       ["data/site/dashboard_stats.json"])
    return panel("X", "Segmented genome split",
                 {"labels": ["Full layer", "Reference layer"],
                  "series": [
                      {"name": "Non-segmented", "values": [full.get("nonsegmented"), ref.get("nonsegmented")]},
                      {"name": "Segmented", "values": [full.get("segmented"), ref.get("segmented")]},
                  ]},
                 ["data/site/dashboard_stats.json"], kind="barGroupedLog",
                 sub="Both layers: records whose genome is split across segments.",
                 sub_zh="两层都给出：基因组分布在多个节段上的记录。", nav="/full/")


def panel_y():
    try:
        gaps = jload(D / "coverage_summary.json")["gap_counts"]
    except Exception:
        return missing("Y", "Species missing each dimension",
                       "coverage_summary.json not found",
                       ["data/site/coverage_summary.json"])
    rows = [(lab, gaps[k]) for k, lab in GAP_LABEL if k in gaps]
    rows.sort(key=lambda x: -x[1])
    return panel("Y", "Species missing each dimension",
                 {"labels": [r[0] for r in rows], "values": [r[1] for r in rows]},
                 ["data/site/coverage_summary.json"], kind="bar",
                 sub="Species with no record in that dimension, out of the snapshot.",
                 sub_zh="该维度没有任何记录的物种数（快照口径）。", nav="/statistics/coverage/")


def panel_z():
    try:
        dist = jload(D / "coverage_summary.json")["core_completeness_distribution"]
    except Exception:
        return missing("Z", "Core completeness", "coverage_summary.json not found",
                       ["data/site/coverage_summary.json"])
    keys = sorted(dist, key=int)
    return panel("Z", "Core completeness",
                 {"labels": [f"{k}/4" for k in keys],
                  "values": [dist[k] for k in keys]},
                 ["data/site/coverage_summary.json"], kind="bar",
                 sub="Sequence + complete genome + host + structure, counted 0-4.",
                 sub_zh="序列、完整基因组、宿主、结构四项，0-4 分。", nav="/statistics/coverage/")


def panel_aa():
    try:
        dist = jload(D / "coverage_summary.json")["curation_density_distribution"]
    except Exception:
        return missing("AA", "Curation density", "coverage_summary.json not found",
                       ["data/site/coverage_summary.json"])
    keys = sorted(dist, key=int)
    return panel("AA", "Curation density",
                 {"labels": [f"{k}/4" for k in keys],
                  "values": [dist[k] for k in keys]},
                 ["data/site/coverage_summary.json"], kind="bar",
                 sub="DPV + photo + literature + vector, counted 0-4.",
                 sub_zh="DPV、照片、文献、介体四项，0-4 分。", nav="/statistics/coverage/")


def panel_ab():
    try:
        rows = jload(D / "coverage_summary.json")["domain_scope"]["host_domain_counts"]
    except Exception:
        return missing("AB", "Host domain", "coverage_summary.json not found",
                       ["data/site/coverage_summary.json"])
    pairs = rows if isinstance(rows, list) else list(rows.items())
    pairs = sorted(pairs, key=lambda x: -x[1])
    return panel("AB", "Host domain",
                 {"labels": [p[0] for p in pairs], "values": [p[1] for p in pairs]},
                 ["data/site/coverage_summary.json"], kind="barLog",
                 sub="Majority host domain inferred from the NCBI Host field.",
                 sub_zh="按 NCBI Host 字段多数判定的宿主界。", nav="/relations/")


def panel_ac():
    try:
        d = jload(D / "coverage_summary.json")["vector_status_counts"]
    except Exception:
        return missing("AC", "Vector record status", "coverage_summary.json not found",
                       ["data/site/coverage_summary.json"])
    order = [("vector_taxon", "Resolved taxon"), ("placeholder", "Placeholder entry"),
             ("absent", "No entry")]
    rows = [(lab, d[k]) for k, lab in order if k in d]
    return panel("AC", "Vector record status",
                 {"labels": [r[0] for r in rows], "values": [r[1] for r in rows]},
                 ["data/site/coverage_summary.json"], kind="barLog",
                 sub="Whether the vector library holds a taxon, a placeholder, or nothing.",
                 sub_zh="介体库里是真分类单元、空占位，还是完全没有条目。",
                 nav="/relations/")


def panel_ad():
    try:
        rows = jload(D / "virus_regulatory_jurisdictions.json")
    except Exception:
        return missing("AD", "Top regulated jurisdictions",
                       "virus_regulatory_jurisdictions.json not found",
                       ["data/site/virus_regulatory_jurisdictions.json"])
    top = sorted(rows, key=lambda r: -(r.get("n_entries") or 0))[:12]
    return panel("AD", "Top regulated jurisdictions",
                 {"labels": [r.get("jurisdiction_name") or r.get("iso3") for r in top],
                  "values": [r.get("n_entries") or 0 for r in top]},
                 ["data/site/virus_regulatory_jurisdictions.json"], kind="barH",
                 sub="Quarantine entries per jurisdiction, top 12 of 84.",
                 sub_zh="各辖区检疫条目数，84 个辖区中的前 12。", nav="/regulatory/")


def panel_ae():
    """Gene-family composition for each immunity class."""
    try:
        g = jload(ROOT / "src/web/site" / "genes" / "data" / "all_genes_classified.json")
    except Exception:
        return missing("AE", "Gene family composition",
                       "all_genes_classified.json not found",
                       ["src/web/site/genes/data/all_genes_classified.json"])

    def group(key, label, field, topn=6):
        rows = g.get(key) or []
        c = Counter((r.get(field) or "Other") for r in rows)
        items = c.most_common(topn)
        rest = sum(v for k, v in c.items() if k not in dict(items))
        parts = [[k, v] for k, v in items]
        if rest:
            parts.append(["Other", rest])
        return {"label": label, "total": len(rows), "parts": parts}

    groups = [group("nlr", "NLR", "domain_type"),
              group("srna", "sRNA", "family"),
              group("ups", "UPS", "family"),
              group("mirna", "miRNA pathway", "family")]
    try:
        cov = jload(D / "compound_classes.json")["coverage"]
        tot = int(cov.get("curated_total") or 0)
        withst = int(cov.get("with_structure") or 0)
        if tot:
            groups.append({"label": "Compounds", "total": tot,
                           "parts": [["with structure", withst],
                                     ["no structure", tot - withst]]})
    except Exception:
        pass
    if not any(x["total"] for x in groups):
        return missing("AE", "Gene family composition", "no gene rows",
                       ["src/web/site/genes/data/all_genes_classified.json"])
    return panel("AE", "Gene family composition",
                 {"groups": groups},
                 ["src/web/site/genes/data/all_genes_classified.json"],

                 sub="Each class split by family; bar length is the share, label carries the total.",
                 sub_zh="每一类按家族拆分；柱长是占比，标签上是总数。",
                 nav="/genes/")


def panel_af():
    """Segment / completeness categories of the full layer."""
    try:
        rows = _dash()["categoryCounts"]
    except Exception:
        return missing("AF", "Sequence categories", "dashboard_stats.json not found",
                       ["data/site/dashboard_stats.json"])
    labels = [r[0].replace("_", " ") for r in rows]
    vals = [r[1] for r in rows]
    return panel("AF", "Sequence categories",
                 {"labels": labels, "values": vals},
                 ["data/site/dashboard_stats.json"], kind="barLogH",
                 sub="Segmented / non-segmented x complete / CDS-only / partial.",
                 sub_zh="分段与非分段 × 完整 / 仅 CDS / 部分。", nav="/full/")


def _qc_groups(block, order=None):
    labels = order or sorted(block, key=lambda k: -sum(block[k].values()))
    groups = []
    for lab in labels:
        rec = block.get(lab) or {}
        total = sum(rec.values())
        pretty = {"RECOMMENDED": "Recommended", "USABLE": "Usable",
                  "NOT_RECOMMENDED": "Not recommended"}
        parts = [[pretty[k], rec.get(k, 0)]
                 for k in ("RECOMMENDED", "USABLE", "NOT_RECOMMENDED") if rec.get(k)]
        groups.append({"label": lab, "total": total, "parts": parts})
    return groups


def panel_ag():
    try:
        q = jload(D / "primers" / "primer_quality.json")
    except Exception:
        return missing("AG", "Primer QC by design type",
                       "primer_quality.json not found",
                       ["data/site/primers/primer_quality.json"])
    groups = _qc_groups(q.get("by_type") or {})
    if not groups:
        return missing("AG", "Primer QC by design type", "no by_type block",
                       ["data/site/primers/primer_quality.json"])
    return panel("AG", "Primer QC by design type",
                 {"groups": groups},
                 ["data/site/primers/primer_quality.json"],
                 sub="Recommended / usable / not, per design type (100%).",
                 sub_zh="各设计类型的推荐/可用/不推荐占比（100%）。", nav="/primers/")


def panel_ah():
    try:
        q = jload(D / "primers" / "primer_quality.json")
    except Exception:
        return missing("AH", "LAMP QC by design method",
                       "primer_quality.json not found",
                       ["data/site/primers/primer_quality.json"])
    groups = _qc_groups(q.get("lamp_by_method") or {})
    if not groups:
        return missing("AH", "LAMP QC by design method", "no lamp_by_method block",
                       ["data/site/primers/primer_quality.json"])
    return panel("AH", "LAMP QC by design method",
                 {"groups": groups},
                 ["data/site/primers/primer_quality.json"],
                 sub="Consensus source: single genome vs multiple alignment.",
                 sub_zh="共识来源：单基因组 vs 多序列比对。", nav="/primers/")


def panel_ai():
    src = D / "unified_gallery.json"
    if not src.exists():
        return missing("AI", "Photo sources", "unified_gallery.json not found", [str(src)])
    c = Counter(r.get("source") or "Unknown" for r in jload(src))
    items = c.most_common(12)
    return panel("AI", "Photo sources",
                 {"labels": [k for k, _ in items], "values": [v for _, v in items]},
                 ["data/site/unified_gallery.json"], kind="barLogH",
                 sub="Photographs per upstream provider or corpus.",
                 sub_zh="各上游来源/语料的照片数。", nav="/photos/")


def panel_aj():
    try:
        rows = jload(D / "virus_regulatory_jurisdictions.json")
    except Exception:
        return missing("AJ", "Quarantine entries by region",
                       "virus_regulatory_jurisdictions.json not found",
                       ["data/site/virus_regulatory_jurisdictions.json"])
    agg = Counter()
    for r in rows:
        agg[r.get("region") or "Unknown"] += r.get("n_entries") or 0
    items = agg.most_common()
    return panel("AJ", "Quarantine entries by region",
                 {"labels": [k for k, _ in items], "values": [v for _, v in items]},
                 ["data/site/virus_regulatory_jurisdictions.json"], kind="bar",
                 sub="Collected entries grouped by region of the listed jurisdiction.",
                 sub_zh="按辖区所在大洲汇总的检疫条目。", nav="/regulatory/")


def panel_ak():
    try:
        doc = jload(ROOT / "src/tools/uniprot_structures" / "webapp" / "data" /
                    "structures_index_merged.json")
    except Exception:
        return missing("AK", "Model confidence (pLDDT)",
                       "structures_index_merged.json not found",
                       ["src/tools/uniprot_structures/webapp/data/structures_index_merged.json"])
    bins = [("90-100", 90, 100.01), ("80-90", 80, 90), ("70-80", 70, 80),
            ("60-70", 60, 70), ("50-60", 50, 60), ("<50", 0, 50)]
    counts = Counter()
    for sp in doc.get("species", []):
        for pr in sp.get("proteins") or []:
            v = pr.get("plddt")
            if not isinstance(v, (int, float)):
                continue
            for lab, lo, hi in bins:
                if lo <= v < hi:
                    counts[lab] += 1
                    break
    if not counts:
        return missing("AK", "Model confidence (pLDDT)", "no plddt values",
                       ["structures_index_merged.json"])
    labels = [b[0] for b in bins if counts.get(b[0])]
    return panel("AK", "Model confidence (pLDDT)",
                 {"labels": labels, "values": [counts[k] for k in labels]},
                 ["src/tools/uniprot_structures/webapp/data/structures_index_merged.json"],
                 kind="barLog",
                 sub="Protein models by mean pLDDT band; low bins are the ones to refold.",
                 sub_zh="按平均 pLDDT 分段的蛋白模型；低分段是重折叠候选。",
                 nav="/virus-structure/")


def _kb():
    try:
        return jload(D / "kb_sources.json")
    except Exception:
        return None


def panel_al():
    kb = _kb()
    if not kb:
        return missing("AL", "Knowledge base documents", "kb_sources.json not found",
                       ["data/site/kb_sources.json"])
    det = kb.get("detail") or {}
    if not det:
        return missing("AL", "Knowledge base documents", "no detail block",
                       ["data/site/kb_sources.json"])
    items = sorted(det.items(), key=lambda kv: -kv[1].get("documents", 0))
    return panel("AL", "Knowledge base documents",
                 {"labels": [k for k, _ in items],
                  "values": [v.get("documents", 0) for _, v in items]},
                 ["data/site/kb_sources.json"], kind="barLogH",
                 sub="Distinct documents per corpus; Papers is a paper per document, DPV an entry per datasheet.",
                 sub_zh="各语料的去重文档数；Papers 一篇一文档，DPV 一条 datasheet 一文档。",
                 nav="/knowledge/")


def panel_am():
    kb = _kb()
    if not kb:
        return missing("AM", "Passages per document", "kb_sources.json not found",
                       ["data/site/kb_sources.json"])
    det = kb.get("detail") or {}
    if not det:
        return missing("AM", "Passages per document", "no detail block",
                       ["data/site/kb_sources.json"])
    rows = []
    for k, v in det.items():
        docs = v.get("documents") or 0
        if docs:
            rows.append((k, round(v.get("passages", 0) / docs, 1)))
    rows.sort(key=lambda x: -x[1])
    return panel("AM", "Passages per document",
                 {"labels": [r[0] for r in rows], "values": [r[1] for r in rows]},
                 ["data/site/kb_sources.json"], kind="barLogH",
                 sub="Average chunk count per document: handbooks carry whole chapters, papers carry one abstract each.",
                 sub_zh="每个文档平均切成几段：手册类整章入库，论文类通常一段摘要。",
                 nav="/knowledge/")


def panel_an():
    kb = _kb()
    if not kb:
        return missing("AN", "Passage length distribution", "kb_sources.json not found",
                       ["data/site/kb_sources.json"])
    hist = kb.get("length_hist") or {}
    if not hist:
        return missing("AN", "Passage length distribution", "no histogram",
                       ["data/site/kb_sources.json"])
    order = ["0-300", "300-600", "600-900", "900-1200", "1200-1600", "1600-2200"]
    labels = [k for k in order if k in hist]
    return panel("AN", "Passage length distribution",
                 {"labels": labels, "values": [hist[k] for k in labels]},
                 ["data/site/kb_sources.json"], kind="bar",
                 sub="Characters per passage; the 900-1200 spike is the chunker's target size.",
                 sub_zh="每段字符数；900-1200 的峰值就是切块器的目标长度。",
                 nav="/knowledge/")


def panel_ao():
    try:
        doc = jload(D / "dashboard_stats.json")
        full = doc["full"]
        ref = doc["ref"]
    except Exception:
        return missing("AO", "Taxonomy ranks", "dashboard_stats.json not found",
                       ["data/site/dashboard_stats.json"])
    fk, rk = full["kpis"], ref["kpis"]
    return panel("AO", "Taxonomy ranks",
                 {"labels": ["Families", "Genera", "Species"],
                  "series": [
                      {"name": "Full layer", "values": [fk.get("families"), fk.get("genera"), fk.get("species")]},
                      {"name": "Reference layer", "values": [rk.get("families"), rk.get("genera"), rk.get("species")]},
                  ]},
                 ["data/site/dashboard_stats.json"], kind="barGroupedLog",
                 sub="Ranks that carry sequence records in each layer (catalogue lists 81 families / 215 genera); ICTV MSL41 species = "
                     f"{full.get('taxonomy', {}).get('species', 0):,}.",
                 sub_zh="各序列层中有记录的科 / 属 / 种（目录共 81 科 / 215 属）；ICTV MSL41 物种为 "
                       f"{full.get('taxonomy', {}).get('species', 0):,}。",
                 nav="/taxa/")


def panel_ap():
    """How many species carry each knowledge source on the taxonomy pages."""
    try:
        meta = jload(D / "taxa" / "species_index.json")["meta"]
    except Exception:
        return missing("AP", "Taxonomy source coverage",
                       "taxa/species_index.json not found",
                       ["data/site/taxa/species_index.json"])
    rows = [
        ("Species with records", meta.get("with_records")),
        ("NCBI name", meta.get("with_ncbi")),
        ("ICTV name", meta.get("with_ictv")),
        ("ICTV MSL41", meta.get("msl41")),
        ("EPPO datasheet", meta.get("with_eppo")),
        ("DPV datasheet", meta.get("with_dpv")),
    ]
    rows = [(k, v) for k, v in rows if v]
    rows.sort(key=lambda x: -x[1])
    return panel("AP", "Species source coverage",
                 {"labels": [k for k, _ in rows], "values": [v for _, v in rows]},
                 ["data/site/taxa/species_index.json"], kind="barLogH",
                 sub="Species-level blocks only; taxon-level pages are in the next panel.",
                 sub_zh="只统计物种级来源；分类单元级页面见下一张图。",
                 nav="/taxa/")


def panel_aq():
    """Wikipedia / ViralZone / AI summary pages broken down by rank."""
    import collections

    wiki = {"family": 0, "genus": 0, "species": 0}
    try:
        taxa = jload(D / "taxa" / "wiki" / "index.json").get("taxa") or {}
        for v in taxa.values():
            r = (v or {}).get("rank")
            if r in wiki:
                wiki[r] += 1
    except Exception:
        pass

    vz = collections.Counter()
    try:
        for f in jload(D / "viralzone" / "plant_factsheets.json")["factsheets"].values():
            r = f.get("rank")
            if r in ("family", "genus"):
                vz[r] += 1
    except Exception:
        pass

    ai = collections.Counter()
    for r in ("family", "genus"):
        d = D / "taxa" / "ai_summaries" / r
        if d.is_dir():
            ai[r] = sum(1 for _ in d.glob("*.json"))

    if not any(wiki.values()) and not vz and not ai:
        return missing("AQ", "Knowledge pages by rank", "no wiki/viralzone/AI data",
                       ["data/site/taxa/wiki/index.json"])

    # catalogue denominators: the taxonomy tree, not the record-bearing subset
    totals = {"family": 0, "genus": 0, "species": 0}
    try:
        taxa = jload(D / "taxa" / "index.json").get("taxa") or []
        for t in taxa:
            r = (t or {}).get("rank")
            if r in ("family", "genus"):
                totals[r] += 1
    except Exception:
        pass
    try:
        sp = jload(D / "taxa" / "species_index.json")["meta"]
        totals["species"] = int(sp.get("count") or 0)
    except Exception:
        pass

    labels = ["Family", "Genus", "Species"]
    keys = ["family", "genus", "species"]
    return panel("AQ", "Knowledge pages by rank",
                 {"labels": labels,
                  "series": [
                      {"name": "Wikipedia", "values": [wiki[k] for k in keys]},
                      {"name": "ViralZone", "values": [vz.get(k, 0) for k in keys]},
                      {"name": "AI summary", "values": [ai.get(k, 0) for k in keys]},
                  ],
                  "totals": [totals[k] for k in keys]},
                 ["data/site/taxa/wiki/index.json",
                  "data/site/viralzone/plant_factsheets.json",
                  "data/site/taxa/ai_summaries/"], kind="barGrouped",
                 sub=f"Catalogue: {totals['family']} families · {totals['genus']} genera · "
                     f"{totals['species']:,} species. DPV/EPPO only exist at species level.",
                 sub_zh=f"目录：{totals['family']} 科 · {totals['genus']} 属 · "
                       f"{totals['species']:,} 种。DPV/EPPO 只有物种级条目。",
                 nav="/taxa/")


def panel_as():
    """Photo count by symptom, split by plant part."""
    src = D / "unified_gallery.json"
    if not src.exists():
        return missing("AS", "Photos by symptom and tissue",
                       "unified_gallery.json not found", [str(src)])

    sym_tokens = [
        ("mosaic", "Mosaic"), ("mottle", "Mottle"), ("yellow", "Yellowing"),
        ("chloro", "Chlorosis"), ("necro", "Necrosis"), ("lesion", "Lesion"),
        ("spot", "Spotting"), ("wilt", "Wilt"), ("stunt", "Stunting"),
        ("ringspot", "Ringspot"), ("blister", "Blister"), ("crinkle", "Crinkle"),
        ("curl", "Leaf curl"),
        ("花叶", "Mosaic"), ("斑驳", "Mottle"), ("黄化", "Yellowing"),
        ("褪绿", "Chlorosis"), ("坏死", "Necrosis"), ("病斑", "Lesion"),
        ("斑点", "Spotting"), ("萎蔫", "Wilt"), ("矮化", "Stunting"),
        ("环斑", "Ringspot"), ("泡状", "Blister"), ("皱缩", "Crinkle"),
        ("卷叶", "Leaf curl"),
    ]
    part_tokens = [
        ("leaf", "Leaf"), ("叶", "Leaf"), ("fruit", "Fruit"), ("果", "Fruit"),
        ("stem", "Stem"), ("茎", "Stem"), ("root", "Root"), ("根", "Root"),
        ("flower", "Flower"), ("花", "Flower"), ("seed", "Seed"), ("种子", "Seed"),
        ("plant", "Whole/Other"), ("whole", "Whole/Other"), ("整株", "Whole/Other"),
    ]

    def canon(txt, table, fallback):
        t = str(txt).strip().lower()
        for tok, lab in table:
            if tok in t:
                return lab
        return fallback

    matrix = Counter()
    totals = Counter()
    missing_part = Counter()
    for r in jload(src):
        syms = {canon(x, sym_tokens, "Other") for x in (r.get("symptoms_std") or []) if x}
        raw_parts = {canon(x, part_tokens, "Whole/Other") for x in (r.get("parts_std") or []) if x}
        # one bucket per photo so the column total equals the symptom's photo count
        priority = ["Leaf", "Fruit", "Stem", "Root", "Flower", "Seed", "Whole/Other"]
        parts = {next((p for p in priority if p in raw_parts), None)}
        parts.discard(None)
        for s in syms:
            totals[s] += 1
            if not parts:
                missing_part[s] += 1
            for p in parts:
                matrix[(s, p)] += 1

    top = [s for s, _ in totals.most_common(10)]
    order = ["Leaf", "Fruit", "Stem", "Root", "Flower", "Seed", "Whole/Other"]
    series = [{"name": p, "values": [matrix.get((s, p), 0) for s in top]} for p in order]
    series = [x for x in series if any(x["values"])]
    if any(missing_part.values()):
        series.append({"name": "Part not recorded",
                       "values": [missing_part.get(s, 0) for s in top]})
    return panel("AS", "Photos by symptom and tissue",
                 {"labels": [f"{s} ({totals[s]})" for s in top],
                  "series": series,
                  "totals": [totals[s] for s in top]},
                 ["data/site/unified_gallery.json"], kind="stackAbs",
                 sub="Top 10 symptoms; each photo can list several symptoms and parts, so columns overlap.",
                 sub_zh="前 10 个症状；一张照片可有多症状/多部位，列之间会有重叠。",
                 nav="/photos/")


def panel_at():
    """Reference records -> CDS -> proteins -> models, with the side buckets."""
    try:
        a = jload(D / "protein_accounting.json")
    except Exception:
        return missing("AT", "Protein accounting", "protein_accounting.json not found",
                       ["data/site/protein_accounting.json"])
    steps = [
        ("Reference records", a.get("reference_records")),
        ("records with CDS", a.get("reference_with_cds")),
        ("records without CDS", a.get("reference_without_cds")),
        ("ORF genomes outside ref", a.get("orf_genomes_outside_ref")),
        ("ORF genomes", a.get("reference_genomes")),
        ("Reference CDS", a.get("reference_cds")),
        ("CDS without accession", a.get("reference_cds_without_pid")),
        ("Reference proteins", a.get("reference_distinct_ids")),
        ("Proteins with model", a.get("reference_with_model")),
        ("Proteins without model", a.get("reference_without_model")),
    ]
    pairs = [(l, v) for l, v in steps if v]
    if not pairs:
        return missing("AT", "Protein accounting", "no counts in accounting file",
                       ["data/site/protein_accounting.json"])
    r = a.get("reference_records") or 0
    wc = a.get("reference_with_cds") or 0
    nc = a.get("reference_without_cds") or 0
    oo = a.get("orf_genomes_outside_ref") or 0
    g = a.get("reference_genomes") or 0
    cds = a.get("reference_cds") or 0
    nop = a.get("reference_cds_without_pid") or 0
    prot = a.get("reference_distinct_ids") or 0
    wm = a.get("reference_with_model") or 0
    nm = a.get("reference_without_model") or 0
    return panel("AT", "Protein accounting",
                 {"labels": [p[0] for p in pairs], "values": [p[1] for p in pairs]},
                 ["data/site/protein_accounting.json"], kind="barLog",
                 sub=f"{r:,} reference records = {wc:,} with CDS + {nc:,} without; the ORF "
                     f"library adds {oo:,} genomes outside the reference layer, giving "
                     f"{g:,} genomes and {cds:,} CDS ({nop} without an accession) = "
                     f"{prot:,} proteins; {wm:,} have a model, {nm:,} do not.",
                 sub_zh=f"参考层 {r:,} 条记录 = {wc:,} 条有 CDS + {nc:,} 条无 CDS；"
                       f"ORF 库另有 {oo:,} 个基因组不在参考层，合计 {g:,} 个基因组、"
                       f"{cds:,} 条 CDS（{nop} 条无蛋白号）= {prot:,} 个蛋白；"
                       f"其中 {wm:,} 个有模型、{nm:,} 个缺。",
                 nav="/reference/protein/")


def panel_au():
    """What it takes to fold the missing reference proteins."""
    try:
        g = jload(D / "protein_gap.json")
    except Exception:
        return missing("AU", "Model gap by length", "protein_gap.json not found",
                       ["data/site/protein_gap.json"])
    buckets = g.get("buckets") or {}
    order = ["<=400", "401-700", "701-1000", "1001-2000", "2001-3000", ">3000"]
    pairs = [(k, buckets.get(k)) for k in order if buckets.get(k)]
    if not pairs:
        return missing("AU", "Model gap by length", "no bucket counts",
                       ["data/site/protein_gap.json"])
    return panel("AU", "Model gap by length",
                 {"labels": [p[0] + " aa" for p in pairs],
                  "values": [p[1] for p in pairs]},
                 ["data/site/protein_gap.json"], kind="barLog",
                 sub=f"{g.get('missing', 0):,} reference proteins have no model: "
                     f"{buckets.get('<=400', 0):,} fit the free ESM Atlas API, "
                     f"{sum(buckets.get(k, 0) for k in order[1:]) :,} need GPU folding "
                     "(>3,000 aa are polyproteins: split into domains first).",
                 sub_zh=f"{g.get('missing', 0):,} 个参考蛋白没有模型：其中 "
                       f"{buckets.get('<=400', 0):,} 个可用免费 ESM Atlas API，"
                       f"其余 {sum(buckets.get(k, 0) for k in order[1:]):,} 个需要 GPU 折叠"
                       "（>3,000 aa 是多聚蛋白，应先拆结构域）。",
                 nav="/reference/protein/")


def panel_av():
    """How the missing long proteins can be covered."""
    try:
        h = jload(D / "homology_plan.json")
    except Exception:
        return missing("AV", "Model path for the gap", "homology_plan.json not found",
                       ["data/site/homology_plan.json"])
    b = h.get("buckets") or {}
    if not b:
        return missing("AV", "Model path for the gap", "no buckets",
                       ["data/site/homology_plan.json"])
    queued = h.get("queued") or 0
    no_hit = max(0, queued - (h.get("with_template") or 0))
    pairs = [("Reuse existing model", b.get("reuse_existing")),
             ("Homology modelling", b.get("homology_model")),
             ("AI fold / split domains", (b.get("ai_fold") or 0) + no_hit)]
    pairs = [(k, v) for k, v in pairs if v]
    return panel("AV", "Model path for the gap",
                 {"labels": [p[0] for p in pairs], "values": [p[1] for p in pairs]},
                 ["data/site/homology_plan.json"], kind="barLog",
                 sub=f"{queued:,} proteins >400 aa without a model: {b.get('reuse_existing', 0):,} "
                     "already have an identical/near-identical model on disk (different genome "
                     f"accession, needs linking), {b.get('homology_model', 0):,} can be modelled on a "
                     f"full-chain homolog, the rest need AI folding or domain-level models.",
                 sub_zh=f"{queued:,} 个 >400 aa 的缺模型蛋白：{b.get('reuse_existing', 0):,} 个在磁盘上已有"
                       f"近乎相同的模型（只是换了基因组号，需补链接），{b.get('homology_model', 0):,} 个有全长同源模板"
                       "可直接建模，其余需要 AI 折叠或分结构域建模。",
                 nav="/reference/protein/")


def main() -> int:
    panels = [panel_a(), panel_b(), panel_c(), panel_d(), panel_e(),
              panel_f(), panel_g(), panel_h(), panel_i(),
              panel_j(), panel_k(), panel_l(), panel_m(), panel_n(),
              panel_o(), panel_p(), panel_q(), panel_r(), panel_s(), panel_t(),
              panel_u(), panel_v(), panel_w(), panel_x(), panel_y(), panel_z(),
              panel_aa(), panel_ab(), panel_ac(), panel_ad(), panel_ae(),
              panel_af(), panel_ag(), panel_ah(), panel_ai(), panel_aj(),
              panel_ak(), panel_al(), panel_am(), panel_an(),
              panel_ao(), panel_ap(), panel_aq(), panel_as(), panel_at(),
              panel_au(), panel_av()]

    RENDER = {"A": "stacked", "B": "refLog", "C": "primerLog",
              "D": "immunityLog", "E": "hostvec", "F": "photos",
              "G": "quarantine", "H": "control", "I": "coveragePct",
              "AE": "geneStack", "AG": "geneStack", "AH": "geneStack",
              "AS": "stackAbs"}
    NAVMAP = {"A": "/full/", "B": "/reference/", "C": "/primers/",
              "D": "/genes/", "E": "/relations/", "F": "/photos/",
              "G": "/regulatory/", "H": "/control/", "I": "/statistics/coverage/",
              "AF": "/full/", "AG": "/primers/", "AH": "/primers/",
              "AI": "/photos/", "AJ": "/regulatory/", "AK": "/virus-structure/",
              "AL": "/knowledge/", "AM": "/knowledge/", "AN": "/knowledge/",
              "AO": "/taxa/", "AP": "/taxa/", "AQ": "/taxa/", "AS": "/photos/",
              "AT": "/reference/protein/", "AU": "/reference/protein/",
              "AV": "/reference/protein/"}
    for p in panels:
        p["render"] = RENDER.get(p["id"], "")
        if not p.get("nav"):
            p["nav"] = NAVMAP.get(p["id"], "")

    ZH = {"A": "按公开年份的序列", "B": "参考资源", "C": "引物与 LAMP 目录",
          "D": "免疫基因与抗病毒化合物", "E": "病毒–宿主–介体–传播",
          "F": "症状照片", "G": "检疫与病害", "H": "防控措施",
          "I": "物种资源覆盖", "J": "分类构成", "K": "基因组分子型",
          "L": "序列长度分布", "M": "主要宿主植物", "N": "主要国家/地区",
          "O": "主要病毒科", "P": "基因组拓扑", "Q": "结构模型来源",
          "R": "知识库段落", "S": "平台规模", "T": "TILED 设计口径",
          "U": "引物对质检", "V": "LAMP 质检", "W": "记录来源",
          "X": "分段基因组占比", "Y": "各维度缺口", "Z": "核心完整度",
          "AA": "策展密度", "AB": "宿主界", "AC": "介体条目状态",
          "AD": "检疫条目前列辖区", "AE": "基因家族构成", "AF": "序列类别",
          "AG": "各设计类型质检", "AH": "LAMP 按方法质检", "AI": "照片来源",
          "AJ": "各大洲检疫条目", "AK": "模型置信度", "AL": "知识库文档数",
          "AM": "每文档段落数", "AN": "段落长度分布", "AO": "分类阶元计数",
          "AP": "物种来源覆盖", "AQ": "各阶元知识页面", "AS": "症状×部位照片",
          "AT": "蛋白口径总账", "AU": "模型缺口按长度", "AV": "缺口补齐路径"}
    for p in panels:
        p["title_zh"] = ZH.get(p["id"], p["title"])

    # reading order groups by topic: sequence -> reference -> primers (with the
    # TILED accounting next to the primer catalogue) -> immunity -> ...
    # Coverage-quality panels (old I/Y/Z/AA) are owned by /statistics/coverage/ and
    # /statistics/charts/; old S (platform scale) duplicates /statistics/.
    DESIRED = ["B", "Q", "AK", "AT", "AU", "AV", "A", "W", "X", "AF", "P",
               "C", "U", "V", "T", "AG", "AH",
               "R", "AL", "AM", "AN",
               "K", "L", "N", "J", "O", "AO", "AP", "AQ", "M",
               "F", "AI", "AS", "G", "AJ", "AD", "H",
               "E", "AB", "AC",
               "D", "AE"]
    by_id = {p["id"]: p for p in panels}
    ordered = [by_id[k] for k in DESIRED]
    def _label(i: int) -> str:
        if i < 26:
            return chr(ord("A") + i)
        return chr(ord("A") + i // 26 - 1) + chr(ord("A") + i % 26)

    for i, p in enumerate(ordered):
        p["old_id"] = p["id"]
        p["id"] = _label(i)                  # A..Z, AA, AB, ... in display order
    panels = ordered
    # Order mirrors the front-page card sequence (Reference 1 -> Full 5 ->
    # Primers 6 -> Taxonomy 9 -> Diseases 13 -> Relations 15 -> Genes 19 ->
    # Virus Structure 25 -> data-support pages last).
    SECTION_DEFS = [
        ("Sequences, structures & reference", "序列·结构·参考", 11),
        ("Primers & detection", "引物与检测", 6),
        ("Knowledge base", "知识库", 4),
        ("Taxonomy & sequence features", "分类与序列特征", 9),
        ("Disease, quarantine & control", "病害·检疫·防控", 7),
        ("Hosts, vectors & transmission", "宿主·介体·传播", 3),
        ("Immunity & chemistry", "免疫与化学", 2),
    ]
    secs = []
    pos = 0
    for i, (en, zh, n) in enumerate(SECTION_DEFS, 1):
        ids = []
        for pnl in ordered[pos:pos + n]:
            pnl["section"] = i
            ids.append(pnl["id"])
        secs.append({"id": i, "title": en, "title_zh": zh, "panels": ids})
        pos += n
    assert pos == len(ordered), (pos, len(ordered))

    payload = {
        "generated": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "sections": secs,
        "panels": panels,
        "available": sum(1 for p in panels if p.get("available")),
        "total": len(panels),
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    tmp = OUT.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, OUT)
    print(f"wrote {OUT} · {payload['available']}/{payload['total']} panels")
    for p in panels:
        if p.get("available"):
            print(f"  OK   {p['id']} {p['title']}")
        else:
            print(f"  MISS {p['id']} {p['title']}: {p.get('reason')}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
