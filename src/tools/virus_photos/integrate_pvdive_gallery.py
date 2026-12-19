#!/usr/bin/env python3
"""Download the PVDive gallery-explorer photos and merge them into the
unified symptom-photo gallery.

Source: https://pvdive.dsmz.de/gallery-explorer
API:    GET https://pvdive.dsmz.de/api/gallery  (frontend bearer token)
Images: https://pvdive.dsmz.de/img/gallery/<path>  (CC BY 4.0)

Outputs
-------
* data/site/pvdive_images/         full-size originals
* data/site/pvdive_thumbs/         grid thumbnails (max 640 px)
* data/site/unified_gallery.json   PVDive entries appended (source=PVDive)
* data/site/photos_virus_meta.json "PVDive" source counts added
* data/site/home_showcase.json     total_photos refreshed
* data/site/platform_stats.json / site_stats.json  symptom_photos refreshed
* out/pvdive_review/               contact sheets + TSV for manual review

Usage
-----
    python src/tools/virus_photos/integrate_pvdive_gallery.py --download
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
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote

import requests
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1].parent.parent
DOCS = ROOT / "src/web/site"
DATA = DOCS / "data"
GALLERY = DATA / "unified_gallery.json"
META = DATA / "photos_virus_meta.json"
SHOWCASE = DATA / "home_showcase.json"
FULL_DIR = DATA / "pvdive_images"
THUMB_DIR = DATA / "pvdive_thumbs"
REVIEW = ROOT / "out" / "pvdive_review"
RAW = ROOT / "src/tools/virus_photos" / "pvdive_gallery_raw.json"

API = "https://pvdive.dsmz.de/api/gallery"
VIRUS_API = "https://pvdive.dsmz.de/api/viruses"
IMAGE_BASE = "https://pvdive.dsmz.de/img/gallery/"
TOKEN = os.environ.get("PVDIVE_TOKEN", "aJsymZdcpaaQLPk2EaM9kPVM4UCoVk")
HEADERS = {"Authorization": f"Bearer {TOKEN}", "User-Agent": "Mozilla/5.0 pvdb-import"}
THUMB_SIDE = 640
WORKERS = 8

# re-use the B&W metrics from the grayscale filter (review only, never deletes)
sys.path.insert(0, str(ROOT / "src/tools/virus_photos"))
from filter_grayscale_gallery import classify_pil  # noqa: E402


def norm(value: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (value or "").lower())


def load_aliases() -> dict[str, str]:
    doc = json.loads((DATA / "virus_aliases.json").read_text(encoding="utf-8"))
    return {norm(c): c for c in doc.get("canon") or []}


def fetch_gallery() -> list[dict]:
    if RAW.exists() and os.environ.get("PVDIVE_OFFLINE") == "1":
        return json.loads(RAW.read_text(encoding="utf-8"))["gallery"]
    try:
        r = requests.get(API, headers=HEADERS, timeout=60)
        r.raise_for_status()
        doc = r.json()
        RAW.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
        return doc["gallery"]
    except Exception as exc:
        if RAW.exists():
            print(f"[warn] API failed ({exc}); using cached {RAW}")
            return json.loads(RAW.read_text(encoding="utf-8"))["gallery"]
        raise


def fetch_virus_names() -> dict[str, str]:
    """ICTV scientific name -> PVDive display (common) name."""
    cache = ROOT / "src/tools/virus_photos" / "pvdive_viruses_raw.json"
    if cache.exists() and os.environ.get("PVDIVE_OFFLINE") == "1":
        doc = json.loads(cache.read_text(encoding="utf-8"))
    else:
        try:
            r = requests.get(VIRUS_API, headers=HEADERS, timeout=(30, 180))
            r.raise_for_status()
            doc = r.json()
            cache.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
        except Exception as exc:
            if cache.exists():
                print(f"[warn] virus API failed ({exc}); using cache")
                doc = json.loads(cache.read_text(encoding="utf-8"))
            else:
                return {}
    rows = doc.get("viruses") if isinstance(doc, dict) else doc
    out = {}
    for row in rows or []:
        sci = row.get("scientificName")
        common = row.get("virusName")
        if sci:
            out[sci] = common or sci
    return out


def image_name(pvno: str, url: str, ext: str) -> str:
    digest = hashlib.sha1(url.encode("utf-8")).hexdigest()[:10]
    return f"pvdive_{pvno.lower().replace('-', '')}_{digest}{ext}"


def download_one(url: str, dest: Path) -> tuple[Path, str]:
    if dest.exists() and dest.stat().st_size > 1000:
        return dest, "cached"
    last = ""
    for attempt in range(3):
        try:
            r = requests.get(url, headers={"User-Agent": "Mozilla/5.0 pvdb-import"},
                             timeout=90)
            if r.status_code == 200 and len(r.content) > 1000:
                dest.write_bytes(r.content)
                return dest, "ok"
            last = f"HTTP {r.status_code}"
        except Exception as exc:
            last = str(exc)[:160]
        time.sleep(1 + attempt)
    return dest, f"error: {last}"


def make_thumb(src: Path, dst: Path) -> bool:
    if dst.exists() and dst.stat().st_size > 500:
        return True
    try:
        with Image.open(src) as img:
            img = img.convert("RGB")
            img.thumbnail((THUMB_SIDE, THUMB_SIDE))
            dst.parent.mkdir(parents=True, exist_ok=True)
            img.save(dst, "JPEG", quality=85, optimize=True)
        return True
    except Exception as exc:
        print(f"[warn] thumb failed {src.name}: {exc}")
        return False


def build_records(gallery: list[dict], aliases: dict[str, str],
                  common: dict[str, str], downloaded: dict[str, Path]) -> list[dict]:
    records = []
    for item in gallery:
        pvno = item.get("pvno") or ""
        names = [n for n in (item.get("virusName") or []) if n]
        if not names:
            continue
        primary = names[0]
        display = common.get(primary) or primary
        canon = aliases.get(norm(primary), primary)
        common_list = [common.get(n) or n for n in names]
        canon_list = [aliases.get(norm(n), n) for n in names]
        host = item.get("host") or {}
        host_name = host.get("name") or ""
        host_type = host.get("hostType") or ""
        img_url = IMAGE_BASE + quote(item.get("hostImage", {}).get("url") or "")
        src_path = downloaded.get(pvno + "|" + img_url)
        if not src_path or not src_path.exists():
            continue
        stem = src_path.stem
        thumb = THUMB_DIR / (stem + ".jpg")
        extra = common_list[1:]
        caption = (f"{'Experimental' if host_type == 'experimental' else 'Natural'} "
                   f"host: {host_name} (PVDive {pvno})")
        if extra:
            caption += " — mixed infection with " + ", ".join(extra)
        records.append({
            "code": pvno,
            "virus": display,
            "virus_latin": primary,
            "virus_ictv": primary,
            "virus_raw": "; ".join(names),
            "virus_canon": canon,
            "virus_list": names,
            "virus_common_list": common_list,
            "virus_canon_list": canon_list,
            "strain": "",
            "photo_id": item.get("hostImage", {}).get("url") or "",
            "thumb": f"data/pvdive_thumbs/{stem}.jpg",
            "full": f"data/pvdive_images/{src_path.name}",
            "caption": caption,
            "photographer": "PVDive / DSMZ",
            "credit": "PVDive (DSMZ), CC BY 4.0",
            "license": "CC BY 4.0",
            "citation": f"PVDive {pvno}, DSMZ. https://pvdive.dsmz.de/isolates/"
                        f"{item.get('isolateLink') or pvno.lower()}",
            "hosts": [host_name] if host_name else [],
            "hosts_latin": [host_name] if host_name else [],
            "hosts_cn": [],
            "host_type": host_type,
            "symptoms": [],
            "symptoms_std": [],
            "parts": [],
            "parts_std": [],
            "page": f"https://pvdive.dsmz.de/isolates/"
                    f"{item.get('isolateLink') or pvno.lower()}",
            "source": "PVDive",
            "mixed_infection": bool(item.get("mixedInfection")),
            "main_photo": bool(item.get("hostImage", {}).get("mainPhoto")),
        })
    return records


def update_meta(records: list[dict], total: int) -> None:
    if not META.exists():
        return
    doc = json.loads(META.read_text(encoding="utf-8"))
    species = doc.setdefault("species", {})
    counts: dict[str, int] = {}
    info: dict[str, dict] = {}
    for rec in records:
        names = rec.get("virus_list") or [rec["virus_latin"]]
        commons = rec.get("virus_common_list") or [rec["virus"]]
        for name, common_name in zip(names, commons):
            counts[name] = counts.get(name, 0) + 1
            info.setdefault(name, {"virus": common_name})
    for key, n in counts.items():
        node = species.setdefault(key, {"ictv": key, "common": info[key]["virus"],
                                        "taxids": [], "ncbi_names": [],
                                        "n": 0, "strains": {}, "sources": {}})
        sources = node.setdefault("sources", {})
        old = int(sources.get("PVDive") or 0)
        node["n"] = int(node.get("n") or 0) + (n - old)
        sources["PVDive"] = n
        if not node.get("common"):
            node["common"] = info[key]["virus"]
    doc["generated"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    META.write_text(json.dumps(doc, ensure_ascii=False, separators=(",", ":")),
                    encoding="utf-8")
    print(f"[meta] {META.name}: {len(counts)} PVDive species, "
          f"{sum(counts.values())} photo-virus links")


def update_stats(total: int) -> None:
    for name in ("platform_stats.json", "site_stats.json"):
        path = DATA / name
        if not path.exists():
            continue
        doc = json.loads(path.read_text(encoding="utf-8"))
        if "stats" in doc:
            doc["stats"]["symptom_photos"] = total
        else:
            doc["symptom_photos"] = total
        doc["generated"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
        path.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
        print(f"[stats] {name} symptom_photos={total}")


def update_showcase(total: int) -> None:
    if not SHOWCASE.exists():
        return
    doc = json.loads(SHOWCASE.read_text(encoding="utf-8"))
    doc["total_photos"] = total
    SHOWCASE.write_text(json.dumps(doc, ensure_ascii=False, indent=1),
                        encoding="utf-8")
    print(f"[showcase] total_photos={total}")


def contact_sheets(records: list[dict], per_sheet: int = 20) -> None:
    REVIEW.mkdir(parents=True, exist_ok=True)
    cols, cw, ch = 5, 300, 250
    rows = per_sheet // cols
    for page in range((len(records) + per_sheet - 1) // per_sheet):
        batch = records[page * per_sheet:(page + 1) * per_sheet]
        canvas = Image.new("RGB", (cols * cw, rows * ch), "white")
        draw = ImageDraw.Draw(canvas)
        for i, rec in enumerate(batch):
            x, y = (i % cols) * cw, (i // cols) * ch
            src = DOCS / rec["thumb"]
            try:
                with Image.open(src) as img:
                    img = img.convert("RGB")
                    img.thumbnail((cw - 10, ch - 46))
                    canvas.paste(img, (x + 5, y + 5))
            except Exception:
                draw.text((x + 5, y + 5), "ERR", fill="red")
            idx = page * per_sheet + i + 1
            n_viruses = len(rec.get("virus_list") or [])
            tag = f" [multi:{n_viruses}]" if n_viruses > 1 else ""
            draw.text((x + 5, y + ch - 40), f"#{idx} {rec['code']}{tag}", fill="black")
            draw.text((x + 5, y + ch - 27),
                      rec["virus"][:38], fill="black")
            host = (rec.get("hosts") or [""])[0]
            draw.text((x + 5, y + ch - 14),
                      f"{host[:34]} [{rec.get('host_type','')[:4]}]", fill="#444")
            draw.rectangle([x, y, x + cw - 1, y + ch - 1], outline="#ccc")
        out = REVIEW / f"contact_sheet_{page + 1}.jpg"
        canvas.save(out, quality=88)
        print(f"[review] {out}")


def review_tsv(records: list[dict]) -> None:
    REVIEW.mkdir(parents=True, exist_ok=True)
    path = REVIEW / "pvdive_photos.tsv"
    lines = ["idx\tpvno\tvirus_common\tvirus_ictv\tall_viruses_common\t"
             "all_viruses_ictv\thost\thost_type\tfile\tneutral_ratio\t"
             "colorfulness\tlikely_bw"]
    for i, rec in enumerate(records, 1):
        img = DOCS / rec["thumb"]
        try:
            with Image.open(img) as im:
                im.load()
                m = classify_pil(im)
            ratio = m["ratio"]
            cf = m["colorfulness"]
            bw = "yes" if m["grayscale"] else ""
        except Exception:
            ratio = cf = ""
            bw = "?"
        lines.append("\t".join([
            str(i), rec["code"], rec["virus"], rec["virus_latin"],
            "; ".join(rec.get("virus_common_list") or []),
            "; ".join(rec.get("virus_list") or []),
            (rec.get("hosts") or [""])[0], rec.get("host_type", ""),
            rec["thumb"], str(ratio), str(cf), bw,
        ]))
    path.write_bytes(("\n".join(lines) + "\n").encode("utf-8"))
    print(f"[review] {path}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--download", action="store_true",
                    help="download images (otherwise reuse local files)")
    args = ap.parse_args()

    gallery = fetch_gallery()
    print(f"[api] gallery entries: {len(gallery)}")

    FULL_DIR.mkdir(parents=True, exist_ok=True)
    THUMB_DIR.mkdir(parents=True, exist_ok=True)

    jobs = []
    for item in gallery:
        pvno = item.get("pvno") or ""
        url = IMAGE_BASE + quote(item.get("hostImage", {}).get("url") or "")
        ext = os.path.splitext(item.get("hostImage", {}).get("url") or "")[1] or ".jpg"
        ext = ext.lower() if ext.lower() in (".jpg", ".jpeg", ".png", ".webp") else ".jpg"
        jobs.append((pvno, url, FULL_DIR / image_name(pvno, url, ext)))

    downloaded: dict[str, Path] = {}
    if args.download:
        with ThreadPoolExecutor(max_workers=WORKERS) as pool:
            futs = {pool.submit(download_one, url, dest): (pvno, url, dest)
                    for pvno, url, dest in jobs}
            done = 0
            for fut in as_completed(futs):
                pvno, url, dest = futs[fut]
                path, state = fut.result()
                downloaded[pvno + "|" + url] = path
                done += 1
                if state.startswith("error"):
                    print(f"[warn] {pvno}: {state}")
                if done % 25 == 0 or done == len(jobs):
                    print(f"[dl] {done}/{len(jobs)}")
    else:
        for pvno, url, dest in jobs:
            if dest.exists():
                downloaded[pvno + "|" + url] = dest
        print(f"[dl] reused {len(downloaded)}/{len(jobs)} local files")

    thumbs_ok = 0
    for path in downloaded.values():
        if make_thumb(path, THUMB_DIR / (path.stem + ".jpg")):
            thumbs_ok += 1
    print(f"[thumb] {thumbs_ok}/{len(downloaded)}")

    aliases = load_aliases()
    common = fetch_virus_names()
    print(f"[api] virus name map: {len(common)}")
    records = build_records(gallery, aliases, common, downloaded)
    print(f"[build] records: {len(records)}")

    sidecar = DATA / "pvdive_gallery.json"
    sidecar.write_text(json.dumps(records, ensure_ascii=False, separators=(",", ":")),
                       encoding="utf-8")
    print(f"[sidecar] {sidecar}")

    # backup and merge
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    backup_dir = ROOT / ".backups" / f"{stamp}_pvdive_gallery"
    backup_dir.mkdir(parents=True, exist_ok=True)
    shutil.copy2(GALLERY, backup_dir / GALLERY.name)
    current = json.loads(GALLERY.read_text(encoding="utf-8"))
    kept = [r for r in current if r.get("source") != "PVDive"]
    merged = kept + records
    tmp = GALLERY.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(merged, ensure_ascii=False, separators=(",", ":")),
                   encoding="utf-8")
    os.replace(tmp, GALLERY)
    print(f"[merge] {len(current)} -> {len(merged)} "
          f"(PVDive {len(records)})")
    print(f"[backup] {backup_dir}")

    update_meta(records, len(merged))
    update_stats(len(merged))
    update_showcase(len(merged))
    contact_sheets(records)
    review_tsv(records)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
