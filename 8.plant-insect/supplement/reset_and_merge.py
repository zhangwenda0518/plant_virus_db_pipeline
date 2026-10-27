# -*- coding: utf-8 -*-
"""Put the live table back to its pre-supplement baseline, then merge the fresh rows.

Why this exists: the first supplement round was built with a clause-binding bug that gave
~105 family-level rows the wrong vector, so those 529 rows are not a safe base to append
to. The clean move is to restore the 1,375-row baseline, then let merge_into_live.py append
only the rows the corrected extractor produces.

Steps, each guarded:
  1. snapshot the current live table to .bak_before_reextract (never overwritten)
  2. restore the live table from .bak_before_supplement
  3. run merge_into_live.py (idempotent by (virus, vector-taxid, doi))
"""
import csv
import io
import os
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
PARENT = os.path.dirname(HERE)
LIVE = os.path.join(PARENT, "virus_vector_host.tsv")
BASE = LIVE + ".bak_before_supplement"
SNAP = LIVE + ".bak_before_reextract"
SUPP = os.path.join(HERE, "supplement_rows.tsv")


def nrows(path):
    with io.open(path, encoding="utf-8", errors="replace", newline="") as fh:
        return max(0, sum(1 for _ in csv.reader(fh, delimiter="\t")) - 1)


def main():
    for p in (BASE, SUPP):
        if not os.path.exists(p):
            sys.exit("refusing to run: %s not found" % os.path.basename(p))
    print("baseline   : %d rows (%s)" % (nrows(BASE), os.path.basename(BASE)))
    print("live now   : %d rows" % nrows(LIVE))
    print("supplement : %d rows" % nrows(SUPP))

    if not os.path.exists(SNAP):
        shutil.copy2(LIVE, SNAP)
        print("snapshot   : -> %s" % os.path.basename(SNAP))
    else:
        print("snapshot   : kept existing %s" % os.path.basename(SNAP))

    if nrows(LIVE) != nrows(BASE):
        shutil.copy2(BASE, LIVE)
        print("restored   : live table back to %d rows" % nrows(LIVE))
    else:
        print("restored   : live table already at baseline")

    r = subprocess.run([sys.executable, os.path.join(HERE, "merge_into_live.py")],
                       cwd=HERE, capture_output=True, text=True, encoding="utf-8")
    print(r.stdout.strip())
    if r.returncode != 0:
        sys.exit("MERGE FAILED: " + (r.stderr or "").strip())
    print("live after : %d rows" % nrows(LIVE))


if __name__ == "__main__":
    main()
