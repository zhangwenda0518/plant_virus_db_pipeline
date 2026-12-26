# -*- coding: utf-8 -*-
"""Browser checks for the 2026-12-26 Agent workspace layout refresh.

Covers the slim welcome card, clickable capability cards, quick-start palette,
single-row composer controls, the run-trace rail (tool cards, compression,
pending approvals, tokens, citations, verification), topbar runtime HUD and
sidebar conversation summaries.
"""
from __future__ import annotations

from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SITE = ROOT / "src/web/site"
AGENT = SITE / "agent"

DOM = """
<div id="messages"></div>
<textarea id="composer"></textarea>
<button id="btn-send"></button>
<button id="btn-stop" hidden></button>
<button id="btn-stop-top" hidden></button>
<div id="toast" hidden></div>
<div id="agent-status"></div>
<div id="attachment-queue" hidden></div>
<div id="conv-list"></div>
<div id="project-list"></div>
<div id="conv-title"></div>
<div id="conv-meta"></div>
<button id="btn-rename-conv"></button>
<button id="btn-delete-conv"></button>
<button id="btn-more"></button>
<div id="more-menu" hidden></div>
<button id="btn-composer-more" aria-expanded="false"></button>
<div id="composer-more-menu" hidden>
  <button id="composer-skills-chip"></button>
  <button id="composer-recipe-chip"></button>
  <button id="pvdp-guide"></button>
  <button id="ag-results"></button>
  <button id="ag-monitor"></button>
  <button id="ag-research" aria-pressed="false"></button>
  <button id="ag-memory"></button>
  <button id="ag-datahub"></button>
</div>
<button id="composer-project-chip"></button>
<span id="ag-rt-turns"></span><span id="ag-rt-steps"></span><span id="ag-rt-tokens"></span>
<aside id="inspector" hidden>
  <b id="inspector-title"></b>
  <button role="tab" data-inspector-tab="trace" id="tab-trace" aria-selected="true"></button>
  <button role="tab" data-inspector-tab="workflows" id="tab-workflows" aria-selected="false"></button>
  <button role="tab" data-inspector-tab="skills" id="tab-skills" aria-selected="false"></button>
  <section id="trace-panel"></section>
  <section id="workflow-panel" hidden></section>
  <section id="project-panel" hidden></section>
  <section id="skill-panel" hidden></section>
</aside>
<div class="ag-app-shell"></div>
<div id="account-box"><span id="account-label"></span><span id="retention-note"></span><a id="account-link"></a></div>
<span id="skills-note"></span>
"""


def _boot(page):
    page.set_content(DOM)
    page.add_style_tag(path=str(AGENT / "agent.css"))
    js = (AGENT / "agent.js").read_text(encoding="utf8").split(
        "  if (document.readyState")[0]
    page.evaluate(
        "window.PVDB_i18n={t:function(en){return en;}};" + js + ";\n"
        "window.__ui={state:state,showWelcome:showWelcome,renderTracePanel:renderTracePanel,"
        "updateRuntimeHud:updateRuntimeHud,renderConversations:renderConversations,"
        "renderAccount:renderAccount,openInspector:openInspector,closeInspector:closeInspector,"
        "setBusy:setBusy,updateComposerChips:updateComposerChips,"
        "toggleComposerMoreMenu:toggleComposerMoreMenu};\n})();"
    )


def _run_browser(fn):
    pw = pytest.importorskip("playwright.sync_api")
    with pw.sync_playwright() as runtime:
        exe = runtime.chromium.executable_path
        if not Path(exe).is_file():
            pytest.skip("Playwright Chromium not installed")
        browser = runtime.chromium.launch(executable_path=exe)
        page = browser.new_page(viewport={"width": 1400, "height": 900})
        try:
            _boot(page)
            fn(page)
        finally:
            browser.close()


def test_welcome_is_slim_with_clickable_capabilities_and_quick_start_palette():
    def run(page):
        out = page.evaluate("""() => {
          const ui = window.__ui;
          ui.state.projects = [{id:'p1', title:'Demo', recipe_key:'general',
            example_questions:['Example prompt from project']}];
          ui.state.projectId = 'p1';
          ui.showWelcome();
          const capButtons = document.querySelectorAll('button.ag-cap');
          const quick = document.querySelectorAll('.ag-task-card');
          quick[0].click();
          const quickFill = document.querySelector('#composer').value;
          capButtons[0].click();
          const capFill = document.querySelector('#composer').value;
          document.querySelector('#btn-all-tasks').click();
          const modal = document.getElementById('agent-task-modal');
          const allCards = modal ? modal.querySelectorAll('.ag-task-card').length : 0;
          const shown = modal && !modal.hidden;
          return {caps: capButtons.length, quick: quick.length, quickFill, capFill,
                  allCards, shown, hasLegacyExtras: !!document.querySelector('.ag-welcome-context,.ag-examples,.ag-welcome-foot')};
        }""")
        assert out["caps"] == 4 and out["quick"] == 4
        assert out["quickFill"] == "Tell me about TYLCV and its hosts"
        assert out["capFill"] == "Example prompt from project"
        assert out["allCards"] == 12 and out["shown"] is True
        assert out["hasLegacyExtras"] is False

    _run_browser(run)


def test_trace_rail_renders_turns_tools_compaction_citations_verification_and_hud():
    def run(page):
        out = page.evaluate("""() => {
          const ui = window.__ui;
          ui.state.conversation = {
            id: 'c1', title: 'TYLCV hosts', project_id: 'p1', project_title: 'Demo',
            messages: [
              {role:'user', content:'Tell me about TYLCV and its hosts'},
              {role:'assistant', content:'TYLCV overview', meta: {
                steps: [
                  {step:1, tool:'resolve_virus_name', is_error:false, result_preview:'{}'},
                  {step:2, tool:'dataset_query', is_error:false, result_preview:'{"data":{"meta":{"total":20,"returned":20}}}'},
                  {step:2, tool:'get_record', is_error:true, error_code:'not_found', result_preview:'{"error":{"code":"not_found"}}'}
                ],
                tool_calls: 3,
                token_usage: {prompt_tokens: 4210, completion_tokens: 650, total_tokens: 4860},
                context: {compressed: true, method: 'llm', before_chars: 42000, after_chars: 18000,
                          removed_messages: 6, kept_messages: 4},
                citations: [
                  {n:1, kind:'paper', title:'Geminivirus host range review', doi:'10.1000/xyz', year:2024,
                   snippet:'Reviews host ranges of begomoviruses.'},
                  {n:2, kind:'library', title:'PVDP taxonomy notes', pmid:'123456', snippet:'Curated notes.'}
                ],
                verification: {status:'warning', warnings:['Count wording checked'], problems:[]},
                mode: 'fast'
              }}
            ]
          };
          ui.state.conversationId = 'c1';
          ui.state.busy = false;
          ui.state.liveTools = [];
          ui.state.traceEvents = [];
          ui.state.tracePendingCalls = null;
          ui.state.maxSteps = 10;
          ui.state.activeCitations = [];
          ui.openInspector('trace', false);
          ui.renderTracePanel();
          const stats = Array.from(document.querySelectorAll('.ag-trace-stat b')).map(n => n.textContent);
          const cards = Array.from(document.querySelectorAll('#trace-panel .ag-tool-card'));
          const statuses = cards.map(c => c.className);
          const eventText = document.getElementById('trace-panel').textContent;
          const hud = ['ag-rt-turns','ag-rt-steps','ag-rt-tokens'].map(id => document.getElementById(id).textContent);
          document.querySelector('.ag-trace-cite-jump').click();
          const citeText = document.getElementById('trace-citations').textContent;
          return {stats, statusCount: cards.length, statuses, eventText, hud, citeText,
                  traceVisible: !document.getElementById('trace-panel').hidden,
                  activeTab: document.getElementById('tab-trace').getAttribute('aria-selected')};
        }""")
        assert out["stats"] == ["1", "3", "2", "4860"]
        assert out["statusCount"] == 3
        assert sum(" ok" in c for c in out["statuses"]) == 2
        assert sum(" err" in c for c in out["statuses"]) == 1
        text = out["eventText"]
        assert "Compacted" in text and "42000 → 18000" in text and "removed 6 messages" in text
        assert "Citations" in text and "2 sources" in text and "Verification" in text
        assert out["hud"] == ["Turns 1", "Steps 2", "Tokens 4860"]
        assert "Geminivirus host range review" in out["citeText"] and "Abstract excerpt" in out["citeText"]
        assert out["traceVisible"] and out["activeTab"] == "true"
        # pending approval + running state surfaces in the trace and topbar stop button
        live = page.evaluate("""() => {
          const ui = window.__ui;
          ui.state.liveTools = [{step:3, tool:'dataset_query', status:'running', body:'…'}];
          ui.state.tracePendingCalls = {calls:[{tool:'dataset_query'}]};
          ui.setBusy(true);
          ui.renderTracePanel();
          const txt = document.getElementById('trace-panel').textContent;
          const stopVisible = !document.getElementById('btn-stop-top').hidden;
          ui.setBusy(false);
          return {txt, stopVisible, stopHiddenAfter: document.getElementById('btn-stop-top').hidden};
        }""")
        assert "Running" in live["txt"] and "Awaiting confirmation" in live["txt"] and "dataset_query" in live["txt"]
        assert live["stopVisible"] is True and live["stopHiddenAfter"] is True

    _run_browser(run)


def test_inspector_tabs_sidebar_summary_and_composer_more_menu():
    def run(page):
        out = page.evaluate("""() => {
          const ui = window.__ui;
          ui.state.meta = {authenticated:false, login_url:'/login', history_retention_days:30};
          ui.renderAccount();
          ui.state.conversations = [{id:'c1', title:'TYLCV hosts', message_count:2,
            tool_call_count:3, updated_at:1766700000, last_message:'Tomato yellow leaf curl virus'}];
          ui.state.conversationId = 'c1';
          ui.state.projects = [{id:'p1', title:'Demo', recipe_key:'primer_design'}];
          ui.state.projectId = 'p1';
          ui.state.skills = [{name:'tylcv', source:'builtin'}];
          ui.state.selectedSkills = [];
          ui.renderConversations();
          ui.updateComposerChips();
          const sub = document.querySelector('#conv-list .ag-item-sub').textContent;
          const pchip = document.getElementById('composer-project-chip').textContent;
          const recipeChip = document.getElementById('composer-recipe-chip').textContent;
          const retention = document.getElementById('retention-note').textContent;
          ui.openInspector('context', false);
          const ctxAlias = !document.getElementById('trace-panel').hidden &&
            document.getElementById('tab-trace').getAttribute('aria-selected') === 'true';
          ui.openInspector('citations', false);
          const citeAlias = !document.getElementById('trace-panel').hidden;
          ui.openInspector('workflows', false);
          const wfVisible = !document.getElementById('workflow-panel').hidden && document.getElementById('trace-panel').hidden;
          ui.closeInspector();
          const closed = document.getElementById('inspector').hidden;
          const menu = document.getElementById('composer-more-menu');
          const before = menu.hidden;
          ui.toggleComposerMoreMenu();
          const after = menu.hidden;
          return {sub, pchip, recipeChip, retention, ctxAlias, citeAlias, wfVisible, closed, before, after};
        }""")
        assert "2 messages" in out["sub"] and "3 tool calls" in out["sub"]
        assert out["pchip"] == "Project · Demo · primer_design"
        assert out["recipeChip"] == "Recipe · primer_design"
        assert "PVDP server" in out["retention"] and "30 days" in out["retention"]
        assert out["ctxAlias"] and out["citeAlias"] and out["wfVisible"] and out["closed"]
        assert out["before"] is True and out["after"] is False

    _run_browser(run)
