# -*- coding: utf-8 -*-
"""Actionable recovery guidance attached to tool/task error envelopes.

The model must not just paste a raw error text: every error envelope carries
``next_steps`` telling the user (and the model) what to fix or which tool
resumes the work.  Hints are short, deterministic and tool-family aware.
"""
from __future__ import annotations

from typing import Optional

HINTS = {
    "invalid_arguments": (
        "Correct the named field(s) to match the tool's input schema and retry; "
        "call list_analysis_tools() or api_catalog() for valid ids, ranges and defaults."
    ),
    "unknown_tool": (
        "Use an exact registered tool name (see the tools list or call api_catalog())."
    ),
    "tool_timeout": (
        "Retry once with a smaller/narrower request (fewer rows, shorter FASTA, smaller "
        "page_size). For long work submit an async job (submit_analysis / similarity_search) "
        "and poll get_analysis_status() / get_similarity_result(); cancel_analysis stops it."
    ),
    "deadline_exceeded": (
        "The request deadline was reached. Narrow the task or split it into smaller steps; "
        "async jobs keep running and can be checked with get_analysis_status()."
    ),
    "tool_limit": (
        "This tool's per-turn cap was reached. Use the results already returned, or ask "
        "again in a new turn for more calls."
    ),
    "tool_not_allowed": (
        "This tool is not allowed by the current project/request policy. Use an allowed "
        "tool or adjust the project recipe / allowed_tools."
    ),
    "result_limit": (
        "The per-turn tool-result budget is exhausted. Summarize the evidence already "
        "returned, or continue in a new turn."
    ),
    "not_ready": (
        "The task is still running. Poll get_analysis_status(task_id) in a few seconds "
        "(or wait_for_analysis); cancel_analysis stops it and retry_analysis resumes or "
        "retries failed/cancelled tasks."
    ),
    "task_failed": (
        "Inspect get_analysis_events(task_id) for the failing stage, then call "
        "retry_analysis(task_id) to rerun the stored input or adjust parameters with "
        "submit_analysis."
    ),
    "cancelled": (
        "The task was cancelled. Use retry_analysis(task_id) to reuse the stored input, "
        "or submit_analysis for new parameters."
    ),
    "upstream_unavailable": (
        "The upstream service is temporarily unavailable. Retry after a short wait; if "
        "it persists, report the service name and keep the request_id/trace_id."
    ),
    "upstream_error": (
        "The upstream service rejected the request. Check the message and parameters, "
        "fix the input and retry; use api_catalog()/list_analysis_tools() for valid values."
    ),
    "not_found": (
        "Check the identifier, ownership and expiry, then retry with a valid id; "
        "list_analyses()/api_catalog() show valid ids."
    ),
    "quota_exceeded": (
        "The quota is exhausted. Wait for the Retry-After interval or send a lower-volume "
        "query."
    ),
    "unauthorized": "Sign in or provide a valid token, then retry.",
    "destructive_tool_blocked": (
        "This tool is disabled by server policy; use a non-destructive alternative."
    ),
    "confirmation_required": (
        "The tool needs user approval; after the user confirms, resend the request with "
        "confirm_mutating=true."
    ),
    "egress_consent_required": (
        "Confirm the data-egress notice (resend with egress_ack=true) or use a "
        "browser-local option."
    ),
    "invalid_attachment": "Attach a valid uploaded file id from /api/agent/files (or re-upload).",
    "upload_not_found": "Re-upload the file or attach an id owned by your session.",
    "file_too_large": "Reduce the file size (limit 5 MB) or split it, then upload again.",
    "file_required": "Attach at least one file.",
    "internal_error": "Retry once; if it repeats, report the tool name and trace_id.",
}
DEFAULT_HINT = "Check the error message and arguments, then retry with corrected input."


def next_steps_for(code: Optional[str], *, tool: Optional[str] = None) -> str:
    """Return a short, actionable next-step hint for an error code."""
    key = str(code or "").strip().lower()
    hint = HINTS.get(key, DEFAULT_HINT)
    if tool and key in ("invalid_arguments", "tool_timeout", "tool_not_allowed",
                        "unknown_tool", "upstream_error"):
        return "Tool %s: %s" % (tool, hint)
    return hint
