# -*- coding: utf-8 -*-
"""Fetch NCBI Taxonomy names for gallery labels missing from the local
crosswalk, and cache them in data/site/photos_virus_ncbi.tsv.

Run once (or with --refresh to re-query):

    python fetch_ncbi_virus_names.py            # fills only missing rows
    python fetch_ncbi_virus_names.py --refresh  # re-queries every row

The build step (build_virus_canon.py) reads the cache offline, so deploys
never depend on NCBI being reachable.  Only rank == species hits are kept;
strain/isolate labels are queried through their strain-stripped base name.
"""
from __future__ import annotations

import argparse
import csv
import json
import logging
import os
import re
import sys
import time
import unicodedata
import urllib.parse
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
DATA = os.path.join(ROOT, "data", "site")
GALLERY = os.path.join(DATA, "unified_gallery.json")
CACHE = os.path.join(DATA, "photos_virus_ncbi.tsv")

sys.path.insert(0, HERE)
from build_virus_canon import SpeciesResolver, split_strain, is_junk, norm  # noqa: E402

EUTILS = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils"
log = logging.getLogger("ncbi_names")

# NCBI taxonomy carries environmental / placeholder nodes ("unidentified
# tobacco necrosis virus") that are ranked species but are not taxa we want
# to promote to a species chip.
_UNIDENTIFIED = ("unidentified", "uncultured", "unclassified", "environmental",
                 "synthetic", "artificial", "vector", "cloning")

# Book-source field fragments that will never be a taxon name; skipping them
# keeps the query set small (NCBI round-trips are slow from CN networks).
_FRAGMENT_RE = re.compile(
    r"abbreviation|acronym|description|quantification|accession|nucleotide|"
    r"sequence|phylogen|symptom|detection|primer|annotation|table|figure|"
    r"infect(ed|ion) of|isolated from|abstract|adaptation|actions against|"
    r"^aab\b|^a-z |references?\b|introduction|conclusion|summary",
    re.I,
)


# A virus name shape: starts capitalized, ends with virus/viroid/satellite
# optionally followed by a short strain token ("A", "X", "Mild").
_NAME_SHAPE = re.compile(
    r"^[A-Z][A-Za-z0-9'’.\- ]{2,70}"
    r"(?:virus|viroid|satellite)"
    r"(?:\s+[A-Z0-9]{1,4}|[\s\-]+[A-Za-z]{2,12})?$", re.I)
_STOP = re.compile(
    r"\b(of|in|to|and|the|with|from|for|into|using|used|based|against|without|"
    r"although|these|this|all|an|a|as|after|before|by|is|are|was|were|have|has|"
    r"between|among|during|both|its|their|levels|effects?|activity|represents?)\b",
    re.I)


def worth_querying(label: str) -> bool:
    s = (label or "").strip()
    if not s or "\n" in s or len(s) > 80 or len(s.split()) > 8:
        return False
    low = s.lower()
    if not any(t in low for t in ("virus", "viroid", "satellite")):
        return False
    if _STOP.search(s) or _FRAGMENT_RE.search(low):
        return False
    return bool(_NAME_SHAPE.match(s))


def _get(url: str):
    req = urllib.request.Request(url, headers={"User-Agent": "plant-virus-db/1.0 (photo naming)"})
    with urllib.request.urlopen(req, timeout=10) as r:
        return json.loads(r.read().decode("utf-8"))


def esearch_taxid(term: str):
    url = f"{EUTILS}/esearch.fcgi?db=taxonomy&retmode=json&term=" + urllib.parse.quote(f'"{term}"[All Names]')
    try:
        d = _get(url)
    except Exception as e:  # noqa: BLE001
        log.warning("esearch failed for %r: %s", term, e)
        return None
    ids = (d.get("esearchresult") or {}).get("idlist") or []
    return ids[0] if ids else None


def esummary_taxon(taxid: str):
    url = f"{EUTILS}/esummary.fcgi?db=taxonomy&retmode=json&id=" + urllib.parse.quote(taxid)
    try:
        d = _get(url)
    except Exception as e:  # noqa: BLE001
        log.warning("esummary failed for %s: %s", taxid, e)
        return None
    res = (d.get("result") or {}).get(taxid) or {}
    return {
        "sci": (res.get("scientificname") or "").strip(),
        "rank": (res.get("rank") or "").strip().lower(),
        "taxid": taxid,
    }


def write_cache(rows):
    tmp = CACHE + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["label", "label_norm", "sci_name", "taxid", "rank"],
                           delimiter="\t", lineterminator="\n")
        w.writeheader()
        for k in sorted(rows):
            w.writerow(rows[k])
    os.replace(tmp, CACHE)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--refresh", action="store_true", help="re-query existing rows too")
    ap.add_argument("--delay", type=float, default=0.35, help="seconds between requests per worker")
    ap.add_argument("--workers", type=int, default=6, help="parallel eutils workers")
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

    res = SpeciesResolver()
    with open(GALLERY, encoding="utf-8") as f:
        gallery = json.load(f)

    # Collect unresolved labels and their strain-stripped bases.
    wanted = {}
    for rec in gallery:
        raw = rec.get("virus_raw") or rec.get("virus_latin") or rec.get("virus") or ""
        if not raw or is_junk(raw):
            continue
        if res.resolve(raw)[0]:
            continue
        if worth_querying(raw):
            wanted.setdefault(norm(raw), raw)
        for base, _ in split_strain(raw):
            if (worth_querying(base) and not res.resolve(base)[0]
                    and not is_junk(base)):
                wanted.setdefault(norm(base), base)

    existing = {}
    if os.path.exists(CACHE):
        with open(CACHE, encoding="utf-8") as f:
            for row in csv.DictReader(f, delimiter="\t"):
                existing[row.get("label_norm") or norm(row.get("label"))] = row

    todo = [(k, v) for k, v in sorted(wanted.items()) if args.refresh or k not in existing]
    log.info("unresolved labels: %d | cached: %d | to query: %d",
             len(wanted), len(existing), len(todo))

    out_rows = {} if args.refresh else dict(existing)
    hit = miss = 0

    def query_one(item):
        key, label = item
        taxid = esearch_taxid(label)
        time.sleep(args.delay * 0.4)
        row = {"label": label, "label_norm": key, "sci_name": "", "taxid": "", "rank": ""}
        if taxid:
            info = esummary_taxon(taxid)
            time.sleep(args.delay * 0.4)
            sci = (info or {}).get("sci", "")
            sci_low = sci.lower()
            rank = (info or {}).get("rank", "")
            # NCBI keeps some real virus names as isolate/strain nodes; accept
            # those only when the returned name equals the queried label
            # (norm-insensitive), which blocks abbreviation mis-hits.
            same_name = sci and norm(sci) == key
            if (sci and same_name and rank in ("species", "isolate", "strain")
                    and not any(sci_low.startswith(p) for p in _UNIDENTIFIED)):
                row.update(sci_name=sci, taxid=info["taxid"], rank=rank)
        return key, row

    from concurrent.futures import ThreadPoolExecutor
    workers = max(1, int(getattr(args, "workers", 6)))
    with ThreadPoolExecutor(max_workers=workers) as ex:
        for i, (key, row) in enumerate(ex.map(query_one, todo), 1):
            out_rows[key] = row
            if row["sci_name"]:
                hit += 1
            else:
                miss += 1
            if i % 20 == 0:
                write_cache(out_rows)
                log.info("  %d/%d (hit %d / miss %d)", i, len(todo), hit, miss)

    write_cache(out_rows)
    log.info("cache written: %s (%d rows; this run: %d species hits / %d misses)",
             CACHE, len(out_rows), hit, miss)


if __name__ == "__main__":
    main()
