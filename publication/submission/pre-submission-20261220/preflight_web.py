#!/usr/bin/env python3
"""Read-only production acceptance checks for the PVDP submission preflight.

The script opens public pages in a fresh unauthenticated browser context. It does
not submit forms, create accounts, or start analysis jobs. Results are evidence
for public-page access and English UI rendering only, not for private-job
storage or full anonymous computation.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import re
from pathlib import Path
from urllib.request import Request, urlopen

from playwright.sync_api import sync_playwright

DEFAULT_BASE = "https://plantvirusdb.top"
PAGES = [
    "/",
    "/analyze/",
    "/examples/",
    "/examples/output/end_to_end/report.html",
    "/help/",
    "/help/output-formats.html",
    "/help/output-formats.html",
    "/privacy.html",
    "/license.html",
    "/agent/",
]
# The duplicate above is intentional only until normalized below.
PAGES = list(dict.fromkeys(PAGES))

VISIBLE_CJK_JS = r"""() => {
  const out = [];
  const w = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  let n;
  while ((n = w.nextNode())) {
    const t = n.textContent.trim();
    const e = n.parentElement;
    if (!t || !e) continue;
    const r = e.getBoundingClientRect();
    const s = getComputedStyle(e);
    if (!r.width || !r.height || s.display === 'none' || s.visibility === 'hidden' || s.opacity === '0') continue;
    if (e.closest('script,style,textarea,code,pre,[translate="no"],[aria-hidden="true"],#lang,#pvdb-lang-btn')) continue;
    if (/[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]/.test(t)) out.push(t.slice(0, 120));
  }
  return out;
}"""

def http_status(url: str) -> tuple[int | None, str | None]:
    try:
        req = Request(url, headers={"User-Agent": "PVDP-submission-preflight/1.0"})
        with urlopen(req, timeout=20) as r:
            return r.status, r.headers.get("set-cookie")
    except Exception as exc:
        return None, str(exc)[:180]

def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default=DEFAULT_BASE)
    ap.add_argument("--out", default="publication/submission/preflight-web-20261220.json")
    ap.add_argument("--include-help", action="store_true", help="include every public English help-guide route")
    args = ap.parse_args()
    base = args.base.rstrip("/")
    paths = list(PAGES)
    if args.include_help:
        help_root = None
        for base in [Path(__file__).resolve().parent, *Path(__file__).resolve().parents]:
            for rel in (Path("src") / "web" / "site" / "help", Path("docs") / "help"):
                candidate = base / rel
                if candidate.is_dir():
                    help_root = candidate
                    break
            if help_root is not None:
                break
        if help_root is None:
            raise SystemExit("help directory not found; run from a PVDP checkout")
        help_routes = [f"/help/{p.name}" for p in sorted(help_root.glob("*.html"))
                       if p.name not in {"index.html", "tutorial-zh.html"}]
        paths = list(dict.fromkeys(paths + ["/help/index.html"] + help_routes))
    rows = []
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        context = browser.new_context(viewport={"width": 1440, "height": 1000})
        page = context.new_page()
        for path in paths:
            url = base + path
            response = page.goto(url, wait_until="domcontentloaded", timeout=45000)
            page.wait_for_timeout(700)
            han = page.evaluate(VISIBLE_CJK_JS)
            info = page.evaluate(r"""() => ({
              title: document.title,
              htmlLang: document.documentElement.lang,
              langButton: document.querySelector('#pvdb-lang-btn')?.textContent?.trim() || null,
              langButtonTitle: document.querySelector('#pvdb-lang-btn')?.getAttribute('title') || null,
              legacyLangButton: document.querySelector('#lang')?.textContent?.trim() || null,
              requiredEmailInputs: [...document.querySelectorAll('input[type=email][required], input[required][name*=email i]')].length,
              signInLinks: [...document.querySelectorAll('a,button')].filter(x => /sign in|log in|register/i.test((x.textContent || '').trim())).length,
              bodyTextLength: (document.body?.innerText || '').length,
            })""")
            http_code, set_cookie = http_status(url)
            rows.append({
                "path": path,
                "status": response.status if response else None,
                "http_status": http_code,
                "set_cookie_header": set_cookie,
                "visible_cjk": han,
                "visible_cjk_count": len(han),
                **info,
            })
        cookies = context.cookies()
        cookie_meta = [
            {k: c.get(k) for k in ("name", "domain", "path", "secure", "httpOnly", "sameSite", "expires")}
            for c in cookies
        ]
        browser.close()
    result = {
        "checked_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "base": base,
        "method": "fresh unauthenticated Chromium context; read-only page loads; no form submission",
        "browser_cookie_count": len(cookies),
        "browser_cookies": cookie_meta,
        "pages": rows,
        "limits": [
            "Does not submit forms or start analysis jobs.",
            "Does not verify storage, deletion, or visibility of private user results.",
            "Core-use English and anonymous page access only; not independent expert review.",
            "The language-switch control label (#lang or #pvdb-lang-btn) is interface chrome and is excluded from the visible-content Han scan.",
        ],
    }
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    ok = all(x["status"] == 200 and x["http_status"] == 200 and x["visible_cjk_count"] == 0 for x in rows)
    print(json.dumps({"ok": ok, "pages": len(rows), "browser_cookie_count": len(cookies), "cookies": [c["name"] for c in cookie_meta],
                      "bad": [x["path"] for x in rows if x["status"] != 200 or x["http_status"] != 200 or x["visible_cjk_count"]]}, ensure_ascii=False))
    return 0 if ok else 1

if __name__ == "__main__":
    raise SystemExit(main())
