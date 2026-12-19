"""Summarize a probe run by evidence grade.

Grades recorded by probe_literature.py:
    S  the full queried phrase occurs in the title
    O  the phrase occurs only in the abstract
    G  only a genus word occurs in the title
    N  PubMed discarded the phrase (query widened), count set to 0

Usage: python summarize_probe.py probe_photo20_final.tsv
"""

import csv
import sys
from collections import defaultdict


def main(path: str) -> None:
    rows = list(csv.DictReader(open(path, encoding="utf-8"), delimiter="\t"))
    sp = defaultdict(lambda: {"S": set(), "O": set(), "G": set(), "OA": set(), "N": 0})
    for r in rows:
        k = r["ictv_name"]
        kind = r["kind"]
        key = (r["doi"] or r["pmcid"] or r["pmid"] or r["title"])[:80].strip()
        if kind in ("S", "O", "G") and key:
            sp[k][kind].add(key)
        if kind == "N":
            sp[k]["N"] += 1
        if r["source"] == "pmc" and kind in ("S", "O", "G") and key:
            sp[k]["OA"].add(key)

    n = len(sp) or 1
    has_s = sum(1 for v in sp.values() if v["S"])
    only_o = sum(1 for v in sp.values() if v["O"] and not v["S"])
    has_any = sum(1 for v in sp.values() if v["S"] or v["O"] or v["G"])
    has_oa = sum(1 for v in sp.values() if v["OA"])
    zero = sum(1 for v in sp.values() if not v["S"] and not v["O"] and not v["G"])

    print("species probed            : %d" % n)
    print("title carries phrase  (S) : %d (%.0f%%)" % (has_s, has_s / n * 100))
    print("abstract only         (O) : %d (%.0f%%)" % (only_o, only_o / n * 100))
    print("any hit (S/O/G)           : %d (%.0f%%)" % (has_any, has_any / n * 100))
    print("PMC open full text        : %d (%.0f%%)" % (has_oa, has_oa / n * 100))
    print("zero hits                 : %d (%.0f%%)" % (zero, zero / n * 100))
    print("mean S papers / species   : %.1f" % (sum(len(v["S"]) for v in sp.values()) / n))
    print()
    for k, v in sorted(sp.items(), key=lambda kv: -(len(kv[1]["S"]) + len(kv[1]["O"]))):
        print("  S=%2d O=%2d G=%2d OA=%2d  %s"
              % (len(v["S"]), len(v["O"]), len(v["G"]), len(v["OA"]), k[:50]))


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "probe_photo20_final.tsv")
