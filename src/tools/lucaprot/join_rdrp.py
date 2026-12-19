#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Join LucaProt RdRP calls back onto the CDS annotation table.

The protein FASTA headers produced by the DB build look like

    lcl|NC_116488.1_prot_YP_013024979.1_1 [protein=replication associated protein]
         [protein_id=YP_013024979.1] [location=77..991] [gbkey=CDS]

`cds_annot.tsv` keys on `<accession>|<protein_id>`, so this script pulls those
two fields out of the header, joins, and appends two columns:

    rdrp_prob   LucaProt RdRP probability (empty when the protein was not scored)
    rdrp_call   1 / 0 at the run's threshold (empty when not scored)

Usage:
    python -I join_rdrp.py --rdrp rdrp.tsv --cds cds_annot.tsv --out cds_annot.rdrp.tsv
"""
import argparse
import csv
import re
import sys

ACCESSION = re.compile(r"\|([A-Za-z0-9_.]+)_prot_")
PROTEIN_ID = re.compile(r"\[protein_id=([^\]]+)\]")


def parse_key(header):
    """Return (key, accession, protein_id) for a protein FASTA header."""
    pid_match = PROTEIN_ID.search(header)
    protein_id = pid_match.group(1).strip() if pid_match else ""
    acc_match = ACCESSION.search(header)
    accession = acc_match.group(1).strip() if acc_match else ""
    if accession and protein_id:
        return "%s|%s" % (accession, protein_id), accession, protein_id
    # Fall back to the bare protein_id so the row is still joinable.
    if protein_id:
        return protein_id, "", protein_id
    return header.split()[0], "", ""


def main():
    ap = argparse.ArgumentParser(description="Join LucaProt RdRP results onto cds_annot.tsv")
    ap.add_argument("--rdrp", required=True, help="run_lucaprot.py output TSV")
    ap.add_argument("--cds", required=True, help="cds_annot.tsv")
    ap.add_argument("--out", required=True, help="output TSV")
    ap.add_argument("--key-col", default="key", help="key column name in the CDS table")
    args = ap.parse_args()

    scores = {}
    with open(args.rdrp, "r", encoding="utf-8", newline="") as fh:
        for row in csv.DictReader(fh, delimiter="\t"):
            key, _, _ = parse_key(row["seq_id"])
            if row.get("rdrp_prob"):
                scores[key] = (row["rdrp_prob"], row.get("rdrp_call", ""))

    with open(args.cds, "r", encoding="utf-8", newline="") as fh:
        reader = csv.DictReader(fh, delimiter="\t")
        if args.key_col not in (reader.fieldnames or []):
            sys.exit("column %r not in %s" % (args.key_col, args.cds))
        fieldnames = list(reader.fieldnames) + ["rdrp_prob", "rdrp_call"]
        rows = list(reader)

    hit = miss = 0
    positives = 0
    out_dir = None
    if "/" in args.out or "\\" in args.out:
        import os

        out_dir = os.path.dirname(os.path.abspath(args.out))
        os.makedirs(out_dir, exist_ok=True)

    with open(args.out, "w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames, delimiter="\t",
                                lineterminator="\n", extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            score = scores.get(row[args.key_col])
            if score:
                row["rdrp_prob"], row["rdrp_call"] = score
                hit += 1
                positives += score[1] == "1"
            else:
                row["rdrp_prob"], row["rdrp_call"] = "", ""
                miss += 1
            writer.writerow(row)

    total = hit + miss
    print("cds rows=%d joined=%d missing=%d rdRp(+)=%d -> %s"
          % (total, hit, miss, positives, args.out))
    return 0


if __name__ == "__main__":
    sys.exit(main())
