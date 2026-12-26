# -*- coding: utf-8 -*-
"""Combined hosted agent service: token admin API + Streamable-HTTP MCP at /mcp.

Run locally::

    python -m agent_runtime.server --port 5020 --token-db agent_tokens.db \
        --admin-key dev-admin

Then::

    curl -s -X POST localhost:5020/api/agent/v2/tokens \
        -H 'X-Admin-Key: dev-admin' -H 'Content-Type: application/json' \
        -d '{"name":"claude-code"}'

Clients send ``Authorization: Bearer pvdb_ak_...`` to ``POST /mcp``.

Production wiring: bind 127.0.0.1 behind nginx (``location /mcp`` +
``location /api/agent/v2/``), add ``limit_req zone=pvdb_agent`` and
``client_max_body_size 4m``; replace the admin-key check with the platform SSO
cookie (same pattern as ``src/tools/virus_primer/agent_api.py``); set the data
version snapshot from ``data/site/DATA_VERSION``.
"""
from __future__ import annotations

import argparse
import os
import sys
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

import uvicorn
from starlette.applications import Starlette
from starlette.middleware import Middleware
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Mount, Route

from .envelope import fail
from .mcp_http import BearerAuthMiddleware, create_mcp_server
from .pvdb_tools import ApiClient, build_registry
from .registry import ToolRegistry
from .tasks import TaskStore
from .tokens import TokenStore, normalize_scope

from mcp.server.streamable_http_manager import StreamableHTTPSessionManager

_TOOLS_DIR = Path(__file__).resolve().parents[3] / "src/web/tools"
if str(_TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(_TOOLS_DIR))
try:  # platform SSO helper (HMAC-signed pvdb_sso cookie); absent in minimal checkouts
    import pvdb_sso as _pvdb_sso  # type: ignore
except Exception:  # pragma: no cover - optional in unit tests
    _pvdb_sso = None


def _json(payload: Any, status: int = 200, headers: Optional[Dict[str, str]] = None) -> JSONResponse:
    return JSONResponse(payload, status_code=status, headers=headers)


def build_app(registry: ToolRegistry, token_store: TokenStore, *,
              admin_key: Optional[str] = None,
              mcp_path: str = "/mcp",
              json_response: bool = True,
              help_url: str = "/help/mcp.html#token",
              sso_module: Any = None) -> Starlette:
    """Combined agent app.

    Token management accepts either:

    * a signed-in platform account (``pvdb_sso`` cookie, same HMAC as the rest of
      the site) — every account may manage only its own tokens; or
    * the ``X-Admin-Key`` header matching ``PVDB_AGENT_ADMIN_KEY`` (CLI/scripts,
      can list/revoke all tokens).

    The old single shared admin key still works for local development, but the
    SSO path is what the site's ``/help/mcp.html`` page calls from the browser.
    """
    admin_key = admin_key if admin_key is not None else os.environ.get("PVDB_AGENT_ADMIN_KEY", "")
    sso = sso_module if sso_module is not None else _pvdb_sso
    server = create_mcp_server(registry, token_store)
    session_manager = StreamableHTTPSessionManager(app=server, json_response=json_response, stateless=False)

    async def handle_mcp(scope, receive, send):
        await session_manager.handle_request(scope, receive, send)

    def _identity(request: Request) -> Tuple[bool, Optional[str], bool]:
        """Return (allowed, owner_uid, is_admin_key)."""
        if admin_key:
            got = request.headers.get("x-admin-key", "")
            if got and got == admin_key:
                return True, None, True
        if sso is not None:
            cookie = request.cookies.get(getattr(sso, "COOKIE_NAME", "pvdb_sso"))
            try:
                session = sso.verify_session(cookie)
            except Exception:
                session = None
            if session and session.get("uid"):
                return True, str(session["uid"]), False
        return False, None, False

    async def health(_: Request) -> JSONResponse:
        return _json({"status": "ok", "service": "pvdb-agent", "tools": len(registry.names()),
                      "sso": sso is not None, "token_admin_enabled": bool(admin_key)})

    async def whoami(request: Request) -> JSONResponse:
        allowed, owner, is_admin = _identity(request)
        return _json({"logged_in": bool(allowed and not is_admin),
                      "uid": owner, "admin_key": is_admin})

    async def list_tokens(request: Request) -> JSONResponse:
        allowed, owner, is_admin = _identity(request)
        if not allowed:
            return _json(fail("unauthorized", "sign in with a platform account first"), 401)
        items = token_store.list() if is_admin else token_store.list(owner=owner)
        return _json({"tokens": items, "count": len(items),
                      "scope": "all" if is_admin else "owner"})

    async def create_token(request: Request) -> JSONResponse:
        allowed, owner, is_admin = _identity(request)
        if not allowed:
            return _json(fail("unauthorized", "sign in with a platform account first"), 401)
        try:
            body = await request.json()
        except Exception:
            return _json(fail("invalid_arguments", "JSON body is required"), 400)
        if not isinstance(body, dict):
            return _json(fail("invalid_arguments", "JSON body must be an object"), 400)
        try:
            ttl_days = int(body.get("ttl_days", 90))
            daily_gb = float(body.get("daily_gb", 2.0))
            if ttl_days < 1 or ttl_days > 3650 or daily_gb <= 0 or daily_gb > 50:
                raise ValueError("ttl_days must be 1..3650 and daily_gb 0..50")
            scope = normalize_scope(body.get("scope", "read"))
            token = token_store.create(
                str(body.get("name") or ""), ttl_days=ttl_days,
                daily_byte_limit=max(1, int(daily_gb * 1024 ** 3)),
                owner="" if is_admin else (owner or ""), scope=scope)
        except (ValueError, TypeError) as exc:
            return _json(fail("invalid_arguments", str(exc)), 400)
        # Plaintext token is returned exactly once; never logged.
        return _json(token, 201)

    async def revoke_token(request: Request) -> JSONResponse:
        allowed, owner, is_admin = _identity(request)
        if not allowed:
            return _json(fail("unauthorized", "sign in with a platform account first"), 401)
        token_id = request.path_params.get("token_id", "")
        ok = token_store.revoke(token_id) if is_admin else token_store.revoke(token_id, owner=owner)
        if not ok:
            return _json(fail("not_found", "token not found, already revoked, or not yours"), 404)
        return _json({"revoked": True, "token_id": token_id})

    @asynccontextmanager
    async def lifespan(app):
        async with session_manager.run():
            yield

    return Starlette(
        routes=[
            Route("/health", health, methods=["GET"]),
            Route("/api/agent/v2/whoami", whoami, methods=["GET"]),
            Route("/api/agent/v2/tokens", list_tokens, methods=["GET"]),
            Route("/api/agent/v2/tokens", create_token, methods=["POST"]),
            Route("/api/agent/v2/tokens/{token_id}", revoke_token, methods=["DELETE"]),
            Mount(mcp_path, app=handle_mcp),
        ],
        middleware=[Middleware(BearerAuthMiddleware, token_store=token_store,
                               help_url=help_url, protected_prefix=mcp_path, registry=registry)],
        lifespan=lifespan,
    )


def main(argv: Optional[list] = None) -> int:
    here = os.path.dirname(os.path.abspath(__file__))
    parser = argparse.ArgumentParser(description="PVDB hosted agent service (MCP over Streamable HTTP)")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=5020)
    parser.add_argument("--token-db", default=os.path.join(here, "agent_tokens.db"))
    parser.add_argument("--tasks-db", default=os.path.join(here, "agent_tasks.db"))
    parser.add_argument("--api-url", default=os.environ.get("PVDB_API_URL", "http://127.0.0.1:5010/api/v1"))
    parser.add_argument("--analyze-url", default=os.environ.get("PVDB_ANALYZE_URL", "http://127.0.0.1:8073"))
    parser.add_argument("--taxablast-url", default=os.environ.get("PVDB_TAXABLAST_URL", "http://127.0.0.1:5031"))
    parser.add_argument("--evolution-url", default=os.environ.get("PVDB_EVOLUTION_URL", "http://127.0.0.1:8072"))
    parser.add_argument("--fold-url", default=os.environ.get("PVDB_FOLD_URL", "http://127.0.0.1:8800"))
    parser.add_argument("--knowledge-url", default=os.environ.get("PVDB_KNOWLEDGE_URL", "http://127.0.0.1:5002"))
    parser.add_argument("--primer-url", default=os.environ.get("PVDB_PRIMER_URL", "http://127.0.0.1:5000"))
    parser.add_argument("--identify-url", "--metabuli-url", dest="identify_url", default=os.environ.get("PVDB_IDENTIFY_URL") or os.environ.get("PVDB_METABULI_URL") or "http://127.0.0.1:5004")
    parser.add_argument("--docking-url", default=os.environ.get("PVDB_DOCKING_URL", "http://127.0.0.1:8700"))
    parser.add_argument("--sra-url", default=os.environ.get("PVDB_SRA_URL", "http://127.0.0.1:5007"))
    parser.add_argument("--serratus-url", default=os.environ.get("PVDB_SERRATUS_URL", "http://127.0.0.1:5011"))
    parser.add_argument("--public-base", default=os.environ.get("PVDB_PUBLIC_BASE", ""))
    parser.add_argument("--admin-key", default=os.environ.get("PVDB_AGENT_ADMIN_KEY", ""))
    parser.add_argument("--mcp-path", default="/mcp")
    args = parser.parse_args(argv)

    token_store = TokenStore(args.token_db)
    task_store = TaskStore(args.tasks_db)
    api = ApiClient(base_url=args.api_url)
    registry = build_registry(api=api, task_store=task_store, analyze_url=args.analyze_url,
                              taxablast_url=args.taxablast_url, evolution_url=args.evolution_url,
                              fold_url=args.fold_url, public_base=args.public_base,
                              knowledge_url=args.knowledge_url, primer_url=args.primer_url,
                              identify_url=args.identify_url, docking_url=args.docking_url,
                              sra_url=args.sra_url, serratus_url=args.serratus_url)
    app = build_app(registry, token_store, admin_key=args.admin_key, mcp_path=args.mcp_path)
    print("PVDB agent service: http://%s:%d  MCP path: %s  tools: %d"
          % (args.host, args.port, args.mcp_path, len(registry.names())))
    uvicorn.run(app, host=args.host, port=args.port, log_level="info")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
