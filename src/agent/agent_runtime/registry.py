# -*- coding: utf-8 -*-
"""Tool registry shared by the hosted MCP endpoint and the in-product agent loop.

One registry is the single source of truth for:

* MCP ``tools/list`` (``mcp.types.Tool`` with JSON Schema + annotations),
* OpenAI-style function calling (``openai_tools()``),
* documentation checks (README / ``/help/mcp.html`` tool table),
* argument validation and the uniform response envelope.

Adding a tool means registering one :class:`Tool`; nothing else needs editing
(no second list in a prompt, a README or a FastMCP decorator).
"""
from __future__ import annotations

import inspect
import json
import re
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional

from .envelope import (DEFAULT_MAX_CHARS, ToolError, compact_json, fail, fit_payload,
                       ok, serialize, snapshot_date)
from .public_view import normalize_public_base, sanitize_public_payload
from .recovery import next_steps_for

COST_CLASSES = ("free", "network", "compute", "model")
# How tool results may be transformed by the registry transport guard and by
# context compaction.  ``compact`` is the historical default; ``exact`` keeps
# scientific/structured payloads intact through compaction; ``passthrough``
# additionally skips the registry size-shaping guard (exact bytes only).
OUTPUT_POLICIES = ("exact", "compact", "passthrough")
EXACT_OUTPUT_HARD_CAP = 4_000_000


class SchemaError(ValueError):
    pass


def _type_ok(value: Any, expected: str) -> bool:
    if expected == "object":
        return isinstance(value, dict)
    if expected == "array":
        return isinstance(value, list)
    if expected == "string":
        return isinstance(value, str)
    if expected == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if expected == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if expected == "boolean":
        return isinstance(value, bool)
    if expected == "null":
        return value is None
    return True


def validate_schema(value: Any, schema: Dict[str, Any], path: str = "$") -> None:
    """Validate a small JSON-Schema subset used by our tools.

    Supported keywords: type, properties, required, additionalProperties
    (False only), enum, minimum, maximum, exclusiveMinimum, minLength,
    maxLength, minItems, maxItems, items, pattern, oneOf.  Unknown keywords are
    ignored so schemas can carry annotations (title/description/default).
    """
    if not isinstance(schema, dict):
        return
    if "oneOf" in schema and isinstance(schema["oneOf"], list):
        errors = []
        for sub in schema["oneOf"]:
            try:
                validate_schema(value, sub, path)
                return
            except SchemaError as exc:
                errors.append(str(exc))
        raise SchemaError("%s: does not match any allowed shape (%s)" % (path, "; ".join(errors[:2])))

    expected = schema.get("type")
    if isinstance(expected, list):
        if not any(_type_ok(value, t) for t in expected):
            raise SchemaError("%s: expected one of %s" % (path, ", ".join(expected)))
    elif isinstance(expected, str):
        if not _type_ok(value, expected):
            raise SchemaError("%s: expected %s" % (path, expected))

    if "enum" in schema and value not in schema["enum"]:
        raise SchemaError("%s: must be one of %s" % (path, ", ".join(map(str, schema["enum"]))))

    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if "minimum" in schema and value < schema["minimum"]:
            raise SchemaError("%s: must be >= %s" % (path, schema["minimum"]))
        if "maximum" in schema and value > schema["maximum"]:
            raise SchemaError("%s: must be <= %s" % (path, schema["maximum"]))
        if "exclusiveMinimum" in schema and value <= schema["exclusiveMinimum"]:
            raise SchemaError("%s: must be > %s" % (path, schema["exclusiveMinimum"]))

    if isinstance(value, str):
        if "minLength" in schema and len(value) < schema["minLength"]:
            raise SchemaError("%s: shorter than %d chars" % (path, schema["minLength"]))
        if "maxLength" in schema and len(value) > schema["maxLength"]:
            raise SchemaError("%s: longer than %d chars" % (path, schema["maxLength"]))
        if "pattern" in schema and re.search(schema["pattern"], value) is None:
            raise SchemaError("%s: does not match %s" % (path, schema["pattern"]))

    if isinstance(value, list):
        if "minItems" in schema and len(value) < schema["minItems"]:
            raise SchemaError("%s: needs at least %d items" % (path, schema["minItems"]))
        if "maxItems" in schema and len(value) > schema["maxItems"]:
            raise SchemaError("%s: allows at most %d items" % (path, schema["maxItems"]))
        if "items" in schema and isinstance(schema["items"], dict):
            for i, item in enumerate(value):
                validate_schema(item, schema["items"], "%s[%d]" % (path, i))

    if isinstance(value, dict):
        props = schema.get("properties") or {}
        for req in schema.get("required") or []:
            if req not in value:
                raise SchemaError("%s: missing required field %r" % (path, req))
        if schema.get("additionalProperties") is False:
            extra = sorted(set(value.keys()) - set(props.keys()))
            if extra:
                raise SchemaError("%s: unknown field(s): %s" % (path, ", ".join(extra)))
        for key, sub in props.items():
            if key in value and isinstance(sub, dict):
                validate_schema(value[key], sub, "%s.%s" % (path, key))


@dataclass
class CallContext:
    token_id: Optional[str] = None
    request_id: str = ""
    snapshot: Optional[str] = None
    source: str = "PVDP API v1"
    max_chars: int = DEFAULT_MAX_CHARS
    extra: Dict[str, Any] = field(default_factory=dict)


@dataclass
class Tool:
    name: str
    title: str
    description: str
    input_schema: Dict[str, Any]
    handler: Callable[[Dict[str, Any], CallContext], Any]
    read_only: bool = True
    idempotent: bool = True
    destructive: bool = False
    open_world: bool = False
    # Owner-internal side effect only (e.g. private notes): still requires the
    # write scope for MCP tokens, but does not need user mutation confirmation.
    internal: bool = False
    # Egress/cost classification shown on confirmation cards and used by
    # policy: free (local data), network (external HTTP API), compute
    # (submits/runs an async or expensive job), model (sends content to an
    # LLM provider).  ``egress`` is a short human-readable destination.
    cost_class: str = "free"
    egress: str = ""
    help_url: Optional[str] = None
    # Optional canonical output schema and pure UI projections.  They are
    # never sent to the model; the registry validates output and the pipeline
    # can call the projections for live and replayed rendering.
    output_schema: Optional[Dict[str, Any]] = None
    present_call: Optional[Callable[[Dict[str, Any]], Any]] = None
    present_result: Optional[Callable[[Dict[str, Any], Dict[str, Any]], Any]] = None
    # Explicit per-tool execution timeout in ms; overrides the pipeline default.
    timeout_ms: Optional[int] = None
    # exact | compact | passthrough: controls lossy transport trimming and
    # context-compaction pruning/stubbing (see OUTPUT_POLICIES).
    output_policy: str = "compact"

    def mcp_annotations(self) -> Dict[str, bool]:
        return {
            "readOnlyHint": bool(self.read_only),
            "destructiveHint": bool(self.destructive),
            "idempotentHint": bool(self.idempotent),
            "openWorldHint": bool(self.open_world),
        }


class ToolRegistry:
    def __init__(self, *, source: str = "PVDP API v1",
                 snapshot: Optional[str] = None,
                 max_chars: int = DEFAULT_MAX_CHARS,
                 public_base: str = ""):
        self.source = source
        self.snapshot = snapshot or snapshot_date()
        self.max_chars = max_chars
        self.public_base = normalize_public_base(public_base)
        self._tools: Dict[str, Tool] = {}

    def register(self, tool: Tool) -> Tool:
        if not re.fullmatch(r"[a-z][a-z0-9_]{1,60}", tool.name):
            raise ValueError("invalid tool name %r" % tool.name)
        if tool.name in self._tools:
            raise ValueError("duplicate tool %r" % tool.name)
        if not callable(tool.handler):
            raise ValueError("tool %r handler must be callable" % tool.name)
        schema = tool.input_schema
        if not isinstance(schema, dict) or schema.get("type") != "object":
            raise ValueError("tool %r input_schema must be an object schema" % tool.name)
        if tool.cost_class not in COST_CLASSES:
            raise ValueError("tool %r cost_class must be one of %s" % (tool.name, ", ".join(COST_CLASSES)))
        if str(tool.output_policy or "").lower() not in OUTPUT_POLICIES:
            raise ValueError("tool %r output_policy must be one of %s" % (
                tool.name, ", ".join(OUTPUT_POLICIES)))
        tool.output_policy = str(tool.output_policy).lower()
        self._tools[tool.name] = tool
        return tool

    def get(self, name: str) -> Optional[Tool]:
        return self._tools.get(name)

    def names(self) -> List[str]:
        return list(self._tools.keys())

    def tools(self) -> List[Tool]:
        return list(self._tools.values())

    def restricted(self, allowed_names: Any) -> "ToolRegistry":
        """Return a new registry exposing only the named tools (server-side whitelist).

        Unknown names are ignored; callers validate requested names beforehand
        when they need to reject typos.  Tool handlers are shared by reference.
        """
        if isinstance(allowed_names, str):
            allowed = {allowed_names}
        else:
            allowed = {str(n) for n in (allowed_names or []) if str(n or "").strip()}
        out = ToolRegistry(source=self.source, snapshot=self.snapshot, max_chars=self.max_chars,
                           public_base=self.public_base)
        for tool in self._tools.values():
            if tool.name in allowed:
                out.register(tool)
        return out

    def subset(self, allowed_names: Any) -> "ToolRegistry":
        """Compatibility alias for :meth:`restricted`."""
        return self.restricted(allowed_names)

    # -- views -----------------------------------------------------------
    def mcp_tools(self, *, read_only_only: bool = False) -> List[Any]:
        """Return ``mcp.types.Tool`` objects for the lowlevel MCP server.

        ``read_only_only`` filters to tools a ``read``-scoped token may use
        (read-only and non-destructive).
        """
        from mcp import types
        out = []
        for t in self._tools.values():
            if read_only_only and (not t.read_only or t.destructive):
                continue
            out.append(types.Tool(
                name=t.name,
                description=t.description,
                inputSchema=t.input_schema,
                annotations=types.ToolAnnotations(**t.mcp_annotations()),
            ))
        return out

    def output_policies(self) -> Dict[str, str]:
        """Map tool name -> output_policy for context compaction."""
        return {t.name: (getattr(t, "output_policy", "compact") or "compact")
                for t in self._tools.values()}

    def openai_tools(self, names: Optional[Any] = None) -> List[Dict[str, Any]]:
        """OpenAI-style specs; optionally restrict to ``names`` (preserving order)."""
        allowed = None
        if names is not None:
            allowed = {str(n) for n in (names or [])}
        return [{
            "type": "function",
            "function": {
                "name": t.name,
                "description": t.description,
                "parameters": t.input_schema,
            },
        } for t in self._tools.values() if allowed is None or t.name in allowed]

    def present_call(self, name: str, arguments: Optional[Dict[str, Any]] = None) -> Any:
        """Pure optional UI projection for a pending tool call."""
        tool = self._tools.get(name)
        if tool is None or not callable(tool.present_call):
            return None
        try:
            return tool.present_call(dict(arguments or {}))
        except Exception:
            return None

    def present_result(self, name: str, arguments: Optional[Dict[str, Any]] = None,
                       result: Optional[Dict[str, Any]] = None) -> Any:
        """Pure optional UI projection for a completed tool call."""
        tool = self._tools.get(name)
        if tool is None or not callable(tool.present_result):
            return None
        try:
            return tool.present_result(dict(arguments or {}), dict(result or {}))
        except Exception:
            return None

    # -- execution -------------------------------------------------------
    def call(self, name: str, arguments: Optional[Dict[str, Any]] = None,
             ctx: Optional[CallContext] = None) -> tuple:
        """Execute a tool. Returns ``(text, is_error)`` with a JSON envelope."""
        ctx = ctx or CallContext(source=self.source, snapshot=self.snapshot,
                                 max_chars=self.max_chars)
        tool = self._tools.get(name)
        if tool is None:
            return compact_json(fail("unknown_tool", "unknown tool %r" % name,
                                     help_url="/help/mcp.html#tools",
                                     next_steps=next_steps_for("unknown_tool", tool=name))), True
        args = arguments if isinstance(arguments, dict) else {}
        help_url = tool.help_url or "/help/mcp.html#tools"
        try:
            validate_schema(args, tool.input_schema)
        except SchemaError as exc:
            # Argument errors should point at documentation, not a tool's live route.
            guide = help_url if help_url.startswith("/help/") else "/help/mcp.html#tools"
            return compact_json(fail("invalid_arguments", str(exc), help_url=guide,
                                     next_steps=next_steps_for("invalid_arguments", tool=name))), True
        if tool.destructive:
            return compact_json(fail(
                "destructive_tool_blocked",
                "Tool %r is marked destructive and is disabled by server policy." % name,
                help_url=help_url,
                next_steps=next_steps_for("destructive_tool_blocked", tool=name))), True
        started = time.perf_counter()
        try:
            data = tool.handler(dict(args), ctx)
        except ToolError as exc:
            payload = exc.as_payload()
            payload["error"].setdefault("help_url", help_url)
            payload["error"].setdefault(
                "next_steps", exc.next_steps or next_steps_for(exc.code, tool=name))
            payload = sanitize_public_payload(payload, self.public_base)
            return compact_json(payload), True
        except Exception as exc:  # noqa: BLE001 - never leak stack traces to agents
            return compact_json(fail("internal_error", "tool failed: %s" % type(exc).__name__,
                                     help_url=help_url,
                                     next_steps=next_steps_for("internal_error", tool=name))), True
        finally:
            ctx.extra.setdefault("elapsed_ms", int((time.perf_counter() - started) * 1000))
        if data is None:
            data = {}
        if tool.output_schema:
            try:
                validate_schema(data, tool.output_schema, path="$.data")
            except SchemaError as exc:
                return compact_json(fail(
                    "invalid_tool_output",
                    "tool %r returned data that violates its output schema: %s" % (name, exc),
                    help_url=help_url,
                    next_steps=next_steps_for("internal_error", tool=name))), True
        # Single public-output gate for every tool result: no loopback/private
        # URLs, no internal service ports and no editorial HOLD/exclusion fields.
        data = sanitize_public_payload(data, self.public_base)
        row_count = None
        notes: List[str] = []
        if isinstance(data, dict):
            if isinstance(data.get("rows"), list):
                row_count = len(data["rows"])
            elif isinstance(data.get("data"), list):
                row_count = len(data["data"])
            elif isinstance(data.get("meta"), dict) and isinstance(data["meta"].get("total"), int):
                row_count = data["meta"]["total"]
        payload = ok(tool.name, data,
                     source=ctx.source,
                     snapshot=ctx.snapshot or self.snapshot,
                     returned_rows=row_count,
                     notes=notes)
        policy = str(getattr(tool, "output_policy", "compact") or "compact").lower()
        if policy == "passthrough":
            return compact_json(payload), False
        if policy == "exact":
            hard_cap = max(int(ctx.max_chars or self.max_chars), EXACT_OUTPUT_HARD_CAP)
            return compact_json(fit_payload(payload, max_chars=hard_cap)), False
        return serialize(fit_payload(payload, max_chars=ctx.max_chars or self.max_chars)), False
