# -*- coding: utf-8 -*-
"""Derive per-record virus-name hints from the paper title of PDF-sourced
photos whose label is an unresolved abbreviation.

Writes data/site/photos_virus_doc_hints.tsv (photo_id, raw, species, doi,
evidence).  build_virus_canon.py consumes it as its last-resort authority,
keyed by photo_id, so a hint can never leak to a different record.

Accept rules (deliberately conservative)
----------------------------------------
* candidates are suffix n-grams of the title ending in virus/viroid, longest
  first, resolved through the normal authorities;
* a real abbreviation is adopted only when the resolved name's initials equal
  the abbreviation (CYMV -> Catharanthus yellow mosaic virus: CYMV);
* junk labels ("ICTV") are adopted only when the title yields exactly one
  resolved species;
* a dead DOI / title without a virus name yields no hint.

Run:
    python fetch_title_hints.py          # writes the TSV
    python fetch_title_hints.py --dry    # print only
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import re
import sys
import time
import urllib.parse
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
DATA = os.path.join(ROOT, "data", "site")
GALLERY = os.path.join(DATA, "unified_gallery.json")
OUT = os.path.join(DATA, "photos_virus_doc_hints.tsv")

sys.path.insert(0, HERE)
from build_virus_canon import SpeciesResolver, is_junk, norm  # noqa: E402

ABBR = re.compile(r"^[A-Z][A-Z0-9\-]{1,9}$")
JUNK_LABELS = {"ICTV", "UNIV"}
TAIL_RE = re.compile(r"((?:[A-Za-z0-9\-\']+\s+){1,9}(?:virus|viroid)s?)(?:\s+(\d{1,2}))?", re.I)
DOI_RE = re.compile(r"doi:([^\s)]+)")
# "Catharanthus yellow mosaic virus" (CYMV) / Name (ABBR) definitions
DEF_RE = re.compile(
    r"[\"“]([A-Z][\w\-\' ]{4,90}?(?:virus|viroid))[\"”]\s*\(([A-Z0-9\-]{2,10})\)"
    r"|((?:[A-Z][\w\-\']+\s+){1,8}(?:virus|viroid))\s*\(([A-Z0-9\-]{2,10})\)")

EUTILS = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils"

# "tentatively named <Name> (ABBR)" / "designated as <Name>" — the study virus
# proposed by the paper (rule 3, used only when the record label is not defined)
PROPOSE_RE = re.compile(
    r"(?:nam(?:ed|e)|designated\s+as|proposed|provisionally\s+nam(?:ed|e))\s*"
    r"(?:it\s*)?(?:as\s*)?(?:a\s+)?(?:strain\s+of\s+[A-Za-z0-9\-]+\s+and\s+(?:designated\s+as\s+)?)?"
    r"[\"“]?([A-Za-z][\w\-\' ]{4,70}?(?:virus|viroid)s?(?:\s+\d{1,2})?)[\"”]?"
    r"(?:\s*\(([A-Z0-9\-]{2,10})\))?", re.I)


def definitions(text: str):
    """(name, abbr) pairs explicitly defined in the text."""
    out = []
    for m in DEF_RE.finditer(text or ""):
        name = (m.group(1) or m.group(3) or "").strip()
        abbr = (m.group(2) or m.group(4) or "").strip()
        if name and abbr:
            out.append((name, abbr))
    return out


def initials(s: str) -> str:
    words = re.findall(r"[A-Za-z]+", s)
    return "".join(w[0] for w in words
                   if w.lower() not in ("and", "of", "the", "with", "from", "in", "for", "a", "an")).upper()


def _get_retry(url: str, attempts: int = 3) -> str:
    """GET with backoff; NCBI 429s under parallel load are transient."""
    last = None
    for i in range(attempts):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "plant-virus-db/1.0"})
            return urllib.request.urlopen(req, timeout=20).read().decode("utf-8", "replace")
        except Exception as e:  # noqa: BLE001
            last = e
            time.sleep(1.2 * (i + 1))
    raise last if last else RuntimeError("request failed")


def _doi_variants(doi: str):
    """Acta Virologica DOIs are registered with underscores after the
    publisher prefix ("10.4149/av_2016_03_217") while the captions carry
    slashes throughout."""
    out = [doi]
    if doi.count("/") >= 3:
        prefix, rest = doi.split("/", 1)
        out.append(prefix + "/" + rest.replace("/", "_"))
    return out


def fetch_title(doi: str) -> str:
    for d in _doi_variants(doi):
        url = "https://api.crossref.org/works/" + urllib.parse.quote(d, safe="/")
        try:
            data = json.loads(_get_retry(url))
            title = ((data.get("message") or {}).get("title") or [""])[0]
            return re.sub(r"<[^>]+>", "", title).strip()
        except Exception:  # noqa: BLE001
            continue
    return ""


def fetch_abstract(doi: str) -> str:
    """PubMed abstract as plain text ('' when the DOI is not indexed)."""
    for d in _doi_variants(doi):
        try:
            data = json.loads(_get_retry(
                f"{EUTILS}/esearch.fcgi?db=pubmed&retmode=json&term="
                + urllib.parse.quote(f'"{d}"[DOI]')))
            ids = (data.get("esearchresult") or {}).get("idlist") or []
            if not ids:
                continue
            txt = _get_retry(f"{EUTILS}/efetch.fcgi?db=pubmed&retmode=text&rettype=abstract&id={ids[0]}")
            return re.sub(r"\s+", " ", txt)
        except Exception:  # noqa: BLE001
            continue
    return ""


def process(rec, res):
    """One record -> (hint row or None, log line)."""
    raw = (rec.get("virus_raw") or rec.get("virus_latin") or rec.get("virus") or "").strip()
    m = DOI_RE.search(rec.get("caption") or "")
    if not m:
        return None, f"  {raw:8s} no DOI in caption"
    doi = m.group(1)
    title = fetch_title(doi)
    abstract = fetch_abstract(doi)
    if not title and not abstract:
        return None, f"  {raw:8s} {doi}: dead DOI, no title/abstract"

    # rule 1: the paper itself defines "<Name>" (ABBR) matching the label
    defn = [(nm, ab) for nm, ab in definitions(title + " " + abstract)
            if ab.upper() == raw]
    verdict = None
    if defn:
        sp = res.resolve(defn[0][0])[0]
        if sp:
            verdict = (sp, f"abstract defines {defn[0][0]} ({defn[0][1]})")

    # rule 2: longest resolving suffix n-gram(s) of the title
    found = {}
    for mt in TAIL_RE.finditer(title):
        words = mt.group(1).split()
        for n in range(len(words), 1, -1):
            cand = " ".join(words[-n:]) + ((" " + mt.group(2)) if mt.group(2) else "")
            sp, _q = res.resolve(cand)
            if sp:
                found.setdefault(sp, cand)
                break

    label_ok = bool(res.resolve(raw)[0] or res.embedded_match(raw)[0])
    if not verdict:
        if not label_ok:
            if len(found) == 1:
                sp = next(iter(found))
                verdict = (sp, f"title unique: {found[sp]} (label unusable)")
        else:
            ok = [(sp, cand) for sp, cand in found.items() if initials(cand) == raw]
            if len(ok) == 1:
                verdict = (ok[0][0], f"initials {raw} == {ok[0][1]}")

    # rule 3: the paper's own study virus.  Only when the label names a
    # virus the paper does not define (the extraction grabbed a different
    # abbreviation than the paper's subject) and the paper proposes
    # exactly one resolvable virus name.
    if not verdict:
        proposals = {}
        for m2 in PROPOSE_RE.finditer(title + " " + abstract):
            nm = (m2.group(1) or "").strip()
            sp, _q = res.resolve(nm)
            if sp:
                proposals.setdefault(sp, nm)
        if len(proposals) == 1 and not label_ok:
            sp, nm = next(iter(proposals.items()))
            verdict = (sp, f"study virus: {nm} (label '{raw}' unusable)")

    # rule 3b: the title names exactly one resolvable virus and the paper
    # does not define the record's abbreviation -> that title virus is the
    # study subject (e.g. "Host range ... of croton yellow vein mosaic
    # virus" for an AYMV-labelled figure).
    if not verdict and not label_ok and len(found) == 1:
        sp, cand = next(iter(found.items()))
        verdict = (sp, f"study virus (title): {cand} (label '{raw}' unusable)")

    if verdict:
        sp, evidence = verdict
        species = res._species_of_name(sp) or sp
        return ({"photo_id": (rec.get("photo_id") or "").strip() or os.path.basename(rec.get("thumb") or ""),
                 "raw": raw,
                 "species": species,
                 "doi": doi,
                 "evidence": evidence},
                f"  ADOPT {raw:8s} -> {species}  ({evidence})")

    defs_other = [f'{nm} ({ab})' for nm, ab in definitions(title + " " + abstract)
                  if ab.upper() != raw][:3]
    why = ('abbr defined differently: ' + '; '.join(defs_other)) if defs_other else (
        'title has no virus name' if not found else
        'candidates do not match: ' + str(list(found.values())))
    return None, f"  skip  {raw:8s} {doi}: {why}"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry", action="store_true")
    ap.add_argument("--workers", type=int, default=4)
    args = ap.parse_args()

    res = SpeciesResolver()
    gallery = json.load(open(GALLERY, encoding="utf-8"))

    # carry forward previously accepted hints: records adopted in an earlier
    # run already carry virus_canon and would otherwise be skipped below
    rows = []
    seen = set()
    if os.path.exists(OUT):
        with open(OUT, encoding="utf-8") as f:
            for row in csv.DictReader([ln for ln in f if ln.strip() and not ln.startswith("#")],
                                      delimiter="\t"):
                pid = (row.get("photo_id") or "").strip()
                if pid and pid not in seen:
                    seen.add(pid)
                    rows.append(row)

    todo = []
    for rec in gallery:
        pid = (rec.get("photo_id") or "").strip() or os.path.basename(rec.get("thumb") or "")
        if pid in seen:
            continue
        raw = (rec.get("virus_raw") or rec.get("virus_latin") or rec.get("virus") or "").strip()
        if rec.get("virus_canon") or not raw:
            continue
        # only records whose label the authorities cannot place and that
        # carry a source DOI (all PDF/Web figure captions do)
        if not DOI_RE.search(rec.get("caption") or ""):
            continue
        todo.append(rec)

    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=max(1, args.workers)) as ex:
        for row, line in ex.map(lambda rec: process(rec, res), todo):
            print(line)
            if row:
                rows.append(row)

    if args.dry:
        print(f"\ndry run: {len(rows)} hints")
        return
    tmp = OUT + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["photo_id", "raw", "species", "doi", "evidence"],
                           delimiter="\t", lineterminator="\n")
        w.writeheader()
        for r in rows:
            w.writerow(r)
    os.replace(tmp, OUT)
    print(f"\nwritten: {OUT} ({len(rows)} hints)")


if __name__ == "__main__":
    main()
