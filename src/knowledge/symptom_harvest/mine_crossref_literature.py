# -*- coding: utf-8 -*-
"""Live Crossref-driven figure miner for photo-less plant viruses.

Unlike the older pipelines this does NOT depend on the pre-built
ref_virus_literature table, so papers published after that snapshot (e.g. 2026
new species descriptions) are found.

For each species (crosswalk in_photo_db=0):
  1. Crossref query.bibliographic=<species>, rows=5, newest first
  2. keep papers whose title contains the species name
  3. route by DOI prefix:
       10.1007 -> Springer PDF (link.springer.com/content/pdf/<doi>.pdf)
       10.1371 -> PLOS figure API
       10.3389 -> Frontiers NLM XML
       other  -> record as "blocked publisher" (needs campus proxy)
  4. extract figures, keep symptom captions, save images

Usage:
    python mine_crossref_literature.py --limit 20 --tag pilot
    python mine_crossref_literature.py --limit 500 --tag top500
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
import time
from pathlib import Path

import fitz
import requests
from PIL import Image

WORK = Path(__file__).resolve().parent
sys.path.insert(0, str(WORK))
import common as C  # noqa: E402
import harvest_oa as H  # noqa: E402
from filter_mined import STRONG, BAD, caption_is_symptom  # noqa: E402
from mine_springer_from_lit import caption_below, download_pdf  # noqa: E402

REPO = WORK.parent.parent.parent
XW = REPO / "data/site/species_crosswalk.tsv"
GALLERY = REPO / "data/site/unified_gallery.json"
OUT = WORK / "out" / "crossref"
PDF = OUT / "pdf"
IMG = OUT / "img"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/157.0.0.0 Safari/537.36")
MAIL = "research@example.org"


def norm(s):
    return re.sub(r"[^a-z0-9]+", " ", (s or "").lower()).strip()


def load_species(limit, only=""):
    xw = {}
    for r in csv.DictReader(open(XW, encoding="utf-8"), delimiter="\t"):
        n = (r.get("ictv_name") or "").strip()
        if (r.get("in_photo_db") or "0") not in ("0", ""):
            continue
        if " " not in n or not re.search(r"(virus|viroid)(?:\s+\d+)?$", n, re.I):
            continue
        if re.search(r"unidentified|unclassified|uncultured|satellite", n, re.I):
            continue
        xw[n] = r
    gal = json.load(open(GALLERY, encoding="utf-8"))
    have = {r.get("virus_canon") for r in gal if r.get("virus_canon")}
    names = [n for n in xw if n not in have]
    if only:
        keep = {x.strip().lower() for x in only.split("|") if x.strip()}
        names = [n for n in names if n.lower() in keep]
    names.sort(key=lambda n: -(int(xw[n].get("ref_records") or 0)))
    return names[:limit] if limit else names, xw


def crossref(name, rows=5):
    try:
        r = requests.get("https://api.crossref.org/works", timeout=40,
                         params={"query.bibliographic": name, "rows": rows,
                                 "select": "DOI,title,published,container-title,type",
                                 "mailto": MAIL},
                         headers={"User-Agent": UA})
        if r.status_code != 200:
            return []
        items = (r.json().get("message") or {}).get("items") or []
    except Exception:  # noqa: BLE001
        return []
    out = []
    for it in items:
        title = " ".join(it.get("title") or [])
        doi = (it.get("DOI") or "").lower()
        if not doi or norm(name) not in norm(title):
            continue
        year = 0
        try:
            year = int(it["published"]["date-parts"][0][0])
        except Exception:  # noqa: BLE001
            pass
        out.append({"doi": doi, "title": title, "year": year})
    out.sort(key=lambda x: -x["year"])
    return out


def maybe_save(blob, ext, sha):
    dest = IMG / (sha + "." + ext)
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(blob)
    try:
        with Image.open(dest) as im:
            im.verify()
    except Exception:  # noqa: BLE001
        dest.unlink(missing_ok=True)
        return None
    st = C.img_stats(dest)
    if st["plant_ratio"] < 0.10 and not (st["colors"] >= 1500 and st["white_ratio"] <= 0.45):
        dest.unlink(missing_ok=True)
        return None
    return dest, st


def from_springer(doi, name):
    safe = re.sub(r"[^0-9A-Za-z._-]", "_", doi)
    path = PDF / (safe + ".pdf")
    if not download_pdf(doi, path):
        return []
    try:
        doc = fitz.open(path)
    except Exception:  # noqa: BLE001
        return []
    full = "\n".join(p.get_text() for p in doc)
    if norm(name) not in norm(full):
        doc.close()
        return []
    out = []
    for pno in range(len(doc)):
        page = doc[pno]
        for im in page.get_images(full=True):
            xref = im[0]
            try:
                info = doc.extract_image(xref)
            except Exception:  # noqa: BLE001
                continue
            w, h, blob = info["width"], info["height"], info["image"]
            if w < 300 or h < 200 or len(blob) < 20000:
                continue
            rects = page.get_image_rects(xref)
            if not rects:
                continue
            cap = caption_below(page, rects[0])
            if not caption_is_symptom(cap):
                continue
            sha = hashlib.sha1(blob).hexdigest()
            saved = maybe_save(blob, "jpg" if info.get("ext") in ("jpeg", "jpg") else info.get("ext", "jpg"), sha)
            if not saved:
                continue
            out.append({
                "virus_query": name, "virus_ictv": name, "source": "Springer",
                "doi": doi, "title": "", "page": pno + 1, "caption": cap[:800],
                "image": str(saved[0].relative_to(WORK)), "width": w, "height": h,
                "bytes": len(blob), "url": f"https://doi.org/{doi}",
                "license": "Springer (institutional access); rights with publisher",
                "match_level": "head",
            })
    doc.close()
    return out


def from_plos(doi, name, sess):
    figs = H.plos_figures(doi, sess=sess)
    out = []
    for f in figs:
        cap = f.get("caption") or ""
        if not caption_is_symptom(cap):
            continue
        url = H.plos_image_url(f["fid"], f["journal"]).replace("size=inline", "size=large")
        try:
            r = requests.get(url, timeout=90, headers={"User-Agent": UA})
            if r.status_code != 200 or len(r.content) < 20000:
                continue
            sha = hashlib.sha1(r.content).hexdigest()
            saved = maybe_save(r.content, "jpg", sha)
            if not saved:
                continue
        except Exception:  # noqa: BLE001
            continue
        out.append({
            "virus_query": name, "virus_ictv": name, "source": "PLOS", "doi": doi,
            "title": "", "page": 0, "caption": cap[:800],
            "image": str(saved[0].relative_to(WORK)), "width": saved[1].get("w", 0),
            "height": saved[1].get("h", 0), "bytes": len(r.content),
            "url": f"https://doi.org/{doi}", "license": "PLOS open access (CC BY)",
            "match_level": "head",
        })
    return out


def from_frontiers(doi, name, sess):
    figs = H.frontiers_figures(doi, sess=sess)
    out = []
    for f in figs:
        cap = f.get("caption") or ""
        if not caption_is_symptom(cap):
            continue
        url = H.frontiers_image_url(f)
        try:
            r = requests.get(url, timeout=90, headers={"User-Agent": UA})
            if r.status_code != 200 or len(r.content) < 20000:
                continue
            sha = hashlib.sha1(r.content).hexdigest()
            saved = maybe_save(r.content, "webp", sha)
            if not saved:
                continue
        except Exception:  # noqa: BLE001
            continue
        out.append({
            "virus_query": name, "virus_ictv": name, "source": "Frontiers", "doi": doi,
            "title": "", "page": 0, "caption": cap[:800],
            "image": str(saved[0].relative_to(WORK)), "width": saved[1].get("w", 0),
            "height": saved[1].get("h", 0), "bytes": len(r.content),
            "url": f"https://doi.org/{doi}", "license": "Frontiers open access (CC BY)",
            "match_level": "head",
        })
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=20)
    ap.add_argument("--tag", default="pilot")
    ap.add_argument("--viruses", default="")
    args = ap.parse_args()

    OUT.mkdir(parents=True, exist_ok=True)
    PDF.mkdir(parents=True, exist_ok=True)
    IMG.mkdir(parents=True, exist_ok=True)
    out_path = OUT / f"crossref_{args.tag}.jsonl"
    names, xw = load_species(args.limit, args.viruses)
    print(f"species without photos: {len(names)}")
    sess = C.session()
    seen = set()
    n_img = n_sp = 0
    blocked = 0
    with open(out_path, "w", encoding="utf-8") as out:
        for i, name in enumerate(names, 1):
            papers = crossref(name)
            got = 0
            for p in papers[:2]:
                doi = p["doi"]
                if doi.startswith("10.1007/"):
                    recs = from_springer(doi, name)
                elif doi.startswith("10.1371/"):
                    recs = from_plos(doi, name, sess)
                elif doi.startswith("10.3389/"):
                    recs = from_frontiers(doi, name, sess)
                else:
                    blocked += 1
                    continue
                for r in recs:
                    if r["image"] in seen:
                        continue
                    seen.add(r["image"])
                    r["title"] = p["title"][:300]
                    out.write(json.dumps(r, ensure_ascii=False) + "\n")
                    out.flush()
                    n_img += 1
                    got += 1
            if got:
                n_sp += 1
            print(f"  {i}/{len(names)} {name[:45]:45s} +{got} (species {n_sp}, imgs {n_img}, blocked {blocked})",
                  flush=True)
            time.sleep(0.3)
    print(f"done: species {n_sp} | images {n_img} | blocked DOIs {blocked}")
    print("out:", out_path)


if __name__ == "__main__":
    main()
