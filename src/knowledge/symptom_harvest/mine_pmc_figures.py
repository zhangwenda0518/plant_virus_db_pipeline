# -*- coding: utf-8 -*-
"""Mine symptom photos from PMC open-access articles linked to virus records.

Input link table: src/knowledge/literature_tracker/ref_lit_batch/out2/ref_virus_literature.tsv
(virus_name -> pmcid/doi/title).  Only species that still have no photo in the
gallery are processed.

For every PMCID: fetch the PMC article page, parse <figure> blocks
(figcaption + cdn.ncbi.nlm.nih.gov image), keep figures whose caption is a
symptom caption (symptom word + host/organ word, no hard negatives) and whose
article title / caption names the virus.  Images are downloaded and passed
through the existing photo-likeness gate (plant ratio / color richness).

Usage:
    python mine_pmc_figures.py --limit 20 --tag pilot
    python mine_pmc_figures.py --limit 0 --per-species 3 --tag full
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
from bs4 import BeautifulSoup
from PIL import Image

WORK = Path(__file__).resolve().parent
sys.path.insert(0, str(WORK))
import common as C  # noqa: E402

REPO = WORK.parent.parent.parent
LIT = REPO / "src/knowledge/literature_tracker/ref_lit_batch/out2/ref_virus_literature.tsv"
XW = REPO / "data/site/species_crosswalk.tsv"
GALLERY = REPO / "data/site/unified_gallery.json"
OUT = WORK / "out" / "pmc"
IMG = OUT / "img"

NEG_FIG = re.compile(
    r"phylogenetic|phylogeny|tree|genome|genomic|alignment|electrophor|gel\b|blot|"
    r"western|sds|micrograph|electron|confocal|fluorescence|diagram|schematic|"
    r"map of|distribution|bar chart|graph|curve|table|vector construction|"
    r"expression|protein|antibod|primer|rt-pcr|qpcr|sequence", re.I)
PMC = "https://pmc.ncbi.nlm.nih.gov/articles/{}/"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/157.0.0.0 Safari/537.36")


def fetch(url, tries=5, timeout=45):
    for i in range(tries):
        try:
            r = requests.get(url + ("&" if "?" in url else "?") + "report=reader",
                             timeout=timeout, headers={"User-Agent": UA})
            if r.status_code == 200 and "recaptcha" not in r.text.lower() and len(r.text) > 40000:
                return r.text
        except Exception:  # noqa: BLE001
            pass
        time.sleep(4 * (i + 1))
    return ""


def fetch_img(url, dest, min_bytes=12000, min_side=300, tries=3):
    for i in range(tries):
        try:
            r = requests.get(url, timeout=90, headers={"User-Agent": UA, "Referer": "https://www.ncbi.nlm.nih.gov/"})
            if r.status_code != 200 or len(r.content) < min_bytes:
                continue
            try:
                im = Image.open(io.BytesIO(r.content)); w, h = im.size
                im.verify()
            except Exception:  # noqa: BLE001
                continue
            if min(w, h) < min_side:
                continue
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(r.content)
            return {"w": w, "h": h, "bytes": len(r.content)}
        except Exception:  # noqa: BLE001
            pass
        time.sleep(1.5 * (i + 1))
    return None


def norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (s or "").lower()).strip()


def load_targets(limit: int, only: str = "", broad: bool = False):
    xw = {}
    for r in csv.DictReader(open(XW, encoding="utf-8"), delimiter="\t"):
        xw[(r.get("ictv_name") or "").strip()] = r
    gal = json.load(open(GALLERY, encoding="utf-8"))
    have = {r.get("virus_canon") for r in gal if r.get("virus_canon")}
    lit = {}
    for r in csv.DictReader(open(LIT, encoding="utf-8"), delimiter="\t"):
        v = (r.get("virus_name") or "").strip()
        pmc = (r.get("pmcid") or "").strip()
        if not v or not pmc:
            continue
        lit.setdefault(v, []).append({
            "pmcid": pmc, "doi": (r.get("doi") or "").strip(),
            "title": (r.get("title") or "").strip(), "year": (r.get("year") or "").strip(),
        })
    targets = []
    for name, row in xw.items():
        if name in have:
            continue
        if (row.get("in_photo_db") or "0") not in ("0", ""):
            continue
        if name in lit:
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


def parse_figures(html: str):
    soup = BeautifulSoup(html, "lxml")
    body_text = soup.get_text(" ", strip=True)
    title = ""
    m = soup.find("meta", attrs={"name": "citation_title"})
    if m:
        title = m.get("content") or ""
    doi = ""
    m = soup.find("meta", attrs={"name": "citation_doi"})
    if m:
        doi = m.get("content") or ""
    figs = []
    for fig in soup.find_all("figure"):
        cap = fig.find("figcaption")
        cap_txt = re.sub(r"\s+", " ", cap.get_text(" ", strip=True)) if cap else ""
        img = fig.find("img")
        src = img.get("src") if img else ""
        if not src:
            continue
        if src.startswith("//"):
            src = "https:" + src
        lab = fig.find("label")
        figs.append({
            "label": re.sub(r"\s+", " ", lab.get_text(" ", strip=True)) if lab else "",
            "caption": cap_txt, "img": src,
        })
    return title, doi, figs, body_text


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=20)
    ap.add_argument("--per-species", type=int, default=3)
    ap.add_argument("--tag", default="pilot")
    ap.add_argument("--viruses", default="")
    ap.add_argument("--broad", action="store_true")
    args = ap.parse_args()

    OUT.mkdir(parents=True, exist_ok=True)
    IMG.mkdir(parents=True, exist_ok=True)
    out_path = OUT / f"pmc_{args.tag}.jsonl"
    targets = load_targets(args.limit, args.viruses, args.broad)
    print(f"target species: {len(targets)}")
    sess = C.session()
    seen = set()
    n_fig = n_img = n_sp = 0
    with open(out_path, "w", encoding="utf-8") as out:
        for i, (species, row, papers) in enumerate(targets, 1):
            syn = [species]
            ncbi = [x.strip() for x in (row.get("ncbi_names") or "").split(";") if x.strip()]
            syn += ncbi
            names = [norm(x) for x in syn if x]
            got = 0
            used = 0
            for p in papers:
                if used >= args.per_species:
                    break
                used += 1
                pmcid = p["pmcid"]
                html = fetch(PMC.format(pmcid))
                if ("recaptcha" in html.lower() or len(html) < 40000):
                    alt = fetch("https://www.ncbi.nlm.nih.gov/pmc/articles/%s/" % pmcid)
                    if alt and "recaptcha" not in alt.lower() and len(alt) > len(html):
                        html = alt
                if not html or "recaptcha" in html.lower():
                    continue
                title, doi, figs, body_text = parse_figures(html)
                blob = norm(title + " " + " ".join(f["caption"] for f in figs))
                head_hit = any(n and n in blob for n in names)
                body_hit = any(n and n in norm(body_text) for n in names)
                if not head_hit and not body_hit:
                    continue
                match_level = "head" if head_hit else "body"
                for f in figs:
                    cap = f["caption"]
                    sc = C.score_caption(cap)
                    if sc["pos"] < 1 or sc["hard_neg"] > 0 or NEG_FIG.search(cap):
                        continue
                    n_fig += 1
                    sha = hashlib.sha1((pmcid + "|" + f["img"]).encode()).hexdigest()
                    if sha in seen:
                        continue
                    dest = IMG / (sha + ".jpg")
                    meta = fetch_img(f["img"], dest)
                    if meta is None:
                        continue
                    st = C.img_stats(dest)
                    if st["plant_ratio"] < 0.10 and not (st["colors"] >= 1500 and st["white_ratio"] <= 0.45):
                        dest.unlink(missing_ok=True)
                        continue
                    seen.add(sha)
                    rec = {
                        "virus_query": species,
                        "virus_ictv": species,
                        "source": "PMC",
                        "pmcid": pmcid,
                        "doi": doi or p.get("doi") or "",
                        "title": title,
                        "fig_label": f["label"],
                        "caption": cap[:800],
                        "image": str(dest.relative_to(WORK)),
                        "width": meta.get("w"), "height": meta.get("h"),
                        "bytes": meta.get("bytes"), "sha1": sha,
                        "plant_ratio": st["plant_ratio"],
                        "license": "PMC open access (see article)",
                        "match_level": match_level,
                    }
                    out.write(json.dumps(rec, ensure_ascii=False) + "\n")
                    out.flush()
                    n_img += 1
                    got += 1
            if got:
                n_sp += 1
            print(f"  {i}/{len(targets)} {species[:45]:45s} +{got} (species {n_sp}, imgs {n_img})",
                  flush=True)
    print(f"done: figs passing caption {n_fig} | images {n_img} | species with photos {n_sp}")
    print("out:", out_path)


if __name__ == "__main__":
    main()
