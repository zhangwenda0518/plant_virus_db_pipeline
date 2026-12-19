# -*- coding: utf-8 -*-
"""Mine symptom figures from PLOS/Frontiers papers already linked to viruses in
the reference-literature table (GenBank/reference literature), instead of
searching by keyword.

Input: src/knowledge/literature_tracker/ref_lit_batch/out2/ref_virus_literature.tsv
       (virus_name, doi, title, year, pmcid)
Only species with no photo in the gallery are processed.

Routing: 10.1371/* -> PLOS figure parser; 10.3389/* -> Frontiers NLM XML +
article page.  Images are downloaded at full size (PLOS size=large, Frontiers
xml-images) with a plain requests client (publisher CDNs reject curl_cffi TLS).

Usage:
    python mine_oa_from_lit.py --limit 20 --tag pilot
    python mine_oa_from_lit.py --limit 0 --tag full
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import re
import sys
import time
from pathlib import Path

import requests
from PIL import Image

WORK = Path(__file__).resolve().parent
sys.path.insert(0, str(WORK))
import common as C  # noqa: E402
import harvest_oa as H  # noqa: E402

REPO = WORK.parent.parent.parent
LIT = REPO / "src/knowledge/literature_tracker/ref_lit_batch/out2/ref_virus_literature.tsv"
XW = REPO / "data/site/species_crosswalk.tsv"
GALLERY = REPO / "data/site/unified_gallery.json"
OUT = WORK / "out" / "oa_lit"
IMG = OUT / "img"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/157.0.0.0 Safari/537.36")
NEG_FIG = re.compile(
    r"phylogenetic|phylogeny|tree\b|genome|genomic|alignment|electrophor|gel\b|"
    r"blot|western|micrograph|electron|confocal|fluorescence|diagram|schematic|"
    r"distribution|bar chart|graph\b|curve|table|expression|protein|antibod|"
    r"primer|rt-pcr|qpcr|sequence|construct", re.I)


def norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (s or "").lower()).strip()


def fetch_img(url: str, dest: Path, min_bytes=12000, min_side=300):
    for i in range(3):
        try:
            r = requests.get(url, timeout=120, headers={"User-Agent": UA})
            if r.status_code == 200 and len(r.content) >= min_bytes:
                try:
                    im = Image.open(io.BytesIO(r.content))
                    w, h = im.size
                    im.verify()
                except Exception:  # noqa: BLE001
                    continue
                if min(w, h) >= min_side:
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    dest.write_bytes(r.content)
                    return {"w": w, "h": h, "bytes": len(r.content)}
        except Exception:  # noqa: BLE001
            pass
        time.sleep(1.5 * (i + 1))
    return None


def load_targets(limit: int, only: str = "", broad: bool = False):
    xw = {}
    for r in csv.DictReader(open(XW, encoding="utf-8"), delimiter="\t"):
        xw[(r.get("ictv_name") or "").strip()] = r
    gal = json.load(open(GALLERY, encoding="utf-8"))
    have = {r.get("virus_canon") for r in gal if r.get("virus_canon")}
    lit = {}
    for r in csv.DictReader(open(LIT, encoding="utf-8"), delimiter="\t"):
        v = (r.get("virus_name") or "").strip()
        doi = (r.get("doi") or "").strip().lower()
        if not v or not doi:
            continue
        if not (doi.startswith("10.1371/") or doi.startswith("10.3389/")):
            continue
        lit.setdefault(v, []).append({
            "doi": doi, "title": (r.get("title") or "").strip(),
            "year": (r.get("year") or "").strip(),
        })
    targets = []
    for name, row in xw.items():
        if name in have or (row.get("in_photo_db") or "0") not in ("0", ""):
            continue
        if name in lit:
            # newest first, dedupe DOI
            seen, rows = set(), []
            for p in sorted(lit[name], key=lambda x: -int(x["year"] or 0)):
                if p["doi"] not in seen:
                    seen.add(p["doi"])
                    rows.append(p)
            targets.append((name, row, rows))
    if only:
        keep = {x.strip().lower() for x in only.split("|") if x.strip()}
        targets = [t for t in targets if t[0].lower() in keep]
    targets.sort(key=lambda x: -(int(x[1].get("ref_records") or 0)))
    return targets[:limit] if limit else targets


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=20)
    ap.add_argument("--papers", type=int, default=3)
    ap.add_argument("--tag", default="pilot")
    ap.add_argument("--viruses", default="", help="pipe-separated species filter")
    ap.add_argument("--broad", action="store_true")
    args = ap.parse_args()

    OUT.mkdir(parents=True, exist_ok=True)
    IMG.mkdir(parents=True, exist_ok=True)
    out_path = OUT / f"oa_lit_{args.tag}.jsonl"
    targets = load_targets(args.limit, args.viruses, args.broad)
    print(f"target species: {len(targets)}")
    sess = C.session()
    seen = set()
    n_img = n_sp = 0
    with open(out_path, "w", encoding="utf-8") as out:
        for i, (species, row, papers) in enumerate(targets, 1):
            names = [norm(species)]
            names += [norm(x.strip()) for x in (row.get("ncbi_names") or "").split(";") if x.strip()]
            got = 0
            for p in papers[: args.papers]:
                doi = p["doi"]
                try:
                    if doi.startswith("10.1371/"):
                        figs = H.plos_figures(doi, sess=sess)
                        kind = "PLOS"
                    else:
                        figs = H.frontiers_figures(doi, sess=sess)
                        kind = "Frontiers"
                except Exception:  # noqa: BLE001
                    continue
                if not figs:
                    continue
                for f in figs:
                    cap = f.get("caption") or ""
                    blob = norm(p["title"] + " " + cap)
                    if not any(n and n in blob for n in names):
                        continue
                    sc = C.score_caption(cap)
                    if sc["pos"] < 1 or sc["hard_neg"] > 0 or NEG_FIG.search(cap):
                        continue
                    if kind == "PLOS":
                        url = H.plos_image_url(f["fid"], f["journal"]).replace("size=inline", "size=large")
                    else:
                        url = H.frontiers_image_url(f)
                    sha = hashlib.sha1(url.encode()).hexdigest()
                    if sha in seen:
                        continue
                    dest = IMG / (sha + ".jpg")
                    meta = fetch_img(url, dest)
                    if meta is None:
                        continue
                    seen.add(sha)
                    rec = {
                        "virus_query": species, "virus_ictv": species,
                        "source": kind, "doi": doi, "title": p["title"],
                        "fig_label": f.get("label") or f.get("fid"),
                        "caption": cap[:800], "image": str(dest.relative_to(WORK)),
                        "width": meta["w"], "height": meta["h"], "bytes": meta["bytes"],
                        "url": url, "license": f"{kind} open access (CC BY)",
                    }
                    out.write(json.dumps(rec, ensure_ascii=False) + "\n")
                    out.flush()
                    n_img += 1
                    got += 1
            if got:
                n_sp += 1
            print(f"  {i}/{len(targets)} {species[:45]:45s} +{got} (species {n_sp}, imgs {n_img})",
                  flush=True)
    print(f"done: images {n_img} | species {n_sp}")
    print("out:", out_path)


if __name__ == "__main__":
    main()
