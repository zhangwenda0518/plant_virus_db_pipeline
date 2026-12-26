# -*- coding: utf-8 -*-
"""Workflow orchestration: parallel rows, custom workflows, AI drafts, SSE."""
from __future__ import annotations

import json
import sys
import threading
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
for extra in (ROOT / "src/agent", ROOT / "src/web/api_gateway", ROOT / "src/tools/virus_primer"):
    if str(extra) not in sys.path:
        sys.path.insert(0, str(extra))

from flask import Flask  # noqa: E402

import agent_chat  # noqa: E402
import agent_recipe  # noqa: E402
from agent_runtime.envelope import ToolError  # noqa: E402
from agent_runtime.registry import Tool, ToolRegistry  # noqa: E402


def _tool(name, fn, read_only=True):
    return Tool(name=name, title=name, description=name,
                input_schema={"type": "object", "properties": {
                    "x": {"type": "string"}, "y": {"type": "string"}},
                    "additionalProperties": True},
                handler=fn, read_only=read_only, idempotent=True)


class _Calls:
    def __init__(self):
        self.counts = {}
        self.lock = threading.Lock()
        self.barrier = None

    def bump(self, name):
        with self.lock:
            self.counts[name] = self.counts.get(name, 0) + 1

    def get(self, name):
        with self.lock:
            return self.counts.get(name, 0)


def _make_app(tmp_path, monkeypatch, workflows, *, llm_reply="Summary from results."):
    calls = _Calls()
    captured = {"messages": [], "llm_calls": 0}

    def llm_factory(user_key, cfg):
        def llm(messages, tools):
            captured["messages"].append(messages)
            captured["llm_calls"] += 1
            return {"role": "assistant", "content": llm_reply}
        return llm

    reg = ToolRegistry()

    def echo(a, c):
        calls.bump("echo")
        return {"out": "echo:" + str(a.get("x", ""))}

    def slow_a(a, c):
        calls.bump("slow_a")
        barrier = calls.barrier
        if barrier is not None:
            barrier.wait(timeout=5)
        return {"out": "A:" + str(a.get("x", ""))}

    def slow_b(a, c):
        calls.bump("slow_b")
        barrier = calls.barrier
        if barrier is not None:
            barrier.wait(timeout=5)
        return {"out": "B:" + str(a.get("x", ""))}

    def flaky(a, c):
        calls.bump("flaky")
        if calls.get("flaky") == 1:
            raise ToolError("upstream_error", "flaky failed once")
        return {"out": "flaky:" + str(a.get("x", ""))}

    def mutate(a, c):
        calls.bump("mutate")
        return {"mutated": True}

    reg.register(_tool("echo", echo))
    reg.register(_tool("slow_a", slow_a))
    reg.register(_tool("slow_b", slow_b))
    reg.register(_tool("flaky", flaky))
    reg.register(_tool("mutate", mutate, read_only=False))
    monkeypatch.setattr(agent_chat, "build_registry", lambda *a, **kw: reg)
    monkeypatch.setattr(agent_recipe, "WORKFLOWS", {**agent_recipe.WORKFLOWS, **workflows})

    cfg = {
        "PVDB_AGENT_TASKS_DB": str(tmp_path / "tasks.db"),
        "PVDB_AGENT_CHAT_LOG": str(tmp_path / "audit.jsonl"),
        "PVDB_AGENT_SKILLS_DB": str(tmp_path / "custom.db"),
        "PVDB_SKILLS_DIR": str(ROOT / "skills"),
        "PVDB_AGENT_WORKSPACE_DB": str(tmp_path / "ws.db"),
    }
    app = Flask(__name__)
    agent_chat.register_agent_chat_routes(app, llm_factory=llm_factory, config=cfg)
    app.config["TESTING"] = True
    return app, calls, captured


def _client(app, guest="o"):
    c = app.test_client()
    c.set_cookie("pvdb_guest", "g_" + guest * 32)
    return c


def _sse_events(text):
    events = []
    for line in str(text or "").splitlines():
        if line.startswith("data: "):
            events.append(json.loads(line[6:]))
    return events


PARALLEL_WORKFLOWS = {
    "parallel_demo": {
        "key": "parallel_demo", "title": "Parallel demo", "stage": "core",
        "inputs": [{"key": "x", "type": "text", "required": True}],
        "steps": [
            {"id": "row_a", "parallel": [
                {"id": "a", "type": "tool", "tool": "slow_a", "args": {"x": "{{input.x}}"}},
                {"id": "b", "type": "tool", "tool": "slow_b", "args": {"x": "{{input.x}}"}},
            ]},
            {"id": "join", "type": "tool", "tool": "echo",
             "args": {"x": "{{steps.a.data.out}}|{{steps.b.data.out}}"}},
            {"id": "summary", "type": "agent", "allowed_tools": [], "max_steps": 1,
             "prompt": "Summarize the deterministic results."},
        ],
    },
    "parallel_fail": {
        "key": "parallel_fail", "title": "Parallel fail", "stage": "core",
        "inputs": [{"key": "x", "type": "text", "required": True}],
        "steps": [
            {"id": "row", "parallel": [
                {"id": "bad", "type": "tool", "tool": "flaky", "args": {"x": "{{input.x}}"}},
                {"id": "good", "type": "tool", "tool": "echo", "args": {"x": "{{input.x}}"}},
            ]},
            {"id": "after", "type": "tool", "tool": "echo", "args": {"x": "after"}},
        ],
    },
    "parallel_mutate": {
        "key": "parallel_mutate", "title": "Parallel mutate", "stage": "core",
        "inputs": [{"key": "x", "type": "text", "required": True}],
        "steps": [
            {"id": "row", "parallel": [
                {"id": "plain", "type": "tool", "tool": "echo", "args": {"x": "{{input.x}}"}},
                {"id": "write", "type": "tool", "tool": "mutate", "args": {"x": "{{input.x}}"}},
            ]},
        ],
    },
}


def test_parallel_group_runs_concurrently_and_resolves_children(tmp_path, monkeypatch):
    app, calls, captured = _make_app(tmp_path, monkeypatch, PARALLEL_WORKFLOWS)
    calls.barrier = threading.Barrier(2)  # would time out if children ran serially
    c = _client(app)
    r = c.post("/api/agent/workflows/run", json={
        "workflow_key": "parallel_demo", "inputs": {"x": "hi"}})
    assert r.status_code == 200, r.get_data(as_text=True)
    run = r.get_json()
    assert run["status"] == "completed"
    assert calls.get("slow_a") == 1 and calls.get("slow_b") == 1
    group = run["steps"][0]
    assert group["type"] == "parallel" and group["id"] == "row_a"
    assert [ch["id"] for ch in group["children"]] == ["a", "b"]
    assert all(ch["status"] == "completed" for ch in group["children"])
    assert {ch["id"]: ch["data"]["out"] for ch in group["children"]} == {
        "a": "A:hi", "b": "B:hi"}
    join = run["steps"][1]
    assert join["data"]["out"] == "echo:A:hi|B:hi"
    assert run["steps"][2]["answer"] == "Summary from results."
    assert "A:hi" in str(captured["messages"][-1])
    assert run["workflow"]["key"] == "parallel_demo"

    # same inputs hit the per-child journal cache (no tool re-execution)
    r2 = c.post("/api/agent/workflows/run", json={
        "workflow_key": "parallel_demo", "inputs": {"x": "hi"}})
    run2 = r2.get_json()
    assert run2["status"] == "completed"
    assert run2["cache_hits"] >= 2
    assert calls.get("slow_a") == 1 and calls.get("slow_b") == 1
    assert [ch["status"] for ch in run2["steps"][0]["children"]] == ["cached", "cached"]


def test_parallel_child_failure_and_resume(tmp_path, monkeypatch):
    app, calls, _ = _make_app(tmp_path, monkeypatch, PARALLEL_WORKFLOWS)
    c = _client(app)
    r = c.post("/api/agent/workflows/run", json={
        "workflow_key": "parallel_fail", "inputs": {"x": "v"}})
    run = r.get_json()
    assert run["status"] == "failed"
    group = run["steps"][0]
    assert group["status"] == "failed"
    assert {ch["id"]: ch["status"] for ch in group["children"]} == {
        "bad": "failed", "good": "completed"}
    assert len(run["steps"]) == 1 and calls.get("echo") == 1

    resumed = c.post("/api/agent/workflows/run", json={
        "workflow_key": "parallel_fail", "resume_from_run_id": run["run_id"]}).get_json()
    assert resumed["status"] == "completed"
    assert resumed["resumed_from_run_id"] == run["run_id"]
    assert resumed["steps"][0]["status"] == "completed"
    assert resumed["steps"][1]["id"] == "after"


def test_parallel_mutating_child_requires_confirmation(tmp_path, monkeypatch):
    app, calls, _ = _make_app(tmp_path, monkeypatch, PARALLEL_WORKFLOWS)
    c = _client(app)
    r = c.post("/api/agent/workflows/run", json={
        "workflow_key": "parallel_mutate", "inputs": {"x": "m"}})
    run = r.get_json()
    assert run["status"] == "confirmation_required" and run["pending_step"] == 0
    assert calls.get("mutate") == 0
    group = run["steps"][0]
    child_status = {ch["id"]: ch["status"] for ch in group["children"]}
    assert child_status["write"] == "confirmation_required"
    assert child_status["plain"] == "pending_confirmation"

    done = c.post("/api/agent/workflows/runs/%s/confirm" % run["run_id"],
                  json={"confirm_mutating": True}).get_json()
    assert done["status"] == "completed"
    assert calls.get("mutate") == 1
    assert all(ch["status"] == "completed" for ch in done["steps"][0]["children"])


def test_custom_workflow_save_list_run_delete_and_owner_isolation(tmp_path, monkeypatch):
    app, calls, _ = _make_app(tmp_path, monkeypatch, {})
    c = _client(app, "a")

    def save(definition, key=None):
        body = {"workflow": definition}
        if key:
            body["key"] = key
        return c.post("/api/agent/workflows/custom", json=body)

    definition = {
        "title": "My echo flow", "title_zh": "回声编排",
        "inputs": [{"key": "x", "label": "Value", "type": "text", "required": True}],
        "steps": [
            {"id": "row", "parallel": [
                {"id": "one", "type": "tool", "tool": "echo", "args": {"x": "{{input.x}}"}},
                {"id": "two", "type": "tool", "tool": "echo", "args": {"x": "{{input.x}}-2"}},
            ]},
            {"id": "summary", "type": "agent", "allowed_tools": [],
             "prompt": "Summarize."},
        ],
    }
    saved = save(definition)
    assert saved.status_code == 200, saved.get_data(as_text=True)
    wf = saved.get_json()["workflow"]
    assert wf["custom"] is True and wf["key"].startswith("custom_")
    assert len(wf["steps"]) == 2 and len(wf["steps"][0]["parallel"]) == 2

    # updating with the same key keeps one entry
    again = save(definition, key=wf["key"]).get_json()["workflow"]
    assert again["key"] == wf["key"]
    listed = {w["key"]: w for w in c.get("/api/agent/workflows").get_json()["workflows"]}
    assert wf["key"] in listed and listed[wf["key"]].get("custom") is True
    assert sum(1 for w in listed.values() if w.get("custom")) == 1

    run = c.post("/api/agent/workflows/run", json={
        "workflow_key": wf["key"], "inputs": {"x": "z"}}).get_json()
    assert run["status"] == "completed", run
    assert {ch["data"]["out"] for ch in run["steps"][0]["children"]} == {"echo:z", "echo:z-2"}

    # another owner neither sees nor runs the custom workflow
    other = _client(app, "b")
    other_list = {w["key"] for w in other.get("/api/agent/workflows").get_json()["workflows"]}
    assert wf["key"] not in other_list
    r_other = other.post("/api/agent/workflows/run", json={
        "workflow_key": wf["key"], "inputs": {"x": "z"}})
    assert r_other.status_code == 404

    # validation failures
    assert save({"title": "x", "steps": []}).status_code == 400
    bad_parallel = {"steps": [{"id": "row", "parallel": [
        {"id": "one", "type": "tool", "tool": "echo", "args": {}}]}]}
    assert save(bad_parallel).status_code == 400
    nested = {"steps": [{"id": "row", "parallel": [
        {"id": "one", "type": "tool", "tool": "echo", "args": {}},
        {"id": "row2", "parallel": [
            {"id": "a", "type": "tool", "tool": "echo", "args": {}},
            {"id": "b", "type": "tool", "tool": "echo", "args": {}}]}]}]}
    assert save(nested).status_code == 400
    builtin_conflict = save({"key": "sequence_prescreen", "steps": [
        {"id": "one", "type": "tool", "tool": "echo", "args": {}}]})
    assert builtin_conflict.status_code == 409

    deleted = c.delete("/api/agent/workflows/custom/%s" % wf["key"])
    assert deleted.status_code == 200
    assert wf["key"] not in {w["key"] for w in c.get("/api/agent/workflows").get_json()["workflows"]}
    assert c.delete("/api/agent/workflows/custom/%s" % wf["key"]).status_code == 404


def test_orchestration_catalog_lists_tools_and_templates(tmp_path, monkeypatch):
    app, _, _ = _make_app(tmp_path, monkeypatch, {})
    c = _client(app)
    r = c.get("/api/agent/workflows/orchestration")
    assert r.status_code == 200
    data = r.get_json()
    names = {t["name"] for t in data["tools"]}
    assert {"echo", "slow_a", "mutate"} <= names
    mutate = next(t for t in data["tools"] if t["name"] == "mutate")
    assert mutate["read_only"] is False
    assert len(data["templates"]) >= 2
    for template in data["templates"]:
        raw = dict(template)
        raw.pop("key", None)
        raw.pop("template", None)
        normalized = agent_recipe.normalize_workflow_definition(raw)
        assert normalized["steps"] and any("parallel" in s for s in normalized["steps"])


def test_ai_draft_builds_valid_custom_workflow(tmp_path, monkeypatch):
    draft = {
        "title": "Echo + summary", "title_zh": "回声总结", "description": "test draft",
        "inputs": [{"key": "x", "label": "Value", "type": "text", "required": True}],
        "steps": [
            {"id": "row", "parallel": [
                {"id": "one", "type": "tool", "tool": "echo", "args": {"x": "{{input.x}}"}},
                {"id": "two", "type": "tool", "tool": "slow_a", "args": {"x": "{{input.x}}"}},
            ]},
            {"id": "summary", "type": "agent", "allowed_tools": [], "max_steps": 1,
             "prompt": "Summarize the results."},
        ],
    }
    reply = "```json\n" + json.dumps(draft, ensure_ascii=False) + "\n```"
    app, _, captured = _make_app(tmp_path, monkeypatch, {}, llm_reply=reply)
    c = _client(app)
    r = c.post("/api/agent/workflows/draft", json={"goal": "echo and summarize"})
    assert r.status_code == 200, r.get_data(as_text=True)
    wf = r.get_json()["draft"]
    assert wf["draft"] is True and wf["key"].startswith("custom_")
    assert wf["steps"][0]["parallel"][1]["tool"] == "slow_a"
    prompt_sent = str(captured["messages"][-1])
    assert "echo and summarize" in prompt_sent and "slow_a" in prompt_sent
    assert "goal is required" in c.post("/api/agent/workflows/draft", json={}).get_json()["error"]

    # unknown tool in the draft is rejected with 422
    bad = dict(draft)
    bad["steps"] = [{"id": "one", "type": "tool", "tool": "not_a_tool", "args": {}}]
    app2, _, _ = _make_app(tmp_path, monkeypatch, {}, llm_reply=json.dumps(bad))
    r_bad = _client(app2).post("/api/agent/workflows/draft", json={"goal": "x"})
    assert r_bad.status_code == 422 and "unknown tool" in r_bad.get_json()["error"]


def test_sse_streaming_run_and_events_replay(tmp_path, monkeypatch):
    app, _, _ = _make_app(tmp_path, monkeypatch, PARALLEL_WORKFLOWS)
    c = _client(app)
    r = c.post("/api/agent/workflows/run", json={
        "workflow_key": "parallel_demo", "inputs": {"x": "s"}, "stream": True})
    assert r.status_code == 200
    assert "text/event-stream" in r.headers.get("Content-Type", "")
    events = _sse_events(r.get_data(as_text=True))
    kinds = [e.get("type") for e in events]
    assert kinds[0] == "run_started"
    assert "run_update" in kinds and kinds[-1] == "done"
    done = events[-1]
    assert done["status"] == "completed"
    assert done["run"]["steps"][1]["data"]["out"] == "echo:A:s|B:s"
    updates = [e for e in events if e.get("type") == "run_update"]
    # progress updates include a child completing before the final completed state
    assert any(u["status"] == "running" and u["steps"] for u in updates)
    run_id = done["run"]["run_id"]

    # replay via GET events (same-process hub)
    ev = c.get("/api/agent/workflows/runs/%s/events" % run_id)
    assert ev.status_code == 200 and "text/event-stream" in ev.headers.get("Content-Type", "")
    replay = _sse_events(ev.get_data(as_text=True))
    assert replay[0]["type"] == "run_update"
    assert replay[-1]["type"] == "done"

    # GET events for a synchronous run falls back to database polling
    sync_run = c.post("/api/agent/workflows/run", json={
        "workflow_key": "parallel_demo", "inputs": {"x": "sync"}}).get_json()
    ev2 = c.get("/api/agent/workflows/runs/%s/events" % sync_run["run_id"])
    replay2 = _sse_events(ev2.get_data(as_text=True))
    assert replay2[0]["type"] == "run_update"
    assert replay2[-1]["type"] == "done" and replay2[-1]["status"] == "completed"
