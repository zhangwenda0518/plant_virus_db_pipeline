#!/usr/bin/env python3
"""Build a VGV multi-alignment job (seq.json + Newick) from an aligned FASTA.

VGV's alnTrack expects:

    {"seqs":[
      {"nc","info","seq_len","seq","base_num":[...]},   # one per sequence
      {"nc":"Consensus","info":"-","seq_len","seq","base_num":[]},
      {"nc":"Conservation","info":"-","seq_len","seq":"","base_num":[max counts]},
      {"nc":"Diversity","info":"-","seq_len","seq":"","base_num":[entropy 0..1]}
    ]}

The page loads `/tools/vgv/json/mul/jobID=<id>` and the Newick at
`/tools/vgv/json/mul/<id>.nwk`.
"""

import argparse
import json
import math
import os
from collections import Counter

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
TRACK = os.path.join(ROOT, "src/web/site", "tools", "vgv", "track")
ACC_SPECIES = os.path.join(ROOT, "src/web/site", "tools", "evolution", "acc_species.tsv")
REF_INFO = os.path.join(ROOT, "data", "site", "Plant_Virus_Ref.Info.tsv")

_REF_NAMES = None


def ref_species(acc):
    """Species label for accessions outside the 54 VGV tracks."""
    global _REF_NAMES
    if _REF_NAMES is None:
        _REF_NAMES = {}
        try:
            with open(ACC_SPECIES, encoding="utf-8") as fh:
                for line in fh:
                    key, _, name = line.rstrip("\n").partition("\t")
                    if key:
                        _REF_NAMES[key] = name
        except Exception:
            try:
                import csv
                with open(REF_INFO, newline="", encoding="utf-8") as fh:
                    for row in csv.DictReader(fh, delimiter="\t"):
                        key = (row.get("Accession") or "").strip()
                        if key:
                            _REF_NAMES[key] = (row.get("Species_ICTV") or
                                               row.get("Species_NCBI") or "").strip()
            except Exception:
                _REF_NAMES = {}
    return _REF_NAMES.get(acc, "")


def read_fasta(path):
    recs, name, buf = [], None, []
    for line in open(path, encoding="utf-8"):
        line = line.strip()
        if line.startswith(">"):
            if name:
                recs.append((name, "".join(buf).upper()))
            name = line[1:].split()[0]
            buf = []
        elif line:
            buf.append(line)
    if name:
        recs.append((name, "".join(buf).upper()))
    return recs


def info_for(acc):
    p = os.path.join(TRACK, acc, "info.json")
    if os.path.exists(p):
        d = json.load(open(p, encoding="utf-8"))
        return d.get("info", acc)
    sp = ref_species(acc)
    return (acc + " · " + sp) if sp else acc


def base_num(seq):
    out = []
    n = 0
    for i, ch in enumerate(seq):
        if i % 100 == 0:
            out.append(n)
        if ch != "-":
            n += 1
    if not out:
        out = [0]
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--aln", required=True, help="aligned FASTA")
    ap.add_argument("--tree", required=True, help="Newick tree")
    ap.add_argument("--id", required=True, help="job id, e.g. begomovirus_dna_a")
    ap.add_argument("--title", default="")
    ap.add_argument("--out", default=os.path.join(ROOT, "src/web/site", "tools", "vgv", "json", "mul"))
    args = ap.parse_args()

    recs = read_fasta(args.aln)
    if len(recs) < 2:
        raise SystemExit("need at least 2 aligned sequences")
    length = len(recs[0][1])
    if any(len(s) != length for _, s in recs):
        raise SystemExit("alignment rows have different lengths")

    seqs = []
    for acc, seq in recs:
        seqs.append({
            "nc": acc,
            "info": info_for(acc),
            "seq_len": str(length),
            "seq": seq,
            "base_num": base_num(seq),
        })

    consensus = []
    conservation = []
    diversity = []
    n = len(recs)
    denom = math.log(n) if n > 1 else 1.0
    for i in range(length):
        col = [s[i] for _, s in recs]
        cnt = Counter(col)
        consensus.append(col[0] if len(cnt) == 1 else "-")
        conservation.append(str(max(cnt.values())))
        if len(cnt) > 1:
            ent = -sum((v / n) * math.log(v / n) for v in cnt.values()) / denom
        else:
            ent = 0.0
        diversity.append("%.2f" % ent)

    seqs.append({"nc": "Consensus", "info": "-", "seq_len": str(length),
                 "seq": "".join(consensus), "base_num": []})
    seqs.append({"nc": "Conservation", "info": "-", "seq_len": str(length),
                 "seq": "", "base_num": [int(x) for x in conservation]})
    seqs.append({"nc": "Diversity", "info": "-", "seq_len": str(length),
                 "seq": "", "base_num": [float(x) for x in diversity]})

    os.makedirs(args.out, exist_ok=True)
    job_path = os.path.join(args.out, "jobID=" + args.id)
    with open(job_path, "w", encoding="utf-8") as fh:
        json.dump({"seqs": seqs}, fh, ensure_ascii=False)
    tree_path = os.path.join(args.out, args.id + ".nwk")
    with open(args.tree, encoding="utf-8") as src, open(tree_path, "w", encoding="utf-8") as dst:
        dst.write(src.read().strip() + "\n")

    # jobs index for the selector page
    jobs_path = os.path.join(args.out, "jobs.json")
    jobs = []
    if os.path.exists(jobs_path):
        try:
            jobs = json.load(open(jobs_path, encoding="utf-8"))
        except Exception:
            jobs = []
    jobs = [j for j in jobs if j.get("id") != args.id]
    jobs.append({"id": args.id, "title": args.title or args.id,
                 "n_seqs": n, "length": length, "seqs": [a for a, _ in recs]})
    with open(jobs_path, "w", encoding="utf-8") as fh:
        json.dump(jobs, fh, ensure_ascii=False, indent=2)
    print("wrote", job_path, tree_path, "seqs", n, "length", length)


if __name__ == "__main__":
    main()
