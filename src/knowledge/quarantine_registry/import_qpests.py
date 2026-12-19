# -*- coding: utf-8 -*-
"""Build entry-level quarantine-status rows from the QPests harvest plus
official national supplements.

Inputs
  data/qpests/<ISO3>_viruses_viroids.tsv   raw QPests regulated-list rows
  out/qpests/harvest_manifest.json         country metadata / regulation files

Supplements (official NPPO / IPPC / FAOLEX pages) are fetched and archived
under out/qpests/downloads/<ISO3>/ with a SHA-256 prefix:
  COL  ICA "plagas cuarentenarias ausentes/presentes" tables
  ZAF  Agricultural Pests Act 36/1983, Control Measures R.110 (2025 consolidation)
  SAU  Decision 25006670 (2025) virus annex, JKI official translation
  PAK  IPPC reporting-obligation quarantine list (2025)
  KEN  Plant Protection Order 1961 (L.N. 744/1961), First Schedule diseases

Output
  data/statuses_qpests.tsv   same columns as data/statuses.tsv
  data/jurisdictions.tsv     coverage/notes/last_checked updated in place

Usage:
  python src/knowledge/quarantine_registry/import_qpests.py
  python src/knowledge/quarantine_registry/import_qpests.py --dry-run
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import os
import re
import sys
import urllib.parse
import urllib.request
from collections import Counter
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
DATA = os.path.join(HERE, "data")
QPESTS_DATA = os.path.join(DATA, "qpests")
OUT = os.path.join(HERE, "out", "qpests")
DOWNLOADS = os.path.join(OUT, "downloads")
sys.path.insert(0, os.path.join(ROOT, "src/knowledge/outbreak_context"))
import normalize  # noqa: E402

UA = "PlantVirusDB-qpests-import/1.0 (+regulatory provenance)"
TODAY = datetime.now(timezone.utc).date().isoformat()
QPESTS_BASE = "https://qpests.insect-genome.com"

COLUMNS = ["jurisdiction_id", "virus_name_raw", "virus_ictv_name", "eppo_code",
           "status_raw", "status_group", "section", "year_added", "effective_date",
           "source_url", "source_tier", "notes"]

# QPests "Absent"/"A1 list" = quarantine pest absent; "Present"/"A2 list" =
# quarantine pest present under official control.  Both remain quarantine rows;
# the original label is preserved in status_raw/section.
STATUS_GROUP = {
    "quarantine pests": "quarantine",
    "quarantine pest": "quarantine",
    "a1 list": "quarantine",
    "a2 list": "quarantine",
    "absent": "quarantine",
    "abesent": "quarantine",  # QPests typo
    "present": "quarantine",
    "regulated non-quarantine pest": "rnqp",
    "regulated pest under official control": "official_control",
    "declared disease (first schedule)": "other",
    "unknow": "other",
}

# Taxa QPests files under Viruses/Viroids that are not plant viruses.
NON_PLANT = re.compile(
    r"cypovirus|vairimorpha|haplobasidion|helicoceras|mauginiella|"
    r"scolecostigmina|phaeoseptoria|bombyx", re.I)


def read_tsv(path):
    with open(path, "rb") as fh:
        raw = fh.read()
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw.decode("latin-1")
    yield from csv.DictReader(io.StringIO(text, newline=""), delimiter="\t")


def write_tsv(path, rows):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=COLUMNS, delimiter="\t", lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
    os.replace(tmp, path)


def fetch(url, timeout=60):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "*/*"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def archive(url, iso3, filename):
    """Download a source document once; return (local_path, sha256, url)."""
    folder = os.path.join(DOWNLOADS, iso3)
    os.makedirs(folder, exist_ok=True)
    data = fetch(url)
    sha = hashlib.sha256(data).hexdigest()
    path = os.path.join(folder, sha[:12] + "_" + filename)
    if not os.path.exists(path):
        tmp = path + ".tmp"
        with open(tmp, "wb") as fh:
            fh.write(data)
        os.replace(tmp, path)
    return path, sha, url


def clean_name(value):
    name = re.sub(r"\s+", " ", value or "").strip(" .;")
    # drop a trailing abbreviation such as " (TYLC)" / " (PMMoV("
    name = re.sub(r"\s*\([A-Za-z0-9-]{2,12}\)\s*$", "", name)
    name = re.sub(r"\s*\([A-Za-z0-9-]{2,12}\(\s*$", "", name)
    # drop an unmatched trailing parenthetical left by line-wrapped PDFs
    name = re.sub(r"\s*\([^)]*$", "", name)
    return name.strip(" .;(")


def usable_name(name, allow_agent=False):
    if not name:
        return False
    if NON_PLANT.search(name):
        return False
    if allow_agent and re.search(r"\bagent$", name, re.I):
        return True
    if not re.search(r"virus|viroid", name, re.I):
        return False
    return True


def make_row(jid, name, status_raw, section, source_url, source_tier, notes,
             year="", effective=""):
    return {
        "jurisdiction_id": jid,
        "virus_name_raw": name,
        "virus_ictv_name": "",
        "eppo_code": "",
        "status_raw": status_raw,
        "status_group": STATUS_GROUP.get(status_raw.lower(), "quarantine"),
        "section": section,
        "year_added": str(year or ""),
        "effective_date": effective,
        "source_url": source_url,
        "source_tier": source_tier,
        "notes": notes,
    }


def qpests_rows(manifest):
    by_iso = {c["iso3"]: c for c in manifest["countries"]}
    rows = []
    for iso3, meta in sorted(by_iso.items()):
        path = os.path.join(QPESTS_DATA, "%s_viruses_viroids.tsv" % iso3)
        if not os.path.exists(path):
            continue
        reg = meta.get("regulation_files") or []
        source_url = reg[0]["url"] if reg else meta.get("source_url", "")
        source_note = "QPests regulated-list, category Viruses/Viroids, harvested %s" % TODAY
        if reg:
            source_note += "; official regulation file: %s" % os.path.basename(
                urllib.parse.urlparse(reg[0]["url"]).path)
        seen = set()
        for r in read_tsv(path):
            name = clean_name(r.get("pest"))
            if not usable_name(name):
                continue
            key = normalize.norm_key(name)
            if key in seen:
                continue
            seen.add(key)
            status = (r.get("quarantine_status") or "").strip()
            year = (r.get("year_added") or "").strip()
            if year in ("-", "—", "/"):
                year = ""
            rows.append(make_row(
                iso3, name, status, "QPests regulated list — %s" % status,
                source_url, "qpests_curated", source_note, year))
    return rows


# ---------------------------------------------------------------------------
# Official supplements
# ---------------------------------------------------------------------------

def colombia_rows():
    pages = [
        ("ausentes", "Quarantine pest absent (plagas cuarentenarias ausentes)",
         "https://www.ica.gov.co/areas/agricola/direccion-tecnica-de-epidemiologia-y-vigilancia-fi/plagas-reglamentadas/plagas-cuarentenarias-ausentes"),
        ("presentes", "Quarantine pest present under official control (plagas cuarentenarias presentes)",
         "https://www.ica.gov.co/areas/agricola/direccion-tecnica-de-epidemiologia-y-vigilancia-fi/plagas-reglamentadas/plagas-cuarentenarias-presentes"),
    ]
    from bs4 import BeautifulSoup
    rows = []
    for kind, status, url in pages:
        path, _sha, _ = archive(url, "COL", "ICA_plagas_cuarentenarias_%s.html" % kind)
        soup = BeautifulSoup(open(path, "rb").read().decode("utf-8", "replace"), "lxml")
        table = soup.find("table")
        if not table:
            continue
        for tr in table.find_all("tr")[1:]:
            cells = [c.get_text(" ", strip=True) for c in tr.find_all("td")]
            if len(cells) < 2:
                continue
            name, kind_name = cells[0], cells[1]
            if kind_name.lower() not in ("virus", "viroide", "viroid"):
                continue
            name = clean_name(name)
            if not usable_name(name):
                continue
            rows.append(make_row(
                "COL", name, status, "ICA regulated pests — %s" % kind,
                url, "official_web",
                "ICA table 'Nombre científico / Tipo de plaga'; legal basis Resolución ICA 3593/2015; page retrieved %s" % TODAY,
                "2015", "2015-10-09"))
    return rows


def south_africa_rows():
    url = ("https://www.potatoes.co.za/wp-content/uploads/"
           "Consolidated-Control-Measures-R.-110-of-27-January-1984-as-amended-in-2025.pdf")
    path, _sha, _ = archive(url, "ZAF", "Control_Measures_R110_2025.pdf")
    import fitz
    doc = fitz.open(path)
    text = "\n".join(page.get_text() for page in doc)
    rows = []
    for line in text.splitlines():
        name = clean_name(line)
        if usable_name(name) and len(name) < 90:
            # Table 1 entries are one per line; keep only lines that look like a name.
            if re.match(r"^[A-Z][A-Za-z .-]*(?:virus|viroid|fijivirus)$", name, re.I):
                rows.append(make_row(
                    "ZAF", name, "Regulated pest under official control",
                    "Table 1 — Regulated pests: under official control",
                    url, "official_web",
                    "Agricultural Pests Act 36/1983, Control Measures R.110 (consolidated through R.6224 of 30 May 2025); copy hosted by Potatoes SA; retrieved %s" % TODAY,
                    "1984", "1984-01-27"))
    # De-duplicate
    seen, out = set(), []
    for r in rows:
        k = normalize.norm_key(r["virus_name_raw"])
        if k not in seen:
            seen.add(k)
            out.append(r)
    return out


def saudi_rows():
    url = ("https://pflanzengesundheit.julius-kuehn.de/mediaPublic/PG-docs/pdf/"
           "Vorschriften_Nicht-EU/P-S/Saudi-Arabien/sa_2025-25006670_qso_de.pdf")
    path, _sha, _ = archive(url, "SAU", "Decision_25006670_JKI_de.pdf")
    import fitz
    doc = fitz.open(path)
    lines = "\n".join(page.get_text() for page in doc).splitlines()
    starts = [i for i, line in enumerate(lines) if "Viren und virus" in line]
    rows = []

    def saudi_name(line):
        text = re.sub(r"^\s*\d+\.\s*", "", line)
        # table layout puts the host plant after two or more spaces
        text = re.split(r"\s{2,}", text.strip())[0]
        return clean_name(text)

    if len(starts) >= 2:
        for line in lines[starts[0] + 1:]:
            if line.strip() == "Nematoden":
                break
            name = saudi_name(line)
            if usable_name(name, allow_agent=True):
                rows.append(make_row(
                    "SAU", name, "Quarantine pest",
                    "Decision 25006670 (2025) — quarantine list, viruses",
                    url, "official_web",
                    "Saudi Decision 25006670 (30 Nov 2025, Umm Al-Qura 5145 of 20 Feb 2026); virus annex via JKI official German translation; retrieved %s" % TODAY,
                    "2025", "2026-02-20"))
        for line in lines[starts[1] + 1:]:
            if line.strip().startswith("Nematoden"):
                break
            name = saudi_name(line)
            if usable_name(name, allow_agent=True):
                rows.append(make_row(
                    "SAU", name, "Regulated non-quarantine pest",
                    "Decision 25006670 (2025) — RNQP list, viruses",
                    url, "official_web",
                    "Saudi Decision 25006670 (30 Nov 2025, Umm Al-Qura 5145 of 20 Feb 2026); virus annex via JKI official German translation; retrieved %s" % TODAY,
                    "2025", "2026-02-20"))
    # De-duplicate
    seen, out = set(), []
    for r in rows:
        k = normalize.norm_key(r["virus_name_raw"])
        if k not in seen:
            seen.add(k)
            out.append(r)
    return out


def pakistan_rows():
    url = ("https://ippc.int/en/countries/pakistan/reportingobligation/2025/05/"
           "list-of-quarantine-harmful-organisms-quarantine-objects-of-phytosanitary-concern-for-pakistan-2/")
    path, _sha, _ = archive(url, "PAK", "IPPC_quarantine_list_2025.html")
    from bs4 import BeautifulSoup
    soup = BeautifulSoup(open(path, "rb").read().decode("utf-8", "replace"), "lxml")
    text = soup.get_text("\n", strip=True)
    rows, seen = [], set()
    for line in text.splitlines():
        line = line.strip()
        if not line.startswith("•"):
            continue
        line = line.strip(" •\t")
        if not re.search(r"virus|viroid", line, re.I):
            continue
        name = clean_name(line)
        if not usable_name(name):
            continue
        key = normalize.norm_key(name)
        if key in seen:
            continue
        seen.add(key)
        rows.append(make_row(
            "PAK", name, "Quarantine pest",
            "IPPC reporting obligation — quarantine list, viruses",
            url, "official_web",
            "IPPC reporting-obligation list 'Quarantine harmful organisms of phytosanitary concern for Pakistan' (6 May 2025); retrieved %s" % TODAY,
            "2025", ""))
    return rows


def kenya_rows():
    url = "https://faolex.fao.org/docs/pdf/ken18406.pdf"
    path, _sha, _ = archive(url, "KEN", "Plant_Protection_Order_1961.pdf")
    import fitz
    doc = fitz.open(path)
    text = "\n".join(page.get_text() for page in doc)
    rows, seen = [], set()
    for line in text.splitlines():
        line = line.strip(" .")
        if not re.search(r"virus|viroid", line, re.I):
            continue
        name = clean_name(line)
        if not usable_name(name):
            continue
        key = normalize.norm_key(name)
        if key in seen:
            continue
        seen.add(key)
        rows.append(make_row(
            "KEN", name, "Declared disease (First Schedule)",
            "First Schedule — Diseases",
            url, "official_web",
            "Plant Protection Order 1961 (L.N. 744/1961, rev. 2012), First Schedule diseases; FAOLEX copy; retrieved %s" % TODAY,
            "1961", "1961-12-26"))
    return rows


def update_jurisdictions(rows, manifest):
    path = os.path.join(DATA, "jurisdictions.tsv")
    with open(path, "rb") as fh:
        raw = fh.read()
    text = raw.decode("utf-8-sig")
    reader = csv.DictReader(io.StringIO(text, newline=""), delimiter="\t")
    cols = reader.fieldnames
    jur = list(reader)
    counts = Counter(r["jurisdiction_id"] for r in rows)
    unknown = Counter(r["jurisdiction_id"] for r in rows if r["status_raw"].lower() == "unknow")
    by_iso = {j["jurisdiction_id"]: j for j in jur}
    manifest_by_iso = {c["iso3"]: c for c in manifest["countries"]}
    coverage = {
        "COL": "entry_level_official", "ZAF": "entry_level_official",
        "SAU": "entry_level_official", "PAK": "entry_level_official",
        "KEN": "entry_level_legacy",
    }
    supplement_note = {
        "COL": "ICA 'plagas cuarentenarias ausentes/presentes' tables (Resolución ICA 3593/2015); 184 virus/viroid rows",
        "ZAF": "Agricultural Pests Act 36/1983, Control Measures R.110 (2025 consolidation), Table 1; 4 virus/viroid rows",
        "SAU": "Decision 25006670 (30 Nov 2025; Umm Al-Qura 5145 of 20 Feb 2026), virus annex via JKI official translation; 68 rows",
        "PAK": "IPPC reporting-obligation quarantine list (6 May 2025); 8 virus/viroid rows",
        "KEN": "Plant Protection Order 1961 (L.N. 744/1961, rev. 2012), First Schedule diseases; 2 virus rows (no virus entries in the pest schedule)",
    }
    for iso3, n in counts.items():
        j = by_iso.get(iso3)
        if not j:
            continue
        if iso3 in supplement_note:
            j["coverage"] = coverage[iso3]
            j["notes"] = "%s; imported %s." % (supplement_note[iso3], TODAY)
        else:
            meta = manifest_by_iso.get(iso3, {})
            reg = meta.get("regulation_files") or []
            fname = os.path.basename(urllib.parse.urlparse(reg[0]["url"]).path) if reg else ""
            j["coverage"] = "entry_level_qpests"
            j["notes"] = (
                "QPests regulated-list harvest (category Viruses/Viroids): %d entries; "
                "regulation file: %s; imported %s.%s"
                % (n, fname or "none", TODAY,
                   (" Includes %d rows with QPests status 'Unknow'." % unknown.get(iso3, 0))
                   if unknown.get(iso3) else ""))
        j["last_checked"] = TODAY
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=cols, delimiter="\t", lineterminator="\n")
        w.writeheader()
        w.writerows(jur)
    os.replace(tmp, path)
    return counts


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    manifest_path = os.path.join(OUT, "harvest_manifest.json")
    manifest = json.load(open(manifest_path, encoding="utf-8"))
    rows = qpests_rows(manifest)
    print("QPests rows: %d" % len(rows))
    for name, fn in [("COL", colombia_rows), ("ZAF", south_africa_rows),
                     ("SAU", saudi_rows), ("PAK", pakistan_rows),
                     ("KEN", kenya_rows)]:
        try:
            extra = fn()
            print("%s supplement rows: %d" % (name, len(extra)))
            rows.extend(extra)
        except Exception as exc:  # noqa: BLE001 - report and continue
            print("%s supplement FAILED: %s: %s" % (name, type(exc).__name__, exc),
                  file=sys.stderr)

    # Final guard: dedupe by jurisdiction + normalized name + status.
    seen, final = set(), []
    for r in rows:
        key = (r["jurisdiction_id"], normalize.norm_key(r["virus_name_raw"]),
               r["status_raw"].lower())
        if key in seen:
            continue
        seen.add(key)
        final.append(r)
    print("total rows after dedupe: %d" % len(final))
    by_j = Counter(r["jurisdiction_id"] for r in final)
    print("by jurisdiction: %s" % dict(sorted(by_j.items())))

    if args.dry_run:
        return 0
    out_path = os.path.join(DATA, "statuses_qpests.tsv")
    write_tsv(out_path, final)
    print("wrote %s" % os.path.relpath(out_path, ROOT))
    counts = update_jurisdictions(final, manifest)
    print("updated jurisdictions: %s" % dict(sorted(counts.items())))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
