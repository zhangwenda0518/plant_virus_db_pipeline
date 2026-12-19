# -*- coding: utf-8 -*-
"""Tests for the Help four-section restructure, Implementation page and tool help assistant.

Covers:
* src/web/site/help/index.html — grouped navigation links, preserved anchors, no malformed
  ``data-i18n`` attributes, no duplicate ids and an unaffected guide-card filter.
* src/web/site/help/implementation.html — head metadata, single favicon, canonical/OG tags,
  inline accessible architecture SVG, required routes/ports/content, balanced
  markup and no stale methods.html link.
* src/web/site/lib/help-assistant.js — Node syntax check (when available), path mapping for
  every tool page, 500-char limit, PVDB_help export, safe DOM rendering (no raw
  HTML APIs) and schema/fallback references.
* No new ``.bak`` files next to the owned deliverables.
"""
from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

import pytest
from bs4 import BeautifulSoup

ROOT = Path(__file__).resolve().parents[1]
HELP_INDEX = ROOT / "src/web/site" / "help" / "index.html"
IMPL = ROOT / "src/web/site" / "help" / "implementation.html"
HELP_JS = ROOT / "src/web/site" / "lib" / "help-assistant.js"
THIS_FILE = Path(__file__).resolve()

UNCLOSED_I18N = re.compile(r'data-i18n="[^"\n]*<')


def _soup(path: Path) -> BeautifulSoup:
    return BeautifulSoup(path.read_text(encoding="utf-8"), "html.parser")


# ---------------------------------------------------------------------------
# Help index: four sections + unchanged existing content
# ---------------------------------------------------------------------------

def test_help_index_grouped_navigation_and_links() -> None:
    html = HELP_INDEX.read_text(encoding="utf-8")
    soup = _soup(HELP_INDEX)

    section = soup.find(id="help-sections")
    assert section is not None, "missing #help-sections"
    # The public edition uses cards; the grouped layout exposes the same
    # destinations under headings. Enforce each layout's full link contract.
    if section.name == "section":
        assert "four-sections" in (section.get("class") or [])
        cards = section.find_all("a", class_="fs-card")
        assert [card.get("href") for card in cards] == [
            "#quickstart", "/help/parameter-wiki.html", "/help/output-formats.html", "/help/implementation.html",
        ]
        for card in cards:
            assert "card" not in (card.get("class") or [])
            assert card.get_text(" ", strip=True)
    else:
        assert section.name == "nav" and section.get("aria-label") == "Help Center"
        groups = section.find_all("div", recursive=False)
        expected = {
            "Learn PVDP": ["#quickstart", "/help/tutorial-zh.html", "#examples", "#faq"],
            "Tool guides": ["#guide-search", "#module-matrix", "/help/parameter-wiki.html", "/help/output-formats.html"],
            "Technical reference": ["/help/api.html", "/help/implementation.html", "#methods", "/citation.html"],
        }
        assert [group.h2.get_text(strip=True) for group in groups] == list(expected)
        for group, hrefs in zip(groups, expected.values()):
            links = group.find_all("a")
            assert [link.get("href") for link in links] == hrefs
            for link in links:
                assert "card" not in (link.get("class") or [])
                assert link.get_text(" ", strip=True)
                href = link["href"]
                if href.startswith("#"):
                    assert soup.find(id=href[1:]) is not None, href
                else:
                    assert (HELP_INDEX.parents[1] / href.lstrip("/")).is_file(), href

    # Strip sits after hero and before the quickstart section.
    assert html.index('id="help-sections"') < html.index('id="quickstart"')


def test_help_index_preserves_existing_anchors_and_filter() -> None:
    html = HELP_INDEX.read_text(encoding="utf-8")
    soup = _soup(HELP_INDEX)

    for anchor in ("quickstart", "examples", "module-matrix", "guides", "faq", "methods", "boundaries"):
        assert soup.find(id=anchor) is not None, f"missing anchor #{anchor}"

    # Existing guide filter still targets `.wrap > .grid .card` and the count
    # label remains present; the navigation groups are outside that selector.
    assert "querySelectorAll('.wrap > .grid .card')" in html
    assert soup.find(id="help-filter") is not None
    assert soup.find(id="help-count") is not None
    assert not soup.find(id="help-sections").find_all(class_="card")


def test_help_index_head_and_markup_integrity() -> None:
    html = HELP_INDEX.read_text(encoding="utf-8")
    soup = _soup(HELP_INDEX)

    assert not UNCLOSED_I18N.search(html), "malformed data-i18n attribute containing '<'"
    ids = [node.get("id") for node in soup.find_all(id=True)]
    duplicates = sorted({i for i in ids if ids.count(i) > 1})
    assert not duplicates, f"duplicate ids: {duplicates}"
    canonical = soup.find("link", rel="canonical")
    assert canonical and canonical.get("href") == "https://plantvirusdb.top/help/"
    icons = soup.find_all("link", rel=lambda v: bool(v) and "icon" in v)
    assert len(icons) == 1 and icons[0].get("href") == "/favicon.svg"


# ---------------------------------------------------------------------------
# Implementation & Architecture page
# ---------------------------------------------------------------------------

def test_implementation_head_metadata() -> None:
    html = IMPL.read_text(encoding="utf-8")
    assert "</head>" in html
    head = html.split("</head>", 1)[0]

    assert len(re.findall(r"<meta\s+charset", head, re.I)) == 1
    assert len(re.findall(r'name=["\']viewport', head)) == 1
    icons = re.findall(r'rel="(?:shortcut )?icon"', head)
    assert len(icons) == 1, "favicon link must be exactly 1"
    assert '<link rel="icon" type="image/svg+xml" href="/favicon.svg">' in head

    assert '<link rel="canonical" href="https://plantvirusdb.top/help/implementation.html">' in html
    assert len(re.findall(r'name="description"', head)) == 1
    for prop in ("og:title", "og:description", "og:url"):
        assert 'property="%s"' % prop in head
    assert 'property="og:url" content="https://plantvirusdb.top/help/implementation.html"' in head
    assert '<meta name="twitter:card"' in head

    assert "Implementation &amp; Architecture — Plant Virus DB" in head
    assert "实现与架构" in head

    scripts = re.findall(r'<script[^>]+src="([^"]+)"', html)
    assert any(x.startswith("/lib/site-nav.js?v=") for x in scripts)
    assert "/i18n.js?v=9" in scripts
    assert "2026-12-17" in html
    assert not UNCLOSED_I18N.search(html)


def test_implementation_svg_diagram() -> None:
    html = IMPL.read_text(encoding="utf-8")
    soup = _soup(IMPL)

    assert re.search(r"<svg\b", html), "inline SVG diagram missing"
    # No external images/objects in the architecture page.
    assert "<img" not in html.lower()
    svgs = soup.find_all("svg")
    assert svgs
    svg = svgs[0]
    assert svg.get("viewbox"), "SVG viewBox missing"
    assert (svg.get("width") or "").strip() == "100%"
    assert svg.find("title") is not None and svg.find("desc") is not None
    assert svg.get("role") == "img"
    assert svg.get("aria-labelledby")

    diagram_text = svg.get_text(" ", strip=True)
    for needle in (
        "Browser",
        "nginx",
        "src/web/site/",
        "API Gateway",
        ":5010",
        "tools/vgv_jobs",
        ":8072",
        "/tools/evolution/api/",
        "/tools/vgv/api/",
        "/task-center/",
        "/account/",
        "/submit/api/",
        "job_registry/jobs.sqlite",
        "tools/analyze_jobs",
        ":8073",
        "/analyze/api/",
        "summary.tsv",
        "blocks.json",
        "manifest.json",
        "uncertain/",
        "TaxaBLAST :5031",
        "Virus-Identify :5004",
        "ORF / Protein annotation :8160",
        "Primers :5000",
        "Knowledge RAG :5002",
        "Literature :5003",
        "Storage & artifacts",
        "WASM",
        "no upload",
        "Legend",
    ):
        assert needle in diagram_text, f"architecture diagram missing: {needle!r}"


def test_implementation_links_and_content() -> None:
    html = IMPL.read_text(encoding="utf-8")
    soup = _soup(IMPL)
    hrefs = {a.get("href") for a in soup.find_all("a", href=True)}

    for href in (
        "/help/",
        "/help/parameter-wiki.html",
        "/help/output-formats.html",
        "/help/api-tools.html",
        "/help/#methods",
        "/help/#quickstart",
        "/help/tutorial-zh.html",
        "/analyze/",
        "/examples/",
        "/statistics/",
        "/statistics/coverage/",
        "/task-center/",
        "/task-center/?jobID=",
        "/api/v1/",
        "/numbers.html",
        "/evidence/",
        "/citation.html",
    ):
        assert href in hrefs, f"missing required link: {href}"

    # The stale per-page methods URL must not be linked; use /help/#methods.
    assert not any("methods.html" in href for href in hrefs)

    for needle in (
        "DATA_VERSION",
        "pvdb_jobs",
        "registry.py",
        "store.py",
        "openapi.py",
        "tools/analyze_jobs",
        "tools/vgv_jobs",
        "pvdb_retention.py",
        "pvdb_guest",
        "/api/v1/",
        "/analyze/api/",
        "/task-center/api/lookup?jobID=",
        "/task-center/api/queue",
        "/taxablast/api/jobs",
        "/tools/evolution/api/submit",
        "/task-center/?jobID=",
        "3 days",
        "DATA_VERSION",
        "2026-12-17",
        "No third-party trackers",
    ):
        assert needle in html, f"implementation page missing: {needle!r}"

    # All tool/module families from the assignment are represented in the table.
    for needle in (
        "REST API v1 Gateway",
        "Task Center",
        "Analyze workbench",
        "Virus-Evolution / VGV",
        "TaxaBLAST",
        "Virus-Identify (Identify)",
        "ORF &amp; Protein Annotation",
        "Detection Primers",
        "Knowledge RAG",
        "Literature Tracker",
        "PV-miRNA (PAMIRDB)",
        "Protein structures &amp; docking",
        "Explore &amp; virus profiles",
        "Browser-local WASM tools",
        "wasm-consensus",
        "/tools/sdt/",
        "/tools/phylo/",
        "/tools/walrus/",
    ):
        assert needle in html, f"module map missing: {needle!r}"


def test_implementation_markup_balance() -> None:
    html = IMPL.read_text(encoding="utf-8")
    soup = _soup(IMPL)

    assert len(re.findall(r"<div\b", html)) == len(re.findall(r"</div>", html))
    assert len(re.findall(r"<svg\b", html)) == len(re.findall(r"</svg>", html))
    assert len(re.findall(r"<g\b", html)) == len(re.findall(r"</g>", html))
    ids = [node.get("id") for node in soup.find_all(id=True)]
    duplicates = sorted({i for i in ids if ids.count(i) > 1})
    assert not duplicates, f"duplicate ids: {duplicates}"
    assert soup.find(id="pipeline") and soup.find(id="architecture")
    assert soup.find(id="jobs") and soup.find(id="module-map") and soup.find(id="boundaries")


# ---------------------------------------------------------------------------
# Help assistant JS
# ---------------------------------------------------------------------------

def test_help_assistant_static_contract() -> None:
    js = HELP_JS.read_text(encoding="utf-8")

    for needle in (
        "window.PVDB_help",
        "/data/analysis_tools.json",
        "SCHEMA_URL",
        "fetch(SCHEMA_URL",
        "PVDB_analyze_tool",
        "pvdb_analyze_tool",
        "PVDB_TOOL_ID",
        "pvdb:toolchange",
        "meta[name=\"pvdb-tool\"]",
        "dataset.pvdbTool",
        "'end_to_end'",
        "'taxablast'",
        "'evolution'",
        "'identify'",
        "'orfann'",
        "'sdt'",
        "'phylo'",
        "'consensus'",
        "'primers'",
        "'walrus'",
        "/analyze",
        "/taxablast",
        "/tools/evolution",
        "/identify",
        "/orfann",
        "/tools/sdt",
        "/tools/phylo",
        "/tools/wasm-consensus",
        "/primers",
        "/tools/walrus",
        "maxlength",
        "MAX_LEN = 500",
        "0 / ",
        "localStorage",
        "pvdb_lang",
        "'zh'",
        "Escape",
        "/help/parameter-wiki.html",
        "/help/output-formats.html",
        "/examples/",
        "/task-center/",
        "textContent",
        "createElement",
        "createTextNode",
        "appendChild",
        "addEventListener",
        "PVDB_help",
    ):
        assert needle in js, f"help-assistant.js missing: {needle!r}"

    # Intent keywords EN + ZH documented in the assignment.
    for kw in ("parameters", "outputs", "example", "program", "help", "error",
               "参数", "输出", "示例", "程序", "帮助", "失败"):
        assert kw in js, f"intent keyword missing: {kw!r}"

    # Safe DOM rendering only: no raw HTML sinks or dynamic code execution.
    for forbidden in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval("):
        assert forbidden not in js, f"unsafe API used: {forbidden}"


def test_help_assistant_node_syntax() -> None:
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not available")
    proc = subprocess.run(
        [node, "--check", str(HELP_JS)],
        capture_output=True, text=True, timeout=30,
    )
    assert proc.returncode == 0, proc.stderr or proc.stdout


def test_no_new_backup_files() -> None:
    for path in (IMPL, HELP_JS, THIS_FILE):
        leftovers = sorted(
            list(path.parent.glob(path.name + ".bak*"))
            + list(path.parent.glob(path.name + "*.orig*"))
        )
        assert not leftovers, f"backup files created: {leftovers}"
