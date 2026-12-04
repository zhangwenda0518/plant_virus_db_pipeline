#!/usr/bin/env python3
"""Nucleotide-level similarity within and between ICTV genera (MMPV method).

The protein version (`protein_similarity.py`) cannot be used for the full-length
route, because those trees are built on nucleotides.  This is the blastn
counterpart, using MMPV's own nucleotide score:

    blastn_score = pident*0.7 + qcov*0.3      (integrate_rescue_evidence.py:349)

and the same thresholds: 85/85 = known, 40/50 = novel-but-related.

Input is the per-family genome fasta written by extract_cds.py.  For segmented
families a `.full` tree exists per segment, so this script splits by the
`seg=` tag the same way build_trees.py does; otherwise every record is one pool.

    python3 nucleotide_similarity.py --genomes cds --out sim_nt --threads 32
"""
import argparse
import collections
import csv
import glob
import os
import statistics
import subprocess

KNOWN_PID, KNOWN_QCOV = 85.0, 85.0
NOVEL_PID, NOVEL_QCOV = 40.0, 50.0


def load_genus(manifest_dir):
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


def load_segments(segmap_path):
    seg = {}
    if not os.path.exists(segmap_path):
        return seg
    with open(segmap_path, encoding="utf-8") as f:
        hdr = f.readline().rstrip("\n").split("\t")
        ix = {h: i for i, h in enumerate(hdr)}
        for line in f:
            c = line.rstrip("\n").split("\t")
            if len(c) <= ix.get("segment", -1):
                continue
            s = c[ix["segment"]].strip()
            if s and s != "unassigned":
                seg[c[ix["accession"]].strip().split(".")[0]] = s
    return seg


def split_fasta(src, dst, want_seg, segmap):
    """Write records whose inferred segment == want_seg.

    For a non-segmented family `want_seg` is empty and *every* record is kept.
    The earlier version still consulted segmap in that case, and since
    seg_inferred.tsv only contains families with a segmentation rule, the
    lookup failed for every record and the output was empty.
    """
    n = 0
    with open(src, encoding="utf-8", errors="replace") as f, \
            open(dst, "w", encoding="utf-8") as out:
        keep = True
        for line in f:
            if line.startswith(">"):
                acc = line[1:].split()[0].split(".")[0]
                keep = (not want_seg) or (segmap.get(acc) == want_seg)
                if keep:
                    n += 1
                    out.write(">" + acc + "\n")
            elif keep:
                out.write(line)
    return n


def blastn_allvall(fna, out_tsv, threads):
    db = out_tsv + ".db"
    r = subprocess.run(["makeblastdb", "-in", fna, "-dbtype", "nucl",
                        "-out", db], capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError("makeblastdb: " + r.stderr[-400:])
    fmt = "6 qseqid sseqid pident length qcovs evalue bitscore"
    r = subprocess.run(["blastn", "-query", fna, "-db", db, "-out", out_tsv,
                        "-outfmt", fmt, "-evalue", "1e-5",
                        "-max_target_seqs", "5000",
                        "-num_threads", str(threads)],
                       capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError("blastn: " + r.stderr[-400:])
    for suf in ("", ".nin", ".nsq", ".nhr", ".ndb", ".not", ".ntf", ".nto"):
        try:
            os.remove(db + suf)
        except OSError:
            pass


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--genomes", default="cds")
    ap.add_argument("--manifest-dir", default="genus_manifest")
    ap.add_argument("--segmap", default="seg_inferred.tsv")
    ap.add_argument("--out", default="sim_nt")
    ap.add_argument("--threads", type=int, default=32)
    ap.add_argument("--min-seqs", type=int, default=4)
    ap.add_argument("--families", nargs="*", default=None)
    args = ap.parse_args()

    os.makedirs(args.out, exist_ok=True)
    genus = load_genus(args.manifest_dir)
    segmap = load_segments(args.segmap)
    print("genus map: {} accessions".format(len(genus)), flush=True)

    # jobs = (family, segment-or-empty); one per .full tree that exists
    jobs = []
    for tree in sorted(glob.glob("trees/*.full.treefile")):
        # filename is "<Family>[.<Segment>].full.treefile"
        tag = os.path.basename(tree)[:-len(".full.treefile")]
        parts = tag.split(".")
        fam = parts[0]
        seg = ".".join(parts[1:]) if len(parts) > 1 else ""
        if args.families and fam not in args.families:
            continue
        src = os.path.join(args.genomes, fam + ".genome.fna")
        if not os.path.exists(src):
            continue
        jobs.append((fam, seg, src))
    print("jobs: {}".format(len(jobs)), flush=True)

    summary, thr_rows = [], []
    for fam, seg, src in jobs:
        tag = fam + ("." + seg if seg else "")
        fa = os.path.join(args.out, tag + ".fa")
        n = split_fasta(src, fa, seg, segmap)
        if n < args.min_seqs:
            print("[{}] skip n={}".format(tag, n), flush=True)
            continue
        hits = os.path.join(args.out, tag + ".hits.tsv")
        if not os.path.exists(hits):
            blastn_allvall(fa, hits, args.threads)

        intra, inter = [], []
        ik = it = ek = et = inn = ein = 0
        with open(hits, encoding="utf-8") as f:
            for line in f:
                c = line.rstrip("\n").split("\t")
                if len(c) < 7:
                    continue
                if c[0] == c[1]:
                    continue
                pid, qcov = float(c[2]), float(c[4])
                gq, gs = genus.get(c[0]), genus.get(c[1])
                if not gq or not gs:
                    continue
                # MMPV nucleotide score: pident*0.7 + qcov*0.3
                score = pid * 0.7 + qcov * 0.3
                if gq == gs:
                    ik += 1
                    intra.append(pid)
                    if pid >= KNOWN_PID and qcov >= KNOWN_QCOV:
                        it += 1
                    if pid >= NOVEL_PID and qcov >= NOVEL_QCOV:
                        inn += 1
                else:
                    ek += 1
                    inter.append(pid)
                    if pid >= KNOWN_PID and qcov >= KNOWN_QCOV:
                        et += 1
                    if pid >= NOVEL_PID and qcov >= NOVEL_QCOV:
                        ein += 1

        med_i = statistics.median(intra) if intra else float("nan")
        med_e = statistics.median(inter) if inter else float("nan")
        summary.append(dict(family=fam, segment=seg or "-", n_seq=n,
                            intra_n=ik, intra_med=med_i,
                            inter_n=ek, inter_med=med_e,
                            gap=(med_i - med_e) if intra and inter else float("nan")))
        thr_rows.append(dict(family=fam, segment=seg or "-", intra_known=it,
                             intra_total=ik, inter_known=et, inter_total=ek,
                             intra_novel=inn, inter_novel=ein))
        print("[{}] n={} intra={} (med {:.1f}) inter={} (med {:.1f})".format(
            tag, n, ik, med_i, ek, med_e), flush=True)

    def write(path, rows, cols):
        with open(path, "w", encoding="utf-8") as f:
            f.write("\t".join(cols) + "\n")
            for r in rows:
                f.write("\t".join(
                    "{:.1f}".format(r[c]) if isinstance(r[c], float) else str(r[c])
                    for c in cols) + "\n")

    write(os.path.join(args.out, "summary.tsv"), summary,
          ["family", "segment", "n_seq", "intra_n", "intra_med",
           "inter_n", "inter_med", "gap"])
    write(os.path.join(args.out, "thresholds.tsv"), thr_rows,
          ["family", "segment", "intra_known", "intra_total", "inter_known",
           "inter_total", "intra_novel", "inter_novel"])
    print("\nwrote {}/summary.tsv and thresholds.tsv".format(args.out))


if __name__ == "__main__":
    main()
