#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Build a compact per-virus / per-host profile for the relations pages.

The /network/ and /relations/hosts/ tables are thin (name + count).  The
Explorer-style views need a few extra facts per virus and per host:

  virus: family/genus, plant-host count, cultivated-host count, crop
         categories it reaches, quarantine/regulated status + jurisdiction
         count, whether a vector relationship exists
  host : virus count, how many of them are quarantine-listed, how many are
         recorded on cultivated crops, which crop categories

Sources (all local):
  data/site/virus_host_full.json          complete virus<->host layer
  data/site/host_tree.json                host -> crop category / group
  data/site/coverage_matrix.json          family/genus, has_vector
  data/site/virus_regulatory_status.json  quarantine / regulated entries

Output:
  data/site/virus_profile_compact.json

Usage:
    python build_virus_profile_compact.py [--out ...]
"""
from __future__ import annotations

import argparse
import collections
import json
import os
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.normpath(os.path.join(HERE, "..", "..", "..", "..", ".."))
DATA = os.path.join(ROOT, "data", "site")

FULL = os.path.join(DATA, "virus_host_full.json")
TREE = os.path.join(DATA, "host_tree.json")
COVERAGE = os.path.join(DATA, "coverage_matrix.json")
REG = os.path.join(DATA, "virus_regulatory_status.json")
OUT = os.path.join(DATA, "virus_profile_compact.json")

# strongest status wins when a virus appears in several regulatory lists
STATUS_RANK = {
    "quarantine": 5,
    "regulated": 4,
    "rnqp": 3,
    "non_quarantine_regulated": 2,
    "official_control": 1,
    "eradicated": 1,
    "other": 0,
}
STATUS_SHORT = {
    "quarantine": "quarantine",
    "regulated": "regulated",
    "rnqp": "rnqp",
    "non_quarantine_regulated": "regulated",
    "official_control": "regulated",
    "eradicated": "regulated",
    "other": "",
}


def load(path):
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def host_categories(tree):
    """host -> (category, group) from the host tree (plant hosts only)."""
    out = {}
    for g in tree.get("groups", []):
        for c in g.get("children", []):
            fams = c.get("children") or [c]
            for f in fams:
                for h in f.get("hosts", []):
                    out[h["name"]] = (h.get("category") or "Wild / Other", g.get("name") or "")
    return out


def build(out_path=OUT):
    t0 = time.time()
    full = load(FULL)
    tree = load(TREE)
    coverage = {r["ictv_name"]: r for r in load(COVERAGE) if r.get("ictv_name")}
    reg = load(REG)
    hcat = host_categories(tree)

    # regulatory roll-up per virus
    reg_by_virus = {}
    for r in reg:
        name = (r.get("virus_ictv_name") or r.get("virus_name_raw") or "").strip()
        if not name:
            continue
        grp = r.get("status_group") or "other"
        e = reg_by_virus.setdefault(name, {"rank": -1, "status": "", "j": set()})
        if STATUS_RANK.get(grp, 0) > e["rank"]:
            e["rank"] = STATUS_RANK.get(grp, 0)
            e["status"] = STATUS_SHORT.get(grp, "") or grp
        iso = r.get("iso3") or r.get("jurisdiction_id")
        if iso:
            e["j"].add(iso)

    # virus aggregates from the full host layer
    vhosts = collections.defaultdict(list)
    for v, h, n, _src in full.get("pairs", []):
        if full["htax"].get(h, [""])[0] == "Plant":
            vhosts[v].append(h)

    viruses = {}
    hosts = {}
    for v, hs in vhosts.items():
        cov = coverage.get(v, {})
        cats = collections.Counter()
        ncu = 0
        for h in hs:
            cat, _grp = hcat.get(h, ("Wild / Other", ""))
            cats[cat] += 1
            if cat and cat != "Wild / Other":
                ncu += 1
        r = reg_by_virus.get(v)
        viruses[v] = {
            "f": cov.get("family") or "",
            "g": cov.get("genus") or "",
            "hs": cov.get("host_source") or "",
            "nh": len(hs),
            "ncu": ncu,
            "cats": [c for c in cats if c != "Wild / Other"][:4],
            "q": r["status"] if r else "",
            "qj": len(r["j"]) if r else 0,
            "v": 1 if cov.get("has_vector") else 0,
        }
        for h in hs:
            he = hosts.setdefault(h, {"nv": 0, "nq": 0, "ncu": 0, "cats": set()})
            he["nv"] += 1
            if r and r["status"]:
                he["nq"] += 1
            cat, _grp = hcat.get(h, ("Wild / Other", ""))
            if cat and cat != "Wild / Other":
                he["ncu"] += 1
                he["cats"].add(cat)

    for he in hosts.values():
        he["cats"] = sorted(he["cats"])[:4]

    payload = {
        "meta": {
            "generated": time.strftime("%Y-%m-%d %H:%M:%S"),
            "source": "virus_host_full.json + host_tree.json + coverage_matrix.json + virus_regulatory_status.json",
            "viruses": len(viruses),
            "hosts": len(hosts),
            "quarantine_viruses": sum(1 for x in viruses.values() if x["q"]),
            "note": (
                "v.* = virus profile: f family, g genus, hs host source (ictv/ncbi/other), "
                "nh plant-host count, ncu cultivated-host "
                "count, cats crop categories, q regulatory status (quarantine/regulated/rnqp), "
                "qj jurisdictions, v vector known. h.* = host profile: nv virus count, nq "
                "quarantine viruses, ncu crop viruses."
            ),
        },
        "v": viruses,
        "h": hosts,
    }
    with open(OUT, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(payload, fh, ensure_ascii=False, separators=(",", ":"))
    print("wrote %s (%.2f MB): %d viruses, %d hosts, %d with regulatory status (%.1fs)" % (
        os.path.relpath(out_path, ROOT), os.path.getsize(out_path) / 1e6,
        len(viruses), len(hosts), payload["meta"]["quarantine_viruses"], time.time() - t0))
    return 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=OUT)
    args = ap.parse_args()
    return build(args.out)


if __name__ == "__main__":
    raise SystemExit(main())
