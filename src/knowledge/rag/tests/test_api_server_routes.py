"""End-to-end tests for the live Flask API's new routing behaviour.

Uses a tiny in-memory KB and a temp SQLite chat DB — no network, no LLM:
the KB path hits the "API key not configured" early return, which still
carries the route/evidence contract we want to lock down.
"""

import json
from pathlib import Path

import pytest

import api_server
from retriever import PlantVirusKnowledgeBase


def _write_minimal_kb(base: Path) -> None:
    ictv = base / "databases" / "ictv_md"
    dpv = base / "databases" / "dpv_md"
    ictv.mkdir(parents=True)
    dpv.mkdir(parents=True)
    (ictv / "Testviridae.md").write_text(
        "# Testviridae\n\n## Host Range\n\nHosts include Solanum lycopersicum.\n\n"
        "## Transmission\n\nTransmitted by the whitefly Bemisia tabaci in a persistent manner.\n",
        encoding="utf-8",
    )
    (dpv / "Test_virus_A.md").write_text(
        "##### Species: Test virus A | Acronym: TVA\n\n# Test virus A\n\n"
        "## Host Range and Symptomatology\n\nLeaves show mosaic and yellowing.\n",
        encoding="utf-8",
    )
    (base / "databases" / "viroiddb.json").write_text(
        json.dumps({"v1": {"species": "Potato spindle tuber viroid", "host": "potato"}}),
        encoding="utf-8",
    )


@pytest.fixture
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    base = tmp_path / "kb"
    _write_minimal_kb(base)
    kb = PlantVirusKnowledgeBase()
    kb.load_all(str(base))

    monkeypatch.setattr(api_server, "kb", kb)
    monkeypatch.setattr(api_server, "CHAT_DB", tmp_path / "chats.db")
    # No key → the KB path stops before the HTTP call, no network in tests.
    monkeypatch.setattr(api_server, "_load_env", lambda: {})
    # Structured tools talk to the API gateway; tests that exercise them
    # monkeypatch _api_get explicitly instead of hitting a live service.
    monkeypatch.setattr(api_server, "TOOLS_ENABLED", False)

    return api_server.app.test_client()


def test_meta_route_answers_stats_without_llm(client) -> None:
    resp = client.post("/query", json={"query": "数据库有多少病毒"})
    payload = resp.get_json()

    assert resp.status_code == 200
    assert payload["route"] == "meta"
    assert payload["sources"] == []
    assert "3" in payload["answer"]  # 3 docs in the fixture KB
    assert payload["citation_valid"] is True


def test_identity_route_is_meta(client) -> None:
    payload = client.post("/query", json={"query": "你是谁"}).get_json()

    assert payload["route"] == "meta"
    assert "植物病毒" in payload["answer"]


def test_kb_route_returns_evidence_and_citation_contract(client) -> None:
    payload = client.post("/query", json={"query": "whitefly transmission"}).get_json()

    assert payload["route"] == "kb"
    assert payload["fragments"]
    assert payload["evidence"]["coverage"] is not None
    assert payload["evidence"]["weak"] is False
    assert payload["citation_valid"] is True
    # Fragments carry the section they came from.
    assert any("Section:" in f for f in payload["fragments"])


def test_kb_route_flags_weak_evidence(client) -> None:
    payload = client.post(
        "/query", json={"query": "economic losses of PVY in Brazil 2018"}
    ).get_json()

    assert payload["route"] == "kb"
    assert payload["evidence"]["weak"] is True


def test_stats_endpoint_is_cached_and_complete(client) -> None:
    payload = client.get("/stats").get_json()

    assert payload["total_docs"] == 3
    assert payload["passages"] >= 3
    assert set(payload["sources"]) == {"ICTV", "DPV", "ViroidDB"}


def test_kb_route_exposes_measured_trace(client) -> None:
    payload = client.post("/query", json={"query": "whitefly transmission"}).get_json()

    steps = [s["step"] for s in payload["trace"]]
    assert steps[0] == "received"
    assert "retrieval" in steps
    assert "evidence" in steps
    assert payload["elapsed_ms"] >= 0
    # Every displayed step is a real pipeline stage, not a decorative string.
    assert all(s.get("label") for s in payload["trace"])


def test_stream_route_emits_steps_and_done(client) -> None:
    resp = client.post("/query/stream", json={"query": "whitefly transmission"})

    assert resp.status_code == 200
    assert resp.mimetype == "text/event-stream"
    body = resp.data.decode("utf-8")
    assert "event: step" in body
    assert '"step": "retrieval"' in body
    assert "event: done" in body
    assert '"route": "kb"' in body


def test_paper_struct_builds_literature_card_fields() -> None:
    result = {
        "source": "Papers",
        "title": "Chalcone synthase in cucumber",
        "text": (
            "Journal: IJMS\nVirus: Cucumber mosaic virus\nHost: Cucumis sativus\n"
            "First author: Zhang\n\nAbstract text here."
        ),
        "doi": "10.3390/ijms22031494",
        "pmid": "",
        "year": "2021",
        "ref": 4,
    }
    lit = api_server._build_literature([result])

    assert len(lit) == 1
    assert lit[0]["ref"] == 1  # citation number = position in the retrieved list
    assert lit[0]["journal"] == "IJMS"
    assert lit[0]["virus"] == "Cucumber mosaic virus"
    assert lit[0]["abstract"].startswith("Abstract text")
    assert lit[0]["url"] == "https://doi.org/10.3390/ijms22031494"


def test_literature_dedupes_papers_by_doi() -> None:
    first = {
        "source": "Papers", "title": "Paper A",
        "text": "Journal: J\n\nAbstract.", "doi": "10.1/x", "year": "2020", "ref": 2,
    }
    second = dict(first, ref=5, title="Paper A (duplicate fragment)")

    lit = api_server._build_literature([first, second])

    assert len(lit) == 1
    assert lit[0]["ref"] == 1  # first occurrence keeps the lower citation number


def test_query_generates_answer_with_reasoning_and_citations(client, monkeypatch) -> None:
    monkeypatch.setattr(api_server, "_load_env", lambda: {"AI_API_KEY": "test-key"})

    class FakeResp:
        def raise_for_status(self):
            pass

        def json(self):
            return {"choices": [{"message": {
                "content": "Whitefly transmission is persistent [1].",
                "reasoning_content": "checked the transmission section",
            }}]}

    monkeypatch.setattr("requests.post", lambda *a, **k: FakeResp())
    payload = client.post("/query", json={"query": "whitefly transmission"}).get_json()

    assert payload["answer"].startswith("Whitefly")
    assert payload["reasoning"] == "checked the transmission section"
    steps = [s["step"] for s in payload["trace"]]
    assert "generate" in steps
    assert "reasoning" in steps
    assert "citations" in steps
    assert payload["citation_valid"] is True


def test_stream_generates_deltas_with_injected_llm(client, monkeypatch) -> None:
    monkeypatch.setattr(api_server, "_load_env", lambda: {"AI_API_KEY": "test-key"})

    def fake_iter(api_url, api_key, model, msgs):
        yield ("reasoning", "checking")
        yield ("content", "Whitefly transmission is persistent [1].")

    monkeypatch.setattr(api_server, "_iter_llm", fake_iter)
    resp = client.post("/query/stream", json={"query": "whitefly transmission"})
    body = resp.data.decode("utf-8")

    assert resp.status_code == 200
    assert "event: reasoning" in body
    assert "event: delta" in body
    assert "Whitefly transmission is persistent [1]." in body
    assert "event: done" in body
    assert '"citation_valid": true' in body


def test_stream_meta_route_short_circuits(client) -> None:
    resp = client.post("/query/stream", json={"query": "数据库有多少病毒"})
    body = resp.data.decode("utf-8")

    assert resp.status_code == 200
    assert '"route": "meta"' in body
    assert '"step": "shortcut"' in body
    assert "event: done" in body


TOOL_FIXTURES = {
    "search": {"data": [{
        "t": "virus", "n": "Test virus A", "s": "Testviridae · Testvirus · 2 ref / 20 seqs",
        "u": "/explorer/?profile=Testvirus%20A", "a": ["TVA"],
        "c": {"ref": 2, "full": 20, "primers": 4, "structures": 2, "papers": 3},
        "x": {"primers": "/primers/search?q=Test%20virus%20A"},
    }]},
    "primers/catalog": {"meta": {"total": 4}, "data": [{
        "Species": "Test virus A", "Pair_ID": "P00001", "Type": "qPCR",
        "Fwd_Seq": "ACGTACGT", "Rev_Seq": "TGCATGCA",
        "Fwd_Tm": 60.0, "Rev_Tm": 59.8, "Product": 101,
        "GC_Fwd": 50.0, "GC_Rev": 50.0, "Method": "Primer3_qPCR",
    }]},
    "structures/rvpsd.proteins": {"meta": {"total": 2}, "data": [{
        "acc": "AAA111.1", "species": "Test virus A", "product": "coat protein",
        "plddt": 91.2, "host": "Test plant",
    }]},
    "structures/uniprot/proteins": {"meta": {"total": 1}, "data": [{
        "accession": "P00001", "entry": "CAPS_TEST", "organism": "Test virus A",
        "length": 220,
    }]},
    "literature/curated": {"meta": {"total": 1}, "data": [{
        "pmid": 12345, "doi": "10.1000/test", "title": "A test paper on Test virus A",
        "abstract": "Test virus A was detected by qPCR.", "journal": "Test Journal",
        "year": 2025, "first_author": "Zhang", "virus_name": "Test virus A",
        "host_plant": "Test plant",
    }]},
}


def test_plan_tools_detects_profile_primers_structures_literature(monkeypatch) -> None:
    monkeypatch.setattr(api_server, "TOOLS_ENABLED", True)
    results = [{"source": "DPV", "title": "Cucumber mosaic virus"}]
    L = lambda en, zh: en

    entity, plan, note = api_server._plan_tools(
        "qPCR primers and protein structure of cucumber mosaic virus", results, L)

    assert entity == "Cucumber mosaic virus"
    assert plan == ["virus_profile", "primers", "structures", "literature"]
    assert note == ""


def test_plan_tools_skips_family_titles(monkeypatch) -> None:
    monkeypatch.setattr(api_server, "TOOLS_ENABLED", True)
    results = [{"source": "ICTV", "title": "Potyviridae"}]
    L = lambda en, zh: en

    entity, plan, note = api_server._plan_tools("Potyviridae host range", results, L)

    assert entity is None
    assert plan == []
    assert "No virus entity" in note


def test_merge_tool_outputs_numbers_fragments_and_builds_cards() -> None:
    fragments = ["[1] [DPV] Existing\nkb text"]
    tool_data = {
        "virus_profile": {
            "name": "Test virus A", "summary": "Testviridae · Testvirus",
            "counts": {"primers": 4, "structures": 2}, "url": "/explorer/?profile=TVA",
            "links": {"primers": "/primers/search?q=TVA"},
        },
        "primers": {"items": TOOL_FIXTURES["primers/catalog"]["data"],
                    "total": 4, "url": "/primers/search?q=TVA"},
        "structures": {"items": TOOL_FIXTURES["structures/rvpsd.proteins"]["data"],
                       "total": 2, "uniprot_total": 1,
                       "uniprot": TOOL_FIXTURES["structures/uniprot/proteins"]["data"],
                       "url": "/structures3d/"},
        "literature": {"items": TOOL_FIXTURES["literature/curated"]["data"],
                       "total": 1, "url": "/literature/?search=TVA"},
    }

    sources, literature, cards = api_server._merge_tool_outputs(fragments, tool_data)

    assert len(fragments) == 6  # KB + profile + primer + structure + UniProt + paper
    assert [s["ref"] for s in sources] == [2, 3, 4, 5, 6]
    assert [s["source"] for s in sources] == [
        "Virus Profile", "Primers", "Structure", "Structure", "Literature"]
    assert literature[0]["ref"] == 6
    assert literature[0]["doi"] == "10.1000/test"
    assert [c["kind"] for c in cards] == ["profile", "primers", "structures"]


def test_query_route_runs_structured_tools(client, monkeypatch) -> None:
    monkeypatch.setattr(api_server, "TOOLS_ENABLED", True)
    monkeypatch.setattr(api_server, "_load_env", lambda: {"AI_API_KEY": "test-key"})

    def fake_api(path, params=None, timeout=None):
        return TOOL_FIXTURES[path]

    class FakeResp:
        def raise_for_status(self):
            pass

        def json(self):
            return {"choices": [{"message": {
                "content": "Test virus A has qPCR primers [1][2] and a coat protein model [3].",
                "reasoning_content": "",
            }}]}

    monkeypatch.setattr(api_server, "_api_get", fake_api)
    monkeypatch.setattr("requests.post", lambda *a, **k: FakeResp())

    payload = client.post(
        "/query", json={"query": "mosaic yellowing primers and structure of Test virus A"}
    ).get_json()

    assert payload["route"] == "kb"
    steps = [s["step"] for s in payload["trace"]]
    assert "tool_plan" in steps
    for name in ("tool_virus_profile", "tool_primers", "tool_structures", "tool_literature"):
        assert name in steps
    assert [c["kind"] for c in payload["tool_cards"]] == ["profile", "primers", "structures"]
    assert payload["literature"][0]["doi"] == "10.1000/test"
    assert {s["source"] for s in payload["sources"]} >= {
        "Virus Profile", "Primers", "Structure", "Literature"}
    assert len(payload["fragments"]) > 1
    assert payload["citation_valid"] is True
    assert payload["evidence"]["tool_fragments"] >= 2


def test_query_route_tool_failure_is_non_fatal(client, monkeypatch) -> None:
    monkeypatch.setattr(api_server, "TOOLS_ENABLED", True)
    monkeypatch.setattr(api_server, "_load_env", lambda: {"AI_API_KEY": "test-key"})

    def down(path, params=None, timeout=None):
        raise ConnectionError("gateway down")

    class FakeResp:
        def raise_for_status(self):
            pass

        def json(self):
            return {"choices": [{"message": {
                "content": "Knowledge-base answer only [1].", "reasoning_content": ""}}]}

    monkeypatch.setattr(api_server, "_api_get", down)
    monkeypatch.setattr("requests.post", lambda *a, **k: FakeResp())

    payload = client.post(
        "/query", json={"query": "mosaic yellowing primers of Test virus A"}
    ).get_json()

    assert payload["route"] == "kb"
    warn = [s for s in payload["trace"] if s.get("step") == "tool_virus_profile"]
    assert warn and warn[-1]["status"] == "warn"
    assert payload["tool_cards"] == []
    assert payload["answer"].startswith("Knowledge-base answer")


def test_stream_route_runs_tools_with_injected_llm(client, monkeypatch) -> None:
    monkeypatch.setattr(api_server, "TOOLS_ENABLED", True)
    monkeypatch.setattr(api_server, "_load_env", lambda: {"AI_API_KEY": "test-key"})
    monkeypatch.setattr(api_server, "_api_get",
                        lambda path, params=None, timeout=None: TOOL_FIXTURES[path])

    def fake_iter(api_url, api_key, model, msgs):
        yield ("content", "Test virus A qPCR primer P00001 [1].")

    monkeypatch.setattr(api_server, "_iter_llm", fake_iter)
    resp = client.post(
        "/query/stream",
        json={"query": "mosaic yellowing primers of Test virus A"},
    )
    body = resp.data.decode("utf-8")

    assert resp.status_code == 200
    assert '"step": "tool_plan"' in body
    assert '"step": "tool_primers"' in body
    assert '"step": "tool_literature"' in body
    assert '"tool_cards":' in body
    assert '"kind": "primers"' in body
    assert "event: done" in body
