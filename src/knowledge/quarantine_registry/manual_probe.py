# -*- coding: utf-8 -*-
"""Manual-review probe: show top search results (and optional page text) per country.

This is a helper for human-in-the-loop review, not an automatic promoter.

Usage:
    python src/knowledge/quarantine_registry/manual_probe.py --countries "Germany,Italy,Hong Kong" [--fetch-url URL]
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent.parent
sys.path.insert(0, str(ROOT / "src/knowledge/quarantine_registry"))

from deepseek_country_files import api_key, search, fetch_text  # noqa: E402


def show(country: str, key: str):
    queries = [
        '"%s" quarantine pest list official phytosanitary regulation' % country,
        '"%s" regulated pests list plant protection legislation PDF' % country,
    ]
    print("\n=== %s ===" % country)
    seen = set()
    for q in queries:
        try:
            results = search(q, key)
        except Exception as exc:
            print("  search error:", exc)
            continue
        time.sleep(0.4)
        for r in results[:5]:
            url = r.get("url") or ""
            if not url or url in seen:
                continue
            seen.add(url)
            def safe(v):
                return str(v or "").encode("ascii", "replace").decode()
            print("  - %s" % safe(r.get("title"))[:90])
            print("    %s" % safe(url)[:150])
            print("    site=%s date=%s" % (safe(r.get("site_name")), safe(r.get("date"))))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--countries", default="")
    ap.add_argument("--fetch-url", default="")
    ap.add_argument("--chars", type=int, default=1500)
    args = ap.parse_args()
    key = api_key()
    if args.fetch_url:
        try:
            text = fetch_text(args.fetch_url, key)
            print(text[: args.chars])
        except Exception as exc:
            print("fetch error:", exc)
        return 0
    for c in [x.strip() for x in args.countries.split(",") if x.strip()]:
        show(c, key)
    if not args.countries:
        print("(no --countries given)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
