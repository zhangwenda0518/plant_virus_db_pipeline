#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Build the host -> miRNA -> virus chain layer.

Reads the PAMIRDB prediction table (miRNA x virus edges) plus the host
association layer (virus x host pairs) and produces:

  data/site/mirna_host_chain.json          (canonical page data)
  src/tools/mirna_targets/data/mirna_host_chain.json  (module copy)
  -> console stats summary

Key product: "self-targeting loops" -- a host whose own miRNA targets a
virus that is known to infect that same host.

Pure local, stdlib only. Writes atomically; no other files are touched.
"""

from __future__ import annotations

import json
import os
import shutil
import sys
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent.parent

PRED_PATH = ROOT / "src/tools/pamirdb" / "data" / "predictions_v7_annotated.json"
MIRNA_PATH = ROOT / "src/tools/pamirdb" / "data" / "mirna" / "plant_mirnas_full.json"
ASSOC_PATH = ROOT / "src/web/site" / "association" / "associations.json"
NET_PATH = ROOT / "src/web/site" / "network" / "network.json"
UPSTREAM_INDEX_PATH = ROOT / "data" / "site" / "mirna_target_index.json"
CORE_INDEX_PATH = ROOT / "data" / "site" / "mirna_target_index_core.json"

OUT_PATH = ROOT / "data" / "site" / "mirna_host_chain.json"
COPY_PATH = ROOT / "src/tools/mirna_targets" / "data" / "mirna_host_chain.json"
CORE_OUT_PATH = ROOT / "data" / "site" / "mirna_host_chain_core.json"
CORE_COPY_PATH = ROOT / "src/tools/mirna_targets" / "data" / "mirna_host_chain_core.json"

STRONG_LEVELS = frozenset({"MEDIUM", "HIGH"})
TOP_MIRNAS = 5
TOP_HOSTS = 10
TOP_GENES = 30


# --------------------------------------------------------------------------
# helpers
# --------------------------------------------------------------------------
def load_json(path: Path):
    with open(path, "r", encoding="utf-8") as fh:
        return json.load(fh)


def norm_species(value: str) -> str:
    """'Nicotiana_tabacum' -> 'Nicotiana tabacum'; collapse whitespace."""
    return " ".join(str(value).replace("_", " ").split())


def atomic_write_json(path: Path, payload) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(payload, fh, ensure_ascii=False, separators=(",", ":"))
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, path)


def load_upstream_host_map(path: Path = UPSTREAM_INDEX_PATH):
    """Return (mirna_id -> host_species, source_path_or_None).

    The upstream index is produced by a sibling agent and may not exist yet.
    Its schema is only assumed to contain a list of edge dicts carrying
    ``mirna_id`` and ``host_species``; the first matching list wins.
    """
    if not path.exists():
        return {}, None
    try:
        data = load_json(path)
    except (OSError, ValueError) as exc:  # pragma: no cover - defensive
        print(f"[warn] upstream index unreadable, ignoring: {exc}", file=sys.stderr)
        return {}, None

    rows = []
    if isinstance(data, list):
        rows = data
    elif isinstance(data, dict):
        for key in ("edges", "records", "targets", "chains", "pairs", "rows"):
            candidate = data.get(key)
            if isinstance(candidate, list):
                rows = candidate
                break

    mapping = {}
    for row in rows:
        if not isinstance(row, dict):
            continue
        mid = row.get("mirna_id")
        host = row.get("host_species")
        if mid and host:
            mapping[mid] = norm_species(host)
    return mapping, str(path)


def build_virus_resolver(assoc, network):
    """Return (resolve_fn, meta).

    ``resolve_fn(name) -> (canonical_name_or_None, 'direct'|'alias'|'unresolved')``
    Canonical names are the virus labels used by associations.pairs (ICTV /
    NCBI species names). Common names and abbreviations are bridged through
    network.json alias1/alias2, but only when the alias target exists in the
    association layer.
    """
    virus_names = {row[0] for row in assoc["pairs"]}
    by_lower = {}
    for name in virus_names:
        by_lower.setdefault(name.lower(), name)

    aliases = {}
    for key in ("alias1", "alias2"):
        for alias, target in (network.get(key) or {}).items():
            alias_l = str(alias).strip().lower()
            if not alias_l:
                continue
            canon = target if target in virus_names else by_lower.get(str(target).strip().lower())
            if canon:
                aliases.setdefault(alias_l, canon)

    def resolve(name: str):
        key = str(name).strip().lower()
        direct = by_lower.get(key)
        if direct:
            return direct, "direct"
        alias = aliases.get(key)
        if alias:
            return alias, "alias"
        return None, "unresolved"

    return resolve, {"association_virus_names": len(virus_names), "alias_keys": len(aliases)}


# --------------------------------------------------------------------------
# main
# --------------------------------------------------------------------------
def main(core: bool = False) -> int:
    print("[1/5] loading inputs ...")
    pred_data = load_json(PRED_PATH)
    preds = pred_data["results"]
    catalog = load_json(MIRNA_PATH)
    assoc = load_json(ASSOC_PATH)
    network = load_json(NET_PATH)

    upstream_path = CORE_INDEX_PATH if core else UPSTREAM_INDEX_PATH
    out_path = CORE_OUT_PATH if core else OUT_PATH
    copy_path = CORE_COPY_PATH if core else COPY_PATH
    if core:
        core_doc = load_json(CORE_INDEX_PATH)
        name_by_id = {
            m.get("mirna_id"): m.get("name")
            for m in (core_doc.get("mirnas") or []) if isinstance(m, dict)
        }
        core_pairs = {
            (name_by_id.get(e.get("mirna_id"), e.get("mirna_id")), e.get("virus_acc"))
            for e in (core_doc.get("edges") or []) if isinstance(e, dict)
        }
        preds = [p for p in preds
                 if (p.get("mirna_id"), p.get("target_virus_id")) in core_pairs]
        print(f"      core filter: {len(preds):,} prediction rows")

    upstream_map, upstream_src = load_upstream_host_map(upstream_path)
    print(f"      predictions={len(preds)}  catalog={len(catalog)}  "
          f"assoc_pairs={len(assoc['pairs'])}  upstream_index="
          f"{'yes' if upstream_src else 'no'}")

    # ---- host resolution -------------------------------------------------
    print("[2/5] resolving miRNA -> host species ...")
    host_by_mirna: dict[str, str | None] = {}
    src_counts = Counter()
    for mid in {p["mirna_id"] for p in preds}:
        host = upstream_map.get(mid)
        src = "upstream_index"
        if not host:
            entry = catalog.get(mid)
            if entry and entry.get("species_name"):
                host = norm_species(entry["species_name"])
                src = "catalog"
            else:
                prefix = str(mid).split("-", 1)[0]
                parts = prefix.split("_")
                if (len(parts) == 2 and all(tok.isalpha() and len(tok) > 1 for tok in parts)
                        and parts[0][:1].isupper()):
                    host = norm_species(prefix)
                    src = "id_prefix"
                else:
                    host = None
                    src = "unresolved"
        host_by_mirna[mid] = host
        src_counts[src] += 1

    resolved_ids = sum(1 for h in host_by_mirna.values() if h)
    species = sorted({h for h in host_by_mirna.values() if h})
    edge_host_ok = sum(1 for p in preds if host_by_mirna.get(p["mirna_id"]))
    print(f"      miRNA ids resolved: {resolved_ids}/{len(host_by_mirna)} "
          f"({resolved_ids / max(1, len(host_by_mirna)):.2%})  species={len(species)}")

    # ---- virus name resolution (for the association cross-match) ---------
    resolve_virus, virus_meta = build_virus_resolver(assoc, network)

    host_viruses = defaultdict(set)
    for virus, host, _count in assoc["pairs"]:
        host_viruses[str(host).strip().lower()].add(virus)
    assoc_host_count = len(host_viruses)
    species_in_assoc = sum(1 for h in species if h.lower() in host_viruses)

    # ---- single pass over edges -----------------------------------------
    print("[3/5] aggregating host x virus pairs and self-targeting loops ...")
    pair_groups = {}
    loop_groups = {}
    host_agg = defaultdict(lambda: {"viruses": set(), "edges": 0})
    gene_counter = Counter()
    status_counter = Counter()

    cross = Counter()
    virus_how = Counter()
    edge_strong = 0

    for p in preds:
        mid = p["mirna_id"]
        host = host_by_mirna.get(mid)
        name = p["target_virus_name"]
        acc = p["target_virus_id"]
        energy = float(p.get("best_energy") or 0.0)
        is_strong = bool(p.get("seed_perfect")) or p.get("consensus_level") in STRONG_LEVELS
        rank = 0 if p.get("consensus_level") in STRONG_LEVELS else 1

        if is_strong:
            edge_strong += 1
        status_counter[p.get("targeting_status") or "unknown"] += 1
        gene = (p.get("target_gene") or "").strip()
        if gene:
            gene_counter[gene] += 1

        if not host:
            cross["edges_host_unresolved"] += 1
            continue
        cross["edges_host_resolved"] += 1
        host_agg[host]["edges"] += 1
        host_agg[host]["viruses"].add(name)

        key = (host, name)
        grp = pair_groups.get(key)
        if grp is None:
            grp = pair_groups[key] = {
                "mirnas": {},
                "edges": 0,
                "strong": 0,
                "genes": Counter(),
                "accs": Counter(),
            }
        grp["edges"] += 1
        if is_strong:
            grp["strong"] += 1
        grp["accs"][acc] += 1
        if gene:
            grp["genes"][gene] += 1
        prev = grp["mirnas"].get(mid)
        if prev is None or (rank, energy) < prev:
            grp["mirnas"][mid] = (rank, energy)

        host_in_assoc = host.lower() in host_viruses
        if host_in_assoc:
            cross["edges_host_in_association"] += 1
        else:
            cross["edges_host_not_in_association"] += 1

        canon, how = resolve_virus(name)
        virus_how[how] += 1
        if canon is None:
            cross["edges_virus_unresolved"] += 1
            continue
        cross["edges_virus_resolved"] += 1
        if not host_in_assoc:
            cross["edges_not_infection"] += 1
            cross["edges_virus_resolved_host_not_in_association"] += 1
            continue
        if canon not in host_viruses[host.lower()]:
            cross["edges_not_infection"] += 1
            cross["edges_infection_mismatch"] += 1
            continue
        cross["edges_self_loop"] += 1
        lkey = (host, canon)
        lgrp = loop_groups.get(lkey)
        if lgrp is None:
            lgrp = loop_groups[lkey] = {"mirnas": {}, "edges": 0}
        lgrp["edges"] += 1
        prev_e = lgrp["mirnas"].get(mid)
        if prev_e is None or energy < prev_e:
            lgrp["mirnas"][mid] = energy

    # ---- materialize pairs ----------------------------------------------
    pairs = []
    for (host, name), grp in pair_groups.items():
        ranked = sorted(grp["mirnas"].items(), key=lambda kv: (kv[1][0], kv[1][1], kv[0]))
        acc = sorted(grp["accs"].items(), key=lambda kv: (-kv[1], kv[0]))[0][0]
        genes = [g for g, _n in sorted(grp["genes"].items(), key=lambda kv: (-kv[1], kv[0]))]
        pairs.append({
            "host_species": host,
            "virus_name": name,
            "virus_acc": acc,
            "n_mirna": len(grp["mirnas"]),
            "n_edges": grp["edges"],
            "strong_edges": grp["strong"],
            "top_mirnas": [mid for mid, _ in ranked[:TOP_MIRNAS]],
            "genes_targeted": genes,
        })
    pairs.sort(key=lambda r: (-r["n_edges"], -r["n_mirna"], r["host_species"], r["virus_name"]))

    loops = []
    for (host, virus), grp in loop_groups.items():
        mirnas = [m for m, _e in sorted(grp["mirnas"].items(), key=lambda kv: (kv[1], kv[0]))]
        loops.append({
            "host": host,
            "virus": virus,
            "n_mirna": len(mirnas),
            "n_edges": grp["edges"],
            "mirnas": mirnas,
        })
    loops.sort(key=lambda r: (-r["n_edges"], -r["n_mirna"], r["host"], r["virus"]))

    top_hosts = sorted(
        ({"host": h, "n_virus": len(d["viruses"]), "n_edges": d["edges"]}
         for h, d in host_agg.items()),
        key=lambda r: (-r["n_edges"], -r["n_virus"], r["host"]),
    )[:TOP_HOSTS]

    gene_distribution = [
        {"gene": g, "n": n}
        for g, n in sorted(gene_counter.items(), key=lambda kv: (-kv[1], kv[0]))[:TOP_GENES]
    ]

    stats = {
        "host_species": len(species),
        "hosts_with_self_loop": len({row["host"] for row in loops}),
        "host_virus_pairs": len(pairs),
        "edges": len(preds),
        "strong_edges": edge_strong,
        "loops": len(loops),
        "top_hosts": top_hosts,
        "gene_distribution_top30": gene_distribution,
    }

    n_ids = len(host_by_mirna)
    provenance = {
        "generated_by": "src/tools/mirna_targets/build_host_chain.py",
        "host_resolution": {
            "method": "upstream mirna_target_index host_species > plant_mirnas_full species_name > mirna_id prefix",
            "upstream_index_used": bool(upstream_src),
            "upstream_index": upstream_src,
            "mirna_ids": n_ids,
            "mirna_ids_resolved": resolved_ids,
            "coverage": round(resolved_ids / n_ids, 6) if n_ids else 0.0,
            "by_source": dict(src_counts),
            "edges_resolved": edge_host_ok,
            "edges_unresolved": len(preds) - edge_host_ok,
            "species": len(species),
            "species_in_association": species_in_assoc,
            "species_not_in_association": len(species) - species_in_assoc,
            "unresolved_ids": sorted(m for m, h in host_by_mirna.items() if not h)[:50],
        },
        "virus_resolution": {
            "association_virus_names": virus_meta["association_virus_names"],
            "network_alias_keys": virus_meta["alias_keys"],
            "edges": {k: v for k, v in sorted(virus_how.items())},
        },
        "association_cross_match": {
            "scope": "edge counts below are restricted to edges whose miRNA host resolved",
            "association_hosts_normalized": assoc_host_count,
            "edges_host_resolved": edge_host_ok,
            "edges_host_in_association": cross["edges_host_in_association"],
            "edges_host_not_in_association": cross["edges_host_not_in_association"],
            "edges_self_loop": cross["edges_self_loop"],
            "edges_not_infection": cross["edges_not_infection"],
            "edges_virus_resolved_host_not_in_association": cross["edges_virus_resolved_host_not_in_association"],
            "edges_infection_mismatch": cross["edges_infection_mismatch"],
            "edges_virus_resolved": cross["edges_virus_resolved"],
            "edges_virus_unresolved": cross["edges_virus_unresolved"],
            "edges_host_unresolved": cross["edges_host_unresolved"],
        },
        "definitions": {
            "strong_edge": "consensus_level in {MEDIUM, HIGH} or seed_perfect is true",
            "pair_grouping": "host_species x target_virus_name; virus_acc = accession with the most edges in the pair",
            "self_loop": "host H has a miRNA targeting virus V AND associations.pairs lists H (case-insensitive) as a host of V",
            "gene_distribution": "target_gene non-empty values only, top 30",
            "top_mirnas": "ranked by consensus tier then best_energy, capped at 5",
        },
        "notes": [
            "seed_perfect is true for every prediction row, so strong_edges equals edges",
            "target_virus_name is kept exactly as predicted; alias-to-ICTV bridging is used only for the association cross-match",
            "unresolved miRNA ids are NCBI accession ids (e.g. NR_127189.1) with no species-prefix and no catalog entry",
        ],
        "targeting_status": dict(status_counter.most_common()),
    }

    payload = {
        "generated": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "sources": {
            "predictions": "src/tools/pamirdb/data/predictions_v7_annotated.json",
            "mirna_catalog": "src/tools/pamirdb/data/mirna/plant_mirnas_full.json",
            "associations": "src/web/site/association/associations.json",
            "network": "src/web/site/network/network.json",
            "mirna_target_index": upstream_src,
        },
        "provenance": provenance,
        "stats": stats,
        "pairs": pairs,
        "loops": loops,
    }

    # ---- write -----------------------------------------------------------
    print("[4/5] writing outputs ...")
    atomic_write_json(out_path, payload)
    copy_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_copy = copy_path.with_name(copy_path.name + ".tmp")
    shutil.copyfile(out_path, tmp_copy)
    os.replace(tmp_copy, copy_path)

    # ---- report ----------------------------------------------------------
    print("[5/5] done")
    print(json.dumps(stats, ensure_ascii=False, indent=2))
    print(f"wrote {out_path} ({out_path.stat().st_size} bytes)")
    print(f"wrote {copy_path} ({copy_path.stat().st_size} bytes)")
    print("top 5 self-targeting loops:")
    for row in loops[:5]:
        print(f"  {row['host']} -> {row['virus']}  edges={row['n_edges']} mirnas={row['n_mirna']}")
    print("sample pairs:")
    for row in pairs[:3]:
        print("  " + json.dumps(row, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--core", action="store_true",
                    help="build the 14,314-edge core high-confidence chain")
    args = ap.parse_args()
    raise SystemExit(main(core=args.core))
