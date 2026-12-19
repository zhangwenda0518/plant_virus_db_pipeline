# -*- coding: utf-8 -*-
"""Live production verification for the 2026-12-18 deployment.

Runs on the production host (reads the local SSO secret to exercise the
hosted agent token API end-to-end, then revokes the test token).  Prints a
JSON report to stdout; exits non-zero on failure.
"""
from __future__ import annotations

import json
import ssl
import sys
import time
from pathlib import Path

import requests

BASE = "https://127.0.0.1"
ROOT = Path("/opt/plant_virus_db/plant_virus_db_pipeline")
sys.path.insert(0, str(ROOT / "src/web/tools"))
import pvdb_sso  # noqa: E402

S = requests.Session()
S.verify = False
requests.packages.urllib3.disable_warnings()  # type: ignore[attr-defined]
checks = []


def check(name, cond, detail=""):
    checks.append({"name": name, "ok": bool(cond), "detail": detail})
    print(("ok   " if cond else "FAIL ") + name + (" — " + str(detail) if detail else ""))
    return bool(cond)


def parse_mcp(resp):
    ctype = resp.headers.get("content-type", "")
    if "text/event-stream" in ctype:
        out = []
        for line in resp.text.splitlines():
            if line.startswith("data:"):
                try:
                    out.append(json.loads(line[5:].strip()))
                except ValueError:
                    pass
        return out[-1] if out else {}
    try:
        return resp.json()
    except Exception:
        return {"raw": resp.text[:300]}


def main():
    # 1) Analyze live E2E with guest cookie
    fasta = (ROOT / "src/web/site/examples/input/tmv_NC_001367.1.fasta").read_text(encoding="utf-8")
    r = S.post(BASE + "/analyze/api/jobs", json={
        "fasta": fasta,
        "params": {"min_len": 200, "tree_top_n": 2},
        "title": "Deploy verification 20261218",
    }, timeout=30)
    data = r.json() if r.headers.get("content-type", "").startswith("application/json") else {}
    job_id = data.get("job_id", "")
    check("analyze_submit", r.status_code == 202 and bool(job_id), "%s %s" % (r.status_code, job_id))
    guest_cookie = S.cookies.get("pvdb_guest", "")
    check("analyze_guest_cookie", bool(guest_cookie), guest_cookie[:10])
    status = {}
    deadline = time.time() + 90
    while time.time() < deadline and job_id:
        rs = S.get(BASE + "/analyze/api/jobs/" + job_id, timeout=15)
        status = rs.json() if rs.ok else {}
        if status.get("status") in ("complete", "error"):
            break
        time.sleep(0.5)
    check("analyze_job_complete", status.get("status") == "complete",
          "status=%s progress=%s stage=%s" % (status.get("status"), status.get("progress"), status.get("stage")))
    if job_id and status.get("status") == "complete":
        res = S.get(BASE + "/analyze/api/jobs/%s/result" % job_id, timeout=30)
        rd = res.json() if res.ok else {}
        check("analyze_result", res.status_code == 200 and "blocks" in rd and "summary" in rd,
              "primary=%s" % ((rd.get("summary") or {}).get("primary_query_id")))
        zres = S.get(BASE + "/analyze/api/jobs/%s/download.zip" % job_id, timeout=30)
        check("analyze_download_zip", zres.status_code == 200 and len(zres.content) > 1000,
              len(zres.content))

        # 2) Task Center ownership / progress / lookup / UI
        rj = S.get(BASE + "/task-center/api/jobs?limit=50", timeout=15)
        jd = rj.json() if rj.ok else {}
        mine = [j for j in (jd.get("jobs") or []) if j.get("job_id") == job_id]
        check("taskcenter_api_jobs_contains_job", rj.status_code == 200 and len(mine) == 1,
              "count=%s" % jd.get("count"))
        if mine:
            jgj = mine[0]
            check("taskcenter_job_payload",
                  jgj.get("status") == "complete" and jgj.get("progress") == 100
                  and jgj.get("stage") == "done" and jgj.get("title") == "Deploy verification 20261218"
                  and jgj.get("url") == "/analyze/?jobID=" + job_id
                  and "owner" not in jgj,
                  "status=%s progress=%s stage=%s" % (jgj.get("status"), jgj.get("progress"), jgj.get("stage")))
        lr = S.get(BASE + "/task-center/api/lookup", params={"jobID": job_id}, timeout=15)
        ld = lr.json() if lr.ok else {}
        check("taskcenter_api_lookup", lr.status_code == 200 and (ld.get("job") or {}).get("job_id") == job_id,
              ld.get("job", {}).get("status"))
        html = S.get(BASE + "/task-center/", params={"jobID": job_id}, timeout=15).text
        check("taskcenter_lookup_page",
              job_id in html and "Copy Job ID" in html and "Open result" in html
              and 'data-job-id="%s"' % job_id in html,
              "bytes=%d" % len(html))
        ahtml = S.get(BASE + "/analyze/", params={"jobID": job_id}, timeout=15).text
        check("analyze_result_page_assets",
              "result-jobid" in ahtml and "copy-jobid" in ahtml and "resume-task" in ahtml,
              "bytes=%d" % len(ahtml))
    else:
        check("analyze_result", False, "job not complete")

    # 3) Hosted agent token API + MCP handshake (SSO -> token -> tools/list -> call -> revoke)
    uid = "u_deploy_verify_20261218"
    cookie = pvdb_sso.sign_session(uid, "deploy-verify@local")
    S2 = requests.Session()
    S2.verify = False
    S2.cookies.set("pvdb_sso", cookie)
    w = S2.get(BASE + "/api/agent/v2/whoami", timeout=15)
    check("agent_whoami_sso", w.status_code == 200 and w.json().get("logged_in") is True,
          w.text[:160])
    tr = S2.post(BASE + "/api/agent/v2/tokens", json={"name": "deploy-verify", "ttl_days": 1},
                 timeout=15)
    tdata = tr.json() if tr.headers.get("content-type", "").startswith("application/json") else {}
    token = tdata.get("token") or (tdata.get("data") or {}).get("token", "")
    token_id = tdata.get("id") or tdata.get("token_id") or (tdata.get("data") or {}).get("id", "")
    check("agent_token_create", tr.status_code == 201 and token.startswith("pvdb_ak_"),
          "id=%s %s" % (token_id, tr.status_code))
    if token:
        mheaders = {
            "Authorization": "Bearer " + token,
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
        }
        noauth = requests.post(BASE + "/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "initialize",
                                 "params": {"protocolVersion": "2025-03-26", "capabilities": {},
                                            "clientInfo": {"name": "verify", "version": "1"}}},
                               verify=False, timeout=15)
        check("mcp_no_auth_401", noauth.status_code == 401, noauth.status_code)
        init = requests.post(BASE + "/mcp", json={
            "jsonrpc": "2.0", "id": 1, "method": "initialize",
            "params": {"protocolVersion": "2025-03-26", "capabilities": {},
                       "clientInfo": {"name": "deploy-verify", "version": "1"}},
        }, headers=mheaders, verify=False, timeout=30)
        sid = init.headers.get("mcp-session-id", "")
        init_msg = parse_mcp(init)
        check("mcp_initialize", init.status_code == 200 and "result" in init_msg,
              "status=%s session=%s" % (init.status_code, bool(sid)))
        sh = dict(mheaders)
        if sid:
            sh["Mcp-Session-Id"] = sid
        # notifications/initialized (notifications have no id / no response body)
        requests.post(BASE + "/mcp", json={"jsonrpc": "2.0", "method": "notifications/initialized"},
                      headers=sh, verify=False, timeout=15)
        tl = requests.post(BASE + "/mcp", json={"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
                           headers=sh, verify=False, timeout=30)
        tl_msg = parse_mcp(tl)
        tools = ((tl_msg.get("result") or {}).get("tools") or [])
        check("mcp_tools_list_36", tl.status_code == 200 and len(tools) == 36,
              "count=%d" % len(tools))
        names = {t.get("name") for t in tools}
        check("mcp_expected_tools",
              {"api_catalog", "dataset_query", "virus_profile", "submit_analysis",
               "export_task_result", "aggregate_dataset", "similarity_search",
               "suggest_names", "search_primers", "search_diseases", "get_control_measures",
               "get_molecular_phylogeny", "sequence_stats", "wait_for_analysis",
               "get_analysis_events", "knowledge_query", "docking_catalog", "sra_query",
               "design_primers", "classify_contigs"} <= names,
              len(names))
        tc = requests.post(BASE + "/mcp", json={
            "jsonrpc": "2.0", "id": 3, "method": "tools/call",
            "params": {"name": "api_catalog", "arguments": {}},
        }, headers=sh, verify=False, timeout=30)
        tc_msg = parse_mcp(tc)
        content = ((tc_msg.get("result") or {}).get("content") or [])
        text = content[0].get("text", "") if content else ""
        try:
            env = json.loads(text)
        except Exception:
            env = {}
        check("mcp_tool_call_api_catalog",
              tc.status_code == 200 and not tc_msg.get("error")
              and isinstance(env.get("data"), (dict, list)) and "provenance" in env,
              text[:120])
    if token_id:
        rv = S2.delete(BASE + "/api/agent/v2/tokens/" + token_id, timeout=15)
        check("agent_token_revoke", rv.status_code == 200 and rv.json().get("revoked") is True,
              rv.text[:120])
        if token:
            after = requests.post(BASE + "/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "initialize",
                                   "params": {"protocolVersion": "2025-03-26", "capabilities": {},
                                              "clientInfo": {"name": "verify", "version": "1"}}},
                                  headers={"Authorization": "Bearer " + token,
                                           "Content-Type": "application/json",
                                           "Accept": "application/json, text/event-stream"},
                                  verify=False, timeout=15)
            check("mcp_revoked_token_401", after.status_code == 401, after.status_code)

    # 4) In-product agent chat route (basic LLM round-trip; skips tools)
    try:
        cr = S.post(BASE + "/api/agent/chat", json={
            "message": "Reply with exactly: OK", "max_steps": 1, "context": "deploy-verify",
        }, timeout=60)
        cj = cr.json() if cr.headers.get("content-type", "").startswith("application/json") else {}
        check("agent_chat_live", cr.status_code == 200 and cj.get("ok") is True and bool(cj.get("answer")),
              "status=%s stopped=%s answer=%r" % (cr.status_code, cj.get("stopped"), str(cj.get("answer"))[:60]))
    except Exception as exc:
        check("agent_chat_live", False, "%s: %s" % (type(exc).__name__, str(exc)[:120]))

    failed = [c for c in checks if not c["ok"]]
    print("\n%d/%d checks passed" % (len(checks) - len(failed), len(checks)))
    print(json.dumps({"job_id": job_id, "checks": checks}, ensure_ascii=False))
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
