#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Local RAG supplement from the Postgres corpus (no external search).

The RAG stack's Qdrant storage on this machine has no collection, but the
Postgres side is live: neblab/pv_chunks (20,010 chunks: PubMed, OpenAlex, ICTV,
ViralZone, plant-insect). This script retrieves chunks per gap virus and extracts
hosts / symptoms / tissue from sentences that actually name the virus.

Output: data/site/rag_supplement.json
  {meta:{...}, viruses:{<key>:{display,hosts,symptoms,parts,source:"RAG_postgres",
   confidence:"medium", url, urls, quotes}}}

Priority when merging: DPV_text > RAG_postgres > DeepSeek_search.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from collections import Counter

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import build_gap_supplement as G  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "data", "site")


def load_chunks():
    import psycopg2
    conn = psycopg2.connect(dbname="neblab", user="neblab", password=os.environ["PVDB_PG_PASSWORD"],
                            host="127.0.0.1", port=5432)
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT id, source_type, text FROM pv_chunks")
            rows = cur.fetchall()
    finally:
        conn.close()
    return [(rid, st, txt, G.norm(txt)) for rid, st, txt in rows if txt]


def rag_profile(name, chunks, host_set, host_genera, max_chunks=40):
    needle = G.norm(name)
    if not needle:
        return None
    hosts, sym, tis, urls, quotes = [], [], [], [], []
    hits = 0
    for rid, st, text, ntext in chunks:
        if not G.contains_name(ntext, needle):
            continue
        hits += 1
        sent = [s for s in G.sentences(text) if G.contains_name(s, needle)]
        if not sent:
            continue
        blob = " ".join(sent)
        h = G.extract_hosts(blob, host_set, host_genera, strict=True)
        s, t = G.extract_terms(blob)
        for x in h:
            if x not in hosts:
                hosts.append(x)
        for x in s:
            if x not in sym:
                sym.append(x)
        for x in t:
            if x not in tis:
                tis.append(x)
        url = "postgres://pv_chunks/%s" % rid
        if url not in urls:
            urls.append(url)
        q = G.quotes_for(blob, h, s, t, limit=1)
        for x in q:
            if x not in quotes:
                quotes.append(x)
        if hits >= max_chunks:
            break
    if not (hosts or sym or tis):
        return None
    return {
        "display": name,
        "hosts": hosts[:8],
        "symptoms": sym[:10],
        "parts": tis[:6],
        "source": "RAG_postgres",
        "confidence": "medium",
        "url": urls[0] if urls else "",
        "urls": urls[:3],
        "dpv_no": "",
        "quotes": quotes[:2],
        "rag_chunks": hits,
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=0, help="only first N gap names (pilot)")
    args = ap.parse_args()

    recs, entries, idx, host_set, host_genera = G.load_inputs()
    names, freq = G.gap_names(recs)

    existing_path = os.path.join(DATA, "gap_supplement.json")
    existing = {}
    if os.path.exists(existing_path):
        try:
            existing = (json.load(open(existing_path, encoding="utf-8")).get("viruses") or {})
        except Exception:
            existing = {}
    dpv_keys = {k for k, v in existing.items() if v.get("source") == "DPV_text"}

    todo = [(k, v) for k, v in names.items() if k not in dpv_keys]
    todo.sort(key=lambda kv: (-freq.get(kv[0], 0), kv[1]))
    if args.limit:
        todo = todo[:args.limit]
    print("loading postgres chunks ...", flush=True)
    chunks = load_chunks()
    print("chunks: %d | gap names to query: %d | DPV already covered: %d"
          % (len(chunks), len(todo), len(dpv_keys)), flush=True)

    out, errors = {}, []
    for i, (k, name) in enumerate(todo, 1):
        prof = rag_profile(name, chunks, host_set, host_genera)
        if prof:
            out[k] = prof
        if i % 50 == 0:
            print("  [%d/%d] profiles %d" % (i, len(todo), len(out)), flush=True)

    meta = {"source": "postgres:neblab/pv_chunks", "chunks": len(chunks),
            "queried": len(todo), "profiles": len(out), "errors": errors}
    path = os.path.join(DATA, "rag_supplement.json")
    with open(path, "w", encoding="utf-8") as fh:
        json.dump({"meta": meta, "viruses": out}, fh, ensure_ascii=False,
                  separators=(",", ":"))
    print("wrote %s (%.1f KB) | profiles %d / queried %d"
          % (path, os.path.getsize(path) / 1024, len(out), len(todo)))


if __name__ == "__main__":
    sys.exit(main())
