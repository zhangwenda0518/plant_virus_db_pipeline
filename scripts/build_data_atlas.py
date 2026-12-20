#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""scripts/build_data_atlas.py

Builds data/site/data_atlas.json — the data behind the PVDP Data Atlas page at
/statistics/atlas/. Every value is derived from files the site already ships
(the same snapshots that feed /statistics/coverage/, /relations/, /chem/, /statistics/ and
the dataset overview), so the atlas cannot drift from the rest of the site.

Run from the repository root:

    python scripts/build_data_atlas.py
    python scripts/build_data_atlas.py --now 2026-12-19T00:00:00Z

Schema ``pvdb-data-atlas/1.0``::

    {
      "schema": "pvdb-data-atlas/1.0",
      "generated_at": "...",
      "edition": "2026-12-17-rc2",
      "kpis": [...],
      "entityTreemap": [...],
      "virusFamilyScatter": [...],
      "hostSunburst": [...],
      "coverageRadar": {"indicators": [...], "values": [...]},
      "sourceMatrix": {"metrics": [...], "sources": [...], "heatmap": [...]},
      "evidenceComposition": {"sources": [...], "metrics": [...], "note": "..."},
      "molecularWeight": {"groups": [...], "display_cap": 1450, ...},
      "moleculeScatter": [...],
      "vectorRose": [...],
      "sequenceFunnel": [...]
    }

Missing inputs are skipped explicitly rather than filled with invented zeros.
"""
from __future__ import annotations

import argparse
import json
import math
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List

ROOT = Path(__file__).resolve().parent.parent
D = ROOT / "data" / "site"
OUT = D / "data_atlas.json"

SCHEMA = "pvdb-data-atlas/1.0"
DISPLAY_CAP = 1450.0
LIPINSKI_REF = 500.0

# Palette shared with the statistical-atlas presentation (green/botanical base
# with blue/orange/purple evidence accents).
PALETTE = ["#087e80", "#3d8b57", "#c56e1e", "#65539b", "#356c9a", "#b27320", "#a84e3b"]
SOURCE_COLORS = {
    "NCBI / GenBank": "#4f95ae",
    "ICTV VMR": "#397b52",
    "EPPO": "#c69630",
    "DPVweb": "#3a6f9c",
    "Virus-Host DB": "#789447",
    "WUR vector database": "#2d8d83",
    "1KP": "#9bb765",
    "Literature corpus": "#8b7665",
    "CNKI": "#a25a3c",
    "Antiviral curation": "#bb5f55",
    "ChEMBL": "#67549a",
    "PubChem": "#b85a6a",
    "Fold models (homology + AI)": "#158684",
    "RCSB PDB": "#386ca8",
    "Bugwood": "#8a6a4f",
    "Plantwise": "#d47b38",
}
METRIC_COLORS = ["#6a9b67", "#d1874a", "#49a09a", "#c69b36", "#4f7ca7",
                 "#745e9e", "#b86559", "#2f8b82", "#8c7864", "#3d8b57",
                 "#356c9a", "#b27320"]


def jload(name: str) -> Any:
    return json.loads((D / name).read_text(encoding="utf-8"))


def num(x: Any, default: float = 0.0) -> float:
    try:
        v = float(x)
        return v if math.isfinite(v) else default
    except (TypeError, ValueError):
        return default


def pct(part: float, whole: float) -> float:
    return round(100.0 * part / whole, 2) if whole else 0.0


def quantile(sorted_vals: List[float], p: float) -> float:
    if not sorted_vals:
        return 0.0
    if len(sorted_vals) == 1:
        return sorted_vals[0]
    k = (len(sorted_vals) - 1) * p
    f = math.floor(k)
    c = math.ceil(k)
    if f == c:
        return sorted_vals[int(k)]
    return sorted_vals[f] + (sorted_vals[c] - sorted_vals[f]) * (k - f)


def kde_grid(values: List[float], cap: float, step: float = 10.0) -> List[List[float]]:
    """Gaussian KDE on a fixed 0..cap grid, normalised to peak 1.0.

    Uses Silverman's rule of thumb. Values above the display cap stay in the
    count/quantile summaries but do not influence the displayed cloud, matching
    the note printed under the chart.
    """
    import numpy as np

    arr = np.asarray([v for v in values if 0 <= v <= cap], dtype=float)
    grid = np.arange(0.0, cap + step * 0.5, step, dtype=float)
    if arr.size < 2:
        return [[round(float(x), 1), 0.0] for x in grid]
    std = float(arr.std(ddof=1))
    bw = 1.06 * std * (arr.size ** (-0.2)) if std > 0 else 1.0
    bw = max(bw, 8.0)
    # Evaluate in chunks to keep memory flat on the 25k background layer.
    dens = np.zeros_like(grid)
    chunk = 4000
    for i in range(0, arr.size, chunk):
        part = arr[i:i + chunk]
        z = (grid[:, None] - part[None, :]) / bw
        dens += np.exp(-0.5 * z * z).sum(axis=1)
    dens = dens / (arr.size * bw * math.sqrt(2.0 * math.pi))
    peak = float(dens.max())
    if peak > 0:
        dens = dens / peak
    return [[round(float(x), 1), round(float(y), 4)] for x, y in zip(grid, dens)]


def group_stats(values: List[float], cap: float, sample_n: int = 650) -> Dict[str, Any]:
    vals = sorted(float(v) for v in values if math.isfinite(float(v)))
    if not vals:
        return {"count": 0, "median": 0, "q1": 0, "q3": 0, "p05": 0, "p95": 0,
                "under_500_percent": 0, "density": [], "sample": []}
    sample = vals if len(vals) <= sample_n else vals[:: max(1, len(vals) // sample_n)][:sample_n]
    return {
        "count": len(vals),
        "median": round(quantile(vals, 0.5), 2),
        "q1": round(quantile(vals, 0.25), 2),
        "q3": round(quantile(vals, 0.75), 2),
        "p05": round(quantile(vals, 0.05), 2),
        "p95": round(quantile(vals, 0.95), 2),
        "under_500_percent": round(100.0 * sum(1 for v in vals if v <= LIPINSKI_REF) / len(vals), 1),
        "density": kde_grid(vals, cap),
        "sample": [round(v, 1) for v in sample],
    }


def build() -> Dict[str, Any]:
    matrix = jload("coverage_matrix.json")
    summary = jload("coverage_summary.json")
    stats = jload("statistics.json")
    scale = {x["key"]: x["value"] for x in stats.get("data_scale", [])}
    platform = jload("platform_stats.json").get("stats", {})
    dashboard = jload("dashboard_stats.json")
    host_tree = jload("host_tree.json")
    vectors = jload("virus_vector_merged.json")
    gallery = jload("unified_gallery.json")
    compounds = jload("compound_index.json")
    general_av = jload("general_antivirals.json")
    diseases = jload("disease_index_curated_v5.json")
    disease_stats = diseases.get("stats", {})
    control = jload("control_strategies.json")
    eppo_ds = jload("control_eppo_datasheet.json")
    taxonomy = jload("reference_taxonomy.json")
    kb = jload("kb_sources.json")
    mirna = jload("mirna_stats.json")
    map_path = D / "symptom_records.json"
    symptom_records = jload("symptom_records.json") if map_path.exists() else []
    onekp_summary = json.loads((ROOT / "src/tools/onekp_virus" / ".cache" / "onekp_summary.json").read_text(encoding="utf-8")) \
        if (ROOT / "src/tools/onekp_virus" / ".cache" / "onekp_summary.json").exists() else {}

    species_total = len(matrix)
    has_ref = sum(1 for r in matrix if (r.get("ref_records") or 0) > 0)
    has_vector_taxon = sum(1 for r in matrix if r.get("has_vector_taxon"))
    has_structure = sum(1 for r in matrix if (r.get("structure_proteins") or 0) > 0)

    # ---------------------------------------------------------------- KPIs
    kpis = [
        {"label": "Viruses", "label_zh": "病毒物种", "value": species_total,
         "color": "#087e80", "href": "/statistics/coverage/",
         "note": "Species rows in the coverage snapshot (data/site/coverage_matrix.json)."},
        {"label": "Host relations", "label_zh": "宿主关联", "value": int(host_tree.get("n_virus_links") or 0),
         "color": "#3d8b57", "href": "/relations/",
         "note": "Virus-host links in host_tree.json (GenBank host layer, plant hosts)."},
        {"label": "Disease relations", "label_zh": "病害关联", "value": int(disease_stats.get("curated_links") or 0),
         "color": "#c56e1e", "href": "/diseases/",
         "note": "Curated virus-disease links in disease_index_curated_v5.json."},
        {"label": "Archive sequences", "label_zh": "归档序列", "value": int(scale.get("full_records") or 0),
         "color": "#356c9a", "href": "/full/",
         "note": "Metadata rows in the full archive (Plant_Virus_Full.Info.tsv)."},
        {"label": "Compounds", "label_zh": "化合物", "value": int(scale.get("compounds") or len(compounds.get("compounds", []))),
         "color": "#65539b", "href": "/chem/",
         "note": "Curated plant-antiviral compounds (compound_index.json)."},
        {"label": "Structure models", "label_zh": "结构模型", "value": int(scale.get("structure_best_models") or scale.get("atlas_proteins_with_model") or 0),
         "color": "#2f7294", "href": "/structures3d/#browse",
         "note": "One available model per covered Atlas protein."},
    ]

    # ------------------------------------------------------- Entity treemap
    vector_names = set()
    for v in vectors.get("viruses", []):
        for nm in v.get("vectors") or []:
            if nm:
                vector_names.add(str(nm).strip())
        for rel in v.get("relationships") or []:
            if rel.get("vector"):
                vector_names.add(str(rel["vector"]).strip())
    entity_treemap = [
        {"name": "Pathogen and crop biology", "children": [
            {"name": "Viruses", "value": species_total},
            {"name": "Host plants", "value": int(host_tree.get("n_hosts") or 0)},
            {"name": "Diseases", "value": int(disease_stats.get("diseases") or 0)},
            {"name": "Vector taxa", "value": len(vector_names)},
            {"name": "Symptom records", "value": len(symptom_records)},
            {"name": "Control strategies", "value": int(control.get("summary", {}).get("strategies") or 0)},
        ]},
        {"name": "Molecular and chemical evidence", "children": [
            {"name": "Compounds", "value": len(compounds.get("compounds", []))},
            {"name": "Compound-virus links", "value": int(compounds.get("stats", {}).get("virus_links") or 0)},
            {"name": "Structure models", "value": int(scale.get("structure_best_models") or scale.get("atlas_proteins_with_model") or 0)},
            {"name": "Immunity genes", "value": int(platform.get("immune_genes") or 0)},
            {"name": "Core miRNA edges", "value": int(mirna.get("stats", {}).get("core_edges") or 0)},
        ]},
        {"name": "Media and sequence assets", "children": [
            {"name": "Archive sequences", "value": int(scale.get("full_records") or dashboard.get("full", {}).get("kpis", {}).get("sequences") or 0)},
            {"name": "Reference records", "value": int(scale.get("ref_records") or platform.get("reference_records") or 0)},
            {"name": "Photos", "value": len(gallery)},
            {"name": "Papers tracked", "value": int(platform.get("papers_tracked") or 0)},
            {"name": "Primer pairs", "value": int(scale.get("primer_pairs") or 0)},
        ]},
    ]

    # ---------------------------------------------- Virus family evidence map
    fam_rows: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for r in matrix:
        fam_rows[(r.get("family") or "Unclassified").strip() or "Unclassified"].append(r)

    # Resolve curated disease links to families: prefer the link's own family,
    # then fall back to the coverage-matrix lookup by ICTV/synonym name.
    name_family = {}
    for r in matrix:
        for nm in (r.get("ictv_name"), *(str(r.get("ncbi_names") or "").split(";"))):
            key = (nm or "").strip().lower()
            if key:
                name_family[key] = (r.get("family") or "Unclassified").strip() or "Unclassified"
    disease_family = Counter()
    disease_unresolved = 0
    for dis in diseases.get("diseases", []):
        for dv in dis.get("viruses") or []:
            fam = (dv.get("family") or "").strip()
            if not fam or fam == "Unknown":
                fam = ""
                for key in (dv.get("ictv_species"), dv.get("virus")):
                    k = (key or "").strip().lower()
                    if k in name_family:
                        fam = name_family[k]
                        break
            if fam:
                disease_family[fam] += 1
            else:
                disease_unresolved += 1

    family_scatter = []
    for fam, rows in fam_rows.items():
        n = len(rows)
        avg_hosts = round(sum(num(r.get("n_hosts_curated")) for r in rows) / n, 2) if n else 0.0
        family_scatter.append({
            "family": fam,
            "virus_count": n,
            "avg_hosts": avg_hosts,
            "disease_relations": int(disease_family.get(fam, 0)),
            "sequence_accessions": int(sum(num(r.get("n_full")) for r in rows)),
            "target_structures": int(sum(num(r.get("structure_proteins")) for r in rows)),
            "image_records": int(sum(num(r.get("photos_count")) for r in rows)),
        })
    family_scatter.sort(key=lambda x: x["virus_count"], reverse=True)

    # ------------------------------------------------------- Host sunburst
    categories: Dict[str, Counter] = defaultdict(Counter)
    host_total = 0

    def walk_hosts(node: Dict[str, Any], group_name: str) -> None:
        nonlocal host_total
        for h in node.get("hosts") or []:
            cat = (h.get("category") or group_name or "Other").strip() or "Other"
            order = (h.get("order") or "Unknown").strip() or "Unknown"
            categories[cat][order] += 1
            host_total += 1
        for child in node.get("children") or []:
            walk_hosts(child, group_name)

    for grp in host_tree.get("groups", []):
        walk_hosts(grp, grp.get("name") or "Other")

    host_sunburst = []
    cats_sorted = sorted(categories.items(), key=lambda kv: sum(kv[1].values()), reverse=True)
    for cat, orders in cats_sorted:
        total = sum(orders.values())
        items = orders.most_common()
        top = items[:11]
        rest = items[11:]
        children = [{"name": o, "value": c} for o, c in top]
        if rest:
            children.append({"name": "Other orders", "value": sum(c for _, c in rest)})
        host_sunburst.append({"name": cat, "value": total, "children": children})

    # ------------------------------------------------------- Coverage radar
    radar_defs = [
        ("Sequence", "序列", "has_ref_sequence", has_ref),
        ("Complete genome", "完整基因组", "has_complete_genome", int(summary.get("has_complete_genome") or 0)),
        ("Host range", "宿主范围", "has_any_host", int(summary.get("has_any_host") or 0)),
        ("Vector taxon", "介体分类", "has_vector_taxon", has_vector_taxon),
        ("Primer", "引物", "has_primer", int(summary.get("has_primer") or 0)),
        ("Structure", "结构", "has_structure", has_structure),
        ("Photo", "照片", "has_photo", int(summary.get("has_photo") or 0)),
        ("Symptom", "症状", "has_symptom", int(summary.get("has_symptom") or 0)),
        ("DPV", "DPV 描述", "has_dpv", int(summary.get("has_dpv") or 0)),
        ("Literature", "文献", "has_literature", int(summary.get("has_literature") or 0)),
    ]
    coverage_radar = {
        "total": species_total,
        "indicators": [
            {"name": en, "name_zh": zh, "key": key, "max": 100,
             "count": count, "total": species_total, "pct": pct(count, species_total)}
            for en, zh, key, count in radar_defs
        ],
        "values": [pct(count, species_total) for _, _, _, count in radar_defs],
    }

    # --------------------------------------------------- Source contribution field
    gallery_sources = Counter((g.get("source") or "Unknown") for g in gallery)
    struct_sources = Counter()
    for r in matrix:
        raw = (r.get("structure_sources") or "").strip()
        for part in raw.split(";"):
            if ":" in part:
                k, v = part.split(":", 1)
                try:
                    struct_sources[k.strip()] += int(v)
                except ValueError:
                    pass
    fold_models = sum(struct_sources.get(k, 0) for k in ("Modeller", "AF3", "SELF", "ESMFold2", "VAD"))
    kb_detail = kb.get("detail") or {}

    def kb_docs(name: str) -> int:
        return int((kb_detail.get(name) or {}).get("documents") or 0)

    tax_counts = taxonomy.get("counts", {})
    disease_eppo_links = int(disease_stats.get("eppo_common_name_links") or 0)
    onekp_pairs_path = ROOT / "src/tools/onekp_virus" / "results" / "virus_host_pairs_all.csv"
    onekp_pairs = max(0, sum(1 for _ in onekp_pairs_path.open(encoding="utf-8", errors="ignore")) - 1) \
        if onekp_pairs_path.exists() else 0
    comp_stats = compounds.get("stats", {})

    matrix_metrics = [
        ("species", "Species", "物种"),
        ("host_links", "Host links", "宿主关联"),
        ("disease_links", "Disease links", "病害关联"),
        ("vector_links", "Vector links", "介体关联"),
        ("control", "Control", "防控记录"),
        ("sequences", "Sequences", "序列记录"),
        ("structures", "Structures", "结构模型"),
        ("compounds", "Compounds", "化合物"),
        ("activity_rows", "Activity rows", "活性记录"),
        ("compound_links", "Compound links", "化合物-病毒关联"),
        ("images", "Images", "图像记录"),
        ("kb_docs", "KB docs", "知识库文档"),
    ]
    vec_stats = vectors.get("stats", {})

    source_rows = [
        ("NCBI / GenBank", "Taxonomy, sequence & host metadata",
         "Full-layer GenBank/RefSeq sequences plus the GenBank host column behind host_tree.json.",
         {"species": has_ref, "host_links": int(host_tree.get("n_virus_links") or 0),
          "sequences": int(scale.get("full_records") or dashboard.get("full", {}).get("kpis", {}).get("sequences") or 0)}),
        ("ICTV VMR", "Taxonomy & nomenclature",
         "ICTV Virus Metadata Resource MSL41 matched to reference species labels.",
         {"species": int(tax_counts.get("matched_vmr_exact") or 0) + int(tax_counts.get("matched_vmr_alias") or 0),
          "kb_docs": kb_docs("ICTV")}),
        ("EPPO", "Disease, control & images",
         "EPPO disease common names, datasheet control records and gallery photographs.",
         {"disease_links": disease_eppo_links,
          "control": int((eppo_ds.get("stats") or {}).get("records") or 0),
          "images": gallery_sources.get("EPPO", 0)}),
        ("DPVweb", "Descriptions & historical figures",
         "DPV descriptions mapped to species plus historical figures and full-text documents.",
         {"species": int((summary.get("dpv_entries") or {}).get("mapped_species") or 0),
          "images": gallery_sources.get("DPV", 0), "kb_docs": kb_docs("DPV")}),
        ("Virus-Host DB", "Host & vector evidence",
         "Vector relationships merged from Virus-Host DB and its RAG corpus.",
         {"vector_links": int(vec_stats.get("vh_relationships") or 0), "kb_docs": kb_docs("VirusHostDB")}),
        ("WUR vector database", "Vector-host records",
         "Wageningen vector-host records merged into the transmission layer.",
         {"vector_links": int(vec_stats.get("wur_records") or 0)}),
        ("1KP", "Plant transcriptome virus screening",
         "1KP transcriptome screening: virus species detected and high-confidence host links.",
         {"species": int(onekp_summary.get("virus_species_raw") or platform.get("onekp_screened") or 0),
          "host_links": onekp_pairs}),
        ("Literature corpus", "Full-text & abstract evidence",
         "PubMed/OA corpus indexed for vector and compound evidence.",
         {"vector_links": int(vec_stats.get("lit_edges_matched") or 0), "kb_docs": kb_docs("Papers")}),
        ("CNKI", "Chinese literature corpus",
         "CNKI records mapped to plant viruses and indexed for retrieval.",
         {"kb_docs": kb_docs("CNKI")}),
        ("Antiviral curation", "Plant-virus compound bioactivity",
         "Curated plant-antiviral compounds, activity rows and virus-compound links.",
         {"compounds": len(compounds.get("compounds", [])),
          "activity_rows": int(comp_stats.get("activity_rows") or 0),
          "compound_links": int(comp_stats.get("virus_links") or 0),
          "kb_docs": kb_docs("Antivirals")}),
        ("ChEMBL", "Chemical cross-reference & bioactivity",
         "Curated compounds mapped to ChEMBL identifiers by InChIKey.",
         {"compounds": int(comp_stats.get("mapped_chembl") or 0)}),
        ("PubChem", "Chemical structures",
         "Curated compounds with PubChem identifiers and computed properties.",
         {"compounds": int(comp_stats.get("mapped_pubchem") or 0)}),
        ("Fold models (homology + AI)", "Predicted protein structures",
         "Modeller, AF3, SELF, ESMFold2 and VAD models mapped to viral proteins.",
         {"structures": fold_models}),
        ("RCSB PDB", "Experimental structures",
         "Experimentally determined structures mapped to viral proteins.",
         {"structures": int(struct_sources.get("PDB", 0))}),
        ("Bugwood", "Plant-disease photographs",
         "Bugwood image records in the unified symptom-photo gallery.",
         {"images": gallery_sources.get("Bugwood", 0)}),
        ("Plantwise", "Plant-disease photographs",
         "Plantwise image records in the unified symptom-photo gallery.",
         {"images": gallery_sources.get("Plantwise", 0)}),
    ]

    metrics = [{"key": k, "label": en, "label_zh": zh} for k, en, zh in matrix_metrics]
    sources = []
    heatmap = []
    for si, (name, domain, desc, vals) in enumerate(source_rows):
        clean_vals = {k: int(v) for k, v in vals.items() if int(v or 0) > 0}
        breadth = len(clean_vals)
        sources.append({
            "source": name,
            "domain": domain,
            "color": SOURCE_COLORS.get(name, PALETTE[si % len(PALETTE)]),
            "description": desc,
            "breadth": breadth,
            "breadth_score": 0.0,
            "values": clean_vals,
        })

    for mi, (mkey, _, _) in enumerate(matrix_metrics):
        max_v = max((s["values"].get(mkey, 0) for s in sources), default=0)
        if max_v <= 0:
            continue
        denom = math.log10(max_v + 1)
        for si, s in enumerate(sources):
            v = s["values"].get(mkey, 0)
            if v <= 0:
                continue
            score = round(100.0 * math.log10(v + 1) / denom, 2)
            heatmap.append([mi, si, score, int(v)])
            s["breadth_score"] += score / 100.0
    for s in sources:
        s["breadth_score"] = round(s["breadth_score"], 3)

    source_matrix = {
        "metrics": metrics,
        "sources": sources,
        "heatmap": heatmap,
        "normalization": "Per-metric log10 normalization to the maximum displayed source.",
    }

    # --------------------------------------------------- Evidence flow Sankey
    ev_sources = [{"source": s["source"], "domain": s["domain"], "color": s["color"]}
                  for s in sources if s["breadth"] > 0]
    ev_metrics = []
    for mkey, mlabel, _ in matrix_metrics:
        entries = []
        total = 0
        for s in sources:
            v = s["values"].get(mkey, 0)
            if v > 0:
                entries.append({"source": s["source"], "raw": int(v)})
                total += int(v)
        if total <= 0:
            continue
        for e in entries:
            e["percent"] = round(100.0 * e["raw"] / total, 2)
        ev_metrics.append({"key": mkey, "label": mlabel, "total_support": int(total), "sources": entries})
    evidence_composition = {
        "sources": ev_sources,
        "metrics": ev_metrics,
        "target": "PVDP",
        "note": "Merged evidence can cite more than one upstream source. "
                "Percentages summarize relative source support, not mutually exclusive ownership.",
    }

    # --------------------------------------------------- Molecular-weight raincloud
    mw_col = 4  # fields: id, name, sources, formula, mw, ...
    gen_mw = [num(c[mw_col]) for c in general_av.get("compounds", [])
              if isinstance(c, list) and len(c) > mw_col and isinstance(c[mw_col], (int, float)) and num(c[mw_col]) > 0]
    cur_mw = [num(c.get("mw")) for c in compounds.get("compounds", [])
              if isinstance(c.get("mw"), (int, float)) and num(c.get("mw")) > 0]

    g_bg = group_stats(gen_mw, DISPLAY_CAP)
    g_pv = group_stats(cur_mw, DISPLAY_CAP)
    molecular_weight = {
        "display_cap": DISPLAY_CAP,
        "reference_weight": LIPINSKI_REF,
        "note": "Density is displayed from 0 to 1,450 Da; values above the display range remain "
                "included in counts and quantile summaries. The background group is the general "
                "antiviral chemistry layer; the direct group is the PVDP curated plant-virus compound set.",
        "groups": [
            {"label": "General antiviral library", "label_zh": "通用抗病毒化合物库",
             "source": "data/site/general_antivirals.json", "scope": "general_antiviral_background",
             "color": "#65539b", "median_label": "background", **g_bg},
            {"label": "PVDP curated compounds", "label_zh": "PVDP 整理化合物",
             "source": "data/site/compound_index.json", "scope": "plant_virus_direct",
             "color": "#bb5f55", "median_label": "plant-virus", **g_pv},
        ],
    }

    # --------------------------------------------------- Small-molecule property space
    molecule_scatter = []
    molecule_excluded_high_mw = 0
    for c in compounds.get("compounds", []):
        if not all(isinstance(c.get(k), (int, float)) for k in ("mw", "xlogp", "tpsa")):
            continue
        # Keep the property view in the small-molecule window (MW <= 1,500 Da);
        # a handful of peptides/proteins (lactoferrin, defensin, melittin, ...)
        # remain in compound_index.json but would stretch the axis by 4x.
        if num(c.get("mw")) > 1500:
            molecule_excluded_high_mw += 1
            continue
        series = "ChEMBL" if c.get("chembl_id") else ("PubChem" if c.get("pubchem_cid") else "Curated")
        molecule_scatter.append({
            "name": c.get("name") or c.get("pref_name") or c.get("compound_id") or "",
            "value": [
                round(num(c.get("mw")), 1),
                round(num(c.get("xlogp")), 2),
                round(num(c.get("tpsa")), 1),
                series,
                c.get("name") or "",
                c.get("compound_id") or "",
                int(c.get("n_viruses") or 0),
                int(c.get("n_pairs") or 0),
                int(c.get("n_papers") or 0),
            ],
        })

    # --------------------------------------------------- Transmission vector rose
    order_counts = Counter()
    for v in vectors.get("viruses", []):
        for rel in v.get("relationships") or []:
            order_counts[(rel.get("vector_order") or "Unknown").strip() or "Unknown"] += 1
    total_vec = sum(order_counts.values())
    rose_items = order_counts.most_common()
    keep = rose_items[:5]
    tail = rose_items[5:]
    vector_rose = [
        {"name": o, "value": int(c), "percent": round(100.0 * c / total_vec, 1)}
        for o, c in keep
    ]
    if tail:
        tail_n = sum(c for _, c in tail)
        vector_rose.append({"name": "Other", "value": int(tail_n),
                            "percent": round(100.0 * tail_n / total_vec, 1)})
    vector_rose_total = total_vec

    # --------------------------------------------------- Sequence pipeline funnel
    sequence_funnel = [
        {"name": "Full archive", "name_zh": "全量归档", "value": int(scale.get("full_records") or 0)},
        {"name": "Reference records", "name_zh": "参考层记录", "value": int(scale.get("ref_records") or 0)},
        {"name": "Non-redundant", "name_zh": "非冗余参考", "value": int(scale.get("ref_nr_records") or 0)},
        {"name": "Species representatives", "name_zh": "物种代表记录", "value": int(scale.get("ref_species_rep_records") or 0)},
        {"name": "Coverage snapshot", "name_zh": "覆盖快照物种", "value": species_total},
    ]

    doc = {
        "schema": SCHEMA,
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "edition": stats.get("data_version") or "",
        "kpis": kpis,
        "entityTreemap": entity_treemap,
        "virusFamilyScatter": family_scatter,
        "virusFamilyScatterMeta": {
            "families": len(family_scatter),
            "disease_links_resolved": sum(disease_family.values()),
            "disease_links_unresolved": disease_unresolved,
        },
        "hostSunburst": host_sunburst,
        "hostSunburstMeta": {"hosts": host_total, "categories": len(host_sunburst)},
        "coverageRadar": coverage_radar,
        "sourceMatrix": source_matrix,
        "evidenceComposition": evidence_composition,
        "molecularWeight": molecular_weight,
        "moleculeScatter": molecule_scatter,
        "moleculeScatterMeta": {
            "plotted": len(molecule_scatter),
            "excluded_high_mw": molecule_excluded_high_mw,
            "mw_limit": 1500,
        },
        "vectorRose": vector_rose,
        "vectorRoseMeta": {
            "relationships": vector_rose_total,
            "other_breakdown": [{"name": o, "value": int(c)} for o, c in tail],
        },
        "sequenceFunnel": sequence_funnel,
        "sources": {
            "kpis": ["data/site/statistics.json", "data/site/coverage_matrix.json",
                     "data/site/host_tree.json", "data/site/disease_index_curated_v5.json",
                     "data/site/compound_index.json"],
            "entityTreemap": ["data/site/coverage_matrix.json", "data/site/host_tree.json",
                              "data/site/disease_index_curated_v5.json", "data/site/virus_vector_merged.json",
                              "data/site/symptom_records.json", "data/site/control_strategies.json",
                              "data/site/compound_index.json", "data/site/mirna_stats.json",
                              "data/site/unified_gallery.json", "data/site/statistics.json"],
            "virusFamilyScatter": ["data/site/coverage_matrix.json", "data/site/disease_index_curated_v5.json"],
            "hostSunburst": ["data/site/host_tree.json"],
            "coverageRadar": ["data/site/coverage_matrix.json", "data/site/coverage_summary.json"],
            "sourceMatrix": ["data/site/coverage_matrix.json", "data/site/host_tree.json",
                             "data/site/coverage_summary.json", "data/site/disease_index_curated_v5.json",
                             "data/site/unified_gallery.json", "data/site/compound_index.json",
                             "data/site/virus_vector_merged.json", "data/site/kb_sources.json",
                             "data/site/control_eppo_datasheet.json", "data/site/reference_taxonomy.json",
                             "src/tools/onekp_virus/.cache/onekp_summary.json", "src/tools/onekp_virus/results/virus_host_pairs_all.csv"],
            "molecularWeight": ["data/site/general_antivirals.json", "data/site/compound_index.json"],
            "moleculeScatter": ["data/site/compound_index.json"],
            "vectorRose": ["data/site/virus_vector_merged.json"],
            "sequenceFunnel": ["data/site/statistics.json", "data/site/coverage_matrix.json"],
        },
    }
    return doc


def main(argv: Iterable[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Build data/site/data_atlas.json")
    ap.add_argument("--out", default=str(OUT), help="output JSON path")
    ap.add_argument("--now", default=None, help="override generated_at timestamp (UTC ISO)")
    args = ap.parse_args(list(argv) if argv is not None else None)
    doc = build()
    if args.now:
        doc["generated_at"] = args.now
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(out.suffix + ".tmp")
    tmp.write_text(json.dumps(doc, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    tmp.replace(out)
    print(f"[ok] {out} ({out.stat().st_size:,} bytes)")
    print(f"     species={len(doc['virusFamilyScatter'])} families, "
          f"hosts={doc['hostSunburstMeta']['hosts']}, "
          f"sources={len(doc['sourceMatrix']['sources'])}, "
          f"molecules={len(doc['moleculeScatter'])}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
