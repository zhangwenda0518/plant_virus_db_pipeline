# -*- coding: utf-8 -*-
"""Download Springer papers linked to photo-less plant viruses and extract
symptom figures.

Springer PDFs are reachable from this network without authentication
(link.springer.com/content/pdf/<doi>.pdf); Wiley/APS/Taylor are 403 here.

Input: ref_virus_literature.tsv rows with 10.1007/* DOI and a species-level
virus name (contains a space, ends virus/viroid).  Only species with
in_photo_db=0 and a paper whose title names the virus are processed.

Usage:
    python mine_springer_from_lit.py --limit 10 --tag smoke
    python mine_springer_from_lit.py --limit 0 --tag full
"""
from __future__ import annotations

import argparse
import csv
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

REPO = WORK.parent.parent.parent
LIT = REPO / "src/knowledge/literature_tracker/ref_lit_batch/out2/ref_virus_literature.tsv"
XW = REPO / "data/site/species_crosswalk.tsv"
GALLERY = REPO / "data/site/unified_gallery.json"
OUT = WORK / "out" / "springer"
PDF = OUT / "pdf"
IMG = OUT / "img"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/157.0.0.0 Safari/537.36")
NEG = re.compile(r"phylogenetic|tree|genome|alignment|electrophor|gel\b|blot|"
                 r"western|micrograph|electron|confocal|fluorescence|diagram|"
                 r"schematic|distribution|graph|curve|table|expression|protein|"
                 r"primer|rt-pcr|qpcr|sequence|construct|chromatograph", re.I)


def norm(s):
    return re.sub(r"[^a-z0-9]+", " ", (s or "").lower()).strip()


def load_targets(limit, only="", broad=False):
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
    lit = {}
    for r in csv.DictReader(open(LIT, encoding="utf-8"), delimiter="\t"):
        v = (r.get("virus_name") or "").strip()
        doi = (r.get("doi") or "").strip().lower()
        if v and doi.startswith("10.1007/") and v in xw:
            lit.setdefault(v, []).append({
                "doi": doi, "title": (r.get("title") or "").strip(),
                "year": (r.get("year") or "").strip(),
            })
    targets = []
    for name, row in xw.items():
        if name in have or name not in lit:
            continue
        nn = norm(name)
        named = [p for p in lit[name] if nn and nn in norm(p.get("title") or "")]
        if named:
            targets.append((name, row, named))
        elif broad:
            targets.append((name, row, lit[name]))
    if only:
        keep = {x.strip().lower() for x in only.split("|") if x.strip()}
        targets = [t for t in targets if t[0].lower() in keep]
    targets.sort(key=lambda x: -(int(x[1].get("ref_records") or 0)))
    return targets[:limit] if limit else targets


def caption_below(page, rect):
    best, best_gap = "", 1e9
    for b in page.get_text("blocks"):
        if b[6] != 0:
            continue
        text = re.sub(r"\s+", " ", b[4]).strip()
        if not re.match(r"^(Fig\.?|Figure)\s*\d", text, re.I):
            continue
        x0, y0, x1, y1 = b[:4]
        overlap = min(x1, rect.x1) - max(x0, rect.x0)
        if overlap < 0.3 * rect.width:
            continue
        if y0 >= rect.y1 - 5 and y0 - rect.y1 < 120:
            gap = y0 - rect.y1
            if gap < best_gap:
                best, best_gap = text, gap
    return best


def download_pdf(doi, dest):
    if dest.exists() and dest.stat().st_size > 30000:
        return True
    url = f"https://link.springer.com/content/pdf/{doi}.pdf"
    try:
        r = requests.get(url, timeout=120, headers={"User-Agent": UA})
        if r.status_code == 200 and r.content[:4] == b"%PDF" and len(r.content) > 30000:
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(r.content)
            return True
    except Exception:  # noqa: BLE001
        pass
    return False


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=10)
    ap.add_argument("--papers", type=int, default=2)
    ap.add_argument("--tag", default="smoke")
    ap.add_argument("--viruses", default="")
    ap.add_argument("--broad", action="store_true")
    args = ap.parse_args()

    OUT.mkdir(parents=True, exist_ok=True)
    PDF.mkdir(parents=True, exist_ok=True)
    IMG.mkdir(parents=True, exist_ok=True)
    out_path = OUT / f"springer_{args.tag}.jsonl"
    targets = load_targets(args.limit, args.viruses, args.broad)
    print(f"target species: {len(targets)}")
    seen = set()
    n_img = n_sp = 0
    with open(out_path, "w", encoding="utf-8") as out:
        for i, (species, row, papers) in enumerate(targets, 1):
            names = [norm(species)]
            names += [norm(x.strip()) for x in (row.get("ncbi_names") or "").split(";") if x.strip()]
            got = 0
            for p in papers[: args.papers]:
                doi = p["doi"]
                safe = re.sub(r"[^0-9A-Za-z._-]", "_", doi)
                pdf_path = PDF / (safe + ".pdf")
                if not download_pdf(doi, pdf_path):
                    continue
                try:
                    doc = fitz.open(pdf_path)
                except Exception:  # noqa: BLE001
                    continue
                title = ""
                if len(doc):
                    title = doc[0].get_text()[:800]
                fulltext = "\n".join(pg.get_text() for pg in doc)
                for pno in range(len(doc)):
                    page = doc[pno]
                    for im in page.get_images(full=True):
                        xref = im[0]
                        try:
                            info = doc.extract_image(xref)
                        except Exception:  # noqa: BLE001
                            continue
                        w, h = info["width"], info["height"]
                        blob = info["image"]
                        if w < 300 or h < 200 or len(blob) < 20000:
                            continue
                        rects = page.get_image_rects(xref)
                        if not rects:
                            continue
                        cap = caption_below(page, rects[0])
                        if not cap:
                            continue
                        sc = C.score_caption(cap)
                        if sc["pos"] < 1 or sc["hard_neg"] > 0 or NEG.search(cap):
                            continue
                        blobtxt = norm(title + " " + cap)
                        head_hit = any(n and n in blobtxt for n in names)
                        body_hit = any(n and n in norm(fulltext) for n in names)
                        if not head_hit and not body_hit:
                            continue
                        match_level = "head" if head_hit else "body"
                        ext = "jpg" if info.get("ext") in ("jpeg", "jpg") else info.get("ext", "jpg")
                        sha = __import__("hashlib").sha1(blob).hexdigest()
                        if sha in seen:
                            continue
                        dest = IMG / (sha + "." + ext)
                        dest.write_bytes(blob)
                        try:
                            with Image.open(dest) as im2:
                                im2.verify()
                        except Exception:  # noqa: BLE001
                            dest.unlink(missing_ok=True)
                            continue
                        st = C.img_stats(dest)
                        if st["plant_ratio"] < 0.10 and not (st["colors"] >= 1500 and st["white_ratio"] <= 0.45):
                            dest.unlink(missing_ok=True)
                            continue
                        seen.add(sha)
                        rec = {
                            "virus_query": species, "virus_ictv": species,
                            "source": "Springer", "doi": doi, "title": p["title"],
                            "page": pno + 1, "caption": cap[:800],
                            "image": str(dest.relative_to(WORK)),
                            "width": w, "height": h, "bytes": len(blob),
                            "url": f"https://doi.org/{doi}",
                            "license": "Springer (institutional access); rights with publisher",
                            "match_level": match_level,
                        }
                        out.write(json.dumps(rec, ensure_ascii=False) + "\n")
                        out.flush()
                        n_img += 1
                        got += 1
                doc.close()
            if got:
                n_sp += 1
            print(f"  {i}/{len(targets)} {species[:45]:45s} +{got} (species {n_sp}, imgs {n_img})",
                  flush=True)
    print(f"done: images {n_img} | species {n_sp}")
    print("out:", out_path)


if __name__ == "__main__":
    main()
