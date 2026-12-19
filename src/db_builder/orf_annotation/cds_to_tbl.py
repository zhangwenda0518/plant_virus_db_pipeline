#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""cds_to_tbl.py -- write a GenBank 5-column feature table (.tbl) + .fsa for
tbl2asn / table2asn (module src/db_builder/orf_annotation, Agent D).

The engine's output is a TSV, which cannot be submitted.  This converter turns
either an ORF table (orf_finder/annotate_engine output) or the repo's curated
CDS table (analysis/hyp_protein/pv_cds_meta.tsv) into the 5-column feature
table that tbl2asn reads, plus a single-file FASTA of the same genomes.

5-column format, verified on the build server (tbl2asn 25.8)
-------------------------------------------------------------
A feature is written as

    >Feature <accession>
    <start>\t<end>\tCDS
    \t\t\tproduct\t<name>
    \t\t\tprotein_id\t<id>
    \t\t\ttransl_table\t<table>

**Minus strand = start > end** (positions swapped).  The alternative
`complement(<start>\t<end>)\tCDS` spelling is rejected by tbl2asn with
`ERROR: Bad location on feature CDS (start -1, stop -1)` -- measured, see
NOTES_D.md.  `--minus-strand complement` is kept only to reproduce that test.

Multi-span CDS (GenBank `join(...)`) are written as one feature per span with
`--split-joins` (default), because a 5-column join needs `join(<a>..<b>,...)`
inside the location field and tbl2asn's 5-column reader here only accepts the
plain/swapped interval.  Each span keeps the same protein_id with a `_pN`
suffix so the split is visible.

Usage
-----
  # from the engine's annotated ORFs
  python -I cds_to_tbl.py --from orfs --orfs out/orfs_annotated.tsv \
      --fasta genomes.fna --out-tbl out/submit.tbl --out-fsa out/submit.fsa

  # from the curated CDS table, 3 demo genomes only
  python -I cds_to_tbl.py --from meta --meta ../analysis/hyp_protein/pv_cds_meta.tsv \
      --accessions NC_001841.1,NC_001983.1,JN032736.1 \
      --fasta tests/demo3/genomes.fna --out-tbl /tmp/demo3.tbl --out-fsa /tmp/demo3.fsa

Only the Python standard library is used; runs with ``python -I``.
"""

import argparse
import os
import re
import sys

_COMP = str.maketrans("ACGTRYKMSWBDHVNacgtrykmswbdhvn",
                      "TGCAYRMKSWVHDBNtgcayrmkswvhdbn")


def revcomp(s):
    return s.translate(_COMP)[::-1]


def read_fasta(path):
    name, chunks = None, []
    with open(path, "r", encoding="utf-8", errors="replace") as fh:
        for line in fh:
            if line.startswith(">"):
                if name is not None:
                    yield name, "".join(chunks)
                name = line[1:].strip().split()[0]
                chunks = []
            else:
                s = line.strip()
                if s:
                    chunks.append(s)
    if name is not None:
        yield name, "".join(chunks)


def sanitize(name):
    s = re.sub(r"[|/\\\s]+", "_", name.strip().lstrip(">"))
    s = re.sub(r"[^A-Za-z0-9._-]", "_", s)
    return re.sub(r"_+", "_", s).strip("_") or "genome"


def read_tsv(path):
    rows = []
    with open(path, "r", encoding="utf-8") as fh:
        header = fh.readline().rstrip("\n").split("\t")
        for line in fh:
            f = line.rstrip("\n").split("\t")
            if len(f) < len(header):
                continue
            rows.append(dict(zip(header, f)))
    return rows


def parse_location(loc):
    """'77..991' / 'complement(join(1..10,20..30))' -> (spans, strand)."""
    strand = "-" if "complement" in loc else "+"
    spans = [(int(a), int(b)) for a, b in
             re.findall(r"(\d+)\s*\.\.\s*(\d+)", loc)]
    if not spans:
        spans = [(int(a), int(a)) for a in re.findall(r"(\d+)", loc)]
    return spans, strand


def clean_product(text, fallback="hypothetical protein"):
    t = (text or "").strip()
    if not t or t.lower() in ("-", "na", "none"):
        return fallback
    t = re.sub(r"[\t\r\n]+", " ", t)
    return t[:240]


def main(argv=None):
    ap = argparse.ArgumentParser(
        description="Write a GenBank 5-column .tbl + .fsa for tbl2asn.")
    ap.add_argument("--from", dest="src", choices=("orfs", "meta"),
                    required=True)
    ap.add_argument("--orfs", default="", help="annotate_engine / orf_finder TSV")
    ap.add_argument("--meta", default="", help="pv_cds_meta.tsv")
    ap.add_argument("--accessions", default="",
                    help="comma-separated genome accessions to keep")
    ap.add_argument("--fasta", required=True)
    ap.add_argument("--out-tbl", required=True)
    ap.add_argument("--out-fsa", required=True)
    ap.add_argument("--table", type=int, default=11, choices=(1, 4, 11))
    ap.add_argument("--minus-strand", choices=("swap", "complement"),
                    default="swap",
                    help="minus-strand spelling; 'swap' is the verified one")
    ap.add_argument("--split-joins", action="store_true", default=True,
                    help="write one feature per span for join() locations")
    ap.add_argument("--no-split-joins", dest="split_joins", action="store_false")
    ap.add_argument("--min-aa", type=int, default=0,
                    help="skip features shorter than this (orfs source only)")
    args = ap.parse_args(argv)

    genomes = {}
    for name, s in read_fasta(args.fasta):
        genomes[sanitize(name)] = s.upper()
    keep = set(a.strip() for a in args.accessions.split(",") if a.strip())
    if keep:
        keep = {sanitize(k) for k in keep}

    feats = []          # (genome, spans, strand, product, protein_id, note)
    if args.src == "orfs":
        if not args.orfs:
            ap.error("--orfs is required with --from orfs")
        for r in read_tsv(args.orfs):
            g = sanitize(r.get("genome", ""))
            if keep and g not in keep:
                continue
            try:
                start, end = int(r["start"]), int(r["end"])
            except (KeyError, ValueError):
                continue
            raw_len = r.get("aa_len") or r.get("length") or ""
            try:
                aa_len = int(raw_len)
            except (TypeError, ValueError):
                aa_len = (end - start + 1) // 3
            if aa_len < args.min_aa:
                continue
            product = r.get("canonical_function") or r.get("verbatim") or ""
            feats.append((g, [(start, end)], r.get("strand", "+"),
                          clean_product(product), r.get("orf_id", ""),
                          "ORF " + r.get("orf_id", "")))
    else:
        if not args.meta:
            ap.error("--meta is required with --from meta")
        for r in read_tsv(args.meta):
            g = sanitize(r.get("accession", ""))
            if keep and g not in keep:
                continue
            spans, strand = parse_location(r.get("location", ""))
            if not spans:
                continue
            feats.append((g, spans, strand, clean_product(r.get("product", "")),
                          r.get("protein_id", ""),
                          r.get("product", "")))

    # ---- .fsa (one record per genome that has features) -------------------
    used = []
    seen = set()
    for f in feats:
        if f[0] not in seen and f[0] in genomes:
            seen.add(f[0])
            used.append(f[0])
    with open(args.out_fsa, "w", encoding="utf-8") as fh:
        for g in used:
            fh.write(">%s\n" % g)
            s = genomes[g]
            for k in range(0, len(s), 70):
                fh.write(s[k:k + 70] + "\n")

    # ---- .tbl -------------------------------------------------------------
    n_feat = 0
    with open(args.out_tbl, "w", encoding="utf-8") as fh:
        for g in used:
            fh.write(">Feature %s\n" % g)
            for (gg, spans, strand, product, pid, note) in feats:
                if gg != g:
                    continue
                multi = len(spans) > 1
                for i, (s, e) in enumerate(spans):
                    if strand == "-":
                        if args.minus_strand == "swap":
                            loc = "%d\t%d" % (e, s)      # start > end
                        else:
                            loc = "complement(%d\t%d)" % (s, e)
                    else:
                        loc = "%d\t%d" % (s, e)
                    fh.write("%s\tCDS\n" % loc)
                    fh.write("\t\t\tproduct\t%s\n" % product)
                    if pid:
                        fh.write("\t\t\tprotein_id\t%s\n" %
                                 (pid + ("_p%d" % (i + 1) if multi else "")))
                    fh.write("\t\t\ttransl_table\t%d\n" % args.table)
                    if note:
                        fh.write("\t\t\tnote\t%s\n" % note)
                    elif multi:
                        fh.write("\t\t\tnote\tpart %d of %d\n"
                                 % (i + 1, len(spans)))
                    n_feat += 1

    print("cds_to_tbl: %d feature(s) on %d genome(s) -> %s / %s" % (
        n_feat, len(used), args.out_tbl, args.out_fsa))
    return 0


if __name__ == "__main__":
    sys.exit(main())
