# -*- coding: utf-8 -*-
"""A transport failure must never be cached as a fact.

Each call is made against a monkeypatched `_get` that returns None, the way it does when
the connection is reset. If the cache file appears anyway, the species behind that query is
permanently retired the moment the outage ends -- so these four assertions are the guard
against the exact incident that poisoned 426 queries.
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import vipmine as v  # noqa: E402

MARK = []


def bad_get(url, params=None, ch="epmc", tries=1, timeout=5):
    return None


v._get = bad_get


def check(label, fn, arg):
    before = len(os.listdir(str(v.CACHE)))
    fn(arg)
    after = len(os.listdir(str(v.CACHE)))
    ok = (after == before)
    print("%-28s wrote_new=%d  %s" % (label, after - before, "PASS" if ok else "FAIL"))
    return ok


def main():
    q = "__poison_probe__ query that does not exist"
    results = [
        check("epmc_search", lambda a: v.epmc_search(a, page_size=5), q),
        check("epmc_search(sorted)", lambda a: v.epmc_search(a, page_size=5, sort="CITED desc"), q + "|s"),
        check("epmc_fulltext", lambda a: v.epmc_fulltext(a), "PMC99999999"),
        check("tax_get", lambda a: v.tax_get(a), "99999999"),
        check("tax_search", lambda a: v.tax_search(a), "__poison_probe taxon__"),
        check("doi_check", lambda a: v.doi_check(a), "10.9999/probe.not-a-doi"),
    ]
    leftover = [p for p in os.listdir(str(v.CACHE)) if "poison_probe" in p]
    for p in leftover:
        os.remove(os.path.join(str(v.CACHE), p))
    print("probe leftovers cleaned: %d" % len(leftover))
    print("\nALL PASS" if all(results) else "\nFAILURES PRESENT")
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
