# -*- coding: utf-8 -*-
"""Task UX contract tests: page jump, resident tasks, completion prompts, job IDs."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from flask import Flask

ROOT = Path(__file__).resolve().parents[1]
for path in (ROOT, ROOT / "src/web/tools", ROOT / "src/web/tools" / "vgv_jobs"):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

import pvdb_jobs as jobs  # noqa: E402
import pvdb_sso  # noqa: E402
import task_center  # noqa: E402

GUEST = "g_" + "c" * 32


@pytest.fixture()
def tc_app(tmp_path, monkeypatch):
    monkeypatch.setenv("PVDB_JOB_REGISTRY", str(tmp_path / "jobs.sqlite"))
    monkeypatch.setenv("PVDB_SSO_SECRET", "test-secret")
    monkeypatch.setenv("PVDB_SSO_REVOCATIONS", str(tmp_path / "revocations.json"))
    with jobs._connect():
        pass
    app = Flask("pvdb_task_ux_test")
    app.register_blueprint(task_center.make_task_center_blueprint({}))
    return app


def test_api_jobs_own_list_progress_and_guest_cookie(tc_app):
    client = tc_app.test_client()
    res = client.get("/task-center/api/jobs")
    assert res.status_code == 200
    data = res.get_json()
    assert data["ok"] is True and data["jobs"] == []
    set_cookie = res.headers.get("Set-Cookie") or ""
    assert "pvdb_guest=" in set_cookie
    guest = set_cookie.split("pvdb_guest=", 1)[1].split(";", 1)[0]
    assert pvdb_sso.GUEST_RE.match(guest)

    jobs.register_job(
        "analyze", "anl_20261218_010101_aaaaaaaa", owner=guest, title="My analyzing job",
        status="running", url="/analyze/?jobID=anl_20261218_010101_aaaaaaaa", public=True,
        meta={"progress": 42, "stage": "analyzing"}, created=1800000000.0)
    jobs.register_job(
        "primer", "primer_other_0001", owner="g_" + "d" * 32, title="Other user's job",
        status="queued", url="/primers/design?job_id=primer_other_0001", public=False,
        created=1800000001.0)

    res = client.get("/task-center/api/jobs?limit=50")
    assert res.status_code == 200
    data = res.get_json()
    assert data["ok"] is True and data["count"] == 1
    job = data["jobs"][0]
    assert job["job_id"] == "anl_20261218_010101_aaaaaaaa"
    assert job["title"] == "My analyzing job"
    assert job["status"] == "running" and job["status_en"] == "Running"
    assert job["progress"] == 42 and job["stage"] == "analyzing"
    assert job["url"] == "/analyze/?jobID=anl_20261218_010101_aaaaaaaa"
    assert "owner" not in job and "user_uid" not in job

    # Lookup carries the same progress/stage and viewer isolation.
    lr = client.get("/task-center/api/lookup?jobID=anl_20261218_010101_aaaaaaaa")
    assert lr.status_code == 200
    lj = lr.get_json()["job"]
    assert lj["progress"] == 42 and lj["stage"] == "analyzing"
    assert client.get("/task-center/api/lookup?jobID=primer_other_0001").status_code == 200

    # A brand-new visitor hitting lookup also receives a stable guest cookie.
    fresh = tc_app.test_client()
    miss = fresh.get("/task-center/api/lookup?jobID=does_not_exist_0000")
    assert miss.status_code == 404
    assert "pvdb_guest=" in (miss.headers.get("Set-Cookie") or "")

    # Index renders machine-readable rows + copy/link affordances for live updates.
    html = client.get("/task-center/").get_data(as_text=True)
    assert 'class="tc-row"' in html
    assert 'data-job-id="anl_20261218_010101_aaaaaaaa"' in html
    assert 'data-status="running"' in html
    assert 'class="tc-title-link"' in html
    assert 'data-copy="anl_20261218_010101_aaaaaaaa"' in html
    assert 'id="tc-stats-live"' in html
    assert 'pvdb:tasks-updated' in html

    lookup_html = client.get(
        "/task-center/?jobID=anl_20261218_010101_aaaaaaaa").get_data(as_text=True)
    assert "Copy Job ID" in lookup_html
    assert 'id="tc-jobview"' in lookup_html


def test_frontend_task_ux_contract_and_js_syntax():
    tasks_js = (ROOT / "src/web/site" / "lib" / "tasks.js").read_text(encoding="utf-8")
    for token in (
        "pvdb_tasks_v1", "localStorage", "/task-center/api/jobs",
        "/task-center/api/lookup?jobID=", "pvdb:tasks-updated",
        "Task ID", "Open result", "Copy ID", "Task completed", "Task failed",
        "pvdb-task-dock", "PVDB_tasks", "credentials: 'same-origin'",
    ):
        assert token in tasks_js, token

    nav = (ROOT / "src/web/site" / "lib" / "site-nav.js").read_text(encoding="utf-8")
    assert "function ensureTasks()" in nav
    assert "/lib/tasks.js" in nav
    assert nav.count("ensureTasks();") >= 2

    html = (ROOT / "src/web/site" / "analyze" / "index.html").read_text(encoding="utf-8")
    for token in ('id="result-jobid"', 'id="copy-jobid"', 'id="resume-task"',
                  'id="resume-task-link"', '/lib/tasks.js?v='):
        assert token in html, token
    assert html.index("/lib/tasks.js") < html.index("app.js")

    app_js = (ROOT / "src/web/site" / "analyze" / "app.js").read_text(encoding="utf-8")
    for token in (
        "ACTIVE_JOB_KEY", "loadActiveJob", "saveActiveJob", "clearActiveJob",
        "updateJobIdDisplay", "showResumeTask", "PVDB_tasks.track",
        "PVDB_tasks.refresh", "history.replaceState",
    ):
        assert token in app_js, token

    node = shutil.which("node")
    if node:
        for rel in ("src/web/site/lib/tasks.js", "src/web/site/lib/site-nav.js", "src/web/site/analyze/app.js"):
            proc = subprocess.run([node, "--check", str(ROOT / rel)],
                                  capture_output=True, text=True)
            assert proc.returncode == 0, rel + ": " + proc.stderr


def test_tasks_js_runtime_smoke(tmp_path):
    """Run the real tasks.js in a tiny Node harness: sync, toasts, storage."""
    node = shutil.which("node")
    if not node:
        pytest.skip("node not available")
    harness = r"""
const fs = require('fs'), vm = require('vm');
const code = fs.readFileSync(process.argv[2], 'utf8');
let serverJobs = [];
const toasts = [];
const store = {};
const listeners = {};
function fakeEl() {
  return {
    style: {}, className: '', textContent: '', hidden: false, innerHTML: '',
    setAttribute() {}, getAttribute() { return ''; }, appendChild() {},
    addEventListener() {}, removeEventListener() {}, classList: { toggle() {}, remove() {} }
  };
}
const ctx = {
  console, Promise, Date, JSON, Math, Number, String, Array, Object, isFinite,
  URLSearchParams,
  setTimeout: function () { return 1; },
  clearTimeout: function () {},
  setInterval: function () { return 1; },
  clearInterval: function () {},
  location: { search: '', pathname: '/' },
  navigator: {},
  document: {
    readyState: 'complete', hidden: false, body: null,
    head: { appendChild() {} }, documentElement: fakeEl(),
    getElementById() { return null; }, querySelector() { return null; },
    querySelectorAll() { return []; }, createElement() { return fakeEl(); },
    addEventListener() {}, removeEventListener() {}
  },
  localStorage: {
    getItem(k) { return Object.prototype.hasOwnProperty.call(store, k) ? store[k] : null; },
    setItem(k, v) { store[k] = String(v); },
    removeItem(k) { delete store[k]; }
  },
  fetch: function (url) {
    let data = { ok: true, jobs: [] };
    if (url.indexOf('/task-center/api/jobs') === 0) data = { ok: true, jobs: serverJobs };
    return Promise.resolve({
      status: 200, ok: true,
      text: function () { return Promise.resolve(JSON.stringify(data)); }
    });
  },
  PVDB_i18n: { lang: function () { return 'en'; }, t: function (en, zh) { return en; } },
  PVDB: { toast: {
    success: function (t, o) { toasts.push({ kind: 'success', title: t, opts: o }); },
    error: function (t, o) { toasts.push({ kind: 'error', title: t, opts: o }); },
    info: function (t, o) { toasts.push({ kind: 'info', title: t, opts: o }); }
  } },
  CustomEvent: function (type, init) { this.type = type; this.detail = init && init.detail; },
  addEventListener: function (type, fn) { (listeners[type] = listeners[type] || []).push(fn); },
  dispatchEvent: function (ev) { (listeners[ev.type] || []).forEach(function (fn) { fn(ev); }); return true; }
};
ctx.window = ctx;
vm.createContext(ctx);
vm.runInContext(code, ctx);
(async function () {
  async function wait() { for (let i = 0; i < 40; i++) await Promise.resolve(); }
  await wait();
  if (!ctx.PVDB_tasks) throw new Error('PVDB_tasks missing');
  const id1 = 'anl_20261218_010101_aaaaaaaa';
  ctx.PVDB_tasks.track(id1, { service: 'analyze', title: 'Running job', status: 'queued',
    url: '/analyze/?jobID=' + id1 });
  serverJobs = [{ job_id: id1, service: 'analyze', title: 'Running job', status: 'running',
    progress: 42, stage: 'analyzing', url: '/analyze/?jobID=' + id1,
    created: 1800000000, updated: Math.floor(Date.now() / 1000) }];
  await ctx.PVDB_tasks.refresh();
  let list = ctx.PVDB_tasks.list();
  if (!list.length || list[0].status !== 'running' || list[0].progress !== 42) {
    throw new Error('running sync failed: ' + JSON.stringify(list));
  }
  if (toasts.length) throw new Error('unexpected toast while running');
  serverJobs[0].status = 'complete';
  serverJobs[0].progress = 100;
  await ctx.PVDB_tasks.refresh();
  list = ctx.PVDB_tasks.list();
  if (list[0].status !== 'complete') throw new Error('complete sync failed: ' + JSON.stringify(list));
  if (toasts.length !== 1 || toasts[0].kind !== 'success' ||
      toasts[0].title !== 'Task completed' ||
      String(toasts[0].opts.description).indexOf(id1) < 0 ||
      !toasts[0].opts.action || !toasts[0].opts.action.label) {
    throw new Error('completion toast failed: ' + JSON.stringify(toasts));
  }
  await ctx.PVDB_tasks.refresh();
  if (toasts.length !== 1) throw new Error('duplicate completion toast');

  const id2 = 'anl_20261218_010102_bbbbbbbb';
  ctx.PVDB_tasks.track(id2, { service: 'analyze', title: 'Failing job', status: 'queued',
    url: '/analyze/?jobID=' + id2 });
  serverJobs.push({ job_id: id2, service: 'analyze', title: 'Failing job', status: 'error',
    message: 'boom', url: '/analyze/?jobID=' + id2,
    created: 1800000001, updated: Math.floor(Date.now() / 1000) });
  await ctx.PVDB_tasks.refresh();
  if (toasts.length !== 2 || toasts[1].kind !== 'error' || toasts[1].title !== 'Task failed' ||
      String(toasts[1].opts.description).indexOf('boom') < 0 ||
      String(toasts[1].opts.description).indexOf(id2) < 0) {
    throw new Error('error toast failed: ' + JSON.stringify(toasts));
  }
  const saved = JSON.parse(store['pvdb_tasks_v1']);
  if (saved.length !== 2) throw new Error('localStorage not persisted: ' + JSON.stringify(saved));
  ctx.PVDB_tasks.untrack(id2);
  if (ctx.PVDB_tasks.list().length !== 1) throw new Error('untrack failed');
  console.log('TASKS_JS_SMOKE_OK');
})().catch(function (e) { console.error(e && e.stack || e); process.exit(1); });
"""
    script = tmp_path / "tasks_smoke.js"
    script.write_text(harness, encoding="utf-8")
    proc = subprocess.run(
        [node, str(script), str(ROOT / "src/web/site" / "lib" / "tasks.js")],
        capture_output=True, text=True, timeout=30)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "TASKS_JS_SMOKE_OK" in proc.stdout
