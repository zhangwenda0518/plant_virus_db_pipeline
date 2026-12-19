# -*- coding: utf-8 -*-
"""Find candidate national quarantine regulation documents for coverage-gap countries.

Uses the official DeepSeek tools API:
    POST https://api.deepseek.com/v1/tools/search   {"query": ..., "max_results": N}

Input : data/site/country_files_gaps.json   (countries with no QPD file and no WTO SPS docs)
Output: data/site/country_files_candidates.json

Candidates are auto-ranked (official domain, file type, quarantine terms) and must
be reviewed by a human before being promoted to a curated citation. This script
stores links and snippets only; it does not mirror documents.

Usage:
    set DEEPSEEK_API_KEY=...          (falls back to the key in src/knowledge/symptom_harvest/harvest_symptoms.py)
    python src/knowledge/quarantine_registry/deepseek_country_files.py [--limit N] [--sleep 1.0]
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parent.parent.parent.parent
GAPS = ROOT / "data" / "site" / "country_files_gaps.json"
OUT = ROOT / "data" / "site" / "country_files_candidates.json"
SEARCH_URL = "https://api.deepseek.com/v1/tools/search"
FETCH_URL = "https://api.deepseek.com/v1/tools/fetch"

OFFICIAL_TLDS = (".gov", ".gob", ".go.", ".govt", ".gc.ca", ".europa.eu", ".gov.uk")
DOC_EXT = (".pdf", ".doc", ".docx", ".xls", ".xlsx")
TERMS = re.compile(r"quarantine|phytosanitary|plant protection|pest list|regulated pest|"
                   r"harmful organism|import prohibition|plant health", re.I)


def api_key() -> str:
    key = os.environ.get("DEEPSEEK_API_KEY")
    if key:
        return key
    src = ROOT / "src/knowledge/symptom_harvest" / "harvest_symptoms.py"
    if src.exists():
        m = re.search(r"DEFAULT_KEY\s*=\s*['\"]([^'\"]+)", src.read_text(encoding="utf-8", errors="replace"))
        if m:
            return m.group(1)
    raise SystemExit("DEEPSEEK_API_KEY not set and no fallback key found")


def search(query: str, key: str, max_results: int = 6):
    body = json.dumps({"query": query, "max_results": max_results}).encode()
    req = urllib.request.Request(SEARCH_URL, data=body, headers={
        "Content-Type": "application/json",
        "Authorization": "Bearer " + key,
    })
    with urllib.request.urlopen(req, timeout=60) as resp:
        return json.loads(resp.read().decode("utf-8", "replace")).get("results", [])


def fetch_text(url: str, key: str) -> str:
    body = json.dumps({"url": url}).encode()
    req = urllib.request.Request(FETCH_URL, data=body, headers={
        "Content-Type": "application/json",
        "Authorization": "Bearer " + key,
    })
    with urllib.request.urlopen(req, timeout=90) as resp:
        data = json.loads(resp.read().decode("utf-8", "replace"))
    return data.get("content") or ""


def country_hit(text: str, country: str) -> bool:
    tokens = [t for t in re.split(r"[^A-Za-z]+", country) if len(t) >= 4]
    low = (text or "").lower()
    return any(t.lower() in low for t in tokens)


def score(item) -> int:
    url = (item.get("url") or "").lower()
    text = (item.get("title") or "") + " " + (item.get("snippet") or "")
    s = 0
    if any(t in url for t in OFFICIAL_TLDS):
        s += 3
    if any(url.endswith(e) or e + "#" in url or e + "?" in url for e in DOC_EXT):
        s += 2
    if TERMS.search(text):
        s += 2
    if "quarantine" in url or "phytosanitary" in url or "plant-health" in url:
        s += 1
    return s


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--sleep", type=float, default=1.0)
    args = ap.parse_args()

    key = api_key()
    gaps = json.loads(GAPS.read_text(encoding="utf-8"))["gaps"]
    if args.limit:
        gaps = gaps[: args.limit]

    out = []
    if OUT.exists():
        try:
            prev = json.loads(OUT.read_text(encoding="utf-8"))
            out = prev.get("countries") or []
            print("resume: %d countries already done" % len(out))
        except Exception:
            out = []
    done = {x["country"] for x in out}
    for i, g in enumerate(gaps):
        country = g["country"]
        if country in done:
            continue
        query = ("%s national quarantine pest list phytosanitary regulation official "
                 "plant protection" % country)
        try:
            results = search(query, key)
        except Exception as exc:
            print("fail", country, exc, flush=True)
            results = []
        cands = []
        for r in results:
            cands.append({
                "title": (r.get("title") or "").strip(),
                "url": r.get("url") or "",
                "site": r.get("site_name") or "",
                "date": r.get("date"),
                "score": score(r),
                "snippet": (r.get("snippet") or "")[:400],
            })
        cands.sort(key=lambda x: -x["score"])
        for c in cands[:3]:
            if not c["url"]:
                continue
            try:
                text = fetch_text(c["url"], key)
                covered = bool(TERMS.search(text)) and country_hit(text, country)
                c["verified"] = covered
                c["content_chars"] = len(text)
                c["score"] += (3 if covered else -1)
                if covered:
                    m = TERMS.search(text)
                    start = max(0, m.start() - 120)
                    c["excerpt"] = re.sub(r"\s+", " ", text[start:start + 360])
            except Exception as exc:
                c["verified"] = False
                c["fetch_error"] = str(exc)[:120]
            time.sleep(0.4)
        cands.sort(key=lambda x: -x["score"])
        out.append({"country": country, "region": g.get("region") or "",
                    "qpd_url": g.get("qpd_url") or "", "query": query,
                    "candidates": cands[:5]})
        print("%3d/%d %s -> %d candidates" % (i + 1, len(gaps), country.encode("ascii", "replace").decode(), len(cands)), flush=True)
        time.sleep(args.sleep)
        if len(out) % 10 == 0:
            OUT.write_text(json.dumps({
                "generated": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "source": "DeepSeek tools/search (official API)",
                "note": "in-progress snapshot; verify before citing.",
                "n": len(out), "countries": out,
            }, ensure_ascii=False), encoding="utf-8")

    payload = {
        "generated": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "source": "DeepSeek tools/search (official API)",
        "note": ("Auto-found candidate documents for countries without a QPD-hosted file or "
                 "matched WTO SPS notification. Scores are heuristics (official domain, file "
                 "type, quarantine terms). Links/snippets only; verify before citing."),
        "n": len(out),
        "countries": out,
    }
    OUT.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    print("wrote", OUT, len(out), "countries")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
