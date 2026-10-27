# -*- coding: utf-8 -*-
"""Structural QC for supplement_rows.tsv before it is merged into the live table.

Every check here is offline (no network) and answers one question the merged table must
pass: are the columns shaped like the live table, is any identity duplicated, is any
requirement blank, and does the virus taxon disagree with the taxonomy columns.
"""
import collections
import csv
import io
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
LIVE = os.path.join(HERE, "..", "virus_vector_host.tsv")
SUPP = os.path.join(HERE, "supplement_rows.tsv")

MODES = {
    "Non-Persistent Transmission",
    "Non-Circulative, Semi-Persistent Transmission",
    "Circulative, Persistent Non-Propagative Transmission",
    "Circulative, Persistent-Propagative Transmission",
    "Persistent, circulative",
    "",
}
REQUIRED = ["Virus Name", "Virus TaxID", "Vector", "Vector TaxID",
            "DOI for Validation Virus-Insect Relationships", "Lineage"]


def rd(path):
    with io.open(path, encoding="utf-8-sig", newline="") as f:
        r = csv.DictReader(f, delimiter="\t")
        return r.fieldnames, list(r)


def main():
    lh, live = rd(LIVE)
    sh, supp = rd(SUPP)
    fail = []
    warn = []

    if lh != sh:
        fail.append("header differs from live table")
        print("live:", lh)
        print("supp:", sh)

    print("supplement rows %d / live rows %d / live viruses %d"
          % (len(supp), len(live), len({r["Virus Name"] for r in live})))

    ids = collections.Counter((r["Virus Name"].lower(), r["Vector TaxID"],
                               r["DOI for Validation Virus-Insect Relationships"].lower(),
                               (r.get("Host TaxID") or ""))
                              for r in supp)
    dup = [k for k, n in ids.items() if n > 1]
    if dup:
        fail.append("%d duplicated identities" % len(dup))
        for k in dup[:5]:
            print("  dup:", k)

    live_ids = {(r["Virus Name"].lower(), r["Vector TaxID"],
                 r["DOI for Validation Virus-Insect Relationships"].lower(),
                 (r.get("Host TaxID") or ""))
                for r in live}
    clash = [k for k in ids if k in live_ids]
    if clash:
        warn.append("%d identities already in the live table" % len(clash))

    for col in REQUIRED:
        blank = [r for r in supp if not (r.get(col) or "").strip()]
        if blank:
            fail.append("%d rows blank %s" % (len(blank), col))
    # Host columns follow the legacy convention: one row per (virus, vector, host).
    # They may be blank (the project library has no host record) but must never be
    # half-filled, and a filled Host TaxID must be numeric.
    half = [r["Virus Name"] for r in supp
            if bool((r.get("Virus Host") or "").strip())
            != bool((r.get("Host TaxID") or "").strip())]
    if half:
        fail.append("%d rows have host name and taxid disagreeing" % len(half))
        for v in half[:5]:
            print("  host half-filled:", v)
    bad_htax = [r["Virus Name"] for r in supp
                if (r.get("Host TaxID") or "").strip()
                and not (r["Host TaxID"].strip().isdigit())]
    if bad_htax:
        fail.append("%d Host TaxID values are not numeric" % len(bad_htax))
    no_host = len([r for r in supp if not (r.get("Host TaxID") or "").strip()])
    if no_host:
        warn.append("%d rows have no host record in the project library" % no_host)

    bad_lineage = []
    for r in supp:
        lin = r["Lineage"]
        if lin.startswith("Viruses") or ";" not in lin:
            bad_lineage.append(r["Virus Name"])
    if bad_lineage:
        fail.append("%d lineages malformed" % len(bad_lineage))
        for v in bad_lineage[:5]:
            print("  lineage:", v)

    fam_off = [r["Virus Name"] for r in supp
               if r["Virus Family"] and r["Virus Family"] not in r["Lineage"]]
    if fam_off:
        fail.append("%d rows where Virus Family absent from Lineage" % len(fam_off))
        for v in fam_off[:5]:
            print("  fam/lineage:", v)

    gen_off = [r["Virus Name"] for r in supp
               if r["Virus Genus"] and r["Virus Genus"] not in r["Lineage"]]
    if gen_off:
        warn.append("%d rows where Virus Genus absent from Lineage" % len(gen_off))

    bad_mode = collections.Counter(r["Virus Transmission Mode"] for r in supp
                                   if r["Virus Transmission Mode"] not in MODES)
    if bad_mode:
        fail.append("%d rows with an out-of-vocabulary transmission mode" % sum(bad_mode.values()))
        for k in list(bad_mode)[:5]:
            print("  mode:", repr(k))

    tdoi = [r for r in supp
            if (r["Virus Transmission Mode"] or "").strip()
            and not (r["DOI for Validation Virus Transmission Mode"] or "").strip()]
    if tdoi:
        fail.append("%d rows claim a mode without its DOI" % len(tdoi))

    print("\nvirus families (top 15):")
    for k, n in collections.Counter(r["Virus Family"] or "(blank)" for r in supp).most_common(15):
        print("  %-28s %d" % (k, n))
    print("\nvector families (top 15):")
    for k, n in collections.Counter(r["Vector Family"] for r in supp).most_common(15):
        print("  %-28s %d" % (k, n))
    print("\ntransmission modes:")
    for k, n in collections.Counter(r["Virus Transmission Mode"] or "(blank)" for r in supp).most_common():
        print("  %-52s %d" % (k, n))

    print("\nFAIL %d / WARN %d" % (len(fail), len(warn)))
    for f in fail:
        print("  FAIL", f)
    for w in warn:
        print("  WARN", w)
    return 1 if fail else 0


if __name__ == "__main__":
    sys.exit(main())
