#!/usr/bin/env python3
"""TreeTime mugration + timetree mapping for VGV jobs.

Inputs:
  --tree       divergence tree (branch lengths = substitutions/site)
  --timetree   TreeTime time tree (branch lengths = years)
  --states     TSV/CSV with name<TAB>region (header required)
  --attribute  trait column name (default: region)
  --outdir     output directory
  --json       summary JSON path

Outputs:
  phylogeo.json, GTR.txt, events_year.tsv, corridors.tsv, annotated_tree.nexus

TreeTime mugration is run on the divergence tree (correct CTMC units). Inferred
node states are then mapped onto the time tree by clade membership, so migration
events get a year from the molecular clock.
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import statistics
import sys
from collections import Counter

from Bio import Phylo
from treetime.wrappers import reconstruct_discrete_traits


def read_states(path: str) -> tuple[dict[str, str], str]:
    sep = "\t" if path.lower().endswith((".tsv", ".txt")) else ","
    with open(path, newline="", encoding="utf-8-sig") as fh:
        rows = list(csv.reader(fh, delimiter=sep))
    if not rows:
        raise SystemExit("states file is empty")
    header = [h.strip() for h in rows[0]]
    if len(header) < 2:
        raise SystemExit("states file needs two columns: name, attribute")
    name_col = 0
    for i, h in enumerate(header):
        if h.lower() in ("name", "strain", "accession", "taxon"):
            name_col = i
            break
    attr_col = 1 if len(header) > 1 else 1
    traits = {}
    for row in rows[1:]:
        if len(row) <= max(name_col, attr_col):
            continue
        name = row[name_col].strip()
        val = row[attr_col].strip()
        if name and val:
            traits[name] = val
    return traits, header[attr_col]


def read_dates(path: str) -> dict[str, float]:
    out = {}
    with open(path, newline="", encoding="utf-8-sig") as fh:
        for row in csv.reader(fh, delimiter="\t"):
            if len(row) >= 2:
                try:
                    out[row[0].strip()] = float(row[1])
                except ValueError:
                    continue
    return out


def clade_sig(node) -> tuple[str, ...]:
    return tuple(sorted(t.name for t in node.get_terminals() if t.name))


def node_dates(timetree, tip_dates: dict[str, float]) -> dict[int, float]:
    """Return absolute node dates from a time tree whose branch lengths are years."""
    dist = {}
    stack = [(timetree.root, 0.0)]
    while stack:
        n, d = stack.pop()
        dist[id(n)] = d
        for c in n.clades:
            stack.append((c, d + (c.branch_length or 0.0)))
    roots = [tip_dates[t.name] - dist[id(t)] for t in timetree.get_terminals()
             if t.name in tip_dates]
    if not roots:
        return {}
    root_date = statistics.median(roots)
    return {id(n): root_date + dist[id(n)] for n in timetree.find_clades()}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--tree", required=True)
    ap.add_argument("--timetree", required=True)
    ap.add_argument("--states", required=True)
    ap.add_argument("--dates", required=True)
    ap.add_argument("--attribute", default="region")
    ap.add_argument("--outdir", required=True)
    ap.add_argument("--json", default="")
    args = ap.parse_args()

    os.makedirs(args.outdir, exist_ok=True)
    traits, attr = read_states(args.states)
    # Map the requested attribute; read_states returns the second column. If the
    # states file has name,region,host..., re-read the chosen attribute.
    if args.attribute and args.attribute != attr:
        sep = "\t" if args.states.lower().endswith((".tsv", ".txt")) else ","
        with open(args.states, newline="", encoding="utf-8-sig") as fh:
            rows = list(csv.reader(fh, delimiter=sep))
        header = [h.strip() for h in rows[0]]
        if args.attribute in header:
            idx = header.index(args.attribute)
            traits = {r[0].strip(): r[idx].strip() for r in rows[1:] if len(r) > idx and r[idx].strip()}
            attr = args.attribute
    states = sorted(set(traits.values()))
    if len(states) < 2:
        raise SystemExit("mugration needs at least 2 distinct states (got %d)" % len(states))

    divtree = Phylo.read(args.tree, "newick")
    timetree = Phylo.read(args.timetree, "newick")

    result = reconstruct_discrete_traits(divtree, traits, pc=1.0)
    mug, letter_to_state, _reverse = result
    if mug is None:
        raise SystemExit("mugration reconstruction returned None")

    # Map time tree nodes by clade membership, then attach dates.
    time_by_sig = {}
    for n in timetree.find_clades():
        sig = clade_sig(n)
        if sig and sig not in time_by_sig:
            time_by_sig[sig] = n
    tip_dates = read_dates(args.dates)
    dates = node_dates(timetree, tip_dates)

    parent = {}
    for p in mug.tree.find_clades(order="preorder"):
        for c in p.clades:
            parent[id(c)] = p

    def state_of(n):
        try:
            return letter_to_state.get(n.cseq[0], str(n.cseq[0]))
        except Exception:
            return "?"

    events = []
    for n in mug.tree.find_clades(order="preorder"):
        if id(n) not in parent:
            continue
        p = parent[id(n)]
        s_child, s_parent = state_of(n), state_of(p)
        if s_child == s_parent or s_child == "?" or s_parent == "?":
            continue
        tn = time_by_sig.get(clade_sig(n))
        if tn is None:
            continue
        year = dates.get(id(tn))
        branch_years = None
        if year is not None:
            pn = time_by_sig.get(clade_sig(p))
            if pn is not None and dates.get(id(pn)) is not None:
                branch_years = abs(year - dates[id(pn)])
        events.append({
            "year": round(year, 3) if year is not None else None,
            "from": s_parent,
            "to": s_child,
            "child": n.name or "",
            "branch_years": round(branch_years, 4) if branch_years is not None else None,
        })
    events.sort(key=lambda e: (e["year"] is None, e["year"] or 0, e["from"], e["to"]))

    sample_min = min(tip_dates.values()) if tip_dates else None
    sample_max = max(tip_dates.values()) if tip_dates else None
    for e in events:
        y = e["year"]
        e["in_sample_range"] = bool(
            y is not None and sample_min is not None and sample_max is not None
            and (sample_min - 50) <= y <= (sample_max + 10)
        )

    corridors = Counter((e["from"], e["to"]) for e in events)
    corridors_list = [{"from": a, "to": b, "count": c} for (a, b), c in corridors.most_common()]
    years = [e["year"] for e in events if e["year"] is not None and e["in_sample_range"]]
    bins = []
    if years and sample_min is not None and sample_max is not None:
        start = int(min(sample_min, min(years)) // 5 * 5)
        end = int(max(sample_max, max(years)) // 5 * 5) + 5
        for b in range(start, end, 5):
            bins.append({"start": b, "end": b + 4,
                         "count": sum(1 for y in years if b <= y < b + 5)})

    mapping = "\n".join("  %s: %s" % (k, v) for k, v in sorted(letter_to_state.items()))
    gtr_text = "Character to attribute mapping:\n" + mapping + "\n\n" + str(mug.gtr)
    out = {
        "trait": attr,
        "states": states,
        "tip_states": traits,
        "n_tips": len(traits),
        "n_events": len(events),
        "n_events_in_range": sum(1 for e in events if e.get("in_sample_range")),
        "sample_year_min": round(sample_min, 2) if sample_min is not None else None,
        "sample_year_max": round(sample_max, 2) if sample_max is not None else None,
        "corridors": corridors_list,
        "events": events,
        "events_per_bin": bins,
        "gtr": gtr_text,
        "method": "TreeTime mugration (ML) on divergence tree; event years mapped to timetree",
    }
    json_path = args.json or os.path.join(args.outdir, "phylogeo.json")
    with open(json_path, "w", encoding="utf-8") as fh:
        json.dump(out, fh, ensure_ascii=False, indent=2)
    with open(os.path.join(args.outdir, "GTR.txt"), "w", encoding="utf-8") as fh:
        fh.write(gtr_text + "\n")
    with open(os.path.join(args.outdir, "events_year.tsv"), "w", encoding="utf-8") as fh:
        fh.write("Year\tOrigin\tDestination\tMethod\tChildNode\tBranchYears\n")
        for e in events:
            fh.write("%s\t%s\t%s\tTreeTime-ML\t%s\t%s\n" % (
                e["year"] if e["year"] is not None else "",
                e["from"], e["to"], e["child"],
                e["branch_years"] if e["branch_years"] is not None else ""))
    with open(os.path.join(args.outdir, "corridors.tsv"), "w", encoding="utf-8") as fh:
        fh.write("from\tto\tml\n")
        for c in corridors_list:
            fh.write("%s\t%s\t%d\n" % (c["from"], c["to"], c["count"]))
    for n in mug.tree.find_clades():
        n.comment = '&%s="%s"' % (attr, state_of(n))
    try:
        Phylo.write(mug.tree, os.path.join(args.outdir, "annotated_tree.nexus"), "nexus")
    except Exception:
        pass
    print(json.dumps({"trait": attr, "states": len(states), "events": len(events),
                      "corridors": len(corridors_list)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
