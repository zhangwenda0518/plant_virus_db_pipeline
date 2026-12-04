#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""audit_epmc_counts.py — verify each results json's n_epmc against a fresh
EPMC hitCount query (same parenthesized phrase form). Deletes mismatching
records so the next --retry-errors pass re-runs them cleanly."""
import json, sys, time
from pathlib import Path
from urllib.request import urlopen, Request
from urllib.parse import urlencode

EPMC = "https://www.ebi.ac.uk/europepmc/webservices/rest/search"
UA = "audit"

def hitcount(names):
    nm = names[0]
    q = '((TITLE:"' + nm + '") OR (ABSTRACT:"' + nm + '") OR (FT:"' + nm + '"))'
    url = EPMC + "?" + urlencode({"query": q, "format": "json", "pageSize": 1, "synonym": "true"})
    d = json.loads(urlopen(Request(url, headers={"User-Agent": UA}), timeout=30).read())
    return int(d.get("hitCount", 0))

def main(outdir="out2", sleep=0.35):
    bad = []
    files = sorted(Path(outdir, "results").glob("*.json"))
    print(f"auditing {len(files)} records")
    for i, jf in enumerate(files, 1):
        try:
            rec = json.loads(jf.read_text(encoding="utf-8"))
        except Exception:
            bad.append((jf, "corrupt", 0, 0))
            print(f"  [{i}/{len(files)}] CORRUPT {jf.name} -> delete")
            jf.unlink()
            continue
        names = rec.get("epmc_names_used") or []
        if not names:
            continue
        try:
            hc = hitcount(names)
        except Exception as e:
            print(f"  [{i}/{len(files)}] query-fail {jf.name}: {e}")
            continue
        got = int(rec.get("n_epmc", 0))
        # 多名称记录的 n_epmc 是累加值，只校验单名称记录
        if len(names) == 1 and abs(hc - got) > max(20, 0.2 * max(hc, 1)):
            bad.append((jf, rec.get("display_name"), got, hc))
            print(f"  [{i}/{len(files)}] MISMATCH {rec.get('display_name')[:30]:32s} "
                  f"saved={got} fresh={hc} -> delete")
            jf.unlink()
        if i % 500 == 0:
            print(f"  ...{i}/{len(files)}", flush=True)
        time.sleep(sleep)
    print(f"done: {len(bad)} records deleted for re-run")

if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "out2")
