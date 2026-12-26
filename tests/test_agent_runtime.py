# -*- coding: utf-8 -*-
"""Tests for the PVDB agent runtime prototype (src/web/api_gateway/agent_runtime).

Run::

    python -m pytest tests/test_agent_runtime.py -q
"""
from __future__ import annotations

import json
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
API_DIR = ROOT / "src/web/api_gateway"
if str(API_DIR) not in sys.path:
    sys.path.insert(0, str(API_DIR))

from agent_runtime.envelope import ToolError, fail, fit_payload, ok, serialize  # noqa: E402
from agent_runtime.registry import (CallContext, Tool, ToolRegistry,  # noqa: E402
                                    SchemaError, validate_schema)
from agent_runtime.tokens import QuotaExceeded, TokenStore  # noqa: E402
from agent_runtime.tasks import TaskStore, TaskWorker  # noqa: E402
from agent_runtime.pvdb_tools import (ApiClient, build_registry,  # noqa: E402
                                       build_local_plan, load_analysis_schema)
from agent_runtime.agent_loop import AgentLoop, LLMError, DeepSeekClient  # noqa: E402
from agent_runtime.mcp_http import build_mcp_app  # noqa: E402
from agent_runtime.server import build_app  # noqa: E402
from agent_runtime import check_docs  # noqa: E402


# ---------------------------------------------------------------------------
# Fake API for unit tests
# ---------------------------------------------------------------------------

class FakeApi:
    def __init__(self):
        self.calls = []
        self.posts = []
        self.job_status = {"status": "queued", "progress": 0, "stage": "queued",
                           "message": "Queued"}
        self.job_result = {
            "ok": True, "job_id": "anl_test_1", "status": "complete",
            "summary": {"primary_query_id": "NC_001367.1", "sequences": 1},
            "manifest": {"engine_version": "1.0.0", "data_version": "2026-12-07"},
            "data_version": "2026-12-07", "engine_version": "1.0.0",
            "primary_query_id": "NC_001367.1", "sources": ["ref"],
        }

    def get_json(self, path, params=None):
        self.calls.append(("GET", path, params))
        if path == "":
            return {"modules": {"reference": {"datasets": ["reference.refseqs"]}}, "total": 1}
        if path.startswith("virus360/"):
            return {"name": path.split("/", 1)[1], "taxonomy": {"family": "Geminiviridae"}}
        if path == "reference/names":
            return {"data": [{"ICTV_Name": "Begomovirus coheni"}], "meta": {"total": 1}}
        if path == "search":
            return {"data": [{"type": "virus", "name": "TYLCV"}], "meta": {"total": 1}}
        if path == "reference/refseqs":
            return {"meta": {"total": 1, "page": 1, "page_size": 20, "pages": 1, "notes": []},
                    "data": [{"Accession": "NC_001367.1", "Species_NCBI": "Begomovirus coheni"}]}
        if path.startswith("reference/refseqs/"):
            return {"Accession": path.rsplit("/", 1)[1], "Species_NCBI": "Begomovirus coheni"}
        if path.endswith("/jobs/anl_test_1"):
            return dict(self.job_status)
        if path.endswith("/jobs/anl_test_1/result"):
            return dict(self.job_result)
        raise ToolError("not_found", "no fixture for %s" % path)

    def get_text(self, path, params=None):
        self.calls.append(("GET-TEXT", path, params))
        if path == "reference/sequence":
            return ">NC_001367.1\nACGTACGT\n"
        raise ToolError("not_found", "no fixture for %s" % path)

    def post_json(self, url, payload, timeout=None):
        self.posts.append((url, payload))
        return {"ok": True, "job_id": "anl_test_1", "status": "queued"}


def _registry(tmp_path, fake=None, token_store=None):
    fake = fake or FakeApi()
    store = TaskStore(str(tmp_path / "tasks.db"))
    reg = build_registry(api=fake, task_store=store,
                         schema_path=ROOT / "data" / "site" / "analysis_tools.json",
                         analyze_url="http://analyze.test", public_base="")
    return reg, fake, store


def _call(reg, name, args=None, token_id="tok_test"):
    text, is_error = reg.call(name, args or {}, CallContext(token_id=token_id))
    return json.loads(text), is_error


# ---------------------------------------------------------------------------
# envelope
# ---------------------------------------------------------------------------

def test_envelope_shape_and_fit():
    env = ok("demo", {"rows": [{"i": i, "text": "x" * 50} for i in range(20)]},
             returned_rows=20)
    assert env["tool"] == "demo"
    assert env["provenance"]["snapshot"]["checked_on"]
    assert env["provenance"]["retrieved_at"].endswith("Z")
    assert env["limits"] == {"returned_rows": 20, "truncated": False}
    assert env["notes"] == []
    assert fail("invalid_arguments", "bad") == {
        "error": {"code": "invalid_arguments", "message": "bad"}}

    fitted = fit_payload(env, max_chars=500)
    rows = fitted["data"]["rows"]
    assert 0 < len(rows) < 20
    assert fitted["limits"]["truncated"] is True
    assert fitted["limits"]["returned_rows"] == len(rows)
    assert len(serialize(fitted, max_chars=500)) <= 500
    # original dict is untouched
    assert len(env["data"]["rows"]) == 20


# ---------------------------------------------------------------------------
# registry schema + dispatch
# ---------------------------------------------------------------------------

def _demo_registry():
    reg = ToolRegistry(source="test", snapshot="2026-12-07")

    def echo(args, ctx):
        return {"echo": args.get("x"), "who": ctx.token_id}

    reg.register(Tool(
        name="echo_tool", title="Echo", description="echo a number",
        input_schema={"type": "object", "properties": {
            "x": {"type": "integer", "minimum": 1, "maximum": 5},
            "mode": {"type": "string", "enum": ["a", "b"]},
        }, "required": ["x"], "additionalProperties": False},
        handler=echo))

    def boom(args, ctx):
        raise ToolError("not_found", "nothing here", help_url="/help/mcp.html#tools")

    reg.register(Tool(name="boom_tool", title="Boom", description="fails",
                      input_schema={"type": "object", "properties": {},
                                    "additionalProperties": False},
                      handler=boom))
    return reg


def test_registry_validation_and_dispatch():
    reg = _demo_registry()
    env, err = _call(reg, "echo_tool", {"x": 3, "mode": "a"})
    assert err is False and env["data"] == {"echo": 3, "who": "tok_test"}
    assert env["tool"] == "echo_tool" and env["provenance"]["snapshot"]["checked_on"] == "2026-12-07"

    env, err = _call(reg, "echo_tool", {"x": 9})
    assert err is True and env["error"]["code"] == "invalid_arguments"
    env, err = _call(reg, "echo_tool", {"x": 3, "nope": 1})
    assert err is True and env["error"]["code"] == "invalid_arguments"
    env, err = _call(reg, "echo_tool", {"x": "3"})
    assert err is True and env["error"]["code"] == "invalid_arguments"
    env, err = _call(reg, "unknown_tool", {})
    assert err is True and env["error"]["code"] == "unknown_tool"
    env, err = _call(reg, "boom_tool", {})
    assert err is True and env["error"]["code"] == "not_found"
    assert env["error"]["help_url"] == "/help/mcp.html#tools"

    mcp_tools = reg.mcp_tools()
    assert {t.name for t in mcp_tools} == {"echo_tool", "boom_tool"}
    ann = mcp_tools[0].annotations
    assert ann.readOnlyHint is True
    oa = reg.openai_tools()
    assert oa[0]["type"] == "function" and oa[0]["function"]["name"] == "echo_tool"


def test_validate_schema_oneof_and_nested():
    schema = {"type": "object", "properties": {
        "seq": {"oneOf": [
            {"type": "string", "maxLength": 5},
            {"type": "array", "items": {"type": "string"}, "maxItems": 2},
        ]},
    }, "required": ["seq"], "additionalProperties": False}
    validate_schema({"seq": "ACGT"}, schema)
    validate_schema({"seq": ["A", "B"]}, schema)
    with pytest.raises(SchemaError):
        validate_schema({"seq": "ACGTTT"}, schema)
    with pytest.raises(SchemaError):
        validate_schema({"seq": ["A", "B", "C"]}, schema)


# ---------------------------------------------------------------------------
# tokens
# ---------------------------------------------------------------------------

def test_tokens_lifecycle_expiry_and_quota(tmp_path):
    clock = {"now": datetime(2026, 12, 18, 10, 0, 0, tzinfo=timezone.utc)}
    store = TokenStore(str(tmp_path / "tokens.db"), now=lambda: clock["now"])
    created = store.create("claude-code", ttl_days=90, daily_byte_limit=100)
    token = created["token"]
    assert token.startswith("pvdb_ak_") and len(token) > 30
    assert created["revoked_at"] is None and created["bytes_used_today"] == 0
    assert created["scope"] == "read"  # default scope is read-only

    listed = store.list()
    assert len(listed) == 1 and "token" not in listed[0] and "token_hash" not in listed[0]
    assert listed[0]["scope"] == "read"
    rec = store.verify(token)
    assert rec and rec["id"] == created["id"] and rec["scope"] == "read"
    # explicit write scope + validation
    writer = store.create("writer", daily_byte_limit=100, scope="write")
    assert writer["scope"] == "write" and store.verify(writer["token"])["scope"] == "write"
    with pytest.raises(ValueError):
        store.create("bad-scope", scope="admin")
    assert store.verify("pvdb_ak_wrongwrongwrongwrong") is None
    assert store.verify("not-a-token") is None

    # daily quota: charge 60, then 50 -> over the 100 limit, reset next day
    assert store.charge(created["id"], 60) == 40
    with pytest.raises(QuotaExceeded) as exc:
        store.charge(created["id"], 50)
    assert exc.value.retry_after > 0 and exc.value.limit == 100
    assert store.remaining_today(created["id"]) == 40
    clock["now"] = clock["now"] + timedelta(days=1)
    assert store.remaining_today(created["id"]) == 100
    assert store.charge(created["id"], 100) == 0

    # expiry
    clock["now"] = datetime(2027, 6, 1, 10, 0, 0, tzinfo=timezone.utc)
    assert store.verify(token) is None

    # revoke
    clock["now"] = datetime(2026, 12, 18, 10, 0, 0, tzinfo=timezone.utc)
    other = store.create("other", daily_byte_limit=10)
    assert store.revoke(other["id"]) is True
    assert store.revoke(other["id"]) is False
    assert store.verify(other["token"]) is None
    assert store.get(other["id"])["revoked_at"]


# ---------------------------------------------------------------------------
# tasks + worker
# ---------------------------------------------------------------------------

def test_task_store_lifecycle_and_idempotency(tmp_path):
    store = TaskStore(str(tmp_path / "tasks.db"))
    t1, created = store.submit("tok_a", "first task", kind="demo",
                               input={"x": 1}, idempotency_key="key-1")
    assert created is True and t1["task_id"].startswith("task_")
    t2, created2 = store.submit("tok_a", "first task", kind="demo",
                                input={"x": 1}, idempotency_key="key-1")
    assert created2 is False and t2["task_id"] == t1["task_id"]
    assert store.get("tok_b", t1["task_id"]) is None

    t3, _ = store.submit("tok_b", "other", kind="demo")
    assert t3["task_id"] != t1["task_id"]

    # reply requires terminal state
    with pytest.raises(ValueError):
        store.reply("tok_a", t1["task_id"], "more please")
    store.update("tok_a", t1["task_id"], status="completed", progress=100,
                 deliverables=[{"name": "a.tsv", "url": "/x"}], provenance={"v": 1})
    done = store.get("tok_a", t1["task_id"])
    assert done["status"] == "completed" and done["deliverables"][0]["name"] == "a.tsv"

    replied = store.reply("tok_a", t1["task_id"], "follow up")
    assert replied["status"] == "queued" and replied["progress"] == 0
    ev = store.events("tok_a", t1["task_id"])
    assert [e["event"] for e in ev] == ["submitted", "reply"]
    assert store.events("tok_b", t1["task_id"]) is None

    cancelled = store.cancel("tok_a", t1["task_id"])
    assert cancelled["status"] == "cancelled"
    assert store.cancel("tok_a", t1["task_id"])["status"] == "cancelled"
    assert [t["task_id"] for t in store.list("tok_a", status="cancelled")] == [t1["task_id"]]
    with pytest.raises(ValueError):
        store.list("tok_a", status="bogus")
    with pytest.raises(ValueError):
        store.submit("tok_a", "   ")
    with pytest.raises(ValueError):
        store.update("tok_a", t1["task_id"], bogus="x")


def test_task_worker_runs_completes_and_fails(tmp_path):
    store = TaskStore(str(tmp_path / "tasks.db"))

    def ok_handler(task, ctx):
        ctx.progress(50, "half", "working")
        return {"result": "42", "deliverables": [{"name": "r.txt", "url": "/r"}],
                "provenance": {"engine": "fake"}, "message": "done"}

    def fail_handler(task, ctx):
        raise RuntimeError("kaboom")

    def slow_handler(task, ctx):
        for i in range(100):
            time.sleep(0.01)
            ctx.progress(i, "slow", "working")

    worker = TaskWorker(store, {"demo": ok_handler, "fail": fail_handler, "slow": slow_handler})
    worker.start()
    try:
        t1, _ = store.submit("tok_a", "ok task", kind="demo")
        worker.enqueue("tok_a", t1["task_id"])
        deadline = time.time() + 5
        while time.time() < deadline:
            got = store.get("tok_a", t1["task_id"])
            if got["status"] == "completed":
                break
            time.sleep(0.02)
        got = store.get("tok_a", t1["task_id"])
        assert got["status"] == "completed" and got["progress"] == 100
        assert got["result"] == "42" and got["provenance"] == {"engine": "fake"}

        t2, _ = store.submit("tok_a", "fail task", kind="fail")
        worker.enqueue("tok_a", t2["task_id"])
        deadline = time.time() + 5
        while time.time() < deadline:
            got2 = store.get("tok_a", t2["task_id"])
            if got2["status"] == "failed":
                break
            time.sleep(0.02)
        got2 = store.get("tok_a", t2["task_id"])
        assert got2["status"] == "failed" and "kaboom" in got2["error"]

        # cancel before the worker picks it up -> handler never completes it
        t3, _ = store.submit("tok_a", "cancelled task", kind="slow")
        store.cancel("tok_a", t3["task_id"])
        worker.enqueue("tok_a", t3["task_id"])
        time.sleep(0.15)
        assert store.get("tok_a", t3["task_id"])["status"] == "cancelled"
    finally:
        worker.stop()


# ---------------------------------------------------------------------------
# PVDB tools + analysis service
# ---------------------------------------------------------------------------

def test_pvdb_tools_read_and_local_plan(tmp_path):
    reg, fake, _ = _registry(tmp_path)
    names = set(reg.names())
    assert {"api_catalog", "dataset_query", "virus_profile", "submit_analysis",
            "plan_local_analysis", "list_analysis_tools"} <= names

    env, err = _call(reg, "api_catalog", {})
    assert not err and env["data"]["total"] == 1

    env, err = _call(reg, "dataset_query",
                     {"dataset": "reference.refseqs", "filters": {"family": "Potyviridae"},
                      "page_size": 5})
    assert not err
    get_call = [c for c in fake.calls if c[1] == "reference/refseqs"][0]
    assert get_call[2]["family"] == "Potyviridae" and get_call[2]["page_size"] == 5

    env, err = _call(reg, "dataset_query", {"dataset": "bad-id"})
    assert err and env["error"]["code"] == "invalid_arguments"

    env, err = _call(reg, "virus_profile", {"name": "TYLCV"})
    assert not err and env["data"]["taxonomy"]["family"] == "Geminiviridae"

    env, err = _call(reg, "get_sequence", {"accessions": "NC_001367.1"})
    assert not err and "ACGTACGT" in env["data"]["fasta"]

    env, err = _call(reg, "resolve_virus_name", {"query": "TYLCV"})
    assert not err and env["data"]["data"][0]["ICTV_Name"] == "Begomovirus coheni"

    env, err = _call(reg, "list_analysis_tools", {})
    assert not err
    ids = {t["id"] for t in env["data"]["tools"]}
    assert "end_to_end" in ids and "sdt" in ids
    e2e = [t for t in env["data"]["tools"] if t["id"] == "end_to_end"][0]
    assert any(p["key"] == "min_len" and p["default"] == 200 for p in e2e["params"])

    env, err = _call(reg, "plan_local_analysis",
                     {"tool": "end_to_end", "input_file": "tmv.fa", "params": {"min_len": 300}})
    assert not err
    plan = env["data"]
    assert plan["tool"] == "end_to_end" and plan["input_file"] == "tmv.fa"
    submit = [s for s in plan["steps"] if s["action"] == "submit"][0]
    assert "/analyze/api/jobs" in submit["curl"]
    assert "min_len" in submit["curl"] and "300" in submit["curl"]
    assert any(p["key"] == "min_len" and p["source"] == "override" for p in plan["parameters"])
    assert any(p["key"] == "kmer_k" and p["source"] == "default" for p in plan["parameters"])
    assert fake.posts == []  # planning never executes

    env, err = _call(reg, "plan_local_analysis", {"tool": "nope"})
    assert err and env["error"]["code"] == "invalid_arguments"


def test_analysis_task_flow(tmp_path):
    reg, fake, store = _registry(tmp_path)
    fasta = ">NC_001367.1 TMV\nACGTACGTACGT\n"

    # invalid parameter rejected before any HTTP call
    env, err = _call(reg, "submit_analysis",
                     {"tool": "end_to_end", "fasta": fasta, "params": {"min_len": 1}})
    assert err and env["error"]["code"] == "invalid_arguments"
    assert fake.posts == []

    env, err = _call(reg, "submit_analysis",
                     {"tool": "end_to_end", "fasta": fasta, "title": "TMV demo",
                      "params": {"min_len": 300}, "idempotency_key": "k1"})
    assert not err
    task = env["data"]
    task_id = task["task_id"]
    assert task["status"] == "queued" and task["provider_job_id"] == "anl_test_1"
    assert len(fake.posts) == 1 and fake.posts[0][1]["fasta"] == fasta
    assert fake.posts[0][1]["params"] == {"min_len": 300}

    # idempotent retry does not submit a second job
    env, err = _call(reg, "submit_analysis",
                     {"tool": "end_to_end", "fasta": fasta, "title": "TMV demo",
                      "params": {"min_len": 300}, "idempotency_key": "k1"})
    assert not err and env["data"]["task_id"] == task_id
    assert len(fake.posts) == 1

    # status: running then complete
    fake.job_status = {"status": "running", "progress": 40, "stage": "annotate", "message": "Annotating"}
    env, err = _call(reg, "get_analysis_status", {"task_id": task_id})
    assert not err and env["data"]["status"] == "working"
    assert env["data"]["progress"] == 40 and env["data"]["retry_in_seconds"] == 5

    env, err = _call(reg, "get_analysis_result", {"task_id": task_id})
    assert err and env["error"]["code"] == "not_ready"

    fake.job_status = {"status": "complete", "progress": 100, "stage": "complete", "message": "Done"}
    env, err = _call(reg, "get_analysis_status", {"task_id": task_id})
    assert not err and env["data"]["status"] == "completed"

    env, err = _call(reg, "get_analysis_result", {"task_id": task_id})
    assert not err
    res = env["data"]
    assert res["status"] == "completed"
    assert res["result"]["summary"]["primary_query_id"] == "NC_001367.1"
    assert res["provenance"]["data_version"] == "2026-12-07"
    assert any(d["name"] == "download.zip" for d in res["deliverables"])

    # token isolation
    env, err = _call(reg, "get_analysis_status", {"task_id": task_id}, token_id="tok_other")
    assert err and env["error"]["code"] == "not_found"

    # list
    env, err = _call(reg, "list_analyses", {"limit": 10})
    assert not err and env["data"]["count"] == 1
    assert env["data"]["tasks"][0]["task_id"] == task_id

    # cancel a fresh task
    env, err = _call(reg, "submit_analysis", {"tool": "end_to_end", "fasta": fasta})
    assert not err
    t2 = env["data"]["task_id"]
    env, err = _call(reg, "cancel_analysis", {"task_id": t2})
    assert not err and env["data"]["status"] == "cancelled"
    env, err = _call(reg, "get_analysis_result", {"task_id": t2})
    assert err and env["error"]["code"] == "cancelled"

    # upstream failure maps to a failed task + structured error
    class RejectApi(FakeApi):
        def post_json(self, url, payload, timeout=None):
            raise ToolError("upstream_unavailable", "connection refused")
    reg2, _, store2 = _registry(tmp_path, fake=RejectApi())
    env, err = _call(reg2, "submit_analysis", {"tool": "end_to_end", "fasta": fasta})
    assert err and env["error"]["code"] == "upstream_unavailable"
    failed = store2.list("tok_test", status="failed")
    assert failed and failed[0]["status"] == "failed"


# ---------------------------------------------------------------------------
# agent loop
# ---------------------------------------------------------------------------

def test_agent_loop_tool_call_then_answer(tmp_path):
    reg, fake, _ = _registry(tmp_path)
    calls = {"n": 0}

    def fake_llm(messages, tools):
        calls["n"] += 1
        assert any(t["function"]["name"] == "resolve_virus_name" for t in tools)
        if calls["n"] == 1:
            return {"role": "assistant", "content": "", "tool_calls": [{
                "id": "call_1", "type": "function",
                "function": {"name": "resolve_virus_name",
                             "arguments": json.dumps({"query": "TYLCV"})}}]}
        # the tool result envelope must be in the transcript
        tool_msgs = [m for m in messages if m.get("role") == "tool"]
        assert len(tool_msgs) == 1
        env = json.loads(tool_msgs[0]["content"])
        assert env["tool"] == "resolve_virus_name"
        assert env["data"]["data"][0]["ICTV_Name"] == "Begomovirus coheni"
        return {"role": "assistant", "content": "TYLCV resolves to Begomovirus coheni."}

    out = AgentLoop(reg, fake_llm).run("What is the ICTV name for TYLCV?")
    assert out["stopped"] == "final"
    assert "Begomovirus coheni" in out["answer"]
    assert len(out["steps"]) == 1 and out["steps"][0]["tool"] == "resolve_virus_name"
    assert out["steps"][0]["is_error"] is False


def test_agent_loop_requires_confirmation_for_mutating_tools(tmp_path):
    reg, fake, _ = _registry(tmp_path)
    fasta = ">s1\nACGTACGT\n"

    def make_llm():
        state = {"n": 0}

        def llm(messages, tools):
            state["n"] += 1
            if state["n"] == 1:
                return {"role": "assistant", "content": "", "tool_calls": [{
                    "id": "call_submit", "type": "function",
                    "function": {"name": "submit_analysis",
                                 "arguments": json.dumps({"tool": "end_to_end", "fasta": fasta})}}]}
            return {"role": "assistant", "content": "submitted"}
        return llm

    out = AgentLoop(reg, make_llm()).run("run end_to_end")
    assert out["stopped"] == "confirmation_required"
    pending = out["pending_calls"][0]
    assert pending["tool"] == "submit_analysis"
    # confirmation cards carry destination, cost class and a bounded param summary
    assert pending["cost_class"] == "compute"
    assert "Analyze" in pending["destination"]
    assert pending["params"]["tool"] == "end_to_end"
    assert "fasta" in pending["params"]
    assert fake.posts == []  # nothing executed

    out2 = AgentLoop(reg, make_llm()).run("run end_to_end", confirm_mutating=True)
    assert out2["stopped"] == "final" and len(fake.posts) == 1


def test_tool_egress_and_cost_classification(tmp_path):
    from agent_runtime.tool_presentation import summarize_call_arguments

    reg, _, _ = _registry(tmp_path)
    by = {t.name: t for t in reg.tools()}
    assert by["api_catalog"].cost_class == "free" and by["api_catalog"].open_world is False
    assert by["pubmed_search"].cost_class == "network" and by["pubmed_search"].open_world is True
    assert by["openalex_search_works"].open_world is True
    assert by["submit_analysis"].cost_class == "compute"
    assert by["design_primers"].cost_class == "compute"
    assert by["local_browser_tool"].cost_class == "compute"
    assert by["knowledge_query"].cost_class == "model" and by["knowledge_query"].open_world is True
    # long arguments are summarized for the confirmation card without dumping payloads
    summary = summarize_call_arguments({"fasta": "A" * 500, "tool": "end_to_end", "mode": "fast"})
    assert summary["tool"] == "end_to_end" and summary["mode"] == "fast"
    assert summary["fasta"].endswith("(500 chars)") and len(summary["fasta"]) < 200
    # MCP annotations + read-scoped view reflect the classification
    mcp = {t.name: t for t in reg.mcp_tools()}
    assert mcp["pubmed_search"].annotations.openWorldHint is True
    assert mcp["api_catalog"].annotations.openWorldHint is False
    read_names = {t.name for t in reg.mcp_tools(read_only_only=True)}
    assert "submit_analysis" not in read_names and "api_catalog" in read_names


def test_deepseek_client_rejects_untrusted_host():
    with pytest.raises(LLMError):
        DeepSeekClient(api_key="x", api_url="https://evil.example.com/v1/chat/completions")
    with pytest.raises(LLMError):
        DeepSeekClient(api_key="x", api_url="https://api.deepseek.com.evil.com/v1")


# ---------------------------------------------------------------------------
# MCP HTTP app (auth, tools/list, tools/call, rate/quota)
# ---------------------------------------------------------------------------

def _mcp_post(client, body, token=None, session_id=None, extra_headers=None):
    headers = {
        "Content-Type": "application/json",
        "Accept": "application/json, text/event-stream",
        "MCP-Protocol-Version": "2025-11-25",
    }
    if token:
        headers["Authorization"] = "Bearer " + token
    if session_id:
        headers["Mcp-Session-Id"] = session_id
    if extra_headers:
        headers.update(extra_headers)
    return client.post("/mcp", content=json.dumps(body), headers=headers)


def test_mcp_http_auth_and_tool_call(tmp_path):
    from starlette.testclient import TestClient

    reg, fake, _ = _registry(tmp_path)
    token_store = TokenStore(str(tmp_path / "tokens.db"))
    app = build_app(reg, token_store, admin_key="dev-admin")
    with TestClient(app) as client:
        assert client.get("/health").status_code == 200

        # no token -> 401 JSON with help_url
        r = _mcp_post(client, {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}})
        assert r.status_code == 401
        body = r.json()
        assert body["error"]["code"] == "unauthorized" and body["error"]["help_url"]

        # token admin API
        assert client.post("/api/agent/v2/tokens", json={"name": "x"}).status_code == 401
        created = client.post("/api/agent/v2/tokens",
                              json={"name": "claude-code", "daily_gb": 0.0001, "scope": "write"},
                              headers={"X-Admin-Key": "dev-admin"})
        assert created.status_code == 201
        token = created.json()["token"]
        assert created.json()["scope"] == "write"
        assert token.startswith("pvdb_ak_")
        listed = client.get("/api/agent/v2/tokens", headers={"X-Admin-Key": "dev-admin"}).json()
        assert listed["count"] == 1 and "token" not in listed["tokens"][0]
        assert listed["tokens"][0]["scope"] == "write"

        # initialize -> session id, then tools/list
        init = _mcp_post(client, {
            "jsonrpc": "2.0", "id": 1, "method": "initialize",
            "params": {"protocolVersion": "2025-11-25", "capabilities": {},
                       "clientInfo": {"name": "pytest", "version": "0.1"}}}, token=token)
        assert init.status_code == 200, init.text
        init_body = init.json()
        assert "result" in init_body
        session_id = init.headers.get("mcp-session-id")
        # notifications/initialized (no id)
        _mcp_post(client, {"jsonrpc": "2.0", "method": "notifications/initialized"}, token=token,
                  session_id=session_id)

        tl = _mcp_post(client, {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
                       token=token, session_id=session_id)
        assert tl.status_code == 200, tl.text
        tools = tl.json()["result"]["tools"]
        assert len(tools) == 76
        by_name = {t["name"]: t for t in tools}
        assert by_name["submit_analysis"]["annotations"]["readOnlyHint"] is False
        assert by_name["api_catalog"]["annotations"]["readOnlyHint"] is True

        # tools/call -> uniform envelope
        call = _mcp_post(client, {"jsonrpc": "2.0", "id": 3, "method": "tools/call",
                                  "params": {"name": "api_catalog", "arguments": {}}},
                         token=token, session_id=session_id)
        assert call.status_code == 200, call.text
        result = call.json()["result"]
        assert result["isError"] is False
        env = json.loads(result["content"][0]["text"])
        assert env["tool"] == "api_catalog" and env["data"]["total"] == 1

        # invalid args -> isError true + JSON error envelope
        bad = _mcp_post(client, {"jsonrpc": "2.0", "id": 4, "method": "tools/call",
                                 "params": {"name": "dataset_query", "arguments": {"dataset": "nope"}}},
                        token=token, session_id=session_id)
        assert bad.status_code == 200
        result_b = bad.json()["result"]
        assert result_b["isError"] is True
        err_env = json.loads(result_b["content"][0]["text"])
        assert err_env["error"]["code"] == "invalid_arguments"

        # revoke -> 401
        token_id = listed["tokens"][0]["id"]
        rev = client.delete("/api/agent/v2/tokens/" + token_id, headers={"X-Admin-Key": "dev-admin"})
        assert rev.status_code == 200
        denied = _mcp_post(client, {"jsonrpc": "2.0", "id": 5, "method": "tools/list", "params": {}},
                           token=token, session_id=session_id)
        assert denied.status_code == 401


def test_mcp_read_scope_filters_and_blocks_mutating_tools(tmp_path):
    from starlette.testclient import TestClient

    reg, fake, _ = _registry(tmp_path)
    token_store = TokenStore(str(tmp_path / "tokens.db"))
    app = build_app(reg, token_store, admin_key="dev-admin")
    with TestClient(app) as client:
        # invalid scope is rejected at token creation
        bad = client.post("/api/agent/v2/tokens",
                          json={"name": "bad", "scope": "admin"},
                          headers={"X-Admin-Key": "dev-admin"})
        assert bad.status_code == 400 and bad.json()["error"]["code"] == "invalid_arguments"

        # default scope is read
        created = client.post("/api/agent/v2/tokens", json={"name": "reader"},
                              headers={"X-Admin-Key": "dev-admin"})
        assert created.status_code == 201
        body = created.json()
        assert body["scope"] == "read"
        token = body["token"]

        init = _mcp_post(client, {
            "jsonrpc": "2.0", "id": 1, "method": "initialize",
            "params": {"protocolVersion": "2025-11-25", "capabilities": {},
                       "clientInfo": {"name": "pytest", "version": "0.1"}}}, token=token)
        assert init.status_code == 200, init.text
        session_id = init.headers.get("mcp-session-id")
        _mcp_post(client, {"jsonrpc": "2.0", "method": "notifications/initialized"}, token=token,
                  session_id=session_id)

        # read scope lists only read-only tools (no submit_analysis/submit_task/design_primers)
        tl = _mcp_post(client, {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
                       token=token, session_id=session_id)
        assert tl.status_code == 200, tl.text
        names = {t["name"] for t in tl.json()["result"]["tools"]}
        assert "api_catalog" in names
        for blocked in ("submit_analysis", "submit_task", "design_primers",
                        "classify_contigs", "cancel_analysis", "local_browser_tool"):
            assert blocked not in names
        assert len(names) == len(reg.mcp_tools(read_only_only=True))

        # a read-only call still works through the body-replay middleware
        ok_call = _mcp_post(client, {"jsonrpc": "2.0", "id": 3, "method": "tools/call",
                                     "params": {"name": "api_catalog", "arguments": {}}},
                            token=token, session_id=session_id)
        assert ok_call.status_code == 200, ok_call.text
        result = ok_call.json()["result"]
        assert result["isError"] is False
        assert json.loads(result["content"][0]["text"])["tool"] == "api_catalog"

        # side-effecting call with read scope -> HTTP 403, tool never executes
        denied = _mcp_post(client, {"jsonrpc": "2.0", "id": 4, "method": "tools/call",
                                    "params": {"name": "submit_analysis",
                                               "arguments": {"tool": "end_to_end",
                                                             "fasta": ">s\nACGT"}}},
                           token=token, session_id=session_id)
        assert denied.status_code == 403, denied.text
        err = denied.json()["error"]
        assert err["code"] == "insufficient_scope" and err["tool"] == "submit_analysis"
        assert err["required_scope"] == "write" and err["help_url"]
        assert denied.headers.get("X-PVDB-Required-Scope") == "write"
        assert fake.posts == []

        # a write token sees and can reach mutating tools
        writer = client.post("/api/agent/v2/tokens",
                             json={"name": "writer", "scope": "write"},
                             headers={"X-Admin-Key": "dev-admin"}).json()["token"]
        init_w = _mcp_post(client, {
            "jsonrpc": "2.0", "id": 1, "method": "initialize",
            "params": {"protocolVersion": "2025-11-25", "capabilities": {},
                       "clientInfo": {"name": "pytest", "version": "0.1"}}}, token=writer)
        sid_w = init_w.headers.get("mcp-session-id")
        _mcp_post(client, {"jsonrpc": "2.0", "method": "notifications/initialized"}, token=writer,
                  session_id=sid_w)
        tl_w = _mcp_post(client, {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
                         token=writer, session_id=sid_w)
        names_w = {t["name"] for t in tl_w.json()["result"]["tools"]}
        assert "submit_analysis" in names_w and len(names_w) == 76


def test_mcp_middleware_quota_429(tmp_path):
    from starlette.testclient import TestClient

    reg, fake, _ = _registry(tmp_path)
    token_store = TokenStore(str(tmp_path / "tokens.db"))
    app = build_app(reg, token_store, admin_key="k")
    tok = token_store.create("quota-user", daily_byte_limit=10)
    token_store.charge(tok["id"], 10)  # budget exhausted
    with TestClient(app) as client:
        r = _mcp_post(client, {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}},
                      token=tok["token"])
        assert r.status_code == 429
        assert r.headers.get("Retry-After")
        assert r.json()["error"]["code"] == "quota_exceeded"


# ---------------------------------------------------------------------------
# docs CI guard
# ---------------------------------------------------------------------------

def test_check_docs_matches_readme(tmp_path):
    reg, _, _ = _registry(tmp_path)
    readme = (API_DIR / "agent_runtime" / "README.md").read_text(encoding="utf-8")
    assert check_docs.compare(reg.names(), {"README": readme}) == []
    assert check_docs.doc_tool_names(readme)
    broken = readme.replace("`get_sequence`", "`get_sequence_renamed`")
    assert any("served but not documented" in f or "documented but not served" in f
               for f in check_docs.compare(reg.names(), {"README": broken}))
