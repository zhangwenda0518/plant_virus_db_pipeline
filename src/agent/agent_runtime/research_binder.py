# -*- coding: utf-8 -*-
"""Subtask -> source -> report-section binding for DeepResearch runs.

Given a research goal, an optional list of subtasks (plan) and the evidence
ledger facts, this module deterministically assigns each fact/claim to one
subtask, emits a structured report section per subtask listing its claims and
``[ref]`` sources, reports unbound claims/sources explicitly, and verifies
that every claim in a section resolves to at least one source ref.
"""
from __future__ import annotations

import hashlib
import re
from typing import Any, Dict, Iterable, List, Optional, Tuple


def _terms(text: str) -> List[str]:
    words = re.split(r"[\W_]+", str(text or "").lower())
    out = []
    for w in words:
        if len(w) < 2 and not ("\u4e00" <= w <= "\u9fff"):
            continue
        if w not in out:
            out.append(w)
    return out[:24]


def _key_terms(text: str) -> set:
    low = str(text or "").lower()
    terms = set(_terms(low))
    # also add CJK bigrams for Chinese questions/claims
    cjk = [ch for ch in low if "\u4e00" <= ch <= "\u9fff"]
    for a, b in zip(cjk, cjk[1:]):
        terms.add(a + b)
    return terms


def _slug(text: str, limit: int = 32) -> str:
    raw = re.sub(r"[^A-Za-z0-9_-]+", "-", str(text or "")).strip("-").lower()
    return (raw or "section")[:limit]


def default_plan(goal: str, facts: Iterable[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Deterministic subtasks derived from the fact kinds present."""
    kinds = []
    for fact in facts or []:
        kind = str(fact.get("kind") or fact.get("source") or "evidence").lower()
        if kind not in kinds:
            kinds.append(kind)
    labels = {
        "kb": ("Knowledge base evidence", "Knowledge base findings"),
        "db": ("Local database evidence", "Local database findings"),
        "web": ("Web evidence", "Web evidence"),
        "literature": ("Literature evidence", "Literature findings"),
    }
    subtasks: List[Dict[str, Any]] = []
    for kind in kinds:
        question_prefix, section = labels.get(kind, ("Evidence: " + kind, kind.title() + " findings"))
        subtasks.append({
            "id": "subtask_" + _slug(kind, 20),
            "question": "%s: %s" % (question_prefix, str(goal or "")[:220]),
            "section": section,
            "source_kinds": [kind],
        })
    if not subtasks:
        subtasks.append({
            "id": "subtask_summary",
            "question": "Summarize confirmed evidence for: " + str(goal or "")[:220],
            "section": "Findings",
            "source_kinds": [],
        })
    return subtasks


def normalize_plan(raw_plan: Any, goal: str, facts: Iterable[Dict[str, Any]]) -> List[Dict[str, Any]]:
    if isinstance(raw_plan, list) and raw_plan:
        out: List[Dict[str, Any]] = []
        for idx, item in enumerate(raw_plan[:12]):
            if isinstance(item, str):
                item = {"question": item}
            if not isinstance(item, dict):
                continue
            question = str(item.get("question") or item.get("title") or "").strip()
            if not question:
                continue
            kinds = item.get("source_kinds") or item.get("kinds") or []
            if isinstance(kinds, str):
                kinds = [kinds]
            out.append({
                "id": str(item.get("id") or ("subtask_%d" % (idx + 1)))[:60],
                "question": question[:300],
                "section": str(item.get("section") or item.get("title") or question[:80])[:120],
                "source_kinds": [str(k).lower() for k in kinds if str(k).strip()],
            })
        if out:
            return out
    return default_plan(goal, facts)


def _fact_kind(fact: Dict[str, Any]) -> str:
    return str(fact.get("kind") or fact.get("source") or "evidence").lower()


def _overlap(question: str, fact: Dict[str, Any]) -> int:
    q = _key_terms(question)
    f = _key_terms(" ".join(str(fact.get(k) or "") for k in ("claim", "title", "quote")))
    return len(q & f)


def bind_facts(goal: str, facts: List[Dict[str, Any]],
               raw_plan: Any = None) -> Dict[str, Any]:
    """Bind each fact to a subtask/section deterministically."""
    facts = [f for f in (facts or []) if isinstance(f, dict)]
    plan = normalize_plan(raw_plan, goal, facts)
    sections: List[Dict[str, Any]] = []
    for task in plan:
        sections.append({
            "subtask_id": task["id"], "question": task["question"],
            "section": task["section"], "source_kinds": list(task.get("source_kinds") or []),
            "claims": [], "sources": [], "status": "missing",
        })
    bound_refs: set = set()
    unbound_claims: List[Dict[str, Any]] = []
    # Pass 1: kind match + question-overlap for each fact.
    for fact in facts:
        kind = _fact_kind(fact)
        candidates = [sec for sec in sections
                      if not sec["source_kinds"] or kind in sec["source_kinds"]]
        best = None
        best_score = -1
        for sec in candidates:
            score = _overlap(sec["question"], fact)
            if kind in sec["source_kinds"]:
                score += 2
            if score > best_score:
                best = sec
                best_score = score
        if best is None:
            unbound_claims.append({
                "ref": fact.get("ref"), "claim": fact.get("claim"),
                "reason": "no_subtask_available"})
            continue
        ref = str(fact.get("ref") or "")
        if ref:
            bound_refs.add(ref)
        best["claims"].append({
            "ref": ref, "claim": str(fact.get("claim") or ""),
            "kind": kind, "source_id": str(fact.get("source_id") or ""),
            "title": str(fact.get("title") or ""),
            "url": str(fact.get("url") or ""),
            "doi": str(fact.get("doi") or ""),
            "year": fact.get("year") or "",
            "quote": str(fact.get("quote") or ""),
        })
    # Finalize sources + status per section.
    for sec in sections:
        seen = set()
        for claim in sec["claims"]:
            ref = claim["ref"]
            if ref and ref in seen:
                continue
            if ref:
                seen.add(ref)
            sec["sources"].append({
                "ref": ref, "kind": claim["kind"], "title": claim["title"],
                "url": claim["url"], "doi": claim["doi"], "year": claim["year"]})
        if not sec["claims"]:
            sec["status"] = "missing"
        elif all(c["ref"] for c in sec["claims"]):
            sec["status"] = "supported" if sec["sources"] else "unverified"
        else:
            sec["status"] = "partial"
    assigned_refs = {str(f.get("ref") or "") for f in facts if str(f.get("ref") or "")}
    unbound_sources = sorted(assigned_refs - bound_refs)
    return {
        "plan": plan, "sections": sections,
        "unbound_claims": unbound_claims, "unbound_sources": unbound_sources,
        "bound_claims": sum(len(sec["claims"]) for sec in sections),
        "total_claims": len(facts),
    }


def render_sections(binding: Dict[str, Any], *, zh: bool = False) -> str:
    """Render bound report sections as markdown (claims + per-section sources)."""
    lines: List[str] = []
    for sec in binding.get("sections") or []:
        lines.append("### " + str(sec.get("section") or sec.get("subtask_id")))
        lines.append("")
        if not sec.get("claims"):
            lines.append("- " + ("未找到该子任务的直接证据。" if zh else
                                 "No direct evidence was found for this subtask."))
            lines.append("")
            continue
        for claim in sec["claims"]:
            ref = str(claim.get("ref") or "")
            lines.append("- %s%s" % (str(claim.get("claim") or ""),
                                     (" [%s]" % ref) if ref else ""))
        lines.append("")
        lines.append("**" + ("本节来源" if zh else "Section sources") + "**")
        for src in sec.get("sources") or []:
            bits = ["[%s]" % (src.get("ref") or "-"), str(src.get("title") or src.get("source_id") or "")]
            if src.get("year"):
                bits.append("(%s)" % src["year"])
            if src.get("url"):
                bits.append(str(src["url"]))
            lines.append("- " + " ".join(bits))
        lines.append("")
    unbound = binding.get("unbound_claims") or []
    if unbound:
        lines.append("**" + ("未绑定子任务的证据" if zh else "Unbound evidence") + "**")
        for item in unbound:
            lines.append("- %s [%s]" % (item.get("claim") or "", item.get("ref") or "-"))
        lines.append("")
    return "\n".join(lines).strip()


def verify_binding(binding: Dict[str, Any]) -> Dict[str, Any]:
    """Check every section claim has a resolvable source ref."""
    gaps: List[Dict[str, Any]] = []
    bound = 0
    total = 0
    for sec in binding.get("sections") or []:
        refs = {str(s.get("ref")) for s in (sec.get("sources") or []) if s.get("ref")}
        for claim in sec.get("claims") or []:
            total += 1
            ref = str(claim.get("ref") or "")
            if not ref or ref not in refs:
                gaps.append({"subtask_id": sec.get("subtask_id"), "claim": claim.get("claim"),
                             "reason": "missing_source_binding"})
            else:
                bound += 1
    for item in binding.get("unbound_claims") or []:
        total += 1
        gaps.append({"subtask_id": "", "claim": item.get("claim"),
                     "reason": "unbound_claim"})
    return {"valid": not gaps, "bound_claims": bound, "total_claims": total,
            "gaps": gaps,
            "section_statuses": {s.get("subtask_id"): s.get("status")
                                 for s in binding.get("sections") or []}}


def binding_digest(binding: Dict[str, Any]) -> str:
    import json
    raw = json.dumps({"sections": [
        {"id": s.get("subtask_id"), "claims": [c.get("ref") for c in s.get("claims") or []],
         "sources": [x.get("ref") for x in s.get("sources") or []]}
        for s in binding.get("sections") or []],
        "unbound": [u.get("ref") for u in binding.get("unbound_claims") or []]},
        sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def build_note_payloads(goal: str, binding: Dict[str, Any], *, run_id: str,
                        report: str, termination: str, zh: bool = False) -> List[Dict[str, Any]]:
    """Build NoteTool payloads for the research summary and each bound section."""
    notes: List[Dict[str, Any]] = []
    for sec in binding.get("sections") or []:
        subtask_id = str(sec.get("subtask_id") or "section")
        note_key = ("research:%s:%s" % (run_id, subtask_id))[:80]
        body_lines = [
            "Subtask: " + str(sec.get("question") or ""),
            "Status: " + str(sec.get("status") or ""),
            "",
        ]
        for claim in sec.get("claims") or []:
            body_lines.append("- %s [%s]" % (claim.get("claim") or "", claim.get("ref") or "-"))
        body_lines.append("")
        body_lines.append("Sources:")
        for src in sec.get("sources") or []:
            body_lines.append("- [%s] %s %s" % (src.get("ref") or "-",
                                                src.get("title") or src.get("source_id") or "",
                                                src.get("url") or src.get("doi") or ""))
        notes.append({
            "key": note_key,
            "title": ("Research: " + str(sec.get("section") or subtask_id))[:200],
            "body": "\n".join(body_lines)[:8000],
            "tags": ["research", str(termination or ""), subtask_id][:12],
        })
    summary_key = ("research:%s:summary" % run_id)[:80]
    notes.append({
        "key": summary_key,
        "title": ("Research summary: " + str(goal or ""))[:200],
        "body": (render_sections(binding, zh=zh) + "\n\n---\n\n" + str(report or ""))[:8000],
        "tags": ["research", "summary", str(termination or "")],
    })
    return notes
