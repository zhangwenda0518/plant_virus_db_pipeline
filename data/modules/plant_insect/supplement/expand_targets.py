# -*- coding: utf-8 -*-
"""Expand targets_priority.json from the 933 high-value targets to all 4,084 eligible ones.

targets_priority.json is a hard filter inside load_targets(), so the second batch can only
run by growing the list. The old 933 are kept first so the already-worked set stays
recognisable, then the remainder is appended in the loader's own sort order.
"""
import csv
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
PF = os.path.join(HERE, "targets_priority.json")
UNI = os.path.join(HERE, "universe_project.tsv")

sys.path.insert(0, HERE)
from run_supplement import NONPLANT_NAME_RE  # noqa: E402

old = json.load(open(PF, encoding="utf-8"))
rows = list(csv.DictReader(open(UNI, encoding="utf-8"), delimiter="\t"))

elig = []
for r in rows:
    if r["coverage"] == "real_rel" or r["nonvector_family"] == "1":
        continue
    if NONPLANT_NAME_RE.search(r["species"]) or NONPLANT_NAME_RE.search(r["search_name"]):
        continue
    if not r["family"] and not r["taxid"]:
        continue
    elig.append(r)

order = {"wur_only": 0, "unstudied": 1, "nothing": 2}
elig.sort(key=lambda r: (order.get(r["coverage"], 3), -int(r["wur_refs"] or 0),
                         r["family"], r["species"]))

species = [r["species"] for r in elig]
missing_old = [s for s in old if s not in set(species)]
if missing_old:
    sys.exit("refusing to run: %d entries of the old list are no longer eligible, e.g. %r"
             % (len(missing_old), missing_old[:3]))

new = list(old) + [s for s in species if s not in set(old)]
json.dump(new, open(PF, "w", encoding="utf-8"), ensure_ascii=False, indent=0)

import collections
cov = {r["species"]: r["coverage"] for r in elig}
print("old: %d  ->  new: %d" % (len(old), len(new)))
print("coverage:", dict(collections.Counter(cov[s] for s in new)))
