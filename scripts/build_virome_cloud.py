#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Build the homepage virome cloud dataset.

Source of truth is the same index that powers the global search box
(data/site/global_search_index.json, produced by build_global_index.py).
Keeping one source means a cloud click can hand the same term to the
existing search without a second name-mapping layer.

Output: data/site/virome_cloud.json

  {"t": "virus|family|host", "n": label, "w": weight,
   "s": existing sublabel, "u": primary url, "c": per-module counts}

Weights:
  virus  -> full sequence records (falls back to reference records * 10)
  family -> species count parsed from the search sublabel
  host   -> EVE loci parsed from the search sublabel

Usage: python scripts/build_virome_cloud.py [--top-virus 140] [--top-host 80]
"""
from __future__ import annotations

import argparse
import datetime as _dt
import json
import os
import re
import sys
import urllib.parse

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "data", "site", "global_search_index.json")
DST = os.path.join(ROOT, "data", "site", "virome_cloud.json")
# 媒介词云：src/tools/plant_insect 的病毒×媒介合并库（实验验证 + WUR 文献补充）
VEC = os.path.join(ROOT, "src/tools/plant_insect", "virus_vector_merged.json")

_NUM = re.compile(r"([\d,]+)")


def _num(text: str, default: int = 0) -> int:
    m = _NUM.search(text or "")
    return int(m.group(1).replace(",", "")) if m else default


def _family(sublabel: str) -> str:
    return (sublabel or "").split("·")[0].strip()


def _vectors() -> list:
    """媒介词条：名字 -> 权重（该媒介传的病毒种数）。
    来源 virus_vector_merged.json 的 viruses[].vectors（实验验证 + WUR 文献）。"""
    out = []
    try:
        with open(VEC, encoding="utf-8") as fh:
            data = json.load(fh)
    except OSError:
        return out
    count, example = {}, {}
    for v in data.get("viruses", []):
        vn = (v.get("canonical_name") or "").strip()
        for name in (v.get("vectors") or []):
            nm = str(name).strip()
            if not nm or nm.lower() in ("unknown", "?", "n/a"):
                continue
            count[nm] = count.get(nm, 0) + 1
            example.setdefault(nm, vn)
    for nm, cnt in count.items():
        if cnt <= 0:
            continue
        ex = example.get(nm) or ""
        out.append({
            "t": "vector", "n": nm, "w": cnt,
            "s": "%d viruses · e.g. %s" % (cnt, ex),
            "u": "/relations/?q=" + urllib.parse.quote(nm) + "#vector",
        })
    return out


def build(top_virus: int = 140, top_host: int = 80, top_vector: int = 40) -> dict:
    with open(SRC, encoding="utf-8") as fh:
        payload = json.load(fh)
    records = payload.get("records") or []

    viruses, families, hosts = [], [], []
    for rec in records:
        t = rec.get("t")
        name = (rec.get("n") or "").strip()
        sub = (rec.get("s") or "").strip()
        url = (rec.get("u") or "").strip()
        if not name or not url:
            continue
        if t == "virus":
            counts = rec.get("c") or {}
            weight = int(counts.get("full") or 0) or int(counts.get("ref") or 0) * 10
            if weight <= 0:
                continue
            viruses.append({
                "t": "virus", "n": name, "w": weight, "s": sub, "u": url,
                "f": _family(sub), "c": counts, "x": rec.get("x") or {},
            })
        elif t == "family":
            weight = _num(sub)
            if weight <= 0:
                continue
            families.append({"t": "family", "n": name, "w": weight, "s": sub, "u": url})
        elif t == "host":
            if name in ("?", "unknown", ""):
                continue
            weight = _num(sub)
            if weight <= 0:
                continue
            hosts.append({"t": "host", "n": name, "w": weight, "s": sub, "u": url})

    viruses.sort(key=lambda r: (-r["w"], r["n"].lower()))
    families.sort(key=lambda r: (-r["w"], r["n"].lower()))
    hosts.sort(key=lambda r: (-r["w"], r["n"].lower()))
    vectors = _vectors()
    vectors.sort(key=lambda r: (-r["w"], r["n"].lower()))

    terms = viruses[:top_virus] + families + hosts[:top_host] + vectors[:top_vector]
    return {
        "generated": _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "source": "data/site/global_search_index.json + src/tools/plant_insect/virus_vector_merged.json",
        "counts": {
            "virus": len(viruses[:top_virus]),
            "vector": len(vectors[:top_vector]),
            "family": len(families),
            "host": len(hosts[:top_host]),
        },
        "terms": terms,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--top-virus", type=int, default=140)
    ap.add_argument("--top-host", type=int, default=80)
    ap.add_argument("--top-vector", type=int, default=40)
    args = ap.parse_args()
    data = build(args.top_virus, args.top_host, args.top_vector)
    tmp = DST + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(data, fh, ensure_ascii=False, separators=(",", ":"))
    os.replace(tmp, DST)
    print("wrote %s: %s" % (DST, data["counts"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
