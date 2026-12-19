# -*- coding: utf-8 -*-
"""Round 4: NPPO official-website direct retrieval for remaining coverage-gap countries.

Route
-----
1. IPPC country index (https://www.ippc.int/en/countries/all/list-countries/)
   -> country slug; IPPC country page -> NPPO "Website" link.
2. Crawl the NPPO homepage plus 1-2 levels of quarantine / plant-protection /
   legislation / pest-list / import-requirement pages (English + local-language
   keywords), collecting PDF/DOC/XLS links.
3. Download documents to a private temp directory, extract PDF text with
   pdftotext. Text shorter than 200 characters is treated as a scanned document
   (needs_ocr=true, not judged).
4. Verify readable text with deepseek_country_files.TERMS + country_hit, then
   judge accepted candidates with judge_country_files.judge().
5. Incremental, resumable output.

Outputs
-------
data/site/country_files_round4_nppo.json
data/site/country_files_promoted_round4_nppo.json

Only these two data files (plus this script) are written in the repository.
Downloads and caches live under the system temp directory.

Usage:
    python -I src/knowledge/quarantine_registry/fetch_country_files_round4_nppo.py
    python -I src/knowledge/quarantine_registry/fetch_country_files_round4_nppo.py --only Germany,Italy
    python -I src/knowledge/quarantine_registry/fetch_country_files_round4_nppo.py --refresh Germany
"""
from __future__ import annotations

import argparse
import hashlib
import html
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unicodedata
import urllib.parse
import urllib.request
import ssl
import zipfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent.parent
sys.path.insert(0, str(ROOT / "src/knowledge/quarantine_registry"))

import deepseek_country_files as D  # noqa: E402
import judge_country_files as J  # noqa: E402

GAPS = ROOT / "data" / "site" / "country_files_gaps.json"
OUT = ROOT / "data" / "site" / "country_files_round4_nppo.json"
PROMOTED = ROOT / "data" / "site" / "country_files_promoted_round4_nppo.json"

WORK = Path(tempfile.gettempdir()) / "plant_virus_round4_nppo"
DL = WORK / "dl"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0 Safari/537.36")
TERMS = D.TERMS

DOC_EXT_RE = re.compile(r"\.(pdf|docx?|xlsx?|rtf|odt|ods)(?:$|[?#])", re.I)
PDF_EXT_RE = re.compile(r"\.pdf(?:$|[?#])", re.I)

# IPPC slugs that differ from the automatically normalised country name.
IPPC_SLUG_EXTRA = {
    "Côte d'Ivoire": "cote-d-ivoire",
    "Korea, Democratic People's Republic of": "democratic-peoples-republic-of-korea",
    "Venezuela (Bolivarian Republic of)": "venezuela-bolivarian-republic-of",
    "Virgin Islands (British)": "virgin-islands-british",
}

# Web addresses published by IPPC that need repair before they can be fetched.
SITE_REPAIR = {
    "http://www.mast": "https://www.mast.is/",          # Icelandic Food and Veterinary Authority
    "http://www.info@ncpq.ly": "http://ncpq.ly/",       # malformed mailto-style URL
    "https://www.info@ncpq.ly": "https://ncpq.ly/",
}

# Multilingual vocabulary for link scoring.  Kept deliberately broad: the goal
# is to surface quarantine/plant-protection/legislation navigation, not to
# classify the document (that is the judge's job).
POS_TERMS = [
    (re.compile(r"quarantin|carantin|quarantaine|cuarentena|quarentena|karantin|karant[eé]n|"
                r"quarantena|karantæne|karanten|karant[iī]na", re.I), 8),
    (re.compile(r"plant protection|protection des v[eé]g[eé]taux|protecci[oó]n vegetal|"
                r"prote[cç][aã]o vegetal|pflanzenschutz|protezione delle piante|"
                r"augal[uų] apsauga|plöntuvernd|plantebeskyttelse|plantenbescherming|"
                r"وقاية النبات|защита растений", re.I), 8),
    (re.compile(r"regulated pest|pest list|list of pests|liste des organismes|"
                r"organisme[s]? nuisible|lista de plagas|plaga[s]? reglamentada|"
                r"lista de pragas|geregelte[r]? schadorganismus|schadorganismen|"
                r"organismi nocivi|elenco dei parassiti|kenk[eė]j[uų] s[aą]ra[sš]as|"
                r"قائمة الآفات|перечень вредных", re.I), 8),
    (re.compile(r"phytosanit|fitosanitari|fitosanitario|phytosanitaire|"
                r"plant health|sant[eé] des v[eé]g[eé]taux|sanidad vegetal|"
                r"plantesundhed|pflanzengesundheit", re.I), 6),
    (re.compile(r"legislat|l[eé]gislation|legislaci[oó]n|legisla[cç][aã]o|rechtsvorschrift|"
                r"gesetz|legislazione|teis[eė]s aktai|l[oö]ggj[oö]f|تشريع|законодательств", re.I), 5),
    (re.compile(r"import requirement|importation|einfuhr|importaci[oó]n|importa[cç][aã]o|"
                r"innflutningur|import", re.I), 3),
    (re.compile(r"\bpest[s]?\b|\bplaga[s]?\b|\bpraga[s]?\b|sch[aä]dling|parassit|"
                r"kenk[eė]jas|skaðvald|meindýr|d[aă]un[aă]tor|آف[ةات]|вредн", re.I), 3),
    (re.compile(r"organism|organismes|organismos|organisme", re.I), 3),
    (re.compile(r"smitvarn|plöntusjúkdóm|sjúkdóm|plant disease|maladie des plantes", re.I), 4),
    (re.compile(r"\bplants?\b|\bplantes?\b|\bplantas?\b|\bpiante\b|\baugal|plöntu|plontu|"
                r"\bplante[rs]?\b|\bplanta[s]?\b", re.I), 2),
]

NEG_RE = re.compile(
    r"privacy|gdpr|cookie|organigram|organigrama|organogram|cod de etic|codul etic|"
    r"annual report|raport de activitate|raport anual|raport de evaluare|"
    r"achizit|procurement|tender|contract|"
    r"job|career|carier|vacanc|"
    r"press release|comunicat|news|noticias|actualit|"
    r"event|calendar|agenda|"
    r"login|sign in|register|search|contact|about us|accessibility|"
    r"sitemap|site map|facebook|twitter|linkedin|youtube|instagram|"
    r"politica de confidentialitate|datenschutz|impressum|disclaimer|terms of use|"
    r"cookie policy|legal notice|help|faq|procedura|"
    r"plan anual de achizitii|program de achizitii|hotarare nr\. 1\.636", re.I)

# Multilingual verification vocabulary.  D.TERMS (English) remains the primary
# check; this catches national-language documents that would otherwise fail
# only because they are not written in English.
LOCAL_TERMS = re.compile(
    r"quarantin|quarantaine|cuarentena|quarentena|karantin|karant[eé]n|karantæne|"
    r"protecci[oó]n vegetal|prote[cç][aã]o vegetal|pflanzenschutz|protezione delle piante|"
    r"augal[uų] apsauga|plöntuvernd|plantebeskyttelse|plantenbescherming|"
    r"organisme[s]? nuisible|organismos nocivos|organismi nocivi|schadorganismus|"
    r"schadorganismen|sch[aä]dling|plaga[s]?|praga[s]?|d[aă]un[aă]tor|meindýr|skaðvald|"
    r"kenk[eė]j|fitosanitari|fitosanitario|phytosanitaire|pflanzengesundheit|"
    r"legislat|l[eé]gislation|legislaci[oó]n|legisla[cç][aã]o|rechtsvorschrift|gesetz|"
    r"legislazione|teis[eė]s aktai|l[oö]ggj[oö]f|regluger[ðd]|"
    r"innflutningur|importaci[oó]n|importa[cç][aã]o|einfuhr|importation|"
    r"plant health|sant[eé] des v[eé]g[eé]taux|sanidad vegetal|"
    r"list[ea]? (des|de|di|da)|elenco|s[aą]ra[sš]as|"
    r"آف[ةات]|قائمة|حجر|وقاية النبات|تشريع|"
    r"карантин|защита растений|вредн|перечень|законодательств", re.I)

# Strict plant-health core used for verification.  Generic legislation/import
# words are deliberately excluded so that unrelated laws do not pass.
CORE_TERMS = re.compile(
    r"quarantin|quarantaine|cuarentena|quarentena|karantin|karant[eé]n|karantæne|"
    r"plant protection|protection des v[eé]g[eé]taux|protecci[oó]n vegetal|"
    r"prote[cç][aã]o vegetal|pflanzenschutz|protezione delle piante|augal[uų] apsauga|"
    r"plöntuvernd|plontuvernd|plantebeskyttelse|plantenbescherming|"
    r"regulated pest|pest list|list of pests|organisme[s]? nuisible|organismos nocivos|"
    r"organismi nocivi|schadorganismus|schadorganismen|sch[aä]dling|"
    r"phytosanit|fitosanitari|fitosanitario|phytosanitaire|plant health|"
    r"sant[eé] des v[eé]g[eé]taux|sanidad vegetal|pflanzengesundheit|"
    r"\bpest[s]?\b|\bplaga[s]?\b|\bpraga[s]?\b|d[aă]un[aă]tor|meindýr|skaðvald|kenk[eė]j|"
    r"آف[ةات]|حجر زراعي|وقاية النبات|карантин|защита растений|вредн", re.I)


# ---------------------------------------------------------------- basic utils
def now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def norm_ascii(s: str) -> str:
    s = unicodedata.normalize("NFKD", s or "")
    s = s.encode("ascii", "ignore").decode()
    return re.sub(r"\s+", " ", s).strip().lower()


def clean_url(url: str) -> str:
    p = urllib.parse.urlparse(url)
    return urllib.parse.urlunparse((p.scheme or "https", p.netloc, p.path,
                                    p.params, p.query, ""))


def safe_url(url: str) -> str:
    p = urllib.parse.urlsplit(url)
    return urllib.parse.urlunsplit((
        p.scheme or "https", p.netloc,
        urllib.parse.quote(p.path, safe="/%"),
        urllib.parse.quote(p.query, safe="=&%"),
        "",
    ))


def url_key(url: str) -> str:
    p = urllib.parse.urlparse(url)
    path = re.sub(r"/+$", "", p.path)
    return (p.netloc.lower().replace(":443", "") + path).lower()


def host_of(url: str) -> str:
    try:
        return urllib.parse.urlparse(url).netloc.lower().split("@")[-1].split(":")[0]
    except Exception:
        return ""


def root_domain(host: str) -> str:
    parts = (host or "").lower().split(".")
    if len(parts) >= 3 and parts[-2] in {"co", "com", "gov", "gob", "org", "ac",
                                         "edu", "go", "gouv", "govt", "ltd"}:
        return ".".join(parts[-3:])
    return ".".join(parts[-2:]) if len(parts) >= 2 else host


def same_site(url: str, site: str) -> bool:
    h = host_of(url)
    s = host_of(site)
    if not h or not s:
        return False
    return h == s or h.endswith("." + s) or s.endswith("." + h) or root_domain(h) == root_domain(s)


def is_official_url(url: str, site: str = "") -> bool:
    h = host_of(url)
    if site and same_site(url, site):
        return True
    if h.endswith((".gov", ".gob", ".gouv", ".govt", ".gc.ca", ".europa.eu",
                   ".gov.uk", ".go.jp", ".go.kr", ".gv.at", ".admin.ch")):
        return True
    if any(t in h for t in (".gov.", ".gob.", ".gouv.", ".govt.")):
        return True
    return h in {"ippc.int", "www.ippc.int", "fao.org", "www.fao.org",
                 "island.is", "www.island.is", "althingi.is", "www.althingi.is",
                 "eur-lex.europa.eu"}


def atomic_write_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, path)


def strip_tags(h: str) -> str:
    h = re.sub(r"<(script|style|noscript)[^>]*>.*?</\1>", " ", h, flags=re.S | re.I)
    h = re.sub(r"<br\s*/?>", "\n", h, flags=re.I)
    h = re.sub(r"</(p|tr|div|li|h\d|td|th)>", "\n", h, flags=re.I)
    h = re.sub(r"<[^>]+>", " ", h)
    h = html.unescape(h)
    h = re.sub(r"[ \t\r\f\v]+", " ", h)
    h = re.sub(r"\n\s*\n+", "\n", h)
    return h.strip()


def decode_html(raw: bytes, ctype: str = "") -> str:
    m = re.search(r"charset=([\w-]+)", ctype or "", re.I)
    if not m:
        head = raw[:4096].decode("ascii", "ignore")
        m = re.search(r'charset=["\']?([\w-]+)', head, re.I)
    enc = (m.group(1) if m else "utf-8").lower()
    for e in (enc, "utf-8", "cp1252", "latin-1"):
        try:
            return raw.decode(e, "replace")
        except Exception:
            continue
    return raw.decode("utf-8", "replace")


# ---------------------------------------------------------------- HTTP
def _urllib_fetch(url: str, timeout: int, max_bytes: int):
    req = urllib.request.Request(safe_url(url), headers={
        "User-Agent": UA,
        "Accept": "text/html,application/xhtml+xml,application/pdf,*/*;q=0.8",
        "Accept-Language": "en,fr,es,de,it,pt;q=0.8",
    })
    last = None
    for ctx in (ssl.create_default_context(), None):
        try:
            kw = {"timeout": timeout}
            if ctx is None:
                c = ssl.create_default_context()
                c.check_hostname = False
                c.verify_mode = ssl.CERT_NONE
                kw["context"] = c
            else:
                kw["context"] = ctx
            with urllib.request.urlopen(req, **kw) as r:
                data = r.read(max_bytes + 1)[:max_bytes]
                return (data, r.geturl(), r.headers.get("Content-Type", ""), "")
        except Exception as exc:
            last = exc
    return (b"", url, "", str(last)[:180])


def _curl_fetch(url: str, timeout: int, max_bytes: int):
    if not shutil.which("curl"):
        return (b"", url, "", "curl unavailable")
    cmd = ["curl", "-k", "-L", "-sS", "--compressed",
           "--connect-timeout", "8", "--max-time", str(timeout),
           "--max-filesize", str(max_bytes),
           "-A", UA,
           "-H", "Accept: text/html,application/xhtml+xml,application/pdf,*/*;q=0.8",
           "-H", "Accept-Language: en,fr,es,de,it,pt;q=0.8",
           safe_url(url)]
    try:
        p = subprocess.run(cmd, capture_output=True, timeout=timeout + 10)
        err = p.stderr.decode("utf-8", "replace").strip()
        return (p.stdout[:max_bytes], url, "", err[:180])
    except Exception as exc:
        return (b"", url, "", str(exc)[:180])


def _fatal_fetch_error(err: str) -> bool:
    return bool(re.search(r"Maximum file size|Operation timed out|Could not resolve|"
                          r"Failed to connect|Connection refused|SSL|TLS|"
                          r"schannel|handshake", err or "", re.I))


def fetch_url(url: str, timeout: int = 20, max_bytes: int = 8 * 1024 * 1024,
              prefer_curl: bool = False):
    """Return (bytes, final_url, content_type, error). urllib/curl with fallback."""
    if prefer_curl:
        data, final, ctype, err = _curl_fetch(url, timeout, max_bytes)
        if data:
            return data, final, ctype, ""
        if _fatal_fetch_error(err):
            return b"", url, "", err
        data2, final2, ctype2, err2 = _urllib_fetch(url, timeout, max_bytes)
        return (data2, final2, ctype2, "") if data2 else (b"", url, "", err or err2)
    data, final, ctype, err = _urllib_fetch(url, timeout, max_bytes)
    if data:
        return data, final, ctype, ""
    data2, final2, ctype2, err2 = _curl_fetch(url, timeout, max_bytes)
    if data2:
        return data2, final2, ctype2, ""
    return b"", url, "", (err or err2 or "fetch failed")


def looks_blocked(raw: bytes) -> bool:
    head = raw[:3000].decode("utf-8", "replace").lower()
    return ("just a moment" in head or "cf-chl" in head or
            "attention required! | cloudflare" in head or
            "enable javascript and cookies" in head)


def fetch_html(url: str, timeout: int = 25):
    data, final, ctype, err = fetch_url(url, timeout, 8 * 1024 * 1024)
    if not data:
        return None, final, ctype, err
    if looks_blocked(data):
        return None, final, ctype, "blocked (cloudflare/JS challenge)"
    return decode_html(data, ctype), final, ctype, ""


# ---------------------------------------------------------------- IPPC
def ippc_slug_map() -> dict:
    cache_file = WORK / "ippc_list.html"
    h = ""
    for _ in range(2):
        page, _, _, err = fetch_html("https://www.ippc.int/en/countries/all/list-countries/", 35)
        if page and "/countries/" in page:
            h = page
            cache_file.parent.mkdir(parents=True, exist_ok=True)
            cache_file.write_text(h, encoding="utf-8")
            break
        time.sleep(1.0)
    if not h and cache_file.exists():
        h = cache_file.read_text(encoding="utf-8", errors="replace")
    pairs = re.findall(r'<a[^>]+href="/countries/([^"/]+)/"[^>]*>\s*([^<]+?)\s*</a>', h)
    return {norm_ascii(html.unescape(n)): s for s, n in pairs}


def slug_for(country: str, slugs: dict):
    for key in (country, country.split(",")[0], country.split("(")[0]):
        s = slugs.get(norm_ascii(key))
        if s:
            return s
    return IPPC_SLUG_EXTRA.get(country)


def repair_site(url: str) -> str:
    u = (url or "").strip()
    if u in SITE_REPAIR:
        return SITE_REPAIR[u]
    if not u:
        return ""
    if not u.lower().startswith(("http://", "https://")):
        u = "http://" + u
    p = urllib.parse.urlsplit(u)
    netloc = p.netloc
    if "@" in netloc:  # e.g. http://www.info@ncpq.ly
        netloc = netloc.split("@")[-1]
        u = urllib.parse.urlunsplit((p.scheme, netloc, p.path, p.query, ""))
    return u


def ippc_nppo_site(slug: str):
    """Return (website, error) from an IPPC country page."""
    if not slug:
        return None, "no IPPC slug"
    page, _, _, err = fetch_html("https://www.ippc.int/en/countries/%s/" % slug, 30)
    if not page:
        return None, "IPPC country page unavailable: " + (err or "empty")
    m = re.search(r'Website:\s*(?:</[^>]+>\s*)*(?:<[^>]+>\s*)*<a[^>]+href="([^"]+)"',
                  page, re.S | re.I)
    site = html.unescape(m.group(1)).strip() if m else None
    if not site:
        # Fallback: an external anchor whose visible text is a URL.
        for u, t in re.findall(r'<a[^>]+href="(https?://[^"]+)"[^>]*>(.*?)</a>', page, re.S | re.I):
            u = html.unescape(u).strip()
            if any(x in u for x in ("ippc.int", "fao.org", "twitter", "facebook", "linkedin",
                                    "youtube", "instagram", "elearning", "ephyto")):
                continue
            txt = html.unescape(re.sub(r"<[^>]+>", "", t)).strip()
            if "http" in txt or txt.lower() in ("website", "nppo website"):
                site = u
                break
    return (repair_site(site), "") if site else (None, "IPPC page has no NPPO website")


# ---------------------------------------------------------------- crawling
def extract_anchors(base: str, page: str):
    out = []
    for m in re.finditer(r'<a\b[^>]*href\s*=\s*["\']([^"\']+)["\'][^>]*>(.*?)</a>',
                         page, re.S | re.I):
        href = html.unescape(m.group(1)).strip()
        if not href or href.startswith(("#", "mailto:", "tel:", "javascript:", "data:")):
            continue
        text = html.unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", m.group(2)))).strip()
        try:
            full = urllib.parse.urljoin(base, href)
        except Exception:
            continue
        if not full.lower().startswith(("http://", "https://")):
            continue
        out.append({"url": full, "text": text})
    return out


def text_score(s: str) -> int:
    s = s or ""
    score = 0
    for pat, w in POS_TERMS:
        if pat.search(s):
            score += w
    if NEG_RE.search(s):
        score -= 6
    # Generic "download"/"leer más" links carry no signal by themselves.
    if re.fullmatch(r"(descargar|download|leer m[aá]s|read more|more|pdf|ver|voir|"
                    r"hier|hier herunterladen|scaricare|t[cç]lecharger)[\s.!:]*", s.strip(), re.I):
        score -= 2
    return score


def doc_score(url: str, text: str, country: str, site: str = "") -> int:
    s = text_score(text + " " + urllib.parse.unquote(url))
    low = url.lower()
    if PDF_EXT_RE.search(low):
        s += 5
    elif re.search(r"\.docx?(?:$|[?#])", low):
        s += 4
    elif re.search(r"\.xlsx?(?:$|[?#])", low):
        s += 3
    elif re.search(r"/(download|downloads|docs?|documents?|files?|media|wp-content/uploads)/", low):
        s += 2
    if D.country_hit((text or "") + " " + urllib.parse.unquote(url), country):
        s += 2
    if site and not same_site(url, site):
        s -= 4  # off-site CDN/asset links are weaker evidence than NPPO-hosted files
    if re.search(r"animal|veterinar|livestock|sant[eé] animale|sanidad animal|zoonos|"
                 r"slaughter|sl[aá]tur|matarborn|food hygiene|haccp|geit|sauðfj[aá]r", low) \
            and not re.search(r"plant|pest|quarantin|carantin|phytosanit|plaga|nuisible", low):
        s -= 6
    return s


def page_score(url: str, text: str, country: str) -> int:
    s = text_score(text + " " + urllib.parse.unquote(url))
    low = url.lower()
    if re.search(r"/(news|press|events?|calendar|jobs?|careers?|login|search|contact|about|"
                 r"gallery|media|video|faq|sitemap)(/|$)", low):
        s -= 6
    if D.country_hit((text or "") + " " + urllib.parse.unquote(url), country):
        s += 1
    return s


def sitemap_pages(site: str, country: str, limit: int = 4):
    """Discover keyword-matching pages from /sitemap.xml (direct NPPO site)."""
    base = "{0.scheme}://{0.netloc}".format(urllib.parse.urlsplit(site))
    found = []
    try:
        data, final, ctype, err = fetch_url(base + "/sitemap.xml", 20, 5 * 1024 * 1024)
        if not data:
            return []
        txt = data.decode("utf-8", "replace")
        locs = re.findall(r"<loc>\s*([^<\s]+)\s*</loc>", txt)
        subs = [l for l in locs if l.lower().endswith(".xml")]
        urls = [l for l in locs if not l.lower().endswith(".xml")]
        for sub in subs[:2]:
            d2, _, _, _ = fetch_url(html.unescape(sub), 15, 4 * 1024 * 1024)
            if d2:
                urls += re.findall(r"<loc>\s*([^<\s]+)\s*</loc>",
                                   d2.decode("utf-8", "replace"))
        seen = set()
        for u in urls:
            u = html.unescape(u)
            if url_key(u) in seen:
                continue
            seen.add(url_key(u))
            sc = page_score(u, "", country) + text_score(urllib.parse.unquote(u))
            if sc >= 5 and not DOC_EXT_RE.search(u):
                found.append({"url": u, "text": "", "score": sc})
        found.sort(key=lambda x: -x["score"])
    except Exception:
        return []
    return found[:limit]


def crawl_nppo(site: str, country: str, max_pages: int = 4):
    """BFS crawl homepage + up to 2 levels. Return (docs, html_pages, stats)."""
    docs = {}
    pages = {}
    errors = []
    frontier = [{"url": site, "text": "homepage", "score": 100, "depth": 0}]
    visited = set()
    scanned = 0
    reachable = False

    while frontier and scanned < max_pages:
        frontier.sort(key=lambda x: (-x["score"], x["depth"]))
        item = frontier.pop(0)
        key = url_key(item["url"])
        if key in visited:
            continue
        visited.add(key)
        page, final, ctype, err = fetch_html(item["url"], 30)
        scanned += 1
        if page is None:
            errors.append({"url": item["url"], "error": err or "empty"})
            continue
        reachable = True
        pkey = url_key(final or item["url"])
        body = strip_tags(page)
        pages[pkey] = {
            "url": final or item["url"],
            "title": item.get("text") or "NPPO page",
            "score": max(item["score"], page_score(final or item["url"], body[:20000], country)),
            "depth": item["depth"],
            "text": body,
        }
        for a in extract_anchors(final or item["url"], page):
            u = a["url"]
            if DOC_EXT_RE.search(u) or re.search(r"/(download|downloads|getfile|serveblob|"
                                                 r"getdocument|file)(/|\?|$)", u, re.I):
                sc = doc_score(u, a["text"], country, site)
                k = url_key(u)
                prev = docs.get(k)
                if prev is None or sc > prev["score"]:
                    docs[k] = {"url": u, "title": a["text"], "score": sc,
                               "from": final or item["url"], "depth": item["depth"]}
                continue
            if item["depth"] >= 2 or not same_site(u, site):
                continue
            sc = page_score(u, a["text"], country)
            if sc < 4:
                continue
            if any(url_key(x["url"]) == url_key(u) for x in frontier):
                continue
            frontier.append({"url": u, "text": a["text"], "score": sc,
                             "depth": item["depth"] + 1})

    # Sitemap fallback when the homepage exposes no useful navigation.
    if reachable and len(pages) <= 1 and len(docs) < 2:
        for s in sitemap_pages(site, country):
            if url_key(s["url"]) in visited:
                continue
            page, final, ctype, err = fetch_html(s["url"], 25)
            scanned += 1
            if page is None:
                errors.append({"url": s["url"], "error": err or "empty"})
                continue
            pages[url_key(final or s["url"])] = {
                "url": final or s["url"], "title": s["text"] or "sitemap page",
                "score": s["score"], "depth": 1, "text": strip_tags(page),
            }
            for a in extract_anchors(final or s["url"], page):
                if DOC_EXT_RE.search(a["url"]):
                    sc = doc_score(a["url"], a["text"], country, site)
                    k = url_key(a["url"])
                    if k not in docs or sc > docs[k]["score"]:
                        docs[k] = {"url": a["url"], "title": a["text"], "score": sc,
                                   "from": final or s["url"], "depth": 1}
            if scanned >= max_pages + 3:
                break

    return list(docs.values()), list(pages.values()), {
        "reachable": reachable, "pages_scanned": scanned, "errors": errors[:8],
    }


# ---------------------------------------------------------------- document text
def pdf_text(path: Path) -> str:
    exe = shutil.which("pdftotext") or r"C:\Users\17711\.zcode\preinstalled-tools\production\bin\pdftotext.exe"
    try:
        out = subprocess.run([exe, "-q", "-l", "80", "-enc", "UTF-8", str(path), "-"],
                             capture_output=True, timeout=120)
        txt = out.stdout.decode("utf-8", "replace")
        if len(txt.strip()) > 40:
            return txt
    except Exception:
        pass
    try:
        from pypdf import PdfReader
        reader = PdfReader(str(path))
        return "\n".join((pg.extract_text() or "") for pg in reader.pages[:80])
    except Exception:
        return ""


def zip_text(path: Path) -> str:
    try:
        with zipfile.ZipFile(path) as z:
            names = z.namelist()
            parts = []
            for name in names:
                if name in ("word/document.xml", "xl/sharedStrings.xml") or \
                        re.match(r"xl/worksheets/sheet\d+\.xml$", name):
                    xml = z.read(name).decode("utf-8", "replace")
                    parts.append(re.sub(r"<[^>]+>", " ", xml))
            return html.unescape(" ".join(parts))
    except Exception:
        return ""


def doc_text_from_bytes(data: bytes, ctype: str, url: str):
    """Return (text, kind, needs_ocr, error)."""
    low = (ctype or "").lower()
    path_ext = (urllib.parse.urlparse(url).path.rsplit(".", 1)[-1] or "").lower()
    kind = "pdf" if ("pdf" in low or data[:5] == b"%PDF-") else path_ext
    if kind == "pdf" or data[:5] == b"%PDF-":
        key = hashlib.sha1(clean_url(url).encode("utf-8")).hexdigest()[:20]
        DL.mkdir(parents=True, exist_ok=True)
        p = DL / (key + ".pdf")
        p.write_bytes(data)
        txt = pdf_text(p)
        return txt, "pdf", len(txt.strip()) < 200, ""
    if kind in ("docx", "xlsx", "odt", "ods") or data[:2] == b"PK":
        key = hashlib.sha1(clean_url(url).encode("utf-8")).hexdigest()[:20]
        DL.mkdir(parents=True, exist_ok=True)
        p = DL / (key + "." + (kind or "zip"))
        p.write_bytes(data)
        return zip_text(p), kind or "zip", False, ""
    if kind == "doc" or data[:4] == b"\xd0\xcf\x11\xe0":
        return "", "doc", False, "legacy .doc binary not extracted"
    txt = strip_tags(decode_html(data, ctype))
    return txt, "html", False, ""


TEXT_CACHE = {}


def get_document(url: str, timeout: int = 15):
    """Fetch + extract a candidate document. Cached by URL."""
    k = clean_url(url)
    if k in TEXT_CACHE:
        return TEXT_CACHE[k]
    data, final, ctype, err = fetch_url(url, timeout, 20 * 1024 * 1024,
                                        prefer_curl=True)
    if not data:
        res = {"text": "", "kind": "", "needs_ocr": False,
               "error": err or "download failed", "content_type": ctype}
        TEXT_CACHE[k] = res
        return res
    text, kind, needs_ocr, xerr = doc_text_from_bytes(data, ctype, final or url)
    res = {"text": text, "kind": kind, "needs_ocr": needs_ocr,
           "error": xerr, "content_type": ctype}
    TEXT_CACHE[k] = res
    return res


# ---------------------------------------------------------------- verify/judge
def trim_multilingual(text: str, limit: int = 6000) -> str:
    text = re.sub(r"\n{3,}", "\n\n", text)
    if len(text) <= limit:
        return text
    low = text.lower()
    pos = -1
    for kw in ("quarantine", "pest", "annexe", "annex", "liste", "lista",
               "organismes nuisibles", "plagas", "organismi nocivi", "schadorganismus",
               "plöntu", "kenkėj", "قائمة", "آفة", "карантин"):
        i = low.find(kw)
        if i >= 0 and (pos < 0 or i < pos):
            pos = i
    if pos > limit // 2:
        return text[max(0, pos - 1500):max(0, pos - 1500) + limit]
    return text[:limit]


def country_hit(text: str, country: str) -> bool:
    """D.country_hit plus ASCII-folding and a guard against generic tokens."""
    text = text or ""
    hit = D.country_hit(text, country)
    if not hit:
        low = norm_ascii(text)
        for key in (country, country.split(",")[0], country.split("(")[0]):
            k = norm_ascii(key)
            if len(k) >= 4 and re.search(r"\b" + re.escape(k) + r"\b", low):
                hit = True
                break
            toks = [t for t in re.split(r"[^a-z]+", k) if len(t) >= 4]
            if any(re.search(r"\b" + re.escape(t) + r"\b", low) for t in toks):
                hit = True
                break
    if not hit:
        return False
    low = norm_ascii(text)
    generic = {"islands", "republic", "states", "minor", "outlying", "saint",
               "and", "the", "british", "virgin", "china", "korea", "guinea"}
    toks = [t for t in re.split(r"[^A-Za-z]+", country) if len(t) >= 4]
    strong = [t for t in toks if t.lower() not in generic]
    if len(toks) > 1 and strong:
        return any(t.lower() in low for t in strong)
    return True


def judge_candidate(country: str, cand: dict, key: str):
    J.fetch_text = lambda url, *a, **k: TEXT_CACHE.get(clean_url(url), {}).get("text", "")
    J.trim = trim_multilingual
    return J.judge(country, cand, key)


# ---------------------------------------------------------------- country
def build_candidates(docs, pages, site, country):
    cands = []
    for d in sorted(docs, key=lambda x: -x["score"])[:7]:
        if d["score"] < 2:
            continue
        cands.append({
            "title": (d.get("title") or "").strip() or urllib.parse.unquote(
                urllib.parse.urlparse(d["url"]).path.rsplit("/", 1)[-1])[:120],
            "url": clean_url(d["url"]),
            "provider": host_of(d["url"]),
            "site": host_of(d["url"]),
            "source_page": d.get("from", ""),
            "score": d["score"],
            "kind_hint": "document",
        })
    home_key = url_key(site)
    for p in sorted(pages, key=lambda x: -x.get("score", 0)):
        if p.get("depth", 0) == 0 and cands:
            continue  # homepage only as a last resort
        if p.get("score", 0) < 5:
            continue
        body = p.get("text") or ""
        if not (LOCAL_TERMS.search(body) or TERMS.search(body)):
            continue
        cands.append({
            "title": p.get("title") or "NPPO page",
            "url": clean_url(p["url"]),
            "provider": host_of(p["url"]),
            "site": host_of(p["url"]),
            "source_page": site,
            "score": p.get("score", 0),
            "kind_hint": "html",
            "_text": body,
        })
    # Deduplicate, keeping higher score
    uniq = {}
    for c in cands:
        k = url_key(c["url"])
        if k not in uniq or c["score"] > uniq[k]["score"]:
            uniq[k] = c
    out = sorted(uniq.values(), key=lambda x: (-x["score"], x["url"]))
    return out[:8]


def process_country(g: dict, slug: str, api_key: str, max_judge: int):
    country = g["country"]
    rec = {
        "country": country,
        "region": g.get("region") or "",
        "qpd_url": g.get("qpd_url") or "",
        "ippc_slug": slug or "",
        "nppo_url": "",
        "nppo_reachable": False,
        "status": "",
        "pages_scanned": 0,
        "n_candidates": 0,
        "candidates": [],
        "errors": [],
    }
    if not slug:
        rec["status"] = "no_ippc_page"
        rec["errors"].append("country is not in the IPPC country index (no slug)")
        return rec

    site, site_err = ippc_nppo_site(slug)
    time.sleep(0.35)
    if not site:
        rec["status"] = "no_nppo_website"
        rec["errors"].append(site_err)
        return rec
    rec["nppo_url"] = site

    docs, pages, stats = crawl_nppo(site, country)
    rec["nppo_reachable"] = stats["reachable"]
    rec["pages_scanned"] = stats["pages_scanned"]
    rec["errors"] = stats["errors"]
    if not stats["reachable"]:
        rec["status"] = "nppo_unreachable"
        return rec

    cands = build_candidates(docs, pages, site, country)
    rec["candidates"] = [{
        "title": c["title"], "url": c["url"], "provider": c["provider"],
        "site": c.get("site", ""), "source_page": c.get("source_page", ""),
        "score": c["score"], "verified": False, "content_chars": 0,
        "needs_ocr": False, "judgment": None,
    } for c in cands]
    if not cands:
        rec["status"] = "no_candidates"
        return rec

    judged = 0
    pairs = list(zip(cands, rec["candidates"]))
    doc_pairs = [p for p in pairs if p[0].get("kind_hint") == "document"]
    html_pairs = [p for p in pairs if p[0].get("kind_hint") != "document"]
    ordered = doc_pairs[:2] + html_pairs[:2] + doc_pairs[2:] + html_pairs[2:]
    for idx, (src, dst) in enumerate(ordered):
        if idx >= 4:
            dst["skipped"] = "per-country check cap (top 2 documents + top 2 pages)"
            continue
        text = src.get("_text") or ""
        if src.get("kind_hint") == "document":
            got = get_document(src["url"])
            text = got["text"]
            dst["needs_ocr"] = bool(got["needs_ocr"])
            dst["doc_kind"] = got.get("kind", "")
            if got.get("error"):
                dst["error"] = got["error"]
        else:
            # HTML candidate: make its already-fetched body available to judge().
            TEXT_CACHE[clean_url(dst["url"])] = {
                "text": text, "kind": "html", "needs_ocr": False, "error": ""}
        dst["content_chars"] = len(text or "")
        terms_en = bool(TERMS.search(text or ""))
        terms_core = bool(CORE_TERMS.search(text or ""))
        ch = country_hit(text or "", country)
        official = is_official_url(dst["url"], site)
        dst["terms_hit_en"] = terms_en
        dst["terms_hit_local"] = terms_core
        dst["terms_hit"] = bool(terms_en or terms_core)
        dst["country_hit"] = ch
        dst["verified"] = bool((terms_en or terms_core) and (ch or official)
                               and len(text or "") >= 200 and not dst["needs_ocr"])
        if dst["verified"]:
            m = (D.TERMS.search(text) or CORE_TERMS.search(text)
                 or re.search(r"pest|plaga|praga|nuisible|آفة", text, re.I))
            if m:
                st = max(0, m.start() - 120)
                dst["excerpt"] = re.sub(r"\s+", " ", text[st:st + 360])
        if dst["verified"] and judged < max_judge:
            for attempt in range(2):
                try:
                    j = judge_candidate(country, dst, api_key)
                    if (j or {}).get("verdict") != "error":
                        dst["judgment"] = j
                        break
                    dst["judgment"] = j
                except Exception as exc:
                    dst["judgment"] = {"verdict": "error", "reason": str(exc)[:160],
                                       "judged_at": now()}
                time.sleep(1.0)
            judged += 1
            time.sleep(0.35)
        time.sleep(0.15)

    rec["n_candidates"] = len(rec["candidates"])
    if any(c.get("verified") for c in rec["candidates"]):
        rec["status"] = "ok"
    else:
        rec["status"] = "ok_no_verified"
    return rec


# ---------------------------------------------------------------- output
def judge_pending_existing(out, api_key, max_per_country: int = 3) -> int:
    """Judge verified candidates left unjudged by a previous capped run."""
    done = 0
    for rec in out:
        already = sum(1 for x in rec.get("candidates") or [] if x.get("judgment"))
        for x in rec.get("candidates") or []:
            if already >= max_per_country:
                break
            if not x.get("verified") or x.get("judgment"):
                continue
            got = get_document(x["url"])
            text = got.get("text") or ""
            x["content_chars"] = len(text)
            x["needs_ocr"] = bool(got.get("needs_ocr"))
            x["doc_kind"] = got.get("kind", "")
            if got.get("error"):
                x["error"] = got["error"]
            if len(text) < 200 or x["needs_ocr"]:
                x["verified"] = False
                continue
            try:
                x["judgment"] = judge_candidate(rec["country"], x, api_key)
            except Exception as exc:
                x["judgment"] = {"verdict": "error", "reason": str(exc)[:160],
                                 "judged_at": now()}
            already += 1
            done += 1
            time.sleep(0.4)
    return done


def promoted_from(out):
    docs = []
    for rec in out:
        for x in rec.get("candidates") or []:
            j = x.get("judgment") or {}
            if j.get("verdict") not in ("full_list", "partial") or not j.get("country_match"):
                continue
            blob = (j.get("evidence") or "").lower() or (x.get("title") or "").lower()
            if re.search(r"goat pox|hog cholera|rinderpest|swine fever|foot and mouth|"
                         r"animal health|veterinary|livestock|sant[eé] animale|sanidad animal", blob) \
                    and not re.search(r"plant|\bpest|insect|\bmite\b|nematode|\bfung|bacteri|\bvirus\b|"
                                      r"\bweed\b|organism|phytosanit|v[eé]g[eé]tal|plaga|nuisible|"
                                      r"آفة|fruit fly|thrips|weevil|moth|aphid|whitefly|borer|canker", blob):
                continue
            official = is_official_url(x.get("url", ""), rec.get("nppo_url", ""))
            docs.append({
                "country": rec["country"],
                "region": rec.get("region", ""),
                "title": x.get("title", ""),
                "url": x.get("url", ""),
                "provider": x.get("provider", ""),
                "source_kind": "government" if official else "secondary",
                "verdict": j.get("verdict"),
                "evidence": j.get("evidence", ""),
                "tier": "primary" if official else "secondary",
                "judged_at": j.get("judged_at"),
            })
    return docs


def write_outputs(out, partial=False):
    atomic_write_json(OUT, {
        "generated": now(),
        "source": ("IPPC country index/country pages -> NPPO official website links -> "
                   "direct crawl of NPPO sites (homepage + 1-2 levels) -> PDF text via "
                   "pdftotext; scanned PDFs flagged needs_ocr and not judged"),
        "note": ("Round-4 NPPO direct-route candidates for coverage-gap countries. "
                 "verified = readable text (>=200 chars) containing quarantine vocabulary "
                 "and either the country name or an official NPPO host. Promotion requires "
                 "a deepseek-chat verdict of full_list/partial with country_match and "
                 "plant-relevant evidence. Links only; verify before citing."
                 + (" IN-PROGRESS SNAPSHOT" if partial else "")),
        "n": len(out),
        "countries": out,
    })
    docs = promoted_from(out)
    atomic_write_json(PROMOTED, {
        "generated": now(),
        "note": ("Round-4 NPPO direct-route promotions: deepseek-chat accepted the document "
                 "as an enumerated quarantine/regulated pest list (full_list or partial) for "
                 "the named country. primary = NPPO/government host; secondary = other host. "
                 "Verify before citing."),
        "n_documents": len(docs),
        "n_countries": len({d["country"] for d in docs}),
        "documents": docs,
    })


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--only", default="")
    ap.add_argument("--refresh", default="", help="semicolon/comma-separated countries to redo")
    ap.add_argument("--sleep", type=float, default=0.4)
    ap.add_argument("--max-judge", type=int, default=2, help="max judgments per country")
    ap.add_argument("--max-pages", type=int, default=4, help="max HTML pages crawled per country")
    ap.add_argument("--time-budget", type=float, default=1500)
    ap.add_argument("--judge-pending", action="store_true",
                    help="judge verified candidates left unjudged in an existing output")
    args = ap.parse_args()
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

    api_key = D.api_key()
    print("api key loaded: ok", flush=True)
    J.fetch_text = lambda url, *a, **k: TEXT_CACHE.get(clean_url(url), {}).get("text", "")
    J.trim = trim_multilingual
    _orig_post_json = J.post_json
    J.post_json = lambda url, payload, key, timeout=90: _orig_post_json(
        url, payload, key, 40)

    gaps = json.loads(GAPS.read_text(encoding="utf-8"))["gaps"]
    if args.only:
        wanted = {x.strip().lower() for x in re.split(r"[,;]", args.only) if x.strip()}
        gaps = [g for g in gaps if g["country"].lower() in wanted]
    if args.limit:
        gaps = gaps[:args.limit]

    slugs = ippc_slug_map()
    print("IPPC slugs:", len(slugs), flush=True)

    out = []
    if OUT.exists():
        try:
            prev = json.loads(OUT.read_text(encoding="utf-8"))
            out = prev.get("countries") or []
            print("resume:", len(out), "countries", flush=True)
        except Exception:
            out = []
    refresh = {x.strip() for x in re.split(r"[,;]", args.refresh) if x.strip()}
    if refresh:
        out = [x for x in out if x["country"] not in refresh]
        print("refresh:", len(refresh), flush=True)
    done = {x["country"] for x in out}

    if args.judge_pending and out:
        n = judge_pending_existing(out, api_key)
        print("judge-pending completed:", n, flush=True)
        write_outputs(out)

    t0 = time.time()
    for i, g in enumerate(gaps):
        country = g["country"]
        if country in done:
            continue
        if time.time() - t0 > args.time_budget:
            print("TIME BUDGET reached; writing partial output", flush=True)
            break
        slug = slug_for(country, slugs)
        try:
            rec = process_country(g, slug, api_key, args.max_judge)
        except Exception as exc:
            rec = {
                "country": country, "region": g.get("region") or "",
                "qpd_url": g.get("qpd_url") or "", "ippc_slug": slug or "",
                "nppo_url": "", "nppo_reachable": False,
                "status": "error", "pages_scanned": 0, "n_candidates": 0,
                "candidates": [], "errors": [str(exc)[:200]],
            }
        out.append(rec)
        nv = sum(1 for c in rec["candidates"] if c.get("verified"))
        print("%2d/%d %-40s slug=%-26s site=%-30s status=%-16s cand=%d verified=%d" % (
            i + 1, len(gaps), country[:40], str(slug)[:26], host_of(rec["nppo_url"])[:30],
            rec["status"], rec["n_candidates"], nv), flush=True)
        write_outputs(out, partial=True)
        time.sleep(args.sleep)

    write_outputs(out, partial=False)
    print("wrote", OUT)
    print("wrote", PROMOTED)
    print("countries:", len(out),
          "| nppo sites:", sum(1 for x in out if x.get("nppo_url")),
          "| reachable:", sum(1 for x in out if x.get("nppo_reachable")),
          "| promoted docs:", sum(1 for x in promoted_from(out)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
