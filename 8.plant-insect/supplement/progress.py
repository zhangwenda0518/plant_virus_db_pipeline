# -*- coding: utf-8 -*-
"""Progress readout for the full 4,084-target run.

NOTE: this must never touch the worker processes. On Windows os.kill(pid, 0) is NOT a
liveness probe -- CPython opens the process with PROCESS_TERMINATE and calls
TerminateProcess, so a "check" like that kills the run. Liveness here is inferred from
log-file freshness instead.
"""
import collections
import glob
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
TOTAL = 4084


def species_in(files):
    out = set()
    for p in files:
        for line in open(p, encoding="utf-8"):
            line = line.strip()
            if not line:
                continue
            try:
                out.add(json.loads(line)["species"])
            except Exception:
                pass
    return out


def main():
    now = time.time()

    hits = [p for p in glob.glob(os.path.join(HERE, "hits", "hits_*.jsonl"))
            if "_v1_" not in os.path.basename(p) and os.path.getsize(p) > 0]
    sp = species_in(hits)

    cards = glob.glob(os.path.join(HERE, "cards", "cards_*.jsonl"))
    n_card = sum(1 for p in cards for line in open(p, encoding="utf-8") if line.strip())
    held = os.path.join(HERE, "hold_round1")
    n_held = sum(1 for p in glob.glob(os.path.join(held, "*.jsonl"))
                 for line in open(p, encoding="utf-8") if line.strip())

    rows = 0
    rp = os.path.join(HERE, "supplement_rows.tsv")
    if os.path.exists(rp):
        with open(rp, encoding="utf-8") as fh:
            rows = max(0, sum(1 for _ in fh) - 1)

    print("phase1 species : %d / %d  (%.1f%%)" % (len(sp), TOTAL, 100.0 * len(sp) / TOTAL))
    print("phase2 cards   : %d  (plus %d held from round 1)" % (n_card, n_held))
    print("assembled rows : %d" % rows)

    covs = collections.Counter()
    for p in hits:
        for line in open(p, encoding="utf-8"):
            line = line.strip()
            if line:
                try:
                    covs[json.loads(line)["coverage"]] += 1
                except Exception:
                    pass
    print("by coverage    :", dict(covs))

    print("")
    print("log freshness (mtime age, seconds -- under ~300 means that worker is alive)")
    # rs_*.err belongs to the current driver set; full_*.err is the abandoned earlier run
    # and would report ages of hours, so prefer the current family and fall back only
    # when it is absent.
    logs = sorted(glob.glob(os.path.join(HERE, "rs_*.err"))) or \
        sorted(glob.glob(os.path.join(HERE, "full_*.err")))
    for f in logs:
        age = now - os.path.getmtime(f)
        tail = ""
        try:
            with open(f, encoding="utf-8", errors="replace") as fh:
                lines = [l for l in fh.read().splitlines() if l.strip()]
            tail = lines[-1] if lines else "(empty)"
        except OSError:
            tail = "(unreadable)"
        print("  %-14s %6.0fs  %s" % (os.path.basename(f), age, tail))

    pf = os.path.join(HERE, "resume_pids.txt")
    if os.path.exists(pf):
        print("drivers        : %s" % open(pf, encoding="utf-8").read().strip())


if __name__ == "__main__":
    main()
