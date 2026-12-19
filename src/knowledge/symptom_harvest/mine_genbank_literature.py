# -*- coding: utf-8 -*-
"""GenBank-linked literature → figures.

For every photo-less species: take its GenBank accessions, efetch the GenBank
XML, read the linked PubMed ID / reference title, resolve the DOI, then reuse
the publisher routers (Springer PDF, PLOS, Frontiers).

This catches papers whose title does NOT contain the virus name (the earlier
Crossref-title approach missed them).

Usage:
    python mine_genbank_literature.py --limit 500 --tag gb500
    python mine_genbank_literature.py --limit 0 --tag gb_all
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import re
import sqlite3
import sys
import time
from pathlib import Path

import requests

WORK = Path(__file__).resolve().parent
sys.path.insert(0, str(WORK))
import mine_crossref_literature as CR  # noqa: E402
import common as C  # noqa: E402

REPO = WORK.parent.parent.parent
SEQDB = REPO / "src/web/api_gateway/cache/ds_reference.sequences.db"
XW = REPO / "data/site/species_crosswalk.tsv"
GALLERY = REPO / "data/site/unified_gallery.json"
OUT = WORK / "out" / "genbank"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/157.0.0.0 Safari/537.36")
EUTILS = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi"


def load_targets(limit):
    xw = {}
    for r in csv.DictReader(open(XW, encoding="utf-8"), delimiter="\t"):
        n = (r.get("ictv_name") or "").strip()
        if (r.get("in_photo_db") or "0") not in ("0", ""):
            continue
        if " " not in n or not re.search(r"(virus|viroid)(?:\s+\d+)?$", n, re.I):
            continue
        if re.search(r"unidentified|unclassified|uncultured|satellite", n, re.I):
            continue
        xw[n] = r
    gal = json.load(open(GALLERY, encoding="utf-8"))
    have = {r.get("virus_canon") for r in gal if r.get("virus_canon")}
    names = [n for n in xw if n not in have]
    names.sort(key=lambda n: -(int(xw[n].get("ref_records") or 0)))
    names = names[:limit] if limit else names

    con = sqlite3.connect(SEQDB)
    accs = {}
    for name in names:
        rows = con.execute(
            "select Accession from t where Species_ICTV=? limit 2", (name,)).fetchall()
        if rows:
            accs[name] = [r[0] for r in rows]
    con.close()
    return [(n, accs[n]) for n in names if n in accs]


def efetch_refs(accessions):
    """accession -> {'pmid':..., 'title':...} using one combined efetch."""
    out = {}
    for i in range(0, len(accessions), 150):
        batch = accessions[i:i + 150]
        try:
            r = requests.get(EUTILS, timeout=90, headers={"User-Agent": UA},
                             params={"db": "nuccore", "id": ",".join(batch),
                                     "retmode": "xml"})
            if r.status_code != 200:
                continue
            text = r.text
        except Exception:  # noqa: BLE001
            continue
        # split per accession via GBSeq_accession-version
        for m in re.finditer(r"<GBSeq>(.*?)</GBSeq>", text, re.S):
            block = m.group(1)
            acc = re.search(r"<GBSeq_accession-version>([^<]+)", block)
            if not acc:
                continue
            ref = re.search(r"<GBReference>(.*?)</GBReference>", block, re.S)
            if not ref:
                continue
            rb = ref.group(1)
            pmid = re.search(r"<GBReference_pubmed>(\d+)</GBReference_pubmed>", rb)
            title = re.search(r"<GBReference_title>([^<]+)</GBReference_title>", rb)
            out[acc.group(1)] = {
                "pmid": pmid.group(1) if pmid else "",
                "title": re.sub(r"\s+", " ", title.group(1)).strip() if title else "",
            }
    return out


def doi_for_pmid(pmid):
    if not pmid:
        return ""
    try:
        r = requests.get("https://www.ebi.ac.uk/europepmc/webservices/rest/search",
                         timeout=40, headers={"User-Agent": UA},
                         params={"query": f"EXT_ID:{pmid}", "format": "json",
                                 "resultType": "core", "pageSize": 1})
        if r.status_code == 200:
            res = (r.json().get("resultList") or {}).get("result") or []
            if res:
                return (res[0].get("doi") or "").lower()
    except Exception:  # noqa: BLE001
        pass
    return ""


def doi_for_title(title):
    if not title:
        return ""
    try:
        r = requests.get("https://api.crossref.org/works", timeout=40,
                         headers={"User-Agent": UA},
                         params={"query.bibliographic": title[:200], "rows": 1,
                                 "select": "DOI,title", "mailto": CR.MAIL})
        items = (r.json().get("message") or {}).get("items") or []
        if items:
            return (items[0].get("DOI") or "").lower()
    except Exception:  # noqa: BLE001
        pass
    return ""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=500)
    ap.add_argument("--tag", default="gb")
    args = ap.parse_args()

    OUT.mkdir(parents=True, exist_ok=True)
    out_path = OUT / f"genbank_{args.tag}.jsonl"
    targets = load_targets(args.limit)
    print(f"species with accessions: {len(targets)}")
    all_acc = [a for _, accs in targets for a in accs]
    refs = efetch_refs(all_acc)
    print(f"accessions with references: {len(refs)}")

    sess = C.session()
    seen = set()
    n_img = n_sp = 0
    blocked = 0
    with open(out_path, "w", encoding="utf-8") as out:
        for i, (name, accs) in enumerate(targets, 1):
            got = 0
            for acc in accs:
                ref = refs.get(acc) or {}
                doi = doi_for_pmid(ref.get("pmid")) or doi_for_title(ref.get("title"))
                if not doi:
                    continue
                if doi.startswith("10.1007/"):
                    recs = CR.from_springer(doi, name)
                elif doi.startswith("10.1371/"):
                    recs = CR.from_plos(doi, name, sess)
                elif doi.startswith("10.3389/"):
                    recs = CR.from_frontiers(doi, name, sess)
                else:
                    blocked += 1
                    continue
                for r in recs:
                    if r["image"] in seen:
                        continue
                    seen.add(r["image"])
                    r["title"] = (ref.get("title") or "")[:300]
                    out.write(json.dumps(r, ensure_ascii=False) + "\n")
                    out.flush()
                    n_img += 1
                    got += 1
            if got:
                n_sp += 1
            if i % 10 == 0 or got:
                print(f"  {i}/{len(targets)} {name[:42]:42s} +{got} (species {n_sp}, imgs {n_img}, blocked {blocked})",
                      flush=True)
            time.sleep(0.2)
    print(f"done: species {n_sp} | images {n_img} | blocked DOIs {blocked}")
    print("out:", out_path)


if __name__ == "__main__":
    main()
