#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Harvest Chinese virus-name aliases from Wikidata into a TSV.

Pulls every taxon that carries an NCBI taxonomy id (P685) plus a scientific
name (P225) and keeps the zh-family labels/aliases of those whose scientific
name resolves against docs/data/virus_aliases.json. The output feeds the
shared alias builder next to the curated table:

    docs/data/virus_names_zh_wikidata.tsv  (zh_name, zh_alias, en_name, note)

so every search box gets Chinese input without any runtime Wikidata call
(query.wikidata.org is unreachable from mainland servers — harvest here).

Run:  python scripts/build_virus_zh_names_wikidata.py
Then: python scripts/build_virus_alias_index.py
"""
from __future__ import annotations

import collections
import csv
import json
import os
import sys
import urllib.parse
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from scripts.build_virus_alias_index import norm  # noqa: E402

OUT = os.path.join(ROOT, "docs", "data", "virus_names_zh_wikidata.tsv")
WDQS = "https://query.wikidata.org/sparql"
UA = "plant-virus-db-zh-harvest/1.0 (local research build; one-off harvest)"

# zh label preference: simplified mainland first, traditional kept as alias.
_LANG_ORDER = ("zh", "zh-cn", "zh-sg", "zh-hans", "zh-my", "zh-hant", "zh-tw", "zh-hk", "zh-mo")

_SELECT = """
SELECT ?item ?sci ?lang ?zh WHERE {
  VALUES ?sci { %s }
  ?item wdt:P685 ?taxid .
  ?item wdt:P225 ?sci .
  { ?item rdfs:label ?zh } UNION { ?item skos:altLabel ?zh }
  FILTER(LANG(?zh) IN ("zh","zh-cn","zh-sg","zh-hans","zh-my","zh-hant","zh-tw","zh-hk","zh-mo"))
  BIND(LANG(?zh) AS ?lang)
}
"""
# Full WDQS scans transfer multi-MB JSON and get cut off by this network;
# batch the local vocabulary instead: many small requests that survive.
_BATCH = 250


def _run(query, tries=5):
    # POST per the SPARQL protocol: long VALUES batches blow up GET URLs
    # (414) and the local network keeps truncating long GET transfers.
    body = urllib.parse.urlencode({"query": query, "format": "json"}).encode()
    last = None
    for attempt in range(tries):
        try:
            req = urllib.request.Request(
                WDQS, data=body,
                headers={**{"User-Agent": UA},
                         "Content-Type": "application/x-www-form-urlencoded",
                         "Accept": "application/sparql-results+json"})
            with urllib.request.urlopen(req, timeout=120) as resp:
                # strict=False: some zh labels embed raw control characters
                return json.loads(resp.read(), strict=False)
        except Exception as exc:  # noqa: BLE001 - retry transient WDQS failures
            last = exc
    raise RuntimeError(f"WDQS failed after {tries} tries: {last}")


def _bindings_to_rows(bindings):
    out = []
    for b in bindings:
        out.append({
            "qid": b["item"]["value"].rsplit("/", 1)[-1],
            "sci": b["sci"]["value"],
            "lang": b["lang"]["value"],
            "zh": b["zh"]["value"],
        })
    return out


def fetch_rows(names):
    """Rows for every local spelling that Wikidata carries as P225."""
    out = []
    for start in range(0, len(names), _BATCH):
        chunk = names[start:start + _BATCH]
        values = " ".join('"%s"' % n.replace('"', "'") for n in chunk)
        try:
            data = _run(_SELECT % values)
        except RuntimeError as exc:  # noqa: PERF203 - keep going, report at end
            print(f"  batch {start // _BATCH}: {exc}", file=sys.stderr)
            continue
        out.extend(_bindings_to_rows(data.get("results", {}).get("bindings", [])))
    return out


def main():
    # Local resolvable spellings: scientific names already known to the alias index.
    with open(os.path.join(ROOT, "docs", "data", "virus_aliases.json"), encoding="utf-8") as fh:
        idx = json.load(fh)
    known = {norm(c) for c in idx.get("canon") or [] if norm(c)}
    known |= {k for k in (idx.get("alias") or {})}

    # Vocabulary to ask for: the index's canonical spellings (Wikidata keeps
    # scientific names under P225; most ICTV species land here either as the
    # old English species name or the newer Latin binomial).
    vocab = [c for c in (idx.get("canon") or []) if c and len(c) < 90]
    rows = fetch_rows(vocab)
    print(f"wikidata zh rows fetched: {len(rows)}")

    # group by qid; keep the species whose P225 spelling we can resolve
    per_item = collections.defaultdict(lambda: {"sci": "", "alts": []})
    for r in rows:
        if not any("\u4e00" <= c <= "\u9fff" for c in r["zh"]):
            continue
        if len(r["zh"]) > 60:
            continue
        it = per_item[r["qid"]]
        it["sci"] = r["sci"]
        it["alts"].append(r)
    # labels (rdfs) and aliases (skos) land in one bucket; the primary zh
    # spelling is decided purely by _LANG_ORDER.
    doc = {}
    for qid, it in per_item.items():
        en = (it["sci"] or "").strip()
        if norm(en) not in known:
            continue
        spellings = {}
        for r in it["alts"]:
            spellings.setdefault(r["zh"], r["lang"])
        if not spellings:
            continue
        ordered = sorted(spellings.items(),
                         key=lambda kv: _LANG_ORDER.index(kv[1]) if kv[1] in _LANG_ORDER else 99)
        zh_name = ordered[0][0]
        alts = [z for z, _ in ordered[1:]]
        doc[qid] = (zh_name, alts, en)

    tmp = OUT + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh, delimiter="\t", lineterminator="\n")
        w.writerow(["zh_name", "zh_alias", "en_name", "note"])
        for qid in sorted(doc):
            zh_name, alts, en = doc[qid]
            w.writerow([zh_name, "; ".join(dict.fromkeys(alts)), en, "wikidata:" + qid])
    os.replace(tmp, OUT)
    print(f"wrote {OUT}: {len(doc)} species, "
          f"{sum(len(a) for _, a, _ in doc.values())} extra zh spellings")


if __name__ == "__main__":
    sys.exit(main())
