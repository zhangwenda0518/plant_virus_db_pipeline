#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
scripts/fetch_dpv_missing.py

补齐 DPVweb 官方编号与本地 ``src/knowledge/rag/databases/dpv_md/`` 镜像的差额。

- 官方编号表：https://www.dpvweb.net/dpv/number-index
- 本地已有编号：data/site/dpv_descriptions.json
- 对每个缺口抓 ``/dpv/showdpv/?dpvno=N``，转成与现有 dpv_md 同结构的 Markdown；
  图片存到 ``src/knowledge/rag/pv_rag/rag-db/dpv_database/images/`` 和
  ``data/site/dpv_images/``。
- 已存在的 ``*_DPV<N>.md`` 会跳过；服务器 500 的编号记录后继续。

注意：补的是**旧版描述**（同物种已有新版时）以及官方新增编号；DPV 的
group/family/genus 页面也会被抓下来，但 build_taxa_species 不会把它们挂到种页。

用法
----
    python scripts/fetch_dpv_missing.py
    python scripts/fetch_dpv_missing.py --dry-run
    python scripts/fetch_dpv_missing.py --only 66
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
from pathlib import Path
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup, NavigableString

ROOT = Path(__file__).resolve().parents[1]
DPV_MD = ROOT / "src/knowledge/rag" / "databases" / "dpv_md"
DPV_JSON = ROOT / "data" / "site" / "dpv_descriptions.json"
IMG_DIRS = [
    ROOT / "src/knowledge/rag" / "pv_rag" / "rag-db" / "dpv_database" / "images",
    ROOT / "data" / "site" / "dpv_images",
]
BASE = "https://www.dpvweb.net"
NUMBER_INDEX = BASE + "/dpv/number-index"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0 Safari/537.36 pvdb-dpv-fetch")


def norm(value: str) -> str:
    text = str(value or "").lower()
    text = re.sub(r"\([^)]*\)", " ", text)
    text = re.sub(r"[^a-z0-9]+", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def safe_name(value: str) -> str:
    text = re.sub(r"[^A-Za-z0-9]+", "_", str(value or "")).strip("_")
    return text or "dpv_entry"


def inline_md(node) -> str:
    parts: list[str] = []
    for child in node.children:
        if isinstance(child, NavigableString):
            parts.append(str(child))
        elif child.name in ("i", "em"):
            parts.append("*" + inline_md(child).strip() + "*")
        elif child.name in ("b", "strong"):
            parts.append("**" + inline_md(child).strip() + "**")
        elif child.name == "br":
            parts.append("\n")
        elif child.name in ("script", "style"):
            continue
        else:
            parts.append(inline_md(child))
    text = "".join(parts).replace("\xa0", " ")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def section_text(start, stop_ids: set[str]) -> str:
    """收集 h3 之后到下一个 h3 之前的块文本。"""
    chunks: list[str] = []
    for sib in start.next_siblings:
        if getattr(sib, "name", None) == "h3":
            break
        if not getattr(sib, "name", None):
            continue
        if sib.name in ("ul", "ol"):
            for li in sib.find_all("li", recursive=False):
                text = inline_md(li)
                if text:
                    chunks.append("- " + text)
        elif sib.name == "table":
            for tr in sib.find_all("tr"):
                cells = [inline_md(td) for td in tr.find_all(["td", "th"])]
                if any(cells):
                    chunks.append(" | ".join(cells))
        else:
            text = inline_md(sib)
            if text:
                chunks.append(text)
    return "\n\n".join(chunks).strip()


def download(session: requests.Session, url: str, dest: Path) -> bool:
    if dest.exists() and dest.stat().st_size > 0:
        return True
    try:
        resp = session.get(url, timeout=30)
        if resp.status_code != 200 or not resp.content:
            return False
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(resp.content)
        return True
    except Exception as exc:  # pragma: no cover - network
        print("  image failed:", url, exc)
        return False


def fetch_one(session: requests.Session, num: int, dry_run: bool) -> dict | None:
    url = "%s/dpv/showdpv/?dpvno=%d" % (BASE, num)
    resp = session.get(url, timeout=40)
    if resp.status_code != 200 or "Database Exception" in resp.text:
        return {"dpv_no": num, "status": "http_%d" % resp.status_code, "url": url}
    soup = BeautifulSoup(resp.text, "html.parser")

    meta_line = ""
    for h3 in soup.find_all("h3"):
        text = h3.get_text(" ", strip=True)
        if text.upper().startswith("DPV NO"):
            meta_line = text
            break
    if not meta_line:
        return {"dpv_no": num, "status": "no_meta", "url": url}

    family = genus = species = acronym = ""
    for h5 in soup.find_all("h5"):
        text = h5.get_text(" ", strip=True)
        if text.lower().startswith("family:"):
            family = text.split(":", 1)[1].strip()
        elif text.lower().startswith("genus:"):
            genus = text.split(":", 1)[1].strip()
        elif text.lower().startswith("species:"):
            raw = text.split(":", 1)[1].strip()
            if "|" in raw:
                left, right = raw.split("|", 1)
                species = left.strip()
                m = re.search(r"acronym\s*:\s*(.+)", right, re.I)
                acronym = m.group(1).strip() if m else ""
            else:
                species = raw

    title = ""
    h1 = soup.find("h1")
    if h1:
        title = h1.get_text(" ", strip=True)
    species = species or title

    # 作者：Contents 之前的 strong 段落
    authors: list[str] = []
    contents = soup.find("h2", string=lambda t: t and "Contents" in t)
    node = h1
    if node:
        for sib in node.next_siblings:
            if contents and sib is contents:
                break
            if getattr(sib, "name", None) == "h2":
                break
            if getattr(sib, "name", None) == "p":
                strong = sib.find("strong")
                if strong:
                    name = strong.get_text(" ", strip=True)
                    if name and name not in authors:
                        authors.append(name)

    # 正文小节
    sections: list[str] = []
    for h3 in soup.find_all("h3"):
        sid = (h3.get("id") or "").strip().lower()
        title_text = h3.get_text(" ", strip=True)
        if not sid or sid in ("figs", "ref"):
            continue
        if sid == "intro" or title_text.lower() in {
                "introduction", "main diseases", "geographical distribution",
                "host range and symptomatology", "strains", "transmission by vectors",
                "transmission through seed", "transmission by grafting",
                "transmission by dodder", "serology", "nucleic acid hybridization",
                "relationships", "stability in sap", "purification",
                "properties of particles", "particle structure", "particle composition",
                "properties of infective nucleic acid", "molecular structure",
                "genome properties", "satellite", "relations with cells and tissues",
                "ecology and control", "notes", "acknowledgements"}:
            body = section_text(h3, {"figs", "ref"})
            if body:
                sections.append((title_text, body))

    # 图
    figures: list[tuple[str, str]] = []  # (filename, caption)
    figs_h3 = soup.find("h3", id="figs")
    if figs_h3:
        gallery = figs_h3.find_next("div", class_="dpv-gallery") or figs_h3
        for item in gallery.select(".dpv-image"):
            link = item.find("a", href=True)
            img = item.find("img", src=True)
            href = (link or {}).get("href") if link else None
            src = (img or {}).get("src") if img else None
            path = href or src
            if not path:
                continue
            filename = Path(path).name
            cap = item.find("p")
            caption = inline_md(cap) if cap else ""
            if not dry_run:
                for img_dir in IMG_DIRS:
                    download(session, urljoin(BASE, path), img_dir / filename)
            figures.append((filename, caption))

    # 参考文献
    refs: list[str] = []
    ref_h3 = soup.find("h3", id="ref")
    if ref_h3:
        for sib in ref_h3.next_siblings:
            if getattr(sib, "name", None) == "h3":
                break
            if getattr(sib, "name", None) in ("ol", "ul"):
                for li in sib.find_all("li"):
                    text = inline_md(li)
                    if text:
                        refs.append(text)
                break

    if not dry_run:
        out_name = "%s_DPV%d.md" % (safe_name(species or title), num)
        out_path = DPV_MD / out_name
        if out_path.exists() and out_path.stat().st_size > 0:
            return {"dpv_no": num, "status": "exists", "path": str(out_path)}
        lines = ["## Details of DPV and References", "", "### " + meta_line, ""]
        if family:
            lines += ["##### Family: " + family, ""]
        if genus:
            lines += ["##### Genus: " + genus, ""]
        species_line = "##### Species: " + (species or title)
        if acronym:
            species_line += " | Acronym: " + acronym
        lines += [species_line, "", "# " + (title or species), ""]
        if authors:
            lines += ["**" + ", ".join(authors) + "**", ""]
        for heading, body in sections:
            lines += ["### " + heading, "", body, ""]
        if figures:
            lines += ["### Figures", ""]
            for filename, caption in figures:
                lines += ["![%s](../images/%s)" % (caption.replace("]", ")"), filename), ""]
                if caption:
                    lines += [caption, ""]
        if refs:
            lines += ["### References", ""]
            for i, ref in enumerate(refs, 1):
                lines.append("%d. %s" % (i, ref))
            lines.append("")
        out_path.write_text("\n".join(lines), encoding="utf-8")
        return {"dpv_no": num, "status": "fetched", "path": str(out_path),
                "sections": len(sections), "figures": len(figures), "refs": len(refs)}
    return {"dpv_no": num, "status": "dry", "sections": len(sections),
            "figures": len(figures), "refs": len(refs)}


def official_numbers(session: requests.Session) -> dict[int, str]:
    resp = session.get(NUMBER_INDEX, timeout=40)
    resp.raise_for_status()
    soup = BeautifulSoup(resp.text, "html.parser")
    out: dict[int, str] = {}
    for tr in soup.find_all("tr"):
        cells = tr.find_all("td")
        if len(cells) < 2:
            continue
        m = re.match(r"\s*(\d+)\s*$", cells[0].get_text(" ", strip=True))
        if not m:
            continue
        link = cells[1].find("a")
        out[int(m.group(1))] = (link or cells[1]).get_text(" ", strip=True)
    return out


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--only", type=int, default=0, help="只抓一个编号")
    parser.add_argument("--delay", type=float, default=0.5)
    args = parser.parse_args()

    session = requests.Session()
    session.headers.update({"User-Agent": UA})
    official = official_numbers(session)
    local = json.loads(DPV_JSON.read_text(encoding="utf-8"))["entries"]
    have = {int(e["dpv_no"]) for e in local.values() if str(e.get("dpv_no", "")).isdigit()}
    missing = sorted(set(official) - have)
    if args.only:
        missing = [args.only] if args.only not in have else []
    print("official %d, local %d, missing %d" % (len(official), len(have), len(missing)))

    counts: dict[str, int] = {}
    failures = []
    for i, num in enumerate(missing, 1):
        print("[%d/%d] DPV %d %s" % (i, len(missing), num, official.get(num, "")))
        try:
            result = fetch_one(session, num, args.dry_run)
        except Exception as exc:
            result = {"dpv_no": num, "status": "error", "error": str(exc)}
        status = (result or {}).get("status", "error")
        counts[status] = counts.get(status, 0) + 1
        if status in ("error", "http_500", "no_meta"):
            failures.append(result)
            print("  !!", status, (result or {}).get("error", ""))
        else:
            print("  ->", status, (result or {}).get("path", ""))
        time.sleep(args.delay)

    print("summary:", counts)
    if failures:
        print("unavailable:")
        for item in failures:
            print("  DPV %s %s (%s)" % (item.get("dpv_no"), official.get(item.get("dpv_no"), ""),
                                       item.get("status")))


if __name__ == "__main__":
    main()
