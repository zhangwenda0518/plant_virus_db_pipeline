# -*- coding: utf-8 -*-
"""Semantic skill routing: one small LLM call picks skills from a catalog,
with keyword selection kept as deterministic recall and failure fallback."""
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
    ROUTER_PROMPT_MARKER,
    build_skill_router_messages,
    load_builtin_skills,
    parse_skill_router_reply,
    select_skills,
)

GUEST = "g_" + "e" * 32


def _small_registry():
    reg = ToolRegistry()
    reg.register(Tool(
        name="ping", title="Ping", description="echo a value",
        input_schema={"type": "object", "properties": {"x": {"type": "string"}}},
        handler=lambda args, ctx: {"pong": args.get("x", "")},
        read_only=True,
    ))
    return reg


def _app(tmp_path, monkeypatch, router_reply, cfg_extra=None):
    from flask import Flask
    import agent_chat

    monkeypatch.setattr(agent_chat, "build_registry", lambda *a, **kw: _small_registry())
    monkeypatch.delenv("PVDB_AGENT_SKILL_ROUTER", raising=False)
    cfg = {
        "PVDB_AGENT_TASKS_DB": str(tmp_path / "tasks.db"),
        "PVDB_AGENT_CHAT_LOG": str(tmp_path / "audit.jsonl"),
        "PVDB_AGENT_SKILLS_DB": str(tmp_path / "custom.db"),
        "PVDB_SKILLS_DIR": str(ROOT / "skills"),
        "PVDB_AGENT_WORKSPACE_DB": str(tmp_path / "ws.db"),
    }
    cfg.update(cfg_extra or {})
    calls = {"router": 0, "summaries": 0, "main": 0, "router_msgs": [], "main_sys": ""}

    def llm_factory(user_key, cfg_):
        def llm(messages, tools):
            first = messages[0].get("content", "") if messages else ""
            if tools == []:
                if ROUTER_PROMPT_MARKER in first:
                    calls["router"] += 1
                    calls["router_msgs"].append(messages)
                    if isinstance(router_reply, Exception):
                        raise router_reply
                    return {"role": "assistant", "content": router_reply}
                calls["summaries"] += 1
                return {"role": "assistant", "content": "summary of earlier turns"}
            calls["main"] += 1
            calls["main_sys"] = first
            return {"role": "assistant", "content": "Final answer."}
        return llm

    app = Flask(__name__)
    agent_chat.register_agent_chat_routes(app, llm_factory=llm_factory, config=cfg)
    client = app.test_client()
    client.set_cookie("pvdb_guest", GUEST)
    return client, calls


def test_router_catalog_and_reply_parsing():
    available = load_builtin_skills(ROOT / "skills")
    msgs = build_skill_router_messages(
        "帮我写个脚本，读取上传的 fasta 并翻译 ORF", "agent-workspace  demo.fasta  >s1 ATGGCC",
        available, recent_user=["更早的问题", "上次问了 TSWV 的宿主范围", "那再帮我写段代码处理上传文件"], max_skills=3)
    assert len(msgs) == 2 and msgs[0]["role"] == "system" and msgs[1]["role"] == "user"
    assert ROUTER_PROMPT_MARKER in msgs[0]["content"]
    assert '{"skills": ["name1", ...]}' in msgs[0]["content"] and "up to 3 skills" in msgs[0]["content"]
    catalog = msgs[1]["content"]
    assert catalog.startswith("CATALOG:\n")
    for name in ("plant-virus-db", "plant-virus-evidence", "plant-virus-workflow", "biopython",
                 "wisp-literature-review", "pvdp-result-audit"):
        assert "- %s [" % name in catalog
    assert "Current user message:\n帮我写个脚本" in catalog
    assert "demo.fasta" in catalog and "那再帮我写段代码处理上传文件" in catalog
    assert "上次问了 TSWV 的宿主范围" in catalog
    assert "更早的问题" not in catalog  # only the last two user turns are kept

    # Name normalization, unknown names, non-strings, dedupe.
    reply = {"role": "assistant", "content": '{"skills": ["biopython", "nope", "Biopython", 5, "plant-virus-db"]}'}
    assert parse_skill_router_reply(reply, available, max_skills=3) == ["biopython", "plant-virus-db"]
    plain = '{"skills": ["biopython", "plant-virus-db", "plant-virus-evidence"]}'
    assert parse_skill_router_reply(plain, available, max_skills=2) == ["biopython", "plant-virus-db"]
    assert parse_skill_router_reply('```json\n{"skills": ["biopython"]}\n```', available) == ["biopython"]
    assert parse_skill_router_reply('Sure: {"skills": ["plant-virus-db"]} done', available) == ["plant-virus-db"]
    assert parse_skill_router_reply('["biopython"]', available) == ["biopython"]
    assert parse_skill_router_reply('{"skills": []}', available) == []
    assert parse_skill_router_reply('{"skills": ["nobody"]}', available) == []
    for bad in ("", "   ", "I would pick biopython", '{"foo": 1}', '{"skills": "biopython"}', None, {}):
        assert parse_skill_router_reply(bad, available) is None


def test_semantic_router_catches_paraphrase_without_keyword_match(tmp_path, monkeypatch):
    client, calls = _app(tmp_path, monkeypatch, '{"skills": ["biopython"]}')
    message = "帮我写个脚本，读取我上传的 fasta，算每条记录的长度和 GC 含量"
    # Pure keyword matching would miss this paraphrase.
    keyword_only, _ = select_skills(message, "agent-workspace", load_builtin_skills(ROOT / "skills"))
    assert "biopython" not in [s["name"] for s in keyword_only]
    r = client.post("/api/agent/chat", json={"message": message, "allowed_tools": ["ping"]})
    assert r.status_code == 200, r.get_json()
    d = r.get_json()
    assert d["skills_used"] == ["biopython"]
    assert d["skill_routing"]["mode"] == "semantic"
    assert d["skill_routing"]["semantic_matches"] == ["biopython"]
    assert d["skill_routing"]["keyword_matches"] == []
    assert calls["router"] == 1 and calls["main"] == 1 and calls["summaries"] == 0
    assert '<skill name="biopython" source="builtin">' in calls["main_sys"]
    assert "no Python or Bash executor" in calls["main_sys"]


def test_semantic_router_empty_still_keeps_keyword_recall(tmp_path, monkeypatch):
    client, calls = _app(tmp_path, monkeypatch, '{"skills": []}')
    r = client.post("/api/agent/chat", json={"message": "请用 biopython 读取 fasta 并翻译 ORF",
                                             "allowed_tools": ["ping"]})
    d = r.get_json()
    assert r.status_code == 200 and d["skills_used"] == ["biopython"]
    assert d["skill_routing"]["mode"] == "semantic"
    assert d["skill_routing"]["semantic_matches"] == []
    assert d["skill_routing"]["keyword_matches"] == ["biopython"]


def test_router_merges_semantic_first_then_keywords_up_to_budget(tmp_path, monkeypatch):
    reply = '{"skills": ["plant-virus-workflow", "plant-virus-db"]}'
    client, calls = _app(tmp_path, monkeypatch, reply)
    # "newick" is a biopython keyword; the router adds two database skills.
    r = client.post("/api/agent/chat", json={"message": "draw newick tree and explain workflow",
                                             "allowed_tools": ["ping"]})
    d = r.get_json()
    assert r.status_code == 200
    assert d["skills_used"] == ["plant-virus-workflow", "plant-virus-db", "biopython"]
    assert d["skill_routing"]["semantic_matches"] == ["plant-virus-workflow", "plant-virus-db"]
    assert "biopython" in d["skill_routing"]["keyword_matches"]
    assert calls["router"] == 1


def test_router_failure_or_garbage_falls_back_to_keywords(tmp_path, monkeypatch):
    for reply in (RuntimeError("router offline"), "I would suggest biopython", '{"skills": "biopython"}', ""):
        tmp = tmp_path / ("case_%d" % abs(hash(str(reply))))
        tmp.mkdir()
        client, calls = _app(tmp, monkeypatch, reply)
        r = client.post("/api/agent/chat", json={"message": "请用 biopython 读取 fasta",
                                                 "allowed_tools": ["ping"]})
        assert r.status_code == 200, r.get_json()
        d = r.get_json()
        assert d["skills_used"] == ["biopython"]
        assert d["skill_routing"]["mode"] == "keyword"
        assert calls["router"] == 1 and calls["main"] == 1


def test_greeting_skips_router_and_explicit_selection_bypasses_it(tmp_path, monkeypatch):
    client, calls = _app(tmp_path, monkeypatch, AssertionError("router must not be called"))
    r = client.post("/api/agent/chat", json={"message": "你好！", "allowed_tools": ["ping"]})
    d = r.get_json()
    assert r.status_code == 200 and d["skills_used"] == []
    assert d["skill_routing"]["mode"] == "keyword" and calls["router"] == 0

    r = client.post("/api/agent/chat", json={"message": "帮我写个脚本处理 fasta",
                                             "skills": ["plant-virus-evidence"], "allowed_tools": ["ping"]})
    d = r.get_json()
    assert r.status_code == 200 and d["skills_used"] == ["plant-virus-evidence"]
    assert d["skill_routing"] == {"mode": "manual", "skills": ["plant-virus-evidence"], "tool_loaded": []}
    assert calls["router"] == 0


def test_router_can_be_disabled_by_config(tmp_path, monkeypatch):
    client, calls = _app(tmp_path, monkeypatch, '{"skills": ["biopython"]}',
                         cfg_extra={"PVDB_AGENT_SKILL_ROUTER": "0"})
    r = client.post("/api/agent/chat", json={"message": "帮我写个脚本处理 fasta",
                                             "allowed_tools": ["ping"]})
    d = r.get_json()
    assert r.status_code == 200 and d["skills_used"] == []
    assert d["skill_routing"]["mode"] == "keyword" and calls["router"] == 0


def test_custom_skill_can_be_routed_and_stream_endpoint_reports_it(tmp_path, monkeypatch):
    client, calls = _app(tmp_path, monkeypatch, '{"skills": ["my-special"]}')
    r = client.post("/api/agent/skills", json={
        "name": "my-special", "description": "Custom routing demo", "keywords": ["zzz-never"],
        "content": "CUSTOM_ROUTED_MARKER: handle the user's custom request."})
    assert r.status_code == 200, r.get_json()
    resp = client.post("/api/agent/chat/stream", json={
        "message": "请帮我处理一个很特别的事情", "allowed_tools": ["ping"]})
    assert resp.status_code == 200
    events = [json.loads(line) for line in resp.get_data(as_text=True).splitlines() if line.strip()]
    done = events[-1]
    assert done["event"] == "done" and done["data"]["ok"] is True
    d = done["data"]
    assert d["skills_used"] == ["my-special"]
    assert d["skill_routing"]["mode"] == "semantic"
    assert "CUSTOM_ROUTED_MARKER" in calls["main_sys"]
    assert calls["router"] == 1
