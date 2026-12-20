# -*- coding: utf-8 -*-
"""Regression checks for compact, accessible user-message action buttons."""
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def test_user_message_actions_are_accessible_icons():
    pw = pytest.importorskip("playwright.sync_api")
    site = ROOT / "src/web/site"
    with pw.sync_playwright() as runtime:
        exe = runtime.chromium.executable_path
        if not Path(exe).is_file():
            pytest.skip("Playwright Chromium not installed")
        browser = runtime.chromium.launch(executable_path=exe)
        page = browser.new_page(viewport={"width": 900, "height": 700})
        page.set_content('<main><div id="messages"></div><textarea id="composer"></textarea>'
                         '<div id="toast" hidden></div></main>')
        page.add_style_tag(path=str(site / "agent" / "agent.css"))
        js = (site / "agent" / "agent.js").read_text(encoding="utf8").split(
            "  if (document.readyState")[0]
        page.evaluate("window.PVDB_i18n={t:function(en){return en;}};" + js + """
          Object.defineProperty(navigator, 'clipboard', {
            configurable:true,
            value:{writeText:async function(text){window.__copied=text;}}
          });
          window.__actions={appendMessage:appendMessage};
        })();""")
        page.evaluate("__actions.appendMessage('user','hello',{})")
        buttons = page.locator(".ag-question-actions button")
        assert buttons.count() == 3
        assert [buttons.nth(i).get_attribute("aria-label") for i in range(3)] == [
            "Copy", "Edit", "Ask again"]
        for i in range(3):
            assert buttons.nth(i).inner_text().strip() == ""
            assert buttons.nth(i).locator("svg[aria-hidden=true]").count() == 1
            box = buttons.nth(i).bounding_box()
            assert round(box["width"]) == 32 and round(box["height"]) == 32
        buttons.nth(0).click()
        assert page.evaluate("window.__copied") == "hello"
        assert page.locator("#toast").inner_text() == "Copied"
        page.set_viewport_size({"width": 390, "height": 800})
        box = buttons.nth(0).bounding_box()
        assert round(box["width"]) == 36 and round(box["height"]) == 36
        browser.close()
