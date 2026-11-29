#!/usr/bin/env python3
"""Protein-level similarity within and between ICTV genera (MMPV method).

Why this exists
---------------
The tree monophyly check answers "does the tree agree with ICTV".  This answers
a different and complementary question: **are the genera actually separable at
the protein level, independent of any tree?**  A genus that is non-monophyletic
in a tree may still be a clean protein cluster; a genus that is monophyletic may
still overlap heavily with its neighbour.

Method (ported from MMPV-RNA `integrate_rescue_evidence.py`)
-----------------------------------------------------------
MMPV scores a hit as

    blastn_score = pident*0.7 + qcov*0.3
    blastx_score = aa_pident
    total        = 0.30*blastn + 0.30*blastx + 0.40*domain

and calls a hit "known" at aa_pident>=85 & aa_qcov>=85, "novel but related" at
aa_pident>=40 & aa_qcov>=50.  Here the domain term is not applicable (we are not
asking "is this a virus"), so the two BLAST thresholds are used directly as the
interpretation bands, and `blastx_score` (= aa_pident) is the summary statistic.

All-vs-all blastp within each marker set, then every hit is labelled
intra-genus or inter-genus using the ICTV genus of query and subject.

Outputs
-------
  sim/<marker>.hits.tsv      every hit with its intra/inter label
  sim/summary.tsv            per (family, marker): median/quartile identity
                             for intra vs inter, and the overlap fraction
  sim/thresholds.tsv         per (family, marker): how many pairs clear
                             MMPV's 85/85 and 40/50 bands, intra vs inter

    python3 protein_similarity.py --markers markers --out sim --threads 32
"""
import argparse
import collections
import glob
import os
import statistics
import subprocess
import sys

# MMPV thresholds (integrate_rescue_evidence.py:372-373)
KNOWN_PID, KNOWN_QCOV = 85.0, 85.0
NOVEL_PID, NOVEL_QCOV = 40.0, 50.0


def load_genus(manifest_dir):
    """accession -> genus, from the per-family manifests built earlier."""
    out = {}
    for p in glob.glob(os.path.join(manifest_dir, "*.tsv")):
        with open(p, encoding="utf-8") as f:
            hdr = f.readline().rstrip("\n").split("\t")
            ix = {h: i for i, h in enumerate(hdr)}
            if "genus" not in ix:
                continue
            for line in f:
                c = line.rstrip("\n").split("\t")
                if len(c) <= ix["genus"]:
                    continue
                acc = c[ix["accession"]].strip().split(".")[0]
                g = c[ix["genus"]].strip()
                if acc and g:
                    out[acc] = g
    return out


def blastp_allvall(faa, out_tsv, threads):
    """All-vs-all blastp, self-hits removed later.

    `-parse_seqids` is deliberately NOT used: our headers contain `|`, `=`, `(`
    and `)`, and makeblastdb's seqid parser rejects them.  Plain numeric ids
    work fine and the original header is carried through the query output.
    """
    db = out_tsv + ".db"
    r = subprocess.run(["makeblastdb", "-in", faa, "-dbtype", "prot",
                        "-out", db], capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(f"makeblastdb failed: {r.stderr[-500:]}")
    fmt = "6 qseqid sseqid pident length qcovs evalue bitscore"
    r = subprocess.run(["blastp", "-query", faa, "-db", db, "-out", out_tsv,
                        "-outfmt", fmt, "-evalue", "1e-5",
                        "-max_target_seqs", "5000",
                        "-num_threads", str(threads)],
                       capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(f"blastp failed: {r.stderr[-500:]}")
    for suf in ("", ".pin", ".psq", ".phr", ".pdb", ".pot", ".ptf", ".pto"):
        try:
            os.remove(db + suf)
        except OSError:
            pass


def acc_of(qid):
    return qid.split("|")[0].split(".")[0]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--markers", default="markers")
    ap.add_argument("--manifest-dir", default="genus_manifest")
    ap.add_argument("--out", default="sim")
    ap.add_argument("--threads", type=int, default=32)
    ap.add_argument("--min-seqs", type=int, default=4)
    ap.add_argument("--families", nargs="*", default=None)
    args = ap.parse_args()

    os.makedirs(args.out, exist_ok=True)
    genus = load_genus(args.manifest_dir)
    print(f"genus map: {len(genus)} accessions", flush=True)

    # (family, marker) pairs
    jobs = []
    for faa in sorted(glob.glob(os.path.join(args.markers, "*", "*.faa"))):
        fam = os.path.basename(os.path.dirname(faa))
        marker = os.path.basename(faa)[:-4]
        if args.families and fam not in args.families:
            continue
        n = sum(1 for l in open(faa, encoding="utf-8", errors="replace")
                if l.startswith(">"))
        if n < args.min_seqs:
            continue
        jobs.append((fam, marker, faa, n))
    print(f"jobs: {len(jobs)}", flush=True)

    summary = []
    thr_rows = []
    for fam, marker, faa, n in jobs:
        tag = f"{fam}.{marker}"
        hits = os.path.join(args.out, f"{tag}.hits.tsv")
        if not os.path.exists(hits):
            blastp_allvall(faa, hits, args.threads)
        intra, inter = [], []
        n_intra = n_inter = 0
        n_intra_known = n_inter_known = 0
        n_intra_novel = n_inter_novel = 0
        with open(hits, encoding="utf-8") as f:
            for line in f:
                c = line.rstrip("\n").split("\t")
                if len(c) < 7:
                    continue
                q, s = c[0], c[1]
                if q == s:
                    continue
                pid = float(c[2])
                qcov = float(c[4])
                gq, gs = genus.get(acc_of(q)), genus.get(acc_of(s))
                if not gq or not gs:
                    continue
                if gq == gs:
                    n_intra += 1
                    intra.append(pid)
                    if pid >= KNOWN_PID and qcov >= KNOWN_QCOV:
                        n_intra_known += 1
                    if pid >= NOVEL_PID and qcov >= NOVEL_QCOV:
                        n_intra_novel += 1
                else:
                    n_inter += 1
                    inter.append(pid)
                    if pid >= KNOWN_PID and qcov >= KNOWN_QCOV:
                        n_inter_known += 1
                    if pid >= NOVEL_PID and qcov >= NOVEL_QCOV:
                        n_inter_novel += 1

        def q(v, p):
            if not v:
                return float("nan")
            v = sorted(v)
            k = int(len(v) * p)
            return v[min(k, len(v) - 1)]

        summary.append(dict(
            family=fam, marker=marker, n_seq=n,
            intra_n=n_intra, intra_med=statistics.median(intra) if intra else float("nan"),
            intra_q1=q(intra, 0.25), intra_q3=q(intra, 0.75),
            inter_n=n_inter, inter_med=statistics.median(inter) if inter else float("nan"),
            inter_q1=q(inter, 0.25), inter_q3=q(inter, 0.75),
            gap=(statistics.median(intra) - statistics.median(inter))
                if intra and inter else float("nan"),
        ))
        thr_rows.append(dict(
            family=fam, marker=marker,
            intra_known=n_intra_known, intra_total=n_intra,
            inter_known=n_inter_known, inter_total=n_inter,
            intra_novel=n_intra_novel, inter_novel=n_inter_novel,
        ))
        print(f"[{tag}] n={n} intra={n_intra} inter={n_inter} "
              f"med_intra={summary[-1]['intra_med']:.1f} "
              f"med_inter={summary[-1]['inter_med']:.1f}", flush=True)

    def write(path, rows, cols):
        with open(path, "w", encoding="utf-8") as f:
            f.write("\t".join(cols) + "\n")
            for r in rows:
                f.write("\t".join(
                    f"{r[c]:.1f}" if isinstance(r[c], float) else str(r[c])
                    for c in cols) + "\n")

    write(os.path.join(args.out, "summary.tsv"), summary,
          ["family", "marker", "n_seq", "intra_n", "intra_med", "intra_q1",
           "intra_q3", "inter_n", "inter_med", "inter_q1", "inter_q3", "gap"])
    write(os.path.join(args.out, "thresholds.tsv"), thr_rows,
          ["family", "marker", "intra_known", "intra_total", "inter_known",
           "inter_total", "intra_novel", "inter_novel"])
    print(f"\nwrote {args.out}/summary.tsv and thresholds.tsv")


if __name__ == "__main__":
    main()
