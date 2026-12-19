#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
scripts/fetch_eppo_extras.py

抓取 EPPO taxon 除 datasheet 外的所有页签，供 /taxa 种页 EPPO 分页使用：

    /taxon/{CODE}                  Overview
    /taxon/{CODE}/distribution     Distribution
    /taxon/{CODE}/hosts            Host plants
    /taxon/{CODE}/pathwayshosts    Host commodities
    /taxon/{CODE}/vectors          Vectors
    /taxon/{CODE}/categorization   Categorization
    /taxon/{CODE}/reporting        Reporting
    /taxon/{CODE}/photos           Photos
    /taxon/{CODE}/documents        Documents
    /taxon/{CODE}/eppolinks        EPPO links

只抓已经落到 /taxa 种页的 EPPO codes（从 ``data/site/taxa/species/*.json`` 读取）；
先抓 Overview 并从其菜单发现该 taxon 实际存在的页签，再抓这些页签。
HTML 缓存在 ``src/tools/control_detection/data/eppo_extra_cache/{code}/{page}.html``，
可断点续跑。输出：

    data/site/eppo_extras/{CODE}.json    每个 code 一个文件
    data/site/taxa/eppo_sections.tsv     每个 code 有哪些页签（审计）

用法
----
    python scripts/fetch_eppo_extras.py
    python scripts/fetch_eppo_extras.py --workers 4 --delay 0.08
    python scripts/fetch_eppo_extras.py --only-code GVA000
"""
from __future__ import annotations

import argparse
import csv
import json
import re
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date
from pathlib import Path

import requests
from bs4 import BeautifulSoup

ROOT = Path(__file__).resolve().parents[1]
SPECIES = ROOT / "data" / "site" / "taxa" / "species"
EXTRAS_DIR = ROOT / "data" / "site" / "eppo_extras"
AUDIT = ROOT / "data" / "site" / "taxa" / "eppo_sections.tsv"
TREE = ROOT / "data" / "site" / "eppo_taxonomy.json"
CACHE = ROOT / "src/tools/control_detection" / "data" / "eppo_extra_cache"
BASE = "https://gd.eppo.int"
UA = ("plant-virus-db-pipeline/1.0 (academic research; plant virus database; "
      "contact: pipeline@example.org)")

PAGES = {
    "overview": ("", ("Overview",)),
    "distribution": ("distribution", ("Distribution",)),
    "hosts": ("hosts", ("Hosts",)),
    "pathwayshosts": ("pathwayshosts", ("Host Commodities", "Host commodities")),
    "vectors": ("vectors", ("Vectors",)),
    "categorization": ("categorization", ("Categorization",)),
    "reporting": ("reporting", ("Reporting Service articles", "Reporting")),
    "photos": ("photos", ("Photos",)),
    "documents": ("documents", ("Associated EPPO Standards", "Documents")),
    "eppolinks": ("eppolinks", ("Links to other EPPO databases", "EPPO links")),
}
SECTION_COLUMNS = ["overview", "distribution", "hosts", "pathwayshosts", "vectors",
                   "categorization", "reporting", "photos", "documents", "eppolinks"]
MAX_TABLE_ROWS = 400
ALLOWED_TAGS = {
    "p", "ul", "ol", "li", "strong", "b", "em", "i", "br", "table",
    "thead", "tbody", "tr", "td", "th", "sup", "sub", "blockquote",
}
_SESSION = requests.Session()
_SESSION.headers.update({"User-Agent": UA})


def used_codes() -> list[str]:
    codes = set()
    for path in SPECIES.glob("*.json"):
        try:
            page = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            continue
        eppo = page.get("eppo") or {}
        code = (eppo.get("code") or "").strip()
        if re.fullmatch(r"[A-Z0-9]{4,8}", code):
            codes.add(code)
    return sorted(codes)


def tree_names() -> dict[str, str]:
    if not TREE.exists():
        return {}
    data = json.loads(TREE.read_text(encoding="utf-8"))
    return {node.get("eppocode"): node.get("title") for node in data.get("nodes") or []
            if node.get("eppocode")}


def fetch_page(code: str, page: str, subpath: str, delay: float) -> dict:
    dest = CACHE / code / (page + ".html")
    if dest.exists() and dest.stat().st_size > 0:
        return {"code": code, "page": page, "status": "cached"}
    url = "%s/taxon/%s/%s" % (BASE, code, subpath)
    last = ""
    for attempt in range(3):
        try:
            time.sleep(delay)
            resp = _SESSION.get(url, timeout=40)
            if resp.status_code == 200 and "Database Exception" not in resp.text:
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(resp.content)
                return {"code": code, "page": page, "status": "fetched"}
            last = "http_%d" % resp.status_code
        except Exception as exc:  # pragma: no cover - network
            last = str(exc)
        time.sleep(0.8 * (attempt + 1))
    return {"code": code, "page": page, "status": "failed", "error": last}


def menu_pages(html: str, code: str) -> list[str]:
    soup = BeautifulSoup(html, "html.parser")
    found = set()
    for a in soup.find_all("a", href=True):
        href = a["href"]
        match = re.match(r"/taxon/%s/([A-Za-z0-9_-]+)/?$" % re.escape(code), href)
        if not match:
            continue
        page = match.group(1)
        if page in PAGES and page != "overview":
            found.add(page)
    return sorted(found)


def clean_html(node) -> str:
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
    return html


def main_content(soup: BeautifulSoup, code: str = ""):
    """返回去掉顶部菜单/工具栏后的正文容器。"""
    container = soup.find("div", class_="content") or soup
    menu = None
    for h4 in container.find_all("h4"):
        if h4.get_text(" ", strip=True) == "Menu":
            menu = h4
            break
    if menu:
        widget = menu.find_parent("div", class_="widget") or menu.parent
        if widget:
            widget.decompose()
        else:
            menu.decompose()
    for h4 in container.find_all("h4"):
        if h4.get_text(" ", strip=True) == "Tools":
            widget = h4.find_parent("div", class_="widget") or h4.parent
            if widget:
                widget.decompose()
            else:
                h4.decompose()
    if code:
        pattern = re.compile(r"^/taxon/%s(?:/|$)" % re.escape(code))
        for a in list(container.find_all("a", href=True)):
            if pattern.match(a["href"]):
                li = a.find_parent("li")
                (li or a).decompose()
    for h2 in container.find_all("h2"):
        h2.decompose()
    return container


def table_payload(node) -> dict | None:
    rows = []
    header = []
    for tr in node.find_all("tr"):
        cells = tr.find_all(["th", "td"])
        if not cells:
            continue
        values = [c.get_text(" ", strip=True) for c in cells]
        if not header:
            header = values
            continue
        rows.append(values)
        if len(rows) >= MAX_TABLE_ROWS:
            break
    if not rows:
        return None
    # EPPO tables start with an empty expand/arrow column.
    if header and not header[0]:
        header = header[1:]
        cleaned = []
        for row in rows:
            if len(row) <= 1:
                cleaned.append(row)  # continent/country group heading
            else:
                cleaned.append(row[1:])
        rows = cleaned
    # Citation rows inside host/vector tables begin with "* Author..."
    rows = [row for row in rows
            if not (row and row[0].lstrip().startswith("*"))]
    # Drop trailing/empty-header utility columns (e.g. EPPO "view..." links)
    drop = {idx for idx, name in enumerate(header) if not name}
    if drop:
        header = [name for idx, name in enumerate(header) if idx not in drop]
        rows = [[value for idx, value in enumerate(row) if idx not in drop]
                for row in rows]
    if not rows:
        return None
    return {"headers": header, "rows": rows}


def parse_text_tables(nodes) -> dict:
    tables = []
    text_bits = []
    for node in nodes:
        if getattr(node, "name", None) == "table":
            table = table_payload(node)
            if table:
                tables.append(table)
            continue
        for table_node in node.find_all("table") if hasattr(node, "find_all") else []:
            table = table_payload(table_node)
            if table:
                tables.append(table)
        for p in node.find_all(["p", "li"]) if hasattr(node, "find_all") else []:
            text = p.get_text(" ", strip=True)
            if text and len(text_bits) < 80:
                text_bits.append(text)
    return {"tables": tables, "text": text_bits}


def parse_photos(nodes) -> list[dict]:
    photos = []
    seen = set()
    for node in nodes:
        anchors = node.find_all("a", href=True) if hasattr(node, "find_all") else []
        for a in anchors:
            href = a["href"]
            if "/pics/" not in href:
                continue
            img = a.find("img")
            thumb = (img.get("src") if img else "") or ""
            full = href if href.startswith("http") else BASE + href
            thumb_url = thumb if thumb.startswith("http") else BASE + thumb
            caption = a.parent.get_text(" ", strip=True) if a.parent else ""
            key = full
            if key in seen:
                continue
            seen.add(key)
            photos.append({"thumb": thumb_url, "full": full, "caption": caption[:300]})
    return photos


def parse_links(nodes) -> list[dict]:
    out = []
    seen = set()
    for node in nodes:
        anchors = node.find_all("a", href=True) if hasattr(node, "find_all") else []
        for a in anchors:
            href = a["href"]
            text = a.get_text(" ", strip=True)
            if not text or href.startswith("#"):
                continue
            if href.startswith("/"):
                if href.startswith(("/search", "/user/", "/standards/PP", "/photos/",
                                    "/reporting/", "/country/", "/rppo/", "/datasheets/",
                                    "/PPPUse/", "/contact", "/sitemap", "/taxon/")):
                    continue
                href = BASE + href
            elif "pra.eppo.int" not in href and "eppo.int" not in href:
                continue
            if href in seen:
                continue
            seen.add(href)
            out.append({"text": text[:200], "url": href})
            if len(out) >= 40:
                return out
    return out


def build_code_extras(code: str) -> dict:
    code_dir = CACHE / code
    extra = {}
    overview_path = code_dir / "overview.html"
    if overview_path.exists():
        soup = BeautifulSoup(overview_path.read_text(encoding="utf-8", errors="replace"),
                             "html.parser")
        container = main_content(soup, code)
        html = clean_html(container)
        if html:
            extra["overview_html"] = html

    for page, (subpath, titles) in PAGES.items():
        if page == "overview":
            continue
        path = code_dir / (page + ".html")
        if not path.exists():
            continue
        soup = BeautifulSoup(path.read_text(encoding="utf-8", errors="replace"),
                             "html.parser")
        container = main_content(soup, code)
        if page == "photos":
            photos = parse_photos([container])
            if photos:
                extra["photos"] = photos
        elif page == "eppolinks":
            links = parse_links([container])
            if links:
                extra["eppolinks"] = links
        else:
            parsed = parse_text_tables([container])
            if parsed["tables"] or parsed["text"]:
                extra[page] = parsed
    return extra


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--delay", type=float, default=0.08)
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--only-code", default="")
    args = parser.parse_args()

    codes = used_codes()
    if args.only_code:
        codes = [args.only_code]
    if args.limit:
        codes = codes[:args.limit]
    CACHE.mkdir(parents=True, exist_ok=True)
    print("codes: %d" % len(codes), flush=True)

    # Phase 1: overview pages (needed to discover menus)
    counts: dict[str, int] = {}
    failures = []
    with ThreadPoolExecutor(max_workers=max(1, args.workers)) as pool:
        futures = [pool.submit(fetch_page, code, "overview", "", args.delay)
                   for code in codes]
        for fut in as_completed(futures):
            result = fut.result()
            status = result.get("status", "error")
            counts[status] = counts.get(status, 0) + 1
            if status == "failed":
                failures.append(result)
    print("overview:", counts, flush=True)

    # Phase 2: every menu page that actually exists for each code
    jobs = []
    for code in codes:
        path = CACHE / code / "overview.html"
        if not path.exists():
            continue
        pages = menu_pages(path.read_text(encoding="utf-8", errors="replace"), code)
        jobs.extend((code, page) for page in pages)
    print("menu pages: %d" % len(jobs), flush=True)

    counts = {}
    with ThreadPoolExecutor(max_workers=max(1, args.workers)) as pool:
        futures = {
            pool.submit(fetch_page, code, page, PAGES[page][0], args.delay): (code, page)
            for code, page in jobs
        }
        for i, fut in enumerate(as_completed(futures), 1):
            result = fut.result()
            status = result.get("status", "error")
            counts[status] = counts.get(status, 0) + 1
            if status == "failed":
                failures.append(result)
            if i % 200 == 0 or i == len(futures):
                print("  %d/%d %s" % (i, len(futures), counts), flush=True)

    (CACHE / "_failures.json").write_text(
        json.dumps(failures, ensure_ascii=False, indent=1), encoding="utf-8")

    # Phase 3: extract per-code JSON + audit
    names = tree_names()
    EXTRAS_DIR.mkdir(parents=True, exist_ok=True)
    audit_rows = []
    section_counts = {key: 0 for key in SECTION_COLUMNS}
    written = 0
    for code in codes:
        extra = build_code_extras(code)
        if not extra:
            continue
        (EXTRAS_DIR / (code + ".json")).write_text(
            json.dumps(extra, ensure_ascii=False, separators=(",", ":")),
            encoding="utf-8")
        written += 1
        row = {"code": code, "name": names.get(code, "")}
        for key in SECTION_COLUMNS:
            present = 1 if ((key == "overview" and extra.get("overview_html"))
                            or extra.get(key)) else 0
            row[key] = present
            section_counts[key] += present
        audit_rows.append(row)

    with AUDIT.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=["code", "name"] + SECTION_COLUMNS,
                                delimiter="\t", lineterminator="\n")
        writer.writeheader()
        writer.writerows(audit_rows)

    print("extras files: %d, failures: %d" % (written, len(failures)))
    print("sections:", section_counts)
    print("audit:", AUDIT)


if __name__ == "__main__":
    main()
