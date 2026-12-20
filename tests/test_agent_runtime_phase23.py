# -*- coding: utf-8 -*-
"""Phase 2/3 tests: aggregate endpoint, new agent tools, task providers,
similarity search, SSO token admin, in-product /api/agent/chat and audit.

Run::

    python -m pytest tests/test_agent_runtime_phase23.py -q
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
API_DIR = ROOT / "src/web/api_gateway"
if str(API_DIR) not in sys.path:
    sys.path.insert(0, str(API_DIR))

from agent_runtime.envelope import ToolError  # noqa: E402
from agent_runtime.pvdb_tools import ApiClient, build_registry  # noqa: E402
from agent_runtime.registry import CallContext  # noqa: E402
from agent_runtime.tasks import TaskStore  # noqa: E402
from agent_runtime.tokens import TokenStore  # noqa: E402
from agent_runtime.server import build_app  # noqa: E402
from agent_runtime.similarity import SimilarityService  # noqa: E402
from agent_runtime.audit import build_turn_entry, log_agent_turn, prompt_sha256  # noqa: E402


class FakeApi:
    """In-memory stand-in for ApiClient covering every service the tools call."""

    def __init__(self):
        self.calls = []
        self.posts = []
        self.forms = []
        self.deletes = []
        self.analyze_status = {"status": "queued", "progress": 0, "stage": "queued",
                               "message": "Queued"}
        self.analyze_result = {
            "ok": True, "job_id": "anl_test_1", "status": "complete",
            "summary": {"primary_query_id": "NC_001367.1"},
            "manifest": {"engine_version": "1.0.0"},
            "data_version": "2026-12-07", "engine_version": "1.0.0",
            "primary_query_id": "NC_001367.1", "sources": ["ref"],
        }
        self.taxablast_status = {"job": {"id": "tb1", "status": "complete", "duration": 1.2},
                                 "summary": {"files": [{"filename": "input.fasta",
                                                        "sequences": [{"qseqid": "q1", "hit_count": 1,
                                                                       "top_hit": {"sseqid": "NC_001"}}]}]}}
        self.taxablast_full = {"files": [{"filename": "input.fasta", "sequences": [{
            "qseqid": "q1", "sequence_length": 30,
            "hits": [{"sseqid": "NC_001367.1", "pident": 99.1, "evalue": 1e-30,
                      "bitscore": 120.0, "length": 28, "qstart": 1, "qend": 28,
                      "sseq_ictv": {"lineage": {"Species": "Tobamovirus tabaci"},
                                    "segment_name": "RNA1", "isolate_exemplar": "X"}}]}]}]}
        self.evolution_status = {"state": "done", "message": "done", "stage": "date",
                                 "artifacts": {"alignment": True, "tree": True, "bundle": True}}
        self.fold_jobs = [{"id": 1, "kind": "predict", "status": "done", "progress": 1,
                           "total": 1, "message": "ok"}]

    # -- API gateway reads ----------------------------------------------
    def get_json(self, path, params=None):
        self.calls.append(("GET", path, params))
        if path == "":
            return {"modules": {"reference": {"datasets": ["reference.refseqs"]}}, "total": 1}
        if path == "reference/refseqs/aggregate":
            return {"meta": {"module": "reference", "dataset": "reference.refseqs",
                             "group_by": [params["group_by"]], "total_groups": 2, "returned": 1},
                    "data": [{"VMR_Family": "Potyviridae", "count": 12}]}
        if path == "reference/refseqs":
            return {"meta": {"total": 12, "page": 1, "page_size": 2, "pages": 6, "notes": []},
                    "data": [{"Accession": "NC_001367.1"}]}
        if path.startswith("virus360/"):
            name = path.split("/", 1)[1]
            return {"canonical": name, "ictv_species": name,
                    "sections": {"structures": {"records": 2, "samples": [
                        {"source": "UniProt", "accession": "p1"}]}}}
        if path == "reference/names":
            return {"data": [{"ICTV_Name": "Begomovirus coheni"}], "meta": {"total": 1}}
        if path == "search":
            return {"data": [{"type": "virus", "name": "TYLCV"}], "meta": {"total": 1}}
        if path == "reference/refseqs/MW001":
            return {"Accession": "MW001"}
        if path == "reference/sequence":
            return {"data": [{"accession": "NC_001367.1"}]}
        if path.startswith("http://analyze.test/jobs/"):
            if path.endswith("/result"):
                return dict(self.analyze_result)
            return dict(self.analyze_status)
        if path.startswith("http://taxablast.test/api/jobs/") and path.endswith("/result.json"):
            return dict(self.taxablast_full)
        if path.startswith("http://taxablast.test/api/jobs/"):
            return dict(self.taxablast_status)
        if path.startswith("http://evolution.test/jobs/"):
            return dict(self.evolution_status)
        if path.startswith("http://fold.test/api/jobs"):
            return list(self.fold_jobs)
        raise ToolError("not_found", "no fixture for %s" % path)

    def get_text(self, path, params=None):
        self.calls.append(("GET-TEXT", path, params))
        if path == "reference/sequence":
            return ">NC_001367.1\nACGTACGT\n"
        raise ToolError("not_found", "no fixture for %s" % path)

    def post_json(self, url, payload, timeout=None):
        self.posts.append((url, payload))
        if url.endswith("/jobs"):
            return {"ok": True, "job_id": "anl_test_1", "status": "queued"}
        if url.endswith("/submit"):
            return {"job_id": "vgv_20261218_000000_deadbeef"}
        if url.endswith("/api/job/new"):
            return {"job_id": 1, "n": 1}
        raise ToolError("not_found", "no fixture for POST %s" % url)

    def post_form(self, url, data=None, files=None, timeout=None):
        self.forms.append((url, data, files))
        if url.endswith("/api/jobs"):
            return {"job": {"id": "tb1"}, "job_id": "tb1"}
        if url.endswith("/api/job/upload_fasta"):
            return {"job_id": 2}
        raise ToolError("not_found", "no fixture for FORM %s" % url)

    def delete(self, url, timeout=None):
        self.deletes.append(url)
        return {"ok": True}


def _reg(tmp_path, fake=None, **kwargs):
    fake = fake or FakeApi()
    store = TaskStore(str(tmp_path / "tasks.db"))
    reg = build_registry(api=fake, task_store=store,
                         schema_path=ROOT / "data" / "site" / "analysis_tools.json",
                         analyze_url="http://analyze.test", taxablast_url="http://taxablast.test",
                         evolution_url="http://evolution.test", fold_url="http://fold.test",
                         **kwargs)
    return reg, fake, store


def _call(reg, name, args=None, token_id="tok_test"):
    text, is_error = reg.call(name, args or {}, CallContext(token_id=token_id))
    return json.loads(text), is_error


# ---------------------------------------------------------------------------
# Phase 3a: aggregate endpoint (store) + aggregate_dataset / cohort_report / structures
# ---------------------------------------------------------------------------

def test_store_aggregate_counts_filters_and_errors(tmp_path):
    # Load the API-gateway store explicitly: other test modules put a different
    # ``store`` module (tools/vgv_jobs/store.py) on sys.path during a full run.
    import importlib.util
    spec = importlib.util.spec_from_file_location("pvdb_api_store_aggtest",
                                                  API_DIR / "store.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    DatasetStore = mod.DatasetStore

    root = tmp_path / "repo"
    (root / "data").mkdir(parents=True)
    (root / "data" / "demo.tsv").write_text(
        "Species\tFamily\tYear\n"
        "A virus\tPotyviridae\t2020\n"
        "B virus\tPotyviridae\t2020\n"
        "C virus\tGeminiviridae\t2021\n"
        "D virus\tPotyviridae\t2021\n",
        encoding="utf-8")
    store = DatasetStore(str(root), str(tmp_path / "cache"))
    ds = {"id": "demo.items", "path": "data/demo.tsv", "format": "tsv",
          "filter": ["Species", "Family"], "search": ["Species", "Family"]}
    rows, total_groups, dims, notes = store.aggregate(
        ds, {"group_by": ["Family"], "limit": ["10"]})
    assert dims == ["Family"] and total_groups == 2
    assert rows[0] == {"Family": "Potyviridae", "count": 3}
    assert rows[1] == {"Family": "Geminiviridae", "count": 1}

    rows, total_groups, dims, _ = store.aggregate(
        ds, {"group_by": ["Family,Year"], "Family": ["Potyviridae"], "limit": ["5"]})
    assert dims == ["Family", "Year"] and total_groups == 2
    assert int(rows[0]["Year"]) in (2020, 2021) and rows[0]["Family"] == "Potyviridae"

    rows, total_groups, _, _ = store.aggregate(ds, {"group_by": ["Family"], "q": ["Gemin"]})
    assert rows == [{"Family": "Geminiviridae", "count": 1}]

    with pytest.raises(ValueError):
        store.aggregate(ds, {"group_by": [""]})
    with pytest.raises(ValueError):
        store.aggregate(ds, {"group_by": ["Nope"]})
    with pytest.raises(ValueError):
        store.aggregate(ds, {"group_by": ["Family"], "limit": ["999"]})
    with pytest.raises(ValueError):
        store.aggregate(ds, {"group_by": ["Family,Year,Species,Family"]})


def test_aggregate_cohort_and_structures_tools(tmp_path):
    reg, fake, _ = _reg(tmp_path)
    env, err = _call(reg, "aggregate_dataset",
                     {"dataset": "reference.refseqs", "group_by": "VMR_Family", "limit": 10,
                      "filters": {"VMR_Family": "Potyviridae"}})
    assert not err
    assert env["data"]["data"][0]["VMR_Family"] == "Potyviridae"
    call = [c for c in fake.calls if c[1] == "reference/refseqs/aggregate"][-1]
    assert call[2]["group_by"] == "VMR_Family" and call[2]["VMR_Family"] == "Potyviridae"

    env, err = _call(reg, "aggregate_dataset",
                     {"dataset": "reference.refseqs", "group_by": ["Family", "Year", "x", "y"]})
    assert err and env["error"]["code"] == "invalid_arguments"

    env, err = _call(reg, "cohort_report",
                     {"dataset": "reference.refseqs", "filters": {"VMR_Family": "Potyviridae"},
                      "sample_limit": 1, "breakdown_by": ["VMR_Family"]})
    assert not err
    rep = env["data"]
    assert rep["total"] == 12 and len(rep["sample"]) == 1
    assert rep["breakdowns"]["VMR_Family"][0]["count"] == 12

    env, err = _call(reg, "get_structures", {"name": "TYLCV"})
    assert not err
    assert env["data"]["structures"]["records"] == 2
    assert env["data"]["related_datasets"]["rvpsd_proteins"] == "structures.rvpsd.proteins"


# ---------------------------------------------------------------------------
# Phase 3b: multi-provider task lifecycle, reply, similarity search
# ---------------------------------------------------------------------------

def test_submit_task_taxablast_evolution_fold_and_reply(tmp_path):
    reg, fake, store = _reg(tmp_path)
    fasta = ">q1\nACGTACGTACGT\n"

    # TaxaBLAST
    env, err = _call(reg, "submit_task", {"kind": "taxablast", "fasta": fasta,
                                          "params": {"task": "blastn", "max_target_seqs": 10},
                                          "title": "TB demo", "idempotency_key": "tb-1"})
    assert not err
    tb = env["data"]
    assert tb["kind"] == "taxablast" and tb["provider_job_id"] == "tb1"
    assert fake.forms and fake.forms[0][0].endswith("/api/jobs")
    assert fake.forms[0][1]["max_target_seqs"] == "10"
    env, err = _call(reg, "get_analysis_status", {"task_id": tb["task_id"]})
    assert not err and env["data"]["status"] == "completed"
    assert env["data"]["result_url"].endswith("/taxablast/api/jobs/tb1/result.json")
    env, err = _call(reg, "get_analysis_result", {"task_id": tb["task_id"]})
    assert not err and env["data"]["result"]["summary"]["files"][0]["sequences"][0]["qseqid"] == "q1"
    assert any(d["name"] == "download.zip" for d in env["data"]["deliverables"])

    env, err = _call(reg, "submit_task", {"kind": "taxablast", "fasta": fasta,
                                          "params": {"task": "bogus"}})
    assert err and env["error"]["code"] == "invalid_arguments"

    # Evolution via accessions
    env, err = _call(reg, "submit_task", {"kind": "evolution",
                                          "accessions": ["MW001", "MW002", "MW003"],
                                          "params": {"treetime": True}, "title": "Evo demo"})
    assert not err
    evo = env["data"]
    assert evo["kind"] == "evolution" and evo["provider_job_id"].startswith("vgv_")
    sent = [p for p in fake.posts if p[0].endswith("/submit")][-1][1]
    assert sent["accessions"] == ["MW001", "MW002", "MW003"] and sent["treetime"] is True
    env, err = _call(reg, "get_analysis_status", {"task_id": evo["task_id"]})
    assert not err and env["data"]["status"] == "completed"
    env, err = _call(reg, "get_analysis_result", {"task_id": evo["task_id"]})
    assert not err
    assert env["data"]["result"]["job"]["state"] == "done"
    assert any(d["name"] == "alignment" for d in env["data"]["deliverables"])

    env, err = _call(reg, "submit_task", {"kind": "evolution", "accessions": ["a", "b"]})
    assert err and env["error"]["code"] == "invalid_arguments"

    # Fold via accessions
    env, err = _call(reg, "submit_task", {"kind": "fold", "accessions": "P27259,P12345",
                                          "title": "Fold demo"})
    assert not err
    fold = env["data"]
    assert fold["kind"] == "fold" and fold["provider_job_id"] == "1"
    env, err = _call(reg, "get_analysis_status", {"task_id": fold["task_id"]})
    assert not err and env["data"]["status"] == "completed"
    env, err = _call(reg, "get_analysis_result", {"task_id": fold["task_id"]})
    assert not err and env["data"]["deliverables"][0]["url"].endswith("/foldweb/")

    # Fold upload via FASTA
    env, err = _call(reg, "submit_task", {"kind": "fold", "fasta": fasta})
    assert not err and env["data"]["provider_job_id"] == "2"
    assert any(f[0].endswith("/api/job/upload_fasta") for f in fake.forms)

    # reply_analysis: replay stored input under a new title -> new task linked to parent
    env, err = _call(reg, "submit_task", {"kind": "taxablast", "fasta": fasta,
                                          "title": "first run"})
    assert not err
    parent = env["data"]["task_id"]
    env, err = _call(reg, "reply_analysis", {"task_id": parent, "message": "follow-up run",
                                             "idempotency_key": "reply-1"})
    assert not err
    child = env["data"]
    assert child["task_id"] != parent and child["parent_task_id"] == parent
    assert "follow-up run" in child["instructions"]
    assert child["input"]["title"] == "follow-up run"
    assert len(fake.forms) >= 4  # replay submitted again

    # second reply with same idempotency_key returns same child
    env, err = _call(reg, "reply_analysis", {"task_id": parent, "message": "follow-up run",
                                             "idempotency_key": "reply-1"})
    assert not err and env["data"]["task_id"] == child["task_id"]

    # list covers all kinds
    env, err = _call(reg, "list_analyses", {"limit": 50})
    assert not err
    kinds = {t["kind"] for t in env["data"]["tasks"]}
    assert {"taxablast", "evolution", "fold"} <= kinds

    # cancel nested/basic task
    env, err = _call(reg, "submit_task", {"kind": "taxablast", "fasta": fasta})
    tid = env["data"]["task_id"]
    env, err = _call(reg, "cancel_analysis", {"task_id": tid})
    assert not err and env["data"]["status"] == "cancelled"


def test_similarity_search_async_and_paged(tmp_path):
    fake = FakeApi()
    fake.taxablast_full = {"files": [{"filename": "queries.fasta", "sequences": [{
        "qseqid": "q1", "hits": [
            {"sseqid": "NC_001", "pident": 99.0, "evalue": 1e-40, "bitscore": 80.0,
             "length": 30, "qstart": 1, "qend": 30,
             "sseq_ictv": {"lineage": {"Genus": "Tobamovirus"}, "segment_name": "",
                           "isolate_exemplar": "A"}},
            {"sseqid": "NC_002", "pident": 88.0, "evalue": 1e-10, "bitscore": 40.0,
             "length": 30, "qstart": 1, "qend": 30,
             "sseq_ictv": {"lineage": {"Genus": "Tobamovirus"}, "segment_name": "",
                           "isolate_exemplar": "B"}},
        ]}]}]}
    svc = SimilarityService(str(tmp_path / "sim.db"), fake,
                            taxablast_url="http://taxablast.test", public_base="")
    out = svc.submit("tok_a", sequences=">q1\nACGTACGTACGTACGTACGT",
                     task="blastn", max_hits=5, wait_seconds=0)
    assert out["search_id"].startswith("sim_") and len(out["search_id"]) == 36
    assert out["status"] in ("queued", "done")
    assert out["outcome"] in ("pending", "hits")
    assert out["count"] is None or isinstance(out["count"], int)
    if out["status"] == "queued":
        assert out["count"] is None and out["outcome"] == "pending"

    res = svc.get("tok_a", out["search_id"], page=1, page_size=1)
    assert res["status"] == "done" and res["outcome"] == "hits" and res["count"] == 2
    assert len(res["hits"]) == 1 and res["hits"][0]["subject"] == "NC_001"
    res2 = svc.get("tok_a", out["search_id"], page=2, page_size=1)
    assert res2["hits"][0]["subject"] == "NC_002"
    assert res2["timings"]["run_seconds"] > 0

    # token isolation
    with pytest.raises(ToolError) as exc:
        svc.get("tok_b", out["search_id"])
    assert exc.value.code == "not_found"

    # invalid inputs
    with pytest.raises(ToolError):
        svc.submit("tok_a", sequences=">q1\nACGT")  # <10
    with pytest.raises(ToolError):
        svc.submit("tok_a", sequences="[not fasta]")
    with pytest.raises(ToolError):
        svc.submit("tok_a", sequences=">q1\nACGTACGTACGT", task="nope")

    # tool wrapper through registry
    reg, fake2, _ = _reg(tmp_path / "reg")
    env, err = _call(reg, "similarity_search", {"sequences": {"id": "s1", "sequence": "ACGTACGTACGTACGT"}})
    assert err and env["error"]["code"] == "invalid_arguments"  # dict not list/str
    env, err = _call(reg, "similarity_search",
                     {"sequences": [{"id": "s1", "sequence": "ACGTACGTACGTACGT"}], "wait_seconds": 5})
    assert not err and env["data"]["status"] == "done" and env["data"]["count"] == 1
    sid = env["data"]["search_id"]
    env, err = _call(reg, "get_similarity_result", {"search_id": sid, "page_size": 10})
    assert not err and env["data"]["count"] == 1
    env, err = _call(reg, "get_similarity_result", {"search_id": "sim_bad"})
    assert err and env["error"]["code"] == "invalid_arguments"


# ---------------------------------------------------------------------------
# Phase 1: SSO token admin + owner scoping
# ---------------------------------------------------------------------------

def test_sso_token_admin_and_owner_scoping(tmp_path, monkeypatch):
    from starlette.testclient import TestClient
    monkeypatch.setenv("PVDB_SSO_SECRET", "test-secret")
    import pvdb_sso
    monkeypatch.setattr(pvdb_sso, "revocations", lambda: {})

    reg, fake, store = _reg(tmp_path)
    token_store = TokenStore(str(tmp_path / "tokens.db"))
    app = build_app(reg, token_store, admin_key="dev-admin", sso_module=pvdb_sso)
    cookie_a = pvdb_sso.sign_session("u_alice", "a@example.org", secret_value="test-secret")
    cookie_b = pvdb_sso.sign_session("u_bob", "b@example.org", secret_value="test-secret")
    with TestClient(app) as client:
        r = client.get("/api/agent/v2/whoami")
        assert r.json() == {"logged_in": False, "uid": None, "admin_key": False}
        r = client.get("/api/agent/v2/whoami", cookies={"pvdb_sso": cookie_a})
        assert r.json() == {"logged_in": True, "uid": "u_alice", "admin_key": False}

        # anonymous cannot create
        assert client.post("/api/agent/v2/tokens", json={"name": "x"}).status_code == 401

        # alice creates a token -> owner scoped
        r = client.post("/api/agent/v2/tokens", json={"name": "alice-code", "daily_gb": 1},
                        cookies={"pvdb_sso": cookie_a})
        assert r.status_code == 201
        tok = r.json()
        assert tok["owner"] == "u_alice" and tok["token"].startswith("pvdb_ak_")
        assert token_store.verify(tok["token"])["id"] == tok["id"]

        # bob sees none and cannot revoke alice's token
        assert client.get("/api/agent/v2/tokens", cookies={"pvdb_sso": cookie_b}).json()["count"] == 0
        assert client.delete("/api/agent/v2/tokens/" + tok["id"],
                             cookies={"pvdb_sso": cookie_b}).status_code == 404
        # admin key sees all and can revoke
        assert client.get("/api/agent/v2/tokens", headers={"X-Admin-Key": "dev-admin"}).json()["count"] == 1
        # alice token works for MCP (initialize handshake)
        mcp_headers = {"Authorization": "Bearer " + tok["token"],
                       "Content-Type": "application/json",
                       "Accept": "application/json, text/event-stream",
                       "MCP-Protocol-Version": "2025-11-25"}
        init_body = {"jsonrpc": "2.0", "id": 1, "method": "initialize",
                     "params": {"protocolVersion": "2025-11-25", "capabilities": {},
                                "clientInfo": {"name": "pytest", "version": "0.1"}}}
        rp = client.post("/mcp", content=json.dumps(init_body), headers=mcp_headers)
        assert rp.status_code == 200, rp.text
        assert client.delete("/api/agent/v2/tokens/" + tok["id"],
                             cookies={"pvdb_sso": cookie_a}).status_code == 200
        rp = client.post("/mcp", content=json.dumps(init_body), headers=mcp_headers)
        assert rp.status_code == 401


# ---------------------------------------------------------------------------
# Phase 2: in-product /api/agent/chat + audit
# ---------------------------------------------------------------------------

def test_audit_entry_contains_no_message_text_or_secrets():
    entry = build_turn_entry(request_id="r1", message="secret question text ACGTACGT",
                             context="hub",
                             result={"answer": "ok", "stopped": "final",
                                     "steps": [{"step": 1, "tool": "api_catalog",
                                                "args_keys": ["module"], "is_error": False}]},
                             duration_ms=12.5, confirm_mutating=False,
                             client="web", token_id="u_alice")
    blob = json.dumps(entry)
    assert "secret question text" not in blob and "ACGTACGT" not in blob
    assert "u_alice" not in blob  # owner hashed
    assert entry["prompt_sha256"] == prompt_sha256()
    assert entry["steps"][0]["tool"] == "api_catalog"
    p = Path(".cache_test_audit.jsonl")
    try:
        log_agent_turn(str(p), entry)
        line = json.loads(p.read_text(encoding="utf-8").strip())
        assert line["request_id"] == "r1"
    finally:
        p.unlink(missing_ok=True)


def test_agent_chat_endpoint_read_only_and_confirmation(tmp_path, monkeypatch):
    from flask import Flask
    sys.path.insert(0, str(ROOT / "src/tools/virus_primer"))
    import agent_chat

    audit_path = tmp_path / "audit.jsonl"
    cfg = {
        "PVDB_API_URL": "http://api.test/api/v1",
        "PVDB_AGENT_TASKS_DB": str(tmp_path / "tasks.db"),
        "PVDB_AGENT_CHAT_LOG": str(audit_path),
        "PVDB_ANALYZE_URL": "http://analyze.test",
        "PVDB_TAXABLAST_URL": "http://taxablast.test",
        "PVDB_EVOLUTION_URL": "http://evolution.test",
        "PVDB_FOLD_URL": "http://fold.test",
        "AI_MODEL": "deepseek-chat",
        "PVDB_AGENT_SKILL_ROUTER": "0",
    }
    # Replace the registry factory's ApiClient with our in-memory FakeApi
    fake = FakeApi()
    real_build = agent_chat.build_registry

    def build_with_fake(*args, **kwargs):
        kwargs["api"] = fake
        return real_build(*args, **kwargs)

    monkeypatch.setattr(agent_chat, "build_registry", build_with_fake)

    def make_llm(mode):
        state = {"n": 0}

        def llm(messages, tools):
            state["n"] += 1
            if state["n"] == 1:
                if mode == "read":
                    return {"role": "assistant", "content": "", "tool_calls": [{
                        "id": "c1", "type": "function",
                        "function": {"name": "resolve_virus_name",
                                     "arguments": json.dumps({"query": "TYLCV"})}}]}
                return {"role": "assistant", "content": "", "tool_calls": [{
                    "id": "c2", "type": "function",
                    "function": {"name": "submit_analysis",
                                 "arguments": json.dumps({"tool": "end_to_end",
                                                          "fasta": ">s1\nACGTACGT\n"})}}]}
            # Ensure a tool envelope arrived before the final answer
            assert any(m.get("role") == "tool" for m in messages)
            return {"role": "assistant", "content": "Tool answer ready."}
        return llm

    current = {"mode": "read"}

    def llm_factory(user_key, cfg_):
        return make_llm(current["mode"])

    app = Flask(__name__)
    agent_chat.register_agent_chat_routes(app, llm_factory=llm_factory, config=cfg)
    client = app.test_client()

    # validation
    assert client.post("/api/agent/chat", json={}).status_code == 400
    assert client.post("/api/agent/chat", json={"message": "x" * 9000}).status_code == 413
    assert client.post("/api/agent/chat", json={"message": "hi", "confirm_mutating": "yes"}).status_code == 400

    # read-only tool runs automatically
    r = client.post("/api/agent/chat", json={"message": "resolve TYLCV", "context": "hub"})
    assert r.status_code == 200
    d = r.get_json()
    assert d["ok"] is True and d["stopped"] == "final"
    assert d["answer"] == "Tool answer ready."
    assert d["steps"][0]["tool"] == "resolve_virus_name" and d["steps"][0]["is_error"] is False
    assert d["prompt_sha256"] == prompt_sha256()

    # mutating tool waits for confirmation
    current["mode"] = "mutate"
    r = client.post("/api/agent/chat", json={"message": "run end_to_end"})
    assert r.status_code == 200
    d = r.get_json()
    assert d["stopped"] == "confirmation_required"
    assert d["pending_calls"][0]["tool"] == "submit_analysis"
    assert len(fake.posts) == 0  # nothing executed

    # confirmation executes the job and completes
    r = client.post("/api/agent/chat", json={"message": "run end_to_end", "confirm_mutating": True})
    assert r.status_code == 200
    d = r.get_json()
    assert d["stopped"] == "final" and d["answer"] == "Tool answer ready."
    assert len(fake.posts) == 1 and fake.posts[0][0].endswith("/jobs")

    # audit log: one line per turn, no message plaintext
    lines = [json.loads(x) for x in audit_path.read_text(encoding="utf-8").splitlines() if x.strip()]
    assert len(lines) == 3
    assert all("message_sha256" in x and "steps" in x for x in lines)
    assert "run end_to_end" not in audit_path.read_text(encoding="utf-8")
    assert lines[-1]["confirm_mutating"] is True
