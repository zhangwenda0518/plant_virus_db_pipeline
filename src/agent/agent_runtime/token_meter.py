# -*- coding: utf-8 -*-
"""Token pressure estimation for agent context compaction.

Uses a deterministic, provider-agnostic heuristic (CJK characters ~= 1 token,
other text ~= 4 chars/token) plus tool-schema overhead.  The goal is safe
threshold detection, not exact billing; actual provider usage is still recorded
from API responses by ``AgentLoop``.
"""
from __future__ import annotations

import json
import os
import re
from typing import Any, Dict, Iterable, List, Optional

CJK_RE = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]")


def _env_int(name: str, default: int) -> int:
    raw = str(os.environ.get(name, "") or "").strip()
    try:
        value = int(raw)
    except (TypeError, ValueError):
        return default
    return value if value > 0 else default


def _env_float(name: str, default: float) -> float:
    raw = str(os.environ.get(name, "") or "").strip()
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return default
    return value if 0 < value < 1 else default


def estimate_text_tokens(text: Any) -> int:
    if text is None:
        return 0
    if not isinstance(text, str):
        try:
            text = json.dumps(text, ensure_ascii=False, separators=(",", ":"), default=str)
        except (TypeError, ValueError):
            text = str(text)
    if not text:
        return 0
    cjk = len(CJK_RE.findall(text))
    other = max(0, len(text) - cjk)
    return cjk + max(1, (other + 3) // 4)


def estimate_message_tokens(message: Dict[str, Any]) -> int:
    if not isinstance(message, dict):
        return 0
    total = 4
    content = message.get("content")
    if isinstance(content, str):
        total += estimate_text_tokens(content)
    elif content is not None:
        total += estimate_text_tokens(content)
    calls = message.get("tool_calls")
    if calls:
        total += estimate_text_tokens(calls)
    return total


def estimate_messages_tokens(messages: Iterable[Dict[str, Any]],
                             tools: Optional[List[Dict[str, Any]]] = None) -> int:
    total = sum(estimate_message_tokens(m) for m in (messages or []))
    if tools:
        total += estimate_text_tokens(tools)
    return total


class TokenMeter:
    """Context-window pressure calculator with per-model env overrides."""

    def __init__(self, *, context_window: int = 1_000_000,
                 output_reserve: int = 8_192,
                 headroom_tokens: int = 65_536,
                 threshold_ratio: float = 0.8,
                 retain_ratio: float = 0.16):
        self.context_window = max(4096, int(context_window))
        self.output_reserve = max(0, int(output_reserve))
        self.headroom_tokens = max(0, int(headroom_tokens))
        self.threshold_ratio = max(0.1, min(0.95, float(threshold_ratio)))
        self.retain_ratio = max(0.02, min(0.6, float(retain_ratio)))
        self.threshold_tokens = self._threshold()
        self.retain_tokens = max(512, int((self.context_window - self.output_reserve) * self.retain_ratio))

    def _threshold(self) -> int:
        by_ratio = int(self.context_window * self.threshold_ratio)
        by_headroom = self.context_window - self.output_reserve - self.headroom_tokens
        return max(1024, min(by_ratio, by_headroom))

    @classmethod
    def from_env(cls) -> "TokenMeter":
        return cls(
            context_window=_env_int("PVDB_AGENT_CONTEXT_WINDOW", 1_000_000),
            output_reserve=_env_int("PVDB_AGENT_OUTPUT_RESERVE", 8_192),
            headroom_tokens=_env_int("PVDB_AGENT_COMPACTION_HEADROOM", 65_536),
            threshold_ratio=_env_float("PVDB_AGENT_COMPACTION_THRESHOLD_RATIO", 0.8),
            retain_ratio=_env_float("PVDB_AGENT_COMPACTION_RETAIN_RATIO", 0.16),
        )

    def measure(self, messages: Iterable[Dict[str, Any]],
                tools: Optional[List[Dict[str, Any]]] = None) -> Dict[str, Any]:
        tokens = estimate_messages_tokens(messages, tools)
        pressure = tokens / float(max(1, self.context_window))
        return {
            "tokens": tokens,
            "context_window": self.context_window,
            "threshold_tokens": self.threshold_tokens,
            "retain_tokens": self.retain_tokens,
            "pressure": round(pressure, 4),
            "should_compact": tokens > self.threshold_tokens,
        }
