# -*- coding: utf-8 -*-
"""Public-safe projection of agent tool output.

The agent's tools call internal loopback services (``127.0.0.1:5010`` etc.),
and some documents carry editorial metadata such as ``inventory.status=HOLD``
or ``exclusions`` lists.  Those values are useful for operators but must never
reach the model, the browser, exported conversations or MCP clients.

Every tool result passes through :func:`sanitize_public_payload` in
``ToolRegistry.call`` so the rule is enforced in one place:

* absolute URLs whose host is loopback/private/an IP literal or that carry a
  non-standard port on the public host are rewritten to the public base URL;
* internal inventory / exclusion / hold metadata keys are dropped;
* strings are recursively scrubbed, including URLs embedded in prose.
"""
from __future__ import annotations

import ipaddress
import os
import re
from typing import Any, Dict
from urllib.parse import urlsplit, urlunsplit

DEFAULT_PUBLIC_BASE = "https://plantvirusdb.top"

_URL_RE = re.compile(r"https?://[^\s\"'<>()]+", re.I)
_BARE_INTERNAL_RE = re.compile(
    r"(?<![\w.])(?:localhost|127(?:\.\d{1,3}){3}|0\.0\.0\.0|\[?::1\]?"
    r"|10(?:\.\d{1,3}){3}|192\.168(?:\.\d{1,3}){2}"
    r"|172\.(?:1[6-9]|2\d|3[01])(?:\.\d{1,3}){2})(?::\d+)?(?![\w.])",
    re.I,
)
# Metadata keys that only exist for the editorial release gate.  They are not
# part of any public dataset schema.
_INTERNAL_METADATA_KEYS = frozenset({
    "exclusions",
    "excluded",
    "excluded_reasons",
    "holds",
    "hold_reasons",
    "candidate_inventory",
    "editorial_inventory",
})
_INVENTORY_HINTS = frozenset({
    "schema", "edition", "scope", "status", "exclusions", "fields",
    "pipeline_stamp", "holds", "manifest_sha256",
})
_INTERNAL_HOSTS = frozenset({
    "localhost",
    "localhost.localdomain",
    "ip6-localhost",
    "0.0.0.0",
    "::",
    "::1",
    "host.docker.internal",
})


def _is_internal_host(host: str) -> bool:
    host = str(host or "").strip().strip("[]").lower().rstrip(".")
    if not host:
        return False
    if host in _INTERNAL_HOSTS:
        return True
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return host.endswith((".local", ".internal", ".localhost")) or "." not in host
    return bool(
        ip.is_loopback or ip.is_private or ip.is_link_local
        or ip.is_reserved or ip.is_multicast or ip.is_unspecified or not ip.is_global
    )


def _is_ip_literal(host: str) -> bool:
    try:
        ipaddress.ip_address(str(host or "").strip().strip("[]"))
        return True
    except ValueError:
        return False


def normalize_public_base(value: str = "") -> str:
    """Return a safe public origin (no internal host, no trailing slash)."""
    raw = str(value or os.environ.get("PVDB_PUBLIC_BASE") or DEFAULT_PUBLIC_BASE).strip()
    if not raw:
        return DEFAULT_PUBLIC_BASE
    if not raw.startswith(("http://", "https://")):
        raw = "https://" + raw
    try:
        parts = urlsplit(raw)
    except ValueError:
        return DEFAULT_PUBLIC_BASE
    host = parts.hostname or ""
    if not host or _is_internal_host(host):
        return DEFAULT_PUBLIC_BASE
    netloc = parts.netloc
    if _is_ip_literal(host):
        # A configured deployment IP is still public; keep it unless it is
        # private (handled above).  Do not add/keep an internal loopback port.
        pass
    return "%s://%s%s" % (parts.scheme or "https", netloc, (parts.path or "").rstrip("/"))


def _rewrite_url(url: str, public_base: str) -> str:
    try:
        parts = urlsplit(url)
    except ValueError:
        return url
    host = parts.hostname or ""
    if not host:
        return url
    base = urlsplit(public_base)
    base_host = (base.hostname or "").lower()
    try:
        port = parts.port
    except ValueError:
        port = None
    public_host = host.lower() == base_host
    if _is_internal_host(host) or _is_ip_literal(host) or (
            public_host and port and port not in (80, 443)):
        return urlunsplit((base.scheme or parts.scheme or "https", base.netloc,
                           parts.path or "/", parts.query, parts.fragment))
    # Strip redundant explicit ports on the public host.
    if public_host and port:
        return urlunsplit((base.scheme or parts.scheme or "https", base.netloc,
                           parts.path or "/", parts.query, parts.fragment))
    return url


def _sanitize_text(text: str, public_base: str) -> str:
    if "://" in text:
        text = _URL_RE.sub(lambda m: _rewrite_url(m.group(0), public_base), text)
    if any(tok in text.lower() for tok in (
            "localhost", "127.", "0.0.0.0", "::1", "10.", "192.168.", "172.")):
        host = urlsplit(public_base).netloc or "plantvirusdb.top"
        text = _BARE_INTERNAL_RE.sub(host, text)
    return text


def _drop_key(key: Any, value: Any) -> bool:
    lk = str(key or "").strip().lower()
    if lk in _INTERNAL_METADATA_KEYS:
        return True
    if lk == "inventory":
        if isinstance(value, dict):
            keys = {str(k).strip().lower() for k in value}
            if keys & _INVENTORY_HINTS:
                return True
        if isinstance(value, str) and value.strip().upper() == "HOLD":
            return True
    return False


def sanitize_public_payload(value: Any, public_base: str = "") -> Any:
    """Return a deep public-safe copy of a tool payload."""
    base = normalize_public_base(public_base)

    def walk(item: Any) -> Any:
        if isinstance(item, dict):
            out: Dict[str, Any] = {}
            for key, val in item.items():
                if _drop_key(key, val):
                    continue
                out[key] = walk(val)
            return out
        if isinstance(item, list):
            return [walk(x) for x in item]
        if isinstance(item, tuple):
            return [walk(x) for x in item]
        if isinstance(item, str):
            return _sanitize_text(item, base)
        return item

    return walk(value)
