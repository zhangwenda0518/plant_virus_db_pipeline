# -*- coding: utf-8 -*-
"""Incremental (sticky) context compression tests.

Older turns are summarized once, merged with newly aged-out turns and tracked
with a per-conversation message-id watermark, so long conversations do not
re-summarize (or announce compression of) the same history on every turn.
"""
from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for extra in (ROOT / "src/web/api_gateway", ROOT / "src/tools/virus_primer"):
    if str(extra) not in sys.path:
        sys.path.insert(0, str(extra))

from agent_runtime.context import compress_history  # noqa: E402
from agent_runtime.registry import Tool, ToolRegistry  # noqa: E402
from agent_workspace import WorkspaceError, WorkspaceStore  # noqa: E402

GUEST = "g_" + "a" * 32


def _small_registry():
    reg = ToolRegistry()
    reg.register(Tool(
        name="ping", title="Ping", description="echo a value",
        input_schema={"type": "object", "properties": {"x": {"type": "string"}}},
        handler=lambda args, ctx: {"pong": args.get("x", "")},
        read_only=True,
    ))
    return reg


def test_compress_history_merges_prior_summary_and_reports_watermark():
    history = []
    for i in range(6):
        history.append({"id": 10 + i * 2, "role": "user", "content": ("u%d " % i) + "a" * 700})
        history.append({"id": 11 + i * 2, "role": "assistant",
                        "content": ("a%d status=completed " % i) + "b" * 700})
    captured = {}

    def llm_summarize(messages):
        captured["first"] = messages[0]
        captured["count"] = len(messages)
        return "Updated summary: PVDB-JOB-7 done"

    res = compress_history(history, max_chars=6000, llm_summarize=llm_summarize,
                           prior_summary="Earlier summary: PVDB-JOB-1")
    assert res["compressed"] is True and res["method"] == "llm"
    assert captured["first"]["role"] == "assistant"
    assert "PVDB-JOB-1" in captured["first"]["content"]
    assert captured["count"] == res["removed_messages"] + 1
    assert res["summary"] == "Updated summary: PVDB-JOB-7 done"
    assert res["removed_messages"] > 0
    assert res["summarized_upto"] == history[res["removed_messages"] - 1]["id"]
    assert all("id" not in item for item in res["items"])

    # No new compression: the prior summary is passed through untouched.
    quiet = compress_history(history[:2], max_chars=10000, prior_summary="Keep me")
    assert quiet["compressed"] is False and quiet["method"] == "none"
    assert quiet["summary"] == "Keep me" and quiet["summarized_upto"] is None


def test_workspace_context_summary_watermark_is_incremental(tmp_path):
    store = WorkspaceStore(tmp_path / "ws.db")
    pid = store.create_project(GUEST, "P")["id"]
    cid = store.create_conversation(GUEST, pid, "C")["id"]
    m1 = store.append_message(GUEST, cid, "user", "u1")
    m2 = store.append_message(GUEST, cid, "assistant", "a1")
    state = store.context_for_llm(GUEST, cid)
    assert state["summary"] == "" and state["upto"] == 0
    assert [i["id"] for i in state["items"]] == [m1["id"], m2["id"]]
    assert [set(i) for i in store.history_for_llm(GUEST, cid)] == [{"role", "content"}] * 2

    store.save_context_summary(GUEST, cid, "rolling summary", m2["id"])
    m3 = store.append_message(GUEST, cid, "user", "u2")
    state = store.context_for_llm(GUEST, cid)
    assert state["summary"] == "rolling summary" and state["upto"] == m2["id"]
    assert [i["id"] for i in state["items"]] == [m3["id"]]

    store.delete_conversation(GUEST, cid)
    try:
        store.context_for_llm(GUEST, cid)
        raise AssertionError("deleted conversation should not expose a summary")
    except WorkspaceError as exc:
        assert getattr(exc, "status", None) == 404


def test_chat_persists_summary_and_does_not_recompress_every_turn(tmp_path, monkeypatch):
    from flask import Flask
    import agent_chat

    monkeypatch.setattr(agent_chat, "build_registry", lambda *a, **kw: _small_registry())
    ws_db = tmp_path / "ws.db"
    cfg = {
        "PVDB_AGENT_TASKS_DB": str(tmp_path / "tasks.db"),
        "PVDB_AGENT_CHAT_LOG": str(tmp_path / "audit.jsonl"),
        "PVDB_AGENT_SKILLS_DB": str(tmp_path / "custom.db"),
        "PVDB_SKILLS_DIR": str(ROOT / "skills"),
        "PVDB_AGENT_WORKSPACE_DB": str(ws_db),
        "PVDB_AGENT_CONTEXT_CHARS": "1200",
        "PVDB_AGENT_SKILL_ROUTER": "0",
    }
    calls = {"summaries": 0, "prompts": []}

    def llm_factory(user_key, cfg_):
        def llm(messages, tools):
            if tools == []:
                calls["summaries"] += 1
                calls["prompts"].append(messages[1]["content"])
                return {"role": "assistant", "content": "Rolling summary: earlier PVDB-CTX-1 work."}
            return {"role": "assistant", "content": "Final answer."}
        return llm

    app = Flask(__name__)
    agent_chat.register_agent_chat_routes(app, llm_factory=llm_factory, config=cfg)
    client = app.test_client()
    client.set_cookie("pvdb_guest", GUEST)

    store = WorkspaceStore(ws_db)
    pid = store.create_project(GUEST, "P")["id"]
    cid = store.create_conversation(GUEST, pid, "C")["id"]
    seeded = []
    for i in range(4):
        seeded.append(store.append_message(GUEST, cid, "user", ("q%d " % i) + "x" * 400))
        seeded.append(store.append_message(GUEST, cid, "assistant", ("a%d " % i) + "y" * 400))

    r = client.post("/api/agent/chat", json={"message": "follow up 1", "conversation_id": cid,
                                             "allowed_tools": ["ping"]})
    assert r.status_code == 200, r.get_json()
    d = r.get_json()
    assert d["context"]["compressed"] is True and d["context"]["method"] == "llm"
    assert calls["summaries"] == 1

    state = store.context_for_llm(GUEST, cid)
    assert state["summary"] == "Rolling summary: earlier PVDB-CTX-1 work."
    assert state["upto"] > seeded[0]["id"]
    # Turns up to the watermark are no longer re-sent as raw items.
    assert all(i["id"] > state["upto"] for i in state["items"])

    # Next turn: only the recent messages after the watermark plus the rolling
    # summary are under budget, so nothing is re-summarized and no compression
    # event is emitted again.
    events = []
    r = client.post("/api/agent/chat/stream", json={"message": "follow up 2", "conversation_id": cid,
                                                     "allowed_tools": ["ping"]})
    assert r.status_code == 200
    for line in r.get_data(as_text=True).splitlines():
        if line.strip():
            events.append(json.loads(line))
    done = events[-1]
    assert done["event"] == "done" and done["data"]["ok"] is True
    assert done["data"]["context"]["compressed"] is False
    assert calls["summaries"] == 1
    assert not [e for e in events if e["event"] in ("compress-start", "compress-end")]

    # The second summarizer input (on a later overflow) would already include
    # the persisted prior summary; check the stored row directly as well.
    with sqlite3.connect(str(ws_db)) as conn:
        row = conn.execute("SELECT context_summary, context_summary_upto FROM agent_conversations WHERE id=?",
                           (cid,)).fetchone()
    assert row[0] == "Rolling summary: earlier PVDB-CTX-1 work." and row[1] == state["upto"]
