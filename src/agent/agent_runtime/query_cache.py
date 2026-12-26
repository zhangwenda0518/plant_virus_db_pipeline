# -*- coding: utf-8 -*-
"""Small process-wide TTL/LRU cache for read-only RAG/literature tool calls.

Agent turns often repeat the same knowledge or bibliographic lookup (retries,
revision passes, Deep Analysis evidence stages, multiple workflows).  Caching
successful JSON payloads for a short TTL cuts multi-second RAG/HTTP latency
without changing response contracts.  Cache keys include service URLs and
normalized arguments; failures are never cached.
"""
from __future__ import annotations

import json
import os
import threading
import time
from collections import OrderedDict
from typing import Any, Callable, Dict, Optional, Tuple

_LOCK = threading.RLock()
_ENTRIES: "OrderedDict[str, Tuple[float, str]]" = OrderedDict()
_STATS: Dict[str, int] = {"hits": 0, "misses": 0, "sets": 0, "evictions": 0}


def _env_float(name: str, default: float, low: float = 0.0, high: float = 3600.0) -> float:
    raw = str(os.environ.get(name, "") or "").strip()
    try:
        value = float(raw) if raw else default
    except (TypeError, ValueError):
        value = default
    return max(low, min(high, value))


def _env_int(name: str, default: int, low: int = 16, high: int = 4096) -> int:
    raw = str(os.environ.get(name, "") or "").strip()
    try:
        value = int(raw) if raw else default
    except (TypeError, ValueError):
        value = default
    return max(low, min(high, value))


def default_ttl_s() -> float:
    return _env_float("PVDB_AGENT_QUERY_CACHE_TTL_S", 300.0)


def _max_entries() -> int:
    return _env_int("PVDB_AGENT_QUERY_CACHE_MAX", 256)


def make_key(namespace: str, *parts: Any) -> str:
    try:
        encoded = json.dumps(parts, ensure_ascii=False, sort_keys=True, default=str,
                             separators=(",", ":"))
    except (TypeError, ValueError):
        encoded = repr(parts)
    return "%s:%s" % (namespace, encoded)


def get_cached(key: str) -> Optional[Any]:
    now = time.time()
    with _LOCK:
        hit = _ENTRIES.get(key)
        if hit is None:
            _STATS["misses"] += 1
            return None
        expires, raw = hit
        if expires <= now:
            _ENTRIES.pop(key, None)
            _STATS["misses"] += 1
            return None
        _ENTRIES.move_to_end(key)
        _STATS["hits"] += 1
        try:
            return json.loads(raw)
        except (TypeError, ValueError):
            _ENTRIES.pop(key, None)
            return None


def set_cached(key: str, value: Any, ttl_s: Optional[float] = None) -> bool:
    ttl = default_ttl_s() if ttl_s is None else max(0.0, min(3600.0, float(ttl_s)))
    if ttl <= 0:
        return False
    try:
        raw = json.dumps(value, ensure_ascii=False, default=str, separators=(",", ":"))
        json.loads(raw)
    except (TypeError, ValueError):
        return False
    with _LOCK:
        _ENTRIES[key] = (time.time() + ttl, raw)
        _ENTRIES.move_to_end(key)
        limit = _max_entries()
        while len(_ENTRIES) > limit:
            _ENTRIES.popitem(last=False)
            _STATS["evictions"] += 1
        _STATS["sets"] += 1
    return True


def get_or_load(key: str, loader: Callable[[], Any], *, ttl_s: Optional[float] = None) -> Any:
    cached = get_cached(key)
    if cached is not None:
        return cached
    value = loader()
    if value is not None:
        set_cached(key, value, ttl_s)
    return value


def clear_cache() -> None:
    with _LOCK:
        _ENTRIES.clear()
        for key in _STATS:
            _STATS[key] = 0


def cache_stats() -> Dict[str, Any]:
    with _LOCK:
        return {
            "entries": len(_ENTRIES),
            "hits": _STATS["hits"],
            "misses": _STATS["misses"],
            "sets": _STATS["sets"],
            "evictions": _STATS["evictions"],
            "ttl_s": default_ttl_s(),
        }
