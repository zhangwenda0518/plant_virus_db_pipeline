# -*- coding: utf-8 -*-
"""metrics/audit_page.py

Which numbers on the shipped pages can be traced to a ledger id, and which are
free-floating literals?

The ledger only removes drift for numbers that are actually read from it. A
page can still carry a hand-typed "32,107" that no metric backs. This scan
finds every thousands-separated number in an HTML file and reports:

    MATCHED   the literal equals a metric value right now
    STALE     it equals a *.card value of a paired metric, but not the value the
              data currently computes (i.e. the page is behind the data)
    UNTRACED  no metric has this value; nobody can say where it came from

Usage
-----
    python -m metrics.audit_page src/web/site/index.html
    python -m metrics.audit_page src/web/site/index.html --json https://39.106.101.94/data/metrics.json
    python -m metrics.audit_page src/web/site/index.html src/web/site/download.html --min-count 2

Exit codes: 0 always (this is a report, not a gate).
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import urllib.request
from collections import defaultdict
from pathlib import Path

NUM = re.compile(r"\d{1,3}(?:,\d{3})+")
ROOT = Path(__file__).resolve().parent.parent.parent.parent


def load_ledger(path: str | None) -> dict:
    if path and path.startswith("http"):
        ctx = None
        if path.startswith("https"):
            import ssl
            ctx = ssl._create_unverified_context()
        with urllib.request.urlopen(path, context=ctx, timeout=30) as r:
            return json.loads(r.read().decode())
    p = Path(path) if path else ROOT / "data" / "site" / "metrics.json"
    return json.loads(p.read_text(encoding="utf-8"))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("pages", nargs="+")
    ap.add_argument("--json", default="", help="ledger to audit against (file or URL)")
    ap.add_argument("--min-count", type=int, default=1,
                    help="only report literals occurring at least N times")
    args = ap.parse_args()

    led = load_ledger(args.json)
    metrics = led["metrics"]
    by_value = defaultdict(list)
    for m in metrics:
        if m.get("value") is not None:
            by_value[m["value"]].append(m)
    # ids that only restate another system (card copies) are not the live value
    card_ids = {m["id"] for m in metrics if m["id"].endswith(".card")}
    live_values = {m["value"] for m in metrics
                   if m.get("value") is not None and m["id"] not in card_ids}

    def fmt(n: int) -> str:
        return f"{n:,}"

    print(f"ledger: generated {led['generated']} · {led['counts']['ok']} ok · "
          f"{led['counts']['conflicts']} conflicts")
    total = defaultdict(int)
    seen = defaultdict(list)

    for page in args.pages:
        path = Path(page)
        text = path.read_text(encoding="utf-8", errors="ignore")
        hits = defaultdict(list)
        for lineno, line in enumerate(text.splitlines(), 1):
            for tok in NUM.findall(line):
                hits[tok].append((lineno, line.strip()[:90]))
        print(f"\n{path}: {sum(len(v) for v in hits.values())} numeric literals, "
              f"{len(hits)} distinct")

        for tok, places in sorted(hits.items(), key=lambda kv: -len(kv[1])):
            if len(places) < args.min_count:
                continue
            val = int(tok.replace(",", ""))
            owners = by_value.get(val, [])
            live = [m["id"] for m in owners if m["id"] not in card_ids]
            card = [m["id"] for m in owners if m["id"] in card_ids]

            if val in live_values:
                tag, note = "MATCHED ", ",".join(live) or ",".join(card)
            elif card:
                tag, note = "STALE   ", f"only {','.join(card)} still says this"
            else:
                tag, note = "UNTRACED", "no metric has this value"
            first = places[0][0]
            print(f"  {tag} {tok:>10} ×{len(places):<3} line {first:<5} {note}")
            total[tag.strip()] += 1
            seen[tok].append(path)

    print(f"\nsummary: {total['MATCHED']} matched · {total['STALE']} stale · "
          f"{total['UNTRACED']} untraced")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
