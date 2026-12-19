# -*- coding: utf-8 -*-
"""Build the per-reference-sequence host source lookup.

Output: data/site/ref_host_source.json

Rule (3 values, matching the species-level host_source labels):
  ictv  : the reference record has VMR_Species populated, or its species name
          maps to a local coverage species whose host_source is ictv
  ncbi  : no ICTV match, but the record carries NCBI/GenBank host metadata
  other : neither

Kept as a lookup JSON so Plant_Virus_Ref.Info.tsv / *.Info.tsv retain their
existing columns; the reference table joins by Accession at display time.
"""
from __future__ import annotations

import csv
import json
import os
import re
import sys
import unicodedata
from collections import Counter, defaultdict
from datetime import datetime, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "data", "site")
OUT = os.path.join(DATA, "ref_host_source.json")
COVERAGE = os.path.join(ROOT, "src/tools/coverage_audit", "out", "coverage_matrix.tsv")
REF_NR = os.path.join(DATA, "Plant_Virus_Ref.nr.Info.tsv")
REF_INFO = os.path.join(DATA, "Plant_Virus_Ref.Info.tsv")
NAME_MAP = os.path.join(DATA, "name_mapping.tsv")
DIRECTORY = os.path.join(DATA, "virus_directory.json")
CROSSWALK = os.path.join(DATA, "species_crosswalk.tsv")


def norm_key(name: str) -> str:
    s = unicodedata.normalize("NFKD", str(name or "").lower())
    s = "".join(ch for ch in s if not unicodedata.combining(ch))
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


def read_tsv(path: str):
    with open(path, encoding="utf-8", errors="replace", newline="") as fh:
        yield from csv.DictReader(fh, delimiter="\t")


def build_maps():
    cov_map = {}
    if os.path.exists(COVERAGE):
        for r in read_tsv(COVERAGE):
            name = norm_key(r.get("ictv_name", ""))
            src = (r.get("host_source") or "").strip().lower()
            if name and src:
                cov_map[name] = src

    alias = {}
    if os.path.exists(NAME_MAP):
        for r in read_tsv(NAME_MAP):
            ictv = norm_key(r.get("ICTV_Name", ""))
            if ictv not in cov_map:
                continue
            for field in ("Lookup_Key", "Common_Name", "Abbreviation"):
                key = norm_key(r.get(field, ""))
                if key:
                    alias.setdefault(key, ictv)

    if os.path.exists(DIRECTORY):
        try:
            payload = json.load(open(DIRECTORY, encoding="utf-8"))
        except (OSError, ValueError):
            payload = {}
        for sp in payload.get("species", []):
            target = norm_key(sp.get("name", ""))
            if target not in cov_map:
                continue
            for value in sp.get("aliases", []) or []:
                key = norm_key(value)
                if key:
                    alias.setdefault(key, target)

    if os.path.exists(CROSSWALK):
        for r in read_tsv(CROSSWALK):
            target = norm_key(r.get("ictv_name", ""))
            if target not in cov_map:
                continue
            for value in re.split(r"[;|]", r.get("ncbi_names") or ""):
                key = norm_key(value)
                if key:
                    alias.setdefault(key, target)

    return cov_map, alias


def source_of(row, cov_map, alias):
    if (row.get("VMR_Species") or "").strip():
        return "ictv"
    for field in ("Species_ICTV", "Species_Canonical", "Species_NCBI"):
        key = norm_key(row.get(field, ""))
        if not key:
            continue
        if key in cov_map:
            return cov_map[key]
        target = alias.get(key)
        if target:
            return cov_map[target]
    if (row.get("Host") or "").strip():
        return "ncbi"
    return "other"


def main():
    cov_map, alias = build_maps()
    by_acc = {}
    counts = {}
    for label, path in (("ref_nr", REF_NR), ("ref", REF_INFO)):
        c = Counter()
        if not os.path.exists(path):
            counts[label] = {}
            continue
        for row in read_tsv(path):
            src = source_of(row, cov_map, alias)
            c[src] += 1
            acc = (row.get("Accession") or "").strip()
            if acc:
                by_acc.setdefault(acc, src)
        counts[label] = dict(c)

    payload = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "values": {
            "ictv": "matched to ICTV VMR MSL41 Host source",
            "ncbi": "latest NCBI update / GenBank metadata (not yet synced to ICTV VMR MSL41)",
            "other": "curated / literature / unknown host",
        },
        "counts": counts,
        "by_accession": by_acc,
    }
    tmp = OUT + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(payload, fh, ensure_ascii=False, separators=(",", ":"))
    os.replace(tmp, OUT)
    print("wrote %s (%d accessions) %s" % (OUT, len(by_acc), counts))


if __name__ == "__main__":
    main()
