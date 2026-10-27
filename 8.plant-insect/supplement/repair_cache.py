# -*- coding: utf-8 -*-
"""Quantify and repair damage from the connection-reset window.

vipmine caches every Europe PMC query on disk. When the network was resetting
connections, `_get` returned None, `epmc_search` built an empty list and `_cput` stored it.
Those poisoned entries are indistinguishable from a genuine zero-hit query, so every one of
them makes its species look permanently un-studied. Find them by mtime: any entry written
inside the outage window whose value is empty is almost certainly a failure, not a fact.
"""
import glob
import io
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
CACHE = os.path.join(HERE, "cache")
WINDOW_START = time.mktime(time.strptime("2026-10-26 13:25", "%Y-%m-%d %H:%M"))
WINDOW_END = time.mktime(time.strptime("2026-10-26 14:05", "%Y-%m-%d %H:%M"))
DRY = "--apply" not in sys.argv


def main():
    files = glob.glob(os.path.join(CACHE, "*.json"))
    by_bucket = {}
    emptied = 0
    for f in files:
        mt = os.path.getmtime(f)
        try:
            d = json.load(io.open(f, encoding="utf-8"))
        except Exception:
            d = None
        if d is None:
            continue
        empty = (d == []) or (isinstance(d, dict) and d.get("ok") is False
                              and str(d.get("error", "")).startswith("http none"))
        if not empty:
            continue
        tag = ("epmc" if str(d) == "[]" else "doi")
        inw = WINDOW_START <= mt <= WINDOW_END
        b = ("%s-%s" % (tag, "in-window" if inw else "outside"))
        by_bucket[b] = by_bucket.get(b, 0) + 1
        if inw and DRY is False:
            os.remove(f)
            emptied += 1

    print("cache entries: %d" % len(files))
    for k in sorted(by_bucket):
        print("  %-20s %d" % (k, by_bucket[k]))
    print(("DRY RUN — pass --apply to delete in-window empty entries"
           if DRY else "deleted %d poisoned entries" % emptied))


if __name__ == "__main__":
    main()
