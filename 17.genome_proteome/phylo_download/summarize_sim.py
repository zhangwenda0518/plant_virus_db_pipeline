#!/usr/bin/env python3
"""Summarise protein_similarity.py output.

The question this answers: **is a genus a clean protein cluster, independent of
any tree?**  For each marker we compare the median identity of intra-genus pairs
against inter-genus pairs.  A large positive gap means the ICTV genus boundary
is visible at the protein level; a small or negative gap means the genera
overlap and the boundary is not recoverable from that protein alone.
"""
import csv
import statistics

rows = []
with open("sim/summary.tsv", encoding="utf-8") as f:
    for r in csv.DictReader(f, delimiter="\t"):
        for k in ("intra_med", "inter_med", "gap", "intra_q1", "intra_q3",
                  "inter_q1", "inter_q3"):
            try:
                r[k] = float(r[k])
            except (ValueError, TypeError):
                r[k] = float("nan")
        rows.append(r)

both = [r for r in rows
        if r["intra_med"] == r["intra_med"] and r["inter_med"] == r["inter_med"]]
print("markers with both intra and inter hits: {}/{}".format(len(both), len(rows)))
print()

hdr = "{:44s} {:>4s} {:>7s} {:>7s} {:>6s}".format("marker", "n", "intra", "inter", "gap")
print("=== intra vs inter median identity, largest gap ===")
print(hdr)
print("-" * len(hdr))
for r in sorted(both, key=lambda x: -x["gap"])[:20]:
    print("{:44s} {:4d} {:7.1f} {:7.1f} {:6.1f}".format(
        r["family"] + "." + r["marker"], int(r["n_seq"]),
        r["intra_med"], r["inter_med"], r["gap"]))

print()
print("=== smallest gap (genera overlap at protein level) ===")
for r in sorted(both, key=lambda x: x["gap"])[:12]:
    print("{:44s} intra={:5.1f} inter={:5.1f} gap={:5.1f}".format(
        r["family"] + "." + r["marker"], r["intra_med"], r["inter_med"], r["gap"]))

print()
g = [r["gap"] for r in both]
print("median gap: {:.1f} percentage points".format(statistics.median(g)))
print("markers with gap < 0 (inter looks more similar than intra): {}".format(
    sum(1 for x in g if x < 0)))

print()
print("=== intra-genus identity by marker type ===")
kind = {}
for r in rows:
    m = r["marker"].upper()
    if "RDRP" in m or m in ("L", "PRO-POL", "RT"):
        k = "replicase"
    elif m in ("CP", "N", "G", "M", "MP"):
        k = "structural"
    else:
        k = "other"
    kind.setdefault(k, []).append(r["intra_med"])
for k in ("replicase", "structural", "other"):
    v = [x for x in kind.get(k, []) if x == x]
    if v:
        print("{:12s} n={:3d} median intra={:.1f}  range {:.1f}-{:.1f}".format(
            k, len(v), statistics.median(v), min(v), max(v)))
