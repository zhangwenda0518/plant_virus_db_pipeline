#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Build the complete GenBank virus <-> plant-host layer for /relations/.

Why this exists
---------------
The /relations/ landing view is the *literature* layer (curated VH triplets:
682 viruses x 470 hosts).  The GenBank host column in
``data/site/Plant_Virus_Full.Info.tsv`` is much larger (~5.4k viruses,
~4k host strings, ~15.7k pairs) but until now it was only reachable through
stale snapshots (associations.json built 2026-10-16 from 208k rows,
host_tree.json built from the 2026-10-27 host-range table with the per-host
virus list truncated to 5 names).

This script rebuilds that layer from the *current* Full.Info.tsv:

  * keeps rows whose ``Taxid`` is empty (2026-11-12 batch: 2,655 TSWV rows
    with a host but no taxid -- the old builder skipped them entirely);
  * resolves host text through host_name_bridge first, then NCBI names.dmp
    (all variants of one raw string are mapped, not just the last one);
  * maps hosts to NCBI taxonomy and flags kingdom so callers can filter to
    Viridiplantae;
  * emits full pair lists (no truncation).

Outputs
-------
  data/site/virus_host_full.json   complete layer (virus + host + pairs)
  data/site/host_tree.json         /relations/hosts/ tree, rebuilt from the
                                   same layer: every host carries *all* its
                                   virus names, not the first five

Usage
-----
    python build_virus_host_full.py [--tsv ...] [--taxdump ...]
                                    [--bridge ...] [--range ...] [--out-dir ...]
"""
from __future__ import annotations

import argparse
import collections
import csv
import hashlib
import importlib.util
import json
import os
import re
import sys
import time
from datetime import datetime, timezone

csv.field_size_limit(1 << 30)

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.normpath(os.path.join(HERE, "..", "..", "..", "..", ".."))

DEFAULT_TSV = os.path.join(ROOT, "data", "site", "Plant_Virus_Full.Info.tsv")
DEFAULT_TAXDUMP = os.path.join(ROOT, "data", "external", "taxdump")
DEFAULT_BRIDGE = os.path.join(ROOT, "data", "site", "host_analysis", "host_name_bridge.tsv")
DEFAULT_RANGE = os.path.join(ROOT, "data", "site", "host_analysis", "virus_host_range.tsv")
DEFAULT_OUT = os.path.join(ROOT, "data", "site")

ASSOC_BUILDER = os.path.join(ROOT, "src/web/site", "association", "build_associations.py")

# Crop-category rules live with the existing tree builder; import them instead
# of forking a second copy of the curation.
TREE_BUILDER = os.path.join(ROOT, "src/knowledge/quarantine_registry", "build_host_tree.py")

FOOD = "Food crops"
CASH = "Cash crops"
FORAGE = "Forage & green manure"
HORT = "Horticultural crops"
WILD = "Wild / Other"
CAT_ORDER = [FOOD, CASH, FORAGE, HORT, WILD]

HOST_BAD = re.compile(
    r"^(unknown|unknown host|unidentified|unclassified|none|na|n/?a|-|not applicable|"
    r"not determined|no host|host|insect|insects|vector|environment|"
    r"artificial|synthetic|laboratory|lab|cell line|tissue|culture)$",
    re.I,
)


def load_module(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def rel(path):
    """Repo-relative for logs/provenance; absolute when the path is on another mount."""
    try:
        return os.path.relpath(path, ROOT).replace("\\", "/")
    except ValueError:
        return path.replace("\\", "/")


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def norm(value):
    return re.sub(r"\s+", " ", (value or "").strip().lower())


def clean_host(value):
    """Strip cultivar/author/parenthetical noise; keep the taxon name."""
    text = re.sub(r"\s+", " ", (value or "").strip())
    text = re.sub(r"\([^)]*\)", "", text)                 # (tomato)
    text = re.split(r"\s+cv\.\s+|\s+var\.\s+|\s+subsp\.\s+|\s+f\.\s+sp\.",
                    text, flags=re.I)[0]
    text = text.strip(" .,;:")
    return text


def load_bridge(path):
    bridge = {}
    if not os.path.exists(path):
        return bridge
    with open(path, encoding="utf-8", newline="") as fh:
        for row in csv.DictReader(fh, delimiter="\t"):
            raw = norm(row.get("target_raw"))
            resolved = (row.get("resolved_host") or "").strip()
            if raw and resolved:
                bridge[raw] = resolved
    return bridge


def host_variants(raw, assoc):
    """Query candidates, most specific first (reuse the associations heuristics)."""
    return assoc.host_query_variants(raw)


def build(tsv, taxdump_dir, bridge_path, range_path, out_dir, assoc_out=None):
    assoc = load_module(ASSOC_BUILDER, "pvdb_build_associations")
    tree = load_module(TREE_BUILDER, "pvdb_build_host_tree")
    td = assoc.Taxdump(taxdump_dir)
    t0 = time.time()
    td.load_nodes()
    print("taxdump loaded (%.1fs)" % (time.time() - t0))

    # ── 1. scan TSV ──────────────────────────────────────────────────────
    rows = []            # (taxid|None, host_raw, species_ictv, species_ncbi, family)
    with open(tsv, encoding="utf-8", errors="replace", newline="") as fh:
        for row in csv.DictReader(fh, delimiter="\t"):
            raw_tid = (row.get("Taxid") or "").strip()
            try:
                tid = int(raw_tid)
            except ValueError:
                tid = None
            rows.append((
                tid,
                (row.get("Host") or "").strip(),
                (row.get("Species_ICTV") or "").strip(),
                (row.get("Species_NCBI") or "").strip(),
                (row.get("Family") or "").strip(),
            ))
    print("TSV rows: %d (no taxid: %d)" %
          (len(rows), sum(1 for r in rows if r[0] is None)))

    v_taxids = sorted({r[0] for r in rows if r[0] is not None})
    v_lineage = {tid: td.lineage(tid) for tid in v_taxids}
    v_ids = set(v_taxids)
    for lin in v_lineage.values():
        v_ids.update(lin.values())
    v_names = td.scientific_names(v_ids) if v_ids else {}

    def virus_tax(tid, family):
        if tid is None:
            return ("", family, "")
        lin = v_lineage.get(tid, {})
        get = lambda rank: v_names.get(lin.get(rank, 0), "") if lin.get(rank) else ""
        return (get("order"), get("family") or family, get("genus"))

    # ── 2. host strings, bridge first, then NCBI names ───────────────────
    bridge = load_bridge(bridge_path)
    host_raws = sorted({r[1] for r in rows if r[1]})
    host_clean = {}
    for raw in host_raws:
        if ";" in raw:
            # a few rows still pack several hosts into one cell
            host_clean[raw] = [clean_host(x) for x in raw.split(";") if clean_host(x)]
        else:
            host_clean[raw] = [clean_host(raw)]
    # Curated host-range table (2026-10-27 snapshot + the literature
    # `infects_host` merge).  Its species names all match a current Full.Info
    # name, so it unions pair-for-pair; this keeps literature-only hosts
    # (e.g. Aconitum napellus) visible on the page.
    range_rows = []
    if os.path.exists(range_path):
        with open(range_path, encoding="utf-8", errors="replace", newline="") as fh:
            for row in csv.DictReader(fh, delimiter="\t"):
                sp = (row.get("Species") or "").strip()
                hosts = [clean_host(x) for x in (row.get("Host_List") or "").split(";")
                         if clean_host(x)]
                if sp and hosts:
                    range_rows.append((sp, hosts))
    print("range rows: %d (union source)" % len(range_rows))

    # canonical name candidates for the NCBI query: clean + bridge + variants
    queries = {}
    piece_pool = {p for raw in host_raws for p in host_clean[raw]}
    piece_pool.update(p for _sp, hosts in range_rows for p in hosts)
    for piece in piece_pool:
        if not piece or HOST_BAD.match(piece):
            continue
        cands = list(host_variants(piece, assoc))
        mapped = bridge.get(norm(piece))
        if mapped:
            cands = [mapped] + cands
        queries[piece] = cands

    all_variants = sorted({norm(v) for cands in queries.values() for v in cands if v})
    print("host pieces: %d, query variants: %d" % (len(queries), len(all_variants)))

    matched = td.match_host_names({v: [v] for v in all_variants})
    matched_norm = {norm(k): v for k, v in matched.items()}
    # Per piece: take the most specific candidate that matched (raw > stripped >
    # binomial > genus).  A global "lowest NCBI name-class priority" rule let a
    # genus-level variant (e.g. Solanum) override another piece's species.
    piece_tid = {}
    piece_variant = {}
    piece_ambiguous = {}
    for piece, cands in queries.items():
        for v in cands:
            hit = matched_norm.get(norm(v))
            if hit:
                piece_tid[piece] = (hit[0], hit[1])
                piece_variant[piece] = norm(v)
                cands_all = td.last_candidates.get(norm(v), [])
                # 同名异物：同一 name class 内命中多个 taxid 才算歧义；
                # 选值时已按植物优先（见 match_host_names）。
                best_pri = min(c[0] for c in cands_all) if cands_all else hit[0]
                piece_ambiguous[piece] = sum(1 for c in cands_all if c[0] == best_pri) > 1
                break

    host_taxids = {m[1] for m in piece_tid.values()}
    host_lineage = {t: td.lineage(t) for t in host_taxids}
    h_ids = set(host_taxids)
    for lin in host_lineage.values():
        h_ids.update(lin.values())
    # Do NOT subtract v_ids: a handful of virus lineage ids collide with plant
    # family ids (e.g. Solanaceae 4070), which blanked Solanum family/order.
    h_names = td.scientific_names(h_ids) if h_ids else {}

    def host_display(piece):
        hit = piece_tid.get(piece)
        if not hit:
            return None, None, None
        matched_tid = hit[1]
        lin = host_lineage.get(matched_tid, {})
        get = lambda rank: h_names.get(lin.get(rank, 0), "") if lin.get(rank) else ""
        rank = next((r for r in ("species", "genus", "family", "order") if get(r)), None)
        if not rank:
            return None, None, None
        # 用与显示名同阶元的 taxid：原始 host 串常带变种/亚种/品种，
        # 若直接保留 matched_tid，会出现「种名 + 变种 ID」的错位。
        tid = lin.get(rank, matched_tid)
        return get(rank), (td.kingdom_of(tid), get("order"), get("family"), get("genus"), tid), matched_tid

    # ── 3. aggregate pairs ───────────────────────────────────────────────
    pair_acc = collections.Counter()
    vtax = {}
    htax = {}
    host_ambiguous = {}
    host_variant = {}
    host_matched = {}
    resolved_pieces = 0
    unresolved = collections.Counter()
    for tid, host, sp_ictv, sp_ncbi, family in rows:
        vname = sp_ictv or sp_ncbi
        if not vname and tid is not None:
            lin = v_lineage.get(tid, {})
            vname = v_names.get(lin.get("species", 0), "") if lin.get("species") else ""
        if not vname:
            continue
        order, fam, genus = virus_tax(tid, family)
        vname = vname.strip()
        vtax.setdefault(vname, [order or "", fam or "", genus or ""])
        if not host:
            continue
        for piece in host_clean.get(host, [clean_host(host)]):
            if not piece or HOST_BAD.match(piece):
                continue
            disp, tax, matched_tid = host_display(piece)
            if not disp:
                unresolved[piece] += 1
                continue
            resolved_pieces += 1
            htax.setdefault(disp, list(tax))
            host_ambiguous[disp] = host_ambiguous.get(disp, False) or piece_ambiguous.get(piece, False)
            host_variant.setdefault(disp, piece_variant.get(piece, ""))
            host_matched.setdefault(disp, matched_tid)
            pair_acc[(vname, disp)] += 1

    print("resolved host pieces: %d, unresolved: %d" %
          (resolved_pieces, sum(unresolved.values())))

    # ── 3b. union with the curated host-range table ───────────────────────
    # Map the range table's species spelling onto the current Full.Info form
    # (all 4,755 names match after norm()).
    vname_norm = {norm(v): v for v in vtax}
    range_pairs = set()
    range_skipped = 0
    for sp, hosts in range_rows:
        vname = vname_norm.get(norm(sp))
        if not vname:
            range_skipped += 1
            continue
        for piece in hosts:
            if not piece or HOST_BAD.match(piece):
                continue
            disp, tax, matched_tid = host_display(piece)
            if not disp:
                continue
            htax.setdefault(disp, list(tax))
            host_ambiguous[disp] = host_ambiguous.get(disp, False) or piece_ambiguous.get(piece, False)
            host_variant.setdefault(disp, piece_variant.get(piece, ""))
            host_matched.setdefault(disp, matched_tid)
            range_pairs.add((vname, disp))
    print("range union pairs: %d (species skipped: %d)" %
          (len(range_pairs), range_skipped))

    # pairs: [virus, host, genbank_accessions, src]
    #   src g = GenBank records only, b = both layers, x = host-range/literature only
    pairs = []
    for (v, h), n in pair_acc.items():
        pairs.append([v, h, n, "b" if (v, h) in range_pairs else "g"])
    for v, h in range_pairs:
        if (v, h) not in pair_acc:
            pairs.append([v, h, 0, "x"])
    pairs.sort(key=lambda p: (-p[2], p[0], p[1]))
    plant_hosts = {h for h, t in htax.items() if t[0] == "Plant"}
    plant_pairs = [p for p in pairs if p[1] in plant_hosts]

    meta = {
        "generated": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "source": rel(tsv),
        "source_sha256": sha256_file(tsv),
        "bridge": rel(bridge_path),
        "builder": rel(__file__),
        "accessions": len(rows),
        "accessions_without_taxid": sum(1 for r in rows if r[0] is None),
        "viruses": len(vtax),
        "hosts": len(htax),
        "pairs": len(pairs),
        "plant_hosts": len(plant_hosts),
        "plant_pairs": len(plant_pairs),
        "pairs_genbank": sum(1 for p in pairs if p[3] in ("g", "b")),
        "pairs_extra": sum(1 for p in pairs if p[3] == "x"),
        "range_source": rel(range_path) if os.path.exists(range_path) else "",
        "unresolved_host_pieces": sum(unresolved.values()),
        "unresolved_distinct": len(unresolved),
        "hosts_with_taxid": sum(1 for t in htax.values() if t[4]),
        "host_taxid_ambiguous": sum(1 for v in host_ambiguous.values() if v),
        "note": (
            "GenBank host column from Plant_Virus_Full.Info.tsv. Host names are "
            "normalized via host_name_bridge + NCBI Taxonomy; unresolved strings "
            "are dropped. htax values are [group, order, family, genus, NCBI taxid]; "
            "homonyms are resolved in favour of Viridiplantae and every choice is "
            "audited in host_analysis/host_taxonomy.tsv. "
            "`pairs[*][3]` says where a pair comes from: g = GenBank "
            "records, b = both, x = curated host-range table only (includes the "
            "literature `infects_host` merge). This is a host-range layer, not a "
            "transmission-route confirmation layer."
        ),
    }

    os.makedirs(out_dir, exist_ok=True)
    full_path = os.path.join(out_dir, "virus_host_full.json")
    payload = {
        "meta": meta,
        "vtax": vtax,
        "htax": htax,
        "pairs": pairs,
    }
    tmp = full_path + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(payload, fh, ensure_ascii=False, separators=(",", ":"))
    os.replace(tmp, full_path)
    print("wrote %s (%.1f MB)" % (rel(full_path),
                                  os.path.getsize(full_path) / 1e6))

    # ── 4b. same layer in the associations.json schema (/network/ Tab 1) ─
    # GenBank pairs only (literature-only `x` rows stay out of the co-occurrence
    # graph), and unresolved host strings are already excluded.
    gb_pairs = [p for p in pairs if p[3] in ("g", "b")]
    assoc_viruses = {p[0] for p in gb_pairs}
    assoc_hosts = {p[1] for p in gb_pairs}
    assoc_stats = {
        "sequences": len(rows),
        "pairs": len(gb_pairs),
        "virus_species": len(assoc_viruses),
        "host_leaves": len(assoc_hosts),
        "plant_host_leaves": sum(1 for h in assoc_hosts if htax.get(h, [""])[0] in ("Plant", "Algae")),
        "no_host_rows": sum(1 for r in rows if not r[1]),
    }
    assoc_payload = {
        "meta": {
            "generated": meta["generated"],
            "source": "Plant_Virus_Full.Info.tsv + NCBI taxdump (taxid-resolved lineages; "
                      "rows without a taxid keep their Species_ICTV name)",
            "stats": assoc_stats,
        },
        "vtax": {v: vtax[v] for v in sorted(assoc_viruses)},
        "htax": {h: htax[h] for h in sorted(assoc_hosts)},
        "pairs": [[v, h, n] for v, h, n, _src in gb_pairs],
    }
    assoc_path = os.path.join(ROOT, "src/web/site", "association", "associations.json")
    if assoc_out is not None:
        assoc_path = assoc_out
    tmp = assoc_path + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(assoc_payload, fh, ensure_ascii=False, separators=(",", ":"))
    os.replace(tmp, assoc_path)
    print("wrote %s (%.1f MB): %s" % (
        rel(assoc_path), os.path.getsize(assoc_path) / 1e6,
        ", ".join("%s=%s" % kv for kv in assoc_stats.items())))

    # ── 4a. host identity table: name -> NCBI taxid + lineage ────────────
    tax_tsv = os.path.join(out_dir, "host_analysis", "host_taxonomy.tsv")
    os.makedirs(os.path.dirname(tax_tsv), exist_ok=True)
    with open(tax_tsv, "w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh, delimiter="\t", lineterminator="\n")
        w.writerow(["Host", "TaxID", "Matched_TaxID", "Group", "Order", "Family",
                    "Genus", "Ambiguous", "Candidates"])
        for host in sorted(htax, key=lambda h: (htax[h][0], htax[h][2], h)):
            group, order, family, genus, taxid = htax[host]
            cands = td.last_candidates.get(host_variant.get(host, ""), [])
            cand_parts = ["%s:%s" % (c[1], td.kingdom_of(c[1])) for c in cands]
            if taxid not in {c[1] for c in cands}:
                # matched_tid 可能是变种/亚种，TaxID 已归一到显示名同阶元
                cand_parts.append("%s:%s" % (taxid, group))
            w.writerow([host, taxid, host_matched.get(host), group, order, family, genus,
                        1 if host_ambiguous.get(host) else 0, ";".join(cand_parts)])
    print("wrote %s: %d hosts, %d with taxid, %d ambiguous" % (
        rel(tax_tsv), len(htax),
        sum(1 for t in htax.values() if t[4]),
        sum(1 for v in host_ambiguous.values() if v)))

    # ── 4. rebuild the host tree (plant hosts only, full virus lists) ────
    host_viruses = collections.defaultdict(list)
    for v, h, _n, _src in plant_pairs:
        host_viruses[h].append(v)
    hosts = []
    for h, viruses in host_viruses.items():
        _group, order, family, genus, taxid = htax[h]
        host = {
            "host": h,
            "taxid": taxid,
            "family": family or "Unclassified",
            "order": order or "Unclassified",
            "genus": genus or "",
            "category": tree.classify(h, genus, family),
            "virus_count": len(viruses),
            "examples": sorted(viruses)[:5],
            "viruses": sorted(viruses),
        }
        hosts.append(host)
    hosts.sort(key=lambda x: (-x["virus_count"], x["host"]))

    groups = {c: {} for c in CAT_ORDER}
    for h in hosts:
        cat = h["category"] if h["category"] in groups else WILD
        groups[cat].setdefault(h["family"], []).append(h)

    payload_tree = {
        "generated_at": meta["generated"],
        "n_hosts": len(hosts),
        "n_families": len({h["family"] for h in hosts}),
        "n_virus_links": sum(h["virus_count"] for h in hosts),
        "n_viruses": len({v for h in hosts for v in h["viruses"]}),
        "groups": [
            {
                "name": "Cultivated",
                "host_count": sum(len(items) for c in groups if c != WILD
                                  for items in groups[c].values()),
                "virus_links": sum(h["virus_count"] for c in groups if c != WILD
                                   for items in groups[c].values() for h in items),
                "children": [
                    {
                        "name": cat,
                        "family_count": len(groups[cat]),
                        "host_count": sum(len(items) for items in groups[cat].values()),
                        "virus_links": sum(h["virus_count"] for items in groups[cat].values()
                                           for h in items),
                        "children": [
                            {"name": fam, "host_count": len(items),
                             "virus_links": sum(h["virus_count"] for h in items),
                             "hosts": [{"name": h["host"], "taxid": h["taxid"],
                                        "order": h["order"], "family": h["family"],
                                        "genus": h["genus"], "category": h["category"],
                                        "virus_count": h["virus_count"],
                                        "examples": h["examples"],
                                        "viruses": h["viruses"]} for h in items]}
                            for fam, items in sorted(groups[cat].items(),
                                                     key=lambda kv: (-sum(h["virus_count"] for h in kv[1]),
                                                                     kv[0]))
                        ],
                    }
                    for cat in CAT_ORDER if cat != WILD and groups[cat]
                ],
            },
            {
                "name": WILD,
                "host_count": sum(len(items) for items in groups[WILD].values()),
                "virus_links": sum(h["virus_count"] for items in groups[WILD].values()
                                   for h in items),
                "children": [
                    {"name": fam, "host_count": len(items),
                     "virus_links": sum(h["virus_count"] for h in items),
                     "hosts": [{"name": h["host"], "taxid": h["taxid"],
                                "order": h["order"],
                                "family": h["family"], "genus": h["genus"],
                                "category": h["category"],
                                "virus_count": h["virus_count"],
                                "examples": h["examples"],
                                "viruses": h["viruses"]} for h in items]}
                    for fam, items in sorted(groups[WILD].items(),
                                             key=lambda kv: (-sum(h["virus_count"] for h in kv[1]),
                                                             kv[0]))
                ],
            },
        ],
        "note": (
            "Rebuilt from data/site/virus_host_full.json (current "
            "Plant_Virus_Full.Info.tsv). GenBank host layer, plant hosts only. "
            "Every host carries its NCBI taxid (`taxid`) and its complete virus "
            "list (`viruses`); `examples` keeps the old 5-name preview for "
            "backward compatibility. "
            "Crop categories are curated navigation rules, not an official "
            "classification."
        ),
    }
    tree_path = os.path.join(out_dir, "host_tree.json")
    tmp = tree_path + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(payload_tree, fh, ensure_ascii=False, separators=(",", ":"))
    os.replace(tmp, tree_path)
    print("wrote %s (%.1f KB): %d hosts, %d families, %d virus links, %d viruses" %
          (rel(tree_path), os.path.getsize(tree_path) / 1024.0,
           payload_tree["n_hosts"], payload_tree["n_families"],
           payload_tree["n_virus_links"], payload_tree["n_viruses"]))

    if unresolved:
        print("\ntop unresolved host pieces (not dropped silently from stats):")
        for piece, c in unresolved.most_common(20):
            print("  %6d  %s" % (c, piece))
    return 0


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--tsv", default=DEFAULT_TSV)
    ap.add_argument("--taxdump", default=DEFAULT_TAXDUMP)
    ap.add_argument("--bridge", default=DEFAULT_BRIDGE)
    ap.add_argument("--range", default=DEFAULT_RANGE)
    ap.add_argument("--assoc-out", default=os.path.join(ROOT, "src/web/site", "association", "associations.json"))
    ap.add_argument("--out-dir", default=DEFAULT_OUT)
    args = ap.parse_args()
    return build(args.tsv, args.taxdump, args.bridge, args.range, args.out_dir, args.assoc_out)


if __name__ == "__main__":
    sys.exit(main())
