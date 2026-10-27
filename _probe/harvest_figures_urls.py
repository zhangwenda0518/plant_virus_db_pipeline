# -*- coding: utf-8 -*-
"""第二阶段图源：抓 `batch/photo_urls.json` 里候选页面的 <figure>/<img>。

比 harvest_web_photos.py 更严的归属规则（页面是从症状检索结果来的，没有 reground 的
mentions 背书）：
  1) 图注里出现该病毒名（整名或首个实词）且出现症状词 → 收
  2) 否则要求「页面 title 出现病毒名」且图注出现 symptom/infected/leaf 等词 → 收
  3) 图注含 map/phylogen/gel/blot/pathway/bar chart/systemic 等 → 丢
  4) 图 ≥ 40KB、能解码、照片统计（绿像素/饱和/白占比）过闸、sha1 去重
  5) 每病毒最多 --per-virus 张

用法：
  python _probe/harvest_figures_urls.py --tag urls1 --limit 40            # 冒烟
  python _probe/harvest_figures_urls.py --tag urls1 --shard 0/8 --resume  # 分片
产出：21.symptom_harvest/out/webpic/webpic_<tag>.jsonl + img/
"""
from __future__ import annotations

import argparse
import hashlib
import json
import pathlib
import re
import sys
from urllib.parse import urljoin, urlparse

ROOT = pathlib.Path(__file__).resolve().parent.parent
SH = ROOT / "21.symptom_harvest"
sys.path.insert(0, str(SH))

import common as C          # noqa: E402
import harvest_oa as H      # noqa: E402
from harvest_web_photos import page_figures  # noqa: E402

OUT = SH / "out" / "webpic"
IMGDIR = OUT / "img"
BATCH = SH / "batch" / "photo_urls.json"
MIN_BYTES = 40000
MIN_SAT = 0.15
DROP = re.compile(r"\b(map|distribution|phylogen|phylo-|tree|gel|blot|electrophor|"
                  r"pathway|schematic|diagram|bar chart|graph|curve|align|"
                  r"micrograph of|tem|sem\b|particle|genome organization|"
                  r"vector|insect|aphid|whitefly|thrips|nematode)\b", re.I)
TITLE = re.compile(r"<title[^>]*>(.*?)</title>", re.S | re.I)


def clean_title(html: str) -> str:
    m = TITLE.search(html or "")
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", m.group(1))).strip() if m else ""


def name_tokens(virus: str) -> list[str]:
    base = re.sub(r"\s+(virus|satellite|viroid|RNA|DNA|1|2|3|4|5|6|7|8|9|10)$", "", virus, flags=re.I)
    toks = [virus.lower(), base.lower()]
    parts = [p for p in re.split(r"[\s\-]+", base) if len(p) >= 4]
    if parts:
        toks.append(parts[0].lower())
    return [t for t in dict.fromkeys(toks) if t]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tag", default="urls1")
    ap.add_argument("--batch", default=str(BATCH))
    ap.add_argument("--limit", type=int, default=0, help="只跑前 N 个病毒的页面")
    ap.add_argument("--shard", default="0/1")
    ap.add_argument("--per-virus", type=int, default=2)
    ap.add_argument("--min-score", type=int, default=0)
    ap.add_argument("--resume", action="store_true")
    a = ap.parse_args()

    OUT.mkdir(parents=True, exist_ok=True)
    IMGDIR.mkdir(parents=True, exist_ok=True)
    pool = json.loads(pathlib.Path(a.batch).read_text(encoding="utf-8"))
    if a.limit:
        pool = pool[: a.limit]
    i, n = (int(x) for x in a.shard.split("/"))
    pool = [p for k, p in enumerate(pool) if k % n == i]

    dest = OUT / ("webpic_%s.jsonl" % a.tag)
    done = set()
    if a.resume and dest.exists():
        for line in dest.open(encoding="utf-8"):
            try:
                done.add(json.loads(line).get("page"))
            except Exception:
                pass

    sess = C.session()
    got = 0
    seen_sha = set()
    for vi, rec in enumerate(pool, 1):
        virus = rec["common"]
        toks = name_tokens(virus)
        kp = H.slug(virus, 40)
        hits = 0
        for cand in rec["urls"]:
            if hits >= a.per_virus:
                break
            u = cand["url"]
            if u in done or cand["score"] < a.min_score:
                continue
            try:
                r = sess.get(u, timeout=25)
            except Exception:
                continue
            if r.status_code >= 400:
                continue
            body = r.text or ""
            if len(body) < 2000:
                continue
            title = clean_title(body).lower()
            title_hit = any(t in title for t in toks)
            for f in page_figures(body, u):
                cap = f["caption"] or ""
                low = cap.lower()
                if DROP.search(cap):
                    continue
                cap_hit = any(t in low for t in toks)
                if not (cap_hit and C.is_symptom_caption(cap)):
                    if not (title_hit and C.is_symptom_caption(cap)):
                        continue
                sha = hashlib.sha1(f["img"].encode()).hexdigest()[:10]
                suffix = pathlib.PurePosixPath(urlparse(f["img"]).path).suffix.lower()
                if suffix not in (".jpg", ".jpeg", ".png", ".webp"):
                    suffix = ".jpg"
                fn = "wu_%s_%s%s" % (H.slug(virus, 24), sha, suffix)
                meta = C.download(f["img"], IMGDIR / fn, sess=sess)
                if not meta or meta["bytes"] < MIN_BYTES:
                    continue
                if meta["sha1"] in seen_sha:
                    continue
                st = C.img_stats(IMGDIR / fn)
                if not (C.looks_like_photo(st) and st["sat_mean"] >= MIN_SAT):
                    continue
                seen_sha.add(meta["sha1"])
                C.append_jsonl(dest, {
                    "virus_query": virus, "ictv": rec.get("ictv") or "", "source": "web_url_figure",
                    "page": u, "page_title": clean_title(body)[:160], "image_url": f["img"],
                    "image_path": str(IMGDIR / fn), "caption": cap[:400],
                    "bytes": meta["bytes"], "w": meta["w"], "h": meta["h"], "sha1": meta["sha1"],
                    "plant_ratio": st["plant_ratio"], "sat_mean": st["sat_mean"],
                    "white_ratio": st["white_ratio"], "colors": st["colors"],
                    "ref_records": rec.get("ref_records", 0),
                })
                hits += 1
                got += 1
        print("[%d/%d] %-42s %s" % (vi, len(pool), virus[:42], ("%d 图" % hits) if hits else "-"),
              flush=True)
    print("appended", got, "->", dest)
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())
