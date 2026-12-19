#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Build a virus-level gap supplement from local DPV text (+ optional DeepSeek).

Why
---
After the record merge, some rows still lack host / symptoms / tissue:
  - 364 records without host
  - 187 without symptoms (before V/I fallbacks)
  - 615 without tissue
  - 1,359 PVDCDB rows without host

Two free/local sources are already in the repo:
  data/site/dpv_descriptions.json          363 DPV datasheets, sectioned
  data/site/host_analysis/virus_host_range.tsv + host_name_bridge.tsv

This script extracts, per gap virus:
  hosts   Latin binomials from the DPV "Host Range and Symptomatology" section,
          validated against the host vocabulary
  symptoms / parts  keyword hits in Host Range / Main Diseases / figure captions
  source  "DPV_text" (or "DeepSeek_search" with --deepseek N)
  quotes + url + dpv_no

Output: data/site/gap_supplement.json
  {meta:{...}, viruses:{<normalised name>:{display,hosts,symptoms,parts,source,url,dpv_no,quotes,confidence}}}

The page uses it as a fallback between same-virus records (V) and name
inference (I); tokens are tagged T (DPV text) or S (search).
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import re
import sys
import time
import urllib.request
from collections import Counter

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "data", "site")


def norm(s):
    return re.sub(r"[^a-z0-9]+", " ", str(s or "").lower()).strip()


# --- keyword maps (same semantics as the page's inferName) -------------------
SYM = {
    "brown": "brown", "browning": "brown", "rugose": "rugose", "rugosity": "rugose",
    "wrinkled": "rugose", "wrinkling": "rugose", "mosaic": "mosaic", "mottle": "mottle",
    "mottled": "mottle", "mottling": "mottle", "yellow": "yellowing", "yellowing": "yellowing",
    "chlorosis": "chlorosis", "chlorotic": "chlorosis", "necrosis": "necrosis",
    "necrotic": "necrosis", "ringspot": "ringspot", "spot": "spot", "spots": "spot",
    "spotting": "spot", "blotch": "blotch", "streak": "streak", "stripe": "stripe",
    "stripes": "stripe", "curl": "leaf curl", "curling": "leaf curl", "roll": "leaf roll",
    "rolling": "leaf roll", "stunt": "stunting", "stunting": "stunting", "dwarf": "dwarfing",
    "dwarfing": "dwarfing", "wilt": "wilting", "wilting": "wilting", "rot": "rot",
    "blister": "blistering", "blistering": "blistering", "puckering": "puckering",
    "enation": "enation", "shoestring": "shoestring", "malformation": "malformation",
    "distortion": "malformation", "deformity": "malformation", "decline": "decline",
    "dieback": "dieback", "bronzing": "bronzing", "reddening": "reddening",
    "scorch": "scorch", "canker": "canker", "gall": "gall", "etch": "etch",
    "latent": "latent", "symptomless": "latent", "pitting": "stem pitting",
}
TIS = {
    "fruit": "fruit", "fruits": "fruit", "berry": "fruit", "berries": "fruit",
    "leaf": "leaf", "leaves": "leaf", "foliage": "leaf", "foliar": "leaf",
    "vein": "leaf", "veins": "leaf", "stem": "stem", "stems": "stem", "bark": "stem",
    "root": "root", "roots": "root", "crown": "root", "corm": "root", "rhizome": "root",
    "seed": "seed", "seeds": "seed", "kernel": "seed", "flower": "flower",
    "flowers": "flower", "bud": "bud", "buds": "bud", "tuber": "tuber", "tubers": "tuber",
    "bulb": "bulb", "shoot": "shoot", "shoots": "shoot", "pod": "pod", "pods": "pod",
    "grain": "grain", "ear": "grain", "panicle": "grain", "seedling": "seedling",
    "plant": "whole plant", "plants": "whole plant",
}
SYM_PHRASE = {
    "bunchy top": "bunchy top", "big bud": "big bud", "vein clearing": "vein clearing",
    "vein banding": "vein banding", "line pattern": "line pattern", "oak leaf": "oak leaf",
    "fern leaf": "fern leaf", "yellow spot": "yellow spot",
    "seed discoloration": "seed discoloration", "stem pitting": "stem pitting",
    "fruit malformation": "fruit malformation", "mosaic mottle": "mosaic mottle",
}
TIS_PHRASE = {"whole plant": "whole plant", "root system": "root"}
SYM_ZH = {
    "褐色": "brown", "褐变": "brown", "皱缩": "rugose", "粗糙": "rugose", "花叶": "mosaic",
    "斑驳": "mottle", "黄化": "yellowing", "褪绿": "chlorosis", "坏死": "necrosis",
    "环斑": "ringspot", "斑点": "spot", "条斑": "streak", "条纹": "stripe",
    "曲叶": "leaf curl", "卷叶": "leaf curl", "矮化": "dwarfing", "矮缩": "stunting",
    "萎蔫": "wilting", "腐烂": "rot", "疱斑": "blistering", "明脉": "vein clearing",
    "脉带": "vein banding", "耳突": "enation", "线叶": "shoestring", "畸形": "malformation",
}
TIS_ZH = {
    "果实": "fruit", "果面": "fruit", "浆果": "fruit", "叶片": "leaf", "叶面": "leaf",
    "茎": "stem", "根": "root", "种子": "seed", "花": "flower", "芽": "bud",
    "块茎": "tuber", "鳞茎": "bulb", "新梢": "shoot", "荚": "pod", "穗": "grain",
    "整株": "whole plant", "全株": "whole plant", "幼苗": "seedling",
}
STOP_HOST_WORDS = {
    "virus", "viroid", "spp", "sp", "var", "subsp", "cv", "cf",
    "species", "production", "strain", "tungro", "potexvirus", "badnavirus",
    "vitivirus", "associated", "cells", "are", "give", "isolate", "isolates",
    "genome", "protein", "sequence", "rna", "dna", "plants", "plant", "host",
}


def extract_terms(text):
    low = str(text or "").lower()
    sym, tis = [], []
    for w in re.findall(r"[a-z]+", low):
        v = SYM.get(w)
        if v and v not in sym:
            sym.append(v)
        v = TIS.get(w)
        if v and v not in tis:
            tis.append(v)
    for p, v in SYM_PHRASE.items():
        if p in low and v not in sym:
            sym.append(v)
    for p, v in TIS_PHRASE.items():
        if p in low and v not in tis:
            tis.append(v)
    for k, v in SYM_ZH.items():
        if k in text and v not in sym:
            sym.append(v)
    for k, v in TIS_ZH.items():
        if k in text and v not in tis:
            tis.append(v)
    return sym, tis


HOST_RE = re.compile(r"\b([A-Z][a-z]{2,})\s+([a-z][a-z-]{2,})\b")


def extract_hosts(text, host_set, host_genera, strict=False):
    out = []
    for a, b in HOST_RE.findall(text or ""):
        if b in STOP_HOST_WORDS or b in SYM or b in TIS:
            continue
        if a.lower().endswith("aceae") or "virus" in a.lower() or "viroid" in a.lower():
            continue
        name = f"{a} {b}"
        if strict:
            ok = name.lower() in host_set
        else:
            ok = name.lower() in host_set or a.lower() in host_genera
        if ok and name not in out:
            out.append(name)
    return out


def sentences(text):
    return re.split(r"(?<=[.!?])\s+", re.sub(r"\s+", " ", str(text or "")))


def quotes_for(text, hosts, sym, tis, limit=2):
    keys = [h.split()[0].lower() for h in hosts] + sym + tis
    out = []
    for s in sentences(text):
        low = s.lower()
        if any(k and k in low for k in keys):
            s = s.strip()
            if len(s) > 260:
                s = s[:257] + "..."
            if s not in out:
                out.append(s)
        if len(out) >= limit:
            break
    return out


def load_inputs():
    recs = json.load(open(os.path.join(DATA, "symptom_records.json"), encoding="utf-8"))
    dpv = json.load(open(os.path.join(DATA, "dpv_descriptions.json"), encoding="utf-8"))
    entries = dpv.get("entries") or {}
    idx = {}
    for slug, e in entries.items():
        for x in [e.get("species")] + (e.get("aliases") or []):
            k = norm(x)
            if k:
                idx.setdefault(k, slug)

    host_set, host_genera = set(), set()
    hr = os.path.join(DATA, "host_analysis", "virus_host_range.tsv")
    if os.path.exists(hr):
        with open(hr, encoding="utf-8", newline="") as fh:
            for row in csv.DictReader(fh, delimiter="\t"):
                for h in (row.get("Host_List") or "").split(";"):
                    h = h.strip()
                    if not h:
                        continue
                    host_set.add(h.lower())
                    host_genera.add(h.split()[0].lower())
    bridge = os.path.join(DATA, "host_analysis", "host_name_bridge.tsv")
    if os.path.exists(bridge):
        with open(bridge, encoding="utf-8", newline="") as fh:
            for row in csv.DictReader(fh, delimiter="\t"):
                h = (row.get("resolved_host") or "").strip()
                if h:
                    host_set.add(h.lower())
                    host_genera.add(h.split()[0].lower())
    return recs, entries, idx, host_set, host_genera


def gap_names(recs):
    def has(s):
        return bool(str(s or "").strip())
    names, freq = {}, {}
    for r in recs:
        if not (has(r.get("host_latin")) or has(r.get("host_cn")) or
                has(r.get("symptoms_std")) or has(r.get("symptoms")) or
                has(r.get("parts_std")) or has(r.get("parts"))):
            continue
        missing = (not (has(r.get("host_latin")) or has(r.get("host_cn"))) or
                   not has(r.get("symptoms_std") or r.get("symptoms")) or
                   not has(r.get("parts_std") or r.get("parts")))
        if not missing:
            continue
        for x in (r.get("display"), r.get("canon"), r.get("virus")):
            if x:
                k = norm(x)
                names.setdefault(k, x)
                freq[k] = freq.get(k, 0) + 1
    return names, freq


QUERY_STOP_PREFIX = (
    "aggregates ", "alanine ", "and ", "the ", "a ", "an ", "of ", "in ",
    "on ", "by ", "to ", "for ", "with ", "from ", "this ", "these ", "both ",
    "only ", "following ", "unidentified ", "unknown ",
)
QUERY_STOP_WORDS = (
    "scanning", "recombinant", "isolate", "sequence", "genome", "protein",
    "gene", "primer", "antibod", "detection", "aggregate",
)


def is_queryable(name):
    low = str(name or "").strip().lower()
    if len(low) < 4:
        return False
    if low.startswith(QUERY_STOP_PREFIX):
        return False
    return not any(w in low for w in QUERY_STOP_WORDS)


def dpv_profile(name, entries, idx, host_set, host_genera):
    slug = idx.get(norm(name))
    if not slug:
        return None
    e = entries.get(slug) or {}
    sections = e.get("sections") or []
    host_text, main_text = "", ""
    for s in sections:
        t = (s.get("title") or "").lower()
        if "host range" in t:
            host_text += " " + (s.get("text") or "")
        elif "main diseases" in t:
            main_text += " " + (s.get("text") or "")
    figs = " ".join((f.get("caption") or "") for f in (e.get("figures") or []))
    main_text = host_text + " " + main_text + " " + figs
    hosts = extract_hosts(host_text, host_set, host_genera)[:12]
    sym, tis = extract_terms(main_text)
    if not (hosts or sym or tis):
        return None
    return {
        "display": e.get("species") or name,
        "hosts": hosts,
        "symptoms": sym[:12],
        "parts": tis[:8],
        "source": "DPV_text",
        "confidence": "dpv",
        "url": e.get("url") or "",
        "dpv_no": e.get("dpv_no") or "",
        "quotes": quotes_for(main_text, hosts, sym, tis),
    }


def contains_name(text, needle):
    if not needle:
        return False
    return (" " + needle + " ") in (" " + norm(text) + " ")


def deepseek_profile(name, key, host_set, host_genera, query=None):
    query = query or ("%s symptoms host range" % name)
    req = urllib.request.Request(
        "https://api.deepseek.com/v1/tools/search",
        data=json.dumps({"query": query, "max_results": 5}).encode(),
        headers={"Authorization": "Bearer " + key, "Content-Type": "application/json"},
    )
    try:
        data = None
        last_exc = None
        for attempt in range(3):
            try:
                with urllib.request.urlopen(req, timeout=40) as r:
                    data = json.loads(r.read().decode())
                break
            except Exception as exc:
                last_exc = exc
                if attempt < 2:
                    time.sleep(4 * (attempt + 1))
        if data is None:
            return {"error": str(last_exc)[:160]}
    except Exception as exc:
        return {"error": str(exc)[:160]}
    results = data.get("results") or []
    hosts, sym, tis, urls, quotes = [], [], [], [], []
    needle = norm(name)
    name_hit = False
    for item in results:
        summary = item.get("summary") or ""
        title = item.get("title") or ""
        combined = title + " " + summary
        matched = contains_name(combined, needle)
        if matched:
            name_hit = True
        else:
            words = needle.split()
            if not words or sum(1 for w in words if w in norm(combined)) < max(2, len(words) // 2):
                continue
        h = extract_hosts(summary, host_set, host_genera, strict=True)
        sent = [s for s in sentences(summary) if contains_name(s, needle)]
        if not sent and h:
            sent = [s for s in sentences(summary) if any(x.lower() in s.lower() for x in h)]
        if not sent:
            continue
        text = " ".join(sent)
        s, t = extract_terms(text)
        for x in h:
            if x not in hosts:
                hosts.append(x)
        for x in s:
            if x not in sym:
                sym.append(x)
        for x in t:
            if x not in tis:
                tis.append(x)
        if item.get("url") and item["url"] not in urls:
            urls.append(item["url"])
        q = quotes_for(text, h, s, t, limit=1)
        for x in q:
            if x not in quotes:
                quotes.append(x)
    if not (hosts or sym or tis) or not name_hit:
        return None
    return {
        "display": name,
        "hosts": hosts[:8],
        "symptoms": sym[:10],
        "parts": tis[:6],
        "source": "DeepSeek_search",
        "confidence": "medium",
        "url": urls[0] if urls else "",
        "urls": urls[:3],
        "dpv_no": "",
        "quotes": quotes[:2],
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--deepseek", type=int, default=0,
                    help="also query DeepSeek for N names not covered by DPV")
    ap.add_argument("--sleep", type=float, default=1.2)
    ap.add_argument("--alt", action="store_true",
                    help="retry with alternative query templates (for names that failed once)")
    ap.add_argument("--retry-errors", action="store_true",
                    help="only retry names recorded in meta.errors")
    args = ap.parse_args()

    recs, entries, idx, host_set, host_genera = load_inputs()
    names, freq = gap_names(recs)
    path = os.path.join(DATA, "gap_supplement.json")
    existing = {}
    if os.path.exists(path):
        try:
            existing = (json.load(open(path, encoding="utf-8")).get("viruses") or {})
        except Exception:
            existing = {}
    out = dict(existing)
    meta = {"gap_names": len(names), "dpv": 0, "deepseek": 0, "errors": []}
    for k, name in names.items():
        prof = dpv_profile(name, entries, idx, host_set, host_genera)
        if prof:
            out[k] = prof
    meta["dpv"] = sum(1 for x in out.values() if x.get("source") == "DPV_text")
    meta["deepseek"] = sum(1 for x in out.values() if x.get("source") == "DeepSeek_search")
    print("DPV profiles: %d | existing DeepSeek: %d | gap names: %d"
          % (meta["dpv"], meta["deepseek"], len(names)))

    def save():
        payload = {"meta": meta, "viruses": out}
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, ensure_ascii=False, separators=(",", ":"))
        os.replace(tmp, path)

    if args.deepseek:
        key = ""
        src = os.path.join(ROOT, "src/knowledge/symptom_harvest", "harvest_symptoms.py")
        if os.path.exists(src):
            m = re.search(r"DEFAULT_KEY\s*=\s*['\"]([^'\"]+)", open(src, encoding="utf-8").read())
            key = m.group(1) if m else ""
        if not key:
            print("no DeepSeek key found; skipping search layer")
        else:
            if args.retry_errors:
                prev = (json.load(open(path, encoding="utf-8")).get("meta") or {}).get("errors") or []
                todo, seen = [], set()
                for e in prev:
                    k = norm(e.get("name") or "")
                    if k and k in names and k not in out and k not in seen:
                        todo.append((k, names[k]))
                        seen.add(k)
                todo.sort(key=lambda kv: (-freq.get(kv[0], 0), kv[1]))
                meta["errors"] = []
                print("retrying %d error names" % len(todo), flush=True)
            else:
                todo = [(k, v) for k, v in names.items() if k not in out and is_queryable(v)]
                todo.sort(key=lambda kv: (-freq.get(kv[0], 0), kv[1]))
            meta["queryable"] = len(todo)
            print("DeepSeek queue: %d names (existing profiles are skipped)" % len(todo), flush=True)
            for i, (k, name) in enumerate(todo[:args.deepseek], 1):
                queries = ["%s symptoms host range" % name]
                if args.alt:
                    queries = ['"%s" virus symptoms host range' % name,
                               '"%s" symptomatology host range' % name]
                prof = None
                for q in queries:
                    prof = deepseek_profile(name, key, host_set, host_genera, query=q)
                    if prof and "error" not in prof:
                        break
                    if prof and "error" in prof:
                        break
                if prof and "error" not in prof:
                    out[k] = prof
                elif prof and "error" in prof:
                    meta["errors"].append({"name": name, "error": prof["error"]})
                print("  [%d/%d] %s -> %s" % (i, min(args.deepseek, len(todo)), name,
                                              (prof or {}).get("source", "none")), flush=True)
                if i % 25 == 0:
                    meta["deepseek"] = sum(1 for x in out.values() if x.get("source") == "DeepSeek_search")
                    save()
                    print("  ... saved (%d profiles)" % len(out), flush=True)
                time.sleep(args.sleep)

    meta["dpv"] = sum(1 for x in out.values() if x.get("source") == "DPV_text")
    meta["deepseek"] = sum(1 for x in out.values() if x.get("source") == "DeepSeek_search")
    save()
    print("wrote %s (%.1f KB) | DPV %d | DeepSeek %d"
          % (path, os.path.getsize(path) / 1024, meta["dpv"], meta["deepseek"]))


if __name__ == "__main__":
    sys.exit(main())
