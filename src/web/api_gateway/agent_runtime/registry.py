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
    help_url: Optional[str] = None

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
                 max_chars: int = DEFAULT_MAX_CHARS):
        self.source = source
        self.snapshot = snapshot or snapshot_date()
        self.max_chars = max_chars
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
        out = ToolRegistry(source=self.source, snapshot=self.snapshot, max_chars=self.max_chars)
        for tool in self._tools.values():
            if tool.name in allowed:
                out.register(tool)
        return out

    def subset(self, allowed_names: Any) -> "ToolRegistry":
        """Compatibility alias for :meth:`restricted`."""
        return self.restricted(allowed_names)

    # -- views -----------------------------------------------------------
    def mcp_tools(self) -> List[Any]:
        """Return ``mcp.types.Tool`` objects for the lowlevel MCP server."""
        from mcp import types
        out = []
        for t in self._tools.values():
            out.append(types.Tool(
                name=t.name,
                description=t.description,
                inputSchema=t.input_schema,
                annotations=types.ToolAnnotations(**t.mcp_annotations()),
            ))
        return out

    def openai_tools(self) -> List[Dict[str, Any]]:
        return [{
            "type": "function",
            "function": {
                "name": t.name,
                "description": t.description,
                "parameters": t.input_schema,
            },
        } for t in self._tools.values()]

    # -- execution -------------------------------------------------------
    def call(self, name: str, arguments: Optional[Dict[str, Any]] = None,
             ctx: Optional[CallContext] = None) -> tuple:
        """Execute a tool. Returns ``(text, is_error)`` with a JSON envelope."""
        ctx = ctx or CallContext(source=self.source, snapshot=self.snapshot,
                                 max_chars=self.max_chars)
        tool = self._tools.get(name)
        if tool is None:
            return compact_json(fail("unknown_tool", "unknown tool %r" % name,
                                     help_url="/help/mcp.html#tools")), True
        args = arguments if isinstance(arguments, dict) else {}
        help_url = tool.help_url or "/help/mcp.html#tools"
        try:
            validate_schema(args, tool.input_schema)
        except SchemaError as exc:
            # Argument errors should point at documentation, not a tool's live route.
            guide = help_url if help_url.startswith("/help/") else "/help/mcp.html#tools"
            return compact_json(fail("invalid_arguments", str(exc), help_url=guide)), True
        if tool.destructive:
            return compact_json(fail(
                "destructive_tool_blocked",
                "Tool %r is marked destructive and is disabled by server policy." % name,
                help_url=help_url)), True
        started = time.perf_counter()
        try:
            data = tool.handler(dict(args), ctx)
        except ToolError as exc:
            payload = exc.as_payload()
            payload["error"].setdefault("help_url", help_url)
            return compact_json(payload), True
        except Exception as exc:  # noqa: BLE001 - never leak stack traces to agents
            return compact_json(fail("internal_error", "tool failed: %s" % type(exc).__name__,
                                     help_url=help_url)), True
        finally:
            ctx.extra.setdefault("elapsed_ms", int((time.perf_counter() - started) * 1000))
        if data is None:
            data = {}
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
        return serialize(fit_payload(payload, max_chars=ctx.max_chars or self.max_chars)), False
