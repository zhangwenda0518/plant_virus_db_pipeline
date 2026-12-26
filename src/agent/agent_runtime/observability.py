# -*- coding: utf-8 -*-
"""Thread-safe, dependency-free in-process metrics for the PVDP Agent runtime.

The collector keeps bounded histograms (fixed-size sample buffers) and scalar
counters under a re-entrant lock.  It is intentionally process-local: the SLO
checker (``scripts/check_agent_slo.py``) can either import ``snapshot()`` or
read a JSON snapshot produced by another process.

Public API
----------
``observe(event, **fields)``
    Generic event router accepting e.g. ``agent_request``, ``llm_call``,
    ``tool_call``, ``verification``, ``rag_retrieval``, ``claims``,
    ``conflict`` and ``memory_hit``.
``record_*`` helpers
    Typed helpers for the same events (see below).
``snapshot()``
    Returns counters, totals, averages, error rates and p50/p95/p99 latency
    percentiles as a plain JSON-serialisable dict.
``reset()``
    Clears all metrics (used by tests).

All durations are stored in seconds; cost is stored in USD.
"""
from __future__ import annotations

import math
import threading
import time
from collections import deque
from typing import Any, Deque, Dict, Iterable, List, Optional, Tuple

MAX_HIST_SAMPLES = 4096
MAX_DIMENSION_KEYS = 128

_MODE_ALIASES = {
    "fast": "fast", "chat": "fast", "standard": "fast", "default": "fast",
    "deep": "deep", "deep_analysis": "deep", "analysis": "deep",
}


def _round(value: float, digits: int = 6) -> float:
    try:
        return round(float(value), digits)
    except (TypeError, ValueError):
        return 0.0


def _percentile(sorted_values: List[float], pct: float) -> float:
    """Linearly interpolated percentile (numpy-style) on sorted values."""
    n = len(sorted_values)
    if not n:
        return 0.0
    if n == 1:
        return float(sorted_values[0])
    pos = (n - 1) * (float(pct) / 100.0)
    lower = int(math.floor(pos))
    upper = min(lower + 1, n - 1)
    frac = pos - lower
    return float(sorted_values[lower]) + (float(sorted_values[upper]) -
                                          float(sorted_values[lower])) * frac


class _Histogram:
    """Bounded latency/value histogram with exact total count and sum."""

    __slots__ = ("_samples", "_count", "_sum", "_errors")

    def __init__(self, max_samples: int = MAX_HIST_SAMPLES) -> None:
        self._samples: Deque[float] = deque(maxlen=max(1, int(max_samples)))
        self._count = 0
        self._sum = 0.0
        self._errors = 0

    def add(self, value: Any, error: bool = False) -> None:
        try:
            numeric = float(value)
        except (TypeError, ValueError):
            numeric = 0.0
        if numeric != numeric or numeric in (float("inf"), float("-inf")):
            numeric = 0.0
        self._samples.append(numeric)
        self._count += 1
        self._sum += numeric
        if error:
            self._errors += 1

    def snapshot(self, include_errors: bool = True) -> Dict[str, Any]:
        samples = sorted(self._samples)
        count = self._count
        out: Dict[str, Any] = {
            "count": count,
            "total": count,
            "sum": _round(self._sum),
            "avg": _round(self._sum / count) if count else 0.0,
            "mean": _round(self._sum / count) if count else 0.0,
            "min": _round(samples[0]) if samples else 0.0,
            "max": _round(samples[-1]) if samples else 0.0,
            "p50": _round(_percentile(samples, 50.0)),
            "p95": _round(_percentile(samples, 95.0)),
            "p99": _round(_percentile(samples, 99.0)),
            "samples_retained": len(samples),
        }
        if include_errors:
            errors = self._errors
            out["errors"] = errors
            out["error_rate"] = _round(errors / count) if count else 0.0
        return out


def _coerce_seconds(fields: Dict[str, Any], keys: Iterable[str]) -> Optional[float]:
    for key in keys:
        if key in fields and fields[key] is not None:
            try:
                return float(fields[key])
            except (TypeError, ValueError):
                continue
    return None


def _coerce_bool(value: Any) -> bool:
    if isinstance(value, str):
        return value.strip().lower() in ("1", "true", "yes", "on")
    return bool(value)


def _coerce_int(value: Any, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _coerce_float(value: Any, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _normalise_mode(mode: Any) -> str:
    raw = str(mode or "fast").strip().lower()
    return _MODE_ALIASES.get(raw, raw or "fast")


def _normalise_verification_status(status: Any) -> str:
    raw = str(status or "passed").strip().lower()
    if raw in ("passed", "pass", "ok", "success", "succeeded"):
        return "passed"
    if raw in ("warning", "warn", "warnings"):
        return "warning"
    if raw in ("failed", "fail", "error", "errors"):
        return "failed"
    return "warning" if raw else "passed"


class MetricsCollector:
    """Thread-safe in-process metrics collector."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self.reset()

    # ------------------------------------------------------------------ reset
    def reset(self) -> None:
        with self._lock:
            self._agent_total = 0
            self._agent_errors = 0
            self._agent_by_mode: Dict[str, Dict[str, int]] = {}
            self._request_duration = _Histogram()
            self._queue_wait = _Histogram()
            self._llm_calls = 0
            self._llm_errors = 0
            self._llm_prompt_tokens = 0
            self._llm_completion_tokens = 0
            self._llm_tokens = 0
            self._llm_cost_usd = 0.0
            self._llm_duration = _Histogram()
            self._llm_by_mode: Dict[str, Dict[str, Any]] = {}
            self._tool_calls = 0
            self._tool_errors = 0
            self._tool_by_name: Dict[str, Dict[str, int]] = {}
            self._verification_passed = 0
            self._verification_warning = 0
            self._verification_failed = 0
            self._verification_revisions = 0
            self._rag_retrieval = _Histogram()
            self._claims_supported = 0
            self._claims_unsupported = 0
            self._conflicts = 0
            self._memory_hits = 0
            self._domain_gate_total = 0
            self._domain_gate_allowed = 0
            self._domain_gate_rejected = 0
            self._domain_gate_by_mode: Dict[str, int] = {}
            self._domain_gate_by_reason: Dict[str, int] = {}
            self._feedback_total = 0
            self._feedback_positive = 0
            self._feedback_negative = 0
            self._feedback_implicit = 0
            self._feedback_by_reason: Dict[str, int] = {}
            self._feedback_by_source: Dict[str, int] = {}
            self._unknown_events: Dict[str, int] = {}

    # ------------------------------------------------------------- recording
    def record_feedback(self, rating: Any = "up", *,
                        reason: Any = "other", implicit: bool = False,
                        source: Any = "web") -> None:
        """Record explicit/implicit user feedback scopes (no free text or user ids)."""
        value = rating.strip().lower() if isinstance(rating, str) else rating
        if isinstance(value, int) and not isinstance(value, bool) and 1 <= value <= 5:
            value = "up" if value >= 4 else "down"
        if value not in ("up", "down"):
            raise ValueError("rating must be 'up', 'down' or an integer 1-5")
        reason_key = str(reason or "other").strip().lower()[:32] or "other"
        if reason_key not in {"wrong_answer", "missing_evidence", "citation_issue",
                              "tool_error", "outdated", "confusing", "other",
                              "helpful", "implicit_repeat", "implicit_regenerate"}:
            reason_key = "other"
        source_key = str(source or "web").strip().lower()[:24] or "web"
        with self._lock:
            self._feedback_total += 1
            if value == "up":
                self._feedback_positive += 1
            else:
                self._feedback_negative += 1
            if implicit:
                self._feedback_implicit += 1
            if len(self._feedback_by_reason) < 32 or reason_key in self._feedback_by_reason:
                self._feedback_by_reason[reason_key] = self._feedback_by_reason.get(reason_key, 0) + 1
            if len(self._feedback_by_source) < 16 or source_key in self._feedback_by_source:
                self._feedback_by_source[source_key] = self._feedback_by_source.get(source_key, 0) + 1

    def record_agent_request(self, mode: Any = "fast", duration_s: Any = None,
                             queue_wait_s: Any = None, error: bool = False,
                             **fields: Any) -> None:
        mode_key = _normalise_mode(mode)
        if duration_s is None:
            duration_s = fields.get("duration", fields.get("latency_s",
                                fields.get("elapsed_s", fields.get("seconds",
                                fields.get("elapsed")))))
            if duration_s is None and fields.get("duration_ms") is not None:
                duration_s = _coerce_float(fields.get("duration_ms"), 0.0) / 1000.0
        if queue_wait_s is None:
            queue_wait_s = fields.get("queue_wait", fields.get("queue_s",
                                  fields.get("wait_s", fields.get("queue_wait_seconds"))))
            if queue_wait_s is None and fields.get("queue_wait_ms") is not None:
                queue_wait_s = _coerce_float(fields.get("queue_wait_ms"), 0.0) / 1000.0
        with self._lock:
            self._agent_total += 1
            if error:
                self._agent_errors += 1
            bucket = self._agent_by_mode.get(mode_key)
            if bucket is None and len(self._agent_by_mode) < MAX_DIMENSION_KEYS:
                bucket = {"total": 0, "errors": 0}
                self._agent_by_mode[mode_key] = bucket
            if bucket is not None:
                bucket["total"] += 1
                if error:
                    bucket["errors"] += 1
            if duration_s is not None:
                self._request_duration.add(duration_s)
            if queue_wait_s is not None:
                self._queue_wait.add(queue_wait_s)

    def record_request(self, *args: Any, **kwargs: Any) -> None:
        self.record_agent_request(*args, **kwargs)

    def record_llm_call(self, mode: Any = None, error: bool = False,
                        tokens: Any = None, prompt_tokens: Any = None,
                        completion_tokens: Any = None, cost_usd: Any = None,
                        cost: Any = None, duration_s: Any = None,
                        **fields: Any) -> None:
        if duration_s is None:
            duration_s = fields.get("duration", fields.get("latency_s"))
        if tokens is None:
            tokens = fields.get("total_tokens")
        if prompt_tokens is None:
            prompt_tokens = fields.get("input_tokens")
        if completion_tokens is None:
            completion_tokens = fields.get("output_tokens")
        if cost_usd is None:
            cost_usd = cost if cost is not None else fields.get("total_cost_usd")
        p_tokens = max(0, _coerce_int(prompt_tokens, 0))
        c_tokens = max(0, _coerce_int(completion_tokens, 0))
        total_tokens = max(0, _coerce_int(tokens, 0))
        if total_tokens == 0 and (p_tokens or c_tokens):
            total_tokens = p_tokens + c_tokens
        if p_tokens == 0 and c_tokens == 0 and total_tokens:
            p_tokens = total_tokens
        call_cost = max(0.0, _coerce_float(cost_usd, 0.0))
        mode_key = _normalise_mode(mode) if mode else "default"
        with self._lock:
            self._llm_calls += 1
            if error:
                self._llm_errors += 1
            self._llm_prompt_tokens += p_tokens
            self._llm_completion_tokens += c_tokens
            self._llm_tokens += total_tokens
            self._llm_cost_usd += call_cost
            if duration_s is not None:
                self._llm_duration.add(duration_s, error=bool(error))
            bucket = self._llm_by_mode.get(mode_key)
            if bucket is None and len(self._llm_by_mode) < MAX_DIMENSION_KEYS:
                bucket = {"calls": 0, "errors": 0, "tokens": 0,
                          "prompt_tokens": 0, "completion_tokens": 0, "cost_usd": 0.0}
                self._llm_by_mode[mode_key] = bucket
            if bucket is not None:
                bucket["calls"] += 1
                if error:
                    bucket["errors"] += 1
                bucket["tokens"] += total_tokens
                bucket["prompt_tokens"] += p_tokens
                bucket["completion_tokens"] += c_tokens
                bucket["cost_usd"] = _round(bucket["cost_usd"] + call_cost)

    def record_tool_call(self, tool: Any = "", error: bool = False,
                         duration_s: Any = None, **fields: Any) -> None:
        name = str(tool or fields.get("tool_name") or fields.get("name") or
                   "unknown")[:120] or "unknown"
        with self._lock:
            self._tool_calls += 1
            if error:
                self._tool_errors += 1
            bucket = self._tool_by_name.get(name)
            if bucket is None:
                if len(self._tool_by_name) >= MAX_DIMENSION_KEYS:
                    name = "__other__"
                    bucket = self._tool_by_name.get(name)
                if bucket is None:
                    bucket = {"calls": 0, "errors": 0}
                    self._tool_by_name[name] = bucket
            bucket["calls"] += 1
            if error:
                bucket["errors"] += 1

    def record_verification(self, status: Any = "passed", revised: bool = False,
                            revision: bool = False, **fields: Any) -> None:
        key = _normalise_verification_status(status)
        with self._lock:
            if key == "passed":
                self._verification_passed += 1
            elif key == "failed":
                self._verification_failed += 1
            else:
                self._verification_warning += 1
            if revised or revision:
                self._verification_revisions += 1

    def record_verification_revision(self, count: Any = 1, **fields: Any) -> None:
        with self._lock:
            self._verification_revisions += max(0, _coerce_int(count, 1))

    def record_rag_retrieval(self, latency_s: Any = None, duration_s: Any = None,
                             error: bool = False, **fields: Any) -> None:
        if latency_s is None:
            latency_s = duration_s
        if latency_s is None:
            if fields.get("latency_ms") is not None:
                latency_s = _coerce_float(fields.get("latency_ms"), 0.0) / 1000.0
            elif fields.get("duration_ms") is not None:
                latency_s = _coerce_float(fields.get("duration_ms"), 0.0) / 1000.0
            else:
                latency_s = _coerce_seconds(
                    fields, ("latency", "elapsed_s", "elapsed", "seconds", "duration", "ms"))
                if latency_s is not None and "ms" in fields and duration_s is None:
                    latency_s = latency_s / 1000.0
        if latency_s is None:
            latency_s = 0.0
        with self._lock:
            self._rag_retrieval.add(latency_s, error=bool(error))

    def record_claim(self, supported: bool = True, count: Any = 1, **fields: Any) -> None:
        amount = max(0, _coerce_int(count, 1))
        with self._lock:
            if supported:
                self._claims_supported += amount
            else:
                self._claims_unsupported += amount

    def record_claims(self, supported: Any = 0, unsupported: Any = 0,
                      total: Any = None, **fields: Any) -> None:
        if "supported_count" in fields and not supported:
            supported = fields.get("supported_count")
        if "unsupported_count" in fields and not unsupported:
            unsupported = fields.get("unsupported_count")
        if "unverified" in fields and not unsupported:
            unsupported = fields.get("unverified")
        supported_n = max(0, _coerce_int(supported, 0))
        unsupported_n = max(0, _coerce_int(unsupported, 0))
        if total is not None:
            total_n = max(0, _coerce_int(total, 0))
            if supported_n == 0 and unsupported_n == 0 and total_n:
                supported_n = total_n
            elif supported_n + unsupported_n < total_n:
                unsupported_n = max(unsupported_n, total_n - supported_n)
        elif "claims_total" in fields:
            total_n = max(0, _coerce_int(fields.get("claims_total"), 0))
            if total_n > supported_n + unsupported_n:
                unsupported_n = total_n - supported_n
        with self._lock:
            self._claims_supported += supported_n
            self._claims_unsupported += unsupported_n

    def record_conflict(self, count: Any = 1, **fields: Any) -> None:
        with self._lock:
            self._conflicts += max(0, _coerce_int(count, 1))

    def record_conflicts(self, count: Any = 1, **fields: Any) -> None:
        self.record_conflict(count=count, **fields)

    def record_memory_hit(self, count: Any = 1, **fields: Any) -> None:
        with self._lock:
            self._memory_hits += max(0, _coerce_int(count, 1))

    def record_memory_hits(self, count: Any = 1, **fields: Any) -> None:
        self.record_memory_hit(count=count, **fields)

    def record_domain_gate(self, decision: Any = "allow", mode: Any = "regex",
                           reason: Any = "", **fields: Any) -> None:
        dec = str(decision or "allow").strip().lower()
        mode_key = str(mode or "regex").strip().lower()[:40] or "regex"
        reason_key = str(reason or "").strip().lower()[:80] or "unspecified"
        with self._lock:
            self._domain_gate_total += 1
            if dec == "reject":
                self._domain_gate_rejected += 1
            else:
                self._domain_gate_allowed += 1
            if mode_key not in self._domain_gate_by_mode and len(self._domain_gate_by_mode) >= MAX_DIMENSION_KEYS:
                mode_key = "__other__"
            self._domain_gate_by_mode[mode_key] = self._domain_gate_by_mode.get(mode_key, 0) + 1
            if reason_key not in self._domain_gate_by_reason and len(self._domain_gate_by_reason) >= MAX_DIMENSION_KEYS:
                reason_key = "__other__"
            self._domain_gate_by_reason[reason_key] = self._domain_gate_by_reason.get(reason_key, 0) + 1

    # --------------------------------------------------------- generic router
    def observe(self, event: Any, **fields: Any) -> None:
        """Route a generic event name to the matching recorder helper."""
        name = str(event or "").strip().lower().replace("-", "_").replace(".", "_")
        fields = dict(fields)
        if name in ("agent_request", "request", "agent_requests", "chat_request"):
            mode = fields.pop("mode", "fast")
            duration = fields.pop("duration_s", None)
            if duration is None:
                duration = _coerce_seconds(fields, ("duration", "latency_s", "elapsed_s", "elapsed"))
            queue_wait = fields.pop("queue_wait_s", None)
            if queue_wait is None:
                queue_wait = _coerce_seconds(fields, ("queue_wait", "queue_s", "wait_s"))
            error = _coerce_bool(fields.get("error", not fields.get("ok", True)))
            self.record_agent_request(mode=mode, duration_s=duration,
                                      queue_wait_s=queue_wait, error=error)
            return
        if name in ("llm_call", "llm", "llm_request", "llm_calls"):
            error = _coerce_bool(fields.get("error", False))
            self.record_llm_call(
                mode=fields.get("mode"),
                error=error,
                tokens=fields.get("tokens", fields.get("total_tokens")),
                prompt_tokens=fields.get("prompt_tokens", fields.get("input_tokens")),
                completion_tokens=fields.get("completion_tokens", fields.get("output_tokens")),
                cost_usd=fields.get("cost_usd", fields.get("cost")),
                duration_s=_coerce_seconds(fields, ("duration_s", "latency_s", "duration", "seconds")),
            )
            return
        if name in ("tool_call", "tool", "tool_calls"):
            error = _coerce_bool(fields.get("error", False))
            self.record_tool_call(
                tool=fields.get("tool", fields.get("name", "")),
                error=error,
                duration_s=_coerce_seconds(fields, ("duration_s", "latency_s", "duration", "seconds")),
            )
            return
        if name in ("verification", "verify", "verification_result"):
            revised = _coerce_bool(fields.get("revised", fields.get("revision", False)))
            self.record_verification(status=fields.get("status", "passed"),
                                     revised=revised)
            return
        if name in ("verification_revision", "verification_revised", "revision"):
            self.record_verification_revision(count=fields.get("count", 1))
            return
        if name in ("rag_retrieval", "rag", "rag_latency", "rag_retrieve"):
            latency = _coerce_seconds(fields, ("latency_s", "duration_s", "latency", "seconds"))
            if latency is None and "latency_ms" in fields:
                latency = _coerce_float(fields.get("latency_ms"), 0.0) / 1000.0
            self.record_rag_retrieval(latency_s=latency,
                                      error=_coerce_bool(fields.get("error", False)))
            return
        if name in ("claim", "claims", "claims_support"):
            if name == "claim" and "supported" in fields and "total" not in fields \
                    and "unsupported" not in fields:
                self.record_claim(supported=_coerce_bool(fields.get("supported", True)),
                                  count=fields.get("count", 1))
            else:
                self.record_claims(
                    supported=fields.get("supported", fields.get("supported_count", 0)),
                    unsupported=fields.get("unsupported", fields.get("unsupported_count",
                                        fields.get("unverified", 0))),
                    total=fields.get("total"),
                )
            return
        if name in ("conflict", "conflicts"):
            self.record_conflict(count=fields.get("count", 1))
            return
        if name in ("memory_hit", "memory_hits", "memory"):
            self.record_memory_hit(count=fields.get("count", 1))
            return
        if name in ("domain_gate", "gate"):
            self.record_domain_gate(decision=fields.get("decision", "allow"),
                                    mode=fields.get("mode", "regex"),
                                    reason=fields.get("reason", ""))
            return
        # Unknown events still increment a bounded generic counter by name so
        # lightweight instrumentation never raises in production paths.
        with self._lock:
            key = (name or "unknown")[:80]
            if key not in self._unknown_events and len(self._unknown_events) >= MAX_DIMENSION_KEYS:
                key = "__other__"
            self._unknown_events[key] = self._unknown_events.get(key, 0) + 1

    # -------------------------------------------------------------- snapshot
    def snapshot(self) -> Dict[str, Any]:
        with self._lock:
            agent_total = self._agent_total
            agent_errors = self._agent_errors
            by_mode = {
                mode: {
                    "total": bucket["total"],
                    "errors": bucket["errors"],
                    "error_rate": _round(bucket["errors"] / bucket["total"])
                    if bucket["total"] else 0.0,
                }
                for mode, bucket in sorted(self._agent_by_mode.items())
            }
            llm_calls = self._llm_calls
            llm_errors = self._llm_errors
            prompt_tokens = self._llm_prompt_tokens
            completion_tokens = self._llm_completion_tokens
            total_tokens = self._llm_tokens
            cost_usd = self._llm_cost_usd
            llm_by_mode = {
                mode: {
                    "calls": bucket["calls"],
                    "errors": bucket["errors"],
                    "error_rate": _round(bucket["errors"] / bucket["calls"])
                    if bucket["calls"] else 0.0,
                    "tokens": bucket["tokens"],
                    "prompt_tokens": bucket["prompt_tokens"],
                    "completion_tokens": bucket["completion_tokens"],
                    "cost_usd": _round(bucket["cost_usd"]),
                }
                for mode, bucket in sorted(self._llm_by_mode.items())
            }
            tool_calls = self._tool_calls
            tool_errors = self._tool_errors
            tool_by_name = {
                name: {
                    "calls": bucket["calls"],
                    "errors": bucket["errors"],
                    "error_rate": _round(bucket["errors"] / bucket["calls"])
                    if bucket["calls"] else 0.0,
                }
                for name, bucket in sorted(self._tool_by_name.items())
            }
            v_passed = self._verification_passed
            v_warning = self._verification_warning
            v_failed = self._verification_failed
            v_total = v_passed + v_warning + v_failed
            revisions = self._verification_revisions
            claims_supported = self._claims_supported
            claims_unsupported = self._claims_unsupported
            conflicts = self._conflicts
            memory_hits = self._memory_hits
            dg_total = self._domain_gate_total
            dg_allowed = self._domain_gate_allowed
            dg_rejected = self._domain_gate_rejected
            dg_by_mode = dict(self._domain_gate_by_mode)
            dg_by_reason = dict(self._domain_gate_by_reason)
            fb_total = self._feedback_total
            fb_pos = self._feedback_positive
            fb_neg = self._feedback_negative
            fb_implicit = self._feedback_implicit
            fb_by_reason = dict(self._feedback_by_reason)
            fb_by_source = dict(self._feedback_by_source)

            queue_snap = self._queue_wait.snapshot()
            duration_snap = self._request_duration.snapshot()
            rag_snap = self._rag_retrieval.snapshot()
            llm_duration_snap = self._llm_duration.snapshot()
            verification = {
                "passed": v_passed,
                "warning": v_warning,
                "failed": v_failed,
                "total": v_total,
                "pass_rate": _round(v_passed / v_total) if v_total else 0.0,
                "warning_rate": _round(v_warning / v_total) if v_total else 0.0,
                "fail_rate": _round(v_failed / v_total) if v_total else 0.0,
                "unverified_rate": _round((v_warning + v_failed) / v_total)
                if v_total else 0.0,
                "revisions": revisions,
            }
            claims_total = claims_supported + claims_unsupported
            claims = {
                "supported": claims_supported,
                "unsupported": claims_unsupported,
                "unverified": claims_unsupported,
                "total": claims_total,
                "support_rate": _round(claims_supported / claims_total)
                if claims_total else 0.0,
                "unverified_rate": _round(claims_unsupported / claims_total)
                if claims_total else 0.0,
            }
            unverified_rate = claims["unverified_rate"] if claims_total \
                else verification["unverified_rate"]
            llm = {
                "calls": llm_calls,
                "total": llm_calls,
                "errors": llm_errors,
                "error_rate": _round(llm_errors / llm_calls) if llm_calls else 0.0,
                "tokens": total_tokens,
                "total_tokens": total_tokens,
                "prompt_tokens": prompt_tokens,
                "completion_tokens": completion_tokens,
                "cost_usd": _round(cost_usd),
                "cost": _round(cost_usd),
                "avg_tokens_per_call": _round(total_tokens / llm_calls)
                if llm_calls else 0.0,
                "avg_cost_usd": _round(cost_usd / llm_calls) if llm_calls else 0.0,
                "duration": llm_duration_snap,
                "by_mode": llm_by_mode,
            }
            agent_requests = {
                "total": agent_total,
                "errors": agent_errors,
                "error_rate": _round(agent_errors / agent_total) if agent_total else 0.0,
                "by_mode": by_mode,
            }
            tools = {
                "calls": tool_calls,
                "total": tool_calls,
                "errors": tool_errors,
                "error_rate": _round(tool_errors / tool_calls) if tool_calls else 0.0,
                "by_tool": tool_by_name,
            }
            rag_snap["total_count"] = rag_snap.get("count", 0)
            snap: Dict[str, Any] = {
                "agent_requests": agent_requests,
                "requests": agent_requests,
                "queue_wait": queue_snap,
                "queue_wait_seconds": queue_snap,
                "request_duration": duration_snap,
                "request_duration_seconds": duration_snap,
                "latency": duration_snap,
                "llm": llm,
                "llm_calls": llm,
                "tools": tools,
                "tool_calls": tools,
                "verification": verification,
                "verification_revisions": revisions,
                "rag_retrieval": rag_snap,
                "rag_latency": rag_snap,
                "claims": claims,
                "conflicts": conflicts,
                "memory_hits": memory_hits,
                "memory": {"hits": memory_hits},
                "domain_gate": {
                    "total": dg_total,
                    "allowed": dg_allowed,
                    "rejected": dg_rejected,
                    "reject_rate": _round(dg_rejected / dg_total) if dg_total else 0.0,
                    "by_mode": dg_by_mode,
                    "by_reason": dg_by_reason,
                },
                "feedback": {
                    "total": fb_total,
                    "positive": fb_pos,
                    "negative": fb_neg,
                    "positive_rate": _round(fb_pos / fb_total) if fb_total else None,
                    "implicit": fb_implicit,
                    "by_reason": fb_by_reason,
                    "by_source": fb_by_source,
                },
                "unverified_rate": _round(unverified_rate),
                "error_rate": agent_requests["error_rate"],
                "totals": {
                    "agent_requests": agent_total,
                    "agent_errors": agent_errors,
                    "llm_calls": llm_calls,
                    "llm_errors": llm_errors,
                    "llm_tokens": total_tokens,
                    "llm_prompt_tokens": prompt_tokens,
                    "llm_completion_tokens": completion_tokens,
                    "llm_cost_usd": _round(cost_usd),
                    "tool_calls": tool_calls,
                    "tool_errors": tool_errors,
                    "verification_passed": v_passed,
                    "verification_warning": v_warning,
                    "verification_failed": v_failed,
                    "verification_revisions": revisions,
                    "claims_supported": claims_supported,
                    "claims_unsupported": claims_unsupported,
                    "conflicts": conflicts,
                    "memory_hits": memory_hits,
                    "domain_gate_total": dg_total,
                    "domain_gate_rejected": dg_rejected,
                    "feedback_total": fb_total,
                    "feedback_positive": fb_pos,
                    "feedback_negative": fb_neg,
                    "rag_retrievals": rag_snap.get("count", 0),
                },
            }
            unknown = getattr(self, "_unknown_events", {})
            if unknown:
                snap["unknown_events"] = dict(unknown)
            return snap


_DEFAULT_COLLECTOR = MetricsCollector()
collector = _DEFAULT_COLLECTOR


def get_collector() -> MetricsCollector:
    return _DEFAULT_COLLECTOR


def reset() -> None:
    _DEFAULT_COLLECTOR.reset()


def snapshot() -> Dict[str, Any]:
    return _DEFAULT_COLLECTOR.snapshot()


def observe(event: Any, **fields: Any) -> None:
    _DEFAULT_COLLECTOR.observe(event, **fields)


def record_agent_request(*args: Any, **kwargs: Any) -> None:
    _DEFAULT_COLLECTOR.record_agent_request(*args, **kwargs)


def record_request(*args: Any, **kwargs: Any) -> None:
    _DEFAULT_COLLECTOR.record_agent_request(*args, **kwargs)


def record_llm_call(*args: Any, **kwargs: Any) -> None:
    _DEFAULT_COLLECTOR.record_llm_call(*args, **kwargs)


def record_tool_call(*args: Any, **kwargs: Any) -> None:
    _DEFAULT_COLLECTOR.record_tool_call(*args, **kwargs)


def record_verification(*args: Any, **kwargs: Any) -> None:
    _DEFAULT_COLLECTOR.record_verification(*args, **kwargs)


def record_verification_revision(*args: Any, **kwargs: Any) -> None:
    _DEFAULT_COLLECTOR.record_verification_revision(*args, **kwargs)


def record_rag_retrieval(*args: Any, **kwargs: Any) -> None:
    _DEFAULT_COLLECTOR.record_rag_retrieval(*args, **kwargs)


def record_claim(*args: Any, **kwargs: Any) -> None:
    _DEFAULT_COLLECTOR.record_claim(*args, **kwargs)


def record_claims(*args: Any, **kwargs: Any) -> None:
    _DEFAULT_COLLECTOR.record_claims(*args, **kwargs)


def record_conflict(*args: Any, **kwargs: Any) -> None:
    _DEFAULT_COLLECTOR.record_conflict(*args, **kwargs)


def record_conflicts(*args: Any, **kwargs: Any) -> None:
    _DEFAULT_COLLECTOR.record_conflict(*args, **kwargs)


def record_memory_hit(*args: Any, **kwargs: Any) -> None:
    _DEFAULT_COLLECTOR.record_memory_hit(*args, **kwargs)


def record_memory_hits(*args: Any, **kwargs: Any) -> None:
    _DEFAULT_COLLECTOR.record_memory_hit(*args, **kwargs)


def record_feedback(*args: Any, **kwargs: Any) -> None:
    _DEFAULT_COLLECTOR.record_feedback(*args, **kwargs)


def record_domain_gate(*args: Any, **kwargs: Any) -> None:
    _DEFAULT_COLLECTOR.record_domain_gate(*args, **kwargs)


def snapshot_json(indent: Optional[int] = None) -> str:
    import json
    return json.dumps(snapshot(), ensure_ascii=False, indent=indent, sort_keys=True)
