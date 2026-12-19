# -*- coding: utf-8 -*-
"""APS (apsjournals.apsnet.org / apsnet.org) literature → symptom figures.

APS blocks plain HTTP with Cloudflare; this module borrows the clearance
cookies from the headed Chrome on CDP port 9227 (start it and open any APS
page once).  It handles the three APS figure locations:

  * inline figures in the article HTML (rare)
  * supplementary images  /doi/suppl/<doi>/suppl_file/*.jpg
  * supplementary PDFs    /doi/suppl/<doi>/suppl_file/*.pdf  (figures inside)

Targets species with fewer than --max-photos gallery photos (top-up mode), so
species that already have a few photos are not skipped.

Usage:
    python mine_aps_literature.py --limit 20 --max-photos 5 --tag pilot
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import re
import sys
import time
import websocket
import requests
import fitz
from PIL import Image
from bs4 import BeautifulSoup

WORK = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(os.path.dirname(WORK)))
sys.path.insert(0, WORK)
import common as C  # noqa: E402
from filter_mined import caption_is_symptom  # noqa: E402

GALLERY = os.path.join(REPO, "data/site/unified_gallery.json")
OUT = os.path.join(WORK, "out", "aps_lit")
IMG = os.path.join(OUT, "img")
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/157.0.0.0 Safari/537.36")
CDP = 9227


def norm(s):
    return re.sub(r"[^a-z0-9]+", " ", (s or "").lower()).strip()


def cookies():
    tabs = requests.get(f"http://127.0.0.1:{CDP}/json/list", timeout=10).json()
    pages = [t for t in tabs if t.get("type") == "page"]
    if not pages:
        return {}
    ws = websocket.create_connection(pages[0]["webSocketDebuggerUrl"], timeout=30,
                                     origin=f"http://127.0.0.1:{CDP}")
    try:
        ws.send(json.dumps({"id": 1, "method": "Network.getAllCookies", "params": {}}))
        while True:
            m = json.loads(ws.recv())
            if m.get("id") == 1:
                return {c["name"]: c["value"] for c in m["result"]["cookies"]
                        if "apsjournals" in c["domain"]}
    finally:
        ws.close()


def load_targets(max_photos, limit, only=""):
    from collections import Counter
    g = json.load(open(GALLERY, encoding="utf-8"))
    cnt = Counter(r.get("virus_canon") for r in g if r.get("virus_canon"))
    # species names from crosswalk (plant-virus scope)
    import csv
    names = []
    for r in csv.DictReader(open(os.path.join(REPO, "data/site/species_crosswalk.tsv"),
                                 encoding="utf-8"), delimiter="\t"):
        n = (r.get("ictv_name") or "").strip()
        if " " not in n or re.search(r"sp\.|aceae|viridae|virales|unidentified|unclassified|uncultured|satellite", n, re.I):
            continue
            continue
        if cnt.get(n, 0) < max_photos:
            names.append((n, cnt.get(n, 0), int(r.get("ref_records") or 0)))
    if only:
        keep = {x.strip().lower() for x in only.split("|") if x.strip()}
        names = [x for x in names if x[0].lower() in keep]
    names.sort(key=lambda x: -x[2])
    return [(n, c) for n, c, _ in (names[:limit] if limit else names)]


def crossref(name, rows=4):
    try:
        r = requests.get("https://api.crossref.org/works", timeout=40,
                         headers={"User-Agent": UA},
                         params={"query.bibliographic": name + " symptom",
                                 "rows": rows, "select": "DOI,title,published",
                                 "filter": "prefix:10.1094",
                                 "mailto": "research@example.org"})
        items = (r.json().get("message") or {}).get("items") or []
    except Exception:  # noqa: BLE001
        return []
    out = []
    for it in items:
        doi = (it.get("DOI") or "").lower()
        title = " ".join(it.get("title") or [])
        if doi:
            out.append({"doi": doi, "title": title})
    return out


def save_img(blob, ext):
    sha = hashlib.sha1(blob).hexdigest()
    dest = os.path.join(IMG, sha + "." + ext)
    os.makedirs(IMG, exist_ok=True)
    with open(dest, "wb") as f:
        f.write(blob)
    try:
        with Image.open(dest) as im:
            im.verify()
    except Exception:  # noqa: BLE001
        os.unlink(dest)
        return None, None
    st = C.img_stats(dest)
    if st["plant_ratio"] < 0.08 and not (st["colors"] >= 1500 and st["white_ratio"] <= 0.5):
        os.unlink(dest)
        return None, None
    return dest, st


def pdf_images(blob, prefix):
    out = []
    try:
        doc = fitz.open(stream=blob, filetype="pdf")
    except Exception:  # noqa: BLE001
        return out
    text = "\n".join(p.get_text() for p in doc)
    for pno in range(len(doc)):
        for im in doc[pno].get_images(full=True):
            try:
                info = doc.extract_image(im[0])
            except Exception:  # noqa: BLE001
                continue
            if info["width"] < 250 or info["height"] < 180 or len(info["image"]) < 15000:
                continue
            dest, st = save_img(info["image"], "jpg" if info.get("ext") in ("jpeg", "jpg") else info.get("ext", "jpg"))
            if dest:
                out.append((dest, info, text))
    doc.close()
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=20)
    ap.add_argument("--max-photos", type=int, default=5)
    ap.add_argument("--tag", default="pilot")
    ap.add_argument("--viruses", default="")
    args = ap.parse_args()

    os.makedirs(OUT, exist_ok=True)
    targets = load_targets(args.max_photos, args.limit, args.viruses)
    print(f"targets (<{args.max_photos} photos): {len(targets)}")
    ck = cookies()
    if not ck:
        print("no APS cookies: open an APS page in Chrome CDP 9227 first")
        return
    sess = requests.Session()
    sess.headers.update({"User-Agent": UA, "Referer": "https://apsjournals.apsnet.org/"})
    for k, v in ck.items():
        sess.cookies.set(k, v, domain="apsjournals.apsnet.org")
    out_path = os.path.join(OUT, f"aps_{args.tag}.jsonl")
    seen = set()
    n_img = n_sp = 0
    with open(out_path, "w", encoding="utf-8") as out:
        for i, (name, have) in enumerate(targets, 1):
            got = 0
            for p in crossref(name)[:2]:
                doi = p["doi"]
                url = f"https://apsjournals.apsnet.org/doi/{doi}"
                try:
                    r = sess.get(url, timeout=60)
                    if r.status_code != 200 or norm(name) not in norm(r.text):
                        continue
                    soup = BeautifulSoup(r.text, "lxml")
                    text = soup.get_text(" ", strip=True)
                    if not re.search(r"symptom|mosaic|chloro|necro|yellow|mottl|curl", text, re.I):
                        continue
                    cand = []
                    for img in soup.find_all("img"):
                        src = img.get("src") or ""
                        if "/suppl" in src or "/cms/asset/" in src:
                            cand.append(src)
                    for a in soup.find_all("a", href=True):
                        if "suppl_file" in a["href"]:
                            cand.append(a["href"])
                    for src in dict.fromkeys(cand):
                        if not (src.endswith((".jpg", ".jpeg", ".png", ".pdf"))):
                            continue
                        full = src if src.startswith("http") else "https://apsjournals.apsnet.org" + src
                        try:
                            br = sess.get(full, timeout=90)
                            if br.status_code != 200 or len(br.content) < 15000:
                                continue
                        except Exception:  # noqa: BLE001
                            continue
                        if full.lower().endswith(".pdf"):
                            imgs = pdf_images(br.content, doi)
                            for dest, info, ptext in imgs:
                                sha = hashlib.sha1(open(dest, "rb").read()).hexdigest()
                                if sha in seen:
                                    os.unlink(dest)
                                    continue
                                cap = f"{p['title']}. Figure from supplementary PDF ({doi})."
                                if not caption_is_symptom(cap) and not re.search(r"symptom", ptext, re.I):
                                    os.unlink(dest)
                                    continue
                                seen.add(sha)
                                rec = {
                                    "virus_query": name, "virus_ictv": name, "source": "APS",
                                    "doi": doi, "title": p["title"], "page": 0,
                                    "caption": cap[:800],
                                    "image": os.path.relpath(dest, WORK), "width": info["width"],
                                    "height": info["height"], "bytes": len(info["image"]),
                                    "url": url, "license": "APS Plant Disease (institutional/free access)",
                                    "match_level": "head",
                                }
                                out.write(json.dumps(rec, ensure_ascii=False) + "\n")
                                out.flush()
                                n_img += 1
                                got += 1
                        else:
                            dest, st = save_img(br.content, "jpg")
                            if not dest:
                                continue
                            sha = hashlib.sha1(open(dest, "rb").read()).hexdigest()
                            if sha in seen:
                                os.unlink(dest)
                                continue
                            seen.add(sha)
                            rec = {
                                "virus_query": name, "virus_ictv": name, "source": "APS",
                                "doi": doi, "title": p["title"], "page": 0,
                                "caption": f"{p['title']}. Symptom image from APS supplementary material ({doi})."[:800],
                                "image": os.path.relpath(dest, WORK),
                                "width": st.get("w", 0), "height": st.get("h", 0),
                                "bytes": os.path.getsize(dest), "url": url,
                                "license": "APS Plant Disease (institutional/free access)",
                                "match_level": "head",
                            }
                            out.write(json.dumps(rec, ensure_ascii=False) + "\n")
                            out.flush()
                            n_img += 1
                            got += 1
                except Exception as e:  # noqa: BLE001
                    print("  err", doi, str(e)[:60])
            if got:
                n_sp += 1
            print(f"  {i}/{len(targets)} {name[:45]:45s} have={have} +{got} (species {n_sp}, imgs {n_img})",
                  flush=True)
            time.sleep(0.4)
    print(f"done: species {n_sp} | images {n_img}")
    print("out:", out_path)


if __name__ == "__main__":
    main()
