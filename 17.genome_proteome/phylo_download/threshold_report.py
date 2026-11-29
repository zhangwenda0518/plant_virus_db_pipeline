#!/usr/bin/env python3
"""Apply MMPV's identity thresholds to the intra/inter genus pairs.

MMPV (integrate_rescue_evidence.py) calls a hit:
  * known  at aa_pident >= 85 and aa_qcov >= 85
  * novel-but-related at aa_pident >= 40 and aa_qcov >= 50

Used here as a sanity check on genus delimitation:
  * a well-delimited genus should have many intra pairs above 85/85
  * essentially no inter-genus pair should reach 85/85
  * if many inter-genus pairs clear 40/50, the genera are not separable
"""
import csv

rows = []
with open("sim/thresholds.tsv", encoding="utf-8") as f:
    for r in csv.DictReader(f, delimiter="\t"):
        for k in ("intra_known", "intra_total", "inter_known", "inter_total",
                  "intra_novel", "inter_novel"):
            r[k] = int(r[k])
        rows.append(r)


def name(r):
    return r["family"] + "." + r["marker"]


def pct(a, b):
    return 100.0 * a / b if b else 0.0


print("=== intra-genus pairs reaching MMPV 85/85 (known-species band) ===")
print("{:42s} {:>16s} {:>7s}".format("marker", "known/total", "rate"))
ranked = sorted(rows, key=lambda r: -pct(r["intra_known"], r["intra_total"]))
for r in ranked[:15]:
    if not r["intra_total"]:
        continue
    print("{:42s} {:>16s} {:6.1f}%".format(
        name(r), str(r["intra_known"]) + "/" + str(r["intra_total"]),
        pct(r["intra_known"], r["intra_total"])))

print()
print("=== inter-genus pairs reaching 85/85 (should be ~none) ===")
bad = [r for r in rows if r["inter_known"] > 0]
print("markers with any inter-genus 85/85 hit: {}".format(len(bad)))
for r in sorted(bad, key=lambda x: -x["inter_known"])[:10]:
    print("  {:42s} {}/{}".format(name(r), r["inter_known"], r["inter_total"]))

print()
print("=== inter-genus pairs reaching MMPV 40/50 (novel-virus floor) ===")
hi = [(r, pct(r["inter_novel"], r["inter_total"]))
      for r in rows if r["inter_total"]]
hi.sort(key=lambda x: -x[1])
for r, rate in hi[:12]:
    print("  {:42s} {}/{} = {:.1f}%".format(
        name(r), r["inter_novel"], r["inter_total"], rate))

print()
print("=== aggregate ===")
ti = sum(r["intra_total"] for r in rows)
tk = sum(r["intra_known"] for r in rows)
ei = sum(r["inter_total"] for r in rows)
ek = sum(r["inter_known"] for r in rows)
en = sum(r["inter_novel"] for r in rows)
print("intra pairs: {}  >=85/85: {} ({:.2f}%)".format(ti, tk, pct(tk, ti)))
print("inter pairs: {}  >=85/85: {} ({:.2f}%)".format(ei, ek, pct(ek, ei)))
print("inter pairs: {}  >=40/50: {} ({:.1f}%)".format(ei, en, pct(en, ei)))
