# -*- coding: utf-8 -*-
"""Build the miRNA target layer: PVDB-M entities + prediction edges.

Schema contract is consumed by /mirna/ page and /api/v1/mirna/*:
  stats{mirnas,viruses,edges,by_consensus,by_status,linked_pvdb_targets,
        pvdb_unlinked,host_species,by_family_top10}
  mirnas[{mirna_id,name,sequence,species,length,edge_count,virus_count}]
  edges[{edge_id,mirna_id,virus_acc,virus_name,virus_family,gene,product,status,
         category,num_algorithms,consensus_level,best_energy,seed_perfect,
         seed_quality_score,target_start,target_end,pvdb_target_id,host_species}]
"""
from __future__ import annotations

import json
import os
import re
from collections import Counter
from datetime import datetime, timezone

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
PRED = os.path.join(ROOT, "src/tools/pamirdb", "data", "predictions_v7_annotated.json")
LIB = os.path.join(ROOT, "src/tools/pamirdb", "data", "mirna", "plant_mirnas_full.json")
TARGETS = os.path.join(ROOT, "data", "site", "target_index.json")
OUT_DIR = os.path.join(ROOT, "src/tools/mirna_targets", "data")
OUT_PATH = os.path.join(OUT_DIR, "mirna_target_index.json")
CORE_OUT_PATH = os.path.join(OUT_DIR, "mirna_target_index_core.json")
PUB_PATH = os.path.join(ROOT, "data", "site", "mirna_target_index.json")
CORE_PUB_PATH = os.path.join(ROOT, "data", "site", "mirna_target_index_core.json")
PUB_STATS_PATH = os.path.join(ROOT, "data", "site", "mirna_stats.json")

# High-confidence core layer (2026-11-17): three scoring layers, a perfect
# 7/7 Watson-Crick seed, at most one mismatch, >=80% identity, MFE <= -25,
# at most four gap columns and >=90% query coverage.
CORE_MIN_IDENTITY = 80.0
CORE_MAX_MISMATCHES = 1
CORE_MAX_ENERGY = -25.0
CORE_MAX_GAPS = 4
CORE_MIN_COVER = 90.0
CORE_DEFINITION = {
    "consensus_level": "MEDIUM",
    "seed_perfect_wc": 7,
    "miranda_mismatches_max": CORE_MAX_MISMATCHES,
    "best_identity_min": CORE_MIN_IDENTITY,
    "best_energy_max": CORE_MAX_ENERGY,
    "miranda_gaps_max": CORE_MAX_GAPS,
    "query_cover_min": CORE_MIN_COVER,
}


def is_core_edge(edge: dict) -> bool:
    mm = edge.get("miranda_mismatches")
    gaps = edge.get("miranda_gaps")
    cover = edge.get("query_cover")
    return (
        str(edge.get("consensus_level") or "").upper() == "MEDIUM"
        and edge.get("seed_perfect_wc") == 7
        and (mm if mm is not None else 99) <= CORE_MAX_MISMATCHES
        and (edge.get("best_identity") or 0) >= CORE_MIN_IDENTITY
        and (edge.get("best_energy") if edge.get("best_energy") is not None else 0)
        <= CORE_MAX_ENERGY
        and (gaps if gaps is not None else 99) <= CORE_MAX_GAPS
        and (cover if cover is not None else 0) >= CORE_MIN_COVER
    )

GENE_KIND = [
    (r"^(cp|coat|capsid|nCAP|mvCAP|vpg)", "coat protein"),
    (r"^(rep|ac1|c1|al1|al2|ac2|bc1|bv1|v1|v2|c2|c3|c4)", "replication"),
    (r"^(mp|mov|mvp|3a)", "movement"),
    (r"^(nia|niapro|pro|6k)", "protease"),
    (r"^(hel)", "helicase"),
    (r"^(rdrp|pol|nib|l)", "polymerase"),
    (r"^(hsp)", "HSP"),
    (r"^(tgb)", "TGB"),
    (r"^(nss|nsm|hc-pro|hpro)", "silencing suppressor"),
]


def gene_kind(gene: str) -> str | None:
    g = str(gene or "").strip().lower()
    if not g:
        return None
    for pat, kind in GENE_KIND:
        if re.match(pat, g):
            return kind
    return None


def host_of(mirna_id: str) -> str | None:
    m = re.match(r"([A-Za-z][A-Za-z_ ]+?)[-_](?:miR|miRN|mir)", mirna_id)
    if not m:
        return None
    return m.group(1).replace("_", " ").strip() or None


def attach_antiviral(doc: dict) -> dict:
    """Attach the curated CMV esiRNA example set, when present.

    These are virus-derived siRNAs, not host miRNAs, so they live in their
    own ``antiviral_sirnas`` section (built by ``ingest_cmv_esirna.py``).
    """
    path = os.path.join(OUT_DIR, "cmv_esirna_gkaf136.json")
    if not os.path.exists(path):
        return doc
    with open(path, encoding="utf-8") as fh:
        doc["antiviral_sirnas"] = json.load(fh)
    return doc


def attach_sirna_virus(doc: dict) -> dict:
    """Attach the siRNA x plant-virus association layer.

    Built by ``src/knowledge/sirna_antiviral/build_web_dataset.py`` from that module's own
    TSV outputs (literature edges + PVsiRNAdb reads + sRNA-pathway edges).  It
    is virus-derived/engineered siRNA evidence, so it lives in its own
    ``sirna_virus`` section rather than in the host-miRNA prediction tables.
    """
    path = os.path.join(ROOT, "src/knowledge/sirna_antiviral", "out", "sirna_virus_index.json")
    if not os.path.exists(path):
        return doc
    with open(path, encoding="utf-8") as fh:
        doc["sirna_virus"] = json.load(fh)
    return doc


def main() -> int:
    with open(PRED, encoding="utf-8") as fh:
        doc = json.load(fh)
    rows = doc.get("results") or []
    with open(LIB, encoding="utf-8") as fh:
        lib = json.load(fh)
    with open(TARGETS, encoding="utf-8") as fh:
        tdoc = json.load(fh)

    # name authority: normalized target_index virus name -> list of targets
    def nkey(s: str) -> str:
        s = str(s or "").lower().strip()
        s = re.sub(r"\s+(virus|viroid)$", "", s)
        s = re.sub(r"[^a-z0-9]+", " ", s)
        return re.sub(r"\s+", " ", s).strip()

    tindex: dict[str, list] = {}
    for t in tdoc.get("targets") or []:
        v = t.get("virus")
        if not v:
            continue
        tindex.setdefault(nkey(v), []).append(t)

    mirna_rows: dict[str, dict] = {}
    edges, edge_tiers, linked = [], [], 0
    linked_kinds: Counter = Counter()
    unresolved_host = 0

    for i, r in enumerate(rows, 1):
        mid = r.get("mirna_id")
        if mid not in mirna_rows:
            librow = lib.get(mid) or {}
            species = host_of(mid)
            if species is None:
                unresolved_host += 1
            mirna_rows[mid] = {
                "mirna_id": None,
                "name": mid,
                "sequence": librow.get("sequence"),
                "species": species or (librow.get("species_name") or "").replace("_", " ") or None,
                "length": librow.get("length"),
                "edge_count": 0,
                "virus_count": 0,
            }
        mir = mirna_rows[mid]
        mir["edge_count"] += 1

        # PVDB-T candidate: virus name match + gene-kind match, unique only
        pvdb_target_id = None
        gene = r.get("target_gene")
        want = gene_kind(gene)
        cands = tindex.get(nkey(r.get("target_virus_name"))) or []
        if want and cands:
            hits = [t for t in cands if (t.get("protein_kind") or "").lower() == want]
            if len(hits) == 1:
                pvdb_target_id = hits[0].get("target_id")
                linked += 1
                linked_kinds[want] += 1

        edge = {
            "edge_id": f"PVDB-EDGE{i:06d}",
            "mirna_id": None,
            "virus_acc": r.get("target_virus_id"),
            "virus_name": r.get("target_virus_name"),
            "virus_family": r.get("target_virus_family"),
            "gene": gene or None,
            "product": r.get("target_product") or None,
            "status": r.get("targeting_status"),
            "category": r.get("targeting_category"),
            "num_algorithms": r.get("num_algorithms"),
                "consensus_level": r.get("consensus_level"),
                "best_energy": r.get("best_energy"),
                "seed_perfect": r.get("seed_perfect"),
                "seed_quality_score": r.get("seed_quality_score"),
                "target_start": r.get("target_start"),
                "target_end": r.get("target_end"),
                "pvdb_target_id": pvdb_target_id,
                "host_species": mir.get("species"),
            }
        tier = (
            "core" if is_core_edge(r)
            else ("medium" if str(edge.get("consensus_level") or "").upper() == "MEDIUM" else "low")
        )
        edges.append(edge)
        edge_tiers.append(tier)
        mir.setdefault("_viruses", set()).add(r.get("target_virus_name"))

    mirnas = sorted(mirna_rows.values(), key=lambda m: (m["name"] or "").lower())
    for j, m in enumerate(mirnas, 1):
        m["mirna_id"] = f"PVDB-M{j:05d}"
        m["virus_count"] = len(m.pop("_viruses", set()) or set())
    id_by_name = {m["name"]: m["mirna_id"] for m in mirnas}
    for e in edges:
        e["mirna_id"] = id_by_name.get(
            next((m["name"] for m in mirnas if m["name"] == e.get("mirna_id") or True), None),
            None,
        )

    # map edges to PVDB-M ids by rebuilding from rows (robust: use name column)
    # rows[i] corresponds to edges[i]
    for e, r in zip(edges, rows):
        e["mirna_id"] = id_by_name.get(r.get("mirna_id"))

    by_consensus = Counter(e["consensus_level"] for e in edges)
    by_status = Counter(e["status"] for e in edges)
    fam = Counter((e.get("virus_family") or "unknown").lower() for e in edges)
    tier_counts = Counter(edge_tiers)
    stats = {
        "mirnas": len(mirnas),
        "viruses": len({e["virus_acc"] for e in edges}),
        "edges": len(edges),
        "core_edges": tier_counts.get("core", 0),
        "quality_tiers": dict(tier_counts),
        "core_definition": CORE_DEFINITION,
        "by_consensus": dict(by_consensus),
        "by_status": dict(by_status),
        "linked_pvdb_targets": linked,
        "pvdb_unlinked": len(edges) - linked,
        "host_species": len({e["host_species"] for e in edges if e["host_species"]}),
        "host_unresolved_ids": unresolved_host,
        "by_family_top10": [{"name": k, "n": v} for k, v in fam.most_common(10)],
        "linked_by_kind": dict(linked_kinds),
    }

    out = {
        "generated": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "sources": {
            "predictions": "src/tools/pamirdb/data/predictions_v7_annotated.json (PAmiRDB v7, custom SW-DP + local heuristic recheck)",
            "mirna_library": "src/tools/pamirdb/data/mirna/plant_mirnas_full.json",
            "targets": "data/site/target_index.json (PVDB-T)",
            "antiviral_sirnas": "src/tools/mirna_targets/data/cmv_esirna_gkaf136.json (NAR gkaf136, CMV esiRNAs)",
            "sirna_virus": "src/knowledge/sirna_antiviral/out/sirna_virus_index.json (literature edges + PVsiRNAdb reads + sRNA pathway)",
        },
        "provenance": (
            "PVDB-T linkage is name-based inference (virus species + gene->protein_kind map), "
            "NOT experimental evidence; prediction itself is computational (custom SW-DP engine + heuristic recheck (not a multi-tool consensus)). "
            "host_species parsed from the miRNA id prefix (e.g. Nicotiana_tabacum-miR408b-3p)."
        ),
        "stats": stats,
        "mirnas": mirnas,
        "edges": edges,
    }
    out = attach_antiviral(out)
    out = attach_sirna_virus(out)

    # High-confidence core view: the page loads this ~5 MB subset by default;
    # the full 218k-edge index remains available through the API/download.
    core_edges = [e for e, tier in zip(edges, edge_tiers) if tier == "core"]
    core_ids = {e["mirna_id"] for e in core_edges}
    core_mirnas = [m for m in mirnas if m["mirna_id"] in core_ids]
    core_consensus = Counter(e["consensus_level"] for e in core_edges)
    core_status = Counter(e["status"] for e in core_edges)
    core_fam = Counter((e.get("virus_family") or "unknown").lower() for e in core_edges)
    core_linked = sum(1 for e in core_edges if e.get("pvdb_target_id"))
    core_stats = {
        "mirnas": len(core_mirnas),
        "viruses": len({e["virus_acc"] for e in core_edges}),
        "edges": len(core_edges),
        "full_edges": len(edges),
        "core_edges": len(core_edges),
        "quality_tiers": dict(tier_counts),
        "core_definition": CORE_DEFINITION,
        "by_consensus": dict(core_consensus),
        "by_status": dict(core_status),
        "linked_pvdb_targets": core_linked,
        "pvdb_unlinked": len(core_edges) - core_linked,
        "host_species": len({e["host_species"] for e in core_edges if e["host_species"]}),
        "by_family_top10": [{"name": k, "n": v} for k, v in core_fam.most_common(10)],
        "linked_by_kind": {},
    }
    core_doc = {
        "generated": out["generated"],
        "sources": out["sources"],
        "provenance": (
            out["provenance"] +
            " Core view: consensus_level=MEDIUM, seed_perfect_wc=7, "
            "miranda_mismatches<=1, best_identity>=80, best_energy<=-25."
        ),
        "stats": core_stats,
        "full_edges": len(edges),
        "quality_tier_definition": CORE_DEFINITION,
        "mirnas": core_mirnas,
        "edges": core_edges,
    }
    core_doc = attach_antiviral(core_doc)
    core_doc = attach_sirna_virus(core_doc)

    os.makedirs(OUT_DIR, exist_ok=True)
    # Both copies are compact: at 218k edges the pretty-printed module copy
    # exceeds GitHub's 100 MB file limit.  The docs copy is the served artifact.
    for path, compact in ((OUT_PATH, True), (PUB_PATH, True),
                          (CORE_OUT_PATH, True), (CORE_PUB_PATH, True)):
        payload = core_doc if path in (CORE_OUT_PATH, CORE_PUB_PATH) else out
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, ensure_ascii=False, indent=None if compact else 1,
                      separators=(",", ":") if compact else None)
        os.replace(tmp, path)

    # Lightweight stats for the home page: the full index is ~94 MB.
    stats_doc = {
        "generated": out["generated"],
        "sources": out["sources"],
        "stats": stats,
        "core_stats": core_stats,
    }
    tmp = PUB_STATS_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(stats_doc, fh, ensure_ascii=False, indent=1)
    os.replace(tmp, PUB_STATS_PATH)

    print(json.dumps(stats, ensure_ascii=False))
    sample = next((e for e in edges if e["pvdb_target_id"]), None)
    print("sample linked edge:", json.dumps(sample, ensure_ascii=False)[:300] if sample else "none")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
