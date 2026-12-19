# -*- coding: utf-8 -*-
"""Batch-import IPPC NRO regulated-pest lists for countries missing from the registry.

The source list is generated from the NRO probe (reportingobligation/3): one
document per country, already chosen as the most list-like file.  The script
downloads each file, extracts text (pdftotext / python-docx / antiword), matches
plant-virus names against the local lexicon, writes status rows, registers the
jurisdiction and mirrors the document.

Scanned files (empty text layer) are reported and skipped, not guessed.

Usage:
    python src/knowledge/quarantine_registry/parse_ippc_auto.py [--dry-run]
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
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent.parent
sys.path.insert(0, str(HERE))

from extract_country_virus_mentions import build_patterns, read_text  # noqa: E402

CACHE = HERE / "out" / "ippc" / "auto"
STATUSES = HERE / "data" / "statuses.tsv"
JURISDICTIONS = HERE / "data" / "jurisdictions.tsv"
MIRROR = Path("D:/acdrun/country_mirror")
MIRROR_MANIFEST = ROOT / "data" / "site" / "country_files_mirror.json"
UA = {"User-Agent": "curl/8.0"}
TODAY = datetime.now(timezone.utc).date().isoformat()
BASE = "https://assets.ippc.int/static/media/files/reportingobligation/"

SOURCES = [
    ("IRN", "Iran", "Asia", "quarantine pest list", BASE + "2015/10/31/pest_list.pdf"),
    ("NPL", "Nepal", "Asia", "Quarantine pests of pumpkin, cucumber, bitter gourd and radish", BASE + "2014/08/27/quarantine_pest_of_pumpkin_cucumber_bitter_gourd_and_radish_1392350888.pdf"),
    ("MOZ", "Mozambique", "Africa", "Regulated pest list (Mozambique)", BASE + "2015/04/09/1260267134_ANEXO_2_2013042321-18En.doc"),
    ("GEO", "Georgia", "Asia", "List of quarantine pests of Georgia", BASE + "2015/05/22/List_of_quarantine_pests_of_Georgia.pdf"),
    ("AGO", "Angola", "Africa", "Lista das principais pragas (Angola)", BASE + "2015/03/30/1285918110_Listas_das_principais_Pragas_e_D_2013062714-36En.doc"),
    ("SYR", "Syrian Arab Republic", "Asia", "Diseases A1 list (Syria)", BASE + "2019/09/06/Diseases_A1.pdf"),
    ("SYC", "Seychelles", "Africa", "Seychelles regulated pest list", BASE + "2015/04/10/1285767487_RS_-_SEYCHELLES_REGULATED_PEST_L_2013042321-18En.pdf"),
    ("GIN", "Guinea", "Africa", "Organismes nuisibles de quarantaine en Guinée", BASE + "2021/11/29/ORGANISMES_NUISIBLES_DE_QUARANTAINE_EN_GUINE1.pdf"),
    ("STP", "Sao Tome and Principe", "Africa", "Lista das pragas das culturas de São Tomé e Príncipe", BASE + "2016/06/16/Lista_de_pragas.docx"),
    ("MMR", "Myanmar", "Asia", "List of Quarantine Pest of Myanmar", BASE + "2020/09/23/Quarantine_Pest_of_Myanmar.pdf"),
    ("MUS", "Mauritius", "Africa", "List of Regulated pests (Mauritius)", BASE + "2015/04/09/1162364592814_List_of_Regulated_pests_2013042321-18En.doc"),
    ("HTI", "Haiti", "Americas", "Liste des organismes nuisibles de quarantaine (Haïti)", BASE + "2020/12/23/Liste_des_organismes_nuisibles_de_quarantaine.pdf"),
    ("MDG", "Madagascar", "Africa", "Organismes réglementés (Madagascar)", BASE + "2015/04/09/1137598062867_ROLF_2_2013042321-17Fr.doc"),
    ("JAM", "Jamaica", "Americas", "Regulated pest list (Jamaica 2011)", BASE + "2014/03/20/1307043435_regulated_pest_list_2011_201304232117en_201307101725.doc"),
    ("ALB", "Albania", "Europe", "List of Regulated Pests (Albania)", BASE + "2015/03/30/1109235629241_List_of_Regulated_Pests.docx"),
    ("TTO", "Trinidad and Tobago", "Americas", "Regulated Pest List for Trinidad and Tobago", BASE + "2020/09/08/_REGULATED_PESTS_FOR_TRINIDAD.doc"),
    ("PNG", "Papua New Guinea", "Oceania", "List of regulated pests of Papua New Guinea", BASE + "2017/08/10/List_of_Regulated_Pests.doc"),
    ("ATG", "Antigua and Barbuda", "Americas", "List of quarantine pests of Antigua and Barbuda", BASE + "2015/03/30/1132167955333_list_of_quarantine_pests_of_antigua_and_barbuda_2013042321-17En.doc"),
    ("IRQ", "Iraq", "Asia", "Regulated Pests A list (Iraq)", BASE + "2020/04/28/List_of_Regulated_Pests_in_the_Iraqi_Environment_A.pdf"),
    ("SEN", "Senegal", "Africa", "Liste des organismes de quarantaine (Sénégal)", BASE + "2017/03/12/Liste_des_organismes_de_Quarantaine_ONPV_Sénégal_vi.docx"),
    ("KNA", "Saint Kitts and Nevis", "Americas", "List of pests not found in Saint Kitts and Nevis", BASE + "2015/04/10/1133187084577_List_of_Pest_not_found_in_St.Kitts_and_Nevis_2013042321-18En.doc"),
]

QUAR_HINT = re.compile(r"quarantine|quarantaine|cuarenten|a1\b|a2\b|not found|absent", re.I)


def norm(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip()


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
    return list(csv.DictReader(io.StringIO(path.read_text(encoding="utf-8-sig"), newline=""),
                               delimiter="\t"))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    CACHE.mkdir(parents=True, exist_ok=True)
    pat, _ = build_patterns()
    existing = read_tsv(STATUSES)
    seen = {(r["jurisdiction_id"], norm(r["virus_name_raw"]).lower(), r["status_raw"], r["source_url"])
            for r in existing}
    jrows = read_tsv(JURISDICTIONS)
    have = {r["jurisdiction_id"] for r in jrows}

    new_rows: list[dict] = []
    added_j: list[dict] = []
    mirrored: list[dict] = []
    skipped: list[str] = []

    for iso3, country, region, title, url in SOURCES:
        ext = Path(urllib.parse.urlparse(url).path).suffix.lower() or ".pdf"
        path = CACHE / f"{iso3}{ext}"
        if not path.exists() or path.stat().st_size == 0:
            req = urllib.request.Request(urllib.parse.quote(url, safe=":/"), headers=UA)
            path.write_bytes(urllib.request.urlopen(req, timeout=180).read())
        if path.suffix.lower() == ".pdf":
            out = subprocess.run(["pdftotext", "-layout", "-enc", "UTF-8", str(path), "-"],
                                 capture_output=True, timeout=240)
            text = out.stdout.decode("utf-8", "replace")
        else:
            text = read_text(path)
        if len(text.strip()) < 200:
            skipped.append(f"{iso3} (text {len(text.strip())})")
            print(iso3, "SKIP empty/scanned text", len(text.strip()), flush=True)
            continue
        picked: dict[str, dict] = {}
        for line in text.split("\n"):
            if not line.strip():
                continue
            m = best(line, pat)
            if not m:
                continue
            alias, canon = m
            picked.setdefault(norm(canon).lower(),
                              {"virus_name_raw": norm(alias), "virus_ictv_name": canon})
        year = re.search(r"/(\d{4})/", url)
        year = year.group(1) if year else ""
        group = "quarantine" if QUAR_HINT.search(title) else "regulated"
        status_raw = ("Quarantine pest (%s %s list)" if group == "quarantine"
                      else "Regulated pest (%s %s list)") % (country, year or "NRO")
        print(iso3, "viruses", len(picked), flush=True)
        for r in picked.values():
            key = (iso3, r["virus_name_raw"].lower(), status_raw, url)
            if key in seen:
                continue
            seen.add(key)
            new_rows.append({
                "jurisdiction_id": iso3,
                "virus_name_raw": r["virus_name_raw"],
                "virus_ictv_name": r["virus_ictv_name"],
                "eppo_code": "",
                "status_raw": status_raw,
                "status_group": group,
                "section": title,
                "year_added": year,
                "effective_date": "",
                "source_url": url,
                "source_tier": "official_law",
                "notes": "Parsed from IPPC NRO regulated-pest list; category from the list title.",
            })
        if iso3 not in have and picked:
            have.add(iso3)
            added_j.append({
                "jurisdiction_id": iso3, "jurisdiction_name": country, "iso3": iso3,
                "region": region, "authority": "NPPO (IPPC NRO submission)",
                "list_name": title, "official_url": url,
                "coverage": "entry_level_official", "applies_to": iso3,
                "last_checked": TODAY, "notes": "IPPC NRO regulated-pest list; virus names matched against local lexicon.",
            })
        local_dir = MIRROR / country
        local_dir.mkdir(parents=True, exist_ok=True)
        dst = local_dir / f"{iso3}{ext}"
        if not dst.exists():
            shutil.copy2(path, dst)
        mirrored.append({
            "country": country, "kind": "ippc", "title": title,
            "source_url": url, "local_path": f"{country}\\{iso3}{ext}",
            "bytes": dst.stat().st_size,
            "sha256": hashlib.sha256(dst.read_bytes()).hexdigest(),
            "content_type": "application/pdf" if ext == ".pdf" else "application/msword",
            "status": "ok", "error": "",
            "fetched_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        })

    print("new rows", len(new_rows), "new jurisdictions", len(added_j), "skipped", skipped, flush=True)
    if args.dry_run:
        return 0

    cols = ["jurisdiction_id", "virus_name_raw", "virus_ictv_name", "eppo_code",
            "status_raw", "status_group", "section", "year_added", "effective_date",
            "source_url", "source_tier", "notes"]
    if new_rows:
        with open(STATUSES, "a", encoding="utf-8", newline="") as f:
            for r in new_rows:
                f.write("\t".join(r[k] for k in cols) + "\n")
    if added_j:
        jcols = ["jurisdiction_id", "jurisdiction_name", "iso3", "region", "authority",
                 "list_name", "official_url", "coverage", "applies_to", "last_checked", "notes"]
        with open(JURISDICTIONS, "a", encoding="utf-8", newline="") as f:
            for r in added_j:
                f.write("\t".join(r[k] for k in jcols) + "\n")
    manifest = json.loads(MIRROR_MANIFEST.read_text(encoding="utf-8"))
    have_urls = {d.get("source_url") for d in manifest["documents"]}
    added_docs = [d for d in mirrored if d["source_url"] not in have_urls]
    manifest["documents"].extend(added_docs)
    MIRROR_MANIFEST.write_text(json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8")
    print("mirror documents", len(manifest["documents"]), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
