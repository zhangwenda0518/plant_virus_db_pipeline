# -*- coding: utf-8 -*-
"""Show every sentence that names a virus and what the binder decided about it.

Usage: python _why.py "Beet curly top Iran virus"
Matches the hits record by search_name OR by any alias, so a differently spaced name
still lands on its record.
"""
import glob
import io
import json
import os
import re
import sys

import vipmine as V

HERE = os.path.dirname(os.path.abspath(__file__))
WANT = " ".join(sys.argv[1:]).lower().strip()
ANY_VEC = re.compile(r"\b(?:aphids?|whitefl\w*|thrips?|leafhoppers?|planthoppers?|mealybugs?|"
                     r"beetles?|weevils?|mites?|eriophyids?|nematodes?|psyllids?|Olpidium|"
                     r"Polymyxa|Spongospora|Brevipalpus|Aceria|Xiphinema|Longidorus)\b", re.I)


def load():
    for p in sorted(glob.glob(os.path.join(HERE, "hits", "hits_*.jsonl"))):
        for line in io.open(p, encoding="utf-8", errors="replace"):
            try:
                rec = json.loads(line)
            except ValueError:
                continue
            cand = [rec.get("search_name") or ""]
            cand += [a.strip() for a in re.split(r"[|;]", rec.get("common_names") or "")]
            cand += list(rec.get("abbrevs") or [])
            if any(WANT == c.lower().strip() for c in cand):
                return rec
    return None


def main():
    rec = load()
    if not rec:
        print("no hits record for", WANT)
        return
    names = [n.strip() for n in (rec.get("common_names") or "").split("|") if n.strip()]
    names += [a.strip() for a in (rec.get("abbrevs") or "").split(";") if a.strip()]
    names.append(rec.get("search_name"))
    terms = V.alias_terms(names)
    hits = rec.get("hits") or []
    print("record: %s | hits %d | terms %s"
          % (rec.get("search_name"), len(hits), [t for _, t in terms]))
    for h in hits:
        ft = V.epmc_fulltext(h["pmcid"]) if h.get("pmcid") else ""
        if len(ft) < 200:
            continue
        for sent in V.sents(ft):
            if not V.has_name(sent, terms):
                continue
            if not (V.TRANSMIT_REL.search(sent) or ANY_VEC.search(sent)):
                continue
            sv, gv = V.clause_bind(sent, terms, names)
            print("\n  %s%s" % ("BIND " if (sv or gv) else "drop ", sent.strip()[:220]))
            print("     ->", sv, gv)


if __name__ == "__main__":
    main()
