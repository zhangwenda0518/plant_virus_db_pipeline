# -*- coding: utf-8 -*-
"""Offline tests for the compact answer prompt / evidence wording / citations."""

import answer_prompt as ap


def test_compact_prompt_is_answer_first_and_preserves_citation_contract():
    p = ap.SYS_PROMPT_COMPACT
    assert "answer-first" in p
    assert "ONLY" in p
    assert "150-450 words" in p
    assert "Not found in the retrieved fragments:" in p
    assert "Never combine facts from two different notifications" in p
    assert "Relevant information was not found in the database." in p
    assert "数据库中暂未找到与该问题直接相关的结论。" in p
    # Old prompt is kept for rollback and is distinct.
    assert ap.SYS_PROMPT_LEGACY != p
    assert "400-900 words" in ap.SYS_PROMPT_LEGACY


def test_evidence_notes_are_answer_first_and_legacy_rollback_works():
    hard = ap.get_evidence_note("hard", style="compact")
    soft = ap.get_evidence_note("soft", style="compact")
    assert "Not found in the retrieved fragments:" in hard
    assert "Not found in the retrieved fragments:" in soft
    assert "Do not answer from adjacent or tangential facts" not in hard

    legacy_hard = ap.get_evidence_note("hard", style="legacy")
    legacy_soft = ap.get_evidence_note("soft", style="legacy")
    assert "EVIDENCE WARNING" in legacy_hard
    assert "EVIDENCE WARNING" not in legacy_soft
    assert legacy_hard != hard

    assert ap.get_system_prompt(style="legacy") == ap.SYS_PROMPT_LEGACY
    assert ap.get_system_prompt(style="compact") == ap.SYS_PROMPT_COMPACT


def test_citation_report_variants():
    assert ap.citation_report("See [1], [2] and [2].", 2) == {"cited": [1, 2], "invalid": []}
    assert ap.citation_report("Out of range [3] and [0].", 2) == {
        "cited": [0, 3], "invalid": [0, 3]}
    assert ap.citation_report("[999]", None) == {"cited": [999], "invalid": [999]}
