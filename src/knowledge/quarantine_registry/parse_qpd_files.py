# -*- coding: utf-8 -*-
"""Import the remaining QPD-hosted national pest lists.

Fifteen jurisdictions that QPD curates but we had not imported yet.  Files come
from qpests.insect-genome.com/media/legislation/ and are mirrored locally.
Text sources: pdftotext (PDF), python-docx (DOCX), antiword (DOC), pandas
(XLSX); PDFs without a text layer are OCRed with RapidOCR.

Usage:
    python src/knowledge/quarantine_registry/parse_qpd_files.py [--dry-run]
"""
from __future__ import annotations

import argparse
import csv
import glob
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

CACHE = HERE / "out" / "ippc" / "qpd_files"
OCR_DIR = HERE / "out" / "ippc" / "qpd_ocr"
STATUSES = HERE / "data" / "statuses.tsv"
JURISDICTIONS = HERE / "data" / "jurisdictions.tsv"
MIRROR = Path("D:/acdrun/country_mirror")
MIRROR_MANIFEST = ROOT / "data" / "site" / "country_files_mirror.json"
UA = {"User-Agent": "Mozilla/5.0 Chrome/120"}
TODAY = datetime.now(timezone.utc).date().isoformat()
MEDIA = "https://qpests.insect-genome.com/media/legislation/"

# iso3, country, region, group, list title, [file urls]
SOURCES = [
    ("ALB", "Albania", "Europe", "quarantine", "Annex I Part A harmful organisms banned (Albania)",
     [MEDIA + "HARMFUL_ORGANISMS_WHOSE_INTRODUCTION_INTO_AND_SPREAD_WITHIN_ALBANIA.pdf"]),
    ("BTN", "Bhutan", "Asia", "quarantine", "Plant Quarantine Rules of Bhutan (2003)",
     [MEDIA + "Plant_Quarantine_Rules_of_Bhutan_2003.pdf"]),
    ("GTM", "Guatemala", "Americas", "regulated", "Lista de plagas reglamentadas (Guatemala)",
     [MEDIA + "Guatemala_Ng55UH7.pdf"]),
    ("IRQ", "Iraq", "Asia", "quarantine", "List of Regulated Pests in Iraq Environment (A list)",
     [MEDIA + "Iraq_lDJqRjj.pdf"]),
    ("IRQ", "Iraq", "Asia", "regulated", "List of Regulated Pests in Iraq Environment (B list)",
     [MEDIA + "Iraq_B_uKAk55l.pdf"]),
    ("JOR", "Jordan", "Asia", "quarantine", "List of quarantine organisms (Jordan)",
     [MEDIA + "Jordan_Hz3Xvzk.xlsx"]),
    ("MLI", "Mali", "Africa", "regulated", "Liste des organismes nuisibles (Mali)",
     [MEDIA + "Mali_fG6ulFJ.doc"]),
    ("MHL", "Marshall Islands", "Oceania", "regulated", "ROP Regulated Pest Working List (Marshall Islands)",
     [MEDIA + "Marshall_island_hoT6kOj.docx"]),
    ("MDA", "Moldova", "Europe", "regulated", "Список основных вредителей и болезней (Moldova)",
     [MEDIA + "Moldova-Republic_of_AGrAXac.doc"]),
    ("NOR", "Norway", "Europe", "regulated", "Forskrift for innførsel av planter (Norway)",
     [MEDIA + "Norway_MBJjUHT.pdf"]),
    ("OMN", "Oman", "Asia", "regulated", "List of regulated pests (Oman)",
     [MEDIA + "Oman_DgcrySK.pdf"]),
    ("PLW", "Palau", "Oceania", "regulated", "ROP Regulated Pest Working List (Palau)",
     [MEDIA + "Palau_g7EtMC9.docx"]),
    ("PAN", "Panama", "Americas", "regulated", "Lista de plagas reglamentadas (Panamá 2018)",
     [MEDIA + "Panama_I0T40Do.pdf"]),
    ("QAT", "Qatar", "Asia", "regulated", "List of regulated pests (Qatar)",
     [MEDIA + "Qatar_C8p8jXT.pdf"]),
    ("KNA", "Saint Kitts and Nevis", "Americas", "quarantine", "List of regulated pests (Saint Kitts and Nevis)",
     [MEDIA + "Saint_Kitts_and_Nevis_T9pXjPd.doc"]),
    ("STP", "Sao Tome and Principe", "Africa", "regulated", "Lista das principais pragas e doenças (São Tomé e Príncipe)",
     [MEDIA + "Sao_Tome_and_Principe_lLlff18.docx"]),
]


def norm(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip()


def download(url: str) -> Path:
    CACHE.mkdir(parents=True, exist_ok=True)
    path = CACHE / (hashlib.sha1(url.encode()).hexdigest()[:10] + Path(url).suffix.lower())
    if not path.exists() or path.stat().st_size == 0:
        req = urllib.request.Request(url, headers=UA)
        path.write_bytes(urllib.request.urlopen(req, timeout=240).read())
    return path


def ocr_pdf(path: Path, tag: str) -> str:
    OCR_DIR.mkdir(parents=True, exist_ok=True)
    cached = OCR_DIR / f"{tag}.txt"
    if cached.exists():
        return cached.read_text(encoding="utf-8")
    work = OCR_DIR / tag
    work.mkdir(exist_ok=True)
    for old in work.glob("p-*.png"):
        old.unlink()
    subprocess.run(["pdftoppm", "-r", "200", "-png", str(path), str(work / "p")],
                   check=True, timeout=600)
    from rapidocr_onnxruntime import RapidOCR
    eng = RapidOCR()
    parts = []
    files = sorted(glob.glob(str(work / "p-*.png")))
    for i, f in enumerate(files):
        try:
            res, _ = eng(f)
            parts.append("\n".join(x[1] for x in res) if res else "")
        except Exception:
            parts.append("")
        if (i + 1) % 10 == 0:
            print("ocr", tag, i + 1, "/", len(files), flush=True)
    text = "\n".join(parts)
    cached.write_text(text, encoding="utf-8")
    return text


def extract(path: Path, tag: str) -> str:
    ext = path.suffix.lower()
    if ext == ".pdf":
        out = subprocess.run(["pdftotext", "-layout", "-enc", "UTF-8", str(path), "-"],
                             capture_output=True, timeout=300)
        text = out.stdout.decode("utf-8", "replace")
        if len(text.strip()) < 200:
            print("  OCR needed:", path.name, flush=True)
            text = ocr_pdf(path, tag)
        return text
    if ext == ".xlsx":
        import pandas as pd
        xl = pd.ExcelFile(path)
        chunks = []
        for sheet in xl.sheet_names:
            df = xl.parse(sheet, header=None)
            chunks.append("\n".join(str(v) for v in df.iloc[:, 0].dropna()))
        return "\n".join(chunks)
    return read_text(path)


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

    pat, _ = build_patterns()
    existing = read_tsv(STATUSES)
    seen = {(r["jurisdiction_id"], norm(r["virus_name_raw"]).lower(), r["status_raw"], r["source_url"])
            for r in existing}
    jrows = read_tsv(JURISDICTIONS)
    have = {r["jurisdiction_id"] for r in jrows}

    new_rows: list[dict] = []
    added_j: dict[str, dict] = {}
    mirrored: list[dict] = []

    for iso3, country, region, group, title, urls in SOURCES:
        combined: dict[str, dict] = {}
        for url in urls:
            path = download(url)
            tag = f"{iso3}_{hashlib.sha1(url.encode()).hexdigest()[:6]}"
            text = extract(path, tag)
            if len(text.strip()) < 200:
                print(iso3, "SKIP empty text", path.name, flush=True)
                continue
            for line in text.split("\n"):
                if not line.strip():
                    continue
                m = best(line, pat)
                if not m:
                    continue
                alias, canon = m
                combined.setdefault(norm(canon).lower(),
                                    {"virus_name_raw": norm(alias), "virus_ictv_name": canon})
            local_dir = MIRROR / country
            local_dir.mkdir(parents=True, exist_ok=True)
            dst = local_dir / f"{iso3}_{hashlib.sha1(url.encode()).hexdigest()[:8]}{path.suffix.lower()}"
            if not dst.exists():
                shutil.copy2(path, dst)
            mirrored.append({
                "country": country, "kind": "qpd", "title": title,
                "source_url": url, "local_path": f"{country}\\{dst.name}",
                "bytes": dst.stat().st_size,
                "sha256": hashlib.sha256(dst.read_bytes()).hexdigest(),
                "content_type": ("application/pdf" if dst.suffix.lower() == ".pdf"
                                 else "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
                                 if dst.suffix.lower() == ".docx" else
                                 "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
                                 if dst.suffix.lower() == ".xlsx" else "application/msword"),
                "status": "ok", "error": "",
                "fetched_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            })
        print(iso3, "viruses", len(combined), flush=True)
        if not combined:
            continue
        status_raw = ("Quarantine pest (%s list)" if group == "quarantine"
                      else "Regulated pest (%s list)") % country
        for r in combined.values():
            key = (iso3, r["virus_name_raw"].lower(), status_raw, urls[0])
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
                "year_added": "",
                "effective_date": "",
                "source_url": urls[0],
                "source_tier": "official_law",
                "notes": "QPD-hosted national regulation file; virus names matched against local lexicon."
                         + ("" if len(urls) == 1 else " Multiple list parts merged."),
            })
        if iso3 not in have and iso3 not in added_j:
            added_j[iso3] = {
                "jurisdiction_id": iso3, "jurisdiction_name": country, "iso3": iso3,
                "region": region, "authority": "NPPO (QPD-hosted regulation)",
                "list_name": title, "official_url": urls[0],
                "coverage": "entry_level_official", "applies_to": iso3,
                "last_checked": TODAY, "notes": "QPD-hosted national regulation file; virus names matched against local lexicon.",
            }

    print("new rows", len(new_rows), "new jurisdictions", len(added_j), flush=True)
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
            for r in added_j.values():
                f.write("\t".join(r[k] for k in jcols) + "\n")
    manifest = json.loads(MIRROR_MANIFEST.read_text(encoding="utf-8"))
    have_urls = {d.get("source_url") for d in manifest["documents"]}
    manifest["documents"].extend([d for d in mirrored if d["source_url"] not in have_urls])
    MIRROR_MANIFEST.write_text(json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8")
    print("mirror documents", len(manifest["documents"]), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
