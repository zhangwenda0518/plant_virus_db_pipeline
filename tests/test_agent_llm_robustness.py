# -*- coding: utf-8 -*-
"""LLM provider robustness tests: truncation, empty responses, token caps."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest
import requests

ROOT = Path(__file__).resolve().parents[1]
API_DIR = ROOT / "src" / "web" / "api_gateway"
if str(API_DIR) not in sys.path:
    sys.path.insert(0, str(API_DIR))

from agent_runtime.agent_loop import AgentLoop, DeepSeekClient, LLMError, LLMResponseError  # noqa: E402
from agent_runtime.registry import Tool, ToolRegistry  # noqa: E402


class _Resp:
    def __init__(self, status=200, body=None, text="", headers=None):
        self.status_code = status
        self._body = body
        self.text = text
        self.headers = headers or {}

    def json(self):
        if isinstance(self._body, Exception):
            raise self._body
        return self._body


class _Session:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def post(self, url, **kwargs):
        snapshot = dict(kwargs)
        if isinstance(snapshot.get("json"), dict):
            snapshot["json"] = dict(snapshot["json"])
        self.calls.append((url, snapshot))
        if not self.responses:
            raise AssertionError("unexpected extra LLM request")
        return self.responses.pop(0)


class _StreamResp:
    def __init__(self, lines, status=200):
        self.lines = list(lines)
        self.status_code = status
        self.closed = False

    def iter_lines(self, decode_unicode=False):
        for line in self.lines:
            yield line

    def close(self):
        self.closed = True


def _choice(content="ok", finish_reason="stop"):
    return {"choices": [{"message": {"role": "assistant", "content": content},
                         "finish_reason": finish_reason}]}


def test_deepseek_nonstream_marks_truncated_finish_reason():
    session = _Session([_Resp(200, _choice("partial answer", "length"))])
    client = DeepSeekClient(api_key="test-key", model="other-model", session=session)
    msg = client([{"role": "user", "content": "hi"}], [])
    assert msg["content"] == "partial answer"
    assert msg["_meta"]["finish_reason"] == "length"
    assert msg["_meta"]["truncated"] is True


def test_deepseek_retries_once_at_reported_max_tokens_cap():
    session = _Session([
        _Resp(400, {"error": {"message": "max_tokens is too large; must be at most 4096"}},
              text="max_tokens is too large; must be at most 4096"),
        _Resp(200, _choice("ok", "stop")),
    ])
    client = DeepSeekClient(api_key="test-key", model="other-model",
                            max_tokens=16000, max_retries=0, session=session)
    msg = client([{"role": "user", "content": "hi"}], [])
    assert msg["content"] == "ok"
    assert len(session.calls) == 2
    assert session.calls[0][1]["json"]["max_tokens"] == 16000
    assert session.calls[1][1]["json"]["max_tokens"] == 4096


def test_deepseek_clamps_known_model_cap_proactively():
    session = _Session([_Resp(200, _choice("ok", "stop"))])
    client = DeepSeekClient(api_key="test-key", model="deepseek-v3",
                            max_tokens=16000, session=session)
    client([{"role": "user", "content": "hi"}], [])
    assert session.calls[0][1]["json"]["max_tokens"] == 8192


def test_deepseek_stream_captures_finish_reason():
    sse = [
        'data: {"choices":[{"delta":{"content":"Hello"}}]}',
        'data: {"choices":[{"delta":{},"finish_reason":"length"}]}',
        "data: [DONE]",
    ]
    session = _Session([_StreamResp(sse)])
    client = DeepSeekClient(api_key="test-key", model="other-model", session=session)
    msg = client.stream_chat([{"role": "user", "content": "hi"}], [])
    assert msg["content"] == "Hello"
    assert msg["_meta"]["finish_reason"] == "length"
    assert msg["_meta"]["truncated"] is True


def _reg():
    reg = ToolRegistry()
    reg.register(Tool(
        name="ping", title="Ping", description="ping",
        input_schema={"type": "object", "properties": {}},
        handler=lambda args, ctx: {"pong": True}, read_only=True,
    ))
    return reg


def test_agent_loop_reports_truncation_flag_on_final_answer():
    def llm(messages, tools):
        return {"role": "assistant", "content": "partial answer",
                "_meta": {"finish_reason": "length", "truncated": True}}

    out = AgentLoop(_reg(), llm).run("question")
    assert out["stopped"] == "final"
    assert out["truncated"] is True
    assert out["finish_reason"] == "length"


def test_agent_loop_fails_loudly_on_empty_truncated_response():
    def llm(messages, tools):
        return {"role": "assistant", "content": "",
                "_meta": {"finish_reason": "length", "truncated": True}}

    with pytest.raises(LLMResponseError):
        AgentLoop(_reg(), llm).run("question")


def test_deepseek_retries_on_connection_error_and_reports_retry_count():
    class FlakySession:
        def __init__(self):
            self.calls = 0

        def post(self, url, **kwargs):
            self.calls += 1
            if self.calls == 1:
                raise requests.ConnectionError("timeout")
            return _Resp(200, _choice("ok", "stop"))

    session = FlakySession()
    client = DeepSeekClient(api_key="test-key", model="other-model", session=session,
                            max_retries=1, sleep_fn=lambda s: None)
    msg = client([{"role": "user", "content": "hi"}], [])
    assert msg["content"] == "ok"
    assert msg["_meta"]["retry_count"] == 1
    assert msg["_meta"]["model_params"]["model"] == "other-model"


def test_agent_loop_retries_truncated_answer_once_then_marks_or_recovers():
    state = {"calls": 0}

    def llm(messages, tools):
        state["calls"] += 1
        if state["calls"] == 1:
            return {"role": "assistant", "content": "partial answer",
                    "_meta": {"finish_reason": "length", "truncated": True}}
        assert "cut off" in str(messages[-1].get("content") or "")
        return {"role": "assistant", "content": "complete answer",
                "_meta": {"finish_reason": "stop", "truncated": False}}

    events = []
    out = AgentLoop(_reg(), llm, max_steps=4).run("question", emit=lambda e, d: events.append((e, d)))
    assert state["calls"] == 2
    assert out["answer"] == "complete answer"
    assert out["truncated"] is False
    assert any(e == "answer-reset" and d.get("reason") == "truncated_retry" for e, d in events)


def test_agent_loop_empty_non_truncated_uses_fallback_and_flags():
    out = AgentLoop(_reg(), lambda messages, tools: {"role": "assistant", "content": ""}).run("question")
    assert out["answer"]
    assert out["empty_response"] is True
    assert out["fallback_used"] is True
    assert out["verification"]["reason"] == "empty_response"


def test_deepseek_nonstream_supports_responses_api_status_shape():
    session = _Session([_Resp(200, {"status": "incomplete", "output_text": "partial"})])
    client = DeepSeekClient(api_key="test-key", model="other-model", session=session)
    msg = client([{"role": "user", "content": "hi"}], [])
    assert msg["content"] == "partial"
    assert msg["_meta"]["finish_reason"] == "incomplete"
    assert msg["_meta"]["truncated"] is True
