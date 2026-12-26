# -*- coding: utf-8 -*-
"""Regression coverage for the TSWV structure answer/link/presentation fixes."""
from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SITE = ROOT / "src" / "web" / "site"
AGENT = SITE / "agent"
API = ROOT / "src" / "web" / "api_gateway"
if str(API) not in sys.path:
    sys.path.insert(0, str(API))

import virus360  # noqa: E402
from agent_runtime import pvdb_tools  # noqa: E402
from agent_runtime.tool_presentation import _build_display  # noqa: E402


def _virus_names():
    spec = importlib.util.spec_from_file_location("pvdb_virus_names", str(ROOT / "virus_names.py"))
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(mod)
    return getattr(mod, "names", None)


def test_tswv_canonical_uses_primary_common_name_not_short_alias():
    virus360._Idx.loaded = False
    virus360._Idx.ensure(ROOT)
    resolver = _virus_names()
    ident = virus360._resolve("TSWV", resolver)
    assert ident["canonical"] == "tomato spotted wilt virus"
    assert ident["ictv_species"] == "orthotospovirus tomatomaculae"
    prof = virus360.build_profile("TSWV", str(ROOT), resolver, "")
    assert prof["ok"] is True
    assert prof["canonical"] == "tomato spotted wilt virus"
    assert prof["ictv_species"] == "orthotospovirus tomatomaculae"


class _FakeApi:
    def __init__(self):
        self.calls = []

    def get_json(self, path, params=None):
        self.calls.append((path, params))
        if path.startswith("virus360/"):
            return {
                "query": "TSWV",
                "canonical": "tomato spotted wilt virus",
                "ictv_species": "orthotospovirus tomatomaculae",
                "sections": {"structures": {"records": 86}},
            }
        if path == "structures/uniprot.proteins":
            return {
                "meta": {"total": 3, "returned": 3},
                "data": [
                    {"accession": "P36291", "entry": "GP_TSWV1", "organism": "TSWV",
                     "length": 1135, "sources": "PDB;AFDB", "pdb_ids": "6Y9L;6Y9M"},
                    {"accession": "A0A7G8JUQ8", "entry": "U1", "organism": "TSWV",
                     "length": 300, "sources": ["PDB"], "pdb_ids": '["8KI7"]'},
                    {"accession": "Q00001", "entry": "U2", "organism": "TSWV",
                     "length": 200, "sources": "AFDB", "pdb_ids": ""},
                ],
            }
        if path == "structures/uniprot.coverage":
            return {"data": [
                {"organism": "Orthotospovirus tomatomaculae", "n_proteins": 82,
                 "n_pdb": 0, "n_esm": 41, "n_homology": 25,
                 "n_own_structure": 66, "n_none": 16},
            ]}
        if path == "structures/rvpsd.species":
            return {"meta": {"total": 2}, "data": [
                {"name": "Tomato spotted wilt virus", "n_proteins": 16},
                {"name": "Tomato spotted wilt virus (TSWV)", "n_proteins": 21},
            ]}
        if path == "structures/uniprot/summary/TSWV":
            return {"data": {"query": "TSWV",
                             "counts": {"pdb": 2, "afdb": 1, "rvpsd": 3, "total": 6},
                             "pdb_ids": ["6Y9L", "6Y9M"], "species": []}}
        raise AssertionError("unexpected API call %s" % path)


def test_get_structures_returns_one_call_summary_and_compact_card():
    api = _FakeApi()
    data = pvdb_tools._get_structures(api, {"name": "TSWV"})
    summary = data["summary"]
    assert summary["profile_structure_records"] == 86
    assert summary["uniprot"]["protein_rows"] == 3
    assert summary["uniprot"]["pdb_protein_rows"] == 2
    assert summary["uniprot"]["pdb_ids"] == ["6Y9L", "6Y9M", "8KI7"]
    assert summary["uniprot"]["source_counts"]["PDB"] == 2
    assert summary["coverage"][0]["n_own_structure"] == 66
    assert summary["rvpsd"]["protein_models"] == 37
    assert summary["structure_index"]["counts"]["total"] == 6
    assert summary["structure_index"]["counts"]["pdb"] == 2
    # One profile call + four structure queries, no dataset_query chaining.
    assert [c[0] for c in api.calls] == [
        "virus360/TSWV", "structures/uniprot.proteins",
        "structures/uniprot.coverage", "structures/rvpsd.species",
        "structures/uniprot/summary/TSWV",
    ]

    card = _build_display(
        "get_structures",
        json.dumps({"data": {**data, "identity": {
            "common_name": "tomato spotted wilt virus",
            "species": "Orthotospovirus tomatomaculae",
        }}}, ensure_ascii=False),
    )
    assert card["type"] == "structure_summary"
    assert card["name"] == "tomato spotted wilt virus"
    assert card["identity"]["species"] == "Orthotospovirus tomatomaculae"
    assert card["summary"]["uniprot"]["pdb_ids"] == ["6Y9L", "6Y9M", "8KI7"]


def _boot_agent(page):
    page.set_content(
        '<div id="messages"></div><div id="toast" hidden></div>'
        '<textarea id="composer"></textarea><button id="btn-send"></button>'
        '<button id="btn-stop" hidden></button><div id="agent-status"></div>'
    )
    page.add_style_tag(path=str(AGENT / "agent.css"))
    page.add_script_tag(path=str(SITE / "lib" / "markdown-it" / "markdown-it.umd.min.js"))
    js = (AGENT / "agent.js").read_text(encoding="utf-8").split(
        "  if (document.readyState"
    )[0]
    page.evaluate(
        "window.PVDB_i18n={t:function(en,zh){return en;}};" + js + ";\n"
        "window.__pres={answerRefHref:answerRefHref,"
        "linkifyAnswerReferences:linkifyAnswerReferences,"
        "presentationForAnswer:presentationForAnswer,"
        "renderPresentation:renderPresentation};\n})();"
    )


def test_answer_links_target_structures_reference_sequences_and_dataset_anchor():
    pw = pytest.importorskip("playwright.sync_api")
    with pw.sync_playwright() as runtime:
        exe = runtime.chromium.executable_path
        if not Path(exe).is_file():
            pytest.skip("Playwright Chromium not installed")
        browser = runtime.chromium.launch(executable_path=exe)
        page = browser.new_page(viewport={"width": 1280, "height": 800})
        try:
            _boot_agent(page)
            links = page.evaluate("""() => ({
              uniprot: __pres.answerRefHref('P36291'),
              uniprot2: __pres.answerRefHref('A0A7G8JUQ8'),
              uniprot3: __pres.answerRefHref('F4ZD19'),
              pdb: __pres.answerRefHref('6Y9L'),
              refseq: __pres.answerRefHref('NP_049345.1'),
              genbank: __pres.answerRefHref('NC_002050.1'),
              coverage: __pres.answerRefHref('structures.uniprot.coverage'),
              uniprot_ds: __pres.answerRefHref('structures.uniprot.proteins'),
              dataset: __pres.answerRefHref('hosts.range'),
              dataset2: __pres.answerRefHref('genes.sequence'),
              virus_id: __pres.answerRefHref('PVDB-V04296'),
              tool: __pres.answerRefHref('get_structures'),
              unknown: __pres.answerRefHref('not-a-token')
            })""")
            assert links == {
                "uniprot": "https://www.uniprot.org/uniprotkb/P36291/entry",
                "uniprot2": "https://www.uniprot.org/uniprotkb/A0A7G8JUQ8/entry",
                "uniprot3": "https://www.uniprot.org/uniprotkb/F4ZD19/entry",
                "pdb": "https://www.rcsb.org/structure/6Y9L",
                "refseq": "/reference/protein/reference?scope=all&q=NP_049345.1",
                "genbank": "/full/sequences.html?q=NC_002050.1",
                "coverage": "/statistics/#structure-coverage",
                "uniprot_ds": "/structures3d/#search",
                "dataset": "/help/api.html#dataset-hosts.range",
                "dataset2": "/help/api.html#dataset-genes.sequence",
                "virus_id": "/api/v1/viruses/registry/PVDB-V04296",
                "tool": "/help/mcp.html#tools",
                "unknown": "",
            }
            tokens = page.evaluate("""() => {
              const root = document.createElement('div');
              root.innerHTML = '<p>UniProt P36291 / F4ZD19 / A0A7G8JUQ8, PDB 6Y9L, GenBank NC_002050.1, dataset hosts.range, year 2026.</p>';
              const found = __pres.linkifyAnswerReferences(root, root.textContent);
              return {found,
                links: Array.from(root.querySelectorAll('a')).map(a => [a.textContent, a.getAttribute('href')])};
            }""")
            assert "P36291" in tokens["found"] and "F4ZD19" in tokens["found"]
            assert "A0A7G8JUQ8" in tokens["found"] and "6Y9L" in tokens["found"]
            assert "NC_002050.1" in tokens["found"] and "hosts.range" in tokens["found"]
            assert "2026" not in tokens["found"]
            target_map = dict(tokens["links"])
            assert target_map["6Y9L"] == "https://www.rcsb.org/structure/6Y9L"
            assert target_map["F4ZD19"] == "https://www.uniprot.org/uniprotkb/F4ZD19/entry"
            assert target_map["A0A7G8JUQ8"] == "https://www.uniprot.org/uniprotkb/A0A7G8JUQ8/entry"
            assert target_map["NC_002050.1"] == "/full/sequences.html?q=NC_002050.1"
            assert target_map["hosts.range"] == "/help/api.html#dataset-hosts.range"
        finally:
            browser.close()


def test_structure_summary_presentation_hides_raw_probe_tables_and_renders_cleanly():
    pw = pytest.importorskip("playwright.sync_api")
    with pw.sync_playwright() as runtime:
        exe = runtime.chromium.executable_path
        if not Path(exe).is_file():
            pytest.skip("Playwright Chromium not installed")
        browser = runtime.chromium.launch(executable_path=exe)
        page = browser.new_page(viewport={"width": 1280, "height": 800})
        try:
            _boot_agent(page)
            out = page.evaluate("""() => {
              const items = [
                {type:'profile', name:'tomato spotted wilt virus',
                 sections:{}, step:2, tool:'virus_profile'},
                {type:'structure_summary', name:'tomato spotted wilt virus', step:4,
                 tool:'get_structures', summary:{
                   profile_structure_records: 86,
                   uniprot:{protein_rows:484, pdb_protein_rows:6,
                            pdb_ids:['5IP1','6Y9L','8KI7'],
                            pdb_examples:[{accession:'P36291', entry:'GP_TSWV1',
                                           pdb_ids:['6Y9L','6Y9M']}]},
                   coverage:[{organism:'Orthotospovirus tomatomaculae', n_proteins:82,
                              n_own_structure:66, n_esm:41, n_homology:25, n_none:16}],
                   rvpsd:{protein_models:43, species_rows:5},
                   caveats:['Experimental PDB entries may be registered under strain names.']
                 }},
                {type:'table', dataset:'hosts.range', tool:'dataset_query', total:0,
                 step:5, columns:[], rows:[]},
                {type:'table', dataset:'hosts.range', tool:'dataset_query', total:12,
                 step:6, columns:['Virus'], rows:[{Virus:'TSWV'}]},
                {type:'table', dataset:'hosts.range', tool:'dataset_query', total:12,
                 step:9, columns:['Virus'], rows:[{Virus:'TSWV'}]},
                {type:'object', tool:'api_catalog', keys:['modules'], step:1},
                {type:'review', step:3}
              ];
              const shown = __pres.presentationForAnswer(items, {question:'TSWV的蛋白结构'});
              const box = document.createElement('div');
              __pres.renderPresentation(box, shown);
              return {types:shown.map(x => x.type), text:box.textContent,
                      cards:box.querySelectorAll('.ag-card').length};
            }""")
            assert out["types"] == ["structure_summary"]
            assert out["cards"] == 1
            text = out["text"]
            assert "tomato spotted wilt virus" in text
            assert "6Y9L" in text and "P36291" in text and "RVPSD" in text
            assert "No section counts returned" not in text
            assert "kromnek" not in text.lower()

            # Explicit raw request still offers the source table alongside summary.
            raw_types = page.evaluate("""() => __pres.presentationForAnswer([
              {type:'structure_summary', name:'x', summary:{}},
              {type:'table', dataset:'hosts.range', total:12, columns:[], rows:[]},
              {type:'table', dataset:'hosts.range', total:12, columns:[], rows:[]}
            ], {question:'show me the table of hosts rows'}).map(x => x.type)""")
            assert raw_types == ["structure_summary", "table"]
        finally:
            browser.close()


def test_help_api_dataset_hash_anchors_open_details_and_highlight_row():
    pw = pytest.importorskip("playwright.sync_api")
    with pw.sync_playwright() as runtime:
        exe = runtime.chromium.executable_path
        if not Path(exe).is_file():
            pytest.skip("Playwright Chromium not installed")
        browser = runtime.chromium.launch(executable_path=exe)
        page = browser.new_page(viewport={"width": 1280, "height": 800})
        try:
            html = (SITE / "help" / "api.html").read_text(encoding="utf-8")
            catalog = {
                "modules": {"hosts": {"label": "Hosts", "datasets": [
                    {"endpoint": "/api/v1/hosts/range", "description": "Host range"},
                    {"endpoint": "/api/v1/hosts/taxonomy", "description": "Host taxonomy"},
                ]}},
                "custom_endpoints": [
                    {"method": "GET", "endpoint": "/api/v1/compounds/list",
                     "description": "Compounds"},
                ],
            }
            page.route("http://pvdb.test/help/api.html",
                       lambda route: route.fulfill(status=200, content_type="text/html",
                                                   body=html))
            page.route("http://pvdb.test/api/v1",
                       lambda route: route.fulfill(status=200, content_type="application/json",
                                                   body=json.dumps(catalog)))
            page.goto("http://pvdb.test/help/api.html#dataset-hosts.range")
            page.wait_for_selector('[id="dataset-hosts.range"]')
            out = page.evaluate("""() => {
              const row = document.getElementById('dataset-hosts.range');
              return {
                found: !!row,
                open: row ? row.closest('details').open : false,
                bg: row ? row.style.background : '',
                custom: !!document.getElementById('dataset-compounds.list'),
                tax: !!document.getElementById('dataset-hosts.taxonomy')
              };
            }""")
            assert out["found"] is True and out["open"] is True
            assert out["bg"] and out["bg"] != ""
            assert out["custom"] is True and out["tax"] is True
        finally:
            browser.close()
