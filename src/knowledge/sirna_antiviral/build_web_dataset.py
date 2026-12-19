# -*- coding: utf-8 -*-
"""Build the web payload for the siRNA x plant-virus association layer.

The payload is consumed by two surfaces:

* ``src/web/site/mirna/index.html`` tab ``sirna`` (merged into
  ``data/site/mirna_target_index.json`` as ``sirna_virus`` by
  ``src/tools/mirna_targets/build_mirna_targets.py:attach_sirna_virus``)
* ``/api/v1/mirna/sirna-virus`` (src/web/api_gateway/app.py)

Every count here is recomputed from the module's own TSV outputs; nothing is
hand-typed.  The "usability ladder" is the load-bearing part: 2,696 edges is
the recall, while 464 edges are what a reader may quote as evidence.

Run:  python -I src/knowledge/sirna_antiviral/build_web_dataset.py
"""
from __future__ import annotations

import csv
import json
import os
from collections import Counter, defaultdict
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
EDGES = os.path.join(HERE, "data", "sirna_virus_edges.tsv")
CORE = os.path.join(HERE, "out", "sirna_core_edges.tsv")
PATHWAY = os.path.join(HERE, "data", "sirna_pathway_edges.tsv")
VSIRNA = os.path.join(HERE, "data", "vsirna_by_virus.tsv")
VSIRNA_LINKS = os.path.join(HERE, "data", "vsirna_paper_links.tsv")
SUMMARY = os.path.join(HERE, "out", "summary.json")
SUMMARY_VSIRNA = os.path.join(HERE, "out", "summary_vsirna.json")
OUT = os.path.join(HERE, "out", "sirna_virus_index.json")
PUB = os.path.join(ROOT, "data", "site", "sirna_virus_index.json")

CORE_TIERS = ("experimental_intervention", "mechanistic", "profiling")

AXIS_ZH = {
    "VSR_counter_defence": "VSR 反防御",
    "engineered_siRNA": "工程化 siRNA",
    "exogenous_dsRNA_SIGS": "外源 dsRNA / SIGS",
    "natural_vsiRNA_biogenesis": "天然 vsiRNA 生成",
    "general_RNAi": "泛 RNAi 证据",
}
TIER_ZH = {
    "experimental_intervention": "干预实验",
    "mechanistic": "机制实验",
    "profiling": "测序/谱型",
    "mention": "仅提及",
    "review": "综述",
}


def rows(path):
    with open(path, encoding="utf-8") as fh:
        return list(csv.DictReader(fh, delimiter="\t"))


def as_int(v):
    try:
        return int(float(v))
    except (TypeError, ValueError):
        return 0


def main() -> int:
    edges = rows(EDGES)
    core = rows(CORE)
    pathway = rows(PATHWAY)
    vsirna = rows(VSIRNA)
    links = rows(VSIRNA_LINKS)
    summary = json.load(open(SUMMARY, encoding="utf-8"))
    vsummary = json.load(open(SUMMARY_VSIRNA, encoding="utf-8"))

    core_ids = {r["edge_id"] for r in core}

    # ── sequence layer: per virus species ─────────────────────────────
    seq_by_virus = {}
    for r in vsirna:
        seq_by_virus[r["virus_species"]] = {
            "records": as_int(r["n_records"]),
            "unique": as_int(r["n_unique_sequences"]),
            "hosts": r["hosts"],
            "pmids": [p for p in r["pmids"].split(";") if p],
            "top_tissue": r["top_tissue"],
        }

    # ── pathway layer: per virus species ──────────────────────────────
    path_by_virus = defaultdict(list)
    for r in pathway:
        path_by_virus[r["virus_species"]].append(r["pathway_gene"])

    # ── literature layer: per virus species ───────────────────────────
    per = defaultdict(lambda: {
        "n_edges": 0, "papers": set(), "usable": 0, "usable_papers": set(),
        "tiers": Counter(), "axes": Counter(), "hosts": set(),
        "quote": None, "quote_rank": -1,
    })
    for r in edges:
        v = r["virus_species"]
        d = per[v]
        d["n_edges"] += 1
        d["papers"].add(r["pmid"] or r["doi"] or r["edge_id"])
        d["tiers"][r["evidence_tier"]] += 1
        d["axes"][r["axis"]] += 1
        if r["host"] and r["host"] != "unspecified":
            d["hosts"].update(h for h in r["host"].split(";") if h)
        is_usable = r["edge_id"] in core_ids
        if is_usable:
            d["usable"] += 1
            d["usable_papers"].add(r["pmid"] or r["doi"] or r["edge_id"])
        # best quotable sentence: prefer a usable, sentence-scoped edge
        rank = (2 if is_usable else 0) + (1 if r["evidence_scope"] == "sentence" else 0)
        if r["evidence_quote"] and rank > d["quote_rank"]:
            d["quote_rank"] = rank
            d["quote"] = {
                "quote": r["evidence_quote"],
                "pmid": r["pmid"], "doi": r["doi"], "year": r["year"],
                "journal": r["journal"], "tier": r["evidence_tier"],
                "axis": r["axis"],
                "modality": r["siRNA_modality"],
                "effect": r["effect"],
                "edge_id": r["edge_id"],
            }

    viruses = []
    for v, d in per.items():
        seq = seq_by_virus.get(v)
        genes = sorted(set(path_by_virus.get(v) or []))
        viruses.append({
            "virus_species": v,
            "virus_common": None,  # filled from the edge table below
            "n_edges": d["n_edges"],
            "n_papers": len(d["papers"]),
            "usable_edges": d["usable"],
            "usable_papers": len(d["usable_papers"]),
            "tiers": dict(d["tiers"]),
            "axes": dict(d["axes"]),
            "hosts": sorted(d["hosts"])[:8],
            "n_hosts": len(d["hosts"]),
            "vsirna_records": seq["records"] if seq else 0,
            "vsirna_unique": seq["unique"] if seq else 0,
            "vsirna_pmids": len(seq["pmids"]) if seq else 0,
            "pathway_genes": genes,
            "top_quote": d["quote"],
            "dual_evidence": bool(seq) and d["usable"] > 0,
        })

    # common/family/genus lookup from the edge table (one row per species)
    meta = {}
    for r in edges:
        meta.setdefault(r["virus_species"], (r["virus_common"], r["virus_family"],
                                             r["virus_genus"], r["virus_abbrev"]))
    for row in viruses:
        common, family, genus, abbrev = meta.get(row["virus_species"], ("", "", "", ""))
        row["virus_common"] = common
        row["virus_family"] = family
        row["virus_genus"] = genus
        row["virus_abbrev"] = abbrev

    viruses.sort(key=lambda x: (-x["usable_edges"], -x["n_papers"], x["virus_common"]))

    # ── ladder ────────────────────────────────────────────────────────
    sentence = [r for r in edges if r["evidence_scope"] == "sentence"]
    dual_viruses = [v for v in viruses if v["dual_evidence"]]
    pathway_viruses = sorted({r["virus_species"] for r in pathway})
    core_virus_set = {r["virus_species"] for r in core}
    cat = [r for r in core if r["axis"] != "general_RNAi"]

    ladder = [
        {"step": "L0", "en": "literature edges (recall)",
         "zh": "文献边（召回层）", "edges": len(edges),
         "papers": summary["papers_kept"], "viruses": summary["distinct_viruses"],
         "note": "name + siRNA-term + host-term hits in title/abstract"},
        {"step": "L1", "en": "sentence-scoped evidence",
         "zh": "句子级证据", "edges": len(sentence),
         "papers": len({(r["pmid"] or r["doi"]) for r in sentence}),
         "viruses": len({r["virus_species"] for r in sentence}),
         "note": "quote names the virus and carries an RNAi/silencing term"},
        {"step": "L2", "en": "quotable core set",
         "zh": "可引用的核心集", "edges": len(core),
         "papers": len({(r["pmid"] or r["doi"]) for r in core}),
         "viruses": len(core_virus_set),
         "note": "L1 + tier in experimental/mechanistic/profiling + high confidence"},
        {"step": "L3", "en": "dual evidence (literature + sequenced vsiRNA)",
         "zh": "双证据（文献 + 实测 vsiRNA）",
         "edges": sum(v["usable_edges"] for v in dual_viruses),
         "papers": None, "viruses": len(dual_viruses),
         "note": "core-set viruses that also have PVsiRNAdb reads"},
        {"step": "L4", "en": "pathway-resolved (core + sRNA gene)",
         "zh": "通路人可解释", "edges": sum(v["usable_edges"] for v in viruses
                                             if v["virus_species"] in set(pathway_viruses)),
         "papers": None,
         "viruses": len(core_virus_set & set(pathway_viruses)),
         "note": "core-set viruses that also carry a DCL/AGO/RDR/HEN1/SGS3 edge"},
    ]

    stats = {
        "edges": len(edges),
        "papers": summary["papers_kept"],
        "viruses": summary["distinct_viruses"],
        "hosts": summary["distinct_hosts"],
        "sentence_edges": len(sentence),
        "core_edges": len(core),
        "core_papers": len({(r["pmid"] or r["doi"]) for r in core}),
        "core_viruses": len(core_virus_set),
        "core_edges_excl_general": len(cat),
        "core_viruses_excl_general": len({r["virus_species"] for r in cat}),
        "dual_evidence_viruses": len(dual_viruses),
        "dual_evidence_edges": sum(v["usable_edges"] for v in dual_viruses),
        "pathway_edges": len(pathway),
        "pathway_viruses": len(pathway_viruses),
        "pathway_genes": len({r["pathway_gene"] for r in pathway}),
        # record count = rows of pvsirnadb_vsirna.tsv; a row may carry several
        # virus labels, so per-species assignments sum higher (322,536).
        "vsirna_records": vsummary["vsirna_records"],
        "vsirna_assignments": vsummary["vsirna_record_virus_assignments"],
        "vsirna_viruses": len(vsirna),
        "vsirna_pmids": vsummary["vsirna_pmids"],
        "dual_papers": sum(1 for r in links if r["link_type"] == "dual_evidence"),
        "sequence_only_papers": sum(1 for r in links if r["link_type"] == "sequence_only"),
        "literature_only_papers": sum(1 for r in links if r["link_type"] == "literature_only"),
        "vsirna_unique": vsummary["vsirna_distinct_sequences"],
    }

    # Truncate the exemplar sentence for the payload: the untruncated quote is
    # in data/sirna_virus_edges.tsv (evidence_quote), keyed by edge_id.
    for row in viruses:
        q = row.get("top_quote")
        if q and len(q["quote"]) > 320:
            q["quote"] = q["quote"][:317].rstrip() + "…"
            q["truncated"] = True

    doc = {
        "schema": "pvdb.sirna_virus/1",
        "generated": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "scope": (
            "Plant-virus siRNA association layer: literature edges (Europe PMC + local "
            "corpus), PVsiRNAdb sequenced vsiRNA reads, and sRNA-pathway gene mentions. "
            "Literature evidence is paper-level; only evidence_scope=sentence edges may be "
            "quoted on their own."
        ),
        "sources": {
            "literature_edges": "src/knowledge/sirna_antiviral/data/sirna_virus_edges.tsv",
            "core_edges": "src/knowledge/sirna_antiviral/out/sirna_core_edges.tsv",
            "pathway_edges": "src/knowledge/sirna_antiviral/data/sirna_pathway_edges.tsv",
            "vsirna_layer": "src/knowledge/sirna_antiviral/data/vsirna_by_virus.tsv + out/summary_vsirna.json (PVsiRNAdb)",
            "corpus": summary["corpus_file"],
        },
        "ladder": ladder,
        "stats": stats,
        "axes": [{"axis": k, "label_zh": AXIS_ZH.get(k, k), "n": v}
                 for k, v in sorted(summary["axes"].items(), key=lambda x: -x[1])],
        "tiers": [{"tier": k, "label_zh": TIER_ZH.get(k, k), "n": v}
                  for k, v in sorted(summary["tiers"].items(), key=lambda x: -x[1])],
        "caveats": [
            "tier/axis are paper-level; several edges of one paper share them",
            "vsirna_records are sequencing reads, not independent experiments",
            "siRNA_modality empty means the paper only assayed VSR activity",
            "CaMV uses the VMR abbreviation CMV; distinguish it by virus_common",
            "Europe PMC recall is capped at 1,200 records per query (12/14 hit it)",
            "hosts[] lists at most 8 names; n_hosts is the full count",
        ],
        "viruses": viruses,
    }

    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    for path in (OUT, PUB):
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(doc, fh, ensure_ascii=False, separators=(",", ":"))
        os.replace(tmp, path)
        print("wrote", path, os.path.getsize(path), "bytes")
    print(json.dumps({k: stats[k] for k in (
        "core_edges", "core_papers", "core_viruses", "dual_evidence_viruses",
        "dual_evidence_edges", "pathway_viruses", "core_viruses_excl_general")},
        ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
