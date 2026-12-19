# -*- coding: utf-8 -*-
"""Mirror every source document referenced by the alerts regulatory registry.

Why
---
The regulatory table links each row to its original ``source_url``.  Many of
those URLs point at QPests-hosted copies of national regulation PDFs, so the
page depends on a third-party host.  This script keeps a byte-for-byte copy on
our own server and writes a URL -> local file manifest for the front end.

Inputs
  data/site/virus_regulatory_status.json      unique source_url values
  data/site/country_files_mirror.json         previously mirrored documents
                                              (files live under D:/acdrun/country_mirror)
  src/knowledge/quarantine_registry/out/qpests/downloads QPests harvest archives

Outputs
  src/web/site/downloads/regulatory/<sha12>_<name>     served copies
  data/site/virus_regulatory_docs.json        manifest keyed by source_url

Usage
  python src/knowledge/quarantine_registry/mirror_regulatory_docs.py
  python src/knowledge/quarantine_registry/mirror_regulatory_docs.py --only-missing
  python src/knowledge/quarantine_registry/mirror_regulatory_docs.py --limit 5 --sleep 0.5
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
import re
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent.parent
STATUS = ROOT / "data" / "site" / "virus_regulatory_status.json"
COUNTRY_MIRROR = ROOT / "data" / "site" / "country_files_mirror.json"
QPESTS_DOWNLOADS = ROOT / "src/knowledge/quarantine_registry" / "out" / "qpests" / "downloads"
OUT_DIR = ROOT / "src/web/site" / "downloads" / "regulatory"
OUT_MANIFEST = ROOT / "data" / "site" / "virus_regulatory_docs.json"
LEGACY_MIRROR_ROOT = Path("D:/acdrun/country_mirror")

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")
ACCEPT = "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8"
MAX_BYTES = 80 * 1024 * 1024
CTYPE_EXT = {
    "application/pdf": ".pdf",
    "application/vnd.ms-excel": ".xls",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": ".xlsx",
    "application/msword": ".doc",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": ".docx",
    "text/html": ".html",
    "application/xhtml+xml": ".html",
    "text/plain": ".txt",
    "application/zip": ".zip",
}
URL_EXT = (".pdf", ".xls", ".xlsx", ".doc", ".docx", ".html", ".htm", ".txt", ".zip",
           ".csv", ".json", ".xml")


def now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def slug(name: str, limit: int = 90) -> str:
    name = re.sub(r"[^A-Za-z0-9._-]+", "_", name or "document")
    return name.strip("._")[:limit] or "document"


def ext_from(url: str, ctype: str) -> str:
    path = urllib.parse.urlparse(url).path
    suffix = Path(urllib.parse.unquote(path)).suffix.lower()
    if suffix in URL_EXT:
        return suffix
    major = (ctype or "").split(";")[0].strip().lower()
    return CTYPE_EXT.get(major, ".bin" if major else ".bin")


def base_name(url: str, ctype: str) -> str:
    parsed = urllib.parse.urlparse(url)
    name = Path(urllib.parse.unquote(parsed.path)).name
    host = parsed.netloc.replace(":", "_")
    if "eur-lex.europa.eu" in parsed.netloc:
        return "CELEX_32019R2072_EN_TXT" + ext_from(url, ctype)
    if not name or name == "/":
        m = re.search(r"/countries/(\d+)/regulated-list", url)
        if m:
            name = "qpests_country_%s_regulated-list" % m.group(1)
        elif "eur-lex.europa.eu" in host:
            name = "eurlex_CELEX_32019R2072"
        else:
            name = host + "_page"
    if "." not in name:
        name += ext_from(url, ctype)
    return slug(name)


def fetch(url: str, ua: str | None = None):
    """Return (content_type, body, fetch_url)."""
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    req = urllib.request.Request(url, headers={
        "User-Agent": ua or UA, "Accept": ACCEPT,
        "Accept-Language": "en-US,en;q=0.9",
    })
    with urllib.request.urlopen(req, timeout=90, context=ctx) as resp:
        ctype = resp.headers.get("Content-Type", "")
        body = resp.read(MAX_BYTES + 1)
    if len(body) > MAX_BYTES:
        raise RuntimeError("file exceeds 80 MB cap")
    return ctype, body, url


EURLEX_HTML = "https://eur-lex.europa.eu/legal-content/EN/TXT/HTML/?uri=CELEX:32019R2072"
EURLEX_PDF = "https://eur-lex.europa.eu/legal-content/EN/TXT/PDF/?uri=CELEX:32019R2072"


def fetch_eurlex_browser():
    """EUR-Lex sits behind an AWS WAF JS challenge; use a real browser once.

    The challenge is solved by loading the HTML view (which sets aws-waf-token),
    then the PDF is fetched by clicking a same-origin link so the download event
    carries the session cookies.
    """
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True, args=["--no-sandbox"])
        ctx = browser.new_context(user_agent=UA, accept_downloads=True)
        page = ctx.new_page()
        page.goto(EURLEX_HTML, wait_until="domcontentloaded", timeout=90000)
        for _ in range(45):
            if "L_2019" in page.title():
                break
            page.wait_for_timeout(1000)
        page.goto("about:blank")
        page.set_content('<a id="dl" href="%s">dl</a>' % EURLEX_PDF)
        with page.expect_download(timeout=120000) as dl:
            page.click("#dl")
        path = Path(dl.value.path())
        body = path.read_bytes()
        browser.close()
    return "application/pdf", body, EURLEX_PDF


def fetch_with_fallback(url: str):
    try:
        return fetch(url)
    except urllib.error.HTTPError as exc:
        host = urllib.parse.urlparse(url).netloc
        # APHIS blocks browser-like UAs but serves the print view to plain UAs.
        if exc.code == 403 and host.endswith("aphis.usda.gov"):
            sep = "&" if "?" in url else "?"
            return fetch(url + sep + "print=1", ua="curl/8.4.0")
        if exc.code == 403:
            return fetch(url, ua="curl/8.4.0")
        raise


def looks_blocked(body: bytes, ctype: str) -> bool:
    head = body[:4000].lower()
    if b"awswaf" in head or b"captcha" in head:
        return True
    return len(body) < 600 and "text/html" in (ctype or "")


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def find_legacy(url: str, country_docs: dict) -> Path | None:
    rec = country_docs.get(url)
    if rec and rec.get("status") == "ok" and rec.get("local_path"):
        p = LEGACY_MIRROR_ROOT / rec["local_path"].replace("\\", "/")
        if p.is_file() and p.stat().st_size:
            return p
    # Fallback: QPests harvest archive, matched by the URL filename suffix.
    want = Path(urllib.parse.unquote(urllib.parse.urlparse(url).path)).name
    if not want:
        return None
    for p in QPESTS_DOWNLOADS.glob("*/*"):
        if p.is_file() and (p.name == want or p.name.endswith("_" + want)):
            return p
    return None


def write_copy(src: Path, name: str) -> tuple[str, int, str]:
    data = src.read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    dest = OUT_DIR / (digest[:12] + "_" + name)
    if not dest.exists() or dest.stat().st_size != len(data):
        tmp = dest.with_suffix(dest.suffix + ".tmp")
        tmp.write_bytes(data)
        os.replace(tmp, dest)
    return digest, len(data), dest


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--only-missing", action="store_true",
                    help="keep prior ok rows, retry only URLs without a local copy")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--sleep", type=float, default=0.3)
    args = ap.parse_args()

    rows = json.loads(STATUS.read_text(encoding="utf-8"))
    urls = sorted({r["source_url"] for r in rows if r.get("source_url")})
    print("unique source URLs:", len(urls), flush=True)

    country_docs = {}
    if COUNTRY_MIRROR.exists():
        data = json.loads(COUNTRY_MIRROR.read_text(encoding="utf-8"))
        country_docs = {d.get("source_url"): d for d in data.get("documents", [])}

    prev = {}
    if OUT_MANIFEST.exists():
        try:
            data = json.loads(OUT_MANIFEST.read_text(encoding="utf-8"))
            prev = {d.get("source_url"): d for d in data.get("documents", [])}
        except Exception:
            prev = {}

    if args.only_missing:
        urls = [u for u in urls
                if not (prev.get(u, {}).get("status") == "ok"
                        and (ROOT / prev[u].get("local_path", "")).is_file())]
    if args.limit:
        urls = urls[:args.limit]

    docs = {}
    for i, url in enumerate(urls):
        old = prev.get(url)
        if old and old.get("status") == "ok" and (ROOT / old.get("local_path", "")).is_file():
            docs[url] = old
            print("%3d/%d keep %s" % (i + 1, len(urls), old["local_path"]), flush=True)
            continue

        src = find_legacy(url, country_docs)
        try:
            if src is not None:
                digest, size, dest = write_copy(src, base_name(url, ""))
                rec = {"source_url": url, "status": "ok", "origin": "existing-mirror",
                       "fetch_url": url, "local_path": dest.relative_to(ROOT).as_posix(),
                       "local_url": "/" + dest.relative_to(ROOT / "src/web/site").as_posix(),
                       "bytes": size, "sha256": digest,
                       "content_type": "", "fetched_at": now()}
                print("%3d/%d copy %s (%d KB)" % (i + 1, len(urls), dest.name, size // 1024), flush=True)
            else:
                ctype, body, fetch_url = fetch_with_fallback(url)
                origin = "fetched"
                if looks_blocked(body, ctype):
                    host = urllib.parse.urlparse(url).netloc
                    has_pw = importlib.util.find_spec("playwright") is not None
                    if "eur-lex.europa.eu" in host and has_pw:
                        ctype, body, fetch_url = fetch_eurlex_browser()
                        origin = "fetched-browser"
                    else:
                        raise RuntimeError("blocked by anti-bot challenge / empty response")
                name = base_name(fetch_url, ctype)
                digest = hashlib.sha256(body).hexdigest()
                OUT_DIR.mkdir(parents=True, exist_ok=True)
                dest = OUT_DIR / (digest[:12] + "_" + name)
                if not dest.exists() or dest.stat().st_size != len(body):
                    tmp = dest.with_suffix(dest.suffix + ".tmp")
                    tmp.write_bytes(body)
                    os.replace(tmp, dest)
                rec = {"source_url": url, "status": "ok", "origin": origin,
                       "fetch_url": fetch_url,
                       "local_path": dest.relative_to(ROOT).as_posix(),
                       "local_url": "/" + dest.relative_to(ROOT / "src/web/site").as_posix(),
                       "bytes": len(body), "sha256": digest,
                       "content_type": ctype, "fetched_at": now()}
                print("%3d/%d ok   %s (%d KB)" % (i + 1, len(urls), dest.name, len(body) // 1024), flush=True)
        except Exception as exc:
            rec = {"source_url": url, "status": "error", "origin": "",
                   "fetch_url": url, "local_path": "", "local_url": "",
                   "bytes": 0, "sha256": "", "content_type": "",
                   "error": str(exc)[:240], "fetched_at": now()}
            print("%3d/%d ERR  %s | %s" % (i + 1, len(urls), url[:80], str(exc)[:80]), flush=True)
        docs[url] = rec
        time.sleep(args.sleep)

    # Keep previously archived URLs outside the current --limit/--only-missing slice.
    for url, rec in prev.items():
        docs.setdefault(url, rec)

    ordered = [docs[u] for u in sorted(docs)]
    ok = [d for d in ordered if d["status"] == "ok"]
    payload = {
        "generated": now(),
        "note": ("Local archival copies of the original regulatory source documents referenced by "
                 "the alerts registry. Copies are for preservation and offline verification; "
                 "cite source_url as the original. 本地副本用于保存与离线核对，引用以 official 原文链接为准。"),
        "n": len(ordered), "n_ok": len(ok), "n_error": len(ordered) - len(ok),
        "total_bytes": sum(int(d.get("bytes") or 0) for d in ok),
        "documents": ordered,
    }
    OUT_MANIFEST.parent.mkdir(parents=True, exist_ok=True)
    tmp = OUT_MANIFEST.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, OUT_MANIFEST)
    print("ok:", len(ok), "error:", len(ordered) - len(ok),
          "bytes:", payload["total_bytes"], flush=True)
    print("manifest:", OUT_MANIFEST, flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
