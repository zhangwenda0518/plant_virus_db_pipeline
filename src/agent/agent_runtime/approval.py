# -*- coding: utf-8 -*-
"""Approval policy presets and plan-mode guard for mutating agent tools.

Presets:
* ``ask`` (default): mutating tools require explicit ``confirm_mutating=true``;
  missing confirmation returns the existing ``confirmation_required`` flow.
* ``read_only`` / ``never``: mutating tools are denied fail-closed.
* ``trusted`` / ``auto``: mutating non-destructive tools may run without an
  extra confirmation (destructive tools are still always blocked).
* ``plan``: same as ``ask`` but mutating calls before confirmation return
  ``plan_required`` so the model presents a plan first.
"""
from __future__ import annotations

from typing import Any, Dict, Optional

APPROVAL_PRESETS = ("ask", "never", "read_only", "trusted", "auto", "plan")
POLICY_ALIASES = {
    "": "ask",
    "default": "ask",
    "confirm": "ask",
    "deny": "never",
    "none": "never",
    "readonly": "read_only",
    "read-only": "read_only",
    "full": "trusted",
    "danger-full-access": "trusted",
    "workspace-write": "ask",
    "plan": "plan",
    "plan_mode": "plan",
    "plan-mode": "plan",
}


def normalize_approval_policy(value: Any) -> str:
    raw = str(value or "").strip().lower()
    if raw in APPROVAL_PRESETS:
        return raw
    return POLICY_ALIASES.get(raw, "ask")


def approval_policy_prompt(policy: str, *, plan_mode: bool = False) -> str:
    policy = normalize_approval_policy(policy)
    if internal:
        return None
    if plan_mode or policy == "plan":
        return (
            "Plan mode is active. Explore with read-only tools first, then present a concise "
            "execution plan to the user. Do not execute mutating tools until the user approves "
            "the plan and resends the request with confirm_mutating=true. If a mutating tool "
            "returns plan_required, explain the plan and wait for approval.")
    if policy in ("never", "read_only"):
        return (
            "Approval policy is read-only/never: mutating tools are denied fail-closed. "
            "Answer with read-only evidence only; do not request or attempt mutations.")
    if policy in ("trusted", "auto"):
        return (
            "Approval policy is trusted: non-destructive mutating tools may run when needed, "
            "but destructive tools remain blocked. Still explain side effects before calling.")
    return (
        "Approval policy is ask: mutating tools require explicit user confirmation. If a tool "
        "returns confirmation_required, show the pending call(s) and wait for the user to confirm.")


def evaluate_mutating_call(policy: str, *, read_only: bool, destructive: bool,
                           confirm_mutating: bool, plan_mode: bool = False,
                           tool_name: str = "", internal: bool = False) -> Optional[Dict[str, Any]]:
    """Return an error dict when a mutating call must be blocked, else None."""
    if read_only:
        return None
    if destructive:
        return {
            "code": "destructive_tool_blocked",
            "message": ("Tool %s is marked destructive and is disabled by the server "
                        "metadata-safety policy." % tool_name),
        }
    policy = normalize_approval_policy(policy)
    if plan_mode or policy == "plan":
        if not confirm_mutating:
            return {
                "code": "plan_required",
                "message": ("Plan mode: present the execution plan first. Resend with "
                            "confirm_mutating=true after the user approves."),
            }
        return None
    if policy in ("never", "read_only"):
        return {
            "code": "approval_denied",
            "message": ("Approval policy %s denies mutating tool %s." % (policy, tool_name)),
        }
    if policy in ("trusted", "auto"):
        return None
    if not confirm_mutating:
        return {
            "code": "confirmation_required",
            "message": ("Tool %s has side effects and requires explicit user confirmation "
                        "before it is executed." % tool_name),
            "pending": True,
        }
    return None
