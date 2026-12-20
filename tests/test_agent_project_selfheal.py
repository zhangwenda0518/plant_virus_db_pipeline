# -*- coding: utf-8 -*-
"""Stale project recovery for conversation creation + cache-busted asset link."""
from __future__ import annotations

import hashlib
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
AGENT = ROOT / "src/web/site/agent"


def _js() -> str:
    return (AGENT / "agent.js").read_text(encoding="utf-8")


def _create_conversation_body() -> str:
    src = _js()
    start = src.index("  async function createConversation() {")
    end = src.index("  async function selectConversation(id) {", start)
    return src[start:end]


def test_create_conversation_recovers_from_missing_project_once():
    body = _create_conversation_body()
    assert "if (!err || err.status !== 404) throw err;" in body
    assert body.index("state.projectId = null;") < body.index("await loadProjects();")
    assert body.count("api(path, { method: 'POST'") == 2  # first attempt + single retry
    assert "if (!state.projectId) throw err;" in body
    assert body.count("await loadProjects()") == 1


def test_create_conversation_keeps_original_error_paths():
    body = _create_conversation_body()
    # Only 404 triggers recovery; other failures rethrow before touching state.
    guard = body.index("if (!err || err.status !== 404) throw err;")
    reset = body.index("state.projectId = null;")
    assert guard < reset
    retry = body.rindex("return retry.conversation;")
    assert reset < retry
    assert body.index("return data.conversation;") < guard


def test_index_references_current_agent_js_hash():
    digest = hashlib.sha256((AGENT / "agent.js").read_bytes()).hexdigest()[:12]
    html = (AGENT / "index.html").read_text(encoding="utf-8")
    refs = re.findall(r'agent\.js\?v=([0-9a-f]+)', html)
    assert refs == [digest]
