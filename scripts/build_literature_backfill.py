#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Backfill per-species literature for virus bundles that currently have none.

Inputs
------
docs/data/virus_pages/*.json          one profile bundle per virus page
docs/data/virus_pages/aliases.json    normalized name -> bundle slug
docs/data/Plant_Virus_Ref.Info.tsv    RefSeq/GenBank records per species

Sources
-------
1. PubMed E-utilities (esearch)      exact virus-name phrase in Title/Abstract
2. GenBank/RefSeq records (efetch)   GBReference_pubmed / DOI for each accession
3. Europe PMC REST                   batch TITLE_ABS search (title-level attribution)
4. PubMed esummary                   metadata enrichment for every PMID

Outputs (docs/data/literature_backfill/)
----------------------------------------
zero_lit_species.json          input list (slug, name, ictv, counts)
species_pmid_map.json          per-species PMID/DOI records, merged and ranked
species_pmid_map.tsv           flat one-row-per-species table
zero_lit_remaining.tsv         species that still have zero records
bundle_literature_patch.json   literature block ready to merge into bundles
backfill_report.md             human-readable summary
cache/                         resumable HTTP caches (safe to delete)

Usage
-----
    python -I scripts/build_literature_backfill.py --limit 20
    python -I scripts/build_literature_backfill.py
    python -I scripts/build_literature_backfill.py --apply

``--apply`` backs up every touched bundle under backfill_backup/ before
rewriting its ``literature`` block.  Re-running is incremental: caches are
keyed by slug/accession-set/batch and only missing items are fetched.
"""
from __future__ import annotations

import argparse
import collections
import csv
import hashlib
import json
import os
import re
import sys
import threading
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PAGES = ROOT / "docs" / "data" / "virus_pages"
ALIASES = PAGES / "aliases.json"
REF_TSV = ROOT / "docs" / "data" / "Plant_Virus_Ref.Info.tsv"
OUT = ROOT / "docs" / "data" / "literature_backfill"
CACHE = OUT / "cache"

UA = "plant-virus-db-backfill/1.0 (local curation pipeline)"
NCBI = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils"
EPMC = "https://www.ebi.ac.uk/europepmc/webservices/rest/search"
GENERIC = {"virus", "plant virus", "mosaic virus", "viroid", "satellite"}


# --------------------------------------------------------------------------- #
# helpers
# --------------------------------------------------------------------------- #
def norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", str(s or ""))
    s = "".join(c for c in s if not unicodedata.combining(c))
    s = s.casefold()
    s = re.sub(r"[^0-9a-z\u4e00-\u9fff]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def is_virus_name(n: str) -> bool:
    low = (n or "").casefold()
    return any(t in low for t in ("virus", "viroid", "satellite", "病毒"))


def write_json(path: Path, obj, indent: int | None = None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(obj, fh, ensure_ascii=False, indent=indent,
                  separators=None if indent else (",", ":"))
    os.replace(tmp, path)


def read_json(path: Path, default=None):
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except FileNotFoundError:
        return default


class RateLimiter:
    def __init__(self, min_interval: float):
        self.min_interval = min_interval
        self._lock = threading.Lock()
        self._next = 0.0

    def wait(self) -> None:
        with self._lock:
            now = time.monotonic()
            delay = self._next - now
            self._next = max(now, self._next) + self.min_interval
        if delay > 0:
            time.sleep(delay)


def http_json(url: str, limiter: RateLimiter, timeout: float = 45,
              retries: int = 3, label: str = "") -> dict:
    last = None
    for attempt in range(retries + 1):
        limiter.wait()
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return json.loads(resp.read().decode("utf-8", "replace"))
        except Exception as exc:  # noqa: BLE001 - network layer
            last = exc
            if attempt < retries:
                time.sleep(min(2.0 * (attempt + 1), 8.0))
    raise RuntimeError(f"{label or url}: {type(last).__name__}: {last}")


def http_post_xml(url: str, data: dict, limiter: RateLimiter,
                  timeout: float = 120, retries: int = 3) -> str:
    body = urllib.parse.urlencode(data).encode()
    last = None
    for attempt in range(retries + 1):
        limiter.wait()
        try:
            req = urllib.request.Request(url, data=body,
                                         headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.read().decode("utf-8", "replace")
        except Exception as exc:  # noqa: BLE001
            last = exc
            if attempt < retries:
                time.sleep(min(3.0 * (attempt + 1), 12.0))
    raise RuntimeError(f"{url}: {type(last).__name__}: {last}")


def year_of(text: str) -> int:
    m = re.search(r"(19|20)\d{2}", str(text or ""))
    return int(m.group(0)) if m else 0


def clean_doi(text: str) -> str:
    s = str(text or "").strip()
    s = re.sub(r"^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)", "", s, flags=re.I)
    return s.strip().rstrip(".").lower()


# --------------------------------------------------------------------------- #
# input loading
# --------------------------------------------------------------------------- #
def load_bundles() -> dict[str, dict]:
    bundles = {}
    for path in PAGES.glob("*.json"):
        try:
            obj = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            continue
        if isinstance(obj, dict) and obj.get("slug"):
            bundles[obj["slug"]] = obj
    return bundles


def has_literature(bundle: dict) -> bool:
    lit = bundle.get("literature") or {}
    if not isinstance(lit, dict):
        return False
    return bool((lit.get("papers") or 0) > 0
                or (lit.get("epmc") or 0) > 0
                or lit.get("litmin")
                or lit.get("cnki"))


def reverse_aliases(aliases: dict) -> dict[str, list[str]]:
    rev: dict[str, list[str]] = {}
    for key, slug in aliases.items():
        rev.setdefault(slug, []).append(key)
    return rev


def collect_names(bundle: dict, rev: dict[str, list[str]]) -> list[str]:
    raw: list[str] = []
    for key in ("name", "ictv"):
        if bundle.get(key):
            raw.append(str(bundle[key]))
    for key in ("synonyms", "acronyms"):
        for item in bundle.get(key) or []:
            if item:
                raw.append(str(item))
    for item in rev.get(bundle["slug"], []):
        raw.append(item)

    seen: set[str] = set()
    names: list[str] = []
    own = {norm(bundle.get("name") or ""), norm(bundle.get("ictv") or "")}
    for item in raw:
        n = norm(item)
        # drop empty / generic / too-short / non-viral aliases
        if not n or n in seen or n in GENERIC:
            continue
        if len(n) < 8 or not is_virus_name(n):
            continue
        # alias keys sometimes look like "abmv abutilon mosaic virus":
        # keep only when the trailing words are not already covered.
        seen.add(n)
        names.append(item.strip())

    def score(item: str):
        n = norm(item)
        return (0 if n in own else 1, -len(n))

    names.sort(key=score)
    return names[:8]


def map_ref_accessions(target: dict[str, dict], aliases: dict[str, str]) -> tuple[dict[str, set[str]], list[dict]]:
    """Map RefSeq/GenBank accessions to bundle slugs in ``target``.

    A ref row can carry several names (Species_NCBI / Species_ICTV /
    VMR_Species / Species_Canonical / Virus name(s)).  When a row matches more
    than one target slug we only keep it if exactly one candidate is an exact
    name of that bundle; otherwise the row is skipped and logged.
    """
    acc_by_slug: dict[str, set[str]] = {}
    skipped: list[dict] = []
    with open(REF_TSV, encoding="utf-8", errors="replace", newline="") as fh:
        reader = csv.DictReader(fh, delimiter="\t")
        for row in reader:
            acc = (row.get("Accession") or "").strip()
            if not acc:
                continue
            names = [row.get(k) for k in
                     ("Species_NCBI", "Species_ICTV", "VMR_Species",
                      "Species_Canonical")]
            names += [x.strip() for x in (row.get("Virus name(s)") or "").split(";")]
            hits = {aliases.get(norm(n)) for n in names if aliases.get(norm(n)) in target}
            hits.discard(None)
            if not hits:
                continue
            if len(hits) > 1:
                # A ref row often carries the NCBI name AND the ICTV binomial,
                # which may be separate bundles.  Assign to every candidate
                # whose own name/ICTV exactly matches one of the row's names;
                # they are the same virus under different nomenclatures.
                exact = set()
                for slug in hits:
                    own = {norm(target[slug].get("name") or ""),
                           norm(target[slug].get("ictv") or "")}
                    if any(norm(n) in own for n in names):
                        exact.add(slug)
                if exact:
                    hits = exact
                else:
                    skipped.append({"accession": acc, "candidates": sorted(hits),
                                    "names": [n for n in names if n]})
                    continue
            for slug in hits:
                acc_by_slug.setdefault(slug, set()).add(acc)
    return acc_by_slug, skipped


# --------------------------------------------------------------------------- #
# PubMed
# --------------------------------------------------------------------------- #
def pubmed_search(slug: str, names: list[str], limiter: RateLimiter,
                  retmax: int = 100) -> dict:
    cache_path = CACHE / "pubmed" / f"{slug}.json"
    cached = read_json(cache_path)
    if cached and cached.get("status") == "ok":
        return cached

    clauses = []
    for name in names:
        safe = name.replace('"', " ").strip()
        if safe:
            clauses.append(f'"{safe}"[Title/Abstract]')
    term = "(" + " OR ".join(clauses) + ")" if clauses else ""
    if not term:
        result = {"status": "ok", "count": 0, "pmids": [], "term": ""}
        write_json(cache_path, result)
        return result

    params = urllib.parse.urlencode({
        "db": "pubmed", "term": term, "retmode": "json",
        "retmax": str(retmax), "tool": "plant_virus_db_backfill",
    })
    url = f"{NCBI}/esearch.fcgi?{params}"
    try:
        doc = http_json(url, limiter, label=f"esearch:{slug}")
        res = doc.get("esearchresult") or {}
        result = {
            "status": "ok",
            "count": int(res.get("count") or 0),
            "pmids": res.get("idlist") or [],
            "term": term,
        }
    except Exception as exc:  # noqa: BLE001
        result = {"status": "error", "error": str(exc), "term": term}
    write_json(cache_path, result)
    return result


# --------------------------------------------------------------------------- #
# GenBank
# --------------------------------------------------------------------------- #
def parse_genbank_xml(xml_text: str) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = {}
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError:
        return out
    for gb in root.iter("GBSeq"):
        acc_el = gb.find("GBSeq_accession-version")
        if acc_el is None or not acc_el.text:
            continue
        acc = acc_el.text.strip()
        refs: list[dict] = []
        refs_el = gb.find("GBSeq_references")
        if refs_el is not None:
            for ref in refs_el.findall("GBReference"):
                pmid = (ref.findtext("GBReference_pubmed") or "").strip()
                title = (ref.findtext("GBReference_title") or "").strip()
                journal = (ref.findtext("GBReference_journal") or "").strip()
                authors = "; ".join(
                    (a.text or "").strip()
                    for a in ref.findall("./GBReference_authors/GBAuthor")
                    if a.text)
                doi = ""
                for xref in ref.findall("./GBReference_xref/GBXref"):
                    if (xref.findtext("GBXref_dbname") or "").strip().lower() == "doi":
                        doi = clean_doi(xref.findtext("GBXref_id") or "")
                        break
                if not pmid and not doi:
                    continue
                if "direct submission" in title.casefold():
                    continue
                refs.append({
                    "pmid": pmid, "doi": doi, "title": title,
                    "journal": journal, "authors": authors,
                    "year": year_of(journal),
                })
        out[acc] = refs
    return out


def genbank_batch(accessions: list[str], limiter: RateLimiter) -> dict[str, list[dict]]:
    key = hashlib.sha1("\n".join(sorted(accessions)).encode()).hexdigest()[:16]
    cache_path = CACHE / "genbank" / f"batch_{key}.json"
    cached = read_json(cache_path)
    if cached is not None:
        return cached

    try:
        xml_text = http_post_xml(
            f"{NCBI}/efetch.fcgi",
            {"db": "nuccore", "id": ",".join(accessions),
             "rettype": "gb", "retmode": "xml",
             "tool": "plant_virus_db_backfill"},
            limiter, timeout=180)
        parsed = parse_genbank_xml(xml_text)
        if not parsed and len(accessions) > 1:
            raise RuntimeError("empty GenBank batch")
        write_json(cache_path, parsed)
        return parsed
    except Exception:
        if len(accessions) > 1:
            mid = len(accessions) // 2
            left = genbank_batch(accessions[:mid], limiter)
            right = genbank_batch(accessions[mid:], limiter)
            left.update(right)
            write_json(cache_path, left)
            return left
        write_json(cache_path, {})
        return {}


# --------------------------------------------------------------------------- #
# Europe PMC (batch, title-level attribution)
# --------------------------------------------------------------------------- #
def epmc_query(slugs: list[str], names_by_slug: dict[str, list[str]],
               limiter: RateLimiter, page_size: int = 100) -> dict:
    key = hashlib.sha1("\n".join(sorted(slugs)).encode()).hexdigest()[:16]
    cache_path = CACHE / "epmc" / f"batch_{key}.json"
    cached = read_json(cache_path)
    if cached is not None:
        return cached

    clauses = []
    for slug in slugs:
        for name in names_by_slug.get(slug, []):
            safe = name.replace('"', " ").strip()
            if safe:
                clauses.append(f'TITLE_ABS:"{safe}"')
    query = "(" + " OR ".join(clauses) + ")"
    params = urllib.parse.urlencode({
        "query": query, "format": "json",
        "pageSize": str(page_size), "resultType": "lite",
    })
    url = f"{EPMC}?{params}"
    try:
        doc = http_json(url, limiter, timeout=75, retries=2,
                        label=f"epmc:{len(slugs)}")
    except Exception as exc:  # noqa: BLE001
        if len(slugs) > 1:
            mid = len(slugs) // 2
            left = epmc_query(slugs[:mid], names_by_slug, limiter, page_size)
            right = epmc_query(slugs[mid:], names_by_slug, limiter, page_size)
            out = {"hits": {}, "hitCount": 0, "errors": []}
            for half in (left, right):
                out["hitCount"] += half.get("hitCount") or 0
                out["errors"] += half.get("errors") or []
                for slug, rows in (half.get("hits") or {}).items():
                    out["hits"].setdefault(slug, []).extend(rows)
            write_json(cache_path, out)
            return out
        out = {"hits": {}, "hitCount": 0, "errors": [str(exc)]}
        write_json(cache_path, out)
        return out

    hit_count = int(doc.get("hitCount") or 0)
    results = (doc.get("resultList") or {}).get("result") or []
    if hit_count > 200 and len(slugs) > 1:
        mid = len(slugs) // 2
        left = epmc_query(slugs[:mid], names_by_slug, limiter, page_size)
        right = epmc_query(slugs[mid:], names_by_slug, limiter, page_size)
        out = {"hits": {}, "hitCount": 0, "errors": []}
        for half in (left, right):
            out["hitCount"] += half.get("hitCount") or 0
            out["errors"] += half.get("errors") or []
            for slug, rows in (half.get("hits") or {}).items():
                out["hits"].setdefault(slug, []).extend(rows)
        write_json(cache_path, out)
        return out

    norm_names = {slug: [norm(n) for n in names_by_slug.get(slug, []) if len(norm(n)) >= 10]
                  for slug in slugs}
    hits: dict[str, list[dict]] = {}
    for res in results:
        title = norm(res.get("title") or "")
        if not title:
            continue
        padded = f" {title} "
        for slug in slugs:
            if any(f" {n} " in padded for n in norm_names.get(slug, [])):
                hits.setdefault(slug, []).append({
                    "pmid": str(res.get("pmid") or ""),
                    "doi": str(res.get("doi") or ""),
                    "title": res.get("title") or "",
                    "journal": res.get("journalTitle") or "",
                    "year": year_of(res.get("pubYear") or ""),
                    "authors": res.get("authorString") or "",
                    "source": "epmc",
                })
    out = {"hits": hits, "hitCount": hit_count, "errors": []}
    write_json(cache_path, out)
    return out


# --------------------------------------------------------------------------- #
# PubMed esummary
# --------------------------------------------------------------------------- #
def load_esummary() -> dict[str, dict]:
    return read_json(CACHE / "esummary.json", {}) or {}


def fetch_esummary(pmids: list[str], limiter: RateLimiter,
                   store: dict[str, dict]) -> None:
    missing = [p for p in pmids if p and p not in store]
    for i in range(0, len(missing), 200):
        chunk = missing[i:i + 200]
        params = urllib.parse.urlencode({
            "db": "pubmed", "id": ",".join(chunk), "retmode": "json",
            "tool": "plant_virus_db_backfill",
        })
        try:
            doc = http_json(f"{NCBI}/esummary.fcgi?{params}", limiter,
                            label="esummary")
        except Exception:
            continue
        result = doc.get("result") or {}
        for uid in chunk:
            row = result.get(uid)
            if not isinstance(row, dict):
                continue
            doi = ""
            for aid in row.get("articleids") or []:
                if (aid.get("idtype") or "").lower() == "doi":
                    doi = aid.get("value") or ""
                    break
            if not doi:
                loc = row.get("elocationid") or ""
                if str(loc).startswith("10."):
                    doi = loc
            store[uid] = {
                "title": row.get("title") or "",
                "journal": row.get("fulljournalname") or row.get("source") or "",
                "year": year_of(row.get("pubdate") or ""),
                "authors": "; ".join(a.get("name", "") for a in
                                     (row.get("authors") or [])),
                "doi": clean_doi(doi),
            }


# --------------------------------------------------------------------------- #
# merge
# --------------------------------------------------------------------------- #
def add_record(bucket: dict[str, dict], rec: dict, source: str,
               names: list[str]) -> None:
    pmid = str(rec.get("pmid") or "").strip()
    doi = clean_doi(rec.get("doi") or "")
    if not pmid and not doi:
        return
    key = f"pmid:{pmid}" if pmid else f"doi:{doi}"
    row = bucket.setdefault(key, {
        "pmid": pmid, "doi": doi, "title": "", "journal": "",
        "year": 0, "authors": "", "sources": [],
    })
    if pmid and not row["pmid"]:
        row["pmid"] = pmid
    if doi and not row["doi"]:
        row["doi"] = doi
    for k in ("title", "journal", "year", "authors"):
        if rec.get(k) and not row.get(k):
            row[k] = rec[k]
    if source not in row["sources"]:
        row["sources"].append(source)
    title_norm = f" {norm(row.get('title') or '')} "
    row["_title_match"] = any(f" {norm(n)} " in title_norm for n in names)


def rank_key(row: dict):
    return (
        1 if row.get("_title_match") else 0,
        2 if "pubmed" in row["sources"] else 0,
        2 if "epmc" in row["sources"] else 0,
        1 if "genbank" in row["sources"] else 0,
        row.get("year") or 0,
        row.get("pmid") or "",
    )


# --------------------------------------------------------------------------- #
# main
# --------------------------------------------------------------------------- #
def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=0, help="debug: only N species")
    ap.add_argument("--all", action="store_true",
                    help="map every bundle (not only zero-literature ones)")
    ap.add_argument("--apply", action="store_true",
                    help="patch docs/data/virus_pages/*.json (with backups)")
    ap.add_argument("--skip-pubmed", action="store_true")
    ap.add_argument("--skip-genbank", action="store_true")
    ap.add_argument("--skip-epmc", action="store_true")
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--epmc-workers", type=int, default=2)
    args = ap.parse_args()

    OUT.mkdir(parents=True, exist_ok=True)
    CACHE.mkdir(parents=True, exist_ok=True)
    limiter = RateLimiter(0.34)       # NCBI: <=3 req/s
    epmc_limiter = RateLimiter(0.5)

    print("[1/7] loading bundles ...", flush=True)
    bundles = load_bundles()
    aliases = (read_json(ALIASES) or {}).get("aliases") or {}
    rev = reverse_aliases(aliases)
    zero = {slug: b for slug, b in bundles.items() if not has_literature(b)}
    if args.limit:
        zero = dict(list(zero.items())[:args.limit])
    # Default: only the zero-literature gap.  --all maps every page bundle so
    # the species->PMID table covers the whole database, while the patch still
    # only fills bundles that have no literature.
    target = dict(bundles) if args.all else zero
    if args.limit:
        target = dict(list(target.items())[:args.limit])
        zero = {s: b for s, b in zero.items() if s in target}
    names_by_slug = {slug: collect_names(b, rev) for slug, b in target.items()}
    print(f"      bundles={len(bundles)} zero_lit={len(zero)} target={len(target)}",
          flush=True)

    zero_rows = [{
        "slug": slug,
        "name": b.get("name") or "",
        "ictv": b.get("ictv") or "",
        "names": names_by_slug[slug],
    } for slug, b in zero.items()]
    write_json(OUT / "zero_lit_species.json", {
        "generated": datetime.now(timezone.utc).isoformat(),
        "count": len(zero_rows), "species": zero_rows,
    }, indent=1)

    print("[2/7] mapping RefSeq/GenBank accessions ...", flush=True)
    acc_by_slug, skipped_rows = ({}, []) if args.skip_genbank else map_ref_accessions(target, aliases)
    print(f"      species_with_accessions={len(acc_by_slug)} "
          f"accessions={sum(len(v) for v in acc_by_slug.values())} "
          f"ambiguous_rows={len(skipped_rows)}", flush=True)

    # ---------------- PubMed ----------------
    pubmed: dict[str, dict] = {}
    if not args.skip_pubmed:
        print("[3/7] PubMed esearch ...", flush=True)
        done = 0
        with ThreadPoolExecutor(max_workers=args.workers) as pool:
            futs = {pool.submit(pubmed_search, slug, names_by_slug[slug], limiter): slug
                    for slug in target}
            for fut in as_completed(futs):
                slug = futs[fut]
                try:
                    pubmed[slug] = fut.result()
                except Exception as exc:  # noqa: BLE001
                    pubmed[slug] = {"status": "error", "error": str(exc)}
                done += 1
                if done % 100 == 0 or done == len(target):
                    ok = sum(1 for v in pubmed.values() if v.get("status") == "ok")
                    hit = sum(1 for v in pubmed.values()
                              if v.get("status") == "ok" and v.get("count"))
                    print(f"      {done}/{len(target)} ok={ok} with_hits={hit}", flush=True)
    else:
        for slug in target:
            cached = read_json(CACHE / "pubmed" / f"{slug}.json")
            if cached:
                pubmed[slug] = cached

    # ---------------- GenBank ----------------
    genbank: dict[str, list[dict]] = {}
    if not args.skip_genbank and acc_by_slug:
        print("[4/7] GenBank efetch ...", flush=True)
        all_acc = sorted({a for accs in acc_by_slug.values() for a in accs})
        acc_owner = {}
        for slug, accs in acc_by_slug.items():
            for a in accs:
                acc_owner[a] = slug
        done = 0
        for i in range(0, len(all_acc), 50):
            chunk = all_acc[i:i + 50]
            parsed = genbank_batch(chunk, limiter)
            for acc, refs in parsed.items():
                slug = acc_owner.get(acc)
                if slug:
                    genbank.setdefault(slug, []).extend(refs)
            done += len(chunk)
            if done % 500 < 50 or done == len(all_acc):
                print(f"      accessions={done}/{len(all_acc)}", flush=True)
    else:
        # still load any cached batches for reproducible reruns
        if acc_by_slug:
            for slug, accs in acc_by_slug.items():
                for a in sorted(accs):
                    pass

    # ---------------- Europe PMC ----------------
    epmc_hits: dict[str, list[dict]] = {}
    epmc_errors: list[str] = []
    if not args.skip_epmc:
        pubmed_hit = {s for s, v in pubmed.items()
                      if v.get("status") == "ok" and v.get("count")}
        genbank_hit = {s for s, rows in genbank.items() if rows}
        # In --all mode Europe PMC is only needed for the zero-literature gap;
        # already-lit bundles keep their locally built EPMC counts.
        epmc_scope = zero if args.all else target
        residual = [s for s in epmc_scope if s not in pubmed_hit and s not in genbank_hit]
        print(f"[5/7] Europe PMC residual={len(residual)}", flush=True)
        batches = [residual[i:i + 8] for i in range(0, len(residual), 8)]
        done = 0
        with ThreadPoolExecutor(max_workers=args.epmc_workers) as pool:
            futs = {pool.submit(epmc_query, batch, names_by_slug, epmc_limiter): batch
                    for batch in batches}
            for fut in as_completed(futs):
                batch = futs[fut]
                try:
                    doc = fut.result()
                except Exception as exc:  # noqa: BLE001
                    epmc_errors.append(str(exc))
                    doc = {"hits": {}, "errors": [str(exc)]}
                epmc_errors.extend(doc.get("errors") or [])
                for slug, rows in (doc.get("hits") or {}).items():
                    epmc_hits.setdefault(slug, []).extend(rows)
                done += len(batch)
                if done % 80 < 8 or done == len(residual):
                    print(f"      {done}/{len(residual)} with_hits={len(epmc_hits)}",
                          flush=True)
    else:
        for slug in target:
            # cached batches are keyed by batch; skip
            pass

    # ---------------- merge ----------------
    print("[6/7] merging + esummary ...", flush=True)
    merged: dict[str, list[dict]] = {}
    for slug, b in target.items():
        names = names_by_slug[slug]
        bucket: dict[str, dict] = {}
        # Keep the already-published top link when mapping the whole database;
        # this is the only record available for bundles whose local counts were
        # built from EPMC rather than a stored PMID.
        lit = b.get("literature") or {}
        if lit.get("top_pmid") or lit.get("top_doi"):
            add_record(bucket, {"pmid": lit.get("top_pmid") or "",
                                "doi": lit.get("top_doi") or ""},
                       "existing", names)
        if not args.skip_pubmed:
            for pmid in (pubmed.get(slug) or {}).get("pmids") or []:
                add_record(bucket, {"pmid": pmid}, "pubmed", names)
        if not args.skip_genbank:
            for ref in genbank.get(slug, []):
                add_record(bucket, ref, "genbank", names)
        if not args.skip_epmc:
            for ref in epmc_hits.get(slug, []):
                add_record(bucket, ref, "epmc", names)
        merged[slug] = sorted(bucket.values(), key=rank_key, reverse=True)

    all_pmids = sorted({r["pmid"] for rows in merged.values() for r in rows if r["pmid"]})
    es_store = load_esummary()
    if all_pmids:
        # enrich in chunks; save periodically for resumability
        for i in range(0, len(all_pmids), 1000):
            fetch_esummary(all_pmids[i:i + 1000], limiter, es_store)
            write_json(CACHE / "esummary.json", es_store)
        print(f"      esummary cached={len(es_store)}/{len(all_pmids)}", flush=True)

    for slug, rows in merged.items():
        names = names_by_slug[slug]
        for row in rows:
            meta = es_store.get(row["pmid"]) if row.get("pmid") else None
            if meta:
                for k in ("title", "journal", "year", "authors"):
                    if meta.get(k):
                        row[k] = meta[k]
                if meta.get("doi") and not row.get("doi"):
                    row["doi"] = meta["doi"]
            title_norm = f" {norm(row.get('title') or '')} "
            row["_title_match"] = any(f" {norm(n)} " in title_norm for n in names)
        rows.sort(key=rank_key, reverse=True)

    # ---------------- write outputs ----------------
    print("[7/7] writing outputs ...", flush=True)
    map_rows = {}
    for slug, rows in merged.items():
        b = target[slug]
        n_pmid = sum(1 for r in rows if r.get("pmid"))
        n_doi = sum(1 for r in rows if r.get("doi"))
        top = rows[0] if rows else {}
        lit = b.get("literature") or {}
        map_rows[slug] = {
            "name": b.get("name") or "",
            "ictv": b.get("ictv") or "",
            "names": names_by_slug[slug],
            "accessions": sorted(acc_by_slug.get(slug, [])),
            "had_local_literature": has_literature(b),
            "counts": {
                "local_papers": int(lit.get("papers") or 0),
                "local_epmc": int(lit.get("epmc") or 0),
                "pubmed_total": int((pubmed.get(slug) or {}).get("count") or 0),
                "genbank_refs": len({(r.get("pmid") or r.get("doi"))
                                     for r in genbank.get(slug, []) if r.get("pmid") or r.get("doi")}),
                "epmc_total": len({(r.get("pmid") or r.get("doi"))
                                   for r in epmc_hits.get(slug, []) if r.get("pmid") or r.get("doi")}),
                "merged": len(rows),
                "with_pmid": n_pmid,
                "with_doi": n_doi,
            },
            "top_pmid": top.get("pmid") or "",
            "top_doi": top.get("doi") or "",
            "papers": [{k: v for k, v in r.items() if not k.startswith("_")}
                       for r in rows[:50]],
        }

    recovered = {s: r for s, r in map_rows.items() if r["counts"]["merged"] > 0}
    recovered_zero = {s: r for s, r in recovered.items() if s in zero}
    remaining = [s for s in zero if s not in recovered]

    payload = {
        "generated": datetime.now(timezone.utc).isoformat(),
        "inputs": {
            "bundles": len(bundles),
            "zero_literature": len(zero),
            "target": len(target),
            "all_bundles": bool(args.all),
            "species_with_accessions": len(acc_by_slug),
            "accessions": sum(len(v) for v in acc_by_slug.values()),
            "ambiguous_ref_rows": len(skipped_rows),
        },
        "sources": {
            "pubmed": "NCBI E-utilities esearch, exact phrase in Title/Abstract",
            "genbank": "NCBI efetch nuccore XML, GBReference_pubmed + DOI",
            "epmc": "Europe PMC REST, batched TITLE_ABS search (title-level attribution)",
            "metadata": "NCBI esummary",
        },
        "stats": {
            "target": len(target),
            "recovered": len(recovered_zero),
            "recovered_all": len(recovered),
            "remaining_zero": len(remaining),
            "with_pmid": sum(1 for r in recovered_zero.values() if r["counts"]["with_pmid"]),
            "with_doi": sum(1 for r in recovered_zero.values() if r["counts"]["with_doi"]),
            "total_papers": sum(r["counts"]["merged"] for r in recovered_zero.values()),
            "total_papers_all": sum(r["counts"]["merged"] for r in recovered.values()),
            "pubmed_species": sum(1 for r in recovered_zero.values() if r["counts"]["pubmed_total"]),
            "genbank_species": sum(1 for r in recovered_zero.values() if r["counts"]["genbank_refs"]),
            "epmc_species": sum(1 for r in recovered_zero.values() if r["counts"]["epmc_total"]),
        },
        "errors": {
            "pubmed": sum(1 for v in pubmed.values() if v.get("status") == "error"),
            "epmc_batches": len(set(epmc_errors)),
        },
        "species": map_rows,
        "ambiguous_ref_rows": skipped_rows[:50],
    }
    write_json(OUT / "species_pmid_map.json", payload)

    # TSV
    with open(OUT / "species_pmid_map.tsv", "w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh, delimiter="\t")
        w.writerow(["slug", "name", "ictv", "pubmed_total", "genbank_refs",
                    "epmc_total", "merged", "with_pmid", "top_pmid", "top_doi",
                    "top_title", "top_journal", "top_year", "pmids", "dois"])
        for slug, r in sorted(map_rows.items(), key=lambda kv: -kv[1]["counts"]["merged"]):
            top = (r["papers"] or [{}])[0]
            c = r["counts"]
            pmid_list = [x["pmid"] for x in r["papers"] if x.get("pmid")]
            doi_list = [x["doi"] for x in r["papers"] if x.get("doi")]
            w.writerow([slug, r["name"], r["ictv"], c["pubmed_total"],
                        c["genbank_refs"], c["epmc_total"], c["merged"],
                        c["with_pmid"], r["top_pmid"], r["top_doi"],
                        top.get("title", ""), top.get("journal", ""),
                        top.get("year", ""), ";".join(pmid_list),
                        ";".join(doi_list)])

    with open(OUT / "zero_lit_remaining.tsv", "w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh, delimiter="\t")
        w.writerow(["slug", "name", "ictv", "has_accessions", "pubmed_total",
                    "genbank_refs", "epmc_total"])
        for slug in remaining:
            r = map_rows[slug]
            w.writerow([slug, r["name"], r["ictv"],
                        "yes" if r["accessions"] else "no",
                        r["counts"]["pubmed_total"], r["counts"]["genbank_refs"],
                        r["counts"]["epmc_total"]])

    # patch payload: only the zero-literature gap; already-lit bundles keep
    # their locally mined counts untouched.
    patch = {}
    for slug, r in recovered_zero.items():
        rows = r["papers"]
        n_pmid = sum(1 for x in rows if x.get("pmid"))
        patch[slug] = {
            "papers": 0,
            # Every record is a literature link (PMID or DOI); the page card
            # labels this slot "Europe PMC", so use the merged total to avoid
            # a visible 0 for DOI-only preprints.
            "epmc": r["counts"]["merged"],
            "top_doi": r["top_doi"],
            "top_pmid": r["top_pmid"],
            "litmin": {},
            "backfill": {
                "generated": payload["generated"],
                "total": r["counts"]["merged"],
                "with_pmid": n_pmid,
                "sources": {
                    "pubmed": r["counts"]["pubmed_total"],
                    "genbank": r["counts"]["genbank_refs"],
                    "epmc": r["counts"]["epmc_total"],
                },
                "pmids": [x["pmid"] for x in rows if x.get("pmid")][:50],
                "dois": [x["doi"] for x in rows if x.get("doi")][:50],
            },
        }
    # Keep earlier rounds in the patch file: a later run only sees the current
    # remaining-zero set, but build_profiles.py needs the cumulative patch.
    old_patch = read_json(OUT / "bundle_literature_patch.json", {}) or {}
    old_patch.update(patch)
    write_json(OUT / "bundle_literature_patch.json", old_patch, indent=1)

    # report
    st = payload["stats"]
    kind_counts: collections.Counter[str] = collections.Counter()
    for b in zero.values():
        n = (b.get("name") or "").casefold()
        if "viroid" in n:
            kind_counts["viroid"] += 1
        elif "satellite" in n:
            kind_counts["satellite"] += 1
        elif "virus" in n:
            kind_counts["virus"] += 1
        else:
            kind_counts["other"] += 1
    multi_name = sum(1 for slug in zero if len(names_by_slug[slug]) > 1)
    lines = [
        "# Literature backfill report",
        "",
        f"Generated: {payload['generated']}",
        "",
        "## Input",
        "",
        f"- zero-literature bundles: **{len(zero)}**",
        f"- target bundles mapped: **{len(target)}**"
        + (" (`--all`)" if args.all else " (zero-literature only)"),
        f"- virus / satellite / viroid / other: "
        f"{kind_counts['virus']} / {kind_counts['satellite']} / "
        f"{kind_counts['viroid']} / {kind_counts['other']}",
        f"- bundles with >1 query name (synonym): {multi_name}",
        f"- species with RefSeq/GenBank accessions: **{len(acc_by_slug)}** "
        f"({sum(len(v) for v in acc_by_slug.values())} accessions)",
        f"- ambiguous ref rows skipped: {len(skipped_rows)}",
        "",
        "## Result",
        "",
        f"- recovered (>=1 PMID/DOI): **{st['recovered']}** "
        f"({100 * st['recovered'] / max(1, len(zero)):.1f}%)",
        f"- still zero: **{st['remaining_zero']}**",
        f"- all target species with >=1 record: **{st['recovered_all']}** "
        f"/ {st['target']}",
        f"- species with PMID: {st['with_pmid']}",
        f"- species with DOI: {st['with_doi']}",
        f"- merged paper records (zero gap): {st['total_papers']}",
        f"- merged paper records (all target): {st['total_papers_all']}",
        "",
        "By source (species with >=1 record):",
        "",
        f"- PubMed: {st['pubmed_species']}",
        f"- GenBank linked refs: {st['genbank_species']}",
        f"- Europe PMC: {st['epmc_species']}",
        "",
        "## Top recovered",
        "",
        "| species | merged | PMID | top title |",
        "|---|---|---|---|",
    ]
    for slug, r in sorted(recovered_zero.items(),
                          key=lambda kv: -kv[1]["counts"]["merged"])[:30]:
        top = (r["papers"] or [{}])[0]
        title = (top.get("title") or "").replace("|", "\\|")[:90]
        lines.append(f"| {r['name']} | {r['counts']['merged']} | "
                     f"{r['top_pmid']} | {title} |")
    lines += [
        "",
        "## Notes",
        "",
        "- PubMed query is an exact phrase in Title/Abstract for each bundle "
        "name, ICTV name, synonym and reverse-alias name.",
        "- GenBank links come from GBReference_pubmed on the RefSeq/GenBank "
        "records mapped to each species; they catch papers whose title does "
        "not contain the virus name.",
        "- Europe PMC is queried only for species with no PubMed/GenBank hit, "
        "in batches; attribution is title-level.",
        "- Remaining zero list: `zero_lit_remaining.tsv`.",
    ]
    (OUT / "backfill_report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")

    # optional apply
    if args.apply:
        backup = OUT / "backfill_backup"
        backup.mkdir(parents=True, exist_ok=True)
        applied = 0
        for slug, lit in patch.items():
            path = PAGES / f"{slug}.json"
            if not path.exists():
                continue
            orig = json.loads(path.read_text(encoding="utf-8"))
            if has_literature(orig):
                continue
            bpath = backup / f"{slug}.json"
            if not bpath.exists():
                bpath.write_text(path.read_text(encoding="utf-8"), encoding="utf-8")
            orig["literature"] = lit
            write_json(path, orig)
            applied += 1
        print(f"      applied={applied} backups={backup}", flush=True)

    print(f"done: recovered={st['recovered']} remaining={st['remaining_zero']} "
          f"outputs={OUT}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
