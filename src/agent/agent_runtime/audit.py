# -*- coding: utf-8 -*-
"""Append-only JSONL audit trail for in-product agent turns.

Mirrors the existing ``ai_log.jsonl`` discipline in ``src/tools/virus_primer/agent_api.py``:
one line per turn with the prompt contract hash, tool names, argument key names,
error flags and durations.  Never writes the question text, message content,
FASTA, user API keys or access tokens.
"""
from __future__ import annotations

import hashlib
import json
import os
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from .agent_loop import PROMPT_VERSION, SYSTEM_PROMPT

_LOCK = threading.Lock()


def _now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def prompt_sha256() -> str:
    return hashlib.sha256(SYSTEM_PROMPT.encode("utf-8")).hexdigest()


def _sha256_text(value: str) -> str:
    return hashlib.sha256(str(value or "").encode("utf-8", "replace")).hexdigest()


def build_turn_entry(*, request_id: str, message: str, context: str = "",
                     result: Optional[Dict[str, Any]] = None, duration_ms: float = 0.0,
                     confirm_mutating: bool = False, client: str = "web",
                     token_id: str = "") -> Dict[str, Any]:
    result = result or {}
    steps: List[Dict[str, Any]] = []
    for s in result.get("steps") or []:
        if not isinstance(s, dict):
            continue
        steps.append({
            "step": s.get("step"),
            "tool": s.get("tool"),
            "args_keys": list(s.get("args_keys") or []),
            "is_error": bool(s.get("is_error")),
            "elapsed_ms": s.get("elapsed_ms"),
        })
    verification = result.get("verification") if isinstance(result.get("verification"), dict) else {}
    claims = result.get("claims") if isinstance(result.get("claims"), list) else verification.get("claims") or []
    claim_counts = {"total": len(claims), "supported": 0, "partial": 0,
                    "unsupported": 0, "not_checkable": 0}
    for item in claims:
        if not isinstance(item, dict):
            continue
        status = str(item.get("support_status") or "")
        if status in claim_counts:
            claim_counts[status] += 1
    checkable = claim_counts["supported"] + claim_counts["partial"] + claim_counts["unsupported"]
    claim_counts["checkable"] = checkable
    claim_counts["citation_support_rate"] = (
        round(claim_counts["supported"] / float(checkable), 4) if checkable else None)
    conflicts = result.get("conflicts") if isinstance(result.get("conflicts"), list) else verification.get("conflicts") or []
    trace = result.get("retrieval_trace") if isinstance(result.get("retrieval_trace"), list) else []
    trace_summary = []
    for item in trace[:16]:
        if not isinstance(item, dict):
            continue
        trace_summary.append({
            "step": item.get("step"), "tool": item.get("tool"),
            "is_error": bool(item.get("is_error")),
            "source_count": item.get("source_count") or item.get("result_count")
            or item.get("item_count") or item.get("fragment_count"),
            "route": item.get("route"), "corpus_version": item.get("corpus_version"),
            "elapsed_ms": item.get("elapsed_ms"),
        })
    answer_text = str(result.get("answer") or "")
    entry: Dict[str, Any] = {
        "ts": _now_iso(),
        "request_id": str(request_id or ""),
        "trace_id": str(result.get("trace_id") or ""),
        "event": "agent_chat",
        "client": client,
        "context": str(context or "")[:64],
        "planner": "tool_calling_v1",
        "prompt_version": PROMPT_VERSION,
        "registry_version": str(result.get("registry_version") or ""),
        "prompt_sha256": prompt_sha256(),
        "message_sha256": _sha256_text(message),
        "message_chars": len(str(message or "")),
        "stopped": result.get("stopped"),
        "finish_reason": str(result.get("finish_reason") or ""),
        "truncated": bool(result.get("truncated")),
        "empty_response": bool(result.get("empty_response")),
        "retry_count": int(result.get("retry_count") or 0),
        "fallback_used": bool(result.get("fallback_used")),
        "evidence_scope": list((result.get("evidence_scope") or {}).get("sources") or []),
        "general_knowledge_used": bool((result.get("evidence_scope") or {}).get("general_knowledge")),
        "model_params": (result.get("model_params")
                         if isinstance(result.get("model_params"), dict) else {}),
        "verification_status": str(verification.get("status") or ""),
        "verification_warnings": len(verification.get("warnings") or []),
        "verification_problems": len(verification.get("problems") or []),
        "unverified_count": len(verification.get("unverified_claims") or []),
        "evidence_request_count": len(verification.get("evidence_requests") or []),
        "verification_revised": bool(result.get("verification_revised")),
        "answer_chars": len(str(result.get("answer") or "")),
        "tool_calls": len(steps),
        "tool_calls_dropped": int(result.get("tool_calls_dropped") or 0),
        "tool_call_limits": list(result.get("tool_call_limits") or [])[:10],
        "tool_cap_events": list(result.get("tool_cap_events") or [])[:10],
        "citation_count": len(result.get("citations") or []),
        "answer_status": str(result.get("answer_status") or ""),
        "answer_sha256": _sha256_text(answer_text),
        "corpus_version": str(result.get("corpus_version") or ""),
        "index_build_time": str(result.get("index_build_time") or ""),
        "claims_summary": claim_counts,
        "conflicts_count": len(conflicts),
        "conflicts_unresolved": sum(1 for c in conflicts if isinstance(c, dict)
                                    and c.get("status") != "disclosed"),
        "retrieval_trace": trace_summary,
        "citation_map_count": len(result.get("citation_map") or []),
        "token_usage": (result.get("token_usage")
                        if isinstance(result.get("token_usage"), dict) else {}),
        "verification_downgraded": bool(verification.get("downgraded")),
        "tool_versions": {
            "prompt_version": PROMPT_VERSION,
            "registry_version": str(result.get("registry_version") or ""),
            "verifier_version": str(verification.get("verifier_version") or "pvdp-verify-v2"),
            "corpus_version": str(result.get("corpus_version") or ""),
        },
        "steps": steps,
        "pending_tools": [p.get("tool") for p in (result.get("pending_calls") or [])
                          if isinstance(p, dict)],
        "confirm_mutating": bool(confirm_mutating),
        "duration_ms": round(float(duration_ms or 0.0), 1),
    }
    if token_id:
        # opaque owner id (guest/uid), never an access token; hash it anyway
        entry["owner_sha256"] = _sha256_text(token_id)[:16]
    return entry


def log_answer_snapshot(path: str, entry: Dict[str, Any]) -> None:
    """Append a privacy-safe reproducible answer snapshot (hashes + versions)."""
    p = Path(str(path))
    target = p.with_name("agent_answer_snapshots.jsonl")
    snapshot = {
        "snapshot_version": 1,
        "ts": entry.get("ts") or _now_iso(),
        "request_id": entry.get("request_id"),
        "trace_id": entry.get("trace_id"),
        "question_sha256": entry.get("message_sha256"),
        "prompt_sha256": entry.get("prompt_sha256"),
        "answer_sha256": entry.get("answer_sha256"),
        "model": (entry.get("model_params") or {}).get("model") or entry.get("model"),
        "model_params": entry.get("model_params") or {},
        "tool_versions": entry.get("tool_versions") or {},
        "corpus_version": entry.get("corpus_version") or "",
        "index_build_time": entry.get("index_build_time") or "",
        "verification_status": entry.get("verification_status"),
        "verification_warnings": entry.get("verification_warnings"),
        "verification_problems": entry.get("verification_problems"),
        "verification_downgraded": entry.get("verification_downgraded"),
        "answer_status": entry.get("answer_status"),
        "claims_summary": entry.get("claims_summary") or {},
        "conflicts_count": entry.get("conflicts_count", 0),
        "conflicts_unresolved": entry.get("conflicts_unresolved", 0),
        "retrieval_trace": entry.get("retrieval_trace") or [],
        "token_usage": entry.get("token_usage") or {},
        "duration_ms": entry.get("duration_ms"),
        "owner_sha256": entry.get("owner_sha256"),
    }
    if target.parent and not target.parent.exists():
        target.parent.mkdir(parents=True, exist_ok=True)
    line = json.dumps(snapshot, ensure_ascii=False, separators=(",", ":")) + "\n"
    with _LOCK:
        with open(target, "a", encoding="utf-8", newline="\n") as fh:
            fh.write(line)


def log_agent_turn(path: str, entry: Dict[str, Any]) -> None:
    """Append one JSON line; failures are swallowed by callers (audit is best-effort)."""
    p = Path(str(path))
    if p.parent and not p.parent.exists():
        p.parent.mkdir(parents=True, exist_ok=True)
    line = json.dumps(entry, ensure_ascii=False, separators=(",", ":")) + "\n"
    with _LOCK:
        with open(p, "a", encoding="utf-8", newline="\n") as fh:
            fh.write(line)
