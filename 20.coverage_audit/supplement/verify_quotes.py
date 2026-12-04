#!/usr/bin/env python
"""Verify Tier A assertions against the material the extractor actually saw.

For every assertion we ask three provenance questions:
  1. does the verbatim quote appear in the *same page* we stored via Fetch?
  2. does it appear in the group's search snippet/summary (the fallback material)?
  3. if neither, the quote is unverifiable from what we stored -> suspect.
"""
from __future__ import annotations

import csv
import hashlib
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

OUT = Path(__file__).resolve().parents[1] / "out" / "deepseek"


def norm(s: str) -> str:
    s = s.replace("\u2019", "'").replace("\u2018", "'")
    s = s.replace("\u201c", '"').replace("\u201d", '"')
    s = s.replace("\u00a0", " ")
    return re.sub(r"\s+", " ", s).strip().lower()


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    rows = list(csv.DictReader((OUT / "tier_A.tsv").open(encoding="utf-8"), delimiter="\t"))
    search = list(csv.DictReader((OUT / "search_results.tsv").open(encoding="utf-8"), delimiter="\t"))
    group_material = defaultdict(str)
    for r in search:
        k = (r.get("species", ""), r.get("dimension", ""))
        group_material[k] += " " + norm(" ".join([r.get("title", ""), r.get("snippet", ""), r.get("summary", "")]))

    res = Counter()
    per_dim = defaultdict(Counter)
    unverified = []
    for a in rows:
        q = norm(a.get("quote", ""))
        url = (a.get("source_url") or "").split("#")[0]
        dim = a.get("dimension", "")
        status = "unverified"
        page = OUT / "fetch" / (hashlib.sha1(url.encode()).hexdigest() + ".md")
        if len(q) >= 25 and page.exists():
            text = norm(page.read_text(encoding="utf-8", errors="replace"))
            if q[:80] in text or q[-80:] in text:
                status = "quote_in_fetched_page"
        if status == "unverified":
            gm = group_material.get((a.get("species", ""), dim), "")
            if len(q) >= 25 and (q[:60] in gm or q[-60:] in gm):
                status = "quote_in_snippet"
        if status == "unverified":
            unverified.append(a)
        res[status] += 1
        per_dim[dim][status] += 1

    print("tier_A rows:", len(rows))
    for k, v in res.most_common():
        print(f"  {k:24s} {v:5d}  ({v/len(rows)*100:.0f}%)")
    print("\nby dimension:")
    for d, c in per_dim.items():
        tot = sum(c.values())
        print(f"  {d:12s} fetched {c['quote_in_fetched_page']:4d}  snippet {c['quote_in_snippet']:4d}  none {c['unverified']:4d}  / {tot}")

    p = OUT / "tier_A_unverified.tsv"
    with p.open("w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0].keys()), delimiter="\t")
        w.writeheader()
        w.writerows(unverified)
    print(f"\n[write] {p} ({len(unverified)} unverified)")

    # how many distinct source pages / hosts back the tier A set
    hosts = Counter()
    for a in rows:
        u = a.get("source_url", "")
        m = re.match(r"https?://([^/]+)/", u)
        hosts[m.group(1).lower() if m else "?"] += 1
    print("\ntop source hosts:", hosts.most_common(10))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
