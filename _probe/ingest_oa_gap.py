# -*- coding: utf-8 -*-
"""把 OA 论文 PDF 里抽到的图按"图注点名 + 症状词"归属到具体病毒，并入图库。

判据（比网页通道更严，因为图注来自 PDF 正文，可逐字引用）：
1. 图注必须含目标病毒的某个名字（ICTV 双名 / 常见名 / 全文里挖出的缩写）；
2. 图注必须含症状词，且不得是图表类（系统树、胶图、地图、分布图…）；
3. 图注不得指向介体/昆虫本体；
4. 图 ≥40KB、短边 ≥250、像照片（饱和度），sha1 与既有图库去重。

用法：python _probe/ingest_oa_gap.py [--apply] [--limit N]
"""
from __future__ import annotations

import argparse
import collections
import hashlib
import json
import re
import unicodedata
import shutil
import pathlib

from PIL import Image

ROOT = pathlib.Path(".")
OUT = ROOT / "21.symptom_harvest/out/oa_gap"
MANI = OUT / "oa_gap_manifest.jsonl"
ACM = OUT / "acronyms.jsonl"
GAP = ROOT / "21.symptom_harvest/batch/photo_gap_full.json"
GAL = ROOT / "docs/data/unified_gallery.json"
DEST = ROOT / "docs/data/oa_gap_photo"

HARD = re.compile(
    r"\b(phylogen\w*|phylo-|dendrogram|gel\b|gels\b|blot\w*|electrophor\w*|"
    r"sds-page|agarose|plate\b|colony|colonies|culture\b|micrograph\w*|"
    r"bar chart|graph\b|graphs\b|curve\b|heat ?map|schematic|diagram|workflow|"
    r"genome (organization|annotation|structure)|particle morphology|table\b|"
    r"box plot|scatter|distribution map|map of|maps of|ecosystem|experimental design|"
    r"incidence|abundance|ontology|enrichment|reads mapped|distribution of|frequency of|"
    r"percentage|proportion|correlation|regression|violin|stacked|heatmap|volcano|"
    r"stress response|plantlet|log ?copies|quantif|mean of|number of|counts? per|"
    r"tit(?:er|re)|assays?|rna extraction|ngs\b|primers?|spectrum|chromatogram|"
    r"histolog|microscop|staining|stained|scale bar|magnification|section|survey of|"
    r"place of collection|growing states|districts?|counties|sampling sites?|"
    r"spectroscop|\beds\b|profil(?:e|es)|peaks?|signal intensity|accumulation|"
    r"pvx|silencing of|virus-induced gene silencing)\w*\b", re.I)
VECTOR = re.compile(
    r"\b(aphid|aphids|whitefl\w*|thrips|leafhopper\w*|planthopper\w*|psyllid\w*|"
    r"mealybug\w*|beetle\w*|weevil\w*|mite\b|mites\b|nematode\w*|cast skins|"
    r"vector of|insect vector|mycelium|hyphae|conidia|spores)\b", re.I)
SYMPTOM = re.compile(
    r"(symptom|mosaic|mottle|chlorot|yellow|necro|curl|stunt|dwarf|ringspot|"
    r"vein clear|vein band|lesion|malformation|deform|wrinkl|pucker|blister|"
    r"streak|stripe|silver|bronz|wilt|rot\b|gall|enation|bunchy|shoot|tuber|"
    r"fruit|leaf|leaves|plant)", re.I)
# 必须有可见的植物器官/田块，才可能是症状照片（挡住电泳图、荧光定位图、序列表）
PLANT_PART = re.compile(
    r"\b(leaf|leaves|leaflet\w*|plant|plants|seedling\w*|fruit|fruits|stem|stems|"
    r"petiole|vine|vines|tree|trees|field|fields|tuber|tubers|pod|pods|seed|seeds|"
    r"berry|berries|panicle|flower|flowers|cob\b|head\b|root|roots|bulb|graft\w*)\b", re.I)
# 分子生物学图（序列、蛋白、荧光定位、载体）一律不算症状照片
MOLEC = re.compile(
    r"(nucleotide sequen\w*|sequence alignment|amino acid|phylogen\w*|"
    r"gfp\b|gfp-|fluoresc\w*|subcellular|localiz\w*|western|immunoblot|"
    r"plasmid|construct\w*|agroinfil\w*|yeast|two-hybrid|bimolecular|"
    r"protein\w*|promoter|transcript\w*|replicat\w*|mutant\w*|mutations? in|"
    r"rna ?\d|orf\b|sds-page|antibod\w*|qrt-pcr|expression level|pcr\b|electrophor\w*|agarose|gel\b)", re.I)


def norm(s: str) -> str:
    return re.sub(r"\s+", " ", (s or "").strip().lower())


def keys_for(rec: dict, acros: list[str]) -> list[str]:
    out = []
    for v in [rec["virus"]] + (rec.get("aliases") or []):
        n = norm(v)
        if len(n) >= 5:
            out.append(n)
            base = re.sub(r"\s+(virus|viroid|satellite)$", "", n).strip()
            if base and base != n and len(base) >= 5:
                out.append(base)
    for a in acros:
        if len(a) >= 2:
            out.append(norm(a))
    return list(dict.fromkeys(out))


def looks_photo(path: pathlib.Path) -> tuple[bool, str]:
    try:
        im = Image.open(path).convert("RGB")
    except Exception:
        return False, "unreadable"
    w, h = im.size
    if min(w, h) < 250:
        return False, "small"
    if max(w, h) / max(min(w, h), 1) > 4.0:
        return False, "aspect"
    px = list(im.resize((64, 64)).getdata())
    white = sum(1 for p in px if min(p) > 235) / len(px)
    sat = sum(1 for p in px if max(p) - min(p) > 25) / len(px)
    if white > 0.55:
        return False, "mostly_white"
    if sat < 0.10:
        return False, "low_sat"
    return True, "%.2f/%.2f" % (white, sat)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--sheet", default="")
    a = ap.parse_args()

    gap = {norm(r["virus"]): r for r in json.loads(GAP.read_text(encoding="utf-8"))}
    pdf2virus = {}
    dl = OUT / "downloaded.jsonl"
    if dl.exists():
        for line in dl.open(encoding="utf-8"):
            try:
                d = json.loads(line)
                pdf2virus[d["pdf"].replace("\\", "/")] = d["virus"]
            except Exception:
                pass
    acr = {}
    if ACM.exists():
        for line in ACM.open(encoding="utf-8"):
            try:
                d = json.loads(line)
                acr[norm(d["virus"])] = d["acronyms"]
            except Exception:
                pass

    gal = json.loads(GAL.read_text(encoding="utf-8"))
    have_sha = set()
    for r in gal:
        pid = r.get("photo_id") or ""
        m = re.search(r"([0-9a-f]{10,})", pid)
        if m:
            have_sha.add(m.group(1))
    seen = set()
    drop = collections.Counter()
    kept = []

    rows = [json.loads(l) for l in MANI.open(encoding="utf-8")] if MANI.exists() else []
    print("manifest rows", len(rows), flush=True)

    for r in rows:
        if r.get("error"):
            drop["pdf_error"] += 1
            continue
        cap = unicodedata.normalize("NFKC", r.get("caption") or r.get("caption_part") or "")
        if not cap:
            drop["no_caption"] += 1
            continue
        if HARD.search(cap):
            drop["figure_type"] += 1
            continue
        if VECTOR.search(cap):
            drop["vector_insect"] += 1
            continue
        if not SYMPTOM.search(cap):
            drop["no_symptom_word"] += 1
            continue
        if not PLANT_PART.search(cap):
            drop["no_plant_part"] += 1
            continue
        if MOLEC.search(cap):
            drop["molecular_figure"] += 1
            continue
        low = norm(cap)
        # 图注点名的病毒（按图注归属，而不是按论文归属）
        hit = None
        for gk, rec in gap.items():
            ks = keys_for(rec, acr.get(gk, []))
            if any(k in low for k in ks):
                hit = rec
                break
        if not hit:
            # 论文级兜底：这篇 PDF 是因标题/摘要点名该病毒才下的；图注没重复名字时，
            # 只要图注自身是“症状 + 植物器官”描述、且没有点名别的病毒，就归到该病毒。
            tgt = pdf2virus.get((r.get("pdf") or "").replace("\\", "/"))
            if tgt and norm(tgt) in gap and not re.search(r"\bvirus\b", low):
                hit = gap[norm(tgt)]
                drop["paper_level_attributed"] += 1
            else:
                drop["caption_not_named"] += 1
                continue
        img = r.get("image_path") or r.get("dest") or ""
        p = ROOT / img if img and not img.startswith("D:") else pathlib.Path(img)
        if not p.exists():
            drop["no_file"] += 1
            continue
        if p.stat().st_size < 40_000:
            drop["small_file"] += 1
            continue
        sha = r.get("sha1") or hashlib.sha1(p.read_bytes()).hexdigest()
        if sha in seen or sha[:12] in have_sha:
            drop["dup"] += 1
            continue
        ok, why = looks_photo(p)
        if not ok:
            drop["not_photo_" + why] += 1
            continue
        seen.add(sha)
        kept.append((r, hit, p, sha))

    print("收 %d 张（%d 病毒）；丢弃 %s" % (
        len(kept), len({norm(k[1]["virus"]) for k in kept}), dict(drop)))
    print("能对上物种轴 %d / %d" % (
        sum(1 for _, h, _, _ in kept if norm(h["virus"]) in gap), len(kept)))
    by_v = collections.Counter(norm(h["virus"]) for _, h, _, _ in kept)
    print("单病毒最多:", by_v.most_common(5))

    if a.sheet and kept:
        cols, cell = 6, 300
        rows_n = (len(kept) + cols - 1) // cols
        sheet = Image.new("RGB", (cols * cell, rows_n * (cell + 18)), "white")
        from PIL import ImageDraw
        d = ImageDraw.Draw(sheet)
        for i, (r, h, p, _) in enumerate(kept):
            try:
                im = Image.open(p).convert("RGB")
                im.thumbnail((cell - 6, cell - 6))
            except Exception:
                continue
            x = (i % cols) * cell
            y = (i // cols) * (cell + 18)
            sheet.paste(im, (x + 3, y + 3))
            d.text((x + 4, y + cell - 12), "%d %s" % (i + 1, norm(h["virus"])[:30]), fill="black")
        sheet.save(a.sheet)
        print("sheet", a.sheet)

    if not a.apply:
        for r, h, p, _ in kept[:10]:
            print("  +", h["virus"][:34], "|", (r.get("caption") or "")[:70].replace("\n", " "))
        return 0

    if not kept:
        return 0
    GAL.with_suffix(".json.bak_before_oapdf").write_text(
        GAL.read_text(encoding="utf-8"), encoding="utf-8")
    DEST.mkdir(parents=True, exist_ok=True)
    added = 0
    for r, h, p, sha in kept:
        fn = "oa_%s_%s.jpg" % (re.sub(r"[^a-z0-9]+", "_", norm(h["virus"]))[:34], sha[:10])
        dest = DEST / fn
        try:
            Image.open(p).convert("RGB").save(dest, "JPEG", quality=88)
        except Exception:
            continue
        full = "/photos/data/oa_gap_photo/" + fn
        gal.append({
            "code": "oa_gap", "virus": h["virus"], "virus_latin": h.get("ictv") or "",
            "virus_ictv": h.get("ictv") or h["virus"],
            "photo_id": "oa_gap_" + sha[:12], "thumb": full, "full": full,
            "caption": (r.get("caption") or "")[:600],
            "photographer": "", "hosts": "", "hosts_latin": "", "hosts_cn": "",
            "symptoms": "", "parts": "",
            "page": "https://doi.org/" + (r.get("doi") or ""),
            "source": "oa_pdf", "symptoms_std": "", "parts_std": "",
        })
        added += 1
    GAL.write_text(json.dumps(gal, ensure_ascii=False, indent=1), encoding="utf-8")
    print("写入 %d 行，图库 %d 行" % (added, len(gal)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
