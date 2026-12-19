#!/usr/bin/env python3
"""Bounded multi-step research runtime for the PlantVirusDB assistant.

This module sits next to ``agent_api.py`` and adds one task type -- ``research``
-- that runs a *fixed* sequence of read-only evidence steps instead of a single
tool call.  The design borrows the useful parts of recent agent systems
(WebAgent / WebWalker / WebResearcher / ReSum): an explicit research state, an
evidence ledger with stable citation refs, a deterministic sufficiency check,
and a per-step trace.  It deliberately keeps the two properties the rest of
this codebase relies on:

  * the model never picks tools and never writes the answer.  The step order is
    fixed (knowledge base -> local primer database -> web evidence -> check ->
    synthesize) and the answer is assembled from recorded evidence only;
  * there is no LLM call anywhere in this module.

Sufficiency rule (deterministic, not model-judged)::

    enough  <=>  total confirmed evidence items >= 2
                 AND at least one item comes from the knowledge base or the
                     local primer database

When the rule fails the run ends with ``termination="insufficient_evidence"``
and the answer says what was found and what is missing.  Nothing is invented.

Evidence refs are stable across the answer, ``citations`` and
``evidence_ledger``: ``[K1]`` knowledge base, ``[D1]`` local database,
``[W1]`` web evidence.

Tool dispatch accepts either a ``{name: fn(cfg, params)}`` mapping (the shape
of ``agent_api._EXECUTORS``) or a ``fn(name, params)`` callable, so the module
can be exercised from tests with a monkeypatched dispatcher.

All failures are reported in-band (``trace`` status + ``open_questions``);
``run_research`` never raises.
"""

from __future__ import annotations

import re
import time
import uuid
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Optional, Tuple
from urllib.parse import quote

try:  # requests is already a dependency of the primer app
    import requests
except Exception:  # pragma: no cover - only when the dependency is missing
    requests = None


# Fixed allow-list entry for the web-evidence endpoint (knowledge service).
WEB_EVIDENCE_URL = "http://127.0.0.1:5002/web_evidence/search_and_visit"
WEB_TIMEOUT = 20.0
WEB_TOP_K = 3
KB_TOP_K = 5

DEFAULT_MAX_STEPS = 5
MAX_MAX_STEPS = 5
MIN_EVIDENCE_ITEMS = 2
MAX_FACTS_PER_SOURCE = 3

MAX_GOAL_CHARS = 300
MAX_CLAIM_CHARS = 300
MAX_QUOTE_CHARS = 240
MAX_SUMMARY_CHARS = 160

_KIND_PREFIX = {"kb": "K", "db": "D", "web": "W"}
_ZH_RE = re.compile(r"[\u4e00-\u9fff]")


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------

def _utc_now_iso() -> str:
    return (
        datetime.now(timezone.utc)
        .isoformat(timespec="milliseconds")
        .replace("+00:00", "Z")
    )


def _truncate(value: Any, limit: int) -> str:
    text = re.sub(r"\s+", " ", str(value if value is not None else "")).strip()
    if len(text) <= limit:
        return text
    return text[: max(0, limit - 1)].rstrip() + "…"


def _safe_err(value: Any, limit: int = 220) -> str:
    text = str(value or "").replace("\n", " ").rstrip()
    return text[:limit]


def _is_zh(text: str) -> bool:
    return bool(_ZH_RE.search(text or ""))


def _first_str(obj: Dict[str, Any], keys: Tuple[str, ...]) -> str:
    for key in keys:
        value = obj.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            return str(value)
    return ""


def _coerce_steps(value: Any) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        return DEFAULT_MAX_STEPS
    return max(1, min(MAX_MAX_STEPS, value))


def _state_digest(facts: List[Dict[str, Any]], open_questions: List[str]) -> str:
    counts = _counts(facts)
    return "facts=%d; kb=%d; db=%d; web=%d; open=%d" % (
        len(facts),
        counts["kb"],
        counts["db"],
        counts["web"],
        len(open_questions),
    )


def _counts(facts: List[Dict[str, Any]]) -> Dict[str, int]:
    out = {"kb": 0, "db": 0, "web": 0}
    for fact in facts:
        kind = fact.get("kind")
        if kind in out:
            out[kind] += 1
    return out


def _first_sentence(text: str, limit: int) -> str:
    body = (text or "").strip()
    if not body:
        return ""
    parts = re.split(r"(?<=[.!?。！？])\s+", body, maxsplit=1)
    return _truncate(parts[0] if parts else body, limit)


def _extract_species(message: str) -> str:
    """Reuse the planner's deterministic species extractor (lazy import)."""
    try:
        import agent_api  # local import avoids an import cycle

        return agent_api.extract_species(message)
    except Exception:
        pass
    # The host may have loaded agent_api from a file under another module name
    # (tests, embedded use); fall back to the loaded module that lives next to
    # this file.
    import sys

    for module in list(sys.modules.values()):
        path = (getattr(module, "__file__", "") or "").replace("\\", "/")
        if path.endswith("/agent_api.py") and hasattr(module, "extract_species"):
            try:
                return module.extract_species(message)
            except Exception:
                return ""
    return ""


def _invoke(
    call_tool: Any,
    cfg: Dict[str, Any],
    name: str,
    params: Dict[str, Any],
) -> Dict[str, Any]:
    """Call an allow-listed tool via either dispatcher shape."""
    if isinstance(call_tool, dict):
        fn = call_tool.get(name)
        if fn is None:
            raise RuntimeError("tool not allow-listed: %s" % name)
        return fn(cfg, params)
    if callable(call_tool):
        return call_tool(name, params)
    raise RuntimeError("no tool dispatcher available")


# ---------------------------------------------------------------------------
# Evidence records
# ---------------------------------------------------------------------------

def _make_fact(
    facts: List[Dict[str, Any]],
    counters: Dict[str, int],
    kind: str,
    claim: str,
    source_id: str,
    title: str,
    url: str = "",
    doi: str = "",
    year: Any = None,
    score: Any = None,
    quote: str = "",
) -> Optional[Dict[str, Any]]:
    """Append a deduplicated evidence item and assign its citation ref."""
    claim = re.sub(r"^#{1,6}\s*", "", str(claim or ""))
    claim = re.sub(
        r"^\d+\)\s*(?:Direct answer|Key details|Mechanisms?\s*&\s*evidence|Practical notes)\s*",
        "", claim, flags=re.IGNORECASE,
    )
    claim = claim.replace("**", "")
    claim = _truncate(claim, MAX_CLAIM_CHARS)
    if not claim:
        return None
    source_id = _truncate(source_id, 200)
    title = _truncate(title, 200) or source_id
    for existing in facts:
        if existing.get("kind") == kind and existing.get("source_id") == source_id:
            return None
        if kind == "web" and existing.get("url") and existing.get("url") == url:
            return None
    counters[kind] = counters.get(kind, 0) + 1
    ref = "%s%d" % (_KIND_PREFIX.get(kind, "X"), counters[kind])
    fact = {
        "kind": kind,
        "ref": ref,
        "claim": claim,
        "source_id": source_id,
        "source": "knowledge_base" if kind == "kb" else ("primer_db" if kind == "db" else "web"),
        "title": title,
        "url": _truncate(url, 500),
        "doi": _truncate(doi, 120),
        "year": year if isinstance(year, (int, str)) and not isinstance(year, bool) else None,
        "score": score if isinstance(score, (int, float)) and not isinstance(score, bool) else None,
        "quote": _truncate(quote, MAX_QUOTE_CHARS),
    }
    facts.append(fact)
    return fact


# ---------------------------------------------------------------------------
# Step 1 -- knowledge base
# ---------------------------------------------------------------------------

def _parse_knowledge(result: Any, query: str) -> Dict[str, Any]:
    """Normalise both ``_run_knowledge_query`` and /query response shapes.

    ``_run_knowledge_query`` currently returns ``answer_excerpt`` (first 600
    chars) and ``citation_count`` -- it does NOT forward the per-citation
    metadata.  The knowledge service's own /query response returns ``answer``
    and ``sources`` as a list of ``{ref, title, source, doi, url, year}``
    dicts.  Both are accepted here so the runtime works either way.
    """
    if not isinstance(result, dict):
        return {"answer": "", "items": [], "citation_count": 0, "link": "", "note": "unexpected result shape"}
    answer = result.get("answer")
    if not isinstance(answer, str) or not answer.strip():
        excerpt = result.get("answer_excerpt")
        answer = excerpt if isinstance(excerpt, str) else ""
    answer = answer.strip()

    items = result.get("citations")
    if not isinstance(items, list):
        items = result.get("sources")
    if not isinstance(items, list):
        items = []
    items = [item for item in items if isinstance(item, dict)][:12]

    count = result.get("citation_count")
    if isinstance(count, bool) or not isinstance(count, int):
        count = len(items)
    count = max(0, min(count, 200))

    link = result.get("link")
    if not isinstance(link, str) or not link:
        link = "/knowledge/?aq=" + quote(_truncate(query, 300), safe="")
    return {"answer": answer, "items": items, "citation_count": count, "link": link, "note": ""}


def _knowledge_facts(
    parsed: Dict[str, Any],
    facts: List[Dict[str, Any]],
    counters: Dict[str, int],
) -> int:
    """Turn a knowledge answer into at most three evidence items."""
    before = len(facts)
    answer = parsed.get("answer") or ""
    items = parsed.get("items") or []
    if items:
        for idx, item in enumerate(items[:MAX_FACTS_PER_SOURCE]):
            ref = item.get("ref")
            ref_bit = ("#%s" % ref) if isinstance(ref, (int, str)) and not isinstance(ref, bool) else ("#%d" % (idx + 1))
            title = _first_str(item, ("title", "name", "paper", "source_title")) or ("Knowledge base source %s" % ref_bit)
            url = _first_str(item, ("url", "link"))
            doi = _first_str(item, ("doi",))
            year = item.get("year")
            claim = _first_sentence(answer, MAX_CLAIM_CHARS) or title
            _make_fact(
                facts,
                counters,
                "kb",
                claim,
                source_id="kb:%s" % ref_bit,
                title=title,
                url=url or parsed.get("link", ""),
                doi=doi,
                year=year,
                score=item.get("score"),
                quote=_truncate(answer, MAX_QUOTE_CHARS),
            )
    elif parsed.get("citation_count", 0) > 0 and answer:
        # Only the citation count is exposed by the agent tool; record one
        # ledger slot per citation number (no invented titles/authors).
        total = parsed["citation_count"]
        for idx in range(min(MAX_FACTS_PER_SOURCE, total)):
            _make_fact(
                facts,
                counters,
                "kb",
                _first_sentence(answer, MAX_CLAIM_CHARS),
                source_id="kb:%d" % (idx + 1),
                title="Knowledge base answer (citation %d of %d)" % (idx + 1, total),
                url=parsed.get("link", ""),
                quote=_truncate(answer, MAX_QUOTE_CHARS),
            )
    return len(facts) - before


def _run_knowledge_step(
    cfg: Dict[str, Any],
    call_tool: Any,
    query: str,
    facts: List[Dict[str, Any]],
    counters: Dict[str, int],
    open_questions: List[str],
) -> Dict[str, Any]:
    try:
        raw = _invoke(call_tool, cfg, "knowledge_query", {"query": query, "top_k": KB_TOP_K})
    except Exception as exc:
        detail = _safe_err(exc)
        open_questions.append("knowledge base unavailable: %s" % detail)
        return {"tool": "knowledge_query", "status": "error", "error": detail,
                "summary": "knowledge_error", "citation_count": 0}
    parsed = _parse_knowledge(raw, query)
    added = _knowledge_facts(parsed, facts, counters)
    status = "ok" if parsed.get("answer") else "empty"
    summary = "answer_chars=%d; citations=%d; facts=%d" % (
        len(parsed.get("answer") or ""),
        parsed.get("citation_count", 0),
        added,
    )
    if parsed.get("note"):
        summary += "; note=%s" % _safe_err(parsed["note"], 80)
    return {
        "tool": "knowledge_query",
        "status": status,
        "error": None,
        "summary": summary,
        "citation_count": parsed.get("citation_count", 0),
        "answer_chars": len(parsed.get("answer") or ""),
    }


# ---------------------------------------------------------------------------
# Step 2 -- local primer database
# ---------------------------------------------------------------------------

def _db_facts(
    result: Any,
    facts: List[Dict[str, Any]],
    counters: Dict[str, int],
) -> Tuple[int, str]:
    """Turn a species_lookup result into at most two evidence items."""
    before = len(facts)
    if not isinstance(result, dict):
        return 0, "unexpected result shape"

    profile = result.get("profile") if isinstance(result.get("profile"), dict) else {}
    if profile.get("matched"):
        name = str(profile.get("matched_name") or "the requested species").strip()
        tax = profile.get("taxonomy") if isinstance(profile.get("taxonomy"), dict) else {}
        bits = []
        if tax.get("family"):
            bits.append("family %s" % tax["family"])
        if tax.get("genus"):
            bits.append("genus %s" % tax["genus"])
        if bits:
            _make_fact(
                facts, counters, "db",
                "%s is classified as %s." % (name, ", ".join(bits)),
                source_id="db:taxonomy:%s" % name,
                title="Reference taxonomy: %s" % name,
                url="/reference/",
            )
        hosts = profile.get("hosts") if isinstance(profile.get("hosts"), list) else []
        if hosts:
            _make_fact(
                facts, counters, "db",
                "Recorded hosts for %s: %s." % (name, "; ".join(hosts[:8])),
                source_id="db:hosts:%s" % name,
                title="Virus–host records: %s" % name,
                url="/relations/",
            )
        vectors = profile.get("vectors") if isinstance(profile.get("vectors"), list) else []
        if vectors:
            _make_fact(
                facts, counters, "db",
                "Recorded vectors for %s: %s." % (name, "; ".join(vectors[:8])),
                source_id="db:vectors:%s" % name,
                title="Virus–vector records: %s" % name,
                url="/relations/",
            )
        st = profile.get("structures") if isinstance(profile.get("structures"), dict) else {}
        if int(st.get("total") or 0) > 0:
            _make_fact(
                facts, counters, "db",
                "Structures for %s: PDB %s, AlphaFoldDB %s, RVPSD %s (total %s)."
                % (name, st.get("pdb", 0), st.get("afdb", 0), st.get("rvpsd", 0), st.get("total", 0)),
                source_id="db:structures:%s" % name,
                title="Protein structures: %s" % name,
                url="/structures3d/",
            )

    if not result.get("available"):
        return len(facts) - before, str(result.get("reason") or "primer database unavailable")

    matches = result.get("matches")
    if isinstance(matches, list) and matches and isinstance(matches[0], dict):
        match = matches[0]
        name = str(match.get("species") or "").strip()
        genus = str(match.get("genus") or "").strip()
        family = str(match.get("family") or "").strip()
        primer_counts = match.get("primer_counts") if isinstance(match.get("primer_counts"), dict) else {}
        rec_counts = match.get("recommendation_counts") if isinstance(match.get("recommendation_counts"), dict) else {}
        total_primers = sum(int(v) for v in primer_counts.values() if isinstance(v, int) and not isinstance(v, bool))
        taxon = []
        if genus:
            taxon.append("genus %s" % genus)
        if family:
            taxon.append("family %s" % family)
        claim = "%s%s is recorded in the local primer database with %d primer record(s)." % (
            name or "The requested species",
            (" (%s)" % ", ".join(taxon)) if taxon else "",
            total_primers,
        )
        _make_fact(
            facts,
            counters,
            "db",
            claim,
            source_id="db:%s" % (name or "match"),
            title="Local primer database: %s" % (name or "match"),
            url=str(match.get("url") or "/primers/search"),
        )
        if primer_counts or rec_counts:
            parts = []
            if primer_counts:
                parts.append("primer types " + ", ".join(
                    "%s=%s" % (k, v) for k, v in sorted(primer_counts.items())
                ))
            if rec_counts:
                parts.append("validation recommendations " + ", ".join(
                    "%s=%s" % (k, v) for k, v in sorted(rec_counts.items())
                ))
            _make_fact(
                facts,
                counters,
                "db",
                "For %s the database lists %s." % (name or "this species", "; ".join(parts)),
                source_id="db:%s:counts" % (name or "match"),
                title="Local primer database counts: %s" % (name or "match"),
                url=str(match.get("url") or "/primers/search"),
            )
        return len(facts) - before, ""

    stats = result.get("stats")
    if isinstance(stats, dict):
        claim = (
            "The local primer database currently indexes %s species, %s primer records "
            "and %s families."
            % (stats.get("species", 0), stats.get("primers", 0), stats.get("families", 0))
        )
        _make_fact(
            facts,
            counters,
            "db",
            claim,
            source_id="db:overview",
            title="Local primer database overview",
            url=str(result.get("pointer") or "/primers/search"),
        )
        return len(facts) - before, ""
    added = len(facts) - before
    return added, ("" if added else "no database record matched")


def _run_db_step(
    cfg: Dict[str, Any],
    call_tool: Any,
    query: str,
    species: str,
    facts: List[Dict[str, Any]],
    counters: Dict[str, int],
    open_questions: List[str],
) -> Dict[str, Any]:
    try:
        raw = _invoke(call_tool, cfg, "species_lookup", {"query": query, "species": species})
    except Exception as exc:
        detail = _safe_err(exc)
        open_questions.append("local primer database unavailable: %s" % detail)
        return {"tool": "species_lookup", "status": "error", "error": detail,
                "summary": "species=%s; db_error" % _truncate(species, 60)}
    added, note = _db_facts(raw, facts, counters)
    status = "ok" if added else "empty"
    summary = "species=%s; facts=%d" % (_truncate(species, 60), added)
    if note:
        summary += "; note=%s" % _safe_err(note, 80)
        if not isinstance(raw, dict) or not raw.get("available"):
            open_questions.append("local primer database unavailable: %s" % _safe_err(note, 120))
    return {"tool": "species_lookup", "status": status, "error": None,
            "summary": summary, "species": _truncate(species, 60)}


# ---------------------------------------------------------------------------
# Step 3 -- web evidence (knowledge service)
# ---------------------------------------------------------------------------

def _web_facts(
    payload: Any,
    facts: List[Dict[str, Any]],
    counters: Dict[str, int],
) -> int:
    before = len(facts)
    if not isinstance(payload, dict):
        return 0
    results = payload.get("results")
    if not isinstance(results, list):
        return 0
    for item in results:
        if not isinstance(item, dict):
            continue
        if item.get("ok") is False:
            continue
        text = item.get("evidence") or item.get("summary")
        if not isinstance(text, str) or not text.strip():
            continue
        title = _first_str(item, ("title", "name")) or _first_str(item, ("url", "doi")) or "Web evidence"
        url = _first_str(item, ("url", "link"))
        doi = _first_str(item, ("doi",))
        _make_fact(
            facts,
            counters,
            "web",
            _truncate(text, MAX_CLAIM_CHARS),
            source_id="web:%s" % (_truncate(url or doi or title, 180)),
            title=title,
            url=url,
            doi=doi,
            year=item.get("year"),
            score=item.get("score"),
            quote=_truncate(text, MAX_QUOTE_CHARS),
        )
        if len(facts) - before >= MAX_FACTS_PER_SOURCE:
            break
    return len(facts) - before


def _run_web_step(
    query: str,
    goal: str,
    facts: List[Dict[str, Any]],
    counters: Dict[str, int],
    open_questions: List[str],
) -> Dict[str, Any]:
    if requests is None:
        open_questions.append("web evidence unavailable: python-requests is not installed")
        return {"tool": "web_evidence", "status": "error",
                "error": "python-requests is not installed",
                "summary": "web_evidence unavailable", "facts": 0}
    try:
        resp = requests.post(
            WEB_EVIDENCE_URL,
            json={"query": query, "goal": goal, "top_k": WEB_TOP_K},
            timeout=WEB_TIMEOUT,
        )
    except Exception as exc:
        detail = _safe_err(exc)
        open_questions.append("web evidence unavailable: %s" % detail)
        return {"tool": "web_evidence", "status": "error", "error": detail,
                "summary": "web_evidence unreachable", "facts": 0}

    status_code = getattr(resp, "status_code", 0)
    try:
        payload = resp.json()
    except Exception:
        payload = {}
    if status_code != 200:
        detail = "HTTP %s" % status_code
        open_questions.append("web evidence unavailable: %s" % detail)
        return {"tool": "web_evidence", "status": "error", "error": detail,
                "summary": "web_evidence HTTP %s" % status_code, "facts": 0}
    if not isinstance(payload, dict):
        open_questions.append("web evidence unavailable: invalid response")
        return {"tool": "web_evidence", "status": "error", "error": "invalid response",
                "summary": "web_evidence invalid JSON", "facts": 0}
    note = _first_str(payload, ("note",))
    results_list = payload.get("results")
    if not isinstance(results_list, list):
        results_list = []
    enabled_flag = payload.get("enabled")
    if enabled_flag is False or (enabled_flag is None and not results_list):
        open_questions.append("web evidence unavailable: %s" % (note or "disabled"))
        return {"tool": "web_evidence", "status": "disabled", "error": None,
                "summary": "web_evidence disabled%s" % (("; note=%s" % _safe_err(note, 80)) if note else ""),
                "facts": 0, "note": note}

    added = _web_facts(payload, facts, counters)
    status = "ok" if added else "empty"
    summary = "results=%d; facts=%d" % (len(results_list), added)
    if note:
        summary += "; note=%s" % _safe_err(note, 80)
    if not added:
        open_questions.append("web evidence unavailable: no usable result")
    return {"tool": "web_evidence", "status": status, "error": None,
            "summary": summary, "facts": added, "note": note}


# ---------------------------------------------------------------------------
# Step 4 -- deterministic sufficiency check
# ---------------------------------------------------------------------------

def _check_sufficiency(facts: List[Dict[str, Any]]) -> Tuple[bool, str]:
    counts = _counts(facts)
    total = len(facts)
    has_anchor = (counts["kb"] + counts["db"]) > 0
    sufficient = total >= MIN_EVIDENCE_ITEMS and has_anchor
    summary = "sufficient=%s; items=%d; kb=%d; db=%d; web=%d" % (
        str(sufficient).lower(),
        total,
        counts["kb"],
        counts["db"],
        counts["web"],
    )
    return sufficient, summary


# ---------------------------------------------------------------------------
# Step 5 -- deterministic synthesis (no LLM)
# ---------------------------------------------------------------------------

def _synthesize(
    goal: str,
    facts: List[Dict[str, Any]],
    open_questions: List[str],
    termination: str,
    query: str,
    max_steps: int,
) -> str:
    zh = _is_zh(query)
    counts = _counts(facts)
    lines: List[str] = []

    if termination == "answer":
        lines.append("### " + ("研究摘要" if zh else "Research summary"))
    elif termination == "insufficient_evidence":
        lines.append("### " + ("证据不足" if zh else "Insufficient evidence"))
    else:
        lines.append("### " + ("已达到步数上限" if zh else "Stopped at the step budget"))

    lines.append("")
    lines.append(("**目标：** " if zh else "**Goal:** ") + goal)
    lines.append("")

    if facts:
        lines.append("**" + ("已确认要点" if zh else "Confirmed findings") + "**")
        # Group identical claims (the KB tool exposes a citation count, not
        # per-citation text, so N citations can share one claim sentence) and
        # join their refs, e.g. "- claim [K1][K2]".
        grouped: List[Tuple[str, List[str]]] = []
        index_by_claim: Dict[str, int] = {}
        for fact in facts:
            key = fact["claim"]
            if key in index_by_claim:
                grouped[index_by_claim[key]][1].append(fact["ref"])
            else:
                index_by_claim[key] = len(grouped)
                grouped.append((key, [fact["ref"]]))
        for claim, refs in grouped:
            lines.append("- %s %s" % (claim, " ".join("[%s]" % ref for ref in refs)))
        lines.append("")
        lines.append("**" + ("来源" if zh else "Sources") + "**")
        for fact in facts:
            parts = ["[%s] %s" % (fact["ref"], fact["title"])]
            if fact.get("year"):
                parts.append("(%s)" % fact["year"])
            if fact.get("url"):
                parts.append(str(fact["url"]))
            lines.append("- " + " ".join(parts))
        lines.append("")
    else:
        lines.append(("**已确认要点：** 无。" if zh else "**Confirmed findings:** none."))
        lines.append("")

    if termination == "insufficient_evidence":
        lines.append("**" + ("缺失" if zh else "What is missing") + "**")
        lines.append(
            "- " + (
                "至少 2 条已确认证据，且其中至少一条来自知识库或本地引物数据库。"
                if zh else
                "At least 2 confirmed evidence items, including one from the knowledge "
                "base or the local primer database."
            )
        )
        lines.append("")
    elif termination == "max_steps":
        lines.append(
            "- " + (
                "运行在 max_steps=%d 处停止；充分性检查或综合步骤未执行。" % max_steps
                if zh else
                "The run stopped at max_steps=%d; the sufficiency check or synthesis "
                "did not run." % max_steps
            )
        )
        lines.append("")

    if open_questions:
        lines.append("**" + ("待解决问题" if zh else "Open questions") + "**")
        for question in open_questions[:5]:
            lines.append("- " + _truncate(question, 220))
        lines.append("")

    lines.append(
        ("**证据台账：** items=%d; kb=%d; db=%d; web=%d"
         if zh else
         "**Evidence ledger:** items=%d; kb=%d; db=%d; web=%d")
        % (len(facts), counts["kb"], counts["db"], counts["web"])
    )
    if termination != "answer":
        lines.append("")
        lines.append(
            "除上述记录外不作任何断言；未达到证据阈值时运行器不会编造答案。"
            if zh else
            "No claim is asserted beyond the records above; the runtime does not "
            "invent answers when the evidence threshold is not met."
        )
    return "\n".join(lines).strip()


# ---------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------

def run_research(
    cfg: Dict[str, Any],
    params: Dict[str, Any],
    call_tool: Any,
    logger: Optional[Callable[[Dict[str, Any]], None]] = None,
) -> Dict[str, Any]:
    """Run the bounded research loop and return the run result envelope.

    Returns::

        {answer, citations, evidence_ledger, state, trace, termination}

    ``termination`` is one of ``answer``, ``insufficient_evidence`` or
    ``max_steps``.  The function never raises.
    """
    started_wall = _utc_now_iso()
    started = time.perf_counter()
    run_id = uuid.uuid4().hex
    params = params if isinstance(params, dict) else {}

    query = str(params.get("query") or "").strip()
    query = _truncate(query, 2000)
    goal = _truncate(query, MAX_GOAL_CHARS) or "(empty query)"
    include_web = params.get("include_web", True)
    if not isinstance(include_web, bool):
        include_web = True
    max_steps = _coerce_steps(params.get("max_steps", DEFAULT_MAX_STEPS))
    request_id = str(params.get("_request_id") or run_id)
    plan_id = str(params.get("_plan_id") or "")

    facts: List[Dict[str, Any]] = []
    counters: Dict[str, int] = {"kb": 0, "db": 0, "web": 0}
    open_questions: List[str] = []
    trace: List[Dict[str, Any]] = []
    sources: Dict[str, Dict[str, Any]] = {
        "kb": {"status": "pending", "facts": 0, "citations": 0},
        "db": {"status": "pending", "facts": 0, "species": ""},
        "web": {"status": "skipped" if not include_web else "pending", "facts": 0},
    }
    termination: Optional[str] = None

    def _emit(step: Dict[str, Any], tool: str, status: str, duration_ms: float,
              summary: str) -> None:
        digest = _state_digest(facts, open_questions)
        entry = {
            "request_id": request_id,
            "run_id": run_id,
            "event": "research_step",
            "task_type": "research",
            "plan_id": plan_id,
            "step": step["index"],
            "tool": tool,
            "status": status,
            "duration_ms": int(duration_ms),
            "summary": _truncate(summary, MAX_SUMMARY_CHARS),
            "state_digest": digest,
        }
        step.update({
            "tool": tool,
            "status": status,
            "duration_ms": int(duration_ms),
            "summary": _truncate(summary, MAX_SUMMARY_CHARS),
            "state_digest": digest,
        })
        trace.append(step)
        if logger is not None:
            try:
                logger(entry)
            except Exception:
                pass  # logging must never break a run

    def _budget_left() -> int:
        return max_steps - len(trace)

    def _step(index: int) -> Dict[str, Any]:
        return {"index": index}

    if not query:
        termination = "insufficient_evidence"
        answer = _synthesize(goal, facts, ["research query is empty"], termination, query, max_steps)
        return _envelope(run_id, goal, answer, facts, trace, open_questions, sources,
                         termination, started, started_wall, max_steps, include_web, plan_id)

    # ---- Step 1: knowledge base -------------------------------------------
    if _budget_left() <= 0:
        termination = "max_steps"
    else:
        mark = time.perf_counter()
        outcome = _run_knowledge_step(cfg, call_tool, query, facts, counters, open_questions)
        _emit(_step(1), outcome["tool"], outcome["status"],
              (time.perf_counter() - mark) * 1000, outcome["summary"])
        sources["kb"]["status"] = outcome["status"]
        sources["kb"]["citations"] = int(outcome.get("citation_count") or 0)

    kb_citations = sources["kb"].get("citations", 0)
    species = _extract_species(query) if termination is None else ""

    # ---- Step 2: local structured profile / primer database ----------------
    # Always run when a species is detected: taxonomy, hosts, vectors and
    # structures are facts the KB may not expose, and they are cheap/local.
    if termination is None and species:
        if _budget_left() <= 0:
            termination = "max_steps"
        else:
            mark = time.perf_counter()
            outcome = _run_db_step(cfg, call_tool, query, species, facts, counters, open_questions)
            _emit(_step(2), outcome["tool"], outcome["status"],
                  (time.perf_counter() - mark) * 1000, outcome["summary"])
            sources["db"]["status"] = outcome["status"]
            sources["db"]["species"] = _truncate(species, 120)

    # ---- Step 3: web evidence ---------------------------------------------
    if termination is None and include_web and len(facts) < MIN_EVIDENCE_ITEMS:
        if _budget_left() <= 0:
            termination = "max_steps"
        else:
            mark = time.perf_counter()
            outcome = _run_web_step(query, goal, facts, counters, open_questions)
            _emit(_step(3), outcome["tool"], outcome["status"],
                  (time.perf_counter() - mark) * 1000, outcome["summary"])
            sources["web"]["status"] = outcome["status"]

    # ---- Step 4: deterministic sufficiency check --------------------------
    sufficient = False
    if termination is None:
        if _budget_left() <= 0:
            termination = "max_steps"
        else:
            mark = time.perf_counter()
            sufficient, summary = _check_sufficiency(facts)
            _emit(_step(4), "sufficiency_check", "done",
                  (time.perf_counter() - mark) * 1000, summary)
            termination = "answer" if sufficient else "insufficient_evidence"

    # ---- Step 5: synthesis ------------------------------------------------
    # The answer envelope must always exist, so when the step budget is already
    # spent the synthesis runs *outside* the counted trace (termination stays
    # "max_steps" and the answer says so).  Otherwise it is a counted step.
    if termination is None:
        termination = "insufficient_evidence"
    if termination in ("answer", "insufficient_evidence") and _budget_left() > 0:
        mark = time.perf_counter()
        answer = _synthesize(goal, facts, open_questions, termination, query, max_steps)
        _emit(_step(5), "synthesize", "done",
              (time.perf_counter() - mark) * 1000,
              "chars=%d; citations=%d; termination=%s" % (len(answer), len(facts), termination))
    else:
        if termination in ("answer", "insufficient_evidence"):
            # The verdict was reached but the synthesis step does not fit the
            # budget: report the budget as the termination reason.
            termination = "max_steps"
        answer = _synthesize(goal, facts, open_questions, termination, query, max_steps)

    sources["kb"]["facts"] = counters["kb"]
    sources["db"]["facts"] = counters["db"]
    sources["web"]["facts"] = counters["web"]
    # Anything still "pending" was not attempted (e.g. the DB step was skipped
    # because the knowledge base already had enough citations).
    for source_state in sources.values():
        if source_state.get("status") == "pending":
            source_state["status"] = "skipped"
    return _envelope(run_id, goal, answer, facts, trace, open_questions, sources,
                     termination, started, started_wall, max_steps, include_web, plan_id)


def _envelope(
    run_id: str,
    goal: str,
    answer: str,
    facts: List[Dict[str, Any]],
    trace: List[Dict[str, Any]],
    open_questions: List[str],
    sources: Dict[str, Dict[str, Any]],
    termination: str,
    started: float,
    started_wall: str,
    max_steps: int,
    include_web: bool,
    plan_id: str,
) -> Dict[str, Any]:
    citations = [
        {
            "ref": fact["ref"],
            "source": fact["source"],
            "title": fact["title"],
            "url": fact["url"],
            "doi": fact["doi"],
            "year": fact["year"],
            "quote": fact["quote"],
        }
        for fact in facts
    ]
    evidence_ledger = [
        {
            "ref": fact["ref"],
            "kind": fact["kind"],
            "source": fact["source"],
            "source_id": fact["source_id"],
            "title": fact["title"],
            "url": fact["url"],
            "doi": fact["doi"],
            "year": fact["year"],
            "quote": fact["quote"],
            "score": fact["score"],
            "claim": fact["claim"],
        }
        for fact in facts
    ]
    state = {
        "run_id": run_id,
        "plan_id": plan_id,
        "goal": _truncate(goal, MAX_GOAL_CHARS),
        "confirmed_facts": [
            {
                "kind": fact["kind"],
                "ref": fact["ref"],
                "claim": fact["claim"],
                "source_id": fact["source_id"],
                "source_title": fact["title"],
                "url": fact["url"],
                "score": fact["score"],
            }
            for fact in facts
        ],
        "open_questions": [_truncate(q, 220) for q in open_questions[:10]],
        "sources": sources,
        "steps": [
            {
                "index": step["index"],
                "tool": step["tool"],
                "status": step["status"],
                "duration_ms": step["duration_ms"],
                "summary": step["summary"],
            }
            for step in trace
        ],
        "termination": termination,
        "started_at": started_wall,
        "finished_at": _utc_now_iso(),
        "duration_ms": int((time.perf_counter() - started) * 1000),
        "max_steps": max_steps,
        "include_web": include_web,
        "evidence_digest": _state_digest(facts, open_questions),
    }

    return {
        "answer": answer,
        "citations": citations,
        "evidence_ledger": evidence_ledger,
        "state": state,
        "trace": trace,
        "termination": termination,
    }


__all__ = ["run_research", "WEB_EVIDENCE_URL"]
