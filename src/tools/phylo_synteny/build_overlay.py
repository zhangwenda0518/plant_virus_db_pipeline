#!/usr/bin/env python3
"""Build an Archaeopteryx genome-overlay JSON from GFF + FASTA + DIAMOND.

The output matches the local comparative-genome patch used by this page:
  {tracks: [{name, acc, genus, length, genes: [{id,start,end,strand,product}]}],
   links: [{q, t, ident}]}

Links are restricted to adjacent tips in the Newick order by default, which is
the same "neighbouring genomes" layout used by the reference platform.
"""
from __future__ import annotations

import argparse
import json
import re
from collections import defaultdict
from pathlib import Path

from Bio import Phylo, SeqIO


def _attrs(text: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for part in (text or "").split(";"):
        if "=" in part:
            key, value = part.split("=", 1)
            out[key.strip()] = value.strip()
    return out


def read_lengths(fasta: Path) -> dict[str, int]:
    return {record.id: len(record.seq) for record in SeqIO.parse(str(fasta), "fasta")}


def read_gff(gff: Path) -> dict[str, list[dict]]:
    genes: dict[str, list[dict]] = defaultdict(list)
    with gff.open(encoding="utf-8", errors="replace") as handle:
        for line in handle:
            if not line.strip() or line.startswith("#"):
                continue
            fields = line.rstrip("\n").split("\t")
            if len(fields) < 9 or fields[2] != "CDS":
                continue
            seqid = fields[0]
            try:
                start, end = int(fields[3]), int(fields[4])
            except ValueError:
                continue
            if start > end:
                start, end = end, start
            attrs = _attrs(fields[8])
            gene_id = attrs.get("ID") or attrs.get("Parent") or f"{seqid}_{len(genes[seqid]) + 1}"
            genes[seqid].append({
                "id": gene_id,
                "start": start,
                "end": end,
                "strand": "-" if fields[6] == "-" else "+",
                "product": attrs.get("product", ""),
            })
    for rows in genes.values():
        rows.sort(key=lambda row: (row["start"], row["end"]))
    return genes


def read_genus(metadata: Path | None) -> dict[str, str]:
    if not metadata or not metadata.exists():
        return {}
    out: dict[str, str] = {}
    with metadata.open(encoding="utf-8", errors="replace") as handle:
        header = handle.readline().rstrip("\n").split("\t")
        try:
            leaf_col = header.index("leaf_id")
        except ValueError:
            leaf_col = 0
        genus_col = header.index("genus") if "genus" in header else None
        for line in handle:
            fields = line.rstrip("\n").split("\t")
            if not fields or not fields[leaf_col]:
                continue
            out[fields[leaf_col]] = fields[genus_col] if genus_col is not None and len(fields) > genus_col else ""
    return out


def tree_tip_order(newick: Path) -> list[str]:
    tree = Phylo.read(str(newick), "newick")
    return [terminal.name for terminal in tree.get_terminals()]


def read_diamond(path: Path) -> list[tuple[str, str, float, float]]:
    hits: list[tuple[str, str, float, float]] = []
    with path.open(encoding="utf-8", errors="replace") as handle:
        for line in handle:
            fields = line.rstrip("\n").split("\t")
            if len(fields) < 5:
                continue
            try:
                ident = float(fields[2])
                bitscore = float(fields[4])
            except ValueError:
                continue
            hits.append((fields[0], fields[1], ident, bitscore))
    return hits


def build(args: argparse.Namespace) -> dict:
    tips = tree_tip_order(args.tree)
    tip_index = {name: index for index, name in enumerate(tips)}
    lengths = read_lengths(args.fasta)
    genes_by_leaf = read_gff(args.gff)
    genera = read_genus(args.metadata)

    tracks: list[dict] = []
    protein_to_gene: dict[str, str] = {}
    gene_to_leaf: dict[str, str] = {}
    for leaf in tips:
        genes = genes_by_leaf.get(leaf, [])
        length = lengths.get(leaf) or (max((gene["end"] for gene in genes), default=0))
        if not length and not genes:
            continue
        track = {
            "name": leaf,
            "acc": leaf,
            "genus": genera.get(leaf, ""),
            "length": int(length),
            "genes": genes,
        }
        tracks.append(track)
        for gene in genes:
            protein_to_gene[gene["id"]] = gene["id"]
            gene_to_leaf[gene["id"]] = leaf

    adjacent = {
        frozenset((tips[index], tips[index + 1]))
        for index in range(len(tips) - 1)
    }
    best: dict[tuple[str, str], tuple[float, float]] = {}
    for protein_a, protein_b, ident, bitscore in read_diamond(args.diamond):
        if ident < args.min_identity:
            continue
        gene_a = protein_to_gene.get(protein_a)
        gene_b = protein_to_gene.get(protein_b)
        if not gene_a or not gene_b:
            continue
        leaf_a, leaf_b = gene_to_leaf[gene_a], gene_to_leaf[gene_b]
        if leaf_a == leaf_b:
            continue
        if not args.all_pairs and frozenset((leaf_a, leaf_b)) not in adjacent:
            continue
        key = tuple(sorted((gene_a, gene_b)))
        current = best.get(key)
        if current is None or (ident, bitscore) > current:
            best[key] = (ident, bitscore)

    by_pair: dict[frozenset[str], list[tuple[float, float, str, str]]] = defaultdict(list)
    for (gene_a, gene_b), (ident, bitscore) in best.items():
        pair = frozenset((gene_to_leaf[gene_a], gene_to_leaf[gene_b]))
        by_pair[pair].append((ident, bitscore, gene_a, gene_b))

    links: list[dict] = []
    for pair, rows in by_pair.items():
        rows.sort(reverse=True)
        for ident, _bitscore, gene_a, gene_b in rows[: args.max_links_per_pair]:
            links.append({"q": gene_a, "t": gene_b, "ident": round(ident, 2)})

    return {
        "note": (
            "Generated by src/tools/phylo_synteny/build_overlay.py from GFF/FASTA/DIAMOND; "
            "links are adjacent-tree-tip best hits with identity >= %.1f."
        ) % args.min_identity,
        "tracks": tracks,
        "links": links,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tree", required=True, type=Path, help="Newick tree")
    parser.add_argument("--gff", required=True, type=Path, help="GFF3 with CDS features")
    parser.add_argument("--fasta", required=True, type=Path, help="Genome FASTA (lengths)")
    parser.add_argument("--diamond", required=True, type=Path, help="DIAMOND all-vs-all TSV")
    parser.add_argument("--metadata", type=Path, help="TSV with leaf_id and genus columns")
    parser.add_argument("--out", required=True, type=Path, help="Output overlay JSON")
    parser.add_argument("--min-identity", type=float, default=30.0)
    parser.add_argument("--max-links-per-pair", type=int, default=30)
    parser.add_argument("--all-pairs", action="store_true", help="Do not restrict links to adjacent tips")
    args = parser.parse_args()

    data = build(args)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"tracks={len(data['tracks'])} genes={sum(len(t['genes']) for t in data['tracks'])} links={len(data['links'])} -> {args.out}")


if __name__ == "__main__":
    main()
