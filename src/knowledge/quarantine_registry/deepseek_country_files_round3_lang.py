# -*- coding: utf-8 -*-
"""Round 3: multilingual targeted retrieval for the remaining gap countries.

Reads data/site/country_files_gaps.json (countries with no QPD file, no matched
WTO SPS document and no accepted auto-found list). For each country it runs 2-3
queries (English always; French / Spanish / Portuguese for the relevant
countries), merges and de-duplicates the hits, ranks them with the existing
heuristic score, fetches the top 3 bodies via DeepSeek tools/fetch, verifies
them with TERMS/country_hit, and asks deepseek-chat (judge_country_files.judge)
for a structured verdict on the verified ones.

Outputs
-------
data/site/country_files_round3_lang.json
    {"generated": ..., "n": N, "countries": [{"country", "region", "qpd_url",
     "queries", "candidates": [...]}, ...]}
data/site/country_files_promoted_round3_lang.json
    accepted documents (verdict full_list/partial and country_match true) with
    fields country/title/url/provider/tier/verdict/evidence.

Incremental: writes every 5 countries; re-running resumes and skips countries
already present in the output. Hard wall-clock budget (default 25 min): when it
is exceeded the completed part is flushed and the run stops.

Usage
-----
    python -I src/knowledge/quarantine_registry/deepseek_country_files_round3_lang.py \
        [--limit N] [--deadline-min 25] [--sleep-min 0.3] [--sleep-max 0.5]

Existing modules are imported, not modified. The API key is never printed.
"""
from __future__ import annotations

import argparse
import json
import os
import random
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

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
OUT = ROOT / "data" / "site" / "country_files_round3_lang.json"
PROMOTED = ROOT / "data" / "site" / "country_files_promoted_round3_lang.json"

# Fallback phytosanitary vocabulary for non-English documents; the upstream
# TERMS regex is English-only and must stay untouched.
LANG_TERMS = re.compile(
    r"quarantaine|organisme[s]? de quarantaine|liste des organismes|"
    r"plaga[s]? cuarentenaria[s]?|lista de plagas|cuarentena|"
    r"praga[s]? quarenten[aá]ria[s]?|lista de pragas|quarentena|"
    r"phytosanitaire|fitosanitario|fitossanit[aá]rio|"
    r"sanitaire|sanitario|sanit[aá]rio",
    re.I,
)

FRENCH = {
    "Benin", "Cameroon", "Central African Republic", "Chad", "Comoros",
    "Côte d'Ivoire", "French Guiana", "Gabon", "Monaco", "Niger", "Reunion",
    "Saint Pierre and Miquelon", "Wallis and Futuna Islands",
}
SPANISH = {"Venezuela (Bolivarian Republic of)"}
PORTUGUESE = {"Timor-Leste"}

# Country name as used in the local-language query.
LOCAL_NAME = {
    "Benin": "Bénin",
    "Cameroon": "Cameroun",
    "Central African Republic": "République centrafricaine",
    "Chad": "Tchad",
    "Comoros": "Comores",
    "Côte d'Ivoire": "Côte d'Ivoire",
    "French Guiana": "Guyane",
    "Gabon": "Gabon",
    "Monaco": "Monaco",
    "Niger": "Niger",
    "Reunion": "La Réunion",
    "Saint Pierre and Miquelon": "Saint-Pierre-et-Miquelon",
    "Wallis and Futuna Islands": "Wallis-et-Futuna",
    "Venezuela (Bolivarian Republic of)": "Venezuela",
    "Timor-Leste": "Timor-Leste",
}

# Short search names (the gaps file uses long WTO-style labels).
SEARCH_NAME = {
    "Brunei Darussalam": "Brunei",
    "Hong Kong, China": "Hong Kong",
    "Korea, Democratic People's Republic of": "North Korea",
    "Taiwan, China": "Taiwan",
    "Venezuela (Bolivarian Republic of)": "Venezuela",
    "Virgin Islands (British)": "British Virgin Islands",
    "United States Minor Outlying Islands": "United States Minor Outlying Islands",
    "libya": "Libya",
}

# Extra name forms accepted when checking that a fetched page is about the country.
ALIASES = {
    "Bahamas": ["Bahamian"],
    "Belize": ["Belice"],
    "Benin": ["Bénin"],
    "Brunei Darussalam": ["Brunei"],
    "Cameroon": ["Cameroun"],
    "Central African Republic": ["Centrafrique", "République centrafricaine"],
    "Chad": ["Tchad"],
    "Comoros": ["Comores"],
    "Côte d'Ivoire": ["Cote d'Ivoire", "Ivory Coast"],
    "Falkland Islands": ["Malvinas"],
    "Faroe Islands": ["Føroyar"],
    "French Guiana": ["Guyane"],
    "Germany": ["Deutschland"],
    "Greenland": ["Grønland"],
    "Hong Kong, China": ["Hong Kong"],
    "Iceland": ["Ísland"],
    "Italy": ["Italia"],
    "Korea, Democratic People's Republic of": ["DPRK", "North Korea"],
    "Kyrgyzstan": ["Kyrgyz Republic", "Kyrgyz"],
    "Latvia": ["Latvija"],
    "Lebanon": ["Liban"],
    "Lithuania": ["Lietuva"],
    "Reunion": ["Réunion", "La Réunion"],
    "Romania": ["România"],
    "Saint Pierre and Miquelon": ["Saint-Pierre-et-Miquelon", "Miquelon"],
    "Saudi Arabia": ["Saudi"],
    "Serbia": ["Srbija"],
    "Slovakia": ["Slovensko"],
    "Syrian Arab Republic": ["Syria"],
    "Taiwan, China": ["Taiwan"],
    "Timor-Leste": ["East Timor"],
    "Tunisia": ["Tunisie"],
    "Venezuela (Bolivarian Republic of)": ["Venezuela"],
    "Virgin Islands (British)": ["British Virgin Islands"],
    "Wallis and Futuna Islands": ["Wallis-et-Futuna", "Wallis", "Futuna"],
    "libya": ["Libya"],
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
_last_call = 0.0
_text_cache: dict[str, str] = {}
sleep_range = (0.3, 0.5)


def pause() -> None:
    """Sleep 0.3-0.5 s before an API call (strict inter-call spacing)."""
    time.sleep(random.uniform(sleep_range[0], sleep_range[1]))


def get_text(url: str, key: str) -> str:
    if url not in _text_cache:
        pause()
        _text_cache[url] = ds_fetch(url, key)
    return _text_cache[url]


def cached_fetch(url: str, key: str) -> str:
    """Drop-in replacement for judge_country_files.fetch_text with a cache.

    Sleeping after the lookup guarantees >=sleep-min seconds between the fetch
    and the chat completion call issued immediately afterwards by judge().
    """
    if url not in _text_cache:
        pause()
        _text_cache[url] = ds_fetch(url, key)
    time.sleep(random.uniform(sleep_range[0], sleep_range[1]))
    return _text_cache[url]


jcf.fetch_text = cached_fetch


def build_queries(country: str) -> list[str]:
    name = SEARCH_NAME.get(country, country)
    qs = [
        '"%s" "quarantine pest list" official' % name,
        "%s regulated pests list phytosanitary requirements pdf" % name,
    ]
    if country in FRENCH:
        qs.append('"%s" "liste des organismes de quarantaine"' % LOCAL_NAME.get(country, name))
    elif country in SPANISH:
        qs.append('"%s" "lista de plagas cuarentenarias"' % LOCAL_NAME.get(country, name))
    elif country in PORTUGUESE:
        qs.append('"%s" "lista de pragas quarentenárias"' % LOCAL_NAME.get(country, name))
    return qs


def dedupe_key(url: str) -> str:
    p = urlparse((url or "").strip())
    return (p.netloc.lower() + p.path.rstrip("/")).lower()


def country_hit_any(text: str, country: str) -> bool:
    if country_hit(text, country):
        return True
    return any(country_hit(text, a) for a in ALIASES.get(country, ()))


def rank_score(item: dict, country: str) -> int:
    """Existing heuristic score plus a country-relevance adjustment.

    The raw score() over-rewards any .gov/.pdf hit, which pushed third-country
    regulations ahead of the country's own NPPO page in the smoke test. The
    original score is kept in the output; ranking adds +/-3 for country
    mentions and +1 for local-language phytosanitary vocabulary.
    """
    blob = " ".join((item.get("title") or "", item.get("snippet") or "",
                     item.get("site") or "", item.get("url") or ""))
    s = score(item)
    s += 3 if country_hit_any(blob, country) else -2
    if LANG_TERMS.search(blob):
        s += 1
    return s


def verify_text(text: str, country: str) -> tuple[bool, str]:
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


def build_promoted(out: list[dict]) -> list[dict]:
    docs = []
    for c in out:
        for x in c.get("candidates", []):
            j = x.get("judgment") or {}
            if j.get("verdict") in ("full_list", "partial") and j.get("country_match"):
                docs.append({
                    "country": c["country"],
                    "title": x.get("title", ""),
                    "url": x.get("url", ""),
                    "provider": provider_of(x),
                    "tier": tier_of(x),
                    "verdict": j.get("verdict"),
                    "evidence": j.get("evidence", ""),
                })
    return docs


def save(out: list[dict]) -> None:
    atomic_write(OUT, {
        "generated": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "n": len(out),
        "countries": out,
    })
    promoted = build_promoted(out)
    atomic_write(PROMOTED, {
        "generated": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "note": ("Round-3 multilingual accepted documents: deepseek-chat verdict "
                 "full_list/partial with country_match=true. Verify before citing."),
        "n_documents": len(promoted),
        "n_countries": len({d["country"] for d in promoted}),
        "documents": promoted,
    })


def main() -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--deadline-min", type=float, default=DEADLINE_MIN_DEFAULT)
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
        except Exception:
            out = []
    done = {x.get("country") for x in out}

    todo = [g for g in gaps if g.get("country") not in done]
    print("targets: %d (of %d), deadline %.0f min" % (len(todo), len(gaps), args.deadline_min),
          flush=True)

    timed_out = False
    for i, g in enumerate(todo, 1):
        if time.monotonic() > deadline:
            timed_out = True
            print("deadline reached before", g.get("country", "?"), flush=True)
            break

        country = g.get("country") or ""
        region = g.get("region") or ""
        queries = build_queries(country)

        seen: set[str] = set()
        cands: list[dict] = []
        for q in queries:
            try:
                pause()
                results = search(q, key)
            except Exception as exc:
                print("search fail %s: %s" % (country, str(exc)[:120]), flush=True)
                results = []
            for r in results:
                url = (r.get("url") or "").strip()
                if not url:
                    continue
                k = dedupe_key(url)
                if k in seen:
                    continue
                seen.add(k)
                cands.append({
                    "title": (r.get("title") or "").strip(),
                    "url": url,
                    "site": r.get("site_name") or "",
                    "date": r.get("date"),
                    "score": score(r),
                    "rank": rank_score(r, country),
                    "snippet": (r.get("snippet") or "")[:300],
                    "query": q,
                })

        cands.sort(key=lambda x: (-x["rank"], -x["score"]))
        verified_n = 0
        for cand in cands[:3]:
            if time.monotonic() > deadline:
                timed_out = True
                break
            try:
                text = get_text(cand["url"], key)
            except Exception as exc:
                cand["verified"] = False
                cand["fetch_error"] = str(exc)[:120]
                continue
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
                cand["judgment"] = jcf.judge(country, cc, key)
            except Exception as exc:
                cand["judgment"] = {"verdict": "error", "reason": str(exc)[:160]}
            time.sleep(random.uniform(sleep_range[0], sleep_range[1]))

        if timed_out:
            print("deadline reached during", country, "-- discarding incomplete country",
                  flush=True)
            break

        cands.sort(key=lambda x: (-x["rank"], -x["score"]))
        out.append({
            "country": country,
            "region": region,
            "qpd_url": g.get("qpd_url") or "",
            "queries": queries,
            "candidates": cands[:8],
        })
        n_prom = sum(1 for x in cands
                     if (x.get("judgment") or {}).get("verdict") in ("full_list", "partial")
                     and (x.get("judgment") or {}).get("country_match"))
        print("[%d/%d] %s | %d cands, %d verified, %d promoted"
              % (i, len(todo), country, len(cands), verified_n, n_prom), flush=True)

        if len(out) % 5 == 0:
            save(out)
            print("saved snapshot: %d countries" % len(out), flush=True)

    save(out)

    promoted = build_promoted(out)
    by_tier = {}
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
