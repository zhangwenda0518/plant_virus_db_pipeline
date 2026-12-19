# -*- coding: utf-8 -*-
"""Contract test: the AI Assistant exposes only Agent (no Task mode) and routes
former task intents into Agent mode."""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
JS = ROOT / "src/web/site" / "lib" / "ai-assistant.js"


def test_task_mode_removed_and_agent_mode_is_the_task_entry():
    text = JS.read_text(encoding="utf-8")
    forbidden = [
        'data-pvai="task"', "setTaskMode", "sendTask", "addPlanCard",
        "runPlan", "/api/agent/plan", "/api/agent/run", "I18N_TASK",
        "taskMode",
    ]
    for token in forbidden:
        assert token not in text, token
    required = [
        'data-pvai="agent"', "setAgentMode", "sendAgent(text, false)",
        "setAgentMode(true)", "/api/agent/chat", "confirmation_required",
        'data-pvai="mode-toggle"', "pvai-mode-menu", "closeModeMenu",
        "pvai-modes.open .pvai-mode-menu", 'aria-expanded',
        "/api/agent/chat/stream", 'data-pvai="stop"', "AbortController",
        "text-delta", "tool-start", "tool-end", "compress-start", "compress-end",
        "agentAbort", "stopAgentRequest", "finishAgentPayload",
        'data-pvai="ui-copilot"', "openUiCopilotFromAssistant", "PVDBPageCopilot",
        "ensurePageCopilot", "UI Copilot is available",
    ]
    for token in required:
        assert token in text, token
    # former task regex routing must now target Agent
    idx = text.index("RE_DATA_TASK.test(text)")
    around = text[max(0, idx - 260):idx + 260]
    assert "setAgentMode(true)" in around and "sendAgent(text, false)" in around


def test_assistant_js_syntax():
    node = shutil.which("node")
    if not node:
        return
    proc = subprocess.run([node, "--check", str(JS)], capture_output=True, text=True)
    assert proc.returncode == 0, proc.stderr
