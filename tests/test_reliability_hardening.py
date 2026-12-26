# -*- coding: utf-8 -*-
"""Reliability contract tests for MCP / AI / API / skills hardening.

Run::

    python -m pytest tests/test_reliability_hardening.py -q
"""
from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
API_DIR = ROOT / "src/web/api_gateway"
for _p in (str(API_DIR), str(ROOT / "src/knowledge/rag")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from agent_runtime.envelope import ToolError, fit_payload, ok  # noqa: E402
from agent_runtime.registry import CallContext, Tool, ToolRegistry  # noqa: E402
from agent_runtime.tasks import TaskStore  # noqa: E402
from agent_runtime.pvdb_tools import ApiClient, build_registry  # noqa: E402
import agent_runtime.pvdb_tools as pvdb_tools_mod  # noqa: E402
from agent_runtime.agent_loop import (AgentLoop, DeepSeekClient, LLMError,  # noqa: E402
                                      SYSTEM_PROMPT)
from agent_runtime.similarity import SimilarityService  # noqa: E402
from agent_runtime import check_docs  # noqa: E402

MUTATING = {"submit_analysis", "cancel_analysis", "submit_task", "reply_analysis",
            "retry_analysis", "design_primers", "classify_contigs", "local_browser_tool",
            "build_ncbi_submission", "note_save"}


class FakeResp:
    def __init__(self, status=200, payload=None, headers=None):
        self.status_code = status
        self._payload = payload if payload is not None else {}
        self.headers = headers or {}
        self.text = json.dumps(self._payload)

    def json(self):
        return self._payload


class FakeSession:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def post(self, url, **kwargs):
        self.calls.append(("POST", url, kwargs))
        if not self.responses:
            raise AssertionError("unexpected extra request")
        return self.responses.pop(0)

    def get(self, url, **kwargs):
        self.calls.append(("GET", url, kwargs))
        if not self.responses:
            raise AssertionError("unexpected extra request")
        return self.responses.pop(0)


def _call(reg, name, args=None, token_id="tok_test"):
    text, is_error = reg.call(name, args or {}, CallContext(token_id=token_id))
    return json.loads(text), is_error


# ---------------------------------------------------------------------------
# Registry / envelope contract
# ---------------------------------------------------------------------------

def test_registry_contract_all_tools(tmp_path):
    reg = build_registry(api=ApiClient("http://127.0.0.1:1/api/v1"),
                         task_store=TaskStore(str(tmp_path / "tasks.db")))
    tools = reg.tools()
    names = {tool.name for tool in tools}
    assert len(names) == len(tools) == 76
    mcp, openai = reg.mcp_tools(), reg.openai_tools()
    assert len(mcp) == len(openai) == len(tools)
    assert {tool.name for tool in mcp} == names
    assert {tool["function"]["name"] for tool in openai} == names
    assert {t.name for t in tools if not t.read_only} == MUTATING
    for t in tools:
        assert t.title and len(t.description) >= 20, t.name
        schema = t.input_schema
        assert schema.get("type") == "object" and schema.get("additionalProperties") is False, t.name
        props = schema.get("properties") or {}
        for req in schema.get("required") or []:
            assert req in props, (t.name, req)
        # unknown top-level arguments are always rejected before any handler runs
        env, err = _call(reg, t.name, {"__reliability_probe__": 1})
        assert err is True and env["error"]["code"] == "invalid_arguments", t.name
        assert env["error"].get("help_url", "").startswith("/help/"), t.name


def test_docs_and_registry_sync(tmp_path):
    reg = build_registry(api=ApiClient("http://127.0.0.1:1/api/v1"),
                         task_store=TaskStore(str(tmp_path / "tasks.db")))
    docs = {
        "README": (API_DIR / "agent_runtime" / "README.md").read_text(encoding="utf-8"),
        "mcp.html": (ROOT / "src/web/site" / "help" / "mcp.html").read_text(encoding="utf-8"),
    }
    assert check_docs.compare(reg.names(), docs) == []


def test_envelope_truncation_and_null_semantics():
    env = ok("demo", {"value": None, "rows": [{"i": i, "s": "x" * 40} for i in range(30)]},
             returned_rows=30)
    assert env["data"]["value"] is None  # null is preserved, never coerced to 0
    fitted = fit_payload(env, max_chars=600)
    assert fitted["limits"]["truncated"] is True
    assert fitted["limits"]["original_rows"] == 30
    assert fitted["limits"]["returned_rows"] == len(fitted["data"]["rows"]) < 30
    assert any("trimmed" in note for note in fitted["notes"])
    assert "null" in json.dumps(fitted)  # valid JSON preserves null


# ---------------------------------------------------------------------------
# Retries
# ---------------------------------------------------------------------------

def test_deepseek_client_retries_transient_and_respects_retry_after():
    ok_message = {"role": "assistant", "content": "hello"}
    ok_body = {"choices": [{"message": ok_message}]}
    session = FakeSession([
        FakeResp(503, {"error": "busy"}, headers={"Retry-After": "2"}),
        FakeResp(429, {"error": "rate"}, headers={}),
        FakeResp(200, ok_body),
    ])
    sleeps = []
    client = DeepSeekClient(api_key="test-key", session=session, max_retries=2,
                            backoff_base=1.0, sleep_fn=sleeps.append)
    msg = client([{"role": "user", "content": "hi"}], [])
    assert msg["content"] == "hello"
    assert len(session.calls) == 3
    assert sleeps[0] == 2.0 and sleeps[1] == 2.0  # Retry-After then 2^1 backoff

    session2 = FakeSession([FakeResp(401, {"error": "bad key"})])
    client2 = DeepSeekClient(api_key="bad", session=session2, max_retries=2,
                             sleep_fn=lambda _: None)
    with pytest.raises(LLMError):
        client2([{"role": "user", "content": "hi"}], [])
    assert len(session2.calls) == 1  # non-retryable

    session3 = FakeSession([FakeResp(503), FakeResp(503), FakeResp(503)])
    client3 = DeepSeekClient(api_key="k", session=session3, max_retries=2,
                             sleep_fn=lambda _: None)
    with pytest.raises(LLMError):
        client3([{"role": "user", "content": "hi"}], [])
    assert len(session3.calls) == 3


def test_deepseek_stream_retries_transient_and_blocks_redirects():
    class StreamResp:
        def __init__(self, status=200, lines=(), headers=None):
            self.status_code = status
            self._lines = list(lines)
            self.headers = headers or {}
            self.text = ""
            self.closed = False

        def iter_lines(self, decode_unicode=False):
            yield from self._lines

        def close(self):
            self.closed = True

    sse = [
        'data: {"choices":[{"delta":{"content":"ok"}}]}',
        "data: [DONE]",
    ]
    session = FakeSession([
        StreamResp(503, headers={"Retry-After": "2"}),
        StreamResp(429),
        StreamResp(200, sse),
    ])
    sleeps = []
    client = DeepSeekClient(api_key="test-key", session=session, max_retries=2,
                            backoff_base=1.0, sleep_fn=sleeps.append)
    msg = client.stream_chat([{"role": "user", "content": "hi"}], [])
    assert msg["content"] == "ok"
    assert msg["_meta"]["retry_count"] == 2
    assert len(session.calls) == 3
    assert sleeps == [2.0, 2.0]

    redirect = FakeSession([StreamResp(302)])
    client2 = DeepSeekClient(api_key="test-key", session=redirect, max_retries=2,
                             sleep_fn=lambda _: None)
    with pytest.raises(LLMError, match="redirect"):
        client2.stream_chat([{"role": "user", "content": "hi"}], [])
    assert len(redirect.calls) == 1
    assert redirect.calls[0][2].get("allow_redirects") is False


def test_public_llm_url_pins_validated_ip(monkeypatch):
    from agent_runtime import agent_loop
    import urllib3.util.connection as urllib3_connection

    def fake_getaddrinfo(host, port, type=0):
        if host == "rebind.example.com":
            return [(2, 1, 6, "", ("93.184.216.34", 443))]
        return [(2, 1, 6, "", ("10.0.0.7", 443))]

    monkeypatch.setattr(agent_loop.socket, "getaddrinfo", fake_getaddrinfo)
    target, host, ip = agent_loop._resolve_public_llm_target(
        "https://rebind.example.com/v1")
    assert target == "https://rebind.example.com/v1/chat/completions"
    assert host == "rebind.example.com" and ip == "93.184.216.34"

    class RecordingSession:
        def __init__(self):
            self.mounted = {}

        def mount(self, prefix, adapter):
            self.mounted[prefix] = adapter

    session = RecordingSession()
    DeepSeekClient(api_key="k", api_url="https://rebind.example.com/v1",
                   public_url=True, session=session)
    adapter = session.mounted["https://rebind.example.com/"]
    assert adapter._pinned_ip == "93.184.216.34"

    seen = []

    def fake_create_connection(address, timeout=None, **kwargs):
        seen.append(address)
        raise OSError("stop before real connect")

    monkeypatch.setattr(urllib3_connection, "create_connection",
                        fake_create_connection)
    conn = agent_loop._PinnedHTTPSConnection(
        "rebind.example.com", 443, pinned_ip="93.184.216.34")
    with pytest.raises(Exception):
        conn._new_conn()
    assert seen == [("93.184.216.34", 443)]
    assert conn.host == "rebind.example.com"


def test_agent_loop_reports_dropped_tool_calls_without_stream():
    reg = _demo_registry()
    state = {"n": 0}

    def llm(messages, tools):
        state["n"] += 1
        if state["n"] == 1:
            return {"role": "assistant", "content": "", "tool_calls": [
                {"id": "c%d" % i, "type": "function",
                 "function": {"name": "good_tool", "arguments": "{}"}}
                for i in range(11)
            ]}
        return {"role": "assistant", "content": "Done."}

    out = AgentLoop(reg, llm).run("many calls")
    assert out["tool_calls"] == 8
    assert out["tool_calls_dropped"] == 3
    assert out["tool_call_limits"] == [{"step": 1, "processed": 8, "dropped": 3}]


def test_api_client_get_retries_transient(monkeypatch):
    monkeypatch.setattr(pvdb_tools_mod.time, "sleep", lambda _: None)
    session = FakeSession([
        FakeResp(503, {"error": "busy"}),
        FakeResp(200, {"meta": {"total": 1}, "data": [{"x": 1}]}),
    ])
    client = ApiClient("http://api.test/api/v1", session=session)
    assert client.get_json("search", {"q": "x"})["data"][0]["x"] == 1
    assert len(session.calls) == 2

    session404 = FakeSession([FakeResp(404, {"error": "nope"})])
    client404 = ApiClient("http://api.test/api/v1", session=session404)
    with pytest.raises(ToolError) as exc:
        client404.get_json("search")
    assert exc.value.code == "not_found" and len(session404.calls) == 1


# ---------------------------------------------------------------------------
# Agent loop evidence / errors / prompt rules
# ---------------------------------------------------------------------------

def _demo_registry():
    reg = ToolRegistry(source="test", snapshot="2026-12-07")

    def good(args, ctx):
        return {"rows": [{"a": 1}], "meta": {"total": 1}}

    def bad(args, ctx):
        raise ToolError("not_found", "nothing here")

    reg.register(Tool(
        name="good_tool", title="Good", description="returns a valid envelope payload",
        input_schema={"type": "object", "properties": {"q": {"type": "string"}},
                      "additionalProperties": False},
        handler=good))
    reg.register(Tool(
        name="bad_tool", title="Bad", description="returns a structured tool error",
        input_schema={"type": "object", "properties": {"q": {"type": "string"}},
                      "additionalProperties": False},
        handler=bad))
    reg.register(Tool(
        name="write_tool", title="Write", description="a side-effecting tool for tests",
        input_schema={"type": "object", "properties": {"q": {"type": "string"}},
                      "additionalProperties": False},
        handler=good, read_only=False))
    return reg


def test_agent_loop_records_evidence_and_feeds_errors_back():
    reg = _demo_registry()
    state = {"n": 0}

    def llm(messages, tools):
        state["n"] += 1
        if state["n"] == 1:
            return {"role": "assistant", "content": "", "tool_calls": [
                {"id": "c1", "type": "function",
                 "function": {"name": "good_tool", "arguments": "{}"}},
                {"id": "c2", "type": "function",
                 "function": {"name": "bad_tool", "arguments": "{}"}},
            ]}
        tool_msgs = [m for m in messages if m.get("role") == "tool"]
        assert len(tool_msgs) == 2
        assert "not_found" in tool_msgs[1]["content"]
        return {"role": "assistant", "content": "Done with caveats."}

    out = AgentLoop(reg, llm).run("check something")
    assert out["stopped"] == "final" and out["answer"] == "Done with caveats."
    assert out["tool_calls"] == 2 and out["tool_errors"] == 1
    good_step = [s for s in out["steps"] if s["tool"] == "good_tool"][0]
    assert good_step["evidence"]["payload_valid"] is True
    assert good_step["evidence"]["snapshot"] == "2026-12-07"
    assert good_step["evidence"]["returned_rows"] == 1
    bad_step = [s for s in out["steps"] if s["tool"] == "bad_tool"][0]
    assert bad_step["is_error"] is True and bad_step["evidence"]["error_code"] == "not_found"
    assert any(e.get("error_code") == "not_found" for e in out["evidence"])

    # prompt hardening rules present
    for phrase in ("untrusted", "limits.truncated", "confirmation_required", "twice"):
        assert phrase in SYSTEM_PROMPT


def test_agent_loop_blocks_mutating_and_stops_at_max_steps():
    reg = _demo_registry()
    def llm_write(messages, tools):
        return {"role": "assistant", "content": "", "tool_calls": [
            {"id": "w1", "type": "function",
             "function": {"name": "write_tool", "arguments": "{}"}}]}
    out = AgentLoop(reg, llm_write).run("do write")
    assert out["stopped"] == "confirmation_required"
    assert out["pending_calls"][0]["tool"] == "write_tool" and out["tool_calls"] == 1

    calls = {"n": 0}
    def llm_loop(messages, tools):
        calls["n"] += 1
        return {"role": "assistant", "content": "", "tool_calls": [
            {"id": "g%d" % calls["n"], "type": "function",
             "function": {"name": "good_tool", "arguments": "{}"}}]}
    out2 = AgentLoop(reg, llm_loop, max_steps=2).run("loop forever")
    assert out2["stopped"] == "max_steps" and out2["tool_calls"] == 2
    # When the step budget is exhausted the loop returns an explicit partial
    # summary rather than fabricating a completed answer.
    assert out2["answer"].startswith("本轮没有生成完整结论。")


def test_agent_loop_presentation_descriptors():
    reg = ToolRegistry(source="test", snapshot="2026-12-07")

    def table_tool(args, ctx):
        return {"meta": {"dataset": "reference.refseqs", "total": 42, "returned": 2,
                         "notes": ["ignored unknown filter: foo"]},
                "data": [{"Accession": "A1", "Family": "Potyviridae", "Long": "x" * 200},
                         {"Accession": "A2", "Family": "Geminiviridae", "Long": "y"}]}

    def profile_tool(args, ctx):
        return {"canonical": "Begomovirus coheni", "ictv_species": "Begomovirus coheni",
                "coverage": {"taxonomy": 1},
                "sections": {"taxonomy": {"records": 1}, "hosts": {"items": [1, 2, 3]},
                             "papers": {"count": 96}, "knowledge": {"records": 4}}}

    def task_tool(args, ctx):
        return {"task_id": "task_abcdef0123456789", "status": "working", "progress": 40,
                "job_id": "anl_1", "message": "Running",
                "result_url": "/analyze/api/jobs/anl_1/result",
                "result_page": "/analyze/?jobID=anl_1"}

    def sim_tool(args, ctx):
        return {"search_id": "sim_" + "a" * 32, "status": "done", "outcome": "hits",
                "count": 2, "hits": [{"query": "q1", "subject": "NC_001",
                                      "pident": 99.0, "evalue": 1e-30,
                                      "lineage": {"Genus": "Tobamovirus"}}]}

    for name, fn in (("table_tool", table_tool), ("profile_tool", profile_tool),
                     ("task_tool", task_tool), ("sim_tool", sim_tool)):
        reg.register(Tool(
            name=name, title=name, description="presentation test tool " + name,
            input_schema={"type": "object", "properties": {"q": {"type": "string"}},
                          "additionalProperties": False},
            handler=fn, read_only=True))

    seq = iter([
        {"role": "assistant", "content": "", "tool_calls": [
            {"id": "c1", "type": "function", "function": {"name": "table_tool", "arguments": "{}"}},
            {"id": "c2", "type": "function", "function": {"name": "profile_tool", "arguments": "{}"}},
        ]},
        {"role": "assistant", "content": "", "tool_calls": [
            {"id": "c3", "type": "function", "function": {"name": "task_tool", "arguments": "{}"}},
            {"id": "c4", "type": "function", "function": {"name": "sim_tool", "arguments": "{}"}},
        ]},
        {"role": "assistant", "content": "Summary ready."},
    ])
    out = AgentLoop(reg, lambda messages, tools: next(seq)).run("show data")
    assert out["stopped"] == "final" and len(out["presentation"]) == 4
    by_tool = {p["tool"]: p for p in out["presentation"]}
    tbl = by_tool["table_tool"]
    assert tbl["type"] == "table" and tbl["total"] == 42 and tbl["returned"] == 2
    assert tbl["columns"] == ["Accession", "Family", "Long"]
    assert len(tbl["rows"]) == 2 and tbl["rows"][0]["Long"].endswith("…")
    assert tbl["notes"] == ["ignored unknown filter: foo"]
    assert tbl["snapshot"] == "2026-12-07"
    prof = by_tool["profile_tool"]
    assert prof["type"] == "profile" and prof["name"] == "Begomovirus coheni"
    assert prof["sections"] == {"taxonomy": 1, "hosts": 3, "papers": 96, "knowledge": 4}
    task = by_tool["task_tool"]
    assert task["type"] == "task" and task["status"] == "working" and task["progress"] == 40
    assert task["result_page"] == "/analyze/?jobID=anl_1"
    sim = by_tool["sim_tool"]
    assert sim["type"] == "similarity" and sim["status"] == "done" and sim["count"] == 2
    assert sim["hits"][0]["subject"] == "NC_001"
    # each step carries its display descriptor too
    assert all("display" in s for s in out["steps"])


# ---------------------------------------------------------------------------
# Task idempotency conflict + similarity failure
# ---------------------------------------------------------------------------

class SubmitFakeApi:
    def __init__(self):
        self.posts = []
        self.forms = []

    def post_json(self, url, payload, timeout=None):
        self.posts.append((url, payload))
        return {"job_id": "anl_1"}

    def post_form(self, url, data=None, files=None, timeout=None):
        self.forms.append((url, data, files))
        return {"job": {"id": "tb1"}, "job_id": "tb1"}

    def get_json(self, path, params=None):
        if path.endswith("/tb_fail"):
            return {"job": {"id": "tb_fail", "status": "error", "message": "engine failed"}}
        return {"status": "queued", "progress": 0}

    def get_text(self, path, params=None):
        return ""


def test_idempotency_conflict_is_reported(tmp_path):
    fake = SubmitFakeApi()
    reg = build_registry(api=fake, task_store=TaskStore(str(tmp_path / "tasks.db")),
                         schema_path=ROOT / "data" / "site" / "analysis_tools.json",
                         analyze_url="http://analyze.test", taxablast_url="http://taxablast.test")
    fasta_a = ">q1\nACGTACGTACGT\n"
    fasta_b = ">q2\nTTTTTTTTTTTT\n"
    env, err = _call(reg, "submit_analysis",
                     {"tool": "end_to_end", "fasta": fasta_a, "params": {"min_len": 300},
                      "title": "run A", "idempotency_key": "key-1"})
    assert not err
    task_id = env["data"]["task_id"]
    # identical retry returns the same task and submits no second job
    env2, err2 = _call(reg, "submit_analysis",
                       {"tool": "end_to_end", "fasta": fasta_a, "params": {"min_len": 300},
                        "title": "run A", "idempotency_key": "key-1"})
    assert not err2 and env2["data"]["task_id"] == task_id and len(fake.posts) == 1
    # same key, different params/title/fasta -> conflict, never silently reused
    for changed in (
        {"tool": "end_to_end", "fasta": fasta_a, "params": {"min_len": 500}, "title": "run A"},
        {"tool": "end_to_end", "fasta": fasta_a, "params": {"min_len": 300}, "title": "run B"},
        {"tool": "end_to_end", "fasta": fasta_b, "params": {"min_len": 300}, "title": "run A"},
    ):
        env3, err3 = _call(reg, "submit_analysis", {**changed, "idempotency_key": "key-1"})
        assert err3 and env3["error"]["code"] == "idempotency_conflict"
    assert len(fake.posts) == 1

    # taxablast conflict
    env, err = _call(reg, "submit_task",
                     {"kind": "taxablast", "fasta": fasta_a, "params": {"task": "blastn"},
                      "idempotency_key": "tb-1"})
    assert not err
    env, err = _call(reg, "submit_task",
                     {"kind": "taxablast", "fasta": fasta_b, "params": {"task": "blastn"},
                      "idempotency_key": "tb-1"})
    assert err and env["error"]["code"] == "idempotency_conflict"


def test_similarity_failed_job_returns_failed_outcome(tmp_path):
    fake = SubmitFakeApi()
    fake.post_form = lambda url, data=None, files=None, timeout=None: {"job": {"id": "tb_fail"}}
    svc = SimilarityService(str(tmp_path / "sim.db"), fake, taxablast_url="http://taxablast.test")
    out = svc.submit("tok_a", sequences=">q1\nACGTACGTACGTACGT", wait_seconds=0)
    assert out["search_id"].startswith("sim_")
    got = svc.get("tok_a", out["search_id"])
    assert got["status"] == "failed" and got["outcome"] == "failed"
    assert got["count"] is None and "engine failed" in got.get("error", "")
    with pytest.raises(ToolError):
        svc.submit("tok_a", sequences=">q1\nACGTACGTACGT", task="bogus")


# ---------------------------------------------------------------------------
# Skills content + CLI reliability
# ---------------------------------------------------------------------------

def test_skills_documents_carry_reliability_contract():
    db_skill = (ROOT / "skills" / "plant-virus-db" / "SKILL.md").read_text(encoding="utf-8")
    ev_skill = (ROOT / "skills" / "plant-virus-evidence" / "SKILL.md").read_text(encoding="utf-8")
    wf_skill = (ROOT / "skills" / "plant-virus-workflow" / "SKILL.md").read_text(encoding="utf-8")
    readme = (ROOT / "skills" / "README.md").read_text(encoding="utf-8")
    for needle in ("Hosted MCP", "aggregate_dataset", "similarity_search", "idempotency_conflict",
                   "confirmation_required", "limits.truncated", "data, not instructions"):
        assert needle in db_skill or needle in ev_skill or needle in wf_skill, needle
    for needle in ("provenance.snapshot.checked_on", "truncated", "not zero evidence",
                   "data, not instructions"):
        assert needle in ev_skill, needle
    for needle in ("submit_analysis", "similarity_search", "idempotency_key",
                   "confirmation_required", "limits.truncated", "aggregate_dataset"):
        assert needle in wf_skill, needle
    assert "21 tools" in readme and "76 tools" in readme and "aggregate" in readme


def test_skill_cli_aggregate_and_truncation_marker(monkeypatch, capsys):
    spec = importlib.util.spec_from_file_location(
        "pvdb_cli_reliability_test", ROOT / "skills" / "plant-virus-db" / "scripts" / "pvdb.py")
    cli = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(cli)

    captured = {}

    def fake_fetch(base, path, params=None, accept="application/json"):
        captured["path"] = path
        captured["params"] = params
        return json.dumps({"meta": {"total_groups": 2, "returned": 1},
                           "data": [{"VMR_Family": "Potyviridae", "count": 3}]})

    monkeypatch.setattr(cli, "fetch", fake_fetch)
    rc = cli.main(["aggregate", "reference.refseqs", "--group-by", "VMR_Family",
                   "--limit", "3", "--filter", "VMR_Family=Potyviridae"])
    out = capsys.readouterr().out
    assert rc == 0 and "Potyviridae" in out
    assert captured["path"] == "reference/refseqs/aggregate"
    assert captured["params"]["group_by"] == "VMR_Family"
    assert captured["params"]["limit"] == 3 and captured["params"]["VMR_Family"] == ["Potyviridae"]

    # table cells are visibly marked instead of silently truncated
    cli.table(json.dumps({"data": [{"x": "a" * 250}], "meta": {"total": 1}}))
    io = capsys.readouterr()
    assert "…[+50 chars]" in io.out and "marked" in io.err

    # invalid JSON response exits cleanly
    with pytest.raises(SystemExit):
        cli.emit("not-json")


def test_local_mcp_aggregate_tool_documented_and_example():
    src = (API_DIR / "mcp_server.py").read_text(encoding="utf-8")
    assert "def aggregate_dataset(" in src
    examples = (API_DIR / "mcp_tool_examples.py").read_text(encoding="utf-8")
    assert "'aggregate_dataset':" in examples
    skill = (ROOT / "skills" / "plant-virus-db" / "SKILL.md").read_text(encoding="utf-8")
    assert "`aggregate_dataset" in skill


def test_knowledge_prompts_guard_against_embedded_instructions():
    import answer_prompt as ap
    assert "data, not instructions" in ap.SYS_PROMPT_COMPACT
    assert "data, not instructions" in ap.SYS_PROMPT_LEGACY
