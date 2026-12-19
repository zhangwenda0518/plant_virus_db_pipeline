#!/usr/bin/env python3
"""Run the tree-building jobs in plan.tsv.

A bash `while read` loop over tab-separated data collapses runs of empty
fields, which silently shifted `segment` into `n` and produced filenames like
"Alphaflexiviridae.70.full.fa".  Driving the jobs from Python keeps the columns
unambiguous and gives real concurrency control.

Per job:
  1. select input sequences (marker gene, or whole genome/segment)
  2. MAFFT   (L-INS-i <=400 seqs, FFT-NS-2 above; the big families are
              otherwise quadratic and never finish)
  3. trimAl  (automated1)
  4. IQ-TREE (-m MFP -B 1000)

Everything is skipped if the output already exists, so re-running resumes.

    python3 build_trees.py --plan plan.tsv --jobs 8 --threads 8
"""
import argparse
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed

MAFFT = "mafft"
TRIMAL = "trimal"
IQTREE = "iqtree2"


def read_plan(path):
    rows = []
    with open(path, encoding="utf-8") as f:
        hdr = f.readline().rstrip("\n").split("\t")
        for line in f:
            c = line.rstrip("\n").split("\t")
            if len(c) < len(hdr):
                c += [""] * (len(hdr) - len(c))
            rows.append(dict(zip(hdr, c)))
    return rows


def load_segments(path):
    """accession -> segment label, from infer_segment.py output."""
    seg = {}
    if not os.path.exists(path):
        return seg
    with open(path, encoding="utf-8") as f:
        hdr = f.readline().rstrip("\n").split("\t")
        ix = {h: i for i, h in enumerate(hdr)}
        for line in f:
            c = line.rstrip("\n").split("\t")
            if len(c) <= ix["segment"]:
                continue
            s = c[ix["segment"]].strip()
            if s and s != "unassigned":
                seg[c[ix["accession"]].strip().split(".")[0]] = s
    return seg


def filter_fasta(src, dst, segmap, segment):
    """Copy src to dst keeping only records assigned to `segment`."""
    if not os.path.exists(src):
        return 0
    n = 0
    with open(src, encoding="utf-8", errors="replace") as f, \
            open(dst, "w", encoding="utf-8") as out:
        keep = False
        for line in f:
            if line.startswith(">"):
                acc = line[1:].split("|")[0].split()[0].split(".")[0]
                keep = segmap.get(acc) == segment
                if keep:
                    n += 1
                    out.write(line)
            elif keep:
                out.write(line)
    return n


def run(cmd, log):
    with open(log, "w") as lf:
        return subprocess.run(cmd, stdout=lf, stderr=subprocess.STDOUT).returncode


def do_job(job, threads, segmap, dry):
    fam = job["family"]
    mode = job["mode"]
    segment = job["segment"].strip()
    tag = f"{fam}.{segment}" if segment else fam
    tag = tag.replace("/", "_")

    outdir = "trees"
    os.makedirs(outdir, exist_ok=True)
    produced = []

    def one(src, prefix, kind):
        if not os.path.exists(src):
            print(f"  [{tag}] missing input {src}", flush=True)
            return
        n = sum(1 for l in open(src, encoding="utf-8", errors="replace")
                if l.startswith(">"))
        if n < 4:
            print(f"  [{tag}] skip {os.path.basename(prefix)}: n={n}", flush=True)
            return
        if dry:
            print(f"  [{tag}] would build {prefix} (n={n})", flush=True)
            return
        if not os.path.exists(prefix + ".aln"):
            # MAFFT rewrites headers: it truncates long ones and replaces
            # spaces/punctuation, which can collapse distinct records onto the
            # same name (IQ-TREE then aborts with "Duplicated sequence name").
            # Feeding it short synthetic ids and restoring the real headers
            # afterwards avoids the whole class of failure.
            short = prefix + ".short.fa"
            idmap = {}
            with open(src, encoding="utf-8", errors="replace") as f, \
                    open(short, "w", encoding="utf-8") as out:
                k = 0
                for line in f:
                    if line.startswith(">"):
                        orig = line[1:].rstrip("\n")
                        sid = f"s{k:06d}"
                        k += 1
                        idmap[sid] = orig
                        out.write(f">{sid}\n")
                    else:
                        out.write(line)

            mafft_cmd = [MAFFT, "--auto", "--anysymbol", "--thread",
                         str(threads), short]
            if n > 400:
                # L-INS-i is O(N^2) in memory and time; above a few hundred
                # sequences it stops being feasible on any machine.
                mafft_cmd = [MAFFT, "--auto", "--retry", "2",
                             "--maxiterate", "0", "--anysymbol",
                             "--thread", str(threads), short]
            raw = prefix + ".aln.raw"
            with open(raw, "w") as aln, open(prefix + ".mafft.log", "w") as lg:
                subprocess.run(mafft_cmd, stdout=aln, stderr=lg)
            with open(raw, encoding="utf-8", errors="replace") as f, \
                    open(prefix + ".aln", "w", encoding="utf-8") as out:
                for line in f:
                    if line.startswith(">"):
                        sid = line[1:].split()[0]
                        out.write(">" + idmap.get(sid, sid) + "\n")
                    else:
                        out.write(line)
            try:
                os.remove(raw)
                os.remove(short)
            except OSError:
                pass
        if not os.path.exists(prefix + ".trim.fa"):
            rc = subprocess.run(
                [TRIMAL, "-in", prefix + ".aln", "-out", prefix + ".trim.fa",
                 "-automated1"], capture_output=True).returncode
            if rc != 0 or not os.path.exists(prefix + ".trim.fa"):
                subprocess.run(["cp", prefix + ".aln", prefix + ".trim.fa"])
        if not os.path.exists(prefix + ".treefile"):
            cmd = [IQTREE, "-s", prefix + ".trim.fa", "-m", "MFP", "-B", "1000",
                   "-T", str(threads), "--prefix", prefix, "-redo"]
            rc = run(cmd, prefix + ".iqtree.log")
            if rc != 0:
                # iqtree2 missing or failed: fall back to the v2 binary name
                run(["iqtree", "-s", prefix + ".trim.fa", "-m", "MFP", "-B",
                     "1000", "-T", str(threads), "--prefix", prefix, "-redo"],
                    prefix + ".iqtree.log")
        if os.path.exists(prefix + ".treefile"):
            produced.append(prefix + ".treefile")
            print(f"  [{tag}] done {os.path.basename(prefix)} (n={n})", flush=True)
        else:
            print(f"  [{tag}] FAILED {os.path.basename(prefix)}", flush=True)

    if mode in ("full", "both"):
        src = f"cds/{fam}.genome.fna"
        if segment:
            src = f"{outdir}/{tag}.full.fa"
            filter_fasta(f"cds/{fam}.genome.fna", src, segmap, segment)
        one(src, f"{outdir}/{tag}.full", "nt")

    if mode in ("marker", "both"):
        for m in [x for x in job["marker"].split(",") if x]:
            src = f"markers/{fam}/{m.replace('/', '_')}.faa"
            if segment:
                src = f"{outdir}/{tag}.{m}.fa"
                filter_fasta(f"markers/{fam}/{m.replace('/', '_')}.faa",
                             src, segmap, segment)
            one(src, f"{outdir}/{tag}.{m}", "aa")
    return produced


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--plan", default="plan.tsv")
    ap.add_argument("--seginferred", default="seg_inferred.tsv")
    ap.add_argument("--jobs", type=int, default=8)
    ap.add_argument("--threads", type=int, default=8)
    ap.add_argument("--dry", action="store_true")
    args = ap.parse_args()

    rows = read_plan(args.plan)
    segmap = load_segments(args.seginferred)
    todo = [r for r in rows
            if r["mode"] != "skip"
            and r["status"] not in ("too_few", "no_sequence")]
    print(f"jobs={len(todo)} segmap={len(segmap)}", flush=True)

    done = 0
    with ThreadPoolExecutor(max_workers=args.jobs) as ex:
        futs = {ex.submit(do_job, r, args.threads, segmap, args.dry): r
                for r in todo}
        for fu in as_completed(futs):
            r = futs[fu]
            try:
                fu.result()
                done += 1
            except Exception as e:
                print(f"  [{r['family']}] EXC {e}", flush=True)
            print(f"progress {done}/{len(todo)}", flush=True)

    trees = [f for f in os.listdir("trees") if f.endswith(".treefile")] \
        if os.path.isdir("trees") else []
    print(f"\nDONE {len(trees)} treefiles in trees/")


if __name__ == "__main__":
    main()
