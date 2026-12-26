# -*- coding: utf-8 -*-
"""Deterministic review trace for in-product agent turns.

Answers must be auditable: which tools/data were used, which filters/query
parameters were applied, what evidence (snapshot, row counts, truncation) came
back, and how claims fared in verification.  Everything here is computed by
the server from tool calls and envelopes — never summarised by the model — so
the UI card and the API payload cannot drift from the actual tool results.
"""
from __future__ import annotations

import hashlib
from typing import Any, Dict, List, Optional

# Query parameters that explain what was asked (copied to the review trace).
_QUERY_FIELDS = (
    "dataset", "compare", "keys", "filters", "q", "group_by", "breakdown_by",
    "denominator", "sample_limit", "limit", "page", "page_size", "sort", "order",
    "fields", "module", "scope", "series", "name", "query", "accessions", "accession",
    "record_type", "source", "tool", "task", "mode", "title", "search_id",
    "max_hits", "max_hsps", "wait_seconds", "min_orf_nt",
)
# Parameters that may carry raw user sequences/files — never echo their text.
_RAW_TEXT_FIELDS = (
    "fasta", "sequences", "sequence", "content", "text", "body",
    "orfs_tsv", "metadata_tsv",
)


def _clip(value: Any, limit: int = 160) -> Any:
    if value is None or isinstance(value, (int, float, bool)):
        return value
    text = value if isinstance(value, str) else str(value)
    text = " ".join(text.split())
    return text if len(text) <= limit else text[:max(1, limit - 1)] + "…"


def _bounded_value(value: Any, depth: int = 0) -> Any:
    if isinstance(value, str):
        return _clip(value, 160)
    if isinstance(value, (int, float, bool)) or value is None:
        return value
    if depth >= 2:
        return _clip(value, 120)
    if isinstance(value, list):
        return [_bounded_value(v, depth + 1) for v in value[:8]]
    if isinstance(value, dict):
        out: Dict[str, Any] = {}
        for key in sorted(value.keys(), key=str)[:8]:
            out[str(key)] = _bounded_value(value[key], depth + 1)
        return out
    return _clip(value, 160)


def summarize_query(tool_name: str, args: Any) -> Dict[str, Any]:
    """Return a bounded, replay-safe summary of a tool call's query parameters.

    Raw sequence/text payloads are replaced by length/record count/SHA-256
    prefix so the review card and step records never leak file contents.
    """
    if not isinstance(args, dict):
        return {}
    out: Dict[str, Any] = {}
    for key in _QUERY_FIELDS:
        if key not in args:
            continue
        value = args[key]
        if isinstance(value, str):
            value = _clip(value.strip(), 160)
        elif isinstance(value, (dict, list)):
            if not value:
                continue
            value = _bounded_value(value)
        elif value in (None, ""):
            continue
        if value in ("", {}, []):
            continue
        out[key] = value
    for key in _RAW_TEXT_FIELDS:
        if key not in args or not isinstance(args[key], str):
            continue
        text = args[key]
        if not text:
            continue
        out[key + "_chars"] = len(text)
        if key == "fasta":
            out[key + "_records"] = max(0, text.count(">"))
        if key in ("fasta", "sequences", "sequence"):
            out[key + "_sha256"] = hashlib.sha256(
                text.encode("utf-8", "replace")).hexdigest()[:12]
    return out


def build_review_items(steps: Any) -> List[Dict[str, Any]]:
    """Build one review item per executed tool step (including failed ones)."""
    items: List[Dict[str, Any]] = []
    for step in steps or []:
        if not isinstance(step, dict):
            continue
        tool = str(step.get("tool") or "").strip()
        if not tool:
            continue
        ev = step.get("evidence") if isinstance(step.get("evidence"), dict) else {}
        item: Dict[str, Any] = {
            "step": step.get("step"),
            "tool": tool,
            "status": "error" if step.get("is_error") else "ok",
            "query": step.get("query") if isinstance(step.get("query"), dict) else {},
        }
        for key in ("source", "snapshot", "returned_rows", "truncated", "total",
                    "dataset", "group_by", "error_code"):
            if ev.get(key) not in (None, ""):
                item[key] = ev[key]
        if step.get("elapsed_ms") is not None:
            item["elapsed_ms"] = step.get("elapsed_ms")
        items.append(item)
    return items


def summarize_claims(claims: Any) -> Dict[str, Any]:
    rows = [c for c in (claims or []) if isinstance(c, dict)]
    counts: Dict[str, Any] = {
        "total": len(rows), "supported": 0, "partial": 0, "unsupported": 0,
        "not_checkable": 0, "high_risk": 0,
    }
    for item in rows:
        status = str(item.get("support_status") or "")
        if status in counts:
            counts[status] += 1
        if item.get("high_risk"):
            counts["high_risk"] += 1
    checkable = counts["supported"] + counts["partial"] + counts["unsupported"]
    counts["checkable"] = checkable
    counts["citation_support_rate"] = (
        round(counts["supported"] / float(checkable), 4) if checkable else None)
    high_risk = [
        {
            "id": item.get("id"),
            "claim": _clip(str(item.get("claim") or ""), 240),
            "support_status": item.get("support_status"),
            "limitations": list(item.get("limitations") or [])[:2],
        }
        for item in rows if item.get("high_risk")
    ][:5]
    return {"counts": counts, "high_risk_claims": high_risk}


def build_review(steps: Any, *, claims: Any = None, conflicts: Any = None,
                 verification: Any = None) -> Dict[str, Any]:
    """Server-computed review block for one turn (data · filters · evidence · claims)."""
    items = build_review_items(steps)
    snapshots = [str(i["snapshot"]) for i in items if i.get("snapshot")]
    datasets = sorted({str(i["dataset"]) for i in items if i.get("dataset")})
    ver = verification if isinstance(verification, dict) else {}
    return {
        "items": items[:24],
        "datasets": datasets,
        "snapshot": snapshots[-1] if snapshots else None,
        "claims": summarize_claims(claims),
        "conflicts_total": len(conflicts) if isinstance(conflicts, list) else 0,
        "verification_status": ver.get("status"),
    }


def review_card(review: Any) -> Dict[str, Any]:
    """Presentation card rendered by the UI for the backend-computed review block."""
    data = review if isinstance(review, dict) else {}
    return {
        "type": "review",
        "title": "Data used · filters · evidence",
        "title_zh": "用到的数据 · 筛选条件 · 证据",
        "items": list(data.get("items") or []),
        "snapshot": data.get("snapshot"),
        "claims": data.get("claims") or {},
        "conflicts_total": data.get("conflicts_total", 0),
        "verification_status": data.get("verification_status"),
    }
