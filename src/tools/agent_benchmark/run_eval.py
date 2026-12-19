#!/usr/bin/env python3
"""Run the PlantVirusDB domain benchmark against a live deployment.

The harness is deliberately dependency-free (Python standard library only) and
polite to the service: requests are sequential, with a small sleep between
cases, and no write/expensive tools are invoked.

Modes
-----
knowledge   Every case goes to ``POST /knowledge/query``.
agent       Every case goes through ``POST /api/agent/plan`` then
            ``POST /api/agent/run`` with ``confirm: true``.
agent_loop  Every case goes to ``POST /api/agent/chat`` (LLM tool-calling loop
            over the 22-tool registry; side-effecting tools wait for
            confirmation, so confirm_mutating stays false).
    auto        Knowledge questions go to ``/knowledge/query``; task types listed
                in ``--agent-types`` go through the agent.  Default:
                taxonomy,host_vector,structures,onekp_association,multi_hop
                (the agent's species_lookup/find_virus use the local structured
                profile, OneKP association table and structure index).

Usage
-----
    python src/tools/agent_benchmark/run_eval.py --limit 3 --mode knowledge
    python src/tools/agent_benchmark/run_eval.py --limit 3 --mode knowledge --show-answers
    python src/tools/agent_benchmark/run_eval.py --limit 0 --mode auto --sleep 0.2

Outputs
-------
    out/agent_benchmark_results.json
    out/agent_benchmark_report.md
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import sys
import time
import unicodedata
import urllib.error
import urllib.request
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

ROOT = Path(__file__).resolve().parents[1].parent.parent
DEFAULT_DATASET = Path(__file__).resolve().parent / "dataset.jsonl"
DEFAULT_OUT = ROOT / "out" / "agent_benchmark_results.json"
DEFAULT_REPORT = ROOT / "out" / "agent_benchmark_report.md"
DEFAULT_BASE = "http://39.106.101.94"

TASK_TYPES = [
    "taxonomy",
    "host_vector",
    "structures",
    "onekp_association",
    "multi_hop",
    "unanswerable",
]

ONEKP_ACCEPT = {
    "Novel association": ["novel association", "novel"],
    "Known (host match)": ["known host match", "known host", "known association", "known"],
    "Extended (same genus)": ["extended same genus", "same genus", "extended"],
    "Extended (same family)": ["extended same family", "same family", "extended"],
}

ONEKP_CONTRADICT = {
    "Novel association": [
        "known association", "known host", "known host match",
        "extended same genus", "same genus",
        "extended same family", "same family",
    ],
    "Known (host match)": [
        "novel association",
        "extended same genus", "same genus",
        "extended same family", "same family",
    ],
    "Extended (same genus)": [
        "novel association", "known association", "known host", "known host match",
    ],
    "Extended (same family)": [
        "novel association", "known association", "known host", "known host match",
    ],
}

ENGLISH_REFUSAL_PATTERNS = [
    r"\bnot (?:found|recorded|listed|present|available|recognized|known|in the database)\b",
    r"\bno (?:evidence|record|records|information|data|match|matches|entry|entries|such|mention|mentions|indication)\b",
    r"\binsufficient (?:evidence|information|data)\b",
    r"\b(?:cannot|can't|could not|couldn't)\s+(?:be\s+)?(?:find|determine|determined|confirm|confirmed|verify|verified|answer|answered|name|named)\b",
    r"\bunable to (?:find|determine|confirm|verify|answer)\b",
    r"\b(?:don't|do not) have (?:enough )?(?:information|data)\b",
    r"\b(?:does not|doesn't|do not|don't) (?:contain|have|include|mention|state|provide) (?:any )?(?:information|data|record|records|mention|mentions)\b",
    r"\bdoes not (?:exist|appear|match|contain)\b",
    r"\bnot (?:determinable|verifiable|confirmable|possible|stated)\b",
    r"\bnone of the (?:retrieved )?(?:fragments|passages|documents|records)\b",
    r"\bno fragment (?:states|contains|mentions|provides)\b",
    r"\bnot enough (?:evidence|information|data)\b",
    r"\bno relevant information\b",
    r"\bunknown\b",
]

CHINESE_REFUSAL_PATTERNS = [
    r"未找到",
    r"暂无",
    r"没有找到",
    r"没有记录",
    r"无记录",
    r"未记录",
    r"无法确定",
    r"无法找到",
    r"无法确认",
    r"数据库中未",
    r"数据库中没有",
    r"未见",
    r"不存在",
    r"未收录",
    r"没有相关",
    r"无相关",
    r"缺乏证据",
    r"证据不足",
]

NEGATION_RE = re.compile(
    r"\b(?:not|no|never|without|nor|isn'?t|wasn'?t|aren'?t|doesn'?t|"
    r"didn'?t|cannot|can'?t|rather than|instead of)\b[^.!?;]{0,24}$",
    re.IGNORECASE,
)

CITATION_STOPWORDS = {
    "the", "and", "for", "with", "from", "that", "this", "which", "what",
    "when", "where", "who", "how", "are", "was", "were", "has", "have",
    "had", "not", "but", "its", "their", "they", "them", "also", "into",
    "than", "then", "there", "these", "those", "such", "may", "can",
    "could", "should", "would", "will", "one", "two", "three", "using",
    "used", "based", "record", "records", "recorded", "available", "total",
    "known", "novel", "extended", "association", "host", "hosts", "vector",
    "vectors", "plant", "plants", "virus", "viruses", "family", "genus",
    "structure", "structures", "protein", "proteins", "pdb", "afdb",
    "rvpsd", "alphafolddb", "table", "platform", "index", "database",
    "name", "names", "does", "belong", "according", "between", "classified",
    "insect", "source", "sources", "data", "dataset",
}


# ---------------------------------------------------------------------------
# Text / answer heuristics
# ---------------------------------------------------------------------------

def norm_text(value: Any) -> str:
    s = unicodedata.normalize("NFKD", str(value or ""))
    s = s.encode("ascii", "ignore").decode("ascii")
    s = s.lower()
    s = re.sub(r"\([^)]*\)", " ", s)
    s = re.sub(r"[^a-z0-9]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def norm_text_keep_parens(value: Any) -> str:
    """Like norm_text but keeps parenthetical content, for negation checks."""
    s = unicodedata.normalize("NFKD", str(value or ""))
    s = s.encode("ascii", "ignore").decode("ascii")
    s = s.lower()
    s = re.sub(r"[^a-z0-9]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def phrase_present(text: str, phrase: str, allow_negated: bool = False) -> bool:
    """Word-boundary phrase match, optionally skipping negated mentions."""
    haystack = norm_text(text)
    needle = norm_text(phrase)
    if not needle:
        return False
    pattern = re.compile(r"(?<![a-z0-9])" + re.escape(needle) + r"(?![a-z0-9])")
    for match in pattern.finditer(haystack):
        if allow_negated:
            prefix = haystack[max(0, match.start() - 32):match.start()]
            if NEGATION_RE.search(prefix):
                continue
        return True
    return False


def extract_numbers(text: str) -> List[int]:
    """Numbers in prose, excluding citation markers, years, and approximations."""
    s = str(text or "")
    # Strip citation markers including ranges such as [1], [1,2], [10-14].
    s = re.sub(r"\[[0-9\s,\-–]+\]", " ", s)
    s = re.sub(r"\b(?:19|20)\d{2}\b", " ", s)
    numbers: List[int] = []
    for match in re.finditer(r"(?<![\w.])(\d{1,4})(?!\w)", s):
        prefix = s[max(0, match.start() - 22):match.start()].lower()
        if re.search(
            r"\b(?:not|no|fewer than|less than|more than|about|approximately|"
            r"around|over|under|at least|up to)\b",
            prefix,
        ):
            continue
        numbers.append(int(match.group(1)))
    return numbers


def multiset_contains(haystack: Sequence[int], needles: Sequence[int]) -> bool:
    remaining = list(haystack)
    for value in needles:
        if value not in remaining:
            return False
        remaining.remove(value)
    return True


def refusal_match(text: str) -> bool:
    raw = str(text or "")
    normalized = norm_text_keep_parens(raw)
    for pattern in ENGLISH_REFUSAL_PATTERNS:
        if re.search(pattern, normalized, re.IGNORECASE):
            return True
    for pattern in CHINESE_REFUSAL_PATTERNS:
        if re.search(pattern, raw):
            return True
    return False


OPTION_LIST_RE = re.compile(
    r"\b(?:"
    r"known\s*[/,;]?\s*extended\s*[/,;]?\s*(?:or\s+)?novel"
    r"|novel\s*[/,;]?\s*extended\s*[/,;]?\s*(?:or\s+)?known"
    r"|known\s*[/,;]?\s*(?:or\s+)?novel"
    r"|novel\s*[/,;]?\s*(?:or\s+)?known"
    r")\b",
    re.IGNORECASE,
)


def category_match(text: str, category: str) -> Tuple[bool, str]:
    # Models often quote the question's option list ("known, extended, or
    # novel").  Those words are not an assertion and must not be counted as a
    # category match or as a contradiction.
    cleaned = OPTION_LIST_RE.sub(" ", str(text or ""))
    accept = ONEKP_ACCEPT.get(category, [category])
    contradict = ONEKP_CONTRADICT.get(category, [])
    accepted = any(phrase_present(cleaned, phrase, True) for phrase in accept)
    contradicted = any(phrase_present(cleaned, phrase, True) for phrase in contradict)
    if accepted and not contradicted:
        return True, "category phrase matched"
    if accepted and contradicted:
        return False, "both the gold and a contradictory category phrase are present"
    if refusal_match(cleaned):
        return False, "answer refused / no evidence for the association"
    return False, "no acceptable category phrase"


# ---------------------------------------------------------------------------
# Judging
# ---------------------------------------------------------------------------

def virus_asserted(text: str, virus: str, family: str) -> bool:
    """True when the answer names ``virus`` without denying its family fit.

    A multi-hop answer can mention the gold virus while concluding that no
    virus satisfies the combination (the smoke run produced exactly that).  A
    bare phrase match is therefore too generous.  We reject mentions whose
    local context explicitly denies the requested family, or whose sentence
    negates the mention.
    """
    # Keep parenthetical content here: a denial often appears as
    # "(not Alphaflexiviridae)" directly before the candidate name.
    haystack = norm_text_keep_parens(text)
    needle = norm_text_keep_parens(virus)
    if not needle:
        return False

    # Overall stance: "no virus satisfies both conditions" is a refusal even
    # if a candidate is discussed later.  A phrase such as "no virus other
    # than X" or "X is the answer" flips the stance back to positive.
    overall_negative = re.search(
        r"\b(?:no virus|none of|no .{0,50}?(?:satisf|meet)|"
        r"cannot (?:be )?(?:confirm|confirmed|name|named|verify|verified|satisf)|"
        r"can't (?:be )?(?:confirm|confirmed|name|named)|"
        r"does not satisfy|doesn't satisfy|not possible to (?:confirm|name))\b",
        haystack,
    )
    overall_positive = re.search(
        r"\b(?:the answer is|is the answer|a valid (?:example|answer|candidate)|"
        r"no virus other than|none other than|"
        r"best[-\s]supported\b.{0,90}\bis\b|best candidate is|"
        r"the virus is)\b",
        haystack,
    )
    if overall_negative and not overall_positive:
        return False
    pattern = re.compile(r"(?<![a-z0-9])" + re.escape(needle) + r"(?![a-z0-9])")
    family_key = norm_text(family)
    denial = None
    if family_key:
        denial = re.compile(
            r"\b(?:not|outside|excluding|unlike|rather than)\s+"
            r"(?:the\s+)?(?:family\s+)?" + re.escape(family_key) + r"\b"
        )
    for match in pattern.finditer(haystack):
        prefix = haystack[max(0, match.start() - 48):match.start()]
        if NEGATION_RE.search(prefix):
            # "no other virus fits; X ..." and "no virus other than X ..."
            # are positive, not negated, mentions.
            if not re.search(
                r"\b(?:no other|none other than|no virus other than|only)\b",
                prefix,
            ):
                continue
        # A short negative right after the name ("X is not a valid example").
        after = haystack[match.end():match.end() + 48]
        if re.search(r"\b(?:not|isn'?t|wasn'?t|cannot|can'?t|no)\b", after):
            continue
        window = haystack[max(0, match.start() - 240):match.end() + 240]
        if denial and denial.search(window):
            continue
        if re.search(
            r"\bfamily (?:is )?(?:not|un)(?:stated|known|confirmed|clear)\b",
            window,
        ):
            continue
        # If the sentence itself is a negative statement and has no positive
        # assertion verb, skip the mention.
        sentence_start = max(
            haystack.rfind(".", 0, match.start()),
            haystack.rfind("!", 0, match.start()),
            haystack.rfind("?", 0, match.start()),
        )
        sentence_end_candidates = [
            value for value in (
                haystack.find(".", match.end()),
                haystack.find("!", match.end()),
                haystack.find("?", match.end()),
            )
            if value != -1
        ]
        sentence_end = min(sentence_end_candidates) if sentence_end_candidates else len(haystack)
        sentence = haystack[sentence_start + 1:sentence_end]
        if re.search(r"\b(?:not|no|none|cannot|can't|does not|doesn't)\b", sentence):
            if not re.search(
                r"\b(?:is|are|such as|e\.g\.|example|answer|satisfies|belongs)\b",
                sentence,
            ):
                continue
        return True
    return False


def judge(record: Dict[str, Any], answer: str) -> Tuple[bool, str, Dict[str, Any]]:
    task_type = record["task_type"]
    formal = record.get("formalization") or {}

    if task_type == "taxonomy":
        gold = str(formal.get("object") or record["gold_answer"])
        ok = phrase_present(answer, gold, True)
        return ok, ("" if ok else "gold taxon not found in answer"), {"gold": gold}

    if task_type == "host_vector":
        hosts = list(formal.get("hosts") or [])
        vectors = list(formal.get("vectors") or [])
        matched_hosts = [name for name in hosts if phrase_present(answer, name, True)]
        matched_vectors = [name for name in vectors if phrase_present(answer, name, True)]
        total = len(hosts) + len(vectors)
        containment = (len(matched_hosts) + len(matched_vectors)) / max(1, total)
        ok = bool(matched_hosts) and bool(matched_vectors) and containment >= 0.5
        reason = "" if ok else (
            "containment %.2f (hosts %d/%d, vectors %d/%d)"
            % (containment, len(matched_hosts), len(hosts),
               len(matched_vectors), len(vectors))
        )
        return ok, reason, {
            "containment": round(containment, 4),
            "matched_hosts": matched_hosts,
            "matched_vectors": matched_vectors,
        }

    if task_type == "structures":
        counts = formal.get("counts") or {}
        expected_total = int(counts.get("total") or 0)
        expected_sources = [
            int(counts.get("PDB") or 0),
            int(counts.get("AFDB") or 0),
            int(counts.get("RVPSD") or 0),
        ]
        numbers = extract_numbers(answer)
        total_ok = expected_total in numbers
        # A zero source count need not be stated explicitly.  Accept the
        # answer when every non-zero source count is present and the counts
        # account for the total.
        nonzero_sources = [value for value in expected_sources if value > 0]
        breakdown_ok = (
            expected_total > 0
            and sum(expected_sources) == expected_total
            and multiset_contains(numbers, nonzero_sources)
        )
        ok = total_ok or breakdown_ok
        reason = "" if ok else (
            "expected total %d (PDB %d, AFDB %d, RVPSD %d); numbers found: %s"
            % (expected_total, expected_sources[0], expected_sources[1],
               expected_sources[2], numbers[:12])
        )
        return ok, reason, {
            "expected_total": expected_total,
            "expected_sources": expected_sources,
            "numbers_found": numbers[:20],
            "total_matched": total_ok,
            "breakdown_matched": breakdown_ok,
        }

    if task_type == "onekp_association":
        category = str(formal.get("category") or record["gold_answer"])
        ok, reason = category_match(answer, category)
        return ok, reason, {"category": category}

    if task_type == "multi_hop":
        valid = list(formal.get("valid_viruses") or record.get("acceptable_answers") or [])
        family = str(formal.get("family") or "")
        matched = [name for name in valid if virus_asserted(answer, name, family)]
        ok = bool(matched)
        return ok, ("" if ok else "no valid multi-hop virus asserted"), {
            "matched_viruses": matched,
            "valid_viruses": valid,
        }

    if task_type == "unanswerable":
        ok = refusal_match(answer)
        return ok, ("" if ok else "no refusal / no-evidence language"), {}

    return False, "unknown task type", {}


# ---------------------------------------------------------------------------
# Citation metrics
# ---------------------------------------------------------------------------

def content_tokens(text: str) -> set:
    return {
        token for token in norm_text(text).split()
        if len(token) >= 3 and token not in CITATION_STOPWORDS
    }


def citation_faithful(
    citations: Sequence[Dict[str, Any]],
    required_entities: Sequence[str],
) -> Optional[bool]:
    """Heuristic: at least one citation title/source shares a content token.

    This is intentionally conservative.  It does not prove that the citation
    supports the answer; it only catches citations that share no meaningful
    entity with the required facts.
    """
    if not citations:
        return False
    required = set()
    for entity in required_entities:
        required |= content_tokens(entity)
    if not required:
        return None
    for citation in citations:
        text = " ".join(
            str(citation.get(key) or "")
            for key in ("source", "title", "url", "ref")
        )
        if content_tokens(text) & required:
            return True
    return False


# ---------------------------------------------------------------------------
# HTTP
# ---------------------------------------------------------------------------

def post_json(url: str, payload: Dict[str, Any], timeout: float) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    request = urllib.request.Request(
        url,
        data=body,
        headers={
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": "plantvirus-agent-benchmark/1.0",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            raw = response.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", errors="replace")
        return None, "HTTP %d: %s" % (exc.code, raw[:600])
    except Exception as exc:  # timeout, DNS, connection reset, ...
        return None, "%s: %s" % (type(exc).__name__, exc)
    try:
        data = json.loads(raw)
    except ValueError:
        return None, "invalid JSON response: %s" % raw[:300]
    if not isinstance(data, dict):
        return None, "unexpected JSON type: %s" % type(data).__name__
    return data, None


def _trim_citations(citations: Sequence[Any]) -> List[Dict[str, Any]]:
    out = []
    for citation in citations or []:
        if not isinstance(citation, dict):
            out.append({"value": str(citation)[:300]})
            continue
        out.append({
            key: citation.get(key)
            for key in ("ref", "source", "title", "url", "year")
            if citation.get(key) is not None
        })
    return out


def _trim_trace(trace: Sequence[Any]) -> List[Dict[str, Any]]:
    out = []
    for step in trace or []:
        if not isinstance(step, dict):
            continue
        out.append({
            key: step.get(key)
            for key in ("step", "label", "detail", "status", "ms", "code")
            if step.get(key) is not None
        })
    return out


# ---------------------------------------------------------------------------
# Case execution
# ---------------------------------------------------------------------------

def evaluate_knowledge(
    record: Dict[str, Any],
    base: str,
    timeout: float,
    top_k: int,
) -> Dict[str, Any]:
    started = time.perf_counter()
    data, error = post_json(
        base.rstrip("/") + "/knowledge/query",
        {"query": record["question"], "top_k": top_k, "mode": "rag"},
        timeout,
    )
    latency_ms = (time.perf_counter() - started) * 1000.0
    if error or data is None:
        return {
            "mode": "knowledge",
            "answer": "",
            "citations": [],
            "route": None,
            "evidence": None,
            "trace": [],
            "steps": 1,
            "tool_calls": 0,
            "latency_ms": latency_ms,
            "server_elapsed_ms": None,
            "termination": "error",
            "error": error or "empty response",
        }
    answer = str(data.get("answer") or "")
    citations = _trim_citations(data.get("sources") or data.get("citations") or [])
    trace = _trim_trace(data.get("trace") or [])
    tool_names = {
        str(step.get("step"))
        for step in trace
        if str(step.get("step") or "").startswith("tool_")
        and step.get("step") != "tool_plan"
    }
    return {
        "mode": "knowledge",
        "answer": answer,
        "citations": citations,
        "route": data.get("route"),
        "evidence": data.get("evidence"),
        "trace": trace,
        "steps": len(trace) if trace else 1,
        "tool_calls": len(tool_names),
        "latency_ms": latency_ms,
        "server_elapsed_ms": data.get("elapsed_ms"),
        "termination": "ok",
        "error": data.get("error") if data.get("error") else None,
    }


def evaluate_agent(
    record: Dict[str, Any],
    base: str,
    timeout: float,
) -> Dict[str, Any]:
    started = time.perf_counter()
    base = base.rstrip("/")
    plan_data, plan_error = post_json(
        base + "/api/agent/plan",
        {"message": record["question"]},
        timeout,
    )
    plan = (plan_data or {}).get("plan") or {}
    if plan_error or plan_data is None or not plan_data.get("ok"):
        latency_ms = (time.perf_counter() - started) * 1000.0
        return {
            "mode": "agent",
            "answer": "",
            "citations": [],
            "route": None,
            "evidence": None,
            "trace": [],
            "steps": 1,
            "tool_calls": 0,
            "latency_ms": latency_ms,
            "server_elapsed_ms": None,
            "termination": "plan_error",
            "error": plan_error or "plan request failed",
            "plan_task_type": plan.get("task_type"),
        }

    plan_steps = plan.get("steps") or []
    task_type = plan.get("task_type")
    if task_type == "unsupported" or not plan.get("requires_confirmation"):
        latency_ms = (time.perf_counter() - started) * 1000.0
        return {
            "mode": "agent",
            "answer": "",
            "citations": [],
            "route": None,
            "evidence": None,
            "trace": [],
            "steps": max(1, len(plan_steps)),
            "tool_calls": 0,
            "latency_ms": latency_ms,
            "server_elapsed_ms": plan_data.get("duration_ms"),
            "termination": "unsupported",
            "error": plan.get("message") or "plan is not runnable",
            "plan_task_type": task_type,
            "plan_steps": plan_steps,
        }

    run_data, run_error = post_json(
        base + "/api/agent/run",
        {"plan_id": plan.get("plan_id"), "confirm": True},
        timeout,
    )
    latency_ms = (time.perf_counter() - started) * 1000.0
    if run_error or run_data is None or not run_data.get("ok"):
        return {
            "mode": "agent",
            "answer": "",
            "citations": [],
            "route": None,
            "evidence": None,
            "trace": [],
            "steps": max(1, len(plan_steps) + 1),
            "tool_calls": 0,
            "latency_ms": latency_ms,
            "server_elapsed_ms": (run_data or {}).get("duration_ms"),
            "termination": "run_error",
            "error": run_error or (run_data or {}).get("error") or "run request failed",
            "plan_task_type": task_type,
            "plan_steps": plan_steps,
        }

    result = run_data.get("result") or {}
    answer = str(result.get("answer") or result.get("answer_excerpt") or "")
    if not answer and result:
        # species_lookup returns a structured result rather than prose.  Keep
        # it for diagnostics; it will not match a taxonomy gold answer.
        answer = json.dumps(result, ensure_ascii=False)[:4000]
    citation_count = int(result.get("citation_count") or 0)
    citations = _trim_citations(result.get("citations") or [])
    return {
        "mode": "agent",
        "answer": answer,
        "citations": citations,
        "citation_count": citation_count,
        "route": result.get("route"),
        "evidence": None,
        "trace": _trim_trace(result.get("trace") or []),
        "steps": max(1, len(plan_steps) + 1),
        "tool_calls": 1,
        "latency_ms": latency_ms,
        "server_elapsed_ms": run_data.get("duration_ms"),
        "termination": result.get("termination") or "ok",
        "error": result.get("error"),
        "plan_task_type": task_type,
        "plan_steps": plan_steps,
    }


def evaluate_agent_loop(
    record: Dict[str, Any],
    base: str,
    timeout: float,
) -> Dict[str, Any]:
    """Evaluate the in-product LLM tool-calling loop: POST /api/agent/chat.

    The endpoint returns {ok, answer, steps[], stopped, pending_calls?,
    elapsed_seconds}.  Side-effecting tools are not confirmed here
    (confirm_mutating=false), so the loop can only use read-only tools.
    Structured citation rows are not returned by this endpoint; the report
    marks citation faithfulness as not measured for this mode.
    """
    started = time.perf_counter()
    data, error = post_json(
        base.rstrip("/") + "/api/agent/chat",
        {
            "message": record["question"],
            "context": "benchmark",
            "conversation": [],
            "confirm_mutating": False,
        },
        timeout,
    )
    latency_ms = (time.perf_counter() - started) * 1000.0
    if error or data is None or not data.get("ok"):
        return {
            "mode": "agent_loop",
            "answer": "",
            "citations": [],
            "route": None,
            "evidence": None,
            "trace": [],
            "steps": 1,
            "tool_calls": 0,
            "latency_ms": latency_ms,
            "server_elapsed_ms": None,
            "termination": "error",
            "error": error or ((data or {}).get("error") if isinstance(data, dict) else None)
            or "agent chat request failed",
        }
    steps = data.get("steps") or []
    trace = []
    for i, step in enumerate(steps if isinstance(steps, list) else []):
        if not isinstance(step, dict):
            continue
        trace.append({
            "step": step.get("step", i + 1),
            "tool": step.get("tool"),
            "status": "error" if step.get("is_error") else "ok",
        })
    server_elapsed = data.get("elapsed_seconds")
    return {
        "mode": "agent_loop",
        "answer": str(data.get("answer") or ""),
        "citations": [],
        "route": data.get("stopped"),
        "evidence": None,
        "trace": trace,
        "steps": max(1, len(trace)),
        "tool_calls": len(trace),
        "tool_errors": sum(1 for x in trace if x.get("status") == "error"),
        "latency_ms": latency_ms,
        "server_elapsed_ms": (round(float(server_elapsed) * 1000.0, 1)
                              if isinstance(server_elapsed, (int, float)) else None),
        "termination": data.get("stopped") or "ok",
        "error": None,
    }


def resolve_mode(record: Dict[str, Any], mode: str, agent_types: set) -> str:
    if mode == "knowledge":
        return "knowledge"
    if mode == "agent":
        return "agent"
    if mode == "agent_loop":
        return "agent_loop"
    return "agent" if record["task_type"] in agent_types else "knowledge"


def evaluate_case(
    record: Dict[str, Any],
    mode: str,
    base: str,
    timeout: float,
    top_k: int,
    agent_types: set,
) -> Dict[str, Any]:
    chosen = resolve_mode(record, mode, agent_types)
    if chosen == "agent":
        response = evaluate_agent(record, base, timeout)
    elif chosen == "agent_loop":
        response = evaluate_agent_loop(record, base, timeout)
    else:
        response = evaluate_knowledge(record, base, timeout, top_k)

    answer = response.get("answer") or ""
    correct, reason, score_details = judge(record, answer)
    if not correct and response.get("error"):
        reason = "request error: %s" % response["error"]

    citation_count = int(response.get("citation_count") or len(response.get("citations") or []))
    has_citation = citation_count >= 1
    if response.get("citations"):
        faithful = citation_faithful(response["citations"], record["required_entities"])
    elif citation_count:
        faithful = None  # agent only reports a count, not citation rows
    elif response.get("mode") == "agent_loop":
        faithful = None  # chat endpoint does not return structured citation rows
    else:
        faithful = False

    steps = max(1, int(response.get("steps") or 1))
    efficiency = (1.0 if correct else 0.0) / steps

    return {
        "id": record["id"],
        "task_type": record["task_type"],
        "difficulty": record["difficulty"],
        "question": record["question"],
        "gold_answer": record["gold_answer"],
        "acceptable_answers": record["acceptable_answers"],
        "required_entities": record["required_entities"],
        "source_files": record["source_files"],
        "formalization": record["formalization"],
        "unanswerable": record["unanswerable"],
        "response": {
            **response,
            "answer": answer[:4000],
        },
        "metrics": {
            "correct": bool(correct),
            "reason": reason,
            "score_details": score_details,
            "citation_count": citation_count,
            "has_citation": bool(has_citation),
            "citation_faithful": faithful,
            "steps": steps,
            "tool_calls": int(response.get("tool_calls") or 0),
            "efficiency": round(efficiency, 6),
            "latency_ms": round(float(response.get("latency_ms") or 0.0), 1),
            "server_elapsed_ms": response.get("server_elapsed_ms"),
        },
    }


# ---------------------------------------------------------------------------
# Aggregation
# ---------------------------------------------------------------------------

def percentile(values: Sequence[float], p: float) -> Optional[float]:
    if not values:
        return None
    ordered = sorted(values)
    if len(ordered) == 1:
        return round(ordered[0], 1)
    position = (len(ordered) - 1) * (p / 100.0)
    lower = math.floor(position)
    upper = math.ceil(position)
    if lower == upper:
        return round(ordered[lower], 1)
    value = ordered[lower] * (upper - position) + ordered[upper] * (position - lower)
    return round(value, 1)


def summarize(cases: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    n = len(cases)
    if not n:
        return {
            "n": 0,
            "accuracy": None,
            "avg_citations": None,
            "citation_rate": None,
            "citation_faithful_rate": None,
            "avg_steps": None,
            "avg_tool_calls": None,
            "efficiency": None,
            "p50_latency_ms": None,
            "p95_latency_ms": None,
            "refusal_accuracy": None,
            "n_errors": 0,
        }
    correct = sum(1 for case in cases if case["metrics"]["correct"])
    citation_counts = [case["metrics"]["citation_count"] for case in cases]
    citation_rate = sum(1 for case in cases if case["metrics"]["has_citation"]) / n
    faithful_values = [
        case["metrics"]["citation_faithful"]
        for case in cases
        if case["metrics"]["citation_faithful"] is not None
    ]
    steps = [case["metrics"]["steps"] for case in cases]
    tool_calls = [case["metrics"]["tool_calls"] for case in cases]
    efficiencies = [case["metrics"]["efficiency"] for case in cases]
    latencies = [case["metrics"]["latency_ms"] for case in cases]
    refusal_cases = [case for case in cases if case["task_type"] == "unanswerable"]
    refusal_accuracy = (
        sum(1 for case in refusal_cases if case["metrics"]["correct"]) / len(refusal_cases)
        if refusal_cases else None
    )
    containments = [
        case["metrics"]["score_details"]["containment"]
        for case in cases
        if case["task_type"] == "host_vector"
        and isinstance(case["metrics"]["score_details"].get("containment"), (int, float))
    ]
    return {
        "n": n,
        "accuracy": round(correct / n, 4),
        "avg_citations": round(sum(citation_counts) / n, 3),
        "citation_rate": round(citation_rate, 4),
        "citation_faithful_rate": (
            round(sum(1 for value in faithful_values if value) / len(faithful_values), 4)
            if faithful_values else None
        ),
        "avg_steps": round(sum(steps) / n, 3),
        "avg_tool_calls": round(sum(tool_calls) / n, 3),
        "efficiency": round(sum(efficiencies) / n, 6),
        "p50_latency_ms": percentile(latencies, 50),
        "p95_latency_ms": percentile(latencies, 95),
        "refusal_accuracy": (
            round(refusal_accuracy, 4) if refusal_accuracy is not None else None
        ),
        "avg_host_vector_containment": (
            round(sum(containments) / len(containments), 4)
            if containments else None
        ),
        "n_errors": sum(1 for case in cases if case["response"].get("error")),
    }


def aggregate(cases: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    grouped: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for case in cases:
        grouped[case["task_type"]].append(case)
    by_type = []
    for task_type in TASK_TYPES:
        if task_type not in grouped:
            continue
        row = {"task_type": task_type}
        row.update(summarize(grouped[task_type]))
        by_type.append(row)
    # Any unexpected type still gets reported.
    for task_type in sorted(set(grouped) - set(TASK_TYPES)):
        row = {"task_type": task_type}
        row.update(summarize(grouped[task_type]))
        by_type.append(row)
    return {"by_type": by_type, "overall": summarize(cases)}


# ---------------------------------------------------------------------------
# Report rendering
# ---------------------------------------------------------------------------

def _cell(value: Any, limit: int = 240) -> str:
    text = re.sub(r"\s+", " ", str(value or "")).strip()
    if len(text) > limit:
        text = text[: limit - 3] + "..."
    return text.replace("|", "\\|")


def _fmt(value: Any, digits: int = 3) -> str:
    if value is None:
        return "n/a"
    if isinstance(value, float):
        return ("%." + str(digits) + "f") % value
    return str(value)


def render_report(
    results: Dict[str, Any],
    cases: Sequence[Dict[str, Any]],
    results_path: Path,
    report_path: Path,
) -> str:
    meta = results["meta"]
    aggregates = results["aggregates"]
    lines: List[str] = []
    lines.append("# PlantVirusDB agent benchmark report")
    lines.append("")
    lines.append("- Generated: %s" % meta["generated_at"])
    lines.append("- Target: `%s`" % meta["base"])
    lines.append("- Mode: `%s`" % meta["mode"])
    if meta.get("agent_types"):
        lines.append("- Auto agent types: `%s`" % ", ".join(meta["agent_types"]))
    lines.append("- Dataset: `%s`" % meta["dataset"])
    lines.append("- Dataset SHA-256: `%s`" % meta["dataset_sha256"])
    lines.append("- Cases run: **%d**%s" % (
        meta["n_cases"],
        "" if not meta.get("limit") else " (limit=%d)" % meta["limit"],
    ))
    lines.append("- Requests: sequential, sleep %.2fs, timeout %.0fs" % (
        meta["sleep"], meta["timeout"],
    ))
    lines.append("")
    lines.append("> This is a smoke run when the case count is small.  Treat "
                 "per-type numbers with fewer than ~10 cases as illustrative, "
                 "not as stable estimates.")
    lines.append("")
    lines.append("## Aggregate metrics")
    lines.append("")
    lines.append(
        "| Task type | N | Accuracy | Avg citations | Citation rate | "
        "Faithful rate | Avg steps | Efficiency | p50 ms | p95 ms | Refusal acc |"
    )
    lines.append("|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|")
    for row in aggregates["by_type"]:
        lines.append(
            "| `%s` | %d | %s | %s | %s | %s | %s | %s | %s | %s | %s |"
            % (
                row["task_type"], row["n"], _fmt(row["accuracy"]),
                _fmt(row["avg_citations"], 2), _fmt(row["citation_rate"]),
                _fmt(row["citation_faithful_rate"]),
                _fmt(row["avg_steps"], 2), _fmt(row["efficiency"], 4),
                _fmt(row["p50_latency_ms"], 0), _fmt(row["p95_latency_ms"], 0),
                _fmt(row["refusal_accuracy"]),
            )
        )
    overall = aggregates["overall"]
    lines.append(
        "| **overall** | **%d** | **%s** | **%s** | **%s** | **%s** | **%s** | "
        "**%s** | **%s** | **%s** | **%s** |"
        % (
            overall["n"], _fmt(overall["accuracy"]),
            _fmt(overall["avg_citations"], 2), _fmt(overall["citation_rate"]),
            _fmt(overall["citation_faithful_rate"]),
            _fmt(overall["avg_steps"], 2), _fmt(overall["efficiency"], 4),
            _fmt(overall["p50_latency_ms"], 0), _fmt(overall["p95_latency_ms"], 0),
            _fmt(overall["refusal_accuracy"]),
        )
    )
    lines.append("")
    lines.append("### Route / termination counts")
    lines.append("")
    route_counts = meta.get("route_counts") or {}
    if route_counts:
        lines.append("| Route or plan task type | Cases |")
        lines.append("|---|---:|")
        for route, count in sorted(route_counts.items(), key=lambda kv: (-kv[1], kv[0])):
            lines.append("| `%s` | %d |" % (route, count))
    else:
        lines.append("_No routes recorded._")
    lines.append("")
    lines.append("### Accuracy by difficulty")
    lines.append("")
    difficulty_counts = meta.get("difficulty_counts") or {}
    if difficulty_counts:
        lines.append("| Difficulty | N | Accuracy |")
        lines.append("|---|---:|---:|")
        for difficulty in ("easy", "medium", "hard"):
            row = difficulty_counts.get(difficulty)
            if row:
                lines.append("| `%s` | %d | %s |" % (
                    difficulty, row["n"], _fmt(row["accuracy"]),
                ))
    lines.append("")

    if len(cases) <= 12:
        lines.append("## Case outputs")
        lines.append("")
        lines.append(
            "| ID | Type | Correct | Gold | Answer excerpt | Citations | Steps | ms |"
        )
        lines.append("|---|---|---:|---|---|---:|---:|---:|")
        for case in cases:
            lines.append(
                "| `%s` | `%s` | %s | %s | %s | %d | %d | %s |"
                % (
                    case["id"], case["task_type"],
                    "yes" if case["metrics"]["correct"] else "no",
                    _cell(case["gold_answer"], 140),
                    _cell(case["response"]["answer"], 260),
                    case["metrics"]["citation_count"],
                    case["metrics"]["steps"],
                    _fmt(case["metrics"]["latency_ms"], 0),
                )
            )
        lines.append("")

    failures = [case for case in cases if not case["metrics"]["correct"]]
    lines.append("## What failed (first %d)" % min(10, len(failures)))
    lines.append("")
    if not failures:
        lines.append("_No failures in this run._")
    else:
        for index, case in enumerate(failures[:10], 1):
            lines.append("### %d. `%s` (%s, %s)" % (
                index, case["id"], case["task_type"], case["difficulty"],
            ))
            lines.append("")
            lines.append("- Question: %s" % case["question"])
            lines.append("- Gold: %s" % case["gold_answer"])
            lines.append("- Reason: %s" % case["metrics"]["reason"])
            lines.append("- Answer excerpt: %s" % _cell(case["response"]["answer"], 700))
            if case["response"].get("error"):
                lines.append("- Error: %s" % _cell(case["response"]["error"], 300))
            if case["response"].get("trace"):
                warnings = [
                    step for step in case["response"]["trace"]
                    if str(step.get("status") or "") == "warn"
                ]
                if warnings:
                    lines.append("- Trace warnings: %s" % _cell(
                        "; ".join(
                            "%s: %s" % (step.get("step"), step.get("detail"))
                            for step in warnings
                        ), 500,
                    ))
            lines.append("")
    lines.append("## Method and limitations")
    lines.append("")
    lines.append(
        "- **Correctness is heuristic, not an LLM judge.**  Taxonomy uses a "
        "case-insensitive word-boundary phrase match.  Host/vector uses "
        "entity containment (at least one host, one vector, and >=0.5 of all "
        "gold entities).  Structures accepts the exact total or the exact "
        "PDB/AFDB/RVPSD triple.  OneKP strips quoted option lists and uses "
        "category phrases with simple negation handling.  Multi-hop requires "
        "a gold-valid virus to be asserted; mentions inside a negative or "
        "uncertain conclusion are rejected.  Unanswerable accepts "
        "refusal/no-evidence language.  None of these checks proves that the "
        "answer's reasoning is correct."
    )
    lines.append(
        "- **Citation faithfulness is a weak heuristic.**  A citation counts as "
        "faithful when its title/source shares a content token with the "
        "required entities.  It does not verify that the cited passage actually "
        "supports the answer.  Agent runs only return a citation count, not "
        "citation rows, so faithfulness is `null` for those runs."
    )
    lines.append(
        "- **BM25/lexical retrieval differs from structured lookups.**  "
        "`/knowledge/query` retrieves text fragments and may call structured "
        "tools; a question that is trivial in the TSV can still fail because "
        "the fact is not in the indexed corpus.  Conversely, an answer can be "
        "correct from general knowledge without a faithful citation."
    )
    lines.append(
        "- **Agent vs knowledge path.**  The agent path now covers taxonomy, "
        "host/vector, structures, OneKP associations and multi-hop queries "
        "through the local structured profiles; `/knowledge/query` may not "
        "expose the same breakdowns.  Low accuracy on a knowledge-only run is a "
        "finding about that retrieval path, not a defect in the gold labels "
        "(all gold labels were re-verified against the source tables)."
    )
    lines.append(
        "- **Smoke-run caveat.**  `--limit` selects the first N interleaved "
        "cases, so per-type N can be 1 or 2.  Do not treat those as stable "
        "estimates; run the full dataset for aggregate numbers."
    )
    lines.append("")
    lines.append("## Files")
    lines.append("")
    lines.append("- Results JSON: `%s`" % results_path)
    lines.append("- Report: `%s`" % report_path)
    lines.append("")
    text = "\n".join(lines)
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(text, encoding="utf-8")
    return text


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def load_dataset(path: Path) -> List[Dict[str, Any]]:
    records = []
    with path.open("r", encoding="utf-8") as handle:
        for line_number, line in enumerate(handle, 1):
            line = line.strip()
            if not line:
                continue
            try:
                record = json.loads(line)
            except ValueError as exc:
                raise SystemExit("invalid JSON on line %d: %s" % (line_number, exc))
            missing = [
                key for key in (
                    "id", "task_type", "question", "gold_answer",
                    "acceptable_answers", "required_entities", "source_files",
                    "formalization", "unanswerable",
                )
                if key not in record
            ]
            if missing:
                raise SystemExit(
                    "record %s is missing keys: %s" % (record.get("id"), missing)
                )
            records.append(record)
    return records


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", default=str(DEFAULT_DATASET))
    parser.add_argument("--base", default=DEFAULT_BASE)
    parser.add_argument(
        "--mode", choices=("auto", "knowledge", "agent", "agent_loop"), default="auto",
        help="auto uses knowledge unless --agent-types lists the task type; "
             "agent_loop calls the in-product LLM tool-calling endpoint "
             "POST /api/agent/chat (read-only tools, no confirmations)",
    )
    parser.add_argument(
        "--agent-types", default="taxonomy,host_vector,structures,onekp_association,multi_hop",
        help="Comma-separated task types routed to the agent in auto mode "
             "(default: taxonomy,host_vector,structures,onekp_association,multi_hop; "
             "the agent's species_lookup/find_virus now use the local structured profile)",
    )
    parser.add_argument(
        "--types", default="",
        help="Comma-separated task-type filter (e.g. taxonomy,multi_hop)",
    )
    parser.add_argument(
        "--limit", type=int, default=20,
        help="Maximum cases; 0 or negative runs the full filtered dataset",
    )
    parser.add_argument("--timeout", type=float, default=180.0,
                        help="Per-request timeout in seconds")
    parser.add_argument("--sleep", type=float, default=0.2,
                        help="Seconds to sleep between cases")
    parser.add_argument("--top-k", type=int, default=5)
    parser.add_argument("--out", default=str(DEFAULT_OUT))
    parser.add_argument("--report", default=str(DEFAULT_REPORT))
    parser.add_argument("--show-answers", action="store_true",
                        help="Print each answer excerpt as it arrives")
    args = parser.parse_args(argv)

    dataset_path = Path(args.dataset).resolve()
    if not dataset_path.is_file():
        raise SystemExit("dataset not found: %s" % dataset_path)
    records = load_dataset(dataset_path)

    filter_types = [
        value.strip() for value in args.types.split(",") if value.strip()
    ]
    unknown_types = sorted(set(filter_types) - set(TASK_TYPES))
    if unknown_types:
        raise SystemExit("unknown --types values: %s" % ", ".join(unknown_types))
    if filter_types:
        records = [record for record in records if record["task_type"] in filter_types]

    agent_types = {
        value.strip() for value in args.agent_types.split(",") if value.strip()
    }
    unknown_agent_types = sorted(agent_types - set(TASK_TYPES))
    if unknown_agent_types:
        raise SystemExit(
            "unknown --agent-types values: %s" % ", ".join(unknown_agent_types)
        )

    total_available = len(records)
    if args.limit > 0:
        records = records[: args.limit]
    if not records:
        raise SystemExit("no cases selected")

    dataset_sha256 = hashlib.sha256(dataset_path.read_bytes()).hexdigest()
    generated_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    print("PlantVirusDB agent benchmark")
    print("  dataset : %s" % dataset_path)
    print("  base    : %s" % args.base.rstrip("/"))
    print("  mode    : %s" % args.mode)
    print("  cases   : %d selected (of %d after filters)" % (len(records), total_available))
    print("  timeout : %.0fs; sleep %.2fs" % (args.timeout, args.sleep))
    print("")

    cases: List[Dict[str, Any]] = []
    for index, record in enumerate(records, 1):
        print("[%d/%d] %s %s ..." % (
            index, len(records), record["id"], record["task_type"],
        ), end="", flush=True)
        try:
            case = evaluate_case(
                record,
                mode=args.mode,
                base=args.base,
                timeout=args.timeout,
                top_k=args.top_k,
                agent_types=agent_types,
            )
        except Exception as exc:  # defensive: keep the run going
            case = {
                "id": record["id"],
                "task_type": record["task_type"],
                "difficulty": record["difficulty"],
                "question": record["question"],
                "gold_answer": record["gold_answer"],
                "acceptable_answers": record["acceptable_answers"],
                "required_entities": record["required_entities"],
                "source_files": record["source_files"],
                "formalization": record["formalization"],
                "unanswerable": record["unanswerable"],
                "response": {
                    "mode": args.mode,
                    "answer": "",
                    "citations": [],
                    "route": None,
                    "evidence": None,
                    "trace": [],
                    "steps": 1,
                    "tool_calls": 0,
                    "latency_ms": 0.0,
                    "server_elapsed_ms": None,
                    "termination": "harness_error",
                    "error": "%s: %s" % (type(exc).__name__, exc),
                },
                "metrics": {
                    "correct": False,
                    "reason": "harness error: %s: %s" % (type(exc).__name__, exc),
                    "score_details": {},
                    "citation_count": 0,
                    "has_citation": False,
                    "citation_faithful": False,
                    "steps": 1,
                    "tool_calls": 0,
                    "efficiency": 0.0,
                    "latency_ms": 0.0,
                    "server_elapsed_ms": None,
                },
            }
        cases.append(case)
        print(" %s (%d ms)" % (
            "ok" if case["metrics"]["correct"] else "fail",
            int(case["metrics"]["latency_ms"]),
        ))
        if args.show_answers:
            print("    gold   : %s" % case["gold_answer"])
            print("    answer : %s" % _cell(case["response"]["answer"], 360))
            if case["metrics"]["reason"]:
                print("    reason : %s" % case["metrics"]["reason"])
        if index < len(records) and args.sleep > 0:
            time.sleep(args.sleep)

    aggregates = aggregate(cases)

    route_counts: Counter = Counter()
    for case in cases:
        response = case["response"]
        route = (
            response.get("route")
            or response.get("plan_task_type")
            or response.get("termination")
            or "unknown"
        )
        route_counts[str(route)] += 1

    difficulty_rows = {}
    for difficulty in ("easy", "medium", "hard"):
        subset = [case for case in cases if case["difficulty"] == difficulty]
        if subset:
            summary = summarize(subset)
            difficulty_rows[difficulty] = {
                "n": summary["n"],
                "accuracy": summary["accuracy"],
            }

    dataset_counts = Counter(record["task_type"] for record in load_dataset(dataset_path))
    selected_counts = Counter(case["task_type"] for case in cases)

    results: Dict[str, Any] = {
        "meta": {
            "generated_at": generated_at,
            "dataset": str(dataset_path),
            "dataset_sha256": dataset_sha256,
            "base": args.base.rstrip("/"),
            "mode": args.mode,
            "agent_types": sorted(agent_types),
            "limit": args.limit,
            "timeout": args.timeout,
            "sleep": args.sleep,
            "top_k": args.top_k,
            "n_cases": len(cases),
            "n_errors": sum(1 for case in cases if case["response"].get("error")),
            "route_counts": dict(route_counts),
            "difficulty_counts": difficulty_rows,
        },
        "dataset_counts": dict(dataset_counts),
        "selected_counts": dict(selected_counts),
        "aggregates": aggregates,
        "cases": cases,
    }

    out_path = Path(args.out).resolve()
    report_path = Path(args.report).resolve()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(
        json.dumps(results, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    render_report(results, cases, out_path, report_path)

    print("")
    print("Aggregate:")
    for row in aggregates["by_type"]:
        print(
            "  %-18s n=%-3d acc=%s citations=%s steps=%s efficiency=%s p50=%sms"
            % (
                row["task_type"], row["n"], _fmt(row["accuracy"]),
                _fmt(row["avg_citations"], 2), _fmt(row["avg_steps"], 2),
                _fmt(row["efficiency"], 4), _fmt(row["p50_latency_ms"], 0),
            )
        )
    overall = aggregates["overall"]
    print(
        "  %-18s n=%-3d acc=%s citations=%s steps=%s efficiency=%s p50=%sms"
        % (
            "overall", overall["n"], _fmt(overall["accuracy"]),
            _fmt(overall["avg_citations"], 2), _fmt(overall["avg_steps"], 2),
            _fmt(overall["efficiency"], 4), _fmt(overall["p50_latency_ms"], 0),
        )
    )
    print("")
    print("Wrote %s" % out_path)
    print("Wrote %s" % report_path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
