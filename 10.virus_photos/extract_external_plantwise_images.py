# -*- coding: utf-8 -*-
"""Extract photos from the external PDFs downloaded by
fetch_external_plantwise_pdfs.py, using the same filters/caption logic as the
CABI-hosted factsheets.

Dedupes against plantwise_images.jsonl (CABI PDFs) by MD5.

Outputs
-------
    plantwise_harvest/external_images/<urlhash>/p<page>_<xref>.jpg
    plantwise_harvest/plantwise_external_images.jsonl
    plantwise_harvest/plantwise_external_images.tsv
"""
from __future__ import annotations

import glob
import hashlib
import io
import json
import os
import re

import fitz
from PIL import Image

import sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from extract_plantwise_images import nearest_caption  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
HARVEST = os.path.join(HERE, "plantwise_harvest")
MANIFEST = os.path.join(HARVEST, "external_pdf_manifest.jsonl")
INTERNAL = os.path.join(HARVEST, "plantwise_images.jsonl")
IMG_DIR = os.path.join(HARVEST, "external_images")
JSONL = os.path.join(HARVEST, "plantwise_external_images.jsonl")
TSV = os.path.join(HARVEST, "plantwise_external_images.tsv")


def main():
    os.makedirs(IMG_DIR, exist_ok=True)
    seen = set()
    if os.path.exists(INTERNAL):
        for line in open(INTERNAL, encoding="utf-8"):
            try:
                seen.add(json.loads(line)["md5"])
            except Exception:  # noqa: BLE001
                continue
    print(f"existing CABI photo hashes: {len(seen)}")

    rows = [json.loads(l) for l in open(MANIFEST, encoding="utf-8")]
    pdfs = [r for r in rows if r.get("ok")]
    print(f"external PDFs: {len(pdfs)}/{len(rows)}")

    out = open(JSONL, "w", encoding="utf-8")
    n_img = n_doc = n_skip = 0
    for r in pdfs:
        path = os.path.join(HERE, r["pdf"])
        try:
            doc = fitz.open(path)
        except Exception as e:  # noqa: BLE001
            print(f"  open error {os.path.basename(path)}: {str(e)[:60]}")
            continue
        tag = os.path.basename(path)[:-4]
        folder = os.path.join(IMG_DIR, tag)
        os.makedirs(folder, exist_ok=True)
        virus = next((v for v in r.get("viruses", []) if v), "")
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
                name = f"p{pno + 1}_{xref}.{'jpg' if ext in ('jpeg', 'jpg') else ext}"
                with open(os.path.join(folder, name), "wb") as fh:
                    fh.write(blob)
                rec = {
                    "doi": "; ".join(r.get("dois", [])),
                    "virus_raw": virus,
                    "title": "; ".join(r.get("titles", []))[:300],
                    "caption": cap,
                    "license": "external factsheet — rights with original publisher",
                    "page": pno + 1,
                    "image": f"plantwise_harvest/external_images/{tag}/{name}",
                    "width": w, "height": h, "bytes": len(blob), "md5": md5,
                    "source": "PlantwisePlus-external",
                    "url": r["url"],
                }
                out.write(json.dumps(rec, ensure_ascii=False) + "\n")
                got += 1
                n_img += 1
        if got:
            n_doc += 1
        out.flush()
        doc.close()
        print(f"  {os.path.basename(path)}: {got} photos | {r['url'][:70]}", flush=True)
    out.close()
    print(f"done: {n_doc} PDFs with photos | {n_img} images | skipped {n_skip}")

    allrows = [json.loads(l) for l in open(JSONL, encoding="utf-8")]
    cols = ["url", "doi", "virus_raw", "caption", "page", "width", "height", "bytes"]
    with open(TSV, "w", encoding="utf-8", newline="") as f:
        f.write("\t".join(cols) + "\n")
        for x in allrows:
            f.write("\t".join(str(x.get(c, "")).replace("\t", " ").replace("\n", " ")
                              for c in cols) + "\n")
    print("tsv:", TSV)


if __name__ == "__main__":
    main()
