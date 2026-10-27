# -*- coding: utf-8 -*-
"""Compare two network.json snapshots key by key (counts or collection lengths)."""
import json
import sys

sys.stdout.reconfigure(encoding="utf-8")
a = json.load(open(sys.argv[1], encoding="utf-8"))
b = json.load(open(sys.argv[2], encoding="utf-8"))


def describe(x):
    if isinstance(x, (int, float)) and not isinstance(x, bool):
        return x
    try:
        return "len=%d" % len(x)
    except TypeError:
        return type(x).__name__


for k in sorted(set(a) | set(b)):
    x, y = a.get(k), b.get(k)
    if isinstance(x, (int, float)) and isinstance(y, (int, float)):
        mark = "" if x == y else "   <-- changed"
        print("  %-24s %s -> %s%s" % (k, x, y, mark))
    else:
        print("  %-24s %s -> %s" % (k, describe(x), describe(y)))
