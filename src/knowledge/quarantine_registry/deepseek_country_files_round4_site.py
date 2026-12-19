# -*- coding: utf-8 -*-
"""Round 4: site-restricted and local-language retrieval for the remaining gaps.

Targets the 48 countries/territories still listed in
data/site/country_files_gaps.json.  Previous rounds used generic English
queries; this round uses three complementary query shapes per country:

  1. site:<NPPO domain> quarantine pest list      (only where the NPPO domain
     is known with reasonable confidence)
  2. site:faolex.fao.org "<country>" quarantine OR "plant protection"
  3. local-language phytosanitary query (French / Spanish / Portuguese /
     German / Italian / Romanian / Dutch / Malay / Chinese / Lithuanian /
     Russian; English for the rest)
  4. for small Caribbean / Pacific territories only:
     "<country>" import requirements plants nursery stock

Hits from all queries are merged and de-duplicated, ranked with the existing
heuristic plus country/local-language boosts, up to three are fetched (with a
direct-download fallback when tools/fetch returns 404/5xx), verified with
TERMS (or the local-language fallback) and country_hit, and verified
candidates are judged with judge_country_files.judge().

Outputs
-------
data/site/country_files_round4_site.json
    {"generated", "n", "countries": [{"country", "region", "qpd_url",
     "queries", "candidates": [...]}, ...]}
data/site/country_files_promoted_round4_site.json
    accepted documents (deepseek-chat verdict full_list/partial, country_match
    true, pest_enumeration not false, no explicit foreign-list negation)

Incremental / resumable: both files are atomically rewritten after every
completed country.  Re-running skips countries already present in the output.
A hard wall-clock budget (default 25 min) and a per-country cap (default 30 s)
flush completed work and stop.  Countries that hit the per-country cap are
saved with "capped": true.

Usage
    python -I src/knowledge/quarantine_registry/deepseek_country_files_round4_site.py \
        [--limit N] [--deadline-min 25] [--country-cap-sec 30] \
        [--sleep-min 0.3] [--sleep-max 0.5]

The existing modules are imported, never modified.  The API key is never
printed.
"""
from __future__ import annotations

import argparse
import io
import json
import os
import queue
import random
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urldefrag, urlparse

ROOT = Path(__file__).resolve().parent.parent.parent.parent
sys.path.insert(0, str(ROOT / "src/knowledge/quarantine_registry"))

from deepseek_country_files import (  # noqa: E402
    TERMS,
    api_key,
    country_hit,
    fetch_text as ds_fetch,
    score,
    search,
)
import judge_country_files as jcf  # noqa: E402

GAPS = ROOT / "data" / "site" / "country_files_gaps.json"
OUT = ROOT / "data" / "site" / "country_files_round4_site.json"
PROMOTED = ROOT / "data" / "site" / "country_files_promoted_round4_site.json"

# Local-language phytosanitary vocabulary.  TERMS in the upstream module is
# English-only and must not be edited.
# Broader phytosanitary signal used only for ranking search hits before the
# expensive fetch/verify step (import-requirement pages often say "plant
# import/export" rather than "quarantine pest list").
PHYTO_HINTS = re.compile(
    r"quarantine|phytosanitary|plant protection|pest list|regulated pest|"
    r"harmful organism|import prohibition|plant health|plant import|plant export|"
    r"import requirements|nursery stock|plant pest|invasive species|"
    r"quarantaine|organisme[s]? nuisible[s]?|plaga[s]?|praga[s]?|quarentena|"
    r"quarant[aä]ne|pflanzenschutz|quarantena|organism[oi] nociv[oi]|carantin[aă]|"
    r"plantenziekte|kuarantin|perosak|檢疫|有害生物|karantin|карантин",
    re.I,
)

LANG_TERMS = re.compile(
    r"quarantaine|organisme[s]? nuisible[s]?|liste des organismes|"
    r"plaga[s]? (?:reglamentada[s]?|cuarentenaria[s]?)|lista de plagas|cuarentena|"
    r"praga[s]? quarenten[aá]ria[s]?|lista de pragas|quarentena|"
    r"quarant[aä]ne|quarant[aä]nesch[aä]dling|pflanzenschutz|schadorganismus|"
    r"quarantena|organism[oi] nociv[oi]|"
    r"carantin[aă]|organism[e]? d[aă]un[aă]tor|"
    r"quarantaine|plantenziekte|fytosanitair|"
    r"kuarantin|perosak|fitosanitari|"
    r"檢疫|有害生物|植物防疫|"
    r"karantin|kenk[eė]j|fitosanitarij|"
    r"карантин|вредн(?:ый|ые) организм|фитосанитар",
    re.I,
)

# Short names used in search queries; the output keeps the official label.
SEARCH_NAME = {
    "Brunei Darussalam": "Brunei",
    "Côte d'Ivoire": "Côte d'Ivoire",
    "Hong Kong, China": "Hong Kong",
    "Kyrgyzstan": "Kyrgyzstan",
    "Reunion": "Réunion",
    "Syrian Arab Republic": "Syria",
    "Timor-Leste": "Timor-Leste",
    "Venezuela (Bolivarian Republic of)": "Venezuela",
    "Virgin Islands (British)": "British Virgin Islands",
    "Wallis and Futuna Islands": "Wallis and Futuna",
    "libya": "Libya",
}

# Country name in the local language (query 3).
LOCAL_NAME = {
    "Aruba": "Aruba",
    "Brunei Darussalam": "Brunei",
    "Cameroon": "Cameroun",
    "Chad": "Tchad",
    "Comoros": "Comores",
    "Côte d'Ivoire": "Côte d'Ivoire",
    "Gabon": "Gabon",
    "Germany": "Deutschland",
    "Hong Kong, China": "香港",
    "Italy": "Italia",
    "Kyrgyzstan": "Кыргызстан",
    "Lithuania": "Lietuva",
    "Monaco": "Monaco",
    "Niger": "Niger",
    "Reunion": "La Réunion",
    "Romania": "România",
    "Saint Pierre and Miquelon": "Saint-Pierre-et-Miquelon",
    "Tajikistan": "Таджикистан",
    "Timor-Leste": "Timor-Leste",
    "Venezuela (Bolivarian Republic of)": "Venezuela",
    "Wallis and Futuna Islands": "Wallis-et-Futuna",
}

LANGUAGE = {
    "Aruba": "nl",
    "Brunei Darussalam": "ms",
    "Cameroon": "fr",
    "Chad": "fr",
    "Comoros": "fr",
    "Côte d'Ivoire": "fr",
    "Gabon": "fr",
    "Germany": "de",
    "Hong Kong, China": "zh",
    "Italy": "it",
    "Kyrgyzstan": "ru",
    "Lithuania": "lt",
    "Monaco": "fr",
    "Niger": "fr",
    "Reunion": "fr",
    "Romania": "ro",
    "Saint Pierre and Miquelon": "fr",
    "Tajikistan": "ru",
    "Timor-Leste": "pt",
    "Venezuela (Bolivarian Republic of)": "es",
    "Wallis and Futuna Islands": "fr",
}

# NPPO / official phytosanitary-authority domains.  Only domains judged
# reasonably reliable are listed; Eritrea (no ministry website) and the US
# Minor Outlying Islands (no separate NPPO) intentionally have no entry.
NPPO_SITE = {
    "Anguilla": "gov.ai",
    "Aruba": "gobierno.aw",
    "Bahamas": "bahamas.gov.bs",
    "Brunei Darussalam": "agriculture.gov.bn",
    "Cameroon": "minader.cm",
    "Cayman Islands": "doa.gov.ky",
    "Chad": "agriculture.gouv.td",
    "Comoros": "agriculture.gouv.km",
    "Côte d'Ivoire": "minader.ci",
    "Falkland Islands": "falklands.gov.fk",
    "Faroe Islands": "hfs.fo",
    "Gabon": "agriculture.gouv.ga",
    "Germany": "julius-kuehn.de",
    "Greenland": "naalakkersuisut.gl",
    "Guernsey": "gov.gg",
    "Hong Kong, China": "afcd.gov.hk",
    "Iceland": "mast.is",
    "Italy": "masaf.gov.it",
    "Kiribati": "melad.gov.ki",
    "Kuwait": "paaf.gov.kw",
    "Kyrgyzstan": "agro.gov.kg",
    "Lebanon": "agriculture.gov.lb",
    "Lesotho": "agriculture.gov.ls",
    "Lithuania": "vatzum.lt",
    "Maldives": "agriculture.gov.mv",
    "Monaco": "gouv.mc",
    "Mongolia": "mofa.gov.mn",
    "Montserrat": "gov.ms",
    "Niger": "agriculture.gouv.ne",
    "Pitcairn": "pitcairn.pn",
    "Reunion": "reunion.gouv.fr",
    "Romania": "madr.ro",
    "Saint Helena": "sainthelena.gov.sh",
    "Saint Pierre and Miquelon": "saint-pierre-et-miquelon.gouv.fr",
    "Sierra Leone": "maf.gov.sl",
    "South Sudan": "mafs.gov.ss",
    "Syrian Arab Republic": "moaar.gov.sy",
    "Tajikistan": "moa.tj",
    "Timor-Leste": "maf.gov.tl",
    "Tokelau": "tokelau.org.nz",
    "Turks and Caicos Islands": "gov.tc",
    "Venezuela (Bolivarian Republic of)": "insai.gob.ve",
    "Virgin Islands (British)": "bvi.gov.vg",
    "Wallis and Futuna Islands": "wallis-et-futuna.gouv.fr",
    "Zimbabwe": "agriculture.gov.zw",
    "libya": "agriculture.gov.ly",
}

# Small Caribbean / Pacific territories: add the import-requirements query.
SMALL_TERRITORIES = {
    "Anguilla",
    "Aruba",
    "Cayman Islands",
    "Kiribati",
    "Montserrat",
    "Pitcairn",
    "Tokelau",
    "Turks and Caicos Islands",
    "United States Minor Outlying Islands",
    "Virgin Islands (British)",
    "Wallis and Futuna Islands",
}

# Extra name forms accepted when checking that a fetched page is about the
# country (local names, demonyms, former names).
ALIASES = {
    "Bahamas": ["Bahamian"],
    "Brunei Darussalam": ["Brunei", "Bruneian"],
    "Cameroon": ["Cameroun", "Camerounais"],
    "Chad": ["Tchad", "Tchadien"],
    "Comoros": ["Comores", "Comorien"],
    "Côte d'Ivoire": ["Cote d'Ivoire", "Ivory Coast", "Ivoirien"],
    "Falkland Islands": ["Malvinas"],
    "Faroe Islands": ["Føroyar", "Foroyar"],
    "Gabon": ["Gabonais"],
    "Germany": ["Deutschland", "German"],
    "Greenland": ["Grønland", "Gronland"],
    "Hong Kong, China": ["Hong Kong", "香港"],
    "Iceland": ["Ísland", "Island", "Icelandic"],
    "Italy": ["Italia", "Italian"],
    "Kyrgyzstan": ["Kyrgyz Republic", "Kyrgyz", "Кыргызстан"],
    "Lebanon": ["Liban", "Lebanese"],
    "Lithuania": ["Lietuva", "Lithuanian"],
    "Maldives": ["Maldive", "Maldivian"],
    "Mongolia": ["Mongol", "Монгол"],
    "Niger": ["Nigerien", "Nigérien"],
    "Reunion": ["Réunion", "La Réunion"],
    "Romania": ["România", "Romanian"],
    "Saint Helena": ["St Helena"],
    "Saint Pierre and Miquelon": ["Saint-Pierre-et-Miquelon", "Miquelon"],
    "Syrian Arab Republic": ["Syria", "Syrian"],
    "Tajikistan": ["Tajik", "Таджикистан", "Тоҷикистон"],
    "Timor-Leste": ["East Timor", "Timor Leste"],
    "Venezuela (Bolivarian Republic of)": ["Venezuela", "Venezuelan"],
    "Virgin Islands (British)": ["British Virgin Islands", "BVI"],
    "Wallis and Futuna Islands": ["Wallis-et-Futuna", "Wallis", "Futuna"],
    "libya": ["Libya", "Libyan"],
}

GOV_SUFFIXES = (
    ".gov", ".gob", ".govt", ".gouv.fr", ".gc.ca", ".gov.uk", ".europa.eu",
    ".admin.ch", ".gv.at", ".go.jp", ".go.kr", ".gov.cn", ".gov.au",
    ".govt.nz", ".mil", ".int",
)
PRIMARY_SITE_HINTS = (
    "ministr", "government", "govern", "gouv", "department of agriculture",
    "plant protection", "quarantine", "nppo", "ministère", "ministerio",
    "ministério", "gobierno", "governo", "agriculture department", "food safety",
)

DEADLINE_MIN_DEFAULT = 25.0
sleep_range = (0.3, 0.5)
_text_cache: dict[str, str] = {}
_fetch_source: dict[str, str] = {}


def pause() -> None:
    """Sleep 0.3-0.5 s before an API call."""
    time.sleep(random.uniform(sleep_range[0], sleep_range[1]))


def call_with_timeout(fn, timeout: float):
    """Run fn in a daemon thread and abandon it after timeout seconds.

    The DeepSeek fetcher and pypdf can occasionally block for a long time on a
    bad URL/PDF.  The daemon thread cannot keep the process alive, so the main
    loop can continue and stay inside its wall-clock budget.
    """
    result: queue.Queue = queue.Queue(maxsize=1)

    def worker() -> None:
        try:
            result.put((True, fn()))
        except BaseException as exc:  # propagate to the caller
            result.put((False, exc))

    thread = threading.Thread(target=worker, daemon=True)
    thread.start()
    try:
        ok, value = result.get(timeout=timeout)
    except queue.Empty:
        raise TimeoutError("call exceeded %.0f s" % timeout)
    if ok:
        return value
    raise value


def normalize_url(url: str) -> str:
    """Drop the #page#line fragment added by the search index."""
    return urldefrag((url or "").strip())[0]


def _direct_get(url: str, timeout: int = 6, max_bytes: int = 12_000_000):
    req = urllib.request.Request(url, headers={
        "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                       "AppleWebKit/537.36 (KHTML, like Gecko) "
                       "Chrome/124.0 Safari/537.36"),
        "Accept": "*/*",
    })
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = resp.read(max_bytes + 1)
        ctype = (resp.headers.get("Content-Type") or "").lower()
        status = resp.status
    if len(data) > max_bytes:
        raise ValueError("response too large")
    return data, ctype, status


def _pdf_text(data: bytes) -> str:
    """Extract the first ~20 pages of a PDF with pdftotext, then pypdf."""
    exe = shutil.which("pdftotext")
    if exe:
        tmp = tempfile.NamedTemporaryFile(suffix=".pdf", delete=False)
        try:
            tmp.write(data)
            tmp.close()
            proc = subprocess.run(
                [exe, "-q", "-l", "20", tmp.name, "-"],
                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=10,
            )
            return proc.stdout.decode("utf-8", "replace")
        except Exception:
            return ""
        finally:
            try:
                os.unlink(tmp.name)
            except OSError:
                pass
    from pypdf import PdfReader
    reader = PdfReader(io.BytesIO(data))
    chunks = []
    for page in reader.pages[:20]:
        try:
            chunks.append(page.extract_text() or "")
        except Exception:
            continue
    return "\n".join(chunks)


def direct_fetch(url: str) -> str:
    """Fallback fetch for documents the DeepSeek tools/fetch endpoint rejects.

    Many NPPO PDFs are reachable directly even when the API returns 404/504.
    PDFs are text-extracted with pdftotext; HTML is stripped with BeautifulSoup.
    """
    try:
        data, ctype, _ = _direct_get(url)
    except Exception:
        if url.startswith("http://"):
            data, ctype, _ = _direct_get("https://" + url[7:])
        else:
            raise
    is_pdf = ("pdf" in ctype or url.lower().endswith(".pdf")
              or data[:4] == b"%PDF")
    if is_pdf:
        return _pdf_text(data)
    text = data.decode("utf-8", "replace")
    try:
        from bs4 import BeautifulSoup
        soup = BeautifulSoup(text[:3_000_000], "html.parser")
        for tag in soup(["script", "style", "noscript"]):
            tag.decompose()
        return soup.get_text(" ", strip=True)
    except Exception:
        return re.sub(r"<[^>]+>", " ", text)


def fetch_any(url: str, key: str) -> str:
    url = normalize_url(url)
    try:
        text = ds_fetch(url, key)
        _fetch_source[url] = "deepseek"
        return text
    except urllib.error.HTTPError as first:
        # The tools/fetch endpoint often 404/504s documents that are directly
        # reachable; retry those, but do not spend a second timeout on network
        # hangs (the direct fetch would hang too).
        try:
            text = direct_fetch(url)
            _fetch_source[url] = "direct"
            return text
        except Exception:
            _fetch_source.pop(url, None)
            raise first
    except Exception:
        _fetch_source.pop(url, None)
        raise


def get_text(url: str, key: str) -> str:
    url = normalize_url(url)
    if url not in _text_cache:
        pause()
        _text_cache[url] = call_with_timeout(lambda: fetch_any(url, key), 20.0)
    return _text_cache[url]


def cached_fetch(url: str, key: str) -> str:
    """Cache-aware replacement for judge_country_files.fetch_text.

    Sleeping after the lookup guarantees >= sleep-min seconds between the
    fetch and the chat completion call issued immediately afterwards.
    """
    url = normalize_url(url)
    if url not in _text_cache:
        pause()
        _text_cache[url] = call_with_timeout(lambda: fetch_any(url, key), 20.0)
    time.sleep(random.uniform(sleep_range[0], sleep_range[1]))
    return _text_cache[url]


jcf.fetch_text = cached_fetch


def trim_for_judge(text: str, limit: int = 6000) -> str:
    """Like judge_country_files.trim but also centres on local-language terms."""
    text = re.sub(r"\n{3,}", "\n\n", text)
    if len(text) <= limit:
        return text
    m = TERMS.search(text) or LANG_TERMS.search(text)
    if not m:
        return text[:limit]
    i = m.start()
    if i > limit // 2:
        start = max(0, i - 1500)
        return text[start:start + limit]
    return text[:limit]


jcf.trim = trim_for_judge


def build_queries(country: str) -> list[str]:
    name = SEARCH_NAME.get(country, country)
    local = LOCAL_NAME.get(country, name)
    qs: list[str] = []

    site = NPPO_SITE.get(country)
    if site:
        qs.append("site:%s quarantine pest list" % site)

    qs.append('site:faolex.fao.org "%s" quarantine OR "plant protection"' % name)

    lang = LANGUAGE.get(country, "en")
    if lang == "fr":
        qs.append('"%s" "liste des organismes nuisibles de quarantaine"' % local)
    elif lang == "es":
        qs.append('"%s" "lista de plagas reglamentadas"' % local)
    elif lang == "pt":
        qs.append('"%s" "lista de pragas quarentenárias"' % local)
    elif lang == "de":
        qs.append('"%s" "Quarantäneschädlinge" Liste' % local)
    elif lang == "it":
        qs.append('"%s" "organismi nocivi da quarantena"' % local)
    elif lang == "ro":
        qs.append('"%s" "lista organismelor dăunătoare de carantină"' % local)
    elif lang == "nl":
        qs.append('"%s" "quarantaineorganismen" lijst' % local)
    elif lang == "ms":
        qs.append('"%s" "senarai perosak kuarantin"' % local)
    elif lang == "zh":
        qs.append('"%s" "檢疫性有害生物"' % local)
    elif lang == "lt":
        qs.append('"%s" "karantininių kenkėjų sąrašas"' % local)
    elif lang == "ru":
        qs.append('"%s" "карантинные вредные организмы"' % local)
    else:
        qs.append('"%s" "quarantine pest list"' % name)

    if country in SMALL_TERRITORIES:
        qs.append('"%s" import requirements plants nursery stock' % name)
    return qs


def query_kind(country: str, query: str) -> str:
    if query.startswith("site:faolex.fao.org"):
        return "faolex"
    site = NPPO_SITE.get(country)
    if site and query.startswith("site:%s " % site):
        return "nppo"
    if "import requirements plants nursery stock" in query:
        return "import"
    return "local"


def dedupe_key(url: str) -> str:
    p = urlparse(normalize_url(url))
    return (p.netloc.lower() + p.path.rstrip("/") + ("?" + p.query if p.query else "")).lower()


def country_hit_any(text: str, country: str) -> bool:
    text = text or ""
    if country == "Niger":
        # country_hit("Niger") would also fire on "Nigeria".
        if re.search(r"\bniger\b", text, re.I):
            return True
        return any(re.search(re.escape(a), text, re.I) for a in ALIASES.get(country, ()))
    if country_hit(text, country):
        return True
    return any(country_hit(text, a) for a in ALIASES.get(country, ()))


def rank_score(item: dict, country: str) -> int:
    """Existing heuristic plus country and phytosanitary relevance boosts.

    The raw score over-rewards any official-domain PDF, which made tourism
    statistics outrank quarantine pages in the smoke test.  Candidates with a
    phytosanitary signal in title/snippet/URL are promoted; unrelated document
    types are demoted unless they also carry that signal.
    """
    blob = " ".join((
        item.get("title") or "", item.get("snippet") or "",
        item.get("site") or "", item.get("url") or "",
    ))
    s = score(item)
    phyt = bool(TERMS.search(blob) or LANG_TERMS.search(blob) or PHYTO_HINTS.search(blob))
    s += 6 if phyt else -4
    s += 3 if country_hit_any(blob, country) else -1
    title = item.get("title") or ""
    unrelated = re.compile(
        r"tourism|statistic|school|colegio|minutes|accounts|budget|tender|"
        r"vacanc|press release|newsletter|event", re.I)
    strong = re.compile(
        r"quarantine|phytosanitary|plant protection|pest list|regulated pest|"
        r"plant health|plant import|plant export|import requirements|nursery stock",
        re.I)
    if unrelated.search(title) and not strong.search(title):
        s -= 15
    if re.search(r"plant[-_ ]?import|import[-_ ]?export|quarantine|pest|"
                 r"plant[-_ ]?health|nursery", item.get("url") or "", re.I):
        s += 3
    qk = item.get("query_kind") or ""
    if qk == "import" and re.search(r"import|nursery|plant", blob, re.I):
        s += 2
    elif qk == "local":
        s += 1
    elif qk == "nppo" and phyt:
        s += 1
    return s


def verify_text(text: str, country: str) -> tuple[bool, str]:
    if not text or len(text) < 80:
        return False, ""
    m = TERMS.search(text) or LANG_TERMS.search(text)
    if not m or not country_hit_any(text, country):
        return False, ""
    start = max(0, m.start() - 120)
    excerpt = re.sub(r"\s+", " ", text[start:start + 360]).strip()
    return True, excerpt


def provider_of(cand: dict) -> str:
    site = (cand.get("site") or "").strip()
    if site:
        return site
    host = urlparse(cand.get("url") or "").netloc
    return host[4:] if host.startswith("www.") else host


def tier_of(cand: dict) -> str:
    url = (cand.get("url") or "").lower()
    host = urlparse(url).netloc
    if host.endswith(GOV_SUFFIXES) or ".gov." in host or ".gob." in host or ".gouv." in host:
        return "primary"
    if host.endswith(".gc.ca") or host.endswith(".admin.ch") or host.endswith(".gv.at"):
        return "primary"
    site = (cand.get("site") or "").lower()
    if any(h in site for h in PRIMARY_SITE_HINTS):
        return "primary"
    return "secondary"


def atomic_write(path: Path, payload: dict) -> None:
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)


def judgment_ok(cand: dict, j: dict) -> bool:
    """Conservative promotion filter on top of the judge verdict.

    The judge sometimes returns partial + country_match for a foreign
    regulation that only mentions the country, or for a document whose reason
    says it has no enumeration.  Those are not usable national pest lists.
    """
    if j.get("verdict") not in ("full_list", "partial"):
        return False
    if not j.get("country_match"):
        return False
    if j.get("pest_enumeration") is False:
        return False
    blob = ((cand.get("title") or "") + " " + (cand.get("url") or "")).lower()
    if re.search(r"/news|news-|press|event|blog|article|stories", blob) \
            and j.get("verdict") != "full_list":
        return False
    reason = " ".join((j.get("reason") or "", j.get("evidence") or "")).lower()
    if re.search(r"not (?:an? |the )?(?:[a-z]+ ){0,3}national|"
                 r"no enumerated|does not include|"
                 r"foreign (?:regulation|list)", reason):
        return False
    return True


def build_promoted(out: list[dict]) -> list[dict]:
    docs = []
    seen_docs: set[tuple[str, str]] = set()
    for c in out:
        for x in c.get("candidates", []):
            j = x.get("judgment") or {}
            if judgment_ok(x, j):
                url = x.get("url", "")
                base = urldefrag(url)[0].split("?")[0].rstrip("/").lower()
                key = (c["country"], base)
                if key in seen_docs:
                    continue
                seen_docs.add(key)
                docs.append({
                    "country": c["country"],
                    "region": c.get("region", ""),
                    "title": x.get("title", ""),
                    "url": url,
                    "provider": provider_of(x),
                    "tier": tier_of(x),
                    "verdict": j.get("verdict"),
                    "evidence": j.get("evidence", ""),
                    "judged_at": j.get("judged_at"),
                })
    return docs


def save(out: list[dict]) -> None:
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    atomic_write(OUT, {
        "generated": now,
        "source": "DeepSeek tools/search + tools/fetch + deepseek-chat judge",
        "note": ("Round-4 site-restricted + local-language retrieval for the 48 "
                 "remaining coverage-gap countries. Scores are heuristics; "
                 "verify before citing."),
        "n": len(out),
        "countries": out,
    })
    promoted = build_promoted(out)
    atomic_write(PROMOTED, {
        "generated": now,
        "note": ("Round-4 accepted documents: deepseek-chat verdict "
                 "full_list/partial with country_match=true, pest_enumeration "
                 "not false, no explicit foreign-list negation, and not a "
                 "news/press item. Verify before citing."),
        "n_documents": len(promoted),
        "n_countries": len({d["country"] for d in promoted}),
        "documents": promoted,
    })


def attempts_of(entry: dict) -> int:
    return sum(1 for x in entry.get("candidates", [])
               if x.get("fetch_via") or x.get("fetch_error"))


def retry_short(out: list[dict], key: str, deadline: float) -> None:
    """Fetch one more candidate for countries capped before three attempts.

    Reuses the candidates already stored in the round-4 JSON; no new searches.
    """
    for entry in out:
        if attempts_of(entry) >= 3:
            continue
        if time.monotonic() > deadline:
            print("retry deadline reached", flush=True)
            break
        country = entry["country"]
        att = attempts_of(entry)
        changed = False
        for cand in entry.get("candidates", []):
            if att >= 3:
                break
            if cand.get("fetch_via") or cand.get("fetch_error"):
                continue
            if time.monotonic() > deadline:
                break
            att += 1
            try:
                print("retry fetch %s %s" % (country, urlparse(cand["url"]).netloc),
                      flush=True)
                text = get_text(cand["url"], key)
            except Exception as exc:
                cand["verified"] = False
                cand["fetch_error"] = str(exc)[:120]
                changed = True
                continue
            cand["fetch_via"] = _fetch_source.get(normalize_url(cand["url"]), "deepseek")
            ok, excerpt = verify_text(text, country)
            cand["verified"] = ok
            cand["content_chars"] = len(text)
            if excerpt:
                cand["excerpt"] = excerpt
            changed = True
            if ok:
                try:
                    cc = dict(cand)
                    cc["provider"] = provider_of(cand)
                    pause()
                    cand["judgment"] = call_with_timeout(
                        lambda: jcf.judge(country, cc, key), 45.0)
                except Exception as exc:
                    cand["judgment"] = {"verdict": "error", "reason": str(exc)[:160]}
                time.sleep(random.uniform(sleep_range[0], sleep_range[1]))
        if changed:
            save(out)
            print("retry saved %s (attempts=%d)" % (country, attempts_of(entry)),
                  flush=True)


def main() -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--deadline-min", type=float, default=DEADLINE_MIN_DEFAULT)
    ap.add_argument("--country-cap-sec", type=float, default=30.0)
    ap.add_argument("--retry-short", action="store_true",
                    help="fetch one more candidate for capped countries")
    ap.add_argument("--sleep-min", type=float, default=0.3)
    ap.add_argument("--sleep-max", type=float, default=0.5)
    args = ap.parse_args()

    global sleep_range
    sleep_range = (max(0.0, args.sleep_min), max(args.sleep_min, args.sleep_max))

    started = time.monotonic()
    deadline = started + max(60.0, args.deadline_min * 60.0 - 30.0)

    key = api_key()

    gaps = json.loads(GAPS.read_text(encoding="utf-8"))["gaps"]
    if args.limit:
        gaps = gaps[: args.limit]

    out: list[dict] = []
    if OUT.exists():
        try:
            prev = json.loads(OUT.read_text(encoding="utf-8"))
            out = prev.get("countries") or []
            print("resume: %d countries already done" % len(out), flush=True)
        except Exception as exc:
            print("resume ignored: %s" % repr(exc)[:120], flush=True)
            out = []
    done = {x.get("country") for x in out}

    todo = [g for g in gaps if g.get("country") not in done]
    print("targets: %d (of %d), deadline %.0f min"
          % (len(todo), len(gaps), args.deadline_min), flush=True)

    timed_out = False
    for i, g in enumerate(todo, 1):
        if time.monotonic() > deadline:
            timed_out = True
            print("deadline reached before %s" % (g.get("country") or "?"), flush=True)
            break

        t_country = time.monotonic()
        country_deadline = min(deadline, t_country + max(10.0, args.country_cap_sec))
        capped = False
        country = g.get("country") or ""
        region = g.get("region") or ""
        queries = build_queries(country)
        print("start %s" % country, flush=True)

        seen: set[str] = set()
        cands: list[dict] = []
        for q in queries:
            if time.monotonic() > country_deadline:
                capped = True
                break
            try:
                pause()
                results = call_with_timeout(lambda: search(q, key), 30.0)
            except Exception as exc:
                print("search fail %s: %s" % (country, str(exc)[:120]), flush=True)
                results = []
            for r in results:
                url = normalize_url(r.get("url") or "")
                if not url.startswith("http"):
                    continue
                k = dedupe_key(url)
                if k in seen:
                    continue
                seen.add(k)
                qk = query_kind(country, q)
                ranked = dict(r)
                ranked["query_kind"] = qk
                cands.append({
                    "title": (r.get("title") or "").strip(),
                    "url": url,
                    "site": r.get("site_name") or "",
                    "date": r.get("date"),
                    "score": score(r),
                    "rank": rank_score(ranked, country),
                    "snippet": (r.get("snippet") or "")[:300],
                    "query": q,
                    "query_kind": qk,
                })

        cands.sort(key=lambda x: (-x["rank"], -x["score"]))
        verified_n = 0
        fetch_ok = 0
        attempts = 0
        for cand in cands:
            if fetch_ok >= 3 or attempts >= 5:
                break
            if time.monotonic() > country_deadline:
                capped = True
                break
            attempts += 1
            try:
                print("  fetch %d %s" % (attempts, urlparse(cand["url"]).netloc),
                      flush=True)
                text = get_text(cand["url"], key)
            except Exception as exc:
                cand["verified"] = False
                cand["fetch_error"] = str(exc)[:120]
                continue
            fetch_ok += 1
            cand["fetch_via"] = _fetch_source.get(normalize_url(cand["url"]), "deepseek")
            ok, excerpt = verify_text(text, country)
            cand["verified"] = ok
            cand["content_chars"] = len(text)
            if excerpt:
                cand["excerpt"] = excerpt
            if not ok:
                continue
            verified_n += 1
            try:
                cc = dict(cand)
                cc["provider"] = provider_of(cand)
                pause()
                cand["judgment"] = call_with_timeout(
                    lambda: jcf.judge(country, cc, key), 45.0)
            except Exception as exc:
                cand["judgment"] = {"verdict": "error", "reason": str(exc)[:160]}
            time.sleep(random.uniform(sleep_range[0], sleep_range[1]))

        cands.sort(key=lambda x: (-x["rank"], -x["score"]))
        entry = {
            "country": country,
            "region": region,
            "qpd_url": g.get("qpd_url") or "",
            "queries": queries,
            "candidates": cands[:8],
        }
        if capped:
            entry["capped"] = True
        out.append(entry)
        n_prom = sum(
            1 for x in cands
            if (x.get("judgment") or {}).get("verdict") in ("full_list", "partial")
            and (x.get("judgment") or {}).get("country_match")
        )
        print("[%d/%d] %s | %d cands, %d verified, %d promoted, %.1fs%s"
              % (i, len(todo), country, len(cands), verified_n, n_prom,
                 time.monotonic() - t_country, " CAPPED" if capped else ""), flush=True)

        # Persist after every country so an interruption loses at most one.
        save(out)

        if capped and time.monotonic() > deadline:
            timed_out = True
            print("global deadline reached after %s" % country, flush=True)
            break

    if args.retry_short:
        retry_short(out, key, deadline)

    save(out)
    promoted = build_promoted(out)
    by_tier: dict[str, int] = {}
    for d in promoted:
        by_tier[d["tier"]] = by_tier.get(d["tier"], 0) + 1
    n_cands = sum(len(c.get("candidates", [])) for c in out)
    n_verified = sum(1 for c in out for x in c.get("candidates", []) if x.get("verified"))
    print("DONE%s: countries=%d candidates=%d verified=%d promoted=%d %s elapsed=%.1f min"
          % (" (timeout)" if timed_out else "", len(out), n_cands, n_verified,
             len(promoted), by_tier, (time.monotonic() - started) / 60.0), flush=True)
    print("wrote", OUT, flush=True)
    print("wrote", PROMOTED, flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
