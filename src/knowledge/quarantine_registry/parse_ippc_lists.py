# -*- coding: utf-8 -*-
"""Parse IPPC national reporting-obligation pest lists into the registry.

Currently covers two jurisdictions whose official lists were missing from the
mirror (QPD itself marks both as N/A):

  SDN  Sudan      Quarantined and non-Quarantined pest list in Sudan (2016)
  LKA  Sri Lanka  Regulated Pests of Sri Lanka (2015)

Both PDFs are downloaded from assets.ippc.int, cached under out/ippc/, copied
into the country mirror, and parsed into data/statuses.tsv rows.  The script is
idempotent: existing rows with the same jurisdiction + name + status + source
URL are skipped.

Usage:
    python src/knowledge/quarantine_registry/parse_ippc_lists.py
    python src/knowledge/quarantine_registry/parse_ippc_lists.py --dry-run
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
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
UA = {"User-Agent": "PlantVirusDB-ippc-parser/1.0 (+regulatory provenance)"}
TODAY = datetime.now(timezone.utc).date().isoformat()

SOURCES = [
    {
        "iso3": "SDN",
        "country": "Sudan",
        "name": "Sudan",
        "authority": "Plant Protection Directorate, Ministry of Agriculture (IPPC NRO)",
        "list_name": "Quarantined and non-Quarantined pest list in Sudan (2016)",
        "url": ("https://assets.ippc.int/static/media/files/reportingobligation/"
                "2016/09/25/Quarantined_and_non-Quarantined_pest_list_in_Sudan.pdf"),
        "file": "Quarantined_and_non-Quarantined_pest_list_in_Sudan.pdf",
        "year": "2016",
        "region": "Africa",
    },
    {
        "iso3": "LKA",
        "country": "Sri Lanka",
        "name": "Sri Lanka",
        "authority": "National Plant Quarantine Service (NPQS)",
        "list_name": "Regulated Pests of Sri Lanka (2015)",
        "url": ("https://assets.ippc.int/static/media/files/reportingobligation/"
                "2016/09/06/Regulated_pest20150925_1.pdf"),
        "file": "Regulated_pest20150925_1.pdf",
        "year": "2015",
        "region": "Asia",
    },
]


def norm(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip()


def download(src: dict) -> Path:
    CACHE.mkdir(parents=True, exist_ok=True)
    path = CACHE / src["file"]
    if not path.exists() or path.stat().st_size == 0:
        req = urllib.request.Request(src["url"], headers=UA)
        path.write_bytes(urllib.request.urlopen(req, timeout=120).read())
        print("downloaded", path.name, path.stat().st_size, flush=True)
    return path


def pdf_text(path: Path, layout: bool = False) -> str:
    cmd = ["pdftotext", "-enc", "UTF-8"]
    if layout:
        cmd.insert(1, "-layout")
    out = subprocess.run(cmd + [str(path), "-"], capture_output=True, timeout=180)
    return out.stdout.decode("utf-8", "replace")


def best_name(line: str, pat) -> str:
    low = line.lower()
    best = None
    for end, (name, canon) in pat.iter(low):
        start = end - len(name) + 1
        prev = low[start - 1] if start else " "
        nxt = low[end + 1] if end + 1 < len(low) else " "
        if prev.isalpha() or nxt.isalpha():
            continue
        if best is None or len(name) > len(best[0]):
            best = (name, canon)
    return best[1] if best else ""


def clean_name(s: str) -> str:
    s = norm(s)
    s = re.sub(r"^\d+\s*[.)]?\s*", "", s)
    return s.strip(" .;:")


def sudan_rows(text: str, pat) -> list[dict]:
    lines = text.split("\n")
    idx = {}
    for i, ln in enumerate(lines):
        if "Quarantine Pests (Viruses & Phytoplasma)" in ln:
            idx["q"] = i
        elif "Regulated Non-quarantine Pests (Viruses & Phytoplasma)" in ln:
            idx["nq"] = i
        elif "Regulated Quarantine Pests (Nematodes)" in ln:
            idx["q_end"] = i
        elif "Regulated Non-quarantine Pests (Nematodes)" in ln:
            idx["nq_end"] = i
    assert "q" in idx and "nq" in idx, idx
    out = []
    for tag, start, end, status_raw, group, section in [
        ("q", idx["q"], idx.get("q_end", len(lines)),
         "Quarantine pest (Sudan, zero tolerance)", "quarantine",
         "Quarantine Pests (Viruses & Phytoplasma) Declined Entry into Sudan (Zero Tolerance)"),
        ("nq", idx["nq"], idx.get("nq_end", len(lines)),
         "Regulated non-quarantine pest (Sudan, tolerance 0-5)", "rnqp",
         "Regulated Non-quarantine Pests (Viruses & Phytoplasma) in Sudan (Tolerance = 0 to 5)"),
    ]:
        for ln in lines[start + 1:end]:
            name = clean_name(ln)
            if not name or not re.search(r"virus|viroid", name, re.I):
                continue
            if name.lower() in ("virus", "viroid", "viruses", "viroids"):
                continue
            out.append({
                "virus_name_raw": name,
                "virus_ictv_name": best_name(name, pat),
                "status_raw": status_raw,
                "status_group": group,
                "section": section,
            })
    return out


def lka_rows(text: str, pat) -> list[dict]:
    lines = text.split("\n")
    start = next((i for i, l in enumerate(lines) if l.strip() == "VIROIDS"), 0)
    end = next((i for i, l in enumerate(lines) if l.strip() == "DISEASES OF UNKNOWN AETIOLOGY"),
               len(lines))
    out = []
    for ln in lines[start:end]:
        if not re.search(r"\bVirus\b|\bViroid\b", ln):
            continue
        # table columns are separated by two or more spaces
        parts = re.split(r"\s{2,}", ln.strip())
        name = clean_name(parts[0]) if parts else ""
        if len(name) < 6 or not name[0].isalpha() or name.startswith("("):
            continue
        if name.lower() in ("viruses", "viroids", "virus", "viroid"):
            continue
        group = ""
        if re.search(r"\bRNQP\b", ln):
            group = "rnqp"
        elif re.search(r"\bQP\b", ln):
            group = "quarantine"
        if not group:
            continue
        out.append({
            "virus_name_raw": name,
            "virus_ictv_name": best_name(name, pat),
            "status_raw": ("Regulated non-quarantine pest (Sri Lanka 2015)" if group == "rnqp"
                           else "Quarantine pest (Sri Lanka 2015)"),
            "status_group": group,
            "section": "VIROIDS" if re.search(r"\bViroid\b", ln) else "VIRUSES",
        })
    return out


def read_tsv(path: Path) -> list[dict]:
    text = path.read_text(encoding="utf-8-sig")
    return list(csv.DictReader(io.StringIO(text, newline=""), delimiter="\t"))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    pat, _alias = build_patterns()
    existing = read_tsv(STATUSES)
    seen = {(r["jurisdiction_id"], norm(r["virus_name_raw"]).lower(),
             r["status_raw"], r["source_url"]) for r in existing}
    jrows = read_tsv(JURISDICTIONS)
    have_iso = {r["jurisdiction_id"] for r in jrows}

    new_rows: list[dict] = []
    for src in SOURCES:
        pdf = download(src)
        text = pdf_text(pdf, layout=(src["iso3"] == "LKA"))
        raw = sudan_rows(text, pat) if src["iso3"] == "SDN" else lka_rows(text, pat)
        # dedupe by canonical (or raw) + status, keeping the first printed name
        picked: dict[tuple, dict] = {}
        for r in raw:
            key = (r["virus_ictv_name"].lower() if r["virus_ictv_name"]
                   else norm(r["virus_name_raw"]).lower(), r["status_group"])
            if key in picked:
                continue
            picked[key] = r
        print(src["iso3"], "parsed", len(raw), "unique", len(picked), flush=True)
        for r in picked.values():
            key = (src["iso3"], norm(r["virus_name_raw"]).lower(),
                   r["status_raw"], src["url"])
            if key in seen:
                continue
            seen.add(key)
            new_rows.append({
                "jurisdiction_id": src["iso3"],
                "virus_name_raw": r["virus_name_raw"],
                "virus_ictv_name": r["virus_ictv_name"],
                "eppo_code": "",
                "status_raw": r["status_raw"],
                "status_group": r["status_group"],
                "section": r["section"],
                "year_added": src["year"],
                "effective_date": "",
                "source_url": src["url"],
                "source_tier": "official_law",
                "notes": "Parsed from IPPC national reporting obligation PDF; "
                         "status taken from the section heading / table category.",
            })

    print("new status rows", len(new_rows), flush=True)
    if not args.dry_run and new_rows:
        with open(STATUSES, "a", encoding="utf-8", newline="") as f:
            for r in new_rows:
                f.write("\t".join(r[k] for k in [
                    "jurisdiction_id", "virus_name_raw", "virus_ictv_name", "eppo_code",
                    "status_raw", "status_group", "section", "year_added",
                    "effective_date", "source_url", "source_tier", "notes"]) + "\n")

    if not args.dry_run:
        add_j = []
        for src in SOURCES:
            if src["iso3"] in have_iso:
                continue
            add_j.append({
                "jurisdiction_id": src["iso3"],
                "jurisdiction_name": src["country"],
                "iso3": src["iso3"],
                "region": src["region"],
                "authority": src["authority"],
                "list_name": src["list_name"],
                "official_url": src["url"],
                "coverage": "entry_level_official",
                "applies_to": src["iso3"],
                "last_checked": TODAY,
                "notes": "IPPC national reporting obligation PDF; virus/viroid sections parsed.",
            })
        if add_j:
            with open(JURISDICTIONS, "a", encoding="utf-8", newline="") as f:
                for r in add_j:
                    f.write("\t".join(r[k] for k in [
                        "jurisdiction_id", "jurisdiction_name", "iso3", "region",
                        "authority", "list_name", "official_url", "coverage",
                        "applies_to", "last_checked", "notes"]) + "\n")
            print("added jurisdictions", [r["jurisdiction_id"] for r in add_j], flush=True)

    # mirror the PDFs and register them in the mirror manifest
    if not args.dry_run:
        manifest = json.loads(MIRROR_MANIFEST.read_text(encoding="utf-8"))
        urls = {d.get("source_url") for d in manifest["documents"]}
        for src in SOURCES:
            local_dir = MIRROR / src["name"]
            local_dir.mkdir(parents=True, exist_ok=True)
            dst = local_dir / src["file"]
            if not dst.exists():
                shutil.copy2(CACHE / src["file"], dst)
            if src["url"] in urls:
                continue
            manifest["documents"].append({
                "country": src["country"],
                "kind": "ippc",
                "title": src["list_name"],
                "source_url": src["url"],
                "local_path": f'{src["name"]}\\{src["file"]}',
                "bytes": dst.stat().st_size,
                "sha256": hashlib.sha256(dst.read_bytes()).hexdigest(),
                "content_type": "application/pdf",
                "status": "ok",
                "error": "",
                "fetched_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            })
        MIRROR_MANIFEST.write_text(json.dumps(manifest, ensure_ascii=False, indent=1),
                                   encoding="utf-8")
        print("mirror documents", len(manifest["documents"]), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
