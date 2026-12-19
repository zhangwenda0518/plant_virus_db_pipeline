# -*- coding: utf-8 -*-
"""Normalization helpers: pest/virus names, countries, event type/status, dates."""
from __future__ import annotations

import csv
import os
import re
import unicodedata
from datetime import datetime, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

# ---------------------------------------------------------------------------
# Pest / virus name index
# ---------------------------------------------------------------------------

_NAME_INDEX = None


def norm_key(value):
    text = unicodedata.normalize("NFKD", value or "")
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    text = text.lower().replace("&", " and ")
    text = re.sub(r"[^a-z0-9]+", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def _read_tsv(path):
    if not os.path.exists(path):
        return
    with open(path, encoding="utf-8-sig", newline="") as fh:
        yield from csv.DictReader(fh, delimiter="\t")


def load_name_index():
    global _NAME_INDEX
    if _NAME_INDEX is not None:
        return _NAME_INDEX
    index = {}

    def add(alias, canonical):
        alias = re.sub(r"\[[^\]]*\]", " ", alias or "")
        alias = re.sub(r"\([^)]*\)", " ", alias)
        alias = norm_key(alias)
        canonical = (canonical or "").strip()
        if not canonical or not alias:
            return
        # Single-token aliases are dangerous: country fragments, genus-only names,
        # bracket remnants (e.g. "Tanzania]") produce false positives.
        if len(alias.split()) < 2 and len(alias) < 14:
            return
        if alias in ("virus", "viroid", "unknown"):
            return
        index.setdefault(alias, canonical)

    for row in _read_tsv(os.path.join(ROOT, "data", "site", "species_canonical.tsv")):
        add(row.get("canonical"), row.get("canonical"))
    for row in _read_tsv(os.path.join(ROOT, "data", "site", "species_crosswalk.tsv")):
        canon = row.get("ictv_name") or ""
        add(canon, canon)
        for alias in re.split(r"[;|,，、]", row.get("ncbi_names") or ""):
            add(alias, canon)
    for row in _read_tsv(os.path.join(ROOT, "data", "site", "name_mapping.tsv")):
        canon = row.get("ICTV_Name") or ""
        for col in ("Lookup_Key", "ICTV_Name", "Common_Name", "Abbreviation"):
            add(row.get(col), canon)
    cov = os.path.join(ROOT, "src/tools/coverage_audit", "out", "coverage_matrix.tsv")
    for row in _read_tsv(cov):
        canon = row.get("ictv_name") or ""
        add(canon, canon)
        for alias in re.split(r"[;|,，、]", row.get("ncbi_names") or ""):
            add(alias, canon)
    _NAME_INDEX = index
    return index


def match_pest(title):
    """Return (raw_pest, canonical_virus). Canonical may be empty."""
    index = load_name_index()
    clean = re.sub(r"\s+", " ", title or "").strip()
    if not clean:
        return "", ""

    candidates = []

    # Parenthetical Latin names and common names
    for m in re.finditer(r"\(([^)]{3,140})\)", clean):
        candidates.append(m.group(1))

    # Leading and embedded Latin binomials
    for m in re.finditer(r"([A-Z][a-z]+ [a-z][a-z-]+)", clean):
        candidates.append(m.group(1))

    # Token n-grams (1..7 words) catch common names like "cherry leaf roll virus"
    tokens = re.findall(r"[A-Za-z0-9][A-Za-z0-9'/-]*", clean)
    for n in range(1, 13):
        for i in range(0, max(0, len(tokens) - n + 1)):
            candidates.append(" ".join(tokens[i:i + n]))

    best = ""
    best_len = 0
    for cand in candidates:
        key = norm_key(cand)
        hit = index.get(key)
        if hit and (len(key.split()) >= 2 or len(key) >= 14) and len(key) > best_len:
            best, best_len = hit, len(key)

    if best:
        return best, best

    raw = ""
    m = re.search(r"\(([A-Z][a-z]+ [a-z][a-z-]+)[^)]*\)", clean)
    if m:
        raw = m.group(1)
    else:
        raw = clean[:180]
    return raw, ""

# ---------------------------------------------------------------------------
# Countries
# ---------------------------------------------------------------------------

_COUNTRY_ROWS = [
    ("USA", ["united states", "united states of america", "usa", "u.s."], ["united-states-of-america", "usa"]),
    ("CAN", ["canada"], ["canada"]),
    ("MEX", ["mexico"], ["mexico"]),
    ("GBR", ["united kingdom", "great britain", "england", "scotland", "wales", "northern ireland", "uk"], ["united-kingdom", "uk"]),
    ("FRA", ["france"], ["france"]),
    ("DEU", ["germany"], ["germany"]),
    ("ITA", ["italy"], ["italy"]),
    ("ESP", ["spain"], ["spain"]),
    ("NLD", ["netherlands", "the netherlands"], ["netherlands"]),
    ("BEL", ["belgium"], ["belgium"]),
    ("CHE", ["switzerland"], ["switzerland"]),
    ("AUT", ["austria"], ["austria"]),
    ("POL", ["poland"], ["poland"]),
    ("PRT", ["portugal"], ["portugal"]),
    ("GRC", ["greece"], ["greece"]),
    ("TUR", ["turkey", "türkiye", "turkiye"], ["turkey", "turkiye"]),
    ("RUS", ["russia", "russian federation"], ["russian-federation", "russia"]),
    ("UKR", ["ukraine"], ["ukraine"]),
    ("CHN", ["china", "people's republic of china"], ["china"]),
    ("JPN", ["japan"], ["japan"]),
    ("KOR", ["south korea", "republic of korea", "korea"], ["republic-of-korea", "south-korea"]),
    ("IND", ["india"], ["india"]),
    ("AUS", ["australia"], ["australia"]),
    ("NZL", ["new zealand"], ["new-zealand"]),
    ("BRA", ["brazil"], ["brazil"]),
    ("ARG", ["argentina"], ["argentina"]),
    ("CHL", ["chile"], ["chile"]),
    ("ZAF", ["south africa"], ["south-africa"]),
    ("KEN", ["kenya"], ["kenya"]),
    ("EGY", ["egypt"], ["egypt"]),
    ("MAR", ["morocco"], ["morocco"]),
    ("ISR", ["israel"], ["israel"]),
    ("SAU", ["saudi arabia"], ["saudi-arabia"]),
    ("IRN", ["iran"], ["iran"]),
    ("PAK", ["pakistan"], ["pakistan"]),
    ("BGD", ["bangladesh"], ["bangladesh"]),
    ("VNM", ["vietnam", "viet nam"], ["viet-nam", "vietnam"]),
    ("THA", ["thailand"], ["thailand"]),
    ("IDN", ["indonesia"], ["indonesia"]),
    ("MYS", ["malaysia"], ["malaysia"]),
    ("PHL", ["philippines"], ["philippines"]),
    ("COL", ["colombia"], ["colombia"]),
    ("PER", ["peru"], ["peru"]),
    ("ECU", ["ecuador"], ["ecuador"]),
    ("URY", ["uruguay"], ["uruguay"]),
    ("PRY", ["paraguay"], ["paraguay"]),
    ("BOL", ["bolivia"], ["bolivia"]),
    ("CRI", ["costa rica"], ["costa-rica"]),
    ("GTM", ["guatemala"], ["guatemala"]),
    ("HND", ["honduras"], ["honduras"]),
    ("CUB", ["cuba"], ["cuba"]),
    ("DOM", ["dominican republic"], ["dominican-republic"]),
    ("CZE", ["czech republic", "czechia"], ["czech-republic", "czechia"]),
    ("SVK", ["slovakia"], ["slovakia"]),
    ("HUN", ["hungary"], ["hungary"]),
    ("ROU", ["romania"], ["romania"]),
    ("BGR", ["bulgaria"], ["bulgaria"]),
    ("HRV", ["croatia"], ["croatia"]),
    ("SRB", ["serbia"], ["serbia"]),
    ("SVN", ["slovenia"], ["slovenia"]),
    ("DNK", ["denmark"], ["denmark"]),
    ("SWE", ["sweden"], ["sweden"]),
    ("NOR", ["norway"], ["norway"]),
    ("FIN", ["finland"], ["finland"]),
    ("IRL", ["ireland"], ["ireland"]),
    ("EST", ["estonia"], ["estonia"]),
    ("LVA", ["latvia"], ["latvia"]),
    ("LTU", ["lithuania"], ["lithuania"]),
    ("BLR", ["belarus"], ["belarus"]),
    ("KAZ", ["kazakhstan"], ["kazakhstan"]),
    ("UZB", ["uzbekistan"], ["uzbekistan"]),
    ("GEO", ["georgia"], ["georgia"]),
    ("ARM", ["armenia"], ["armenia"]),
    ("AZE", ["azerbaijan"], ["azerbaijan"]),
    ("TUN", ["tunisia"], ["tunisia"]),
    ("DZA", ["algeria"], ["algeria"]),
    ("LBY", ["libya"], ["libya"]),
    ("ETH", ["ethiopia"], ["ethiopia"]),
    ("NGA", ["nigeria"], ["nigeria"]),
    ("GHA", ["ghana"], ["ghana"]),
    ("UGA", ["uganda"], ["uganda"]),
    ("TZA", ["tanzania"], ["tanzania"]),
    ("ZMB", ["zambia"], ["zambia"]),
    ("ZWE", ["zimbabwe"], ["zimbabwe"]),
    ("MOZ", ["mozambique"], ["mozambique"]),
    ("MDG", ["madagascar"], ["madagascar"]),
    ("LKA", ["sri lanka"], ["sri-lanka"]),
    ("NPL", ["nepal"], ["nepal"]),
    ("MMR", ["myanmar"], ["myanmar"]),
    ("KHM", ["cambodia"], ["cambodia"]),
    ("LAO", ["laos"], ["laos"]),
    ("SGP", ["singapore"], ["singapore"]),
    ("TWN", ["taiwan"], ["taiwan"]),
    ("HKG", ["hong kong"], ["hong-kong"]),
]

_NAME_TO_ISO3 = {}
_SLUG_TO_ISO3 = {}
for iso3, names, slugs in _COUNTRY_ROWS:
    for name in names:
        _NAME_TO_ISO3[norm_key(name)] = iso3
    for slug in slugs:
        _SLUG_TO_ISO3[slug] = iso3
_NAME_ORDER = sorted(_NAME_TO_ISO3, key=len, reverse=True)


def country_from_text(text):
    key = " " + norm_key(text) + " "
    for name in _NAME_ORDER:
        if " " + name + " " in key:
            return _NAME_TO_ISO3[name], name
    # US states / Canadian provinces commonly used without the country name
    if re.search(r"\b(APHIS|California|Florida|Texas|New York|Massachusetts|Michigan|"
                 r"Pennsylvania|Washington|Oregon|Georgia|Arizona|Ohio|Illinois|"
                 r"New Jersey|Maryland|Virginia|North Carolina|South Carolina)\b", text or "", re.I):
        return "USA", "United States"
    if re.search(r"\b(Ontario|Quebec|British Columbia|Alberta|Manitoba|Saskatchewan|"
                 r"Nova Scotia|New Brunswick|Newfoundland|Prince Edward Island)\b", text or "", re.I):
        return "CAN", "Canada"
    return "", ""


def country_from_url(url):
    m = re.search(r"/countries/([^/]+)/", url or "")
    if m:
        slug = m.group(1).lower()
        iso = _SLUG_TO_ISO3.get(slug)
        return iso or "", slug.replace("-", " ").title()
    return "", ""


def country_from_code(code):
    code = (code or "").upper()
    if code in ("CA", "US", "MX"):
        return {"CA": "CAN", "US": "USA", "MX": "MEX"}[code], code
    return "", code

# ---------------------------------------------------------------------------
# Event type / status / dates
# ---------------------------------------------------------------------------

SUSPECTED = ("suspect", "unconfirmed", "possible", "probable")
CONFIRMED = ("confirm", "confirmed", "positive")


def classify(title, official=False):
    low = (title or "").lower()
    if any(k in low for k in SUSPECTED):
        status = "suspected"
    elif any(k in low for k in CONFIRMED):
        status = "confirmed"
    else:
        status = "unknown"

    if "first report" in low or "first record" in low or "new record" in low:
        etype = "first_report"
    elif "new host" in low:
        etype = "new_host"
    elif "intercept" in low:
        etype = "interception"
    elif "outbreak" in low or "incursion" in low:
        etype = "outbreak"
    elif "quarantine" in low or "regulated area" in low:
        etype = "quarantine"
    elif "eradication" in low or "eradicated" in low:
        etype = "eradication"
    elif "alert" in low:
        etype = "alert"
    elif "regulation" in low or "measure" in low:
        etype = "regulation"
    else:
        etype = "report"
    return etype, status


_MONTHS = {m.lower(): i for i, m in enumerate(
    ["January", "February", "March", "April", "May", "June", "July",
     "August", "September", "October", "November", "December"], 1)}


def parse_date_text(text):
    text = re.sub(r"\s+", " ", (text or "").replace(".", "")).strip()
    if not text:
        return ""
    try:
        from dateutil import parser as dp
        return dp.parse(text).date().isoformat()
    except Exception:
        pass
    m = re.match(r"(\d{1,2})\s+([A-Za-z]+)\s+(\d{4})", text)
    if m and m.group(2).lower() in _MONTHS:
        return "%s-%02d-%02d" % (m.group(3), _MONTHS[m.group(2).lower()], int(m.group(1)))
    m = re.match(r"([A-Za-z]+)\s+(\d{1,2}),?\s+(\d{4})", text)
    if m and m.group(1).lower() in _MONTHS:
        return "%s-%02d-%02d" % (m.group(3), _MONTHS[m.group(1).lower()], int(m.group(2)))
    return ""


def date_from_url(url):
    m = re.search(r"/(\d{4})/(\d{2})/", url or "")
    return "%s-%s-01" % (m.group(1), m.group(2)) if m else ""


def now_iso():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def enrich_event(source, source_record_id, source_url, title, summary="",
                 pest_name_raw="", country_raw="", country_iso3="",
                 event_type="", status="", official=0, category="",
                 date_observed="", date_reported="", date_published="",
                 host_name_raw="", lang="en", detect_country=True):
    title = re.sub(r"\s+", " ", title or "").strip()
    title = re.sub(r"\(\s+", "(", title)
    title = re.sub(r"\s+\)", ")", title)
    summary = re.sub(r"\s+", " ", summary or "").strip()
    raw_pest, canonical = match_pest(title)
    if not canonical and summary:
        # Fallback: SPS notification titles are legal resolution names; the
        # pest/virus usually appears in the description body instead.
        _raw2, _canon2 = match_pest(title + " " + summary[:1200])
        if _canon2:
            canonical = _canon2
            if not raw_pest:
                raw_pest = _raw2
    if pest_name_raw:
        raw_pest = pest_name_raw
    if detect_country and not country_iso3:
        iso, name = country_from_url(source_url)
        if not iso:
            iso, name = country_from_text(title + " " + summary)
        country_iso3 = iso
        country_raw = country_raw or name
    if not event_type or not status:
        et, st = classify(title, official)
        event_type = event_type or et
        status = status or st
    if not date_published:
        date_published = date_from_url(source_url)
    return dict(
        source_id=source["source_id"],
        source_record_id=source_record_id,
        source_url=source_url,
        title=title,
        summary=summary[:1200],
        pest_name_raw=raw_pest,
        pest_norm=norm_key(raw_pest),
        virus_ictv_name=canonical,
        host_name_raw=host_name_raw,
        host_norm=norm_key(host_name_raw),
        country_raw=country_raw,
        country_iso3=country_iso3,
        category=category,
        event_type=event_type,
        status=status,
        official=1 if official else 0,
        date_observed=date_observed,
        date_reported=date_reported,
        date_published=date_published,
        lang=lang,
    )
