# -*- coding: utf-8 -*-
"""Import the scanned Burkina Faso quarantine list via OCR.

The IPPC NRO PDF (Arrêté n°2021-… liste des organismes nuisibles de quarantaine)
has no text layer, so pdftotext returns nothing.  This script renders the pages
with pdftoppm, OCRs them with RapidOCR, matches virus names against the local
lexicon, and writes BFA rows into the registry.

The OCR text is cached at out/ippc/BFA_ocr.txt; delete it to force re-OCR.

Usage:
    python src/knowledge/quarantine_registry/parse_bfa_ocr.py [--dry-run]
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

from extract_country_virus_mentions import build_patterns  # noqa: E402

CACHE = HERE / "out" / "ippc"
STATUSES = HERE / "data" / "statuses.tsv"
JURISDICTIONS = HERE / "data" / "jurisdictions.tsv"
MIRROR = Path("D:/acdrun/country_mirror")
MIRROR_MANIFEST = ROOT / "data" / "site" / "country_files_mirror.json"
URL = ("https://assets.ippc.int/static/media/files/reportingobligation/2022/09/07/"
       "Arr%C3%AAt%C3%A9_liste_des_organismes_nuisibles_faisant_lobjet_de_quarantaine_vegetale_au_BF.pdf")
PDF = CACHE / "BFA.pdf"
OCR_TXT = CACHE / "BFA_ocr.txt"
TODAY = datetime.now(timezone.utc).date().isoformat()
TITLE = "Arrêté n°2021 portant mise à jour de la liste des organismes nuisibles de quarantaine (Burkina Faso)"


def norm(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip()


def ensure_pdf() -> Path:
    CACHE.mkdir(parents=True, exist_ok=True)
    if not PDF.exists() or PDF.stat().st_size == 0:
        req = urllib.request.Request(URL, headers={"User-Agent": "curl/8.0"})
        PDF.write_bytes(urllib.request.urlopen(req, timeout=180).read())
    return PDF


def ocr() -> str:
    if OCR_TXT.exists():
        return OCR_TXT.read_text(encoding="utf-8")
    work = CACHE / "bfa_pages"
    work.mkdir(exist_ok=True)
    for old in work.glob("p-*.png"):
        old.unlink()
    subprocess.run(["pdftoppm", "-r", "200", "-png", str(PDF), str(work / "p")],
                   check=True, timeout=300)
    from rapidocr_onnxruntime import RapidOCR
    eng = RapidOCR()
    parts = []
    for i, f in enumerate(sorted(glob.glob(str(work / "p-*.png")))):
        try:
            res, _ = eng(f)
            parts.append("\n".join(x[1] for x in res) if res else "")
        except Exception:
            parts.append("")
        if (i + 1) % 10 == 0:
            print("ocr", i + 1, flush=True)
    text = "\n".join(parts)
    OCR_TXT.write_text(text, encoding="utf-8")
    return text


def read_tsv(path: Path) -> list[dict]:
    return list(csv.DictReader(io.StringIO(path.read_text(encoding="utf-8-sig"), newline=""),
                               delimiter="\t"))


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


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    ensure_pdf()
    text = ocr()
    pat, _ = build_patterns()
    low = text.lower()
    found: dict[str, dict] = {}
    for end, (name, canon) in pat.iter(low):
        start = end - len(name) + 1
        prev = low[start - 1] if start else " "
        nxt = low[end + 1] if end + 1 < len(low) else " "
        if prev.isalpha() or nxt.isalpha():
            continue
        key = norm(canon).lower()
        found.setdefault(key, {"virus_name_raw": norm(name), "virus_ictv_name": canon})
    # names verified in the OCR text but absent from the alias index
    for raw in ("Cowpea mottle virus", "Imperata yellow mottle virus"):
        if re.search(raw.replace(" ", r"\s*"), text, re.I):
            found.setdefault(raw.lower(), {"virus_name_raw": raw, "virus_ictv_name": ""})

    status_raw = "Quarantine pest (Burkina Faso 2021 list)"
    existing = read_tsv(STATUSES)
    seen = {(r["jurisdiction_id"], norm(r["virus_name_raw"]).lower(), r["status_raw"], r["source_url"])
            for r in existing}
    new_rows = []
    for key, r in found.items():
        if ("BFA", r["virus_name_raw"].lower(), status_raw, URL) in seen:
            continue
        seen.add(("BFA", r["virus_name_raw"].lower(), status_raw, URL))
        new_rows.append({
            "jurisdiction_id": "BFA",
            "virus_name_raw": r["virus_name_raw"],
            "virus_ictv_name": r["virus_ictv_name"],
            "eppo_code": "",
            "status_raw": status_raw,
            "status_group": "quarantine",
            "section": TITLE,
            "year_added": "2021",
            "effective_date": "",
            "source_url": URL,
            "source_tier": "official_law",
            "notes": "OCR (RapidOCR, 200 dpi) of the scanned IPPC NRO PDF; names verified against the OCR text.",
        })
    print("ocr chars", len(text), "matched", len(found), "new rows", len(new_rows), flush=True)
    if args.dry_run:
        return 0

    cols = ["jurisdiction_id", "virus_name_raw", "virus_ictv_name", "eppo_code",
            "status_raw", "status_group", "section", "year_added", "effective_date",
            "source_url", "source_tier", "notes"]
    if new_rows:
        with open(STATUSES, "a", encoding="utf-8", newline="") as f:
            for r in new_rows:
                f.write("\t".join(r[k] for k in cols) + "\n")

    jrows = read_tsv(JURISDICTIONS)
    if not any(r["jurisdiction_id"] == "BFA" for r in jrows):
        with open(JURISDICTIONS, "a", encoding="utf-8", newline="") as f:
            f.write("\t".join([
                "BFA", "Burkina Faso", "BFA", "Africa",
                "Ministère de l'Agriculture (DPVC)", TITLE, URL,
                "entry_level_official", "BFA", TODAY,
                "Scanned IPPC NRO PDF; text obtained by OCR (RapidOCR, 200 dpi).",
            ]) + "\n")
        print("added jurisdiction BFA", flush=True)

    local_dir = MIRROR / "Burkina Faso"
    local_dir.mkdir(parents=True, exist_ok=True)
    dst = local_dir / "BFA_quarantine_list_2021.pdf"
    if not dst.exists():
        shutil.copy2(PDF, dst)
    manifest = json.loads(MIRROR_MANIFEST.read_text(encoding="utf-8"))
    if URL not in {d.get("source_url") for d in manifest["documents"]}:
        manifest["documents"].append({
            "country": "Burkina Faso",
            "kind": "ippc",
            "title": TITLE,
            "source_url": URL,
            "local_path": "Burkina Faso\\BFA_quarantine_list_2021.pdf",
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
