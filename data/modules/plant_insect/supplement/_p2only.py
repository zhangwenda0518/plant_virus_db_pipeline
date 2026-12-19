# -*- coding: utf-8 -*-
"""Re-extract cards for a shard range without redoing phase 1.

Phase 2 is the only stage that reads full text and calls clause_bind(), so after a fix to
the binding rules the cards must be rebuilt but the hits can be reused as-is. Keeping this
separate from pipeline.py also means no incidental phase-1 resume pass over 1,000 species.
"""
import argparse
import sys

import run_supplement


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--nshards", type=int, default=24)
    ap.add_argument("--shard-start", type=int, required=True)
    ap.add_argument("--shard-end", type=int, required=True)
    ap.add_argument("--max-papers", type=int, default=24)
    a = ap.parse_args()
    for s in range(a.shard_start, a.shard_end):
        print(f"[p2only] shard {s}", file=sys.stderr, flush=True)
        run_supplement.phase2(s, a.nshards, a.max_papers)


if __name__ == "__main__":
    main()
