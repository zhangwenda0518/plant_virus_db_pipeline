# -*- coding: utf-8 -*-
"""Default context budget is 1M characters; compression stays sane beyond it."""
from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for extra in (ROOT / "src/web/api_gateway", ROOT / "src/tools/virus_primer"):
    if str(extra) not in sys.path:
        sys.path.insert(0, str(extra))

from agent_runtime import context as ctx  # noqa: E402
from agent_runtime.context import compress_history  # noqa: E402
from agent_runtime.registry import Tool, ToolRegistry  # noqa: E402
from agent_workspace import WorkspaceStore  # noqa: E402

GUEST = "g_" + "b" * 32


def _small_registry():
    reg = ToolRegistry()
    reg.register(Tool(
        name="ping", title="Ping", description="echo a value",
        input_schema={"type": "object", "properties": {"x": {"type": "string"}}},
        handler=lambda args, ctx_: {"pong": args.get("x", "")},
        read_only=True,
    ))
    return reg


def _chat_app(tmp_path, monkeypatch, cfg_extra=None, summarizer_reply=None):
    from flask import Flask
    import agent_chat

    monkeypatch.setattr(agent_chat, "build_registry", lambda *a, **kw: _small_registry())
    monkeypatch.delenv("PVDB_AGENT_CONTEXT_CHARS", raising=False)
    ws_db = tmp_path / "ws.db"
    cfg = {
        "PVDB_AGENT_TASKS_DB": str(tmp_path / "tasks.db"),
        "PVDB_AGENT_CHAT_LOG": str(tmp_path / "audit.jsonl"),
        "PVDB_AGENT_SKILLS_DB": str(tmp_path / "custom.db"),
        "PVDB_SKILLS_DIR": str(ROOT / "skills"),
        "PVDB_AGENT_WORKSPACE_DB": str(ws_db),
        "PVDB_AGENT_SKILL_ROUTER": "0",
    }
    cfg.update(cfg_extra or {})
    calls = {"summaries": 0, "prompts": []}

    def llm_factory(user_key, cfg_):
        def llm(messages, tools):
            if tools == []:
                calls["summaries"] += 1
                calls["prompts"].append(messages)
                text = summarizer_reply or ("Rolling summary: earlier PVDB-CTX-1 work.")
                return {"role": "assistant", "content": text}
            return {"role": "assistant", "content": "Final answer."}
        return llm

    app = Flask(__name__)
    agent_chat.register_agent_chat_routes(app, llm_factory=llm_factory, config=cfg)
    client = app.test_client()
    client.set_cookie("pvdb_guest", GUEST)
    store = WorkspaceStore(ws_db)
    pid = store.create_project(GUEST, "P")["id"]
    cid = store.create_conversation(GUEST, pid, "C")["id"]
    return client, store, cid, calls


def _seed(store, cid, pairs, size):
    out = []
    for i in range(pairs):
        out.append(store.append_message(GUEST, cid, "user", ("q%d " % i) + "x" * size))
        out.append(store.append_message(GUEST, cid, "assistant", ("a%d " % i) + "y" * size))
    return out


def test_defaults_are_one_million_chars():
    import agent_chat
    assert ctx.DEFAULT_MAX_CHARS == 1_000_000
    assert agent_chat.CONTEXT_BUDGET_DEFAULT == 1_000_000
    assert agent_chat.CONTEXT_BUDGET_CAP >= agent_chat.CONTEXT_BUDGET_DEFAULT


def test_default_budget_does_not_compress_normal_long_history():
    history = []
    for i in range(60):
        history.append({"id": i + 1, "role": "user", "content": ("u%d " % i) + "a" * 1800})
        history.append({"id": i + 2, "role": "assistant", "content": ("a%d " % i) + "b" * 1800})
    res = compress_history(history, emit=lambda e, d: (_ for _ in ()).throw(AssertionError(e)))
    assert res["compressed"] is False and res["method"] == "none"
    assert res["kept_messages"] == len(history)
    assert res["before_chars"] > 100_000


def test_compression_beyond_one_million_keeps_many_recent_turns_and_large_summary():
    history = []
    for i in range(140):
        history.append({"id": 100 + i * 2, "role": "user", "content": ("u%d " % i) + "a" * 5000})
        history.append({"id": 101 + i * 2, "role": "assistant", "content": ("a%d " % i) + "b" * 5000})
    # ~1.4M chars: compression only kicks in above the 1M default budget.
    quiet = compress_history(history[:130])
    assert quiet["compressed"] is False
    res = compress_history(history, llm_summarize=lambda msgs: "S" * 20_000)
    assert res["compressed"] is True and res["method"] == "llm"
    assert res["kept_messages"] > 6
    assert res["kept_messages"] < len(history)
    assert len(res["summary"]) == ctx.MAX_SUMMARY_CHARS_LARGE == 12000
    assert res["summarized_upto"] == history[res["removed_messages"] - 1]["id"]
    assert res["after_chars"] < res["before_chars"]
    # Small budgets keep the historical summary cap.
    small = compress_history(history[:12], max_chars=6000, llm_summarize=lambda msgs: "T" * 5000)
    assert len(small["summary"]) == ctx.MAX_SUMMARY_CHARS == 1600


def test_route_default_1m_and_scaled_summarizer(tmp_path, monkeypatch):
    client, store, cid, calls = _chat_app(tmp_path, monkeypatch,
                                           summarizer_reply="S" * 20_000)
    seeded = _seed(store, cid, 12, 44_000)  # 24 messages, ~1.06M chars
    r = client.post("/api/agent/chat", json={"message": "follow up 1", "conversation_id": cid,
                                             "allowed_tools": ["ping"]})
    assert r.status_code == 200, r.get_json()
    d = r.get_json()
    assert d["context"]["compressed"] is True and d["context"]["method"] == "llm"
    assert d["context"]["kept_messages"] > 6
    assert d["context"]["before_chars"] > 1_000_000
    assert calls["summaries"] == 1
    summarizer_prompt = calls["prompts"][0]
    assert "<= 12000 chars" in summarizer_prompt[0]["content"]
    transcript = summarizer_prompt[1]["content"]
    assert transcript.endswith("…") and len(transcript) <= 240_000 + 2

    state = store.context_for_llm(GUEST, cid)
    assert len(state["summary"]) == 12000
    assert state["upto"] == seeded[24 - d["context"]["kept_messages"] - 1]["id"]
    with sqlite3.connect(str(tmp_path / "ws.db")) as conn:
        row = conn.execute(
            "SELECT context_summary, context_summary_upto FROM agent_conversations WHERE id=?",
            (cid,)).fetchone()
    assert row[0] == state["summary"] and row[1] == state["upto"]

    # Next turn: rolling summary + kept recent turns are under the 1M budget,
    # so nothing is re-summarized.
    r = client.post("/api/agent/chat", json={"message": "follow up 2", "conversation_id": cid,
                                             "allowed_tools": ["ping"]})
    assert r.status_code == 200
    again = r.get_json()
    assert again["context"]["compressed"] is False
    assert calls["summaries"] == 1


def test_env_override_above_old_20000_clamp_is_honoured(tmp_path, monkeypatch):
    client, store, cid, calls = _chat_app(tmp_path, monkeypatch,
                                           cfg_extra={"PVDB_AGENT_CONTEXT_CHARS": "100000"})
    _seed(store, cid, 15, 2_000)  # ~60k chars: over the old 20k cap, under 100k
    r = client.post("/api/agent/chat", json={"message": "hi", "conversation_id": cid,
                                             "allowed_tools": ["ping"]})
    assert r.status_code == 200
    d = r.get_json()
    assert d["context"]["compressed"] is False
    assert d["context"]["before_chars"] > 55_000
    assert calls["summaries"] == 0
