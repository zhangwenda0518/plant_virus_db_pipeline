# -*- coding: utf-8 -*-
"""Build the plant-virus quarantine registry from curated official-list TSVs.

Inputs are maintained from official legal/program texts:
  data/statuses.tsv         hand-curated core jurisdictions
  data/statuses_qpests.tsv  entry-level rows imported from the QPests
                            regulated-list harvest plus official national supplements
  data/jurisdictions.tsv    official authority, source URL, coverage level

No third-party database scraping. EU rows come from EUR-Lex 2019/2072;
China rows from MOA Announcement 862 (2007), Announcement 413 (2021) and Announcement 845 (2024); US rows from APHIS topic pages.
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import os
import re
import sys
from collections import Counter, defaultdict
from datetime import date

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
DOC_DATA = os.path.join(ROOT, "data", "site")
OUT = os.path.join(HERE, "out")
sys.path.insert(0, os.path.join(ROOT, "src/knowledge/outbreak_context"))
import normalize  # noqa: E402


def read_tsv(path):
    with open(path, "rb") as fh:
        raw = fh.read()
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw.decode("latin-1")
    yield from csv.DictReader(io.StringIO(text, newline=""), delimiter="\t")


def as_int(value):
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return None


def status_group(raw):
    low = (raw or "").lower()
    if "rnqp" in low or "non-quarantine" in low or "non_quarantine" in low:
        return "rnqp" if "rnqp" in low else "non_quarantine_regulated"
    if "quarantine" in low:
        return "quarantine"
    if "eradicated" in low:
        return "eradicated"
    if "official control" in low:
        return "official_control"
    if "excepted" in low or "except" in low:
        return "excepted"
    return "other"


def write_json(path, payload):
    tmp = path + ".tmp"
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(payload, fh, ensure_ascii=False, separators=(",", ":"))
    os.replace(tmp, path)
    print("wrote %s (%.1f KB)" % (os.path.relpath(path, ROOT), os.path.getsize(path) / 1024.0))


def load_taxonomy():
    tax = {}
    p = os.path.join(ROOT, "src/web/site", "phylo", "data", "MSL41_species.tsv")
    if os.path.exists(p):
        for r in read_tsv(p):
            key = normalize.norm_key(r.get("Species"))
            if key:
                tax[key] = {"family": (r.get("Family") or "").strip(),
                            "genus": (r.get("Genus") or "").strip(),
                            "order": (r.get("Order") or "").strip()}
    # common-name fallback via VMR
    p = os.path.join(ROOT, "data", "site", "VMR_MSL41.txt")
    if os.path.exists(p):
        for r in read_tsv(p):
            info = {"family": (r.get("Family") or "").strip(),
                    "genus": (r.get("Genus") or "").strip(),
                    "order": (r.get("Order") or "").strip()}
            for name in [r.get("Species"), r.get("Virus name(s)")]:
                for part in re.split(r"[;|,]", name or ""):
                    key = normalize.norm_key(part)
                    if key:
                        tax.setdefault(key, info)
    return tax


def load_hosts():
    out = {}
    p = os.path.join(ROOT, "data", "site", "host_analysis", "virus_host_range.tsv")
    if not os.path.exists(p):
        return out
    for r in read_tsv(p):
        raw = (r.get("Species") or "").strip()
        canon = normalize.match_pest(raw)[1] or raw
        num = as_int(r.get("Num_Hosts"))
        hosts = [x.strip() for x in re.split(r"[;|]", r.get("Host_List") or "") if x.strip()]
        rec = {"host_count": num, "host_examples": hosts[:3]}
        for key in (normalize.norm_key(canon), normalize.norm_key(raw)):
            if key:
                out.setdefault(key, rec)
    return out


def load_reported(reg_rows):
    """Country -> virus counts from our own GenBank metadata (not QPD)."""
    canonical = {normalize.norm_key(r.get("virus_ictv_name")) for r in reg_rows if r.get("virus_ictv_name")}
    per_country = defaultdict(Counter)
    per_virus = defaultdict(Counter)
    p = os.path.join(ROOT, "data", "site", "Plant_Virus_Full.Info.tsv")
    if os.path.exists(p):
        for r in read_tsv(p):
            sp = (r.get("Species_ICTV") or "").strip()
            if not sp:
                continue
            geo = (r.get("Geo_Location") or "").strip()
            if not geo and (r.get("USA") or "").strip():
                geo = "USA"
            if not geo:
                continue
            country = geo.split(":")[0].split(",")[0].strip()
            iso, _name = normalize.country_from_text(country)
            if not iso:
                continue
            per_country[iso][sp] += 1
            if normalize.norm_key(sp) in canonical:
                per_virus[normalize.norm_key(sp)][iso] += 1
    # EU aggregate for the country page
    eu = Counter()
    for iso in ("AUT", "BEL", "BGR", "HRV", "CYP", "CZE", "DNK", "EST", "FIN", "FRA",
                "DEU", "GRC", "HUN", "IRL", "ITA", "LVA", "LTU", "LUX", "MLT", "NLD",
                "POL", "PRT", "ROU", "SVK", "SVN", "ESP", "SWE"):
        eu.update(per_country.get(iso, Counter()))
    if eu:
        per_country["EU"] = eu
    return per_country, per_virus


def freshness(effective_date, year_added, today=None):
    today = today or date.today()
    d = (effective_date or "").strip()
    if not d and year_added:
        d = "%s-01-01" % year_added
    if not d:
        return "unknown"
    try:
        dt = date.fromisoformat(d[:10])
    except ValueError:
        return "unknown"
    years = (today - dt).days / 365.25
    if years <= 2:
        return "fresh"
    if years <= 5:
        return "regular"
    return "stable"


def main():
    jurisdictions = {r["jurisdiction_id"]: r for r in read_tsv(os.path.join(HERE, "data", "jurisdictions.tsv"))}
    rows = []
    seen = set()
    for fname in ("statuses.tsv", "statuses_qpests.tsv"):
        path = os.path.join(HERE, "data", fname)
        if not os.path.exists(path):
            print("WARN missing input", fname)
            continue
        for r in read_tsv(path):
            jid = (r.get("jurisdiction_id") or "").strip()
            j = jurisdictions.get(jid)
            if not j:
                print("WARN unknown jurisdiction", jid)
                continue
            raw_name = (r.get("virus_name_raw") or "").strip()
            canonical = (r.get("virus_ictv_name") or "").strip()
            match_status = "exact" if canonical else ""
            if not canonical:
                _raw, canonical = normalize.match_pest(raw_name)
                if canonical:
                    match_status = "alias"
                else:
                    match_status = "unmatched"
            key = (jid, raw_name.lower(), r.get("status_raw", "").lower(), r.get("section", ""))
            if key in seen:
                continue
            seen.add(key)
            status_id = hashlib.sha1("|".join(key).encode("utf-8")).hexdigest()[:16]
            applies_to = [x.strip() for x in (j.get("applies_to") or "").split(",") if x.strip()]
            rows.append({
                "status_id": status_id,
                "jurisdiction_id": jid,
                "jurisdiction_name": j.get("jurisdiction_name") or jid,
                "region": j.get("region") or "",
                "authority": j.get("authority") or "",
                "coverage": j.get("coverage") or "",
                "applies_to": applies_to,
                "iso3": j.get("iso3") or "",
                "virus_name_raw": raw_name,
                "virus_ictv_name": canonical,
                "match_status": match_status,
                "eppo_code": (r.get("eppo_code") or "").strip(),
                "status_raw": (r.get("status_raw") or "").strip(),
                "status_group": (r.get("status_group") or status_group(r.get("status_raw"))).strip(),
                "year_added": as_int(r.get("year_added")),
                "effective_date": (r.get("effective_date") or "").strip(),
                "section": (r.get("section") or "").strip(),
                "plant_material": (r.get("plant_material") or "").strip(),
                "source_url": (r.get("source_url") or "").strip() or (j.get("official_url") or ""),
                "source_tier": (r.get("source_tier") or "").strip(),
                "notes": (r.get("notes") or "").strip(),
                "official": 1,
            })

    # Enrich with taxonomy, host range, and our own GenBank country counts.
    tax = load_taxonomy()
    hosts = load_hosts()
    per_country, per_virus = load_reported(rows)
    for r in rows:
        key = normalize.norm_key(r.get("virus_ictv_name") or r.get("virus_name_raw"))
        t = tax.get(key, {})
        h = hosts.get(key, {})
        r["family"] = t.get("family", "")
        r["genus"] = t.get("genus", "")
        r["order"] = t.get("order", "")
        r["host_count"] = h.get("host_count")
        r["host_examples"] = h.get("host_examples", [])
        rep = per_virus.get(key) or Counter()
        r["report_country_count"] = len(rep)
        r["report_total"] = sum(rep.values())
        r["report_countries_top"] = [{"iso3": iso, "count": n} for iso, n in rep.most_common(5)]
        r["freshness"] = freshness(r.get("effective_date"), r.get("year_added"))

    # Stable order: jurisdiction, status group, virus
    rows.sort(key=lambda r: (r["jurisdiction_id"], r["status_group"], r["virus_ictv_name"] or r["virus_name_raw"]))
    by_j = defaultdict(list)
    for r in rows:
        by_j[r["jurisdiction_id"]].append(r)

    jout = []
    for jid, j in sorted(jurisdictions.items()):
        items = by_j.get(jid, [])
        jout.append({
            "jurisdiction_id": jid,
            "jurisdiction_name": j.get("jurisdiction_name"),
            "iso3": j.get("iso3"),
            "region": j.get("region"),
            "authority": j.get("authority"),
            "list_name": j.get("list_name"),
            "official_url": j.get("official_url"),
            "coverage": j.get("coverage"),
            "applies_to": [x.strip() for x in (j.get("applies_to") or "").split(",") if x.strip()],
            "last_checked": j.get("last_checked"),
            "notes": j.get("notes"),
            "n_entries": len(items),
            "n_viruses": len({(x["virus_ictv_name"] or x["virus_name_raw"]).lower() for x in items}),
            "n_matched": sum(1 for x in items if x["virus_ictv_name"]),
        })

    summary = {
        "generated_at": __import__("datetime").datetime.now(
            __import__("datetime").timezone.utc).isoformat(timespec="seconds"),
        "total_entries": len(rows),
        "total_viruses": len({(r["virus_ictv_name"] or r["virus_name_raw"]).lower() for r in rows}),
        "matched": sum(1 for r in rows if r["virus_ictv_name"]),
        "unmatched": sum(1 for r in rows if not r["virus_ictv_name"]),
        "jurisdictions_entries": sum(1 for j in jout if j["n_entries"] > 0),
        "jurisdictions_registered": len(jout),
        "by_jurisdiction": dict(Counter(r["jurisdiction_id"] for r in rows)),
        "by_status_group": dict(Counter(r["status_group"] for r in rows)),
        "by_match_status": dict(Counter(r["match_status"] for r in rows)),
        "by_freshness": dict(Counter(r["freshness"] for r in rows)),
        "with_hosts": sum(1 for r in rows if (r.get("host_count") or 0) > 0),
        "with_taxonomy": sum(1 for r in rows if r.get("family")),
        "with_reported_countries": sum(1 for r in rows if (r.get("report_country_count") or 0) > 0),
        "coverage": dict(Counter(j["coverage"] for j in jout)),
        "note": (
            "EU rows are Article-level entries from Regulation (EU) 2019/2072 Annex II/IV; "
            "China rows are the 2007 import quarantine list (Announcement 862); Japan rows are the "
            "quarantine pest list; Korea rows cover only the APQA prohibited-pathogen list (partial); "
            "US rows are selected APHIS program pages; Canada rows are the CFIA regulated pest table. "
            "The 27 formerly source-linked NPPOs now carry entry-level rows from the QPests "
            "regulated-list harvest (category Viruses/Viroids) plus official national supplements "
            "for Colombia, South Africa, Saudi Arabia, Pakistan and Kenya. "
            "A missing row means not yet curated, not non-regulated."
        ),
    }

    write_json(os.path.join(DOC_DATA, "virus_regulatory_status.json"), rows)
    write_json(os.path.join(DOC_DATA, "virus_regulatory_jurisdictions.json"), jout)
    write_json(os.path.join(DOC_DATA, "virus_regulatory_summary.json"), summary)
    country_reported = {
        iso: [{"virus": sp, "count": n} for sp, n in counter.most_common(40)]
        for iso, counter in sorted(per_country.items())
    }
    write_json(os.path.join(DOC_DATA, "virus_country_reported.json"), country_reported)
    os.makedirs(OUT, exist_ok=True)
    with open(os.path.join(OUT, "statuses.tsv"), "w", encoding="utf-8", newline="") as fh:
        cols = ["status_id", "jurisdiction_id", "virus_name_raw", "virus_ictv_name", "eppo_code",
                "status_raw", "status_group", "year_added", "section", "source_url", "match_status"]
        w = csv.DictWriter(fh, fieldnames=cols, delimiter="\t", extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
    write_json(os.path.join(OUT, "summary.json"), summary)
    print("entries=%d viruses=%d matched=%d unmatched=%d jurisdictions_with_entries=%d/%d"
          % (summary["total_entries"], summary["total_viruses"], summary["matched"],
             summary["unmatched"], summary["jurisdictions_entries"], summary["jurisdictions_registered"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
