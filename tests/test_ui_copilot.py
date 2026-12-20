# -*- coding: utf-8 -*-
"""Security-shell tests for the optional page-agent UI copilot."""
from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from flask import Flask

ROOT = Path(__file__).resolve().parents[1]
PRIMER = ROOT / "src/tools/virus_primer"
DOCS = ROOT / "src/web/site"
if str(PRIMER) not in sys.path:
    sys.path.insert(0, str(PRIMER))

import ui_copilot  # noqa: E402


def _agent_output(action: dict, name: str = "AgentOutput", args_override=None) -> dict:
    arguments = args_override if args_override is not None else json.dumps({
        "evaluation_previous_goal": "ok", "memory": "", "next_goal": "next", "action": action})
    return {"choices": [{
        "index": 0,
        "message": {"role": "assistant", "content": None, "tool_calls": [{
            "id": "call_1", "type": "function",
            "function": {"name": name, "arguments": arguments}}]},
        "finish_reason": "tool_calls",
    }], "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15}}


def _tools():
    return [{"type": "function", "function": {
        "name": "AgentOutput", "description": "macro",
        "parameters": {"type": "object", "properties": {"action": {"type": "object"}}},
    }}]


def _client(tmp_path, forwarder=None, guest="a"):
    app = Flask(__name__)
    cfg = {
        "PVDB_AGENT_TASKS_DB": str(tmp_path / "tasks.db"),
        "PVDB_UI_COPILOT_DB": str(tmp_path / "confirm.db"),
        "PVDB_UI_COPILOT_LOG": str(tmp_path / "audit.jsonl"),
        "AI_MODEL": "deepseek-chat",
    }
    ui_copilot.register_ui_copilot_routes(app, config=cfg, llm_forwarder=forwarder)
    client = app.test_client()
    client.set_cookie("pvdb_guest", "g_" + guest * 32)
    return client


def test_health_and_config_contract(tmp_path):
    client = _client(tmp_path, forwarder=lambda p: (200, _agent_output({"wait": {"seconds": 1}})))
    r = client.get("/api/agent/ui-copilot/health")
    assert r.status_code == 200
    d = r.get_json()
    assert d["ok"] is True and d["enabled"] is True
    assert "execute_javascript" not in d["allowed_actions"]
    assert "click_element_by_index" in d["allowed_actions"]
    assert d["allowed_tools"] == ["AgentOutput"]


def test_proxy_fixes_model_whitelists_tools_and_actions(tmp_path):
    seen = []

    def forwarder(payload):
        seen.append(payload)
        return 200, _agent_output({"scroll": {"down": True, "pixels": 200}})

    client = _client(tmp_path, forwarder=forwarder)
    body = {
        "model": "attacker-model",
        "messages": [{"role": "system", "content": "sys"}, {"role": "user", "content": "scroll"}],
        "tools": _tools(),
        "tool_choice": {"type": "function", "function": {"name": "AgentOutput"}},
    }
    r = client.post("/api/agent/ui-copilot/chat/completions", json=body)
    assert r.status_code == 200, r.get_json()
    assert seen and seen[0]["model"] == "deepseek-chat"
    assert seen[0]["tool_choice"] == "required" and seen[0]["parallel_tool_calls"] is False
    assert [t["function"]["name"] for t in seen[0]["tools"]] == ["AgentOutput"]
    assert "api_key" not in json.dumps(seen[0]).lower()

    # Client-side tool definitions are server-whitelisted.
    bad = dict(body, tools=[{"type": "function", "function": {
        "name": "execute_javascript", "description": "x", "parameters": {"type": "object"}}}])
    r = client.post("/api/agent/ui-copilot/chat/completions", json=bad)
    assert r.status_code == 400 and r.get_json()["error"]["type"] == "invalid_request_error"

    # Model output action outside whitelist is blocked even if the model emits it.
    r = client.post("/api/agent/ui-copilot/chat/completions", json=body)
    client_bad = _client(tmp_path, forwarder=lambda p: (200, _agent_output(
        {"execute_javascript": {"script": "alert(1)"}})))
    r = client_bad.post("/api/agent/ui-copilot/chat/completions", json=body)
    assert r.status_code == 400 and r.get_json()["error"]["type"] == "pvdb_copilot_policy"

    # Disallowed tool name in upstream response is blocked too.
    client_bad_tool = _client(tmp_path, forwarder=lambda p: (200, _agent_output(
        {"scroll": {"down": True}}, name="shell_exec")))
    r = client_bad_tool.post("/api/agent/ui-copilot/chat/completions", json=body)
    assert r.status_code == 400 and r.get_json()["error"]["type"] == "pvdb_copilot_policy"

    # Oversized conversation context is rejected.
    huge = dict(body, messages=[{"role": "user", "content": "x" * 400001}])
    r = client.post("/api/agent/ui-copilot/chat/completions", json=huge)
    assert r.status_code == 400

    # Upstream error is surfaced without leaking internals.
    client_err = _client(tmp_path, forwarder=lambda p: (503, {"error": {"message": "busy"}}))
    r = client_err.post("/api/agent/ui-copilot/chat/completions", json=body)
    assert r.status_code == 503 and r.get_json()["error"]["message"] == "busy"


def test_proxy_unconfigured_returns_503(tmp_path):
    client = _client(tmp_path, forwarder=None)
    r = client.get("/api/agent/ui-copilot/health")
    assert r.status_code == 200 and r.get_json()["enabled"] is False
    r = client.post("/api/agent/ui-copilot/chat/completions", json={"messages": [], "tools": []})
    assert r.status_code == 503 and r.get_json()["error"]["type"] == "configuration_error"


def test_confirm_request_approve_redeem_one_time_and_owner_scoped(tmp_path):
    client = _client(tmp_path, guest="a", forwarder=lambda p: (200, _agent_output({"wait": {"seconds": 1}})))
    detail = {"action": "click", "element": {"tag": "button", "text": "Submit"}}
    r = client.post("/api/agent/ui-copilot/confirm/request", json={"action": "click", "detail": detail})
    assert r.status_code == 200
    cid = r.get_json()["confirm_id"]
    assert cid.startswith("uic_")

    # Another browser owner cannot approve/redeem this confirmation.
    other = _client(tmp_path, guest="b", forwarder=lambda p: (200, _agent_output({"wait": {"seconds": 1}})))
    r = other.post("/api/agent/ui-copilot/confirm/approve", json={"confirm_id": cid, "approve": True})
    assert r.status_code == 409

    # Unapproved confirmation cannot be redeemed.
    r = client.post("/api/agent/ui-copilot/confirm/redeem", json={"confirm_id": cid, "confirm_token": "nope"})
    assert r.status_code == 403

    r = client.post("/api/agent/ui-copilot/confirm/approve", json={"confirm_id": cid, "approve": True})
    assert r.status_code == 200
    appr = r.get_json()
    assert appr["approved"] is True and appr["confirm_token"]
    token = appr["confirm_token"]

    # Wrong token rejected; right token redeemable exactly once.
    r = client.post("/api/agent/ui-copilot/confirm/redeem", json={"confirm_id": cid, "confirm_token": "wrong"})
    assert r.status_code == 403
    r = client.post("/api/agent/ui-copilot/confirm/redeem", json={"confirm_id": cid, "confirm_token": token})
    assert r.status_code == 200
    red = r.get_json()
    assert red["ok"] is True and red["action"] == "click" and red["detail"]["element"]["text"] == "Submit"
    r = client.post("/api/agent/ui-copilot/confirm/redeem", json={"confirm_id": cid, "confirm_token": token})
    assert r.status_code == 403

    # Reject path never yields a token.
    r = client.post("/api/agent/ui-copilot/confirm/request", json={"action": "click", "detail": detail})
    cid2 = r.get_json()["confirm_id"]
    r = client.post("/api/agent/ui-copilot/confirm/approve", json={"confirm_id": cid2, "approve": False})
    assert r.status_code == 200 and r.get_json()["approved"] is False
    assert "confirm_token" not in r.get_json()


def test_default_forwarder_blocks_redirects(monkeypatch):
    seen = []

    class RedirectResp:
        status_code = 302
        headers = {}
        text = ""

        def json(self):
            return {}

        def close(self):
            pass

    class FakeSession:
        def post(self, url, **kwargs):
            seen.append(kwargs)
            return RedirectResp()

    monkeypatch.setattr(ui_copilot.requests, "Session", lambda: FakeSession())
    forward = ui_copilot._default_forwarder(
        "key", "https://api.deepseek.com/v1/chat/completions", "model", 100)
    status, body = forward({"messages": []})
    assert status == 502
    assert "redirect" in body["error"]["message"].lower()
    assert seen and seen[0]["allow_redirects"] is False


def test_agent_chat_registers_ui_copilot_routes(tmp_path):
    import agent_chat
    app = Flask(__name__)
    cfg = {
        "PVDB_AGENT_TASKS_DB": str(tmp_path / "tasks.db"),
        "PVDB_UI_COPILOT_DB": str(tmp_path / "confirm.db"),
        "PVDB_UI_COPILOT_LOG": str(tmp_path / "audit.jsonl"),
    }
    agent_chat.register_agent_chat_routes(
        app, llm_factory=lambda key, c: (lambda messages, tools: {"role": "assistant", "content": "ok"}),
        config=cfg)
    client = app.test_client()
    r = client.get("/api/agent/ui-copilot/health")
    assert r.status_code == 200 and r.get_json()["service"] == "pvdb-ui-copilot"


def test_page_copilot_assets_and_opt_in_pages():
    script = DOCS / "lib" / "page-copilot.js"
    assert script.is_file()
    text = script.read_text(encoding="utf-8")
    for token in (
        "/api/agent/ui-copilot", "pvdb-ui-copilot", "pvdb-proxy",
        "confirm/request", "confirm/approve", "confirm/redeem",
        "ALLOWED_ACTIONS", "execute_javascript", "data-page-agent-ignore",
        "VENDOR_SRC", "page-agent.js?autoInit=false",
    ):
        assert token in text, token
    assert 'pvdb-copilot-launcher' not in text
    for rel in ("analyze/index.html", "local-workbench.html", "help/index.html"):
        html = (DOCS / rel).read_text(encoding="utf-8")
        assert '/lib/page-copilot.js' in html, rel
    assistant = (DOCS / "lib" / "ai-assistant.js").read_text(encoding="utf-8")
    assert 'data-pvai="ui-copilot"' in assistant and "openUiCopilotFromAssistant" in assistant
    # Basic general questions must not be routed into KB document search.
    assert "general knowledge questions always go to the LLM Site Assistant" in assistant
    assert "hasDomain" in assistant and "explicitSearchRe" in assistant

    vendor = DOCS / "lib" / "vendor" / "page-agent" / "page-agent.js"
    assert vendor.is_file() and vendor.stat().st_size > 200000
    sha = hashlib.sha256(vendor.read_bytes()).hexdigest()
    notice = (DOCS / "lib" / "vendor" / "page-agent" / "NOTICE.md").read_text(encoding="utf-8")
    assert sha in notice and "1.12.4" in notice and "MIT" in notice
    assert (DOCS / "lib" / "vendor" / "page-agent" / "LICENSE").is_file()

    node = shutil.which("node")
    if node:
        proc = subprocess.run([node, "--check", str(script)], capture_output=True, text=True)
        assert proc.returncode == 0, proc.stderr
        proc2 = subprocess.run([node, "--check", str(vendor)], capture_output=True, text=True)
        assert proc2.returncode == 0, proc2.stderr
