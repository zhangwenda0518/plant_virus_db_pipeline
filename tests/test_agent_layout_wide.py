# -*- coding: utf-8 -*-
"""Agent reading column / welcome card widened, with cache-busted stylesheet link."""
from __future__ import annotations

import hashlib
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
AGENT = ROOT / "src/web/site/agent"


def _css() -> str:
    return (AGENT / "agent.css").read_text(encoding="utf-8")


def test_reading_column_and_composer_share_wider_1280_track():
    css = _css()
    assert css.count("calc((100% - 1280px) / 2)") == 2  # .ag-messages + .ag-composer-wrap
    assert "calc((100% - 960px) / 2)" not in css


def test_welcome_card_and_bubbles_widened():
    css = _css()
    assert "width: min(1120px, 100%);" in css
    assert "width: min(780px, 100%);" not in css
    assert "max-width: min(94%, 1120px);" in css
    assert "max-width: min(94%, 900px)" not in css
    assert "max-width:min(78%, 820px)" in css


def test_index_references_current_agent_css_hash():
    digest = hashlib.sha256((AGENT / "agent.css").read_bytes()).hexdigest()[:12]
    html = (AGENT / "index.html").read_text(encoding="utf-8")
    assert re.findall(r"agent\.css\?v=([0-9a-f]+)", html) == [digest]
