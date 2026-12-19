# -*- coding: utf-8 -*-
"""Import additional IPPC national regulated-pest lists into the registry.

Companion to parse_ippc_lists.py (which handles Sudan and Sri Lanka section
layouts).  This script covers jurisdictions whose NRO page provides a single
regulated-pest list without a uniform machine-readable category column:
Paraguay, Montenegro, Uruguay, Nicaragua, Ghana, Bahrain, Singapore,
Costa Rica and Cuba.

Status policy: a list explicitly titled "quarantine" is written as
status_group=quarantine; a list titled "regulated" is written as
status_group=regulated (no QP/RNQP split in the source table).  The exact list
title is kept in status_raw/section.

Usage:
    python src/knowledge/quarantine_registry/parse_ippc_multi.py
    python src/knowledge/quarantine_registry/parse_ippc_multi.py --dry-run
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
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

from extract_country_virus_mentions import build_patterns, read_text  # noqa: E402

CACHE = HERE / "out" / "ippc"
STATUSES = HERE / "data" / "statuses.tsv"
JURISDICTIONS = HERE / "data" / "jurisdictions.tsv"
MIRROR = Path("D:/acdrun/country_mirror")
MIRROR_MANIFEST = ROOT / "data" / "site" / "country_files_mirror.json"
UA = {"User-Agent": "PlantVirusDB-ippc-parser/1.0 (+regulatory provenance)"}
TODAY = datetime.now(timezone.utc).date().isoformat()

BASE = "https://assets.ippc.int/static/media/files/reportingobligation/"
SOURCES = [
    dict(iso3="PRY", country="Paraguay", region="Americas", year="2021",
         authority="SENAVE", group="quarantine",
         list_name="Lista de Plagas Cuarentenarias para Paraguay (2021)",
         url=BASE + "2021/05/19/Lista_de_plagas_cuarentenarias_PY_enero__2021.pdf",
         file="PRY.pdf"),
    dict(iso3="MNE", country="Montenegro", region="Europe", year="2024",
         authority="Phytosanitary Directorate", group="regulated",
         list_name="Lists of harmful organisms under supervision (Montenegro 2024)",
         url=BASE + "2024/10/24/MNE_Lists_of_harmful_organisms_of_plants_plant_products_and_other_objects_22_10_2024.docx",
         file="MNE.docx"),
    dict(iso3="URY", country="Uruguay", region="Americas", year="2025",
         authority="MGAP / DGSA", group="regulated",
         list_name="Lista de Plagas Reglamentadas de Uruguay 2025",
         url=BASE + "2025/03/05/LISTA_DE_PLAGAS_REGLAMENTADAS_URUGUAY_2025.pdf",
         file="URY.pdf"),
    dict(iso3="NIC", country="Nicaragua", region="Americas", year="2023",
         authority="IPSA", group="regulated",
         list_name="Lista de Plagas Reglamentadas de Nicaragua, versión IV (2023)",
         url=BASE + "2023/05/22/Lista_de_Plagas_Reglamentadas_de_Nicaragua_version_IV_mayo_2023.pdf",
         file="NIC.pdf"),
    dict(iso3="GHA", country="Ghana", region="Africa", year="2020",
         authority="PPRSD", group="quarantine",
         list_name="Regulated Pest of NPPO-Ghana (2020)",
         url=BASE + "2020/12/04/GHANA-_QUARANTINE_PEST_LIST_IPPC_doc.pdf",
         file="GHA.pdf"),
    dict(iso3="BHR", country="Bahrain", region="Asia", year="2016",
         authority="Plant Protection Directorate", group="regulated",
         list_name="Lists of Regulated Pests (Bahrain 2016)",
         url=BASE + "2016/02/14/List_of_regulated_pests.pdf",
         file="BHR.pdf"),
    dict(iso3="SGP", country="Singapore", region="Asia", year="2014",
         authority="Singapore Food Agency", group="regulated",
         list_name="Regulated Pests (Singapore 2014)",
         url=BASE + "2014/11/19/sg_regulated_pests.pdf",
         file="SGP.pdf"),
    dict(iso3="CRI", country="Costa Rica", region="Americas", year="2025",
         authority="SFE", group="regulated",
         list_name="Lista de plagas reglamentadas de Costa Rica 2025",
         url=BASE + "2025/07/24/20250717_Lista_de_Plagas_Reglamentadas_de_Costa_Rica_2025.pdf",
         file="CRI.pdf"),
    dict(iso3="CUB", country="Cuba", region="Americas", year="2017",
         authority="CNSV", group="regulated",
         list_name="Lista de Plagas Reglamentadas de la República de Cuba (2017)",
         url=BASE + "2017/10/26/Lista_de_Plagas_Reglamentadas_de_la_Republica_de_Cuba.pdf",
         file="CUB.pdf"),
    dict(iso3="PYF", country="French Polynesia", region="Oceania", year="2013",
         authority="Service de la Biosécurité", group="regulated",
         list_name="Organismes réglementés (Polynésie française 2013)",
         url=BASE + "2015/04/10/1198801459674_Organismes_reglementes_2013042321-18Fr.pdf",
         file="PYF.pdf"),
    dict(iso3="NCL", country="New Caledonia", region="Oceania", year="2014",
         authority="DASS-NC", group="regulated",
         list_name="Liste des organismes nuisibles végétaux interdits (Nouvelle-Calédonie 2014)",
         url=BASE + "2017/08/10/Annexe-13-Liste-org-nuisibles-vgtx-interdits_310114.pdf",
         file="NCL.pdf"),
    dict(iso3="BDI", country="Burundi", region="Africa", year="2013",
         authority="DPVCT", group="regulated",
         list_name="Organismes réglementés (Burundi 2013)",
         url=BASE + "2015/03/30/1137602060404_ON_REGLEMENTES_2013062714-32Fr.doc",
         file="BDI.doc"),
]


def norm(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip()


def download(src: dict) -> Path:
    CACHE.mkdir(parents=True, exist_ok=True)
    path = CACHE / src["file"]
    if not path.exists() or path.stat().st_size == 0:
        req = urllib.request.Request(src["url"], headers=UA)
        path.write_bytes(urllib.request.urlopen(req, timeout=180).read())
        print("downloaded", path.name, path.stat().st_size, flush=True)
    return path


def doc_text(path: Path) -> str:
    if path.suffix.lower() == ".pdf":
        out = subprocess.run(["pdftotext", "-layout", "-enc", "UTF-8", str(path), "-"],
                             capture_output=True, timeout=180)
        return out.stdout.decode("utf-8", "replace")
    return read_text(path)


def matched_name(line: str, pat) -> tuple[str, str] | None:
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
    return best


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
        text = doc_text(pdf)
        picked: dict[str, dict] = {}
        for line in text.split("\n"):
            if not line.strip():
                continue
            m = matched_name(line, pat)
            if not m:
                continue
            alias, canon = m
            key = norm(canon).lower()
            if key in picked:
                continue
            picked[key] = {
                "virus_name_raw": norm(alias),
                "virus_ictv_name": canon,
            }
        print(src["iso3"], "viruses", len(picked), flush=True)
        status_raw = ("Quarantine pest (%s %s list)" % (src["country"], src["year"])
                      if src["group"] == "quarantine"
                      else "Regulated pest (%s %s list)" % (src["country"], src["year"]))
        for r in picked.values():
            key = (src["iso3"], r["virus_name_raw"].lower(), status_raw, src["url"])
            if key in seen:
                continue
            seen.add(key)
            new_rows.append({
                "jurisdiction_id": src["iso3"],
                "virus_name_raw": r["virus_name_raw"],
                "virus_ictv_name": r["virus_ictv_name"],
                "eppo_code": "",
                "status_raw": status_raw,
                "status_group": src["group"],
                "section": src["list_name"],
                "year_added": src["year"],
                "effective_date": "",
                "source_url": src["url"],
                "source_tier": "official_law",
                "notes": "Parsed from IPPC NRO regulated-pest list; category not split "
                         "in the source table (see status_raw/section).",
            })

    print("new status rows", len(new_rows), flush=True)
    if args.dry_run:
        return 0

    if new_rows:
        with open(STATUSES, "a", encoding="utf-8", newline="") as f:
            cols = ["jurisdiction_id", "virus_name_raw", "virus_ictv_name", "eppo_code",
                    "status_raw", "status_group", "section", "year_added",
                    "effective_date", "source_url", "source_tier", "notes"]
            for r in new_rows:
                f.write("\t".join(r[k] for k in cols) + "\n")

    add_j = []
    update = {src["iso3"]: src for src in SOURCES if src["iso3"] in have_iso}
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
            "notes": "IPPC NRO regulated-pest list; virus names matched against local lexicon.",
        })
    if add_j:
        with open(JURISDICTIONS, "a", encoding="utf-8", newline="") as f:
            cols = ["jurisdiction_id", "jurisdiction_name", "iso3", "region", "authority",
                    "list_name", "official_url", "coverage", "applies_to", "last_checked", "notes"]
            for r in add_j:
                f.write("\t".join(r[k] for k in cols) + "\n")
        print("added jurisdictions", [r["jurisdiction_id"] for r in add_j], flush=True)

    # jurisdictions that were registered earlier as file-only now have status rows
    if update:
        rows = read_tsv(JURISDICTIONS)
        for r in rows:
            src = update.get(r["jurisdiction_id"])
            if not src:
                continue
            r["authority"] = src["authority"]
            r["list_name"] = src["list_name"]
            r["official_url"] = src["url"]
            r["coverage"] = "entry_level_official"
            r["last_checked"] = TODAY
            r["notes"] = "IPPC NRO regulated-pest list; virus names matched against local lexicon."
        cols = ["jurisdiction_id", "jurisdiction_name", "iso3", "region", "authority",
                "list_name", "official_url", "coverage", "applies_to", "last_checked", "notes"]
        with open(JURISDICTIONS, "w", encoding="utf-8", newline="") as f:
            f.write("\t".join(cols) + "\n")
            for r in rows:
                f.write("\t".join(r.get(k, "") for k in cols) + "\n")
        print("updated jurisdictions", sorted(update), flush=True)

    manifest = json.loads(MIRROR_MANIFEST.read_text(encoding="utf-8"))
    urls = {d.get("source_url") for d in manifest["documents"]}
    for src in SOURCES:
        local_dir = MIRROR / src["country"]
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
            "local_path": f'{src["country"]}\\{src["file"]}',
            "bytes": dst.stat().st_size,
            "sha256": hashlib.sha256(dst.read_bytes()).hexdigest(),
            "content_type": ("application/msword" if dst.suffix.lower() == ".doc"
                             else "application/pdf"),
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
