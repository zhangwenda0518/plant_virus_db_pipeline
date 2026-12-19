# -*- coding: utf-8 -*-
"""Import the U.S. Regulated Plant Pest List (APHIS CSV) into the registry.

The APHIS page is JS-rendered; the underlying table is a static CSV:
  https://www.aphis.usda.gov/sites/default/files/regulated-plant-pest-list.csv

Rows with Kingdom == "Viruses" are matched against the local virus lexicon and
written as USA quarantine rows.  The USA jurisdiction row is upgraded from the
earlier "seed" coverage to complete_regulated_list.

Usage:
    python src/knowledge/quarantine_registry/parse_aphis_list.py [--dry-run]
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import re
import shutil
import sys
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent.parent
sys.path.insert(0, str(HERE))

from extract_country_virus_mentions import build_patterns  # noqa: E402

CACHE = HERE / "out" / "ippc"
STATUSES = HERE / "data" / "statuses.tsv"
JURISDICTIONS = HERE / "data" / "jurisdictions.tsv"
MIRROR = Path("D:/acdrun/country_mirror")
MIRROR_MANIFEST = ROOT / "data" / "site" / "country_files_mirror.json"
URL = "https://www.aphis.usda.gov/sites/default/files/regulated-plant-pest-list.csv"
UA = {"User-Agent": "curl/8.0"}
TODAY = datetime.now(timezone.utc).date().isoformat()


def norm(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip()


def download() -> Path:
    CACHE.mkdir(parents=True, exist_ok=True)
    path = CACHE / "aphis_regulated_plant_pest_list.csv"
    if not path.exists() or path.stat().st_size == 0:
        req = urllib.request.Request(URL, headers=UA)
        path.write_bytes(urllib.request.urlopen(req, timeout=120).read())
        print("downloaded", path.name, path.stat().st_size, flush=True)
    return path


def best(line: str, pat) -> tuple[str, str] | None:
    low = line.lower()
    b = None
    for end, (name, canon) in pat.iter(low):
        start = end - len(name) + 1
        prev = low[start - 1] if start else " "
        nxt = low[end + 1] if end + 1 < len(low) else " "
        if prev.isalpha() or nxt.isalpha():
            continue
        if b is None or len(name) > len(b[0]):
            b = (name, canon)
    return b


def read_tsv(path: Path) -> list[dict]:
    text = path.read_text(encoding="utf-8-sig")
    return list(csv.DictReader(io.StringIO(text, newline=""), delimiter="\t"))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    src = download()
    pat, _ = build_patterns()
    rows = list(csv.DictReader(open(src, encoding="latin-1")))
    viruses = [r for r in rows if (r.get("Kingdom") or "").strip() == "Viruses"]

    picked: dict[str, dict] = {}
    for r in viruses:
        name = norm(r.get("Pest") or "")
        if not name:
            continue
        m = best(name, pat)
        canon = m[1] if m else ""
        key = norm(canon or name).lower()
        if key in picked:
            continue
        picked[key] = {"virus_name_raw": norm(m[0]) if m else name,
                       "virus_ictv_name": canon}

    status_raw = "U.S. regulated plant pest (APHIS list, updated 2025-02-10)"
    existing = read_tsv(STATUSES)
    seen = {(r["jurisdiction_id"], norm(r["virus_name_raw"]).lower(),
             r["status_raw"], r["source_url"]) for r in existing}
    new_rows = []
    for r in picked.values():
        key = ("USA", r["virus_name_raw"].lower(), status_raw, URL)
        if key in seen:
            continue
        seen.add(key)
        new_rows.append({
            "jurisdiction_id": "USA",
            "virus_name_raw": r["virus_name_raw"],
            "virus_ictv_name": r["virus_ictv_name"],
            "eppo_code": "",
            "status_raw": status_raw,
            "status_group": "quarantine",
            "section": "U.S. Regulated Plant Pest List",
            "year_added": "2007",
            "effective_date": "",
            "source_url": URL,
            "source_tier": "official_law",
            "notes": "Kingdom=Viruses rows of the APHIS regulated plant pest CSV; "
                     "APHIS excludes regulated non-quarantine pests.",
        })
    print("aphis virus rows", len(viruses), "unique", len(picked),
          "new status rows", len(new_rows), flush=True)
    if args.dry_run:
        return 0

    if new_rows:
        cols = ["jurisdiction_id", "virus_name_raw", "virus_ictv_name", "eppo_code",
                "status_raw", "status_group", "section", "year_added",
                "effective_date", "source_url", "source_tier", "notes"]
        with open(STATUSES, "a", encoding="utf-8", newline="") as f:
            for r in new_rows:
                f.write("\t".join(r[k] for k in cols) + "\n")

    # upgrade the USA jurisdiction row from seed coverage
    jrows = read_tsv(JURISDICTIONS)
    for r in jrows:
        if r["jurisdiction_id"] == "USA":
            r["authority"] = "USDA APHIS"
            r["list_name"] = "U.S. Regulated Plant Pest List"
            r["official_url"] = URL
            r["coverage"] = "complete_regulated_list"
            r["last_checked"] = TODAY
            r["notes"] = "Full APHIS regulated plant pest CSV (Viruses subset parsed)."
    cols = ["jurisdiction_id", "jurisdiction_name", "iso3", "region", "authority",
            "list_name", "official_url", "coverage", "applies_to", "last_checked", "notes"]
    with open(JURISDICTIONS, "w", encoding="utf-8", newline="") as f:
        f.write("\t".join(cols) + "\n")
        for r in jrows:
            f.write("\t".join(r.get(k, "") for k in cols) + "\n")

    # mirror the CSV
    local_dir = MIRROR / "United States"
    local_dir.mkdir(parents=True, exist_ok=True)
    dst = local_dir / src.name
    if not dst.exists():
        shutil.copy2(src, dst)
    manifest = json.loads(MIRROR_MANIFEST.read_text(encoding="utf-8"))
    if URL not in {d.get("source_url") for d in manifest["documents"]}:
        manifest["documents"].append({
            "country": "United States",
            "kind": "aphis",
            "title": "U.S. Regulated Plant Pest List (CSV)",
            "source_url": URL,
            "local_path": f"United States\\{src.name}",
            "bytes": dst.stat().st_size,
            "sha256": hashlib.sha256(dst.read_bytes()).hexdigest(),
            "content_type": "text/csv",
            "status": "ok",
            "error": "",
            "fetched_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        })
        MIRROR_MANIFEST.write_text(json.dumps(manifest, ensure_ascii=False, indent=1),
                                   encoding="utf-8")
    print("USA jurisdiction upgraded; mirror documents", len(manifest["documents"]), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
