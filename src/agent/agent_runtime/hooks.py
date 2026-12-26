# -*- coding: utf-8 -*-
"""Generic lifecycle hook bus for the PVDP agent.

Four extension points mirror the mainline agent pattern without coupling any
feature to a specific tool:

- ``user_prompt_submit``: ``fn(question) -> Optional[str|{"context": str}]``;
  returned text is added to the conversation as a server context message.
- ``pre_tool_use``: ``fn(info) -> None|{"deny": True, ...}|{"args": {...}}``;
  a deny result short-circuits tool execution with a structured error, an
  ``args`` mapping replaces the validated tool arguments.
- ``post_tool_use``: ``fn(info, outcome) -> Optional[dict]``; returned keys are
  shallow-merged into the tool outcome (e.g. ``{"display": ...}``).
- ``stop``: ``fn(messages, answer) -> Optional[str|{"continue": True, "reason": str}]``;
  a non-empty reason keeps the agent loop running one more turn.

All hooks are optional, isolated (an exception in one hook never breaks the
loop or other hooks), and are intended to be registered per request or by
deployment config.  No hook may grant tools or bypass approval/allow-list
checks because pre_tool_use runs *after* schema validation and policy guards.
"""
from __future__ import annotations

from typing import Any, Callable, Dict, Iterable, List, Optional

HOOK_EVENTS = ("user_prompt_submit", "pre_tool_use", "post_tool_use", "stop")


def _tool_info(tool: str, args: Dict[str, Any], ctx: Any = None) -> Dict[str, Any]:
    return {"tool": str(tool or ""), "args": dict(args or {}), "ctx": ctx}


class HookBus:
    """Ordered, exception-isolated registry of lifecycle callbacks."""

    def __init__(self) -> None:
        self._hooks: Dict[str, List[Callable[..., Any]]] = {e: [] for e in HOOK_EVENTS}

    def register(self, event: str, callback: Callable[..., Any]) -> Callable[..., Any]:
        if event not in self._hooks:
            raise ValueError("unknown hook event %r (expected one of %s)"
                             % (event, ", ".join(HOOK_EVENTS)))
        if not callable(callback):
            raise TypeError("hook callback must be callable")
        self._hooks[event].append(callback)
        return callback

    def on(self, event: str):
        def decorator(fn: Callable[..., Any]) -> Callable[..., Any]:
            self.register(event, fn)
            return fn
        return decorator

    def clear(self, event: Optional[str] = None) -> None:
        if event is None:
            for name in HOOK_EVENTS:
                self._hooks[name] = []
        elif event in self._hooks:
            self._hooks[event] = []

    def count(self, event: Optional[str] = None) -> int:
        if event is not None:
            return len(self._hooks.get(event, []))
        return sum(len(v) for v in self._hooks.values())

    def trigger(self, event: str, *args: Any) -> List[Any]:
        results: List[Any] = []
        for callback in list(self._hooks.get(event, [])):
            try:
                value = callback(*args)
            except Exception:  # noqa: BLE001 - a failing hook must not break the loop
                continue
            if value is not None:
                results.append(value)
        return results

    # ------------------------------------------------------------ adapters
    def user_prompt_context(self, question: str) -> str:
        parts: List[str] = []
        for result in self.trigger("user_prompt_submit", question):
            if isinstance(result, str) and result.strip():
                parts.append(result.strip())
            elif isinstance(result, dict):
                text = result.get("context")
                if isinstance(text, str) and text.strip():
                    parts.append(text.strip())
        return "\n\n".join(parts)

    def pre_tool(self, info: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """Run hooks sequentially; deny wins, arg edits accumulate."""
        current = dict(info or {})
        changed = None
        for callback in list(self._hooks.get("pre_tool_use", [])):
            try:
                result = callback(current)
            except Exception:
                continue
            if not isinstance(result, dict):
                continue
            if result.get("deny") or result.get("block"):
                raw_error = result.get("error")
                if isinstance(raw_error, dict):
                    error = {"code": str(raw_error.get("code") or "hook_denied"),
                             "message": str(raw_error.get("message") or "blocked by pre-tool hook")}
                else:
                    error = {"code": str(result.get("code") or "hook_denied"),
                             "message": str(result.get("message") or raw_error
                                            or "blocked by pre-tool hook")}
                return {"deny": True, "error": error}
            args = result.get("args")
            if isinstance(args, dict):
                changed = dict(args)
                current = dict(current, args=changed)
        return {"args": changed} if changed is not None else None

    def post_tool(self, info: Dict[str, Any], outcome: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        merged: Dict[str, Any] = {}
        for result in self.trigger("post_tool_use", info, outcome):
            if isinstance(result, dict):
                merged.update(result)
        return merged or None

    def stop(self, messages: Iterable[Dict[str, Any]], answer: str) -> Optional[str]:
        for result in self.trigger("stop", list(messages or []), answer):
            if isinstance(result, str) and result.strip():
                return result.strip()
            if isinstance(result, dict) and result.get("continue"):
                reason = str(result.get("reason") or "").strip()
                return reason or "stop hook requested another pass"
        return None

    def describe(self) -> Dict[str, int]:
        return {name: len(self._hooks.get(name, [])) for name in HOOK_EVENTS}


def tool_hook_info(tool: str, args: Dict[str, Any], ctx: Any = None) -> Dict[str, Any]:
    """Public helper so pipelines/tests build the same pre/post info envelope."""
    return _tool_info(tool, args, ctx)
