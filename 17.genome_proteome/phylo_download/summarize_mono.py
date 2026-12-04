#!/usr/bin/env python3
"""Summarise the monophyly report into a per-family view.

The raw report has one row per tree, and a family with several markers produces
several rows with different monophyly rates.  For "does our tree agree with
ICTV", the informative number is the *best* marker for that family (a marker
that resolves the genus better is evidence the genus is real, not that the
other markers are wrong).
"""
import collections

rows = []
with open("mono_report.tsv") as f:
    next(f)
    for line in f:
        c = line.rstrip("\n").split("\t")
        if len(c) >= 6:
            rows.append(c)

byfam = collections.defaultdict(list)
for r in rows:
    byfam[r[1]].append(r)

hdr = "{:22s} {:>5s} {:>6s}  {}".format("family", "trees", "best%", "best tree")
print("=== per family: best marker ===")
print(hdr)
print("-" * len(hdr))

best = {}
for fam in sorted(byfam):
    rs = byfam[fam]
    valid = [r for r in rs if r[2] and int(r[2]) > 0]
    if not valid:
        print("{:22s} {:5d} {:>6s}  (no testable genus)".format(fam, len(rs), "-"))
        continue
    b = max(valid, key=lambda r: float(r[4]))
    best[fam] = b
    print("{:22s} {:5d} {:6.1f}  {}".format(fam, len(rs), float(b[4]), b[0]))

print()
print("=== overall ===")
allp = [float(r[4]) for r in rows if r[2] and int(r[2]) > 0]
print("trees with testable genera: {}/{}".format(len(allp), len(rows)))
print("monophyly >= 80%: {}".format(sum(1 for p in allp if p >= 80)))
print("monophyly 60-80%: {}".format(sum(1 for p in allp if 60 <= p < 80)))
print("monophyly < 60%:  {}".format(sum(1 for p in allp if p < 60)))
print("median monophyly: {:.1f}%".format(sorted(allp)[len(allp) // 2]))

print()
print("=== testable genera per family (max across markers) ===")
for fam in sorted(byfam):
    v = [r for r in byfam[fam] if r[2] and int(r[2]) > 0]
    if v:
        print("{:22s} {}".format(fam, max(int(r[2]) for r in v)))

print()
print("=== families with <60% on their best marker ===")
for fam, b in sorted(best.items()):
    if float(b[4]) < 60:
        print("{:22s} {:.1f}%  {}  bad={}".format(fam, float(b[4]), b[0], b[6]))
