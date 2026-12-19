# -*- coding: utf-8 -*-
"""Every search/filter box must be protected against credential autofill.

Chrome can restore the saved account email into a plain text/search box even
when ``autocomplete="off"``.  The site therefore either:

* loads ``/lib/site-nav.js`` or ``/lib/autofill-guard.js`` (both install the
  guard and set ``readonly`` on search inputs), or
* ships the search input with an inline ``readonly`` + focus unlock.

This test catches regressions such as ``/virus360/`` and the ``/explore/*``
dimension pages, which used to have unguarded ``#q`` boxes, and pages that
referenced the non-existent ``/site-nav.js`` instead of ``/lib/site-nav.js``.
"""
from __future__ import annotations

import re
from pathlib import Path

from bs4 import BeautifulSoup

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "src/web/site"

SKIP_DIR_PARTS = {
    "node_modules", "vendor", "venv", ".git", "__pycache__",
    "_backup", "backups",
}

SEARCH_HINT = re.compile(
    r"search|query|filter|buscar|检索|搜索|筛选|过滤|(^|[\s_-])q($|[\s_-])",
    re.I,
)
NOT_SEARCH = re.compile(r"email|username|password|login|account|账号|邮箱|密码|用户", re.I)
SKIP_TYPES = {
    "hidden", "file", "checkbox", "radio", "button", "submit", "reset",
    "password", "email", "number", "date", "time", "range", "color",
}


def _iter_pages():
    for path in DOCS.rglob("*.html"):
        rel = path.relative_to(DOCS)
        if any(part in SKIP_DIR_PARTS for part in rel.parts):
            continue
        if any(token in path.name for token in (".bak", ".orig", "_tmp", "~")):
            continue
        yield path


def _search_inputs(soup: BeautifulSoup):
    for el in soup.find_all("input"):
        typ = (el.get("type") or "text").lower()
        if typ in SKIP_TYPES:
            continue
        hay = " ".join(
            str(el.get(attr) or "")
            for attr in ("id", "name", "class", "placeholder", "aria-label", "title")
        ).lower()
        if typ == "search" or (not NOT_SEARCH.search(hay) and SEARCH_HINT.search(hay)):
            yield el


def test_search_inputs_have_guard_or_inline_readonly() -> None:
    missing = []
    for path in _iter_pages():
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        if 'src="/site-nav.js"' in text or 'src="site-nav.js"' in text:
            missing.append("%s uses the non-existent root site-nav.js" % path.relative_to(ROOT))
            continue
        soup = BeautifulSoup(text, "html.parser")
        inputs = list(_search_inputs(soup))
        if not inputs:
            continue
        has_guard = (
            "/lib/site-nav.js" in text
            or "/lib/autofill-guard.js" in text
        )
        if has_guard:
            continue
        for el in inputs:
            if el.has_attr("readonly"):
                continue
            missing.append(
                "%s <%s id=%r placeholder=%r> has no guard and no readonly"
                % (
                    path.relative_to(ROOT),
                    el.name,
                    el.get("id") or "",
                    (el.get("placeholder") or "")[:60],
                )
            )
    assert not missing, "\n".join(missing)
