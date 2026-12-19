"""Tests for the deterministic research-report API.

Everything here is offline: the KB is a fake object and ``web_evidence`` is
injected into ``sys.modules``. No network, no LLM, no real corpus load.
"""

import json
import sys
import types

import pytest
from flask import Flask

import research_api


DEFAULT_PASSAGES = [
    {
        "title": "Test virus A",
        "source": "DPV",
        "section": "Host Range and Symptomatology",
        "text": (
            "Test virus A infects Solanum lycopersicum and Capsicum annuum. "
            "Leaves show mosaic, yellowing and mild distortion. "
            "The virus is transmitted by the whitefly Bemisia tabaci."
        ),
        "score": 12.5,
        "coverage": 0.8,
        "doc_id": 0,
    },
    {
        "title": "Testviridae",
        "source": "ICTV",
        "section": "Taxonomy",
        "text": (
            "Testviridae is a family of positive-sense single-stranded RNA "
            "viruses in the order Testvirales."
        ),
        "score": 9.25,
        "coverage": 0.6,
        "doc_id": 1,
    },
    {
        "title": "A test paper on Test virus A",
        "source": "Papers",
        "section": "",
        "text": (
            "Journal: Test Journal\n\nAbstract: RT-PCR and qPCR assays are "
            "commonly used to detect Test virus A in field samples."
        ),
        "score": 7.0,
        "coverage": 0.5,
        "doc_id": 2,
        "doi": "10.1000/test",
        "year": "2025",
    },
]


class FakeKB:
    """Minimal stand-in for PlantVirusKnowledgeBase."""

    def __init__(self, passages=None, empty_query_substrings=()):
        self.passages = list(DEFAULT_PASSAGES if passages is None else passages)
        self.empty_query_substrings = tuple(empty_query_substrings)
        self.calls = []

    def search(self, query, top_k=8, per_doc_limit=2):
        self.calls.append({
            "query": query, "top_k": top_k, "per_doc_limit": per_doc_limit,
        })
        if any(s in query for s in self.empty_query_substrings):
            return []
        return [dict(p) for p in self.passages]

    def stats(self):
        return {
            "total_docs": 12,
            "passages": 40,
            "sources": {"DPV": 6, "ICTV": 3, "Papers": 3},
            "loaded": True,
        }


class FakeWebEvidence:
    """Stand-in for the parallel web_evidence module."""

    def __init__(self):
        self.calls = []
        self.results = [{
            "ok": True,
            "url": "https://example.org/test-virus-a",
            "title": "Web review of Test virus A",
            "fetched_at": "2026-10-28T00:00:00Z",
            "rational": "covers transmission",
            "evidence": "Web evidence: Bemisia tabaci transmits Test virus A.",
            "summary": "A web review confirms whitefly transmission of Test virus A.",
            "error": None,
            "source": "TestSource",
            "doi": "10.2000/web",
            "year": "2024",
            "journal": "Test Web Journal",
        }]

    def search_and_visit(self, query, goal, top_k=3):
        self.calls.append({"query": query, "goal": goal, "top_k": top_k})
        return {
            "enabled": True,
            "query": query,
            "goal": goal,
            "note": "",
            "results": [dict(r) for r in self.results],
        }

    def status(self):
        return {"enabled": True, "provider": "fake"}


@pytest.fixture
def fake_web(monkeypatch):
    module = FakeWebEvidence()
    monkeypatch.setitem(sys.modules, "web_evidence", module)
    return module


@pytest.fixture
def make_client(tmp_path, monkeypatch):
    monkeypatch.setattr(
        research_api, "RESEARCH_LOG", tmp_path / "research_log.jsonl")

    def _make(kb):
        app = Flask(__name__)
        app.config["TESTING"] = True
        research_api.register_research_routes(app, lambda: kb)
        return app.test_client()

    return _make


@pytest.fixture
def client(make_client):
    return make_client(FakeKB())


# ---------------------------------------------------------------------------
# report generation
# ---------------------------------------------------------------------------

def test_research_report_returns_cited_report(client, fake_web):
    resp = client.post("/research/api", json={
        "topic": "Test virus A",
        "max_sections": 3,
        "include_web": True,
    })

    assert resp.status_code == 200
    data = resp.get_json()
    assert data["ok"] is True
    assert data["topic"] == "Test virus A"
    assert data["report_md"].startswith("# Deep research report: Test virus A")
    assert "[1]" in data["report_md"]
    assert "## Evidence ledger" in data["report_md"]
    assert "| # | Kind | Source | Title |" in data["report_md"]

    assert len(data["evidence_ledger"]) == len(data["citations"]) > 0
    assert len(data["outline"]) == 3
    assert len(data["sections"]) == 3
    assert data["sections"][0]["n_kb"] > 0
    assert data["sections"][0]["n_web"] > 0
    assert data["kb_sources"]["total_docs"] == 12

    ledger = data["evidence_ledger"]
    assert ledger[0]["ref"] == 1
    for key in ("ref", "kind", "source", "title", "section", "quote"):
        assert key in ledger[0]
    assert len(ledger[0]["quote"]) <= research_api.QUOTE_CHARS
    assert {e["kind"] for e in ledger} == {"KB", "Web"}

    # HTML is server-escaped and carries the ledger table.
    assert '<article class="research-report">' in data["report_html"]
    assert '<table class="ledger">' in data["report_html"]
    assert '<span class="cit">[1]</span>' in data["report_html"]


def test_report_uses_required_kb_search_contract(client):
    data = client.post("/research/api", json={
        "topic": "Test virus A", "max_sections": 3, "include_web": False,
    }).get_json()
    assert data["sections"][0]["query"] == (
        "Test virus A taxonomy family genus")
    assert data["sections"][1]["query"] == (
        "Test virus A host vector transmission")
    assert data["sections"][2]["query"] == (
        "Test virus A symptoms detection primer")


def test_web_query_combines_topic_and_section_title(client, fake_web):
    client.post("/research/api", json={
        "topic": "Test virus A", "max_sections": 3, "include_web": True,
    })
    assert fake_web.calls[0] == {
        "query": "Test virus A Overview and taxonomy",
        "goal": "Overview and taxonomy",
        "top_k": 2,
    }


def test_search_call_arguments(make_client):
    kb = FakeKB()
    client = make_client(kb)
    client.post("/research/api", json={
        "topic": "Test virus A", "max_sections": 3, "include_web": False,
    })
    assert kb.calls, "kb.search must be called"
    assert all(c["top_k"] == 6 for c in kb.calls)
    assert all(c["per_doc_limit"] == 2 for c in kb.calls)


def test_report_escapes_user_topic_in_html(client, fake_web):
    resp = client.post("/research/api", json={
        "topic": '<script>alert("x")</script> virus',
        "max_sections": 3,
        "include_web": False,
    })
    data = resp.get_json()

    assert resp.status_code == 200
    assert "<script>alert" not in data["report_html"]
    assert "&lt;script&gt;alert" in data["report_html"]


def test_no_evidence_section_is_handled(make_client):
    kb = FakeKB(empty_query_substrings=("research gaps",))
    client = make_client(kb)

    data = client.post("/research/api", json={
        "topic": "Unknown virus",
        "max_sections": 5,
        "include_web": False,
    }).get_json()

    assert "No evidence retrieved for this section." in data["report_md"]
    assert "**Open question:**" in data["report_md"]
    empty = [s for s in data["sections"] if s["n_kb"] == 0 and s["n_web"] == 0]
    assert empty, "the fifth section must be reported as evidence-free"
    assert empty[0]["title"] == "Gaps and open questions"


def test_max_sections_is_clamped(make_client):
    client = make_client(FakeKB())
    data = client.post("/research/api", json={
        "topic": "Test virus A", "max_sections": 99, "include_web": False,
    }).get_json()
    assert len(data["sections"]) == 5

    data = client.post("/research/api", json={
        "topic": "Test virus A", "max_sections": 1, "include_web": False,
    }).get_json()
    assert len(data["sections"]) == 3


def test_defaults_apply_when_params_omitted(client, fake_web):
    data = client.post("/research/api", json={"topic": "Test virus A"}).get_json()

    assert data["ok"] is True
    assert len(data["sections"]) == 4  # default max_sections
    assert data["sections"][0]["n_web"] > 0  # include_web default true


def test_object_style_kb_results_are_supported(make_client, fake_web):
    class ObjectKB:
        def search(self, query, top_k=8, per_doc_limit=2):
            return [types.SimpleNamespace(
                title="Object virus",
                source="DPV",
                section="Transmission",
                text="Object virus is transmitted by aphids in a non-persistent manner.",
                score=4.5,
            )]

        def stats(self):
            return {"total_docs": 1, "passages": 1, "sources": {"DPV": 1}}

    client = make_client(ObjectKB())
    data = client.post("/research/api", json={
        "topic": "Object virus", "max_sections": 3, "include_web": False,
    }).get_json()

    assert data["ok"] is True
    assert data["sections"][0]["n_kb"] == 1
    assert "Object virus is transmitted by aphids" in data["report_md"]


# ---------------------------------------------------------------------------
# validation
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("payload", [
    {},
    {"topic": ""},
    {"topic": "   "},
    {"topic": "x" * 501},
])
def test_invalid_topic_returns_400(client, payload):
    resp = client.post("/research/api", json=payload)
    data = resp.get_json()

    assert resp.status_code == 400
    assert data["ok"] is False
    assert data["error"]


def test_non_json_body_returns_400(client):
    resp = client.post("/research/api", data="not json",
                       content_type="text/plain")
    assert resp.status_code == 400


# ---------------------------------------------------------------------------
# web evidence degradation / proxying
# ---------------------------------------------------------------------------

def test_include_web_false_never_calls_web_evidence(client, fake_web):
    resp = client.post("/research/api", json={
        "topic": "Test virus A", "max_sections": 3, "include_web": False,
    })
    data = resp.get_json()

    assert resp.status_code == 200
    assert fake_web.calls == []
    assert all(s["n_web"] == 0 for s in data["sections"])
    assert all(e["kind"] == "KB" for e in data["evidence_ledger"])


def test_report_degrades_when_web_module_missing(client, monkeypatch):
    monkeypatch.setitem(sys.modules, "web_evidence", None)

    resp = client.post("/research/api", json={
        "topic": "Test virus A", "max_sections": 3, "include_web": True,
    })
    data = resp.get_json()

    assert resp.status_code == 200
    assert data["ok"] is True
    assert all(s["n_web"] == 0 for s in data["sections"])
    assert any("web_evidence" in w for w in data["warnings"])
    assert "unavailable" in data["sections"][0]["note"]


def test_web_evidence_proxy_forwards_call(client, fake_web):
    resp = client.post("/web_evidence/search_and_visit", json={
        "query": "Test virus A transmission",
        "goal": "Hosts, vectors and transmission",
        "top_k": 2,
    })
    data = resp.get_json()

    assert resp.status_code == 200
    assert data["enabled"] is True
    assert data["results"]
    assert fake_web.calls == [{
        "query": "Test virus A transmission",
        "goal": "Hosts, vectors and transmission",
        "top_k": 2,
    }]


def test_web_evidence_proxy_handles_disabled(client, monkeypatch):
    monkeypatch.setitem(sys.modules, "web_evidence", None)

    resp = client.post("/web_evidence/search_and_visit",
                       json={"query": "Test virus A"})
    data = resp.get_json()

    assert resp.status_code == 200
    assert data["enabled"] is False
    assert data["results"] == []
    assert data["note"]
    assert data["query"] == "Test virus A"


def test_web_evidence_proxy_validates_query(client):
    resp = client.post("/web_evidence/search_and_visit", json={})
    assert resp.status_code == 400
    assert resp.get_json()["ok"] is False


def test_web_evidence_proxy_survives_module_exception(client, monkeypatch):
    module = types.SimpleNamespace()

    def boom(query, goal, top_k=3):
        raise RuntimeError("network down")

    module.search_and_visit = boom
    monkeypatch.setitem(sys.modules, "web_evidence", module)

    resp = client.post("/web_evidence/search_and_visit",
                       json={"query": "Test virus A"})
    data = resp.get_json()

    assert resp.status_code == 200
    assert data["enabled"] is False
    assert "network down" in data["note"]


# ---------------------------------------------------------------------------
# health + page + runtime log
# ---------------------------------------------------------------------------

def test_research_health_reports_web_and_kb(client, fake_web):
    data = client.get("/research/health").get_json()

    assert data["status"] == "ok"
    assert data["kb_loaded"] is True
    assert data["web_evidence"]["enabled"] is True


def test_research_health_without_web(client, monkeypatch):
    monkeypatch.setitem(sys.modules, "web_evidence", None)

    data = client.get("/research/health").get_json()

    assert data["status"] == "ok"
    assert data["web_evidence"]["enabled"] is False


def test_research_page_is_self_contained(client):
    resp = client.get("/research")
    page = resp.get_data(as_text=True)

    assert resp.status_code == 200
    assert "/lib/site-nav.js?v=14" in page
    assert "http://39.106.101.94/knowledge/research" in page
    assert "Research Report" in page and "深度研究报告" in page
    assert 'id="topic"' in page
    assert 'id="maxs"' in page and 'value="3"' in page and 'value="5"' in page
    assert 'id="web"' in page
    assert "/knowledge/research/api" in page
    assert "Download Markdown" in page
    assert "Blob" in page
    # No external CDN (site-nav is a local path).
    assert "https://cdn" not in page and "unpkg.com" not in page


def test_report_writes_one_jsonl_log_line(make_client, tmp_path, fake_web):
    kb = FakeKB()
    client = make_client(kb)
    log_path = tmp_path / "research_log.jsonl"

    client.post("/research/api", json={
        "topic": "Test virus A", "max_sections": 3, "include_web": True,
    })

    lines = log_path.read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == 1
    row = json.loads(lines[0])
    assert row["topic"] == "Test virus A"
    assert row["max_sections"] == 3
    assert row["include_web"] is True
    assert row["n_citations"] == row["n_kb"] + row["n_web"] > 0
    assert row["duration_ms"] >= 0
    assert row["warnings_count"] == 0
    for secret_key in ("api_key", "token", "password"):
        assert secret_key not in row


def test_registration_is_idempotent():
    app = Flask(__name__)
    kb = FakeKB()

    research_api.register_research_routes(app, lambda: kb)
    research_api.register_research_routes(app, lambda: kb)

    rules = [r.rule for r in app.url_map.iter_rules()]
    assert rules.count("/research") == 1
    assert rules.count("/research/api") == 1
    assert rules.count("/research/health") == 1
    assert rules.count("/web_evidence/search_and_visit") == 1


def test_api_server_registers_research_routes():
    """The production import target (gunicorn ``api_server:app``) has routes."""
    import api_server

    rules = {r.rule for r in api_server.app.url_map.iter_rules()}
    assert {"/research", "/research/api", "/research/health",
            "/web_evidence/search_and_visit"} <= rules
    assert "Research report" in api_server.PAGE
    assert 'href="/knowledge/research"' in api_server.PAGE
