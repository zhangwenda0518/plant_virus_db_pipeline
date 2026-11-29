#!/usr/bin/env python3
"""Repair panel labels that were altered by a global X/Z -> '-' substitution.

Only FASTA headers were affected; alignment values are unchanged.  The script
rewrites the FASTA headers from selection.tsv (same order) and relabels every
MPACT matrix / tree / mldist file by the deterministic transformation
    original.replace('X', '-').replace('Z', '-')  ->  original
"""
from __future__ import annotations

import argparse
import csv
import os
import sys

import pandas as pd

try:
    from Bio import Phylo
except Exception:
    Phylo = None


def selection_labels(path: str) -> list[str]:
    with open(path, encoding="utf-8") as fh:
        return [r["label"].strip() for r in csv.DictReader(fh, delimiter="\t")]


def build_map(labels: list[str]) -> dict[str, str]:
    out = {}
    for lab in labels:
        out[lab.replace("X", "-").replace("Z", "-")] = lab
    return out


def rewrite_fasta(fasta: str, labels: list[str]) -> None:
    seqs = []
    name = None
    chunks = []
    with open(fasta, encoding="utf-8") as fh:
        for line in fh:
            line = line.rstrip("\n")
            if line.startswith(">"):
                if name is not None:
                    seqs.append("".join(chunks))
                name = line
                chunks = []
            else:
                chunks.append(line.strip())
    if name is not None:
        seqs.append("".join(chunks))
    if len(seqs) != len(labels):
        raise SystemExit(f"{fasta}: {len(seqs)} sequences vs {len(labels)} labels")
    with open(fasta, "w", encoding="utf-8") as fh:
        for lab, seq in zip(labels, seqs):
            fh.write(f">{lab}\n")
            for i in range(0, len(seq), 60):
                fh.write(seq[i:i + 60] + "\n")


def repair_csv(path: str, mapping: dict[str, str]) -> bool:
    if not os.path.isfile(path):
        return False
    df = pd.read_csv(path, index_col=0)
    df.index = [mapping.get(str(x).strip(), str(x).strip()) for x in df.index]
    df.columns = [mapping.get(str(x).strip(), str(x).strip()) for x in df.columns]
    df.to_csv(path)
    return True


def repair_mldist(path: str, mapping: dict[str, str]) -> bool:
    if not os.path.isfile(path):
        return False
    lines = open(path, encoding="utf-8").read().splitlines()
    out = [lines[0]]
    for line in lines[1:]:
        parts = line.split()
        if not parts:
            continue
        parts[0] = mapping.get(parts[0], parts[0])
        out.append(" ".join(parts))
    open(path, "w", encoding="utf-8").write("\n".join(out) + "\n")
    return True


def repair_tree(path: str, mapping: dict[str, str]) -> bool:
    if not os.path.isfile(path):
        return False
    text = open(path, encoding="utf-8").read()
    for old, new in sorted(mapping.items(), key=lambda kv: -len(kv[0])):
        text = text.replace(old, new)
    open(path, "w", encoding="utf-8").write(text)
    return True


def repair_needle(path: str, mapping: dict[str, str]) -> bool:
    if not os.path.isfile(path):
        return False
    lines = open(path, encoding="utf-8", errors="replace").read().splitlines()
    out = []
    for line in lines:
        if line.startswith("# 1:") or line.startswith("# 2:"):
            prefix, rest = line[:5], line[5:].strip()
            line = prefix + " " + mapping.get(rest, rest)
        out.append(line)
    open(path, "w", encoding="utf-8").write("\n".join(out) + "\n")
    return True


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--panel-dir", required=True)
    ap.add_argument("--run-dir", required=True)
    args = ap.parse_args()
    labels = selection_labels(os.path.join(args.panel_dir, "selection.tsv"))
    mapping = build_map(labels)
    panel = os.path.basename(args.panel_dir.rstrip("/"))
    rewrite_fasta(os.path.join(args.panel_dir, f"{panel}.faa"), labels)

    out = os.path.join(args.run_dir, "out")
    csvs = [
        "needle_dir/out_ident_matrix.csv",
        "needle_dir/out_simil_matrix.csv",
        "iqtree_dir/out_mldist_matrix.csv",
    ]
    trees = [
        "neighbor-joining_dir/out_ident.tree",
        "neighbor-joining_dir/out_simil.tree",
        "neighbor-joining_dir/out_mldist.tree",
        "iqtree_dir/out.treefile",
        "iqtree_dir/out_ordered.treefile",
        "iqtree_dir/out.contree",
        "iqtree_dir/out.bionj",
    ]
    for rel in csvs:
        print(rel, repair_csv(os.path.join(out, rel), mapping))
    print("out.mldist", repair_mldist(os.path.join(out, "iqtree_dir/out.mldist"), mapping))
    print("out.needle", repair_needle(os.path.join(out, "needle_dir/out.needle"), mapping))
    for rel in trees:
        print(rel, repair_tree(os.path.join(out, rel), mapping))
    return 0


if __name__ == "__main__":
    sys.exit(main())
