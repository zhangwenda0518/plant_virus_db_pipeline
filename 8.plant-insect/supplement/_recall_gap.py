# -*- coding: utf-8 -*-
"""Recall-gap probe: which vector genera are we silently dropping?

clause_bind only accepts a binomial whose genus is listed in VECTOR_GENERA.  Every
other genus is discarded without a trace, so the whitelist is the recall ceiling.
This walks the cached full texts, pulls every "transmitted by <Genus> <species>"
and reports the genera that are NOT in the whitelist, with an NCBI family/order so
a human can decide whether it is a real vector worth adding.

Read-only: writes nothing.
"""
import collections
import json
import re
import sys
from pathlib import Path

import vipmine as V

HERE = Path(__file__).resolve().parent
CACHE = HERE / "cache"

VERB = re.compile(
    r"\b(?:transmitted|transmits|transmit|transmission|vectored|mediated|inoculated|"
    r"spread)\w*\s+(?:by|with|via|through)\s+(?:the\s+|a\s+|an\s+)?"
    r"(?:adults?\s+of\s+)?([A-Z][a-z]{2,})\s+([a-z][a-z\-]{3,})\b")
STOP = set("""virus viruses plant plants leaf leaves root roots seed seeds insect insects
test tests assay assays study studies field fields sample samples isolate isolates strain
strain aphid aphids plant host hosts aphids whitefly thrips mite mites beetle beetles
nematode nematodes fungus fungi vector vectors infection infections""".split())


def main():
    counts = collections.Counter()
    genus_seen = collections.Counter()
    n_text = 0
    for f in sorted(CACHE.glob("ft_*.json")):
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
        except Exception:
            continue
        txt = d.get("text") or ""
        if not txt:
            continue
        n_text += 1
        for m in VERB.finditer(txt):
            g, s = m.group(1), m.group(2)
            if s.lower() in STOP:
                continue
            genus_seen[g] += 1
            if g not in V.VECTOR_GENERA:
                counts["%s %s" % (g, s)] += 1
    print("full texts scanned: %d" % n_text)
    print("distinct binomials outside the whitelist: %d" % len(counts))
    print()
    print("%-34s %5s  %s" % ("binomial", "n", "genus already in whitelist?"))
    for b, n in counts.most_common(60):
        g = b.split()[0]
        print("%-34s %5d  %s" % (b, n, "no"))
    print()
    print("--- most frequent genera (all) ---")
    for g, n in genus_seen.most_common(40):
        print("%-24s %5d  %s" % (g, n, "IN" if g in V.VECTOR_GENERA else "OUT"))


if __name__ == "__main__":
    sys.exit(main())
