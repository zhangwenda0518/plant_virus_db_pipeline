# -*- coding: utf-8 -*-
"""Round 3 structured retrieval: FAOLEX + IPPC entry points for remaining gap countries.

Strategy
--------
1. IPPC national reporting obligation "List of Regulated Pests"
   (/en/countries/<slug>/reportingobligation/3) - parsed from the HTML country
   list; each row links to a detail page that carries the national list PDF or
   the NPPO's regulated-pest web page.  The "Legislation" obligation (/4) is
   used as a fallback when /3 has no row.
2. FAOLEX is a Cloudflare/JS application, so its result pages cannot be parsed
   directly.  We use the DeepSeek search tool restricted to
   site:faolex.fao.org and score hits by the FAOLEX country-code filename prefix.
3. Every deduplicated candidate is verified with fetch_text (national name +
   quarantine vocabulary, or an official IPPC list document), then judged with
   judge_country_files.judge().

Outputs
-------
data/site/country_files_round3_struct.json
data/site/country_files_promoted_round3_struct.json

Usage:
    python -I src/knowledge/quarantine_registry/fetch_country_files_round3_struct.py [--limit N] [--only Benin,Germany]
"""
from __future__ import annotations

import argparse
import html
import json
import os
import re
import shutil
import subprocess
import sys
import time
import unicodedata
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent.parent
sys.path.insert(0, str(ROOT / "src/knowledge/quarantine_registry"))

import deepseek_country_files as D  # noqa: E402
import judge_country_files as J  # noqa: E402

GAPS = ROOT / "data" / "site" / "country_files_gaps.json"
OUT = ROOT / "data" / "site" / "country_files_round3_struct.json"
PROMOTED = ROOT / "data" / "site" / "country_files_promoted_round3_struct.json"
WORK = ROOT / ".tmp_round3"
DL = WORK / "dl"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0 Safari/537.36")
TERMS = D.TERMS

# country -> (ISO3, extra aliases, extra FAOLEX filename prefixes)
META = {
    "American Samoa": ("ASM", ["American Samoa"], []),
    "Andorra": ("AND", [], []),
    "Anguilla": ("AIA", [], []),
    "Aruba": ("ABW", [], []),
    "Bahamas": ("BHS", ["The Bahamas"], []),
    "Belize": ("BLZ", [], []),
    "Benin": ("BEN", ["Bénin"], []),
    "Brunei Darussalam": ("BRN", ["Brunei"], []),
    "Cameroon": ("CMR", ["Cameroun"], []),
    "Cayman Islands": ("CYM", [], []),
    "Central African Republic": ("CAF", ["République Centrafricaine"], []),
    "Chad": ("TCD", ["Tchad"], []),
    "Comoros": ("COM", ["Comores"], []),
    "Côte d'Ivoire": ("CIV", ["Cote d'Ivoire", "Ivory Coast"], ["civ", "cot"]),
    "Eritrea": ("ERI", [], []),
    "Falkland Islands": ("FLK", ["Falklands", "Islas Malvinas"], []),
    "Faroe Islands": ("FRO", ["Faeroe Islands", "Faroes"], []),
    "French Guiana": ("GUF", ["Guyane"], []),
    "Gabon": ("GAB", [], []),
    "Germany": ("DEU", ["Deutschland"], ["ger", "deu"]),
    "Greenland": ("GRL", ["Grønland"], []),
    "Guernsey": ("GGY", [], []),
    "Guyana": ("GUY", [], []),
    "Hong Kong, China": ("HKG", ["Hong Kong"], ["hk"]),
    "Iceland": ("ISL", ["Ísland"], ["ice"]),
    "Italy": ("ITA", ["Italia"], []),
    "Kiribati": ("KIR", [], []),
    "Korea, Democratic People's Republic of": ("PRK", ["Democratic People's Republic of Korea",
                                                        "DPRK", "North Korea"], ["prk"]),
    "Kuwait": ("KWT", ["Koweït"], ["kuw"]),
    "Kyrgyzstan": ("KGZ", ["Kyrgyz Republic"], []),
    "Latvia": ("LVA", ["Latvija"], ["lat"]),
    "Lebanon": ("LBN", ["Liban"], ["leb"]),
    "Lesotho": ("LSO", [], []),
    "Liechtenstein": ("LIE", [], []),
    "Lithuania": ("LTU", ["Lietuva"], ["lit"]),
    "Maldives": ("MDV", [], ["mal"]),
    "Monaco": ("MCO", [], []),
    "Mongolia": ("MNG", [], []),
    "Montserrat": ("MSR", [], []),
    "Nauru": ("NRU", [], []),
    "Niger": ("NER", [], []),
    "Pitcairn": ("PCN", ["Pitcairn Islands"], []),
    "Reunion": ("REU", ["Réunion"], []),
    "Romania": ("ROU", ["România"], ["rom"]),
    "Saint Helena": ("SHN", ["St Helena"], []),
    "Saint Pierre and Miquelon": ("SPM", ["St Pierre and Miquelon"], []),
    "Saudi Arabia": ("SAU", ["Kingdom of Saudi Arabia"], []),
    "Serbia": ("SRB", ["Srbija"], ["ser"]),
    "Sierra Leone": ("SLE", [], ["sie"]),
    "Slovakia": ("SVK", ["Slovensko"], ["slk", "svk"]),
    "Somalia": ("SOM", [], []),
    "South Sudan": ("SSD", [], []),
    "Suriname": ("SUR", [], []),
    "Syrian Arab Republic": ("SYR", ["Syria"], []),
    "Taiwan, China": ("TWN", ["Taiwan", "Chinese Taipei"], ["tw"]),
    "Tajikistan": ("TJK", ["Tadjikistan"], ["taj"]),
    "Timor-Leste": ("TLS", ["East Timor", "Timor Leste"], ["tim"]),
    "Tokelau": ("TKL", [], []),
    "Tunisia": ("TUN", ["Tunisie"], []),
    "Turks and Caicos Islands": ("TCA", ["Turks and Caicos"], []),
    "United States Minor Outlying Islands": ("UMI", ["US Minor Outlying Islands"], []),
    "Venezuela (Bolivarian Republic of)": ("VEN", ["Venezuela", "Bolivarian Republic of Venezuela"], []),
    "Virgin Islands (British)": ("VGB", ["British Virgin Islands"], ["bvi"]),
    "Wallis and Futuna Islands": ("WLF", ["Wallis and Futuna"], []),
    "Zimbabwe": ("ZWE", [], ["zim"]),
    "libya": ("LBY", ["Libya", "Libyan Arab Jamahiriya"], ["lby", "lib"]),
}

EU = {"Germany", "Italy", "Latvia", "Lithuania", "Romania", "Slovakia",
      "Iceland", "Liechtenstein"}

IPPC_SLUG_EXTRA = {
    "Côte d'Ivoire": "cote-d-ivoire",
    "Korea, Democratic People's Republic of": "democratic-peoples-republic-of-korea",
    "Venezuela (Bolivarian Republic of)": "venezuela-bolivarian-republic-of",
    "Virgin Islands (British)": "virgin-islands-british",
}

SEARCH_NAME = {
    "Hong Kong, China": "Hong Kong",
    "Taiwan, China": "Taiwan",
    "Korea, Democratic People's Republic of": "Democratic People Republic of Korea",
    "Venezuela (Bolivarian Republic of)": "Venezuela",
    "Côte d'Ivoire": "Cote d'Ivoire",
    "Syrian Arab Republic": "Syria",
    "Brunei Darussalam": "Brunei",
    "Virgin Islands (British)": "British Virgin Islands",
    "Wallis and Futuna Islands": "Wallis and Futuna",
    "United States Minor Outlying Islands": "US Minor Outlying Islands",
    "Turks and Caicos Islands": "Turks and Caicos",
    "Saint Pierre and Miquelon": "Saint Pierre Miquelon",
    "Faroe Islands": "Faroe Islands",
    "Falkland Islands": "Falkland Islands",
}

TEXT_CACHE = {}
DL_CACHE = {}


def trim_multilingual(text: str, limit: int = 6000) -> str:
    """Like judge_country_files.trim but also finds French/Spanish/Arabic list headings."""
    text = re.sub(r"\n{3,}", "\n\n", text)
    if len(text) <= limit:
        return text
    low = text.lower()
    pos = -1
    for kw in ("quarantine", "pest", "annexe", "annex", "liste", "lista",
               "organismes nuisibles", "plagas", "قائمة", "آفة"):
        i = low.find(kw)
        if i >= 0 and (pos < 0 or i < pos):
            pos = i
    if pos > limit // 2:
        start = max(0, pos - 1500)
        return text[start:start + limit]
    return text[:limit]


# ---------------------------------------------------------------- utilities
def norm_ascii(s: str) -> str:
    s = unicodedata.normalize("NFKD", s or "")
    s = s.encode("ascii", "ignore").decode()
    return re.sub(r"\s+", " ", s).strip().lower()


def aliases(country: str):
    iso3, extra, _ = META.get(country, ("", [], []))
    vals = [country, country.split(",")[0], country.split("(")[0]] + extra
    vals = [v.strip() for v in vals if v and len(v.strip()) >= 3]
    return list(dict.fromkeys(vals))


def country_hit_ext(text: str, country: str) -> bool:
    low = norm_ascii(text)
    for a in aliases(country):
        pat = r"\b" + re.escape(norm_ascii(a)) + r"\b"
        if re.search(pat, low):
            return True
    return False


def faolex_prefixes(country: str):
    iso3, _, extra = META.get(country, ("", [], []))
    out = {iso3.lower(), norm_ascii(country)[:3], norm_ascii(country)[:4]}
    out.update(extra)
    return {p for p in out if len(p) >= 3}


def url_key(url: str) -> str:
    p = urllib.parse.urlparse(url)
    path = re.sub(r"/+$", "", p.path)
    return (p.netloc.lower().replace(":443", "") + path).lower()


def clean_url(url: str) -> str:
    p = urllib.parse.urlparse(url)
    return urllib.parse.urlunparse((p.scheme or "https", p.netloc, p.path, p.params, p.query, ""))


def safe_url(url: str) -> str:
    """Percent-encode non-ASCII path/query (IPPC asset names contain accents)."""
    p = urllib.parse.urlsplit(url)
    return urllib.parse.urlunsplit((
        p.scheme or "https",
        p.netloc,
        urllib.parse.quote(p.path, safe="/%"),
        urllib.parse.quote(p.query, safe="=&%"),
        "",
    ))


def strip_tags(h: str) -> str:
    h = re.sub(r"<(script|style|noscript)[^>]*>.*?</\1>", " ", h, flags=re.S | re.I)
    h = re.sub(r"<br\s*/?>", "\n", h, flags=re.I)
    h = re.sub(r"</(p|tr|div|li|h\d)>", "\n", h, flags=re.I)
    h = re.sub(r"<[^>]+>", " ", h)
    h = html.unescape(h)
    h = re.sub(r"[ \t\r\f\v]+", " ", h)
    h = re.sub(r"\n\s*\n+", "\n", h)
    return h.strip()


def http_get(url: str, timeout: int = 30, binary: bool = False):
    url = safe_url(url)
    req = urllib.request.Request(url, headers={
        "User-Agent": UA,
        "Accept": "text/html,application/pdf,*/*;q=0.8",
        "Accept-Language": "en,fr,es;q=0.8",
    })
    with urllib.request.urlopen(req, timeout=timeout) as r:
        data = r.read()
    return data if binary else data.decode("utf-8", "replace")


def pdf_text(path: Path) -> str:
    exe = shutil.which("pdftotext")
    if exe:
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
        parts = []
        for pg in reader.pages[:80]:
            parts.append(pg.extract_text() or "")
        return "\n".join(parts)
    except Exception:
        return ""


def get_text_cached(url: str) -> str:
    key = clean_url(url)
    if key in TEXT_CACHE:
        return TEXT_CACHE[key]
    text = ""
    # 1) DeepSeek tools/fetch - works for many indexed documents
    try:
        text = D.fetch_text(url, API_KEY)
    except Exception:
        text = ""
    # 2) local download + extraction fallback
    if len(text.strip()) < 120:
        try:
            base = key
            path = DL_CACHE.get(base)
            if not path:
                h = re.sub(r"[^a-zA-Z0-9]+", "_", base)[-80:]
                path = DL / (h + (".pdf" if ".pdf" in base.lower() else ".bin"))
                DL.mkdir(parents=True, exist_ok=True)
                req = urllib.request.Request(safe_url(base), headers={"User-Agent": UA})
                with urllib.request.urlopen(req, timeout=45) as r:
                    ctype = (r.headers.get("Content-Type") or "").lower()
                    data = r.read(40 * 1024 * 1024)
                if not path.suffix or path.suffix == ".bin":
                    if "pdf" in ctype or data[:5] == b"%PDF-":
                        path = path.with_suffix(".pdf")
                        path.write_bytes(data)
                    else:
                        path.write_bytes(data)
                else:
                    path.write_bytes(data)
                DL_CACHE[base] = str(path)
            if str(path).lower().endswith(".pdf"):
                text = pdf_text(Path(path))
            else:
                raw = Path(path).read_bytes().decode("utf-8", "replace")
                text = strip_tags(raw) if "<" in raw[:2000] else raw
        except Exception:
            text = text or ""
    TEXT_CACHE[key] = text
    return text


# ---------------------------------------------------------------- IPPC
def ippc_slug_map() -> dict:
    cache_file = WORK / "ippc_list.html"
    h = ""
    for attempt in range(2):
        try:
            h = http_get("https://www.ippc.int/en/countries/all/list-countries/")
            if "list-countries" in h or "/countries/" in h:
                cache_file.parent.mkdir(parents=True, exist_ok=True)
                cache_file.write_text(h, encoding="utf-8")
                break
        except Exception:
            h = ""
            time.sleep(1.5)
    if not h and cache_file.exists():
        h = cache_file.read_text(encoding="utf-8", errors="replace")
    if h:
        pairs = re.findall(r'<a[^>]+href="/countries/([^"/]+)/"[^>]*>\s*([^<]+?)\s*</a>', h)
        if pairs:
            return {norm_ascii(n): s for s, n in pairs}
    # last resort: reuse the earlier probe snapshot
    probe = WORK / "ippc_probe.json"
    if probe.exists():
        try:
            data = json.loads(probe.read_text(encoding="utf-8"))
            return {norm_ascii(r["country"]): r["slug"] for r in data if r.get("slug")}
        except Exception:
            pass
    return {}


def ippc_obligation_rows(slug: str, kind: int, cache: dict):
    key = "%s/%d" % (slug, kind)
    if key in cache:
        return cache[key]
    rows = []
    try:
        page = http_get("https://www.ippc.int/en/countries/%s/reportingobligation/%d" % (slug, kind))
        table = re.search(r'<table[^>]*id="publications".*?</table>', page, re.S | re.I)
        if table:
            for tr in re.findall(r"<tr>(.*?)</tr>", table.group(0), re.S | re.I)[1:]:
                m = re.search(r'<a[^>]+href="([^"]+)"[^>]*>\s*(.*?)\s*</a>', tr, re.S | re.I)
                if not m:
                    continue
                title = html.unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", m.group(2)))).strip()
                url = m.group(1)
                if url.startswith("/"):
                    url = "https://www.ippc.int" + url
                rows.append({"title": title, "url": url,
                             "pdfs": re.findall(r'href="([^"]+\.pdf[^"]*)"', tr, re.I)})
    except Exception:
        pass
    cache[key] = rows
    time.sleep(0.2)
    return rows


def ippc_detail_links(url: str):
    """Return (pdf links, external website) from an IPPC detail page."""
    pdfs, site = [], None
    try:
        h = http_get(url)
        pdfs = re.findall(r'href="([^"]+\.pdf[^"]*)"', h, re.I)
        # the Website field is the first non-social external link after the label
        m = re.search(r"Website\s*(?:</[^>]+>\s*)*(?:<[^>]+>\s*)*<a[^>]+href=\"([^\"]+)\"", h, re.S | re.I)
        if not m:
            for cand in re.findall(r'href="(https?://[^"]+)"', h, re.I):
                if any(x in cand for x in ("ippc.int", "facebook", "twitter", "linkedin",
                                            "youtube", "fao.org", "google", "instagram")):
                    continue
                site = cand
                break
        else:
            site = m.group(1)
    except Exception:
        pass
    time.sleep(0.2)
    if site and not site.lower().startswith("http"):
        site = None
    return [html.unescape(u) for u in pdfs], html.unescape(site) if site else None


def ippc_candidates(country, slug, cache):
    cands = []
    if not slug:
        return cands
    rows = []
    ob_kind = 3
    for kind in (3,):
        rows = ippc_obligation_rows(slug, kind, cache)
        if rows:
            break
    if not rows:  # legislation obligation as fallback
        ob_kind = 4
        for kind in (4,):
            rows = [r for r in ippc_obligation_rows(slug, kind, cache)
                    if re.search(r"legislat|regulation|act|quarantine|pest|plant", r["title"], re.I)]
            if rows:
                break
    qlabel = "IPPC reportingobligation/%d" % ob_kind
    seen = set()
    for r in rows[:4]:
        title = r["title"] or "IPPC reporting obligation"
        detail = r["url"]
        pdfs, site = ippc_detail_links(detail)
        for u in (r["pdfs"] + pdfs):
            u = u if u.startswith("http") else "https://www.ippc.int" + u
            if not u.lower().startswith("http") or "#closenav" in u:
                continue
            k = url_key(u)
            if k in seen:
                continue
            seen.add(k)
            cands.append({"title": title + " (PDF)", "url": u, "site": "IPPC",
                          "date": None, "score": 0, "snippet": "IPPC reporting obligation: " + title,
                          "source": "ippc", "query": qlabel})
        if site:
            k = url_key(site)
            if k not in seen:
                seen.add(k)
                cands.append({"title": title + " - national list website", "url": site,
                              "site": urllib.parse.urlparse(site).netloc, "date": None,
                              "score": 0, "snippet": "IPPC reporting obligation: " + title,
                              "source": "ippc", "query": qlabel})
        if not r["pdfs"] and not pdfs and not site:
            cands.append({"title": title, "url": detail, "site": "IPPC", "date": None,
                          "score": 0, "snippet": "IPPC reporting obligation: " + title,
                          "source": "ippc", "query": qlabel})
    return cands


def ippc_nppo_website(slug):
    if not slug:
        return None
    try:
        h = http_get("https://www.ippc.int/en/countries/%s/" % slug)
        m = re.search(r"Website:\s*(?:</[^>]+>\s*)*(?:<[^>]+>\s*)*<a[^>]+href=\"([^\"]+)\"", h, re.S | re.I)
        if not m:
            m = re.search(r'<a[^>]+href="(https?://[^"]+)"[^>]*>\s*https?://', h)
        if m:
            return html.unescape(m.group(1))
    except Exception:
        pass
    return None


# ---------------------------------------------------------------- FAOLEX
def faolex_search(country, key):
    name = SEARCH_NAME.get(country, country)
    q = 'site:faolex.fao.org %s "plant protection" pest' % name
    try:
        results = D.search(q, key, 10)
    except Exception:
        results = []
    time.sleep(0.35)
    if len(results) < 3:
        try:
            results += D.search('site:faolex.fao.org %s quarantine regulation' % name, key, 10)
        except Exception:
            pass
        time.sleep(0.35)
    out, seen = [], set()
    for r in results:
        u = r.get("url") or ""
        if "faolex.fao.org" not in u:
            continue
        k = url_key(u)
        if k in seen:
            continue
        seen.add(k)
        out.append({
            "title": (r.get("title") or "").strip()[:200],
            "url": u, "site": "FAOLEX", "date": r.get("date"),
            "score": 0, "snippet": (r.get("snippet") or "")[:400],
            "source": "faolex", "query": q,
        })
    return out


def faolex_prefix_of(url: str) -> str:
    fn = urllib.parse.urlparse(url).path.rsplit("/", 1)[-1].lower()
    m = re.match(r"([a-z]{2,4})[-_]?\d", fn)
    return m.group(1) if m else ""


def score_candidate(c, country):
    s = D.score(c)
    txt = (c.get("title") or "") + " " + (c.get("snippet") or "")
    low = txt.lower()
    if c["source"] == "faolex":
        pref = faolex_prefix_of(c["url"])
        if pref and pref in faolex_prefixes(country):
            s += 5
        s += 2
    elif c["source"] == "ippc":
        s += 10  # IPPC reporting obligation = official national list by definition
        if re.search(r"pest|nuisible|plaga|آفة|قائمة|list|liste|lista", low):
            s += 4
    if country_hit_ext(txt, country):
        s += 2
    if re.search(r"list|liste|lista|قائمة", low) and re.search(r"pest|nuisible|plaga|آفة", low):
        s += 3
    if re.search(r"plant protection|protection des v[ée]g[ée]taux|sanidad vegetal|"
                 r"plant health|phytosanit|vegetal|v[ée]g[ée]tal|"
                 r"organisme[s]? nuisible|organismos nocivos|plaga|pest", low):
        s += 3
    if re.search(r"\b(act|law|decree|regulation|arr[êe]t[ée]|d[ée]cret|decreto|r[èe]glement)\b", low):
        s += 2
    if "assets.ippc.int" in c["url"]:
        s += 2
    if re.search(r"animal health|veterinary|livestock|sant[ée] animale|sanidad animal|"
                 r"pesticide|pesticides", low):
        s -= 3
    return s


# ---------------------------------------------------------------- main
API_KEY = ""


def main() -> int:
    global API_KEY
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--only", default="")
    ap.add_argument("--refresh", default="", help="semicolon-separated country names to redo")
    ap.add_argument("--sleep", type=float, default=0.35)
    ap.add_argument("--time-budget", type=float, default=1200)
    args = ap.parse_args()
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

    API_KEY = D.api_key()
    J.fetch_text = lambda url, *a, **k: get_text_cached(url)  # judge reuses verified body
    J.trim = trim_multilingual
    gaps = json.loads(GAPS.read_text(encoding="utf-8"))["gaps"]
    if args.only:
        wanted = {x.strip().lower() for x in args.only.split(",")}
        gaps = [g for g in gaps if g["country"].lower() in wanted]
    if args.limit:
        gaps = gaps[: args.limit]

    slugs = ippc_slug_map()
    slug_cache = {}
    t0 = time.time()
    out = []
    if OUT.exists():
        try:
            prev = json.loads(OUT.read_text(encoding="utf-8"))
            out = prev.get("countries") or []
            print("resume:", len(out))
        except Exception:
            out = []
    done = {x["country"] for x in out}
    refresh = {x.strip() for x in args.refresh.split(";") if x.strip()}
    if refresh:
        out = [x for x in out if x["country"] not in refresh]
        done -= refresh
        print("refresh:", len(refresh))

    for i, g in enumerate(gaps):
        country = g["country"]
        if country in done:
            continue
        if time.time() - t0 > args.time_budget:
            print("TIME BUDGET reached; writing partial", flush=True)
            break
        slug = slugs.get(norm_ascii(country)) or slugs.get(norm_ascii(country.split(",")[0]))
        if not slug:
            slug = slugs.get(norm_ascii(country.split("(")[0]))
        slug = IPPC_SLUG_EXTRA.get(country, slug)

        cands = ippc_candidates(country, slug, slug_cache)
        time.sleep(args.sleep)
        cands += faolex_search(country, API_KEY)
        # NPPO website only when structured/FAOLEX produced almost nothing
        if len(cands) < 2:
            site = ippc_nppo_website(slug)
            if site:
                cands.append({"title": "NPPO website - " + country, "url": site,
                              "site": urllib.parse.urlparse(site).netloc, "date": None,
                              "score": 0, "snippet": "IPPC official contact point website",
                              "source": "ippc"})
            time.sleep(args.sleep)

        # dedupe by URL path, keep first (IPPC first, so it wins ties)
        uniq, seen = [], set()
        for c in cands:
            k = url_key(c["url"])
            if not c["url"] or k in seen:
                continue
            seen.add(k)
            c["score"] = score_candidate(c, country)
            uniq.append(c)
        uniq.sort(key=lambda x: -x["score"])

        # verify top 3
        for c in uniq[:3]:
            text = get_text_cached(c["url"])
            c["content_chars"] = len(text)
            terms_ok = bool(TERMS.search(text))
            country_ok = country_hit_ext(text, country)
            official_ippc = c["source"] == "ippc" and len(text) >= 300
            pref_ok = (c["source"] == "faolex" and
                       faolex_prefix_of(c["url"]) in faolex_prefixes(country) and
                       re.search(r"pest|quarantine|plant|plaga|nuisible|آفة", text, re.I))
            c["verified"] = bool(terms_ok and country_ok) or bool(official_ippc) or bool(pref_ok)
            if c["verified"]:
                m = TERMS.search(text) or re.search(r"pest|nuisible|plaga|آفة", text, re.I)
                if m:
                    st = max(0, m.start() - 120)
                    c["excerpt"] = re.sub(r"\s+", " ", text[st:st + 360])
            elif not text:
                c["fetch_error"] = "empty or unreachable document"
            time.sleep(0.25)
            if c["verified"]:
                for attempt in range(2):
                    try:
                        c["judgment"] = J.judge(country, c, API_KEY)
                        if (c["judgment"] or {}).get("verdict") != "error":
                            break
                    except Exception as exc:
                        c["judgment"] = {"verdict": "error", "reason": str(exc)[:140]}
                    time.sleep(1.0)
                time.sleep(args.sleep)

        out.append({"country": country, "region": g.get("region") or "",
                    "qpd_url": g.get("qpd_url") or "", "ippc_slug": slug or "",
                    "queries": ['site:faolex.fao.org %s "plant protection" pest' % SEARCH_NAME.get(country, country),
                                "IPPC reportingobligation/3"],
                    "n_candidates": len(uniq),
                    "candidates": uniq[:6]})
        nv = sum(1 for c in uniq[:3] if c.get("verified"))
        print("%2d/%d %-42s slug=%-24s cand=%-2d verified=%d" %
              (i + 1, len(gaps), country, str(slug), len(uniq), nv), flush=True)
        if len(out) % 5 == 0:
            write_out(out, args, partial=True)

    write_out(out, args, partial=False)
    promoted = []
    for c in out:
        for x in c["candidates"]:
            j = x.get("judgment") or {}
            if j.get("verdict") in ("full_list", "partial") and j.get("country_match"):
                blob = (j.get("evidence") or "").lower() or (x.get("title") or "").lower()
                if re.search(r"goat pox|hog cholera|rinderpest|swine fever|foot and mouth|"
                             r"animal health|veterinary|livestock|sant[ée] animale|sanidad animal", blob) \
                        and not re.search(r"plant|\bpest|insect|\bmite\b|nematode|\bfung|bacteri|\bvirus\b|\bweed\b|"
                                          r"organism|phytosanit|v[ée]g[ée]tal|plaga|nuisible|آفة|"
                                          r"fruit fly|thrips|weevil|moth|aphid|whitefly|borer|canker", blob):
                    continue  # animal-health document misjudged as a plant pest list
                url = x["url"]
                host = urllib.parse.urlparse(url).netloc.lower()
                primary = any(t in host for t in (".gov", ".gob", ".gouv", ".govt", ".gc.ca",
                                                  "ippc.int", "fao.org", "europa.eu"))
                promoted.append({
                    "country": c["country"], "region": c.get("region", ""),
                    "title": x.get("title", ""), "url": url,
                    "provider": x.get("site") or host, "tier": "primary" if primary else "secondary",
                    "verdict": j.get("verdict"), "evidence": j.get("evidence", ""),
                    "judged_at": j.get("judged_at"),
                })
    PROMOTED.write_text(json.dumps({
        "generated": now(),
        "note": ("Round-3 structured retrieval (IPPC reporting obligations + FAOLEX site search). "
                 "Accepted by deepseek-chat as full_list/partial with country_match and plant-relevant "
                 "evidence (animal-health documents excluded). Verify before citing."),
        "n_documents": len(promoted),
        "n_countries": len({p["country"] for p in promoted}),
        "documents": promoted,
    }, ensure_ascii=False, indent=1), encoding="utf-8")
    print("wrote", OUT)
    print("promoted:", len(promoted), "docs /", len({p["country"] for p in promoted}), "countries")
    return 0


def now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def write_out(out, args, partial):
    payload = {
        "generated": now(),
        "source": ("IPPC national reporting obligation pages (List of Regulated Pests / "
                   "Legislation) + FAOLEX site-restricted search (FAOLEX result pages are "
                   "Cloudflare/JS, so direct parsing is unavailable)"),
        "note": ("Round-3 candidates for coverage-gap countries. Scores are heuristics "
                 "(country-prefixed FAOLEX filenames, IPPC-hosted national lists, quarantine "
                 "terms). Links/snippets only; verify before citing. Promotion additionally "
                 "requires plant-relevant evidence (animal-health documents are excluded)."
                 + (" IN-PROGRESS SNAPSHOT" if partial else "")),
        "n": len(out),
        "countries": out,
    }
    OUT.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    raise SystemExit(main())
