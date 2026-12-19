# -*- coding: utf-8 -*-
"""Hosted, token-authenticated MCP endpoint (Streamable HTTP) for PVDB.

Usage::

    python -m agent_runtime.server --host 127.0.0.1 --port 5020 --db agent_tokens.db

Clients connect to ``http(s)://host/mcp`` with
``Authorization: Bearer pvdb_ak_...``.  Missing/invalid/expired/revoked tokens
get HTTP 401 with an ``error.help_url``; over-quota tokens get HTTP 429 with
``Retry-After``.  Tool results use the uniform envelope from ``envelope.py``;
failed tool calls set MCP ``isError: true`` and carry the JSON error envelope.

Only the read-only 16-tool core is exposed by default; mutating tools
(``submit_analysis``, ``cancel_analysis``) are included because a personal
token is an authenticated, quota-metered identity (the same design PhageAgent
uses).  Rate limiting per IP stays in nginx.
"""
from __future__ import annotations

import json
import time
from contextlib import asynccontextmanager
from contextvars import ContextVar
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from mcp import types
from mcp.server.lowlevel import Server
from mcp.server.streamable_http_manager import StreamableHTTPSessionManager
from starlette.applications import Starlette
from starlette.middleware import Middleware
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Mount, Route

from .envelope import fail
from .registry import CallContext, ToolRegistry
from .tokens import QuotaExceeded, TokenStore

CURRENT_TOKEN_ID: ContextVar[Optional[str]] = ContextVar("pvdb_agent_token_id", default=None)
DEFAULT_HELP_URL = "/help/mcp.html#token"
DEFAULT_INSTRUCTIONS = """\
PVDB (Plant Virus Database Platform) agent tools: plant-virus sequences, ICTV
taxonomy, hosts/vectors, primers, symptoms, compounds, structures, quarantine
and literature, plus PVDB Analyze jobs.

Workflow:
1. api_catalog() first — never guess a dataset id; ids look like "module.name".
2. resolve_virus_name() before filtering species columns (ICTV canonical names).
3. virus_profile(name) for a one-call cross-module profile; dataset_query() for
   tables; get_record() for one row; get_sequence() for residues.
4. list_analysis_tools() → submit_analysis() → get_analysis_status() →
   get_analysis_result(). Reuse idempotency_key on retries.
5. Cite the dataset id/endpoint, count and retrieval date. A null field means
   unknown, never zero; an empty result means "no record in this snapshot",
   not proof of absence. Use evidence levels (curated / curated association /
   GenBank record / literature mention / predicted) when answering.
"""


def _seconds_to_utc_midnight() -> int:
    from datetime import timedelta
    now = datetime.now(timezone.utc)
    next_day = (now + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    return max(1, int((next_day - now).total_seconds()))


class BearerAuthMiddleware:
    """Pure-ASGI middleware: Bearer token -> token id contextvar, 401/429 JSON.

    Only paths under ``protected_prefix`` require a token, so ``/health`` and
    the admin token routes in ``server.py`` can use their own checks.
    """

    def __init__(self, app, token_store: TokenStore, help_url: str = DEFAULT_HELP_URL,
                 protected_prefix: str = "/mcp"):
        self.app = app
        self.token_store = token_store
        self.help_url = help_url
        self.protected_prefix = protected_prefix or "/mcp"

    async def __call__(self, scope, receive, send):
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return
        path = scope.get("path") or ""
        if not (path == self.protected_prefix or path.startswith(self.protected_prefix.rstrip("/") + "/")):
            await self.app(scope, receive, send)
            return
        headers = {k.lower(): v for k, v in scope.get("headers") or []}
        auth = headers.get(b"authorization", b"").decode("latin-1").strip()
        token = auth[7:].strip() if auth.lower().startswith("bearer ") else ""
        record = self.token_store.verify(token) if token else None
        if record is None:
            resp = JSONResponse(
                fail("unauthorized",
                     "Missing, invalid, expired or revoked Bearer token. Create one at "
                     "/help/mcp.html#token and send 'Authorization: Bearer pvdb_ak_...'.",
                     help_url=self.help_url),
                status_code=401,
                headers={"WWW-Authenticate": 'Bearer realm="pvdb-agent"'},
            )
            await resp(scope, receive, send)
            return
        remaining = self.token_store.remaining_today(record["id"])
        if remaining is not None and remaining <= 0:
            retry = _seconds_to_utc_midnight()
            resp = JSONResponse(
                fail("quota_exceeded",
                     "Daily byte quota exhausted for this token; retry after %d seconds." % retry,
                     help_url=self.help_url),
                status_code=429,
                headers={"Retry-After": str(retry)},
            )
            await resp(scope, receive, send)
            return
        reset = CURRENT_TOKEN_ID.set(record["id"])
        try:
            await self.app(scope, receive, send)
        finally:
            CURRENT_TOKEN_ID.reset(reset)


def create_mcp_server(registry: ToolRegistry, token_store: TokenStore, *,
                      name: str = "plant-virus-db-agent",
                      version: str = "0.1.0",
                      instructions: str = DEFAULT_INSTRUCTIONS) -> Server:
    server = Server(name, version=version, instructions=instructions)

    @server.list_tools()
    async def _list_tools() -> List[types.Tool]:
        return registry.mcp_tools()

    @server.call_tool()
    async def _call_tool(name: str, arguments: Optional[Dict[str, Any]]) -> List[types.TextContent]:
        token_id = CURRENT_TOKEN_ID.get()
        if not token_id:
            # Should never happen behind BearerAuthMiddleware; fail closed.
            raise RuntimeError(json.dumps(fail("unauthorized", "Bearer token required"),
                                          ensure_ascii=False))
        ctx = CallContext(token_id=token_id)
        text, is_error = registry.call(name, arguments or {}, ctx)
        try:
            token_store.charge(token_id, len(text.encode("utf-8")))
        except QuotaExceeded as exc:
            raise RuntimeError(json.dumps(
                fail("quota_exceeded", "Daily byte quota exhausted; retry after %d seconds."
                     % exc.retry_after, help_url=DEFAULT_HELP_URL), ensure_ascii=False))
        if is_error:
            # The lowlevel MCP decorator turns exceptions into isError=true with
            # str(exc) as the text block, which is our JSON error envelope.
            raise RuntimeError(text)
        return [types.TextContent(type="text", text=text)]

    return server


def build_mcp_app(registry: ToolRegistry, token_store: TokenStore, *,
                  path: str = "/mcp",
                  help_url: str = DEFAULT_HELP_URL,
                  instructions: str = DEFAULT_INSTRUCTIONS,
                  json_response: bool = True) -> Starlette:
    """Build the Starlette app exposing Streamable HTTP MCP at ``path`` + /health."""
    server = create_mcp_server(registry, token_store, instructions=instructions)
    session_manager = StreamableHTTPSessionManager(
        app=server, json_response=json_response, stateless=False)

    async def handle_streamable_http(scope, receive, send):
        await session_manager.handle_request(scope, receive, send)

    async def health(_: Request) -> JSONResponse:
        return JSONResponse({"status": "ok", "service": "pvdb-agent-mcp",
                             "tools": len(registry.names())})

    @asynccontextmanager
    async def lifespan(app):
        async with session_manager.run():
            yield

    return Starlette(
        routes=[Mount(path, app=handle_streamable_http), Route("/health", health)],
        middleware=[Middleware(BearerAuthMiddleware, token_store=token_store,
                               help_url=help_url, protected_prefix=path)],
        lifespan=lifespan,
    )
