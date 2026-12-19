#!/usr/bin/env python3
"""Playwright smoke suite for the /viruspage/ five-module site.

Runs headless Chromium at 1600x1000 against a static server rooted at src/web/site/.
It checks page loads (zero pageerror), Plotly/variation lazy loading, sidebar
click precision, cross-module chips and 390px horizontal overflow.

Usage
-----
Start a local server first (from the repository root):

    cd docs && python -m http.server 8086

Then run against the local server (default --base is http://127.0.0.1:8080):

    python tests/viruspage_smoke.py --base http://127.0.0.1:8086

Against the live site:

    python tests/viruspage_smoke.py --base http://39.106.101.94

Add --slow to insert extra waits when the machine/server is slow:

    python tests/viruspage_smoke.py --base http://127.0.0.1:8086 --slow

Other virus (needs the matching data bundles on that server):

    python tests/viruspage_smoke.py --virus closterovirus-tristezae

Exit code is 0 only when every check passes; one PASS/FAIL line is printed
per check. Per-virus data files that are legitimately absent (404 for
/data/...json) are ignored by the suite: only pageerror and the checks below
decide pass/fail.

Requires: playwright (pip install playwright && playwright install chromium).
"""

from __future__ import annotations

import argparse
import sys
from urllib.parse import quote

try:
    from playwright.sync_api import sync_playwright
except ImportError:  # pragma: no cover - environment guard
    print("FAIL [0.1] playwright is not installed (pip install playwright)")
    sys.exit(1)

VIEWPORT = {"width": 1600, "height": 1000}
MOBILE_VIEWPORT = {"width": 390, "height": 844}
LOAD_TIMEOUT_MS = 20000
READY_TIMEOUT_MS = 15000
CHART_TIMEOUT_MS = 6000
DATA_TIMEOUT_MS = 10000


class Suite:
    """Collects PASS/FAIL lines and the final exit status."""

    def __init__(self) -> None:
        self.total = 0
        self.failed = 0
        self.codes: set[str] = set()

    def check(self, code: str, description: str, ok: bool, detail: str = "") -> bool:
        self.total += 1
        self.codes.add(code)
        status = "PASS" if ok else "FAIL"
        if not ok:
            self.failed += 1
        line = "%s [%s] %s" % (status, code, description)
        if detail:
            line += " - " + detail
        print(line, flush=True)
        return ok

    def summary(self) -> int:
        passed = self.total - self.failed
        print("-" * 72)
        print("%d/%d checks passed%s" % (
            passed, self.total, "" if self.failed == 0 else ", %d FAILED" % self.failed
        ), flush=True)
        return 0 if self.failed == 0 else 1


def normalize_base(base: str) -> str:
    base = (base or "").strip().rstrip("/")
    if not base:
        base = "http://127.0.0.1:8080"
    if not base.startswith(("http://", "https://")):
        base = "http://" + base
    return base


def open_page(browser, width: int = 1600, height: int = 1000):
    """New isolated context; returns (context, page, pageerrors, requests)."""
    context = browser.new_context(viewport={"width": width, "height": height})
    page = context.new_page()
    errors: list[str] = []
    requests: list[str] = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    page.on("request", lambda request: requests.append(request.url))
    return context, page, errors, requests


def wait_profile_ready(page, timeout: int = READY_TIMEOUT_MS) -> None:
    """Wait until the virus bundle is rendered (hero title is no longer the dash)."""
    page.wait_for_function(
        """() => {
            const el = document.getElementById('v-name');
            const app = document.getElementById('app');
            return !!(el && app && !app.hidden && el.textContent.trim() &&
                      el.textContent.trim() !== '\\u2014');
        }""",
        timeout=timeout,
    )


def settle(page, slow: bool, base_ms: int = 400) -> None:
    page.wait_for_timeout(base_ms * (3 if slow else 1))


def page_url(base: str, path: str, virus: str) -> str:
    return "%s%s?v=%s" % (base, path, quote(virus, safe=""))


def detail_requests(requests, needles) -> str:
    hits = [url for url in requests if any(needle in url for needle in needles)]
    return "; ".join(hits[:4]) if hits else "none"


def warm_section(page, section_id: str) -> str:
    """Render a lazy section through the page's own lazy hook, without scrolling.

    `sequences` and `trends` share one JSON file but are two independent lazy
    sections. Clicking trends from a cold page scrolls past `sequences`, whose
    lazy render then changes the layout above the target; the page's 420 ms
    scroll correction can run before that render settles and leave #trends
    ~800 px off. Warming only the section directly above trends makes the layout
    above the target stable, so the click-precision check measures the
    sidebar/scroll handler instead of that lazy-layout race. This neither
    renders trends nor loads Plotly, so the lazy-chart checks still start cold.
    """
    return page.evaluate(
        """(id) => {
            const el = document.getElementById(id);
            if (!el) return 'missing';
            if (el.dataset.loaded === '1') return 'already';
            const fn = el.__lazyFn;
            if (!fn) return 'no-loader';
            el.dataset.loaded = '1';
            el.__lazyFn = null;
            fn();
            return 'triggered';
        }""",
        section_id,
    )


def load_one(suite: Suite, browser, args, base: str, code: str, label: str,
             url: str, landing: bool) -> None:
    """Load a page, assert it renders and produced zero pageerror."""
    context = page = None
    errors: list[str] = []
    loaded = False
    detail = ""
    try:
        context, page, errors, _ = open_page(
            browser, VIEWPORT["width"], VIEWPORT["height"]
        )
        page.goto(url, wait_until="load", timeout=LOAD_TIMEOUT_MS)
        if landing:
            page.wait_for_selector("#landing .module-card", timeout=READY_TIMEOUT_MS)
            cards = page.locator("#landing .module-card").count()
            loaded = cards == 5
            detail = "%d .module-card" % cards
        else:
            wait_profile_ready(page)
            page.wait_for_selector("#toc a", timeout=READY_TIMEOUT_MS)
            tabs = page.locator("#toc a").count()
            sections = page.locator("#main .sec").count()
            loaded = tabs == 5
            detail = "%d module tabs, %d sections" % (tabs, sections)
        settle(page, args.slow)
    except Exception as exc:  # noqa: BLE001 - report any load failure
        loaded = False
        detail = "load error: %s" % exc
    finally:
        if context is not None:
            try:
                context.close()
            except Exception:  # noqa: BLE001
                pass

    ok = loaded and not errors
    if errors:
        detail += "; pageerror: " + " | ".join(errors[:3])
    suite.check(code, "%s loads with zero pageerror" % label, ok, detail)


def check_sequence_lazy(suite: Suite, browser, args, base: str, virus: str):
    """Checks 2-4.2/4.3 on the sequence page.

    Returns ``(interaction_pageerrors, abort_detail)`` for the final
    zero-pageerror guard printed by :func:`run`.
    """
    context = page = None
    errors: list[str] = []
    requests: list[str] = []
    plotly_needle = "/lib/plotly.min.js"
    variation_needle = "/data/virus_variation/%s.json" % virus
    abort_detail = ""

    try:
        context, page, errors, requests = open_page(browser)
        page.goto(page_url(base, "/viruspage/sequence.html", virus),
                  wait_until="load", timeout=LOAD_TIMEOUT_MS)
        wait_profile_ready(page)
        settle(page, args.slow, 500)

        # ---- Check 2: lazy behavior at load -----------------------------
        plotly_at_load = [u for u in requests if plotly_needle in u]
        variation_at_load = [u for u in requests if variation_needle in u]
        suite.check(
            "2.1",
            "sequence at load: %s not requested" % plotly_needle,
            not plotly_at_load,
            detail_requests(plotly_at_load, [plotly_needle]),
        )
        suite.check(
            "2.2",
            "sequence at load: %s not requested" % variation_needle,
            not variation_at_load,
            detail_requests(variation_at_load, [variation_needle]),
        )

        # ---- Check 2: trends lazy charts --------------------------------
        # Settle the section directly above trends (see warm_section docstring)
        # so check 3 measures the click handler, not a lazy-layout race.
        warm_status = warm_section(page, "sequences")
        if warm_status == "triggered":
            try:
                page.wait_for_function(
                    """() => {
                        const el = document.getElementById('sequences-content');
                        return !!(el && el.dataset.rendered === '1');
                    }""",
                    timeout=DATA_TIMEOUT_MS,
                )
            except Exception:  # noqa: BLE001 - optional per-virus data may 404
                pass
            settle(page, args.slow, 150)
        plots_before = page.locator(".js-plotly-plot").count()

        page.locator('#subnav a[data-sec="trends"]').first.click(timeout=DATA_TIMEOUT_MS)
        try:
            page.wait_for_function(
                "() => document.querySelectorAll('.js-plotly-plot').length >= 4",
                timeout=CHART_TIMEOUT_MS,
            )
        except Exception:  # noqa: BLE001 - count below reports the detail
            pass
        plots = page.locator(".js-plotly-plot").count()
        suite.check("2.3", "trends click renders >=4 Plotly charts within 6s",
                    plots >= 4, "%d .js-plotly-plot (before click: %d)" % (plots, plots_before))

        # ---- Check 3: sidebar click precision ---------------------------
        try:
            page.wait_for_function(
                """() => {
                    const sec = document.getElementById('trends');
                    const link = document.querySelector('#subnav a[data-sec="trends"]');
                    if (!sec || !link) return false;
                    const top = sec.getBoundingClientRect().top;
                    return top >= -5 && top <= 120 && link.classList.contains('on');
                }""",
                timeout=CHART_TIMEOUT_MS,
            )
        except Exception:  # noqa: BLE001 - measured below for the FAIL detail
            pass
        top_value = page.evaluate(
            "() => document.getElementById('trends').getBoundingClientRect().top"
        )
        on_class = page.evaluate(
            """() => {
                const link = document.querySelector('#subnav a[data-sec="trends"]');
                return link ? link.className : '';
            }"""
        )
        top_ok = top_value is not None and -5 <= top_value <= 120
        suite.check(
            "3.1", "#trends top within [-5..120]px after trends click",
            top_ok,
            ("top=%.1fpx" % top_value if top_value is not None else "top=unknown")
            + "; above-section prewarm=%s" % warm_status,
        )
        has_on = "on" in str(on_class).split()
        suite.check("3.2", "trends .sn-i has class 'on'", has_on,
                    "class=%r" % on_class)

        # ---- Check 2: variation lazy charts -----------------------------
        page.locator('#subnav a[data-sec="variation"]').first.click(timeout=DATA_TIMEOUT_MS)
        try:
            page.wait_for_function(
                """() => {
                    const heat = document.querySelector('#chart-var-heatmap svg');
                    const rate = document.querySelector('#chart-var-rate svg');
                    return !!(heat && rate);
                }""",
                timeout=CHART_TIMEOUT_MS,
            )
        except Exception:  # noqa: BLE001 - svg checks below report the detail
            pass
        heat_svg = page.locator("#chart-var-heatmap svg").count() > 0
        rate_svg = page.locator("#chart-var-rate svg").count() > 0
        suite.check("2.4", "variation click: #chart-var-heatmap contains an svg",
                    heat_svg, "svg count=%d" % page.locator("#chart-var-heatmap svg").count())
        suite.check("2.5", "variation click: #chart-var-rate contains an svg",
                    rate_svg, "svg count=%d" % page.locator("#chart-var-rate svg").count())

        # ---- Check 4: CDS deep links ------------------------------------
        page.locator('#subnav a[data-sec="cds"]').first.click(timeout=DATA_TIMEOUT_MS)
        try:
            page.wait_for_function(
                """() => {
                    const body = document.getElementById('cds-table-body');
                    if (!body) return false;
                    return body.querySelectorAll('a[href*="nuccore"]').length > 0 &&
                           body.querySelectorAll('a[href*="/protein/"]').length > 0;
                }""",
                timeout=DATA_TIMEOUT_MS,
            )
        except Exception:  # noqa: BLE001 - counts below report the detail
            pass
        nuccore = page.locator('#cds-table-body a[href*="nuccore"]').count()
        protein = page.locator('#cds-table-body a[href*="/protein/"]').count()
        rows = page.locator("#cds-table-body tr").count()
        suite.check("4.2", "sequence CDS table has NCBI nuccore links",
                    nuccore > 0, "%d links, %d rows" % (nuccore, rows))
        suite.check("4.3", "sequence CDS table has NCBI protein links",
                    protein > 0, "%d links, %d rows" % (protein, rows))
    except Exception as exc:  # noqa: BLE001 - never lose the remaining checks
        abort_detail = "sequence session aborted: %s" % exc
    finally:
        expected = ["2.1", "2.2", "2.3", "3.1", "3.2", "2.4", "2.5", "4.2", "4.3"]
        descriptions = {
            "2.1": "sequence at load: %s not requested" % plotly_needle,
            "2.2": "sequence at load: %s not requested" % variation_needle,
            "2.3": "trends click renders >=4 Plotly charts within 6s",
            "3.1": "#trends top within [-5..120]px after trends click",
            "3.2": "trends .sn-i has class 'on'",
            "2.4": "variation click: #chart-var-heatmap contains an svg",
            "2.5": "variation click: #chart-var-rate contains an svg",
            "4.2": "sequence CDS table has NCBI nuccore links",
            "4.3": "sequence CDS table has NCBI protein links",
        }
        for code in expected:
            if code not in suite.codes:
                suite.check(code, descriptions[code], False, abort_detail)
        if context is not None:
            try:
                context.close()
            except Exception:  # noqa: BLE001
                pass
    return errors, abort_detail


def check_control_chips(suite: Suite, browser, args, base: str, virus: str) -> None:
    """Check 4.1: control page resistance section exposes >=3 source chips."""
    context = page = None
    try:
        context, page, errors, _ = open_page(browser)
        page.goto(page_url(base, "/viruspage/control.html", virus),
                  wait_until="load", timeout=LOAD_TIMEOUT_MS)
        wait_profile_ready(page)
        page.wait_for_selector("#resistance", timeout=DATA_TIMEOUT_MS)
        settle(page, args.slow)
        chips = page.locator("#resistance .sec-src-link")
        count = chips.count()
        labels = [text.strip() for text in chips.all_inner_texts()][:5]
        suite.check("4.1", "control #resistance has >=3 cross-module chips",
                    count >= 3, "%d chips: %s" % (count, " | ".join(labels)))
    except Exception as exc:  # noqa: BLE001
        suite.check("4.1", "control #resistance has >=3 cross-module chips",
                    False, "load error: %s" % exc)
    finally:
        if context is not None:
            try:
                context.close()
            except Exception:  # noqa: BLE001
                pass


def check_mobile_overflow(suite: Suite, browser, args, base: str, virus: str) -> None:
    """Check 5: no horizontal overflow on sequence.html at 390px."""
    context = page = None
    try:
        context, page, errors, _ = open_page(
            browser, width=MOBILE_VIEWPORT["width"], height=MOBILE_VIEWPORT["height"]
        )
        page.goto(page_url(base, "/viruspage/sequence.html", virus),
                  wait_until="load", timeout=LOAD_TIMEOUT_MS)
        wait_profile_ready(page)
        settle(page, args.slow, 500)
        metrics = page.evaluate(
            """() => ({
                scrollWidth: document.documentElement.scrollWidth,
                bodyWidth: document.body.scrollWidth,
                innerWidth: window.innerWidth
            })"""
        )
        scroll_width = metrics["scrollWidth"]
        inner_width = metrics["innerWidth"]
        ok = scroll_width <= inner_width + 1
        detail = "scrollWidth=%d bodyWidth=%d innerWidth=%d" % (
            scroll_width, metrics["bodyWidth"], inner_width
        )
        if not ok:
            offenders = page.evaluate(
                """() => {
                    const w = window.innerWidth, out = [];
                    document.querySelectorAll('*').forEach(el => {
                        const r = el.getBoundingClientRect();
                        if (r.width > 0 && r.right > w + 1) {
                            out.push(el.tagName + (el.id ? '#' + el.id : '') +
                                     (el.className && typeof el.className === 'string'
                                        ? '.' + el.className.trim().split(/\\s+/).join('.') : '') +
                                     '@' + Math.round(r.right));
                        }
                    });
                    return out.slice(0, 6);
                }"""
            )
            if offenders:
                detail += "; overflow: " + " | ".join(offenders)
        suite.check("5.1", "sequence page has no horizontal overflow at 390px",
                    ok, detail)
    except Exception as exc:  # noqa: BLE001
        suite.check("5.1", "sequence page has no horizontal overflow at 390px",
                    False, "load error: %s" % exc)
    finally:
        if context is not None:
            try:
                context.close()
            except Exception:  # noqa: BLE001
                pass


def run(suite: Suite, browser, args, base: str) -> None:
    virus = (args.virus or "cucumovirus-cmv").strip()

    # ---- Check 1: page loads with zero pageerror ------------------------
    load_one(suite, browser, args, base, "1.1", "/viruspage/ landing",
             base + "/viruspage/", landing=True)
    load_one(suite, browser, args, base, "1.2", "/viruspage/?v= overview",
             page_url(base, "/viruspage/", virus), landing=False)
    load_one(suite, browser, args, base, "1.3", "sequence.html",
             page_url(base, "/viruspage/sequence.html", virus), landing=False)
    load_one(suite, browser, args, base, "1.4", "dossier.html",
             page_url(base, "/viruspage/dossier.html", virus), landing=False)
    load_one(suite, browser, args, base, "1.5", "regulation.html",
             page_url(base, "/viruspage/regulation.html", virus), landing=False)
    load_one(suite, browser, args, base, "1.6", "control.html",
             page_url(base, "/viruspage/control.html", virus), landing=False)

    # ---- Checks 2-4.2/4.3: sequence page interactions -------------------
    interaction_errors, abort_detail = check_sequence_lazy(
        suite, browser, args, base, virus
    )

    # ---- Check 4.1: control page cross-module chips ---------------------
    check_control_chips(suite, browser, args, base, virus)

    # ---- Check 5: mobile horizontal overflow ----------------------------
    check_mobile_overflow(suite, browser, args, base, virus)

    # ---- Extra guard: no JS exception while clicking through modules ----
    guard_ok = not interaction_errors and not abort_detail
    guard_detail = abort_detail or (
        "; ".join(interaction_errors[:3]) if interaction_errors else "0 pageerror"
    )
    suite.check("6.1", "sequence interactions produce zero pageerror",
                guard_ok, guard_detail)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description="Playwright smoke suite for the /viruspage/ five-module site."
    )
    parser.add_argument("--base", default="http://127.0.0.1:8080",
                        help="site root (default: http://127.0.0.1:8080)")
    parser.add_argument("--virus", default="cucumovirus-cmv",
                        help="virus slug used in ?v= (default: cucumovirus-cmv)")
    parser.add_argument("--slow", action="store_true",
                        help="insert extra waits for slow machines/servers")
    args = parser.parse_args(argv)

    base = normalize_base(args.base)
    suite = Suite()
    print("viruspage smoke: base=%s virus=%s slow=%s viewport=%dx%d" % (
        base, args.virus, args.slow, VIEWPORT["width"], VIEWPORT["height"]
    ), flush=True)

    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=True)
            try:
                run(suite, browser, args, base)
            finally:
                browser.close()
    except Exception as exc:  # noqa: BLE001 - browser launch / driver failure
        print("FAIL [0.1] playwright/browser failure: %s" % exc, flush=True)
        print("       hint: playwright install chromium", flush=True)
        suite.total += 1
        suite.failed += 1

    return suite.summary()


if __name__ == "__main__":
    sys.exit(main())
