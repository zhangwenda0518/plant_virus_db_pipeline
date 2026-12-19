#!/usr/bin/env python3
"""build_photo_index.py — 为 /diseases/ 表的「症状照片」列生成轻量索引。

输入  data/site/unified_gallery.json   （/photos/ 用的全量画廊，~3 MB，3076 条）
输出  data/site/photo_index.json        （只保留病毒名 -> 数量 + 一张缩略图）
      data/site/photo_index.json.gz     （nginx gzip_static 直发）

结构::

    {
      "generated": "2026-11-29T…Z",
      "n_photos": 3076,
      "n_viruses": 1609,
      "by_virus": {
        "<normalized name>": {"n": 4, "t": "/photos/data/dpv_images/xxx.jpg",
                              "v": "Abaca bunchy top virus"}
      }
    }

`<normalized name>` = 名称转小写后只留 [a-z0-9]，与页面里的 photoKey() 一致。
缩略图优先选本地文件（data/…，由 /photos/data/ 提供），其次才是外链。
"""
from __future__ import annotations

import gzip
import json
import re
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1].parent.parent
SRC = ROOT / "data" / "site" / "unified_gallery.json"
META = ROOT / "data" / "site" / "photos_virus_meta.json"
OUT = ROOT / "data" / "site" / "photo_index.json"

KEY_RE = re.compile(r"[^a-z0-9]")
NAME_FIELDS = ("virus", "virus_ictv", "virus_latin", "virus_canon")
LIST_FIELDS = ("virus_list", "virus_common_list", "virus_canon_list")


def key_of(name: str) -> str:
    return KEY_RE.sub("", (name or "").lower())


def load_species() -> dict[str, list[str]]:
    """ICTV 种名 -> 该种的全部别名（common + ncbi_names）。

    病害表里病毒行既有通用名也有 ICTV 双名；同一种的照片可能只登记在另一个
    别名下，所以按 species 把别名补进索引，页面里 photoKey() 命中任意一个即可。
    """
    if not META.exists():
        return {}
    try:
        data = json.loads(META.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    out: dict[str, list[str]] = {}
    for ictv, node in (data.get("species") or {}).items():
        names = [ictv, node.get("ictv"), node.get("common")]
        names.extend(node.get("ncbi_names") or [])
        keys = [key_of(str(n)) for n in names if n]
        out[key_of(ictv)] = [k for k in dict.fromkeys(keys) if k]
    return out


def thumb_of(item: dict) -> str:
    """返回可直接请求的缩略图地址；本地路径改写成 /photos/data/…"""
    for field in ("thumb", "full"):
        raw = str(item.get(field) or "").strip()
        if not raw:
            continue
        if raw.startswith(("http://", "https://")):
            return raw
        if raw.startswith("/"):          # 已经是站内绝对路径（如 /photos/data/pdf_images/…）
            return raw
        if raw.startswith("data/"):
            return "/photos/" + raw
    return ""


def main() -> int:
    if not SRC.exists():
        raise SystemExit(f"missing gallery: {SRC}")
    gallery = json.loads(SRC.read_text(encoding="utf-8"))
    if not isinstance(gallery, list):
        raise SystemExit("unified_gallery.json is not a list")
    species = load_species()

    by_virus: dict[str, dict] = {}
    for item in gallery:
        if not isinstance(item, dict):
            continue
        names = [str(item.get(f) or "").strip() for f in NAME_FIELDS]
        names += [str(n or "").strip() for f in LIST_FIELDS for n in (item.get(f) or [])]
        keys = {key_of(n) for n in names if n}
        # 按 ICTV 种补别名（通用名 / NCBI 异名），让病害表里的另一套叫法也能命中
        alias_candidates = [item.get(f) for f in NAME_FIELDS]
        alias_candidates += [n for f in LIST_FIELDS for n in (item.get(f) or [])]
        for cand in alias_candidates:
            ck = key_of(str(cand or ""))
            if ck and ck in species:
                keys.update(species[ck])
                break
        keys.discard("")
        if not keys:
            continue
        thumb = thumb_of(item)
        display = next((n for n in names if n), "")
        local = thumb.startswith("/photos/data/")
        for k in keys:
            slot = by_virus.get(k)
            if slot is None:
                by_virus[k] = {"n": 1, "t": thumb, "v": display, "local": local}
                continue
            slot["n"] += 1
            # 有一条本地图就用本地图做代表，避免 EPPO 外链拖慢首屏
            if thumb and (local and not slot["local"]):
                slot.update({"t": thumb, "v": display, "local": True})

    for slot in by_virus.values():
        slot.pop("local", None)

    payload = {
        "generated": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "n_photos": len(gallery),
        "n_viruses": len(by_virus),
        "by_virus": dict(sorted(by_virus.items())),
    }
    text = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    OUT.write_text(text, encoding="utf-8")
    with gzip.open(str(OUT) + ".gz", "wb", compresslevel=9) as fh:
        fh.write(text.encode("utf-8"))

    have_thumb = sum(1 for s in by_virus.values() if s["t"])
    print(
        f"photo_index: {payload['n_photos']} photos -> {len(by_virus)} virus keys "
        f"({have_thumb} with thumb) | {len(text) / 1024:.1f} KB -> {OUT.relative_to(ROOT)}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
