"""enrich_license.py

Look up the reuse licence for every fetched paper and cache it.

The body text that full-text extraction leaves behind has no copyright statement, and the
TDM licence publishers send to crawlers only covers text mining, not republication. Crossref
records the licence publishers register for the version of record, so that is the source
used here. Results are cached in license_cache.json; a DOI that comes back with no licence is
cached as "" so the next run does not ask again.

Usage:
    python enrich_license.py
    python enrich_license.py --refresh
"""

from __future__ import annotations

import argparse
import json
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
RESULTS = HERE / "fetch_results.jsonl"
CACHE = HERE / "license_cache.json"
UA = "plant-virus-db-gapfill/1.0 (mailto:noreply@example.org)"


def short(url: str) -> str:
    u = url.lower()
    if "creativecommons.org" in u:
        tail = u.split("/licenses/")[-1].split("/publicdomain/")[-1]
        tail = tail.split("/")[0:2]
        return "CC " + " ".join(t.upper() for t in tail if t)
    if "springer" in u:
        return "Springer TDM"
    if "elsevier" in u:
        return "Elsevier TDM"
    if "wiley" in u:
        return "Wiley TDM"
    if "asm.org" in u:
        return "ASM non-commercial TDM"
    return url[:60]


def crossref(doi: str) -> list[str]:
    url = f"https://api.crossref.org/works/{urllib.parse.quote(doi)}"
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    try:
        with urllib.request.urlopen(req, timeout=25) as fh:
            data = json.load(fh)
    except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, ValueError):
        return []
    lic = (data.get("message") or {}).get("license") or []
    return [x.get("URL", "") for x in lic if x.get("URL")]


def unpaywall(doi: str) -> dict:
    """Crossref often lists only the TDM licence; Unpaywall knows the actual OA licence."""
    url = f"https://api.unpaywall.org/v2/{urllib.parse.quote(doi)}?email=noreply@example.org"
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    try:
        with urllib.request.urlopen(req, timeout=25) as fh:
            data = json.load(fh)
    except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, ValueError):
        return {}
    best = data.get("best_oa_location") or {}
    return {
        "is_oa": data.get("is_oa"),
        "oa_status": data.get("oa_status"),
        "license": best.get("license") or "",
        "license_url": best.get("license_url") or "",
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--refresh", action="store_true")
    args = ap.parse_args()

    dois: list[str] = []
    for line in RESULTS.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            r = json.loads(line)
        except Exception:
            continue
        q = r.get("query") or ""
        if q.startswith("10.") and q not in dois:
            dois.append(q)

    cache = {} if args.refresh else (
        json.loads(CACHE.read_text(encoding="utf-8")) if CACHE.exists() else {})

    for doi in dois:
        if doi in cache and not args.refresh:
            continue
        urls = crossref(doi)
        up = unpaywall(doi)
        cache[doi] = urls
        cache.setdefault("_unpaywall", {})[doi] = up
        up_txt = f"  unpaywall={up.get('oa_status') or '-'}/{up.get('license') or '-'}"
        print(f"{doi:42s} -> {', '.join(short(u) for u in urls) or '(none)'}{up_txt}")
        time.sleep(0.6)

    CACHE.write_text(json.dumps(cache, ensure_ascii=False, indent=1), encoding="utf-8")

    ups = cache.get("_unpaywall", {})
    cc = sum(1 for d, u in ups.items() if str(u.get("license", "")).startswith("cc"))
    print(f"\ndois: {len(ups)}  unpaywall says CC: {cc}")
    print(f"wrote {CACHE.name}")


if __name__ == "__main__":
    main()
