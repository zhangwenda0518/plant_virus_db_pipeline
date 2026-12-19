#!/usr/bin/env python3
"""Export a Newick tree to the coordinate JSON used by the interactive VGV tree.

Output shape (compatible with timetree_plot.json):
  {"source": ..., "axis_label": "substitutions/site",
   "tree": {"nodes":[id,parent,name,x,y,is_tip], "edges":[[parent,child]],
            "tips":[...], "min_x":..., "max_x":..., "n_tips":..., "n_internal":...}}
"""
from __future__ import annotations

import argparse
import json
import os

from Bio import Phylo


def build(tree_path: str):
    tree = Phylo.read(tree_path, "newick")
    tips = tree.get_terminals()
    y_of = {id(t): float(i) for i, t in enumerate(tips)}

    def y_of_node(n):
        if id(n) not in y_of:
            vals = [y_of_node(c) for c in n.clades]
            y_of[id(n)] = sum(vals) / len(vals) if vals else 0.0
        return y_of[id(n)]

    y_of_node(tree.root)
    depths = tree.depths(unit_branch_lengths=False)

    nodes, edges, node_id = [], [], {}

    def walk(n, parent):
        i = len(nodes)
        node_id[id(n)] = i
        nodes.append({
            "id": i, "parent": parent, "name": n.name or "",
            "x": float(depths.get(n, 0.0)), "y": y_of[id(n)],
            "is_tip": bool(n.is_terminal()),
        })
        if parent is not None:
            edges.append([parent, i])
        for c in n.clades:
            walk(c, i)

    walk(tree.root, None)
    tip_rows = [{"name": t.name or "", "x": float(depths.get(t, 0.0)),
                 "y": y_of[id(t)], "node_id": node_id[id(t)]} for t in tips]
    xs = [n["x"] for n in nodes]
    return {
        "source": os.path.basename(tree_path),
        "axis_label": "substitutions/site",
        "tree": {
            "segments": [],
            "tips": tip_rows,
            "nodes": nodes,
            "edges": edges,
            "min_x": min(xs) if xs else None,
            "max_x": max(xs) if xs else None,
            "root_date": None,
            "n_tips": len(tips),
            "n_internal": len(tree.get_nonterminals()),
        },
    }


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--tree", required=True)
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    data = build(args.tree)
    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False)
    print(json.dumps({"out": args.out, "tips": data["tree"]["n_tips"],
                      "nodes": len(data["tree"]["nodes"])}, ensure_ascii=False))


if __name__ == "__main__":
    main()
