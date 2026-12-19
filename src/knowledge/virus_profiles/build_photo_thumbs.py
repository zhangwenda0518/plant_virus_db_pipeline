#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Build 320 px / 640 px derivatives for every photo referenced by the
Virus Profile photo grids, so the dossier pages stop downloading
full-resolution JPEGs into a 160 px grid cell.

Inputs (read only, nothing is rewritten)
----------------------------------------
  data/site/virus_pages/*.json        photos.rows[].thumb / .full
  data/site/unified_gallery.json      thumb / full   (union, extra rows)

URL prefixes seen in the data are all resolved against src/web/site/:
  /data/<dir>/<file>          -> data/site/<dir>/<file>
  /photos/data/<dir>/<file>   -> data/site/<dir>/<file>   (nginx alias)
  data/<dir>/<file>           -> data/site/<dir>/<file>   (relative form
                                 emitted by unified_gallery rows)
External http(s) URLs (EPPO gd.eppo.int, openi.nlm.nih.gov) are not fetched
and are only counted in the manifest.

Outputs
-------
  data/site/thumbs/<name>_320.webp
  data/site/thumbs/<name>_640.webp
  data/site/thumbs/manifest.json

Naming rule (deterministic, no data change needed on the frontend)
------------------------------------------------------------------
  <name> = sanitised original basename with the extension removed
           (any char outside [A-Za-z0-9._-] becomes "_")
  /data/pdf_images/Cucumber_mosaic_virus_d400f01.jpg
      -> /data/thumbs/Cucumber_mosaic_virus_d400f01_320.webp

  Two originals with the same stem but different extensions would collide
  (e.g. ..._p4_0.jpg and ..._p4_0.png).  Those keep the extension in the
  name:  <name>_<ext>_320.webp, and the plain form is NOT written for them,
  so the frontend can safely try the plain URL first and fall back to the
  extension-qualified one on 404.  Cross-directory basename collisions (none
  in the current data) would get an 8-char sha1 of the directory appended:
  <name>_<dirhash>_320.webp.

Usage
-----
  python3 src/knowledge/virus_profiles/build_photo_thumbs.py --report-only
  python3 src/knowledge/virus_profiles/build_photo_thumbs.py --workers 4
  python3 src/knowledge/virus_profiles/build_photo_thumbs.py --limit 40 --out /tmp/thumbs_test
  python3 src/knowledge/virus_profiles/build_photo_thumbs.py --verify 20 --base-url http://127.0.0.1
"""
from __future__ import annotations

import argparse
import collections
import datetime as _dt
import glob
import hashlib
import json
import os
import random
import re
import sys
import threading
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed

try:
    from PIL import Image, ImageFile, ImageOps
except ImportError:  # pragma: no cover - operator error
    sys.stderr.write(
        "Pillow is required: python3 -m pip install --quiet pillow\n")
    raise SystemExit(2)

Image.MAX_IMAGE_PIXELS = 300_000_000

SAFE_RE = re.compile(r"[^A-Za-z0-9._-]+")
SIZES = (320, 640)
WEBP_QUALITY = 82
JPEG_QUALITY = 78
ALIAS_PREFIXES = ("/photos/data/", "photos/data/", "/data/", "data/")

_print_lock = threading.Lock()


# --------------------------------------------------------------------------
# URL -> repo-relative path
# --------------------------------------------------------------------------
def canonical_path(url: str) -> str | None:
    """Return 'data/<dir>/<file>' for a local photo URL, else None."""
    if not url:
        return None
    u = url.strip().split("#", 1)[0].split("?", 1)[0]
    if u.startswith("//"):
        return None
    if "://" in u:
        # absolute http(s) URL: only keep ones pointing at our own host path
        after = u.split("://", 1)[1]
        slash = after.find("/")
        if slash < 0:
            return None
        u = after[slash:]
        if not (u.startswith("/photos/data/") or u.startswith("/data/")):
            return None
    for pre in ALIAS_PREFIXES:
        if u.startswith(pre):
            rest = u[len(pre):].lstrip("/")
            if not rest or ".." in rest.split("/"):
                return None
            return "data/" + rest
    return None


def safe_stem(fs_path: str) -> str:
    stem = os.path.splitext(os.path.basename(fs_path))[0]
    out = SAFE_RE.sub("_", stem).strip("._-")
    return out or "img"


def dir_tag(fs_path: str) -> str:
    return hashlib.sha1(os.path.dirname(fs_path).encode("utf-8")).hexdigest()[:8]


# --------------------------------------------------------------------------
# Collection
# --------------------------------------------------------------------------
def host_of(url: str) -> str:
    try:
        return urllib.parse.urlsplit(url).netloc or "unknown"
    except ValueError:
        return "unknown"


def collect_urls(docs: str):
    """Return (counter url->refs, external counter, per-source stats)."""
    urls: collections.Counter = collections.Counter()
    external: collections.Counter = collections.Counter()
    stats = collections.Counter()
    pages = sorted(glob.glob(os.path.join(docs, "data", "virus_pages", "*.json")))
    for path in pages:
        try:
            with open(path, "r", encoding="utf-8") as fh:
                bundle = json.load(fh)
        except (OSError, ValueError) as exc:
            stats["page_read_errors"] += 1
            sys.stderr.write("WARN cannot read %s: %s\n" % (path, exc))
            continue
        if not isinstance(bundle, dict):
            continue
        photos = bundle.get("photos") or {}
        rows = photos.get("rows") if isinstance(photos, dict) else None
        for row in rows or []:
            if not isinstance(row, dict):
                continue
            stats["page_rows"] += 1
            for key in ("thumb", "full"):
                u = row.get(key)
                if not u:
                    continue
                if u.startswith("http") and canonical_path(u) is None:
                    external[host_of(u)] += 1
                else:
                    urls[u] += 1
                    stats["page_urls"] += 1
    stats["pages"] = len(pages)

    gallery = os.path.join(docs, "data", "unified_gallery.json")
    if os.path.isfile(gallery):
        try:
            with open(gallery, "r", encoding="utf-8") as fh:
                rows = json.load(fh)
        except (OSError, ValueError) as exc:
            sys.stderr.write("WARN cannot read %s: %s\n" % (gallery, exc))
            rows = []
        for row in rows if isinstance(rows, list) else []:
            if not isinstance(row, dict):
                continue
            stats["gallery_rows"] += 1
            for key in ("thumb", "full"):
                u = row.get(key)
                if not u:
                    continue
                if u.startswith("http") and canonical_path(u) is None:
                    external[host_of(u)] += 1
                else:
                    urls[u] += 1
                    stats["gallery_urls"] += 1
    return urls, external, stats


def build_plan(docs: str):
    """Collect URLs, dedupe by filesystem path, resolve output names."""
    urls, external, stats = collect_urls(docs)
    by_path: dict[str, collections.Counter] = collections.defaultdict(collections.Counter)
    unmapped: collections.Counter = collections.Counter()
    for u, n in urls.items():
        p = canonical_path(u)
        if p is None:
            unmapped[u] += n
        else:
            by_path[p][u] += n

    existing, missing, sizes = [], [], {}
    for p in sorted(by_path):
        fp = os.path.join(docs, p)
        try:
            size = os.path.getsize(fp)
        except OSError:
            size = 0
        if size > 0:
            existing.append(p)
            sizes[p] = size
        else:
            missing.append(p)

    # output-name resolution, deterministic across runs
    groups: dict[str, list[str]] = collections.defaultdict(list)
    for p in existing:
        groups[safe_stem(p)].append(p)
    names: dict[str, str] = {}
    used: set[str] = set()
    collisions: dict[str, list[str]] = {}
    for p in existing:
        stem = safe_stem(p)
        group = groups[stem]
        if len(group) == 1:
            name = stem
        else:
            collisions[stem] = sorted(group)
            dirs = {os.path.dirname(x) for x in group}
            if len(dirs) > 1:
                name = "%s_%s" % (stem, dir_tag(p))
            else:
                name = "%s_%s" % (stem, os.path.splitext(p)[1].lstrip(".").lower())
        if name in used:  # last-resort uniqueness guard
            name = "%s_%s" % (name, hashlib.sha1(p.encode("utf-8")).hexdigest()[:6])
        used.add(name)
        names[p] = name

    return {
        "urls": urls,
        "external": external,
        "stats": stats,
        "by_path": by_path,
        "unmapped": unmapped,
        "existing": existing,
        "missing": missing,
        "sizes": sizes,
        "names": names,
        "collisions": collisions,
    }


# --------------------------------------------------------------------------
# Rendering
# --------------------------------------------------------------------------
def _to_rgb(im: "Image.Image") -> "Image.Image":
    if im.mode in ("RGBA", "LA") or (im.mode == "P" and "transparency" in im.info):
        rgba = im.convert("RGBA")
        bg = Image.new("RGB", rgba.size, (255, 255, 255))
        bg.paste(rgba, mask=rgba.split()[-1])
        return bg
    if im.mode != "RGB":
        return im.convert("RGB")
    return im


def _save_atomic(im: "Image.Image", dest: str, ext: str) -> None:
    tmp = "%s.tmp.%d.%d" % (dest, os.getpid(), threading.get_ident())
    try:
        if ext == "webp":
            im.save(tmp, "WEBP", quality=WEBP_QUALITY, method=4)
        else:
            im.save(tmp, "JPEG", quality=JPEG_QUALITY, optimize=True, progressive=True)
        os.chmod(tmp, 0o644)
        os.replace(tmp, dest)
    finally:
        if os.path.exists(tmp):
            try:
                os.remove(tmp)
            except OSError:
                pass


def _open_rgb(src: str):
    """Decode with a strict pass first; tolerate truncated JPEG/PNG tails."""
    try:
        with Image.open(src) as im:
            im.load()
            im = ImageOps.exif_transpose(im)
            return _to_rgb(im), im.size
    except OSError:
        ImageFile.LOAD_TRUNCATED_IMAGES = True
        with Image.open(src) as im:
            im.load()
            im = ImageOps.exif_transpose(im)
            return _to_rgb(im), im.size


def render_one(docs: str, out_dir: str, fs_path: str, name: str, ext: str, force: bool):
    """Create the derivatives for one source image.  Returns a result dict."""
    src = os.path.join(docs, fs_path)
    targets = []
    for size in SIZES:
        targets.append((size, os.path.join(out_dir, "%s_%d.%s" % (name, size, ext))))
    result = {"path": fs_path, "name": name, "generated": [], "skipped": [], "error": None,
              "src_w": None, "src_h": None, "bytes": 0, "bytes_out": {}}
    need = force or any(not (os.path.isfile(t) and os.path.getsize(t) > 0) for _, t in targets)
    try:
        if not need:
            with Image.open(src) as probe:
                w, h = probe.size
            for size, target in targets:
                result["skipped"].append(size)
                try:
                    result["bytes_out"][size] = os.path.getsize(target)
                except OSError:
                    result["bytes_out"][size] = 0
            result["src_w"], result["src_h"] = w, h
            result["bytes"] = os.path.getsize(src)
            return result

        rgb, (w, h) = _open_rgb(src)
        result["src_w"], result["src_h"] = w, h
        result["bytes"] = os.path.getsize(src)
        for size, target in targets:
            if not force and os.path.isfile(target) and os.path.getsize(target) > 0:
                result["skipped"].append(size)
                result["bytes_out"][size] = os.path.getsize(target)
                continue
            scale = min(1.0, float(size) / float(w))
            dims = (max(1, int(round(w * scale))), max(1, int(round(h * scale))))
            frame = rgb if dims == rgb.size else rgb.resize(dims, Image.LANCZOS)
            _save_atomic(frame, target, ext)
            result["generated"].append(size)
            result["bytes_out"][size] = os.path.getsize(target)
    except Exception as exc:  # noqa: BLE001 - record and continue
        result["error"] = "%s: %s" % (type(exc).__name__, exc)
    return result


def detect_format(out_dir: str) -> str:
    try:
        from PIL import features
        if features.check("webp"):
            return "webp"
    except Exception:  # noqa: BLE001
        pass
    return "jpg"


# --------------------------------------------------------------------------
# Verify
# --------------------------------------------------------------------------
def verify(base_url: str, manifest: dict, sample: int, timeout: float = 15.0):
    mapping = manifest["mapping"]
    keys = sorted(mapping)
    if not keys:
        print("verify: manifest mapping empty")
        return 1
    pick = random.sample(keys, min(sample, len(keys)))
    bad = 0
    print("%-4s %-9s %-11s %9s %9s  %s" % ("#", "status", "ctype", "thumb", "orig", "url"))
    for i, key in enumerate(pick, 1):
        entry = mapping[key]
        url = base_url.rstrip("/") + entry["thumb320"]
        orig_bytes = entry.get("bytes", 0)
        thumb_bytes = entry.get("bytes320", 0)
        status = ctype = "-"
        got = 0
        try:
            req = urllib.request.Request(url, method="GET")
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                status = str(resp.status)
                ctype = resp.headers.get("Content-Type", "-").split(";")[0]
                body = resp.read()
                got = len(body)
        except urllib.error.HTTPError as exc:
            status = str(exc.code)
        except Exception as exc:  # noqa: BLE001
            status = type(exc).__name__
        ok = status == "200" and got > 0 and got == thumb_bytes and got < max(orig_bytes, 1) \
            and ctype in ("image/webp", "image/jpeg")
        if not ok:
            bad += 1
        print("%-4d %-9s %-11s %9d %9d  %s%s" % (
            i, status, ctype, got, orig_bytes, url, "" if ok else "  <-- FAIL"))
    print("\n%d/%d sampled thumbnails OK" % (len(pick) - bad, len(pick)))
    return 0 if bad == 0 else 1


# --------------------------------------------------------------------------
# Main
# --------------------------------------------------------------------------
def main(argv=None) -> int:
    here = os.path.dirname(os.path.abspath(__file__))
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--docs", default=os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(here))), "src/web/site"),
                    help="src/web/site/ root that contains data/ (default: <repo>/docs)")
    ap.add_argument("--out", default=None,
                    help="output dir (default: <docs>/data/thumbs)")
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--limit", type=int, default=0, help="process only the first N images")
    ap.add_argument("--force", action="store_true", help="re-encode even if outputs exist")
    ap.add_argument("--report-only", action="store_true", help="inventory only, write nothing")
    ap.add_argument("--verify", type=int, default=0, metavar="N",
                    help="after the build, HTTP-check N random thumbnails")
    ap.add_argument("--base-url", default="http://127.0.0.1")
    args = ap.parse_args(argv)

    docs = os.path.abspath(args.docs)
    out_dir = os.path.abspath(args.out or os.path.join(docs, "data", "thumbs"))
    if args.limit and not args.out:
        sys.stderr.write("--limit refuses to write the live manifest; pass an explicit --out\n")
        return 2
    if not os.path.isdir(os.path.join(docs, "data")):
        sys.stderr.write("no data/site under %s\n" % docs)
        return 2

    plan = build_plan(docs)
    ext = detect_format(out_dir)
    stats = plan["stats"]

    prefix_existing = collections.Counter()
    prefix_missing = collections.Counter()
    for p in plan["existing"]:
        prefix_existing[os.path.dirname(p)] += 1
    for p in plan["missing"]:
        prefix_missing[os.path.dirname(p)] += 1

    print("pages=%d page_photo_rows=%d page_urls=%d gallery_rows=%d gallery_urls=%d"
          % (stats["pages"], stats["page_rows"], stats["page_urls"],
             stats["gallery_rows"], stats["gallery_urls"]))
    print("unique local urls=%d  unique source files=%d  external refs=%d"
          % (len(plan["urls"]), len(plan["existing"]) + len(plan["missing"]),
             sum(plan["external"].values())))
    print("--- files by prefix (present / missing) ---")
    for d in sorted(set(prefix_existing) | set(prefix_missing)):
        print("  %6d / %-4d  %s" % (prefix_existing[d], prefix_missing[d], d))
    if plan["external"]:
        print("--- external (not downloaded) ---")
        for host, n in plan["external"].most_common():
            print("  %6d  %s" % (n, host))
    if plan["unmapped"]:
        print("--- unmapped local urls: %d ---" % len(plan["unmapped"]))

    if args.report_only:
        return 0

    os.makedirs(out_dir, exist_ok=True)
    os.chmod(out_dir, 0o755)

    todo = plan["existing"][: args.limit] if args.limit else plan["existing"]
    print("rendering %d image(s) -> %s (%s, sizes=%s, workers=%d)"
          % (len(todo), out_dir, ext, ",".join(str(s) for s in SIZES), args.workers))

    results = []
    done = 0
    failures = []
    with ThreadPoolExecutor(max_workers=max(1, args.workers)) as pool:
        futures = {
            pool.submit(render_one, docs, out_dir,
                        p, plan["names"][p], ext, args.force): p
            for p in todo
        }
        for fut in as_completed(futures):
            res = fut.result()
            results.append(res)
            done += 1
            if res["error"]:
                failures.append(res)
            if done % 100 == 0:
                with _print_lock:
                    print("  ... %d/%d" % (done, len(todo)))
                    sys.stdout.flush()

    results.sort(key=lambda r: r["path"])
    new_320 = sum(1 for r in results if 320 in r["generated"])
    new_640 = sum(1 for r in results if 640 in r["generated"])
    skipped_320 = sum(1 for r in results if 320 in r["skipped"])
    skipped_640 = sum(1 for r in results if 640 in r["skipped"])
    present_320 = sum(1 for r in results if r["bytes_out"].get(320, 0) > 0)
    present_640 = sum(1 for r in results if r["bytes_out"].get(640, 0) > 0)

    mapping = {}
    bytes_before = 0
    bytes_after_320 = 0
    bytes_after_640 = 0
    for res in results:
        if res["error"]:
            continue
        name = res["name"]
        entry = {
            "thumb320": "/data/thumbs/%s_320.%s" % (name, ext),
            "thumb640": "/data/thumbs/%s_640.%s" % (name, ext),
            "w": res["src_w"], "h": res["src_h"],
            "tw320": min(SIZES[0], res["src_w"] or SIZES[0]),
            "bytes": res["bytes"],
            "bytes320": res["bytes_out"].get(320, 0),
            "bytes640": res["bytes_out"].get(640, 0),
        }
        mapping["/" + res["path"]] = entry
        bytes_before += res["bytes"]
        bytes_after_320 += entry["bytes320"]
        bytes_after_640 += entry["bytes640"]

    manifest = {
        "generated_at": _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "thumb_url_prefix": "/data/thumbs",
        "source_files": len(mapping),
        "unique_local_urls": len(plan["urls"]),
        "source_rows": stats["page_rows"] + stats["gallery_rows"],
        "generated": present_320 + present_640,
        "generated_320": present_320,
        "generated_640": present_640,
        "generated_now_320": new_320,
        "generated_now_640": new_640,
        "skipped_320": skipped_320,
        "skipped_640": skipped_640,
        "missing": len(plan["missing"]),
        "missing_files": plan["missing"],
        "errors": [{"path": f["path"], "error": f["error"]} for f in failures],
        "format": ext,
        "quality": WEBP_QUALITY if ext == "webp" else JPEG_QUALITY,
        "sizes": list(SIZES),
        "by_prefix": {
            d: {"present": prefix_existing[d], "missing": prefix_missing[d]}
            for d in sorted(set(prefix_existing) | set(prefix_missing))
        },
        "external_refs": dict(plan["external"]),
        "bytes_before": bytes_before,
        "bytes_after_320": bytes_after_320,
        "bytes_after_640": bytes_after_640,
        "reduction_320": round(bytes_before / bytes_after_320, 2) if bytes_after_320 else None,
        "naming_rule": (
            "/data/<dir>/<basename.ext> -> /data/thumbs/<sanitised-stem>_320.<ext> ; "
            "chars outside [A-Za-z0-9._-] become '_'"
        ),
        "fallback_rule": (
            "if <stem>_320.<ext> is 404, try <stem>_<original-ext>_320.<ext> "
            "(only used when two originals share a stem, e.g. .jpg and .png)"
        ),
        "naming_collisions": plan["collisions"],
        "fallback_paths": sorted("/" + p for grp in plan["collisions"].values() for p in grp),
        "mapping": mapping,
    }

    manifest_path = os.path.join(out_dir, "manifest.json")
    tmp = manifest_path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(manifest, fh, ensure_ascii=False, separators=(",", ":"))
    os.chmod(tmp, 0o644)
    os.replace(tmp, manifest_path)

    total_out = len([f for f in os.listdir(out_dir) if f.endswith("." + ext)])
    print("\nsource files         : %d (present) / %d missing" % (len(mapping), len(plan["missing"])))
    print("thumbnails on disk   : %d (320:%d 640:%d)" % (total_out, present_320, present_640))
    print("newly generated      : 320=%d 640=%d ; skipped existing: 320=%d 640=%d"
          % (new_320, new_640, skipped_320, skipped_640))
    print("errors               : %d" % len(failures))
    for f in failures[:10]:
        print("  ! %s -> %s" % (f["path"], f["error"]))
    if plan["collisions"]:
        print("naming collisions    : %d stem(s) need <stem>_<ext>_<size>.<ext>; plain name 404s"
              % len(plan["collisions"]))
        for stem, grp in sorted(plan["collisions"].items()):
            print("  %s <- %s" % (stem, ", ".join(os.path.basename(x) for x in grp)))
    print("url contract         : /data/<dir>/<name>.<ext> -> /data/thumbs/<name>_320.%s" % ext)
    if bytes_before:
        print("bytes before         : %d (%.1f MB)" % (bytes_before, bytes_before / 1048576.0))
        print("bytes after 320      : %d (%.1f MB)  reduction x%.1f"
              % (bytes_after_320, bytes_after_320 / 1048576.0,
                 bytes_before / max(1, bytes_after_320)))
        print("bytes after 640      : %d (%.1f MB)  reduction x%.1f"
              % (bytes_after_640, bytes_after_640 / 1048576.0,
                 bytes_before / max(1, bytes_after_640)))
    print("manifest             : %s" % manifest_path)

    rc = 0
    if args.verify:
        rc = verify(args.base_url, manifest, args.verify)
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
