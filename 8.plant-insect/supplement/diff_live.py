# -*- coding: utf-8 -*-
"""Compare the freshly extracted rows with what the previous (buggy) round put live.

Both sides are keyed by (virus name, vector taxid) so a renamed spelling shows up as an
add plus a remove instead of a false match.
"""
import collections
import csv
import io
import os

HERE = os.path.dirname(os.path.abspath(__file__))
LIVE = os.path.join(HERE, "..", "virus_vector_host.tsv")
BASE = LIVE + ".bak_before_supplement"
SUPP = os.path.join(HERE, "supplement_rows.tsv")


def rd(path):
    with io.open(path, encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f, delimiter="\t"))


def key(r):
    return (r["Virus Name"].lower().strip(), r["Vector TaxID"].strip())


def main():
    live, base, supp = rd(LIVE), rd(BASE), rd(SUPP)
    base_ids = {key(r) + (r["DOI for Validation Virus-Insect Relationships"].lower(),)
                for r in base}
    prev_live = [r for r in live
                 if key(r) + (r["DOI for Validation Virus-Insect Relationships"].lower(),)
                 not in base_ids]
    prev_by = collections.defaultdict(list)
    for r in prev_live:
        prev_by[key(r)].append(r)
    supp_by = collections.defaultdict(list)
    for r in supp:
        supp_by[key(r)].append(r)

    kept = sorted(set(prev_by) & set(supp_by))
    removed = sorted(set(prev_by) - set(supp_by))
    added = sorted(set(supp_by) - set(prev_by))
    print("previous supplement rows %d (%d ids)" % (len(prev_live), len(prev_by)))
    print("fresh rows            %d (%d ids)" % (len(supp), len(supp_by)))
    print("kept %d | removed %d | added %d" % (len(kept), len(removed), len(added)))

    def fam(rows):
        return collections.Counter(r["Vector Family"] or "(blank)" for r in rows)

    rem_rows = [r for k in removed for r in prev_by[k]]
    add_rows = [r for k in added for r in supp_by[k]]
    print("\nvector family changes (removed -> added):")
    fr, fa = fam(rem_rows), fam(add_rows)
    for f in sorted(set(fr) | set(fa), key=lambda x: -(fr[x] + fa[x]))[:14]:
        if fr[f] or fa[f]:
            print("  %-22s -%-4d +%-4d" % (f, fr[f], fa[f]))

    print("\nremoved viruses (%d), first 25:" % len({k[0] for k in removed}))
    for k in removed[:25]:
        r = prev_by[k][0]
        print("  %-46s %-22s %s" % (r["Virus Name"][:46], r["Vector"][:22],
                                    r["DOI for Validation Virus-Insect Relationships"][:40]))
    print("\nadded viruses (%d), first 25:" % len({k[0] for k in added}))
    for k in added[:25]:
        r = supp_by[k][0]
        print("  %-46s %-22s %s" % (r["Virus Name"][:46], r["Vector"][:22],
                                    r["DOI for Validation Virus-Insect Relationships"][:40]))


if __name__ == "__main__":
    main()
