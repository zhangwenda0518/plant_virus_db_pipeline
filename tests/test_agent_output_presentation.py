# -*- coding: utf-8 -*-
"""Regression tests for the Agent answer presentation layer.

Covers the 2026-12-20 review of output beautification / readability:

* source/tool records show the tool step and counts instead of repeating the
  provider name;
* profile cards use readable section labels and a stable two-column metric
  layout;
* raw/object tool responses are collapsed previews, tool errors carry a
  distinct error card, and save-artifact actions are right-aligned action rows;
* exported HTML keeps safe links (and drops javascript: links);
* tool activity cards summarise JSON previews instead of dumping raw JSON.
"""
from __future__ import annotations

from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SITE = ROOT / "src" / "web" / "site"
AGENT = SITE / "agent"


def _boot(page):
    pw = pytest.importorskip("playwright.sync_api")
    page.set_content(
        '<div id="messages"></div><div id="toast" hidden></div>'
        '<textarea id="composer"></textarea><button id="btn-send"></button>'
        '<button id="btn-stop" hidden></button><div id="agent-status"></div>'
    )
    page.add_style_tag(path=str(AGENT / "agent.css"))
    page.add_script_tag(path=str(SITE / "lib" / "markdown-it" / "markdown-it.umd.min.js"))
    js = (AGENT / "agent.js").read_text(encoding="utf8").split(
        "  if (document.readyState"
    )[0]
    page.evaluate(
        "window.PVDB_i18n={t:function(en,zh){return en;}};" + js + ";\n"
        "window.__pres={state:state,renderAssistantBody:renderAssistantBody,"
        "showEvidence:showEvidence,renderPresentation:renderPresentation,"
        "staticMarkup:staticMarkup,htmlDocument:htmlDocument,"
        "summarizeToolBody:summarizeToolBody,workView:workView};\n})();"
    )


def test_presentation_cards_evidence_and_export():
    pw = pytest.importorskip("playwright.sync_api")
    with pw.sync_playwright() as runtime:
        exe = runtime.chromium.executable_path
        if not Path(exe).is_file():
            pytest.skip("Playwright Chromium not installed")
        browser = runtime.chromium.launch(executable_path=exe)
        page = browser.new_page(viewport={"width": 1400, "height": 900})
        _boot(page)

        ev = page.evaluate("""() => {
          const box = document.createElement('div');
          __pres.showEvidence(box, [
            {step:1, tool:'resolve_virus_name', source:'PVDP API v1', snapshot:'2026-12-07',
             returned_rows:20, payload_valid:true},
            {step:3, tool:'dataset_query', source:'PVDP API v1', snapshot:'2026-12-07',
             returned_rows:5, truncated:true}
          ]);
          return {text: box.querySelector('.ag-sources').textContent,
                  count: box.querySelectorAll('.ag-sources li').length};
        }""")
        assert ev["count"] == 2
        assert "#1 resolve_virus_name" in ev["text"] and "#3 dataset_query" in ev["text"]
        assert "20 rows" in ev["text"] and "5 rows" in ev["text"]
        assert "Partial results" in ev["text"]

        rendered = page.evaluate("""() => {
          __pres.state.projectId = 'p1';
          __pres.state.conversationId = 'c1';
          const box = document.createElement('div');
          box.className = 'ag-msg ag-msg-assistant';
          __pres.renderAssistantBody(box, '## Title\\n\\nHello `code`', {
            presentation: [
              {type:'profile', name:'tomato yellow leaf curl virus',
               sections:{hosts:138, vectors:6}, snapshot:'2026-12-07'},
              {type:'object', tool:'api_catalog', keys:['base_url','modules'],
               preview:'{"name":"PVDP"}'},
              {type:'error', code:'invalid_arguments', message:'bad dataset id'},
              {type:'table', dataset:'hosts.range', total:1,
               columns:['Species','Num_Hosts'],
               rows:[{Species:'Begomovirus coheni', Num_Hosts:138}],
               snapshot:'2026-12-07'}
            ],
            evidence: [{step:1, tool:'resolve_virus_name', source:'PVDP API v1',
                        snapshot:'2026-12-07', returned_rows:20}],
            steps: [{tool:'resolve_virus_name', is_error:false,
                     result_preview:'{"tool":"resolve_virus_name","data":{"meta":{"total":71,"returned":20}}}'}]
          });
          document.body.appendChild(box);
          const preview = box.querySelector('.ag-preview');
          return {
            profileText: box.querySelector('.ag-profile-metrics').textContent,
            hasSaveRow: !!box.querySelector(':scope > .ag-output-actions .ag-btn'),
            objectOpen: preview ? preview.open : null,
            hasRawCard: !!box.querySelector('.ag-raw-card'),
            hasErrorCard: !!box.querySelector('.ag-error-card'),
            thScope: box.querySelector('th') ? box.querySelector('th').getAttribute('scope') : null,
            stepsText: box.querySelector('.ag-steps .ag-tool-card .body').textContent,
            tableHead: Array.from(box.querySelectorAll('.ag-card-head')).map(n => n.textContent).join(' | ')
          };
        }""")
        assert "Hosts" in rendered["profileText"] and "Vectors" in rendered["profileText"]
        assert rendered["hasSaveRow"] is True
        assert rendered["hasRawCard"] is True and rendered["objectOpen"] is False
        assert rendered["hasErrorCard"] is True
        assert rendered["thScope"] == "col"
        assert "Records:" in rendered["stepsText"] or "71" in rendered["stepsText"]
        assert "Table" in rendered["tableHead"]

        exported = page.evaluate("""() => {
          const markup = __pres.staticMarkup(
            '<p><a href="https://example.org/x">ok</a> <a href="javascript:alert(1)">bad</a></p>'
          );
          const doc = __pres.htmlDocument(markup);
          return {html: markup.innerHTML, doc: doc};
        }""")
        assert 'href="https://example.org/x"' in exported["html"]
        assert "javascript:" not in exported["html"]
        assert "blockquote" in exported["doc"] and "table{border-collapse" in exported["doc"]

        summaries = page.evaluate("""() => ({
          err: __pres.summarizeToolBody('{"error":{"code":"invalid_arguments","message":"bad"}}'),
          total: __pres.summarizeToolBody('{"data":{"meta":{"total":71,"returned":20}}}'),
          profile: __pres.summarizeToolBody('{"data":{"canonical":"tomato yellow leaf curl virus"}}')
        })""")
        assert "invalid_arguments" in summaries["err"] and "bad" in summaries["err"]
        assert "71" in summaries["total"] and "20" in summaries["total"]
        assert "tomato yellow leaf curl virus" in summaries["profile"]
        browser.close()


def test_markdown_table_has_copy_control_outside_scroll_wrapper():
    pw = pytest.importorskip("playwright.sync_api")
    with pw.sync_playwright() as runtime:
        exe = runtime.chromium.executable_path
        if not Path(exe).is_file():
            pytest.skip("Playwright Chromium not installed")
        browser = runtime.chromium.launch(executable_path=exe)
        page = browser.new_page(viewport={"width": 1200, "height": 800})
        _boot(page)
        out = page.evaluate("""() => {
          const box = document.createElement('div');
          box.className = 'ag-msg ag-msg-assistant';
          __pres.renderAssistantBody(box, '| A | B |\\n|---|---|\\n| 1 | 2 |\\n', {presentation:[]});
          document.body.appendChild(box);
          const wrap = box.querySelector('.ag-scroll');
          const copy = box.querySelector('.ag-copy');
          return {hasTable: !!box.querySelector('table'), hasWrap: !!wrap,
                  hasCopy: !!copy,
                  copyBeforeWrap: !!(copy && wrap && (copy.compareDocumentPosition(wrap) & Node.DOCUMENT_POSITION_FOLLOWING)),
                  copyOutsideWrap: !!(copy && wrap && !wrap.contains(copy))};
        }""")
        assert out == {"hasTable": True, "hasWrap": True, "hasCopy": True,
                       "copyBeforeWrap": True, "copyOutsideWrap": True}
        browser.close()


def test_verification_panel_and_truncation_notice():
    pw = pytest.importorskip("playwright.sync_api")
    with pw.sync_playwright() as runtime:
        exe = runtime.chromium.executable_path
        if not Path(exe).is_file():
            pytest.skip("Playwright Chromium not installed")
        browser = runtime.chromium.launch(executable_path=exe)
        page = browser.new_page(viewport={"width": 1200, "height": 800})
        _boot(page)
        out = page.evaluate("""() => {
          const box = document.createElement('div');
          box.className = 'ag-msg ag-msg-assistant';
          __pres.renderAssistantBody(box, 'Draft answer', {
            presentation: [], evidence: [],
            truncated: true,
            verification: {status:'warning', needs_revision:false, revised:false,
              problems:[], warnings:['count claim 999 was not found'],
              checks:{identifiers:{missing:['10.1/x']}}}
          });
          document.body.appendChild(box);
          return {text: box.textContent,
                  verification: box.querySelector('.ag-evidence') ? box.querySelector('.ag-evidence').textContent : '',
                  warning: box.querySelector('.ag-warning') ? box.querySelector('.ag-warning').textContent : ''};
        }""")
        assert "truncated" in out["warning"].lower()
        assert "Verification" in out["verification"]
        assert "count claim 999" in out["verification"]
        assert "10.1/x" in out["verification"]
        browser.close()
