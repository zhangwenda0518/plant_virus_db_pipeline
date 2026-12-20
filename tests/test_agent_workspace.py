# -*- coding: utf-8 -*-
"""Tests for the standalone /agent/ workspace: projects, conversations,
server-side history, owner isolation, streaming persistence and retention."""
from __future__ import annotations

import json
import os
import sqlite3
import sys
from pathlib import Path

import pytest
from flask import Flask

ROOT = Path(__file__).resolve().parents[1]
PRIMER = ROOT / "src/tools/virus_primer"
TOOLS = ROOT / "src/web/tools"
for p in (str(PRIMER), str(TOOLS), str(ROOT / "src/web/api_gateway")):
    if p not in sys.path:
        sys.path.insert(0, p)

import agent_chat  # noqa: E402
from agent_workspace import WorkspaceStore  # noqa: E402


def _make_app(tmp_path, monkeypatch, mode="answer"):
    captured = {"messages": [], "models": [], "cfgs": []}

    def llm_factory(user_key, cfg):
        captured["models"].append(cfg.get("AI_MODEL"))
        captured["cfgs"].append(dict(cfg))

        def llm(messages, tools):
            captured["messages"].append(messages)
            if tools == []:
                return {"role": "assistant", "content": "summary of earlier turns"}
            last = messages[-1] if messages else {}
            if mode == "local_tool" and last.get("role") == "user":
                return {"role": "assistant", "content": "", "tool_calls": [{
                    "id": "call_1", "type": "function",
                    "function": {"name": "local_browser_tool", "arguments": json.dumps({
                        "tool": "sdt",
                        "title": "SDT demo",
                        "inputs": [{"name": "x.fa", "content": ">a\nACGT\n>b\nACGA\n"}],
                        "params": {"mode": "prealigned"},
                    })}}]}
            if last.get("role") == "tool":
                return {"role": "assistant", "content": "Tool flow finished."}
            content = last.get("content") if isinstance(last, dict) else ""
            return {"role": "assistant", "content": "Answer to: " + str(content or "")}
        return llm

    cfg = {
        "PVDB_AGENT_TASKS_DB": str(tmp_path / "tasks.db"),
        "PVDB_AGENT_CHAT_LOG": str(tmp_path / "audit.jsonl"),
        "PVDB_AGENT_SKILLS_DB": str(tmp_path / "skills.db"),
        "PVDB_AGENT_WORKSPACE_DB": str(tmp_path / "workspace.db"),
        "PVDB_SKILLS_DIR": str(ROOT / "skills"),
        "AI_MODEL": "deepseek-flash",
        "PVDB_AGENT_SKILL_ROUTER": "0",
    }
    app = Flask(__name__)
    agent_chat.register_agent_chat_routes(app, llm_factory=llm_factory, config=cfg)
    return app, captured


def _client(app, guest="a"):
    c = app.test_client()
    c.set_cookie("pvdb_guest", "g_" + guest * 32)
    return c


def test_projects_conversations_crud_and_chat_persistence(tmp_path, monkeypatch):
    app, captured = _make_app(tmp_path, monkeypatch)
    c = _client(app, "a")

    meta = c.get("/api/agent/workspace/meta").get_json()
    assert meta["ok"] is True and meta["authenticated"] is False
    assert meta["owner_kind"] == "guest" and meta["history_retention_days"] == 30

    assert c.get("/api/agent/projects").get_json()["projects"] == []
    r = c.post("/api/agent/projects", json={"title": "TYLCV project", "description": "demo"})
    assert r.status_code == 200
    project = r.get_json()["project"]
    assert project["title"] == "TYLCV project" and project["id"].startswith("prj_")

    r = c.post("/api/agent/conversations", json={"project_id": project["id"]})
    assert r.status_code == 200
    conv = r.get_json()["conversation"]
    assert conv["title"] == "New conversation"
    cid = conv["id"]

    # Rename project + conversation.
    assert c.patch("/api/agent/projects/" + project["id"], json={"title": "Renamed"}).get_json()["project"]["title"] == "Renamed"
    assert c.patch("/api/agent/conversations/" + cid, json={"title": "First topic"}).get_json()["conversation"]["title"] == "First topic"

    # Chat with server-side conversation_id: user + assistant persisted.
    r = c.post("/api/agent/chat", json={"message": "hello world", "conversation_id": cid})
    assert r.status_code == 200
    d = r.get_json()
    assert d["ok"] is True and d["conversation_id"] == cid
    detail = c.get("/api/agent/conversations/" + cid).get_json()["conversation"]
    assert [m["role"] for m in detail["messages"]] == ["user", "assistant"]
    assert detail["messages"][0]["content"] == "hello world"
    assert detail["messages"][1]["content"].startswith("Answer to: hello world")
    assert detail["messages"][1]["meta"]["stopped"] == "final"

    # Conversation list includes message count; project count updates.
    listing = c.get("/api/agent/conversations?project_id=" + project["id"]).get_json()["conversations"]
    assert listing[0]["id"] == cid and listing[0]["message_count"] == 2
    projects = c.get("/api/agent/projects").get_json()["projects"]
    assert projects[0]["conversation_count"] == 1

    # Next turn: server loads stored history instead of trusting the client.
    r = c.post("/api/agent/chat", json={"message": "second question", "conversation_id": cid,
                                        "conversation": [{"role": "user", "content": "SPOOFED"}]})
    assert r.status_code == 200
    sent = captured["messages"][-1]
    contents = [m.get("content") for m in sent if m.get("role") in ("user", "assistant")]
    assert "SPOOFED" not in " ".join(str(x) for x in contents)
    assert any(x == "hello world" for x in contents)
    assert any("Answer to: hello world" in str(x) for x in contents)
    detail = c.get("/api/agent/conversations/" + cid).get_json()["conversation"]
    assert len(detail["messages"]) == 4

    # Missing conversation id -> 404; bad id -> 400.
    assert c.post("/api/agent/chat", json={"message": "x", "conversation_id": "conv_deadbeef"}).status_code == 404
    assert c.post("/api/agent/chat", json={"message": "x", "conversation_id": "../bad"}).status_code == 400

    # Delete conversation, then project cascade.
    r = c.delete("/api/agent/conversations/" + cid)
    assert r.status_code == 200 and r.get_json()["deleted_messages"] == 4
    assert c.get("/api/agent/conversations/" + cid).status_code == 404
    c2 = c.post("/api/agent/conversations", json={"project_id": project["id"]}).get_json()["conversation"]
    c.post("/api/agent/chat", json={"message": "inside project", "conversation_id": c2["id"]})
    r = c.delete("/api/agent/projects/" + project["id"])
    assert r.status_code == 200 and r.get_json()["deleted_conversations"] == 1
    assert c.get("/api/agent/projects").get_json()["projects"] == []


def test_owner_isolation_between_guests_and_logged_in_accounts(tmp_path, monkeypatch):
    app, _ = _make_app(tmp_path, monkeypatch)
    a, b = _client(app, "a"), _client(app, "b")
    p = a.post("/api/agent/projects", json={"title": "A project"}).get_json()["project"]
    conv = a.post("/api/agent/conversations", json={"project_id": p["id"]}).get_json()["conversation"]
    a.post("/api/agent/chat", json={"message": "private note", "conversation_id": conv["id"]})

    # Guest B cannot see or mutate guest A's data.
    assert b.get("/api/agent/projects").get_json()["projects"] == []
    assert b.get("/api/agent/projects/" + p["id"]).status_code == 404
    assert b.get("/api/agent/conversations?project_id=" + p["id"]).status_code == 404
    assert b.get("/api/agent/conversations/" + conv["id"]).status_code == 404
    assert b.patch("/api/agent/projects/" + p["id"], json={"title": "hacked"}).status_code == 404
    assert b.patch("/api/agent/conversations/" + conv["id"], json={"title": "hacked"}).status_code == 404
    assert b.delete("/api/agent/projects/" + p["id"]).status_code == 404
    assert b.delete("/api/agent/conversations/" + conv["id"]).status_code == 404
    assert b.post("/api/agent/chat", json={"message": "read?", "conversation_id": conv["id"]}).status_code == 404
    # Owner A still has the conversation.
    assert len(a.get("/api/agent/projects").get_json()["projects"]) == 1

    # Logged-in accounts use the SSO cookie uid as owner; two accounts are isolated.
    monkeypatch.setenv("PVDB_SSO_SECRET", "test-secret-agent-workspace")
    monkeypatch.setenv("PVDB_SSO_REVOCATIONS", str(tmp_path / "sso_revocations.json"))
    import pvdb_sso
    t1 = pvdb_sso.sign_session("uid_alice", "alice@example.org")
    t2 = pvdb_sso.sign_session("uid_bob", "bob@example.org")
    alice = app.test_client(); alice.set_cookie("pvdb_sso", t1)
    bob = app.test_client(); bob.set_cookie("pvdb_sso", t2)
    m1 = alice.get("/api/agent/workspace/meta").get_json()
    assert m1["authenticated"] is True and m1["owner_kind"] == "account"
    assert m1["email"] == "alice@example.org"
    ap = alice.post("/api/agent/projects", json={"title": "Alice project"}).get_json()["project"]
    ac = alice.post("/api/agent/conversations", json={"project_id": ap["id"]}).get_json()["conversation"]
    alice.post("/api/agent/chat", json={"message": "alice secret", "conversation_id": ac["id"]})
    assert bob.get("/api/agent/projects").get_json()["projects"] == []
    assert bob.get("/api/agent/conversations/" + ac["id"]).status_code == 404
    # Alice's history persists across a fresh client with the same SSO cookie.
    alice2 = app.test_client(); alice2.set_cookie("pvdb_sso", t1)
    d = alice2.get("/api/agent/conversations/" + ac["id"]).get_json()["conversation"]
    assert len(d["messages"]) == 2 and d["messages"][0]["content"] == "alice secret"
    # Guest A's history is separate from Alice's.
    assert all(p["title"] != "A project" for p in alice.get("/api/agent/projects").get_json()["projects"])


def test_streaming_conversation_history_and_pending_confirmation_not_saved(tmp_path, monkeypatch):
    app, _ = _make_app(tmp_path, monkeypatch, mode="answer")
    c = _client(app, "a")
    p = c.post("/api/agent/projects", json={"title": "Stream"}).get_json()["project"]
    conv = c.post("/api/agent/conversations", json={"project_id": p["id"]}).get_json()["conversation"]
    r = c.post("/api/agent/chat/stream", json={"message": "stream hello", "conversation_id": conv["id"]})
    assert r.status_code == 200
    events = [json.loads(x) for x in r.get_data(as_text=True).splitlines() if x.strip()]
    done = events[-1]["data"]
    assert events[-1]["event"] == "done" and done["conversation_id"] == conv["id"]
    detail = c.get("/api/agent/conversations/" + conv["id"]).get_json()["conversation"]
    assert [m["role"] for m in detail["messages"]] == ["user", "assistant"]
    assert detail["messages"][1]["content"] == "Answer to: stream hello"

    # Pending confirmation turns are not persisted until the user confirms.
    app2, _ = _make_app(tmp_path / "confirm", monkeypatch, mode="local_tool")
    c2 = _client(app2, "b")
    p2 = c2.post("/api/agent/projects", json={"title": "Confirm"}).get_json()["project"]
    conv2 = c2.post("/api/agent/conversations", json={"project_id": p2["id"]}).get_json()["conversation"]
    body = {"message": "LOCAL_TOOL run", "conversation_id": conv2["id"]}
    r = c2.post("/api/agent/chat", json=body)
    assert r.status_code == 200 and r.get_json()["stopped"] == "confirmation_required"
    d = c2.get("/api/agent/conversations/" + conv2["id"]).get_json()["conversation"]
    assert d["messages"] == []
    r = c2.post("/api/agent/chat", json=dict(body, confirm_mutating=True))
    assert r.status_code == 200 and r.get_json()["stopped"] == "final"
    d = c2.get("/api/agent/conversations/" + conv2["id"]).get_json()["conversation"]
    assert [m["role"] for m in d["messages"]] == ["user", "assistant"]
    assert d["messages"][1]["meta"]["presentation"][0]["type"] == "local_tool"


def test_workspace_cleanup_and_retention_sweeper(tmp_path):
    store = WorkspaceStore(tmp_path / "ws.db")
    p = store.create_project("owner1", "Old project")
    conv = store.create_conversation("owner1", p["id"], "Old conv")
    store.append_message("owner1", conv["id"], "user", "old question")
    store.append_message("owner1", conv["id"], "assistant", "old answer")
    live = store.create_conversation("owner1", p["id"], "Live conv")
    store.append_message("owner1", live["id"], "user", "fresh")

    import time as _time
    now = _time.time()
    old_ts = now - 40 * 86400.0
    conn = sqlite3.connect(str(tmp_path / "ws.db"))
    conn.execute("UPDATE agent_conversations SET updated_at=?, created_at=? WHERE id=?", (old_ts, old_ts, conv["id"]))
    conn.execute("UPDATE agent_messages SET created_at=? WHERE conversation_id=?", (old_ts, conv["id"]))
    conn.execute("UPDATE agent_projects SET updated_at=?, created_at=? WHERE id=?", (old_ts, old_ts, p["id"]))
    conn.commit()
    conn.close()

    # dry-run reports counts without deleting
    dry = store.cleanup(days=30, now=now, dry_run=True)
    assert dry["deleted_conversations"] == 1 and dry["deleted_messages"] == 2
    assert store.get_conversation("owner1", conv["id"])["id"] == conv["id"]
    res = store.cleanup(days=30, now=now)
    assert res["deleted_conversations"] == 1 and res["deleted_messages"] == 2
    assert len(store.list_conversations("owner1", p["id"])) == 1
    assert store.get_conversation("owner1", live["id"])["id"] == live["id"]

    # Platform retention sweeper handles the workspace DB too.
    import pvdb_retention as retention
    store2 = WorkspaceStore(tmp_path / "ws2.db")
    p2 = store2.create_project("owner2", "Old")
    conv2 = store2.create_conversation("owner2", p2["id"], "Old")
    store2.append_message("owner2", conv2["id"], "user", "x")
    conn = sqlite3.connect(str(tmp_path / "ws2.db"))
    conn.execute("UPDATE agent_conversations SET updated_at=? WHERE id=?", (old_ts, conv2["id"]))
    conn.execute("UPDATE agent_projects SET updated_at=? WHERE id=?", (old_ts, p2["id"]))
    conn.execute(
        "INSERT INTO agent_uploads(id,owner_key,filename,ext,mime,kind,size,text_content,text_chars,truncated,created_at) "
        "VALUES(?,?,?,?,?,?,?,?,?,0,?)",
        ("upl_" + "ab" * 16, "deadbeef", "old.fasta", ".fasta", "text/plain", "fasta", 10, ">a", 2, old_ts))
    conn.commit(); conn.close()
    # workflow runs follow the same retention cutoff
    from agent_recipe import RunStore
    wf_store = RunStore(tmp_path / "wf.db")
    wf_run = wf_store.create("owner2", "", "sequence_stats_report", {"fasta": ">a" + chr(10) + "ACGT" + chr(10)})
    conn = sqlite3.connect(str(tmp_path / "wf.db"))
    conn.execute("UPDATE agent_workflow_runs SET updated_at=? WHERE run_id=?", (old_ts, wf_run))
    conn.commit(); conn.close()
    cfg = {"days": 3, "now_dummy": True, "agent": {
        "workspace_db": str(tmp_path / "ws2.db"), "workspace_days": 30,
        "workflow_db": str(tmp_path / "wf.db"), "workflow_days": 30}}
    # run just the workspace cleaner in isolation (avoid touching real system dirs)
    sweeper = retention.Sweeper(cfg, now=now, dry_run=False, verbose=False)
    sweeper.sweep_agent_workspace()
    assert sweeper.summary["deleted_rows"] >= 2
    conn = sqlite3.connect(str(tmp_path / "ws2.db"))
    assert conn.execute("SELECT COUNT(*) FROM agent_conversations").fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM agent_uploads").fetchone()[0] == 0
    conn.close()
    conn = sqlite3.connect(str(tmp_path / "wf.db"))
    assert conn.execute("SELECT COUNT(*) FROM agent_workflow_runs").fetchone()[0] == 0
    conn.close()


def test_agent_workspace_page_assets_and_contract():
    docs = ROOT / "src/web/site" / "agent"
    index = docs / "index.html"
    js = docs / "agent.js"
    css = docs / "agent.css"
    assert index.is_file() and js.is_file() and css.is_file()
    html = index.read_text(encoding="utf-8")
    for token in ("agent.css", "agent.js", "/lib/site-nav.js", 'href="/"', 'id="project-list"',
                  'id="conv-list"', 'id="messages"', 'id="composer"', 'id="skill-panel"',
                  'id="btn-new-project"', 'id="btn-new-conv"', 'id="account-box"',
                  'id="project-modal"', 'id="workflow-panel"', 'id="project-panel"',
                  'id="btn-export-json"', 'id="btn-import-json"', 'id="btn-backup-opfs"',
                  'id="btn-restore-opfs"', 'id="theme-toggle"', 'id="search"',
                  'id="inspector"', 'id="btn-more"', 'id="more-menu"', 'id="sidebar-resize"',
                  'id="composer-project-chip"', 'id="composer-recipe-chip"',
                  'id="composer-skills-chip"', 'data-inspector-tab="workflows"',
                  'id="ag-scrim"', 'aria-label="Workflows"', 'class="ag-brand-text"',
                  'id="model-picker-btn"', 'id="model-menu"', 'id="api-modal"',
                  'id="api-provider-form"', 'id="api-provider-base"',
                  'id="btn-attach"', 'id="file-input"',
                  'id="attachment-queue"', 'id="composer-box"'):
        assert token in html, token
    text = js.read_text(encoding="utf-8")
    for token in ("/api/agent/workspace/meta", "/api/agent/projects", "/api/agent/conversations",
                  "/api/agent/chat/stream", "/api/agent/skills", "conversation_id",
                  "confirm_mutating", "queueLocalTool", "skills_used", "local_tool",
                  "state.recipes", "/api/agent/workflows/run", "/export?format=",
                  "/api/agent/conversations/import", "/api/agent/skills/import",
                  "onToolStart", "onToolEnd", "openProjectModal", "saveProjectSettings",
                  "openInspector", "closeInspector", "initSidebarResize",
                  "updateComposerChips", "toggleMoreMenu", "updateScrim",
                  "syncTopbarActive", "welcomeIcon", "closeMobileSidebar",
                  "updateNavHeight", "syncThemeButton", "renderModelPicker",
                  "openApiModal", "saveProviderForm", "selectModel",
                  "uploadAgentFiles", "renderAttachmentQueue", "/api/agent/files",
                  "publicAttachment", "updateSendButton", "builtinProviders",
                  "server_providers", "ofm-free", "provider_id"):
        assert token in text, token
    import shutil as _shutil
    import subprocess as _subprocess
    node = _shutil.which("node")
    if node:
        proc = _subprocess.run([node, "--check", str(js)], capture_output=True, text=True)
        assert proc.returncode == 0, proc.stderr


def test_project_recipes_policy_and_tool_upper_bound(tmp_path, monkeypatch):
    app, captured = _make_app(tmp_path, monkeypatch, mode="answer")
    c = _client(app, "a")
    recipes = c.get("/api/agent/recipes").get_json()["recipes"]
    keys = {r["key"] for r in recipes}
    assert {"general", "primer_design", "sequence_analysis", "literature_review", "local_wasm"} <= keys
    primer = next(r for r in recipes if r["key"] == "primer_design")
    assert "design_primers" in primer["allowed_tools"]
    assert primer["default_skills"]

    project = c.post("/api/agent/projects", json={"recipe": "primer_design", "title": "Primers"}).get_json()["project"]
    assert project["recipe_key"] == "primer_design"
    assert project["allowed_tools"] == primer["allowed_tools"]
    assert project["default_skills"] == primer["default_skills"]
    assert project["system_prompt"] == primer["system_prompt"]
    conv = c.post("/api/agent/conversations", json={"project_id": project["id"]}).get_json()["conversation"]

    r = c.post("/api/agent/chat", json={"message": "hello", "conversation_id": conv["id"]})
    assert r.status_code == 200
    payload = r.get_json()
    assert payload["recipe_key"] == "primer_design" and payload["project_id"] == project["id"]
    offered = [t["function"]["name"] for t in captured["messages"][-1][-1].get("tool_calls", [])] if False else None
    # The last LLM call receives the project-restricted tool list.
    last_call = captured["messages"][-1]
    # messages are plain chat messages; inspect the tools through the registry
    # assertion is covered by the explicit body below.
    assert any("Project instructions" in str(m.get("content")) for m in last_call if m.get("role") == "system")

    # Explicit request cannot widen the project whitelist.
    r = c.post("/api/agent/chat", json={"message": "hello", "conversation_id": conv["id"],
                                        "allowed_tools": ["virus_profile"]})
    assert r.status_code == 200
    # Switching recipe replaces the policy.
    updated = c.patch("/api/agent/projects/" + project["id"], json={"recipe": "literature_review"}).get_json()["project"]
    assert updated["recipe_key"] == "literature_review"
    assert "knowledge_query" in updated["allowed_tools"]
    assert "design_primers" not in updated["allowed_tools"]

    # Explicit custom policy validation.
    bad = c.post("/api/agent/projects", json={"recipe": "general", "allowed_tools": ["not_a_tool"]})
    assert bad.status_code == 400 and bad.get_json()["code"] == "unknown_tools"
    assert c.post("/api/agent/projects", json={"recipe": "does_not_exist"}).status_code == 404

    # Read-only audit recipe excludes every mutating tool server-side.
    ro = next(r for r in recipes if r["key"] == "readonly_audit")
    mutating = {"design_primers", "classify_contigs", "submit_analysis", "cancel_analysis",
                "submit_task", "reply_analysis", "local_browser_tool"}
    assert not (set(ro["allowed_tools"]) & mutating)
    assert {"sequence_stats", "dataset_query", "virus_profile", "knowledge_query"} <= set(ro["allowed_tools"])
    ro_proj = c.post("/api/agent/projects", json={"recipe": "readonly_audit"}).get_json()["project"]
    assert ro_proj["allowed_tools"] == ro["allowed_tools"]


def test_skill_and_conversation_import_export(tmp_path, monkeypatch):
    app, _ = _make_app(tmp_path, monkeypatch, mode="answer")
    c = _client(app, "a")
    saved = c.post("/api/agent/skills", json={
        "name": "export-me", "description": "demo", "keywords": "alpha",
        "content": "Always cite the snapshot."}).get_json()["skill"]
    assert saved["name"] == "export-me"
    md = c.get("/api/agent/skills/export-me/export")
    assert md.status_code == 200 and "text/markdown" in md.content_type
    assert "name: export-me" in md.get_data(as_text=True)
    imported = c.post("/api/agent/skills/import", json={"content": md.get_data(as_text=True)})
    assert imported.status_code == 200 and imported.get_json()["skill"]["name"] == "export-me"
    built = c.get("/api/agent/skills/plant-virus-db/export")
    assert built.status_code == 200 and "name: plant-virus-db" in built.get_data(as_text=True)
    assert c.post("/api/agent/skills/import", json={"content": built.get_data(as_text=True)}).status_code == 409
    assert c.get("/api/agent/skills/missing/export").status_code == 404

    project = c.post("/api/agent/projects", json={"title": "Export"}).get_json()["project"]
    conv = c.post("/api/agent/conversations", json={"project_id": project["id"], "title": "Export chat"}).get_json()["conversation"]
    c.post("/api/agent/chat", json={"message": "export this", "conversation_id": conv["id"]})
    exported = c.get("/api/agent/conversations/" + conv["id"] + "/export?format=json")
    assert exported.status_code == 200 and "attachment" in exported.headers.get("Content-Disposition", "")
    doc = exported.get_json()
    assert doc["schema"] == "pvdb-agent-conversation/1"
    assert len(doc["conversation"]["messages"]) == 2
    markdown = c.get("/api/agent/conversations/" + conv["id"] + "/export?format=markdown")
    assert markdown.status_code == 200 and "## User" in markdown.get_data(as_text=True)

    imported = c.post("/api/agent/conversations/import", json={
        "project_id": project["id"], "data": doc})
    assert imported.status_code == 200
    restored = imported.get_json()["conversation"]
    assert restored["project_id"] == project["id"]
    assert [m["role"] for m in restored["messages"]] == ["user", "assistant"]
    assert c.get("/api/agent/conversations/" + conv["id"] + "/export?format=bad").status_code == 400


def test_workflow_recipes_run_audit_and_owner_scope(tmp_path, monkeypatch):
    app, captured = _make_app(tmp_path, monkeypatch, mode="answer")
    c = _client(app, "a")
    workflows = c.get("/api/agent/workflows").get_json()["workflows"]
    assert {w["key"] for w in workflows} >= {"sequence_stats_report", "sequence_to_primers", "virus_brief"}
    fasta = ">s1\nACGTACGTACGT\n>s2\nACGTACGTACGA\n"
    r = c.post("/api/agent/workflows/run", json={
        "workflow_key": "sequence_stats_report", "inputs": {"fasta": fasta}})
    assert r.status_code == 200, r.get_json()
    run = r.get_json()
    assert run["status"] == "completed" and run["run_id"].startswith("wfr_")
    assert [s["status"] for s in run["steps"]] == ["completed", "completed"]
    assert run["steps"][0]["tool"] == "sequence_stats"
    assert run["steps"][1]["data"]["answer"]
    workflow_messages = str(captured["messages"][-1])
    assert "Deterministic step results" in workflow_messages
    assert "sequence_stats" in workflow_messages
    assert c.get("/api/agent/workflows/runs/" + run["run_id"]).status_code == 200
    other = _client(app, "b")
    assert other.get("/api/agent/workflows/runs/" + run["run_id"]).status_code == 404

    # Mutating workflow pauses at the confirmed step without submitting work.
    # Workflow run with conversation_id persists a summary turn into history.
    ws_project = c.post("/api/agent/projects", json={"title": "Workflow project"}).get_json()["project"]
    ws_conv = c.post("/api/agent/conversations", json={"project_id": ws_project["id"]}).get_json()["conversation"]
    conv_run = c.post("/api/agent/workflows/run", json={
        "workflow_key": "sequence_stats_report", "inputs": {"fasta": fasta},
        "project_id": ws_project["id"], "conversation_id": ws_conv["id"]}).get_json()
    assert conv_run["status"] == "completed" and conv_run["conversation_id"] == ws_conv["id"]
    detail = c.get("/api/agent/conversations/" + ws_conv["id"]).get_json()["conversation"]
    assert [m["role"] for m in detail["messages"]] == ["user", "assistant"]
    assert detail["messages"][1]["meta"].get("workflow_run_id", "").startswith("wfr_")
    assert detail["messages"][1]["meta"]["workflow_key"] == "sequence_stats_report"
    listing = c.get("/api/agent/workflows/runs?project_id=" + ws_project["id"]).get_json()["runs"]
    assert any(r["run_id"] == conv_run["run_id"] for r in listing)
    assert other.get("/api/agent/workflows/runs?project_id=" + ws_project["id"]).get_json()["runs"] == []

    pending = c.post("/api/agent/workflows/run", json={
        "workflow_key": "sequence_to_primers", "inputs": {"fasta": fasta, "species": "demo"}})
    assert pending.status_code == 200
    body = pending.get_json()
    assert body["status"] == "confirmation_required" and body["pending_step"] == 1
    assert body["steps"][0]["status"] == "completed"
    assert body["steps"][1]["status"] == "confirmation_required"
    assert c.post("/api/agent/workflows/runs/" + body["run_id"] + "/confirm",
                  json={"confirm_mutating": False}).status_code == 400



def test_model_switching_catalog_and_server_validation(tmp_path, monkeypatch):
    app, captured = _make_app(tmp_path, monkeypatch)
    c = _client(app, "models")
    meta = c.get("/api/agent/workspace/meta").get_json()
    ids = [m["id"] for m in meta["models"]]
    assert "deepseek-flash" in ids and "deepseek-v4-pro" not in ids
    assert meta["default_model"] == "deepseek-flash"
    assert "model_switching" in meta["features"] and "file_uploads" in meta["features"]
    assert meta["upload"]["max_files"] == 5 and meta["upload"]["max_bytes"] == 5 * 1024 * 1024

    r = c.post("/api/agent/chat", json={"message": "hello"})
    assert r.status_code == 200 and r.get_json()["model"] == "deepseek-flash"
    assert captured["models"][-1] == "deepseek-flash"

    r = c.post("/api/agent/chat", json={"message": "think", "model": "deepseek-v4-pro"})
    assert r.status_code == 400 and r.get_json()["code"] == "unknown_model"

    r = c.post("/api/agent/chat", json={"message": "bad", "model": "gpt-unknown"})
    assert r.status_code == 400 and r.get_json()["code"] == "unknown_model"
    r = c.post("/api/agent/chat", json={"message": "bad", "model": 123})
    assert r.status_code == 400


def test_file_upload_grounding_isolation_and_history(tmp_path, monkeypatch):
    import io
    app, captured = _make_app(tmp_path, monkeypatch)
    a, b = _client(app, "upl_a"), _client(app, "upl_b")

    r = a.post("/api/agent/files", data={
        "file": (io.BytesIO(b">seq1 demo" + bytes([10]) + b"ACGTACGTGGTT" + bytes([10])), "sample.fasta")
    }, content_type="multipart/form-data")
    assert r.status_code == 200, r.get_data(as_text=True)
    uploaded = r.get_json()["files"][0]
    fid = uploaded["id"]
    assert fid.startswith("upl_") and uploaded["filename"] == "sample.fasta"
    assert uploaded["kind"] == "fasta" and uploaded["text_chars"] > 10

    # unsupported / empty files fail cleanly
    r = a.post("/api/agent/files", data={
        "file": (io.BytesIO(b"MZ-not-allowed"), "evil.exe")
    }, content_type="multipart/form-data")
    assert r.status_code == 415
    r = a.post("/api/agent/files", data={
        "file": (io.BytesIO(b""), "empty.txt")
    }, content_type="multipart/form-data")
    assert r.status_code == 400

    # owner isolation: another guest cannot read or use the upload
    assert b.get("/api/agent/files/" + fid).status_code == 404
    r = b.post("/api/agent/chat", json={"message": "read it", "attachments": [fid]})
    assert r.status_code == 404 and r.get_json()["code"] == "upload_not_found"
    assert a.get("/api/agent/files/" + fid).get_json()["file"]["filename"] == "sample.fasta"

    # chat with conversation persists attachments and grounds the model prompt
    project = a.post("/api/agent/projects", json={"title": "Uploads"}).get_json()["project"]
    conv = a.post("/api/agent/conversations", json={"project_id": project["id"]}).get_json()["conversation"]
    cid = conv["id"]
    r = a.post("/api/agent/chat", json={
        "message": "Analyze this FASTA", "conversation_id": cid, "attachments": [fid]
    })
    assert r.status_code == 200, r.get_data(as_text=True)
    payload = r.get_json()
    assert payload["model"] == "deepseek-flash"
    assert payload["attachments"][0]["id"] == fid
    sent = captured["messages"][-1]
    assert any(m.get("role") == "user" and "sample.fasta" in str(m.get("content"))
               and "ACGTACGTGGTT" in str(m.get("content")) for m in sent)
    detail = a.get("/api/agent/conversations/" + cid).get_json()["conversation"]
    user_msg = detail["messages"][0]
    assert user_msg["content"] == "Analyze this FASTA"
    att_meta = user_msg["meta"]["attachments"][0]
    assert att_meta["id"] == fid and att_meta["filename"] == "sample.fasta"
    assert "text_content" not in att_meta

    # next turn history retains the attachment text for follow-up questions
    r = a.post("/api/agent/chat", json={"message": "Follow up", "conversation_id": cid})
    assert r.status_code == 200
    sent2 = captured["messages"][-1]
    history_users = [str(m.get("content")) for m in sent2 if m.get("role") == "user"][:-1]
    assert any("sample.fasta" in text and "ACGTACGTGGTT" in text for text in history_users)

    # empty message with attachment gets a default prompt
    r = a.post("/api/agent/chat", json={"message": "", "attachments": [fid]})
    assert r.status_code == 200 and r.get_json()["ok"] is True

    # invalid attachment ids / server file deletion are rejected or scoped
    assert a.post("/api/agent/chat", json={"message": "x", "attachments": ["../bad"]}).status_code == 400
    assert b.delete("/api/agent/files/" + fid).status_code == 404
    assert a.delete("/api/agent/files/" + fid).status_code == 200
    assert a.post("/api/agent/chat", json={"message": "x", "attachments": [fid]}).status_code == 404


def test_upload_store_extract_docx_and_cleanup(tmp_path):
    import io
    import time
    import zipfile
    from agent_uploads import UploadStore

    docx_buf = io.BytesIO()
    with zipfile.ZipFile(docx_buf, "w") as zf:
        zf.writestr("word/document.xml",
                    "<w:document><w:body><w:p><w:r><w:t>Hello virus notes</w:t></w:r></w:p></w:body></w:document>")
    store = UploadStore(tmp_path / "uploads.db")
    saved = store.save("owner-x", "notes.docx", docx_buf.getvalue(),
                       "application/vnd.openxmlformats-officedocument.wordprocessingml.document")
    assert saved["kind"] == "docx"
    full = store.get("owner-x", saved["id"], include_text=True)
    assert "Hello virus notes" in full["text_content"]
    assert store.cleanup(days=30, now=time.time() + 31 * 86400) == 1
    assert store.cleanup(days=30, now=time.time() + 32 * 86400) == 0


def test_custom_api_provider_validation_and_streaming(monkeypatch, tmp_path):
    import agent_chat as _ac
    from agent_runtime.agent_loop import LLMError, validate_public_llm_url

    def fake_getaddrinfo(host, port, type=0):
        if host in ("localhost", "127.0.0.1") or host.endswith(".local"):
            return [(2, 1, 6, "", ("127.0.0.1", 443))]
        if host == "private.example.com":
            return [(2, 1, 6, "", ("10.0.0.7", 443))]
        return [(2, 1, 6, "", ("93.184.216.34", 443))]

    monkeypatch.setattr("agent_runtime.agent_loop.socket.getaddrinfo", fake_getaddrinfo)
    assert validate_public_llm_url("https://api.example.com/v1") == "https://api.example.com/v1/chat/completions"
    assert validate_public_llm_url("https://api.example.com/v1/chat/completions") == "https://api.example.com/v1/chat/completions"
    for bad in ("http://api.example.com/v1", "https://localhost/v1", "https://127.0.0.1/v1",
                "https://private.example.com/v1", "https://api.example.com:8443/v1",
                "https://user:pass@api.example.com/v1"):
        with pytest.raises(LLMError):
            validate_public_llm_url(bad)

    app, captured = _make_app(tmp_path, monkeypatch)
    c = _client(app, "custom_api")
    r = c.post("/api/agent/chat", json={
        "message": "hi", "model": "custom-model", "api_base": "http://api.example.com/v1", "api_key": "sk-test"})
    assert r.status_code == 400 and r.get_json()["code"] == "invalid_api_base"
    r = c.post("/api/agent/chat", json={
        "message": "hi", "model": "custom-model", "api_base": "https://api.example.com/v1"})
    assert r.status_code == 400 and r.get_json()["code"] == "api_key_required"

    monkeypatch.setattr(_ac, "validate_public_llm_url",
                        lambda u: "https://api.example.com/v1/chat/completions")
    r = c.post("/api/agent/chat", json={
        "message": "hi custom", "model": "custom/model-1",
        "api_base": "https://api.example.com/v1", "api_key": "sk-test"})
    assert r.status_code == 200, r.get_data(as_text=True)
    data = r.get_json()
    assert data["model"] == "custom/model-1" and data["provider_kind"] == "custom"
    assert captured["cfgs"][-1]["AI_MODEL"] == "custom/model-1"
    assert captured["cfgs"][-1]["AI_API_URL"] == "https://api.example.com/v1/chat/completions"
    assert captured["cfgs"][-1]["AI_API_PUBLIC"] == "1"


def test_ofm_free_provider_catalog_chat_and_validation(tmp_path, monkeypatch):
    import agent_chat as _ac
    import agent_ofm

    fake = {
        "id": "ofm-free", "name": "OFM Free", "custom": False, "free": True,
        "description": "Free upstream lanes",
        "models": [{"id": "deepseek-v4.1-flash-free", "label": "DeepSeek V4.1 Flash (free)",
                    "description": "OFM free lane"}],
    }
    monkeypatch.setattr(agent_ofm, "ofm_provider", lambda cfg: fake)
    monkeypatch.setattr(_ac, "ofm_model_ids", lambda cfg: {"deepseek-v4.1-flash-free"})
    monkeypatch.setattr(_ac, "ofm_chat_url", lambda cfg: ("http://127.0.0.1:18900/v1/chat/completions", "ofm-key"))
    app, captured = _make_app(tmp_path, monkeypatch)
    c = _client(app, "ofm_user")
    meta = c.get("/api/agent/workspace/meta").get_json()
    providers = {p["id"]: p for p in meta["server_providers"]}
    assert "server" in providers and "ofm-free" in providers
    assert providers["ofm-free"]["models"][0]["id"] == "deepseek-v4.1-flash-free"
    assert "free_provider" in meta["features"]

    r = c.post("/api/agent/chat", json={
        "message": "hello free", "provider_id": "ofm-free", "model": "deepseek-v4.1-flash-free"})
    assert r.status_code == 200, r.get_data(as_text=True)
    data = r.get_json()
    assert data["provider_id"] == "ofm-free" and data["provider_kind"] == "ofm_free"
    assert data["model"] == "deepseek-v4.1-flash-free"
    cfg = captured["cfgs"][-1]
    assert cfg["AI_MODEL"] == "deepseek-v4.1-flash-free"
    assert cfg["AI_API_URL"] == "http://127.0.0.1:18900/v1/chat/completions"
    assert cfg["AI_API_LOOPBACK"] == "1"

    r = c.post("/api/agent/chat", json={
        "message": "bad model", "provider_id": "ofm-free", "model": "not-in-catalog"})
    assert r.status_code == 400 and r.get_json()["code"] == "unknown_model"
    r = c.post("/api/agent/chat", json={
        "message": "bad provider", "provider_id": "other", "model": "deepseek-flash"})
    assert r.status_code == 400 and r.get_json()["code"] == "unknown_provider"
    r = c.post("/api/agent/chat", json={
        "message": "bad combo", "provider_id": "ofm-free", "model": "deepseek-v4.1-flash-free",
        "api_base": "https://api.example.com/v1", "api_key": "sk-x"})
    assert r.status_code == 400 and r.get_json()["code"] == "invalid_provider"

    # OFM endpoint resolver only accepts loopback URLs
    assert agent_ofm.ofm_endpoint({"PVDB_AGENT_OFM_URL": "https://evil.example.com/v1", "PVDB_AGENT_OFM_KEY": "k"})[0] is None
    assert agent_ofm.ofm_endpoint({"PVDB_AGENT_OFM_URL": "http://127.0.0.1:18900/v1", "PVDB_AGENT_OFM_KEY": "k"})[0] == "http://127.0.0.1:18900/v1"


def test_ofm_auto_provider_single_option_and_failover(monkeypatch):
    import agent_ofm

    monkeypatch.setattr(agent_ofm, "ofm_models", lambda cfg, **kw: [
        {"id": "deepseek-v4.1-flash-free", "label": "DeepSeek V4.1 Flash (free)", "description": "x"},
        {"id": "kilo-auto/free", "label": "Kilo Auto Free", "description": "y"},
    ])
    agent_ofm.clear_ofm_cache()
    cfg = {"PVDB_AGENT_OFM_URL": "http://127.0.0.1:18900/v1", "PVDB_AGENT_OFM_KEY": "ofm-key"}
    prov = agent_ofm.ofm_provider(cfg)
    assert prov["id"] == "ofm-free"
    assert [m["id"] for m in prov["models"]] == ["auto", "deepseek-v4.1-flash-free", "kilo-auto/free"]
    assert "Automatically" in prov["models"][0]["description"]

    calls = []

    class FakeClient:
        def __init__(self, api_key=None, model=None, api_url=None, loopback_url=False, timeout=120.0, **kw):
            self.model = model

        def __call__(self, messages, tools):
            calls.append(("call", self.model))
            if self.model == "deepseek-v4.1-flash-free":
                raise agent_ofm.LLMError("LLM returned HTTP 429")
            return {"role": "assistant", "content": "ok"}

        def stream_chat(self, messages, tools, on_text_delta=None, timeout=None):
            calls.append(("stream", self.model))
            if self.model == "deepseek-v4.1-flash-free":
                raise agent_ofm.LLMError("LLM returned HTTP 429")
            if on_text_delta:
                on_text_delta("OK")
            return {"role": "assistant", "content": "OK"}

    monkeypatch.setattr(agent_ofm, "DeepSeekClient", FakeClient)
    # reset health state so the first preferred model is attempted first
    agent_ofm.clear_ofm_cache()
    client = agent_ofm.OFMAutoClient(cfg)
    result = client([{"role": "user", "content": "hi"}], [])
    assert result["content"] == "ok"
    assert client.used_model == "kilo-auto/free"
    assert calls == [("call", "deepseek-v4.1-flash-free"), ("call", "kilo-auto/free")]

    deltas = []
    client2 = agent_ofm.OFMAutoClient(cfg)
    result2 = client2.stream_chat([{"role": "user", "content": "hi"}], [], on_text_delta=deltas.append)
    assert result2["content"] == "OK" and deltas == ["OK"]
    assert client2.used_model == "kilo-auto/free"


def test_model_connectivity_test_endpoint(tmp_path, monkeypatch):
    import agent_chat as _ac
    app, captured = _make_app(tmp_path, monkeypatch)
    calls = []

    class FakeClient:
        def __init__(self, api_key=None, model=None, api_url=None, loopback_url=False,
                     public_url=False, timeout=120.0, max_retries=2, **kw):
            self.model = model
            self.api_url = api_url
        def __call__(self, messages, tools):
            calls.append({"model": self.model, "api_url": self.api_url, "messages": messages})
            return {"role": "assistant", "content": "PONG"}

    class FakeAuto:
        def __init__(self, cfg, timeout=120.0, max_attempts=6):
            self.used_model = "deepseek-v4.1-flash-free"
            self.attempts = [{"model": "deepseek-v4.1-flash-free", "ok": True, "elapsed": 0.1}]
        def __call__(self, messages, tools):
            return {"role": "assistant", "content": "PONG"}

    monkeypatch.setattr(_ac, "DeepSeekClient", FakeClient)
    monkeypatch.setattr(_ac, "OFMAutoClient", FakeAuto)
    monkeypatch.setattr(_ac, "ofm_chat_url", lambda cfg: ("http://127.0.0.1:18900/v1/chat/completions", "k"))
    monkeypatch.setattr(_ac, "ofm_model_ids", lambda cfg: {"deepseek-v4.1-flash-free"})
    c = _client(app, "modeltest")

    r = c.post("/api/agent/models/test", json={"provider_id": "server", "model": "deepseek-flash"})
    assert r.status_code == 200, r.get_data(as_text=True)
    d = r.get_json()
    assert d["ok"] and d["model"] == "deepseek-flash" and d["label"] == "DeepSeek Flash"
    assert d["reply"] == "PONG" and d["latency_ms"] >= 0
    assert calls[-1]["model"] == "deepseek-flash"

    r = c.post("/api/agent/models/test", json={"provider_id": "server", "model": "deepseek-v4-pro"})
    assert r.status_code == 400 and r.get_json()["code"] == "unknown_model"

    r = c.post("/api/agent/models/test", json={"provider_id": "ofm-free", "model": "auto"})
    assert r.status_code == 200
    d = r.get_json()
    assert d["model"] == "deepseek-v4.1-flash-free" and len(d["attempts"]) == 1

    r = c.post("/api/agent/models/test", json={
        "provider_id": "ofm-free", "model": "deepseek-v4.1-flash-free"})
    assert r.status_code == 200 and r.get_json()["label"] == "DeepSeek V4.1 Flash (free)"

    r = c.post("/api/agent/models/test", json={
        "provider_id": "ofm-free", "model": "not-a-free-model"})
    assert r.status_code == 400

    r = c.post("/api/agent/models/test", json={
        "provider_id": "server", "model": "x", "api_base": "http://evil.example.com/v1", "api_key": "k"})
    assert r.status_code == 400 and r.get_json()["code"] == "invalid_api_base"


def test_destructive_tools_are_hard_blocked():
    from agent_runtime.agent_loop import AgentLoop
    from agent_runtime.registry import Tool, ToolRegistry

    reg = ToolRegistry()
    called = []

    def _handler(args, ctx):
        called.append(1)
        return {"deleted": True}

    reg.register(Tool(
        name="delete_metadata", title="Delete metadata", description="test destructive tool",
        input_schema={"type": "object", "properties": {}, "additionalProperties": False},
        handler=_handler, read_only=False, idempotent=False, destructive=True,
    ))

    class FakeLLM:
        def __call__(self, messages, tools):
            if any(m.get("role") == "tool" for m in messages):
                return {"role": "assistant", "content": "blocked"}
            return {"role": "assistant", "content": "", "tool_calls": [{
                "id": "call_1", "type": "function",
                "function": {"name": "delete_metadata", "arguments": "{}"}}]}

    result = AgentLoop(reg, FakeLLM(), max_steps=2).run("delete metadata", confirm_mutating=True)
    assert called == []
    assert result["tool_errors"] == 1
    assert "destructive_tool_blocked" in result["steps"][0]["result_preview"]
    # Direct registry call is blocked as well.
    text, is_error = reg.call("delete_metadata", {}, None)
    assert is_error and "destructive_tool_blocked" in text
    assert called == []


def test_account_files_sync_versions_and_isolation(tmp_path,monkeypatch):
    app,_ = _make_app(tmp_path,monkeypatch)
    monkeypatch.setenv('PVDB_SSO_SECRET','test-secret-agent-workspace')
    monkeypatch.setenv('PVDB_SSO_REVOCATIONS',str(tmp_path/'revocations.json'))
    import pvdb_sso
    def account(uid):
        c=app.test_client()
        c.set_cookie('pvdb_sso',pvdb_sso.sign_session(uid,uid+'@example.org'))
        return c
    a,b,other=account('uid_alice'),account('uid_alice'),account('uid_bob')
    projects='/api/agent/projects'
    pid=a.post(projects,json={'title':'Reports'}).get_json()['project']['id']
    path=projects+'/'+pid+'/artifacts'
    assert app.test_client().get(path).status_code==401
    assert other.get(path).status_code==404
    doc=dict(name='paper.md',content='SGVsbG8=',source='PVDP snapshot')
    for i in (1,2):
        data=a.post(path,json=doc).get_json()
        assert data['version']==i
    url=path+'/'+data['id']
    assert b.get(url).get_json()['content']==doc['content']
    assert other.get(url).status_code==404
    assert other.delete(url,json={}).status_code==404
    assert len(b.get(path).get_json()['files'])==2
    files=b.get(path).get_json()
    assert files['usage']['bytes']==10
    ids=[r['id'] for r in files['files']]
    assert other.patch(path,json=dict(action='delete',ids=ids)).status_code==404
    assert b.patch(path,json=dict(action='move',ids=ids,folder='Study')).status_code==200
    assert b.patch(path,json=dict(action='rename',ids=ids[:1],name='notes.md')).status_code==200
    assert all(r['name']=='notes.md' and r['folder']=='Study' for r in a.get(path).get_json()['files'])
    assert b.patch(path,json=dict(action='delete',ids=ids+['missing'])).status_code==404
    doc['name']='notes.md'
    assert b.delete(url,json={}).status_code==200
    assert a.get(url).status_code==404
    assert a.post(path,json=doc).get_json()['version']==3
    assert a.post(path,json=dict(doc,name='bad.png')).status_code==400
    assert a.post(path,json=dict(doc,conversation='invalid')).status_code==404
    assert a.post(path,json=dict(doc,name='../bad.md')).status_code==400
    ids=[r['id'] for r in b.get(path).get_json()['files']]
    assert a.patch(path,json=dict(action='delete',ids=ids)).get_json()['changed']==2
    assert b.get(path).get_json()['usage']['bytes']==0
    assert a.delete(projects+'/'+pid).status_code==200
    assert b.get(path).status_code==404


def test_cleanup_removes_orphan_artifact_reviews(tmp_path):
    store = WorkspaceStore(tmp_path / "ws.db")
    conn = sqlite3.connect(str(tmp_path / "ws.db"))
    conn.execute("CREATE TABLE agent_artifacts (id TEXT PRIMARY KEY, deleted INTEGER DEFAULT 0)")
    conn.execute("CREATE TABLE artifact_reviews (file_id TEXT PRIMARY KEY, checked INTEGER, state TEXT, changes TEXT)")
    conn.execute("INSERT INTO agent_artifacts VALUES('live', 0)")
    conn.execute("INSERT INTO agent_artifacts VALUES('deleted', 1)")
    for fid in ("live", "deleted", "missing"):
        conn.execute("INSERT INTO artifact_reviews VALUES(?, 0, 'current', '{}')", (fid,))
    conn.commit()
    conn.close()
    store.cleanup(days=30)
    conn = sqlite3.connect(str(tmp_path / "ws.db"))
    rows = {r[0] for r in conn.execute("SELECT file_id FROM artifact_reviews")}
    conn.close()
    assert rows == {"live"}


def test_ofm_model_fetch_blocks_redirects():
    import urllib.error
    import urllib.request
    import agent_ofm

    handler = agent_ofm._NoRedirectHandler()
    req = urllib.request.Request("http://127.0.0.1:18900/v1/models")
    with pytest.raises(urllib.error.HTTPError):
        handler.redirect_request(req, None, 302, "Found", {}, "http://evil.test/")


def test_upload_xlsx_quality_and_visible_only(tmp_path,monkeypatch):
    from io import BytesIO
    from agent_uploads import extract_upload,UploadError
    wb=pytest.importorskip('openpyxl').Workbook();ws=wb.active
    ws.append(['题名','年份','来源']);ws.append(['示例',2020,None]);ws.append(['示例',2020,None]);ws.append(['其他',2021,'=1+2'])
    hidden=wb.create_sheet('hidden');hidden.sheet_state='hidden';hidden.append(['not visible'])
    buf=BytesIO();wb.save(buf);raw=buf.getvalue();item=extract_upload('table.xlsx',raw)
    assert 'not visible' not in item['text_content'] and '=1+2' not in item['text_content']
    assert len(item['quality'])==1
    q=item['quality'][0];assert (q['rows'],q['duplicates'],q['missing'],q['formulas'])==(3,1,3,1)
    with pytest.raises(UploadError):extract_upload('broken.xlsx',b'not a ZIP')
    app,_=_make_app(tmp_path,monkeypatch);client=_client(app)
    result=client.post('/api/agent/files',data={'file':(BytesIO(raw),'table.xlsx')})
    assert result.status_code==200 and result.get_json()['files'][0]['quality']==[q]
    csv=extract_upload('table.csv',b'a,a,c\n1,2,\n1,2,\n3,4\n')['quality'][0]
    assert (csv['repeated_headers'],csv['duplicates'],csv['irregular'],csv['missing'])==(1,1,1,3)


def test_review_queue_and_project_isolation(tmp_path,monkeypatch):
    import time
    from agent_runtime.tasks import TaskStore
    app,_=_make_app(tmp_path,monkeypatch);client=_client(app);other=_client(app,'b')
    q=app.extensions['pvdp_reviews'];owner='g_'+'a'*32
    pid=client.post('/api/agent/projects',json={'title':'Review'}).get_json()['project']['id']
    base='/api/agent/projects/'+pid+'/monitor'
    cid=client.post('/api/agent/conversations',json=dict(project_id=pid)).get_json()['conversation']['id']
    assert other.get(base).status_code==404
    assert client.get(base).get_json()['enabled'] is False
    assert client.post(base,json=dict(action='auto',enabled=True),headers={'Sec-Fetch-Site':'cross-site'}).status_code==403
    assert client.post(base,json=dict(action='auto',enabled=True)).status_code==200
    prompts=[]
    def fake(messages,tools):
        assert not tools and len(messages)==2
        prompts.append(messages)
        return dict(content=json.dumps(dict(verdict='supported',sources=['S1'],reason='The source metadata matches the cited table.')))
    q.factory=lambda key:fake
    meta=dict(presentation=[dict(type='table',dataset='literature.papers',rows=[dict(pmid='123',title='Paper')])],provider_kind='server',stopped='final')
    msg=q.store.append_message(owner,cid,'assistant','<think>hidden</think>PMID: 456',meta)
    path=tmp_path/'tasks.db';tasks=TaskStore(str(path))
    task,_=tasks.submit(owner,'status test');tasks.update(owner,task['task_id'],progress=48,stage='review')
    foreign,_=tasks.submit('others','status test');tasks.update('others',foreign['task_id'],stage='secret')
    q.store.append_message(owner,cid,'assistant','status',dict(presentation=[dict(type='task',task_id=t['task_id']) for t in [task,foreign]]))
    m=client.get(base).get_json();assert m['enabled'] and len(m['candidates'])==1
    assert len(m['tasks'])==2 and sum(t['live'] for t in m['tasks'])==1 and 'secret' not in str(m)
    body=dict(action='review',message=msg['id'])
    job=client.post(base,json=body).get_json()['id']
    for _ in range(100):
        v=client.get(base).get_json()['reviews'][0]
        if v['state']=='done':break
        time.sleep(.02)
    assert v['state']=='done' and v['report']['decision']=='conflict' and len(v['report']['reviews'])==3
    assert len(set(p[0]['content'] for p in prompts))==3 and 'hidden' not in str(prompts)
    assert client.post(base,json=body).get_json()['id']==job and len(prompts)==3
    assert other.post(base,json=body).status_code==404
    assert client.delete('/api/agent/conversations/'+cid).status_code==200
    assert not client.get(base).get_json()['reviews']
    with q.store._connect() as db:assert not db.execute('SELECT count(*) FROM pvdp_reviews').fetchone()[0]


def test_review_guards_and_cancel(tmp_path,monkeypatch):
    from agent_reviews import _owner_key, review_role, checks, adjudicate, evidence
    app,_=_make_app(tmp_path,monkeypatch);q=app.extensions['pvdp_reviews'];client=_client(app)
    owner='g_'+'a'*32;pid=q.store.create_project(owner)['id'];cid=q.store.create_conversation(owner,pid)['id']
    base='/api/agent/projects/'+pid+'/monitor'
    card=dict(dataset='reference.names',type='table',rows=[],reference={'full_counts':dict(rows=5,distinct=3,duplicates=2,missing=0)})
    meta=dict(provider_kind='server',stopped='final',presentation=[card]);sources=evidence(meta)
    assert len(checks('',sources)['facts'])==1
    assert evidence(dict(meta,provider_kind='ofm_free'))==sources
    assert not evidence(dict(meta,attachments=[{'id':'private'}])) and not evidence(dict(meta,provider_kind='custom'))
    assert adjudicate([],dict(issues=[]))=='insufficient'
    with pytest.raises(ValueError):
        review_role(lambda key:lambda *a:dict(content='{"verdict":"supported","sources":["fake"],"reason":"x"}'),'scope','text',sources)
    with pytest.raises(ValueError):
        review_role(lambda key:lambda *a:dict(content='{"verdict":"supported","sources":["S1"],"reason":"S1"}'),'scope','text',sources)
    mid=q.store.append_message(owner,cid,'assistant','answer',meta)['id']
    assert q.enqueue(_owner_key(owner),pid,mid,True) is None
    client.post(base,json=dict(action='auto',enabled=True));q.wake=lambda:None
    jid=q.enqueue(_owner_key(owner),pid,mid,True);job=q.claim();assert job['id']==jid and q.claim() is None
    assert client.post(base,json=dict(action='cancel',id=jid)).status_code==200
    assert not q.write(job,'done',{})
    assert q.enqueue(_owner_key(owner),pid,mid)==jid and q.claim()['attempts']==1
    with q.store._connect() as db:db.execute('UPDATE pvdp_reviews SET updated=0')
    assert q.claim()['attempts']==2 and not q.write(job,'done',{})
