# -*- coding: utf-8 -*-
"""Optional OpenTelemetry span export with a zero-dependency local recorder.

By default spans are recorded in a small in-memory ring (and optionally written
as JSONL to ``PVDB_AGENT_OTEL_JSONL``).  When the OpenTelemetry SDK is
installed and ``PVDB_AGENT_OTEL=1``, the same spans are also emitted through an
OTel tracer provider (OTLP endpoint via ``PVDB_AGENT_OTEL_ENDPOINT`` when set,
otherwise the SDK's configured exporter).  The local recorder always works so
tests and air-gapped deployments keep observable traces without new packages.
"""
from __future__ import annotations

import json
import os
import threading
import time
from collections import deque
from contextlib import contextmanager
from typing import Any, Deque, Dict, Iterator, List, Optional

MAX_RECORDED_SPANS = 200


def _env_flag(name: str, default: bool = False) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    return str(raw).strip().lower() in ("1", "true", "yes", "on")


class SpanRecorder:
    """Thread-safe ring buffer + counters for recent spans."""

    def __init__(self, capacity: int = MAX_RECORDED_SPANS):
        self._capacity = max(10, int(capacity))
        self._lock = threading.Lock()
        self._spans: Deque[Dict[str, Any]] = deque(maxlen=self._capacity)
        self._counts: Dict[str, int] = {}
        self._errors: Dict[str, int] = {}

    def add(self, span: Dict[str, Any]) -> None:
        with self._lock:
            self._spans.append(dict(span))
            name = str(span.get("name") or "span")
            self._counts[name] = self._counts.get(name, 0) + 1
            if str(span.get("status") or "") == "error":
                self._errors[name] = self._errors.get(name, 0) + 1
        path = str(os.environ.get("PVDB_AGENT_OTEL_JSONL") or "").strip()
        if path:
            try:
                with open(path, "a", encoding="utf-8") as fh:
                    fh.write(json.dumps(span, ensure_ascii=False, default=str) + "\n")
            except OSError:
                pass

    def snapshot(self) -> Dict[str, Any]:
        with self._lock:
            return {"count": sum(self._counts.values()),
                    "by_name": dict(self._counts),
                    "errors": dict(self._errors),
                    "spans": list(self._spans)[-50:]}

    def recent(self, limit: int = 20) -> List[Dict[str, Any]]:
        with self._lock:
            items = list(self._spans)
        return items[-max(1, min(self._capacity, int(limit or 20))):]

    def clear(self) -> None:
        with self._lock:
            self._spans.clear()
            self._counts.clear()
            self._errors.clear()


RECORDER = SpanRecorder()


def parse_traceparent(raw: str) -> Optional[Dict[str, str]]:
    """Parse a W3C traceparent header into trace_id/parent_span_id."""
    parts = str(raw or "").strip().split("-")
    if len(parts) != 4:
        return None
    version, trace_id, span_id, flags = parts
    if len(version) != 2 or len(trace_id) != 32 or len(span_id) != 16:
        return None
    if not (version.isdigit() and flags.isdigit()):
        return None
    if any(ch not in "0123456789abcdef" for ch in trace_id.lower() + span_id.lower()):
        return None
    if trace_id == "0" * 32 or span_id == "0" * 16:
        return None
    return {"trace_id": trace_id.lower(), "parent_span_id": span_id.lower(), "flags": flags}


class Tracer:
    """Records spans locally and (optionally) mirrors them to OpenTelemetry."""

    def __init__(self, recorder: SpanRecorder = RECORDER):
        self.recorder = recorder
        self._otel_tracer = None
        self._otel_provider = None
        if _env_flag("PVDB_AGENT_OTEL"):
            self._otel_tracer, self._otel_provider = _build_otel_tracer()

    def flush(self, timeout_ms: int = 5000) -> bool:
        """Force-flush the OpenTelemetry provider (no-op without OTel)."""
        if self._otel_provider is None:
            return True
        try:
            return bool(self._otel_provider.force_flush(timeout_millis=int(timeout_ms)))
        except Exception:
            return False

    def shutdown(self) -> None:
        if self._otel_provider is not None:
            try:
                self._otel_provider.shutdown()
            except Exception:
                pass
            self._otel_provider = None
            self._otel_tracer = None

    def set_trace_context(self, trace_id: str, parent_span_id: str = "") -> None:
        self._trace_id = str(trace_id or "")
        self._parent_span_id = str(parent_span_id or "")

    def record_span(self, name: str, *, duration_ms: float = 0.0,
                    attributes: Optional[Dict[str, Any]] = None,
                    status: str = "ok", trace_id: str = "",
                    span_id: str = "") -> Dict[str, Any]:
        attrs = {str(k): v for k, v in (attributes or {}).items()
                 if v is None or isinstance(v, (str, int, float, bool))}
        span = {
            "name": str(name), "status": str(status or "ok"),
            "duration_ms": round(max(0.0, float(duration_ms or 0.0)), 3),
            "trace_id": str(trace_id or getattr(self, "_trace_id", "") or ""),
            "span_id": str(span_id or ""),
            "attributes": attrs,
            "timestamp": round(time.time(), 6),
        }
        self.recorder.add(span)
        if self._otel_tracer is not None:
            _emit_otel_span(self._otel_tracer, span)
        return span

    @contextmanager
    def span(self, name: str, attributes: Optional[Dict[str, Any]] = None,
             status: str = "ok") -> Iterator[Dict[str, Any]]:
        started = time.perf_counter()
        holder: Dict[str, Any] = {"attributes": dict(attributes or {}), "status": "ok"}
        try:
            yield holder
        except Exception:
            holder["status"] = "error"
            raise
        finally:
            attrs = dict(attributes or {})
            attrs.update(holder.get("attributes") or {})
            self.record_span(name, duration_ms=(time.perf_counter() - started) * 1000.0,
                             attributes=attrs, status=holder.get("status") or status)


def _build_otel_tracer():
    try:
        from opentelemetry.sdk.trace import TracerProvider
        from opentelemetry.sdk.trace.export import BatchSpanProcessor, ConsoleSpanExporter, SimpleSpanProcessor
        endpoint = str(os.environ.get("PVDB_AGENT_OTEL_ENDPOINT") or "").strip()
        provider = TracerProvider()
        if endpoint:
            try:
                from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
                provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter(endpoint=endpoint)))
            except Exception:
                provider.add_span_processor(SimpleSpanProcessor(ConsoleSpanExporter()))
        else:
            provider.add_span_processor(SimpleSpanProcessor(ConsoleSpanExporter()))
        return provider.get_tracer("pvdb.agent"), provider
    except Exception:
        return None, None


def _emit_otel_span(otel_tracer: Any, span: Dict[str, Any]) -> None:
    try:
        from opentelemetry.trace import Status, StatusCode
        with otel_tracer.start_as_current_span(span["name"]) as current:
            for key, value in (span.get("attributes") or {}).items():
                if value is None:
                    continue
                current.set_attribute("pvdb." + str(key), value)
            current.set_attribute("pvdb.duration_ms", float(span.get("duration_ms") or 0.0))
            if span.get("trace_id"):
                current.set_attribute("pvdb.trace_id", str(span["trace_id"]))
            if span.get("status") == "error":
                current.set_status(Status(StatusCode.ERROR))
    except Exception:
        pass


_TRACER = Tracer()


def get_tracer() -> Tracer:
    return _TRACER


def record_span(name: str, **kwargs: Any) -> Dict[str, Any]:
    return _TRACER.record_span(name, **kwargs)


def reset_tracer(recorder: Optional[SpanRecorder] = None) -> Tracer:
    """Test/deployment helper: replace the global tracer recorder."""
    global _TRACER
    try:
        _TRACER.shutdown()
    except Exception:
        pass
    _TRACER = Tracer(recorder or SpanRecorder())
    return _TRACER
