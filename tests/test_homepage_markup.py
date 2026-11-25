# -*- coding: utf-8 -*-
"""Homepage markup guard.

The Families & Genera card once shipped with an unclosed ``data-i18n`` quote
(commits 845701a68 / 1a1ffa9d2).  The browser then swallowed the card's own
``</div>`` and the following cards, so the grid showed one giant nested cell.

These checks are intentionally structural, not visual:

* no ``data-i18n`` attribute may contain a literal ``<`` (a swallowed tag);
* the homepage's ``<div>`` open/close counts must match;
* no ``.card`` may be nested inside another ``.card``;
* every card's ``.desc`` must have a closed attribute and visible text;
* the Families & Genera card must point at ``/taxa/`` and have exactly the
  direct children expected by the grid layout.
"""
from __future__ import annotations

import re
from pathlib import Path

from bs4 import BeautifulSoup

ROOT = Path(__file__).resolve().parents[1]
HOME = ROOT / "docs" / "index.html"
DOCS = ROOT / "docs"

UNCLOSED_I18N = re.compile(r'data-i18n="[^"\n]*<')


def test_no_unclosed_i18n_attributes_sitewide() -> None:
    hits = []
    for path in DOCS.rglob("*.html"):
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for match in UNCLOSED_I18N.finditer(text):
            line = text.count("\n", 0, match.start()) + 1
            hits.append("%s:%d %s" % (path.relative_to(ROOT), line,
                                      match.group(0)[:80]))
    assert not hits, hits[:10]


def test_homepage_div_balance() -> None:
    html = HOME.read_text(encoding="utf-8")
    assert len(re.findall(r"<div\b", html)) == len(re.findall(r"</div>", html))


def test_cards_are_not_nested() -> None:
    soup = BeautifulSoup(HOME.read_text(encoding="utf-8"), "html.parser")
    cards = soup.select(".card")
    assert cards
    nested = [card for card in cards if card.find_parent(class_="card")]
    assert not nested, "nested cards: %d" % len(nested)


def test_every_card_desc_is_well_formed() -> None:
    soup = BeautifulSoup(HOME.read_text(encoding="utf-8"), "html.parser")
    for card in soup.select(".card"):
        desc = card.select_one(".desc")
        if desc is None:
            continue
        value = desc.get("data-i18n")
        if value is not None:
            assert "<" not in value, value
        assert desc.get_text(strip=True), card.get_text(" ", strip=True)[:80]


def test_taxa_card_layout() -> None:
    soup = BeautifulSoup(HOME.read_text(encoding="utf-8"), "html.parser")
    hits = [card for card in soup.select(".card")
            if (card.select_one("a.card-hit") or {}).get("href") == "/taxa/"]
    assert len(hits) == 1
    card = hits[0]
    children = [(node.name, tuple(node.get("class") or []))
                for node in card.find_all(recursive=False)]
    assert children == [
        ("a", ("card-hit",)),
        ("div", ("hd",)),
        ("div", ("desc",)),
        ("p", ("sum",)),
        ("div", ("rel",)),
    ]
    desc = card.select_one(".desc")
    assert desc.get("data-i18n", "").endswith("200 个属")
    assert "42" in desc.get_text() and "2,637" in desc.get_text()
    assert "81 families" not in desc.get_text()
