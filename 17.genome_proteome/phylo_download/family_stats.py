#!/usr/bin/env python3
"""Build the per-family stats table that plan_trees.py consumes.

Two sources, joined on accession:
  * ICTV VMR (vmr.tsv)            -> host-filtered accession set, species, genus
  * segment map (segmap.tsv)      -> normalised Segment_Name per accession

Host filtering mirrors docs/phylo/build_taxonomy.py: VMR `Host source` must be
one of the plant values, and the family blacklist (fungal/insect/phage/oomycete/
environmental-CRESS) is applied.  Keeping this in one place means the tree
pipeline and the website taxonomy page agree on what "plant virus" means.

    python3 family_stats.py --vmr ../vmr.tsv --segmap segmap.tsv --out stats.tsv
"""
import argparse
import collections
import csv
import os

PLANT_HOST_SOURCES = {
    "plants", "plants (S)", "invertebrates, plants",
    "plants, phytobiome (S)", "phytobiome (S)",
}

FUNGAL_FAMILIES = {
    "Chrysoviridae", "Oomyviridae", "Hypoviridae", "Mitoviridae",
    "Mymonaviridae", "Gammaflexiviridae", "Deltaflexiviridae",
    "Spiciviridae", "Botryosphaeriviridae", "Fusariviridae",
    "Hadakaviridae", "Yadokariviridae", "Polymycoviridae",
    "Megabirnaviridae", "Quadriviridae", "Barnaviridae",
}
INSECT_FAMILIES = {
    "Dicistroviridae", "Iflaviridae", "Baculoviridae", "Polydnaviridae",
    "Nimaviridae", "Tetraviridae", "Nodaviridae", "Mesoniviridae",
    "Xinmoviridae", "Bidnaviridae", "Hytrosaviridae", "Parvoviridae",
    "Artoviridae",
}
PHAGE_FAMILIES = {
    "Fiersviridae", "Microviridae", "Steitzviridae", "Duinviridae",
    "Straboviridae", "Autographiviridae", "Herelleviridae",
    "Peduoviridae", "Zierdtviridae",
}
OOMYCETE_FAMILIES = {"Oomyviridae", "Discoviridae"}
ENVIRONMENTAL_FAMILIES = {
    "Circoviridae", "Genomoviridae", "Kanorauviridae", "Ouroboviridae",
    "Draupnirviridae", "Smacoviridae",
}
TRUE_PLANT_CRESS = {"Geminiviridae", "Nanoviridae"}
BLACKLIST = (FUNGAL_FAMILIES | INSECT_FAMILIES | PHAGE_FAMILIES
             | OOMYCETE_FAMILIES
             | (ENVIRONMENTAL_FAMILIES - TRUE_PLANT_CRESS))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--vmr", default="../vmr.tsv")
    ap.add_argument("--segmap", default="segmap.tsv")
    ap.add_argument("--processed", default="../processed_accessions_b.tsv")
    ap.add_argument("--seginferred", default="seg_inferred.tsv",
                    help="from infer_segment.py; covers every downloaded accession")
    ap.add_argument("--out", default="stats.tsv")
    args = ap.parse_args()

    seg = {}
    with open(args.segmap, encoding="utf-8") as f:
        next(f, None)
        for line in f:
            c = line.rstrip("\n").split("\t")
            if len(c) >= 2:
                key, val = c[0].strip().split(".")[0], c[1].strip()
                # same accession can appear more than once; a real label wins
                if val or key not in seg:
                    seg[key] = val

    # Segment labels are recorded per isolate, so an accession whose own row is
    # blank often shares a species with a labelled one.  Backfill by species
    # only when that species has exactly one distinct label — otherwise the
    # family is genuinely mixed and guessing would be wrong.
    sp_labels = collections.defaultdict(set)
    acc_sp = {}
    with open(args.vmr, encoding="utf-8", errors="replace") as f:
        for r in csv.DictReader(f, delimiter="\t"):
            sp = (r.get("Species") or "").strip()
            if not sp:
                continue
            for a in (r.get("Virus GENBANK accession") or "").replace(";", ",").split(","):
                a = a.strip().split(".")[0]
                if not a:
                    continue
                acc_sp[a] = sp
                lab = seg.get(a, "")
                if lab:
                    sp_labels[sp].add(lab)
    backfilled = 0
    for a, sp in acc_sp.items():
        if seg.get(a):
            continue
        labs = sp_labels.get(sp)
        if labs and len(labs) == 1:
            seg[a] = next(iter(labs))
            backfilled += 1
    print(f"segmap: {len(seg)} labelled accessions "
          f"({backfilled} backfilled from species)", flush=True)

    # VMR lists only ICTV exemplar/representative isolates; the NCBI-level
    # accession set in processed_accessions_b.tsv is much larger (e.g.
    # Geminiviridae 975 vs 133).  Segment labels must come from that wider
    # table or most sequences stay unlabelled.
    proc_seg = {}
    if args.processed and os.path.exists(args.processed):
        with open(args.processed, encoding="utf-8", errors="replace") as f:
            for r in csv.DictReader(f, delimiter="\t"):
                a = (r.get("Accession") or "").strip().split(".")[0]
                s = (r.get("Segment_Name") or "").strip()
                if a and s:
                    proc_seg[a] = s
        print(f"processed: {len(proc_seg)} accessions with a segment label",
              flush=True)

    # CDS-content inference covers every downloaded accession, including the
    # many that ICTV never labelled.  It takes precedence over the tables above
    # because it is derived from the record actually being aligned.
    inf_seg = {}
    inf_fam = collections.Counter()
    inf_seg_fam = collections.defaultdict(collections.Counter)
    if args.seginferred and os.path.exists(args.seginferred):
        with open(args.seginferred, encoding="utf-8") as f:
            for r in csv.DictReader(f, delimiter="\t"):
                acc = r["accession"].strip().split(".")[0]
                fam = r["family"].strip()
                inf_fam[fam] += 1
                s = (r.get("segment") or "").strip()
                if s and s != "unassigned":
                    inf_seg[acc] = s
                    inf_seg_fam[fam][s] += 1
        print(f"inferred: {len(inf_seg)} accessions with a segment label "
              f"across {len(inf_fam)} families", flush=True)

    rec = collections.defaultdict(
        lambda: {"acc": set(), "seg": collections.Counter(),
                 "sp": set(), "gen": set(), "genome": collections.Counter()})

    with open(args.vmr, encoding="utf-8", errors="replace") as f:
        for r in csv.DictReader(f, delimiter="\t"):
            if (r.get("Host source") or "").strip() not in PLANT_HOST_SOURCES:
                continue
            fam = (r.get("Family") or "").strip()
            if not fam or fam in BLACKLIST:
                continue
            d = rec[fam]
            for a in (r.get("Virus GENBANK accession") or "").replace(";", ",").split(","):
                a = a.strip().split(".")[0]
                if a:
                    d["acc"].add(a)
            s = (r.get("Species") or "").strip()
            if s:
                d["sp"].add(s)
            g = (r.get("Genus") or "").strip()
            if g:
                d["gen"].add(g)
            gm = (r.get("Genome") or "").strip()
            if gm:
                d["genome"][gm] += 1

    with open(args.out, "w", encoding="utf-8") as out:
        out.write("family\tn_present\tn_species\tn_genera\tn_segments\t"
                  "segments\tn_build\tn_labelled\tgenome_types\n")
        for fam in sorted(rec):
            d = rec[fam]
            # Coverage must be measured against the accessions we actually
            # downloaded, not the VMR exemplar list: the two barely overlap
            # for large families (Geminiviridae 973 VMR vs 965 downloaded,
            # only ~120 shared), so a VMR-based denominator would report
            # near-zero coverage for a family that is in fact 97% labelled.
            segs = collections.Counter(inf_seg_fam.get(fam, {}))
            if not segs:
                for a in d["acc"]:
                    s = proc_seg.get(a) or seg.get(a)
                    if s:
                        segs[s] += 1
            seg_names = [k for k, _ in segs.most_common()]
            n_build = inf_fam.get(fam, 0) or len(d["acc"])
            out.write(f"{fam}\t{len(d['acc'])}\t{len(d['sp'])}\t{len(d['gen'])}\t"
                      f"{len(seg_names)}\t{';'.join(seg_names)}\t"
                      f"{n_build}\t{sum(segs.values())}\t"
                      f"{';'.join(k for k, _ in d['genome'].most_common(3))}\n")

    print(f"wrote {args.out}: {len(rec)} families")


if __name__ == "__main__":
    main()
