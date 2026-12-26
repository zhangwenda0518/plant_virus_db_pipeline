# -*- coding: utf-8 -*-
"""Uniform response envelope for PVDB agent tools (MCP and in-product agent).

Every successful tool result is::

    {
      "tool": "<name>",
      "data": ...,
      "provenance": {
        "source": "PVDP API v1",
        "snapshot": {"checked_on": "2026-12-21"},
        "retrieved_at": "2026-12-18T02:30:00Z"
      },
      "limits": {"returned_rows": <int|null>, "truncated": <bool>},
      "notes": [...]
    }

Every failure is ``{"error": {"code", "message", "help_url"?}}``.  A missing
value is unknown, never zero: tools must return ``None``/``null`` rather than
inventing a placeholder.

The shape follows PhageAgent-MCP's public contract (2026-12-18 review) so
external agents get one predictable parser across tools.
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

DEFAULT_SOURCE = "PVDP API v1"
DEFAULT_SNAPSHOT = "2026-12-21"
DEFAULT_MAX_CHARS = 80_000
HELP_URL_BASE = "/help/mcp.html"

_REPO_ROOT = Path(__file__).resolve().parents[3]


class ToolError(Exception):
    """Structured tool failure; becomes the ``error`` envelope."""

    def __init__(self, code: str, message: str, help_url: Optional[str] = None, *,
                 next_steps: Optional[str] = None, retryable: Optional[bool] = None):
        super().__init__(message)
        self.code = str(code)
        self.message = str(message)
        self.help_url = help_url
        self.next_steps = next_steps
        self.retryable = retryable

    def as_payload(self) -> Dict[str, Any]:
        err: Dict[str, Any] = {"code": self.code, "message": self.message}
        if self.help_url:
            err["help_url"] = self.help_url
        if self.next_steps:
            err["next_steps"] = str(self.next_steps)
        if self.retryable is not None:
            err["retryable"] = bool(self.retryable)
        return {"error": err}


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def snapshot_date(data_version_path: Optional[str] = None) -> str:
    """Current frozen data version (VERSION= line of data/site/DATA_VERSION)."""
    env = os.environ.get("PVDB_DATA_VERSION", "").strip()
    if env:
        return env
    path = Path(data_version_path) if data_version_path else _REPO_ROOT / "data" / "site" / "DATA_VERSION"
    try:
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line.startswith("VERSION="):
                return line.split("=", 1)[1].strip() or DEFAULT_SNAPSHOT
    except OSError:
        pass
    return DEFAULT_SNAPSHOT


def provenance(source: Optional[str] = None, checked_on: Optional[str] = None) -> Dict[str, Any]:
    return {
        "source": source or DEFAULT_SOURCE,
        "snapshot": {"checked_on": checked_on or snapshot_date()},
        "retrieved_at": utc_now_iso(),
    }


def ok(tool: str,
       data: Any,
       *,
       source: Optional[str] = None,
       snapshot: Optional[str] = None,
       returned_rows: Optional[int] = None,
       truncated: bool = False,
       notes: Optional[Iterable[str]] = None) -> Dict[str, Any]:
    return {
        "tool": tool,
        "data": data,
        "provenance": provenance(source=source, checked_on=snapshot),
        "limits": {"returned_rows": returned_rows, "truncated": bool(truncated)},
        "notes": list(notes or []),
    }


def fail(code: str, message: str, help_url: Optional[str] = None, *,
         next_steps: Optional[str] = None, retryable: Optional[bool] = None) -> Dict[str, Any]:
    err: Dict[str, Any] = {"code": str(code), "message": str(message)}
    if help_url:
        err["help_url"] = help_url
    if next_steps:
        err["next_steps"] = str(next_steps)
    if retryable is not None:
        err["retryable"] = bool(retryable)
    return {"error": err}


def is_error(payload: Any) -> bool:
    return isinstance(payload, dict) and "error" in payload


def compact_json(payload: Any) -> str:
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":"), default=str)


def _row_list_container(data: Any) -> Optional[tuple]:
    """Find the conventional row list in a tool payload, if any."""
    if isinstance(data, dict):
        for key in ("rows", "data", "items", "entries", "records"):
            if isinstance(data.get(key), list):
                return key, data[key]
    return None


def fit_payload(envelope: Dict[str, Any], max_chars: int = DEFAULT_MAX_CHARS) -> Dict[str, Any]:
    """Trim oversized row lists and mark the envelope truncated.

    Never emits invalid JSON and never mutates the caller's dict.  If the
    envelope is still too large after row trimming, returns a small valid
    envelope with a preview instead of a hard cut (mirrors the existing
    ``mcp_server.py`` behaviour).
    """
    text = compact_json(envelope)
    if len(text) <= max_chars:
        return envelope

    out = json.loads(text)
    limits = out.setdefault("limits", {"returned_rows": None, "truncated": False})
    notes = out.setdefault("notes", [])
    container = _row_list_container(out.get("data"))
    if container is not None:
        key, rows = container
        original = len(rows)
        # Keep as many rows as fit; at least 1 if any row fits, else 0.
        lo, hi = 0, original
        best = 0
        while lo <= hi:
            mid = (lo + hi) // 2
            trial = dict(out)
            trial_data = dict(out["data"])
            trial_data[key] = rows[:mid]
            trial["data"] = trial_data
            trial["limits"] = {
                "returned_rows": mid,
                "truncated": True,
                "original_rows": original,
            }
            trial_notes = list(notes)
            note = ("Output trimmed to %d of %d rows to stay under the %d-char limit; "
                    "page or filter for the rest." % (mid, original, max_chars))
            if note not in trial_notes:
                trial_notes.append(note)
            trial["notes"] = trial_notes
            if len(compact_json(trial)) <= max_chars:
                best = mid
                lo = mid + 1
            else:
                hi = mid - 1
        out["data"][key] = rows[:best]
        out["limits"] = {"returned_rows": best, "truncated": True, "original_rows": original}
        out["notes"] = list(notes) + [
            "Output trimmed to %d of %d rows to stay under the %d-char limit; "
            "page or filter for the rest." % (best, original, max_chars)
        ]
        if len(compact_json(out)) <= max_chars:
            return out

    # Last resort: a small valid envelope carrying keys and a preview.
    preview_len = max(200, max_chars - 500)
    keys = sorted(out.get("data", {}).keys()) if isinstance(out.get("data"), dict) else []
    fallback = {
        "tool": out.get("tool"),
        "data": {
            "truncated": True,
            "original_chars": len(text),
            "keys": keys,
            "preview": text[:preview_len],
        },
        "provenance": out.get("provenance"),
        "limits": {"returned_rows": None, "truncated": True},
        "notes": ["Result exceeded the %d-char limit; preview only." % max_chars],
    }
    return fallback


def serialize(envelope: Dict[str, Any], max_chars: int = DEFAULT_MAX_CHARS) -> str:
    return compact_json(fit_payload(envelope, max_chars=max_chars))
