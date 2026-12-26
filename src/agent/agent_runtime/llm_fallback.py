# -*- coding: utf-8 -*-
"""Primary/backup model chain with a per-candidate circuit breaker.

The in-product agent normally uses one provider/model, but a provider quota or
network outage should not fail the whole turn when a configured backup model is
available.  ``FallbackLLMClient`` keeps the same callable/stream_chat surface
as the concrete clients so ``AgentLoop`` does not need provider-specific code.

Safety rules:

* context-overflow errors are never failed over (AgentLoop compacts and retries
  the same request);
* after a stream has already emitted text/thinking deltas there is no silent
  switch (that would duplicate or mix two answers);
* each candidate has an independent breaker so one failed provider cannot block
  the healthy backup, and a recovered provider re-enters after the cooldown.
"""
from __future__ import annotations

import os
import threading
import time
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from .compaction import is_context_overflow_error


def _env_int(name: str, default: int, low: int = 1, high: int = 1000) -> int:
    try:
        value = int(str(os.environ.get(name, "") or "").strip())
    except (TypeError, ValueError):
        return default
    return max(low, min(high, value))


def _env_float(name: str, default: float, low: float = 0.1, high: float = 3600.0) -> float:
    try:
        value = float(str(os.environ.get(name, "") or "").strip())
    except (TypeError, ValueError):
        return default
    return max(low, min(high, value))


class CircuitBreaker:
    """Small thread-safe closed/open circuit breaker keyed by candidate id."""

    def __init__(self, *, failure_threshold: int = 2, cooldown_s: float = 60.0,
                 now_fn: Optional[Callable[[], float]] = None):
        self.failure_threshold = max(1, int(failure_threshold))
        self.cooldown_s = max(0.1, float(cooldown_s))
        self._now = now_fn or time.time
        self._lock = threading.Lock()
        self._state: Dict[str, Dict[str, Any]] = {}

    def _entry(self, key: str) -> Dict[str, Any]:
        return self._state.setdefault(key, {
            "failures": 0, "opened_until": 0.0, "last_error": "",
            "last_success": 0.0, "last_failure": 0.0,
        })

    def allow(self, key: str) -> bool:
        now = self._now()
        with self._lock:
            entry = self._entry(str(key))
            return float(entry.get("opened_until") or 0.0) <= now

    def record_success(self, key: str) -> None:
        now = self._now()
        with self._lock:
            entry = self._entry(str(key))
            entry["failures"] = 0
            entry["opened_until"] = 0.0
            entry["last_success"] = now
            entry["last_error"] = ""

    def record_failure(self, key: str, error: Any = "") -> None:
        now = self._now()
        with self._lock:
            entry = self._entry(str(key))
            entry["failures"] = int(entry.get("failures") or 0) + 1
            entry["last_failure"] = now
            entry["last_error"] = str(error or "")[:300]
            if entry["failures"] >= self.failure_threshold:
                entry["opened_until"] = now + self.cooldown_s

    def snapshot(self, key: Optional[str] = None) -> Any:
        with self._lock:
            if key is not None:
                return dict(self._entry(str(key)))
            return {k: dict(v) for k, v in self._state.items()}

    def reset(self, key: Optional[str] = None) -> None:
        with self._lock:
            if key is None:
                self._state.clear()
            else:
                self._state.pop(str(key), None)


_DEFAULT_BREAKER: Optional[CircuitBreaker] = None
_DEFAULT_LOCK = threading.Lock()


def get_default_breaker() -> CircuitBreaker:
    """Process-wide breaker shared across requests (config read from env)."""
    global _DEFAULT_BREAKER
    if _DEFAULT_BREAKER is None:
        with _DEFAULT_LOCK:
            if _DEFAULT_BREAKER is None:
                _DEFAULT_BREAKER = CircuitBreaker(
                    failure_threshold=_env_int("PVDB_AGENT_MODEL_FAILURE_THRESHOLD", 2),
                    cooldown_s=_env_float("PVDB_AGENT_MODEL_COOLDOWN_S", 60.0),
                )
    return _DEFAULT_BREAKER


def reset_default_breaker() -> None:
    """Test/ops helper: clear global breaker state."""
    global _DEFAULT_BREAKER
    with _DEFAULT_LOCK:
        _DEFAULT_BREAKER = None


_NON_FAILOVER_RE = (
    "context overflow", "context length", "context window", "prompt is too long",
    "too many tokens", "maximum context length", "超过", "上下文",
    "cancelled", "canceled", "deadline", "turn lock lost",
    "http 400", "http 413", "http 422", "redirected",
)


def should_failover(exc: BaseException) -> bool:
    """Whether an exception from one candidate warrants trying the next one."""
    if is_context_overflow_error(exc):
        return False
    if type(exc).__name__.lower().startswith("contextoverflow"):
        return False
    low = str(exc or "").lower()
    if any(token in low for token in _NON_FAILOVER_RE):
        return False
    return True


def _candidate_key(client: Any, fallback_key: str = "") -> str:
    model = getattr(client, "used_model", None) or getattr(client, "model", None) or "?"
    provider = getattr(client, "provider_id", None) or getattr(client, "provider", None) or ""
    body = "%s:%s" % (provider, model) if provider else str(model)
    return str(fallback_key or body)


def _actual_model(client: Any, result: Any = None, fallback_key: str = "") -> str:
    model = getattr(client, "used_model", None) or getattr(client, "model", None)
    if isinstance(result, dict):
        meta = result.get("_meta") if isinstance(result.get("_meta"), dict) else {}
        model = meta.get("response_model") or model
        params = meta.get("model_params") if isinstance(meta.get("model_params"), dict) else {}
        model = params.get("model") or model
    if model:
        return str(model)
    if fallback_key and ":" in fallback_key:
        return fallback_key.split(":", 1)[1]
    return str(fallback_key or "unknown")


class FallbackLLMClient:
    """Try configured candidates in order, honoring a shared circuit breaker."""

    def __init__(self, candidates: Sequence[Tuple[str, Any]], *,
                 breaker: Optional[CircuitBreaker] = None):
        cleaned: List[Tuple[str, Any]] = []
        seen = set()
        for item in candidates or []:
            if isinstance(item, (tuple, list)) and len(item) == 2:
                key, client = item
            else:
                client = item
                key = _candidate_key(client)
            key = str(key or _candidate_key(client))
            if not client or key in seen:
                continue
            seen.add(key)
            cleaned.append((key, client))
        if not cleaned:
            raise ValueError("FallbackLLMClient requires at least one candidate")
        self.candidates: List[Tuple[str, Any]] = cleaned
        self.breaker = breaker or get_default_breaker()
        self._active_index = 0
        primary = cleaned[0][1]
        self._primary_model = str(getattr(primary, "model", None) or "unknown")
        self._primary_answer_model = str(getattr(primary, "answer_model", None) or self._primary_model)
        self._used_model = str(getattr(primary, "used_model", None) or self._primary_model)
        self.last_fallback: Optional[Dict[str, Any]] = None
        self.last_failed_keys: List[str] = []

    @property
    def model(self) -> str:
        return self._primary_model

    @property
    def answer_model(self) -> str:
        return self._primary_answer_model

    @property
    def used_model(self) -> str:
        return self._used_model

    @used_model.setter
    def used_model(self, value: Any) -> None:
        if value:
            self._used_model = str(value)

    @property
    def max_tokens(self) -> Optional[int]:
        client = self.candidates[self._active_index][1]
        return getattr(client, "max_tokens", None) or getattr(
            self.candidates[0][1], "max_tokens", None)

    @property
    def supports_streaming(self) -> bool:
        return any(callable(getattr(c, "stream_chat", None))
                   for _key, c in self.candidates)

    def _mark_success(self, idx: int, key: str, client: Any, result: Any) -> None:
        self._active_index = idx
        actual = _actual_model(client, result, key)
        self.used_model = actual
        if idx <= 0:
            return
        self.last_fallback = {
            "from": self._primary_model,
            "to": actual,
            "candidate": key,
            "index": idx,
        }
        if isinstance(result, dict):
            meta = result.setdefault("_meta", {})
            if isinstance(meta, dict):
                meta["fallback_used"] = True
                meta["fallback_from"] = self._primary_model
                meta["fallback_model"] = actual
                meta["fallback_index"] = idx
                params = meta.get("model_params")
                if isinstance(params, dict):
                    params["model"] = actual

    def _open_error(self) -> Exception:
        try:
            from .agent_loop import LLMError
            return LLMError("all configured LLM models are unavailable or circuit-open")
        except Exception:
            return RuntimeError("all configured LLM models are unavailable or circuit-open")

    def _all_failed_error(self, errors: List[Tuple[str, BaseException]]) -> BaseException:
        if not errors:
            return self._open_error()
        last_key, last_exc = errors[-1]
        if isinstance(last_exc, Exception):
            try:
                from .agent_loop import LLMError
                if isinstance(last_exc, LLMError):
                    return last_exc
                return LLMError("all configured LLM models failed (last %s: %s)" % (
                    last_key, str(last_exc)[:240]))
            except Exception:
                pass
            return last_exc
        return self._open_error()

    def __call__(self, messages: List[Dict[str, Any]],
                 tools: List[Dict[str, Any]]) -> Any:
        errors: List[Tuple[str, BaseException]] = []
        self.last_failed_keys = []
        for idx, (key, client) in enumerate(self.candidates):
            if not self.breaker.allow(key):
                self.last_failed_keys.append(key + "#circuit_open")
                continue
            try:
                result = client(messages, tools)
            except Exception as exc:
                if not should_failover(exc):
                    raise
                self.breaker.record_failure(key, exc)
                errors.append((key, exc))
                self.last_failed_keys.append(key)
                continue
            self.breaker.record_success(key)
            self._mark_success(idx, key, client, result)
            return result
        raise self._all_failed_error(errors)

    def stream_chat(self, messages: List[Dict[str, Any]],
                    tools: List[Dict[str, Any]],
                    on_text_delta: Optional[Callable[[str], Any]] = None,
                    timeout: Optional[float] = None,
                    on_thinking_delta: Optional[Callable[[str], Any]] = None) -> Any:
        errors: List[Tuple[str, BaseException]] = []
        self.last_failed_keys = []
        for idx, (key, client) in enumerate(self.candidates):
            if not self.breaker.allow(key):
                self.last_failed_keys.append(key + "#circuit_open")
                continue
            emitted = {"text": False, "thinking": False}

            def _text_cb(chunk: str, _emitted=emitted) -> None:
                if chunk:
                    _emitted["text"] = True
                if on_text_delta is not None:
                    on_text_delta(chunk)

            def _thinking_cb(chunk: str, _emitted=emitted) -> None:
                if chunk:
                    _emitted["thinking"] = True
                if on_thinking_delta is not None:
                    on_thinking_delta(chunk)

            try:
                stream_fn = getattr(client, "stream_chat", None)
                if callable(stream_fn):
                    kwargs: Dict[str, Any] = {}
                    if on_text_delta is not None:
                        kwargs["on_text_delta"] = _text_cb
                    if on_thinking_delta is not None:
                        try:
                            import inspect
                            params = inspect.signature(stream_fn).parameters
                            if "on_thinking_delta" in params:
                                kwargs["on_thinking_delta"] = _thinking_cb
                        except (TypeError, ValueError):
                            pass
                    if timeout is not None:
                        try:
                            import inspect
                            if "timeout" in inspect.signature(stream_fn).parameters:
                                kwargs["timeout"] = timeout
                        except (TypeError, ValueError):
                            pass
                    result = stream_fn(messages, tools, **kwargs)
                else:
                    result = client(messages, tools)
            except Exception as exc:
                if not should_failover(exc):
                    raise
                if emitted["text"] or emitted["thinking"]:
                    # Some deltas already reached the client: do not mix a
                    # second model's output into this answer.
                    self.breaker.record_failure(key, exc)
                    raise
                self.breaker.record_failure(key, exc)
                errors.append((key, exc))
                self.last_failed_keys.append(key)
                continue
            self.breaker.record_success(key)
            self._mark_success(idx, key, client, result)
            if idx > 0 and callable(getattr(client, "stream_chat", None)) is False \
                    and on_text_delta is not None and isinstance(result, dict):
                # Non-streaming fallback: let AgentLoop emit the final answer
                # chunks as usual (streamed_this_call stays False server-side).
                pass
            return result
        raise self._all_failed_error(errors)
