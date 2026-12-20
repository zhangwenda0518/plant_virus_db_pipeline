# -*- coding: utf-8 -*-
"""Optional page-agent UI copilot security shell.

This module provides the server side of the opt-in in-page UI copilot:

* ``POST /api/agent/ui-copilot/chat/completions`` — OpenAI-compatible proxy
  that injects the server-side DeepSeek API key (the browser never sees it),
  fixes the model, enforces a DOM-action whitelist on tool definitions and
  responses, and applies a per-owner rate limit;
* ``POST /api/agent/ui-copilot/confirm/request|approve|redeem`` — short-lived
  server confirmation records with one-time tokens.  Destructive page clicks
  are gated by ``src/web/site/lib/page-copilot.js`` and cannot be approved silently;
* ``GET /api/agent/ui-copilot/health`` — capability descriptor (no secrets).

The copilot performs only page UI actions.  PVDB data and research tasks stay
with the main server-side Agent (``/api/agent/chat`` + 37-tool registry).
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
import sqlite3
import sys
import threading
import time
import uuid
from collections import defaultdict, deque
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple
from urllib.parse import urlparse

import requests
from flask import jsonify, request

_MODULE_DIR = Path(__file__).resolve().parent
_TOOLS_DIR = _MODULE_DIR.parent.parent.parent / "src/web/tools"
if _TOOLS_DIR.is_dir() and str(_TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(_TOOLS_DIR))
try:
    import pvdb_sso as _pvdb_sso  # type: ignore
except Exception:  # pragma: no cover
    _pvdb_sso = None

ALLOWED_ACTIONS = {
    "click_element_by_index",
    "input_text",
    "select_dropdown_option",
    "scroll",
    "scroll_horizontally",
    "wait",
    "ask_user",
    "done",
}
# PageAgent packs all browser tools into one macro tool named AgentOutput.
ALLOWED_TOOL_NAMES = {"AgentOutput"}
MAX_MESSAGES = 80
MAX_TOTAL_CHARS = 400000
MAX_TOOLS = 4
MAX_CONFIRM_DETAIL = 4000
CONFIRM_TTL_SECONDS = 180
RATE_LIMIT_REQUESTS = 120
RATE_LIMIT_WINDOW = 300.0
DEFAULT_AI_URL = "https://api.deepseek.com/v1/chat/completions"
ALLOWED_LLM_HOST = "api.deepseek.com"

_RATE_LOCK = threading.Lock()
_RATE_BUCKETS: Dict[str, deque] = defaultdict(deque)


class CopilotPolicyError(ValueError):
    pass


def _now() -> float:
    return time.time()


def _sha256(value: str) -> str:
    return hashlib.sha256(str(value or "").encode("utf-8", "replace")).hexdigest()


def _owner_key(owner: str) -> str:
    return _sha256(owner or "web_anonymous")[:32]


def _load_env_config() -> Dict[str, str]:
    cfg: Dict[str, str] = {}
    for p in (Path("/opt/plant_virus_db/.env"), _MODULE_DIR / ".env"):
        try:
            if not p.exists():
                continue
            with open(p, encoding="utf-8") as fh:
                for line in fh:
                    line = line.strip()
                    if line and not line.startswith("#") and "=" in line:
                        k, v = line.split("=", 1)
                        cfg[k.strip()] = v.strip().strip('"').strip("'")
        except OSError:
            continue
    return cfg


def _validate_llm_url(url: str) -> str:
    parsed = urlparse(str(url or ""))
    if parsed.scheme != "https" or (parsed.hostname or "").lower() != ALLOWED_LLM_HOST:
        raise CopilotPolicyError("UI copilot LLM endpoint must be https://%s" % ALLOWED_LLM_HOST)
    if parsed.port not in (None, 443):
        raise CopilotPolicyError("UI copilot LLM endpoint port must be 443")
    return str(url)


def _openai_error(message: str, status: int, code: str = "pvdb_copilot_policy"):
    return jsonify({"error": {"message": str(message)[:300], "type": code}}), status


def _extract_action(parsed: Any) -> Optional[str]:
    if not isinstance(parsed, dict):
        return None
    action = parsed.get("action")
    if isinstance(action, dict):
        keys = list(action.keys())
        if len(keys) == 1:
            return str(keys[0])
        if len(keys) > 1:
            raise CopilotPolicyError("exactly one action is allowed per step")
        return None
    return None


def validate_llm_response(data: Any) -> None:
    """Enforce the DOM action whitelist on model output."""
    if not isinstance(data, dict):
        raise CopilotPolicyError("invalid upstream response")
    for choice in data.get("choices") or []:
        if not isinstance(choice, dict):
            continue
        msg = choice.get("message") or {}
        if not isinstance(msg, dict):
            continue
        for call in msg.get("tool_calls") or []:
            if not isinstance(call, dict):
                continue
            fn = call.get("function") or {}
            name = str(fn.get("name") or "")
            if name not in ALLOWED_TOOL_NAMES:
                raise CopilotPolicyError("tool %r is not allowed for the UI copilot" % name)
            raw_args = fn.get("arguments")
            if isinstance(raw_args, str):
                try:
                    parsed = json.loads(raw_args)
                except ValueError:
                    parsed = None  # page-agent autoFixer may recover malformed JSON
            else:
                parsed = raw_args
            action = _extract_action(parsed)
            if action is not None and action not in ALLOWED_ACTIONS:
                raise CopilotPolicyError("action %r is not allowed for the UI copilot" % action)
        content = msg.get("content")
        if isinstance(content, str) and content.strip().startswith("{"):
            try:
                parsed_content = json.loads(content)
            except ValueError:
                parsed_content = None
            action = _extract_action(parsed_content)
            if action is not None and action not in ALLOWED_ACTIONS:
                raise CopilotPolicyError("action %r is not allowed for the UI copilot" % action)


def _sanitize_messages(raw: Any) -> List[Dict[str, Any]]:
    if not isinstance(raw, list) or not raw:
        raise CopilotPolicyError("messages must be a non-empty list")
    if len(raw) > MAX_MESSAGES:
        raise CopilotPolicyError("too many messages (max %d)" % MAX_MESSAGES)
    out: List[Dict[str, Any]] = []
    total = 0
    for item in raw:
        if not isinstance(item, dict):
            raise CopilotPolicyError("each message must be an object")
        role = item.get("role")
        if role not in ("system", "user", "assistant", "tool"):
            raise CopilotPolicyError("unsupported message role")
        content = item.get("content")
        if content is not None and not isinstance(content, str):
            content = json.dumps(content, ensure_ascii=False)
        if isinstance(content, str):
            total += len(content)
        if total > MAX_TOTAL_CHARS:
            raise CopilotPolicyError("conversation context too large (max %d chars)" % MAX_TOTAL_CHARS)
        clean: Dict[str, Any] = {"role": role}
        if content is not None:
            clean["content"] = content
        if item.get("tool_call_id"):
            clean["tool_call_id"] = str(item["tool_call_id"])[:128]
        if item.get("name"):
            clean["name"] = str(item["name"])[:128]
        if isinstance(item.get("tool_calls"), list):
            clean["tool_calls"] = item["tool_calls"]
        out.append(clean)
    return out


def _sanitize_tools(raw: Any) -> List[Dict[str, Any]]:
    if not isinstance(raw, list) or not raw:
        raise CopilotPolicyError("tools must be a non-empty list")
    if len(raw) > MAX_TOOLS:
        raise CopilotPolicyError("too many tools")
    out = []
    for tool in raw:
        if not isinstance(tool, dict):
            raise CopilotPolicyError("invalid tool definition")
        fn = tool.get("function") or {}
        name = str(fn.get("name") or "")
        if name not in ALLOWED_TOOL_NAMES:
            raise CopilotPolicyError("tool %r is not allowed for the UI copilot" % name)
        params = fn.get("parameters")
        if not isinstance(params, dict):
            raise CopilotPolicyError("tool parameters must be an object schema")
        out.append({
            "type": "function",
            "function": {
                "name": "AgentOutput",
                "description": str(fn.get("description") or "")[:2000],
                "parameters": params,
            },
        })
    return out


def _check_rate_limit(owner: str) -> Optional[int]:
    now = _now()
    key = _owner_key(owner)
    with _RATE_LOCK:
        q = _RATE_BUCKETS[key]
        while q and now - q[0] > RATE_LIMIT_WINDOW:
            q.popleft()
        if len(q) >= RATE_LIMIT_REQUESTS:
            retry = max(1, int(RATE_LIMIT_WINDOW - (now - q[0])))
            return retry
        q.append(now)
    return None


def _default_forwarder(api_key: str, url: str, model: str, max_tokens: int,
                       timeout: float = 90.0) -> Callable[[Dict[str, Any]], Tuple[int, Any]]:
    session = requests.Session()

    def _forward(payload: Dict[str, Any]) -> Tuple[int, Any]:
        body = dict(payload)
        body["model"] = model
        body["max_tokens"] = min(int(body.get("max_tokens") or max_tokens), max_tokens)
        body["stream"] = False
        headers = {"Authorization": "Bearer " + api_key, "Content-Type": "application/json"}
        last_status = 502
        last_body: Any = {"error": {"message": "upstream LLM unavailable"}}
        for attempt in range(2):
            try:
                resp = session.post(url, headers=headers, json=body, timeout=timeout,
                                    allow_redirects=False)
            except requests.RequestException as exc:
                last_status = 502
                last_body = {"error": {"message": "upstream LLM request failed: %s" % type(exc).__name__}}
                if attempt == 0:
                    time.sleep(0.4)
                    continue
                return last_status, last_body
            if 300 <= resp.status_code < 400:
                try:
                    resp.close()
                except Exception:
                    pass
                return 502, {"error": {"message": "upstream LLM redirected; redirects are not followed"}}
            try:
                parsed = resp.json()
            except ValueError:
                parsed = {"error": {"message": "upstream LLM returned non-JSON"}}
            # Some OpenAI-compatible providers reject named/required tool_choice;
            # the only tool is AgentOutput, so retry with auto once if needed.
            if resp.status_code == 400 and attempt == 0 and isinstance(parsed, dict):
                msg = str((parsed.get("error") or {}).get("message") or "").lower()
                if "tool_choice" in msg or "tool choice" in msg:
                    body["tool_choice"] = "auto"
                    continue
            return resp.status_code, parsed
        return last_status, last_body

    return _forward


class ConfirmationStore:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as conn:
            conn.execute(
                "CREATE TABLE IF NOT EXISTS ui_copilot_confirmations ("
                "confirm_id TEXT PRIMARY KEY, owner_key TEXT NOT NULL, action TEXT NOT NULL, "
                "detail TEXT NOT NULL, status TEXT NOT NULL, created_at REAL NOT NULL, "
                "expires_at REAL NOT NULL, decided_at REAL, token_hash TEXT, used_at REAL)"
            )
        self._lock = threading.Lock()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.path), timeout=10.0)
        conn.execute("PRAGMA busy_timeout=10000")
        try:
            conn.execute("PRAGMA journal_mode=WAL")
        except sqlite3.DatabaseError:
            pass
        return conn

    def request(self, owner: str, action: str, detail: Dict[str, Any]) -> Dict[str, Any]:
        if action != "click":
            raise CopilotPolicyError("unsupported confirmation action")
        detail_text = json.dumps(detail or {}, ensure_ascii=False, separators=(",", ":"))
        if len(detail_text) > MAX_CONFIRM_DETAIL:
            raise CopilotPolicyError("confirmation detail too large")
        confirm_id = "uic_" + uuid.uuid4().hex
        now = _now()
        expires = now + CONFIRM_TTL_SECONDS
        with self._lock, self._connect() as conn:
            conn.execute("DELETE FROM ui_copilot_confirmations WHERE expires_at < ?", (now - 3600,))
            conn.execute(
                "INSERT INTO ui_copilot_confirmations(confirm_id,owner_key,action,detail,status,created_at,expires_at) "
                "VALUES(?,?,?,?,?,?,?)",
                (confirm_id, _owner_key(owner), action, detail_text, "pending", now, expires))
        return {"confirm_id": confirm_id, "expires_at": expires, "ttl_seconds": CONFIRM_TTL_SECONDS}

    def approve(self, owner: str, confirm_id: str, approve: bool) -> Dict[str, Any]:
        now = _now()
        key = _owner_key(owner)
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT status, expires_at FROM ui_copilot_confirmations WHERE confirm_id=? AND owner_key=?",
                (confirm_id, key)).fetchone()
            if not row:
                raise CopilotPolicyError("confirmation not found")
            status, expires = row
            if status != "pending":
                raise CopilotPolicyError("confirmation is not pending")
            if float(expires or 0) < now:
                raise CopilotPolicyError("confirmation expired")
            if not approve:
                conn.execute(
                    "UPDATE ui_copilot_confirmations SET status='rejected', decided_at=? WHERE confirm_id=?",
                    (now, confirm_id))
                return {"approved": False, "confirm_id": confirm_id}
            token = secrets.token_urlsafe(32)
            conn.execute(
                "UPDATE ui_copilot_confirmations SET status='approved', decided_at=?, token_hash=? "
                "WHERE confirm_id=?", (now, _sha256(token), confirm_id))
        return {"approved": True, "confirm_id": confirm_id, "confirm_token": token,
                "expires_at": float(expires)}

    def redeem(self, owner: str, confirm_id: str, token: str) -> Dict[str, Any]:
        now = _now()
        key = _owner_key(owner)
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT action, detail, status, expires_at, token_hash, used_at "
                "FROM ui_copilot_confirmations WHERE confirm_id=? AND owner_key=?",
                (confirm_id, key)).fetchone()
            if not row:
                raise CopilotPolicyError("confirmation not found")
            action, detail, status, expires, token_hash, used_at = row
            if status != "approved" or not token_hash or used_at is not None:
                raise CopilotPolicyError("confirmation token is not usable")
            if float(expires or 0) < now:
                raise CopilotPolicyError("confirmation expired")
            if not hmac.compare_digest(str(token_hash), _sha256(token)):
                raise CopilotPolicyError("invalid confirmation token")
            conn.execute(
                "UPDATE ui_copilot_confirmations SET used_at=? WHERE confirm_id=?", (now, confirm_id))
        return {"action": action, "detail": json.loads(detail or "{}"), "confirm_id": confirm_id}


def register_ui_copilot_routes(
    app,
    *,
    config: Optional[Dict[str, str]] = None,
    llm_forwarder: Optional[Callable[[Dict[str, Any]], Tuple[int, Any]]] = None,
) -> None:
    cfg = dict(config) if config is not None else _load_env_config()

    def _env(key: str, default: str = "") -> str:
        return (os.environ.get(key) or cfg.get(key) or default or "").strip()

    state_dir = Path("/var/lib/pvdb-agent") if Path("/var/lib/pvdb-agent").is_dir() else (
        _MODULE_DIR.parent.parent.parent / "src/web/api_gateway" / "agent_runtime")
    tasks_db = _env("PVDB_AGENT_TASKS_DB", str(state_dir / "agent_chat_tasks.db"))
    confirm_db = Path(_env("PVDB_UI_COPILOT_DB", str(Path(tasks_db).parent / "ui_copilot_confirm.db")))
    audit_log = Path(_env("PVDB_UI_COPILOT_LOG", str(Path(tasks_db).parent / "ui_copilot_audit.jsonl")))
    ai_url = _env("AI_API_URL", DEFAULT_AI_URL)
    ai_model = _env("AI_MODEL", "deepseek-chat") or "deepseek-chat"
    try:
        max_tokens = max(256, min(4096, int(_env("PVDB_UI_COPILOT_MAX_TOKENS", "2048"))))
    except (TypeError, ValueError):
        max_tokens = 2048
    forwarder = llm_forwarder
    if forwarder is None:
        api_key = _env("AI_API_KEY") or _env("DEEPSEEK_API_KEY")
        if api_key:
            try:
                safe_url = _validate_llm_url(ai_url)
                forwarder = _default_forwarder(api_key, safe_url, ai_model, max_tokens)
            except CopilotPolicyError:
                app.logger.warning("ui copilot disabled: invalid AI_API_URL")
                forwarder = None
    store = ConfirmationStore(confirm_db)
    audit_lock = threading.Lock()

    def _audit(event: str, owner: str, **fields: Any) -> None:
        try:
            entry = {"ts": _now(), "event": event, "owner_sha256": _owner_key(owner)}
            entry.update(fields)
            line = json.dumps(entry, ensure_ascii=False, separators=(",", ":"))
            audit_log.parent.mkdir(parents=True, exist_ok=True)
            with audit_lock:
                with open(audit_log, "a", encoding="utf-8", newline="\n") as fh:
                    fh.write(line + "\n")
        except Exception:
            pass

    def _turn_owner():
        if _pvdb_sso is not None:
            try:
                owner, _user, new_guest = _pvdb_sso.owner_and_user(request)
                return owner, new_guest
            except Exception:
                pass
        return "web_anonymous", None

    def _attach_guest(resp, new_guest):
        if new_guest and _pvdb_sso is not None:
            try:
                _pvdb_sso.set_guest_cookie(resp, new_guest)
            except Exception:
                pass
        return resp

    def health_endpoint():
        return jsonify({
            "ok": True,
            "service": "pvdb-ui-copilot",
            "enabled": forwarder is not None,
            "model": ai_model,
            "allowed_actions": sorted(ALLOWED_ACTIONS),
            "allowed_tools": sorted(ALLOWED_TOOL_NAMES),
            "max_steps_recommended": 10,
            "confirm_ttl_seconds": CONFIRM_TTL_SECONDS,
        })

    def chat_completions_endpoint():
        owner, new_guest = _turn_owner()
        if forwarder is None:
            resp, status = _openai_error(
                "UI copilot is not configured on the server", 503, "configuration_error")
            return _attach_guest(resp, new_guest), status
        retry_after = _check_rate_limit(owner)
        if retry_after is not None:
            resp, status = _openai_error("rate limit exceeded", 429, "rate_limit_exceeded")
            resp.headers["Retry-After"] = str(retry_after)
            return _attach_guest(resp, new_guest), status
        body = request.get_json(silent=True)
        if not isinstance(body, dict):
            return _openai_error("JSON body is required", 400, "invalid_request_error")
        if str(body.get("stream") or "").lower() in ("true", "1"):
            return _openai_error("streaming is not supported by the UI copilot proxy",
                                 400, "invalid_request_error")
        try:
            messages = _sanitize_messages(body.get("messages"))
            tools = _sanitize_tools(body.get("tools"))
            tool_choice = body.get("tool_choice", "required")
            if isinstance(tool_choice, dict):
                fn = tool_choice.get("function") or {}
                if str(fn.get("name") or "") not in ALLOWED_TOOL_NAMES:
                    raise CopilotPolicyError("tool_choice names a disallowed tool")
            elif str(tool_choice) not in ("required", "auto"):
                raise CopilotPolicyError("tool_choice must be required or auto")
            payload: Dict[str, Any] = {
                "model": ai_model,
                "messages": messages,
                "tools": tools,
                "tool_choice": "required",
                "parallel_tool_calls": False,
                "max_tokens": max_tokens,
                "stream": False,
            }
        except CopilotPolicyError as exc:
            return _openai_error(str(exc), 400, "invalid_request_error")
        started = time.perf_counter()
        try:
            status, data = forwarder(payload)
        except Exception:
            app.logger.warning("ui copilot forward failed")
            return _openai_error("upstream LLM unavailable", 502, "upstream_error")
        duration_ms = round((time.perf_counter() - started) * 1000.0, 1)
        if status >= 400:
            _audit("llm_error", owner, status=status, duration_ms=duration_ms)
            if isinstance(data, dict) and isinstance(data.get("error"), dict):
                resp = jsonify(data)
                resp.status_code = status
                return _attach_guest(resp, new_guest)
            return _openai_error("upstream LLM error", status, "upstream_error")
        try:
            validate_llm_response(data)
        except CopilotPolicyError as exc:
            _audit("policy_block", owner, reason=str(exc)[:120], duration_ms=duration_ms)
            return _openai_error(str(exc), 400, "pvdb_copilot_policy")
        action_name = None
        try:
            tc = ((data.get("choices") or [{}])[0].get("message") or {}).get("tool_calls") or []
            if tc:
                parsed = json.loads((tc[0].get("function") or {}).get("arguments") or "{}")
                action = parsed.get("action") if isinstance(parsed, dict) else None
                if isinstance(action, dict) and action:
                    action_name = next(iter(action.keys()))
        except Exception:
            pass
        _audit("llm_call", owner, action=action_name, messages=len(messages),
               chars=sum(len(m.get("content") or "") for m in messages),
               duration_ms=duration_ms, status=200)
        resp = jsonify(data)
        return _attach_guest(resp, new_guest)

    def confirm_request_endpoint():
        owner, new_guest = _turn_owner()
        body = request.get_json(silent=True)
        if not isinstance(body, dict):
            return _json_error_for_confirm("JSON body is required", 400), 400
        try:
            detail = body.get("detail") if isinstance(body.get("detail"), dict) else {}
            info = store.request(owner, str(body.get("action") or "click"), detail)
        except CopilotPolicyError as exc:
            resp, status = _json_error_for_confirm(str(exc), 400)
            return _attach_guest(resp, new_guest), status
        _audit("confirm_request", owner, confirm_id=info["confirm_id"],
               detail_keys=sorted(str(k) for k in detail.keys())[:12])
        resp = jsonify({"ok": True, **info})
        return _attach_guest(resp, new_guest)

    def confirm_approve_endpoint():
        owner, new_guest = _turn_owner()
        body = request.get_json(silent=True)
        if not isinstance(body, dict) or not body.get("confirm_id"):
            resp, status = _json_error_for_confirm("confirm_id is required", 400)
            return _attach_guest(resp, new_guest), status
        approve = body.get("approve")
        if not isinstance(approve, bool):
            resp, status = _json_error_for_confirm("approve must be true or false", 400)
            return _attach_guest(resp, new_guest), status
        try:
            info = store.approve(owner, str(body["confirm_id"]), approve)
        except CopilotPolicyError as exc:
            resp, status = _json_error_for_confirm(str(exc), 409)
            return _attach_guest(resp, new_guest), status
        _audit("confirm_approve", owner, confirm_id=body["confirm_id"], approved=approve)
        resp = jsonify({"ok": True, **info})
        return _attach_guest(resp, new_guest)

    def confirm_redeem_endpoint():
        owner, new_guest = _turn_owner()
        body = request.get_json(silent=True)
        if not isinstance(body, dict) or not body.get("confirm_id") or not body.get("confirm_token"):
            resp, status = _json_error_for_confirm("confirm_id and confirm_token are required", 400)
            return _attach_guest(resp, new_guest), status
        try:
            info = store.redeem(owner, str(body["confirm_id"]), str(body["confirm_token"]))
        except CopilotPolicyError as exc:
            resp, status = _json_error_for_confirm(str(exc), 403)
            return _attach_guest(resp, new_guest), status
        _audit("confirm_redeem", owner, confirm_id=body["confirm_id"])
        resp = jsonify({"ok": True, **info})
        return _attach_guest(resp, new_guest)

    def _json_error_for_confirm(message: str, status: int):
        return jsonify({"ok": False, "error": message}), status

    app.add_url_rule("/api/agent/ui-copilot/health", "pvdb_ui_copilot_health",
                     health_endpoint, methods=["GET"])
    app.add_url_rule("/api/agent/ui-copilot/chat/completions", "pvdb_ui_copilot_chat",
                     chat_completions_endpoint, methods=["POST"])
    app.add_url_rule("/api/agent/ui-copilot/confirm/request", "pvdb_ui_copilot_confirm_request",
                     confirm_request_endpoint, methods=["POST"])
    app.add_url_rule("/api/agent/ui-copilot/confirm/approve", "pvdb_ui_copilot_confirm_approve",
                     confirm_approve_endpoint, methods=["POST"])
    app.add_url_rule("/api/agent/ui-copilot/confirm/redeem", "pvdb_ui_copilot_confirm_redeem",
                     confirm_redeem_endpoint, methods=["POST"])
