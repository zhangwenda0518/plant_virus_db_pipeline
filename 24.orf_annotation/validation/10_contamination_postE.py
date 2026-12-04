#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""10_contamination_postE.py -- B2 contamination probe, re-run after the
reference-set repair (Agent E fix pass).

Agent B's probe (``07_bench_b2.py``) measures "can a non-viral protein pick up a
viral name?" and found that ``refprot.faa`` was diluted by a complete bacterial
chromosome (``NZ_CP011102.1``).  This script re-measures the same 50-protein
panel against the *rebuilt* ``refprot.dmnd`` and reports the deltas.

It does not re-implement the probe: ``load_best`` / ``gate`` / ``informative`` /
``is_bacterial`` are imported from ``07_bench_b2.py`` so the semantics are
identical to B's published numbers.  Gates:
  A  E <= 1e-5                                   (naive pipeline)
  B  A plus >= 30 % identity, >= 50 % query coverage
  C  A plus >= 40 % identity, >= 70 % query coverage

Panels: the full 50-protein panel (B's) and a deterministic 30-protein subset
(human 9 / mammal 5 / animal 4 / yeast 12, evenly spaced inside each group) as
the fix pass was asked to re-check ~30 proteins.

Usage:
  python -I 10_contamination_postE.py [--raw bench_raw] [--json out.json]
"""

import argparse
import importlib.util
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))

# deterministic 30-subset quotas (keeps every panel group represented)
QUOTA = {"human": 9, "mammal": 5, "animal": 4, "yeast": 12}


def load_b2():
    path = os.path.join(HERE, "07_bench_b2.py")
    spec = importlib.util.spec_from_file_location("bench_b2", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def spread(rows, n):
    """Evenly spaced deterministic sample of n rows."""
    if n >= len(rows):
        return list(rows)
    if n == 1:
        return [rows[0]]
    step = (len(rows) - 1) / float(n - 1)
    return [rows[int(round(i * step))] for i in range(n)]


def subset30(panel):
    by_group = {}
    for r in panel:
        by_group.setdefault(r["panel"], []).append(r)
    out = []
    for grp in ("human", "mammal", "animal", "yeast"):
        rows = sorted(by_group.get(grp, []), key=lambda r: r["hit_id"])
        out.extend(spread(rows, QUOTA.get(grp, 0)))
    return out


def measure(b2, path, keepout, names, queries):
    best = b2.load_best(path, keepout=keepout, names=names)
    if best is None:
        return None
    res = {"n": len(queries), "gates": {}}
    for lvl in ("A", "B", "C"):
        hit = {q: h for q, h in best.items() if q in queries and b2.gate(h, lvl)}
        named = {q: h for q, h in hit.items() if b2.informative(h[5], h[1])}
        res["gates"][lvl] = {
            "hit": len(hit),
            "named": len(named),
            "bacterial_subject": sum(1 for h in hit.values() if b2.is_bacterial(h[1])),
            "examples": [
                {"query": q, "subject": h[1], "evalue": h[0], "pident": h[2],
                 "aln": h[3], "qlen": h[4], "name": h[5]}
                for q, h in sorted(named.items(), key=lambda kv: kv[1][0])[:8]
            ],
        }
    return res


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--raw", default=os.path.join(HERE, "bench_raw"))
    ap.add_argument("--json", default=os.path.join(HERE, "contamination_postE.json"))
    args = ap.parse_args(argv)

    b2 = load_b2()
    raw = args.raw

    panel = b2.read_tsv(os.path.join(raw, "b2_manifest.tsv"))
    q_all = {r["hit_id"].split()[0] for r in panel}
    q30 = {r["hit_id"].split()[0] for r in subset30(panel)}
    by_group = {}
    for r in panel:
        by_group[r["panel"]] = by_group.get(r["panel"], 0) + 1
    by_group30 = {}
    for r in subset30(panel):
        by_group30[r["panel"]] = by_group30.get(r["panel"], 0) + 1

    names = {}
    np_ = os.path.join(raw, "rvdb_names_b2.tsv")
    if os.path.exists(np_):
        for r in b2.read_tsv(np_):
            names[r["acc"]] = r["name"]
    keepout = set()
    kp = os.path.join(raw, "our_cds_accessions.txt")
    if os.path.exists(kp):
        with open(kp, encoding="utf-8") as fh:
            keepout = {l.strip() for l in fh if l.strip()}

    runs = [
        ("pre_E  refprot (contaminated, 715,214 reps)", "b2_vs_refprot.tsv"),
        ("post_E refprot (purged, 712,070 reps)", "b2_vs_refprot_postE.tsv"),
        ("RVDB-v31 (unchanged baseline)", "b2_vs_rvdb.tsv"),
    ]

    out = {"panel_all": by_group, "panel30": by_group30, "runs": {}}
    print("panel: %d proteins %s | 30-subset %s"
          % (len(panel), by_group, by_group30))
    print("%-46s %-4s %-24s %-24s %-24s" % (
        "path", "n", "gate A hit/named/bact", "gate B hit/named/bact",
        "gate C hit/named/bact"))
    for label, fn in runs:
        ko = None if "RVDB" in label else keepout
        for qname, qs in (("all", q_all), ("n30", q30)):
            res = measure(b2, os.path.join(raw, fn), ko, names, qs)
            out["runs"].setdefault(label, {})[qname] = res
            if not res:
                print("%-46s %-4s ABSENT" % (label, qname))
                continue
            cells = []
            for lvl in ("A", "B", "C"):
                g = res["gates"][lvl]
                cells.append("%d/%d/%d" % (g["hit"], g["named"], g["bacterial_subject"]))
            print("%-46s %-4d %-24s %-24s %-24s" % (
                label, res["n"], cells[0], cells[1], cells[2]))

    # headline deltas (30-subset, gate A and gate C)
    pre = out["runs"]["pre_E  refprot (contaminated, 715,214 reps)"]["n30"]
    post = out["runs"]["post_E refprot (purged, 712,070 reps)"]["n30"]
    if pre and post:
        for lvl in ("A", "B", "C"):
            print("n30 gate %s: %d/%d -> %d/%d  (%.0f%% -> %.0f%%), bacterial subjects %d -> %d"
                  % (lvl, pre["gates"][lvl]["hit"], pre["n"],
                     post["gates"][lvl]["hit"], post["n"],
                     100.0 * pre["gates"][lvl]["hit"] / pre["n"],
                     100.0 * post["gates"][lvl]["hit"] / post["n"],
                     pre["gates"][lvl]["bacterial_subject"],
                     post["gates"][lvl]["bacterial_subject"]))

    with open(args.json, "w", encoding="utf-8") as fh:
        json.dump(out, fh, indent=1)
    print("wrote %s" % args.json)
    return 0


if __name__ == "__main__":
    sys.exit(main())
