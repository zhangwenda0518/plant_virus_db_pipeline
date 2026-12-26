# -*- coding: utf-8 -*-
"""Append-only turn event log inspired by DeepSeek Harness.

The public chat contract stays unchanged.  ``AgentLoop`` records a compact,
ordered event stream for every turn (system/context/user/assistant/tool/
verification/turn events) and the workspace persists it when a conversation
is saved.  Events are lossless enough to reconstruct the model-visible message
list for replay and debugging, while large payloads are bounded per event.

Design rules:
* events are append-only and carry monotonic ``seq`` numbers;
* model-visible messages are logged (``system/message``, ``user/message``,
  ``assistant/message``, ``tool/result``);
* tool calls are logged before execution and results after execution;
* failed/retried model attempts are recorded as ``assistant/attempt`` rather
  than pretending they were normal assistant messages.
"""
from __future__ import annotations

import json
import time
from typing import Any, Dict, Iterable, List, Optional

DEFAULT_MAX_EVENT_CHARS = 400_000


def _json_safe(value: Any) -> Any:
    """Convert arbitrary values to JSON-compatible primitives."""
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, dict):
        return {str(k): _json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_json_safe(v) for v in value]
    return str(value)


def _bounded(value: Any, max_chars: int) -> Any:
    """Keep an event payload JSON-serializable and below ``max_chars``.

    Large strings are replaced by a head/tail preview with an explicit marker.
    Lists/dicts are walked first so a single huge tool result cannot dominate
    the event log.  The full original remains available in the conversation
    message/tool result storage where applicable.
    """
    value = _json_safe(value)
    try:
        raw = json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    except (TypeError, ValueError):
        return {"truncated": True, "preview": str(value)[:max_chars]}
    if len(raw) <= max_chars:
        return value

    def shrink(node: Any, budget: int, depth: int = 0) -> Any:
        if isinstance(node, str):
            if len(node) <= budget:
                return node
            head = max(1, int(budget * 0.75))
            tail = max(0, budget - head - 32)
            if tail:
                return node[:head] + "…[middle pruned]…" + node[-tail:]
            return node[:budget] + "…"
        if depth > 8:
            return _json_safe(str(node))[:max(1, budget)]
        if isinstance(node, list):
            out: List[Any] = []
            per = max(80, budget // max(1, min(len(node), 40)))
            for item in node[:40]:
                out.append(shrink(item, per, depth + 1))
            if len(node) > 40:
                out.append({"truncated": True, "omitted_items": len(node) - 40})
            return out
        if isinstance(node, dict):
            out_dict: Dict[str, Any] = {}
            keys = list(node.keys())
            per = max(80, budget // max(1, min(len(keys), 24)))
            for key in keys[:24]:
                out_dict[key] = shrink(node[key], per, depth + 1)
            if len(keys) > 24:
                out_dict["_truncated_keys"] = len(keys) - 24
            return out_dict
        return node

    return shrink(value, max(200, max_chars - 200))


def _fit_request_messages(data: Dict[str, Any], max_chars: int) -> Dict[str, Any]:
    """Keep the most recent messages that fit in one request/header event."""
    msgs = data.get("messages")
    if not isinstance(msgs, list) or not msgs:
        return data
    for keep in range(len(msgs), 0, -1):
        candidate = dict(data)
        candidate["messages"] = msgs[-keep:]
        if keep < len(msgs):
            candidate["messages_truncated"] = True
            candidate["omitted_messages"] = len(msgs) - keep
        try:
            raw = json.dumps(_json_safe(candidate), ensure_ascii=False, separators=(",", ":"))
        except (TypeError, ValueError):
            return data
        if len(raw) <= max_chars:
            return candidate
    candidate = dict(data)
    candidate["messages"] = msgs[-1:]
    candidate["messages_truncated"] = True
    candidate["omitted_messages"] = max(0, len(msgs) - 1)
    return candidate


class SessionEventLog:
    """In-memory append-only event log for one agent turn."""

    def __init__(self, *, trace_id: str = "", question: str = "",
                 max_event_chars: int = DEFAULT_MAX_EVENT_CHARS):
        self.trace_id = str(trace_id or "")
        self.question = str(question or "")
        self.max_event_chars = max(1024, int(max_event_chars))
        self._seq = 0
        self._events: List[Dict[str, Any]] = []
        self._started = time.time()

    def append(self, event_type: str, data: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        self._seq += 1
        payload = data or {}
        if event_type == "request/header" and isinstance(payload, dict):
            payload = _fit_request_messages(payload, self.max_event_chars)
        event = {
            "seq": self._seq,
            "type": str(event_type),
            "time": round(time.time(), 6),
            "data": _bounded(payload, self.max_event_chars),
        }
        self._events.append(event)
        return event

    def events(self) -> List[Dict[str, Any]]:
        return list(self._events)

    def to_list(self) -> List[Dict[str, Any]]:
        return [dict(e) for e in self._events]

    def project(self) -> List[Dict[str, Any]]:
        return project_messages(self._events)

    def summary(self) -> Dict[str, Any]:
        counts: Dict[str, int] = {}
        for event in self._events:
            key = str(event.get("type") or "unknown")
            counts[key] = counts.get(key, 0) + 1
        return {
            "trace_id": self.trace_id,
            "event_count": len(self._events),
            "types": counts,
            "elapsed_ms": round((time.time() - self._started) * 1000.0, 1),
        }


def derive_messages(events: Iterable[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Reconstruct the model-visible message list from recorded turn events.

    ``system/message``, ``context/message``, ``user/message``,
    ``assistant/message`` and ``tool/result`` are folded in event order.
    Attempts, headers, verification and turn metadata are intentionally ignored.
    """
    messages: List[Dict[str, Any]] = []
    last_request: Optional[List[Dict[str, Any]]] = None
    for event in events or []:
        if not isinstance(event, dict):
            continue
        kind = str(event.get("type") or "")
        data = event.get("data") if isinstance(event.get("data"), dict) else {}
        if kind == "request/header" and isinstance(data.get("messages"), list):
            snapshot = [dict(m) for m in data["messages"] if isinstance(m, dict)]
            if snapshot:
                last_request = snapshot
        if kind in ("system/message", "context/message"):
            role = "system" if kind == "system/message" else str(data.get("role") or "user")
            content = data.get("content")
            if isinstance(content, str):
                messages.append({"role": role, "content": content})
        elif kind == "user/message":
            content = data.get("content")
            if isinstance(content, str):
                messages.append({"role": "user", "content": content})
        elif kind == "assistant/message":
            msg: Dict[str, Any] = {"role": "assistant", "content": str(data.get("content") or "")}
            calls = data.get("tool_calls")
            if isinstance(calls, list) and calls:
                msg["tool_calls"] = calls
            messages.append(msg)
        elif kind == "tool/result":
            call_id = data.get("tool_call_id") or data.get("call_id") or ""
            messages.append({
                "role": "tool",
                "tool_call_id": str(call_id),
                "content": str(data.get("content") or ""),
            })
    # A request snapshot is the exact post-compaction model-visible history.
    return last_request if last_request is not None else messages


def _message_from_event(event: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Map one semantic session event to the model-visible message it recorded."""
    kind = str(event.get("type") or "")
    data = event.get("data") if isinstance(event.get("data"), dict) else {}
    if kind in ("system/message", "context/message"):
        role = "system" if kind == "system/message" else str(data.get("role") or "user")
        content = data.get("content")
        if not isinstance(content, str):
            return None
        msg: Dict[str, Any] = {"role": role, "content": content}
        calls = data.get("tool_calls")
        if role == "assistant" and isinstance(calls, list) and calls:
            msg["tool_calls"] = calls
        return msg
    if kind == "user/message":
        content = data.get("content")
        return {"role": "user", "content": content} if isinstance(content, str) else None
    if kind == "assistant/message":
        msg = {"role": "assistant", "content": str(data.get("content") or "")}
        calls = data.get("tool_calls")
        if isinstance(calls, list) and calls:
            msg["tool_calls"] = calls
        return msg
    if kind == "tool/result":
        return {
            "role": "tool",
            "tool_call_id": str(data.get("tool_call_id") or data.get("call_id") or ""),
            "content": str(data.get("content") or ""),
        }
    return None


def project_messages(events: Iterable[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Canonical transcript projection from the append-only event log.

    The last ``request/header`` snapshot is the exact post-compaction model
    context at that point; semantic message events after that snapshot (final
    assistant answer, internal retries/revisions, notifications, tool results)
    are folded on top.  Unlike :func:`derive_messages` (which keeps the legacy
    last-request snapshot semantics for release-gate fixtures) this returns the
    complete current transcript, including the final assistant answer.
    """
    items = [dict(e) for e in (events or []) if isinstance(e, dict)]
    anchor_idx: Optional[int] = None
    base: Optional[List[Dict[str, Any]]] = None
    for idx, event in enumerate(items):
        if event.get("type") != "request/header":
            continue
        data = event.get("data") if isinstance(event.get("data"), dict) else {}
        snapshot = data.get("messages")
        if isinstance(snapshot, list) and snapshot:
            base = [dict(m) for m in snapshot if isinstance(m, dict)]
            anchor_idx = idx
    if base is not None and anchor_idx is not None:
        messages: List[Dict[str, Any]] = list(base)
        tail = items[anchor_idx + 1:]
    else:
        messages = []
        tail = items
    for event in tail:
        if event.get("type") in ("request/header", "system/message", "goal/message"):
            continue
        msg = _message_from_event(event)
        if msg is not None:
            messages.append(msg)
    return messages


def event_type_counts(events: Iterable[Dict[str, Any]]) -> Dict[str, int]:
    counts: Dict[str, int] = {}
    for event in events or []:
        if not isinstance(event, dict):
            continue
        key = str(event.get("type") or "unknown")
        counts[key] = counts.get(key, 0) + 1
    return counts


def events_for_storage(events: Iterable[Dict[str, Any]], *, max_total_chars: int = 2_000_000) -> List[Dict[str, Any]]:
    """Bound a whole turn's event list before persisting it.

    Individual events are already bounded.  If a very long turn still exceeds
    the total budget, keep the earliest and latest events and mark the middle
    as omitted so replay can at least inspect the turn boundary.
    """
    items = [dict(e) for e in (events or []) if isinstance(e, dict)]
    if not items:
        return []
    total = 0
    for event in items:
        try:
            total += len(json.dumps(event, ensure_ascii=False, separators=(",", ":")))
        except (TypeError, ValueError):
            total += len(str(event))
        if total <= max_total_chars:
            continue
        # Keep prefix and suffix; drop a middle slice.
        keep = max(4, len(items) // 3)
        prefix = items[:keep]
        suffix = items[-keep:]
        omitted = max(0, len(items) - len(prefix) - len(suffix))
        marker = {
            "seq": prefix[-1].get("seq", 0) if prefix else 0,
            "type": "log/omitted",
            "time": time.time(),
            "data": {"omitted_events": omitted},
        }
        return prefix + [marker] + suffix
    return items


def validate_replay(events: Iterable[Dict[str, Any]]) -> Dict[str, Any]:
    """Audit a session event log for replay integrity.

    Checks monotonic sequence order, dangling/orphan tool results, the
    projection prefix against the last request snapshot and compaction
    checkpoints.  Returns ``{"ok", "issues", "messages", ...}``; callers use
    this in tests and diagnostics without mutating the events.
    """
    items = [dict(e) for e in (events or []) if isinstance(e, dict)]
    issues: List[str] = []
    last_seq = 0
    seen_seq = set()
    for idx, event in enumerate(items):
        try:
            seq = int(event.get("seq"))
        except (TypeError, ValueError):
            issues.append("event %d has non-integer seq" % idx)
            continue
        if seq <= last_seq or seq in seen_seq:
            issues.append("non-monotonic seq at event %d (%s after %s)" % (idx, seq, last_seq))
        if seq in seen_seq:
            issues.append("duplicate seq %s" % seq)
        seen_seq.add(seq)
        last_seq = max(last_seq, seq)
        if not str(event.get("type") or ""):
            issues.append("event %d has empty type" % idx)

    messages = project_messages(items)
    legacy = derive_messages(items)
    pending_calls: Dict[str, str] = {}
    for idx, msg in enumerate(messages):
        role = str(msg.get("role") or "")
        if role == "assistant":
            for call in msg.get("tool_calls") or []:
                if not isinstance(call, dict):
                    continue
                cid = str(call.get("id") or "")
                if cid:
                    pending_calls[cid] = str((call.get("function") or {}).get("name") or "?")
        elif role == "tool":
            cid = str(msg.get("tool_call_id") or "")
            if not cid:
                issues.append("tool message %d missing tool_call_id" % idx)
            elif cid not in pending_calls:
                issues.append("orphan tool result %s at message %d" % (cid, idx))
            else:
                pending_calls.pop(cid, None)

    last_request: Optional[List[Dict[str, Any]]] = None
    for event in items:
        if event.get("type") != "request/header":
            continue
        data = event.get("data") if isinstance(event.get("data"), dict) else {}
        snap = data.get("messages")
        if isinstance(snap, list) and snap:
            last_request = [dict(m) for m in snap if isinstance(m, dict)]
    if last_request is not None:
        if len(last_request) > len(messages) or messages[:len(last_request)] != last_request:
            issues.append("projected transcript does not start with last request snapshot")

    compactions = [e for e in items if e.get("type") == "compaction"]
    for event in compactions:
        data = event.get("data") if isinstance(event.get("data"), dict) else {}
        aw = data.get("active_work")
        if aw is not None:
            if not isinstance(aw, dict):
                issues.append("compaction active_work is not an object")
            elif not aw.get("original_request"):
                issues.append("compaction active_work missing original_request")
    active_blocks = 0
    for msg in messages:
        content = msg.get("content")
        if isinstance(content, str):
            active_blocks += content.count("<active-work>\nOriginal request:")
    return {
        "ok": not issues,
        "issues": issues,
        "event_count": len(items),
        "types": event_type_counts(items),
        "messages": messages,
        "legacy_messages": legacy,
        "last_request": last_request,
        "compactions": len(compactions),
        "active_work_blocks": active_blocks,
        "pending_tool_calls": sorted(pending_calls.keys()),
    }
