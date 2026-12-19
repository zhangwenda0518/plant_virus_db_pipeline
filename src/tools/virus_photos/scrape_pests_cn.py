# -*- coding: utf-8 -*-
"""Harvest virus-disease photos from PESTS.cn (药用植物病虫害数据库).

Source: https://www.pests.cn/index/tu?pic_name=病毒  (433 photos, 34 diseases)
License: CC-BY-NC (site policy: non-commercial use only, watermark/logo must be
kept intact, attribution to PESTS.cn and the photographer required).  We keep
the watermarked 800 px display image (…!wm) and record the license per record.

What it downloads
-----------------
* list pages            /index/tu?pic_name=<query>&page=N      (20 per page)
* photo detail          /index/t/<id>        host CN/Latin, disease, dates,
                                             parts, symptoms, description,
                                             image type, license, pathogen text
* photo group           POST /index/getpicinfo {t:get_group,pid}   sibling ids
* images                https://img.pests.cn/pic/<..>/<id>.heic!wm   800x1067 jpeg

Outputs
-------
    data/site/pests_images/<id>.jpeg            watermarked display image
    data/site/pests_photos.jsonl                one JSON record per photo
    data/site/pests_photos.tsv                  flat summary

Usage
-----
    python scrape_pests_cn.py --pages 2 --limit 5      # smoke test
    python scrape_pests_cn.py                          # full run (resumable)
    python scrape_pests_cn.py --no-images              # metadata only
"""
from __future__ import annotations

import argparse
import json
import os
import random
import re
import time
import urllib.parse
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
OUT_DIR = os.path.join(ROOT, "data", "site")
IMG_DIR = os.path.join(OUT_DIR, "pests_images")
JSONL = os.path.join(OUT_DIR, "pests_photos.jsonl")
TSV = os.path.join(OUT_DIR, "pests_photos.tsv")

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120 Safari/537.36"
HDR = {"User-Agent": UA, "Referer": "https://www.pests.cn/"}
BASE = "https://www.pests.cn"
QUERY = "病毒"


def fetch(url: str, data: bytes = None, referer: str = None, tries: int = 3,
          block_wait: int = 0) -> bytes:
    """HTTP GET/POST.  When the site firewalls our IP (TCP timeout, ping still
    fine) and block_wait > 0, sleep and retry instead of crashing."""
    h = dict(HDR)
    if referer:
        h["Referer"] = referer
        h["X-Requested-With"] = "XMLHttpRequest"
    waited = 0
    while True:
        last = None
        for i in range(tries):
            try:
                req = urllib.request.Request(url, data=data, headers=h)
                return urllib.request.urlopen(req, timeout=30).read()
            except Exception as e:  # noqa: BLE001
                last = e
                time.sleep(3 * (i + 1))
        if block_wait and waited < block_wait:
            print(f"blocked ({str(last)[:60]}), sleeping 300s ...", flush=True)
            time.sleep(300)
            waited += 300
            continue
        raise last


def list_page(page: int):
    url = f"{BASE}/index/tu?pic_name={urllib.parse.quote(QUERY)}&page={page}"
    html = fetch(url, block_wait=7200).decode("utf-8", "replace")
    items = re.findall(r'<li class="item">.*?</li>', html, re.S)
    rows = []
    for it in items:
        m = re.search(r"/index/t/(\d+)", it)
        if not m:
            continue
        host = re.search(r"host_plant_name=([^\"]+)", it)
        dis = re.search(r"pic_name=([^\"]+)", it)
        author = re.search(r"up_photographer=([^\"]+)", it)
        loc = re.search(r"</a>\s*@([^<]*)", it)
        thumb = re.search(r'data-original="([^"]+)"', it)
        thumb_url = thumb.group(1) if thumb else ""
        rows.append({
            "id": m.group(1),
            "host_cn": urllib.parse.unquote(host.group(1)) if host else "",
            "disease": urllib.parse.unquote(dis.group(1)) if dis else "",
            "photographer": urllib.parse.unquote(author.group(1)) if author else "",
            "location": (loc.group(1) or "").strip() if loc else "",
            "thumb_url": thumb_url,
            "image_url": thumb_url.replace("!mimg", "!wm") if thumb_url else "",
        })
    return rows, len(rows)


def group_ids(pid: str):
    data = urllib.parse.urlencode({"t": "get_group", "pid": pid, "r": random.random()}).encode()
    try:
        raw = fetch(f"{BASE}/index/getpicinfo", data=data, referer=f"{BASE}/index/t/{pid}", block_wait=7200)
        arr = json.loads(raw.decode("utf-8", "replace"))
        return [x for x in arr if x.get("id")]
    except Exception:  # noqa: BLE001
        return []


def parse_detail(pid: str) -> dict:
    html = fetch(f"{BASE}/index/t/{pid}", block_wait=7200).decode("utf-8", "replace")
    m = re.search(r"<title>(.*?)</title>", html, re.S)
    title = re.sub(r"\s+", " ", m.group(1)).strip() if m else ""
    body = re.sub(r"<script.*?</script>", "", html, flags=re.S)
    body = re.sub(r"<style.*?</style>", "", body, flags=re.S)
    lines = [x.strip() for x in re.sub(r"<[^>]+>", "\n", body).split("\n") if x.strip()]

    out = {"id": pid, "title": title}
    hc = re.search(r"病害/([^<\s]+)", title)
    if hc:
        out["host_cn"] = hc.group(1)
    for line in lines:
        if re.match(r"^[A-Z][a-z]+\s+[a-z][a-z-]+", line) and len(line) < 80:
            out["host_latin"] = line
            break
    labels = ("拍摄时间", "上传时间", "像素", "大小", "为害部位", "为害症状",
              "是否可信", "图片描述", "图片标签", "图片类型", "版权信息", "信息完整性")
    for lab in labels:
        for i, line in enumerate(lines):
            if line.startswith(lab + "：") or line.startswith(lab + ":"):
                val = line[len(lab) + 1:].lstrip("：: ").strip()
                if not val and i + 1 < len(lines):
                    val = lines[i + 1]
                out[lab] = val
                break
    for i, line in enumerate(lines):
        if line.startswith("PESTS id"):
            for back in range(1, 4):
                if i - back >= 0 and lines[i - back] not in ("同组照片", "集群编号：", "全选"):
                    out.setdefault("photographer_detail", lines[i - back])
                    break
            if i + 1 < len(lines):
                out["affiliation"] = lines[i + 1]
            break
    for key, lab in (("pathogen", "形态描述"), ("damage", "为害特点")):
        for i, line in enumerate(lines):
            if line.startswith(lab):
                out[key] = " ".join(lines[i + 1:i + 6])[:600]
                break
    return out


def image_paths(pid: str):
    """Original (unwatermarked, 403 without auth) and watermarked display URL."""
    g = group_ids(pid)
    if g:
        for item in g:
            if str(item.get("id")) == str(pid):
                return item
        return g[0]
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--pages", type=int, default=0, help="max list pages (0 = all)")
    ap.add_argument("--limit", type=int, default=0, help="max photos (0 = all)")
    ap.add_argument("--no-images", action="store_true")
    ap.add_argument("--delay", type=float, default=3.0)
    ap.add_argument("--wait", type=int, default=0, help="minutes to wait for the site to come back")
    args = ap.parse_args()

    if args.wait:
        deadline = time.time() + args.wait * 60
        while time.time() < deadline:
            try:
                fetch(f"{BASE}/index/t/31727", tries=1)
                break
            except Exception:  # noqa: BLE001
                print("site unreachable, waiting 60s ...", flush=True)
                time.sleep(60)

    os.makedirs(IMG_DIR, exist_ok=True)
    done = set()
    if os.path.exists(JSONL):
        with open(JSONL, encoding="utf-8") as f:
            for line in f:
                try:
                    done.add(json.loads(line)["id"])
                except Exception:  # noqa: BLE001
                    continue
    print(f"resume: {len(done)} photos already recorded")

    # ---- list pages (ordered) ----
    entries, page = [], 1
    while True:
        rows, n = list_page(page)
        entries.extend(rows)
        print(f"list page {page}: {n} items (total {len(entries)})")
        if n < 20 or (args.pages and page >= args.pages):
            break
        page += 1
        time.sleep(args.delay)

    # de-duplicate by photo id, keep list order
    seen, ordered = set(), []
    for e in entries:
        if e["id"] in seen:
            continue
        seen.add(e["id"])
        ordered.append(e)
    if args.limit:
        ordered = ordered[:args.limit]

    # ---- photos ----
    out = open(JSONL, "a", encoding="utf-8")
    n_new = n_img = 0
    for i, e in enumerate(ordered, 1):
        pid = e["id"]
        if pid in done:
            continue
        rec = dict(e)
        try:
            rec.update(parse_detail(pid))
        except Exception as ex:  # noqa: BLE001
            rec["detail_error"] = str(ex)[:120]
        # image urls come from the list page (same path as the group payload)
        gp = None
        if not rec.get("image_url"):
            gp = image_paths(pid)
        if gp:
            rec["image_path"] = gp.get("file_path", "")
            rec["image_watermark_path"] = gp.get("file_path_watermark", "")
            rec["image_url"] = rec["image_url"] or ((gp.get("file_path_watermark") or "") + "!wm")
        if rec.get("image_url"):
            if not args.no_images:
                url = rec["image_url"]
                path = os.path.join(IMG_DIR, f"{pid}.jpeg")
                if not os.path.exists(path) or os.path.getsize(path) < 5000:
                    try:
                        blob = fetch(url, referer=f"{BASE}/index/t/{pid}", block_wait=600)
                        with open(path + ".tmp", "wb") as f:
                            f.write(blob)
                        os.replace(path + ".tmp", path)
                        rec["image_bytes"] = len(blob)
                        n_img += 1
                    except Exception as ex:  # noqa: BLE001
                        rec["image_error"] = str(ex)[:120]
        rec["license"] = rec.get("版权信息", "")
        rec["source"] = "PESTS.cn"
        out.write(json.dumps(rec, ensure_ascii=False) + "\n")
        out.flush()
        done.add(pid)
        n_new += 1
        if i % 20 == 0:
            print(f"  {i}/{len(ordered)} photos | new {n_new} | images {n_img}")
        time.sleep(args.delay)
    out.close()
    print(f"done: {n_new} new records, {n_img} images -> {IMG_DIR}")

    # ---- flat TSV rewrite ----
    rows = []
    with open(JSONL, encoding="utf-8") as f:
        for line in f:
            try:
                rows.append(json.loads(line))
            except Exception:  # noqa: BLE001
                continue
    cols = ["id", "host_cn", "host_latin", "disease", "photographer", "photographer_detail",
            "affiliation", "location", "拍摄时间", "像素", "为害部位", "为害症状",
            "图片描述", "图片标签", "图片类型", "版权信息", "pathogen", "damage",
            "image_watermark_path", "image_bytes"]
    with open(TSV, "w", encoding="utf-8", newline="") as f:
        f.write("\t".join(cols) + "\n")
        for r in rows:
            f.write("\t".join(str(r.get(c, "")).replace("\t", " ").replace("\n", " ") for c in cols) + "\n")
    print(f"tsv: {TSV} ({len(rows)} rows)")


if __name__ == "__main__":
    main()
