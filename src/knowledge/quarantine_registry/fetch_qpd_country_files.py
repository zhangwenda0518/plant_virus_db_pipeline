# -*- coding: utf-8 -*-
"""Scrape QPD (QPests) country pages for national quarantine regulation files.

Output: data/site/qpd_country_files.json
Each country page lists 0..n regulation files hosted under /media/legislation/.
The scraper is polite (0.35 s between requests) and idempotent.

Usage:
    python src/knowledge/quarantine_registry/fetch_qpd_country_files.py
"""
from __future__ import annotations

import json
import re
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import unquote

ROOT = Path(__file__).resolve().parent.parent.parent.parent
SRC = ROOT / "data" / "site" / "qpd_countries.json"
OUT = ROOT / "data" / "site" / "qpd_country_files.json"
UA = {"User-Agent": "PlantVirusDB-ContextBot/1.0 (+https://github.com/zhangwenda0518/plant_virus_db_pipeline)"}


def fetch(url: str) -> str:
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=40) as resp:
        return resp.read().decode("utf-8", "replace")


def main() -> int:
    countries = json.loads(SRC.read_text(encoding="utf-8"))["countries"]
    rows = []
    for i, row in enumerate(countries):
        url = (row.get("qpd_url") or "").strip()
        if not url:
            continue
        try:
            html = fetch(url)
        except Exception as exc:
            print("fail", row.get("country"), exc)
            continue
        files = []
        for m in re.finditer(r'href="([^"]*(?:/media/legislation/|\.pdf|\.docx?|\.xlsx?)[^"]*)"[^>]*>(.*?)</a>', html, re.S):
            href = m.group(1)
            if "/media/legislation/" not in href:
                continue
            label = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", m.group(2))).strip()
            if label.lower() in ("", "download"):
                label = unquote(href.rsplit("/", 1)[-1])
            if not href.startswith("http"):
                href = "https://qpests.insect-genome.com" + href
            files.append({"url": href, "label": label})
        rows.append({"country": row.get("country"), "region": row.get("region"),
                     "qpd_url": url, "files": files, "n_files": len(files)})
        if (i + 1) % 40 == 0:
            print("done", i + 1)
        time.sleep(0.35)
    payload = {
        "generated": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "source": "QPD (QPests) country pages — regulation file links (/media/legislation/)",
        "source_url": "https://qpests.insect-genome.com/countries/",
        "note": ("84 of 231 countries/regions host a national quarantine regulation file on QPD; "
                 "links point to the QPD-hosted copy. Verify against the official national text before citing."),
        "n_countries": len(rows),
        "n_with_files": sum(1 for x in rows if x["files"]),
        "countries": rows,
    }
    OUT.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    print("wrote", OUT, payload["n_countries"], "countries,", payload["n_with_files"], "with files")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
