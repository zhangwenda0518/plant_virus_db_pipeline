#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Fetch PVDCDB disease -> virus -> host relations into a compact local index.

PVDCDB's disease list only carries ``host_count``; the host names live in the
``integrated_virus_disease_relations`` endpoint (12,937 rows), which includes
``disease_public_id``, ``virus_display_name`` and ``host_name``.

Output: docs/data/pvdcdb_disease_hosts.json
  { "AVD-D01648": { "_all": ["Musa acuminata", ...],
                    "v": {"Abaca bunchy top virus": ["Musa acuminata"], ...} } }

Usage: python scripts/build_pvdcdb_disease_hosts.py
"""
from __future__ import annotations

import json
import urllib.request
from pathlib import Path

BASE = "https://dpai.ccnu.edu.cn/PVDCDB"
API = BASE + "/api/"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")
ENDPOINT = "integrated_virus_disease_relations/get_public_data_list"
PAGE_SIZE = 5000
OUT = Path(__file__).resolve().parents[1] / "docs" / "data" / "pvdcdb_disease_hosts.json"


def post(page: int) -> dict:
    body = json.dumps({"current_page": page, "page_size": PAGE_SIZE,
                       "keywords": "", "is_show": "1"}).encode("utf-8")
    req = urllib.request.Request(
        API + ENDPOINT, data=body,
        headers={"Content-Type": "application/json", "Accept": "application/json",
                 "User-Agent": UA, "Referer": BASE + "/", "Origin": "https://dpai.ccnu.edu.cn"})
    with urllib.request.urlopen(req, timeout=120) as r:
        doc = json.loads(r.read())
    if not doc.get("success"):
        raise RuntimeError("PVDCDB API error: " + str(doc.get("msg")))
    return doc["data"]


def main() -> None:
    rows = []
    page = 1
    total = None
    while True:
        data = post(page)
        batch = data.get("list_data") or []
        rows.extend(batch)
        total = int(data.get("total_num") or 0)
        print(f"page {page}: +{len(batch)} / {total}")
        if not batch or len(rows) >= total:
            break
        page += 1

    out: dict[str, dict] = {}
    for r in rows:
        did = (r.get("disease_public_id") or "").strip()
        host = (r.get("host_name") or "").strip()
        virus = (r.get("virus_display_name") or "").strip()
        if not did or not host:
            continue
        node = out.setdefault(did, {"_all": [], "v": {}})
        if host not in node["_all"]:
            node["_all"].append(host)
        if virus:
            bucket = node["v"].setdefault(virus, [])
            if host not in bucket:
                bucket.append(host)

    for node in out.values():
        node["_all"].sort()
        for bucket in node["v"].values():
            bucket.sort()

    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"wrote {OUT}  {OUT.stat().st_size/1024:.0f} KB  diseases={len(out)} rows={len(rows)}")


if __name__ == "__main__":
    main()
