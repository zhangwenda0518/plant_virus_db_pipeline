#!/usr/bin/env python3
"""Classify CDS products into standard phylogenetic marker categories.

Reads <Family>.cds.tsv produced by extract_cds.py and writes
<Family>.markers.tsv with an extra `marker` column, plus one FASTA per
(family, marker) under <out>/<Family>/<marker>.faa|fna.

Marker categories are deliberately coarse and synonym-driven, because GenBank
/product strings are free text ("RNA-dependent RNA polymerase",
"replicase", "RdRp", "polymerase, partial", ...).  A product that matches
nothing is kept as `other` — never silently dropped, so coverage can be audited.

Priority when one CDS matches several patterns (e.g. "RNA-dependent RNA
polymerase" also contains "polymerase"): the first rule that hits wins, and the
rules are ordered most-specific-first.
"""
import argparse
import collections
import os
import re

# Bare gene symbols are extremely common in Rhabdoviridae/Phenuiviridae
# records ("L", "N", "P", "M", "G").  They are the *most* specific thing in the
# header, so they are matched exactly (whole field), not by regex: a regex like
# \bL\b would also fire on "N-terminal" and quietly mislabel proteins.
SYMBOL_MARKERS = {"L", "N", "P", "M", "G"}

# (marker, regex).  Order matters: first match wins.  Description rules only;
# exact symbols are handled before these.
RULES = [
    ("RdRp",       r"rna[- ]dependent rna polymerase|rdrp|replicase|"
                   r"rna polymerase|polymerase|"
                   r"\bac1\b|\brep\b|replication[- ]associated|"
                   r"replication associated|replication initiator"),
    ("RT",         r"reverse transcriptase|rt/rnase|ribonuclease h|"
                   r"\borf3\b|\borf3 protein"),
    ("Pro-Pol",    r"pro[- ]?pol|polyprotein|protease[- ]polymerase|"
                   r"protease|peptidase"),
    ("Helicase",   r"helicase|nTPase|nucleoside triphosphate"),
    # N before CP: "nucleocapsid protein" contains "capsid" and would otherwise
    # be classified as a coat protein.
    ("N",          r"nucleocapsid|nucleoprotein"),
    ("CP",         r"coat protein|^cp$|\bcp\b|capsid|"
                   r"\bav1\b|\bcpm\b|major coat|minor coat|"
                   r"\borf4\b|\borf4 protein"),
    ("MP",         r"movement protein|^mp$|\bmp\b|cell[- ]to[- ]cell|"
                   r"\bbv1\b|\bbc1\b|nuclear shuttle"),
    ("TGB",        r"triple gene block|tgb"),
    ("NSs/NSm",    r"non[- ]structural|nss|nsm|\bns[0-9]"),
    # "l protein" must be a standalone phrase: without the boundary it matches
    # inside "hypothetical protein", which silently pulled 23 hypothetical ORFs
    # into the rhabdovirus L tree and made every one of them look like L.
    ("L",          r"large protein|\bl protein\b|\bL-protein\b"),
    ("P",          r"phosphoprotein"),
    ("M",          r"matrix protein"),
    ("G",          r"glycoprotein"),
    ("VpG",        r"vp[gG]|genome[- ]linked protein"),
    ("ViralP",     r"viral protein|^vp[0-9]"),
    ("Avirulence", r"avirulence"),
    ("Satellite",  r"satellite"),
    ("HSP70",      r"heat shock protein 70|hsp70|hsp 70"),
]


def classify(product, gene):
    # An exact bare symbol in either field wins: in rhabdovirus/ phenuivirus
    # records "L" or "N" *is* the gene name, and no description rule can beat
    # that precision.
    for field in (product, gene):
        sym = (field or "").strip().upper()
        if sym in SYMBOL_MARKERS:
            return sym

    text = f"{product or ''} {gene or ''}".lower()
    if not text.strip():
        return "other"
    for name, pat in RULES:
        if re.search(pat, text, re.I):
            return name
    return "other"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--cds", default="cds")
    ap.add_argument("--out", default="markers")
    ap.add_argument("--families", nargs="*", default=None)
    ap.add_argument("--min-aa", type=int, default=80,
                    help="drop marker proteins shorter than this")
    args = ap.parse_args()

    os.makedirs(args.out, exist_ok=True)
    tsvs = sorted(f for f in os.listdir(args.cds) if f.endswith(".cds.tsv"))
    if args.families:
        want = set(args.families)
        tsvs = [f for f in tsvs if f.split(".")[0] in want]

    summary = []
    for tsv in tsvs:
        fam = tsv.split(".")[0]
        faa_path = os.path.join(args.cds, f"{fam}.cds.faa")
        fna_path = os.path.join(args.cds, f"{fam}.cds.fna")
        if not (os.path.exists(faa_path) and os.path.exists(fna_path)):
            continue

        # index fasta by header
        def load(path):
            d, h = {}, None
            for line in open(path, encoding="utf-8"):
                line = line.rstrip("\n")
                if line.startswith(">"):
                    h = line[1:]
                    d[h] = []
                elif h:
                    d[h].append(line)
            return {k: "".join(v) for k, v in d.items()}

        aa = load(faa_path)
        nt = load(fna_path)

        outdir = os.path.join(args.out, fam)
        os.makedirs(outdir, exist_ok=True)
        buckets = collections.defaultdict(list)
        counts = collections.Counter()
        seen_headers = set()
        # (family, marker) -> accession -> (header, aa_len) of the longest copy
        marker_best = collections.defaultdict(dict)

        with open(os.path.join(args.out, f"{fam}.markers.tsv"), "w",
                  encoding="utf-8") as out:
            out.write("family\taccession\tsegment\tgene\tproduct\tprotein_id\t"
                      "marker\tstart\tend\tstrand\taa_len\tnt_len\n")
            with open(os.path.join(args.cds, tsv), encoding="utf-8") as f:
                hdr = f.readline().rstrip("\n").split("\t")
                ix = {c: i for i, c in enumerate(hdr)}
                for line in f:
                    c = line.rstrip("\n").split("\t")
                    if len(c) < len(hdr):
                        continue
                    product = c[ix["product"]]
                    gene = c[ix["gene"]]
                    marker = classify(product, gene)
                    counts[marker] += 1
                    out.write(f"{c[ix['family']]}\t{c[ix['accession']]}\t"
                              f"{c[ix['segment']]}\t{gene}\t{product}\t"
                              f"{c[ix['protein_id']]}\t{marker}\t"
                              f"{c[ix['start']]}\t{c[ix['end']]}\t"
                              f"{c[ix['strand']]}\t{c[ix['aa_len']]}\t"
                              f"{c[ix['nt_len']]}\n")
                    if marker == "other":
                        continue
                    if int(c[ix["aa_len"]] or 0) < args.min_aa:
                        continue
                    strand = "+" if c[ix["strand"]] == "1" else "-"
                    h = (f"{c[ix['accession']]}|seg={c[ix['segment']]}|"
                         f"gene={gene}|product={product}|"
                         f"pid={c[ix['protein_id']]}|"
                         f"loc={c[ix['start']]}-{c[ix['end']]}({strand})")
                    if h in aa:
                        # One accession can carry the same gene twice: a full
                        # CDS and a truncated duplicate (AJ223597 CAA11459.1
                        # 328-1797 vs CAA11458.1 328-825), or duplicated ORFs
                        # in Closteroviridae.  IQ-TREE aborts on duplicate
                        # names, and aligning a fragment against its own full
                        # length adds no information, so keep the longest.
                        key = c[ix["accession"]].strip().split(".")[0]
                        prev = marker_best[marker].get(key)
                        if prev is None or len(aa[h]) > prev[1]:
                            marker_best[marker][key] = (h, len(aa[h]))

        # materialise the per-marker winner list after every CDS is seen
        for marker, best in marker_best.items():
            for key, (h, _n) in best.items():
                buckets[marker].append((h, aa[h], nt.get(h, "")))

        for marker, recs in buckets.items():
            # marker names can contain '/' (e.g. "NSs/NSm"); they become filenames
            safe = marker.replace("/", "_")
            with open(os.path.join(outdir, f"{safe}.faa"), "w",
                      encoding="utf-8") as f:
                for h, a, _ in recs:
                    f.write(f">{h}\n")
                    for i in range(0, len(a), 60):
                        f.write(a[i:i + 60] + "\n")
            with open(os.path.join(outdir, f"{safe}.fna"), "w",
                      encoding="utf-8") as f:
                for h, _, n in recs:
                    if not n:
                        continue
                    f.write(f">{h}\n")
                    for i in range(0, len(n), 60):
                        f.write(n[i:i + 60] + "\n")

        top = ", ".join(f"{k}={v}" for k, v in counts.most_common(6))
        print(f"[{fam}] {top}", flush=True)
        summary.append((fam, counts))

    with open(os.path.join(args.out, "marker_summary.tsv"), "w",
              encoding="utf-8") as f:
        markers = [m for m, _ in RULES] + ["other"]
        f.write("family\t" + "\t".join(markers) + "\n")
        for fam, counts in summary:
            f.write(fam + "\t" + "\t".join(str(counts.get(m, 0))
                                           for m in markers) + "\n")
    print(f"\nwrote {args.out}/marker_summary.tsv", flush=True)


if __name__ == "__main__":
    main()
