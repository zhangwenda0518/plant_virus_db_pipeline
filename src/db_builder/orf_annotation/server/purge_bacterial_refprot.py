#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""purge_bacterial_refprot.py -- remove one mislabelled (bacterial) source genome
from the curated reference set (module src/db_builder/orf_annotation, Agent E fix pass).

Background: ``pv_all_cds.faa`` is one of the four inputs of ``build_refset.sh``
and it contains a complete bacterial chromosome, ``NZ_CP011102.1``
*Paenilisteria weihenstephanensis* (3,161 CDS).  Those CDS became 3,144
representatives of ``~/orfann/A-refset/refprot.faa`` and made non-viral queries
pick up "viral" names (validation/CONTAMINATION.md).

This script rewrites ``refprot.faa`` without them and emits the bookkeeping the
downstream steps need:

  --out-ids   the header ids actually removed from the FASTA
  --out-len   id -> amino-acid length for every KEPT sequence (the annotate
              engine's coverage gate needs subject lengths: cov =
              aln_len / min(qlen, slen))
  stdout      before/after counts as JSON

A record is removed when either
  * its ``[protein_id=...]`` value is in ``--ids`` (the ids taken from
    ``pv_cds_meta.tsv`` rows whose accession is the contaminated genome), or
  * its header id contains ``--drop-substr`` (catches the ``lcl|`` composite
    ids whose ``[protein_id=]`` tag is absent).

The FASTA is rewritten through ``<out>.tmp`` + ``os.replace`` so a reader never
sees a half-written file.  Stdlib only; run with ``python -I``.
"""

import argparse
import json
import os
import sys

DEFAULT_SUBSTR = "NZ_CP011102"


def read_ids(path):
    ids = set()
    if not path:
        return ids
    with open(path, "r", encoding="utf-8", errors="replace") as fh:
        for line in fh:
            s = line.strip()
            if s and not s.startswith("#"):
                ids.add(s)
    return ids


def protein_id_of(header):
    """[protein_id=WP_036084822.1] -> WP_036084822.1 (or '')."""
    i = header.find("[protein_id=")
    if i < 0:
        return ""
    j = header.find("]", i)
    if j < 0:
        return ""
    return header[i + len("[protein_id="):j].strip()


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--faa", required=True)
    ap.add_argument("--ids", default="", help="protein_id list to drop")
    ap.add_argument("--drop-substr", default=DEFAULT_SUBSTR,
                    help="drop records whose header id contains this "
                         "(empty string disables)")
    ap.add_argument("--out-faa", required=True)
    ap.add_argument("--out-ids", required=True)
    ap.add_argument("--out-len", required=True)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args(argv)

    drop_ids = read_ids(args.ids)
    substr = args.drop_substr or ""

    n_in = n_out = n_drop = n_drop_ids = n_drop_sub = 0
    removed = []
    tmp = args.out_faa + ".tmp"
    len_tmp = args.out_len + ".tmp"
    fout = None if args.dry_run else open(tmp, "w", encoding="utf-8")
    lout = None if args.dry_run else open(len_tmp, "w", encoding="utf-8")

    keep_hdr = None
    keep_len = 0

    keep_buf = ""
    wrap = 60

    def flush():
        nonlocal keep_hdr, keep_len, keep_buf
        if keep_hdr is None:
            keep_buf = ""
            return
        fout.write(keep_hdr + "\n")
        for j in range(0, len(keep_buf), wrap):
            fout.write(keep_buf[j:j + wrap] + "\n")
        lout.write("%s\t%d\n" % (keep_hdr[1:].split()[0], keep_len))
        keep_hdr = None
        keep_len = 0
        keep_buf = ""
    with open(args.faa, "r", encoding="utf-8", errors="replace") as fh:
        for line in fh:
            if line.startswith(">"):
                flush()
                n_in += 1
                hdr = line.rstrip("\n")
                hid = hdr[1:].split()[0] if len(hdr) > 1 else ""
                pid = protein_id_of(hdr)
                hit_id = bool(pid and pid in drop_ids)
                hit_sub = bool(substr and substr in hid)
                if hit_id or hit_sub:
                    n_drop += 1
                    n_drop_ids += 1 if hit_id else 0
                    n_drop_sub += 1 if hit_sub else 0
                    removed.append(hid)
                    keep_hdr = None
                else:
                    n_out += 1
                    keep_hdr = hdr
                    keep_len = 0
                continue
            if keep_hdr is None:
                continue
            s = line.strip()
            keep_len += len(s)
            keep_buf += s
    flush()

    if not args.dry_run:
        fout.close()
        lout.close()
        if n_drop == 0 and os.path.exists(args.out_len):
            # nothing to do: leave the FASTA untouched so its mtime (and the
            # downstream "dmnd is stale" check) does not fire on a no-op run
            os.remove(tmp)
            os.remove(len_tmp)
        else:
            os.replace(tmp, args.out_faa)
            os.replace(len_tmp, args.out_len)

    if removed:
        with open(args.out_ids, "w", encoding="utf-8") as fh:
            for h in removed:
                fh.write(h + "\n")
    elif os.path.exists(args.out_ids):
        pass    # no-op run: keep the previous list instead of truncating it

    print(json.dumps({
        "faa_in": args.faa,
        "sequences_in": n_in,
        "sequences_kept": n_out,
        "sequences_removed": n_drop,
        "removed_by_protein_id": n_drop_ids,
        "removed_by_header_substr": n_drop_sub,
        "ids_supplied": len(drop_ids),
        "ids_supplied_hit": n_drop_ids,
        "dry_run": args.dry_run,
    }, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
