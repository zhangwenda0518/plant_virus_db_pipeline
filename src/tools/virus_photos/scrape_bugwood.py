# -*- coding: utf-8 -*-
"""Harvest virus/viroid photos from the Bugwood Image Database (Bugwood.org
network: images.bugwood.org, weedimages.org, forestryimages.org, ...).

Why the API
-----------
The web front-ends (images.bugwood.org / weedimages.org) sit behind an AWS
CloudFront WAF that returns 403 "Request blocked" for many networks (including
mainland China and the Aliyun host).  The public REST API and the image CDN,
however, are reachable through an HTTP proxy:

    api.bugwood.org        -> /rest/api/{image,subject,descriptor}.json
    bugwoodcloud.org       -> /images/<size>/<imgnum>.jpg   (no WAF)

The website's search box is just a front-end over these endpoints: a keyword
search `q=virus` is the subject type-ahead (`subject.json?term=virus`) followed
by an image query per subject (`image.json?sub=<ids>`).

What it does
------------
1. subject.json?term=virus and ?term=viroid  -> all matching subjects (778 ids)
2. image.json?sub=<id,id,...>                -> every image of those subjects
3. bugwoodcloud.org/images/1536x1024/<imgnum>.jpg -> original-size JPEG
   (falls back to 768x512)

Every record keeps the per-image citation (the licence condition of Bugwood:
free for non-commercial use when cited) and the subject id, so photos can be
joined back to the virus name.

Outputs
-------
    <repo>/src/tools/virus_photos/bugwood_harvest/images/<imgnum>.jpg
    <repo>/src/tools/virus_photos/bugwood_harvest/bugwood_items.jsonl
    <repo>/src/tools/virus_photos/bugwood_harvest/bugwood_items.tsv

Usage
-----
    python scrape_bugwood.py --limit 5            # smoke test
    python scrape_bugwood.py                      # full run (resumable)
    python scrape_bugwood.py --no-images          # metadata only

The proxy is required (VPN client must be running):
    python scrape_bugwood.py --proxy http://127.0.0.1:17891
"""
from __future__ import annotations

import argparse
import html
import json
import os
import re
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

import requests

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
OUT = os.path.join(HERE, "bugwood_harvest")
IMG_DIR = os.path.join(OUT, "images")
JSONL = os.path.join(OUT, "bugwood_items.jsonl")
TSV = os.path.join(OUT, "bugwood_items.tsv")

API = "https://api.bugwood.org/rest/api"
CDN = "https://bugwoodcloud.org/images"
SIZES = ("3072x2048", "1536x1024", "768x512")
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/157.0.0.0 Safari/537.36")

# insect-specific virus groups: not plant pathogens
INSECT_RE = re.compile(
    r"granulovirus|nucleopolyhedrovirus|polyhedrosis|baculovirus|entomopox|"
    r"cytoplasm|ascovirus|iridovirus|densovirus|cypovirus|betabaculovirus|"
    r"alphabaculovirus|gammabaculovirus|deltabaculovirus|hytrosavirus|"
    r"nudivirus|bracovirus|ichnovirus|polydnavirus|solinvivirus|"
    r"nucleopolyhedro|entomobirnavirus",
    re.I,
)
PLANT_RE = re.compile(r"\bvirus\b|viroid", re.I)
ABBR_RE = re.compile(r"\(([A-Za-z0-9\-]{2,12})\)\s*$")


def plain(s: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html.unescape(s or ""))).strip()


def api(path: str, params: dict, proxy: str, timeout: int = 90):
    p = {"http": proxy, "https": proxy} if proxy else None
    for i in range(4):
        try:
            r = requests.get(f"{API}/{path}", params=params, proxies=p,
                             headers={"User-Agent": UA}, timeout=timeout)
            if r.status_code == 200:
                return r.json()
            if r.status_code in (403, 429, 500, 502, 503, 504):
                time.sleep(5 * (i + 1))
                continue
            raise RuntimeError(f"HTTP {r.status_code} {path}")
        except requests.RequestException:
            time.sleep(5 * (i + 1))
    raise RuntimeError(f"API failed: {path}")


def subjects(proxy: str, terms):
    out = {}
    for term in terms:
        d = api("subject.json", {"term": term}, proxy)
        n = 0
        for it in d.get("items", []):
            sid = int(it["id"])
            if sid in out:
                continue
            out[sid] = plain(it.get("label", ""))
            n += 1
        print(f"  term={term}: {d.get('total')} hits, {n} new subject ids", flush=True)
    return out


def image_rows(proxy: str, subject_ids, batch=100):
    rows = []
    ids = list(subject_ids)
    for i in range(0, len(ids), batch):
        d = api("image.json", {
            "sub": ",".join(map(str, ids[i:i + batch])),
            "includeonly": ("imgnum,nodeName,scientificname,commonname,subjectid,"
                            "descriptor,photographer,organization,citation,"
                            "dateacquired,description"),
            "length": 3000,
        }, proxy)
        got = d.get("rows", [])
        rows += got
        print(f"  subjects {i + 1}-{min(i + batch, len(ids))}: "
              f"+{len(got)} images (total {len(rows)})", flush=True)
        time.sleep(0.2)
    return rows


def classify(subject_label: str, sci: str, desc: str):
    blob = " ".join((subject_label, sci, desc[:300]))
    if INSECT_RE.search(blob):
        return "insect-virus"
    if PLANT_RE.search(subject_label) or PLANT_RE.search(sci):
        return "plant-virus"
    return "other"


def abbr_of(common: str):
    m = ABBR_RE.search(common or "")
    return m.group(1).upper() if m else ""


def fetch_image(proxy: str, imgnum: str, size_pref: str, dest: str) -> dict:
    p = {"http": proxy, "https": proxy} if proxy else None
    sizes = (size_pref,) + tuple(s for s in SIZES if s != size_pref)
    for size in sizes:
        url = f"{CDN}/{size}/{imgnum}.jpg"
        try:
            r = requests.get(url, proxies=p, headers={"User-Agent": UA}, timeout=60)
        except requests.RequestException:
            continue
        if r.status_code == 200 and len(r.content) > 5000 and r.content[:3] == b"\xff\xd8\xff":
            with open(dest + ".tmp", "wb") as f:
                f.write(r.content)
            os.replace(dest + ".tmp", dest)
            return {"image_url": url, "image_size": size, "image_bytes": len(r.content)}
    return {}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--proxy", default=os.environ.get("BUGWOOD_PROXY", "http://127.0.0.1:17891"))
    ap.add_argument("--terms", default="virus,viroid")
    ap.add_argument("--size", default="1536x1024", choices=SIZES)
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--no-images", action="store_true")
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--delay", type=float, default=0.15)
    ap.add_argument("--tag", default="", help="suffix for images dir and jsonl/tsv")
    args = ap.parse_args()

    global IMG_DIR, JSONL, TSV
    if args.tag:
        IMG_DIR = os.path.join(OUT, f"images_{args.tag}")
        JSONL = os.path.join(OUT, f"bugwood_items_{args.tag}.jsonl")
        TSV = os.path.join(OUT, f"bugwood_items_{args.tag}.tsv")

    os.makedirs(IMG_DIR, exist_ok=True)
    done = set()
    if os.path.exists(JSONL):
        with open(JSONL, encoding="utf-8") as f:
            for line in f:
                try:
                    done.add(json.loads(line)["imgnum"])
                except Exception:  # noqa: BLE001
                    continue
    print(f"resume: {len(done)} images recorded")

    terms = [t.strip() for t in args.terms.split(",") if t.strip()]
    print("enumerating subjects ...")
    subs = subjects(args.proxy, terms)
    print(f"subjects: {len(subs)}")

    print("enumerating images ...")
    rows = image_rows(args.proxy, subs.keys())
    # one row per imgnum (keep the richest)
    by_num = {}
    for r in rows:
        num = str(r.get("imgnum", "")).zfill(7)
        if not num or num in by_num:
            continue
        label = subs.get(int(r["subjectid"]), "") if r.get("subjectid") else ""
        r["subject_label"] = label
        r["scope"] = classify(label, r.get("scientificname", ""), r.get("description", ""))
        by_num[num] = r
    recs = sorted(by_num.values(), key=lambda x: x["imgnum"])
    if args.limit:
        recs = recs[: args.limit]
    print(f"images to process: {len(recs)}")

    def make_record(r):
        num = str(r["imgnum"]).zfill(7)
        rec = {
            "imgnum": num,
            "subjectid": r.get("subjectid"),
            "subject_label": r.get("subject_label", ""),
            "virus_name": r.get("scientificname", ""),
            "common_name": r.get("commonname", ""),
            "abbr": abbr_of(r.get("commonname", "")),
            "descriptor": r.get("descriptor", ""),
            "scope": r.get("scope", ""),
            "photographer": r.get("photographer", ""),
            "organization": r.get("organization", ""),
            "node": r.get("nodeName", ""),
            "date_acquired": r.get("dateacquired", ""),
            "description": plain(r.get("description", "")),
            "citation": plain(r.get("citation", "")),
            "license_note": "Bugwood.org: free for non-commercial use with citation",
            "source": "Bugwood",
            "detail_url": f"https://www.weedimages.org/browse/detail.cfm?imgnum={num}",
        }
        if not args.no_images:
            dest = os.path.join(IMG_DIR, f"{num}.jpg")
            if os.path.exists(dest) and os.path.getsize(dest) > 5000:
                rec["image_file"] = f"data/bugwood_images/{num}.jpg"
                rec["image_bytes"] = os.path.getsize(dest)
                rec["image_size"] = "cached"
            else:
                got = fetch_image(args.proxy, num, args.size, dest)
                if got:
                    rec.update(got)
                    rec["image_file"] = f"data/bugwood_images/{num}.jpg"
                else:
                    rec["image_error"] = "no image on CDN"
        return rec

    todo = [r for r in recs if str(r["imgnum"]).zfill(7) not in done]
    print(f"new items: {len(todo)} | workers {args.workers}", flush=True)
    out = open(JSONL, "a", encoding="utf-8")
    n_new = n_img = 0
    with ThreadPoolExecutor(max_workers=max(1, args.workers)) as ex:
        futs = {ex.submit(make_record, r): r for r in todo}
        for i, fut in enumerate(as_completed(futs), 1):
            rec = fut.result()
            out.write(json.dumps(rec, ensure_ascii=False) + "\n")
            out.flush()
            done.add(rec["imgnum"])
            n_new += 1
            if rec.get("image_bytes") and rec.get("image_size") != "cached":
                n_img += 1
            if i % 100 == 0:
                print(f"  {i}/{len(todo)} | new {n_new} | images {n_img}", flush=True)
            time.sleep(args.delay * 0.2)
    out.close()
    print(f"done: {n_new} records, {n_img} images -> {IMG_DIR}")

    allrows = []
    with open(JSONL, encoding="utf-8") as f:
        for line in f:
            try:
                allrows.append(json.loads(line))
            except Exception:  # noqa: BLE001
                continue
    cols = ["imgnum", "subjectid", "subject_label", "virus_name", "common_name", "abbr",
            "descriptor", "scope", "photographer", "organization", "node",
            "date_acquired", "description", "citation", "image_size", "image_bytes",
            "image_url", "detail_url"]
    with open(TSV, "w", encoding="utf-8", newline="") as f:
        f.write("\t".join(cols) + "\n")
        for r in allrows:
            f.write("\t".join(str(r.get(c, "")).replace("\t", " ").replace("\n", " ")
                              for c in cols) + "\n")
    print(f"tsv: {TSV} ({len(allrows)} rows)")


if __name__ == "__main__":
    main()
