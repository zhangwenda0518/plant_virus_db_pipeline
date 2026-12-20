# -*- coding: utf-8 -*-
"""Automated single-language audit for Plant Virus DB pages.

Checks every discovered page in a real Chromium browser:

* EN mode: visible CJK text / title / placeholder / aria-label / alt.
* ZH mode: visible English-only UI chrome that still needs a Chinese pair.

Pages are discovered from ``/sitemap.xml`` (all non-``/virus/`` routes plus a
small sample of virus profiles) and from ``EXTRA_PATHS`` below (proxied Flask /
Dash apps that are not in the sitemap).

Usage
-----
    # full live audit (English leftovers)
    python tools/i18n_check.py --base https://39.106.101.94

    # local static docs, quick run
    python tools/i18n_check.py --base http://127.0.0.1:8000 --quick

    # both directions, write JSON + Markdown
    python tools/i18n_check.py --lang both --json i18n_report.json --md i18n_report.md

    # only a few pages
    python tools/i18n_check.py --pages /,/features/,/control/

Exit code is 1 when EN findings exist (or ZH findings with ``--strict-zh``).
New pages added to ``src/web/site/sitemap.xml`` are picked up automatically; proxied
apps should be appended to ``EXTRA_PATHS``.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable

try:
    from playwright.sync_api import sync_playwright, TimeoutError as PWTimeout
except Exception:  # pragma: no cover - optional dependency
    sync_playwright = None
    PWTimeout = Exception

CJK_RE = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]")

# Proxied apps / auth pages that are not in src/web/site/sitemap.xml.
EXTRA_PATHS = [
    "/serratus/",
    "/serratus/hosts",
    "/serratus/novelty",
    "/sra/",
    "/orfann/",
    "/ncbisub/",
    "/reference/protein/",
    "/reference/protein/tracks",
    "/primers/",
    "/primers/vhir",
    "/pamirdb/",
    "/protein_annotation/",
    "/structures3d/",
    "/identify/",
    "/tools/walrus/extract/",
    "/tools/vgv/",
    "/tools/evolution/",
    "/docking/",
    "/docking/wasm/",
    "/explorer/",
    "/vector/",
    "/knowledge/",
    "/knowledge/research",
    "/task-center/",
    "/account/",
    "/account/password",
    "/admin/",
    "/admin/users",
    "/explore/symptoms/",
    "/pamirdb/network.html",
    "/relations/mode/",
    "/relations/host/",
    "/relations/vector/",
    "/sra/methods",
    "/sra/virus",
    "/structures3d/lite.html",
    "/structures3d/vad.html",
    "/structures3d/atlas/",
    "/taxablast/",
    "/tools/sdt/",
    "/tools/wasm-consensus/",
    "/tools/phylo/",
    "/tools/walrus/app/index.html",
    "/tools/walrus/genes/",
    "/tools/walrus/species/",
    "/viruspage/",
    "/account/login",
    "/dev/",
    "/help/api.html",
    "/litmin/",
    "/viruspage/control.html?v=begomovirus-coheni",
    "/viruspage/dossier.html?v=begomovirus-coheni",
    "/viruspage/sequence.html?v=begomovirus-coheni",
    "/viruspage/regulation.html?v=begomovirus-coheni",
    "/viruspage/index.html?v=begomovirus-coheni",
    "/viruspage/distribution.html?v=begomovirus-coheni",
    "/viruspage/methods.html",
    # 2026-12-20: newly registered public routes that may not be in older
    # sitemap copies during rolling deploys (also picked up from sitemap.xml).
    "/agent/",
    "/overview/sequences/",
    "/overview/knowledge/",
    "/overview/diseases/",
    "/explore/",
    "/explore/control/",
    "/explore/countries/",
    "/explore/genome/",
    "/explore/hosts/",
    "/explore/quarantine/",
    "/explore/structure/",
    "/explore/taxonomy/",
    "/explore/time/",
    "/explore/transmission/",
    "/explore/vectors/",
    "/distribution/",
]

# English chrome words that should normally be translated in ZH mode.
UI_WORDS = {
    "search", "filter", "filters", "sort", "download", "submit", "home",
    "overview", "results", "result", "showing", "next", "previous", "close",
    "open", "copy", "share", "export", "reset", "apply", "cancel", "save",
    "delete", "edit", "add", "view", "details", "name", "status", "type",
    "host", "hosts", "vector", "vectors", "country", "countries", "year",
    "years", "total", "all", "none", "yes", "no", "loading", "error",
    "warning", "species", "family", "genus", "sequence", "genome", "protein",
    "structure", "primer", "primers", "photo", "photos", "literature",
    "control", "quarantine", "source", "sources", "evidence", "method",
    "methods", "about", "help", "login", "sign in", "sign out", "register",
    "password", "email", "account", "dashboard", "settings", "language",
    "english", "chinese", "submit job", "new job", "job id", "run", "start",
    "stop", "refresh", "back", "continue", "confirm", "select", "clear",
    "upload", "browse", "expand", "collapse", "more", "less", "first", "last",
}

# Values that are data, not UI chrome.
DATA_ALLOW = [
    re.compile(r"^https?://", re.I),
    re.compile(r"^[\w.+-]+@[\w.-]+\.\w+$"),
    re.compile(r"^(?:NC|NZ|NW|YP|NP|XP|WP|XM|XR)_?\d", re.I),
    re.compile(r"^[A-Z]{2,}\d+", re.I),
    re.compile(r"^\d[\d,.\s%×/:-]*$"),
    re.compile(r"^[A-Z][a-z]+ [a-z]+$"),          # binomial-ish
    re.compile(r"\b(?:virus|viroid|spp?\.)\b", re.I),
    re.compile(r"^Run$"),
    re.compile(r"_"),                                  # column names
    re.compile(r"^missing:", re.I),
    re.compile(r"·\s*\d+\s+(?:hosts?|countries?|species?|records?)", re.I),
    re.compile(r"^(?:coat|movement|replication|nuclear|nucleocapsid|transcription|pre-coat|C4|triple gene block)\b.*\bprotein", re.I),
    re.compile(r"^[a-z][a-z0-9 -]+\s+protein(?:\s*\(|$)", re.I),
    re.compile(r"\.(?:docx?|pdf|xlsx?|csv|json|zip|tsv|fa|fasta)$", re.I),
    re.compile(r"^/[\w/.-]+$"),
    re.compile(r"^[A-Z][a-z]+idae\b"),
    re.compile(r"^[A-Z][a-z]+ · (?:Sequence|Host|Vector|Primer|Structure|Symptom|DPV|Literature):"),
    re.compile(r"^(?:Sequence|Host|Vector|Primer|Structure|Symptom|DPV|Literature):"),
    re.compile(r"^[\w.-]+\.(?:docx?|pdf|xlsx?|csv|json|zip|tsv|fa|fasta)\b", re.I),
]

# Additional data values seen on QPD / numbers / compare pages.
DATA_ALLOW += [
    re.compile(r"^G/SPS/", re.I),
    re.compile(r"^<table", re.I),
    re.compile(r"^— no hosted file —$"),
    re.compile(r"^Federal Register of Legislation", re.I),
    re.compile(r"^[\w .-]+ · partial$", re.I),
    re.compile(r"^RVPSD "),
    re.compile(r"^Atlas reconciled "),
    re.compile(r"^\+ [\d,]+ AF2/Modeller"),
    re.compile(r"^\+ this page\."),
    re.compile(r"^/help/"),
    re.compile(r"^Unknown · "),
    re.compile(r"^\(offline\) · evidence$"),
    re.compile(r"^Regulation \(EU\)", re.I),
    re.compile(r"^STATUT OF PLANT QUARANTINE", re.I),
    re.compile(r"^\d+\. MEASURES OF PROTECTION", re.I),
    re.compile(r"^JKI country lists", re.I),
    re.compile(r"^Law No\.", re.I),
    re.compile(r"^Proclamation No\.", re.I),
    re.compile(r"^MINISTRY FOR", re.I),
    re.compile(r"^· JKI country lists", re.I),
    re.compile(r"^[A-Z][A-Za-z0-9 ,.()/-]+ — \d+ pages", re.I),
    re.compile(r"^[A-Z][A-Za-z0-9 ,.()/-]+ \(framework\)", re.I),
    re.compile(r"^NZ MPI export requirements only", re.I),
    re.compile(r"^This list includes \d+ class", re.I),
    re.compile(r"^Quarantine Pests: ", re.I),
    re.compile(r"^\d+ Vector of ", re.I),
    re.compile(r"^\d+\.\d+ Quarantine pests:", re.I),
]

COLLECT_JS = r"""
(opts) => {
  const CJK = /[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]/;
  const SKIP = 'script,style,noscript,template,textarea,code,pre,kbd,samp,'
             + '[contenteditable="true"],#pvdb-lang-btn,.pvdb-lang-toggle';
  const out = [];
  const seen = new Set();
  function visible(el) {
    if (!el || !el.isConnected) return false;
    if (el.closest(SKIP)) return false;
    if (opts.includeHidden) return true;
    if (el.hidden) return false;
    if (el.getAttribute && el.getAttribute('aria-hidden') === 'true') return false;
    try {
      if (el.checkVisibility) {
        if (!el.checkVisibility({checkOpacity: true, checkVisibilityCSS: true})) return false;
      } else {
        const cs = getComputedStyle(el);
        if (cs.display === 'none' || cs.visibility === 'hidden' || cs.opacity === '0') return false;
        if (el.getClientRects().length === 0) return false;
      }
    } catch (e) {
      return false;
    }
    return true;
  }
  function add(kind, text, el) {
    text = (text || '').replace(/\s+/g, ' ').trim();
    if (!text || text.length > 500) return;
    const key = kind + '\u0000' + text;
    if (seen.has(key)) return;
    seen.add(key);
    out.push({
      kind: kind,
      text: text,
      tag: el && el.tagName ? el.tagName.toLowerCase() : '',
      cls: el && typeof el.className === 'string' ? el.className : ''
    });
  }
  const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  let n;
  while ((n = walker.nextNode())) {
    const p = n.parentElement;
    if (!p) continue;
    const isOption = p.tagName === 'OPTION';
    if (!visible(p) && !isOption) continue;
    const t = (n.nodeValue || '').replace(/\s+/g, ' ').trim();
    if (!t) continue;
    if (opts.lang === 'en' && CJK.test(t)) add('text', t, p);
    if (opts.lang === 'zh' && !CJK.test(t) && /[A-Za-z]/.test(t)) add('text-en', t, p);
  }
  document.querySelectorAll('[title],[placeholder],[aria-label],[alt]').forEach(el => {
    if (!visible(el)) return;
    ['title','placeholder','aria-label','alt'].forEach(a => {
      const v = el.getAttribute(a);
      if (!v) return;
      if (opts.lang === 'en' && CJK.test(v)) add(a, v, el);
      if (opts.lang === 'zh' && !CJK.test(v) && /[A-Za-z]/.test(v)) add(a + '-en', v, el);
    });
  });
  if (opts.lang === 'en') {
    document.querySelectorAll('input[type=file]').forEach(el => {
      if (!visible(el)) return;
      if (el.classList.contains('file-native') || el.getAttribute('aria-hidden') === 'true') return;
      out.push({kind: 'native-file-input', text: 'visible native file input (browser-localized button)', tag: 'input', cls: ''});
    });
    const NATIVE = 'input[type="date"],input[type="time"],input[type="datetime-local"],'
                 + 'input[type="month"],input[type="week"],input[type="color"],'
                 + 'video[controls],audio[controls]';
    document.querySelectorAll(NATIVE).forEach(el => {
      if (!visible(el)) return;
      const tag = el.tagName.toLowerCase();
      const typ = el.getAttribute('type') || 'controls';
      out.push({kind: 'native-control', text: tag + '[' + typ + '] (browser-localized UI)', tag: tag, cls: ''});
    });
  }
  return out;
}
"""


@dataclass
class Finding:
    kind: str
    text: str
    tag: str = ""
    cls: str = ""


@dataclass
class PageResult:
    path: str
    status: int = 0
    error: str = ""
    findings: list[Finding] = field(default_factory=list)
    skipped: bool = False


def fetch_sitemap_paths(base: str) -> list[str]:
    url = base.rstrip("/") + "/sitemap.xml"
    req = urllib.request.Request(url, headers={"User-Agent": "pvdb-i18n-audit/1.0"})
    with urllib.request.urlopen(req, timeout=30) as r:
        data = r.read()
    root = ET.fromstring(data)
    paths = []
    for loc in root.iter():
        if loc.tag.endswith("loc") and loc.text:
            p = urllib.parse.urlparse(loc.text.strip()).path or "/"
            paths.append(p)
    return paths


def discover_pages(base: str, max_virus: int) -> list[str]:
    paths = fetch_sitemap_paths(base)
    non_virus = [p for p in paths if not p.startswith("/virus/")]
    virus = [p for p in paths if p.startswith("/virus/")]
    # Evenly sample virus profiles instead of taking the first N alphabetically.
    if max_virus > 0 and virus:
        step = max(1, len(virus) // max_virus)
        virus = virus[::step][:max_virus]
    else:
        virus = []
    out = []
    for p in non_virus + virus + EXTRA_PATHS:
        if p not in out:
            out.append(p)
    return out


def is_data_value(text: str) -> bool:
    return any(rx.search(text) for rx in DATA_ALLOW)


def is_ui_english(text: str) -> bool:
    if is_data_value(text):
        return False
    low = text.lower().strip(" .:·|/-")
    if not low or len(low) > 90:
        return False
    words = re.findall(r"[a-z]+", low)
    if not words:
        return False
    if low in UI_WORDS:
        return True
    return any(w in UI_WORDS for w in words) and len(words) <= 8


def load_allowlist(path: str | None) -> list[re.Pattern]:
    out = []
    if not path:
        return out
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            out.append(re.compile(line))
    return out


def scan_page(ctx, base: str, path: str, lang: str, wait_ms: int, allow: list[re.Pattern],
              include_hidden: bool = False) -> PageResult:
    result = PageResult(path=path)
    url = base.rstrip("/") + path
    page = ctx.new_page()
    page.set_default_timeout(45000)
    try:
        resp = page.goto(url, wait_until="domcontentloaded", timeout=45000)
        result.status = resp.status if resp else 0
        if result.status and result.status >= 400:
            result.error = "HTTP %s" % result.status
            return result
        # Give the page's own scripts, data fetches and the vocab fetch time to finish.
        try:
            page.wait_for_load_state("networkidle", timeout=8000)
        except PWTimeout:
            pass
        page.wait_for_timeout(wait_ms)
        try:
            page.evaluate("() => { if (window.PVDB_i18n) PVDB_i18n.apply(); }")
        except Exception:
            pass
        page.wait_for_timeout(400)
        items = page.evaluate(COLLECT_JS, {"lang": lang, "includeHidden": include_hidden})
    except PWTimeout as e:
        result.error = "timeout: %s" % str(e)[:160]
        return result
    except Exception as e:
        result.error = str(e)[:200]
        return result
    finally:
        try:
            page.close()
        except Exception:
            pass

    for it in items:
        text = it.get("text", "")
        if lang == "zh":
            if not is_ui_english(text):
                continue
        if any(rx.search(text) for rx in allow):
            continue
        result.findings.append(Finding(it.get("kind", ""), text, it.get("tag", ""), it.get("cls", "")))
    return result


def print_report(results: Iterable[PageResult], lang: str, strict_zh: bool) -> int:
    failures = 0
    checked = 0
    for r in results:
        if r.skipped:
            continue
        if r.error:
            print("SKIP %-42s %s" % (r.path, r.error))
            continue
        checked += 1
        if not r.findings:
            print("OK   %-42s" % r.path)
            continue
        failures += 1
        print("FAIL %-42s (%d)" % (r.path, len(r.findings)))
        for f in r.findings[:8]:
            print("       [%s] %s" % (f.kind, f.text[:180]))
        if len(r.findings) > 8:
            print("       ... %d more" % (len(r.findings) - 8))
    print("\n%d pages checked, %d page(s) with findings (mode=%s)" % (checked, failures, lang))
    if lang == "zh" and not strict_zh:
        return 0
    return 1 if failures else 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Single-language audit for PVDB pages")
    ap.add_argument("--base", default="https://39.106.101.94", help="site root")
    ap.add_argument("--lang", choices=["en", "zh", "both"], default="en")
    ap.add_argument("--pages", help="comma-separated paths or a file with one path per line")
    ap.add_argument("--max-virus", type=int, default=5, help="number of /virus/ profiles to sample")
    ap.add_argument("--wait", type=int, default=3000, help="ms to wait after DOMContentLoaded")
    ap.add_argument("--quick", action="store_true", help="shortcut for --wait 1500")
    ap.add_argument("--include-hidden", action="store_true", help="also scan hidden nodes")
    ap.add_argument("--allow", help="file with one regex per line to ignore")
    ap.add_argument("--json", help="write full JSON report")
    ap.add_argument("--md", help="write Markdown report")
    ap.add_argument("--strict-zh", action="store_true", help="fail on ZH-mode findings too")
    ap.add_argument("--discover-only", action="store_true", help="print discovered paths and exit")
    args = ap.parse_args(argv)

    if sync_playwright is None:
        print("Playwright is not installed. Run: pip install playwright && playwright install chromium", file=sys.stderr)
        return 2

    if args.pages:
        if Path(args.pages).exists():
            pages = [ln.strip() for ln in Path(args.pages).read_text(encoding="utf-8").splitlines() if ln.strip() and not ln.startswith("#")]
        else:
            pages = [p.strip() for p in args.pages.split(",") if p.strip()]
    else:
        pages = discover_pages(args.base, args.max_virus)

    pages = ["/" + p.lstrip("/") for p in pages]

    if args.discover_only:
        for p in pages:
            print(p)
        return 0

    wait_ms = 1500 if args.quick else args.wait
    allow = load_allowlist(args.allow)
    langs = ["en", "zh"] if args.lang == "both" else [args.lang]
    all_results: dict[str, list[PageResult]] = {}

    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        for lang in langs:
            ctx = browser.new_context(locale="en-US" if lang == "en" else "zh-CN", ignore_https_errors=True)
            ctx.add_init_script("try{localStorage.setItem('pvdb_lang', %r);}catch(e){}" % lang)
            results = []
            print("=== %s mode ===" % lang.upper())
            for path in pages:
                results.append(scan_page(ctx, args.base, path, lang, wait_ms, allow, args.include_hidden))
            all_results[lang] = results
            ctx.close()
        browser.close()

    rc = 0
    for lang in langs:
        rc |= print_report(all_results[lang], lang, args.strict_zh)
        print()

    if args.json:
        payload = {
            lang: [
                {
                    "path": r.path,
                    "status": r.status,
                    "error": r.error,
                    "findings": [f.__dict__ for f in r.findings],
                }
                for r in rs
            ]
            for lang, rs in all_results.items()
        }
        Path(args.json).write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        print("JSON -> %s" % args.json)
    if args.md:
        lines = ["# i18n audit", ""]
        for lang, rs in all_results.items():
            lines += ["## %s mode" % lang.upper(), ""]
            for r in rs:
                if r.error:
                    lines.append("- SKIP `%s` — %s" % (r.path, r.error))
                elif r.findings:
                    lines.append("- FAIL `%s` — %d finding(s)" % (r.path, len(r.findings)))
                    for f in r.findings[:12]:
                        lines.append("  - `[%s]` %s" % (f.kind, f.text.replace("`", "'")))
                else:
                    lines.append("- OK `%s`" % r.path)
            lines.append("")
        Path(args.md).write_text("\n".join(lines), encoding="utf-8")
        print("Markdown -> %s" % args.md)
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
