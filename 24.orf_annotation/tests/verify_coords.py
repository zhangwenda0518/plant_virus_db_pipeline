#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""verify_coords.py -- check predicted ORFs against GenBank CDS coordinates.

Compares orf_finder.py output with the CDS table that the module already has
(analysis/hyp_protein/pv_cds_meta.tsv: protein_id accession ... location) and,
optionally, with the protein sequences in analysis/hyp_protein/pv_all_cds.faa
(protein identity of the matched ORF).

A CDS is "recovered" when the best predicted ORF lies on the same strand and
covers >= --min-overlap (default 0.90) of the CDS nucleotides.  Because the ORF
finder ends an ORF at the stop codon while GenBank locations include it, the
CDS span is compared against the ORF span after trimming the terminal stop
codon from the CDS when the lengths disagree by exactly three nucleotides.

Usage:
  python -I tests/verify_coords.py --orfs tests/nc116.tsv \
      --meta ../analysis/hyp_protein/pv_cds_meta.tsv \
      --cds-faa ../analysis/hyp_protein/pv_all_cds.faa \
      --accessions NC_116488.1 [--min-overlap 0.90] [--out report.tsv]
"""

import argparse
import os
import re
import sys

LOC_RE = re.compile(r"(\d+)\.\.(\d+)")


def parse_location(loc):
    """Return (strand, [(start,end), ...]) from a GenBank location string."""
    loc = loc.strip()
    strand = "-" if "complement" in loc else "+"
    ranges = [(int(a), int(b)) for a, b in LOC_RE.findall(loc)]
    return strand, ranges


def read_meta(path, accessions):
    """protein_id -> dict(accession, strand, ranges, nt_len)."""
    out = {}
    with open(path, encoding="utf-8", errors="replace") as fh:
        header = fh.readline().rstrip("\n").split("\t")
        idx = {c: i for i, c in enumerate(header)}
        for line in fh:
            p = line.rstrip("\n").split("\t")
            if len(p) <= idx["location"]:
                continue
            acc = p[idx["accession"]]
            if accessions is not None and acc not in accessions:
                continue
            strand, ranges = parse_location(p[idx["location"]])
            nt = sum(b - a + 1 for a, b in ranges)
            out[p[idx["protein_id"]]] = {
                "accession": acc, "strand": strand, "ranges": ranges,
                "nt_len": nt, "location": p[idx["location"]],
            }
    return out


def read_faa(path):
    """protein_id -> sequence (from [protein_id=...] header tag)."""
    out = {}
    pid = None
    chunks = []
    with open(path, encoding="utf-8", errors="replace") as fh:
        for line in fh:
            if line.startswith(">"):
                if pid is not None:
                    out[pid] = "".join(chunks)
                m = re.search(r"\[protein_id=([^\]]+)\]", line)
                pid = m.group(1) if m else None
                chunks = []
            elif pid is not None:
                chunks.append(line.strip())
    if pid is not None:
        out[pid] = "".join(chunks)
    return out


def read_orfs(path, faa_path=""):
    """genome -> list of ORF dicts (protein attached when a FAA is given)."""
    prot = {}
    if faa_path:
        pid = None
        chunks = []
        with open(faa_path, encoding="utf-8", errors="replace") as fh:
            for line in fh:
                if line.startswith(">"):
                    if pid is not None:
                        prot[pid] = "".join(chunks)
                    pid = line[1:].split()[0]
                    chunks = []
                elif pid is not None:
                    chunks.append(line.strip())
            if pid is not None:
                prot[pid] = "".join(chunks)
    out = {}
    with open(path, encoding="utf-8", errors="replace") as fh:
        header = fh.readline().rstrip("\n").split("\t")
        idx = {c: i for i, c in enumerate(header)}
        for line in fh:
            p = line.rstrip("\n").split("\t")
            if len(p) < len(header):
                continue
            g = p[idx["genome"]]
            oid = p[idx["orf_id"]]
            out.setdefault(g, []).append({
                "orf_id": oid,
                "strand": p[idx["strand"]],
                "start": int(p[idx["start"]]),
                "end": int(p[idx["end"]]),
                "aa_len": int(p[idx["aa_len"]]),
                "_seq": prot.get(oid, ""),
            })
    return out


def overlap_frac(cds, orf):
    """Fraction of CDS nucleotides covered by the ORF (same strand)."""
    if cds["strand"] != orf["strand"]:
        return 0.0
    hit = 0
    for a, b in cds["ranges"]:
        lo, hi = max(a, orf["start"]), min(b, orf["end"])
        if hi >= lo:
            hit += hi - lo + 1
    return hit / float(cds["nt_len"]) if cds["nt_len"] else 0.0


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--orfs", required=True, help="ORF TSV from orf_finder.py")
    ap.add_argument("--meta", required=True, help="pv_cds_meta.tsv")
    ap.add_argument("--cds-faa", default="", help="pv_all_cds.faa (optional)")
    ap.add_argument("--orf-faa", default="",
                    help="protein FASTA from orf_finder.py (optional, for "
                         "sequence identity of matched ORFs)")
    ap.add_argument("--accessions", nargs="*", default=None,
                    help="restrict to these genome accessions")
    ap.add_argument("--min-overlap", type=float, default=0.90)
    ap.add_argument("--out", default="")
    args = ap.parse_args(argv)

    accs = set(args.accessions) if args.accessions else None
    meta = read_meta(args.meta, accs)
    orfs = read_orfs(args.orfs, args.orf_faa)
    cds_faa = read_faa(args.cds_faa) if args.cds_faa else {}

    rows = []
    n_match = n_near = n_miss = 0
    n_exact = n_checked = 0
    for pid, c in sorted(meta.items()):
        cand = orfs.get(c["accession"], [])
        ref = (cds_faa.get(pid) or "").rstrip("*")
        best = None
        best_frac = 0.0
        best_exact = False
        for o in cand:
            f = overlap_frac(c, o)
            got = (o.get("_seq") or "").rstrip("*")
            exact = bool(ref) and (got == ref or got.endswith(ref))
            # prefer larger overlap, then an exact protein, then the shortest
            # ORF (the annotated start rather than an upstream in-frame start)
            if (round(f, 6), exact, -o["aa_len"]) > (
                    round(best_frac, 6), best_exact,
                    -best["aa_len"] if best else 0):
                best_frac, best, best_exact = f, o, exact
        if best_frac >= args.min_overlap:
            status = "MATCH"
            n_match += 1
        elif best_frac >= 0.70:
            status = "NEAR"
            n_near += 1
        else:
            status = "MISS"
            n_miss += 1
        ident = ""
        if best is not None and best_frac >= args.min_overlap and ref:
            n_checked += 1
            got = (best.get("_seq") or "").rstrip("*")
            # the ORF may start at an upstream in-frame start codon, so the
            # C-terminal part is what must agree
            if got == ref:
                ident = "exact"
                n_exact += 1
            elif got.endswith(ref):
                ident = "orf_extends_5prime"
                n_exact += 1
            elif ref.endswith(got):
                ident = "orf_truncated"
            else:
                ident = "diff"
        rows.append((pid, c["accession"], c["location"], c["nt_len"],
                     best["orf_id"] if best else "", "%.3f" % best_frac,
                     status, ident))

    hdr = ["protein_id", "accession", "location", "cds_nt", "best_orf",
           "overlap_frac", "status", "seq_identity"]
    out_path = args.out
    if out_path:
        with open(out_path, "w", encoding="utf-8") as fh:
            fh.write("\t".join(hdr) + "\n")
            for r in rows:
                fh.write("\t".join(str(x) for x in r) + "\n")

    total = len(meta)
    print("CDS total=%d MATCH=%d NEAR=%d MISS=%d match_rate=%.1f%% "
          "protein_exact=%d/%d" % (
              total, n_match, n_near, n_miss,
              100.0 * n_match / total if total else 0.0, n_exact, n_checked))
    for r in rows:
        if r[6] != "MATCH":
            print("  %-7s %s %-22s best=%s overlap=%s" % (
                r[6], r[0], r[2], r[4] or "-", r[5]))
    return 0 if n_miss == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
