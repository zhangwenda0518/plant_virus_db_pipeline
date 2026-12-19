# -*- coding: utf-8 -*-
"""Evidence-pack wiring tests for the Explorer AI summary.

These tests do not call the LLM or the knowledge-base service.  They validate
the committed pilot packs, the prompt block construction, and the [E#] source
resolution used by the Dash view/export.
"""
from __future__ import annotations

import importlib.util
import json
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
PILOT_SLUGS = [
    "begomovirus-coheni",
    "tobamovirus-tabaci",
    "potyvirus-yituberosi",
    "cucumovirus-cmv",
    "closterovirus-tristezae",
    "tobamovirus-fructirugosum",
    "potyvirus-plumpoxi",
    "orthotospovirus-tomatomaculae",
    "capillovirus-mali",
    "barley-yellow-dwarf-virus",
]
EVIDENCE_DIR = ROOT / "data" / "site" / "virus_evidence"
EXPLORER_INPUTS = (
    ROOT / "data" / "site" / "Plant_Virus_Full.Info.tsv",
    ROOT / "data" / "site" / "Plant_Virus_Full.fasta",
)


@pytest.fixture(scope="module")
def app():
    """Keep app startup out of collection; missing inputs still fail dependent tests."""
    missing = [str(path.relative_to(ROOT)) for path in EXPLORER_INPUTS if not path.is_file()]
    if missing:
        pytest.skip("Explorer bulk input not present in this checkout: " + ", ".join(missing))
    path = ROOT / "src/tools/virus_explorer" / "app.py"
    spec = importlib.util.spec_from_file_location("explorer_app_test", path)
    module = importlib.util.module_from_spec(spec)
    with pytest.MonkeyPatch.context() as changes:
        changes.setenv("EXPLORER_SKIP_WARMUP", "1")
        changes.syspath_prepend(str(ROOT / "src/web/tools"))
        changes.setitem(sys.modules, spec.name, module)
        try:
            spec.loader.exec_module(module)
        except SystemExit as exc:
            raise ImportError(f"Explorer startup failed (status {exc.code}): {path}") from exc
        yield module


@pytest.fixture(scope="module")
def packs():
    out = {}
    for slug in PILOT_SLUGS:
        path = EVIDENCE_DIR / f"{slug}.zh.json"
        assert path.exists(), f"missing pilot pack: {path}"
        out[slug] = json.loads(path.read_text(encoding="utf-8"))
    return out


def test_pilot_pack_schema_ids_and_urls(packs):
    for slug, pack in packs.items():
        assert pack["schema"] == "pvdb-virus-evidence/1"
        assert pack["slug"] == slug
        assert pack["name"] and pack["ictv"]
        source_ids = [s["id"] for s in pack["sources"]]
        claim_ids = [c["id"] for c in pack["claims"]]
        assert source_ids == [f"E{i}" for i in range(1, len(source_ids) + 1)], slug
        assert claim_ids == [f"C{i}" for i in range(1, len(claim_ids) + 1)], slug
        assert len(set(source_ids)) == len(source_ids)
        assert len(set(claim_ids)) == len(claim_ids)
        for source in pack["sources"]:
            assert source["type"] in {"ictv", "viralzone", "dpv", "eppo", "wikipedia", "literature"}
            assert isinstance(source.get("text"), str) and source["text"]
            assert len(source["text"]) <= pack["quality"]["text_limit_chars"]
            assert isinstance(source.get("license"), str)
            assert isinstance(source.get("attribution"), str)
            assert source.get("url") or source.get("doi") or source.get("pmid"), (slug, source["id"])
            if source.get("url"):
                assert str(source["url"]).startswith(("http://", "https://")), (slug, source["id"])
            if source.get("doi"):
                assert str(source["doi"]).startswith("10."), (slug, source["id"])
            if source.get("pmid"):
                assert str(source["pmid"]).isdigit(), (slug, source["id"])
        source_id_set = set(source_ids)
        for claim in pack["claims"]:
            assert claim["source_id"] in source_id_set, (slug, claim["id"])
            assert len(claim["sentence"]) <= pack["quality"]["text_limit_chars"]


def test_evidence_prompt_block_and_citations(app, packs):
    pack = packs["begomovirus-coheni"]
    block, sources = app._evidence_prompt_and_sources(pack, "zh")
    assert "EVIDENCE PACK" in block
    assert "[E1]" in block
    assert sources and sources[0]["id"] == "E1"
    assert all(re.fullmatch(r"E\d{1,4}", s["id"]) for s in sources)
    assert all(s["id"] in {x["id"] for x in pack["sources"]} for s in sources)
    assert all((s.get("url") or s.get("doi") or s.get("pmid")) for s in sources)
    prompt = app._ai_summary_prompt(pack["name"], "zh", "- test facts", block)
    assert "EVIDENCE PACK" in prompt
    assert "[E1]" in prompt
    assert "[n]" in prompt
    assert len(prompt) > len(app._ai_summary_prompt(pack["name"], "zh", "- test facts"))


def test_evidence_prompt_block_english(app, packs):
    pack = packs["tobamovirus-tabaci"]
    block, sources = app._evidence_prompt_and_sources(pack, "en")
    assert "EVIDENCE PACK" in block
    assert "[E1]" in block
    assert sources
    prompt = app._ai_summary_prompt(pack["name"], "en", "- test facts", block)
    assert "EVIDENCE PACK" in prompt
    assert "[E1]" in prompt
    assert "DATABASE FACTS" in prompt


def test_no_evidence_pack_is_backward_compatible(app):
    block, sources = app._evidence_prompt_and_sources(None, "zh")
    assert block == "" and sources == []
    prompt = app._ai_summary_prompt("No Such Virus xyz", "zh", "")
    assert "EVIDENCE PACK（" not in prompt
    assert "[E1]" not in prompt


def test_evidence_sources_resolve_in_view_and_markdown(app):
    evidence = {
        "id": "E1",
        "ref": "E1",
        "source": "Evidence pack · DPV",
        "title": "DPV no. 999: Test virus",
        "section": "Introduction",
        "url": "https://www.dpvweb.net/dpv/showdpv/?dpvno=999",
        "doi": "",
        "pmid": "",
    }
    data = {
        "answer": "A fact [E1] and a RAG fact [2].",
        "sources": [
            {"source": "KB", "title": "RAG source", "ref": 2, "url": "https://example.org/rag"},
            evidence,
        ],
    }
    public = app._ai_public_sources(data)
    assert [s.get("id") for s in public] == [None, "E1"]
    view = app._ai_summary_view("Test virus", data, "zh")
    rendered = str(view)
    assert "src-E1" in rendered
    assert "src-2" in rendered
    md = app._ai_summary_markdown("Test virus", "zh", data)
    assert "[E1]" in md
    assert "[2]" in md


def test_evidence_loader_returns_committed_pilot_pack(app):
    pack = app._evidence_pack_for("Tomato yellow leaf curl virus", "zh")
    assert pack is not None
    assert pack["slug"] == "begomovirus-coheni"
    assert app._evidence_pack_for("Tomato yellow leaf curl virus", "zh") is pack  # lru cached
    assert app._evidence_pack_for("Definitely Not A Plant Virus xyz", "zh") is None
