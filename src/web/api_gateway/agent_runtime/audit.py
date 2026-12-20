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
    entry: Dict[str, Any] = {
        "ts": _now_iso(),
        "request_id": str(request_id or ""),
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


def log_agent_turn(path: str, entry: Dict[str, Any]) -> None:
    """Append one JSON line; failures are swallowed by callers (audit is best-effort)."""
    p = Path(str(path))
    if p.parent and not p.parent.exists():
        p.parent.mkdir(parents=True, exist_ok=True)
    line = json.dumps(entry, ensure_ascii=False, separators=(",", ":")) + "\n"
    with _LOCK:
        with open(p, "a", encoding="utf-8", newline="\n") as fh:
            fh.write(line)
