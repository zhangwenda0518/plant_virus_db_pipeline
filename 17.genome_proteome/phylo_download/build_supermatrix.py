#!/usr/bin/env python3
"""Build a concatenated multi-gene supermatrix per family and infer its tree.

Why this is the "complete" tree
-------------------------------
A single-marker tree only uses one protein; a full-length nucleotide tree is
diluted by UTRs.  A concatenated alignment of *all* usable markers per family
uses every bit of comparable signal at once, and is the standard way to get a
family-level species tree.

Pipeline per family
-------------------
  1. pick markers with >= --min-marker-seqs sequences
  2. keep only accessions present in >= --min-genes of those markers
     (a supermatrix of mostly-gap rows carries no information and inflates
     branch lengths)
  3. align each marker separately (MAFFT), trim (trimAl)
  4. concatenate in a fixed marker order, padding missing genes with gaps
  5. IQ-TREE with partition model (-p) so each gene gets its own substitution
     model instead of forcing one model on the whole concatenation

Outputs
-------
  supermatrix/<Family>/<marker>.aln        per-marker trimmed alignment
  supermatrix/<Family>/<marker>.trim.fa
  supermatrix/<Family>/concat.fa           the supermatrix
  supermatrix/<Family>/concat.nex          partition file
  supermatrix/<Family>/concat.treefile     the tree

    python3 build_supermatrix.py --families Geminiviridae Rhabdoviridae \
        --jobs 4 --threads 8
"""
import argparse
import collections
import glob
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed

MAFFT = "mafft"
TRIMAL = "trimal"
IQTREE = "iqtree2"


def load_fasta(path):
    d, h, buf = {}, None, []
    for line in open(path, encoding="utf-8", errors="replace"):
        line = line.rstrip("\n")
        if line.startswith(">"):
            if h:
                d[h] = "".join(buf)
            h = line[1:]
            buf = []
        elif h:
            buf.append(line)
    if h:
        d[h] = "".join(buf)
    return d


def acc_of(h):
    return h.split("|")[0].split(".")[0]


def write_fasta(path, recs):
    with open(path, "w", encoding="utf-8") as f:
        for h, s in recs.items():
            f.write(">" + h + "\n")
            for i in range(0, len(s), 60):
                f.write(s[i:i + 60] + "\n")


def run(cmd, log):
    with open(log, "w") as lf:
        return subprocess.run(cmd, stdout=lf, stderr=subprocess.STDOUT).returncode


def build_family(fam, args):
    outdir = os.path.join("supermatrix", fam)
    os.makedirs(outdir, exist_ok=True)

    # 1. markers with enough sequences
    markers = {}
    for faa in sorted(glob.glob(f"markers/{fam}/*.faa")):
        name = os.path.basename(faa)[:-4]
        recs = load_fasta(faa)
        if len(recs) >= args.min_marker_seqs:
            markers[name] = recs
    if len(markers) < 2:
        return fam, "skip: <2 usable markers"

    # 2. accessions present in >= min_genes markers
    cnt = collections.Counter()
    for recs in markers.values():
        for h in recs:
            cnt[acc_of(h)] += 1
    keep = {a for a, n in cnt.items() if n >= args.min_genes}
    if len(keep) < args.min_taxa:
        return fam, f"skip: only {len(keep)} accessions in >={args.min_genes} genes"

    # 3. align + trim each marker, restricted to kept accessions
    parts = []
    for name, recs in markers.items():
        sub = {h: s for h, s in recs.items() if acc_of(h) in keep}
        if len(sub) < 4:
            continue
        fa = os.path.join(outdir, f"{name}.fa")
        aln = os.path.join(outdir, f"{name}.aln")
        trim = os.path.join(outdir, f"{name}.trim.fa")
        write_fasta(fa, sub)
        if not os.path.exists(aln):
            # MAFFT truncates long headers, which can collapse distinct records
            # onto one name; align with short ids and restore afterwards.
            ids = list(sub.keys())
            short = {f"s{i:06d}": h for i, h in enumerate(ids)}
            tmp = os.path.join(outdir, f"{name}.short.fa")
            write_fasta(tmp, {f"s{i:06d}": sub[h] for i, h in enumerate(ids)})
            raw = aln + ".raw"
            with open(raw, "w") as ro, \
                    open(os.path.join(outdir, f"{name}.mafft.log"), "w") as lg:
                subprocess.run([MAFFT, "--auto", "--anysymbol",
                                "--thread", str(args.threads), tmp],
                               stdout=ro, stderr=lg)
            with open(raw, encoding="utf-8") as f, open(aln, "w", encoding="utf-8") as o:
                for line in f:
                    if line.startswith(">"):
                        sid = line[1:].split()[0]
                        o.write(">" + short.get(sid, sid) + "\n")
                    else:
                        o.write(line)
            for p in (raw, tmp):
                try:
                    os.remove(p)
                except OSError:
                    pass
        if not os.path.exists(trim):
            rc = subprocess.run([TRIMAL, "-in", aln, "-out", trim, "-automated1"],
                                capture_output=True).returncode
            if rc != 0 or not os.path.exists(trim):
                subprocess.run(["cp", aln, trim])
        parts.append((name, trim))
    if len(parts) < 2:
        return fam, "skip: <2 aligned markers"

    # 4. concatenate, padding missing genes with gaps
    per_gene = {}
    for name, trim in parts:
        per_gene[name] = load_fasta(trim)
    width = {n: len(next(iter(v.values()))) for n, v in per_gene.items()}

    # taxon label = accession (first accession per row)
    rows = {}
    for acc in keep:
        chunks = []
        present = 0
        for name, _ in parts:
            recs = per_gene[name]
            hit = next((h for h in recs if acc_of(h) == acc), None)
            if hit:
                chunks.append(recs[hit])
                present += 1
            else:
                chunks.append("-" * width[name])
        if present >= args.min_genes:
            rows[acc] = "".join(chunks)
    if len(rows) < args.min_taxa:
        return fam, f"skip: only {len(rows)} taxa after concatenation"

    concat = os.path.join(outdir, "concat.fa")
    write_fasta(concat, rows)

    # partition file for -p
    nex = os.path.join(outdir, "concat.nex")
    start = 1
    with open(nex, "w", encoding="utf-8") as f:
        f.write("#nexus\nbegin sets;\n")
        for name, _ in parts:
            w = width[name]
            f.write(f"  charset {name} = {start}-{start + w - 1};\n")
            start += w
        f.write("end;\n")

    # 5. tree with per-gene partitions
    prefix = os.path.join(outdir, "concat")
    if not os.path.exists(prefix + ".treefile"):
        cmd = [IQTREE, "-s", concat, "-p", nex, "-m", "MFP", "-B", "1000",
               "-T", str(args.threads), "--prefix", prefix, "-redo"]
        rc = run(cmd, prefix + ".iqtree.log")
        if rc != 0:
            run([IQTREE, "-s", concat, "-m", "MFP", "-B", "1000",
                 "-T", str(args.threads), "--prefix", prefix, "-redo"],
                prefix + ".iqtree.log")
    ok = os.path.exists(prefix + ".treefile")
    genes = ",".join(n for n, _ in parts)
    return fam, ("OK genes=[{}] taxa={} len={} {}".format(
        genes, len(rows), len(next(iter(rows.values()))),
        "tree" if ok else "TREE FAILED"))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--families", nargs="*", default=None)
    ap.add_argument("--min-marker-seqs", type=int, default=4)
    ap.add_argument("--min-genes", type=int, default=2)
    ap.add_argument("--min-taxa", type=int, default=4)
    ap.add_argument("--jobs", type=int, default=4)
    ap.add_argument("--threads", type=int, default=8)
    args = ap.parse_args()

    fams = args.families
    if not fams:
        fams = sorted(os.path.basename(d) for d in glob.glob("markers/*")
                      if os.path.isdir(d))
    print("families: {}".format(len(fams)), flush=True)

    with ThreadPoolExecutor(max_workers=args.jobs) as ex:
        futs = {ex.submit(build_family, f, args): f for f in fams}
        for fu in as_completed(futs):
            fam, msg = fu.result()
            print("[{}] {}".format(fam, msg), flush=True)


if __name__ == "__main__":
    main()
