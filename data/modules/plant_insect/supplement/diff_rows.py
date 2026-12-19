# -*- coding: utf-8 -*-
"""Compare the row table produced before and after the clause-binding fix.

Identity is (Virus Name, Vector TaxID) -- DOI is deliberately left out, so a row that
only changed which paper it cites still counts as unchanged, while a row whose vector
changed shows up as one removal plus one addition.

Usage: python diff_rows.py [old.tsv] [new.tsv]
Default: supplement_rows_buggy.tsv -> supplement_rows.tsv
"""
import csv
import io
import sys
from collections import Counter

OLD = sys.argv[1] if len(sys.argv) > 1 else "supplement_rows_buggy.tsv"
NEW = sys.argv[2] if len(sys.argv) > 2 else "supplement_rows.tsv"


def load(path):
    with io.open(path, encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh, delimiter="\t"))
    idx = {}
    for r in rows:
        key = (r["Virus Name"], r["Vector TaxID"])
        idx.setdefault(key, r)
    return rows, idx


def main():
    old_rows, old = load(OLD)
    new_rows, new = load(NEW)
    gone = [k for k in old if k not in new]
    added = [k for k in new if k not in old]
    print("old rows %d (%d ids)  new rows %d (%d ids)"
          % (len(old_rows), len(old), len(new_rows), len(new)))
    print("kept %d  removed %d  added %d" % (len(set(old) & set(new)), len(gone), len(added)))

    if gone:
        print("\n-- removed rows (their vector came from a name or a denial) --")
        for k in sorted(gone):
            r = old[k]
            print("  %-45s | %-28s | %s"
                  % (k[0][:45], r["Vector"][:28], r["Virus Family"]))

    if added:
        print("\n-- added rows (found by the loosened long-range and next-clause rules) --")
        for k in sorted(added):
            r = new[k]
            print("  %-45s | %-28s | %s"
                  % (k[0][:45], r["Vector"][:28], r["Virus Family"]))

    print("\nvector family delta:")
    c_old = Counter(r["Vector Family"] for r in old_rows)
    c_new = Counter(r["Vector Family"] for r in new_rows)
    for fam in sorted(set(c_old) | set(c_new)):
        d = c_new[fam] - c_old[fam]
        if d:
            print("  %-18s %4d -> %4d  (%+d)" % (fam, c_old[fam], c_new[fam], d))


if __name__ == "__main__":
    main()
