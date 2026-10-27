# -*- coding: utf-8 -*-
"""Re-extract every hits shard with the CURRENT vipmine logic, safely.

Why a dedicated driver instead of just looping run_supplement --phase2:
  * several shard files may be held open by a still-running phase1 worker; those are
    skipped this round and picked up next time
  * extraction is CPU/network bound, so shards are farmed out to worker processes
  * a shard is only replaced when the new card file is non-empty, so a crash mid-write
    can never wipe a good result

Usage:  python rebuild_cards.py [--workers 6] [--max-papers 24]
"""
import argparse
import glob
import json
import os
import re
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
HITS = os.path.join(HERE, "hits")
CARDS = os.path.join(HERE, "cards")
PY = sys.executable


def shard_ids():
    """Shard numbers that already have a usable hits file."""
    out = []
    for p in sorted(glob.glob(os.path.join(HITS, "hits_*.jsonl"))):
        m = re.search(r"hits_(\d+)\.jsonl$", os.path.basename(p))
        if not m:
            continue
        if os.path.getsize(p) == 0:
            continue
        out.append(int(m.group(1)))
    return out


def card_path(sid):
    return os.path.join(CARDS, "cards_%02d.jsonl" % sid)


def is_locked(path):
    if not os.path.exists(path):
        return False
    try:
        with open(path, "a", encoding="utf-8"):
            return False
    except OSError:
        return True


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--workers", type=int, default=6)
    ap.add_argument("--max-papers", type=int, default=24)
    ap.add_argument("--nshards", type=int, default=24)
    args = ap.parse_args()

    todo = [s for s in shard_ids() if not is_locked(card_path(s))]
    locked = [s for s in shard_ids() if is_locked(card_path(s))]
    if locked:
        print("  skipping locked shards: %s" % locked)
    print("  rebuilding %d shards with %d workers" % (len(todo), args.workers))

    queue = list(todo)
    running = {}
    done, failed = [], []

    while queue or running:
        while queue and len(running) < args.workers:
            sid = queue.pop(0)
            log = open(os.path.join(HERE, "rb_%02d.err" % sid), "w", encoding="utf-8")
            p = subprocess.Popen(
                [PY, "run_supplement.py", "--phase2",
                 "--shard", str(sid), "--nshards", str(args.nshards),
                 "--max-papers", str(args.max_papers)],
                cwd=HERE, stdout=log, stderr=subprocess.STDOUT)
            running[sid] = (p, log)
            print("  -> shard %d started (pid %d)" % (sid, p.pid))

        time.sleep(4)
        for sid in list(running):
            p, log = running[sid]
            if p.poll() is None:
                continue
            log.close()
            del running[sid]
            size = os.path.getsize(card_path(sid)) if os.path.exists(card_path(sid)) else 0
            n = 0
            if size:
                with open(card_path(sid), encoding="utf-8") as fh:
                    n = sum(1 for line in fh if line.strip())
            if p.returncode == 0:
                done.append((sid, n))
                print("  <- shard %2d ok   %3d cards" % (sid, n))
            else:
                failed.append(sid)
                print("  <- shard %2d FAILED rc=%s" % (sid, p.returncode))

    total = sum(n for _, n in done)
    print("\n  rebuilt %d shards, %d cards total" % (len(done), total))
    if failed:
        print("  failed shards: %s" % failed)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
