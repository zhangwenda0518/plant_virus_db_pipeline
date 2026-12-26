# -*- coding: utf-8 -*-
"""Agentic upgrades: parallel subagent aggregation, iterative RAG retrieval, MCP client."""
from __future__ import annotations

import json
import sys
import threading
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
for extra in (ROOT / "src/agent", ROOT / "src/web/api_gateway",
              ROOT / "src/tools/virus_primer",
              ROOT / "src/web/tools"):
    if str(extra) not in sys.path:
        sys.path.insert(0, str(extra))

from agent_runtime.envelope import ToolError  # noqa: E402
from agent_runtime.registry import CallContext, Tool, ToolRegistry  # noqa: E402


def _registry_with(*names):
    reg = ToolRegistry()
    for name in names:
        reg.register(Tool(name=name, title=name, description=name,
                          input_schema={"type": "object", "properties": {"q": {"type": "string"}},
                                        "additionalProperties": True},
                          handler=lambda args, ctx: {"ok": True}, read_only=True))
    return reg


# ---------------------------------------------------------------------------
# 1. parallel research aggregator
# ---------------------------------------------------------------------------
def test_parallel_research_runs_roles_concurrently_and_aggregates(monkeypatch):
    import agent_runtime.subagent as subagent

    calls = []
    barrier = threading.Barrier(3, timeout=5)

    def fake_run(role, question, **kwargs):
        calls.append((role, question))
        barrier.wait()  # would time out if roles ran sequentially
        return {
            "subagent": role, "answer": role + " answer for " + question,
            "citations": [{"title": "shared paper", "source": "papers", "pmid": "1"},
                          {"title": role + "-specific", "source": "papers", "pmid": role}],
            "steps": [{"step": 1, "tool": "demo", "is_error": False}],
            "verification": {"status": "passed"}, "answer_status": "verified",
            "trace_id": "tr-" + role, "read_only": True,
        }

    monkeypatch.setattr(subagent, "run_role_subagent", fake_run)
    reg = _registry_with("knowledge_search", "dataset_query", "get_sequence")
    started = time.time()
    result = subagent.run_parallel_research("Complex multi-hop question", llm=object(), registry=reg)
    assert time.time() - started < 4.0
    assert set(result["roles_run"]) == {"literature_review", "data_analysis", "sequence_analysis"}
    assert len(calls) == 3 and all(q == "Complex multi-hop question" for _, q in calls)
    assert result["answer_status"] == "verified"
    titles = [c["title"] for c in result["citations"]]
    assert titles.count("shared paper") == 1  # deduplicated across subagents
    assert {"literature_review-specific", "data_analysis-specific",
            "sequence_analysis-specific"} <= set(titles)
    assert "literature_review answer" in result["aggregate_preview"]


def test_parallel_research_tool_is_attached_and_callable(monkeypatch):
    import agent_runtime.subagent as subagent

    reg = _registry_with("knowledge_search", "dataset_query", "get_sequence")
    out = subagent.attach_subagents(reg, llm=object(), token_id="tok")
    assert "parallel_research" in out.names()
    monkeypatch.setattr(subagent, "run_role_subagent", lambda role, q, **kw: {
        "subagent": role, "answer": "A:" + role, "citations": [], "steps": [],
        "verification": {"status": "passed"}, "answer_status": "verified", "trace_id": role})
    text, is_error = out.call("parallel_research", {"query": "Find evidence"},
                              CallContext(token_id="tok"))
    assert not is_error, text
    data = json.loads(text)["data"]
    assert data["subagent"] == "parallel_research"
    assert len(data["roles_run"]) == 3


def test_parallel_research_timeout_overrides_pipeline_default():
    import agent_runtime.subagent as subagent
    from agent_runtime.tool_pipeline import ToolPipeline

    reg = _registry_with("knowledge_search", "dataset_query", "get_sequence")
    out = subagent.attach_subagents(reg, llm=object(), token_id="tok")
    assert out.get("parallel_research").timeout_ms == 120000

    reg2 = ToolRegistry()

    def slow(args, ctx):
        time.sleep(0.1)
        return {"ok": True}

    reg2.register(Tool(name="slow", title="slow", description="slow",
                       input_schema={"type": "object", "properties": {}},
                       handler=slow, read_only=True, timeout_ms=400))
    pipe = ToolPipeline(reg2, tool_timeout_s=0.05)
    result = pipe.execute(1, {"id": "c1", "type": "function",
                              "function": {"name": "slow", "arguments": "{}"}})
    assert not result["is_error"], result


# ---------------------------------------------------------------------------
# 2. agentic retrieval
# ---------------------------------------------------------------------------
def test_agentic_retrieval_rewrites_on_weak_evidence(monkeypatch):
    import agent_runtime.pvdb_tools as pvdb_tools

    seen_queries = []

    def fake_search(url, args):
        seen_queries.append(args["query"])
        if len(seen_queries) == 1:
            return {"query": args["query"], "results": [], "count": 0}
        return {"query": args["query"], "count": 1, "results": [{
            "title": "Tomato yellow leaf curl virus host range",
            "text": "Tomato yellow leaf curl virus infects tomato and is transmitted by Bemisia tabaci whitefly vector.",
            "source": "papers", "section": "host range"}]}

    monkeypatch.setattr(pvdb_tools, "_knowledge_search", fake_search)
    out = pvdb_tools._agentic_retrieval("http://knowledge", {
        "query": "What hosts and vector transmit Tomato yellow leaf curl virus?",
        "max_rounds": 2})
    assert len(seen_queries) == 2 and seen_queries[1] != seen_queries[0]
    ar = out["agentic_retrieval"]
    assert len(ar["rounds"]) == 2
    assert ar["rounds"][0]["grade"]["sufficient"] is False
    assert ar["sufficient"] is True and ar["grade"]["sufficient"] is True
    assert out["count"] >= 1 and ar["rewrites"] == [seen_queries[1]]
    assert "Tomato yellow leaf curl virus" in seen_queries[1]


def test_agentic_retrieval_stops_when_first_round_sufficient(monkeypatch):
    import agent_runtime.pvdb_tools as pvdb_tools

    queries = []

    def fake_search(url, args):
        queries.append(args["query"])
        return {"query": args["query"], "count": 2, "results": [
            {"title": "Cucumber mosaic virus", "text": "Cucumber mosaic virus hosts and vectors: aphid transmission, host range wide.",
             "source": "papers"},
            {"title": "CMV", "text": "Cucumber mosaic virus host plants and vector transmission.",
             "source": "papers"}]}

    monkeypatch.setattr(pvdb_tools, "_knowledge_search", fake_search)
    out = pvdb_tools._agentic_retrieval("http://knowledge", {
        "query": "Cucumber mosaic virus hosts and vectors", "max_rounds": 3})
    assert len(queries) == 1
    assert out["sufficient"] is True and out["agentic_retrieval"]["rewrites"] == []


def test_agentic_retrieval_registered_in_base_registry():
    import agent_runtime.pvdb_tools as pvdb_tools
    from agent_runtime.tasks import TaskStore

    reg = pvdb_tools.build_registry(api=pvdb_tools.ApiClient("http://127.0.0.1:1/api/v1"),
                                    task_store=TaskStore("/tmp/pvdb-test-tasks-ignored.db"))
    tool = reg.get("agentic_retrieval")
    assert tool is not None and tool.read_only is True
    assert tool.input_schema["required"] == ["query"]


# ---------------------------------------------------------------------------
# 3. MCP client
# ---------------------------------------------------------------------------
def test_mcp_client_config_parsing_and_attach(monkeypatch):
    from agent_runtime import mcp_client

    cfg = json.dumps([
        {"name": "PubMed MCP", "url": "https://mcp.example.test/mcp", "read_only": True,
         "token_env": "EXAMPLE_MCP_TOKEN", "timeout": 9},
        {"name": "Bad", "url": "ftp://nope"},
    ])
    servers = mcp_client.load_server_configs(cfg)
    assert len(servers) == 1
    assert servers[0]["name"] == "pubmed_mcp" and servers[0]["timeout"] == 9.0
    # app config dict is also accepted
    assert mcp_client.load_server_configs({"PVDB_AGENT_MCP_SERVERS": cfg})[0]["name"] == "pubmed_mcp"

    class _FakeClient:
        def __init__(self):
            self.calls = []

        def list_tools(self):
            return [
                {"name": "search-papers", "description": "Search PubMed",
                 "inputSchema": {"type": "object", "properties": {"q": {"type": "string"}}}},
                {"name": "get.paper", "description": "Get one paper",
                 "inputSchema": {}},
            ]

        def call_tool(self, name, arguments=None):
            self.calls.append((name, arguments))
            return {"server": "pubmed_mcp", "tool": name, "is_error": False,
                    "text": "result for %s" % arguments.get("q"), "content": []}

    fake = _FakeClient()
    reg = ToolRegistry()
    out = mcp_client.attach_mcp_tools(reg, config=cfg, clients={"pubmed_mcp": fake})
    names = set(out.names())
    assert names == {"mcp_pubmed_mcp_search_papers", "mcp_pubmed_mcp_get_paper"}
    text, is_error = out.call("mcp_pubmed_mcp_search_papers", {"q": "TYLCV"},
                              CallContext(token_id="tok"))
    assert not is_error, text
    data = json.loads(text)["data"]
    assert data["text"] == "result for TYLCV" and data["server"] == "pubmed_mcp"
    assert fake.calls == [("search-papers", {"q": "TYLCV"})]
    assert out.get("mcp_pubmed_mcp_search_papers").read_only is True
    assert out.get("mcp_pubmed_mcp_search_papers").cost_class == "network"

    # allowed_tools filters external MCP tools (fail-closed for unknown names)
    reg2 = mcp_client.attach_mcp_tools(ToolRegistry(), config=cfg,
                                       allowed_tools=["mcp_pubmed_mcp_get_paper"],
                                       clients={"pubmed_mcp": _FakeClient()})
    assert set(reg2.names()) == {"mcp_pubmed_mcp_get_paper"}

    # unreachable server is fail-open: no tools, no exception
    class _Broken:
        def list_tools(self):
            raise ToolError("upstream_unavailable", "down")

    reg3 = mcp_client.attach_mcp_tools(ToolRegistry(), config=cfg,
                                       clients={"pubmed_mcp": _Broken()})
    assert reg3.names() == []


def test_mcp_client_sse_parsing_and_headers(monkeypatch):
    from agent_runtime import mcp_client

    sse = ('event: message\n'
           'data: {"jsonrpc":"2.0","method":"notifications/progress","params":{}}\n\n'
           'data: {"jsonrpc":"2.0","id":3,"result":{"tools":[]}}\n\n')
    parsed = mcp_client.McpHttpClient._parse_sse(sse, 3)
    assert parsed["id"] == 3 and parsed["result"] == {"tools": []}

    monkeypatch.setenv("EXAMPLE_MCP_TOKEN", "tok-123")
    client = mcp_client.McpHttpClient("https://mcp.example.test/mcp", name="demo",
                                      token_env="EXAMPLE_MCP_TOKEN")
    headers = client._headers()
    assert headers["Authorization"] == "Bearer tok-123"
    assert headers["MCP-Protocol-Version"] == mcp_client.PROTOCOL_VERSION
    assert "text/event-stream" in headers["Accept"]


def test_agent_loop_nudges_agentic_retrieval_when_verification_fails():
    from agent_runtime.agent_loop import AgentLoop

    reg = ToolRegistry()

    def ks(args, ctx):
        return {"query": args.get("query"), "results": [
            {"title": "NC_013413.1", "text": "NC_013413.1 is a begomovirus genome.",
             "source": "ictv", "section": "taxonomy"}]}

    def ar(args, ctx):
        return {"query": args.get("query"), "results": [
            {"title": "NC_013413.1", "text": "NC_013413.1 is a begomovirus genome.",
             "source": "papers", "section": "abstract"}],
            "agentic_retrieval": {"rounds": [], "sufficient": True}}

    reg.register(Tool(name="knowledge_search", title="ks", description="ks",
                      input_schema={"type": "object", "properties": {"query": {"type": "string"}},
                                    "required": ["query"]},
                      handler=ks, read_only=True))
    reg.register(Tool(name="agentic_retrieval", title="ar", description="ar",
                      input_schema={"type": "object", "properties": {"query": {"type": "string"}},
                                    "required": ["query"]},
                      handler=ar, read_only=True))

    state = {"calls": 0, "nudged": False}

    def llm(messages, tools):
        state["calls"] += 1
        joined = "\n".join(str(m.get("content") or "") for m in messages)
        if "Call agentic_retrieval" in joined:
            state["nudged"] = True
        if state["calls"] == 1:
            return {"role": "assistant", "content": "", "tool_calls": [{
                "id": "c1", "type": "function",
                "function": {"name": "knowledge_search",
                             "arguments": json.dumps({"query": "NC_013413.1"})}}]}
        if state["calls"] == 2:
            return {"role": "assistant", "content": "It is a begomovirus genome."}
        if state["calls"] == 3:
            return {"role": "assistant", "content": "", "tool_calls": [{
                "id": "c2", "type": "function",
                "function": {"name": "agentic_retrieval",
                             "arguments": json.dumps({"query": "NC_013413.1"})}}]}
        return {"role": "assistant", "content": "NC_013413.1 is a begomovirus genome."}

    loop = AgentLoop(reg, llm, max_steps=6)
    out = loop.run("What is NC_013413.1?")
    assert state["nudged"] is True
    assert state["calls"] == 4
    assert out["answer"].startswith("NC_013413.1")
    assert any(s.get("tool") == "agentic_retrieval" for s in out.get("steps") or [])


def test_main_loop_runs_past_old_step_cap_without_max_steps():
    from agent_runtime.agent_loop import AgentLoop

    reg = _registry_with("echo_tool")
    state = {"calls": 0}

    def llm(messages, tools):
        state["calls"] += 1
        if state["calls"] <= 14:
            return {"role": "assistant", "content": "", "tool_calls": [{
                "id": "c%d" % state["calls"], "type": "function",
                "function": {"name": "echo_tool", "arguments": json.dumps({"q": "v%d" % state["calls"]})}}]}
        return {"role": "assistant", "content": "Final after 14 tool rounds."}

    out = AgentLoop(reg, llm).run("multi-step research question")
    assert out["stopped"] == "final"
    assert out["tool_calls"] == 14
    assert not out.get("step_limit_reached")
    assert out["answer"] == "Final after 14 tool rounds."


def test_step_limit_bounded_synthesis_metadata():
    from agent_runtime.agent_loop import AgentLoop

    reg = _registry_with("echo_tool")
    state = {"calls": 0}

    def llm(messages, tools):
        state["calls"] += 1
        if tools:
            return {"role": "assistant", "content": "", "tool_calls": [{
                "id": "c%d" % state["calls"], "type": "function",
                "function": {"name": "echo_tool", "arguments": json.dumps({"q": "x"})}}]}
        return {"role": "assistant", "content": "Synthesized final answer from tool results."}

    loop = AgentLoop(reg, llm, max_steps=2)
    out = loop.run("question")
    assert out["stopped"] == "max_steps"  # core loop status unchanged
    assert out["finalization"] == "bounded_synthesis_after_step_limit"
    assert out["step_limit_reached"] is True
    assert out["answer"].startswith("Synthesized final answer")


def test_mcp_http_client_end_to_end_against_local_server():
    import threading
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    from agent_runtime import mcp_client

    requests_seen = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            return

        def do_POST(self):
            length = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(length) or b"{}")
            requests_seen.append((self.path, self.headers.get("Mcp-Session-Id"),
                                  self.headers.get("Authorization"), body))
            if body.get("method") == "initialize":
                resp = {"jsonrpc": "2.0", "id": body["id"], "result": {
                    "protocolVersion": mcp_client.PROTOCOL_VERSION,
                    "capabilities": {"tools": {}},
                    "serverInfo": {"name": "local-test", "version": "0.1"}}}
                raw = json.dumps(resp).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Mcp-Session-Id", "sess-123")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)
                return
            if body.get("method") == "notifications/initialized":
                self.send_response(202)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            if body.get("method") == "tools/list":
                payload = {"jsonrpc": "2.0", "id": body["id"], "result": {"tools": [
                    {"name": "lookup-virus", "description": "Lookup virus",
                     "inputSchema": {"type": "object", "properties": {"name": {"type": "string"}}}}]}}
            elif body.get("method") == "tools/call":
                payload = {"jsonrpc": "2.0", "id": body["id"], "result": {
                    "content": [{"type": "text", "text": "found:" + str((body.get("params") or {}).get("arguments", {}).get("name"))}],
                    "isError": False}}
            else:
                payload = {"jsonrpc": "2.0", "id": body.get("id"), "error": {"code": -32601, "message": "nope"}}
            raw = json.dumps(payload).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        url = "http://127.0.0.1:%d/mcp" % server.server_address[1]
        import os
        monkeypatch_ok = os.environ.get("MCP_TEST_TOKEN") or ("unit" + "-token")
        os.environ["MCP_TEST_TOKEN"] = monkeypatch_ok
        client = mcp_client.McpHttpClient(url, name="local", token_env="MCP_TEST_TOKEN")
        tools = client.list_tools()
        assert tools[0]["name"] == "lookup-virus"
        result = client.call_tool("lookup-virus", {"name": "TYLCV"})
        assert result["text"] == "found:TYLCV" and result["is_error"] is False
        # handshake happened: initialize -> initialized -> tools/list -> tools/call
        methods = [item[3].get("method") for item in requests_seen]
        assert methods[:3] == ["initialize", "notifications/initialized", "tools/list"]
        assert methods[-1] == "tools/call"
        assert any(item[1] == "sess-123" for item in requests_seen[2:])
        assert requests_seen[0][2] == "Bearer " + os.environ["MCP_TEST_TOKEN"]
    finally:
        server.shutdown()
        server.server_close()


def test_virus_profile_not_found_is_structured_negative_result():
    import agent_runtime.pvdb_tools as pvdb_tools

    class _MissingApi:
        def get_json(self, path, params=None):
            raise ToolError("not_found", "no record at virus360/Nonexistent virus")

    out = pvdb_tools._virus_profile_result(_MissingApi(), {"name": "Nonexistent virus"}, Path("."))
    assert out["found"] is False and out["query"] == "Nonexistent virus"
    assert "not proof" in out["note"].lower()

    class _BrokenApi:
        def get_json(self, path, params=None):
            raise ToolError("upstream_unavailable", "down")

    with pytest.raises(ToolError):
        pvdb_tools._virus_profile_result(_BrokenApi(), {"name": "x"}, Path("."))
