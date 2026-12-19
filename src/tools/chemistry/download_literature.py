#!/usr/bin/env python
"""Download cited papers and their supplementary files with a real browser.

For every DOI behind a literature compound code, open the publisher landing
page in Chromium (headful; many publishers block headless clients), collect
PDF / supplementary-material links, and save them under
``.cache/litdownload/<doi-slug>/``.  Files are untrusted input: they are only
parsed later by ``parse_literature_downloads.py`` in a separate process.

Usage
-----
    python src/tools/chemistry/download_literature.py --limit 20
    python src/tools/chemistry/download_literature.py --only 10.3390/molecules28052179
    python src/tools/chemistry/download_literature.py            # all DOIs, resumable

State: .cache/litdownload/index.json (per-DOI status, resumable).
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
import urllib.parse
from collections import Counter
from pathlib import Path

from playwright.sync_api import Error as PWError, TimeoutError as PWTimeout, sync_playwright

ROOT = Path(__file__).resolve().parents[1].parent.parent
DATA = ROOT / "data" / "site"
CACHE = ROOT / ".cache" / "litdownload"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")

SI_HINTS = re.compile(
    r"(supplement|supporting|suppl|/s1\b|_si\b|esm|mmc\d|additional[-_ ]?file|"
    r"mediaobjects|downloadsupplement|suppl_file)", re.I)
FILE_EXT = re.compile(r"\.(pdf|docx?|xlsx?|zip|csv|txt|html?)(\?|$)", re.I)
PDF_PATH = re.compile(r"(\.pdf(\?|$)|/pdf(/|\?|$)|doi/pdf|article-pdf|pdfft|"
                      r"/pdf\?|citation_pdf_url)", re.I)


def is_pdf_url(u: str) -> bool:
    return bool(PDF_PATH.search(u.split("#")[0]))
BLOCK_TITLES = ("just a moment", "access denied", "403 forbidden", "attention required",
                "security check", "are you a robot", "captcha")


def slug(doi: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "_", doi.lower())[:120]


def collect_links(html: str, base_url: str) -> tuple[list[str], list[str]]:
    urls = set()
    for m in re.finditer(r'(?:href|src|data-url|content)=["\']([^"\']+)["\']', html, re.I):
        u = m.group(1).replace("&amp;", "&").strip()
        if not u or u.startswith(("#", "javascript:", "mailto:")):
            continue
        urls.add(urllib.parse.urljoin(base_url, u))
    si, pdf = [], []
    for u in urls:
        low = u.lower()
        if not low.startswith("http"):
            continue
        if SI_HINTS.search(low) and (FILE_EXT.search(low) or "suppl" in low or "/s1" in low
                                     or "mediaobjects" in low or "mmc" in low):
            si.append(u)
        elif is_pdf_url(u):
            pdf.append(u)
    # MDPI-style SI path, even when the link text is just "Supplementary Materials"
    if "mdpi.com" in base_url:
        m = re.search(r"mdpi\.com/(\d{4}-\d{3}[\dXx])/(\d+)/(\d+)/(\d+)", base_url)
        if m:
            si.append(f"https://www.mdpi.com/article/{m.group(1)}/{m.group(2)}/{m.group(3)}/{m.group(4)}/s1")
    return list(dict.fromkeys(si)), list(dict.fromkeys(pdf))


def save_download(page, url: str, dest: Path, timeout: int = 15000) -> str | None:
    """Navigate to a URL that triggers a download; fall back to in-page fetch."""
    events = []
    dl_page = page.context.new_page()
    dl_page.on("download", lambda d: events.append(d))
    try:
        try:
            dl_page.goto(url, timeout=timeout, wait_until="domcontentloaded")
        except PWError as exc:
            if "Download is starting" not in str(exc):
                pass
        for _ in range(14):
            if events:
                break
            dl_page.wait_for_timeout(500)
        if events:
            d = events[0]
            dest.parent.mkdir(parents=True, exist_ok=True)
            d.save_as(str(dest))
            return d.suggested_filename or dest.name
        # fallback 1: Playwright request context (shares cookies, no CORS)
        try:
            r = dl_page.context.request.get(url, timeout=timeout,
                                            headers={"Referer": url})
            if r.status == 200:
                data = r.body()
                if data[:4] == b"%PDF" or data[:2] == b"PK" or data[:2] == bytes.fromhex("1f8b"):
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    dest.write_bytes(data)
                    return dest.name
        except Exception:
            pass
        # fallback 2: same-origin fetch inside the page (Cloudflare-friendly)
        try:
            res = dl_page.evaluate(
                """async (u) => { const r = await fetch(u, {credentials:'include'});
                   const b = await r.arrayBuffer(); const a = new Uint8Array(b);
                   let s=''; const CH=0x8000;
                   for (let i=0;i<a.length;i+=CH) s+=String.fromCharCode.apply(null,a.subarray(i,i+CH));
                   return {status:r.status, ct:r.headers.get('content-type'), b64:btoa(s)}; }""", url)
            if res and res.get("status") == 200:
                import base64
                data = base64.b64decode(res["b64"])
                if data[:4] == b"%PDF" or data[:2] == b"PK" or data[:2] == bytes.fromhex("1f8b"):
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    dest.write_bytes(data)
                    return dest.name
        except Exception:
            pass
        return None
    finally:
        try:
            dl_page.close()
        except Exception:
            pass


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--only", default="", help="comma separated DOIs")
    ap.add_argument("--headless", action="store_true")
    ap.add_argument("--shard", type=int, default=0)
    ap.add_argument("--shards", type=int, default=1)
    ap.add_argument("--profile", default="", help="persistent Chrome profile dir (reuse logins)")
    ap.add_argument("--login-wait", type=int, default=0,
                    help="seconds to keep the browser open for manual institutional login")
    ap.add_argument("--channel", default="chrome",
                    help="browser channel for --profile (chrome/msedge/chromium)")
    args = ap.parse_args()

    lit = json.loads((DATA / "litcode_resolution.json").read_text(encoding="utf-8"))["codes"]
    doi_codes: Counter = Counter()
    for code, rec in lit.items():
        for p in rec.get("papers") or []:
            if p.get("doi"):
                doi_codes[p["doi"]] += 1
    oa_path = CACHE / "oa.json"
    oa = json.loads(oa_path.read_text(encoding="utf-8")) if oa_path.exists() else {}
    # open-access papers first, so the achievable set is downloaded early
    dois = sorted(doi_codes, key=lambda d: (0 if (oa.get(d) or {}).get("pdf") else 1,
                                            -doi_codes[d]))
    if args.only:
        wanted = {x.strip().lower() for x in args.only.split(",") if x.strip()}
        dois = [d for d in dois if d in wanted]
    if args.shards > 1:
        dois = [d for i, d in enumerate(dois) if i % args.shards == args.shard]
    if args.limit:
        dois = dois[: args.limit]
    CACHE.mkdir(parents=True, exist_ok=True)
    index_path = CACHE / (f"index.s{args.shard}.json" if args.shards > 1 else "index.json")
    index = json.loads(index_path.read_text(encoding="utf-8")) if index_path.exists() else {}
    # skip anything any shard already downloaded
    for other in CACHE.glob("index*.json"):
        for d, rec in json.loads(other.read_text(encoding="utf-8")).items():
            if rec.get("files"):
                index.setdefault(d, rec)
    print(f"DOIs: {len(dois)} · cached: {sum(1 for d in dois if index.get(d, {}).get('files'))}")

    with sync_playwright() as p:
        if args.profile:
            ctx = p.chromium.launch_persistent_context(
                user_data_dir=args.profile, headless=args.headless,
                channel=(args.channel or None),
                args=["--disable-blink-features=AutomationControlled"],
                accept_downloads=True, viewport={"width": 1280, "height": 900})
            browser = None
            page = ctx.pages[0] if ctx.pages else ctx.new_page()
            if args.login_wait:
                print(f"login window open for {args.login_wait}s — log in to your "
                      f"institution/publisher, then the run continues", flush=True)
                page.goto("https://www.google.com", wait_until="domcontentloaded")
                time.sleep(args.login_wait)
        else:
            browser = p.chromium.launch(headless=args.headless,
                                        args=["--disable-blink-features=AutomationControlled"])
            ctx = browser.new_context(user_agent=UA, accept_downloads=True,
                                      viewport={"width": 1280, "height": 900})
            page = ctx.new_page()
        for i, doi in enumerate(dois, 1):
            prev = index.get(doi) or {}
            if prev.get("files"):
                continue
            outdir = CACHE / slug(doi)
            outdir.mkdir(parents=True, exist_ok=True)
            rec = {"doi": doi, "dir": str(outdir.relative_to(ROOT)), "files": [],
                   "landing": "", "blocked": False, "si_links": [], "pdf_links": []}
            try:
                page.goto(f"https://doi.org/{doi}", timeout=25000, wait_until="domcontentloaded")
                try:
                    page.wait_for_load_state("networkidle", timeout=9000)
                except Exception:
                    pass
                page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
                page.wait_for_timeout(900)
                rec["landing"] = page.url
                title = (page.title() or "").lower()
                if any(t in title for t in BLOCK_TITLES):
                    rec["blocked"] = True
                else:
                    si, pdf = collect_links(page.content(), page.url)
                    oa_pdf = (oa.get(doi) or {}).get("pdf")
                    if oa_pdf:
                        pdf.insert(0, oa_pdf)
                    rec["si_links"], rec["pdf_links"] = si[:6], pdf[:4]
                    # SI first (that is where code -> name usually lives), then PDF.
                    for n, url in enumerate(list(dict.fromkeys(si[:3] + pdf[:2])), 1):
                        ext = ".pdf" if url.lower().split("?")[0].endswith(".pdf") else ".bin"
                        dest = outdir / f"dl{n}{ext}"
                        saved = save_download(page, url, dest)
                        if saved:
                            size = dest.stat().st_size
                            if size > 2000:
                                rec["files"].append({"url": url, "path": str(dest.relative_to(ROOT)),
                                                     "size": size, "name": saved})
                            else:
                                dest.unlink(missing_ok=True)
            except Exception as exc:
                rec["error"] = f"{type(exc).__name__}: {str(exc)[:160]}"
            index[doi] = rec
            index_path.write_text(json.dumps(index, ensure_ascii=False, indent=1), encoding="utf-8")
            print(f"[{i}/{len(dois)}] {doi} · files={len(rec['files'])} · blocked={rec['blocked']}"
                  f" · {rec.get('error','')}", flush=True)
            time.sleep(0.6)
        if browser is not None:
            browser.close()
        else:
            ctx.close()
    ok = sum(1 for d in dois if index.get(d, {}).get("files"))
    print(f"done · DOIs with files: {ok}/{len(dois)}")


if __name__ == "__main__":
    main()