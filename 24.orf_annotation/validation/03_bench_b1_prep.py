#!/usr/bin/env python3
"""03_bench_b1_prep.py - build the BENCHMARK B1 query panel.

Takes 500 random CDS that already carry a GenBank product (hyp=0) AND a
non-empty canonical_function - those canonical labels are the gold labels, and
they are independent of any similarity search we run, because they come from the
GenBank annotation.

Columns written to b1_ids.tsv:  protein_id, accession, family, verbatim,
canonical, canonical_norm, in_42fam
The list of protein_ids is also written to b1_ids.txt for server-side subsetting
of pv_all_cds.faa.

Sampling is deterministic (seeded), stratified by family proportionally, so a
rerun reproduces the same panel.
"""

import csv
import json
import os
import random
import sys
from collections import defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, "..", ".."))
ANNOT = os.path.join(REPO, "analysis", "protein_annotation", "cds_annot.tsv")

N = 500
SEED = 20261031


def norm(s):
    """Lowercase, drop punctuation and generic modifiers used in product names."""
    s = s.lower()
    for ch in "()[]{};,:/\\|\"'`":
        s = s.replace(ch, " ")
    toks = [t for t in s.split() if t]
    drop = {"protein", "putative", "partial", "hypothetical", "unnamed",
            "unknown", "orf", "the", "a", "an", "of", "and", "probable"}
    return " ".join(t for t in toks if t not in drop)


def main():
    rnd = random.Random(SEED)
    rows = []
    with open(ANNOT, encoding="utf-8", errors="replace", newline="") as fh:
        for r in csv.DictReader(fh, delimiter="\t"):
            if r["evidence_tier"] != "verbatim_named":
                # cds_annot has no hyp column; verbatim_named == GenBank-named (hyp=0)
                continue
            if not r["canonical_function"].strip():
                continue
            if r["function_source"] != "verbatim":
                # keep gold independent of the transfer cascade we are testing
                continue
            pid = r["protein_id"].strip()
            if not pid:
                continue
            rows.append(r)

    # proportional stratified sample by family ('' kept as its own stratum)
    strat = defaultdict(list)
    for r in rows:
        strat[r["family"].strip()].append(r)
    total = len(rows)
    picked = []
    for fam, items in sorted(strat.items()):
        k = max(1, round(N * len(items) / total))
        rnd.shuffle(items)
        picked.extend(items[:k])
    # trim / top up to exactly N
    rnd.shuffle(picked)
    if len(picked) > N:
        picked = picked[:N]
    elif len(picked) < N:
        chosen = {id(x) for x in picked}
        rest = [r for r in rows if id(r) not in chosen]
        rnd.shuffle(rest)
        picked.extend(rest[: N - len(picked)])

    picked.sort(key=lambda r: (r["family"], r["protein_id"]))
    out = os.path.join(HERE, "b1_ids.tsv")
    cols = ["protein_id", "accession", "family", "verbatim", "canonical",
            "canonical_norm", "in_42fam"]
    with open(out, "w", encoding="utf-8", newline="") as fh:
        fh.write("\t".join(cols) + "\n")
        for r in picked:
            fh.write("\t".join([r["protein_id"], r["accession"], r["family"],
                                r["verbatim_function"], r["canonical_function"],
                                norm(r["canonical_function"]), r["in_42fam"]]) + "\n")
    with open(os.path.join(HERE, "b1_ids.txt"), "w", encoding="ascii", newline="") as fh:
        for r in picked:
            fh.write(r["protein_id"] + "\n")

    fam_counts = defaultdict(int)
    for r in picked:
        fam_counts[r["family"]] += 1
    meta = {"n": len(picked), "seed": SEED, "pool": total,
            "pool_families": len(strat),
            "sampled_families": len(fam_counts),
            "family_counts": dict(sorted(fam_counts.items(), key=lambda kv: -kv[1])),
            "distinct_canonical": len({r["canonical_function"] for r in picked})}
    with open(os.path.join(HERE, "b1_ids.json"), "w", encoding="utf-8") as fh:
        json.dump(meta, fh, indent=1)
    print("[B1] sampled %d of %d eligible CDS, %d families, %d distinct canonicals"
          % (len(picked), total, len(fam_counts), meta["distinct_canonical"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
