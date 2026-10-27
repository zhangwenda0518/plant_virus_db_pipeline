# -*- coding: utf-8 -*-
"""把网页图（webpic*.jsonl）按「图注必须点名该病毒」的严格规则并入 unified_gallery.json。

背景：`harvest_web_photos.py` 的兜底规则允许「图注不点名、只要整页提到」，
实测误挂严重（例：papaya leaf curl China betasatellite 收到的是 rose 上 apple mosaic
的图；cotton leaf curl Rajasthan 收到的是分布地图）。本脚本重新过一遍：
图注必须出现该病毒名/ICTV 双名/缩写，且不含图型负词，才收。

用法：
  python _probe/ingest_web_photos.py                     # 干跑，只报数
  python _probe/ingest_web_photos.py --apply             # 拷图 + 写库
  python _probe/ingest_web_photos.py --apply --min-ref 3 # 只收 ref_records>=3 的
"""
from __future__ import annotations

import argparse
import glob
import hashlib
import json
import pathlib
import re
import shutil
import sys
from collections import Counter

ROOT = pathlib.Path(".").resolve()
SH = ROOT / "21.symptom_harvest"
GAL = ROOT / "docs/data/unified_gallery.json"
DEST = ROOT / "docs/data/web_symptom"
CW = ROOT / "docs/data/species_crosswalk.tsv"
SYM = SH / "out"

HARD = re.compile(
    r"\b(map|distribution|localization of|phylogen|phylo-|dendrogram|gel|blot|"
    r"electrophor|sds-page|agarose|plate|colony|colonies|culture|micrograph|"
    r"bar chart|graph showing|curve|heat ?map|schematic|diagram|workflow|"
    r"genome organization|genome annotation|particle morphology|table|box plot|scatter)\w*\b", re.I)
# 图像主体是介体/病原本身而不是症状：图上画的是传毒昆虫、线虫、真菌菌落
VECTOR = re.compile(
    r"\b(aphid|aphids|whitefly|whiteflies|thrips|leafhopper|planthopper|psyllid|"
    r"mealybug|beetle|weevil|mite|mites|nematode|nematodes|cast skins|"
    r"vector of|vector,|as a vector|insect vector|pollen|seed transmission|"
    r"mycelium|hyphae|conidia|spores|culture)\b", re.I)
PLANT_PART = re.compile("|".join(
    ["leaf", "leaves", "leaflet", "plant", "fruit", "tuber", "shoot", "stem", "pod",
     "seedling", "vine", "tree", "canopy", "field", "bulb", "petiole", "berry",
     "panicle", "flower", "cob", "head"]), re.I)


def norm(s: str) -> str:
    return re.sub(r"\s+", " ", (s or "").strip().lower())


def name_keys(virus: str, ictv: str) -> list[str]:
    """返回可用于图注匹配的键：整名、去尾缀名；ICTV 双名再加种加词。

    常见名（cereal yellow dwarf virus）**不**取末词作键——那会让 "dwarf" 命中
    "Barley yellow dwarf"，实测造成误挂。
    """
    keys = []
    for raw in (virus, ictv):
        v = norm(raw)
        if not v:
            continue
        keys.append(v)
        base = re.sub(r"\s+(virus|viroid|satellite|satellite virus|betasatellite|"
                      r"alphasatellite)$", "", v).strip()
        if base and base != v:
            keys.append(base)
    ep = norm(ictv)
    if ep and " " in ep:
        parts = ep.split()
        if len(parts[-1]) >= 6:            # Begomovirus corchori → corchori
            keys.append(parts[-1])
    return [k for k in dict.fromkeys(keys) if len(k) >= 4]


def load_ictv_map() -> dict[str, str]:
    m: dict[str, str] = {}
    for f in glob.glob(str(SYM / "sym_full*" / "symptoms.jsonl")):
        for line in open(f, encoding="utf-8"):
            try:
                r = json.loads(line)
            except Exception:
                continue
            c, i = (r.get("common") or "").strip(), (r.get("ictv") or "").strip()
            if c and i:
                m.setdefault(norm(c), i)
    p = SH / "batch" / "all_uncovered.json"
    if p.exists():
        for b in json.loads(p.read_text(encoding="utf-8")):
            c, i = (b.get("common") or "").strip(), (b.get("ictv") or "").strip()
            if c and i:
                m.setdefault(norm(c), i)
    return m


def load_species_names() -> set[str]:
    import csv
    names = set()
    with CW.open(encoding="utf-8", newline="") as f:
        for row in csv.DictReader(f, delimiter="\t"):
            for k in ("Species_ICTV", "Species", "Common_Name"):
                v = norm(row.get(k) or "")
                if v:
                    names.add(v)
    return names


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--min-ref", type=int, default=0)
    ap.add_argument("--glob", default="webpic_*.jsonl")
    a = ap.parse_args()

    ictv = load_ictv_map()
    species = load_species_names()
    gal = json.loads(GAL.read_text(encoding="utf-8"))
    have_sha = set()
    for g in gal:
        pid = str(g.get("photo_id") or "")
        if pid:
            have_sha.add(pid.rsplit("_", 1)[-1].split(".")[0])

    rows = []
    for f in sorted(glob.glob(str(SH / "out/webpic" / a.glob))):
        for line in open(f, encoding="utf-8"):
            try:
                rows.append(json.loads(line))
            except Exception:
                continue

    kept, drop = [], Counter()
    seen = set()
    for r in rows:
        virus = (r.get("virus_query") or "").strip()
        iv = (r.get("ictv") or ictv.get(norm(virus)) or "").strip()
        cap = r.get("caption") or ""
        if not virus or not cap:
            drop["no_caption"] += 1
            continue
        if r.get("ref_records") is not None and a.min_ref and int(r["ref_records"]) < a.min_ref:
            drop["low_ref"] += 1
            continue
        low = norm(cap)
        if HARD.search(cap):
            drop["figure_type"] += 1
            continue
        if VECTOR.search(cap):
            drop["vector_insect"] += 1
            continue
        keys = name_keys(virus, iv)
        if not any(k in low for k in keys):
            drop["caption_not_named"] += 1
            continue
        # 需能看出是"植株上的表现"：有部位词，或明确写了 symptom
        if not (PLANT_PART.search(cap) or re.search(r"symptom", cap, re.I)):
            drop["no_plant_context"] += 1
            continue
        sha = str(r.get("sha1") or "")
        if not sha:
            drop["no_sha"] += 1
            continue
        if sha in seen or sha in have_sha:
            drop["dup"] += 1
            continue
        seen.add(sha)
        kept.append((r, virus, iv))

    print("候选行 %d → 收 %d（%d 病毒）；丢弃 %s" % (
        len(rows), len(kept), len({k[1] for k in kept}), dict(drop)))
    mapped = 0
    for _, v, iv in kept:
        if norm(iv) in species or norm(v) in species:
            mapped += 1
    print("能直接对上物种轴 %d / %d" % (mapped, len(kept)))

    if not a.apply:
        for r, v, iv in kept[:12]:
            print("  +", v, "|", iv, "|", (r.get("caption") or "")[:70])
        return 0

    DEST.mkdir(parents=True, exist_ok=True)
    added = 0
    for r, virus, iv in kept:
        src = pathlib.Path(r.get("image_path") or "")
        if not src.exists():
            continue
        ext = src.suffix.lower() if src.suffix.lower() in (".jpg", ".jpeg", ".png", ".webp") else ".jpg"
        sha = str(r["sha1"])[:12]
        slug = re.sub(r"[^a-z0-9]+", "_", virus.lower())[:40].strip("_")
        fn = "web_%s_%s%s" % (slug, sha, ext)
        dst = DEST / fn
        if not dst.exists():
            shutil.copy2(src, dst)
        gal.append({
            "code": "",
            "virus": virus,
            "virus_latin": iv,
            "virus_ictv": iv,
            "photo_id": fn,
            "thumb": "/photos/data/web_symptom/" + fn,
            "full": "/photos/data/web_symptom/" + fn,
            "caption": (r.get("caption") or "")[:300],
            "photographer": "web figure; source page in `page`",
            "hosts": [],
            "hosts_latin": [],
            "hosts_cn": [],
            "symptoms": [],
            "parts": [],
            "page": r.get("page") or "",
            "source": "web_photo",
            "symptoms_std": [],
            "parts_std": [],
        })
        added += 1
    bak = GAL.with_suffix(".json.bak_before_webphotos")
    if not bak.exists():
        shutil.copy2(GAL, bak)
    GAL.write_text(json.dumps(gal, ensure_ascii=False), encoding="utf-8")
    print("写入 %d 行，图库 %d → %d" % (added, len(gal) - added, len(gal)))
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())
