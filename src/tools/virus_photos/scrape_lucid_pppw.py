# -*- coding: utf-8 -*-
"""Harvest virus fact-sheet photos from Lucid PPPW v13 (Pacific Pests,
Pathogens, Weeds & Pesticides).

Source: https://apps.lucidcentral.org/pppw_v13/text/web_full/entities/index.htm
        (full fact-sheet index, ~570 entities)

Copyright: "© 2025 The University of Queensland and the Secretariat of the
Pacific Community. All rights reserved." — no open licence is granted on the
site.  These files are kept for internal research/reference only; do not
redistribute.  The licence string is stored on every record.

Outputs
-------
    <repo>/src/tools/virus_photos/pppw_harvest/pppw_entities.jsonl   one JSON per entity
    <repo>/src/tools/virus_photos/pppw_harvest/pppw_entities.tsv     flat summary
    <repo>/src/tools/virus_photos/pppw_harvest/images/<slug>/<file>  fact-sheet images

Usage
-----
    python scrape_lucid_pppw.py --limit 5      # smoke test
    python scrape_lucid_pppw.py                # full run (resumable)
    python scrape_lucid_pppw.py --no-images
"""
from __future__ import annotations

import argparse
import json
import os
import re
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
OUT = os.path.join(HERE, "pppw_harvest")
IMG = os.path.join(OUT, "images")
JSONL = os.path.join(OUT, "pppw_entities.jsonl")
TSV = os.path.join(OUT, "pppw_entities.tsv")

BASE = "https://apps.lucidcentral.org/pppw_v13/text/web_full"
INDEX = f"{BASE}/entities/index.htm"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120 Safari/537.36"
HDR = {"User-Agent": UA, "Referer": BASE + "/"}
LICENSE = "© 2025 The University of Queensland and the Secretariat of the Pacific Community. All rights reserved."


def fetch(url: str, tries: int = 3) -> bytes:
    last = None
    for i in range(tries):
        try:
            return urllib.request.urlopen(urllib.request.Request(url, headers=HDR), timeout=30).read()
        except Exception as e:  # noqa: BLE001
            last = e
            time.sleep(1.5 * (i + 1))
    raise last


def entity_links() -> list:
    html = fetch(INDEX).decode("utf-8", "replace")
    hrefs = re.findall(r'href="([^"]+)"', html)
    seen, out = set(), []
    for u in hrefs:
        if not u.endswith(".htm") or u.startswith(("assets", "http", "index", "../../")) or "#" in u:
            continue
        if u in seen:
            continue
        seen.add(u)
        out.append(u)
    return out


def clean(text: str) -> str:
    text = text.replace("\ufeff", "").replace("&nbsp;", " ").replace("&amp;", "&")
    return re.sub(r"\s+", " ", text).strip()


def parse_entity(slug: str):
    html = fetch(f"{BASE}/entities/{slug}").decode("utf-8", "replace")
    m = re.search(r"<title>(.*?)</title>", html, re.S)
    title = clean(m.group(1)) if m else ""
    body = re.sub(r"<script.*?</script>", "", html, flags=re.S)
    body = re.sub(r"<style.*?</style>", "", body, flags=re.S)
    # content images with their captions (Photo N. ...)
    imgs = []
    for m2 in re.finditer(r'<img[^>]*src="([^"]*images/entities/[^"]+)"[^>]*>', html, re.I):
        src = m2.group(1)
        if src not in [x["src"] for x in imgs]:
            imgs.append({"src": src})
    # flat text for field extraction
    txt = re.sub(r"<[^>]+>", "\n", body)
    lines = [clean(x) for x in txt.split("\n")]
    lines = [x for x in lines if x]

    fields = {}
    labels = ("Common Name", "Scientific Name", "Distribution", "Hosts", "Symptoms",
              "Biology", "Epidemiology", "Impact", "Management", "Quarantine",
              "Spread", "It is a", "Note")
    cur = None
    buf = []
    for line in lines:
        hit = next((l for l in labels if line == l or line == l + ":"), None)
        if hit:
            if cur:
                fields[cur] = clean(" ".join(buf))[:1200]
            cur = hit
            buf = []
        elif cur:
            if line in ("Close", "Home", "Full size fact sheet index",
                        "Mini fact sheet index", "Pacific Pests, Pathogens, Weeds & Pesticides"):
                fields[cur] = clean(" ".join(buf))[:1200]
                cur = None
                buf = []
            else:
                buf.append(line)
    if cur:
        fields[cur] = clean(" ".join(buf))[:1200]

    # photo captions: "Photo N. ..." up to the next "Photo N"
    captions = []
    joined = "\n".join(lines)
    caps = re.split(r"(?=Photo\s+\d+[.:])", joined)
    for c in caps:
        m3 = re.match(r"Photo\s+(\d+)[.:]?\s*(.*)", c, re.S)
        if m3:
            captions.append({"n": int(m3.group(1)), "caption": clean(m3.group(2))[:400]})
    # attach captions to images by order
    for i, img in enumerate(imgs):
        if i < len(captions):
            img["caption"] = captions[i]["caption"]
            img["photo_no"] = captions[i]["n"]

    blob = " ".join([title] + list(fields.values()) + [c["caption"] for c in captions])
    is_virus = bool(re.search(r"\b(?:virus|viroid)\b", blob, re.I))
    return {
        "slug": slug,
        "title": title,
        "scientific_name": fields.get("Scientific Name", ""),
        "common_name": fields.get("Common Name", ""),
        "hosts": fields.get("Hosts", ""),
        "distribution": fields.get("Distribution", ""),
        "symptoms": fields.get("Symptoms", ""),
        "biology": fields.get("Biology", ""),
        "is_virus_entity": is_virus,
        "images": imgs,
        "license": LICENSE,
        "source": "Lucid PPPW v13",
        "url": f"{BASE}/entities/{slug}",
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--delay", type=float, default=0.4)
    ap.add_argument("--no-images", action="store_true")
    args = ap.parse_args()

    os.makedirs(IMG, exist_ok=True)
    done = set()
    if os.path.exists(JSONL):
        with open(JSONL, encoding="utf-8") as f:
            for line in f:
                try:
                    done.add(json.loads(line)["slug"])
                except Exception:  # noqa: BLE001
                    continue
    print(f"resume: {len(done)} entities recorded")

    links = entity_links()
    print(f"entity pages: {len(links)}")
    if args.limit:
        links = links[:args.limit]

    out = open(JSONL, "a", encoding="utf-8")
    n_new = n_img = n_virus = 0
    for i, slug in enumerate(links, 1):
        if slug in done:
            continue
        try:
            rec = parse_entity(slug)
        except Exception as e:  # noqa: BLE001
            print(f"  {slug}: ERR {str(e)[:80]}")
            continue
        n_new += 1
        if rec["is_virus_entity"]:
            n_virus += 1
            if not args.no_images:
                folder = os.path.join(IMG, slug)
                os.makedirs(folder, exist_ok=True)
                for img in rec["images"]:
                    src = img["src"]
                    fname = os.path.basename(src)
                    path = os.path.join(folder, fname)
                    if os.path.exists(path) and os.path.getsize(path) > 2000:
                        continue
                    try:
                        blob = fetch(BASE + "/entities/" + src)
                        with open(path + ".tmp", "wb") as f:
                            f.write(blob)
                        os.replace(path + ".tmp", path)
                        n_img += 1
                    except Exception as e:  # noqa: BLE001
                        img["error"] = str(e)[:80]
        out.write(json.dumps(rec, ensure_ascii=False) + "\n")
        out.flush()
        done.add(slug)
        if i % 25 == 0:
            print(f"  {i}/{len(links)} entities | new {n_new} | virus {n_virus} | images {n_img}")
        time.sleep(args.delay)
    out.close()
    print(f"done: {n_new} entities, {n_virus} virus entities, {n_img} images")

    rows = []
    with open(JSONL, encoding="utf-8") as f:
        for line in f:
            try:
                rows.append(json.loads(line))
            except Exception:  # noqa: BLE001
                continue
    cols = ["slug", "title", "scientific_name", "common_name", "hosts", "distribution",
            "symptoms", "biology", "is_virus_entity", "images", "url"]
    with open(TSV, "w", encoding="utf-8", newline="") as f:
        f.write("\t".join(cols) + "\n")
        for r in rows:
            f.write("\t".join(
                (json.dumps(r.get(c), ensure_ascii=False) if c == "images"
                 else str(r.get(c, "")).replace("\t", " ").replace("\n", " "))
                for c in cols) + "\n")
    print("tsv:", TSV)


if __name__ == "__main__":
    main()
