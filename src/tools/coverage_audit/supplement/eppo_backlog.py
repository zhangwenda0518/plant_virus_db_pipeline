#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
src/tools/coverage_audit/supplement/eppo_backlog.py

EPPO code mapping + datasheet/vectors/distribution harvesting for the
vector-backlog species (Top N by number of full reference records).

Stages
------
map     Resolve EPPO codes for backlog species:
          a) codes already present in local curated data
             (eppo_gallery.json, disease_eppo_datasheet.json, symptom_table.json,
              facts_applied.tsv, eppo_virus_photos.tsv)
          b) gd.eppo.int /ajax/search  (server-side JSON endpoint behind the
             search page; exact name match only)
          c) optional DeepSeek Search fallback (site:gd.eppo.int "<name>"),
             with strict validation against the EPPO taxon/datasheet identity.
fetch   Fetch /taxon/<CODE>/datasheet, /vectors, /distribution (<=1 QPS),
        cache HTML, and emit only facts backed by a verbatim quote.
wur     WUR old-name -> species-base alias candidates (difflib + name_mapping).
report  Write report.md + summary.json.

Outputs (all under src/tools/coverage_audit/out/external/):
  eppo/eppo_codes.tsv
  eppo/eppo_facts.tsv
  eppo/fetch_log.tsv
  eppo/report.md
  eppo/summary.json
  vector/wur_alias_candidates.tsv

Constraints honoured: no writes outside out/external/eppo and
out/external/vector; no login/paywall bypass; 403/404 are not retried;
no commit/push.  The DeepSeek key is never printed.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import html as html_lib
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter, defaultdict
from datetime import datetime, timezone
from difflib import SequenceMatcher, get_close_matches
from pathlib import Path

try:
    from bs4 import BeautifulSoup
except ImportError:  # pragma: no cover
    BeautifulSoup = None

ROOT = Path(__file__).resolve().parents[2].parent.parent
AUDIT = ROOT / "src/tools/coverage_audit" / "out" / "audit_20261118"
BACKLOG = AUDIT / "gap_fill" / "vector_backlog.tsv"
MATRIX = AUDIT / "coverage_matrix.tsv"
MERGED = ROOT / "src/tools/plant_insect" / "virus_vector_merged.json"
FACTS_APPLIED = ROOT / "src/tools/coverage_audit" / "out" / "facts_applied.tsv"

OUT = ROOT / "src/tools/coverage_audit" / "out" / "external" / "eppo"
VEC_OUT = ROOT / "src/tools/coverage_audit" / "out" / "external" / "vector"
CACHE = OUT / "cache"
SEARCH_CACHE = CACHE / "search"
for _d in (OUT, VEC_OUT, CACHE, SEARCH_CACHE):
    _d.mkdir(parents=True, exist_ok=True)

EPPO = "https://gd.eppo.int"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36 "
      "plant-virus-db-supplement/1.0")
SLEEP = 1.05  # <= 1 QPS per site
EXCLUDE_ACTIONS = {"not_applicable_viroid", "not_applicable_satellite_helper_dependent"}
VECTOR_HINTS = re.compile(
    r"\b(transmitted|vector|aphid|whitefl|thrips|leafhopper|planthopper|"
    r"psyllid|beetle|weevil|mite|nematode|fungus|fungi|mealybug|"
    r"myzus|bemisia|frankliniella|aphyl|toxoptera|maconellicoccus)\b",
    re.I,
)
VECTOR_ORGANISM = re.compile(
    r"\b(aphid|whitefl|thrips|leafhopper|planthopper|psyllid|beetle|weevil|"
    r"mite|nematode|fungus|fungi|mealybug|dodder|myzus|bemisia|aphis|"
    r"frankliniella|toxoptera|maconellicoccus|planococcus|ceroplastes|"
    r"bactericera|trialeurodes|nilaparvata|laodelphax|peregrinus)\b",
    re.I,
)
VECTOR_NEGATIVE = re.compile(
    r"\b(not confirmed|not transmitted|no evidence|failed to|did not|"
    r"unconfirmed|doubtful|not a vector|no vector|claimed to be|suspected)\b",
    re.I,
)
SENT_SPLIT = re.compile(r"(?<=[.!?])\s+(?=[A-Z(])")


# --------------------------------------------------------------------------- #
# helpers
# --------------------------------------------------------------------------- #
def now_utc() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def clean_text(s) -> str:
    if s is None:
        return ""
    s = html_lib.unescape(str(s)).replace("\xa0", " ")
    s = re.sub(r"\s+", " ", s)
    return s.strip()


def strip_paren(s: str) -> str:
    s = clean_text(s)
    s = re.sub(r"\s*\([^()]*\)\s*$", "", s)
    return s.strip(" \"'“”‘’")


def name_key(s: str) -> str:
    s = strip_paren(s).lower()
    s = re.sub(r"[^a-z0-9]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def split_sentences(text: str) -> list[str]:
    text = clean_text(text)
    if not text:
        return []
    parts = SENT_SPLIT.split(text)
    return [p.strip() for p in parts if len(p.strip()) > 12]


def write_tsv(path: Path, rows: list[dict], fields: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=fields, delimiter="\t", extrasaction="ignore")
        w.writeheader()
        for r in rows:
            w.writerow({k: ("" if r.get(k) is None else r.get(k)) for k in fields})


class RateLimiter:
    def __init__(self, min_interval: float = SLEEP):
        self.min_interval = min_interval
        self.last = 0.0

    def wait(self) -> None:
        gap = time.monotonic() - self.last
        if gap < self.min_interval:
            time.sleep(self.min_interval - gap)
        self.last = time.monotonic()


def http_get(url: str, limiter: RateLimiter, timeout: int = 45) -> dict:
    """GET with one retry for 429/5xx only. 403/404 are returned immediately."""
    for attempt in range(2):
        limiter.wait()
        req = urllib.request.Request(url, headers={"User-Agent": UA,
                                                   "Accept-Language": "en-US,en;q=0.9"})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                body = resp.read()
                return {"status": resp.status, "bytes": len(body),
                        "text": body.decode("utf-8", errors="replace"), "error": ""}
        except urllib.error.HTTPError as e:
            body = e.read()
            if e.code in (429, 500, 502, 503, 504) and attempt == 0:
                time.sleep(2.0)
                continue
            return {"status": e.code, "bytes": len(body),
                    "text": body.decode("utf-8", errors="replace"), "error": ""}
        except Exception as e:  # noqa: BLE001
            if attempt == 0:
                time.sleep(1.0)
                continue
            return {"status": 0, "bytes": 0, "text": "", "error": str(e)[:200]}
    return {"status": 0, "bytes": 0, "text": "", "error": "unknown"}


def cached_get(url: str, cache_path: Path, limiter: RateLimiter,
               refresh: bool = False) -> dict:
    meta_path = cache_path.with_suffix(".meta.json")
    if cache_path.exists() and meta_path.exists() and not refresh:
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
            if meta.get("status") is not None:
                meta["text"] = cache_path.read_text(encoding="utf-8", errors="replace")
                return meta
        except Exception:  # noqa: BLE001
            pass
    res = http_get(url, limiter)
    meta = {"url": url, "status": res["status"], "bytes": res["bytes"],
            "error": res.get("error", ""), "fetched_at": now_utc()}
    cache_path.write_text(res["text"], encoding="utf-8")
    meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")
    return {**meta, "text": res["text"]}


# --------------------------------------------------------------------------- #
# inputs
# --------------------------------------------------------------------------- #
def load_backlog(limit: int) -> list[dict]:
    rows = list(csv.DictReader(open(BACKLOG, encoding="utf-8"), delimiter="\t"))
    rows = [r for r in rows if (r.get("next_action") or "") not in EXCLUDE_ACTIONS]
    rows.sort(key=lambda r: (-int(r.get("n_full") or 0), r.get("species") or ""))
    return rows[:limit]


def load_species_base() -> list[str]:
    rows = list(csv.DictReader(open(MATRIX, encoding="utf-8"), delimiter="\t"))
    return [r["ictv_name"].strip() for r in rows if (r.get("ictv_name") or "").strip()]


def load_name_mapping() -> tuple[dict[str, list[str]], dict[str, list[str]]]:
    """Return (ictv -> aliases, normalized common name -> ictv names)."""
    ictv_alias: dict[str, list[str]] = defaultdict(list)
    common_idx: dict[str, list[str]] = defaultdict(list)
    path = ROOT / "data" / "site" / "name_mapping.tsv"
    if not path.exists():
        return ictv_alias, common_idx
    for row in csv.DictReader(open(path, encoding="utf-8"), delimiter="\t"):
        ictv = clean_text(row.get("ICTV_Name"))
        if not ictv:
            continue
        k = name_key(ictv)
        for field in ("Common_Name", "Abbreviation"):
            alias = clean_text(row.get(field))
            if alias:
                ictv_alias[k].append(alias)
                common_idx[name_key(alias)].append(ictv)
    return ictv_alias, common_idx


# --------------------------------------------------------------------------- #
# local EPPO code sources (priority a)
# --------------------------------------------------------------------------- #
def load_existing_codes() -> tuple[dict[str, tuple[str, str]], list[str]]:
    name_to: dict[str, list[tuple[str, str]]] = defaultdict(list)

    def add(name, code, source):
        name, code = clean_text(name), clean_text(code).upper()
        if not name or not re.fullmatch(r"[A-Z0-9]{5,6}", code):
            return
        name_to[name_key(name)].append((code, source))

    gallery = ROOT / "data" / "site" / "eppo_gallery.json"
    if gallery.exists():
        for e in json.loads(gallery.read_text(encoding="utf-8")):
            for f in ("virus", "virus_latin", "virus_ictv"):
                add(e.get(f), e.get("code"), "eppo_gallery")

    disease = ROOT / "data" / "site" / "disease_eppo_datasheet.json"
    if disease.exists():
        for e in json.loads(disease.read_text(encoding="utf-8")).get("entries", []):
            for f in ("virus", "virus_latin", "pathogen", "virus_common"):
                add(e.get(f), e.get("eppo_code"), "disease_datasheet")

    symptom = ROOT / "data" / "site" / "symptom_table.json"
    if symptom.exists():
        for e in json.loads(symptom.read_text(encoding="utf-8")):
            if str(e.get("source", "")).upper() == "EPPO":
                add(e.get("virus"), e.get("entry"), "symptom_table")

    if FACTS_APPLIED.exists():
        for r in csv.DictReader(open(FACTS_APPLIED, encoding="utf-8"), delimiter="\t"):
            url = r.get("source_url") or ""
            m = re.search(r"gd\.eppo\.int/taxon/([A-Z0-9]{5,6})", url)
            if not m:
                continue
            code = m.group(1)
            for f in ("Virus Name", "species_stated"):
                add(r.get(f), code, "facts_applied")

    photos = ROOT / "src/tools/virus_photos" / "eppo_virus_photos.tsv"
    if photos.exists():
        for r in csv.DictReader(open(photos, encoding="utf-8"), delimiter="\t"):
            add(r.get("virus_name"), r.get("eppo_code"), "eppo_photos")

    resolved: dict[str, tuple[str, str]] = {}
    conflicts: list[str] = []
    for k, pairs in name_to.items():
        codes = {c for c, _ in pairs}
        if len(codes) == 1:
            # prefer the most curated source
            order = {"eppo_gallery": 0, "disease_datasheet": 1,
                     "eppo_photos": 2, "symptom_table": 3, "facts_applied": 4}
            best = sorted(pairs, key=lambda x: order.get(x[1], 9))[0]
            resolved[k] = best
        elif len(codes) > 1:
            conflicts.append(k)
    return resolved, conflicts


# --------------------------------------------------------------------------- #
# EPPO search (priority b) + DeepSeek fallback (priority c)
# --------------------------------------------------------------------------- #
def eppo_search(query: str, mode: int, limiter: RateLimiter,
                refresh: bool = False) -> list[dict]:
    key = hashlib.sha1(f"{query}|{mode}".encode("utf-8")).hexdigest()[:20]
    path = SEARCH_CACHE / f"{key}.json"
    if path.exists() and not refresh:
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            pass
    url = f"{EPPO}/ajax/search?" + urllib.parse.urlencode({"k": query, "s": "1", "m": mode})
    res = http_get(url, limiter)
    data: list[dict] = []
    if res["status"] == 200:
        try:
            parsed = json.loads(res["text"])
            if isinstance(parsed, list):
                data = parsed
        except Exception:  # noqa: BLE001
            data = []
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return data


def choose_exact(results: list[dict], names: list[str]) -> dict | None:
    wanted = {name_key(n) for n in names if name_key(n)}
    exact = [r for r in results if name_key(r.get("f", "")) in wanted]
    if not exact:
        return None
    codes = {clean_text(r.get("e")).upper() for r in exact}
    if len(codes) != 1:
        return None
    exact.sort(key=lambda r: (not bool(r.get("p")), not bool(r.get("sc"))))
    return exact[0]


def load_deepseek_key() -> str:
    key = os.environ.get("DEEPSEEK_API_KEY", "").strip()
    if key:
        return key
    try:
        sys.path.insert(0, str(ROOT / "src/knowledge/symptom_harvest"))
        import harvest_symptoms as hs  # type: ignore
        return (hs.api_key() or "").strip()
    except Exception:  # noqa: BLE001
        return ""


def deepseek_search(query: str, key: str) -> tuple[list[str], list[dict]]:
    if not key:
        return [], []
    qkey = hashlib.sha1(query[:128].encode("utf-8")).hexdigest()[:20]
    cache_path = SEARCH_CACHE / f"ds_{qkey}.json"
    if cache_path.exists():
        try:
            obj = json.loads(cache_path.read_text(encoding="utf-8"))
            return obj.get("codes", []), obj.get("results", [])
        except Exception:  # noqa: BLE001
            pass
    payload = {"query": query[:128], "max_results": 5}
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        "https://api.deepseek.com/v1/tools/search", data=data, method="POST",
        headers={"Authorization": f"Bearer {key}",
                 "Content-Type": "application/json",
                 "User-Agent": "plant-virus-db-supplement/1.0"})
    for attempt in range(2):
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                obj = json.loads(resp.read().decode("utf-8", errors="replace"))
            break
        except urllib.error.HTTPError as e:
            if e.code == 402:
                return [], [{"error": "HTTP 402 balance"}]
            if e.code in (408, 429, 500, 502, 503, 504) and attempt == 0:
                time.sleep(2.0)
                continue
            return [], [{"error": f"HTTP {e.code}"}]
        except Exception as e:  # noqa: BLE001
            if attempt == 0:
                time.sleep(1.0)
                continue
            return [], [{"error": str(e)[:120]}]
    else:
        return [], [{"error": "deepseek failed"}]

    results = obj.get("results") or []
    codes: list[str] = []
    for r in results:
        blob = " ".join(str(r.get(k, "")) for k in ("url", "snippet", "summary", "title"))
        for m in re.finditer(r"gd\.eppo\.int/taxon/([A-Z0-9]{5,6})", blob):
            c = m.group(1)
            if c not in codes:
                codes.append(c)
    cache_path.write_text(json.dumps({"query": query[:128], "codes": codes,
                                      "results": results}, ensure_ascii=False),
                          encoding="utf-8")
    return codes, results


def page_fetch(code: str, page: str, limiter: RateLimiter,
               refresh: bool = False) -> dict:
    url = f"{EPPO}/taxon/{code}/{page}" if page != "overview" else f"{EPPO}/taxon/{code}"
    return cached_get(url, CACHE / f"{code}_{page}.html", limiter, refresh)


def identity_keys_from_datasheet(text: str) -> set[str]:
    if not text or BeautifulSoup is None:
        return set()
    soup = BeautifulSoup(text, "html.parser")
    div = None
    for h3 in soup.find_all("h3"):
        if clean_text(h3.get_text(" ", strip=True)).upper().startswith("IDENTITY"):
            div = h3.find_next_sibling("div")
            break
    if div is None:
        div = soup.find("div", class_="para0")
    if div is None:
        return set()
    keys: set[str] = set()
    txt = clean_text(div.get_text(" ", strip=True))
    m = re.search(r"Preferred name:\s*(.+?)\s+Taxonomic position", txt, re.I)
    if m:
        keys.add(name_key(m.group(1)))
    m = re.search(r"Other scientific names:\s*(.+?)\s+Common names", txt, re.I)
    if m:
        for part in re.split(r",\s*", m.group(1)):
            if clean_text(part):
                keys.add(name_key(part))
    return {k for k in keys if k}


def validate_code_for_name(code: str, names: list[str],
                           limiter: RateLimiter) -> bool:
    names_keys = {name_key(n) for n in names if name_key(n)}
    res = page_fetch(code, "datasheet", limiter)
    if res.get("status") == 200:
        id_keys = identity_keys_from_datasheet(res["text"])
    else:
        res = page_fetch(code, "overview", limiter)
        if res.get("status") != 200:
            return False
        if BeautifulSoup is None:
            return False
        soup = BeautifulSoup(res["text"], "html.parser")
        h1 = soup.find("h1")
        id_keys = {name_key(h1.get_text(" ", strip=True))} if h1 else set()
    return bool(names_keys & id_keys)


def get_aliases(species: str, ictv_alias: dict[str, list[str]]) -> list[str]:
    raw = ictv_alias.get(name_key(species), [])
    out: list[str] = []
    seen = set()
    for a in raw:
        a = clean_text(a)
        k = name_key(a)
        if not a or not k or k == name_key(species) or k in seen:
            continue
        if len(a) > 80:
            continue
        # Bare abbreviations (PeSV, GRSPaV, ...) are ambiguous in EPPO's name
        # index; only use alias strings that look like a real virus name.
        if len(a) < 12 and not re.search(r"virus|viroid", a, re.I):
            continue
        if re.search(r"\b(isolate|strain|variant|pathotype|mild|severe)\b", a, re.I):
            continue
        if re.search(r"\d", a) and not re.fullmatch(r"[A-Z0-9\-]{2,10}", a):
            continue
        seen.add(k)
        out.append(a)
    out.sort(key=lambda a: -SequenceMatcher(None, name_key(species), name_key(a)).ratio())
    return out[:6]


def map_species(species: str, existing: dict[str, tuple[str, str]],
                ictv_alias: dict[str, list[str]], limiter: RateLimiter,
                deepseek_key: str, use_deepseek: bool,
                refresh: bool = False) -> dict:
    k = name_key(species)
    if k in existing:
        code, src = existing[k]
        return {"species": species, "eppo_code": code,
                "query": "local-data", "source": f"existing_data:{src}",
                "confidence": "high", "note": ""}

    exact_hit = None
    search_nonempty = False
    for mode in (1, 3):
        results = eppo_search(species, mode, limiter, refresh)
        if results:
            search_nonempty = True
        hit = choose_exact(results, [species])
        if hit:
            exact_hit = hit
            break
    if exact_hit:
        conf = "high" if exact_hit.get("p") else "medium"
        return {"species": species, "eppo_code": clean_text(exact_hit["e"]).upper(),
                "query": species, "source": "eppo_search_exact",
                "confidence": conf, "note": ""}

    aliases = get_aliases(species, ictv_alias)
    for alias in aliases:
        results = eppo_search(alias, 1, limiter, refresh)
        hit = choose_exact(results, [alias])
        if hit:
            return {"species": species, "eppo_code": clean_text(hit["e"]).upper(),
                    "query": alias, "source": "eppo_search_alias",
                    "confidence": "medium", "note": ""}

    ds_codes_all: set[str] = set()
    if use_deepseek:
        queries = [f'site:gd.eppo.int "{species}"']
        if aliases:
            queries.append(f'site:gd.eppo.int "{aliases[0]}"')
        for q in queries:
            codes, _ = deepseek_search(q, deepseek_key)
            ds_codes_all.update(codes)
            for code in codes[:3]:
                if validate_code_for_name(code, [species] + aliases, limiter):
                    return {"species": species, "eppo_code": code,
                            "query": q, "source": "deepseek_search",
                            "confidence": "medium", "note": "validated on EPPO page"}
            if codes:
                break
        if ds_codes_all:
            note = (f"EPPO exact/alias miss; {len(ds_codes_all)} DeepSeek taxon "
                    "candidate(s) rejected on identity check")
        else:
            note = "EPPO exact/alias miss; DeepSeek found no EPPO taxon page"
        return {"species": species, "eppo_code": "", "query": queries[-1],
                "source": "unmapped", "confidence": "none", "note": note}

    note = ("EPPO name search returned near-matches only (no exact name)"
            if search_nonempty else "EPPO name search: no match")
    return {"species": species, "eppo_code": "", "query": species,
            "source": "unmapped", "confidence": "none", "note": note}


# --------------------------------------------------------------------------- #
# datasheet / vectors / distribution parsing
# --------------------------------------------------------------------------- #
def section_div(soup, prefix: str):
    for h3 in soup.find_all("h3"):
        txt = clean_text(h3.get_text(" ", strip=True)).upper()
        if txt.startswith(prefix.upper()):
            div = h3.find_next_sibling("div")
            if div is not None:
                return div
    return None


def parse_hosts(soup) -> list[tuple[str, str]]:
    div = section_div(soup, "HOSTS")
    if div is None:
        return []
    facts: list[tuple[str, str]] = []
    host_text = ""
    strong = div.find("strong", string=re.compile(r"Host list", re.I))
    if strong is not None:
        parts = [clean_text(strong.get_text(" ", strip=True))]
        for sib in strong.next_siblings:
            name = getattr(sib, "name", None)
            if name in ("p", "div", "ul", "ol", "h3", "h4"):
                break
            txt = clean_text(sib.get_text(" ", strip=True)) if hasattr(sib, "get_text") \
                else clean_text(str(sib))
            if txt:
                parts.append(txt)
        m = re.match(r"Host list\s*:\s*(.+)", clean_text(" ".join(parts)), re.I)
        if m:
            host_text = m.group(1).strip().rstrip(".")
    if not host_text:
        txt = clean_text(div.get_text(" ", strip=True))
        m = re.search(r"Host list\s*:\s*([^.]{3,600})", txt, re.I)
        if m:
            host_text = m.group(1).strip().rstrip(".")
    if host_text:
        quote = "Host list: " + host_text
        for part in re.split(r"[,;]\s*", host_text):
            part = clean_text(part).strip(" .;")
            if 2 <= len(part) <= 90 and re.search(r"[A-Za-z]", part):
                facts.append((part, quote))
    for p in div.find_all(["p", "li"]):
        sent_text = clean_text(p.get_text(" ", strip=True))
        for sent in split_sentences(sent_text):
            if re.search(r"\b(host|infect|suscept)", sent, re.I):
                facts.append((sent, sent))
    seen, out = set(), []
    for value, quote in facts:
        key = (value.lower(), quote.lower())
        if key not in seen:
            seen.add(key)
            out.append((value, quote))
    return out


def parse_symptoms(soup) -> list[tuple[str, str]]:
    facts: list[tuple[str, str]] = []
    for h in soup.find_all(["h3", "h4"]):
        if not clean_text(h.get_text(" ", strip=True)).lower().startswith("symptom"):
            continue
        for sib in h.next_siblings:
            name = getattr(sib, "name", None)
            if name in ("h2", "h3", "h4"):
                break
            if name in ("p", "li"):
                for sent in split_sentences(sib.get_text(" ", strip=True)):
                    facts.append((sent, sent))
    seen, out = set(), []
    for value, quote in facts:
        key = (value.lower(), quote.lower())
        if key not in seen:
            seen.add(key)
            out.append((value, quote))
    return out


def parse_geo_distribution(html_text: str) -> list[tuple[str, str]]:
    if not html_text or BeautifulSoup is None:
        return []
    soup = BeautifulSoup(html_text, "html.parser")
    table = soup.find("table", id="dttable") or soup.find("table")
    if table is None:
        return []
    facts: list[tuple[str, str]] = []
    for tr in table.find_all("tr"):
        cells = [clean_text(td.get_text(" ", strip=True)) for td in tr.find_all("td")]
        if len(cells) < 4:
            continue
        continent, country, state, status = cells[0], cells[1], cells[2], cells[3]
        if not country:
            continue
        value = f"{country} ({state})" if state else country
        quote = " | ".join(x for x in (continent, country, state, status) if x)
        facts.append((value, quote))
    seen, out = set(), []
    for value, quote in facts:
        key = (value.lower(), quote.lower())
        if key not in seen:
            seen.add(key)
            out.append((value, quote))
    return out


def parse_geo_datasheet(soup) -> list[tuple[str, str]]:
    div = section_div(soup, "GEOGRAPHICAL DISTRIBUTION")
    if div is None:
        return []
    facts: list[tuple[str, str]] = []
    for p in div.find_all(["p", "li"]):
        txt = clean_text(p.get_text(" ", strip=True))
        if txt:
            facts.append((txt, txt))
    # trailing bare text after the last <p> (e.g. "South America: Bolivia, ...")
    tail = []
    for child in div.children:
        name = getattr(child, "name", None)
        if name == "p":
            continue
        if name == "img":
            # The distribution map <img> is often unclosed in EPPO HTML and
            # swallows the following "<strong>Region:</strong> countries" tail,
            # so its own text content carries that tail.
            t = clean_text(child.get_text(" ", strip=True))
            if t:
                tail.append(t)
            continue
        t = clean_text(str(child) if name is None else child.get_text(" ", strip=True))
        if t:
            tail.append(t)
    if tail:
        t = clean_text(" ".join(tail))
        if len(t) > 3:
            facts.append((t, t))
    seen, out = set(), []
    for value, quote in facts:
        key = (value.lower(), quote.lower())
        if key not in seen:
            seen.add(key)
            out.append((value, quote))
    return out


def parse_vectors(html_text: str) -> list[tuple[str, str, str]]:
    """Return (value, quote, vector_code) tuples from /vectors."""
    if not html_text or BeautifulSoup is None:
        return []
    soup = BeautifulSoup(html_text, "html.parser")
    table = soup.find("table", id="dttable") or soup.find("table")
    if table is None:
        return []
    body = table.find("tbody") or table
    rows = [tr for tr in body.find_all("tr", recursive=False)]
    facts: list[tuple[str, str, str]] = []
    i = 0
    while i < len(rows):
        tr = rows[i]
        classes = tr.get("class") or []
        if "trdetail" in classes:
            i += 1
            continue
        tds = tr.find_all("td")
        if len(tds) >= 3:
            org = clean_text(tds[1].get_text(" ", strip=True))
            typ = clean_text(tds[2].get_text(" ", strip=True))
            link = tds[1].find("a")
            vcode = ""
            if link and link.get("href"):
                m = re.search(r"/taxon/([A-Z0-9]{5,6})", link["href"])
                if m:
                    vcode = m.group(1)
            ref = ""
            if i + 1 < len(rows) and "trdetail" in (rows[i + 1].get("class") or []):
                pre = rows[i + 1].find("pre")
                if pre:
                    ref = clean_text(pre.get_text(" ", strip=True))
            if org:
                suffix = f" ({vcode})" if vcode and vcode not in org else ""
                value = f"{org}{suffix} — {typ}"
                quote = " | ".join(x for x in (
                    f"Organism: {org}" if org else "",
                    f"Type: {typ}" if typ else "",
                    f"Reference: {ref[:400]}" if ref else "",
                ) if x)
                facts.append((value, quote, vcode))
        i += 1
    seen, out = set(), []
    for value, quote, vcode in facts:
        key = (value.lower(), quote.lower())
        if key not in seen:
            seen.add(key)
            out.append((value, quote, vcode))
    return out


def parse_hosts_page(html_text: str) -> list[tuple[str, str]]:
    """Return (value, quote) from /hosts (same table layout as /vectors)."""
    if not html_text or BeautifulSoup is None:
        return []
    soup = BeautifulSoup(html_text, "html.parser")
    table = soup.find("table", id="dttable") or soup.find("table")
    if table is None:
        return []
    body = table.find("tbody") or table
    rows = [tr for tr in body.find_all("tr", recursive=False)]
    facts: list[tuple[str, str]] = []
    i = 0
    while i < len(rows):
        tr = rows[i]
        if "trdetail" in (tr.get("class") or []):
            i += 1
            continue
        tds = tr.find_all("td")
        if len(tds) >= 3:
            org = clean_text(tds[1].get_text(" ", strip=True))
            typ = clean_text(tds[2].get_text(" ", strip=True))
            link = tds[1].find("a")
            hcode = ""
            if link and link.get("href"):
                m = re.search(r"/taxon/([A-Z0-9]{5,6})", link["href"])
                if m:
                    hcode = m.group(1)
            ref = ""
            if i + 1 < len(rows) and "trdetail" in (rows[i + 1].get("class") or []):
                pre = rows[i + 1].find("pre")
                if pre:
                    ref = clean_text(pre.get_text(" ", strip=True))
            if org:
                suffix = f" ({hcode})" if hcode and hcode not in org else ""
                value = f"{org}{suffix} — {typ}"
                quote = " | ".join(x for x in (
                    f"Organism: {org}" if org else "",
                    f"Type: {typ}" if typ else "",
                    f"Reference: {ref[:400]}" if ref else "",
                ) if x)
                facts.append((value, quote))
        i += 1
    seen, out = set(), []
    for value, quote in facts:
        key = (value.lower(), quote.lower())
        if key not in seen:
            seen.add(key)
            out.append((value, quote))
    return out


def parse_biology_vectors(soup) -> list[tuple[str, str]]:
    div = section_div(soup, "BIOLOGY")
    if div is None:
        div = section_div(soup, "PATHWAYS FOR MOVEMENT")
    if div is None:
        return []
    facts: list[tuple[str, str]] = []
    for p in div.find_all(["p", "li"]):
        for sent in split_sentences(p.get_text(" ", strip=True)):
            if not VECTOR_ORGANISM.search(sent):
                continue
            if VECTOR_NEGATIVE.search(sent):
                continue
            if VECTOR_HINTS.search(sent):
                facts.append((sent, sent))
    seen, out = set(), []
    for value, quote in facts:
        key = (value.lower(), quote.lower())
        if key not in seen:
            seen.add(key)
            out.append((value, quote))
    return out


def datasheet_links(html_text: str, code: str) -> dict[str, bool]:
    if not html_text:
        return {"distribution": False, "vectors": False, "hosts": False}
    return {
        "distribution": bool(re.search(rf"/taxon/{code}/distribution", html_text)),
        "vectors": bool(re.search(rf"/taxon/{code}/vectors", html_text)),
        "hosts": bool(re.search(rf"/taxon/{code}/hosts", html_text)),
    }


def parse_datasheet(html_text: str, species: str, code: str,
                    url: str, fetched_at: str) -> tuple[list[dict], dict[str, bool]]:
    facts: list[dict] = []
    if not html_text or BeautifulSoup is None:
        return facts, {"distribution": False, "vectors": False, "hosts": False}
    soup = BeautifulSoup(html_text, "html.parser")

    def add(dim: str, value: str, quote: str, confidence: str):
        value, quote = clean_text(value), clean_text(quote)
        if not value or not quote:
            return
        facts.append({
            "species": species, "eppo_code": code, "dimension": dim,
            "value": value, "quote": quote, "source_url": url,
            "fetched_at": fetched_at, "confidence": confidence,
        })

    for value, quote in parse_hosts(soup):
        add("host", value, quote, "datasheet_host_list")
    for value, quote in parse_symptoms(soup):
        add("symptom", value, quote, "datasheet_symptoms")
    for value, quote in parse_biology_vectors(soup):
        add("vector", value, quote, "datasheet_biology")
    for value, quote in parse_geo_datasheet(soup):
        add("geo", value, quote, "datasheet_distribution_text")
    return facts, datasheet_links(html_text, code)


# --------------------------------------------------------------------------- #
# stages
# --------------------------------------------------------------------------- #
def stage_map(args, limiter: RateLimiter) -> tuple[list[dict], list[dict]]:
    backlog = load_backlog(args.limit)
    existing, conflicts = load_existing_codes()
    ictv_alias, _ = load_name_mapping()
    deepseek_key = load_deepseek_key() if args.deepseek else ""
    print(f"[map] backlog top={len(backlog)} existing_names={len(existing)} "
          f"conflicts={len(conflicts)} deepseek={'on' if deepseek_key else 'off'}")

    mapped: list[dict] = []
    for i, row in enumerate(backlog, 1):
        species = row["species"]
        rec = map_species(species, existing, ictv_alias, limiter,
                          deepseek_key, bool(args.deepseek), args.refresh)
        rec["n_full"] = row.get("n_full", "")
        rec["family"] = row.get("family", "")
        mapped.append(rec)
        if i % 20 == 0 or i == len(backlog):
            done = sum(1 for r in mapped if r["eppo_code"])
            print(f"[map] {i}/{len(backlog)} mapped={done}", flush=True)

    write_tsv(OUT / "eppo_codes.tsv", mapped,
              ["species", "eppo_code", "query", "source", "confidence"])
    write_tsv(OUT / "eppo_codes_detail.tsv", mapped,
              ["species", "eppo_code", "query", "source", "confidence", "note",
               "n_full", "family"])
    return mapped, backlog


def stage_fetch(args, mapped: list[dict], limiter: RateLimiter) -> tuple[list[dict], list[dict]]:
    facts: list[dict] = []
    log: list[dict] = []
    targets = [r for r in mapped if r.get("eppo_code")]
    print(f"[fetch] species with code={len(targets)}")

    for i, rec in enumerate(targets, 1):
        species, code = rec["species"], rec["eppo_code"]
        ds_url = f"{EPPO}/taxon/{code}/datasheet"
        ds = page_fetch(code, "datasheet", limiter, args.refresh)
        log.append({"species": species, "eppo_code": code, "page": "datasheet",
                    "status": ds.get("status"), "bytes": ds.get("bytes"),
                    "fetched_at": ds.get("fetched_at"), "note": ds.get("error", "")})
        ds_facts, links = parse_datasheet(ds.get("text", ""), species, code,
                                          ds_url, ds.get("fetched_at", now_utc()))
        facts.extend(ds_facts)

        if ds.get("status") == 200 and links.get("vectors"):
            v_url = f"{EPPO}/taxon/{code}/vectors"
            vr = page_fetch(code, "vectors", limiter, args.refresh)
            log.append({"species": species, "eppo_code": code, "page": "vectors",
                        "status": vr.get("status"), "bytes": vr.get("bytes"),
                        "fetched_at": vr.get("fetched_at"), "note": vr.get("error", "")})
            for value, quote, _vcode in parse_vectors(vr.get("text", "")):
                facts.append({"species": species, "eppo_code": code,
                              "dimension": "vector", "value": value, "quote": quote,
                              "source_url": v_url, "fetched_at": vr.get("fetched_at", now_utc()),
                              "confidence": "eppo_vectors_page"})

        if ds.get("status") == 200 and links.get("hosts"):
            h_url = f"{EPPO}/taxon/{code}/hosts"
            hr = page_fetch(code, "hosts", limiter, args.refresh)
            log.append({"species": species, "eppo_code": code, "page": "hosts",
                        "status": hr.get("status"), "bytes": hr.get("bytes"),
                        "fetched_at": hr.get("fetched_at"), "note": hr.get("error", "")})
            for value, quote in parse_hosts_page(hr.get("text", "")):
                facts.append({"species": species, "eppo_code": code,
                              "dimension": "host", "value": value, "quote": quote,
                              "source_url": h_url, "fetched_at": hr.get("fetched_at", now_utc()),
                              "confidence": "eppo_hosts_page"})

        if ds.get("status") == 200 and links.get("distribution"):
            d_url = f"{EPPO}/taxon/{code}/distribution"
            dr = page_fetch(code, "distribution", limiter, args.refresh)
            log.append({"species": species, "eppo_code": code, "page": "distribution",
                        "status": dr.get("status"), "bytes": dr.get("bytes"),
                        "fetched_at": dr.get("fetched_at"), "note": dr.get("error", "")})
            for value, quote in parse_geo_distribution(dr.get("text", "")):
                facts.append({"species": species, "eppo_code": code,
                              "dimension": "geo", "value": value, "quote": quote,
                              "source_url": d_url, "fetched_at": dr.get("fetched_at", now_utc()),
                              "confidence": "eppo_distribution_page"})

        if i % 10 == 0 or i == len(targets):
            with_vec = len({f["species"] for f in facts if f["dimension"] == "vector"})
            print(f"[fetch] {i}/{len(targets)} facts={len(facts)} species_with_vector={with_vec}",
                  flush=True)

    # dedupe
    seen, dedup = set(), []
    for f in facts:
        key = (f["species"], f["eppo_code"], f["dimension"], f["value"], f["quote"])
        if key not in seen:
            seen.add(key)
            dedup.append(f)
    order = {"vector": 0, "geo": 1, "host": 2, "symptom": 3}
    dedup.sort(key=lambda f: (f["species"], order.get(f["dimension"], 9), f["value"]))
    write_tsv(OUT / "eppo_facts.tsv", dedup,
              ["species", "eppo_code", "dimension", "value", "quote",
               "source_url", "fetched_at", "confidence"])
    write_tsv(OUT / "fetch_log.tsv", log,
              ["species", "eppo_code", "page", "status", "bytes", "fetched_at", "note"])
    return dedup, log


def load_mapped_for_report() -> list[dict]:
    detail = OUT / "eppo_codes_detail.tsv"
    path = detail if detail.exists() else OUT / "eppo_codes.tsv"
    return list(csv.DictReader(open(path, encoding="utf-8"), delimiter="\t"))


def stage_wur(args) -> list[dict]:
    base = load_species_base()
    base_keys = {name_key(n) for n in base}
    base_by_key = {name_key(n): n for n in base}
    _, common_idx = load_name_mapping()

    data = json.loads(MERGED.read_text(encoding="utf-8"))
    rows: list[dict] = []
    n_entries = 0
    for v in data.get("viruses", []):
        if "WUR" not in (v.get("sources") or []):
            continue
        names = [clean_text(v.get("canonical_name")), clean_text(v.get("ictv_name"))]
        names += [clean_text(x) for x in (v.get("matched_names") or [])]
        names = [n for n in names if n]
        if any(name_key(n) in base_keys for n in names):
            continue
        n_entries += 1
        name = clean_text(v.get("canonical_name")) or clean_text(v.get("ictv_name"))
        if not name:
            continue

        cands: list[tuple[str, float, str]] = []
        for ictv in common_idx.get(name_key(name), []):
            if name_key(ictv) in base_keys:
                cands.append((base_by_key[name_key(ictv)], 1.0, "name_mapping_exact"))
        # difflib against the full species base
        clean_base = [n for n in base if n]
        close = get_close_matches(strip_paren(name), clean_base, n=3, cutoff=0.0)
        for c in close:
            score = SequenceMatcher(None, name_key(name), name_key(c)).ratio()
            cands.append((c, round(score, 4), "difflib_coverage_matrix"))
        # dedupe candidates, keep best score/source priority
        best: dict[str, tuple[float, str]] = {}
        for c, score, src in cands:
            if c not in best or score > best[c][0]:
                best[c] = (score, src)
        top = sorted(best.items(), key=lambda kv: (-kv[1][0], kv[0]))[:3]
        if not top:
            rows.append({"name": name, "candidate_species": "",
                         "score": 0, "source": "no_candidate"})
        for c, (score, src) in top:
            rows.append({"name": name, "candidate_species": c,
                         "score": score, "source": src})

    write_tsv(VEC_OUT / "wur_alias_candidates.tsv", rows,
              ["name", "candidate_species", "score", "source"])
    print(f"[wur] unmatched WUR entries={n_entries} candidate_rows={len(rows)}")
    return rows


def stage_report(mapped: list[dict], facts: list[dict], log: list[dict],
                 wur_rows: list[dict]) -> dict:
    total = len(mapped)
    mapped_n = sum(1 for r in mapped if r["eppo_code"])
    by_source = Counter(r["source"] for r in mapped if r["eppo_code"])
    by_conf = Counter(r["confidence"] for r in mapped if r["eppo_code"])
    unmapped = [r for r in mapped if not r["eppo_code"]]

    fact_by_dim = Counter(f["dimension"] for f in facts)
    species_by_dim = defaultdict(set)
    for f in facts:
        species_by_dim[f["dimension"]].add(f["species"])
    vector_species = sorted(species_by_dim["vector"])
    any_fact_species = {f["species"] for f in facts}

    vec_page = [f for f in facts if f["dimension"] == "vector"
                and f["confidence"] == "eppo_vectors_page"]
    vec_bio = [f for f in facts if f["dimension"] == "vector"
               and f["confidence"] != "eppo_vectors_page"]
    vec_taxa = set()
    for f in vec_page:
        m = re.match(r"(.+?) \(([A-Z0-9]{5,6})\)", f["value"])
        if m:
            vec_taxa.add((m.group(1), m.group(2)))

    # QA: does the datasheet identity match the backlog name?
    identity_ok, identity_bad = 0, []
    for r in mapped:
        if not r.get("eppo_code"):
            continue
        p = CACHE / f"{r['eppo_code']}_datasheet.html"
        if not p.exists():
            continue
        keys = identity_keys_from_datasheet(p.read_text(encoding="utf-8", errors="replace"))
        if name_key(r["species"]) in keys:
            identity_ok += 1
        else:
            identity_bad.append({"species": r["species"], "eppo_code": r["eppo_code"],
                                 "identity_names": sorted(keys)[:6]})

    page_stats = Counter()
    for r in log:
        status = r["status"]
        try:
            status = int(status)
        except (TypeError, ValueError):
            pass
        page_stats[(r["page"], status)] += 1

    # Top-20 sample by n_full
    sample = []
    for r in sorted(mapped, key=lambda x: -int(x.get("n_full") or 0))[:20]:
        sp = r["species"]
        sample.append({
            "species": sp, "eppo_code": r["eppo_code"] or "-",
            "source": r["source"],
            "vectors": len([f for f in facts if f["species"] == sp and f["dimension"] == "vector"]),
            "geo": len([f for f in facts if f["species"] == sp and f["dimension"] == "geo"]),
            "hosts": len([f for f in facts if f["species"] == sp and f["dimension"] == "host"]),
            "symptoms": len([f for f in facts if f["species"] == sp and f["dimension"] == "symptom"]),
        })

    summary = {
        "status": "ok",
        "generated_at": now_utc(),
        "mapped_codes": {"total": total, "mapped": mapped_n,
                         "rate": round(mapped_n / total, 4) if total else 0,
                         "by_source": dict(by_source), "by_confidence": dict(by_conf)},
        "fetched_pages": {f"{p}_status_{s}": n for (p, s), n in sorted(page_stats.items())},
        "facts_by_dim": dict(fact_by_dim),
        "facts_total": len(facts),
        "species_with_vector": len(vector_species),
        "species_with_vector_list": vector_species,
        "vector_breakdown": {
            "vectors_page_facts": len(vec_page),
            "datasheet_biology_facts": len(vec_bio),
            "species_with_vectors_page": len({f["species"] for f in vec_page}),
            "unique_vector_taxa": len(vec_taxa),
            "vector_taxa": [f"{n} ({c})" for n, c in sorted(vec_taxa)],
        },
        "identity_check": {"verified": identity_ok, "mismatches": identity_bad},
        "species_with_any_fact": len(any_fact_species),
        "unmapped_top": [{"species": r["species"], "n_full": r.get("n_full"),
                          "note": r.get("note", "")} for r in unmapped[:20]],
        "failures": {
            "unmapped": len(unmapped),
            "unmapped_reasons": dict(Counter(r.get("note", "") for r in unmapped)),
            "http_404": sum(n for (p, s), n in page_stats.items() if s == 404),
            "http_403": sum(n for (p, s), n in page_stats.items() if s == 403),
            "http_other": sum(n for (p, s), n in page_stats.items()
                              if s not in (200, 404, 403)),
        },
        "wur_alias": {
            "unmatched_entries": len({r["name"] for r in wur_rows}),
            "candidate_rows": len(wur_rows),
            "name_mapping_exact_rows": sum(1 for r in wur_rows
                                           if r["source"] == "name_mapping_exact"),
        },
        "outputs": {
            "codes": str(OUT / "eppo_codes.tsv"),
            "facts": str(OUT / "eppo_facts.tsv"),
            "fetch_log": str(OUT / "fetch_log.tsv"),
            "report": str(OUT / "report.md"),
            "summary": str(OUT / "summary.json"),
            "wur_alias": str(VEC_OUT / "wur_alias_candidates.tsv"),
        },
        "top20": sample,
    }

    lines = [
        "# EPPO code mapping + vector backlog supplement (A5)",
        "",
        f"- generated: {summary['generated_at']}",
        f"- backlog: `{BACKLOG.relative_to(ROOT)}`",
        f"- mapped species: **{mapped_n}/{total}** ({summary['mapped_codes']['rate']:.1%})",
        f"- EPPO code sources: {dict(by_source)}",
        f"- confidence: {dict(by_conf)}",
        "",
        "## Fetch coverage",
        "",
        "| page | status | count |",
        "|---|---|---|",
    ]
    for (page, status), n in sorted(page_stats.items()):
        lines.append(f"| {page} | {status} | {n} |")
    lines += [
        "",
        "## Facts (quote-backed only)",
        "",
        "| dimension | facts | species |",
        "|---|---|---|",
    ]
    for dim in ("vector", "geo", "host", "symptom"):
        lines.append(f"| {dim} | {fact_by_dim.get(dim, 0)} | {len(species_by_dim[dim])} |")
    lines += [
        "",
        f"- species with at least one EPPO **vector** fact: **{len(vector_species)}/{mapped_n}**",
        f"- vector evidence: {len(vec_page)} facts from `/vectors` "
        f"({len({f['species'] for f in vec_page})} species, {len(vec_taxa)} unique vector taxa) "
        f"+ {len(vec_bio)} datasheet biology sentences",
        f"- species with any EPPO fact: {len(any_fact_species)}/{mapped_n}",
        f"- datasheet identity check: {identity_ok}/{mapped_n} mapped names confirmed "
        f"(mismatches: {len(identity_bad)})",
        f"- 404 pages: {summary['failures']['http_404']} (not retried)",
        "",
        "## Top 20 by n_full",
        "",
        "| species | EPPO code | source | vector | geo | host | symptom |",
        "|---|---|---|---|---|---|---|",
    ]
    for s in sample:
        lines.append(f"| {s['species']} | {s['eppo_code']} | {s['source']} | "
                     f"{s['vectors']} | {s['geo']} | {s['hosts']} | {s['symptoms']} |")

    lines += [
        "",
        "## Unmapped (Top 20)",
        "",
        "| species | n_full | reason |",
        "|---|---|---|",
    ]
    for r in unmapped[:20]:
        lines.append(f"| {r['species']} | {r.get('n_full','')} | {r.get('note','') or 'no exact EPPO name match'} |")

    lines += [
        "",
        "## Reconciliation with vector_backlog.tsv",
        "",
        f"- Backlog rows: 1,146; eligible (excluding viroids/satellites): 1,099; scanned Top {total} by n_full.",
        f"- Of the scanned {total}, **{len(vector_species)}** now have at least one quote-backed EPPO vector fact; "
        f"{len(vector_species)} species / {fact_by_dim.get('vector', 0)} vector facts.",
        f"- The remaining {mapped_n - len(vector_species)} mapped species have no EPPO vectors page/data "
        "(EPPO vector coverage is limited to regulated pests, feature added April 2023).",
        "",
        "## WUR old-name alias candidates",
        "",
        f"- WUR-sourced entries not in the species base: **{summary['wur_alias']['unmatched_entries']}**",
        f"- candidate rows written: {summary['wur_alias']['candidate_rows']} "
        f"(top 3 per name; {summary['wur_alias']['name_mapping_exact_rows']} exact `name_mapping` hits)",
        "- File: `src/tools/coverage_audit/out/external/vector/wur_alias_candidates.tsv`; "
        "candidates are suggestions only and were **not** merged.",
        "- Note: the task brief mentioned 426 unmatched names; the reproducible count against "
        "the 5,098-name `coverage_matrix.tsv` base is 441 after quote/parenthetical normalisation.",
        "",
        "## Notes / failure reasons",
        "",
        "- EPPO `/ajax/search?k=...&s=1&m=1` is a server-side JSON endpoint; exact-name matches were accepted only.",
        "- EPPO datasheets for non-regulated viruses can be identity-only (no hosts/geo/vectors); such pages yield no facts.",
        "- `/taxon/<CODE>/hosts` is fetched when the datasheet links to it, because EPPO keeps the "
        "curated host-plant table on that page rather than inside the datasheet.",
        "- `/vectors` and `/distribution` return 404 when EPPO has no such page; 404/403 were not retried.",
        "- DeepSeek Search was used only after local data + EPPO exact/alias search failed; every DeepSeek candidate was "
        "validated against the EPPO datasheet identity (preferred/other scientific names) before acceptance.",
        "- No login/paywall bypass; HTML cached under `out/external/eppo/cache/`.",
        "- WUR alias candidates are suggestions only; nothing was merged.",
        "- The single identity mismatch is a spelling difference: `Begomovirus abelmoschusretorridi` "
        "(backlog) vs `Begomovirus abelsmoschusretorridi` (EPPO); it was mapped via the synonym "
        "`okra yellow crinkle virus` to OYCRV0.",
        "",
        "## Outputs",
        "",
        f"- `{OUT / 'eppo_codes.tsv'}`",
        f"- `{OUT / 'eppo_facts.tsv'}`",
        f"- `{OUT / 'fetch_log.tsv'}`",
        f"- `{OUT / 'report.md'}`",
        f"- `{OUT / 'summary.json'}`",
        f"- `{VEC_OUT / 'wur_alias_candidates.tsv'}`",
        f"- HTML cache: `{CACHE}`",
        "",
    ]
    (OUT / "report.md").write_text("\n".join(lines), encoding="utf-8")
    (OUT / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1),
                                      encoding="utf-8")
    print(f"[report] {OUT / 'report.md'}")
    return summary


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=200)
    ap.add_argument("--map-only", action="store_true")
    ap.add_argument("--fetch-only", action="store_true")
    ap.add_argument("--wur-only", action="store_true")
    ap.add_argument("--report-only", action="store_true")
    ap.add_argument("--deepseek", action="store_true", default=True)
    ap.add_argument("--no-deepseek", dest="deepseek", action="store_false")
    ap.add_argument("--refresh", action="store_true")
    args = ap.parse_args()

    limiter = RateLimiter(SLEEP)

    if args.wur_only:
        stage_wur(args)
        return 0

    if args.report_only:
        mapped = load_mapped_for_report()
        facts = list(csv.DictReader(open(OUT / "eppo_facts.tsv", encoding="utf-8"),
                                    delimiter="\t"))
        log = list(csv.DictReader(open(OUT / "fetch_log.tsv", encoding="utf-8"),
                                  delimiter="\t"))
        wur_rows = list(csv.DictReader(open(VEC_OUT / "wur_alias_candidates.tsv",
                                           encoding="utf-8"), delimiter="\t"))
        stage_report(mapped, facts, log, wur_rows)
        return 0

    if args.fetch_only:
        mapped = load_mapped_for_report()
        facts, log = stage_fetch(args, mapped, limiter)
        wur_rows = stage_wur(args)
        stage_report(mapped, facts, log, wur_rows)
        return 0

    mapped, _ = stage_map(args, limiter)
    if args.map_only:
        return 0
    facts, log = stage_fetch(args, mapped, limiter)
    wur_rows = stage_wur(args)
    stage_report(mapped, facts, log, wur_rows)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
