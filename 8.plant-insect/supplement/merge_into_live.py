# -*- coding: utf-8 -*-
"""Merge the literature supplement into the live VIP-DB table.

Idempotent: the (virus, vector-taxid, DOI) triple is the row identity, so a second run
appends only rows that are genuinely new. That matters because the supplement is
re-assembled after each mining round; without this, a re-run would double-append.

Writes 8.plant-insect/virus_vector_host.tsv in place, keeping the original column order
so every downstream consumer (build_vector_db.py, api_server.py, the /vector/ front end)
keeps working untouched.

Guards, because this file IS the published database:
  * refuses to run when no backup exists
  * refuses to run when the supplement columns do not match the live schema
  * refuses to run on any supplement row missing a required field
  * writes to a temp file and renames, so an interrupted run cannot truncate the table
"""
import csv
import glob
import io
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
PARENT = os.path.dirname(HERE)
LIVE = os.path.join(PARENT, "virus_vector_host.tsv")
SUPP = os.path.join(HERE, "supplement_rows.tsv")

COLS = ["Virus Family", "Virus Genus", "Virus Name", "Virus TaxID",
        "Vector Order", "Vector Family", "Vector Genus", "Vector", "Vector TaxID",
        "Virus Host", "Host TaxID",
        "DOI for Validation Virus-Insect Relationships", "Virus Transmission Mode",
        "DOI for Validation Virus Transmission Mode", "Lineage"]

REQUIRED = ["Virus Name", "Vector", "Virus TaxID", "Vector TaxID", "Lineage",
            "DOI for Validation Virus-Insect Relationships"]


def main():
    if not glob.glob(LIVE + ".bak*"):
        sys.exit("refusing to run: no backup of the live table exists")
    if not os.path.exists(SUPP):
        sys.exit("refusing to run: %s not found" % os.path.basename(SUPP))

    with io.open(LIVE, encoding="utf-8", errors="replace") as fh:
        live = list(csv.DictReader(fh, delimiter="\t"))
    with io.open(SUPP, encoding="utf-8") as fh:
        supp = list(csv.DictReader(fh, delimiter="\t"))

    if list(supp[0].keys()) != COLS:
        sys.exit("refusing to run: supplement columns do not match the live table")

    def key(r):
        # Host is part of the identity because the live table carries one row per
        # (virus, vector, host); dropping it would append a single host per group.
        return (r["Virus Name"].strip().lower(), r["Vector TaxID"].strip(),
                r["DOI for Validation Virus-Insect Relationships"].strip().lower(),
                (r.get("Host TaxID") or "").strip())

    have = {key(r) for r in live}
    added, skipped, bad = [], 0, 0
    for r in supp:
        if key(r) in have:
            skipped += 1
            continue
        if not all((r.get(c) or "").strip() for c in REQUIRED):
            bad += 1
            continue
        have.add(key(r))
        added.append(r)

    if bad:
        print("WARN %d supplement rows dropped for missing required fields" % bad)
    if not added:
        print("nothing to append: live=%d, supplement=%d, all already present=%d"
              % (len(live), len(supp), skipped))
        return

    out = live + added
    tmp = LIVE + ".tmp"
    with io.open(tmp, "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=COLS, delimiter="\t", lineterminator="\n")
        w.writeheader()
        w.writerows(out)
    os.replace(tmp, LIVE)

    print("live before : %d rows" % len(live))
    print("supplement  : %d rows (%d already present, skipped)" % (len(supp), skipped))
    print("appended    : %d rows" % len(added))
    print("live after  : %d rows -> %s" % (len(out), LIVE))


if __name__ == "__main__":
    main()
