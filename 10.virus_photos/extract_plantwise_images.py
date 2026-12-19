# -*- coding: utf-8 -*-
"""Extract the symptom photos embedded in PlantwisePlus "Facts for Farmers"
datasheet PDFs.

Each factsheet is a 1-2 page PDF with 1-4 embedded images: a Plantwise logo,
one or two small icons, and 1-2 JPEG photographs with a caption.  The photo is
a real embedded raster (not a page scan), so PyMuPDF can pull it losslessly.

Filtering
---------
* keep JPEG/PNG rasters at least 150x100 px and 6 KB
* drop extreme aspect ratios (logos, rules) and PNGs with alpha (icons/logos)
* global MD5 dedupe: the same photo is reused across countries/languages
* caption = nearest text block above/next to the image (up to 90 pt away)

Metadata joins back on DOI to plantwise_items.jsonl (title, virus_subtitle,
issue/online date, licence, pdf path).

Outputs
-------
    plantwise_harvest/images/<doi>/p<page>_<xref>.<ext>
    plantwise_harvest/plantwise_images.jsonl
    plantwise_harvest/plantwise_images.tsv

Usage
-----
    python extract_plantwise_images.py                 # all PDFs
    python extract_plantwise_images.py --limit 5
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import re

import fitz
from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
HARVEST = os.path.join(HERE, "plantwise_harvest")
PDF_DIR = os.path.join(HARVEST, "pdf")
IMG_DIR = os.path.join(HARVEST, "images")
ITEMS = os.path.join(HARVEST, "plantwise_items.jsonl")
JSONL = os.path.join(HARVEST, "plantwise_images.jsonl")
TSV = os.path.join(HARVEST, "plantwise_images.tsv")


def load_items():
    out = {}
    if not os.path.exists(ITEMS):
        return out
    with open(ITEMS, encoding="utf-8") as f:
        for line in f:
            try:
                r = json.loads(line)
            except Exception:  # noqa: BLE001
                continue
            doi = (r.get("doi") or "").strip()
            if doi:
                out[doi] = r
    return out


def safe(doi: str) -> str:
    return re.sub(r"[^0-9A-Za-z._-]", "_", doi)


HEADING_RE = re.compile(
    r"^(?:recognize the problem|background|management|scientific name|"
    r"the recommendations|authors|plantwiseplus|lose less|host|distribution|"
    r"©|copyright|published under)\b", re.I)


def nearest_caption(page, rect) -> str:
    """Caption block sitting right above (or below) the image.

    Body-text blocks in the left column overlap the image vertically, so a
    plain distance function picks them instead of the real caption; require
    at least half the image width in horizontal overlap and only accept
    blocks that are fully above or below the image band."""
    blocks = [b for b in page.get_text("blocks") if b[6] == 0 and (b[4] or "").strip()]
    best, best_score = "", None
    for x0, y0, x1, y1, text, _no, _t in blocks:
        text = re.sub(r"\s+", " ", text).strip()
        if len(text) < 12 or HEADING_RE.match(text):
            continue
        overlap = min(x1, rect.x1) - max(x0, rect.x0)
        if overlap < 0.5 * rect.width:
            continue
        if y1 <= rect.y0 + 2:                 # above the image
            gap = rect.y0 - y1
            if gap > 90:
                continue
            score = gap
        elif y0 >= rect.y1 - 2:               # below the image (less likely)
            gap = y0 - rect.y1
            if gap > 60:
                continue
            score = gap + 30
        else:
            continue
        if best_score is None or score < best_score:
            best, best_score = text, score
    return best[:300]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=0)
    args = ap.parse_args()

    os.makedirs(IMG_DIR, exist_ok=True)
    items = load_items()
    pdfs = sorted(f for f in os.listdir(PDF_DIR) if f.lower().endswith(".pdf"))
    if args.limit:
        pdfs = pdfs[: args.limit]
    print(f"PDFs: {len(pdfs)} | metadata rows: {len(items)}")

    seen = set()
    out = open(JSONL, "w", encoding="utf-8")
    n_img = n_doc = n_skip = 0
    for i, fname in enumerate(pdfs, 1):
        doi = os.path.splitext(fname)[0].replace("_", "/", 1) if "_" in fname else fname
        # pdf filenames are <safe(doi)>.pdf; match metadata by safe name instead
        meta = None
        for k, v in items.items():
            if safe(k) == os.path.splitext(fname)[0]:
                meta = v
                doi = k
                break
        if meta is None:
            meta = {"doi": doi, "title": fname}
        folder = os.path.join(IMG_DIR, safe(doi))
        os.makedirs(folder, exist_ok=True)
        try:
            doc = fitz.open(os.path.join(PDF_DIR, fname))
        except Exception as e:  # noqa: BLE001
            print(f"  {fname}: open error {str(e)[:60]}")
            continue
        got = 0
        for pno in range(len(doc)):
            page = doc[pno]
            for img in page.get_images(full=True):
                xref = img[0]
                try:
                    info = doc.extract_image(xref)
                except Exception:  # noqa: BLE001
                    continue
                blob, ext = info["image"], info.get("ext", "")
                w, h = info.get("width", 0), info.get("height", 0)
                if w < 150 or h < 100 or len(blob) < 6000:
                    n_skip += 1
                    continue
                if w / max(1, h) > 6 or h / max(1, w) > 6:
                    n_skip += 1
                    continue
                try:
                    im = Image.open(io.BytesIO(blob))
                    if im.mode in ("P", "RGBA") or "transparency" in im.info:
                        n_skip += 1
                        continue
                except Exception:  # noqa: BLE001
                    n_skip += 1
                    continue
                md5 = hashlib.md5(blob).hexdigest()
                if md5 in seen:
                    n_skip += 1
                    continue
                seen.add(md5)
                rects = page.get_image_rects(xref)
                cap = nearest_caption(page, rects[0]) if rects else ""
                name = f"p{pno + 1}_{xref}.{ 'jpg' if ext in ('jpeg','jpg') else ext}"
                path = os.path.join(folder, name)
                with open(path, "wb") as fh:
                    fh.write(blob)
                rec = {
                    "doi": doi,
                    "virus_raw": (meta.get("virus_subtitle") or meta.get("title") or "").strip(),
                    "title": (meta.get("title") or "").strip(),
                    "virus_subtitle": (meta.get("virus_subtitle") or "").strip(),
                    "caption": cap,
                    "license": (meta.get("license") or "")[:200],
                    "issue_date": meta.get("issue_date") or "",
                    "online_date": meta.get("online_date") or "",
                    "page": pno + 1,
                    "image": f"plantwise_harvest/images/{safe(doi)}/{name}",
                    "width": w,
                    "height": h,
                    "bytes": len(blob),
                    "md5": md5,
                    "source": "PlantwisePlus",
                    "url": f"https://plantwiseplusknowledgebank.org/doi/{doi}",
                }
                out.write(json.dumps(rec, ensure_ascii=False) + "\n")
                got += 1
                n_img += 1
        if got:
            n_doc += 1
        out.flush()
        if i % 20 == 0:
            print(f"  {i}/{len(pdfs)} | docs with photos {n_doc} | images {n_img}", flush=True)
        doc.close()
    out.close()
    print(f"done: {n_doc} PDFs with photos | {n_img} images | skipped {n_skip}")

    rows = []
    with open(JSONL, encoding="utf-8") as f:
        for line in f:
            rows.append(json.loads(line))
    cols = ["doi", "virus_raw", "title", "caption", "page", "width", "height",
            "bytes", "license", "url"]
    with open(TSV, "w", encoding="utf-8", newline="") as f:
        f.write("\t".join(cols) + "\n")
        for r in rows:
            f.write("\t".join(str(r.get(c, "")).replace("\t", " ").replace("\n", " ")
                              for c in cols) + "\n")
    print("tsv:", TSV)


if __name__ == "__main__":
    main()
