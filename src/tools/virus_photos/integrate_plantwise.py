# -*- coding: utf-8 -*-
"""Merge the 402 virus-attributed Plantwise photos into unified_gallery.json.

Source: plantwise_harvest/plantwise_virus_images.jsonl (only images whose PDF
or caption resolves to an ICTV species; multi-disorder photoguides and
non-virus manuals are excluded upstream by summarize_plantwise.py).

License: CABI CC BY-NC-SA 4.0 (kept per record; attribution required).

Usage
-----
    python integrate_plantwise.py --report
    python integrate_plantwise.py
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
DATA = os.path.join(ROOT, "data", "site")
GALLERY = os.path.join(DATA, "unified_gallery.json")
ITEMS = os.path.join(HERE, "plantwise_harvest", "plantwise_virus_images.jsonl")
DISEASE = os.path.join(HERE, "plantwise_harvest", "plantwise_disease_images.jsonl")
IMG_OUT = os.path.join(DATA, "plantwise_images")

sys.path.insert(0, HERE)
from summarize_bugwood import hosts_in, load_host_latin  # noqa: E402
from integrate_bugwood import extract, ABBR_RE  # noqa: E402

PHOTO_RE = re.compile(r"\((?:Foto|Photo|Photo by|Foto por)\s*(?:by|por)?\s*([^)]{2,60})\)", re.I)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--report", action="store_true")
    args = ap.parse_args()

    rows = [json.loads(l) for l in open(ITEMS, encoding="utf-8")]
    print(f"plantwise records: {len(rows)}")
    latin = load_host_latin()
    os.makedirs(IMG_OUT, exist_ok=True)

    recs, missing = [], 0
    for r in rows:
        src = os.path.join(HERE, r["image"])
        if not os.path.exists(src):
            missing += 1
            continue
        doi = r.get("doi") or ""
        safe = re.sub(r"[^0-9A-Za-z._-]", "_", doi)
        fname = f"{safe}__{os.path.basename(r['image'])}"
        dst = os.path.join(IMG_OUT, fname)
        if not args.report and (not os.path.exists(dst) or os.path.getsize(dst) != os.path.getsize(src)):
            shutil.copy2(src, dst)
        h = hashlib.md5((doi + "|" + r["image"]).encode("utf-8")).hexdigest()[:10]
        label = (r.get("pdf_label") or r.get("virus_raw") or "").strip()
        species = (r.get("virus_canon") or "").strip()
        cap = (r.get("caption") or "").strip()
        m = PHOTO_RE.search(cap)
        photographer = m.group(1).strip() if m else ""
        hs = sorted(hosts_in(cap + " " + (r.get("title") or ""), latin))
        syms, parts = extract(cap + " " + label)
        recs.append({
            "code": "PW" + h.upper(),
            "photo_id": "pw_" + h,
            "virus": label or species,
            "virus_latin": species,
            "virus_ictv": species,
            "virus_raw": label or species,
            "thumb": f"data/plantwise_images/{fname}",
            "full": f"data/plantwise_images/{fname}",
            "caption": cap,
            "photographer": photographer,
            "hosts": hs,
            "hosts_latin": [{"latin": x, "cn": ""} for x in hs],
            "hosts_cn": [],
            "symptoms": syms,
            "symptoms_std": syms,
            "parts": parts,
            "parts_std": parts,
            "page": r.get("url") or (f"https://plantwiseplusknowledgebank.org/doi/{doi}" if doi else ""),
            "source": "Plantwise",
            "license": (r.get("license") or "")[:300],
            "credit": (r.get("license") or "")[:200],
            "doi": doi,
        })
    # ---- disease-level layer: clear host + localized disease label, no species
    if os.path.exists(DISEASE):
        drows = [json.loads(l) for l in open(DISEASE, encoding="utf-8")]
        print(f"disease-level records: {len(drows)}")
        for r in drows:
            src = os.path.join(HERE, r["image"])
            if not os.path.exists(src):
                missing += 1
                continue
            doi = r.get("doi") or ""
            safe = re.sub(r"[^0-9A-Za-z._-]", "_", doi)
            fname = f"{safe}__{os.path.basename(r['image'])}"
            dst = os.path.join(IMG_OUT, fname)
            if not args.report and (not os.path.exists(dst) or os.path.getsize(dst) != os.path.getsize(src)):
                shutil.copy2(src, dst)
            h = hashlib.md5((doi + "|" + r["image"]).encode("utf-8")).hexdigest()[:10]
            cap = (r.get("caption") or "").strip()
            m = PHOTO_RE.search(cap)
            photographer = m.group(1).strip() if m else ""
            host = (r.get("host_latin") or "").strip()
            hs = [host] if host else []
            syms, parts = extract(cap)
            recs.append({
                "code": "PWD" + h.upper(),
                "photo_id": "pwd_" + h,
                "virus": "",
                "virus_latin": "",
                "virus_ictv": "",
                "virus_raw": "",
                "virus_level": "disease",
                "disease_label": (r.get("disease_label") or "").strip(),
                "thumb": f"data/plantwise_images/{fname}",
                "full": f"data/plantwise_images/{fname}",
                "caption": cap,
                "photographer": photographer,
                "hosts": hs,
                "hosts_latin": [{"latin": x, "cn": ""} for x in hs],
                "hosts_cn": [],
                "symptoms": syms,
                "symptoms_std": syms,
                "parts": parts,
                "parts_std": parts,
                "page": r.get("url") or (f"https://plantwiseplusknowledgebank.org/doi/{doi}" if doi else ""),
                "source": "Plantwise",
                "license": (r.get("license") or "")[:300],
                "credit": (r.get("license") or "")[:200],
                "doi": doi,
            })
    print(f"records to add: {len(recs)} | missing images: {missing}")

    gal = json.load(open(GALLERY, encoding="utf-8"))
    old = [x for x in gal if x.get("source") == "Plantwise"]
    gal = [x for x in gal if x.get("source") != "Plantwise"]
    print(f"gallery before: {len(gal) + len(old)} (existing Plantwise rows removed: {len(old)})")
    gal.extend(recs)
    print(f"gallery after: {len(gal)}")

    if args.report:
        print("dry run: no files written")
        return
    stamp = time.strftime("%Y%m%d_%H%M%S")
    bak = GALLERY + f".bak_before_plantwise_{stamp}"
    shutil.copy2(GALLERY, bak)
    tmp = GALLERY + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(gal, f, ensure_ascii=False, separators=(",", ":"))
    os.replace(tmp, GALLERY)
    print("written:", GALLERY)
    print("backup :", bak)


if __name__ == "__main__":
    main()
