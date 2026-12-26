# -*- coding: utf-8 -*-
"""Optional MCP client: attach read-only tools from external MCP servers.

Configuration (``PVDB_AGENT_MCP_SERVERS`` env var or the same key in agent
config) is a JSON string (or path to a JSON file) holding a list of servers::

    [{"name": "pubmed-mcp", "url": "https://example.org/mcp",
      "read_only": true, "token_env": "PUBMED_MCP_TOKEN", "timeout": 15}]

For every configured server the client performs the MCP Streamable-HTTP
handshake (``initialize`` -> ``notifications/initialized`` -> ``tools/list``)
and registers each remote tool as ``mcp_<server>_<tool>`` in the local
registry.  Remote tool calls are executed through ``tools/call`` with the
standard JSON-RPC 2.0 envelope.  Failures are fail-open: an unreachable server
simply contributes no tools and never breaks the local registry.

This is a client complement to the existing hosted MCP server
(``mcp_http.py``), whose tool definitions remain the 75-tool local registry.
"""
from __future__ import annotations

import json
import os
import re
import threading
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse

import requests

from .envelope import ToolError
from .registry import Tool, ToolRegistry

PROTOCOL_VERSION = "2025-03-26"
DEFAULT_TIMEOUT = 15.0
MAX_TOOL_NAME = 60


def load_server_configs(value: Any = None) -> List[Dict[str, Any]]:
    """Parse MCP server configuration from a JSON string/file or a Python value."""
    raw = value if value is not None else os.environ.get("PVDB_AGENT_MCP_SERVERS", "")
    if isinstance(raw, dict) and "servers" not in raw:
        raw = raw.get("PVDB_AGENT_MCP_SERVERS") or os.environ.get("PVDB_AGENT_MCP_SERVERS", "")
    if not raw:
        return []
    data: Any = None
    if isinstance(raw, str):
        text = raw.strip()
        if not text:
            return []
        if os.path.isfile(text):
            try:
                with open(text, encoding="utf-8") as fh:
                    text = fh.read()
            except OSError:
                return []
        try:
            data = json.loads(text)
        except ValueError:
            return []
    else:
        data = raw
    if isinstance(data, dict):
        data = data.get("servers") or []
    if not isinstance(data, list):
        return []
    out: List[Dict[str, Any]] = []
    seen = set()
    for item in data:
        if not isinstance(item, dict):
            continue
        name = re.sub(r"[^a-z0-9_]+", "_", str(item.get("name") or "").strip().lower()).strip("_")
        url = str(item.get("url") or "").strip()
        if not name or not url or not re.match(r"^https?://", url):
            continue
        if name in seen:
            continue
        seen.add(name)
        try:
            timeout = float(item.get("timeout") or DEFAULT_TIMEOUT)
        except (TypeError, ValueError):
            timeout = DEFAULT_TIMEOUT
        out.append({
            "name": name,
            "url": url,
            "read_only": bool(item.get("read_only", True)),
            "token": str(item.get("token") or "").strip(),
            "token_env": str(item.get("token_env") or "").strip(),
            "timeout": max(1.0, min(60.0, timeout)),
        })
    return out


class McpHttpClient:
    """Minimal synchronous MCP Streamable-HTTP client (JSON or SSE responses)."""

    def __init__(self, url: str, *, name: str = "mcp", timeout: float = DEFAULT_TIMEOUT,
                 token: str = "", token_env: str = ""):
        self.url = str(url)
        self.name = str(name or "mcp")
        self.timeout = max(1.0, min(60.0, float(timeout or DEFAULT_TIMEOUT)))
        self.token = str(token or "")
        self.token_env = str(token_env or "")
        self._session_id = ""
        self._initialized = False
        self._lock = threading.RLock()
        self._next_id = 0

    def _headers(self) -> Dict[str, str]:
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
            "MCP-Protocol-Version": PROTOCOL_VERSION,
        }
        token = self.token or (os.environ.get(self.token_env, "") if self.token_env else "")
        if token:
            headers["Authorization"] = "Bearer " + token
        if self._session_id:
            headers["Mcp-Session-Id"] = self._session_id
        return headers

    @staticmethod
    def _parse_sse(text: str, want_id: Any = None) -> Optional[Dict[str, Any]]:
        found = None
        for line in str(text or "").splitlines():
            if not line.startswith("data:"):
                continue
            chunk = line[5:].strip()
            if not chunk:
                continue
            try:
                obj = json.loads(chunk)
            except ValueError:
                continue
            if not isinstance(obj, dict):
                continue
            if want_id is None or obj.get("id") == want_id:
                found = obj
                if want_id is not None and obj.get("id") == want_id:
                    break
        return found

    def _post(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        try:
            resp = requests.post(self.url, json=payload, headers=self._headers(),
                                 timeout=self.timeout)
        except requests.RequestException as exc:
            raise ToolError("upstream_unavailable",
                            "MCP server %s unreachable: %s" % (self.name, type(exc).__name__)) from exc
        sid = resp.headers.get("Mcp-Session-Id") if hasattr(resp, "headers") else None
        if sid:
            self._session_id = sid
        if resp.status_code >= 400:
            raise ToolError("upstream_error",
                            "MCP server %s returned HTTP %d" % (self.name, resp.status_code))
        ctype = (resp.headers.get("Content-Type") or "").lower() if hasattr(resp, "headers") else ""
        if "text/event-stream" in ctype:
            parsed = self._parse_sse(resp.text, payload.get("id"))
            if parsed is None:
                raise ToolError("upstream_error",
                                "MCP server %s returned no matching SSE response" % self.name)
            return parsed
        try:
            data = resp.json()
        except ValueError as exc:
            raise ToolError("upstream_error",
                            "MCP server %s returned non-JSON" % self.name) from exc
        if not isinstance(data, dict):
            raise ToolError("upstream_error",
                            "MCP server %s returned an unexpected payload" % self.name)
        return data

    def _rpc(self, method: str, params: Optional[Dict[str, Any]] = None) -> Any:
        with self._lock:
            self._next_id += 1
            req_id = self._next_id
        resp = self._post({"jsonrpc": "2.0", "id": req_id, "method": method,
                           "params": params or {}})
        if isinstance(resp, dict) and resp.get("error"):
            err = resp["error"]
            message = err.get("message") if isinstance(err, dict) else str(err)
            raise ToolError("upstream_error",
                            "MCP %s %s failed: %s" % (self.name, method, str(message)[:240]))
        return resp.get("result") if isinstance(resp, dict) else None

    def initialize(self) -> None:
        with self._lock:
            if self._initialized:
                return
            try:
                self._rpc("initialize", {
                    "protocolVersion": PROTOCOL_VERSION,
                    "capabilities": {},
                    "clientInfo": {"name": "pvdb-agent", "version": "1.0"},
                })
                try:
                    self._post({"jsonrpc": "2.0", "method": "notifications/initialized",
                                "params": {}})
                except Exception:
                    pass
            finally:
                self._initialized = True

    def list_tools(self) -> List[Dict[str, Any]]:
        self.initialize()
        tools: List[Dict[str, Any]] = []
        cursor = None
        for _ in range(5):
            params = {"cursor": cursor} if cursor else {}
            result = self._rpc("tools/list", params)
            if not isinstance(result, dict):
                break
            for item in result.get("tools") or []:
                if isinstance(item, dict) and item.get("name"):
                    tools.append(item)
            cursor = result.get("nextCursor")
            if not cursor:
                break
        return tools

    def call_tool(self, name: str, arguments: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        self.initialize()
        result = self._rpc("tools/call", {"name": name, "arguments": arguments or {}})
        content = result.get("content") if isinstance(result, dict) else None
        texts: List[str] = []
        if isinstance(content, list):
            for item in content:
                if not isinstance(item, dict):
                    continue
                if item.get("type") == "text":
                    texts.append(str(item.get("text") or ""))
                elif item.get("type") == "resource":
                    resource = item.get("resource") if isinstance(item.get("resource"), dict) else {}
                    texts.append(str(resource.get("text") or ""))
        text = "\n".join(t for t in texts if t)
        return {
            "server": self.name,
            "tool": name,
            "is_error": bool(result.get("isError")) if isinstance(result, dict) else False,
            "text": text[:20000],
            "content": content if isinstance(content, list) else [],
        }


def _client_tool_name(server_name: str, remote_name: str) -> str:
    clean_server = re.sub(r"[^a-z0-9_]+", "_", str(server_name or "").lower()).strip("_")
    clean_tool = re.sub(r"[^a-z0-9_]+", "_", str(remote_name or "").lower()).strip("_")
    raw = re.sub(r"_+", "_", "mcp_%s_%s" % (clean_server, clean_tool)).strip("_")
    if len(raw) > MAX_TOOL_NAME:
        raw = raw[:MAX_TOOL_NAME].rstrip("_")
    if not re.match(r"^[a-z][a-z0-9_]{1,60}$", raw):
        raw = ("mcp_" + re.sub(r"[^a-z0-9_]+", "_", clean_server + "_" + clean_tool))[:MAX_TOOL_NAME]
    return raw or "mcp_tool"


def attach_mcp_tools(registry: ToolRegistry, *, config: Any = None,
                     allowed_tools: Optional[List[str]] = None,
                     clients: Optional[Dict[str, Any]] = None,
                     timeout: float = DEFAULT_TIMEOUT) -> ToolRegistry:
    """Discover tools from configured external MCP servers and register them locally."""
    configs = load_server_configs(config)
    if not configs:
        return registry
    allowed = set(allowed_tools) if allowed_tools is not None else None
    for cfg in configs:
        client = (clients or {}).get(cfg["name"]) if isinstance(clients, dict) else None
        if client is None:
            client = McpHttpClient(cfg["url"], name=cfg["name"], timeout=cfg.get("timeout") or timeout,
                                   token=cfg.get("token", ""), token_env=cfg.get("token_env", ""))
        try:
            remote_tools = client.list_tools()
        except Exception:
            continue
        host = urlparse(cfg["url"]).netloc
        for spec in remote_tools or []:
            if not isinstance(spec, dict):
                continue
            remote_name = str(spec.get("name") or "").strip()
            if not remote_name:
                continue
            tool_name = _client_tool_name(cfg["name"], remote_name)
            if registry.get(tool_name) is not None:
                continue
            if allowed is not None and tool_name not in allowed:
                continue
            schema = spec.get("inputSchema")
            if not isinstance(schema, dict) or schema.get("type") != "object":
                props = schema.get("properties") if isinstance(schema, dict) and isinstance(schema.get("properties"), dict) else {}
                schema = {"type": "object", "properties": props}
            description = str(spec.get("description") or "").strip()[:500]

            def _make_handler(mcp_client: Any, target: str):
                def _handler(args: Dict[str, Any], ctx: Any) -> Dict[str, Any]:
                    return mcp_client.call_tool(target, args if isinstance(args, dict) else {})
                return _handler

            registry.register(Tool(
                name=tool_name,
                title=str(spec.get("title") or remote_name)[:120],
                description=("[MCP:%s] " % cfg["name"]) + description,
                input_schema=schema,
                handler=_make_handler(client, remote_name),
                read_only=bool(cfg.get("read_only", True)),
                idempotent=bool(cfg.get("read_only", True)),
                destructive=False,
                cost_class="network",
                egress=host,
            ))
    return registry


__all__ = [
    "DEFAULT_TIMEOUT", "McpHttpClient", "attach_mcp_tools", "load_server_configs",
]
