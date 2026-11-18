# -*- coding: utf-8 -*-
"""Source adapters. Each live adapter returns a list of normalized event dicts."""
from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from email.utils import parsedate_to_datetime
from urllib.parse import urljoin

from http_util import fetch, soup, clean_text
from normalize import enrich_event, parse_date_text, country_from_code
from sources import SOURCES_BY_ID


def _ev(source_id, **kwargs):
    return enrich_event(SOURCES_BY_ID[source_id], **kwargs)

# ---------------------------------------------------------------------------
# EPPO Reporting Service
# ---------------------------------------------------------------------------

_EPPO_SKIP = re.compile(
    r"recruit|vacanc|job offer|director general|conference|workshop|symposium|"
    r"training course|call for|fellowship|obituary|new publication|book review",
    re.I,
)


def eppo_reporting(max_issues=60, **kwargs):
    source = SOURCES_BY_ID["eppo_reporting"]
    archive = fetch(source["homepage"])
    issues = sorted(set(re.findall(r"Rse-(\d{4})-(\d{2})", archive)))
    issues = ["Rse-%s-%s" % (y, m) for y, m in issues]
    if max_issues:
        issues = issues[-max_issues:]
    events = []
    for issue in issues:
        year, month = issue.split("-")[1], issue.split("-")[2]
        try:
            html = fetch("%s%s" % (source["homepage"], issue))
        except Exception as exc:
            print("  EPPO issue failed %s: %s" % (issue, exc))
            continue
        doc = soup(html)
        table = doc.find("table", id="dttable") or doc.find("table")
        if not table:
            continue
        for tr in table.find_all("tr"):
            tds = tr.find_all("td")
            if len(tds) < 2:
                continue
            num = clean_text(tds[0].get_text(" "))
            link = tds[1].find("a")
            if not (num.isdigit() and link):
                continue
            title = clean_text(link.get_text(" "))
            if not title or _EPPO_SKIP.search(title):
                continue
            href = urljoin("https://gd.eppo.int/", link.get("href", ""))
            events.append(_ev(
                "eppo_reporting",
                source_record_id="%s#%s" % (issue, num),
                source_url=href,
                title=title,
                summary=title,
                date_published="%s-%s-01" % (year, month),
                official=1,
                category="eppo_reporting",
                lang="en",
            ))
    return events

# ---------------------------------------------------------------------------
# EPPO Alert List
# ---------------------------------------------------------------------------

_ALERT_RE = re.compile(
    r"/ACTIVITIES/plant_quarantine/alert_list_(viruses|fungi|insects|plants|bacteria|"
    r"nematodes|mites|molluscs|chromista)/([^\"#?]+)"
)


def eppo_alert(**kwargs):
    source = SOURCES_BY_ID["eppo_alert"]
    doc = soup(fetch(source["homepage"]))
    grouped = {}
    for a in doc.find_all("a", href=True):
        m = _ALERT_RE.search(a["href"])
        if not m:
            continue
        group, slug = m.group(1), m.group(2).strip("/")
        text = clean_text(a.get_text(" "))
        if not text:
            continue
        key = (group, slug)
        grouped.setdefault(key, []).append(text)
    events = []
    for (group, slug), texts in sorted(grouped.items()):
        title = clean_text(" ".join(dict.fromkeys(texts)))
        if not title:
            continue
        events.append(_ev(
            "eppo_alert",
            source_record_id="%s/%s" % (group, slug),
            source_url="https://www.eppo.int/ACTIVITIES/plant_quarantine/alert_list_%s/%s" % (group, slug),
            title=title,
            summary="EPPO Alert List entry (%s)" % group,
            official=1,
            category="eppo_alert_%s" % group,
            event_type="alert",
            status="unknown",
            lang="en",
        ))
    return events

# ---------------------------------------------------------------------------
# NAPPO
# ---------------------------------------------------------------------------

def _nappo_rows(doc, heading):
    h = doc.find(lambda tag: tag.name in ("h5", "h3", "h4") and heading.lower() in tag.get_text(" ").lower())
    if not h:
        return []
    table = h.find_next("table")
    if not table:
        return []
    rows = []
    for tr in table.find_all("tr"):
        tds = tr.find_all("td")
        if len(tds) < 2:
            continue
        link = tr.find("a", href=True)
        if not link:
            continue
        rows.append((tds, link))
    return rows


def _nappo_country(td):
    span = td.find("span", class_="hidden-country-name")
    code = clean_text(span.get_text(" ")) if span else ""
    if not code:
        img = td.find("img")
        if img:
            m = re.search(r"/flags/([a-z]{2})\.", img.get("src", ""))
            if m:
                code = m.group(1).upper()
    iso, _name = country_from_code(code)
    return iso, code


def nappo(**kwargs):
    source = SOURCES_BY_ID["nappo"]
    doc = soup(fetch(source["homepage"]))
    events = []

    for tds, link in _nappo_rows(doc, "Official Pest Reports"):
        title = clean_text(link.get_text(" "))
        href = urljoin(source["homepage"], link["href"])
        iso, code = _nappo_country(tds[0])
        date = parse_date_text(clean_text(tds[-1].get_text(" ")))
        events.append(_ev(
            "nappo",
            source_record_id=href,
            source_url=href,
            title=title,
            summary="NAPPO official pest report",
            country_raw=code,
            country_iso3=iso,
            official=1,
            category="nappo_official",
            event_type="official_report",
            date_published=date,
            lang="en",
        ))

    for tds, link in _nappo_rows(doc, "Emerging Pest Alerts"):
        title = clean_text(link.get_text(" "))
        href = urljoin(source["homepage"], link["href"])
        date = parse_date_text(clean_text(tds[-1].get_text(" ")))
        events.append(_ev(
            "nappo",
            source_record_id=href,
            source_url=href,
            title=title,
            summary="NAPPO emerging pest alert (not an official NPPO confirmation)",
            official=0,
            category="nappo_emerging",
            event_type="emerging_alert",
            status="suspected" if "suspect" in title.lower() else "unknown",
            date_published=date,
            lang="en",
        ))
    return events

# ---------------------------------------------------------------------------
# IPPC official pest reports
# ---------------------------------------------------------------------------

_IPPC_COUNTRIES = [
    "canada", "united-states-of-america", "mexico", "united-kingdom", "france",
    "germany", "italy", "spain", "netherlands", "belgium", "switzerland",
    "austria", "poland", "portugal", "greece", "turkey", "russian-federation",
    "ukraine", "china", "japan", "republic-of-korea", "india", "australia",
    "new-zealand", "brazil", "argentina", "chile", "south-africa", "kenya",
    "egypt", "morocco", "israel",
]


def _ippc_links(html, base):
    doc = soup(html)
    out = {}
    for a in doc.find_all("a", href=True):
        href = a["href"]
        if "/pestreports/" not in href:
            continue
        url = urljoin(base, href)
        title = clean_text(a.get_text(" "))
        if title and url not in out:
            out[url] = title
    return out


def ippc(per_country=40, **kwargs):
    source = SOURCES_BY_ID["ippc"]
    base = "https://www.ippc.int"
    found = {}
    try:
        found.update(_ippc_links(fetch(base + "/en/"), base))
    except Exception as exc:
        print("  IPPC homepage failed: %s" % exc)
    for slug in _IPPC_COUNTRIES:
        url = "%s/en/countries/%s/pestreports/" % (base, slug)
        try:
            found.update(_ippc_links(fetch(url), base))
        except Exception as exc:
            print("  IPPC country failed %s: %s" % (slug, exc))

    by_country = {}
    for url, title in found.items():
        m = re.search(r"/countries/([^/]+)/pestreports/(\d{4})/(\d{2})/", url)
        if not m:
            continue
        by_country.setdefault(m.group(1), []).append((url, title, "%s-%s-01" % (m.group(2), m.group(3))))

    events = []
    seen = set()
    for slug, rows in by_country.items():
        rows.sort(key=lambda r: r[2], reverse=True)
        for url, title, date in rows[:per_country]:
            key = (slug, date, re.sub(r"[^a-z0-9]+", " ", title.lower())[:180])
            if key in seen:
                continue
            seen.add(key)
            events.append(_ev(
                "ippc",
                source_record_id=url,
                source_url=url,
                title=title,
                summary="IPPC official pest report",
                official=1,
                category="ippc",
                event_type="official_report",
                date_published=date,
                lang="en",
            ))
    return events

# ---------------------------------------------------------------------------
# EFSA RSS (filtered)
# ---------------------------------------------------------------------------

_EFSA_KW = re.compile(
    r"plant health|plant pest|pest outbreak|pest risk|pest categorisation|quarantine|"
    r"phytosanitary|xylella|invasive|surveillance|survey parameter|horizon scanning|"
    r"nematode|Bactrocera|Anastrepha|pest",
    re.I,
)
_EFSA_EXCLUDE = re.compile(
    r"pesticide|residue|food contact|feed additive|codex|active substance|novel food|"
    r"genetically modified|\bNAMs?\b",
    re.I,
)


def efsa(max_items=80, **kwargs):
    source = SOURCES_BY_ID["efsa"]
    xml_text = fetch("https://www.efsa.europa.eu/en/all/rss")
    root = ET.fromstring(xml_text)
    events = []
    for item in root.iter("item"):
        title = (item.findtext("title") or "").strip()
        link = (item.findtext("link") or "").strip()
        desc = clean_text(item.findtext("description") or "")
        pub = (item.findtext("pubDate") or "").strip()
        if not title or not link:
            continue
        text = title + " " + desc
        if not _EFSA_KW.search(text) or _EFSA_EXCLUDE.search(text):
            continue
        date = ""
        try:
            date = parsedate_to_datetime(pub).date().isoformat()
        except Exception:
            date = parse_date_text(pub)
        events.append(_ev(
            "efsa",
            source_record_id=link,
            source_url=link,
            title=title,
            summary=desc,
            official=1,
            category="efsa_horizon",
            event_type="horizon_scan",
            status="unknown",
            date_published=date,
            lang="en",
            detect_country=False,
        ))
        if len(events) >= max_items:
            break
    return events
