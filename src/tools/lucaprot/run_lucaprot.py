#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""LucaProt RdRP classifier wrapper (CPU; local Windows or Linux server).

Runs the Alibaba LucaProt RdRP model (SSFN + ESM-2 3B embeddings) over a FASTA
and writes a slim TSV:

    seq_id  seq_len  rdrp_prob  rdrp_call

Design notes
------------
* Upstream `predict.py` writes a CSV that embeds the full sequence on every row
  and uses the raw FASTA header as a file name.  This wrapper feeds sanitised,
  unique IDs upstream and joins results back to the original IDs, so headers
  containing '|', ':', spaces, '/' etc. are safe on Windows too.
* Embeddings are cached in `--emb-dir` keyed by sanitised ID, so re-running the
  same input is nearly free.  Delete the directory to recompute.
* One process holds ESM-2 3B at ~12.5 GB RSS.  Use `--shards N` to run N
  independent processes; on the 246 node (629 GB RAM / 256 cores) N=8 is a
  comfortable setting, N=12 is still safe.

Environment overrides
---------------------
    LUCAPROT_BUNDLE   path to the LucaProtApp checkout
    LUCAPROT_PYTHON   interpreter that has torch + fair-esm + subword-nmt
    LUCAPROT_EMB      default embedding cache directory

Usage:
    python -I run_lucaprot.py --fasta proteins.faa --out rdrp.tsv
    python -I run_lucaprot.py --fasta proteins.faa --out rdrp.tsv --shards 8
"""
import argparse
import csv
import hashlib
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(SCRIPT_DIR)))
BUNDLE_DIR = os.environ.get(
    "LUCAPROT_BUNDLE", os.path.join(PROJECT_ROOT, ".cache", "lucaprot", "LucaProtApp")
)
DEFAULT_EMB_DIR = os.environ.get(
    "LUCAPROT_EMB", os.path.join(PROJECT_ROOT, ".cache", "lucaprot", "emb")
)

SAFE_ID = re.compile(r"[^A-Za-z0-9_.-]")


def venv_python():
    override = os.environ.get("LUCAPROT_PYTHON")
    if override:
        return override
    for rel in (os.path.join("Scripts", "python.exe"), os.path.join("bin", "python")):
        cand = os.path.join(PROJECT_ROOT, ".cache", "lucaprot", "venv", rel)
        if os.path.exists(cand):
            return cand
    return sys.executable


def read_fasta(path):
    records, cur_id, cur = [], None, []
    with open(path, "r", encoding="utf-8", errors="replace") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            if line.startswith(">"):
                if cur_id is not None:
                    records.append((cur_id, "".join(cur)))
                cur_id, cur = line[1:].strip(), []
            elif cur_id is not None:
                cur.append(line)
    if cur_id is not None:
        records.append((cur_id, "".join(cur)))
    return records


def sanitise_ids(records):
    """Map original ID -> unique filesystem-safe ID.

    NCBI-style headers run to 250+ characters; the embedding cache writes one
    file per ID, so the name is capped well under the 255-byte ext4 limit and
    disambiguated with a short digest of the full original header.
    """
    mapping, used = {}, set()
    for original, _ in records:
        base = SAFE_ID.sub("_", original).strip("._") or "seq"
        if len(base) > 72:
            base = base[:60] + "_" + hashlib.sha1(original.encode("utf-8")).hexdigest()[:8]
        candidate, n = base, 1
        while candidate in used:
            n += 1
            candidate = "%s_%d" % (base, n)
        used.add(candidate)
        mapping[original] = candidate
    return mapping


def run_chunk(records, emb_dir, threshold, truncation, workdir, tag):
    """Run upstream predict.py on one chunk; return {seq_id: prob}."""
    id_map = sanitise_ids(records)
    safe_fasta = os.path.join(workdir, "input_%s.fasta" % tag)
    raw_csv = os.path.join(workdir, "pred_%s.csv" % tag)
    with open(safe_fasta, "w", encoding="utf-8", newline="\n") as fh:
        for original, seq in records:
            fh.write(">%s\n%s\n" % (id_map[original], seq))

    os.makedirs(emb_dir, exist_ok=True)
    cmd = [
        venv_python(), "predict.py",
        "--fasta_file", safe_fasta,
        "--save_file", raw_csv,
        "--emb_dir", emb_dir,
        "--truncation_seq_length", str(truncation),
        "--gpu_id", "-1",
        "--threshold", str(threshold),
    ]
    started = time.time()
    proc = subprocess.run(cmd, cwd=os.path.join(BUNDLE_DIR, "algorithms"))
    if proc.returncode != 0 or not os.path.exists(raw_csv):
        raise RuntimeError("LucaProt chunk %s failed (exit %d)" % (tag, proc.returncode))

    probs = {}
    with open(raw_csv, "r", encoding="utf-8", newline="") as fh:
        for row in csv.DictReader(fh):
            probs[row["seq_id"]] = float(row["prob"])
    reverse = {v: k for k, v in id_map.items()}
    elapsed = time.time() - started
    print("  chunk %-3s n=%-5d %6.1fs  %.2fs/seq" % (tag, len(records), elapsed, elapsed / len(records)))
    return {reverse[k]: v for k, v in probs.items()}


def main():
    ap = argparse.ArgumentParser(description="LucaProt RdRP classification (CPU)")
    ap.add_argument("--fasta", required=True, help="input protein FASTA")
    ap.add_argument("--out", required=True, help="output TSV")
    ap.add_argument("--emb-dir", default=DEFAULT_EMB_DIR, help="ESM-2 embedding cache")
    ap.add_argument("--threshold", type=float, default=0.5, help="RdRP probability cut-off")
    ap.add_argument("--truncation", type=int, default=4096, help="max residues fed to ESM-2")
    ap.add_argument("--min-len", type=int, default=30, help="skip sequences shorter than this")
    ap.add_argument("--max-len", type=int, default=0, help="skip sequences longer than this (0 = no cap)")
    ap.add_argument("--shards", type=int, default=1, help="parallel worker processes")
    ap.add_argument("--limit", type=int, default=0, help="only score the first N kept sequences")
    ap.add_argument("--keep-csv", action="store_true", help="keep upstream raw CSV")
    args = ap.parse_args()

    if not os.path.isdir(BUNDLE_DIR):
        sys.exit(
            "bundle missing: %s\nrun: python -I fetch_bundle.py <dest>" % BUNDLE_DIR
        )

    records = read_fasta(args.fasta)
    if not records:
        sys.exit("no sequences in %s" % args.fasta)

    kept = [(i, s) for i, s in records if len(s) >= args.min_len]
    if args.max_len:
        kept = [(i, s) for i, s in kept if len(s) <= args.max_len]
    dropped = len(records) - len(kept)
    if args.limit:
        kept = kept[: args.limit]
    print("input=%d kept=%d dropped=%d shards=%d" % (len(records), len(kept), dropped, args.shards))

    workdir = tempfile.mkdtemp(prefix="lucaprot_")
    started = time.time()
    probs = {}
    try:
        n = max(1, min(args.shards, len(kept)))
        chunks = [kept[i::n] for i in range(n)] if n > 1 else [kept]
        with ThreadPoolExecutor(max_workers=n) as pool:
            futures = [
                pool.submit(run_chunk, chunk, args.emb_dir, args.threshold,
                            args.truncation, workdir, str(idx))
                for idx, chunk in enumerate(chunks)
            ]
            for idx, fut in enumerate(futures):
                try:
                    probs.update(fut.result())
                except Exception as exc:  # one bad shard must not sink the run
                    print("  chunk %d FAILED: %s" % (idx, exc))
    finally:
        if not args.keep_csv:
            shutil.rmtree(workdir, ignore_errors=True)

    elapsed = time.time() - started
    out_dir = os.path.dirname(os.path.abspath(args.out))
    if out_dir:
        os.makedirs(out_dir, exist_ok=True)
    hits = 0
    with open(args.out, "w", encoding="utf-8", newline="") as fh:
        fh.write("seq_id\tseq_len\trdrp_prob\trdrp_call\n")
        for original, seq in kept:
            prob = probs.get(original)
            if prob is None:
                fh.write("%s\t%d\t\tNA\n" % (original, len(seq)))
                continue
            call = "1" if prob >= args.threshold else "0"
            hits += call == "1"
            fh.write("%s\t%d\t%.6g\t%s\n" % (original, len(seq), prob, call))

    print(
        "done: %d scored, %d RdRP(+), %.1fs wall, %.2fs/seq -> %s"
        % (len(kept), hits, elapsed, elapsed / max(len(kept), 1), args.out)
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
