# -*- coding: utf-8 -*-
"""Internal integration for a loopback Our Free Model (OFM) gateway.

OFM (https://github.com/Ebony-Vinyl/dsh-our-free-model) exposes an
OpenAI-compatible local API on 127.0.0.1:18900/v1.  This module only talks to
that loopback endpoint using the gateway's local ``forwardKey``; it never
exposes the key to browsers and never accepts a browser-supplied URL for the
free provider.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import threading
import time
import urllib.error
import urllib.request
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlparse

from agent_runtime.agent_loop import DeepSeekClient, LLMError

DEFAULT_OFM_URL = "http://127.0.0.1:18900/v1"
DEFAULT_OFM_KEY_FILE = "/var/lib/ofm/settings.json"
OFM_MODEL_ID_RE = re.compile(r"^[A-Za-z0-9~][A-Za-z0-9._:/~-]{0,127}$")
OFM_PROVIDER_ID = "ofm-free"
AUTO_MODEL_ID = "auto"
OFM_CACHE_TTL = 60.0
AUTO_OK_TTL = 600.0
AUTO_FAIL_COOLDOWN = 60.0
PREFERRED_AUTO_MODELS = [
    "deepseek-v4.1-flash-free",
    "kilo-auto/free",
    "mimo-v2.6-flash-free",
    "big-pickle",
    "nemotron-3.5-lightning-free",
    "hy4-flash-free",
    "z-ai/glm-5.3:free",
    "openrouter/free",
    "combo:recommended-free",
]
_OFM_CACHE: Dict[str, Any] = {}
_AUTO_HEALTH: Dict[str, Dict[str, Any]] = {}
_OFM_LOCK = threading.RLock()

_KNOWN_TOKENS = {
    "deepseek": "DeepSeek", "glm": "GLM", "ai": "AI", "nvidia": "NVIDIA",
    "mimo": "MiMo", "nemotron": "Nemotron", "kimi": "Kimi", "minimax": "MiniMax",
    "qwen": "Qwen", "gpt": "GPT", "llama": "Llama", "step": "Step", "flash": "Flash",
    "lightning": "Lightning", "super": "Super", "free": "Free", "vl": "VL",
    "toolcall": "ToolCall", "nemotron": "Nemotron", "muse": "Muse", "ember": "Ember",
    "solar": "Solar", "scale": "Scale", "hy": "HY", "recursive": "Recursive",
    "flint": "Flint", "pickle": "Pickle", "big": "Big", "space": "Space",
    "bunny": "Bunny", "union": "Union", "alpha": "Alpha", "auto": "Auto",
    "recommended": "Recommended", "combo": "Combo", "ice": "Ice", "man": "Man",
}


def _cfg(cfg: Optional[Dict[str, Any]], key: str, default: str = "") -> str:
    if cfg is not None and cfg.get(key) is not None:
        return str(cfg.get(key) or "").strip()
    return str(os.environ.get(key) or default).strip()


def _loopback_base(url: str) -> Optional[str]:
    raw = str(url or "").strip().rstrip("/")
    if not raw:
        return None
    if raw.endswith("/chat/completions"):
        raw = raw[: -len("/chat/completions")].rstrip("/")
    parsed = urlparse(raw)
    if parsed.scheme not in ("http", "https"):
        return None
    host = (parsed.hostname or "").lower()
    if host not in ("127.0.0.1", "localhost", "::1"):
        return None
    if parsed.username or parsed.password or parsed.query or parsed.fragment:
        return None
    try:
        port = parsed.port
    except ValueError:
        return None
    if port is None:
        port = 443 if parsed.scheme == "https" else 80
    if not (1 <= port <= 65535):
        return None
    path = (parsed.path or "").rstrip("/")
    return "%s://%s:%d%s" % (parsed.scheme, "127.0.0.1" if host != "::1" else "[::1]", port, path)


def ofm_key(cfg: Optional[Dict[str, Any]] = None) -> str:
    key = _cfg(cfg, "PVDB_AGENT_OFM_KEY")
    if key:
        return key
    key_file = _cfg(cfg, "PVDB_AGENT_OFM_KEY_FILE", DEFAULT_OFM_KEY_FILE)
    try:
        with open(key_file, encoding="utf-8") as fh:
            data = json.load(fh)
        if isinstance(data, dict):
            value = data.get("forwardKey")
            if isinstance(value, str) and value.strip():
                return value.strip()
    except Exception:
        pass
    return ""


def ofm_endpoint(cfg: Optional[Dict[str, Any]] = None) -> Tuple[Optional[str], str]:
    if _cfg(cfg, "PVDB_AGENT_OFM_DISABLED") in ("1", "true", "yes", "on"):
        return None, ""
    base = _loopback_base(_cfg(cfg, "PVDB_AGENT_OFM_URL", DEFAULT_OFM_URL))
    if not base:
        return None, ""
    key = ofm_key(cfg)
    if not key:
        return None, ""
    return base, key


def ofm_chat_url(cfg: Optional[Dict[str, Any]] = None) -> Tuple[Optional[str], str]:
    base, key = ofm_endpoint(cfg)
    if not base:
        return None, ""
    return base + "/chat/completions", key


def _pretty_label(mid: str) -> str:
    raw = str(mid or "").lstrip("~")
    if raw.startswith("combo:"):
        raw = raw[len("combo:"):]
        prefix = "Combo: "
    else:
        prefix = ""
    free_suffix = ""
    if raw.endswith("-free") or raw.endswith(":free"):
        raw = raw[:-5]
        free_suffix = " (free)"
    tokens = re.split(r"[-_/:\s]+", raw)
    out: List[str] = []
    for tok in tokens:
        if not tok:
            continue
        low = tok.lower()
        if low in _KNOWN_TOKENS:
            out.append(_KNOWN_TOKENS[low])
        elif re.match(r"^v?\d", low):
            out.append(low[:1].upper() + low[1:] if low.startswith("v") else low)
        else:
            out.append(low[:1].upper() + low[1:])
    label = (prefix + " ".join(out)).strip() or str(mid)
    return label + free_suffix


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Refuse server redirects for loopback OFM gateway calls."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise urllib.error.HTTPError(
            req.full_url, code, "redirects are not followed", headers, fp)


def _fetch_models(base: str, key: str, timeout: float) -> List[Dict[str, Any]]:
    req = urllib.request.Request(
        base + "/models",
        headers={"Authorization": "Bearer " + key, "Accept": "application/json"})
    opener = urllib.request.build_opener(
        urllib.request.ProxyHandler({}), _NoRedirectHandler())
    with opener.open(req, timeout=timeout) as resp:
        payload = json.loads(resp.read().decode("utf-8", "replace"))
    rows = payload.get("data") if isinstance(payload, dict) else None
    out: List[Dict[str, Any]] = []
    seen = set()
    for row in rows or []:
        if not isinstance(row, dict):
            continue
        mid = str(row.get("id") or "").strip()
        if not OFM_MODEL_ID_RE.match(mid) or mid in seen:
            continue
        seen.add(mid)
        ctx = row.get("context_window")
        bits = ["OFM free lane", mid]
        if isinstance(ctx, (int, float)) and ctx > 0:
            k = int(ctx) // 1000
            bits.append("%sk ctx" % k if k < 1000 else "%.1fM ctx" % (ctx / 1000000.0))
        out.append({
            "id": mid,
            "label": _pretty_label(mid),
            "description": " · ".join(bits),
            "context_window": int(ctx) if isinstance(ctx, (int, float)) and ctx > 0 else None,
        })
        if len(out) >= 60:
            break
    return out


def ofm_models(cfg: Optional[Dict[str, Any]] = None, *, timeout: float = 4.0,
               force: bool = False) -> List[Dict[str, Any]]:
    base, key = ofm_endpoint(cfg)
    if not base:
        return []
    cache_key = base + "|" + hashlib.sha256(key.encode("utf-8")).hexdigest()[:12]
    now = time.time()
    with _OFM_LOCK:
        cached = _OFM_CACHE.get(cache_key)
        if not force and cached and now - cached.get("ts", 0) < OFM_CACHE_TTL:
            return [dict(x) for x in cached.get("models") or []]
    try:
        models = _fetch_models(base, key, timeout)
    except Exception:
        with _OFM_LOCK:
            if cached:
                return [dict(x) for x in cached.get("models") or []]
        return []
    with _OFM_LOCK:
        _OFM_CACHE[cache_key] = {"ts": now, "models": models}
    return [dict(x) for x in models]


def ofm_model_ids(cfg: Optional[Dict[str, Any]] = None) -> set:
    return {str(m.get("id")) for m in ofm_models(cfg) if m.get("id")}


def ofm_auto_candidates(cfg: Optional[Dict[str, Any]] = None) -> List[str]:
    available = [str(m.get("id")) for m in ofm_models(cfg) if m.get("id")]
    if not available:
        return []
    avail_set = set(available)
    preferred = [mid for mid in PREFERRED_AUTO_MODELS if mid in avail_set]
    rest = [mid for mid in available if mid not in set(preferred)]
    return preferred + rest


def _ordered_auto_candidates(cfg: Optional[Dict[str, Any]] = None) -> List[str]:
    candidates = ofm_auto_candidates(cfg)
    if not candidates:
        return []
    now = time.time()
    healthy: List[Any] = []
    unknown: List[str] = []
    stale: List[str] = []
    cooling: List[str] = []
    with _OFM_LOCK:
        for mid in candidates:
            h = _AUTO_HEALTH.get(mid)
            if not h:
                unknown.append(mid)
            elif h.get("ok") and now - float(h.get("ts") or 0) < AUTO_OK_TTL:
                healthy.append((float(h.get("latency") or 99.0), mid))
            elif not h.get("ok") and now - float(h.get("ts") or 0) < AUTO_FAIL_COOLDOWN:
                cooling.append(mid)
            else:
                stale.append(mid)
    healthy.sort(key=lambda x: x[0])
    return [m for _, m in healthy] + unknown + stale + cooling


def _mark_auto_success(mid: str, elapsed: float) -> None:
    with _OFM_LOCK:
        _AUTO_HEALTH[mid] = {"ok": True, "ts": time.time(), "latency": max(0.0, float(elapsed))}


def _mark_auto_failure(mid: str) -> None:
    with _OFM_LOCK:
        prev = _AUTO_HEALTH.get(mid) or {}
        _AUTO_HEALTH[mid] = {
            "ok": False, "ts": time.time(), "latency": float(prev.get("latency") or 99.0),
            "failures": int(prev.get("failures") or 0) + 1,
        }


def _empty_message(msg: Any) -> bool:
    if not isinstance(msg, dict):
        return True
    if msg.get("tool_calls"):
        return False
    content = msg.get("content")
    return not (isinstance(content, str) and content.strip())


class OFMAutoClient:
    """LLM facade that auto-tests OFM free models and fails over on errors."""

    def __init__(self, cfg: Optional[Dict[str, Any]] = None, *, timeout: float = 120.0,
                 max_attempts: int = 6):
        self.cfg = dict(cfg) if cfg else {}
        self.timeout = timeout
        self.max_attempts = max(1, int(max_attempts or 6))
        self.used_model: Optional[str] = None
        self.attempts: List[Dict[str, Any]] = []

    def _build_client(self, mid: str) -> DeepSeekClient:
        endpoint, key = ofm_chat_url(self.cfg)
        if not endpoint or not key:
            raise LLMError("OFM free gateway is not configured")
        return DeepSeekClient(api_key=key, model=mid, api_url=endpoint,
                              loopback_url=True, timeout=self.timeout)

    def __call__(self, messages: List[Dict[str, Any]], tools: List[Dict[str, Any]]) -> Dict[str, Any]:
        candidates = _ordered_auto_candidates(self.cfg)[:self.max_attempts]
        if not candidates:
            raise LLMError("no OFM free models available")
        errors: List[str] = []
        for mid in candidates:
            started = time.perf_counter()
            try:
                client = self._build_client(mid)
                msg = client(messages, tools)
                if _empty_message(msg):
                    raise LLMError("empty response")
                elapsed = time.perf_counter() - started
                _mark_auto_success(mid, elapsed)
                self.used_model = mid
                self.attempts.append({"model": mid, "ok": True, "elapsed": round(elapsed, 2)})
                return msg
            except Exception as exc:  # noqa: BLE001 - try the next free model
                _mark_auto_failure(mid)
                errors.append("%s: %s" % (mid, str(exc)[:120]))
                self.attempts.append({"model": mid, "ok": False, "error": str(exc)[:160]})
                continue
        raise LLMError("all OFM free models unavailable (%s)" % "; ".join(errors[-3:])[:240])

    def stream_chat(self, messages: List[Dict[str, Any]], tools: List[Dict[str, Any]],
                    on_text_delta: Optional[Any] = None, timeout: Optional[float] = None) -> Dict[str, Any]:
        candidates = _ordered_auto_candidates(self.cfg)[:self.max_attempts]
        if not candidates:
            raise LLMError("no OFM free models available")
        errors: List[str] = []
        for mid in candidates:
            emitted = [False]

            def _cb(text: str) -> None:
                if text:
                    emitted[0] = True
                    if on_text_delta is not None:
                        try:
                            on_text_delta(text)
                        except Exception:
                            pass

            started = time.perf_counter()
            try:
                client = self._build_client(mid)
                msg = client.stream_chat(messages, tools, on_text_delta=_cb,
                                         timeout=timeout or self.timeout)
                if _empty_message(msg):
                    raise LLMError("empty response")
                elapsed = time.perf_counter() - started
                _mark_auto_success(mid, elapsed)
                self.used_model = mid
                self.attempts.append({"model": mid, "ok": True, "elapsed": round(elapsed, 2)})
                return msg
            except Exception as exc:  # noqa: BLE001
                _mark_auto_failure(mid)
                errors.append("%s: %s" % (mid, str(exc)[:120]))
                self.attempts.append({"model": mid, "ok": False, "error": str(exc)[:160]})
                if emitted[0]:
                    raise LLMError("free model stream interrupted: %s" % str(exc)[:200])
                continue
        raise LLMError("all OFM free models unavailable (%s)" % "; ".join(errors[-3:])[:240])


def ofm_model_label(mid: str) -> str:
    return _pretty_label(mid)


def ofm_provider(cfg: Optional[Dict[str, Any]] = None) -> Optional[Dict[str, Any]]:
    models = ofm_models(cfg)
    if not models:
        return None
    model_rows = [{
        "id": AUTO_MODEL_ID,
        "label": "Auto · best free model",
        "description": "Automatically tests free models and switches on failure",
    }]
    for m in models:
        if m.get("id") == AUTO_MODEL_ID:
            continue
        model_rows.append({
            "id": m["id"], "label": m["label"],
            "description": m.get("description") or "OFM free lane",
        })
    return {
        "id": OFM_PROVIDER_ID,
        "name": "OFM Free",
        "description": "Free upstream lanes (OpenCode / Kilo) via local OFM gateway. Automatically tests and switches free models; rate-limited and prompts may be logged — avoid sensitive content.",
        "custom": False,
        "free": True,
        "auto": True,
        "models": model_rows,
    }


def clear_ofm_cache() -> None:
    with _OFM_LOCK:
        _OFM_CACHE.clear()
        _AUTO_HEALTH.clear()
