#!/usr/bin/env python3
"""TreeTime runner — server-side molecular-clock dating.

This is the full TreeTime (phylo-treetime) path that the browser workbench only
previews via RTT. Inputs:

  --aln    aligned FASTA (same names as the tree tips)
  --tree   Newick tree with branch lengths (FastTree / IQ-TREE / NJ)
  --dates  TSV: name<TAB>decimal-year[<TAB>location...]
  --out    output directory

Outputs:
  timetree.nwk          time-scaled tree (branch lengths = years)
  treetime_summary.json clock rate, R², chi-square, clock deviation, tip counts
"""

import argparse
import json
import os
import sys

from Bio import Phylo
from treetime import TreeTime


def read_dates(path):
    dates = {}
    for line in open(path, encoding="utf-8"):
        parts = line.rstrip("\n").split("\t")
        if len(parts) < 2 or not parts[1].strip():
            continue
        try:
            dates[parts[0]] = float(parts[1])
        except ValueError:
            continue
    return dates


def _linear_fit(points):
    """Least-squares y ~ x; returns (slope, intercept, r2) or (None, None, None)."""
    pts = [(float(x), float(y)) for x, y in points if x is not None and y is not None]
    n = len(pts)
    if n < 2:
        return None, None, None
    sx = sum(x for x, _ in pts)
    sy = sum(y for _, y in pts)
    sxx = sum(x * x for x, _ in pts)
    sxy = sum(x * y for x, y in pts)
    denom = n * sxx - sx * sx
    if abs(denom) < 1e-15:
        return None, None, None
    slope = (n * sxy - sx * sy) / denom
    intercept = (sy - slope * sx) / n
    yhat = [intercept + slope * x for x, _ in pts]
    ss_res = sum((y - h) ** 2 for (_, y), h in zip(pts, yhat))
    ybar = sy / n
    ss_tot = sum((y - ybar) ** 2 for _, y in pts)
    r2 = (1.0 - ss_res / ss_tot) if ss_tot > 0 else None
    return slope, intercept, r2


def build_plot_data(timetree, dates, div_nwk):
    tips = timetree.get_terminals()
    y_of = {id(t): float(i) for i, t in enumerate(tips)}

    def y_of_node(n):
        if id(n) not in y_of:
            vals = [y_of_node(c) for c in n.clades]
            y_of[id(n)] = sum(vals) / len(vals) if vals else 0.0
        return y_of[id(n)]

    y_of_node(timetree.root)

    def x_of(n):
        v = getattr(n, "numdate", None)
        return float(v) if v is not None else None

    segments = []

    def emit(n):
        x0, y0 = x_of(n), y_of[id(n)]
        for c in n.clades:
            x1, y1 = x_of(c), y_of[id(c)]
            if x0 is None or x1 is None:
                continue
            if abs(y1 - y0) > 1e-9:
                segments.append([x0, y0, x0, y1])
            segments.append([x0, y1, x1, y1])
            emit(c)

    emit(timetree.root)
    tip_rows = [{"name": t.name or "", "x": x_of(t), "y": y_of[id(t)]} for t in tips]
    nodes, edges, node_id = [], [], {}

    def walk(n, parent):
        i = len(nodes)
        node_id[id(n)] = i
        nodes.append({
            "id": i, "parent": parent, "name": n.name or "",
            "x": x_of(n), "y": y_of[id(n)], "is_tip": bool(n.is_terminal()),
        })
        if parent is not None:
            edges.append([parent, i])
        for c in n.clades:
            walk(c, i)

    walk(timetree.root, None)
    for tr in tip_rows:
        for n in tips:
            if (n.name or "") == tr["name"]:
                tr["node_id"] = node_id[id(n)]
                break
    xs = [v for v in (x_of(n) for n in timetree.find_clades()) if v is not None]
    root_x = x_of(timetree.root)

    return {
        "source": "timetree.nwk",
        "axis_label": "sampling year",
        "tree": {
            "segments": [[round(v, 6) for v in seg] for seg in segments],
            "tips": tip_rows,
            "nodes": nodes,
            "edges": edges,
            "min_x": round(min(xs), 6) if xs else None,
            "max_x": round(max(xs), 6) if xs else None,
            "root_date": round(root_x, 6) if root_x is not None else None,
            "n_tips": len(tips),
            "n_internal": len(timetree.get_nonterminals()),
        },
    }


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--aln", required=True)
    ap.add_argument("--tree", required=True)
    ap.add_argument("--dates", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--gtr", default="JC69")
    ap.add_argument("--relaxed", action="store_true", help="relaxed molecular clock")
    args = ap.parse_args()

    dates = read_dates(args.dates)
    if len(dates) < 3:
        raise SystemExit("TreeTime needs at least 3 dated tips (got %d)" % len(dates))
    os.makedirs(args.out, exist_ok=True)

    tt = TreeTime(tree=args.tree, aln=args.aln, dates=dates, gtr=args.gtr)
    tt.run(root="best", time_marginal=False, relaxed_clock=args.relaxed)

    # TreeTime keeps substitution branch lengths until this call; save the
    # divergence tree first, then convert the same tree to years.
    pre_branch = {id(c): c.branch_length for c in tt.tree.find_clades()}
    pre_mut = {id(c): getattr(c, "mutation_length", None) for c in tt.tree.find_clades()}
    div_nwk = os.path.join(args.out, "divergence_tree.nwk")
    Phylo.write(tt.tree, div_nwk, "newick")
    tt.branch_length_to_years()
    nwk = os.path.join(args.out, "timetree.nwk")
    Phylo.write(tt.tree, nwk, "newick")

    # Per-branch substitution rate (subs/site/year) for DeepPoW Mode A:
    # divergence branch length / time branch length. Written as TSV so the
    # evolution job can feed it headlessly without a BEAST annotated tree.
    branch_rates_path = os.path.join(args.out, "branch_rates.tsv")
    with open(branch_rates_path, "w", encoding="utf-8") as fh:
        fh.write("name\tbranch_length_years\tdivergence_length\tmutation_length\trate\n")
        for c in tt.tree.find_clades():
            if c is tt.tree.root:
                continue
            yrs = c.branch_length
            div = pre_branch.get(id(c))
            mut = pre_mut.get(id(c))
            if yrs is None or div is None:
                continue
            try:
                yrs = float(yrs)
                div = float(div)
            except (TypeError, ValueError):
                continue
            rate = (div / yrs) if yrs > 0 else ""
            def _fmt(v):
                return "" if v is None else ("%.10g" % float(v))
            fh.write("%s\t%s\t%s\t%s\t%s\n" % (
                c.name or "", _fmt(yrs), _fmt(div), _fmt(mut), _fmt(rate) if rate != "" else ""))

    d = tt.date2dist
    plot = build_plot_data(tt.tree, dates, div_nwk)
    plot_path = os.path.join(args.out, "timetree_plot.json")
    with open(plot_path, "w", encoding="utf-8") as fh:
        json.dump(plot, fh, ensure_ascii=False)
    summary = {
        "n_tips": len(tt.tree.get_terminals()),
        "n_dated": len(dates),
        "clock_rate": d.clock_rate,
        "intercept": d.intercept,
        "r_val": d.r_val,
        "r2": (d.r_val ** 2) if d.r_val is not None else None,
        "chisq": d.chisq,
        "relaxed_clock": bool(args.relaxed),
        "gtr": args.gtr,
        "root_date": getattr(tt.tree.root, "numdate", None),
        "timetree": nwk,
        "divergence_tree": div_nwk,
        "branch_rates": branch_rates_path,
        "timetree_plot": plot_path,
    }
    with open(os.path.join(args.out, "treetime_summary.json"), "w", encoding="utf-8") as fh:
        json.dump(summary, fh, indent=2)
    print(json.dumps(summary, indent=2))



if __name__ == "__main__":
    main()
