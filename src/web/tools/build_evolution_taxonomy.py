#!/usr/bin/env python3
"""Add ICTV/NCBI taxonomy (order, family, genus) to the evolution species index.

The evolution page is species-centric and its index only carried the Family
column from Plant_Virus_Full.Info.tsv.  The left-hand taxonomy tree needs the
full Order > Family > Genus > Species path, so this script joins every species
back to the NCBI taxonomy dump through the Taxid column and falls back to the
ICTV VMR master species list for names NCBI does not place.

Usage
    python tools/build_evolution_taxonomy.py            # enrich data.json in place
    python tools/build_evolution_taxonomy.py --check    # report coverage only

The enrichment is idempotent: existing order/genus fields are overwritten and
the original data.json is snapshotted once per run (data.json.bak_before_taxonomy).
"""
from __future__ import annotations

import argparse
import collections
import csv
import json
import os
import shutil
import sys
from datetime import datetime

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
OUTDIR = os.path.join(ROOT, "src/web/site", "tools", "evolution")
DATA = os.path.join(OUTDIR, "data.json")
INFO = os.path.join(ROOT, "data", "site", "Plant_Virus_Full.Info.tsv")
VMR = os.path.join(ROOT, "data", "site", "VMR_MSL41.txt")
TAXDUMP_CANDIDATES = [
    os.environ.get("EVO_TAXDUMP", ""),
    "/opt/plant_virus_db/taxonomy",
    os.path.join(ROOT, "data", "external", "taxdump"),
    os.path.join(ROOT, "data", "site", "taxonomy"),
]
RANKS = ("order", "family", "genus")


def _split_dmp(line: str):
    """NCBI dump lines are 'a\\t|\\tb\\t|\\t...\\t|\\n'; be tolerant of ragged tails."""
    return [x.strip() for x in line.split("\t|")]


def load_taxdump(directory: str):
    """Return (parent, rank, name) maps plus the set of ids we need names for.

    names.dmp is ~300 MB on a full dump, so only scientific names requested by
    the caller are kept.
    """
    parent: dict[int, int] = {}
    rank: dict[int, str] = {}
    with open(os.path.join(directory, "nodes.dmp"), encoding="utf-8", errors="replace") as fh:
        for line in fh:
            f = _split_dmp(line)
            if len(f) < 3:
                continue
            try:
                tid = int(f[0])
            except ValueError:
                continue
            parent[tid] = int(f[1]) if f[1].isdigit() else 0
            rank[tid] = f[2]
    return parent, rank


def load_names(directory: str, wanted: set[int]) -> dict[int, str]:
    names: dict[int, str] = {}
    path = os.path.join(directory, "names.dmp")
    with open(path, encoding="utf-8", errors="replace") as fh:
        for line in fh:
            f = _split_dmp(line)
            if len(f) < 4 or f[3] != "scientific name":
                continue
            try:
                tid = int(f[0])
            except ValueError:
                continue
            if tid in wanted:
                names[tid] = f[1]
    return names


def collect_ancestry(taxids, parent, rank):
    """Walk parents once for every taxid and return {taxid: {rank: id}}."""
    chains: dict[int, dict[str, int]] = {}
    needed: set[int] = set()
    for tid in taxids:
        out: dict[str, int] = {}
        seen: set[int] = set()
        cur = tid
        while cur and cur != 1 and cur not in seen:
            seen.add(cur)
            r = rank.get(cur, "")
            if r in RANKS and r not in out:
                out[r] = cur
            cur = parent.get(cur, 0)
        chains[tid] = out
        needed.update(out.values())
    return chains, needed


def resolve_lineages(taxids, taxdump_dir):
    parent, rank = load_taxdump(taxdump_dir)
    chains, needed = collect_ancestry(taxids, parent, rank)
    names = load_names(taxdump_dir, needed)
    lineages: dict[int, dict[str, str]] = {}
    for tid, chain in chains.items():
        lineages[tid] = {r: names.get(v, "") for r, v in chain.items()}
    return lineages


def load_info(path: str):
    """species -> Counter(taxid), weighted by the number of accessions."""
    tax_by_species: dict[str, collections.Counter] = {}
    with open(path, encoding="utf-8") as fh:
        for row in csv.DictReader(fh, delimiter="\t"):
            name = (row.get("Species_ICTV") or row.get("Species_NCBI") or "").strip()
            if not name:
                continue
            try:
                tid = int(row.get("Taxid") or 0)
            except ValueError:
                tid = 0
            if tid:
                tax_by_species.setdefault(name, collections.Counter())[tid] += 1
    return tax_by_species


def normalize_family(value: str) -> str:
    value = (value or "").strip()
    low = value.lower()
    for prefix in ("unclassified ", "unassigned "):
        if low.startswith(prefix):
            return value[len(prefix):].strip()
    return value


def load_vmr(path: str):
    fam_orders: dict[str, collections.Counter] = collections.defaultdict(collections.Counter)
    species_rows: dict[str, tuple[str, str, str]] = {}
    genus_families: dict[str, set[str]] = collections.defaultdict(set)
    common_genera: dict[str, set[str]] = collections.defaultdict(set)
    if not os.path.exists(path):
        return {}, {}, {}, {}
    with open(path, encoding="utf-8", errors="replace") as fh:
        for row in csv.DictReader(fh, delimiter="\t"):
            order = (row.get("Order") or "").strip()
            family = (row.get("Family") or "").strip()
            genus = (row.get("Genus") or "").strip()
            species = (row.get("Species") or "").strip()
            if family and order:
                fam_orders[family][order] += 1
            if genus and family:
                genus_families[genus].add(family)
            if species and species not in species_rows:
                species_rows[species] = (order, family, genus)
            for key in ("Virus name(s)", "Virus name abbreviation(s)"):
                common = (row.get(key) or "").strip().lower()
                if common and genus:
                    common_genera[common].add(genus)
    fam_order = {fam: c.most_common(1)[0][0] for fam, c in fam_orders.items()}
    return fam_order, species_rows, genus_families, common_genera


def majority_lineage(counter, lineages):
    votes: collections.Counter = collections.Counter()
    for tid, weight in counter.items():
        lin = lineages.get(tid, {})
        votes[(lin.get("order", ""), lin.get("family", ""), lin.get("genus", ""))] += weight
    return votes.most_common(1)[0][0] if votes else ("", "", "")


def enrich_index(species, tax_by_species, lineages, fam_order, vmr_species,
                 genus_families, common_genera, info_family):
    stats = collections.Counter()
    for sp in species:
        name = sp.get("name", "")
        ncbi_order, ncbi_family, ncbi_genus = majority_lineage(
            tax_by_species.get(name, collections.Counter()), lineages)

        tsv_family = normalize_family(sp.get("family") or info_family.get(name, ""))
        family = ncbi_family or tsv_family
        order = ncbi_order or fam_order.get(family, "") or fam_order.get(tsv_family, "")

        genus = ncbi_genus
        if not genus:
            candidates = [name] + list(sp.get("aliases") or [])
            for cand in candidates:
                row = vmr_species.get(cand)
                if row and (not family or not row[1] or row[1] == family):
                    genus = row[2]
                    break
        if not genus:
            names = [name.lower()] + [str(a).lower() for a in (sp.get("aliases") or [])]
            for cand in names:
                genera = common_genera.get(cand)
                if genera and len(genera) == 1:
                    genus = next(iter(genera))
                    break
        if not genus and name.split():
            first = name.split()[0]
            fams = genus_families.get(first)
            if fams and (not family or family in fams):
                genus = first

        sp["order"] = order
        sp["family"] = family
        sp["genus"] = genus
        stats["species"] += 1
        stats["order"] += bool(order)
        stats["family"] += bool(family)
        stats["genus"] += bool(genus)
        stats["full"] += bool(order and family and genus)

    return {
        "species": stats["species"],
        "with_order": stats["order"],
        "with_family": stats["family"],
        "with_genus": stats["genus"],
        "full_path": stats["full"],
    }


def summarize(species):
    orders = collections.Counter()
    families = collections.Counter()
    genera = collections.Counter()
    for sp in species:
        orders[sp.get("order") or "(unranked)"] += 1
        families[sp.get("family") or "(unranked)"] += 1
        genera[sp.get("genus") or "(unassigned)"] += 1
    return {
        "n_orders": sum(1 for k in orders if k != "(unranked)"),
        "n_families": sum(1 for k in families if k != "(unranked)"),
        "n_genera": sum(1 for k in genera if k != "(unassigned)"),
        "n_unranked_order": orders.get("(unranked)", 0),
        "n_unranked_family": families.get("(unranked)", 0),
        "n_unassigned_genus": genera.get("(unassigned)", 0),
    }


def run(check_only: bool = False) -> int:
    if not os.path.exists(DATA):
        print(f"missing {DATA}; run tools/vgv_evolution_data.py first", file=sys.stderr)
        return 2
    taxdump = next((d for d in TAXDUMP_CANDIDATES
                    if os.path.exists(os.path.join(d, "nodes.dmp"))), "")
    if not taxdump:
        print("missing NCBI taxdump (nodes.dmp); looked in " + ", ".join(TAXDUMP_CANDIDATES),
              file=sys.stderr)
        return 2

    data = json.load(open(DATA, encoding="utf-8"))
    species = data.get("species") or []
    tax_by_species = load_info(INFO)
    fam_order, vmr_species, genus_families, common_genera = load_vmr(VMR)

    # Only resolve lineages for taxids actually referenced by the index.
    wanted: set[int] = set()
    for sp in species:
        wanted.update(tax_by_species.get(sp.get("name", ""), {}).keys())
    lineages = resolve_lineages(wanted, taxdump)

    info_family = {}
    with open(INFO, encoding="utf-8") as fh:
        for row in csv.DictReader(fh, delimiter="\t"):
            name = (row.get("Species_ICTV") or row.get("Species_NCBI") or "").strip()
            fam = normalize_family(row.get("Family") or "")
            if name and fam and name not in info_family:
                info_family[name] = fam

    coverage = enrich_index(species, tax_by_species, lineages, fam_order, vmr_species,
                            genus_families, common_genera, info_family)
    tree = summarize(species)

    print("taxonomy coverage: " + json.dumps(coverage, ensure_ascii=False))
    print("tree: " + json.dumps(tree, ensure_ascii=False))
    print("taxdump: " + taxdump)
    if check_only:
        return 0

    backup = DATA + ".bak_before_taxonomy"
    if not os.path.exists(backup):
        shutil.copy2(DATA, backup)
        print("backup: " + backup)

    data["taxonomy"] = {
        "source": "NCBI Taxonomy (taxid lineage) + ICTV VMR MSL41 fallback",
        "taxdump": os.path.relpath(taxdump, ROOT).replace("\\", "/"),
        "generated": datetime.now().strftime("%Y-%m-%d"),
        **tree,
    }
    tmp = DATA + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, separators=(",", ":"))
    os.replace(tmp, DATA)
    print(f"wrote {DATA}: {len(species)} species annotated")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--check", action="store_true", help="report coverage without writing")
    args = ap.parse_args()
    return run(check_only=args.check)


if __name__ == "__main__":
    raise SystemExit(main())
