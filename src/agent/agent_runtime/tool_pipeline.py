# -*- coding: utf-8 -*-
"""Guarded tool execution pipeline extracted from ``AgentLoop``.

Mirrors the DeepSeek Harness tool pipeline in a small, dependency-free form:

    parse args -> tools/pre-execute -> monotonic guards -> cache/execute
    -> cap result -> tools/post-execute -> presentation/evidence -> observers

The loop only schedules calls and records model-visible messages; policy,
confirmation, truncation, citation ingestion, display and trace extraction live
here.  Hooks are optional and never require changing the loop.
"""
from __future__ import annotations

import json
import os
import queue
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Callable, Dict, List, Optional, Tuple

from .approval import evaluate_mutating_call
from . import query_cache
from .citations import CitationRegistry
from .envelope import compact_json
from .recovery import next_steps_for
from .registry import CallContext, ToolRegistry
from .review import summarize_query
from .tool_presentation import (_build_display, _bounded_tool_text, _tool_evidence,
                                summarize_call_arguments)

DEFAULT_TOOL_CAP = 6
MAX_TURN_TOOL_RESULT_CHARS = 240_000
DEFAULT_TOOL_TIMEOUT_S = 45.0
CACHEABLE_READ_ONLY = {
    'pvdp_dictionary', 'pvdp_dashboard', 'pvdp_visual_evidence', 'pvdp_output_guide',
    'api_catalog', 'dataset_query', 'aggregate_dataset', 'resolve_virus_name',
    'cohort_report', 'knowledge_search', 'literature_fulltext',
}

# Tools whose handlers mutate per-turn state (loaded skill/tool state or a
# nested loop) are not run in parallel even though they are marked read-only.
NON_PARALLEL_TOOLS = frozenset({
    "tool_search", "load_skill", "literature_subagent",
})
DEFAULT_TOOL_PARALLELISM = 4
DEFAULT_TOOL_CACHE_TTL_S = 180.0
DEFAULT_TOOL_CACHE_MAX_CHARS = 400_000


def _safe_json(text: str) -> Any:
    try:
        return json.loads(text)
    except (TypeError, ValueError):
        return None


def _error_payload(code: str, message: str, *, tool: Optional[str] = None) -> str:
    err: Dict[str, Any] = {"code": code, "message": message}
    hint = next_steps_for(code, tool=tool)
    if hint:
        err["next_steps"] = hint
    return compact_json({"error": err})


def _call_with_timeout(fn: Callable[[], Any], timeout_s: float) -> Any:
    """Run a synchronous tool call in a daemon thread with a deadline.

    Python cannot kill a running thread; tools should still honor their own
    HTTP timeouts.  The daemon wrapper prevents a hung call from blocking the
    request indefinitely and returns a structured timeout error instead.
    """
    if timeout_s <= 0:
        return fn()
    result_queue: "queue.Queue[Any]" = queue.Queue(maxsize=1)

    def _runner() -> None:
        try:
            result_queue.put((True, fn()))
        except BaseException as exc:  # noqa: BLE001 - propagate to caller
            result_queue.put((False, exc))

    thread = threading.Thread(target=_runner, daemon=True)
    thread.start()
    thread.join(timeout_s)
    if thread.is_alive():
        raise TimeoutError("tool call exceeded %.2fs timeout" % timeout_s)
    ok, value = result_queue.get_nowait()
    if ok:
        return value
    raise value


class ToolPipeline:
    """Execute one model tool call through a guarded, hookable pipeline."""

    def __init__(self, registry: ToolRegistry, *,
                 allowed_names: Optional[List[str]] = None,
                 confirm_mutating: bool = False,
                 max_turn_chars: int = MAX_TURN_TOOL_RESULT_CHARS,
                 per_tool_caps: Optional[Dict[str, int]] = None,
                 default_cap: int = DEFAULT_TOOL_CAP,
                 token_id: str = "",
                 snapshot: Optional[str] = None,
                 citation_registry: Optional[CitationRegistry] = None,
                 emit: Optional[Callable[[str, Dict[str, Any]], Any]] = None,
                 approval_policy: str = "ask",
                 plan_mode: bool = False,
                 tool_timeout_s: Optional[float] = None):
        self.registry = registry
        self.allowed_names = set(allowed_names) if allowed_names is not None else None
        self.confirm_mutating = bool(confirm_mutating)
        self.approval_policy = str(approval_policy or "ask")
        self.plan_mode = bool(plan_mode)
        if tool_timeout_s is None:
            raw_timeout = os.environ.get("PVDB_AGENT_TOOL_TIMEOUT_S", "").strip()
            try:
                tool_timeout_s = float(raw_timeout) if raw_timeout else DEFAULT_TOOL_TIMEOUT_S
            except ValueError:
                tool_timeout_s = DEFAULT_TOOL_TIMEOUT_S
        self.tool_timeout_s = max(0.0, float(tool_timeout_s))
        raw_parallel = os.environ.get("PVDB_AGENT_PARALLEL_TOOLS", "1").strip().lower()
        self.parallel_tools = raw_parallel not in ("0", "false", "no", "off")
        try:
            self.parallel_workers = max(2, min(6, int(
                os.environ.get("PVDB_AGENT_TOOL_PARALLELISM", str(DEFAULT_TOOL_PARALLELISM)))))
        except (TypeError, ValueError):
            self.parallel_workers = DEFAULT_TOOL_PARALLELISM
        try:
            self.tool_cache_ttl_s = max(0.0, min(3600.0, float(
                os.environ.get("PVDB_AGENT_TOOL_CACHE_TTL_S", str(DEFAULT_TOOL_CACHE_TTL_S)))))
        except (TypeError, ValueError):
            self.tool_cache_ttl_s = DEFAULT_TOOL_CACHE_TTL_S
        try:
            self.tool_cache_max_chars = max(4096, min(2_000_000, int(
                os.environ.get("PVDB_AGENT_TOOL_CACHE_MAX_CHARS", str(DEFAULT_TOOL_CACHE_MAX_CHARS)))))
        except (TypeError, ValueError):
            self.tool_cache_max_chars = DEFAULT_TOOL_CACHE_MAX_CHARS
        self.max_turn_chars = max(1024, int(max_turn_chars))
        self.per_tool_caps = dict(per_tool_caps or {})
        self.default_cap = max(1, int(default_cap))
        self.token_id = token_id
        self.snapshot = snapshot
        self.citation_registry = citation_registry or CitationRegistry()
        self.emit = emit
        self.total_tool_result_chars = 0
        self.tool_cap_counts: Dict[str, int] = {}
        self.memo: Dict[Tuple[str, str], Tuple[str, bool]] = {}
        self.pre_hooks: List[Callable[[Dict[str, Any]], Any]] = []
        self.guards: List[Callable[[Dict[str, Any]], Optional[Dict[str, Any]]]] = []
        self.post_hooks: List[Callable[[Dict[str, Any], Dict[str, Any]], Any]] = []
        self.observers: List[Callable[[Dict[str, Any], Dict[str, Any]], None]] = []

    # ------------------------------------------------------------------ hooks
    def add_pre_execute(self, fn: Callable[[Dict[str, Any]], Any]) -> None:
        self.pre_hooks.append(fn)

    def add_guard(self, fn: Callable[[Dict[str, Any]], Optional[Dict[str, Any]]]) -> None:
        self.guards.append(fn)

    def add_post_execute(self, fn: Callable[[Dict[str, Any], Dict[str, Any]], Any]) -> None:
        self.post_hooks.append(fn)

    def add_result_observer(self, fn: Callable[[Dict[str, Any], Dict[str, Any]], None]) -> None:
        self.observers.append(fn)

    # --------------------------------------------------------------- utilities
    def _cap_tool_result(self, text: str, is_error: bool, tool_name: str) -> Tuple[str, bool]:
        remaining = self.max_turn_chars - self.total_tool_result_chars
        if len(text) <= remaining:
            self.total_tool_result_chars += len(text)
            return text, is_error
        minimal = compact_json({"error": {"code": "result_limit"}})
        if remaining <= len(minimal) + 32:
            self.total_tool_result_chars = self.max_turn_chars
            return minimal, True
        out = _bounded_tool_text(tool_name, text, remaining)
        self.total_tool_result_chars += len(out)
        if not is_error:
            try:
                parsed = json.loads(out)
                if isinstance(parsed, dict) and isinstance(parsed.get("error"), dict):
                    is_error = True
            except (TypeError, ValueError):
                is_error = True
        return out, is_error

    def _trace_from_payload(self, step_no: int, name: str, is_error: bool,
                            elapsed_ms: Optional[float], payload: Any) -> Tuple[Dict[str, Any], Dict[str, Any]]:
        entry: Dict[str, Any] = {
            "step": step_no, "tool": name, "is_error": bool(is_error),
            "elapsed_ms": elapsed_ms,
        }
        extra: Dict[str, Any] = {
            "citation_maps": [], "corpus_versions": [], "index_build_times": [],
        }
        if isinstance(payload, dict):
            data = payload.get("data")
            if isinstance(data, dict):
                for key in ("corpus_version", "index_build_time", "route",
                            "source_count", "answer_fallback", "retrieval_note",
                            "mode", "dataset"):
                    value = data.get(key)
                    if value not in (None, ""):
                        entry[key] = value
                for list_key, out_key in (("sources", "source_count"),
                                          ("results", "result_count"),
                                          ("items", "item_count"),
                                          ("fragments", "fragment_count")):
                    if isinstance(data.get(list_key), list):
                        entry[out_key] = len(data[list_key])
                cmap = data.get("citation_map")
                if isinstance(cmap, list):
                    for pair in cmap:
                        if isinstance(pair, dict) and pair not in extra["citation_maps"]:
                            extra["citation_maps"].append(pair)
                cv = data.get("corpus_version")
                if isinstance(cv, str) and cv and cv not in extra["corpus_versions"]:
                    extra["corpus_versions"].append(cv)
                ibt = data.get("index_build_time")
                if isinstance(ibt, str) and ibt and ibt not in extra["index_build_times"]:
                    extra["index_build_times"].append(ibt)
        return entry, extra

    # ----------------------------------------------------------------- execute
    def _prepare_call(self, step_no: int, call: Dict[str, Any], *,
                      read_only_only: bool = False,
                      deadline: Optional[float] = None,
                      cancel_event: Optional[Any] = None) -> Dict[str, Any]:
        fn = call.get("function") if isinstance(call, dict) else {}
        if not isinstance(fn, dict):
            fn = {}
        name = str(fn.get("name") or "")
        raw_arguments = fn.get("arguments")
        call_id = str((call or {}).get("id") or "")
        try:
            args = json.loads(raw_arguments or "{}")
        except (TypeError, ValueError):
            args = None
        args_keys = sorted(args.keys()) if isinstance(args, dict) else []
        tool = self.registry.get(name)
        call_view = None
        if tool is not None and callable(getattr(tool, "present_call", None)):
            try:
                call_view = tool.present_call(args if isinstance(args, dict) else {})
            except Exception:
                call_view = None
        info: Dict[str, Any] = {
            "step": step_no, "call_id": call_id, "name": name,
            "args": args if isinstance(args, dict) else {},
            "raw_arguments": raw_arguments, "args_keys": args_keys,
            "tool": tool, "read_only_only": bool(read_only_only),
        }
        started = time.perf_counter()
        pending_confirmation = False
        pending_call: Optional[Dict[str, Any]] = None
        error_code: Optional[str] = None
        cap_event: Optional[Dict[str, Any]] = None
        text = ""
        is_error = False
        cached = False
        cacheable = False
        cache_key: Optional[Tuple[str, str]] = None
        ctx = None
        timeout_s = 0.0
        should_run = False

        # -- pre-execute waterfall -----------------------------------------
        for hook in self.pre_hooks:
            try:
                decision = hook(info)
            except Exception:
                continue
            if isinstance(decision, dict):
                if decision.get("args") is not None and isinstance(decision["args"], dict):
                    args = decision["args"]
                    info["args"] = args
                    info["args_keys"] = sorted(args.keys())
                if decision.get("deny"):
                    err = decision.get("error") if isinstance(decision.get("error"), dict) else {}
                    error_code = str(err.get("code") or "hook_denied")
                    text = compact_json({"error": {
                        "code": error_code,
                        "message": str(err.get("message") or "denied by pre-execute hook"),
                        "next_steps": next_steps_for(error_code, tool=name)}})
                    is_error = True
                    break

        # -- built-in monotonic guards -------------------------------------
        if not is_error:
            if args is None or not isinstance(args, dict):
                error_code = "invalid_arguments"
                text = _error_payload(error_code, "tool arguments must be a JSON object", tool=name)
                is_error = True
            elif read_only_only and (tool is None or not tool.read_only or tool.destructive):
                error_code = "tool_not_allowed"
                text = _error_payload(error_code, "Only read-only tools are available during verification revision.",
                                      tool=name)
                is_error = True
            elif self.allowed_names is not None and name not in self.allowed_names:
                error_code = "tool_not_allowed"
                text = _error_payload(error_code, "Tool %s is not in allowed_tools for this request." % name,
                                      tool=name)
                is_error = True
            elif tool is not None and self.tool_cap_counts.get(name, 0) >= int(
                    self.per_tool_caps.get(name, self.default_cap)):
                cap = int(self.per_tool_caps.get(name, self.default_cap))
                error_code = "tool_limit"
                text = _error_payload(
                    error_code,
                    "Tool %s reached its per-turn cap (%d); use existing results and answer now." % (name, cap),
                    tool=name)
                is_error = True
                cap_event = {"step": step_no, "tool": name, "cap": cap, "type": "cap"}
            elif tool is not None and not tool.read_only:
                decision = evaluate_mutating_call(
                    self.approval_policy, read_only=bool(tool.read_only),
                    destructive=bool(tool.destructive),
                    confirm_mutating=self.confirm_mutating,
                    plan_mode=self.plan_mode, tool_name=name,
                    internal=bool(getattr(tool, "internal", False)))
                if decision:
                    error_code = str(decision.get("code") or "approval_denied")
                    err_payload = {
                        "code": error_code,
                        "message": str(decision.get("message") or "approval denied"),
                        "next_steps": next_steps_for(error_code, tool=name),
                    }
                    if decision.get("pending") and tool is not None:
                        err_payload.update({
                            "tool": name,
                            "destination": str(tool.egress or ""),
                            "cost_class": str(tool.cost_class or "compute"),
                        })
                    text = compact_json({"error": err_payload})
                    is_error = True
                    if decision.get("pending"):
                        pending_confirmation = True
                        pending_call = {
                            "tool": name,
                            "arguments": args if isinstance(args, dict) else {},
                            "params": summarize_call_arguments(args),
                            "destination": str(tool.egress or "") if tool is not None else "",
                            "cost_class": str(tool.cost_class or "compute") if tool is not None else "compute",
                            "open_world": bool(tool.open_world) if tool is not None else False,
                        }

        # -- custom monotonic guards ---------------------------------------
        if not is_error:
            for guard in self.guards:
                try:
                    err = guard(info)
                except Exception as exc:  # fail closed for custom policy guards
                    err = {"code": "guard_error", "message": "%s: %s" % (type(exc).__name__, str(exc)[:120])}
                if isinstance(err, dict) and err.get("code"):
                    error_code = str(err.get("code"))
                    text = compact_json({"error": {
                        "code": error_code,
                        "message": str(err.get("message") or "denied by tool guard"),
                        "next_steps": next_steps_for(error_code, tool=name)}})
                    is_error = True
                    break

        # -- memo / execution eligibility ----------------------------------
        from_persistent_cache = False
        persistent_cache_key: Optional[str] = None
        if not is_error:
            cacheable = bool(tool and tool.read_only and name in CACHEABLE_READ_ONLY)
            cache_key = (name, json.dumps(args, sort_keys=True, ensure_ascii=False))
            if cacheable and cache_key in self.memo:
                text, is_error = self.memo[cache_key]
                cached = True
            elif cacheable and self.tool_cache_ttl_s > 0:
                persistent_cache_key = query_cache.make_key(
                    "agent_tool", name, args, self.snapshot or "")
                persisted = query_cache.get_cached(persistent_cache_key)
                if isinstance(persisted, str):
                    # Let finalisation run so citations/remapping/display are
                    # rebuilt for this turn from the cached tool envelope.
                    text = persisted
                    is_error = False
                    from_persistent_cache = True
            if (not cached and not from_persistent_cache
                    and self.total_tool_result_chars >= self.max_turn_chars):
                text = compact_json({"error": {
                    "code": "result_limit", "message": "Per-turn tool result budget reached.",
                    "next_steps": next_steps_for("result_limit", tool=name)}})
                is_error = True
                error_code = "result_limit"
            elif (not cached and not from_persistent_cache
                  and cancel_event is not None and getattr(cancel_event, "is_set", lambda: False)()):
                text = compact_json({"error": {"code": "cancelled",
                                               "message": "Tool call cancelled.",
                                               "next_steps": next_steps_for("cancelled", tool=name)}})
                is_error = True
                error_code = "cancelled"
            elif (not cached and not from_persistent_cache
                  and deadline is not None and time.time() > deadline):
                text = compact_json({"error": {"code": "deadline_exceeded",
                                               "message": "Tool call exceeded the request deadline.",
                                               "next_steps": next_steps_for("deadline_exceeded", tool=name)}})
                is_error = True
                error_code = "deadline_exceeded"
            elif not cached and not from_persistent_cache:
                self.tool_cap_counts[name] = self.tool_cap_counts.get(name, 0) + 1
                ctx = CallContext(token_id=self.token_id, snapshot=self.snapshot,
                                  extra={"deadline": deadline, "cancel_event": cancel_event})
                timeout_s = self.tool_timeout_s
                if tool is not None and tool.timeout_ms:
                    # Explicit per-tool budget overrides the pipeline default
                    # (both longer, e.g. parallel_research, and shorter).
                    timeout_s = max(0.01, float(tool.timeout_ms) / 1000.0)
                if deadline is not None:
                    timeout_s = min(timeout_s, max(0.05, deadline - time.time()))
                should_run = True

        elapsed_ms = (0.0 if from_persistent_cache else
                      (None if should_run or cached else round(
                          (time.perf_counter() - started) * 1000.0, 1)))
        return {
            "call": call, "call_id": call_id, "name": name, "args": args,
            "raw_arguments": raw_arguments, "args_keys": args_keys,
            "tool": tool, "call_view": call_view, "info": info,
            "started": started, "text": text, "is_error": is_error,
            "pending_confirmation": pending_confirmation, "pending_call": pending_call,
            "error_code": error_code, "cap_event": cap_event, "cached": cached,
            "from_persistent_cache": from_persistent_cache,
            "persistent_cache_key": persistent_cache_key,
            "cacheable": cacheable, "cache_key": cache_key, "ctx": ctx,
            "timeout_s": timeout_s, "should_run": should_run, "executed": False,
            "elapsed_ms": elapsed_ms,
        }

    def _run_call(self, state: Dict[str, Any]) -> Tuple[str, bool, bool, Optional[float], Optional[str]]:
        name = state["name"]
        args = state["args"]
        ctx = state["ctx"]
        timeout_s = state["timeout_s"]
        started = time.perf_counter()
        executed = False
        text = ""
        is_error = False
        error_code: Optional[str] = None
        try:
            if timeout_s > 0:
                text, is_error = _call_with_timeout(
                    lambda: self.registry.call(name, args if isinstance(args, dict) else {}, ctx),
                    timeout_s)
            else:
                text, is_error = self.registry.call(
                    name, args if isinstance(args, dict) else {}, ctx)
            executed = True
        except TimeoutError:
            text = compact_json({"error": {
                "code": "tool_timeout",
                "message": "Tool %s exceeded its %.1fs timeout." % (name, timeout_s),
                "next_steps": next_steps_for("tool_timeout", tool=name)}})
            is_error = True
            error_code = "tool_timeout"
            executed = True
        elapsed_ms = round((time.perf_counter() - started) * 1000.0, 1)
        if (state.get("cacheable") and not is_error and state.get("cache_key") is not None
                and len(self.memo) < 24):
            self.memo[state["cache_key"]] = (text, is_error)
        pkey = state.get("persistent_cache_key")
        if (state.get("cacheable") and not is_error and pkey
                and self.tool_cache_ttl_s > 0
                and isinstance(text, str)
                and len(text) <= self.tool_cache_max_chars):
            query_cache.set_cached(pkey, text, ttl_s=self.tool_cache_ttl_s)
        return text, is_error, executed, elapsed_ms, error_code

    def _finalize_call(self, state: Dict[str, Any], *, text: Optional[str] = None,
                       is_error: Optional[bool] = None,
                       executed: Optional[bool] = None,
                       elapsed_ms: Optional[float] = None,
                       error_code: Optional[str] = None) -> Dict[str, Any]:
        step_no = state["info"]["step"]
        call_id = state["call_id"]
        name = state["name"]
        args = state["args"]
        args_keys = state["args_keys"]
        tool = state["tool"]
        call_view = state["call_view"]
        if text is None:
            text = state.get("text") or ""
        if is_error is None:
            is_error = bool(state.get("is_error"))
        if executed is None:
            executed = bool(state.get("executed"))
        if elapsed_ms is None:
            if state.get("cached"):
                elapsed_ms = 0.0
            else:
                elapsed_ms = state.get("elapsed_ms")
        if error_code is None:
            error_code = state.get("error_code")
        pending_confirmation = bool(state.get("pending_confirmation"))
        pending_call = state.get("pending_call")
        cap_event = state.get("cap_event")
        cached = bool(state.get("cached"))
        fresh_citations: List[Dict[str, Any]] = []
        observed_payload: Any = None
        evidence: Dict[str, Any] = {}
        display: Dict[str, Any] = {}
        trace_entry: Dict[str, Any] = {}
        trace_extra: Dict[str, Any] = {
            "citation_maps": [], "corpus_versions": [], "index_build_times": [],
        }

        if cached:
            text, is_error = self._cap_tool_result(text, is_error, name)
            elapsed_ms = 0.0
        else:
            text, is_error = self._cap_tool_result(text, is_error, name)
            observed_payload = _safe_json(text)
            if not is_error and isinstance(observed_payload, dict):
                fresh_citations = self.citation_registry.ingest_tool_result(name, observed_payload)
                if name == "knowledge_query":
                    remapped = self.citation_registry.remap_knowledge_payload(name, observed_payload)
                    if remapped is not None:
                        observed_payload = remapped
                cite_rows = (self.citation_registry.rows
                             if name == "knowledge_query" else fresh_citations)
                if cite_rows:
                    observed_payload["citations"] = self.citation_registry.brief(cite_rows)
                    text = compact_json(observed_payload)

            outcome_for_hooks: Dict[str, Any] = {
                "step": step_no, "call_id": call_id, "name": name,
                "args": args if isinstance(args, dict) else {},
                "text": text, "is_error": bool(is_error),
                "error_code": error_code, "payload": observed_payload,
                "pending_confirmation": pending_confirmation,
                "cached": cached, "elapsed_ms": elapsed_ms,
            }
            payload_updated = False
            for hook in self.post_hooks:
                try:
                    result = hook(state["info"], outcome_for_hooks)
                except Exception:
                    continue
                if isinstance(result, dict):
                    if isinstance(result.get("text"), str):
                        text = result["text"]
                    if "is_error" in result:
                        is_error = bool(result["is_error"])
                    if isinstance(result.get("payload"), (dict, list)):
                        observed_payload = result["payload"]
                        payload_updated = True
                    outcome_for_hooks.update(result)
            if not payload_updated:
                observed_payload = _safe_json(text)
            elif not isinstance(observed_payload, (dict, list)):
                observed_payload = _safe_json(text)
            evidence = _tool_evidence(text)
            display = _build_display(name, text)
            if tool is not None and callable(getattr(tool, "present_result", None)):
                try:
                    custom = tool.present_result(
                        args if isinstance(args, dict) else {},
                        {"content": text, "is_error": bool(is_error),
                         "payload": observed_payload})
                    if isinstance(custom, dict):
                        display = custom
                except Exception:
                    pass
            if error_code is None and is_error:
                error_code = str(evidence.get("error_code") or "error")
            trace_entry, trace_extra = self._trace_from_payload(
                step_no, name, bool(is_error), elapsed_ms, observed_payload)

        outcome: Dict[str, Any] = {
            "step": step_no,
            "call_id": call_id,
            "name": name,
            "args": args if isinstance(args, dict) else {},
            "args_keys": args_keys,
            "text": text,
            "is_error": bool(is_error),
            "error_code": error_code,
            "pending_confirmation": pending_confirmation,
            "pending_call": pending_call,
            "cached": cached,
            "executed": executed,
            "elapsed_ms": elapsed_ms,
            "cap_event": cap_event,
            "observed_payload": observed_payload,
            "observed": None if cached else {
                "tool": name,
                "arguments": args if isinstance(args, dict) else {},
                "payload": observed_payload,
                "text": text,
                "is_error": bool(is_error),
            },
            "evidence": evidence,
            "display": display,
            "query": summarize_query(name, args if isinstance(args, dict) else {}),
            "call_view": call_view,
            "trace_entry": trace_entry,
            "fresh_citations": fresh_citations,
            **trace_extra,
        }
        for observer in self.observers:
            try:
                observer(state["info"], outcome)
            except Exception:
                pass
        return outcome

    def execute(self, step_no: int, call: Dict[str, Any], *,
                read_only_only: bool = False,
                deadline: Optional[float] = None,
                cancel_event: Optional[Any] = None) -> Dict[str, Any]:
        state = self._prepare_call(step_no, call, read_only_only=read_only_only,
                                   deadline=deadline, cancel_event=cancel_event)
        if state["should_run"]:
            text, is_error, executed, elapsed_ms, error_code = self._run_call(state)
            state.update({
                "text": text, "is_error": is_error, "executed": executed,
                "elapsed_ms": elapsed_ms,
                "error_code": error_code if error_code is not None else state.get("error_code"),
            })
        return self._finalize_call(state)

    def execute_batch(self, step_no: int, calls: List[Dict[str, Any]], *,
                      read_only_only: bool = False,
                      deadline: Optional[float] = None,
                      cancel_event: Optional[Any] = None,
                      max_workers: Optional[int] = None) -> List[Dict[str, Any]]:
        """Execute a model tool batch, parallelizing compatible read-only calls.

        Pre-checks, hooks, caps and guards run sequentially in call order; only
        the actual registry handler calls run concurrently. Citation ingestion,
        result caps, presentation, traces and observers are finalized in the
        original call order so [n] numbering and replay stay deterministic.
        Mixed/mutating batches fall back to the exact sequential path.
        """
        items = [c for c in (calls or []) if isinstance(c, dict)]
        if len(items) <= 1:
            return [self.execute(step_no, c, read_only_only=read_only_only,
                                 deadline=deadline, cancel_event=cancel_event)
                    for c in items]
        if not self.parallel_tools:
            return [self.execute(step_no, c, read_only_only=read_only_only,
                                 deadline=deadline, cancel_event=cancel_event)
                    for c in items]
        # Parallel only when every call is a stateless read-only registry tool.
        for call in items:
            fn = call.get("function") if isinstance(call, dict) else {}
            name = str((fn or {}).get("name") or "") if isinstance(fn, dict) else ""
            tool = self.registry.get(name)
            if (tool is None or not tool.read_only or tool.destructive
                    or name in NON_PARALLEL_TOOLS):
                return [self.execute(step_no, c, read_only_only=read_only_only,
                                     deadline=deadline, cancel_event=cancel_event)
                        for c in items]
        if max_workers is None:
            max_workers = self.parallel_workers
        workers = max(2, min(6, int(max_workers or self.parallel_workers)))
        states = [self._prepare_call(step_no, c, read_only_only=read_only_only,
                                     deadline=deadline, cancel_event=cancel_event)
                  for c in items]
        runnable = [i for i, st in enumerate(states) if st.get("should_run")]
        if len(runnable) < 2 or workers <= 1:
            for i in runnable:
                text, is_error, executed, elapsed_ms, error_code = self._run_call(states[i])
                states[i].update({
                    "text": text, "is_error": is_error, "executed": executed,
                    "elapsed_ms": elapsed_ms,
                    "error_code": error_code if error_code is not None
                    else states[i].get("error_code"),
                })
            return [self._finalize_call(st) for st in states]
        with ThreadPoolExecutor(max_workers=min(workers, len(runnable))) as pool:
            futures = {i: pool.submit(self._run_call, states[i]) for i in runnable}
            outcomes: List[Dict[str, Any]] = []
            for i, st in enumerate(states):
                if st.get("should_run"):
                    try:
                        text, is_error, executed, elapsed_ms, error_code = futures[i].result()
                    except Exception as exc:  # defensive: registry.call should catch
                        text = compact_json({"error": {
                            "code": "internal_error",
                            "message": "tool failed: %s" % type(exc).__name__,
                            "next_steps": next_steps_for("internal_error", tool=st["name"])}})
                        is_error, executed, elapsed_ms, error_code = True, True, 0.0, "internal_error"
                    st.update({
                        "text": text, "is_error": is_error, "executed": executed,
                        "elapsed_ms": elapsed_ms,
                        "error_code": error_code if error_code is not None
                        else st.get("error_code"),
                    })
                outcomes.append(self._finalize_call(st))
            return outcomes
