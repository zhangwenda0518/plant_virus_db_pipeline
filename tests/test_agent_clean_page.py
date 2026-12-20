# -*- coding: utf-8 -*-
"""Regression checks for the Clean page action (clear view without deleting history)."""
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]

DOM = (
    '<div id="messages"><div class="ag-msg ag-msg-user">old</div></div>'
    '<textarea id="composer"></textarea>'
    '<div id="toast" hidden></div><div id="agent-status"></div>'
    '<div id="attachment-queue" hidden></div><button id="btn-send"></button>'
    '<button id="btn-stop" hidden></button><div id="conv-list"></div>'
    '<div id="conv-title"></div><div id="conv-meta"></div>'
    '<button id="btn-rename-conv"></button><button id="btn-delete-conv"></button>'
    '<span id="composer-project-chip"></span><span id="composer-recipe-chip"></span>'
    '<span id="composer-skills-chip"></span><div id="more-menu" hidden></div>'
    '<button id="btn-more"></button>'
)


def _boot(page, site):
    page.set_content(DOM)
    js = (site / "agent" / "agent.js").read_text(encoding="utf8").split("  if (document.readyState")[0]
    page.evaluate("window.PVDB_i18n={t:function(en){return en;}};" + js + ";" + """
      window.__clean={state:state,cleanPage:cleanPage,cleanPageNow:cleanPageNow};
    })();""")


def test_clean_page_clears_view_but_keeps_saved_conversation():
    pw = pytest.importorskip("playwright.sync_api")
    site = ROOT / "src/web/site"
    with pw.sync_playwright() as runtime:
        exe = runtime.chromium.executable_path
        if not Path(exe).is_file():
            pytest.skip("Playwright Chromium not installed")
        browser = runtime.chromium.launch(executable_path=exe)
        page = browser.new_page(viewport={"width": 1200, "height": 800})
        _boot(page, site)
        page.evaluate("""() => {
          const t = window.__clean;
          t.state.projectId='p1';
          t.state.projects=[{id:'p1',title:'Default Project',recipe_key:'general',example_questions:[]}];
          t.state.conversations=[{id:'c1',title:'Old chat',message_count:2,updated_at:0}];
          t.state.conversationId='c1';
          t.state.conversation={id:'c1',title:'Old chat',messages:[{role:'user',content:'hi'}]};
          t.state.attachments=[{filename:'draft.fa',status:'ready',size:12}];
          t.state.busy=false;
          document.getElementById('messages').innerHTML='<div class="ag-msg ag-msg-user">old message</div>';
          document.getElementById('composer').value='draft text';
          t.cleanPage();
        }""")
        result = page.evaluate("""() => {
          const t = window.__clean;
          return {
            cid: t.state.conversationId, conv: t.state.conversation,
            attachments: t.state.attachments.length,
            draft: document.getElementById('composer').value,
            oldMessages: document.querySelectorAll('#messages .ag-msg').length,
            welcome: !!document.getElementById('welcome-card'),
            title: document.getElementById('conv-title').textContent,
            toast: document.getElementById('toast').textContent,
            status: document.getElementById('agent-status').textContent,
            queueHidden: document.getElementById('attachment-queue').hidden,
            savedConversations: t.state.conversations.map(c => c.id)
          };
        }""")
        assert result["cid"] is None and result["conv"] is None
        assert result["attachments"] == 0 and result["draft"] == ""
        assert result["oldMessages"] == 0 and result["welcome"] is True
        assert result["title"] == "New conversation"
        assert "previous conversation stays" in result["toast"]
        assert result["status"] == "" and result["queueHidden"] is True
        # Clean page never deletes the stored conversation; it stays selectable.
        assert result["savedConversations"] == ["c1"]

        # Identity lock blocks any UI reset until the page is reloaded.
        page.evaluate("""() => {
          const t = window.__clean;
          t.state.identityLocked=true; t.state.conversationId='c2'; t.state.conversation={id:'c2'};
          document.getElementById('messages').innerHTML='<div class="ag-msg">keep</div>';
          t.cleanPage();
        }""")
        assert page.evaluate("window.__clean.state.conversationId") == "c2"
        assert page.locator("#messages .ag-msg").count() == 1
        browser.close()


def test_clean_page_aborts_inflight_generation_then_clears():
    pw = pytest.importorskip("playwright.sync_api")
    site = ROOT / "src/web/site"
    with pw.sync_playwright() as runtime:
        exe = runtime.chromium.executable_path
        if not Path(exe).is_file():
            pytest.skip("Playwright Chromium not installed")
        browser = runtime.chromium.launch(executable_path=exe)
        page = browser.new_page(viewport={"width": 1200, "height": 800})
        _boot(page, site)
        page.evaluate("""() => {
          const t = window.__clean;
          t.state.projectId='p1';
          t.state.projects=[{id:'p1',title:'P',recipe_key:'general',example_questions:[]}];
          t.state.conversationId='c3'; t.state.conversation={id:'c3',title:'Running'};
          t.state.busy=true;
          window.__aborted=false;
          t.state.abort={abort:function(){window.__aborted=true;setTimeout(function(){t.state.busy=false;},40);}};
          t.cleanPage();
        }""")
        page.wait_for_function("() => window.__clean.state.conversationId === null")
        assert page.evaluate("window.__aborted") is True
        assert page.locator("#welcome-card").count() == 1
        browser.close()


def test_clean_page_button_markup_is_accessible_in_production_and_source():
    for rel in ("src/web/site/agent/index.html",):
        html = (ROOT / rel).read_text(encoding="utf8")
        assert 'id="btn-clean-page"' in html
        assert 'data-i18n-aria="Clean page|清空页面"' in html
        assert 'data-i18n="Clean|清空"' in html
