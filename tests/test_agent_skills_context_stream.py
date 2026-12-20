# -*- coding: utf-8 -*-
"""Tests for P1 Agent enhancements: skill injection/custom skills, allowed_tools
server-side whitelist, context summary compression with fallback, streaming
events and streaming LLM client."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
API_DIR = ROOT / "src/web/api_gateway"
if str(API_DIR) not in sys.path:
    sys.path.insert(0, str(API_DIR))

from agent_runtime.agent_loop import AgentLoop, DeepSeekClient, LLMError  # noqa: E402
from agent_runtime.context import compress_history  # noqa: E402
from agent_runtime.registry import Tool, ToolRegistry  # noqa: E402
from agent_runtime.skills import (  # noqa: E402
    CustomSkillStore, build_skill_prompt, load_builtin_skills, parse_skill_markdown,
    select_skills,
)


def _small_registry():
    reg = ToolRegistry()
    reg.register(Tool(
        name="ping", title="Ping", description="echo a value",
        input_schema={"type": "object", "properties": {"x": {"type": "string"}}},
        handler=lambda args, ctx: {"pong": args.get("x", "")},
        read_only=True,
    ))
    reg.register(Tool(
        name="do_thing", title="Do", description="mutating test tool",
        input_schema={"type": "object", "properties": {}},
        handler=lambda args, ctx: {"done": True},
        read_only=False,
    ))
    return reg


def test_builtin_skills_parse_select_and_prompt():
    skills = load_builtin_skills(ROOT / "skills")
    names = {s["name"] for s in skills}
    assert {"plant-virus-db", "plant-virus-evidence", "plant-virus-workflow"} <= names
    db_skill = next(s for s in skills if s["name"] == "plant-virus-db")
    assert db_skill["source"] == "builtin" and len(db_skill["content"]) > 100

    selected, unknown = select_skills("TYLCV 的症状和宿主范围是什么", "hub", skills)
    assert unknown == []
    assert selected and selected[0]["name"] == "plant-virus-db"
    selected2, _ = select_skills("Please summarize the evidence and cite provenance", "", skills)
    assert any(s["name"] == "plant-virus-evidence" for s in selected2)

    explicit, unknown = select_skills("hello", "", skills, requested=["plant-virus-workflow"])
    assert [s["name"] for s in explicit] == ["plant-virus-workflow"] and unknown == []
    _, unknown = select_skills("hello", "", skills, requested=["does-not-exist"])
    assert unknown == ["does-not-exist"]

    prompt = build_skill_prompt(explicit)
    assert '<skill name="plant-virus-workflow" source="builtin">' in prompt
    assert "never override" in prompt.lower()
    short_prompt = build_skill_prompt(explicit, max_per_skill=80)
    assert len(short_prompt) < len(prompt) and "…" in short_prompt

    parsed = parse_skill_markdown("---\nname: my-skill\ndescription: demo\nkeywords: a, b\n---\nBody\n")
    assert parsed["name"] == "my-skill" and parsed["keywords"] == ["a", "b"] and parsed["content"] == "Body"
    assert parse_skill_markdown("no front matter") is None


def test_custom_skill_store_scoping_validation_and_limits(tmp_path):
    store = CustomSkillStore(tmp_path / "skills.db")
    saved = store.upsert("guest_a", {
        "name": "My-Skill", "description": "Demo", "keywords": "alpha, beta",
        "content": "Always mention alpha."})
    assert saved["name"] == "my-skill" and saved["source"] == "custom"
    assert saved["keywords"] == ["alpha", "beta"]
    assert [s["name"] for s in store.list("guest_a")] == ["my-skill"]
    assert "content" not in store.list("guest_a")[0]
    assert store.list("guest_a", include_content=True)[0]["content"] == "Always mention alpha."
    assert store.list("guest_b") == []
    assert store.get("guest_b", "my-skill") is None
    assert store.get("guest_a", "my-skill")["content"] == "Always mention alpha."
    # Update replaces the same name.
    store.upsert("guest_a", {"name": "my-skill", "content": "Updated content", "keywords": ["gamma"]})
    assert len(store.list("guest_a")) == 1
    assert store.get("guest_a", "my-skill")["content"] == "Updated content"
    assert store.delete("guest_a", "my-skill") is True
    assert store.delete("guest_a", "my-skill") is False
    # Validation
    for bad in (
        {"name": "Bad Name!", "content": "x"},
        {"name": "ok-name", "content": ""},
        {"name": "ok-name", "content": "x" * 8001},
        {"name": "ok-name", "content": "x", "keywords": "k" * 50},
        {"name": "ok-name", "content": "x", "keywords": [str(i) for i in range(30)]},
    ):
        with pytest.raises(ValueError):
            store.upsert("guest_a", bad)


def test_compress_history_llm_fallback_and_recent_retention():
    short = [{"role": "user", "content": "hi"}]
    res = compress_history(short, max_chars=4000)
    assert res["compressed"] is False and res["method"] == "none" and res["items"] == short

    long_history = []
    for i in range(10):
        long_history.append({"role": "user", "content": (
            "Question %d about TYLCV with job_id=PVDB-JOB-%d and long padding %s" % (i, i, "x" * 500))})
        long_history.append({"role": "assistant", "content": (
            "Answer %d status=completed result_page=/tasks/PVDB-JOB-%d and padding %s" % (i, i, "y" * 500))})
    events = []
    res = compress_history(long_history, max_chars=3000, emit=lambda e, d: events.append((e, d)))
    assert res["compressed"] is True
    assert res["method"] == "fallback"
    assert res["after_chars"] < res["before_chars"]
    assert "PVDB-JOB-0" in res["summary"] and "status=completed" in res["summary"]
    assert res["items"] and res["items"][-1]["content"].startswith("Answer 9")
    assert [e for e, _ in events] == ["compress-start", "compress-end"]
    assert events[1][1]["method"] == "fallback" and events[1][1]["summary_chars"] > 0

    def good_summarizer(older):
        assert older and older[0]["role"] == "user"
        return "Summary: earlier user explored TYLCV; job PVDB-JOB-3 completed."

    res2 = compress_history(long_history, max_chars=3000, llm_summarize=good_summarizer)
    assert res2["compressed"] is True and res2["method"] == "llm"
    assert "PVDB-JOB-3" in res2["summary"]

    def bad_summarizer(older):
        raise RuntimeError("LLM down")

    res3 = compress_history(long_history, max_chars=3000, llm_summarize=bad_summarizer)
    assert res3["method"] == "fallback" and "PVDB-JOB-0" in res3["summary"]


def test_agent_loop_allowed_tools_blocks_disallowed_handler():
    calls = []
    reg = _small_registry()
    orig_do = reg.get("do_thing").handler

    def tracked(args, ctx):
        calls.append("do_thing")
        return orig_do(args, ctx)

    reg.get("do_thing").handler = tracked
    state = {"n": 0}

    def llm(messages, tools):
        state["n"] += 1
        assert [t["function"]["name"] for t in tools] == ["ping"]
        if state["n"] == 1:
            return {"role": "assistant", "content": "", "tool_calls": [{
                "id": "c1", "type": "function",
                "function": {"name": "do_thing", "arguments": "{}"}}]}
        assert messages[-1]["role"] == "tool"
        assert "tool_not_allowed" in messages[-1]["content"]
        return {"role": "assistant", "content": "No side effect performed."}

    loop = AgentLoop(reg, llm, max_steps=3, allowed_tools=["ping"])
    out = loop.run("try do_thing")
    assert out["answer"] == "No side effect performed."
    assert out["allowed_tools"] == ["ping"]
    assert out["steps"][0]["is_error"] is True
    assert "tool_not_allowed" in out["steps"][0]["result_preview"]
    assert calls == []


def test_agent_chat_skills_custom_crud_allowed_tools_and_compression(tmp_path, monkeypatch):
    from flask import Flask
    sys.path.insert(0, str(ROOT / "src/tools/virus_primer"))
    import agent_chat

    reg = _small_registry()
    monkeypatch.setattr(agent_chat, "build_registry", lambda *a, **kw: reg)
    audit_path = tmp_path / "audit.jsonl"
    cfg = {
        "PVDB_AGENT_TASKS_DB": str(tmp_path / "tasks.db"),
        "PVDB_AGENT_CHAT_LOG": str(audit_path),
        "PVDB_AGENT_SKILLS_DB": str(tmp_path / "custom_skills.db"),
        "PVDB_SKILLS_DIR": str(ROOT / "skills"),
        "PVDB_AGENT_CONTEXT_CHARS": "6000",
        "PVDB_AGENT_SKILL_ROUTER": "0",
        "PVDB_AGENT_SKILL_TOOL": "0",
    }
    captured = {"messages": [], "tools": []}
    state = {"mode": "tool"}

    def llm_factory(user_key, cfg_):
        def llm(messages, tools):
            if tools == []:
                return {"role": "assistant", "content": "Summary: earlier turns mention PVDB-ABC123 and task_id=local42."}
            captured["messages"].append(messages)
            captured["tools"].append([t["function"]["name"] for t in tools])
            last_user = messages[-1]["content"] if messages[-1]["role"] == "user" else ""
            if state["mode"] == "tool" and messages[-1]["role"] == "user":
                return {"role": "assistant", "content": "", "tool_calls": [{
                    "id": "c1", "type": "function",
                    "function": {"name": "ping", "arguments": json.dumps({"x": "pong"})}}]}
            return {"role": "assistant", "content": "Final answer for: " + last_user[:40]}
        return llm

    app = Flask(__name__)
    agent_chat.register_agent_chat_routes(app, llm_factory=llm_factory, config=cfg)
    client = app.test_client()
    client.set_cookie("pvdb_guest", "g_" + "a" * 32)

    # Unknown allowed_tools rejected server-side.
    r = client.post("/api/agent/chat", json={"message": "hi", "allowed_tools": ["nope"]})
    assert r.status_code == 400 and r.get_json()["code"] == "unknown_tools"
    r = client.post("/api/agent/chat", json={"message": "hi", "allowed_tools": "ping"})
    assert r.status_code == 400

    # allowed_tools filters offered tools.
    captured["messages"].clear()
    captured["tools"].clear()
    r = client.post("/api/agent/chat", json={"message": "ping please", "allowed_tools": ["ping"]})
    assert r.status_code == 200
    d = r.get_json()
    assert d["ok"] is True and d["allowed_tools"] == ["ping"]
    assert captured["tools"][0] == ["ping"]
    assert d["steps"][0]["tool"] == "ping" and d["steps"][0]["is_error"] is False

    # Custom skill CRUD, owner isolation, validation.
    assert client.post("/api/agent/skills", json={"name": "bad name", "content": "x"}).status_code == 400
    assert client.post("/api/agent/skills", json={
        "name": "plant-virus-db", "content": "x"}).status_code == 409
    r = client.post("/api/agent/skills", json={
        "name": "custom-special",
        "description": "Special keyword skill",
        "keywords": ["specialword"],
        "content": "When the user says specialword, answer with CUSTOM_SKILL_MARKER.",
    })
    assert r.status_code == 200, r.get_json()
    assert r.get_json()["skill"]["name"] == "custom-special"
    r = client.get("/api/agent/skills")
    data = r.get_json()
    names = [s["name"] for s in data["builtin"]]
    assert {"plant-virus-db", "plant-virus-evidence", "plant-virus-workflow"} <= set(names)
    assert [s["name"] for s in data["custom"]] == ["custom-special"]
    assert "content" not in data["custom"][0]
    r = client.get("/api/agent/skills?name=custom-special")
    assert r.get_json()["skill"]["content"].startswith("When the user says specialword")
    assert client.get("/api/agent/skills?name=missing").status_code == 404

    # Another browser owner does not see or auto-inject owner A's skill.
    client_b = app.test_client()
    client_b.set_cookie("pvdb_guest", "g_" + "b" * 32)
    assert client_b.get("/api/agent/skills").get_json()["custom"] == []

    # Chat auto-selects custom skill by keyword and injects it into system prompt.
    state["mode"] = "final"
    captured["messages"].clear()
    captured["tools"].clear()
    r = client.post("/api/agent/chat", json={"message": "specialword explain this"})
    assert r.status_code == 200
    d = r.get_json()
    assert "custom-special" in d["skills_used"]
    sys_msg = captured["messages"][0][0]["content"]
    assert '<skill name="custom-special" source="custom">' in sys_msg
    assert "CUSTOM_SKILL_MARKER" in sys_msg
    assert "never override" in sys_msg.lower()
    # Explicit requested skill missing -> 400; explicit selection works.
    assert client.post("/api/agent/chat", json={"message": "hi", "skills": ["no-such-skill"]}).status_code == 400
    captured["messages"].clear()
    r = client.post("/api/agent/chat", json={"message": "hi", "skills": ["plant-virus-evidence"]})
    assert r.status_code == 200 and r.get_json()["skills_used"] == ["plant-virus-evidence"]

    # Long conversation triggers LLM summary compression; summary is passed as system message.
    captured["messages"].clear()
    long_conv = []
    for i in range(10):
        long_conv.append({"role": "user", "content": ("u%d task_id=local%d " % (i, i)) + "a" * 700})
        long_conv.append({"role": "assistant", "content": ("a%d PVDB-ABC123 " % i) + "b" * 700})
    r = client.post("/api/agent/chat", json={
        "message": "continue", "conversation": long_conv, "allowed_tools": ["ping"]})
    assert r.status_code == 200
    d = r.get_json()
    assert d["context"]["compressed"] is True
    assert d["context"]["method"] == "llm"
    assert d["context"]["after_chars"] < d["context"]["before_chars"]
    convo_msgs = captured["messages"][0]
    sys_msgs = [m["content"] for m in convo_msgs if m["role"] == "system"]
    assert any("Summary of earlier conversation" in m and "PVDB-ABC123" in m for m in sys_msgs)

    # Delete custom skill.
    r = client.delete("/api/agent/skills/custom-special")
    assert r.status_code == 200 and r.get_json()["deleted"] == "custom-special"
    assert client.delete("/api/agent/skills/custom-special").status_code == 404
    assert client.get("/api/agent/skills").get_json()["custom"] == []

    # Audit rows record skills_used/context metadata without question text.
    lines = [json.loads(x) for x in audit_path.read_text(encoding="utf-8").splitlines() if x.strip()]
    assert lines and any("skills_used" in row and "allowed_tools" in row for row in lines)
    assert any(row.get("context_compressed") is True for row in lines)
    assert "specialword explain this" not in audit_path.read_text(encoding="utf-8")


def test_agent_chat_stream_endpoint_events_and_done(tmp_path, monkeypatch):
    from flask import Flask
    sys.path.insert(0, str(ROOT / "src/tools/virus_primer"))
    import agent_chat

    reg = _small_registry()
    monkeypatch.setattr(agent_chat, "build_registry", lambda *a, **kw: reg)
    cfg = {
        "PVDB_AGENT_TASKS_DB": str(tmp_path / "tasks.db"),
        "PVDB_AGENT_CHAT_LOG": str(tmp_path / "audit.jsonl"),
        "PVDB_AGENT_SKILLS_DB": str(tmp_path / "custom.db"),
        "PVDB_SKILLS_DIR": str(ROOT / "skills"),
        "PVDB_AGENT_CONTEXT_CHARS": "1000",
        "PVDB_AGENT_SKILL_ROUTER": "0",
    }
    def llm_factory(user_key, cfg_):
        def llm(messages, tools):
            # Compression summarizer call has no tools.
            if tools == []:
                return {"role": "assistant", "content": "Summary of earlier work: task PVDB-INFLIGHT-7."}
            last = messages[-1]
            if last.get("role") == "user":
                return {"role": "assistant", "content": "", "tool_calls": [{
                    "id": "c1", "type": "function",
                    "function": {"name": "ping", "arguments": json.dumps({"x": "hello"})}}]}
            return {"role": "assistant", "content": "Streamed final answer with tool evidence."}
        return llm

    app = Flask(__name__)
    agent_chat.register_agent_chat_routes(app, llm_factory=llm_factory, config=cfg)
    client = app.test_client()
    client.set_cookie("pvdb_guest", "g_" + "c" * 32)

    long_conv = [{"role": "user", "content": "x" * 900}, {"role": "assistant", "content": "y" * 900}]
    resp = client.post("/api/agent/chat/stream", json={
        "message": "run ping", "conversation": long_conv, "allowed_tools": ["ping"]})
    assert resp.status_code == 200
    assert "ndjson" in (resp.content_type or "")
    assert resp.headers.get("X-Accel-Buffering") == "no"
    events = []
    for line in resp.get_data(as_text=True).splitlines():
        if line.strip():
            events.append(json.loads(line))
    names = [e["event"] for e in events]
    assert "compress-start" in names and "compress-end" in names
    assert "tool-start" in names and "tool-end" in names
    assert "text-delta" in names and names[-1] == "done"
    tool_start = next(e for e in events if e["event"] == "tool-start")
    assert tool_start["data"]["tool"] == "ping"
    tool_end = next(e for e in events if e["event"] == "tool-end")
    assert tool_end["data"]["is_error"] is False
    deltas = "".join(e["data"]["delta"] for e in events if e["event"] == "text-delta")
    done = events[-1]["data"]
    assert "Streamed final answer with tool evidence." in deltas
    assert done["ok"] is True
    assert done["answer"] == "Streamed final answer with tool evidence."
    assert done["allowed_tools"] == ["ping"]
    assert done["context"]["compressed"] is True
    assert done["steps"][0]["tool"] == "ping"

    # Validation errors before streaming still return JSON 4xx.
    r = client.post("/api/agent/chat/stream", json={"message": ""})
    assert r.status_code == 400
    r = client.post("/api/agent/chat/stream", json={"message": "x", "allowed_tools": ["bogus"]})
    assert r.status_code == 400


class _FakeStreamResp:
    def __init__(self, lines, status=200):
        self.status_code = status
        self._lines = lines
        self.closed = False
        self.headers = {}

    def iter_lines(self, decode_unicode=False):
        for line in self._lines:
            yield line

    def close(self):
        self.closed = True

    def json(self):
        return {}


class _FakeSession:
    def __init__(self, resp_factory):
        self.resp_factory = resp_factory
        self.calls = []

    def post(self, url, **kwargs):
        self.calls.append((url, kwargs))
        return self.resp_factory(url, kwargs)


def test_deepseek_stream_chat_parses_deltas_and_tool_calls():
    sse = [
        'data: {"choices":[{"delta":{"content":"Hello "}}]}',
        'data: {"choices":[{"delta":{"content":"world"}}]}',
        'data: {"choices":[{"delta":{"tool_calls":[{"index":0,"id":"call_1","function":{"name":"ping","arguments":"{\\"x\\":\\"1\\"}"}}]}}]}',
        "data: [DONE]",
    ]

    def factory(url, kwargs):
        assert kwargs.get("stream") is True
        assert kwargs["json"]["stream"] is True
        return _FakeStreamResp(sse)

    session = _FakeSession(factory)
    client = DeepSeekClient(api_key="test-key", session=session)
    deltas = []
    msg = client.stream_chat(
        [{"role": "user", "content": "hi"}],
        [{"type": "function", "function": {"name": "ping", "parameters": {}}}],
        on_text_delta=deltas.append)
    assert deltas == ["Hello ", "world"]
    assert msg["content"] == "Hello world"
    assert msg["tool_calls"][0]["id"] == "call_1"
    assert msg["tool_calls"][0]["function"]["name"] == "ping"
    assert json.loads(msg["tool_calls"][0]["function"]["arguments"]) == {"x": "1"}

    # HTTP error surfaces as LLMError (stream endpoint converts to event).
    session2 = _FakeSession(lambda url, kwargs: _FakeStreamResp([], status=500))
    client2 = DeepSeekClient(api_key="test-key", session=session2, max_retries=0)
    with pytest.raises(LLMError):
        client2.stream_chat([{"role": "user", "content": "hi"}], [])
