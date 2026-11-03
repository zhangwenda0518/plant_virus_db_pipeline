# -*- coding: utf-8 -*-
"""Build the miRNA target layer: PVDB-M entities + 11,006 prediction edges.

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

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
PRED = os.path.join(ROOT, "12.pamirdb", "data", "predictions_v7_annotated.json")
LIB = os.path.join(ROOT, "12.pamirdb", "data", "mirna", "plant_mirnas_full.json")
TARGETS = os.path.join(ROOT, "docs", "data", "target_index.json")
OUT_DIR = os.path.join(ROOT, "33.mirna_targets", "data")
OUT_PATH = os.path.join(OUT_DIR, "mirna_target_index.json")
PUB_PATH = os.path.join(ROOT, "docs", "data", "mirna_target_index.json")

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
    edges, linked = [], 0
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

        edges.append(
            {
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
        )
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
    stats = {
        "mirnas": len(mirnas),
        "viruses": len({e["virus_acc"] for e in edges}),
        "edges": len(edges),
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
            "predictions": "12.pamirdb/data/predictions_v7_annotated.json (PAmiRDB v7, miRanda+psRNATarget+RNAhybrid consensus)",
            "mirna_library": "12.pamirdb/data/mirna/plant_mirnas_full.json",
            "targets": "docs/data/target_index.json (PVDB-T)",
        },
        "provenance": (
            "PVDB-T linkage is name-based inference (virus species + gene->protein_kind map), "
            "NOT experimental evidence; prediction itself is computational (3-algorithm consensus). "
            "host_species parsed from the miRNA id prefix (e.g. Nicotiana_tabacum-miR408b-3p)."
        ),
        "stats": stats,
        "mirnas": mirnas,
        "edges": edges,
    }
    os.makedirs(OUT_DIR, exist_ok=True)
    for path, compact in ((OUT_PATH, False), (PUB_PATH, True)):
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(out, fh, ensure_ascii=False, indent=None if compact else 1,
                      separators=(",", ":") if compact else None)
        os.replace(tmp, path)

    print(json.dumps(stats, ensure_ascii=False))
    sample = next((e for e in edges if e["pvdb_target_id"]), None)
    print("sample linked edge:", json.dumps(sample, ensure_ascii=False)[:300] if sample else "none")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
