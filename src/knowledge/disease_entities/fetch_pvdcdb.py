#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Harvest PVDCDB (PlantVirDisConDB) symptom layer into a local cache.

PVDCDB is a Vue SPA at https://dpai.ccnu.edu.cn/PVDCDB/ backed by a CodeIgniter
JSON API at ``/PVDCDB/api/``.  The frontend posts ``current_page`` /
``page_size`` / ``keywords`` / ``is_show`` to ``*_full/get_public_data_list``.

Endpoints used here:
    POST integrated_disease_full/get_public_data_list           4,831 diseases
    POST integrated_disease_symptom_relations/get_public_data_list 4,870 links
    POST integrated_virus_disease_relations/get_public_data_list  12,937 links

There is **no** symptom entity endpoint and **no** prose symptom description in
the API: the symptom layer is 15 standardized classes plus name-rule-derived
disease links.  That is exactly what gets stored; the absence is recorded in
the manifest so the builder can state it.

Notes
-----
* A browser-like User-Agent is required; bare urllib gets HTTP 403.
* ``page_size=5000`` is honoured by the server (larger pages time out).
* Everything is cached under ``src/knowledge/disease_entities/data/pvdcdb/raw/``.

Usage
-----
    python src/knowledge/disease_entities/fetch_pvdcdb.py
    python src/knowledge/disease_entities/fetch_pvdcdb.py --refresh
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1].parent.parent
RAW = ROOT / "src/knowledge/disease_entities" / "data" / "pvdcdb" / "raw"
MANIFEST = RAW / "manifest.json"

BASE = "https://dpai.ccnu.edu.cn/PVDCDB"
API = BASE + "/api/"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")
TIMEOUT = 120
PAGE_SIZE = 5000
RETRIES = 3

ENDPOINTS = {
    "diseases": "integrated_disease_full/get_public_data_list",
    "disease_symptom": "integrated_disease_symptom_relations/get_public_data_list",
    "virus_disease": "integrated_virus_disease_relations/get_public_data_list",
}


def _post(path: str, body: dict) -> dict:
    data = json.dumps(body).encode("utf-8")
    headers = {
        "Content-Type": "application/json",
        "Accept": "application/json",
        "User-Agent": UA,
        "Referer": BASE + "/",
        "Origin": "https://dpai.ccnu.edu.cn",
    }
    last = None
    for attempt in range(RETRIES):
        try:
            req = urllib.request.Request(API + path, data=data, headers=headers)
            with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
                doc = json.loads(r.read())
            if not doc.get("success"):
                raise RuntimeError(f"API returned success=false: {doc.get('msg')}")
            return doc["data"]
        except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, OSError, ValueError) as e:
            last = e
            time.sleep(1.5 * (attempt + 1))
    raise RuntimeError(f"{path}: {last}")


def harvest(name: str, path: str, refresh: bool) -> tuple[int, str]:
    out = RAW / f"{name}.json"
    if out.exists() and out.stat().st_size > 0 and not refresh:
        rows = json.loads(out.read_text(encoding="utf-8"))
        return len(rows), hashlib.sha256(out.read_bytes()).hexdigest()[:16]

    rows: list[dict] = []
    page = 1
    total = None
    while True:
        data = _post(path, {
            "current_page": str(page), "page_size": str(PAGE_SIZE),
            "order": "", "order_type": 0, "keywords": "", "is_show": "",
        })
        batch = data.get("list_data") or []
        total = int(data.get("total_num") or 0)
        rows.extend(batch)
        print(f"  {name}: page {page} +{len(batch)} / {total}")
        if not batch or len(rows) >= total:
            break
        page += 1
        time.sleep(0.4)

    if total is not None and len(rows) != total:
        print(f"  WARNING {name}: collected {len(rows)} != total {total}")
    tmp = out.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, out)
    return len(rows), hashlib.sha256(out.read_bytes()).hexdigest()[:16]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Harvest PVDCDB symptom layer")
    ap.add_argument("--refresh", action="store_true")
    args = ap.parse_args(argv)

    RAW.mkdir(parents=True, exist_ok=True)
    report = {
        "generated": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "source": BASE,
        "api": API,
        "note": (
            "PVDCDB exposes 15 standardized symptom classes and "
            "name-rule-derived disease-symptom links only; no symptom entity "
            "endpoint and no prose symptom description."
        ),
        "datasets": {},
    }
    ok = True
    for name, path in ENDPOINTS.items():
        try:
            n, sha = harvest(name, path, args.refresh)
            report["datasets"][name] = {"endpoint": path, "rows": n, "sha256_16": sha}
        except Exception as e:
            ok = False
            report["datasets"][name] = {"endpoint": path, "error": str(e)}

    MANIFEST.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report["datasets"], ensure_ascii=False, indent=2))
    print(f"cache: {RAW}")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
