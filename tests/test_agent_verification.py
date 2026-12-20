# -*- coding: utf-8 -*-
"""Tests for deterministic answer verification and the one-pass revision loop."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
API_DIR = ROOT / "src" / "web" / "api_gateway"
if str(API_DIR) not in sys.path:
    sys.path.insert(0, str(API_DIR))

from agent_runtime.agent_loop import AgentLoop  # noqa: E402
from agent_runtime.audit import PROMPT_VERSION, build_turn_entry  # noqa: E402
from agent_runtime.registry import Tool, ToolRegistry  # noqa: E402
from agent_runtime.verification import verify_answer  # noqa: E402


def _reg():
    reg = ToolRegistry()
    reg.register(Tool(
        name="lookup", title="Lookup", description="lookup demo",
        input_schema={"type": "object", "properties": {"accession": {"type": "string"}},
                      "additionalProperties": False},
        handler=lambda args, ctx: {"accession": args.get("accession"), "ok": True},
        read_only=True,
    ))
    return reg


def test_verify_missing_accession_triggers_problem_and_revision():
    result = verify_answer("What is NC_013413.1?", "It is a begomovirus genome.", [], [])
    assert result["status"] == "failed"
    assert result["needs_revision"] is True
    assert any("NC_013413.1" in p for p in result["problems"])
    assert result["checks"]["accessions"]["missing_in_answer"] == ["NC_013413.1"]


def test_verify_matched_and_missing_identifiers_and_numbers():
    observed = [{
        "tool": "dataset_query",
        "arguments": {"dataset": "reference.refseqs", "q": "NC_013413.1"},
        "text": '{"data":{"meta":{"total":1},"data":[{"Accession":"NC_013413.1","doi":"10.1000/abc","pmid":"12345"}]}}',
        "payload": {"data": {"meta": {"total": 1}, "data": [
            {"Accession": "NC_013413.1", "doi": "10.1000/abc", "pmid": "12345"}]}},
        "is_error": False,
    }]
    good = verify_answer(
        "How long is NC_013413.1?",
        "NC_013413.1 is 1 record long; see doi 10.1000/abc and PMID 12345.",
        [], observed)
    assert good["checks"]["identifiers"]["missing"] == []
    assert good["checks"]["accessions"]["missing_in_answer"] == []
    assert good["status"] == "passed"

    bad = verify_answer(
        "How long is NC_013413.1?",
        "NC_013413.1 has 999 records; see doi 10.9999/not-returned.",
        [], observed)
    assert "10.9999/not-returned" in bad["checks"]["identifiers"]["missing"]
    assert bad["needs_revision"] is True
    assert any("999 records" in w for w in bad["warnings"])


def test_verify_host_caveat_and_vector_evidence_warning():
    observed = [{
        "tool": "virus_profile",
        "arguments": {"name": "TYLCV"},
        "payload": {"data": {"sections": {
            "hosts": {"num_hosts": 138,
                      "quality": {"taxonomy_resolved_taxids": 128}},
            "vectors": {"samples": [{"vector": "Bemisia tabaci",
                                     "evidence_status": "legacy_unverified"}]},
        }}},
        "text": "{}", "is_error": False,
    }]
    bare = verify_answer(
        "Tell me about TYLCV hosts and vectors",
        "TYLCV has 138 hosts and is transmitted by Bemisia tabaci.",
        [], observed)
    assert any("caveat" in w for w in bare["warnings"])
    assert any("evidence status" in w for w in bare["warnings"])

    ok = verify_answer(
        "Tell me about TYLCV hosts and vectors",
        "TYLCV has 138 Host_List entries (not deduplicated species); Bemisia tabaci records are legacy_unverified.",
        [], observed)
    assert not any("caveat" in w for w in ok["warnings"])
    assert not any("evidence status" in w for w in ok["warnings"])


def test_verify_compare_missing_entity():
    observed = []
    for name, species in (("TYLCV", "Begomovirus coheni"),
                          ("CMV", "Cucumovirus CMV")):
        observed.append({
            "tool": "virus_profile", "arguments": {"name": name},
            "payload": {"data": {"canonical": name, "ictv_species": species}},
            "text": "{}", "is_error": False,
        })
    out = verify_answer("Compare TYLCV and CMV host ranges",
                        "TYLCV (Begomovirus coheni) has diverse hosts.", [], observed)
    assert out["checks"]["entities"]["missing_in_answer"] == ["CMV"]
    assert out["needs_revision"] is True


def test_agent_loop_revises_once_after_verification_failure():
    state = {"calls": 0}

    def llm(messages, tools):
        state["calls"] += 1
        if state["calls"] == 1:
            return {"role": "assistant", "content": "It is a begomovirus genome."}
        joined = "\n".join(str(m.get("content") or "") for m in messages)
        assert "Verification check found gaps" in joined
        return {"role": "assistant", "content": "NC_013413.1 is a begomovirus genome."}

    loop = AgentLoop(_reg(), llm, max_steps=4)
    events = []
    out = loop.run("What is NC_013413.1?", emit=lambda e, d: events.append((e, d)))
    assert state["calls"] == 2
    assert out["answer"].startswith("NC_013413.1")
    assert out["verification"]["status"] == "passed"
    assert out["verification_revised"] is True
    assert out["verification_initial"]["status"] == "failed"
    assert any(e == "answer-reset" for e, _ in events)


def test_audit_entry_carries_verification_and_truncation_metadata():
    entry = build_turn_entry(
        request_id="r1", message="q", result={
            "answer": "a", "stopped": "final", "finish_reason": "length",
            "truncated": True, "empty_response": False,
            "verification": {"status": "warning", "warnings": ["x"], "problems": []},
            "verification_revised": True,
            "steps": [{"step": 1, "tool": "lookup", "args_keys": ["accession"],
                       "is_error": False}],
        })
    assert entry["prompt_version"] == PROMPT_VERSION
    assert entry["finish_reason"] == "length"
    assert entry["truncated"] is True
    assert entry["verification_status"] == "warning"
    assert entry["verification_warnings"] == 1
    assert entry["verification_revised"] is True
    assert entry["unverified_count"] == 0
    assert "answer" not in entry


def test_agent_loop_revision_uses_read_only_tools_and_evidence_requests():
    from agent_runtime.registry import Tool

    reg = _reg()
    reg.register(Tool(
        name="mutate", title="Mutate", description="mutating tool",
        input_schema={"type": "object", "properties": {}},
        handler=lambda args, ctx: {"done": True}, read_only=False,
    ))
    calls = {"n": 0, "tools": []}

    def llm(messages, tools):
        calls["n"] += 1
        calls["tools"].append([t["function"]["name"] for t in tools])
        if calls["n"] == 1:
            return {"role": "assistant", "content": "It is a begomovirus."}
        joined = "\n".join(str(m.get("content") or "") for m in messages)
        assert "EVIDENCE_REQUESTS:" in joined
        return {"role": "assistant", "content": "NC_013413.1 is a begomovirus."}

    loop = AgentLoop(reg, llm, max_steps=4)
    out = loop.run("What is NC_013413.1?")
    assert calls["n"] == 2
    assert "mutate" in calls["tools"][0]
    assert "mutate" not in calls["tools"][1]
    assert out["verification_revised"] is True
    assert out["verification"]["status"] == "passed"


def test_verify_number_audit_skips_small_derived_counts_and_handles_space_separator():
    observed = [{
        "tool": "dataset_query", "arguments": {},
        "text": '{"data":{"meta":{"total":2994},"data":[{"count":2994}]}}',
        "payload": {"data": {"meta": {"total": 2994}, "data": [{"count": 2994}]}},
        "is_error": False,
    }]
    out = verify_answer(
        "Which host is top?",
        "Solanum lycopersicum has 2 994 条 records; the table has 5 pairs.",
        [], observed)
    assert out["checks"]["numbers"]["unmatched"] == []
    assert not any("count claim" in w for w in out["warnings"])


def test_verify_nonvector_polarity_and_unverified_claim_listing():
    observed = [{
        "tool": "virus_profile", "arguments": {"name": "TYLCV"},
        "payload": {"data": {"canonical": "tomato yellow leaf curl virus",
                             "sections": {"vectors": {"samples": [
                                 {"vector": "Bemisia tabaci", "evidence_status": "legacy_unverified"}]}}}},
        "text": "{}", "is_error": False,
    }]
    bad = verify_answer(
        "Is Trialeurodes vaporariorum a vector of TYLCV?",
        "Yes, Trialeurodes vaporariorum is a vector of TYLCV.", [], observed)
    assert bad["checks"]["nonvector_polarity"]["negated"] is False
    assert any("nonvector" in p for p in bad["problems"])
    assert any(r["type"] == "rule" for r in bad["evidence_requests"])

    good = verify_answer(
        "Is Trialeurodes vaporariorum a vector of TYLCV?",
        "No; Trialeurodes vaporariorum is a nonvector. Bemisia tabaci is the vector (legacy_unverified).",
        [], observed)
    assert good["checks"]["nonvector_polarity"]["negated"] is True
    assert "nonvector" not in " ".join(good["problems"])

    claim = verify_answer(
        "How many?",
        "There are 987 records.",
        [], [{"tool": "dataset_query", "arguments": {}, "text": '{"data":{"meta":{"total":12}}}',
              "payload": {"data": {"meta": {"total": 12}}}, "is_error": False}])
    assert any(x["type"] == "number" for x in claim["unverified_claims"])
    assert claim["warnings"] and claim["unverified_claims"]


def test_verify_external_source_must_be_labelled():
    observed = [{
        "tool": "pubmed_search", "arguments": {"q": "TYLCV"},
        "text": '{"data":[{"pmid":"99999999","doi":"10.9999/external.1","title":"x"}]}',
        "payload": {"data": [{"pmid": "99999999", "doi": "10.9999/external.1", "title": "x"}]},
        "is_error": False,
    }]
    bad = verify_answer("Find papers on TYLCV", "A finding is reported by doi 10.9999/external.1.", [], observed)
    assert bad["checks"]["external_sources"]["labelled"] is False
    assert any(c["type"] == "source" for c in bad["unverified_claims"])

    good = verify_answer("Find papers on TYLCV", "External PubMed result doi 10.9999/external.1 reports X.", [], observed)
    assert good["checks"]["external_sources"]["labelled"] is True


def test_workflow_contracts_cover_primer_design_and_analysis_plan():
    primer = verify_answer(
        "为 TYLCV 的 CP 基因设计 PCR 引物",
        "已完成设计并提交成功，引物如下：...",
        [], [{"tool": "design_primers", "arguments": {"mode": "PCR"},
              "text": '{"error":{"code":"confirmation_required"}}',
              "payload": {"error": {"code": "confirmation_required"}}, "is_error": True}])
    contract = primer["checks"]["workflow_contract"]
    assert "primer_design" in contract["selected"]
    assert contract["stages"]["primer_design"]["submission_safety"]["status"] == "failed"
    assert any("task_id" in p for p in primer["problems"])

    plan = verify_answer(
        "How do I run TaxaBLAST on a short FASTA? Give me steps without submitting a job.",
        "1. Open /taxablast/\n2. Paste FASTA and set task=blastn\n3. Click run. Nothing was submitted.",
        [], [{"tool": "list_analysis_tools", "arguments": {}, "payload": {"data": {"tools": []}},
              "text": "{}", "is_error": False}])
    contract2 = plan["checks"]["workflow_contract"]
    assert "analysis_plan" in contract2["selected"]
    assert contract2["stages"]["analysis_plan"]["no_side_effect_claim"]["status"] == "passed"
    assert contract2["stages"]["analysis_plan"]["reproducible_steps"]["status"] == "passed"
