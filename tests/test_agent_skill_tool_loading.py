# -*- coding: utf-8 -*-
"""Tool-based (on-demand) skill loading.

The system prompt carries only a compact skill catalog; the agent calls the
server-registered read-only ``load_skill`` tool to pull the full guidance of
the skill it decides it needs. Covers whitelist interplay, dedupe with
pre-routed skills, load limits, owner scoping, the config switch and the
streaming endpoint.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for extra in (ROOT / "src/web/api_gateway", ROOT / "src/tools/virus_primer"):
    if str(extra) not in sys.path:
        sys.path.insert(0, str(extra))

from agent_runtime.registry import Tool, ToolRegistry  # noqa: E402
from agent_runtime.skills import (  # noqa: E402
    MAX_SKILL_TOOL_LOADS,
    ROUTER_PROMPT_MARKER,
    SKILL_TOOL_NAME,
    build_skill_catalog_lines,
    build_skill_catalog_prompt,
    load_builtin_skills,
)

GUEST = "g_" + "e" * 32
NEUTRAL = "帮我处理这批数字"


def _small_registry():
    reg = ToolRegistry()
    reg.register(Tool(
        name="ping", title="Ping", description="echo a value",
        input_schema={"type": "object", "properties": {"x": {"type": "string"}}},
        handler=lambda args, ctx: {"pong": args.get("x", "")},
        read_only=True,
    ))
    return reg


def _call(name, args, call_id="c1"):
    return {"id": call_id, "type": "function",
            "function": {"name": name, "arguments": json.dumps(args, ensure_ascii=False)}}


def _app(tmp_path, monkeypatch, script, router_reply='{"skills": []}', cfg_extra=None):
    from flask import Flask
    import agent_chat

    monkeypatch.setattr(agent_chat, "build_registry", lambda *a, **kw: _small_registry())
    monkeypatch.delenv("PVDB_AGENT_SKILL_ROUTER", raising=False)
    monkeypatch.delenv("PVDB_AGENT_SKILL_TOOL", raising=False)
    cfg = {
        "PVDB_AGENT_TASKS_DB": str(tmp_path / "tasks.db"),
        "PVDB_AGENT_CHAT_LOG": str(tmp_path / "audit.jsonl"),
        "PVDB_AGENT_SKILLS_DB": str(tmp_path / "custom.db"),
        "PVDB_SKILLS_DIR": str(ROOT / "skills"),
        "PVDB_AGENT_WORKSPACE_DB": str(tmp_path / "ws.db"),
    }
    cfg.update(cfg_extra or {})
    calls = {"router": 0, "main": 0, "tools": [], "systems": [], "messages": [],
             "script": list(script)}

    def llm_factory(user_key, cfg_):
        def llm(messages, tools):
            first = messages[0].get("content", "") if messages else ""
            if tools == []:
                if ROUTER_PROMPT_MARKER in first:
                    calls["router"] += 1
                    if isinstance(router_reply, Exception):
                        raise router_reply
                    return {"role": "assistant", "content": router_reply}
                return {"role": "assistant", "content": "summary of earlier turns"}
            calls["main"] += 1
            calls["tools"].append([t["function"]["name"] for t in tools])
            calls["messages"].append([dict(m) for m in messages])
            calls["systems"].append(first)
            if calls["script"]:
                step = calls["script"].pop(0)
                return step(messages, tools) if callable(step) else step
            return {"role": "assistant", "content": "Final answer."}
        return llm

    app = Flask(__name__)
    agent_chat.register_agent_chat_routes(app, llm_factory=llm_factory, config=cfg)
    app.config["TESTING"] = True
    app._calls = calls
    client = app.test_client()
    client.set_cookie("pvdb_guest", GUEST)
    return client, calls, app


def test_catalog_is_compact_and_skips_excluded_skills():
    available = load_builtin_skills(ROOT / "skills")
    lines = build_skill_catalog_lines(available)
    assert len(lines) == len(available)
    assert any(line.startswith("  - biopython [builtin]: ") for line in lines)
    assert all(len(line) < 260 for line in lines)

    prompt = build_skill_catalog_prompt(available, exclude=["biopython"])
    assert SKILL_TOOL_NAME in prompt and "SKILL CATALOG" in prompt
    assert "  - biopython [builtin]" not in prompt
    assert "  - plant-virus-db [builtin]" in prompt
    # Only one-line descriptions, never the full skill body.
    assert "no Python or Bash executor" not in prompt
    assert len(prompt) < 6000

    everything = [str(s["name"]) for s in available]
    assert build_skill_catalog_prompt(available, exclude=everything) == ""
    assert build_skill_catalog_prompt([]) == ""


def test_agent_loads_skill_on_demand_even_inside_client_whitelist(tmp_path, monkeypatch):
    script = [
        {"role": "assistant", "content": "", "tool_calls": [_call(SKILL_TOOL_NAME, {"name": "biopython"})]},
        {"role": "assistant", "content": "Done."},
    ]
    client, calls, _ = _app(tmp_path, monkeypatch, script)
    r = client.post("/api/agent/chat", json={"message": NEUTRAL, "allowed_tools": ["ping"]})
    assert r.status_code == 200, r.get_json()
    d = r.get_json()

    # Pure keyword routing finds nothing for this message; the model rescues itself via the tool.
    assert d["skill_routing"]["mode"] == "semantic"
    assert d["skill_routing"]["semantic_matches"] == [] and d["skill_routing"]["keyword_matches"] == []
    assert d["skill_routing"]["tool_loaded"] == ["biopython"]
    assert d["skills_used"] == ["biopython"]
    # The client whitelist is echoed unchanged but the server keeps its own loader callable.
    assert d["allowed_tools"] == ["ping"]
    assert calls["tools"] == [["ping", SKILL_TOOL_NAME], ["ping", SKILL_TOOL_NAME]]
    assert calls["main"] == 2

    system = calls["systems"][0]
    assert "SKILL CATALOG" in system and "  - biopython [builtin]" in system
    assert '<skill name="biopython"' not in system  # not injected up front, only catalogued

    tool_msgs = [m for m in calls["messages"][1] if m.get("role") == "tool"]
    assert len(tool_msgs) == 1 and tool_msgs[0]["tool_call_id"] == "c1"
    result = tool_msgs[0]["content"]
    assert '"skill":"biopython"' in result and '"trust":"guidance_only"' in result
    assert "no Python or Bash executor" in result  # full guidance travels through the tool result
    assert d["steps"][0]["tool"] == SKILL_TOOL_NAME and d["steps"][0]["is_error"] is False
    assert d["skill_routing"]["skills"] == []


def test_prerouted_skill_is_not_catalogued_and_repeat_calls_are_deduped(tmp_path, monkeypatch):
    script = [
        {"role": "assistant", "content": "", "tool_calls": [
            _call(SKILL_TOOL_NAME, {"name": "plant-virus-db"}, "c1"),
            _call(SKILL_TOOL_NAME, {"name": "plant-virus-db"}, "c2"),
        ]},
        {"role": "assistant", "content": "Done."},
    ]
    client, calls, _ = _app(tmp_path, monkeypatch, script, router_reply='{"skills": ["plant-virus-db"]}')
    r = client.post("/api/agent/chat", json={"message": NEUTRAL, "allowed_tools": ["ping"]})
    d = r.get_json()
    assert r.status_code == 200
    system = calls["systems"][0]
    assert '<skill name="plant-virus-db" source="builtin">' in system
    assert "  - plant-virus-db [builtin]" not in system
    assert "  - biopython [builtin]" in system

    results = [m["content"] for m in calls["messages"][1] if m.get("role") == "tool"]
    assert len(results) == 2
    assert "already_loaded" in results[0] and '"skill":"plant-virus-db"' in results[0]
    assert "already_loaded" in results[1]
    assert d["skills_used"] == ["plant-virus-db"]  # no duplicate
    assert d["skill_routing"]["tool_loaded"] == []
    assert all(step["is_error"] is False for step in d["steps"])


def test_unknown_skill_and_per_turn_load_limit(tmp_path, monkeypatch):
    names = ["plant-virus-db", "plant-virus-evidence", "plant-virus-workflow"]
    calls_in_msg = [_call(SKILL_TOOL_NAME, {"name": n}, "c%d" % i) for i, n in enumerate(names)]
    calls_in_msg.append(_call(SKILL_TOOL_NAME, {"name": "not-a-skill"}, "c9"))
    calls_in_msg.append(_call(SKILL_TOOL_NAME, {"name": "biopython"}, "c10"))
    script = [
        {"role": "assistant", "content": "", "tool_calls": calls_in_msg},
        {"role": "assistant", "content": "Done."},
    ]
    client, calls, _ = _app(tmp_path, monkeypatch, script)
    r = client.post("/api/agent/chat", json={"message": NEUTRAL, "allowed_tools": ["ping"]})
    d = r.get_json()
    assert r.status_code == 200
    steps = d["steps"]
    assert len(steps) == len(names) + 2
    assert [s["is_error"] for s in steps[:3]] == [False, False, False]
    assert steps[3]["is_error"] is True and "unknown_skill" in steps[3]["result_preview"]
    assert steps[4]["is_error"] is True and "skill_load_limit" in steps[4]["result_preview"]
    assert d["skills_used"] == names
    assert d["skill_routing"]["tool_loaded"] == names
    assert len(names) == MAX_SKILL_TOOL_LOADS
    system = calls["systems"][0]
    assert "  - plant-virus-db [builtin]" in system  # catalogued up front, fetched only when the model asked


def test_switch_off_and_readonly_policy(tmp_path, monkeypatch):
    # Feature off: no catalog, no loader tool, no tool_loaded field.
    client, calls, _ = _app(tmp_path / "off", monkeypatch, [],
                            cfg_extra={"PVDB_AGENT_SKILL_TOOL": "0"})
    r = client.post("/api/agent/chat", json={"message": NEUTRAL, "allowed_tools": ["ping"]})
    d = r.get_json()
    assert r.status_code == 200 and calls["tools"] == [["ping"]]
    assert "SKILL CATALOG" not in calls["systems"][0]
    assert "tool_loaded" not in d["skill_routing"] and d["skills_used"] == []

    # Read-only project policy narrows the whitelist to read-only real tools but keeps the loader.
    script = [
        {"role": "assistant", "content": "", "tool_calls": [_call(SKILL_TOOL_NAME, {"name": "biopython"})]},
        {"role": "assistant", "content": "Done."},
    ]
    client, calls, _ = _app(tmp_path / "ro", monkeypatch, script,
                            cfg_extra={"PVDB_AGENT_READONLY": "1"})
    r = client.post("/api/agent/chat", json={"message": NEUTRAL})
    d = r.get_json()
    assert r.status_code == 200
    assert d["allowed_tools"] == ["ping"]
    assert calls["tools"][0] == ["ping", SKILL_TOOL_NAME]
    assert d["skills_used"] == ["biopython"] and d["skill_routing"]["tool_loaded"] == ["biopython"]


def test_custom_skill_is_loadable_only_by_its_owner(tmp_path, monkeypatch):
    script = [
        {"role": "assistant", "content": "", "tool_calls": [_call(SKILL_TOOL_NAME, {"name": "my-secret-skill"})]},
        {"role": "assistant", "content": "Owner answer."},
        {"role": "assistant", "content": "", "tool_calls": [_call(SKILL_TOOL_NAME, {"name": "my-secret-skill"})]},
        {"role": "assistant", "content": "Other answer."},
    ]
    client, calls, app = _app(tmp_path, monkeypatch, script)
    r = client.post("/api/agent/skills", json={
        "name": "my-secret-skill", "description": "Owner only guidance", "keywords": ["zzz-never"],
        "content": "CUSTOM_TOOL_MARKER: always mention beta."})
    assert r.status_code == 200, r.get_json()

    r = client.post("/api/agent/chat", json={"message": NEUTRAL, "allowed_tools": ["ping"]})
    d = r.get_json()
    assert r.status_code == 200 and d["skills_used"] == ["my-secret-skill"]
    assert d["skill_routing"]["tool_loaded"] == ["my-secret-skill"]
    guidance = [m["content"] for m in calls["messages"][1] if m.get("role") == "tool"][0]
    assert "CUSTOM_TOOL_MARKER" in guidance
    assert "  - my-secret-skill [custom]" in calls["systems"][0]

    other = app.test_client()
    other.set_cookie("pvdb_guest", "g_" + "f" * 32)
    r = other.post("/api/agent/chat", json={"message": NEUTRAL, "allowed_tools": ["ping"]})
    d2 = r.get_json()
    assert r.status_code == 200
    assert d2["steps"][0]["is_error"] is True and "unknown_skill" in d2["steps"][0]["result_preview"]
    assert "my-secret-skill" not in d2["skills_used"]
    assert "my-secret-skill" not in calls["systems"][2]
    leaked = [m["content"] for m in calls["messages"][3] if m.get("role") == "tool"][0]
    assert "CUSTOM_TOOL_MARKER" not in leaked


def test_stream_endpoint_reports_tool_loaded_skill(tmp_path, monkeypatch):
    script = [
        {"role": "assistant", "content": "", "tool_calls": [_call(SKILL_TOOL_NAME, {"name": "biopython"})]},
        {"role": "assistant", "content": "Done."},
    ]
    client, calls, _ = _app(tmp_path, monkeypatch, script)
    resp = client.post("/api/agent/chat/stream", json={"message": NEUTRAL, "allowed_tools": ["ping"]})
    assert resp.status_code == 200
    events = [json.loads(line) for line in resp.get_data(as_text=True).splitlines() if line.strip()]
    done = events[-1]
    assert done["event"] == "done" and done["data"]["ok"] is True
    d = done["data"]
    assert d["skills_used"] == ["biopython"]
    assert d["skill_routing"]["mode"] == "semantic"
    assert d["skill_routing"]["tool_loaded"] == ["biopython"]
    assert d["steps"][0]["tool"] == SKILL_TOOL_NAME and d["steps"][0]["is_error"] is False
    assert any(e["event"] in ("tool-start", "tool-end") and e["data"].get("tool") == SKILL_TOOL_NAME
               for e in events if isinstance(e.get("data"), dict))
    assert calls["tools"][0] == ["ping", SKILL_TOOL_NAME]


def test_router_failure_still_leaves_catalog_for_model_rescue(tmp_path, monkeypatch):
    script = [
        {"role": "assistant", "content": "", "tool_calls": [_call(SKILL_TOOL_NAME, {"name": "biopython"})]},
        {"role": "assistant", "content": "Done."},
    ]
    client, calls, _ = _app(tmp_path, monkeypatch, script, router_reply=RuntimeError("router down"))
    r = client.post("/api/agent/chat", json={"message": NEUTRAL, "allowed_tools": ["ping"]})
    d = r.get_json()
    assert r.status_code == 200
    assert d["skill_routing"]["mode"] == "keyword"
    assert "SKILL CATALOG" in calls["systems"][0]
    assert d["skills_used"] == ["biopython"]
    assert d["skill_routing"]["tool_loaded"] == ["biopython"]
