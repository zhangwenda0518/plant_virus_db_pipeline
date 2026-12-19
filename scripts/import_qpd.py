# -*- coding: utf-8 -*-
"""Import QPD's public virus/viroid taxon list and country source index.

QPD is used here as a benchmark/discovery layer, not as a replacement for our
official-text regulatory registry. The importer keeps QPD names/URLs and file
links, and records retrieval timestamps. It does not copy QPD's curated status
values into data/statuses.tsv.

Usage:
  python scripts/import_qpd.py
  python scripts/import_qpd.py --country-files
"""
from __future__ import annotations

import argparse
import html
import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
import sys
from datetime import datetime, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src/knowledge/outbreak_context"))
import normalize  # noqa: E402

OUTDIR = os.path.join(ROOT, "data", "site")
BASE = "https://qpests.insect-genome.com"
UA = "PlantVirusDB-QPD-benchmark/1.0 (+public QPD pages; cite QPD)"
VIRUS_CATEGORY = "Viruses/Viroids"


def get(url, timeout=40):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "text/html"})
    return urllib.request.urlopen(req, timeout=timeout).read().decode("utf-8", "ignore")


def clean(s):
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", s or ""))).strip()


def parse_rows(s, min_cells=6):
    out = []
    for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", s, re.S):
        cells = [clean(c) for c in re.findall(r"<td[^>]*>(.*?)</td>", tr, re.S)]
        if len(cells) >= min_cells:
            href = ""
            m = re.search(r'href="([^"]+)"', tr)
            if m:
                href = html.unescape(m.group(1))
            out.append((cells, href))
    return out


def canonical_pest_url(href):
    if not href:
        return ""
    p = urllib.parse.urlparse(href)
    path = p.path
    if not path.startswith("/pests/"):
        return ""
    return urllib.parse.urljoin(BASE, path)


def load_local_directory():
    path = os.path.join(OUTDIR, "virus_directory.json")
    if not os.path.exists(path):
        return {}
    data = json.load(open(path, encoding="utf-8"))
    idx = {}
    for s in data.get("species", []):
        rec = {"name": s["name"], "url": s.get("url", ""), "family": s.get("family", "")}
        for v in [s.get("name")] + (s.get("aliases") or []):
            k = normalize.norm_key(v)
            if k:
                idx.setdefault(k, rec)
    return idx


def qpd_viral(t):
    phylum = (t.get("qpd_phylum") or "").lower()
    return phylum not in ("ascomycota", "microsporidia")


# QPD's Viruses/Viroids category also contains a few animal/insect viruses and
# non-viral contaminants.  They stay in the QPD benchmark index (100% of the
# public list) but are flagged so plant-scope counts are not inflated.
ANIMAL_VIRUSES = {
    "bombyx mori cypovirus 1",
    "infectious flacherie virus",
    "kashmir bee virus",
    "sacbrood virus",
    "sheeppox virus",
}


def qpd_plant_scope(t):
    if not t.get("qpd_is_viral"):
        return "nonviral"
    if (t.get("qpd_name") or "").strip().lower() in ANIMAL_VIRUSES:
        return "animal_virus"
    return "plant_virus"


def local_lookup(name, common, idx):
    """Match a QPD name to our local species directory.

    Returns (match_kind, basis, canonical, local_record).  match_kind is
    exact/alias when a local entity exists, otherwise none; canonical is still
    returned when the name resolves to an ICTV/本库 alias but the species is
    absent from the current directory.
    """
    candidates = [("name", name), ("common", common)]
    for basis, value in candidates:
        if not value:
            continue
        rec = idx.get(normalize.norm_key(value))
        if rec:
            return "exact", basis, rec["name"], rec
        _raw, canon = normalize.match_pest(value)
        if canon:
            rec = idx.get(normalize.norm_key(canon))
            if rec:
                kind = "exact" if normalize.norm_key(value) == normalize.norm_key(canon) else "alias"
                return kind, basis, canon, rec
            return "none", basis, canon, None
    return "none", "", "", None


def classify_file(url):
    if "docs.wto.org" in url:
        return "wto_sps"
    if "/media/legislation/" in url:
        return "qpd_hosted"
    return "other"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--country-files", action="store_true",
                    help="also fetch the 84 country pages that list regulation files")
    ap.add_argument("--delay", type=float, default=0.2)
    args = ap.parse_args()
    local_idx = load_local_directory()

    taxa = {}
    page = 1
    while True:
        url = "%s/pests/?category=%s&page=%d" % (BASE, urllib.parse.quote(VIRUS_CATEGORY, safe=""), page)
        try:
            s = get(url)
        except Exception as exc:  # noqa: BLE001
            print("taxa page %d failed: %s" % (page, exc))
            break
        rows = parse_rows(s)
        added = 0
        for cells, href in rows:
            name = cells[0]
            if not name or name.lower() in ("scientific name", "name"):
                continue
            curl = canonical_pest_url(href)
            key = curl or ("name:" + name.lower())
            if key in taxa:
                continue
            taxa[key] = {
                "qpd_name": name,
                "qpd_common_name": cells[1] if cells[1] != "—" else "",
                "qpd_phylum": cells[2] if len(cells) > 2 and cells[2] != "—" else "",
                "qpd_class": cells[3] if len(cells) > 3 and cells[3] != "—" else "",
                "qpd_order": cells[4] if len(cells) > 4 and cells[4] != "—" else "",
                "qpd_rank": cells[5] if len(cells) > 5 else "",
                "qpd_url": curl or url,
            }
            rec = taxa[key]
            rec["qpd_is_viral"] = qpd_viral(rec)
            rec["qpd_plant_scope"] = qpd_plant_scope(rec)
            kind, basis, canon, local = local_lookup(name, rec["qpd_common_name"], local_idx)
            rec["local_match"] = kind
            rec["match_basis"] = basis
            rec["local_canonical"] = canon
            rec["local_name"] = local["name"] if local else (canon or "")
            rec["local_url"] = local["url"] if local else ""
            rec["local_family"] = local["family"] if local else ""
            added += 1
        print("taxa page %d: +%d (total %d)" % (page, added, len(taxa)))
        if not rows or added == 0 or len(taxa) >= 808:
            break
        page += 1
        time.sleep(args.delay)

    countries = []
    page = 1
    while True:
        url = "%s/countries/?page=%d" % (BASE, page)
        try:
            s = get(url)
        except Exception as exc:  # noqa: BLE001
            print("country page %d failed: %s" % (page, exc))
            break
        rows = parse_rows(s, min_cells=4)
        added = 0
        for cells, href in rows:
            name = cells[0]
            if not name or name.lower() in ("country/region", "country"):
                continue
            qurl = urllib.parse.urljoin(BASE, href) if href.startswith("/countries/") else ""
            if any(c["country"] == name for c in countries):
                continue
            countries.append({
                "country": name,
                "region": cells[1] if len(cells) > 1 else "",
                "regulation_file_status": cells[2] if len(cells) > 2 else "",
                "update_time": cells[3] if len(cells) > 3 else "",
                "qpd_url": qurl,
            })
            added += 1
        print("country page %d: +%d (total %d)" % (page, added, len(countries)))
        if not rows or added == 0 or len(countries) >= 231:
            break
        page += 1
        time.sleep(args.delay)

    if args.country_files:
        file_countries = [c for c in countries if "Download" in c["regulation_file_status"] or "Multiple files" in c["regulation_file_status"]]
        print("fetching country file pages:", len(file_countries))
        for i, c in enumerate(file_countries, 1):
            if not c["qpd_url"]:
                continue
            try:
                s = get(c["qpd_url"])
            except Exception as exc:  # noqa: BLE001
                c["file_error"] = str(exc)
                continue
            files = []
            for m in re.finditer(r'href="([^"]+)"', s, re.I):
                href = html.unescape(m.group(1))
                if not re.search(r"\.(pdf|docx?|xlsx?|ofd|zip)(\?|$)|docs\.wto\.org", href, re.I):
                    continue
                full = urllib.parse.urljoin(BASE, href)
                if "/static/documents/" in full:
                    continue
                if any(f["url"] == full for f in files):
                    continue
                files.append({"url": full, "kind": classify_file(full)})
            c["files"] = files
            c["file_urls"] = [f["url"] for f in files]
            print("country files %d/%d: %s -> %d" % (i, len(file_countries), c["country"], len(files)))
            time.sleep(args.delay)

    payload_taxa = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "source": "QPD (Quarantine Pest Database), NAR 2026",
        "source_url": BASE + "/pests/?category=" + urllib.parse.quote(VIRUS_CATEGORY, safe=""),
        "citation": "QPD: a comprehensive database integrating global quarantine regulations with biological, molecular, and spatial resources. Nucleic Acids Research (2026). doi:10.1093/nar/gkag1112",
        "note": "QPD-derived benchmark index. 808 taxa as displayed by QPD (795 viral: 790 plant viruses/viroids + 5 animal/insect viruses; 13 non-viral contaminants). Names/taxonomy/file links are QPD's public display; status values are not imported into our official-text registry.",
        "n_taxa": len(taxa),
        "n_viral": sum(1 for t in taxa.values() if t.get("qpd_is_viral")),
        "n_nonviral_in_qpd_category": sum(1 for t in taxa.values() if not t.get("qpd_is_viral")),
        "n_plant_virus": sum(1 for t in taxa.values() if t.get("qpd_plant_scope") == "plant_virus"),
        "n_animal_virus": sum(1 for t in taxa.values() if t.get("qpd_plant_scope") == "animal_virus"),
        "n_genus": sum(1 for t in taxa.values() if (t.get("qpd_rank") or "").lower() == "genus"),
        "n_species": sum(1 for t in taxa.values() if (t.get("qpd_rank") or "").lower() == "species"),
        "n_matched_local": sum(1 for t in taxa.values() if t.get("local_match") != "none"),
        "n_canonical_match": sum(1 for t in taxa.values() if t.get("local_canonical")),
        "n_local_missing": sum(1 for t in taxa.values() if t.get("qpd_plant_scope") == "plant_virus" and t.get("local_match") == "none"),
        "taxa": sorted(taxa.values(), key=lambda x: x["qpd_name"].lower()),
    }
    payload_countries = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "source": "QPD country/region list",
        "source_url": BASE + "/countries/",
        "note": "QPD country coverage; a file/N/A status is not a legal determination.",
        "n_countries": len(countries),
        "n_with_files": sum(1 for c in countries if c.get("file_urls") or "Download" in c["regulation_file_status"] or "Multiple files" in c["regulation_file_status"]),
        "n_na": sum(1 for c in countries if c["regulation_file_status"] == "N/A"),
        "countries": countries,
    }
    os.makedirs(OUTDIR, exist_ok=True)
    for name, payload in (("qpd_virus_taxa.json", payload_taxa), ("qpd_countries.json", payload_countries)):
        path = os.path.join(OUTDIR, name)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
            json.dump(payload, fh, ensure_ascii=False, separators=(",", ":"))
        os.replace(tmp, path)
        print("wrote %s (%.1f KB)" % (os.path.relpath(path, ROOT), os.path.getsize(path) / 1024.0))
    print("taxa=%d countries=%d with_files=%d na=%d" % (
        len(taxa), len(countries), payload_countries["n_with_files"], payload_countries["n_na"]))


if __name__ == "__main__":
    main()
