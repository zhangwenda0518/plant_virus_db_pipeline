# -*- coding: utf-8 -*-
"""Summarise rejects.jsonl: counts per reason plus a sample of the interesting ones."""
import collections
import io
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
rs = [json.loads(l) for l in io.open(os.path.join(HERE, "rejects.jsonl"),
                                    encoding="utf-8") if l.strip()]
want = sys.argv[1] if len(sys.argv) > 1 else ""
print("rejects", len(rs))
for k, n in collections.Counter(r["reason"].split("(")[0].strip() for r in rs).most_common():
    print("%4d  %s" % (n, k))
print()
for r in rs:
    if want and not r["reason"].startswith(want):
        continue
    print("  %-44s %-24s %s" % ((r.get("virus") or "")[:44],
                                (r.get("vector") or "")[:24],
                                r["reason"][:70]))
