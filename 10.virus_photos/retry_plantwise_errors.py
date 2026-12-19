# -*- coding: utf-8 -*-
"""Deduplicate plantwise_items.jsonl and retry the records that ended with a
transient HTTP 403 during the parallel crawl.

The 4,636-item crawl used 4 workers; Cloudflare/Atypon rate-limited ~1,600
detail pages.  A single-session retry of a failed DOI returns 200, so this
pass uses 2 workers with a slower delay and rewrites the JSONL in place
(one row per DOI).

Usage
-----
    python retry_plantwise_errors.py --report
    python retry_plantwise_errors.py --workers 2 --delay 0.4
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import scrape_plantwise as sp  # noqa: E402

JSONL = os.path.join(HERE, "plantwise_harvest", "plantwise_items.jsonl")
PDF_DIR = os.path.join(HERE, "plantwise_harvest", "pdf")
HTML_DIR = os.path.join(HERE, "plantwise_harvest", "html")


def rank(r):
    return (1 if r.get("pdf_bytes") else 0,
            1 if r.get("html_saved") else 0,
            0 if r.get("error") else 1)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--workers", type=int, default=2)
    ap.add_argument("--delay", type=float, default=0.4)
    ap.add_argument("--report", action="store_true")
    args = ap.parse_args()

    rows = []
    with open(JSONL, encoding="utf-8") as f:
        for line in f:
            try:
                rows.append(json.loads(line))
            except Exception:  # noqa: BLE001
                continue
    by_doi = {}
    for r in rows:
        doi = r.get("doi") or ""
        if not doi:
            continue
        if doi not in by_doi or rank(r) > rank(by_doi[doi]):
            by_doi[doi] = r
    order = [r.get("doi") for r in rows if r.get("doi")]
    seen = set()
    uniq = []
    for doi in order:
        if doi in seen:
            continue
        seen.add(doi)
        uniq.append(by_doi[doi])
    todo = [r for r in uniq if r.get("error")]
    print(f"rows {len(rows)} -> unique {len(uniq)} | with error {len(todo)}")
    if args.report:
        return

    tl = threading.local()

    def sess():
        s = getattr(tl, "s", None)
        if s is None:
            s = sp.make_session()
            tl.s = s
        return s

    def retry(rec):
        doi = rec["doi"]
        s = sess()
        safe = re.sub(r"[^0-9A-Za-z._-]", "_", doi)
        pdf_path = os.path.join(PDF_DIR, safe + ".pdf")
        html_path = os.path.join(HTML_DIR, safe + ".html")
        out = {"doi": doi, "source": "Plantwise Knowledge Bank",
               "url": f"{sp.BASE}/doi/{doi}"}
        page = ""
        try:
            r = sp.get(s, out["url"])
            page = r.text
            out.update(sp.parse_abs(r.text))
        except Exception as e:  # noqa: BLE001
            out["error"] = str(e)[:120]
            return out
        if out.get("pdf_url"):
            if os.path.exists(pdf_path) and os.path.getsize(pdf_path) > 10000:
                out["pdf_bytes"] = os.path.getsize(pdf_path)
            else:
                try:
                    pr = sp.get(s, sp.BASE + out["pdf_url"] + "?download=true")
                    ct = pr.headers.get("Content-Type", "")
                    if "pdf" in ct.lower() or pr.content[:4] == b"%PDF":
                        with open(pdf_path + ".tmp", "wb") as f:
                            f.write(pr.content)
                        os.replace(pdf_path + ".tmp", pdf_path)
                        out["pdf_bytes"] = len(pr.content)
                    else:
                        out["pdf_error"] = "not a pdf: " + ct
                except Exception as e:  # noqa: BLE001
                    out["pdf_error"] = str(e)[:120]
        elif page:
            with open(html_path, "w", encoding="utf-8") as f:
                f.write(page)
            out["html_saved"] = True
        return out

    updated = {}
    n_ok = n_bad = 0
    with ThreadPoolExecutor(max_workers=max(1, args.workers)) as ex:
        futs = {ex.submit(retry, r): r["doi"] for r in todo}
        for i, f in enumerate(as_completed(futs), 1):
            rec = f.result()
            updated[rec["doi"]] = rec
            if rec.get("error"):
                n_bad += 1
            else:
                n_ok += 1
            if i % 20 == 0:
                print(f"  {i}/{len(todo)} | ok {n_ok} | still error {n_bad}", flush=True)
            time.sleep(args.delay)
    print(f"retry done: ok {n_ok}, still error {n_bad}")

    final = [updated.get(r["doi"], r) for r in uniq]
    tmp = JSONL + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        for r in final:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    os.replace(tmp, JSONL)
    print("rewrote", JSONL, "rows", len(final))


if __name__ == "__main__":
    main()
