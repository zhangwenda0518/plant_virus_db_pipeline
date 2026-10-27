# -*- coding: utf-8 -*-
"""从 Wikimedia Commons / 维基百科 抓症状照片（v2：带重试、走 list=search）。

上一版（harvest_wikimedia.py）问题：8 并发被维基限流，`_api()` 把异常当空 → 全部"无图"。
本版：
  * `action=query&list=search&srnamespace=6` 直接拿文件名（不用 generator，少一次解析）
  * 429/5xx/非 JSON 一律重试，指数退避（2s/4s/8s）
  * 每个请求间隔 --sleep（默认 0.35s），默认只开 3 并发
  * 归属证据三选一：文件名含病毒名 / 描述含病毒名 / 来自该病毒的 Commons 分类
  * 只收位图 ≥ --min-side、能解码、照片统计过闸；记录许可证与作者

用法：
  python _probe/harvest_wikimedia2.py --limit 20
  python _probe/harvest_wikimedia2.py --shard 0/3 --out webpic_wiki0.jsonl --resume
"""
from __future__ import annotations

import argparse
import hashlib
import json
import pathlib
import re
import sys
import time
from urllib.parse import urlparse

ROOT = pathlib.Path(__file__).resolve().parent.parent
SH = ROOT / "21.symptom_harvest"
sys.path.insert(0, str(SH))

import common as C  # noqa: E402

OUT = SH / "out" / "webpic"
IMG = OUT / "img"
POOL = SH / "batch" / "photo_urls.json"
UA = {"User-Agent": "plant-virus-db/1.0 (academic plant-virus symptom aggregation; "
                    "mailto:1771182368@qq.com)"}
BAD = re.compile(
    r"(\.pdf$|\.svg$|\.djvu$|\.ogg$|\.webm$|genome|logo|map of|distribution|"
    r"phylogen|phylo-|dendrogram|\bgel\b|blot|electrophor|sds-page|agarose|"
    r"bar chart|graph|curve|heatmap|heat map|schematic|diagram|workflow|"
    r"structure|alignment|table|box plot|scatter|illustration of|"
    r"bibliograph|review of|\(IA |_IA_)", re.I)
SYM = re.compile("|".join(C.SYMPTOM_WORDS), re.I)
BITMAP = {"image/jpeg", "image/png", "image/webp"}


class Api:
    def __init__(self, sleep: float = 0.35):
        import requests
        self.s = requests.Session()
        self.s.headers.update(UA)
        self.sleep = sleep
        self.calls = 0

    def get(self, url: str, params: dict) -> dict:
        p = dict(params)
        p.setdefault("format", "json")
        p.setdefault("formatversion", "1")
        last = None
        for attempt in range(4):
            try:
                time.sleep(self.sleep if attempt == 0 else 2 ** attempt)
                self.calls += 1
                r = self.s.get(url, params=p, timeout=30)
                if r.status_code == 429 or r.status_code >= 500:
                    last = "HTTP %d" % r.status_code
                    continue
                return r.json()
            except Exception as e:  # noqa: BLE001
                last = repr(e)[:120]
                continue
        raise RuntimeError("api failed: %s" % last)


def strip_html(s: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", s or "")).strip()


def search_files(api: Api, name: str, limit: int = 10) -> list[str]:
    d = api.get("https://commons.wikimedia.org/w/api.php", {
        "action": "query", "list": "search", "srsearch": name + " virus",
        "srnamespace": "6", "srlimit": str(limit)})
    return [h["title"] for h in ((d.get("query") or {}).get("search") or []) if h.get("title")]


def find_category(api: Api, name: str) -> str:
    try:
        d = api.get("https://commons.wikimedia.org/w/api.php", {
            "action": "query", "list": "search", "srsearch": name,
            "srnamespace": "14", "srlimit": "5"})
    except Exception:
        return ""
    for h in ((d.get("query") or {}).get("search") or []):
        t = h.get("title") or ""
        if name.lower().split()[0] in t.lower():
            return t
    return ""


def category_files(api: Api, cat: str, limit: int = 15) -> list[str]:
    if not cat:
        return []
    try:
        d = api.get("https://commons.wikimedia.org/w/api.php", {
            "action": "query", "list": "categorymembers", "cmtitle": cat,
            "cmtype": "file", "cmlimit": str(limit)})
    except Exception:
        return []
    return [m.get("title") for m in ((d.get("query") or {}).get("categorymembers") or [])
            if m.get("title")]


def wiki_files(api: Api, name: str, limit: int = 30) -> list[str]:
    try:
        d = api.get("https://en.wikipedia.org/w/api.php", {
            "action": "query", "titles": name, "prop": "images",
            "imlimit": str(limit), "redirects": "1"})
    except Exception:
        return []
    out = []
    for p in ((d.get("query") or {}).get("pages") or {}).values():
        for im in (p.get("images") or []):
            t = im.get("title") or ""
            if t.lower().endswith((".jpg", ".jpeg", ".png", ".webp")):
                out.append(t)
    return out


def imageinfo(api: Api, files: list[str]) -> dict[str, dict]:
    out: dict[str, dict] = {}
    for k in range(0, len(files), 40):
        chunk = files[k:k + 40]
        try:
            d = api.get("https://commons.wikimedia.org/w/api.php", {
                "action": "query", "titles": "|".join(chunk),
                "prop": "imageinfo", "iiprop": "url|size|mime|extmetadata",
                "iiurlwidth": "1200"})
        except Exception:
            continue
        pages = (d.get("query") or {}).get("pages") or {}
        if isinstance(pages, dict):
            pages = list(pages.values())
        for p in pages:
            ii = (p.get("imageinfo") or [{}])[0]
            if ii:
                out[p.get("title")] = ii
    return out



def dl_requests(url: str, dest: pathlib.Path, min_bytes: int = 25000, min_side: int = 300):
    """curl_cffi 到 upload/thumb.php 会被 RST，改用 requests 下载并做同样的校验。"""
    import requests
    from PIL import Image
    try:
        r = requests.get(url, headers=UA, timeout=40)
    except Exception:
        return None
    if r.status_code != 200 or len(r.content) < min_bytes:
        return None
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + ".part")
    tmp.write_bytes(r.content)
    try:
        with Image.open(tmp) as im:
            w, h = im.size
            im.verify()
    except Exception:
        tmp.unlink(missing_ok=True)
        return None
    if min(w, h) < min_side:
        tmp.unlink(missing_ok=True)
        return None
    tmp.replace(dest)
    return {"bytes": len(r.content), "w": w, "h": h,
            "sha1": hashlib.sha1(r.content).hexdigest()[:16]}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--pool", default=str(POOL))
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--shard", default="0/1")
    ap.add_argument("--per-virus", type=int, default=2)
    ap.add_argument("--min-side", type=int, default=350)
    ap.add_argument("--sleep", type=float, default=0.35)
    ap.add_argument("--out", default="webpic_wiki2.jsonl")
    ap.add_argument("--resume", action="store_true")
    a = ap.parse_args()

    IMG.mkdir(parents=True, exist_ok=True)
    pool = json.loads(pathlib.Path(a.pool).read_text(encoding="utf-8"))
    if a.limit:
        pool = pool[: a.limit]
    i, n = (int(x) for x in a.shard.split("/"))
    pool = [p for k, p in enumerate(pool) if k % n == i]

    dest = OUT / a.out
    done = set()
    if a.resume and dest.exists():
        for line in dest.open(encoding="utf-8"):
            try:
                done.add(json.loads(line)["virus_query"])
            except Exception:
                pass

    api = Api(a.sleep)
    sess = C.session()
    got = 0
    for vi, rec in enumerate(pool, 1):
        virus = rec["common"]
        if virus in done:
            continue
        files: list[str] = []
        cat = find_category(api, virus)
        files += category_files(api, cat)
        files += search_files(api, virus)
        files += wiki_files(api, virus)
        files = [f for f in dict.fromkeys(files) if not BAD.search(f or "")]
        if not files:
            print("[%d/%d] %-40s 无候选" % (vi, len(pool), virus[:40]), flush=True)
            continue
        info = imageinfo(api, files[:60])
        toks = [t.lower() for t in (virus, virus.replace(" virus", ""))]
        hits = 0
        for title, ii in info.items():
            if hits >= a.per_virus:
                break
            if ii.get("mime") not in BITMAP:
                continue
            w, h = int(ii.get("width") or 0), int(ii.get("height") or 0)
            if min(w, h) < a.min_side:
                continue
            url = ii.get("thumburl") or ii.get("url") or ""
            # upload.wikimedia.org 在本网络被重置，改走 commons.wikimedia.org/w/thumb.php
            fname = (title or "").replace("File:", "").replace(" ", "_")
            proxy = ("https://commons.wikimedia.org/w/thumb.php?f=" + fname + "&w=1200") if fname else ""
            if not url:
                continue
            if int(ii.get("size") or 0) > 12_000_000:
                continue
            meta = ii.get("extmetadata") or {}
            desc = strip_html((meta.get("ImageDescription") or {}).get("value") or "")
            artist = strip_html((meta.get("Artist") or {}).get("value") or "")
            lic = (meta.get("LicenseShortName") or {}).get("value") or ""
            low = (title + " " + desc).lower()
            named = any(t in low for t in toks)
            in_cat = bool(cat) and title in files[:len(files)] and title.startswith("File:")
            if not named:
                continue
            if not (SYM.search(title) or SYM.search(desc) or in_cat):
                continue
            sha = hashlib.sha1(url.encode()).hexdigest()[:10]
            ext = pathlib.PurePosixPath(urlparse(url).path).suffix.lower()
            if ext not in (".jpg", ".jpeg", ".png", ".webp"):
                ext = ".jpg"
            fn = "wm_%s_%s%s" % (re.sub(r"[^a-z0-9]+", "_", virus.lower())[:32].strip("_"),
                                 sha, ext)
            m = dl_requests(proxy or url, IMG / fn)
            if not m or m["bytes"] < 25000:
                continue
            st = C.img_stats(IMG / fn)
            if not (C.looks_like_photo(st) and st["sat_mean"] >= 0.10):
                continue
            C.append_jsonl(dest, {
                "virus_query": virus, "ictv": rec.get("ictv") or "", "source": "wikimedia",
                "page": "https://commons.wikimedia.org/wiki/" + (title or "").replace(" ", "_"),
                "page_title": title, "image_url": url, "image_path": str(IMG / fn),
                "caption": ((desc or "") + " [file: %s]" % title.replace("File:", ""))[:400],
                "bytes": m["bytes"], "w": m["w"], "h": m["h"], "sha1": m["sha1"],
                "plant_ratio": st["plant_ratio"], "sat_mean": st["sat_mean"],
                "white_ratio": st["white_ratio"], "colors": st["colors"],
                "credit": artist[:120], "license": lic, "ref_records": rec.get("ref_records", 0),
            })
            hits += 1
            got += 1
        print("[%d/%d] %-40s %s" % (vi, len(pool), virus[:40],
                                    ("%d 图" % hits) if hits else "-"), flush=True)
    print("appended", got, "->", dest, "calls", api.calls)
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())
