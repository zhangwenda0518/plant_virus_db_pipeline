#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""End-to-end upstream/downstream verification of the PVDB agent chain.

Starts three real services on loopback (no external network, temp databases):

1. ``src/web/api_gateway/app.py``      — REST API v1 (catalog, datasets, aggregate)
2. ``tools/analyze_jobs/app.py``  — Analyze job engine (real end_to_end on TMV)
3. ``agent_runtime/server.py``    — hosted MCP (Streamable HTTP, tools/list, tools/call)

Then acts as an MCP client and walks the full chain:
  token → initialize → tools/list → api_catalog / aggregate_dataset /
  dataset_query / cohort_report / resolve_virus_name / get_sequence /
  plan_local_analysis → submit_analysis (real TMV FASTA) → poll status →
  get_analysis_result → fetch job files/zip → export_task_result
  (html / markdown / csv / svg) → list_analyses.

Writes ``out/e2e_chain_verify.json`` + ``out/e2e_chain_verify.md`` (and the
exported example report ``out/e2e_tmv_report.html``).  Exit 0 only if all
checks pass.

Usage::

    python scripts/verify_agent_chain.py
"""
from __future__ import annotations

import importlib.util
import json
import os
import socket
import sys
import tempfile
import threading
import time
import zipfile
from pathlib import Path
from typing import Any, Dict, List, Optional

import requests

ROOT = Path(__file__).resolve().parents[1]
API_DIR = ROOT / "src/web/api_gateway"
ANALYZE_DIR = ROOT / "src/web/tools" / "analyze_jobs"
OUT_DIR = ROOT / "out"
TMV_FASTA = ROOT / "src/web/site" / "examples" / "input" / "tmv_NC_001367.1.fasta"
if str(API_DIR) not in sys.path:
    sys.path.insert(0, str(API_DIR))


def _load_module(name: str, path: Path, prepend_dir: Path):
    old_path = list(sys.path)
    sys.path.insert(0, str(prepend_dir))
    try:
        spec = importlib.util.spec_from_file_location(name, path)
        if spec is None or spec.loader is None:
            raise RuntimeError("cannot load %s" % path)
        mod = importlib.util.module_from_spec(spec)
        sys.modules[name] = mod
        spec.loader.exec_module(mod)
        return mod
    finally:
        sys.path[:] = old_path


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


class CheckLog:
    def __init__(self):
        self.items: List[Dict[str, Any]] = []

    def check(self, name: str, ok: bool, detail: str = "") -> bool:
        self.items.append({"name": name, "ok": bool(ok), "detail": str(detail)[:600]})
        print("%-4s %-42s %s" % ("ok" if ok else "FAIL", name, str(detail)[:160].replace("\n", " ")))
        return bool(ok)

    def summary(self) -> Dict[str, Any]:
        n = len(self.items)
        passed = sum(1 for x in self.items if x["ok"])
        return {"n": n, "passed": passed, "failed": n - passed,
                "ok": passed == n}


class McpClient:
    def __init__(self, base: str, token: Optional[str] = None):
        self.base = base.rstrip("/")
        self.token = token
        self.session_id: Optional[str] = None
        self._id = 0
        self.http = requests.Session()

    def _headers(self) -> Dict[str, str]:
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
            "MCP-Protocol-Version": "2025-11-25",
        }
        if self.token:
            headers["Authorization"] = "Bearer " + self.token
        if self.session_id:
            headers["Mcp-Session-Id"] = self.session_id
        return headers

    def _post(self, payload: Dict[str, Any], timeout: float = 120.0) -> Dict[str, Any]:
        r = self.http.post(self.base + "/mcp", json=payload, headers=self._headers(),
                           timeout=timeout)
        if r.status_code != 200:
            raise RuntimeError("MCP HTTP %d: %s" % (r.status_code, r.text[:300]))
        sid = r.headers.get("mcp-session-id")
        if sid:
            self.session_id = sid
        body = r.json()
        if "error" in body:
            raise RuntimeError("MCP error: %s" % body["error"])
        return body.get("result") or {}

    def initialize(self) -> Dict[str, Any]:
        result = self._post({
            "jsonrpc": "2.0", "id": 1, "method": "initialize",
            "params": {"protocolVersion": "2025-11-25", "capabilities": {},
                       "clientInfo": {"name": "pvdb-e2e", "version": "1.0"}},
        })
        self.http.post(self.base + "/mcp", headers=self._headers(), timeout=30,
                       json={"jsonrpc": "2.0", "method": "notifications/initialized"})
        return result

    def list_tools(self) -> List[Dict[str, Any]]:
        result = self._post({"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}})
        return result.get("tools") or []

    def call(self, name: str, arguments: Optional[Dict[str, Any]] = None,
             timeout: float = 120.0) -> tuple:
        """Return (envelope_dict, is_error)."""
        self._id += 1
        result = self._post({
            "jsonrpc": "2.0", "id": 100 + self._id, "method": "tools/call",
            "params": {"name": name, "arguments": arguments or {}},
        }, timeout=timeout)
        content = result.get("content") or []
        text = content[0].get("text", "") if content else ""
        try:
            envelope = json.loads(text)
        except ValueError:
            envelope = {"raw": text}
        return envelope, bool(result.get("isError"))


def _start_flask(app, name: str):
    from werkzeug.serving import make_server
    server = make_server("127.0.0.1", 0, app, threaded=True)
    port = server.server_port
    thread = threading.Thread(target=server.serve_forever, name="e2e-%s" % name, daemon=True)
    thread.start()
    return server, port


def run(verbose: bool = True) -> Dict[str, Any]:
    log = CheckLog()
    tmp = Path(tempfile.mkdtemp(prefix="pvdb_e2e_"))
    out: Dict[str, Any] = {"started_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                           "tmp": str(tmp), "checks": [], "artifacts": {}}
    servers: List[Any] = []
    uv_server = None
    uv_thread = None
    try:
        # -- service 1: API gateway -------------------------------------
        os.environ["PVDB_ROOT"] = str(ROOT)
        os.environ["PVDB_API_CACHE"] = str(tmp / "api_cache")
        api_mod = _load_module("pvdb_api_gateway_e2e", API_DIR / "app.py", API_DIR)
        api_server, api_port = _start_flask(api_mod.app, "api")
        servers.append(api_server)
        api_base = "http://127.0.0.1:%d/api/v1" % api_port
        r = requests.get(api_base + "/health", timeout=30)
        log.check("api_gateway_health", r.status_code == 200 and r.json().get("status") == "ok",
                  "HTTP %s" % r.status_code)
        cat = requests.get(api_base, timeout=60).json()
        agg_in_catalog = any("aggregate" in str(ep.get("endpoint", ""))
                             for ep in (cat.get("custom_endpoints") or []))
        log.check("api_catalog_lists_aggregate", agg_in_catalog,
                  "modules=%d custom=%d" % (len(cat.get("modules") or {}), len(cat.get("custom_endpoints") or [])))

        # -- service 2: Analyze job service -----------------------------
        analyze_mod = _load_module("pvdb_analyze_jobs_e2e", ANALYZE_DIR / "app.py", ANALYZE_DIR)
        analyze_app = analyze_mod.create_app(jobs_dir=str(tmp / "analyze_jobs"))
        analyze_server, analyze_port = _start_flask(analyze_app, "analyze")
        servers.append(analyze_server)
        analyze_base = "http://127.0.0.1:%d" % analyze_port
        r = requests.get(analyze_base + "/health", timeout=30)
        log.check("analyze_service_health", r.status_code == 200 and r.json().get("ok") is True,
                  "HTTP %s" % r.status_code)

        # -- service 3: hosted agent runtime (uvicorn) ------------------
        from agent_runtime.server import build_app
        from agent_runtime.pvdb_tools import ApiClient, build_registry
        from agent_runtime.tasks import TaskStore
        from agent_runtime.tokens import TokenStore
        import uvicorn

        token_store = TokenStore(str(tmp / "tokens.db"))
        task_store = TaskStore(str(tmp / "tasks.db"))
        registry = build_registry(
            api=ApiClient(api_base), task_store=task_store,
            analyze_url=analyze_base,
            taxablast_url="http://127.0.0.1:1", evolution_url="http://127.0.0.1:1",
            fold_url="http://127.0.0.1:1")
        agent_app = build_app(registry, token_store, admin_key="e2e-admin")
        agent_port = _free_port()
        agent_base = "http://127.0.0.1:%d" % agent_port
        config = uvicorn.Config(agent_app, host="127.0.0.1", port=agent_port,
                                log_level="error", access_log=False)
        uv_server = uvicorn.Server(config)
        uv_thread = threading.Thread(target=uv_server.run, name="e2e-agent", daemon=True)
        uv_thread.start()
        healthy = False
        for _ in range(100):
            try:
                if requests.get(agent_base + "/health", timeout=1).status_code == 200:
                    healthy = True
                    break
            except Exception:
                time.sleep(0.1)
        log.check("agent_runtime_health", healthy, agent_base)

        # -- token + MCP handshake ---------------------------------------
        r = requests.post(agent_base + "/api/agent/v2/tokens",
                          headers={"X-Admin-Key": "e2e-admin"},
                          json={"name": "e2e", "ttl_days": 1, "daily_gb": 0.01}, timeout=30)
        token = (r.json() or {}).get("token", "") if r.status_code == 201 else ""
        log.check("token_admin_create", bool(token and token.startswith("pvdb_ak_")),
                  "HTTP %s prefix=%s" % (r.status_code, token[:12]))
        mcp = McpClient(agent_base, token)
        init = mcp.initialize()
        log.check("mcp_initialize", bool(init.get("serverInfo")),
                  "server=%s" % (init.get("serverInfo") or {}).get("name"))
        tools = mcp.list_tools()
        names = sorted(t["name"] for t in tools)
        log.check("mcp_tools_list", len(tools) == 23 and "export_task_result" in names,
                  "%d tools" % len(tools))

        # -- upstream reads through MCP -> local API --------------------
        env, err = mcp.call("api_catalog", {"module": "reference"})
        log.check("mcp_api_catalog", (not err) and "reference" in ((env.get("data") or {}).get("modules") or {}),
                  "snapshot=%s" % ((env.get("provenance") or {}).get("snapshot") or {}).get("checked_on"))

        env, err = mcp.call("aggregate_dataset",
                            {"dataset": "reference.refseqs", "group_by": "VMR_Family", "limit": 3})
        agg = env.get("data") or {}
        rows = agg.get("data") or []
        log.check("mcp_aggregate_dataset",
                  (not err) and len(rows) == 3 and isinstance(rows[0].get("count"), int)
                  and agg.get("meta", {}).get("total_groups", 0) > 3,
                  "rows=%s total_groups=%s top=%s" % (
                      len(rows), agg.get("meta", {}).get("total_groups"), rows[0] if rows else None))

        env, err = mcp.call("dataset_query",
                            {"dataset": "reference.refseqs",
                             "filters": {"VMR_Family": "Potyviridae"},
                             "fields": "Accession,Species_ICTV", "page_size": 2})
        dq = env.get("data") or {}
        log.check("mcp_dataset_query",
                  (not err) and dq.get("meta", {}).get("total", 0) > 0 and len(dq.get("data") or []) == 2,
                  "total=%s rows=%s" % (dq.get("meta", {}).get("total"), len(dq.get("data") or [])))

        env, err = mcp.call("cohort_report",
                            {"dataset": "reference.refseqs",
                             "filters": {"VMR_Family": "Potyviridae"},
                             "sample_limit": 2, "breakdown_by": "VMR_Family"})
        rep = env.get("data") or {}
        log.check("mcp_cohort_report",
                  (not err) and rep.get("total", 0) > 0 and len(rep.get("sample") or []) == 2
                  and bool(rep.get("breakdowns", {}).get("VMR_Family")),
                  "total=%s sample=%d" % (rep.get("total"), len(rep.get("sample") or [])))

        env, err = mcp.call("resolve_virus_name", {"query": "TYLCV"})
        names_out = ((env.get("data") or {}).get("data") or [])
        log.check("mcp_resolve_virus_name", (not err) and bool(names_out),
                  "first=%s" % (names_out[0].get("ICTV_Name") if names_out else None))

        env, err = mcp.call("get_sequence", {"accessions": "NC_001367.1", "format": "fasta"})
        fasta_out = (env.get("data") or {}).get("fasta") or ""
        log.check("mcp_get_sequence", (not err) and fasta_out.startswith(">") and "ACGT" in fasta_out,
                  "%d chars" % len(fasta_out))

        env, err = mcp.call("plan_local_analysis",
                            {"tool": "end_to_end", "input_file": "tmv.fa",
                             "params": {"min_len": 300}})
        plan = env.get("data") or {}
        curl = ((plan.get("steps") or [{}])[0]).get("curl", "")
        log.check("mcp_plan_local_analysis",
                  (not err) and "/analyze/api/jobs" in curl and "min_len" in curl,
                  "overrides=%d" % len(plan.get("overrides") or []))

        # -- downstream task: submit real TMV FASTA ---------------------
        fasta = TMV_FASTA.read_text(encoding="utf-8")
        env, err = mcp.call("submit_analysis",
                            {"tool": "end_to_end", "fasta": fasta, "title": "E2E TMV",
                             "params": {"min_len": 200, "max_sequences": 5},
                             "idempotency_key": "e2e-tmv-1"})
        task = env.get("data") or {}
        task_id = task.get("task_id") or ""
        job_id = task.get("provider_job_id") or ""
        log.check("mcp_submit_analysis",
                  (not err) and task_id.startswith("task_") and bool(job_id),
                  "task=%s job=%s" % (task_id, job_id))

        # idempotent retry -> same task, no second job
        env_i, err_i = mcp.call("submit_analysis",
                                {"tool": "end_to_end", "fasta": fasta, "title": "E2E TMV",
                                 "params": {"min_len": 200, "max_sequences": 5},
                                 "idempotency_key": "e2e-tmv-1"})
        log.check("mcp_idempotent_retry",
                  (not err_i) and (env_i.get("data") or {}).get("task_id") == task_id,
                  "same_task=%s" % ((env_i.get("data") or {}).get("task_id") == task_id))

        status = "unknown"
        progress = []
        deadline = time.time() + 120
        while time.time() < deadline:
            env_s, err_s = mcp.call("get_analysis_status", {"task_id": task_id})
            st = env_s.get("data") or {}
            status = st.get("status") or status
            progress.append("%s:%s" % (status, st.get("progress")))
            if status in ("completed", "failed", "cancelled"):
                break
            time.sleep(0.5)
        log.check("mcp_job_completed", status == "completed",
                  "status=%s stages=%s" % (status, " → ".join(progress[-5:])))

        env_r, err_r = mcp.call("get_analysis_result", {"task_id": task_id})
        res = env_r.get("data") or {}
        summary = ((res.get("result") or {}).get("summary") or {})
        primary = summary.get("primary_query_id") or ((res.get("result") or {}).get("primary_query_id"))
        log.check("mcp_analysis_result",
                  (not err_r) and res.get("status") == "completed"
                  and summary.get("n_classified") == 1 and primary == "NC_001367.1"
                  and bool(res.get("deliverables")),
                  "n_classified=%s primary=%s deliverables=%d" % (
                      summary.get("n_classified"), primary, len(res.get("deliverables") or [])))

        # -- direct artifact checks (result JSON, files, zip) -----------
        rr = requests.get(analyze_base + "/jobs/%s/result" % job_id, timeout=30)
        full = rr.json() if rr.status_code == 200 else {}
        log.check("analyze_result_payload",
                  rr.status_code == 200 and full.get("schema") == "pvdb-analyze/1"
                  and "blocks" in full and full.get("summary", {}).get("n_classified") == 1,
                  "HTTP %s keys=%s" % (rr.status_code, sorted(full.keys())[:8]))

        ts = requests.get(analyze_base + "/jobs/%s/files/summary.tsv" % job_id, timeout=30)
        log.check("analyze_file_summary_tsv",
                  ts.status_code == 200 and "NC_001367.1" in ts.text and "Tobamovirus tabaci" in ts.text,
                  "%d bytes" % len(ts.text))

        zr = requests.get(analyze_base + "/jobs/%s/download.zip" % job_id, timeout=60)
        znames = []
        if zr.status_code == 200:
            import io
            with zipfile.ZipFile(io.BytesIO(zr.content)) as zf:
                znames = sorted(zf.namelist())
        expected_files = {"summary.tsv", "blocks.json", "closest_hits.tsv", "orfs.tsv",
                          "tree.newick", "manifest.json"}
        log.check("analyze_download_zip",
                  zr.status_code == 200 and expected_files.issubset(set(znames)),
                  "files=%s" % znames)

        # -- export + visualization through MCP --------------------------
        html_out = {}
        env_e, err_e = mcp.call("export_task_result", {"task_id": task_id, "format": "html"})
        html_out = env_e.get("data") or {}
        html_content = html_out.get("content") or ""
        log.check("export_task_result_html",
                  (not err_e) and "<!DOCTYPE html>" in html_content and "<svg" in html_content
                  and "NC_001367.1" in html_content and "Tobamovirus tabaci" in html_content
                  and len(html_out.get("sha256") or "") == 64,
                  "bytes=%s sha=%s" % (html_out.get("bytes"), (html_out.get("sha256") or "")[:12]))
        if html_content:
            target = OUT_DIR / "e2e_tmv_report.html"
            OUT_DIR.mkdir(parents=True, exist_ok=True)
            target.write_text(html_content, encoding="utf-8")
            out["artifacts"]["html_report"] = str(target)

        for fmt, marker in (("markdown", "# PVDB analysis report"), ("csv", "query_id,"),
                            ("svg", "<svg"), ("json", '"primary_query_id"')):
            env_f, err_f = mcp.call("export_task_result", {"task_id": task_id, "format": fmt})
            data_f = env_f.get("data") or {}
            content_f = data_f.get("content") or ""
            log.check("export_task_result_%s" % fmt,
                      (not err_f) and marker in content_f and bool(data_f.get("filename"))
                      and len(data_f.get("sha256") or "") == 64,
                      "file=%s bytes=%s" % (data_f.get("filename"), data_f.get("bytes")))

        # -- listing ----------------------------------------------------
        env_l, err_l = mcp.call("list_analyses", {"limit": 10})
        tasks_list = (env_l.get("data") or {}).get("tasks") or []
        log.check("mcp_list_analyses",
                  (not err_l) and any(t.get("task_id") == task_id for t in tasks_list),
                  "count=%d" % len(tasks_list))

        # -- error contract through MCP ---------------------------------
        env_bad, err_bad = mcp.call("dataset_query", {"dataset": "bad-id"})
        log.check("mcp_schema_error_contract",
                  err_bad and (env_bad.get("error") or {}).get("code") == "invalid_arguments"
                  and (env_bad.get("error") or {}).get("help_url"),
                  "code=%s" % (env_bad.get("error") or {}).get("code"))

    except Exception as exc:  # noqa: BLE001
        import traceback
        traceback.print_exc()
        log.check("harness_exception", False, "%s: %s" % (type(exc).__name__, exc))
    finally:
        if uv_server is not None:
            try:
                uv_server.should_exit = True
            except Exception:
                pass
        if uv_thread is not None:
            uv_thread.join(timeout=5)
        for srv in servers:
            try:
                srv.shutdown()
            except Exception:
                pass

    out["checks"] = log.items
    out["summary"] = log.summary()
    out["finished_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    (OUT_DIR / "e2e_chain_verify.json").write_text(
        json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    lines = ["# PVDB agent chain — end-to-end verification", "",
             "- Started: %s" % out["started_at"],
             "- Finished: %s" % out["finished_at"],
             "- Result: **%d/%d checks passed**" % (out["summary"]["passed"], out["summary"]["n"]),
             "", "| Check | Result | Detail |", "|---|---|---|"]
    for item in log.items:
        lines.append("| `%s` | %s | %s |" % (
            item["name"], "ok" if item["ok"] else "FAIL",
            item["detail"].replace("|", "\\|")))
    lines.append("")
    (OUT_DIR / "e2e_chain_verify.md").write_text("\n".join(lines), encoding="utf-8")
    return out


def main(argv: Optional[List[str]] = None) -> int:
    result = run()
    ok = bool(result["summary"]["ok"])
    print("\n%d/%d checks passed — wrote out/e2e_chain_verify.{json,md}" % (
        result["summary"]["passed"], result["summary"]["n"]))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
