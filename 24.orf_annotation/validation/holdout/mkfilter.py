#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""mkfilter.py -- build a near-relative-filtered copy of refprot.faa (server).

The hold-out benchmark must answer "what does the tool do when the reference set
contains no close relative of the query".  That is implemented by scanning the
held-out proteins against ``refprot.dmnd``, deciding which reference sequences
are near relatives, and then writing a reduced FASTA that DIAMOND is rebuilt
from.

Removal levels (all three are applied to the same scan, so they are nested):

    self  pident >= 99 and aln >= 0.9*min(qlen,slen)   "the query itself"
    p90   pident >= 90 and aln >= 0.9*min(qlen,slen)   "same species"
    p30   pident >= 30 and aln >= 0.5*min(qlen,slen)   "the whole genus is
                                                        new to us"

Coverage is measured against the *shorter* of query and subject, plus an
absolute floor of MIN_ALN residues.  The first version of this filter also
demanded ``aln >= 0.5*qlen``; that left every short reference protein that sits
entirely inside a long query in the database (a 259 aa protein 100 % identical
to a 9 % stretch of a 2,866 aa orthotospovirus polyprotein survived the "novel"
filter and was then named at 100 % identity).  Requiring half of the *shorter*
sequence removes those fragments, which is what "this virus is not in the
database" has to mean.  The MIN_ALN floor keeps a handful of residues from
deleting a protein.

Usage
-----
  python3 mkfilter.py --refprot refprot.faa --removal scan.tsv --level p30 \
      --out filtered.faa [--drop drop.txt]

Prints ``tag level kept dropped ndrop_ids`` to stdout.  Standard library only.
"""

import argparse
import os
import sys

MIN_ALN = 50
LEVELS = {
    "self": (99.0, 0.9),
    "p90": (90.0, 0.9),
    "p30": (30.0, 0.5),
}
FIELDS = ("qseqid", "sseqid", "pident", "alnlen", "qlen", "slen", "evalue",
          "bitscore")


def drop_set(path, level):
    """sseqids that are near relatives of any query at the given level."""
    pid_min, min_cov = LEVELS[level]
    drop = set()
    n_lines = 0
    with open(path, "r", encoding="utf-8", errors="replace") as fh:
        for line in fh:
            if not line.strip() or line.startswith("#"):
                continue
            p = line.rstrip("\n").split("\t")
            if len(p) < 8:
                continue
            n_lines += 1
            try:
                pid = float(p[2])
                aln = int(float(p[3]))
                qlen = int(float(p[4]))
                slen = int(float(p[5]))
            except ValueError:
                continue
            if pid < pid_min or qlen <= 0 or slen <= 0:
                continue
            if aln < MIN_ALN or aln < min_cov * min(qlen, slen):
                continue
            drop.add(p[1])
    return drop, n_lines


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--refprot", required=True)
    ap.add_argument("--removal", required=True,
                    help="DIAMOND outfmt 6 with qseqid sseqid pident alnlen "
                         "qlen slen evalue bitscore")
    ap.add_argument("--level", required=True, choices=sorted(LEVELS))
    ap.add_argument("--out", required=True)
    ap.add_argument("--drop", default="", help="optional: write dropped ids")
    ap.add_argument("--tag", default="-", help="run tag for the sizes table")
    args = ap.parse_args(argv)

    drop, n_lines = drop_set(args.removal, args.level)
    sys.stderr.write("mkfilter[%s]: %d hit rows, %d reference sequences to drop\n"
                     % (args.level, n_lines, len(drop)))
    if args.drop:
        with open(args.drop, "w", encoding="utf-8", newline="\n") as fh:
            for s in sorted(drop):
                fh.write(s + "\n")

    kept = dropped = 0
    tmp = args.out + ".tmp"
    with open(args.refprot, "r", encoding="utf-8", errors="replace") as src, \
            open(tmp, "w", encoding="utf-8", newline="\n") as dst:
        keep = False
        for line in src:
            if line.startswith(">"):
                sid = line[1:].split(None, 1)[0]
                if sid in drop:
                    keep = False
                    dropped += 1
                else:
                    keep = True
                    kept += 1
            if keep:
                dst.write(line)
    os.replace(tmp, args.out)
    sys.stderr.write("mkfilter[%s]: kept %d, dropped %d -> %s\n"
                     % (args.level, kept, dropped, args.out))
    print("%s\t%s\t%d\t%d\t%d" % (args.tag, args.level, kept, dropped, len(drop)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
