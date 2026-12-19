# -*- coding: utf-8 -*-
"""Harvest virus/viroid entries from the QPests country regulated-list pages.

QPests (https://qpests.insect-genome.com) exposes, per country, a filterable
"Regulated List" whose Category includes "Viruses/Viroids".  This script pulls
that filtered table for the registered jurisdictions, keeps the raw rows, and
writes a manifest with the country metadata and regulation-file links.

The output is an index into the source; the curated statuses.tsv is produced by
import_qpests.py, which records the exact source URL and retrieval date.

Usage:
  python src/knowledge/quarantine_registry/harvest_qpests.py
  python src/knowledge/quarantine_registry/harvest_qpests.py --only ARG,CHL
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import re
import sys
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "out", "qpests")
DATA = os.path.join(HERE, "data", "qpests")
BASE = "https://qpests.insect-genome.com"
UA = "PlantVirusDB-qpests-harvest/1.0 (+regulatory provenance index)"
CATEGORY = "Viruses/Viroids"

# QPests country id -> (iso3, registered name).  Only NPPOs registered in
# data/jurisdictions.tsv with coverage == source-linked are listed here.
COUNTRIES = {
    9: ("ARG", "Argentina"),
    11: ("AUS", "Australia"),
    15: ("BGD", "Bangladesh"),
    19: ("BRA", "Brazil"),
    25: ("CHL", "Chile"),
    127: ("COL", "Colombia"),
    34: ("ECU", "Ecuador"),
    35: ("EGY", "Egypt"),
    54: ("IND", "India"),
    55: ("IDN", "Indonesia"),
    150: ("ISR", "Israel"),
    125: ("KEN", "Kenya"),
    68: ("MYS", "Malaysia"),
    73: ("MEX", "Mexico"),
    132: ("MAR", "Morocco"),
    80: ("NZL", "New Zealand"),
    85: ("PAK", "Pakistan"),
    90: ("PER", "Peru"),
    91: ("PHL", "Philippines"),
    96: ("RUS", "Russian Federation"),
    123: ("SAU", "Saudi Arabia"),
    133: ("ZAF", "South Africa"),
    109: ("THA", "Thailand"),
    113: ("TUR", "Turkey"),
    115: ("UKR", "Ukraine"),
    116: ("GBR", "United Kingdom"),
    120: ("VNM", "Viet Nam"),
}


def fetch(url, tries=4, timeout=45):
    last = None
    for i in range(tries):
        req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "text/html,*/*"})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.read().decode("utf-8", "replace")
        except Exception as exc:  # noqa: BLE001 - record and retry
            last = exc
            time.sleep(1.5 * (i + 1))
    raise last


def clean(cell):
    text = re.sub(r"\s+", " ", cell)
    return text.strip()


def parse_table(html):
    """Return (headers, rows) from the first data table on the page."""
    from bs4 import BeautifulSoup
    soup = BeautifulSoup(html, "lxml")
    table = soup.find("table")
    if not table:
        return [], []
    trs = table.find_all("tr")
    headers = [clean(c.get_text(" ", strip=True)) for c in trs[0].find_all(["th", "td"])]
    rows = []
    for tr in trs[1:]:
        cells = [clean(c.get_text(" ", strip=True)) for c in tr.find_all("td")]
        if cells:
            rows.append(cells)
    return headers, rows


def parse_total(html):
    m = re.search(r"Total:\s*</?[^>]*>\s*([0-9,]+)", html)
    if m:
        return int(m.group(1).replace(",", ""))
    text = re.sub(r"<[^>]+>", " ", html)
    m = re.search(r"Total:\s*([0-9,]+)", text)
    return int(m.group(1).replace(",", "")) if m else None


def parse_country_meta(html):
    """Pull regulation-file links and headline statistics from a country page."""
    from bs4 import BeautifulSoup
    soup = BeautifulSoup(html, "lxml")
    files = []
    for a in soup.find_all("a", href=True):
        href = a["href"]
        if href.startswith("/media/legislation/"):
            files.append({"url": BASE + href, "text": clean(a.get_text(" ", strip=True))})
    text = soup.get_text("\n", strip=True)
    meta = {}
    for label, key in [
        ("Pests Affecting This Country/Region", "pests_affecting"),
        ("Pests on Regulated List", "pests_on_regulated_list"),
        ("Notifications Count", "notifications"),
        ("Regulation Files", "regulation_files"),
    ]:
        m = re.search(re.escape(label) + r"\s*\n\s*([0-9,]+)", text)
        if m:
            meta[key] = int(m.group(1).replace(",", ""))
    return meta, files


def write_tsv(path, headers, rows):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh, delimiter="\t", lineterminator="\n")
        w.writerow(headers)
        w.writerows(rows)
    os.replace(tmp, path)


def harvest(country_id, iso3, name):
    meta_html = fetch("%s/countries/%d/" % (BASE, country_id))
    meta, files = parse_country_meta(meta_html)
    headers = []
    rows = []
    page = 1
    total = None
    while True:
        qs = urllib.parse.urlencode({"category": CATEGORY, "page": page})
        url = "%s/countries/%d/regulated-list/?%s" % (BASE, country_id, qs)
        html = fetch(url)
        if total is None:
            total = parse_total(html)
        h, page_rows = parse_table(html)
        if not headers:
            headers = h
        if not page_rows:
            break
        rows.extend(page_rows)
        page += 1
        if total is not None and len(rows) >= total:
            break
        if page > 200:
            break
        time.sleep(0.4)
    # De-duplicate by pest name (some tables repeat a taxon across status rows).
    seen = set()
    unique = []
    for row in rows:
        key = row[0] if row else ""
        if key in seen:
            continue
        seen.add(key)
        unique.append(row)
    return {
        "country_id": country_id,
        "iso3": iso3,
        "country": name,
        "fetched_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "source_url": "%s/countries/%d/regulated-list/" % (BASE, country_id),
        "category_filter": CATEGORY,
        "total_reported": total,
        "rows_harvested": len(unique),
        "headers": headers,
        "regulation_files": files,
        "meta": meta,
    }, unique


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", help="comma-separated ISO3 list")
    ap.add_argument("--sleep", type=float, default=1.0)
    args = ap.parse_args()
    only = {x.strip().upper() for x in args.only.split(",")} if args.only else None

    os.makedirs(OUT, exist_ok=True)
    os.makedirs(DATA, exist_ok=True)
    manifest = []
    for cid, (iso3, name) in COUNTRIES.items():
        if only and iso3 not in only:
            continue
        try:
            meta, rows = harvest(cid, iso3, name)
            # QPests returns 6 columns; keep only rows with a non-empty name.
            rows = [r for r in rows if r and r[0]]
            path = os.path.join(DATA, "%s_viruses_viroids.tsv" % iso3)
            write_tsv(path, ["pest", "quarantine_status", "phylum", "class", "category", "year_added"], rows)
            meta["file"] = os.path.relpath(path, HERE)
            meta["ok"] = True
            print("%-4s id=%-4d %4d rows (reported %s) files=%d"
                  % (iso3, cid, len(rows), meta.get("total_reported"), len(meta["regulation_files"])))
        except Exception as exc:  # noqa: BLE001 - one country must not abort the batch
            meta = {"country_id": cid, "iso3": iso3, "country": name, "ok": False,
                    "error": "%s: %s" % (type(exc).__name__, exc),
                    "fetched_at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
            print("%-4s id=%-4d ERROR %s" % (iso3, cid, exc), file=sys.stderr)
        manifest.append(meta)
        time.sleep(args.sleep)

    out_path = os.path.join(OUT, "harvest_manifest.json")
    tmp = out_path + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
        json.dump({"generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                   "base": BASE, "category": CATEGORY, "countries": manifest},
                  fh, ensure_ascii=False, indent=2)
        fh.write("\n")
    os.replace(tmp, out_path)
    ok = sum(1 for m in manifest if m.get("ok"))
    print("\n%d/%d countries ok; wrote %s" % (ok, len(manifest), os.path.relpath(out_path, HERE)))
    return 0 if ok == len(manifest) else 2


if __name__ == "__main__":
    raise SystemExit(main())
