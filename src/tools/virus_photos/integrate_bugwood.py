# -*- coding: utf-8 -*-
"""Merge the Bugwood harvest into data/site/unified_gallery.json as a new
SOURCE = "Bugwood".

Inputs
------
    src/tools/virus_photos/bugwood_harvest/bugwood_items_3072.jsonl   metadata
    data/site/bugwood_images/<imgnum>.jpg                      768x512 display copy

Rules
-----
* insect viruses are not plant pathogens -> excluded from the gallery
* a record is only added when its display image exists on disk
* hosts come from the English caption (same lexicons as summarize_bugwood.py)
* English symptom / plant-part tokens are extracted for the gallery filters
* the Bugwood per-image citation is kept (licence: free for non-commercial use
  with citation), as photographer / citation / credit fields
* idempotent: any previous source=="Bugwood" rows are removed before appending

Usage
-----
    python integrate_bugwood.py --report     # dry run
    python integrate_bugwood.py              # write gallery (backup first)
"""
from __future__ import annotations

import argparse
import csv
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
ITEMS = os.path.join(HERE, "bugwood_harvest", "bugwood_items_3072.jsonl")
IMG = os.path.join(DATA, "bugwood_images")

sys.path.insert(0, HERE)
from summarize_bugwood import hosts_in, load_host_latin  # noqa: E402

# English symptom tokens -> gallery canonical English label
SYM_EN = [
    ("mosaic", r"\bmosaic"),
    ("mottle", r"\bmottl"),
    ("yellowing", r"\byellow(?:ing|s)?\b"),
    ("chlorosis", r"\bchloro(?:sis|tic)"),
    ("necrosis", r"\bnecro(?:sis|tic)"),
    ("leaf curl", r"\bleaf curl|\bcurling\b|\bcurl(?:ed|s)?\b"),
    ("vein clearing", r"\bvein clearing\b"),
    ("vein banding", r"\bvein banding\b"),
    ("ringspot", r"\bringspot"),
    ("streak", r"\bstreak"),
    ("spotting", r"\bspot(?:ting|s)?\b"),
    ("blister", r"\bblister"),
    ("puckering", r"\bpucker"),
    ("distortion", r"\bdistort"),
    ("stunting", r"\bstunt"),
    ("wilt", r"\bwilt"),
    ("dieback", r"\bdieback\b"),
    ("malformation", r"\bmalform"),
]
SYM_RE = [(name, re.compile(pat, re.I)) for name, pat in SYM_EN]

PART_EN = [
    ("leaf", r"\bleaf|\bleaves\b|\bfoliage\b"),
    ("fruit", r"\bfruit|\bberries\b|\bberry\b"),
    ("stem", r"\bstem|\bshoot|\bstalk\b"),
    ("root", r"\broot"),
    ("flower", r"\bflower|\binflorescence\b|\bblossom"),
    ("seed", r"\bseed"),
    ("pod", r"\bpod\b"),
    ("tuber", r"\btuber"),
]
PART_RE = [(name, re.compile(pat, re.I)) for name, pat in PART_EN]
ABBR_RE = re.compile(r"\s*\(([A-Za-z0-9\-]{2,12})\)\s*$")


def extract(text: str):
    syms, parts = [], []
    for name, rx in SYM_RE:
        if rx.search(text) and name not in syms:
            syms.append(name)
    for name, rx in PART_RE:
        if rx.search(text) and name not in parts:
            parts.append(name)
    return syms, parts


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--report", action="store_true")
    args = ap.parse_args()

    if not os.path.exists(ITEMS):
        sys.exit(f"missing {ITEMS}")
    rows = []
    with open(ITEMS, encoding="utf-8") as f:
        for line in f:
            try:
                rows.append(json.loads(line))
            except Exception:  # noqa: BLE001
                continue
    print(f"bugwood metadata rows: {len(rows)}")

    latin = load_host_latin()
    records, skipped = [], 0
    for r in rows:
        num = str(r["imgnum"]).zfill(7)
        if r.get("scope") == "insect-virus":
            skipped += 1
            continue
        img = os.path.join(IMG, num + ".jpg")
        if not os.path.exists(img):
            skipped += 1
            continue
        cap = (r.get("description") or "").strip() or (r.get("subject_label") or "").strip()
        sci = (r.get("virus_name") or "").strip()
        common = ABBR_RE.sub("", (r.get("common_name") or "").strip()).strip()
        virus = common or sci
        syms, parts = extract(cap + " " + common + " " + sci)
        hs = sorted(hosts_in(cap, latin))
        photographer = (r.get("photographer") or "").strip()
        citation = (r.get("citation") or "").strip()
        # Bugwood citations usually start with the photographer's name; do not
        # repeat it in the modal credit line.
        if citation.lower().startswith(photographer.lower()) and photographer:
            credit = citation
        elif photographer and citation:
            credit = photographer + " · " + citation
        else:
            credit = citation or photographer
        rec = {
            "code": "BUG" + num,
            "photo_id": num,
            "virus": virus,
            "virus_latin": sci,
            "virus_ictv": sci,
            "virus_raw": (r.get("common_name") or sci or "").strip(),
            "thumb": f"data/bugwood_images/{num}.jpg",
            "full": f"data/bugwood_images/{num}.jpg",
            "caption": cap,
            "photographer": (r.get("photographer") or "").strip(),
            "hosts": hs,
            "hosts_latin": [{"latin": h, "cn": ""} for h in hs],
            "hosts_cn": [],
            "symptoms": syms,
            "symptoms_std": syms,
            "parts": parts,
            "parts_std": parts,
            "page": r.get("detail_url") or "",
            "source": "Bugwood",
            "license": "Bugwood.org — free for non-commercial use with citation",
            "citation": citation,
            "credit": credit,
            "bugwood_subject": r.get("subject_label") or "",
            "bugwood_node": r.get("node") or r.get("nodeName") or "",
            "bugwood_descriptor": r.get("descriptor") or "",
            "bugwood_scope": r.get("scope") or "",
        }
        records.append(rec)
    print(f"records to add: {len(records)} | skipped: {skipped}")

    gal = json.load(open(GALLERY, encoding="utf-8"))
    old = [x for x in gal if x.get("source") == "Bugwood"]
    gal = [x for x in gal if x.get("source") != "Bugwood"]
    print(f"gallery before: {len(gal) + len(old)} (existing Bugwood rows removed: {len(old)})")
    gal.extend(records)
    print(f"gallery after: {len(gal)}")

    if args.report:
        print("dry run: no files written")
        return

    stamp = time.strftime("%Y%m%d_%H%M%S")
    bak = GALLERY + f".bak_before_bugwood_{stamp}"
    shutil.copy2(GALLERY, bak)
    tmp = GALLERY + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(gal, f, ensure_ascii=False, separators=(",", ":"))
    os.replace(tmp, GALLERY)
    print("written:", GALLERY)
    print("backup :", bak)


if __name__ == "__main__":
    main()
