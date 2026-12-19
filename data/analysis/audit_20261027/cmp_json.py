# -*- coding: utf-8 -*-
"""Print the before/after numbers for the fix report (reads the two JSON snapshots)."""
import json
import sys

sys.stdout.reconfigure(encoding="utf-8")
old = json.load(open("8.plant-insect/virus_vector_merged.json.bak_doi_20261027", encoding="utf-8"))
new = json.load(open("8.plant-insect/virus_vector_merged.json", encoding="utf-8"))


def dois(d):
    out = {}
    for v in d["viruses"]:
        s = set()
        for rel in v["relationships"]:
            if "doi_insect_all" in rel:
                s.update(x for x in rel["doi_insect_all"] if x)
            elif rel.get("doi_insect"):
                s.add(rel["doi_insect"])
        out[v["canonical_name"]] = s
    return out


def extra_dois(d):
    return sum(len(r.get("doi_insect_all") or []) - 1 for v in d["viruses"]
               for r in v["relationships"] if len(r.get("doi_insect_all") or []) > 1)


o, n = dois(old), dois(new)
grew = [k for k in n if len(n[k]) > len(o.get(k, set()))]
print("viruses whose DOI set grew:", len(grew))
print("viruses with >=2 distinct insect DOIs: old %d -> new %d"
      % (sum(1 for v in o.values() if len(v) > 1), sum(1 for v in n.values() if len(v) > 1)))
print("extra DOIs kept inside multi-DOI relationships: %d" % extra_dois(new))
print("viruses with no DOI at all: old %d -> new %d"
      % (sum(1 for v in o.values() if not v), sum(1 for v in n.values() if not v)))
print("stats old:", json.dumps(old["stats"], ensure_ascii=False))
print("stats new:", json.dumps(new["stats"], ensure_ascii=False))
print("rels with >1 doi (old):", sum(1 for v in old["viruses"] for r in v["relationships"]
                                     if len(r.get("doi_insect_all") or []) > 1))
print("virus entries old/new:", len(old["viruses"]), len(new["viruses"]))
print("total insect-DOI entries old %d -> new %d"
      % (sum(len(v) for v in o.values()), sum(len(v) for v in n.values())))
