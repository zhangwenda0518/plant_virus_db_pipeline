# -*- coding: utf-8 -*-
"""Run the whole supplement pipeline: phase1 retrieval, phase2 extraction, phase3 rows.

Designed for unattended, resumable execution over the 4,084 targets:
  phase1 --skip-done  only fetches targets that have no hits file yet
  phase2 --skip-done  only mines hit files that have no cards file yet
  pipeline            repeats both until nothing is pending, then assembles

Progress is observable: every phase prints counts and the driver prints a summary line
after each round, so a long run can be monitored without attaching a debugger.
"""
import argparse
import glob
import io
import json
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
PY = sys.executable


def pending(nshards):
    hits = {os.path.basename(p) for p in
            glob.glob(os.path.join(HERE, "hits", "hits_*.jsonl"))}
    return [s for s in range(nshards) if ("hits_%02d.jsonl" % s) not in hits]


def run(args):
    p = subprocess.run([PY] + args, cwd=HERE)
    if p.returncode == 3:
        # the phase could not reach the endpoints even after waiting them out. Continuing
        # would mine the remaining shards against a dead network and record silence as data.
        print("[pipeline] ABORTED: network unavailable. Re-run this command when the "
              "endpoints answer; rows already written are kept and the shard resumes "
              "where it stopped.", file=sys.stderr, flush=True)
        sys.exit(3)
    return p.returncode


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--nshards", type=int, default=8)
    ap.add_argument("--shard-start", type=int, default=0,
                    help="process only shards [shard-start, shard-end); lets several "
                         "OS processes cover disjoint slices without duplicating work")
    ap.add_argument("--shard-end", type=int, default=-1)
    ap.add_argument("--per-query", type=int, default=100)
    ap.add_argument("--max-papers", type=int, default=24)
    ap.add_argument("--rounds", type=int, default=1)
    ap.add_argument("--redump", action="store_true",
                    help="rewrite hits_XX.jsonl even when it exists (the target list "
                         "changed, so the shard content changed with it)")
    ap.add_argument("--assemble", action="store_true",
                    help="run assemble.py at the end of each round")
    a = ap.parse_args()

    end = a.nshards if a.shard_end < 0 else min(a.shard_end, a.nshards)
    for rnd in range(a.rounds):
        t0 = time.time()
        for s in range(a.shard_start, end):
            hf = os.path.join(HERE, "hits", "hits_%02d.jsonl" % s)
            cf = os.path.join(HERE, "cards", "cards_%02d.jsonl" % s)
            if a.redump:
                for p in (hf, cf):
                    if os.path.exists(p):
                        os.remove(p)
            # Both phases are now always invoked: each reads its own output file and skips
            # the species already recorded, so a restart continues a half-finished shard
            # instead of re-querying it or overwriting it.
            run(["run_supplement.py", "--phase1", "--shard", str(s),
                 "--nshards", str(a.nshards), "--per-query", str(a.per_query)])
            if os.path.exists(hf):
                run(["run_supplement.py", "--phase2", "--shard", str(s),
                     "--nshards", str(a.nshards), "--max-papers", str(a.max_papers)])
        dt = time.time() - t0
        rows = 0
        if a.assemble:
            run(["assemble.py"])
            p = os.path.join(HERE, "supplement_rows.tsv")
            if os.path.exists(p):
                with io.open(p, encoding="utf-8") as fh:
                    rows = max(0, sum(1 for _ in fh) - 1)
        print("[round %d] %.0fs rows=%d" % (rnd + 1, dt, rows), flush=True)


if __name__ == "__main__":
    main()
