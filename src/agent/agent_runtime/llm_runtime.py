# -*- coding: utf-8 -*-
"""LLM adapter runtime with a composable middleware chain (NamiDSH/DSH inspired).

Responsibilities are deliberately small and Python-native (no plugin framework):

- ``LlmRuntime.register_adapter(name, builder)`` maps a provider kind
  (``server`` / ``ofm`` / ``custom``) to a factory that creates a concrete
  client (``DeepSeekClient``, ``OFMAutoClient``, custom callable, test fake).
- ``RuntimeLlmClient`` wraps a concrete client with the same callable /
  ``stream_chat`` surface the AgentLoop already expects, delegating attributes
  such as ``model`` / ``used_model`` / ``max_tokens`` to the underlying client.
- Middleware is an onion chain ``fn(request, call_next) -> result``.  It can
  rewrite messages/tools/kwargs, short-circuit (e.g. deterministic cache), or
  observe timing/errors without changing the agent loop.  The default trace
  middleware records ``llm.call`` / ``llm.stream`` spans via ``tracing``.

The runtime does not weaken existing provider validation, retries, URL/IP
pinning or quota enforcement; those stay inside the adapters/clients.
"""
from __future__ import annotations

import inspect
import time
from typing import Any, Callable, Dict, List, Optional

Middleware = Callable[[Dict[str, Any], Callable[[Dict[str, Any]], Any]], Any]
AdapterBuilder = Callable[[Dict[str, Any]], Any]


def _llm_span_attributes(request: Dict[str, Any]) -> Dict[str, Any]:
    tools = request.get("tools")
    messages = request.get("messages")
    attrs: Dict[str, Any] = {
        "provider": str(request.get("provider") or ""),
        "mode": str(request.get("mode") or "call"),
        "message_count": len(messages) if isinstance(messages, list) else 0,
        "tool_count": len(tools) if isinstance(tools, list) else 0,
    }
    model = request.get("model")
    if model:
        attrs["model"] = str(model)
    return attrs


def trace_middleware(request: Dict[str, Any], call_next: Callable[[Dict[str, Any]], Any]) -> Any:
    """Record an ``llm.call``/``llm.stream`` span (no prompt/answer content)."""
    started = time.perf_counter()
    mode = str(request.get("mode") or "call")
    name = "llm.stream" if mode == "stream" else "llm.call"
    attrs = _llm_span_attributes(request)
    try:
        result = call_next(request)
    except BaseException:
        try:
            from .tracing import record_span
            record_span(name, duration_ms=(time.perf_counter() - started) * 1000.0,
                        attributes=attrs, status="error")
        except Exception:
            pass
        raise
    try:
        from .tracing import record_span
        meta = result.get("_meta") if isinstance(result, dict) else None
        if isinstance(meta, dict):
            if meta.get("retry_count"):
                attrs["retry_count"] = int(meta.get("retry_count") or 0)
            if meta.get("truncated"):
                attrs["truncated"] = True
            response_model = meta.get("response_model")
            if response_model:
                attrs["response_model"] = str(response_model)
            usage = meta.get("usage") if isinstance(meta.get("usage"), dict) else {}
            for key in ("prompt_tokens", "completion_tokens", "total_tokens"):
                if isinstance(usage.get(key), (int, float)):
                    attrs[key] = int(usage.get(key))
        record_span(name, duration_ms=(time.perf_counter() - started) * 1000.0,
                    attributes=attrs, status="ok")
    except Exception:
        pass
    return result


DEFAULT_MIDDLEWARE: List[Middleware] = [trace_middleware]


class LlmRuntime:
    """Provider adapter registry plus middleware chain shared by all clients."""

    def __init__(self, middleware: Optional[List[Middleware]] = None):
        self._adapters: Dict[str, AdapterBuilder] = {}
        self._middleware: List[Middleware] = list(
            DEFAULT_MIDDLEWARE if middleware is None else middleware)

    def register_adapter(self, name: str, builder: AdapterBuilder) -> Callable[[], None]:
        key = str(name or "").strip().lower()
        if not key:
            raise ValueError("adapter name is required")
        if not callable(builder):
            raise TypeError("adapter builder must be callable")
        self._adapters[key] = builder

        def unregister() -> None:
            if self._adapters.get(key) is builder:
                self._adapters.pop(key, None)

        return unregister

    def adapters(self) -> List[str]:
        return sorted(self._adapters)

    def add_middleware(self, fn: Middleware, *, prepend: bool = False) -> Callable[[], None]:
        if not callable(fn):
            raise TypeError("middleware must be callable")
        if prepend:
            self._middleware.insert(0, fn)
        else:
            self._middleware.append(fn)

        def remove() -> None:
            try:
                self._middleware.remove(fn)
            except ValueError:
                pass

        return remove

    def middleware(self) -> List[Middleware]:
        return list(self._middleware)

    def create(self, adapter: str, options: Optional[Dict[str, Any]] = None) -> "RuntimeLlmClient":
        key = str(adapter or "").strip().lower()
        builder = self._adapters.get(key)
        if builder is None:
            raise ValueError("unknown LLM adapter %r (available: %s)" % (adapter, ", ".join(self.adapters())))
        client = builder(dict(options or {}))
        if client is None:
            raise RuntimeError("LLM adapter %r returned no client" % key)
        return RuntimeLlmClient(client, self, provider=key)

    def wrap(self, client: Any, *, provider: str = "custom") -> "RuntimeLlmClient":
        return RuntimeLlmClient(client, self, provider=provider)


class RuntimeLlmClient:
    """Callable/streaming facade with adapter metadata and middleware."""

    def __init__(self, client: Any, runtime: LlmRuntime, *, provider: str = ""):
        object.__setattr__(self, "_client", client)
        object.__setattr__(self, "_runtime", runtime)
        object.__setattr__(self, "_provider", str(provider or ""))

    @property
    def provider(self) -> str:
        return self._provider

    @property
    def supports_streaming(self) -> bool:
        return callable(getattr(self._client, "stream_chat", None))

    def _stream_kwargs(self, on_text_delta=None, timeout=None, on_thinking_delta=None) -> Dict[str, Any]:
        fn = getattr(self._client, "stream_chat", None)
        kwargs: Dict[str, Any] = {}
        try:
            params = inspect.signature(fn).parameters if callable(fn) else {}
        except (TypeError, ValueError):
            params = {}
        accepts_kwargs = any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values())
        if on_text_delta is not None and (accepts_kwargs or "on_text_delta" in params):
            kwargs["on_text_delta"] = on_text_delta
        if timeout is not None and (accepts_kwargs or "timeout" in params):
            kwargs["timeout"] = timeout
        if on_thinking_delta is not None and (accepts_kwargs or "on_thinking_delta" in params):
            kwargs["on_thinking_delta"] = on_thinking_delta
        return kwargs

    def _run(self, request: Dict[str, Any]) -> Any:
        runtime: LlmRuntime = object.__getattribute__(self, "_runtime")

        def invoke(req: Dict[str, Any]) -> Any:
            client = object.__getattribute__(self, "_client")
            mode = str(req.get("mode") or "call")
            messages = req.get("messages")
            tools = req.get("tools")
            if mode == "stream":
                kwargs = dict(req.get("kwargs") or {})
                return client.stream_chat(messages, tools, **kwargs)
            return client(messages, tools)

        def step(index: int, req: Dict[str, Any]) -> Any:
            chain = runtime.middleware()
            if index >= len(chain):
                return invoke(req)
            middleware = chain[index]

            def call_next(next_request: Optional[Dict[str, Any]] = None) -> Any:
                target = next_request if isinstance(next_request, dict) else req
                return step(index + 1, target)

            return middleware(req, call_next)

        return step(0, request)

    def __call__(self, messages: List[Dict[str, Any]],
                 tools: List[Dict[str, Any]]) -> Dict[str, Any]:
        request: Dict[str, Any] = {
            "provider": self._provider,
            "mode": "call",
            "messages": messages,
            "tools": tools,
            "kwargs": {},
            "model": getattr(self._client, "model", None),
            "meta": {},
        }
        return self._run(request)

    def stream_chat(self, messages: List[Dict[str, Any]], tools: List[Dict[str, Any]],
                    on_text_delta: Optional[Callable[[str], Any]] = None,
                    timeout: Optional[float] = None,
                    on_thinking_delta: Optional[Callable[[str], Any]] = None) -> Dict[str, Any]:
        kwargs = self._stream_kwargs(on_text_delta=on_text_delta, timeout=timeout,
                                     on_thinking_delta=on_thinking_delta)
        request: Dict[str, Any] = {
            "provider": self._provider,
            "mode": "stream",
            "messages": messages,
            "tools": tools,
            "kwargs": kwargs,
            "model": getattr(self._client, "model", None),
            "meta": {},
        }
        return self._run(request)

    def __getattr__(self, name: str) -> Any:
        if name.startswith("_"):
            raise AttributeError(name)
        return getattr(object.__getattribute__(self, "_client"), name)

    def __setattr__(self, name: str, value: Any) -> None:
        if name.startswith("_"):
            object.__setattr__(self, name, value)
        else:
            setattr(object.__getattribute__(self, "_client"), name, value)

    def __repr__(self) -> str:
        return "RuntimeLlmClient(provider=%r, client=%r)" % (self._provider, type(self._client).__name__)
