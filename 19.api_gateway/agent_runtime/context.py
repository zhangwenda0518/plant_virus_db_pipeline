# -*- coding: utf-8 -*-
"""Conversation context compression with deterministic fallback.

Long browser conversations are bounded before they reach the LLM:

* if total history characters exceed ``max_chars`` (default 6000), older turns
  are summarized and only recent turns are kept verbatim;
* an optional ``llm_summarize(older_messages)`` callable may produce a compact
  summary preserving goals, constraints, tool IDs, task IDs, file paths and
  evidence;
* if the summarizer fails, returns nothing, or returns junk, a deterministic
  fallback extracts lines containing IDs, statuses, paths, URLs and numbers so
  task results are never silently dropped.
"""
from __future__ import annotations

import re
from typing import Any, Callable, Dict, List, Optional

DEFAULT_MAX_CHARS = 6000
DEFAULT_KEEP_RATIO = 0.45
MAX_SUMMARY_CHARS = 1600

_KEY_RE = re.compile(
    r"(?i)("
    r"(?:job|task|search|analysis|primer|result|docking|sra|submit)[ _-]?id"
    r"|PVDB-[A-Za-z0-9_-]+"
    r"|https?://\S+"
    r"|/[A-Za-z0-9_.-]+/[A-Za-z0-9_./-]+"
    r"|\b[A-Z]{2}\d{5,}\b"
    r"|\b(?:completed|completed_with_errors|finished|failed|error|pending|confirmation_required)\b"
    r"|\bstatus\s*[=:]\s*[A-Za-z_]+"
    r"|\d+(?:\.\d+)?\s*(?:%|bp|nt|reads|rows|hits|records)"
    r")"
)


def _clean_items(history: Any) -> List[Dict[str, str]]:
    out: List[Dict[str, str]] = []
    if not isinstance(history, list):
        return out
    for item in history:
        if not isinstance(item, dict):
            continue
        role = item.get("role")
        content = item.get("content")
        if role in ("user", "assistant") and isinstance(content, str) and content.strip():
            out.append({"role": role, "content": content})
    return out


def _fallback_summary(older: List[Dict[str, str]], budget: int) -> str:
    lines: List[str] = []
    for item in older:
        role = item.get("role") or "user"
        text = item.get("content") or ""
        picked: List[str] = []
        for raw_line in text.splitlines():
            line = raw_line.strip()
            if not line:
                continue
            if _KEY_RE.search(line):
                picked.append(line)
        if not picked:
            # Keep the opening sentence of a turn even without IDs/numbers.
            first = " ".join(text.strip().split())[:240]
            if first:
                picked.append(first)
        for line in picked[:4]:
            lines.append("[%s] %s" % (role, line[:300]))
    header = "Compressed history (deterministic fallback; earlier turns condensed):"
    body = "\n".join(lines)
    out = header + ("\n" + body if body else "")
    if len(out) > budget:
        out = out[:max(1, budget - 1)] + "…"
    return out


def compress_history(
    history: Any,
    *,
    max_chars: int = DEFAULT_MAX_CHARS,
    llm_summarize: Optional[Callable[[List[Dict[str, str]]], Optional[str]]] = None,
    emit: Optional[Callable[[str, Dict[str, Any]], None]] = None,
) -> Dict[str, Any]:
    items = _clean_items(history)
    before = sum(len(i["content"]) for i in items)
    if not items or before <= max(200, int(max_chars)):
        return {
            "items": items, "summary": "", "compressed": False, "method": "none",
            "before_chars": before, "after_chars": before,
            "removed_messages": 0, "kept_messages": len(items), "events": [],
        }
    events: List[Dict[str, Any]] = []
    if emit:
        payload = {"messages": len(items), "chars": before}
        events.append({"event": "compress-start", "data": payload})
        try:
            emit("compress-start", payload)
        except Exception:
            pass
    recent_budget = max(300, int(max_chars * DEFAULT_KEEP_RATIO))
    split = len(items)
    recent_chars = 0
    # Always keep at least the latest turn (truncate it below if oversized).
    while split > 0:
        cand = len(items[split - 1]["content"])
        if split < len(items) and recent_chars + cand > recent_budget:
            break
        recent_chars += cand
        split -= 1
        if len(items) - split >= 6:
            break
    older = items[:split]
    recent = [dict(i) for i in items[split:]]
    # Bound individual recent messages to the overall budget.
    per_recent = max(300, int(recent_budget / max(1, len(recent))))
    for r in recent:
        if len(r["content"]) > per_recent:
            r["content"] = r["content"][:max(1, per_recent - 1)] + "…"

    summary = ""
    method = "none"
    if older:
        if llm_summarize is not None:
            try:
                candidate = llm_summarize(older)
                if isinstance(candidate, str):
                    candidate = candidate.strip()
                if candidate and isinstance(candidate, str):
                    summary = candidate[:MAX_SUMMARY_CHARS]
                    method = "llm"
            except Exception:
                summary = ""
                method = "none"
        if not summary:
            budget = max(240, min(MAX_SUMMARY_CHARS, int(max_chars * 0.35)))
            summary = _fallback_summary(older, budget)
            method = "fallback"
    after = len(summary) + sum(len(r["content"]) for r in recent)
    result = {
        "items": recent,
        "summary": summary,
        "compressed": bool(older),
        "method": method,
        "before_chars": before,
        "after_chars": after,
        "removed_messages": len(older),
        "kept_messages": len(recent),
    }
    if emit:
        end_payload = {
            "method": method,
            "messages_before": len(items),
            "messages_after": len(recent) + (1 if summary else 0),
            "chars_before": before,
            "chars_after": after,
            "summary_chars": len(summary),
        }
        events.append({"event": "compress-end", "data": end_payload})
        try:
            emit("compress-end", end_payload)
        except Exception:
            pass
    result["events"] = events
    return result
