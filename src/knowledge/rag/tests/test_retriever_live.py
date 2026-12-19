"""Tests for the live (port 5002) BM25 retriever's 2026-10-24 changes.

Covers:
  * section-aware passage splitting (parent-context stand-in);
  * the META router that answers corpus/identity questions without an LLM;
  * the pre-generation evidence-strength signal;
  * end-to-end section propagation through ``search()``.

No Flask, no network: ``retriever.py`` is dependency-free on purpose.
"""

import json
from pathlib import Path

import pytest

from retriever import (
    PlantVirusKnowledgeBase,
    _split_passages,
    _split_passages_with_sections,
    classify_meta_query,
    evidence_strength,
    format_kb_stats,
    identity_answer,
)


def test_split_passages_tags_each_passage_with_its_heading() -> None:
    text = (
        "# Test virus\n\n"
        "## Host Range\n\n"
        "The host range includes tomato and pepper.\n\n"
        "## Transmission\n\n"
        "Transmitted by the whitefly Bemisia tabaci in a persistent manner."
    )
    passages = _split_passages_with_sections(text)

    assert [p["section"] for p in passages] == ["Test virus", "Host Range", "Transmission"]
    assert "tomato" in passages[1]["text"]
    assert "whitefly" in passages[2]["text"]


def test_split_passages_without_headings_has_empty_section() -> None:
    passages = _split_passages_with_sections("Line one.\n\nLine two.")

    assert passages == [{"text": "Line one.\n\nLine two.", "section": ""}]


def test_split_passages_wrapper_stays_string_compatible() -> None:
    assert _split_passages("Plain text.") == ["Plain text."]
    assert _split_passages("") == []


@pytest.mark.parametrize(
    "query,expected",
    [
        ("数据库有多少病毒", "stats"),
        ("知识库一共收录多少篇文献", "stats"),
        ("How many virus species are in the database?", "stats"),
        ("what is the corpus size", "stats"),
        ("你是谁", "identity"),
        ("which model are you", "identity"),
        # Content questions must NOT be swallowed by the meta route.
        ("TMV 基因组有多少个 ORF", None),
        ("What is the host range of cucumber mosaic virus?", None),
        ("How is TYLCV transmitted?", None),
    ],
)
def test_classify_meta_query(query: str, expected: str | None) -> None:
    assert classify_meta_query(query) == expected


def test_format_kb_stats_reports_live_counts() -> None:
    stats = {
        "total_docs": 12,
        "passages": 34,
        "sources": {"ICTV": 5, "DPV": 7},
        "loaded": True,
    }

    zh = format_kb_stats(stats, "zh")
    assert "12" in zh and "34" in zh and "ICTV" in zh

    en = format_kb_stats(stats, "en")
    assert "12 documents" in en and "34 retrieval passages" in en


def test_identity_answer_is_bilingual() -> None:
    assert "植物病毒" in identity_answer("zh")
    assert "plant virus" in identity_answer("en")


def test_evidence_strength_strong_when_all_terms_present() -> None:
    results = [{"text": "Whitefly transmission of tomato yellow leaf curl virus."}]
    strength = evidence_strength("whitefly transmission", results)

    assert strength["coverage"] == 1.0
    assert strength["weak"] is False
    assert strength["missing_terms"] == []


def test_evidence_strength_weak_when_only_one_term_matches() -> None:
    results = [{"text": "Potato virus Y (PVY) genome organisation and phylogeny."}]
    strength = evidence_strength("economic losses of PVY in Brazil 2018", results)

    assert strength["weak"] is True
    assert "pvy" in strength["matched_terms"]
    assert "brazil" in strength["missing_terms"]


def test_evidence_strength_unscoreable_query_is_unknown_not_weak() -> None:
    strength = evidence_strength("这是什么", [])

    assert strength["coverage"] is None
    assert strength["weak"] is False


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
        "##### Family: Testviridae\n\n##### Genus: Testvirus\n\n"
        "##### Species: Test virus A | Acronym: TVA\n\n# Test virus A\n\n"
        "## Host Range and Symptomatology\n\nLeaves show mosaic and yellowing.\n",
        encoding="utf-8",
    )
    (base / "databases" / "viroiddb.json").write_text(
        json.dumps({"v1": {"species": "Potato spindle tuber viroid", "host": "potato"}}),
        encoding="utf-8",
    )


def test_search_returns_section_and_coverage(tmp_path: Path) -> None:
    base = tmp_path / "kb"
    _write_minimal_kb(base)

    kb = PlantVirusKnowledgeBase()
    kb.load_all(str(base))
    results = kb.search("whitefly transmission", top_k=3)

    assert results
    top = results[0]
    assert top["source"] == "ICTV"
    assert top["section"] == "Transmission"
    assert 0.0 < top["coverage"] <= 1.0
    assert kb.stats()["total_docs"] == 3


def test_meta_route_stats_counts_are_cached(tmp_path: Path) -> None:
    base = tmp_path / "kb"
    _write_minimal_kb(base)
    kb = PlantVirusKnowledgeBase()
    kb.load_all(str(base))

    assert kb.stats() is kb.stats()  # same object → no per-request recompute
    assert set(kb.stats()["sources"]) == {"ICTV", "DPV", "ViroidDB"}
