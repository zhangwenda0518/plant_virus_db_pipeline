#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""12_confidence_diff.py -- audit the E-fix confidence calibration.

Compares ``cds_annot.tsv.preE`` (state before the fix pass) with the current
``cds_annot.tsv`` and answers three questions:

  1. did any *label* change (the fix must only touch confidence)?
  2. how did the tier/source confidence distribution move?
  3. did coverage, conflicts or synonym counts move?

Reads ``run_stats.json.preE`` / ``run_stats.json`` for the hypothesis-level
coverage numbers (they need the hyp flag, which cds_annot.tsv does not carry)
and recomputes the source x confidence cross-tab from the two tables.

Usage:  python -I 12_confidence_diff.py [--dir ../../analysis/protein_annotation]
Writes: confidence_diff.json and confidence_changed.tsv next to this script.
"""

import argparse
import collections
import csv
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))


def read_tsv(path):
    with open(path, encoding="utf-8", errors="replace", newline="") as fh:
        return list(csv.DictReader(fh, delimiter="\t"))


def cross(rows):
    tab = collections.defaultdict(collections.Counter)
    for r in rows:
        tab[r["function_source"] or "none"][r["function_confidence"] or "none"] += 1
    return {k: dict(v) for k, v in tab.items()}


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", default=os.path.join(
        HERE, "..", "..", "analysis", "protein_annotation"))
    args = ap.parse_args(argv)
    d = os.path.abspath(args.dir)

    pre = read_tsv(os.path.join(d, "cds_annot.tsv.preE"))
    post = read_tsv(os.path.join(d, "cds_annot.tsv"))
    pre_by = {r["key"]: r for r in pre}
    post_by = {r["key"]: r for r in post}

    label_changed = []
    conf_changed = []
    for k, a in pre_by.items():
        b = post_by.get(k)
        if b is None:
            continue
        if a["canonical_function"] != b["canonical_function"]:
            label_changed.append((k, a["canonical_function"], b["canonical_function"]))
        if a["function_confidence"] != b["function_confidence"]:
            conf_changed.append((k, a["function_source"], a["function_confidence"],
                                 b["function_confidence"]))

    out = {
        "rows_pre": len(pre), "rows_post": len(post),
        "keys_only_pre": len(set(pre_by) - set(post_by)),
        "keys_only_post": len(set(post_by) - set(pre_by)),
        "label_changes": len(label_changed),
        "confidence_changes": len(conf_changed),
        "confidence_by_source_pre": cross(pre),
        "confidence_by_source_post": cross(post),
        "confidence_total_pre": dict(collections.Counter(
            r["function_confidence"] or "none" for r in pre)),
        "confidence_total_post": dict(collections.Counter(
            r["function_confidence"] or "none" for r in post)),
        "moves": dict(collections.Counter(
            "%s->%s" % (a[2], a[3]) for a in conf_changed)),
        "moves_by_source": dict(collections.Counter(
            "%s:%s->%s" % (a[1], a[2], a[3]) for a in conf_changed)),
    }

    # coverage / conflict metrics (hypothesis flag lives in the stats files)
    sp = os.path.join(d, "run_stats.json.preE")
    sq = os.path.join(d, "run_stats.json")
    if os.path.exists(sp) and os.path.exists(sq):
        a, b = json.load(open(sp, encoding="utf-8")), json.load(open(sq, encoding="utf-8"))
        keys = ["cds_total", "hyp_total", "cds_in_42fam", "hyp_in_42fam",
                "with_canonical", "with_canonical_pct",
                "with_canonical_42fam", "with_canonical_42fam_pct",
                "hyp_with_canonical", "hyp_with_canonical_pct",
                "hyp_with_canonical_42fam", "hyp_with_canonical_42fam_pct",
                "hyp_solid_nonprediction", "hyp_solid_nonprediction_pct",
                "hyp_solid_42fam", "hyp_solid_42fam_pct",
                "pre_existing_solved_hyp", "post_canonical_solid_hyp",
                "unique_canonical_functions", "conflicts", "synonym_pairs",
                "families_multi"]
        out["stats"] = {k: {"preE": a.get(k), "postE": b.get(k)} for k in keys}

    with open(os.path.join(HERE, "confidence_diff.json"), "w", encoding="utf-8") as fh:
        json.dump(out, fh, indent=1)
    with open(os.path.join(HERE, "confidence_changed.tsv"), "w",
              encoding="utf-8", newline="") as fh:
        fh.write("key\tsource\tfrom\tto\n")
        for row in conf_changed:
            fh.write("\t".join(row) + "\n")

    print("rows %d -> %d (keys only in preE: %d, only in postE: %d)"
          % (out["rows_pre"], out["rows_post"], out["keys_only_pre"],
             out["keys_only_post"]))
    print("label changes: %d   confidence changes: %d"
          % (out["label_changes"], out["confidence_changes"]))
    print("confidence total preE : %s" % out["confidence_total_pre"])
    print("confidence total postE: %s" % out["confidence_total_post"])
    print("moves: %s" % out["moves"])
    print("\n%-20s %-28s %-28s" % ("source", "preE (high/med/low/none)", "postE"))
    for src in sorted(set(out["confidence_by_source_pre"]) |
                      set(out["confidence_by_source_post"])):
        a = out["confidence_by_source_pre"].get(src, {})
        b = out["confidence_by_source_post"].get(src, {})
        fmt = lambda t: "h=%d m=%d l=%d n=%d" % (
            t.get("high", 0), t.get("medium", 0), t.get("low", 0), t.get("none", 0))
        print("%-20s %-28s %-28s" % (src, fmt(a), fmt(b)))
    if "stats" in out:
        print("\ncoverage / conflict counters (preE -> postE):")
        for k, v in out["stats"].items():
            flag = "" if v["preE"] == v["postE"] else "   <-- changed"
            print("  %-34s %-12s %-12s%s" % (k, v["preE"], v["postE"], flag))
    print("\nwrote confidence_diff.json / confidence_changed.tsv")
    return 0


if __name__ == "__main__":
    sys.exit(main())
