#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Fetch CNKI search-result metadata with CloakBrowser (visible window).

CNKI blocks plain HTTP and headless browsers.  A visible CloakBrowser with
``humanize=True`` can load the search page, but CNKI may show a block-puzzle
slider (``/verify/home?captchaType=blockPuzzle``).  This script opens a
persistent profile, waits for you to solve the slider manually, then extracts
the article links and their surrounding row text.

Usage
-----
    python -I scripts/cnki_cloak_fetch.py --query "植物病毒" --pages 2
    python -I scripts/cnki_cloak_fetch.py --query "烟草花叶病毒" --wait 300

The first run creates ``.cloak_cnki_profile/`` in the project root.  Keep that
profile (cookies survive across runs), but never commit it.

Output
------
imports/cnki/cloak_<query>.json   raw rows (title, url, row_text, page)
imports/cnki/cloak_<query>.tsv    title / url / row_text

Notes
-----
* CNKI still owns the content; this only reads public search-result metadata.
* Keep page counts small and the humanize delay on.  Do not bulk-download PDFs.
* Selectors are intentionally broad (article links); if CNKI changes its DOM,
  inspect the JSON row_text and adjust ``article_links()``.
"""
from __future__ import annotations

import argparse
import csv
import json
import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT_DEFAULT = ROOT / "data/imports" / "cnki"
PROFILE_DEFAULT = ROOT / ".cloak_cnki_profile"
CROSSIDS = ("YSTT4HG0,LSTPFY1C,EMRPGLPA,JUP3MUPD,MPMFIG1A,WQ0UVIAA,"
            "BLZOG7CK,PWFIRAGL,NLBO1Z6R,NN3FJMUV")
LINK_SEL = 'a[href*="/kcms2/article/abstract"], a[href*="/kcms/detail/"]'


def build_url(query: str, field: str = "SU", exact: bool = False) -> str:
    """Build a KNS8 search URL.

    ``field`` is CNKI's search field: SU=subject, TI=title, AB=abstract,
    KY=keywords.  ``exact=True`` wraps the term in double quotes; CNKI then
    requires the exact phrase (useful for Latin binomials in AB).
    """
    from urllib.parse import urlencode
    kw = f'"{query}"' if exact else query
    return ("https://kns.cnki.net/kns8s/defaultresult/index?"
            + urlencode({"crossids": CROSSIDS, "korder": field, "kw": kw}))


def has_verify(page) -> bool:
    try:
        return ("/verify/" in (page.url or "")
                or any("/verify/" in (f.url or "") for f in page.frames))
    except Exception:  # noqa: BLE001
        return False


def wait_for_verify(page, timeout: int) -> bool:
    if not has_verify(page):
        return True
    print("\n>>> 如果浏览器窗口里出现滑块，请手动向右拖动完成验证 <<<\n", flush=True)
    start = time.time()
    while time.time() - start < timeout:
        page.wait_for_timeout(2000)
        if not has_verify(page):
            print("verification passed", flush=True)
            return True
        if int(time.time() - start) % 20 == 0:
            print(f"waiting for slider ... {int(time.time() - start)}s", flush=True)
    return False


def row_text(link) -> str:
    try:
        return link.evaluate(
            """e => {
                let p = e;
                for (let i = 0; i < 9 && p; i++) {
                    if (p.tagName === 'TR' || /list|item|result/i.test(p.className || ''))
                        return p.innerText || '';
                    p = p.parentElement;
                }
                return (e.parentElement && e.parentElement.innerText) || '';
            }"""
        )
    except Exception:  # noqa: BLE001
        return ""


def article_links(page) -> list[dict]:
    out: list[dict] = []
    seen: set[str] = set()
    for link in page.query_selector_all(LINK_SEL):
        href = (link.get_attribute("href") or "").strip()
        title = (link.inner_text() or "").strip()
        if not href or not title or href in seen:
            continue
        seen.add(href)
        out.append({"title": title, "url": href, "row_text": row_text(link)})
    return out


def next_page(page) -> bool:
    candidates = [
        "#PageNext", "a.next", ".page-next", "a:has-text('下一页')",
        "li.next a",
    ]
    for sel in candidates:
        try:
            el = page.query_selector(sel)
            if el and el.is_visible() and el.is_enabled():
                el.click()
                page.wait_for_timeout(5000)
                return True
        except Exception:  # noqa: BLE001
            continue
    return False


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--query", required=True, help="CNKI search term, e.g. 植物病毒")
    ap.add_argument("--field", default="SU",
                    choices=("SU", "TI", "AB", "KY"),
                    help="CNKI search field (default: SU=subject)")
    ap.add_argument("--exact", action="store_true",
                    help="wrap the term in quotes for an exact phrase")
    ap.add_argument("--pages", type=int, default=1, help="result pages to read")
    ap.add_argument("--wait", type=int, default=240,
                    help="seconds to wait for manual slider verification")
    ap.add_argument("--profile", default=str(PROFILE_DEFAULT))
    ap.add_argument("--out-dir", default=str(OUT_DEFAULT))
    args = ap.parse_args()

    from cloakbrowser import launch_persistent_context

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    safe = re.sub(r"[^0-9A-Za-z\u4e00-\u9fff]+", "_", args.query)[:40] or "query"

    print(f"profile: {args.profile}", flush=True)
    print(f"query:   {args.query}  field={args.field} exact={args.exact}", flush=True)
    ctx = launch_persistent_context(
        user_data_dir=args.profile,
        headless=False,
        humanize=True,
        locale="zh-CN",
        timezone="Asia/Shanghai",
    )
    page = ctx.pages[0] if ctx.pages else ctx.new_page()
    page.goto(build_url(args.query, args.field, args.exact),
              timeout=60000, wait_until="domcontentloaded")
    page.wait_for_timeout(3000)

    if not wait_for_verify(page, args.wait):
        print("verification not passed; close and re-run when you can solve the slider",
              flush=True)
        ctx.close()
        return 2

    records: list[dict] = []
    for page_no in range(1, max(1, args.pages) + 1):
        page.wait_for_timeout(3000)
        rows = article_links(page)
        for r in rows:
            r["page"] = page_no
            r["query"] = args.query
        records.extend(rows)
        print(f"page {page_no}: {len(rows)} article links", flush=True)
        if page_no < args.pages and not next_page(page):
            print("no next-page control found; stop", flush=True)
            break
        page.wait_for_timeout(2500)

    # dedupe
    seen: set[str] = set()
    uniq = []
    for r in records:
        key = r["url"] or r["title"]
        if key in seen:
            continue
        seen.add(key)
        uniq.append(r)

    json_path = out_dir / f"cloak_{safe}.json"
    tsv_path = out_dir / f"cloak_{safe}.tsv"
    json_path.write_text(json.dumps({
        "query": args.query,
        "generated": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "count": len(uniq),
        "records": uniq,
    }, ensure_ascii=False, indent=1), encoding="utf-8")
    with open(tsv_path, "w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh, delimiter="\t")
        w.writerow(["title", "url", "page", "row_text"])
        for r in uniq:
            w.writerow([r["title"], r["url"], r["page"],
                        r["row_text"].replace("\t", " ")])
    print(f"saved {len(uniq)} records -> {json_path}", flush=True)
    ctx.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
