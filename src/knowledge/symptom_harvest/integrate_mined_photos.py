# -*- coding: utf-8 -*-
"""Merge mined literature figures (PMC / Springer / PLOS / Frontiers) into
data/site/unified_gallery.json as source="Web" records.

Only records whose `match_level` is "head" (virus named in the article title or
figure caption) are accepted by default; `--include-body` also accepts
body-mention matches after manual review.

Images are copied to data/site/mined_images/<sha1>.jpg with DOI/PMCID, caption
and license kept per record.

Usage:
    python integrate_mined_photos.py --dry-run
    python integrate_mined_photos.py FILE1.jsonl FILE2.jsonl ...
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

WORK = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(os.path.dirname(WORK)))
sys.path.insert(0, WORK)
sys.path.insert(0, os.path.join(REPO, "src/tools/virus_photos"))
from summarize_bugwood import hosts_in, load_host_latin  # noqa: E402
from integrate_bugwood import extract  # noqa: E402
from build_virus_canon import SpeciesResolver  # noqa: E402

GALLERY = os.path.join(REPO, "data/site/unified_gallery.json")
OUT_IMG = os.path.join(REPO, "data/site/mined_images")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("files", nargs="+")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--include-body", action="store_true")
    args = ap.parse_args()

    R = SpeciesResolver()
    latin = load_host_latin()
    gal = json.load(open(GALLERY, encoding="utf-8"))
    old = [r for r in gal if str(r.get("photo_id", "")).startswith("MINE_")]
    gal = [r for r in gal if not str(r.get("photo_id", "")).startswith("MINE_")]
    print(f"gallery {len(gal)} (+ previous mined {len(old)})")

    os.makedirs(OUT_IMG, exist_ok=True)
    seen = set()
    recs = []
    stats = {"head": 0, "body": 0, "skipped_match": 0, "skipped_species": 0,
             "skipped_image": 0, "skipped_dup": 0}
    for path in args.files:
        for line in open(path, encoding="utf-8"):
            try:
                r = json.loads(line)
            except Exception:  # noqa: BLE001
                continue
            level = r.get("match_level") or "head"
            if level != "head" and not args.include_body:
                stats["skipped_match"] += 1
                continue
            species = (r.get("virus_ictv") or "").strip()
            sp, _st = R.resolve(species)
            if not sp:
                stats["skipped_species"] += 1
                continue
            img = os.path.join(WORK, r.get("image") or "")
            if not os.path.exists(img):
                stats["skipped_image"] += 1
                continue
            sha = hashlib.sha1(open(img, "rb").read()).hexdigest()
            if sha in seen:
                stats["skipped_dup"] += 1
                continue
            seen.add(sha)
            ext = os.path.splitext(img)[1].lower() or ".jpg"
            fname = sha + ext
            dst = os.path.join(OUT_IMG, fname)
            if not args.dry_run and not os.path.exists(dst):
                shutil.copy2(img, dst)
            cap = (r.get("caption") or "").strip()
            hs = sorted(hosts_in(cap, latin))
            syms, parts = extract(cap)
            doi = (r.get("doi") or "").strip()
            pmcid = (r.get("pmcid") or "").strip()
            page = r.get("url") or (f"https://doi.org/{doi}" if doi else
                                    (f"https://pmc.ncbi.nlm.nih.gov/articles/{pmcid}/" if pmcid else ""))
            provider = r.get("source") or "OA"
            recs.append({
                "code": "MINE" + sha[:8].upper(),
                "photo_id": "MINE_" + sha[:12],
                "virus": sp,
                "virus_latin": sp,
                "virus_ictv": sp,
                "virus_raw": sp,
                "thumb": f"data/mined_images/{fname}",
                "full": f"data/mined_images/{fname}",
                "caption": cap,
                "hosts": hs,
                "hosts_latin": [{"latin": x, "cn": ""} for x in hs],
                "hosts_cn": [],
                "symptoms": syms,
                "symptoms_std": syms,
                "parts": parts,
                "parts_std": parts,
                "page": page,
                "source": "Web",
                "license": (r.get("license") or "")[:200],
                "credit": f"{provider} · {doi or pmcid}",
                "mined_provider": provider,
                "mined_match": level,
            })
            stats[level] = stats.get(level, 0) + 1
    print("stats:", stats)
    print("records to add:", len(recs))
    print("species:", len({x['virus_ictv'] for x in recs}))
    if args.dry_run:
        return
    if not recs:
        print("nothing to add")
        return
    gal.extend(recs)
    stamp = time.strftime("%Y%m%d_%H%M%S")
    bak = GALLERY + f".bak_before_mined_{stamp}"
    shutil.copy2(GALLERY, bak)
    tmp = GALLERY + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(gal, f, ensure_ascii=False, separators=(",", ":"))
    os.replace(tmp, GALLERY)
    print("written", GALLERY, len(gal), "backup", bak)


if __name__ == "__main__":
    main()
