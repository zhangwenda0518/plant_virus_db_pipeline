# -*- coding: utf-8 -*-
"""Harvest PlantwisePlus Knowledge Bank datasheets (search: virus).

Source : https://plantwiseplusknowledgebank.org/action/doSearch?AllField=virus&SeriesKey=plantwise
Total  : 4,636 results (pageSize=100 -> 47 pages)

Cloudflare
----------
The site is behind a Cloudflare managed challenge.  A normal HTTP client gets
403 "Just a moment...".  This script borrows the clearance cookies from a
headed Chrome started with --remote-debugging-port (CDP).  Start it once:

    chrome --remote-debugging-port=9223 --user-data-dir=%TEMP%\\pwk_profile ^
           --no-first-run about:blank
    # open the search URL in that window once so the challenge is solved

Then run the scraper; it re-exports cookies from CDP automatically and
refreshes them on 403.

What it downloads
-----------------
* every result's PDF (the complete datasheet; the web page itself carries only
  metadata, the body text lives in the PDF)
* per-record metadata: title, virus subtitle, authors, issue/online date,
  licence (e.g. CC BY-NC-SA 4.0), DOI

Outputs
-------
    <repo>/src/tools/virus_photos/plantwise_harvest/pdf/<doi>.pdf
    <repo>/src/tools/virus_photos/plantwise_harvest/html/<doi>.html   (only if no PDF)
    <repo>/src/tools/virus_photos/plantwise_harvest/plantwise_items.jsonl
    <repo>/src/tools/virus_photos/plantwise_harvest/plantwise_items.tsv

Usage
-----
    python scrape_plantwise.py --pages 1 --limit 5      # smoke test
    python scrape_plantwise.py --pages 0                # all pages (resumable)
"""
from __future__ import annotations

import argparse
import json
import os
import re
import threading
import time
import urllib.parse
from concurrent.futures import ThreadPoolExecutor, as_completed

import requests
import websocket

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
OUT = os.path.join(HERE, "plantwise_harvest")
PDF_DIR = os.path.join(OUT, "pdf")
HTML_DIR = os.path.join(OUT, "html")
JSONL = os.path.join(OUT, "plantwise_items.jsonl")
TSV = os.path.join(OUT, "plantwise_items.tsv")

SEARCH = "https://plantwiseplusknowledgebank.org/action/doSearch"
BASE = "https://plantwiseplusknowledgebank.org"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/157.0.0.0 Safari/537.36")
CDP_PORT = 9223


def cdp_cookies(port=CDP_PORT):
    tabs = requests.get(f"http://127.0.0.1:{port}/json/list", timeout=10).json()
    pages = [t for t in tabs if t.get("type") == "page"]
    if not pages:
        raise RuntimeError("no CDP page tab; open the site in the debug Chrome first")
    ws = websocket.create_connection(pages[0]["webSocketDebuggerUrl"], timeout=30,
                                     origin=f"http://127.0.0.1:{port}")
    try:
        ws.send(json.dumps({"id": 1, "method": "Network.getAllCookies", "params": {}}))
        while True:
            msg = json.loads(ws.recv())
            if msg.get("id") == 1:
                return msg.get("result", {}).get("cookies", [])
    finally:
        ws.close()


def cdp_warmup(port=CDP_PORT, timeout=90):
    """Navigate the debug-Chrome tab to the site and wait until the Cloudflare
    challenge is passed, so fresh cf_clearance cookies can be exported."""
    tabs = requests.get(f"http://127.0.0.1:{port}/json/list", timeout=10).json()
    pages = [t for t in tabs if t.get("type") == "page"]
    if not pages:
        return False
    tab = pages[0]
    ws = websocket.create_connection(tab["webSocketDebuggerUrl"], timeout=30,
                                     origin=f"http://127.0.0.1:{port}")
    mid = 0

    def cmd(method, params=None):
        nonlocal mid
        mid += 1
        ws.send(json.dumps({"id": mid, "method": method, "params": params or {}}))
        while True:
            msg = json.loads(ws.recv())
            if msg.get("id") == mid:
                return msg

    try:
        cmd("Page.navigate", {"url": f"{SEARCH}?AllField=virus&SeriesKey=plantwise"})
        deadline = time.time() + timeout
        while time.time() < deadline:
            time.sleep(4)
            r = cmd("Runtime.evaluate", {"expression": "document.title", "returnByValue": True})
            title = (r.get("result", {}).get("result", {}) or {}).get("value", "") or ""
            if title and "稍候" not in title and "moment" not in title.lower():
                return True
        return False
    finally:
        ws.close()


def make_session():
    s = requests.Session()
    for c in cdp_cookies():
        if "plantwise" in c.get("domain", ""):
            s.cookies.set(c["name"], c["value"], domain=c["domain"])
    s.headers.update({"User-Agent": UA, "Referer": BASE + "/"})
    return s


CHALLENGE_RE = re.compile(r"Just a moment|请稍候|cf-challenge|challenge-platform", re.I)
_WARM_LOCK = threading.Lock()


def get(sess, url, tries=3, refresh=True):
    last = None
    for i in range(tries):
        r = sess.get(url, timeout=60)
        r.encoding = "utf-8"
        if r.status_code == 200 and not CHALLENGE_RE.search(r.text[:4000]):
            return r
        if r.status_code == 200:
            last = "challenge"
        else:
            last = r.status_code
        if (r.status_code in (403, 503) or last == "challenge") and refresh:
            print(f"  HTTP {last} -> re-solve challenge in Chrome", flush=True)
            with _WARM_LOCK:
                try:
                    cdp_warmup()
                except Exception:  # noqa: BLE001
                    pass
                tmp = make_session()
                sess.cookies = tmp.cookies
                sess.headers.update(tmp.headers)
            time.sleep(3)
        else:
            time.sleep(3 * (i + 1))
    raise RuntimeError(f"HTTP {last} for {url}")


def _page_dois(h):
    out = []
    for chunk in h.split('class="issue-item issue-item issue-item--checkbox"')[1:]:
        m = re.search(r'href="/doi/((?:abs/|full/)?10\.\d+/[^"?]+)"', chunk)
        if m:
            out.append(m.group(1).replace("abs/", "").replace("full/", ""))
    return out


def list_dois(sess, max_pages=0):
    """Enumerate all results.  Atypon caps deep paging at ~2,000 items, so the
    search is split into: the unfiltered first pages + one partition per
    publication year (each well under the cap).  Cloudflare intermittently
    serves a 200 challenge page, which looks like an empty result page; such
    pages trigger a warm-up and retry instead of being taken as end-of-list."""
    dois, order = set(), []
    partitions = [""] + [f"&Ppub=%5B{y}0101%20TO%20{y}1231%5D" for y in range(2000, 2028)]
    for filt in partitions:
        page = 0
        while True:
            url = (f"{SEARCH}?AllField=virus&SeriesKey=plantwise"
                   f"&pageSize=100&startPage={page}{filt}")
            found = []
            for attempt in range(4):
                h = get(sess, url).text
                found = _page_dois(h)
                if found:
                    break
                if page > 0:
                    break          # genuinely past the last page
                print("  empty page -> warm up and retry", flush=True)
                try:
                    cdp_warmup()
                except Exception:  # noqa: BLE001
                    time.sleep(10)
                tmp = make_session()
                sess.cookies = tmp.cookies
            got = 0
            for doi in found:
                if doi in dois:
                    continue
                dois.add(doi)
                order.append(doi)
                got += 1
            label = filt.split('%5B')[1][:4] if filt else "all"
            print(f"list [{label}] page {page}: +{got} (total {len(order)})", flush=True)
            # a page full of duplicates is still a valid page: keep paging
            # until the search itself returns no items (deep-paging/cap).
            if not found or (max_pages and page + 1 >= max_pages):
                break
            page += 1
            time.sleep(0.5)
    return order


def parse_abs(h):
    out = {}
    text = re.sub(r"<script.*?</script>", " ", h, flags=re.S)
    text = re.sub(r"<style.*?</style>", " ", text, flags=re.S)
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"\s+", " ", text)
    text = text.replace(" ", " ")
    m = re.search(r'<h1[^>]*property="name"[^>]*>(.*?)</h1>', h, re.S)
    if m:
        raw = m.group(1)
        sub = re.search(r'<span class="subtitle">(.*?)</span>', raw, re.S)
        out["virus_subtitle"] = re.sub(r"<[^>]+>", " ", sub.group(1)).strip() if sub else ""
        out["title"] = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", raw)).strip()
        if out["virus_subtitle"] and out["title"].endswith(out["virus_subtitle"]):
            out["title"] = out["title"][: -len(out["virus_subtitle"])].strip(" :")
    authors = []
    for gm, fm in re.findall(
            r'property="givenName">(.*?)</span>.*?property="familyName">(.*?)</span>', h, re.S):
        name = re.sub(r"<[^>]+>", "", gm).strip() + " " + re.sub(r"<[^>]+>", "", fm).strip()
        if name.strip():
            authors.append(name.strip())
    out["authors"] = authors
    m = re.search(r"Issue publication date\s*:?\s*([0-9]{1,2}\s+\w+\s+[0-9]{4})", text)
    out["issue_date"] = m.group(1).strip() if m else ""
    m = re.search(r"Published online\s*:?\s*([0-9]{1,2}\s+\w+\s+[0-9]{4})", text)
    out["online_date"] = m.group(1).strip() if m else ""
    m = re.search(r'<section class="core-copyright".*?</section>', h, re.S)
    if m:
        out["license"] = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", m.group(0))).strip()[:400]
    out["pdf_url"] = ""
    m = re.search(r'href="(/doi/pdf/10\.\d+/[^"?]+)', h)
    if m:
        out["pdf_url"] = m.group(1)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--pages", type=int, default=0, help="limit search pages (0 = all)")
    ap.add_argument("--limit", type=int, default=0, help="limit item count")
    ap.add_argument("--no-pdf", action="store_true")
    ap.add_argument("--list-only", action="store_true", help="enumerate DOIs and exit")
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--delay", type=float, default=0.4)
    args = ap.parse_args()

    os.makedirs(PDF_DIR, exist_ok=True)
    os.makedirs(HTML_DIR, exist_ok=True)

    done = set()
    if os.path.exists(JSONL):
        with open(JSONL, encoding="utf-8") as f:
            for line in f:
                try:
                    done.add(json.loads(line)["doi"])
                except Exception:  # noqa: BLE001
                    continue
    print(f"resume: {len(done)} items recorded")

    sess = make_session()
    dois = list_dois(sess, args.pages)
    if args.list_only:
        print(f"LIST_ONLY: {len(dois)} unique DOIs")
        return
    if args.limit:
        dois = dois[: args.limit]
    print(f"dois to process: {len(dois)}")

    todo = [d for d in dois if d not in done]
    print(f"dois to process: {len(todo)} (resume skipped {len(dois) - len(todo)})")
    tl = threading.local()

    def thread_session():
        s = getattr(tl, "sess", None)
        if s is None:
            s = make_session()
            tl.sess = s
        return s

    def process_one(doi):
        sess = thread_session()
        safe = re.sub(r"[^0-9A-Za-z._-]", "_", doi)
        pdf_path = os.path.join(PDF_DIR, safe + ".pdf")
        html_path = os.path.join(HTML_DIR, safe + ".html")
        rec = {"doi": doi, "source": "Plantwise Knowledge Bank",
               "url": f"{BASE}/doi/{doi}"}
        page_html = ""
        try:
            r = get(sess, rec["url"])
            page_html = r.text
            rec.update(parse_abs(r.text))
        except Exception as e:  # noqa: BLE001
            rec["error"] = str(e)[:120]
        kind = ""
        # PDF is the complete datasheet
        if rec.get("pdf_url") and not args.no_pdf:
            if os.path.exists(pdf_path) and os.path.getsize(pdf_path) > 10000:
                rec["pdf_bytes"] = os.path.getsize(pdf_path)
            else:
                try:
                    pr = get(sess, BASE + rec["pdf_url"] + "?download=true")
                    ct = pr.headers.get("Content-Type", "")
                    if "pdf" in ct.lower() or pr.content[:4] == b"%PDF":
                        with open(pdf_path + ".tmp", "wb") as f:
                            f.write(pr.content)
                        os.replace(pdf_path + ".tmp", pdf_path)
                        rec["pdf_bytes"] = len(pr.content)
                        kind = "pdf"
                    else:
                        rec["pdf_error"] = "not a pdf: " + ct
                except Exception as e:  # noqa: BLE001
                    rec["pdf_error"] = str(e)[:120]
        elif not rec.get("pdf_url") and not args.no_pdf and page_html:
            # no PDF: keep the page we already fetched (no second request)
            try:
                with open(html_path, "w", encoding="utf-8") as f:
                    f.write(page_html)
                rec["html_saved"] = True
                kind = "html"
            except Exception as e:  # noqa: BLE001
                rec["html_error"] = str(e)[:120]
        return rec, kind

    out = open(JSONL, "a", encoding="utf-8")
    n_pdf = n_html = n_new = 0
    with ThreadPoolExecutor(max_workers=max(1, args.workers)) as ex:
        futs = {ex.submit(process_one, d): d for d in todo}
        for i, fut in enumerate(as_completed(futs), 1):
            rec, kind = fut.result()
            out.write(json.dumps(rec, ensure_ascii=False) + "\n")
            out.flush()
            done.add(rec["doi"])
            n_new += 1
            if kind == "pdf":
                n_pdf += 1
            elif kind == "html":
                n_html += 1
            if i % 20 == 0:
                print(f"  {i}/{len(todo)} | new {n_new} | pdf {n_pdf} | html {n_html}",
                      flush=True)
            time.sleep(args.delay)
    out.close()
    print(f"done: {n_new} items | pdf {n_pdf} | html {n_html}")

    rows = []
    with open(JSONL, encoding="utf-8") as f:
        for line in f:
            try:
                rows.append(json.loads(line))
            except Exception:  # noqa: BLE001
                continue
    cols = ["doi", "title", "virus_subtitle", "authors", "issue_date", "online_date",
            "license", "pdf_bytes", "pdf_url", "url", "error", "pdf_error"]
    with open(TSV, "w", encoding="utf-8", newline="") as f:
        f.write("\t".join(cols) + "\n")
        for r in rows:
            vals = []
            for c in cols:
                v = r.get(c, "")
                if isinstance(v, list):
                    v = "; ".join(v)
                vals.append(str(v).replace("\t", " ").replace("\n", " "))
            f.write("\t".join(vals) + "\n")
    print("tsv:", TSV)


if __name__ == "__main__":
    main()
