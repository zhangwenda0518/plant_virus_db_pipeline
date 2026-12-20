# -*- coding: utf-8 -*-
"""Schema, generator and /analyze/ workbench guards (no server needed).

These tests cover P0-1/P0-3:

* data/site/analysis_tools.json is the single source of truth and stays
  internally consistent (tools, params, submit contracts, outputs, notes);
* scripts/build_analysis_docs.py deterministically regenerates the three
  help pages and they match the committed HTML (--check);
* src/web/site/analyze/index.html + app.js + analyze.css carry the required head
  bits, four-step wizard hooks, bilingual-safe i18n attributes, real
  endpoints, polling and accessible controls;
* internal links introduced by these pages point at existing help files or
  approved proxy routes.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from bs4 import BeautifulSoup

ROOT = Path(__file__).resolve().parents[1]
SCHEMA_PATH = ROOT / "data" / "site" / "analysis_tools.json"
BUILD_SCRIPT = ROOT / "scripts" / "build_analysis_docs.py"
ANALYZE_DIR = ROOT / "src/web/site" / "analyze"
HELP_DIR = ROOT / "src/web/site" / "help"

REQUIRED_TOOLS = [
    "end_to_end", "taxablast", "evolution", "identify", "orfann",
    "sdt", "phylo", "consensus", "primers", "walrus",
]
LAUNCH_ONLY = ["identify", "orfann", "primers", "sdt", "phylo", "consensus", "walrus"]
PARAM_TYPES = {"number", "select", "text", "checkbox", "range"}
CATEGORIES = {"workflow", "identify", "compare", "annotate", "evolve", "design"}
KINDS = {"workflow", "server", "browser"}
NOTE_KEYS = ("evidence_note", "evidence_note_zh", "runtime_note", "runtime_note_zh")
UNCLOSED_I18N = re.compile(r'data-i18n="[^"\n]*<')

GENERATED = {
    "parameter-wiki": {
        "path": HELP_DIR / "parameter-wiki.html",
        "canonical": "https://plantvirusdb.top/help/parameter-wiki.html",
    },
    "output-formats": {
        "path": HELP_DIR / "output-formats.html",
        "canonical": "https://plantvirusdb.top/help/output-formats.html",
    },
    "api-tools": {
        "path": HELP_DIR / "api-tools.html",
        "canonical": "https://plantvirusdb.top/help/api-tools.html",
    },
}
ANALYZE_PAGE = ANALYZE_DIR / "index.html"
ANALYZE_JS = ANALYZE_DIR / "app.js"
ANALYZE_CSS = ANALYZE_DIR / "analyze.css"


@pytest.fixture(scope="module")
def schema():
    return json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def tools(schema):
    return {tool["id"]: tool for tool in schema["tools"]}


@pytest.fixture(scope="module")
def params_by_tool(tools):
    return {tid: {p["key"]: p for p in tool.get("params", [])} for tid, tool in tools.items()}


# --------------------------------------------------------------------------- schema


def test_schema_top_level_and_versions(schema):
    assert schema["schema"] == "pvdb-analysis-tools/1.0"
    assert schema["generated"] == "2026-12-17"
    assert schema["data_version"] == "2026-12-07"
    general = schema["general"]
    assert isinstance(general, dict) and general
    assert general.get("title") and general.get("title_zh")
    sections = general.get("sections")
    assert isinstance(sections, list) and sections
    for sec in sections:
        for key in ("id", "title", "title_zh", "body", "body_zh"):
            assert isinstance(sec.get(key), str) and sec[key].strip(), (sec.get("id"), key)
    assert any(sec["id"] == "input" for sec in sections)
    assert any(sec["id"] == "version" for sec in sections)
    conventions = general.get("conventions")
    assert isinstance(conventions, list) and conventions
    conv_ids = {c["id"] for c in conventions}
    assert {"manifest", "summary", "uncertain", "provenance"} <= conv_ids
    joined = json.dumps(general, ensure_ascii=False)
    for token in ("manifest.json", "summary.tsv", "uncertain/", "source_url", "provenance", "2 MB"):
        assert token in joined, token
    assert isinstance(general.get("downstream"), list) and general["downstream"]


def test_required_tools_metadata(tools, schema):
    ids = [tool["id"] for tool in schema["tools"]]
    assert len(ids) == len(set(ids)), "duplicate tool ids"
    assert set(REQUIRED_TOOLS) <= set(ids)
    orders = [tool["order"] for tool in schema["tools"]]
    assert all(isinstance(n, (int, float)) for n in orders)
    assert orders == sorted(orders), "tools should be ordered by their order field"

    for tid in REQUIRED_TOOLS:
        tool = tools[tid]
        assert re.match(r"^[a-z][a-z0-9_]*$", tid), tid
        assert tool["category"] in CATEGORIES, tid
        assert tool["kind"] in KINDS, tid
        for key in ("name", "name_zh", "tagline", "tagline_zh", "launch_url", "help_url",
                    "docs_anchor", "output_tree") + NOTE_KEYS:
            assert isinstance(tool.get(key), str) and tool[key].strip(), (tid, key)
        assert tool["docs_anchor"] == tid
        assert tool["launch_url"].startswith("/"), tid
        assert tool["help_url"].startswith("/help/"), tid
        for key in ("example_input_url", "example_output_url"):
            assert isinstance(tool.get(key), str), (tid, key)
        inputs = tool.get("inputs")
        assert isinstance(inputs, list) and "fasta" in inputs, tid
        assert all(x in ("fasta", "protein") for x in inputs), (tid, inputs)
        assert isinstance(tool.get("outputs"), list) and tool["outputs"], tid
        for out in tool["outputs"]:
            for key in ("file", "kind", "description", "description_zh"):
                assert isinstance(out.get(key), str) and out[key].strip(), (tid, out)
            if "columns" in out:
                assert isinstance(out["columns"], list) and out["columns"], (tid, out["file"])
        submit = tool.get("submit")
        assert isinstance(submit, dict), tid
        assert submit.get("mode") in ("json", "multipart", "launch"), (tid, submit.get("mode"))


def test_params_are_complete_and_consistent(params_by_tool, tools):
    for tid, params in params_by_tool.items():
        assert isinstance(tools[tid]["params"], list)
        for key, p in params.items():
            assert re.match(r"^[a-z][a-z0-9_]*$", key), (tid, key)
            for field in ("label", "label_zh", "help", "help_zh"):
                assert isinstance(p.get(field), str) and p[field].strip(), (tid, key, field)
            ptype = p.get("type")
            assert ptype in PARAM_TYPES, (tid, key, ptype)
            assert isinstance(p.get("advanced"), bool), (tid, key)
            assert isinstance(p.get("affects_runtime"), bool), (tid, key)
            assert isinstance(p.get("local_only"), bool), (tid, key)
            assert "default" in p, (tid, key)
            assert isinstance(p.get("options"), list), (tid, key)
            assert isinstance(p.get("unit"), str), (tid, key)

            if ptype in ("number", "range"):
                assert isinstance(p["default"], (int, float)) and not isinstance(p["default"], bool), (tid, key)
                assert isinstance(p.get("min"), (int, float)), (tid, key)
                assert isinstance(p.get("max"), (int, float)), (tid, key)
                assert p["min"] < p["max"], (tid, key)
                assert p["min"] <= p["default"] <= p["max"], (tid, key)
                assert isinstance(p.get("step"), (int, float)) and p["step"] > 0, (tid, key)
                assert p["options"] == [], (tid, key)
            elif ptype == "select":
                opts = p["options"]
                assert opts, (tid, key)
                for opt in opts:
                    assert isinstance(opt.get("value"), str) and opt["value"] != "", (tid, key, opt)
                    assert isinstance(opt.get("label"), str) and opt["label"].strip(), (tid, key, opt)
                values = [opt["value"] for opt in opts]
                assert len(values) == len(set(values)), (tid, key)
                assert str(p["default"]) in values, (tid, key, p["default"], values)
            elif ptype == "checkbox":
                assert isinstance(p["default"], bool), (tid, key)
                assert p["options"] == [], (tid, key)
            else:  # text
                assert isinstance(p["default"], str), (tid, key)
                assert p["options"] == [], (tid, key)

        if tools[tid]["kind"] == "browser":
            assert all(p["local_only"] for p in params.values()), tid


def test_end_to_end_contract_and_defaults(tools, params_by_tool):
    tool = tools["end_to_end"]
    assert tool["kind"] == "workflow"
    assert tool["category"] == "workflow"
    assert tool["launch_url"] == "/analyze/"
    assert tool["help_url"] == "/help/output-formats.html#end_to_end"
    assert tool["example_input_url"] == "/examples/input/tmv_NC_001367.1.fasta"

    params = params_by_tool["end_to_end"]
    expected_ranges = {
        "min_len": (200, 50, 10000),
        "max_sequences": (20, 1, 100),
        "kmer_k": (21, 15, 31),
        "min_containment": (0.30, 0, 1),
        "tree_top_n": (5, 1, 10),
    }
    for key, (default, lo, hi) in expected_ranges.items():
        p = params[key]
        assert p["type"] == "number"
        assert p["default"] == pytest.approx(default)
        assert p["min"] == pytest.approx(lo)
        assert p["max"] == pytest.approx(hi)
    assert params["kmer_k"]["step"] == 2
    assert params["min_containment"]["step"] == pytest.approx(0.01)
    assert params["title"]["type"] == "text"
    assert params["min_containment"]["advanced"] is True
    assert params["kmer_k"]["advanced"] is True
    assert params["tree_top_n"]["advanced"] is True
    assert params["min_len"]["advanced"] is False
    assert params["max_sequences"]["advanced"] is False

    submit = tool["submit"]
    assert submit["mode"] == "json"
    assert submit["method"] == "POST"
    assert submit["endpoint"] == "/analyze/api/jobs"
    assert submit["content_type"] == "application/json"
    assert set(submit["body"]) == {"fasta", "params", "title"}
    assert submit["body"]["fasta"] == "$fasta"
    assert submit["body"]["params"] == "$params"
    assert submit["response_id_path"] == "job_id"
    assert submit["success_status"] == 202
    assert submit["status_url"] == "/analyze/api/jobs/{job_id}"
    assert submit["result_url"] == "/analyze/api/jobs/{job_id}/result"
    assert submit["download_url"] == "/analyze/api/jobs/{job_id}/download.zip"
    assert submit["result_page"] == "/analyze/?jobID={job_id}"

    out_files = {o["file"] for o in tool["outputs"]}
    assert {
        "manifest.json", "summary.tsv", "classification.json", "annotation.json",
        "host_vector.json", "symptoms.json", "quarantine.json", "primers.json",
        "identity.json", "phylogeny.json", "evidence.json",
    } <= out_files


def test_taxablast_contract(tools, params_by_tool):
    tool = tools["taxablast"]
    assert tool["kind"] == "server"
    assert tool["launch_url"] == "/taxablast/"
    assert tool["help_url"] == "/help/taxablast.html"
    assert "protein" in tool["inputs"]

    params = params_by_tool["taxablast"]
    assert set(params) >= {"task", "max_target_seqs", "max_hsps", "name"}
    assert params["task"]["type"] == "select"
    assert params["task"]["default"] == "blastn"
    assert {o["value"] for o in params["task"]["options"]} == {
        "blastn", "megablast", "dc-megablast", "blastp", "blastx"
    }
    assert params["max_target_seqs"]["default"] == 25
    assert (params["max_target_seqs"]["min"], params["max_target_seqs"]["max"]) == (1, 500)
    assert params["max_hsps"]["default"] == 25
    assert (params["max_hsps"]["min"], params["max_hsps"]["max"]) == (1, 100)
    assert params["name"]["type"] == "text"

    submit = tool["submit"]
    assert submit["mode"] == "multipart"
    assert submit["endpoint"] == "/taxablast/api/jobs"
    assert submit["file_field"] == "files"
    assert set(submit["fields"]) >= {"task", "max_target_seqs", "max_hsps", "name"}
    assert submit["response_id_path"] == "job.id"
    assert submit["result_page"] == "/taxablast/?job={job_id}"
    assert submit["success_status"] == 202


def test_evolution_contract(tools, params_by_tool):
    tool = tools["evolution"]
    assert tool["kind"] == "server"
    assert tool["launch_url"] == "/tools/evolution/"
    assert tool["help_url"] == "/help/index.html"

    params = params_by_tool["evolution"]
    assert set(params) >= {"treetime", "trait", "title"}
    assert params["treetime"]["type"] == "checkbox"
    assert isinstance(params["treetime"]["default"], bool)
    assert params["trait"]["type"] == "select"
    assert params["trait"]["default"] == "region"
    assert {o["value"] for o in params["trait"]["options"]} == {"region", "species", "host", "genus"}
    assert params["title"]["type"] == "text"

    submit = tool["submit"]
    assert submit["mode"] == "json"
    assert submit["endpoint"] == "/tools/evolution/api/submit"
    assert submit["body"] == {
        "fasta": "$fasta",
        "title": "$param.title",
        "treetime": "$param.treetime",
        "trait": "$param.trait",
    }
    assert submit["response_id_path"] == "job_id"
    assert submit["success_status"] == 202
    assert submit["result_page"] == "/tools/evolution/?jobID={job_id}"


def test_launch_only_tools(tools, params_by_tool):
    for tid in LAUNCH_ONLY:
        tool = tools[tid]
        submit = tool["submit"]
        assert submit["mode"] == "launch", tid
        assert submit["launch_url"] == tool["launch_url"], tid
        assert submit["copies_fasta"] is True, tid
        assert isinstance(submit.get("note"), str) and submit["note"].strip(), tid
        assert "endpoint" not in submit, tid
    assert params_by_tool["identify"] == {}
    assert params_by_tool["primers"] == {}

    # Browser-local operator controls that are documented in the tool pages.
    sdt = params_by_tool["sdt"]
    assert sdt["mode"]["default"] == "sdt"
    assert sdt["cluster_threshold"]["default"] == 80
    assert sdt["cluster_threshold"]["type"] == "range"
    phylo = params_by_tool["phylo"]
    assert phylo["tree_method"]["default"] == "fasttree"
    assert {o["value"] for o in phylo["tree_method"]["options"]} == {"fasttree", "nj"}
    consensus = params_by_tool["consensus"]
    assert consensus["input_mode"]["default"] == "reads"
    assert consensus["align_preset"]["default"] == "sr"
    walrus = params_by_tool["walrus"]
    assert walrus["genetic_code"]["default"] == "Universal"
    assert walrus["min_codons"]["default"] == 15
    assert walrus["min_homology_z"]["default"] == 3.5

    # Real server/UI limits reflected in notes.
    assert "100" in tools["taxablast"]["runtime_note"]
    assert "500" in tools["taxablast"]["runtime_note"]
    assert "110" in tools["identify"]["runtime_note"]
    assert "table 1" in tools["orfann"]["runtime_note"]
    assert "30 aa" in params_by_tool["orfann"]["min_aa"]["help"]
    assert "not_in_release" in tools["primers"]["evidence_note"]


# --------------------------------------------------------------------------- generator


def test_generated_pages_are_current_and_deterministic():
    proc = subprocess.run(
        [sys.executable, str(BUILD_SCRIPT), "--check"],
        cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8",
    )
    assert proc.returncode == 0, proc.stderr + proc.stdout
    for meta in GENERATED.values():
        assert meta["path"].is_file(), meta["path"]
        first = meta["path"].read_text(encoding="utf-8")
        proc2 = subprocess.run(
            [sys.executable, str(BUILD_SCRIPT), "--check"],
            cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8",
        )
        assert proc2.returncode == 0
        assert meta["path"].read_text(encoding="utf-8") == first


def _check_doc_head(html_text: str, canonical: str):
    assert "<!DOCTYPE html>" in html_text
    assert '<meta charset="UTF-8">' in html_text
    assert '<meta name="viewport"' in html_text
    assert f'<link rel="canonical" href="{canonical}">' in html_text
    assert '<meta property="og:title"' in html_text
    assert '<meta property="og:description"' in html_text
    assert f'<meta property="og:url" content="{canonical}">' in html_text
    assert '<meta name="description"' in html_text
    assert '<script src="/lib/site-nav.js?v=14"></script>' in html_text
    assert '<script src="/i18n.js?v=9"></script>' in html_text
    soup = BeautifulSoup(html_text, "html.parser")
    icons = soup.find_all("link", rel="icon")
    assert len(icons) == 1, [i.get("href") for i in icons]
    assert icons[0].get("href") == "/favicon.svg"
    assert soup.title and soup.title.get_text().strip()
    assert not UNCLOSED_I18N.search(html_text)


def test_generated_pages_head_bits_and_no_i18n_lt(schema):
    for name, meta in GENERATED.items():
        text = meta["path"].read_text(encoding="utf-8")
        _check_doc_head(text, meta["canonical"])
        assert schema["schema"] in text
        assert schema["generated"] in text
        assert schema["data_version"] in text


def test_parameter_wiki_content(schema, tools):
    text = GENERATED["parameter-wiki"]["path"].read_text(encoding="utf-8")
    soup = BeautifulSoup(text, "html.parser")
    plain = soup.get_text(" ", strip=True)
    ids = {node.get("id") for node in soup.find_all(id=True)}
    for tid in REQUIRED_TOOLS:
        assert tid in ids, tid
        tool = tools[tid]
        for p in tool["params"]:
            assert p["key"] in plain, (tid, p["key"])
            assert p["label"] in plain, (tid, p["key"])
            assert p["help"] in plain, (tid, p["key"])
    for sec in schema["general"]["sections"]:
        assert f"general-{sec['id']}" in ids
    for label in ("Parameter", "Default", "Range / options", "Help", "Advanced?"):
        assert label in text
    assert "/help/output-formats.html" in text
    assert "/help/api-tools.html" in text
    assert "/help/tutorial-zh.html" in text


def test_output_formats_titles_and_footer_are_bilingual(schema):
    text = GENERATED["output-formats"]["path"].read_text(encoding="utf-8")
    soup = BeautifulSoup(text, "html.parser")

    pairs = []
    for en_span in soup.select('h3 > span[data-ui-lang="en"]'):
        zh_span = en_span.find_next_sibling('span', attrs={"data-ui-lang": "zh"})
        pairs.append((en_span.get_text(), zh_span.get_text() if zh_span else None))
    assert not soup.select("h3 div.zh")

    headings = [node.get_text(strip=True) for node in soup.find_all("h3")]
    general = schema["general"]
    for item in general.get("conventions", []) + general.get("downstream", []):
        if item["title"] == item["title_zh"]:
            assert item["title"] in headings
        else:
            assert (item["title"], item["title_zh"]) in pairs

    toc_links = soup.select('nav.toc a[href^="#"]')
    assert toc_links
    for link in toc_links:
        pair = link.get("data-i18n", "")
        assert "|" in pair and pair.count("|") == 1, pair

    legend = soup.select("div.legend")[-1]
    for en, zh in (
        ("Parameter wiki", "参数百科"),
        ("API & endpoint reference", "API 与端点参考"),
        ("Open the workbench", "打开工作台"),
    ):
        en_node = legend.find("span", attrs={"data-ui-lang": "en", "lang": "en"}, string=en)
        assert en_node is not None, en
        zh_node = en_node.find_next_sibling("span", attrs={"data-ui-lang": "zh"}, string=zh)
        assert zh_node is not None, zh


def test_output_formats_content(schema, tools):
    text = GENERATED["output-formats"]["path"].read_text(encoding="utf-8")
    soup = BeautifulSoup(text, "html.parser")
    ids = {node.get("id") for node in soup.find_all(id=True)}
    for tid in REQUIRED_TOOLS:
        assert tid in ids, tid
        tool = tools[tid]
        for out in tool["outputs"]:
            escaped = out["file"].replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
            assert escaped in text, (tid, out["file"])
        assert escaped_tree_present(tool["output_tree"], text), tid
    for token in ("manifest.json", "summary.tsv", "uncertain/", "provenance", "source_url", "downstream"):
        assert token in text, token
    assert "<pre" in text
    assert "Cytoscape" in text or "iTOL" in text


def escaped_tree_present(tree: str, text: str) -> bool:
    # Each non-empty line, escaped the same way html.escape does for text nodes.
    import html as _html
    return _html.escape(tree, quote=False) in text or _html.escape(tree, quote=True) in text


def test_api_tools_content(tools):
    text = GENERATED["api-tools"]["path"].read_text(encoding="utf-8")
    soup = BeautifulSoup(text, "html.parser")
    ids = {node.get("id") for node in soup.find_all(id=True)}
    for tid in REQUIRED_TOOLS:
        assert tid in ids, tid
    for token in (
        "/analyze/api/jobs", "/taxablast/api/jobs", "/tools/evolution/api/submit",
        "python scripts/build_analysis_docs.py", "data/site/analysis_tools.json",
        "Launch-only", "curl", "FormData", "job.id", "job_id",
        "result_page", "202",
    ):
        assert token in text, token
    assert "do not edit by hand" in text.lower() or "generated file" in text.lower()
    for tid in LAUNCH_ONLY:
        assert tools[tid]["launch_url"] in text, tid


def test_generated_pages_have_no_broken_internal_links():
    allowed_prefixes = (
        "/analyze/", "/help/", "/examples/", "/task-center/", "/taxablast/",
        "/tools/", "/identify/", "/orfann/", "/primers/", "/phylo/",
        "/api/", "/lib/", "/favicon.svg",
    )
    for meta in GENERATED.values():
        text = meta["path"].read_text(encoding="utf-8")
        soup = BeautifulSoup(text, "html.parser")
        for tag in soup.find_all(href=True):
            href = tag["href"]
            if href.startswith("#"):
                continue
            if href.startswith(("http://", "https://", "mailto:", "javascript:")):
                continue
            assert href.startswith(allowed_prefixes), (meta["path"].name, href)
            if href.startswith("/help/"):
                target = href.split("#", 1)[0]
                if target.endswith(".html"):
                    assert (ROOT / "src/web/site" / target.lstrip("/")).is_file(), (meta["path"].name, href)
        # Internal anchors must resolve to an id in the same document.
        for a in soup.select('a[href^="#"]'):
            anchor = a["href"][1:]
            if anchor:
                assert anchor in {node.get("id") for node in soup.find_all(id=True)}, (meta["path"].name, anchor)


# --------------------------------------------------------------------------- /analyze/


def test_analyze_page_head(schema):
    assert ANALYZE_PAGE.is_file()
    text = ANALYZE_PAGE.read_text(encoding="utf-8")
    assert "<!DOCTYPE html>" in text
    assert '<meta charset="UTF-8">' in text
    assert '<meta name="viewport"' in text
    assert '<meta name="pvdb-tool" content="end_to_end">' in text
    assert '<link rel="canonical" href="https://plantvirusdb.top/analyze/">' in text
    assert '<meta property="og:title" content=' in text
    assert '<meta property="og:description" content=' in text
    assert '<meta property="og:url" content="https://plantvirusdb.top/analyze/">' in text
    assert '<meta name="description" content=' in text
    import re as _re
    assert _re.search(r'<script src="/lib/site-nav\.js\?v=[^"]+"></script>', text)
    assert '<script src="/i18n.js?v=9"></script>' in text
    assert _re.search(r'<script src="/lib/help-assistant\.js(?:\?v=[^"]+)?" defer></script>', text)
    assert _re.search(r'(?:href="analyze\.css|href="/analyze/analyze\.css)(?:\?v=[^"]+)?"', text)
    assert _re.search(r'(?:src="app\.js|src="/analyze/app\.js)(?:\?v=[^"]+)?"', text)
    soup = BeautifulSoup(text, "html.parser")
    icons = soup.find_all("link", rel="icon")
    assert len(icons) == 1
    assert icons[0].get("href") == "/favicon.svg"
    assert soup.title and soup.title.get_text().strip()
    assert not UNCLOSED_I18N.search(text)
    # No external CDNs in the page.
    for tag in soup.find_all(["script", "link", "img"]):
        if tag.name == "link" and "canonical" in (tag.get("rel") or []):
            continue
        url = tag.get("src") or tag.get("href") or ""
        assert not url.startswith(("http://", "https://", "//")), url


def test_analyze_page_wizard_markup():
    text = ANALYZE_PAGE.read_text(encoding="utf-8")
    soup = BeautifulSoup(text, "html.parser")
    for href in (
        "/help/tutorial-zh.html", "/help/parameter-wiki.html",
        "/help/output-formats.html", "/examples/", "/task-center/",
    ):
        assert soup.find("a", href=href), href
    for n in range(1, 5):
        step = soup.find(id=f"step-{n}")
        assert step, f"missing step-{n}"
        assert step.select_one(".wb-step-num").get_text(strip=True) == str(n)
    ids = {tag.get("id") for tag in soup.find_all(id=True)}
    for required_id in (
        "fasta-input", "fasta-file", "load-example", "clear-input", "sequence-stats",
        "input-status", "tool-list", "tool-description", "params-container",
        "reset-defaults", "launch-note", "submit-summary", "submit-btn",
        "submit-spinner", "submit-label", "submit-status", "submit-error",
        "result-panel", "result-status-badge", "result-progress",
        "result-progress-bar", "result-stage", "result-error", "result-summary",
        "result-blocks", "result-downloads", "run-another",
        "schema-error", "protein-toggle-wrap",
    ):
        assert required_id in ids, required_id
    file_input = soup.find(id="fasta-file")
    accept = file_input.get("accept", "")
    for ext in (".fa", ".fasta", ".fna", ".fas", ".txt"):
        assert ext in accept
    assert soup.find(id="fasta-input").name == "textarea"
    assert soup.find(id="submit-status").get("role") == "status"
    assert soup.find(id="submit-status").get("aria-live")
    assert soup.find(id="submit-error").get("role") == "alert"
    assert soup.find(id="result-progress").get("role") == "progressbar"
    assert "2 MB" in text
    assert "Load example" in text
    assert "Clear" in text
    assert "Reset defaults" in text
    assert "Submit" in text
    assert "/task-center/" in text
    assert 'id="recent-queue"' not in text


def test_analyze_js_contract_and_syntax():
    assert ANALYZE_JS.is_file()
    js = ANALYZE_JS.read_text(encoding="utf-8")
    required_strings = [
        "/data/analysis_tools.json",
        "/examples/input/tmv_NC_001367.1.fasta",
        ">example",
        "2 * 1024 * 1024",
        "2500",
        "/analyze/api/jobs",
        "/analyze/api/jobs/",
        "/task-center/?jobID=",
        "/download.zip",
        "/files/manifest.json",
        "summary.tsv",
        "navigator.clipboard",
        "execCommand",
        "window.open",
        "Open tool (input copied)",
        "This tool opens its own page; parameters are set there.",
        "No record in local datasets; this is not evidence of absence.",
        "FormData",
        "Blob",
        "JSON.stringify",
        "$fasta",
        "$params",
        "$param.",
        "aria-expanded",
        "details",
        "advanced",
        "local datasets",
        "PUBLIC_EXAMPLES",
        "loadPublicExample",
        "/examples/output/end_to_end/",
        "Read-only public example; no job was submitted.",
        "mask",
        "parseFasta",
    ]
    for token in required_strings:
        assert token in js, token
    assert "task-center/api/queue" not in js
    assert "loadRecentQueue" not in js
    for key in ("classification", "annotation", "host_vector", "symptoms", "quarantine",
                "primers", "identity", "phylogeny", "evidence", "summary", "blocks", "manifest"):
        assert key in js, key
    # Regression: an empty className passed to DOMTokenList.add aborted every submission.
    assert 'if (message && ok) status.classList.add("wb-is-ok");' in js
    assert 'classList.add(ok ?' not in js
    for line in ("raw", "result-page-link"):
        assert line in js or line in ANALYZE_PAGE.read_text(encoding="utf-8")
    node = shutil.which("node")
    if node:
        proc = subprocess.run([node, "--check", str(ANALYZE_JS)], capture_output=True, text=True)
        assert proc.returncode == 0, proc.stderr


def test_analyze_css_conventions():
    assert ANALYZE_CSS.is_file()
    css = ANALYZE_CSS.read_text(encoding="utf-8")
    for token in ("#1f6b4a", "#134e6f", "#f4f6f8", "@media", ".wb-tool-card", ".wb-step",
                  ".wb-progress", ".wb-spinner", ".wb-block", "prefers-reduced-motion"):
        assert token in css.lower() if token.startswith("#") else token in css, token
    assert "@import" not in css
    assert "http://" not in css and "https://" not in css


def test_i18n_attributes_supply_both_languages():
    pages = [
        ANALYZE_PAGE,
        GENERATED["parameter-wiki"]["path"],
        GENERATED["output-formats"]["path"],
        GENERATED["api-tools"]["path"],
    ]
    for path in pages:
        soup = BeautifulSoup(path.read_text(encoding="utf-8"), "html.parser")
        for attr in ("data-i18n", "data-i18n-ph", "data-i18n-title", "data-i18n-doc"):
            for tag in soup.find_all(attrs={attr: True}):
                value = tag.get(attr, "")
                assert "|" in value, (path.name, attr, value[:80])
                assert "<" not in value, (path.name, attr, value[:80])


def test_no_backup_or_todo_files_created():
    for directory in (ANALYZE_DIR, HELP_DIR):
        for path in directory.iterdir():
            if path.name in ("parameter-wiki.html", "output-formats.html", "api-tools.html") or directory == ANALYZE_DIR:
                assert not path.name.endswith((".bak", ".tmp", ".orig")), path
    for path in [
        SCHEMA_PATH, BUILD_SCRIPT, ANALYZE_PAGE, ANALYZE_JS, ANALYZE_CSS,
        GENERATED["parameter-wiki"]["path"], GENERATED["output-formats"]["path"],
        GENERATED["api-tools"]["path"],
    ]:
        text = path.read_text(encoding="utf-8")
        assert "TODO" not in text and "FIXME" not in text, path
