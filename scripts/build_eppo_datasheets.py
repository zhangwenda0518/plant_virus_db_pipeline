#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
scripts/build_eppo_datasheets.py

把 ``src/tools/control_detection/data/datasheet_cache/*.html``（EPPO Global Database
datasheet 本地缓存）解析成结构化 JSON，供 /taxa 种级页的 EPPO 页签使用。

输出
----
``data/site/eppo_datasheets.json``::

    {
      "meta": {"codes": 123, "with_sections": ..., "generated": ...},
      "entries": {
        "ACLSV0": {
          "code", "name", "taxonomic_position", "other_names": [...],
          "url", "sections": [{"title": "HOSTS", "html": "..."}],
          "references_count": 42
        }
      }
    }

只保留 EPPO datasheet 正文的 8 个标准小节；REFERENCES 保留正文，
"How to cite this datasheet?" / "Datasheet history" 丢弃。

用法
----
    python scripts/build_eppo_datasheets.py
    python scripts/build_eppo_datasheets.py --cache-dir ... --out ...
"""
from __future__ import annotations

import argparse
import json
import re
from datetime import date
from pathlib import Path

from bs4 import BeautifulSoup

ROOT = Path(__file__).resolve().parents[1]
CACHE = ROOT / "src/tools/control_detection" / "data" / "datasheet_cache"
OUT = ROOT / "data" / "site" / "eppo_datasheets.json"
BASE = "https://gd.eppo.int"

SECTION_TITLES = {
    "IDENTITY", "HOSTS", "GEOGRAPHICAL DISTRIBUTION", "BIOLOGY",
    "DETECTION AND IDENTIFICATION", "PATHWAYS FOR MOVEMENT",
    "PEST SIGNIFICANCE", "PHYTOSANITARY MEASURES", "REFERENCES",
    "ACKNOWLEDGEMENTS",
}
SKIP_TITLES = {"HOW TO CITE THIS DATASHEET?", "DATASHEET HISTORY"}
ALLOWED_TAGS = {
    "p", "ul", "ol", "li", "strong", "b", "em", "i", "br", "table",
    "thead", "tbody", "tr", "td", "th", "sup", "sub", "blockquote",
}
_DATE_SUFFIX_RE = re.compile(r"\s+\d{4}-\d{2}-\d{2}\s*$")


def clean_section_html(node) -> str:
    """只保留正文标签，去掉脚本/图片/表单/事件属性。"""
    soup = BeautifulSoup(str(node), "html.parser")
    for tag in soup.find_all(["script", "style", "img", "iframe", "form",
                              "input", "button", "svg", "video", "audio"]):
        tag.decompose()
    for tag in soup.find_all(True):
        if tag.name not in ALLOWED_TAGS:
            tag.unwrap()
            continue
        for attr in list(tag.attrs):
            if attr not in ("colspan", "rowspan"):
                del tag[attr]
    html = str(soup)
    html = re.sub(r"\s+", " ", html).strip()
    html = re.sub(r"<p>\s*</p>", "", html)
    return html


def section_title(raw: str) -> str:
    text = _DATE_SUFFIX_RE.sub("", raw or "").strip()
    text = re.sub(r"\s+N/?A\s*$", "", text, flags=re.I).strip()
    return text.upper()


def parse_identity(text: str) -> dict:
    info = {"preferred_name": "", "taxonomic_position": "", "other_names": []}
    m = re.search(r"Preferred name:\s*(.+?)\s*Taxonomic position:", text, re.S)
    if m:
        info["preferred_name"] = re.sub(r"\s+", " ", m.group(1)).strip()
    m = re.search(r"Taxonomic position:\s*(.+?)(?:\s*Other scientific names:|$)", text, re.S)
    if m:
        info["taxonomic_position"] = re.sub(r"\s+", " ", m.group(1)).strip()
    m = re.search(r"Other scientific names:\s*(.+)$", text, re.S)
    if m:
        raw = re.split(r"view more|Notes on taxonomy|EPPO Categorization|Common names",
                       m.group(1), maxsplit=1, flags=re.I)[0]
        names = re.split(r"\s*,\s*", re.sub(r"\s+", " ", raw).strip())
        info["other_names"] = [
            n.strip() for n in names
            if n.strip() and len(n.strip()) <= 80
            and not re.search(r"^(view more|notes on|eppo)", n.strip(), re.I)
        ]
    return info


def parse_datasheet(path: Path) -> dict | None:
    code = path.stem
    raw = path.read_text(encoding="utf-8", errors="replace")
    soup = BeautifulSoup(raw, "html.parser")
    title_node = soup.find("h1", class_="title")
    if not title_node:
        return None
    title = title_node.get_text(" ", strip=True)
    if not title.lower().startswith("eppo datasheet"):
        return None
    name = re.sub(r"^EPPO Datasheet:\s*", "", title, flags=re.I).strip()

    sections: list[dict] = []
    identity = {"preferred_name": name, "taxonomic_position": "", "other_names": []}
    refs_count = 0
    for h3 in soup.find_all("h3"):
        title_raw = h3.get_text(" ", strip=True)
        heading = section_title(title_raw)
        if heading in SKIP_TITLES:
            continue
        if heading not in SECTION_TITLES:
            continue
        blocks = []
        for sib in h3.next_siblings:
            if getattr(sib, "name", None) == "h3":
                break
            if not getattr(sib, "name", None):
                continue
            html = clean_section_html(sib)
            if html:
                blocks.append(html)
        if not blocks:
            continue
        html = "\n".join(blocks)
        if heading == "IDENTITY":
            ident_text = BeautifulSoup(html, "html.parser").get_text(" ", strip=True)
            identity = parse_identity(ident_text)
            identity["preferred_name"] = identity["preferred_name"] or name
        if heading == "REFERENCES":
            refs_count = len(re.findall(r"\(\d{4}[a-z]?\)", BeautifulSoup(html, "html.parser").get_text(" ")))
        sections.append({"title": heading, "html": html})

    return {
        "code": code,
        "name": identity.get("preferred_name") or name,
        "taxonomic_position": identity.get("taxonomic_position", ""),
        "other_names": identity.get("other_names", []),
        "url": "%s/taxon/%s/datasheet" % (BASE, code),
        "sections": sections,
        "references_count": refs_count,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--cache-dir", default=str(CACHE))
    parser.add_argument("--out", default=str(OUT))
    args = parser.parse_args()
    cache = Path(args.cache_dir)
    out = Path(args.out)

    entries = {}
    skipped = []
    for path in sorted(cache.glob("*.html")):
        try:
            entry = parse_datasheet(path)
        except Exception as exc:  # pragma: no cover - malformed cache
            skipped.append({"code": path.stem, "error": str(exc)})
            continue
        if entry:
            entries[entry["code"]] = entry

    payload = {
        "meta": {
            "generated": date.today().isoformat(),
            "source": "EPPO Global Database datasheets",
            "source_url": BASE + "/datasheets/",
            "license_note": "EPPO datasheet content reproduced for research/teaching with attribution; cite EPPO.",
            "codes": len(entries),
            "with_sections": sum(1 for e in entries.values() if e["sections"]),
            "skipped": skipped,
        },
        "entries": entries,
    }
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    print("EPPO datasheets: %d codes, %d with sections -> %s" % (
        len(entries), payload["meta"]["with_sections"], out))


if __name__ == "__main__":
    main()
