#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
src/knowledge/virus_descriptions/build_dpv_descriptions.py

把 src/knowledge/rag/databases/dpv_md/*.md（DPVweb 描述全文的本地镜像）
解析成结构化的 data/site/dpv_descriptions.json，供 Virus Explorer 的
病毒档案页展示。

输出结构
--------
{
  "meta": {...},
  "entries": {
     "<slug>": {
        "dpv_no", "date", "family", "genus", "species", "acronym",
        "authors", "url",
        "sections": [{"title": "...", "text": "..."}],
        "figures": [{"file": "...", "caption": "..."}],
        "references": ["1. ...", ...],
        "aliases": [...]
     }
  }
}

用法
----
    python src/knowledge/virus_descriptions/build_dpv_descriptions.py
    python src/knowledge/virus_descriptions/build_dpv_descriptions.py --dpv-dir ... --out ...
"""
from __future__ import annotations

import argparse
import csv
import json
import re
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1].parent.parent
DEFAULT_DPV_DIR = ROOT / "src/knowledge/rag" / "databases" / "dpv_md"
DEFAULT_OUT = ROOT / "data" / "site" / "dpv_descriptions.json"
DEFAULT_IMG_DIR = ROOT / "data" / "site" / "dpv_images"
NAME_MAPPING = ROOT / "data" / "site" / "name_mapping.tsv"
SPECIES_CROSSWALK = ROOT / "data" / "site" / "species_crosswalk.tsv"

# DPV 描述的标准小节。按长度降序匹配，避免 "Transmission by Vectors" 被
# "Transmission through Seed" 之类的短前缀抢先命中。
SECTION_TITLES = [
    "Introduction",
    "Main Diseases",
    "Geographical Distribution",
    "Host Range and Symptomatology",
    "Strains",
    "Transmission by Vectors",
    "Transmission through Seed",
    "Transmission by Grafting",
    "Transmission by Dodder",
    "Serology",
    "Nucleic Acid Hybridization",
    "Relationships",
    "Stability in Sap",
    "Purification",
    "Properties of Particles",
    "Particle Structure",
    "Particle Composition",
    "Properties of Infective Nucleic Acid",
    "Molecular Structure",
    "Genome Properties",
    "Satellite",
    "Relations with Cells and Tissues",
    "Ecology and Control",
    "Notes",
    "Acknowledgements",
    "Figures",
    "Type Member",
    "Main Characteristics",
    "Members",
    "Replication",
    "Affinities with Other Groups",
    "Notes on Tentative Members",
    "Defective-Interfering RNA",
]
_SECTION_RE = re.compile(
    r"^(?:" + "|".join(re.escape(t) for t in sorted(SECTION_TITLES, key=len, reverse=True)) + r")\b"
)
_HEADING_RE = re.compile(r"(?<!#)###(?!#)")
_META_RE = {
    "dpv_no": re.compile(r"DPV\s*NO:?\s*(\d+)", re.I),
    "family": re.compile(r"Family:\s*([^\n|]+)", re.I),
    "genus": re.compile(r"Genus:\s*([^\n|]+)", re.I),
    "species": re.compile(r"Species:\s*([^\n|]+)", re.I),
    "acronym": re.compile(r"Acronym:\s*([^\n|]+)", re.I),
}
# 图片文件名可能自带括号（Tobacco_mosaic_virus_(type_strain)_d151f01.jpg），
# 所以不能简单用 [^)]+ 截到第一个右括号；匹配到图片扩展名为止。
_FIG_RE = re.compile(r"!\[[^\]]*\]\(\.\./images/(.+?\.(?:jpe?g|gif|png))\)", re.I)
_MD_LINK_RE = re.compile(r"\[([^\]]+)\]\([^)]*\)")
_NUM_REF_RE = re.compile(r"(?m)^\s*(\d+)\.\s+")

# 这些小节不进入正文（Figures 交给 figures 字段，References 交给 references 字段）
_SKIP_SECTIONS = {"Figures"}
_REF_TITLE_RE = re.compile(r"^References?\b", re.I)
_NOT_A_TITLE = re.compile(r"^(DPV\s*NO|Details of DPV|Contents|References?\b)", re.I)


def norm(name: str) -> str:
    """病毒名归一化：小写、去括号内容、非字母数字折叠成空格。"""
    s = (name or "").lower()
    s = re.sub(r"\([^)]*\)", " ", s)
    s = re.sub(r"[^a-z0-9]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def clean_inline(text: str) -> str:
    """去掉 markdown 链接保留文字；空行分段，段内换行拼回一行。"""
    text = _FIG_RE.sub("", text or "")
    text = _MD_LINK_RE.sub(r"\1", text)
    text = text.replace("\u00a0", " ")
    paras = []
    for block in re.split(r"\n\s*\n", text):
        joined = " ".join(
            re.sub(r"[ \t]+", " ", line).strip()
            for line in block.split("\n") if line.strip()
        )
        if joined:
            paras.append(joined.strip())
    return "\n\n".join(paras)


def _paragraphize(text: str, target: int = 650) -> str:
    """没有段落分隔的超长正文：按句子每 ~target 字符切段，纯排版用途。"""
    if "\n\n" in text or len(text) <= target * 1.6:
        return text
    sentences = re.split(r"(?<=[.!?])\s+(?=[A-Z(\[])", text)
    paras, buf = [], ""
    for sent in sentences:
        if buf and len(buf) + len(sent) > target:
            paras.append(buf.strip())
            buf = sent
        else:
            buf = (buf + " " + sent).strip() if buf else sent
    if buf:
        paras.append(buf.strip())
    return "\n\n".join(paras)


def split_sections(body: str) -> tuple[list[dict], str]:
    """按 ### 标题切小节；返回 ([{title, text}], references_raw)。"""
    pos = [m.start() for m in _HEADING_RE.finditer(body)]
    chunks = []
    for i, start in enumerate(pos):
        end = pos[i + 1] if i + 1 < len(pos) else len(body)
        chunks.append(body[start + 3:end])
    sections: list[dict] = []
    seen = set()
    refs_raw = []
    for chunk in chunks:
        chunk = chunk.strip()
        if not chunk:
            continue
        m = _SECTION_RE.match(chunk)
        if m:
            title = m.group(0).strip()
            rest = chunk[m.end():].strip()
        else:
            first_line, _, rest = chunk.partition("\n")
            title = first_line.strip()
            if _REF_TITLE_RE.match(title):
                refs_raw.append(chunk)
                continue
            if not title or len(title) > 70 or _NOT_A_TITLE.match(title):
                # 未知格式：整块并入上一节，避免丢正文
                if sections:
                    sections[-1]["text"] += "\n\n" + clean_inline(chunk)
                continue
        if title in _SKIP_SECTIONS:
            continue
        if title in seen:
            # 同一标题出现两次：并到上一次
            for sec in sections:
                if sec["title"] == title:
                    sec["text"] += "\n\n" + clean_inline(rest)
                    break
            continue
        seen.add(title)
        text = clean_inline(rest)
        if text:
            sections.append({"title": title, "text": _paragraphize(text)})
    return sections, "\n".join(refs_raw)


def parse_references(raw: str) -> list[str]:
    if not raw:
        return []
    # 只去掉标题前缀，不能整行删除：有些文件的参考文献全部挤在标题同一行
    raw = re.sub(
        r"(?is)^\s*references?\b.*?(?=\b\d{1,3}\.\s+[A-Z(])",
        "", raw, count=1,
    )
    raw = clean_inline(raw)
    # 编号引用可能在同一行：1. xxx 2. yyy
    parts = re.split(r"(?<!\d)(?=\b\d{1,3}\.\s+[A-Z(])", raw)
    refs = []
    for part in parts:
        part = part.strip()
        if not part:
            continue
        m = re.match(r"^(\d{1,3})\.\s+(.*)$", part, re.S)
        if m:
            refs.append("%s. %s" % (m.group(1), re.sub(r"\s+", " ", m.group(2)).strip()))
    if not refs:
        refs = [re.sub(r"\s+", " ", x).strip() for x in re.split(r"\n+", raw) if x.strip()]
    return refs


def parse_figures(body: str, img_dir: Path) -> list[dict]:
    figs = []
    matches = list(_FIG_RE.finditer(body))
    for i, m in enumerate(matches):
        fname = m.group(1).strip()
        end = matches[i + 1].start() if i + 1 < len(matches) else len(body)
        caption = body[m.end():end]
        # 图片外面还有一层 [![...](../images/x.jpg)](/dpvfigs/x.jpg) 链接，
        # 切图后残留的 `](/dpvfigs/x.jpg)` 要丢掉
        caption = re.sub(r"^\s*\]\([^)]*\)", " ", caption)
        caption = re.sub(r"^\s*[:\-–—]\s*", "", caption)
        caption = clean_inline(caption)
        caption = re.sub(r"(?m)^###.*$", "", caption)
        caption = caption.replace("[", "").replace("]", "")
        caption = re.sub(r"\s+", " ", caption).strip(" :;,.…-")
        if len(caption) > 500:
            caption = caption[:499].rstrip() + "…"
        figs.append({
            "file": fname,
            "caption": caption,
            "exists": (img_dir / fname).exists(),
        })
    return figs


def parse_authors(body: str) -> str:
    # 标题行下面第一段形如 **H. Jeske** *Universität...*
    m = re.search(r"\*\*([^*]{2,120})\*\*", body)
    return m.group(1).strip() if m else ""


def parse_synonyms(sections: list[dict]) -> list[str]:
    intro = next((s["text"] for s in sections if s["title"] == "Introduction"), "")
    if not intro:
        return []
    m = re.search(r"\*?Selected synonyms?\*?:?\s*(.+?)(?=\n\n|$)", intro, re.S | re.I)
    if not m:
        return []
    block = re.sub(r"^\*?Selected synonyms?\*?:?", "", m.group(1), flags=re.I).strip()
    out = []
    for line in block.split("\n"):
        line = line.strip().lstrip("*: ").strip()
        if not line:
            continue
        # 去掉末尾的文献括号与标点
        line = re.sub(r"\s*\([^)]*\)\s*$", "", line)
        line = re.sub(r"[.;,:]+$", "", line).strip()
        if 3 < len(line) < 90 and not line.lower().startswith(("selected", "virus first")):
            out.append(line)
        if len(out) >= 25:
            break
    return out


def parse_file(path: Path, img_dir: Path) -> dict | None:
    raw = path.read_text(encoding="utf-8", errors="replace")
    raw = raw.replace("\r\n", "\n").replace("\r", "\n")
    head = raw[:9000]
    meta = {}
    for key, rx in _META_RE.items():
        m = rx.search(head)
        meta[key] = m.group(1).strip() if m else ""
    if not meta.get("species"):
        # 用一级标题兜底
        m = re.search(r"(?m)^#\s+(.+)$", raw)
        meta["species"] = m.group(1).strip() if m else path.stem.replace("_", " ")
    sections, refs_raw = split_sections(raw)
    figs = parse_figures(raw, img_dir)
    refs = parse_references(refs_raw)
    dpv_no = meta.get("dpv_no") or ""
    date_m = re.search(r"DPV\s*NO:?\s*\d+\s*([A-Z][a-z]+\s+\d{4})?", head)
    ent_date = (date_m.group(1) if date_m and date_m.group(1) else "").strip()
    aliases = {meta.get("species", ""), meta.get("acronym", ""), path.stem.replace("_", " ")}
    aliases.update(parse_synonyms(sections))
    aliases = {a.strip().strip(".") for a in aliases if a and len(a.strip()) > 2}
    return {
        "dpv_no": dpv_no,
        "date": ent_date,
        "family": meta.get("family", ""),
        "genus": meta.get("genus", ""),
        "species": meta.get("species", ""),
        "acronym": meta.get("acronym", ""),
        "authors": parse_authors(raw),
        "url": ("https://www.dpvweb.net/dpv/showdpv/?dpvno=%s" % dpv_no) if dpv_no else "https://www.dpvweb.net/dpv/",
        "sections": sections,
        "figures": figs,
        "references": refs,
        "aliases": sorted(aliases),
        "source_file": path.name,
    }


def _slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", (name or "").lower()).strip("-")


def load_mapping_aliases(entries: dict[str, dict]) -> None:
    """用 name_mapping / species_crosswalk 把 ICTV/NCBI/缩写并入 DPV 别名集合。"""
    alias_norm = {}
    for slug, ent in entries.items():
        for a in ent["aliases"]:
            k = norm(a)
            if k:
                alias_norm.setdefault(k, set()).add(slug)

    def add_bridge(names: list[str]) -> None:
        # 只桥接"像物种名"的字符串：跳过 AMV / BCMV 这类缩写。
        # 缩写在不同病毒间大量复用（AMV = Alfalfa / Apple mosaic），
        # 用它扩别名会把别的病毒的 ICTV 名挂到本条目上。
        bridgeable = [n for n in names
                      if n and len(n.strip()) >= 6 and " " in n.strip()]
        if not bridgeable:
            return
        hits = set()
        for n in bridgeable:
            hits |= alias_norm.get(norm(n), set())
        if not hits:
            return
        for slug in hits:
            ent = entries[slug]
            merged = set(ent["aliases"]) | set(bridgeable)
            ent["aliases"] = sorted(merged)

    if NAME_MAPPING.exists():
        with open(NAME_MAPPING, encoding="utf-8", errors="replace", newline="") as fh:
            for row in csv.DictReader(fh, delimiter="\t"):
                names = [row.get(k, "") for k in ("Lookup_Key", "ICTV_Name", "Common_Name", "Abbreviation")]
                add_bridge([n for n in names if n])

    if SPECIES_CROSSWALK.exists():
        with open(SPECIES_CROSSWALK, encoding="utf-8", errors="replace", newline="") as fh:
            for row in csv.DictReader(fh, delimiter="\t"):
                names = [row.get("ictv_name", "")]
                names += [x.strip() for x in re.split(r"[;；,，、/|]", row.get("ncbi_names", "")) if x.strip()]
                add_bridge([n for n in names if n])


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dpv-dir", default=str(DEFAULT_DPV_DIR))
    ap.add_argument("--out", default=str(DEFAULT_OUT))
    ap.add_argument("--img-dir", default=str(DEFAULT_IMG_DIR))
    args = ap.parse_args()

    dpv_dir = Path(args.dpv_dir)
    out_path = Path(args.out)
    img_dir = Path(args.img_dir)
    if not dpv_dir.is_dir():
        print("DPV markdown directory not found: %s" % dpv_dir, file=sys.stderr)
        return 2

    entries: dict[str, dict] = {}
    dup = 0
    for path in sorted(dpv_dir.glob("*.md")):
        ent = parse_file(path, img_dir)
        if not ent or not ent["sections"]:
            print("skip (no sections): %s" % path.name, file=sys.stderr)
            continue
        slug = _slug(ent["species"] or path.stem)
        if slug in entries:
            dup += 1
            slug = "%s-%s" % (slug, ent["dpv_no"] or dup)
        entries[slug] = ent

    load_mapping_aliases(entries)

    n_figs = sum(len(e["figures"]) for e in entries.values())
    n_figs_ok = sum(1 for e in entries.values() for f in e["figures"] if f["exists"])
    out = {
        "meta": {
            "source": "DPVweb — Descriptions of Plant Viruses (Association of Applied Biologists)",
            "source_url": "https://www.dpvweb.net/",
            "license_note": "Descriptions are reproduced verbatim for research/teaching with attribution; "
                            "cite the original DPV author, number and URL.",
            "built": date.today().isoformat(),
            "entries": len(entries),
            "figures": n_figs,
            "figures_available": n_figs_ok,
        },
        "entries": dict(sorted(entries.items())),
    }
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as fh:
        json.dump(out, fh, ensure_ascii=False, indent=1)

    print("DPV entries: %d (duplicate slugs: %d)" % (len(entries), dup))
    print("Sections: %d | figures: %d (%d files present) | refs: %d" % (
        sum(len(e["sections"]) for e in entries.values()), n_figs, n_figs_ok,
        sum(len(e["references"]) for e in entries.values())))
    print("Wrote %s (%.1f MB)" % (out_path, out_path.stat().st_size / 1024 / 1024))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
