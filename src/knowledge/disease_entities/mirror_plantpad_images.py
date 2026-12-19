#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Mirror PlantPAD symptom images to local disk (optional, not committed).

The published API stores the upstream COS URL for every image; this script adds
a local copy under ``src/tools/virus_photos/data/plantpad_images/`` following the same
convention as the rest of the photo module (binaries stay out of git).

    python src/knowledge/disease_entities/mirror_plantpad_images.py
    python src/knowledge/disease_entities/mirror_plantpad_images.py --workers 12
    python src/knowledge/disease_entities/mirror_plantpad_images.py --limit 20   # smoke test

Output:
    src/tools/virus_photos/data/plantpad_images/<slug>/<file>
    data/site/plantpad_image_mirror.json   URL -> local relative path + sha256

Re-runnable: existing files with a non-zero size are skipped.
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
SRC = ROOT / "data" / "site" / "plantpad_diseases.json"
OUT_DIR = ROOT / "src/tools/virus_photos" / "data" / "plantpad_images"
OUT_MAP = ROOT / "data" / "site" / "plantpad_image_mirror.json"
UA = "plant-virus-db-pipeline/1.0 (academic reuse)"
TIMEOUT = 90
RETRIES = 3


def fetch(url: str, dest: Path) -> tuple[str, str, int]:
    """Download one image; returns (url, status, bytes)."""
    if dest.exists() and dest.stat().st_size > 0:
        return url, "cached", dest.stat().st_size
    last = None
    for attempt in range(RETRIES):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
                data = r.read()
            if not data:
                raise RuntimeError("empty body")
            dest.parent.mkdir(parents=True, exist_ok=True)
            tmp = dest.with_suffix(dest.suffix + ".tmp")
            tmp.write_bytes(data)
            os.replace(tmp, dest)
            return url, "downloaded", len(data)
        except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, OSError) as e:
            last = e
            time.sleep(1.5 * (attempt + 1))
    return url, f"failed: {last}", 0


def safe_name(name: str, limit: int = 120) -> str:
    """Keep local filenames under Windows MAX_PATH; long ones get a short hash."""
    name = Path(name).name
    if len(name) <= limit:
        return name
    stem, suffix = os.path.splitext(name)
    h = hashlib.sha1(name.encode("utf-8")).hexdigest()[:10]
    return stem[:limit - len(suffix) - 11] + "_" + h + suffix


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Mirror PlantPAD symptom images")
    ap.add_argument("--workers", type=int, default=10)
    ap.add_argument("--limit", type=int, default=0, help="only the first N images (testing)")
    args = ap.parse_args(argv)

    if not SRC.exists():
        raise SystemExit(f"missing {SRC}; run build_plantpad.py first")
    doc = json.loads(SRC.read_text(encoding="utf-8"))

    jobs: dict[str, Path] = {}
    for rec in doc.get("diseases") or []:
        slug = rec.get("slug") or "unknown"
        for im in rec.get("images") or []:
            url = im.get("url")
            path = im.get("path")
            if not url or not path:
                continue
            jobs.setdefault(url, OUT_DIR / slug / safe_name(path))

    items = list(jobs.items())
    if args.limit:
        items = items[:args.limit]
    print(f"images to mirror: {len(items)} (unique URLs {len(jobs)}) -> {OUT_DIR}")

    ok = cached = failed = 0
    total_bytes = 0
    failures = []
    with ThreadPoolExecutor(max_workers=args.workers) as ex:
        futs = {ex.submit(fetch, url, dest): (url, dest) for url, dest in items}
        for fut in as_completed(futs):
            url, dest = futs[fut]
            try:
                _u, status, n = fut.result()
            except Exception as e:  # defensive
                status, n = f"failed: {e}", 0
            total_bytes += n
            if status == "downloaded":
                ok += 1
            elif status == "cached":
                cached += 1
            else:
                failed += 1
                failures.append({"url": url, "error": status})
            if (ok + cached + failed) % 100 == 0:
                print(f"  {ok + cached + failed}/{len(items)} downloaded={ok} cached={cached} failed={failed}")

    mapping = {}
    for url, dest in items:
        if dest.exists() and dest.stat().st_size > 0:
            mapping[url] = {
                "local_path": str(dest.relative_to(ROOT)).replace("\\", "/"),
                "bytes": dest.stat().st_size,
            }
    OUT_MAP.parent.mkdir(parents=True, exist_ok=True)
    tmp = OUT_MAP.with_suffix(".json.tmp")
    tmp.write_text(json.dumps({
        "generated": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "source": "https://plantpad.samlab.cn",
        "mirror_root": "src/tools/virus_photos/data/plantpad_images",
        "images": mapping,
        "stats": {"requested": len(items), "mirrored": len(mapping),
                  "downloaded": ok, "cached": cached, "failed": failed,
                  "bytes": total_bytes},
        "failures": failures[:50],
    }, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, OUT_MAP)

    print(json.dumps({"requested": len(items), "mirrored": len(mapping),
                      "downloaded": ok, "cached": cached, "failed": failed,
                      "MB": round(total_bytes / 1024 / 1024, 1)}, ensure_ascii=False))
    print(f"map: {OUT_MAP}")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
