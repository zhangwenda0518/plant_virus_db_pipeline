# -*- coding: utf-8 -*-
"""Final integrity report on the live virus-vector-host table (read only)."""
import collections
import csv
import io
import os

HERE = os.path.dirname(os.path.abspath(__file__))
LIVE = os.path.normpath(os.path.join(HERE, "..", "virus_vector_host.tsv"))
BASE = LIVE + ".bak_before_supplement"

COLS = ["Virus Family", "Virus Genus", "Virus Name", "Virus TaxID", "Vector Order",
        "Vector Family", "Vector Genus", "Vector", "Vector TaxID", "Virus Host",
        "Host TaxID", "DOI for Validation Virus-Insect Relationships",
        "Virus Transmission Mode", "DOI for Validation Virus Transmission Mode", "Lineage"]
MODES = {"Circulative, Persistent Non-Propagative Transmission",
         "Circulative, Persistent-Propagative Transmission",
         "Non-Persistent Transmission",
         "Non-Circulative, Semi-Persistent Transmission",
         "Persistent, circulative", "NA", ""}
REQ = ["Virus Name", "Virus TaxID", "Vector", "Vector TaxID", "Vector Family",
       "DOI for Validation Virus-Insect Relationships", "Lineage"]


def rd(p):
    return list(csv.DictReader(io.open(p, encoding="utf-8-sig"), delimiter="\t"))


live = rd(LIVE)
base = rd(BASE)
print("live rows %d  base rows %d  appended %d" % (len(live), len(base), len(live) - len(base)))
assert list(live[0].keys()) == COLS, "column drift"
print("columns identical to the 15-column schema: True")

basekeys = {(r["Virus Name"], r["Vector TaxID"],
             r["DOI for Validation Virus-Insect Relationships"], r["Host TaxID"])
            for r in base}
new = [r for r in live
       if (r["Virus Name"], r["Vector TaxID"],
           r["DOI for Validation Virus-Insect Relationships"], r["Host TaxID"]) not in basekeys]
print("appended rows %d  base rows untouched %d" % (len(new), len(live) - len(new)))

ids = collections.Counter((r["Virus Name"].lower(), r["Vector TaxID"],
                           r["DOI for Validation Virus-Insect Relationships"].lower(),
                           r["Host TaxID"]) for r in live)
print("duplicate identities:", sum(1 for k, n in ids.items() if n > 1))

for c in REQ:
    blanks = [r for r in live if not (r.get(c) or "").strip()]
    if blanks:
        print("  BLANK %s: %d" % (c, len(blanks)))
bad = [r["Virus Name"] for r in live
       if r["Virus Transmission Mode"] not in MODES]
print("rows with an out-of-vocabulary mode:", len(bad))
half = [r for r in live
        if bool((r.get("Virus Host") or "").strip()) != bool((r.get("Host TaxID") or "").strip())]
print("rows with half-filled host columns:", len(half))
badh = [r for r in new if r["Host TaxID"].strip() and not r["Host TaxID"].strip().isdigit()]
print("appended rows with a non-numeric Host TaxID:", len(badh))
badlin = [r["Virus Name"] for r in live if ";" not in r["Lineage"]]
print("rows with a lineage lacking rank separators:", len(badlin))
famoff = [r for r in new if r["Virus Family"] and r["Virus Family"] not in r["Lineage"]]
print("appended rows whose Virus Family is absent from Lineage:", len(famoff))
mdoff = [r for r in new if r["Virus Transmission Mode"] and
         not r["DOI for Validation Virus Transmission Mode"]]
print("appended mode rows without a transmission DOI:", len(mdoff))

print()
print("viruses %d  vectors %d  virus families %d  vector families %d  orders %d"
      % (len({r["Virus Name"] for r in live}), len({r["Vector"] for r in live}),
         len({r["Virus Family"] for r in live}),
         len({r["Vector Family"] for r in live}), len({r["Vector Order"] for r in live})))
print("appended: viruses %d  virus-host pairs %d  with host %d"
      % (len({r["Virus Name"] for r in new}),
         len({(r["Virus Name"], r["Virus Host"]) for r in new if r["Virus Host"]}),
         len([r for r in new if r["Host TaxID"]])))
print("appended vector families:",
      collections.Counter(r["Vector Family"] for r in new).most_common(10))
print("appended vector orders:",
      collections.Counter(r["Vector Order"] for r in new).most_common(10))
print("modes (whole table):",
      collections.Counter(r["Virus Transmission Mode"] or "(blank)" for r in live).most_common(8))
