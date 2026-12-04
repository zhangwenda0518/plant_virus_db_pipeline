#!/usr/bin/env python3
"""Per-family tree-building plan for plant-virus phylogenetics.

Encodes the decisions made from the measured data, so the pipeline is data
driven instead of hand-run per family:

  * `mode=full`     whole-genome / whole-segment alignment (nt)
  * `mode=marker`   one alignment per marker gene (aa by default)
  * `mode=both`     build both and let the comparison decide

Segment handling: a family whose accessions carry more than one distinct
`Segment_Name` value cannot be aligned as one matrix.  Such families get one
job per segment; mono families get a single job.

The defaults below are deliberately conservative and each one is justified by
a measurement in docs/phylo/README.md (M9/M11) or by the per-family stats in
work/family_plan.tsv.  Override per family with --override.

    python3 plan_trees.py --stats stats.tsv --out plan.tsv
    python3 plan_trees.py --stats stats.tsv --explain Geminiviridae
"""
import argparse
import collections
import csv
import os

# Families where the ICTV reference tree aligns whole genome/component, so a
# full-length tree is directly comparable and is the primary product.
FULL_LENGTH_PRIMARY = {
    "Geminiviridae",     # DNA-A / DNA-B whole component (ICTV Fig3 uses full length)
    "Nanoviridae",       # each of 6+ components is ~1 kb, full length is the norm
    "Tolecusatellitidae",  # satellite DNA, no conserved coding gene
}

# Families where full length is acceptable but a marker gene is the better
# cross-genus signal.  Both are built; marker is primary.
BOTH_BUT_MARKER_PRIMARY = {
    "Potyviridae",       # polyprotein ~96% of genome: full length ~= marker anyway
    "Partitiviridae",    # segments 0.8-2.4 kb
    "Bromoviridae",      # segments 1.8-3.6 kb
    "Tombusviridae",
    "Tymoviridae",
    "Alphaflexiviridae",
    "Betaflexiviridae",
    "Endornaviridae",
    "Pospiviroidae",
    "Avsunviroidae",
    "Alphasatellitidae",
}

# Marker gene per family, ordered by preference.  Chosen from the ICTV
# reference alignments (work/ictv_align_survey.md) and standard practice:
# RdRp for RNA viruses, RT/RNaseH for caulimovirids, L for rhabdovirids.
MARKER_PREFERENCE = {
    "Rhabdoviridae":      ["L", "N", "P", "G"],
    "Phenuiviridae":      ["RdRp", "L", "N"],
    "Sedoreoviridae":     ["RdRp"],
    "Spinareoviridae":    ["RdRp"],
    "Secoviridae":        ["Pro-Pol", "RdRp", "CP"],
    "Fimoviridae":        ["RdRp", "L"],
    "Caulimoviridae":     ["RT", "Pro-Pol"],
    "Potyviridae":        ["Pro-Pol", "CP"],
    "Solemoviridae":      ["RdRp", "CP"],
    "Botourmiaviridae":   ["RdRp"],
    "Betaflexiviridae":   ["RdRp", "CP"],
    "Alphaflexiviridae":  ["RdRp", "CP"],
    "Closteroviridae":    ["RdRp", "CP"],
    "Tombusviridae":      ["RdRp", "CP"],
    "Tymoviridae":        ["RdRp", "CP"],
    "Virgaviridae":       ["RdRp", "CP"],
    "Tospoviridae":       ["RdRp", "L"],
    "Partitiviridae":     ["RdRp", "CP"],
    "Bromoviridae":       ["RdRp", "CP"],
    "Nanoviridae":        ["CP", "RdRp"],
    "Geminiviridae":      ["CP", "RdRp"],
    "Tolecusatellitidae": [],
}

DEFAULT_MARKER = ["RdRp", "CP"]

# Below this many sequences a family tree is reported but flagged as
# underpowered rather than presented as a phylogenetic result.
MIN_SEQS_TREE = 4
MIN_SEQS_USEFUL = 10


def load_stats(path):
    out = {}
    with open(path, encoding="utf-8") as f:
        for r in csv.DictReader(f, delimiter="\t"):
            out[r["family"]] = r
    return out


def plan_family(fam, st):
    n = int(st.get("n_present") or 0)
    nseg = int(st.get("n_segments") or 0)
    segments = [s for s in (st.get("segments") or "").split(";") if s]

    if fam in FULL_LENGTH_PRIMARY:
        mode = "full"
    elif fam in BOTH_BUT_MARKER_PRIMARY:
        mode = "both"
    else:
        mode = "marker"

    markers = MARKER_PREFERENCE.get(fam, DEFAULT_MARKER)
    if mode == "full":
        markers = []

    if n == 0:
        return [dict(family=fam, mode="skip", marker="", segment="",
                     n=n, status="no_sequence",
                     note="VMR has no plant-host accession for this family")]
    if n < MIN_SEQS_TREE:
        return [dict(family=fam, mode="skip", marker="", segment="",
                     n=n, status="too_few",
                     note=f"only {n} sequence(s); tree would be uninformative")]

    status = "ok" if n >= MIN_SEQS_USEFUL else "underpowered"

    jobs = []
    # Only split by segment when the labels actually cover most of the family.
    # Partial coverage would either drop most sequences or put different
    # molecules in one alignment, and both are worse than a single flagged tree.
    labelled = int(st.get("n_labelled") or 0)
    denom = int(st.get("n_build") or 0) or n
    coverage = (labelled / denom) if denom else 0.0
    if nseg > 1 and segments and coverage >= 0.5:
        for seg in segments:
            # Nanoviridae carries 6+ components, but only DNA-R (Rep) and
            # DNA-S (CP) are shared by every member and are the standard
            # phylogenetic markers; the rest are auxiliary and often absent.
            if fam == "Nanoviridae" and seg not in ("DNA-R", "DNA-S"):
                continue
            jobs.append(dict(family=fam, mode=mode,
                             marker=",".join(markers), segment=seg,
                             n=n, status=status,
                             note=f"segmented: {coverage:.0%} labelled, "
                                  f"one tree per segment"))
    else:
        note = ""
        if nseg > 1:
            note = (f"segmented family but only {coverage:.0%} of accessions "
                    f"have a segment label; built as one tree, treat with care")
        jobs.append(dict(family=fam, mode=mode, marker=",".join(markers),
                         segment="", n=n, status=status, note=note))
    return jobs


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--stats", required=True,
                    help="per-family stats tsv from family_stats.py")
    ap.add_argument("--out", default="plan.tsv")
    ap.add_argument("--explain", default=None)
    ap.add_argument("--override", default=None,
                    help="json: {family: {mode, marker}}")
    args = ap.parse_args()

    stats = load_stats(args.stats)
    overrides = {}
    if args.override:
        import json
        overrides = json.load(open(args.override))

    jobs = []
    for fam in sorted(stats):
        st = dict(stats[fam])
        if fam in overrides:
            st.update(overrides[fam])
        jobs.extend(plan_family(fam, st))

    with open(args.out, "w", encoding="utf-8") as f:
        cols = ["family", "mode", "marker", "segment", "n", "status", "note"]
        f.write("\t".join(cols) + "\n")
        for j in jobs:
            f.write("\t".join(str(j.get(c, "")) for c in cols) + "\n")

    by_mode = collections.Counter(j["mode"] for j in jobs)
    by_status = collections.Counter(j["status"] for j in jobs)
    print(f"jobs: {len(jobs)}  families: {len(stats)}")
    print("by mode:  " + ", ".join(f"{k}={v}" for k, v in by_mode.most_common()))
    print("by status:" + ", ".join(f"{k}={v}" for k, v in by_status.most_common()))
    print(f"wrote {args.out}")

    if args.explain:
        for j in jobs:
            if j["family"] == args.explain:
                print("  ", j)


if __name__ == "__main__":
    main()
