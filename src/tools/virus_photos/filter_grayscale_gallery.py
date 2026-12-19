#!/usr/bin/env python3
"""Detect and remove black-and-white / grayscale images from the online
symptom-photo gallery.

Sources scanned
---------------
* data/site/unified_gallery.json        (photos page, taxa AI Summary, dossier)
* data/site/eppo_extras/*.json          ("Photos" section on taxa pages)
* data/site/home_showcase.json          (homepage photo carousel, filtered too)

Remote images (EPPO / Open-i thumbnails) are downloaded once into
``src/tools/virus_photos/_gray_cache`` and cached by URL hash.

Usage
-----
    python src/tools/virus_photos/filter_grayscale_gallery.py            # dry run
    python src/tools/virus_photos/filter_grayscale_gallery.py --apply    # rewrite data
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

import numpy as np
import requests
from PIL import Image

ROOT = Path(__file__).resolve().parents[1].parent.parent
DOCS = ROOT / "src/web/site"
GALLERY = DOCS / "data" / "unified_gallery.json"
EXTRAS_DIR = DOCS / "data" / "eppo_extras"
SHOWCASE = DOCS / "data" / "home_showcase.json"
REPORT = DOCS / "data" / "photo_grayscale_report.json"
CACHE = ROOT / "src/tools/virus_photos" / "_gray_cache"

THRESHOLD = 8        # channel difference below which a pixel counts as neutral
GRAY_RATIO = 0.95    # fraction of neutral pixels required to call the image B&W
CF_GRAY = 9.5        # Hasler-Süsstrunk colorfulness: below -> B&W with tint
CF_LIMIT = 12.0      # upper colorfulness bound for the regression check
REL_GRAY = 0.09      # channel-regression residual ratio for tinted B&W scans
MIN_BRIGHT = 0.20    # dark colour photos must not be mistaken for scans
MAX_SIDE = 256       # downscale before sampling (grayscale-ness is scale-free)
WORKERS = 16
TIMEOUT = 25


def classify_pil(img: Image.Image) -> dict:
    """Return grayscale verdict plus the metrics used to reach it."""
    mode = img.mode
    if mode in ("1", "L", "LA", "I", "I;16", "F"):
        return {"grayscale": True, "ratio": 1.0, "mode": mode,
                "colorfulness": 0.0, "brightness": 1.0,
                "regression": 0.0, "greenfrac": 0.0}
    if mode == "P":
        img = img.convert("RGBA" if "transparency" in img.info else "RGB")
    elif mode in ("RGBA", "RGBX", "CMYK", "YCbCr"):
        img = img.convert("RGB")
    elif mode != "RGB":
        img = img.convert("RGB")
    img.thumbnail((MAX_SIDE, MAX_SIDE))
    arr = np.asarray(img)
    if arr.ndim != 3 or arr.shape[2] < 3:
        return {"grayscale": True, "ratio": 1.0, "mode": mode,
                "colorfulness": 0.0, "brightness": 1.0,
                "regression": 0.0, "greenfrac": 0.0}
    rgb = arr[..., :3].astype(np.float32)
    r, g, b = rgb[..., 0], rgb[..., 1], rgb[..., 2]
    diff = np.maximum(np.maximum(np.abs(r - g), np.abs(r - b)), np.abs(g - b))
    ratio = float((diff < THRESHOLD).mean())

    rg = r - g
    yb = 0.5 * (r + g) - b
    colorfulness = float(np.sqrt(rg.std() ** 2 + yb.std() ** 2)
                         + 0.3 * np.sqrt(rg.mean() ** 2 + yb.mean() ** 2))
    brightness = float(rgb.max(axis=2).mean() / 255.0)

    regression = 0.0
    greenfrac = 0.0
    if colorfulness < CF_LIMIT and g.std() > 1:
        mat = np.stack([g.ravel(), np.ones(g.size)], 1)
        resid = []
        for ch in (r, b):
            coef, *_ = np.linalg.lstsq(mat, ch.ravel(), rcond=None)
            resid.append(float(np.std(ch - (mat @ coef).reshape(ch.shape))))
        regression = float(np.hypot(*resid) / (g.std() + 1e-6))
        mx, mn = rgb.max(axis=2), rgb.min(axis=2)
        sat = np.where(mx > 1e-6, (mx - mn) / np.maximum(mx, 1e-6), 0.0)
        denom = mx - mn + 1e-9
        hue = np.zeros_like(r)
        mask = mx == r
        hue[mask] = ((g - b)[mask] / denom[mask]) % 6
        mask = (mx == g) & (mx != r)
        hue[mask] = ((b - r)[mask] / denom[mask]) + 2
        mask = (mx == b) & (mx != r) & (mx != g)
        hue[mask] = ((r - g)[mask] / denom[mask]) + 4
        hue *= 60
        greenfrac = float(((hue > 60) & (hue < 180) & (sat > 0.12)).mean())

    grayscale = ratio >= GRAY_RATIO
    if not grayscale and brightness >= MIN_BRIGHT:
        if colorfulness < CF_GRAY:
            grayscale = True
        elif colorfulness < CF_LIMIT and regression < REL_GRAY \
                and greenfrac < 0.02:
            grayscale = True
    return {"grayscale": bool(grayscale), "ratio": round(ratio, 4),
            "mode": mode, "colorfulness": round(colorfulness, 2),
            "brightness": round(brightness, 3),
            "regression": round(regression, 4),
            "greenfrac": round(greenfrac, 4)}


def _metrics(res: dict) -> dict:
    return {k: res.get(k) for k in
            ("grayscale", "ratio", "colorfulness", "brightness",
             "regression", "greenfrac", "mode")}


def classify_local(rel_path: str) -> dict:
    path = DOCS / rel_path.lstrip("/").replace("/", os.sep)
    if not path.exists():
        return {"state": "missing", "grayscale": False}
    try:
        with Image.open(path) as img:
            img.load()
            res = classify_pil(img)
        return {"state": "ok", **_metrics(res)}
    except Exception as exc:  # unreadable -> keep, but record
        return {"state": "error", "error": str(exc)[:200], "grayscale": False}


def cache_name(url: str) -> str:
    return hashlib.sha1(url.encode("utf-8")).hexdigest() + ".img"


def classify_remote(url: str, cache_dir: Path) -> dict:
    cache_dir.mkdir(parents=True, exist_ok=True)
    cached = cache_dir / cache_name(url)
    if not cached.exists():
        last = ""
        for attempt in range(3):
            try:
                resp = requests.get(
                    url,
                    timeout=TIMEOUT,
                    headers={"User-Agent": "Mozilla/5.0 (pvdb-grayscale-filter)"},
                )
                if resp.status_code == 200 and resp.content:
                    cached.write_bytes(resp.content)
                    break
                last = f"HTTP {resp.status_code}"
            except Exception as exc:
                last = str(exc)[:200]
            time.sleep(1 + attempt)
        else:
            return {"state": "fetch_error", "error": last, "grayscale": False}
    try:
        with Image.open(cached) as img:
            img.load()
            res = classify_pil(img)
        return {"state": "ok", **_metrics(res)}
    except Exception as exc:
        cached.unlink(missing_ok=True)
        return {"state": "error", "error": str(exc)[:200], "grayscale": False}


def image_key(rec: dict) -> str:
    return (rec.get("thumb") or rec.get("full") or "").strip()


def is_remote(key: str) -> bool:
    return key.startswith("http://") or key.startswith("https://")


def collect_targets() -> tuple[dict[str, dict], dict[str, list[Path]]]:
    """Return unique image targets and per-extras-file photo keys."""
    targets: dict[str, dict] = {}
    extras: dict[str, list[str]] = {}

    gallery = json.loads(GALLERY.read_text(encoding="utf-8"))
    for rec in gallery:
        key = image_key(rec)
        if not key:
            continue
        targets.setdefault(key, {
            "sources": set(),
            "virus": rec.get("virus") or "",
            "photo_id": rec.get("photo_id") or "",
            "full": rec.get("full") or "",
        })["sources"].add(rec.get("source") or "?")

    for path in sorted(EXTRAS_DIR.glob("*.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            continue
        keys = []
        for photo in data.get("photos") or []:
            key = image_key(photo)
            if not key:
                continue
            keys.append(key)
            targets.setdefault(key, {
                "sources": set(),
                "virus": data.get("preferred_name") or path.stem,
                "photo_id": "",
                "full": photo.get("full") or "",
            })["sources"].add("EPPO-extras")
        extras[str(path)] = keys

    for item in targets.values():
        item["sources"] = sorted(item["sources"])
    return targets, extras


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true",
                    help="rewrite gallery/extras/showcase and save report")
    ap.add_argument("--workers", type=int, default=WORKERS)
    ap.add_argument("--cache-dir", default=str(CACHE))
    args = ap.parse_args()

    if not GALLERY.exists():
        print(f"missing {GALLERY}", file=sys.stderr)
        return 2

    targets, extras = collect_targets()
    local_keys = [k for k in targets if not is_remote(k)]
    remote_keys = [k for k in targets if is_remote(k)]
    print(f"[scan] unique images: {len(targets)} "
          f"(local {len(local_keys)}, remote {len(remote_keys)})")

    results: dict[str, dict] = {}
    for key in local_keys:
        results[key] = classify_local(key)

    cache_dir = Path(args.cache_dir)
    if remote_keys:
        done = 0
        with ThreadPoolExecutor(max_workers=max(1, args.workers)) as pool:
            futures = {pool.submit(classify_remote, k, cache_dir): k
                       for k in remote_keys}
            for fut in as_completed(futures):
                results[futures[fut]] = fut.result()
                done += 1
                if done % 100 == 0 or done == len(remote_keys):
                    print(f"[scan] remote {done}/{len(remote_keys)}")

    gray_keys = {k for k, r in results.items() if r.get("grayscale")}
    state_counts: dict[str, int] = {}
    for r in results.values():
        state_counts[r["state"]] = state_counts.get(r["state"], 0) + 1

    by_source: dict[str, dict[str, int]] = {}
    for rec in json.loads(GALLERY.read_text(encoding="utf-8")):
        src = rec.get("source") or "?"
        key = image_key(rec)
        if not key:
            continue
        b = by_source.setdefault(src, {"total": 0, "gray": 0})
        b["total"] += 1
        if key in gray_keys:
            b["gray"] += 1

    print(f"[result] grayscale images: {len(gray_keys)} / {len(targets)}")
    print(f"[result] states: {state_counts}")
    for src, b in sorted(by_source.items(), key=lambda x: -x[1]["gray"]):
        print(f"  {src:10s} gray {b['gray']:5d} / {b['total']:5d}")
    top = sorted((r["ratio"], k) for k, r in results.items() if r.get("ratio") is not None)
    if top:
        print(f"[info] gray-ratio distribution: min {top[0][0]} "
              f"median {top[len(top)//2][0]} max {top[-1][0]}")

    report = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "threshold": THRESHOLD,
        "gray_ratio_threshold": GRAY_RATIO,
        "unique_images": len(targets),
        "grayscale_images": len(gray_keys),
        "states": state_counts,
        "by_source": by_source,
        "images": [
            {
                "key": k,
                "sources": targets[k]["sources"],
                "virus": targets[k]["virus"],
                "photo_id": targets[k]["photo_id"],
                **{f: results[k].get(f) for f in
                   ("state", "grayscale", "ratio", "colorfulness", "brightness",
                    "regression", "greenfrac", "mode", "error")},
            }
            for k in sorted(targets)
        ],
    }

    if not args.apply:
        print("[dry-run] no files changed; rerun with --apply")
        return 0

    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    backup_dir = ROOT / ".backups" / f"{stamp}_grayscale_photos"
    backup_dir.mkdir(parents=True, exist_ok=True)

    def atomic_write(path: Path, payload, compact: bool):
        tmp = path.with_suffix(path.suffix + ".tmp")
        text = (json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
                if compact else
                json.dumps(payload, ensure_ascii=False, indent=1))
        tmp.write_text(text, encoding="utf-8")
        os.replace(tmp, path)

    # 1) unified gallery
    gallery = json.loads(GALLERY.read_text(encoding="utf-8"))
    shutil.copy2(GALLERY, backup_dir / GALLERY.name)
    kept = [rec for rec in gallery if image_key(rec) not in gray_keys]
    atomic_write(GALLERY, kept, compact=True)
    print(f"[write] unified_gallery.json {len(gallery)} -> {len(kept)}")

    # 2) eppo extras per-entry photo lists
    extras_changed = 0
    extras_removed = 0
    for path_str, keys in extras.items():
        if not any(k in gray_keys for k in keys):
            continue
        path = Path(path_str)
        data = json.loads(path.read_text(encoding="utf-8"))
        photos = data.get("photos") or []
        kept_ph = [p for p in photos if image_key(p) not in gray_keys]
        if len(kept_ph) == len(photos):
            continue
        backup_dir.joinpath("eppo_extras").mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, backup_dir / "eppo_extras" / path.name)
        data["photos"] = kept_ph
        atomic_write(path, data, compact=True)
        extras_changed += 1
        extras_removed += len(photos) - len(kept_ph)
    print(f"[write] eppo_extras: {extras_changed} files, "
          f"{extras_removed} photos removed")

    # 3) homepage showcase
    if SHOWCASE.exists():
        showcase = json.loads(SHOWCASE.read_text(encoding="utf-8"))
        featured = showcase.get("featured") or []
        kept_feat = [
            item for item in featured
            if (item.get("thumb") or "").lstrip("/") not in gray_keys
            and (item.get("thumb") or "") not in gray_keys
        ]
        if len(kept_feat) != len(featured):
            shutil.copy2(SHOWCASE, backup_dir / SHOWCASE.name)
            showcase["featured"] = kept_feat
            showcase["total_photos"] = len(kept)
            atomic_write(SHOWCASE, showcase, compact=False)
            print(f"[write] home_showcase.json featured {len(featured)} -> "
                  f"{len(kept_feat)}; total_photos={len(kept)}")
        else:
            print("[write] home_showcase.json unchanged")

    REPORT.write_text(json.dumps(report, ensure_ascii=False, indent=1),
                      encoding="utf-8")
    print(f"[write] report -> {REPORT}")
    print(f"[backup] {backup_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
