# -*- coding: utf-8 -*-
"""Administrative tools require a confirmed admin role, never a view flag."""
from __future__ import annotations

import json
from pathlib import Path

from bs4 import BeautifulSoup

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "src/web/site"
DATA = ROOT / "data" / "site"
INTERNAL_ROUTES = {
    "/dev/",
    "/identify/?tab=tasks",
    "/dev/#health",
    "/api/v1",
    "/numbers.html",
}
SEARCH_ONLY_INTERNAL_ROUTES = {"/api/v1", "/numbers.html"}


def test_admin_cards_require_admin_role() -> None:
    soup = BeautifulSoup((DOCS / "index.html").read_text(encoding="utf-8"), "html.parser")
    found = set()
    for card in soup.select(".card"):
        hit = card.select_one("a.card-hit")
        if hit is None or hit.get("href") not in INTERNAL_ROUTES:
            continue
        href = hit["href"]
        found.add(href)
        assert "admin-only" in (card.get("class") or []), href
    assert found == INTERNAL_ROUTES
    section = soup.select_one("#adminSection")
    assert section is not None and "admin-only" in (section.get("class") or [])


def test_admin_navigation_requires_admin_role() -> None:
    source = (DOCS / "lib" / "site-nav.js").read_text(encoding="utf-8")
    assert "t: 'Admin', i: 'Admin|管理', admin: true, items:" in source
    assert "(grp.admin ? ' admin-grp admin-only' : '')" in source
    assert "'html:not([data-pvdb-admin=\"1\"]) .admin-only{display:none!important}'" in source
    assert "DEV_GROUP" not in source
    assert "dev-only" not in source


def test_role_script_ignores_legacy_view_state() -> None:
    source = (DOCS / "lib" / "mode.js").read_text(encoding="utf-8")
    assert "d.is_admin || d.role === 'admin'" in source
    assert "data-pvdb-admin" in source
    for legacy in ("pvdb_mode", "pvdb_dev_unlocked", "data-pvdb-mode", "location.search"):
        assert legacy not in source, legacy
    assert "isDev" not in source
    assert "set('dev')" not in source


def test_active_ui_uses_admin_terminology() -> None:
    paths = (
        DOCS / "index.html",
        DOCS / "dev" / "index.html",
        ROOT / "src/tools/identify" / "identify_page.html",
        DOCS / "lib" / "site-nav.js",
        DOCS / "lib" / "command-palette.js",
    )
    for path in paths:
        source = path.read_text(encoding="utf-8").lower()
        for legacy in ("developer", "开发者", "dev-only", "data-pvdb-mode"):
            assert legacy not in source, (path, legacy)


def test_internal_tools_are_not_in_public_search_index() -> None:
    builder = (ROOT / "scripts" / "build_global_index.py").read_text(encoding="utf-8")
    for route in SEARCH_ONLY_INTERNAL_ROUTES:
        assert '"%s"' % route not in builder, route

    for name in ("global_search_index.json", "global_search_corpus.json"):
        payload = json.loads((DATA / name).read_text(encoding="utf-8"))
        assert payload["meta"]["total"] == len(payload["records"]), name
        leaked = [record.get("n") for record in payload["records"]
                  if record.get("u") in SEARCH_ONLY_INTERNAL_ROUTES]
        assert not leaked, (name, leaked)
