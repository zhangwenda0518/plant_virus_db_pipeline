#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Harvest PlantPAD (https://plantpad.samlab.cn) into a local, re-runnable cache.

PlantPAD is a plant-disease atlas (Guizhou University) whose detail pages are
rendered from a JSON API.  This script talks to that API directly, so the whole
harvest is deterministic and auditable:

    GET  /api/disease/type                         disease-type tree (all taxa)
    GET  /api/disease/findById/{disease_id}        15-section disease record
    POST /api/disease/image/diseaseId/{disease_id} image list for one disease
    POST /api/disease/image/{img_id}               image-level phenotype labels
                                                   + extra module fields
    GET  /config/morphologys.json                  phenotype label dictionaries
    GET  /config/all_label_data.json               label -> disease index

Everything is cached under ``src/knowledge/disease_entities/data/plantpad/raw/``.  A second
run re-uses the cache unless ``--refresh`` is given, so the downstream builder
never depends on the network.

Usage
-----
    python src/knowledge/disease_entities/fetch_plantpad.py                # virus subset
    python src/knowledge/disease_entities/fetch_plantpad.py --type all     # every taxon
    python src/knowledge/disease_entities/fetch_plantpad.py --refresh      # ignore cache
    python src/knowledge/disease_entities/fetch_plantpad.py --images       # + image details

Honesty contract
----------------
* The ``type`` field a record carries is PlantPAD's own label and is kept
  verbatim in ``plantpad_type``.  Several records labelled ``virus`` are in
  fact fungal or bacterial; the builder flags them instead of copying the label.
* Nothing is synthesised: every module body is the literal API string.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1].parent.parent
DATA_DIR = ROOT / "src/knowledge/disease_entities" / "data" / "plantpad"
RAW_DIR = DATA_DIR / "raw"
IMAGE_DIR = RAW_DIR / "image_detail"
MANIFEST = RAW_DIR / "manifest.json"

BASE = "https://plantpad.samlab.cn"
API = BASE + "/api/"
IMAGE_BASE = "https://plant-1302037000.cos.na-siliconvalley.myqcloud.com/data/"
UA = "plant-virus-db-pipeline/1.0 (academic reuse; contact: repo maintainer)"
TIMEOUT = 60
RETRIES = 3


def _url(path: str) -> str:
    return API + path.lstrip("/")


def _request(path: str, body: dict | None = None) -> bytes:
    """GET when body is None, POST JSON otherwise.  Retries with backoff."""
    data = None
    headers = {"User-Agent": UA, "Accept": "application/json"}
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"
    last = None
    for attempt in range(RETRIES):
        try:
            req = urllib.request.Request(_url(path), data=data, headers=headers)
            with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
                return r.read()
        except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, OSError) as e:
            last = e
            time.sleep(1.5 * (attempt + 1))
    raise RuntimeError(f"{path}: {last}")


def _cached(path: str, fn: Path, body: dict | None = None, refresh: bool = False) -> bytes:
    if fn.exists() and fn.stat().st_size > 0 and not refresh:
        return fn.read_bytes()
    raw = _request(path, body)
    fn.parent.mkdir(parents=True, exist_ok=True)
    tmp = fn.with_suffix(fn.suffix + ".tmp")
    tmp.write_bytes(raw)
    os.replace(tmp, fn)
    return raw


def _sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()[:16]


def harvest(taxa: list[str], refresh: bool, with_images: bool, workers: int) -> dict:
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    report = {
        "generated": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "source": BASE,
        "image_base": IMAGE_BASE,
        "taxa": taxa,
        "requests": {"ok": 0, "failed": []},
    }

    # 1. disease-type tree
    raw = _cached("disease/type", RAW_DIR / "disease_type.json", refresh=refresh)
    tree = json.loads(raw)
    report["requests"]["ok"] += 1
    report["tree_sha256_16"] = _sha(raw)
    entries = [e for e in tree.get("disease_type") or [] if e.get("type") in taxa]
    report["entries"] = len(entries)

    # 2. configs (label dictionaries, small and stable)
    for name, path in (
        ("morphologys.json", BASE + "/config/morphologys.json"),
        ("all_label_data.json", BASE + "/config/all_label_data.json"),
    ):
        fn = RAW_DIR / name
        if fn.exists() and not refresh:
            continue
        try:
            req = urllib.request.Request(path, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
                b = r.read()
            tmp = fn.with_suffix(fn.suffix + ".tmp")
            tmp.write_bytes(b)
            os.replace(tmp, fn)
            report["requests"]["ok"] += 1
        except Exception as e:  # configs are optional enrichments
            report["requests"]["failed"].append({"what": name, "error": str(e)})

    # 3. disease detail records
    detail_dir = RAW_DIR / "disease"
    detail_dir.mkdir(parents=True, exist_ok=True)

    def one(entry: dict) -> tuple[int, str]:
        did = int(entry["id"])
        fn = detail_dir / f"{did}.json"
        b = _cached(f"disease/findById/{did}", fn, refresh=refresh)
        json.loads(b)  # fail fast on truncated payloads
        return did, _sha(b)

    ids, shas = [], {}
    with ThreadPoolExecutor(max_workers=workers) as ex:
        futs = {ex.submit(one, e): e for e in entries}
        for fut in as_completed(futs):
            e = futs[fut]
            try:
                did, h = fut.result()
                ids.append(did)
                shas[did] = h
                report["requests"]["ok"] += 1
            except Exception as ex_:
                report["requests"]["failed"].append({"what": f"findById:{e.get('id')}", "error": str(ex_)})
    report["disease_ids"] = sorted(ids)
    report["disease_sha256_16"] = shas

    # 4. per-disease image lists
    imglist_dir = RAW_DIR / "image_list"
    imglist_dir.mkdir(parents=True, exist_ok=True)

    def imgs(did: int) -> bool:
        if (imglist_dir / f"{did}.json").exists() and not refresh:
            return True
        b = _request(f"disease/image/diseaseId/{did}", body={})
        json.loads(b)
        tmp = (imglist_dir / f"{did}.json").with_suffix(".json.tmp")
        tmp.write_bytes(b)
        os.replace(tmp, imglist_dir / f"{did}.json")
        return True

    img_ids: set[int] = set()
    with ThreadPoolExecutor(max_workers=workers) as ex:
        futs = {ex.submit(imgs, did): did for did in sorted(ids)}
        for fut in as_completed(futs):
            did = futs[fut]
            try:
                fut.result()
                report["requests"]["ok"] += 1
            except Exception as ex_:
                report["requests"]["failed"].append({"what": f"imageList:{did}", "error": str(ex_)})

    for did in sorted(ids):
        fn = imglist_dir / f"{did}.json"
        if not fn.exists():
            continue
        try:
            for im in json.loads(fn.read_text(encoding="utf-8")) or []:
                if im.get("id"):
                    img_ids.add(int(im["id"]))
        except ValueError:
            continue

    report["image_rows"] = len(img_ids)

    # 5. optional image-level detail (phenotype labels + extra module fields)
    if with_images and img_ids:
        IMAGE_DIR.mkdir(parents=True, exist_ok=True)

        def img_one(iid: int) -> bool:
            fn = IMAGE_DIR / f"{iid}.json"
            if fn.exists() and not refresh:
                return True
            b = _request(f"disease/image/{iid}", body={})
            json.loads(b)
            tmp = fn.with_suffix(".json.tmp")
            tmp.write_bytes(b)
            os.replace(tmp, fn)
            return True

        with ThreadPoolExecutor(max_workers=workers) as ex:
            futs = {ex.submit(img_one, iid): iid for iid in sorted(img_ids)}
            for fut in as_completed(futs):
                iid = futs[fut]
                try:
                    fut.result()
                    report["requests"]["ok"] += 1
                except Exception as ex_:
                    report["requests"]["failed"].append({"what": f"image:{iid}", "error": str(ex_)})
        report["image_details"] = len(list(IMAGE_DIR.glob("*.json")))

    MANIFEST.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return report


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Harvest PlantPAD disease records into a local cache")
    ap.add_argument("--type", default="virus", choices=["virus", "all", "fungus", "bacteria",
                                                        "plant_physiological_diseases", "oomycetes"],
                    help="taxon subset to harvest; 'all' means every disease-type entry")
    ap.add_argument("--refresh", action="store_true", help="ignore the local cache and re-download")
    ap.add_argument("--images", action="store_true", help="also fetch per-image phenotype details")
    ap.add_argument("--workers", type=int, default=6, help="parallel requests (default 6)")
    args = ap.parse_args(argv)

    if args.type == "all":
        tree = json.loads((RAW_DIR / "disease_type.json").read_text(encoding="utf-8")) if (RAW_DIR / "disease_type.json").exists() else None
        if tree is None:
            raw = _request("disease/type")
            (RAW_DIR).mkdir(parents=True, exist_ok=True)
            (RAW_DIR / "disease_type.json").write_bytes(raw)
            tree = json.loads(raw)
        taxa = sorted({e.get("type") for e in tree.get("disease_type") or [] if e.get("type")})
    else:
        taxa = [args.type]

    rep = harvest(taxa, args.refresh, args.images, args.workers)
    print(json.dumps({k: v for k, v in rep.items()
                      if k not in ("disease_sha256_16", "requests")}, ensure_ascii=False, indent=2))
    print(f"requests ok={rep['requests']['ok']} failed={len(rep['requests']['failed'])}")
    if rep["requests"]["failed"]:
        for f in rep["requests"]["failed"][:10]:
            print("  FAILED", f, file=sys.stderr)
    print(f"cache: {RAW_DIR}")
    return 0 if not rep["requests"]["failed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
