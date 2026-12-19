#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
scripts/fetch_eppo_all.py

抓取 EPPO Global Database 中 **Viruses and viroids** 分支下所有 taxon 的 datasheet。

- 分类树来自 ``data/site/eppo_taxonomy.json``（由 ``/ajax/taxonomy`` 递归导出，
  根节点 1VIRUK；2026-11-26 共 2,151 个节点：1,878 种 / 170 属 / 41 科 等）。
- 每个 code 抓 ``https://gd.eppo.int/taxon/{code}/datasheet``，HTML 缓存在
  ``src/tools/control_detection/data/eppo_all_cache/``；已存在的缓存跳过（可断点续跑）。
- 404/500 记录到 ``_failures.json``；抓完后用 ``build_eppo_datasheets.py
  --cache-dir ...`` 重新结构化。

用法
----
    python scripts/fetch_eppo_all.py
    python scripts/fetch_eppo_all.py --workers 4 --delay 0.1
    python scripts/fetch_eppo_all.py --limit 50          # 冒烟
"""
from __future__ import annotations

import argparse
import json
import re
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[1]
TREE = ROOT / "data" / "site" / "eppo_taxonomy.json"
CACHE = ROOT / "src/tools/control_detection" / "data" / "eppo_all_cache"
BASE = "https://gd.eppo.int"
UA = ("plant-virus-db-pipeline/1.0 (academic research; plant virus database; "
      "contact: pipeline@example.org)")

_SESSION = requests.Session()
_SESSION.headers.update({"User-Agent": UA})


def fetch(code: str, delay: float) -> dict:
    path = CACHE / (code + ".html")
    if path.exists() and path.stat().st_size > 0:
        return {"code": code, "status": "cached"}
    url = "%s/taxon/%s/datasheet" % (BASE, code)
    last = ""
    for attempt in range(3):
        try:
            time.sleep(delay)
            resp = _SESSION.get(url, timeout=40)
            if resp.status_code == 200 and "Database Exception" not in resp.text:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(resp.content)
                return {"code": code, "status": "fetched", "bytes": len(resp.content)}
            last = "http_%d" % resp.status_code
        except Exception as exc:  # pragma: no cover - network
            last = str(exc)
        time.sleep(0.8 * (attempt + 1))
    return {"code": code, "status": "failed", "error": last}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--delay", type=float, default=0.08)
    parser.add_argument("--limit", type=int, default=0)
    args = parser.parse_args()

    tree = json.loads(TREE.read_text(encoding="utf-8"))
    codes = sorted({node["eppocode"] for node in tree.get("nodes") or []
                    if re.fullmatch(r"[A-Z0-9]{4,8}", node.get("eppocode") or "")})
    if args.limit:
        codes = codes[:args.limit]
    CACHE.mkdir(parents=True, exist_ok=True)
    print("EPPO virus codes: %d" % len(codes))

    failures: list[dict] = []
    counts: dict[str, int] = {}
    with ThreadPoolExecutor(max_workers=max(1, args.workers)) as pool:
        futures = {pool.submit(fetch, code, args.delay): code for code in codes}
        for i, fut in enumerate(as_completed(futures), 1):
            result = fut.result()
            status = result.get("status", "error")
            counts[status] = counts.get(status, 0) + 1
            if status == "failed":
                failures.append(result)
            if i % 100 == 0 or i == len(codes):
                print("  %d/%d %s" % (i, len(codes), counts), flush=True)

    fail_path = CACHE / "_failures.json"
    fail_path.write_text(json.dumps(failures, ensure_ascii=False, indent=1), encoding="utf-8")
    print("done:", counts, "failures:", len(failures), "->", CACHE)


if __name__ == "__main__":
    main()
