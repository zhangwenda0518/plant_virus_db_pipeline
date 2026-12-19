# -*- coding: utf-8 -*-
"""Model catalog for the /agent/ workspace model switcher.

The server owns the allow-list of models (browsers can only choose an id from
this catalog).  By default the two DeepSeek chat-completions modes are exposed;
deployments can override the list with ``PVDB_AGENT_MODELS`` using
semicolon-separated ``id|Label|Description`` entries.
"""
from __future__ import annotations

import os
import re
from typing import Any, Dict, List, Optional, Tuple

MODEL_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{1,63}$")
MAX_MODELS = 8

DEFAULT_MODELS: List[Dict[str, Any]] = [
    {
        "id": "deepseek-flash",
        "label": "DeepSeek Flash",
        "description": "Fast tool-calling DeepSeek Flash model for everyday PVDB research.",
        "default": True,
    },
]


def _cfg_value(cfg: Optional[Dict[str, Any]], key: str, default: str = "") -> str:
    if cfg is not None and cfg.get(key) is not None:
        return str(cfg.get(key) or "").strip()
    return str(os.environ.get(key) or default).strip()


def _parse_overrides(raw: str) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    seen = set()
    for chunk in str(raw or "").split(";"):
        chunk = chunk.strip()
        if not chunk:
            continue
        parts = [p.strip() for p in chunk.split("|", 2)]
        mid = parts[0]
        if not MODEL_ID_RE.match(mid) or mid in seen:
            continue
        label = (parts[1] if len(parts) > 1 and parts[1] else mid)
        desc = parts[2] if len(parts) > 2 else ""
        seen.add(mid)
        out.append({
            "id": mid,
            "label": label[:80],
            "description": desc[:240],
            "default": not out,
        })
        if len(out) >= MAX_MODELS:
            break
    return out


def list_models(cfg: Optional[Dict[str, Any]] = None) -> List[Dict[str, Any]]:
    raw = _cfg_value(cfg, "PVDB_AGENT_MODELS")
    models = _parse_overrides(raw) if raw else [dict(m) for m in DEFAULT_MODELS]
    if not models:
        models = [dict(m) for m in DEFAULT_MODELS]
    configured = _cfg_value(cfg, "AI_MODEL", "deepseek-flash") or "deepseek-flash"
    ids = [m["id"] for m in models]
    if configured not in ids:
        if len(models) >= MAX_MODELS:
            models = models[:MAX_MODELS - 1]
        models.append({
            "id": configured,
            "label": configured,
            "description": "Server-configured default model.",
            "default": False,
        })
    # Ensure exactly one default: prefer AI_MODEL when it is listed, else the
    # first catalog entry marked default (or the first entry).
    default_id = configured if configured in {m["id"] for m in models} else None
    if not default_id:
        for m in models:
            if m.get("default"):
                default_id = m["id"]
                break
    if not default_id:
        default_id = models[0]["id"]
    for m in models:
        m["default"] = (m["id"] == default_id)
    return models


def default_model(cfg: Optional[Dict[str, Any]] = None) -> str:
    for m in list_models(cfg):
        if m.get("default"):
            return str(m["id"])
    return "deepseek-flash"


def resolve_model(cfg: Optional[Dict[str, Any]], requested: Any) -> Tuple[Optional[str], Optional[str]]:
    """Return ``(model_id, error_message)`` for a requested model id."""
    models = list_models(cfg)
    if requested is None or (isinstance(requested, str) and not requested.strip()):
        return default_model(cfg), None
    if not isinstance(requested, str):
        return None, "'model' must be a string"
    mid = requested.strip()
    if not MODEL_ID_RE.match(mid):
        return None, "'model' is not a valid model id"
    if mid not in {m["id"] for m in models}:
        return None, "unknown model: %s" % mid
    return mid, None


def model_label(cfg: Optional[Dict[str, Any]], model_id: str) -> str:
    for m in list_models(cfg):
        if m["id"] == model_id:
            return str(m.get("label") or model_id)
    return str(model_id or "")
