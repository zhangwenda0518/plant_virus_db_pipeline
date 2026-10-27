# -*- coding: utf-8 -*-
"""Pre-merge gate: every row's own evidence sentence must support that row.

The sidecar `supplement_evidence.tsv` stores, for each row, the sentence the extractor
used. This checks the pairing offline: the sentence must still carry a directional
transmission relation, and it must name the vector -- the species for a species-level
row, the guild word for a family-level row. Rows that fail are printed with the sentence
so they can be judged, and the exit code is 1 when any row fails.
"""
import collections
import csv
import io
import os
import re
import sys

import vipmine as V

HERE = os.path.dirname(os.path.abspath(__file__))
ROWS = os.path.join(HERE, "supplement_rows.tsv")
EVID = os.path.join(HERE, "supplement_evidence.tsv")

FAMILY_WORD = {
    "Aphididae": r"aphid",
    "Aleyrodidae": r"whitefl",
    "Thripidae": r"thrip",
    "Cicadellidae": r"leafhopper",
    "Delphacidae": r"planthopper",
    "Membracidae": r"treehopper",
    "Psyllidae": r"psyllid",
    "Triozidae": r"psyllid|triozid",
    "Pseudococcidae": r"mealybug",
    "Chrysomelidae": r"beetle|weevil|chrysomelid",
    "Coccinellidae": r"ladybird|ladybug|coccinellid|beetle",
    "Scarabaeidae": r"scarab|beetle",
    "Eriophyidae": r"mite|eriophyid",
    "Tenuipalpidae": r"mite|tenuipalpid",
    "Tetranychidae": r"spider mite|tetranychid|mite",
    "Longidoridae": r"nematode",
    "Trichodoridae": r"nematode|Trichodorus|Paratrichodorus",
    "Olpidiaceae": r"Olpidium",
    "Plasmodiophoridae": r"Polymyxa|Spongospora",
    "Synchytriaceae": r"Synchytrium",
    "Physodermataceae": r"Physoderma",
}


def norm(s):
    s = re.sub(r"\s+", " ", s or "")
    return s.strip().lower()


def main():
    rows = list(csv.DictReader(io.open(ROWS, encoding="utf-8-sig", newline=""), delimiter="\t"))
    ev = list(csv.DictReader(io.open(EVID, encoding="utf-8-sig", newline=""), delimiter="\t"))
    idx = collections.defaultdict(list)
    for e in ev:
        idx[(e["Virus Name"], e["Vector TaxID"], e["DOI"])].append(e)

    fail = collections.Counter()
    examples = collections.defaultdict(list)
    for r in rows:
        key = (r["Virus Name"], r["Vector TaxID"],
               r["DOI for Validation Virus-Insect Relationships"])
        cand = idx.get(key) or []
        sent = " ".join(norm(e.get("Evidence Sentence")) for e in cand)
        vfam = r["Vector Family"]
        species = vfam and not (r["Vector Genus"] or "").strip() is False
        if not sent:
            fail["no evidence sentence"] += 1
            examples["no evidence sentence"].append((r["Virus Name"], r["Vector"]))
            continue
        if not (V.TRANSMIT_REL.search(sent) or V.ATTRIB.search(sent)):
            fail["sentence has no transmission relation"] += 1
            examples["sentence has no transmission relation"].append(
                (r["Virus Name"], r["Vector"], sent[:150]))
            continue
        vector = r["Vector"]
        genus = (r["Vector Genus"] or "").strip()
        if genus:                                   # species-level row
            # accept a spelling variant: the paper may use an older epithet
            # ("Trialeurodes abutilonea" for NCBI's "Trialeurodes abutiloneus")
            bits = vector.lower().split()
            alt = bits[0] + r"\s+" + re.escape(bits[1][:5]) if len(bits) > 1 else re.escape(bits[0])
            if not re.search(alt, sent):
                fail["species row: vector not named in evidence"] += 1
                examples["species row: vector not named in evidence"].append(
                    (r["Virus Name"], vector, sent[:150]))
        else:                                       # family-level row
            word = FAMILY_WORD.get(vfam)
            if word and not re.search(word, sent, re.I):
                fail["family row: guild word absent from evidence"] += 1
                examples["family row: guild word absent from evidence"].append(
                    (r["Virus Name"], vfam, sent[:150]))

    print("rows %d / evidence entries %d" % (len(rows), len(ev)))
    if not fail:
        print("PASS every row's evidence carries a relation and names its vector")
        return 0
    print("FAIL")
    for k, n in fail.most_common():
        print("  %-46s %d" % (k, n))
        for e in examples[k][:6]:
            print("      ", " | ".join(x for x in e if x))
    return 1


if __name__ == "__main__":
    sys.exit(main())
