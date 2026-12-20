# -*- coding: utf-8 -*-
"""Contract and runtime tests for the browser-local tool catalog + OPFS workspace."""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "src/web/site"
CATALOG = DOCS / "data" / "browser_tools.json"
JS = DOCS / "lib" / "local-workbench.js"
PAGE = DOCS / "local-workbench.html"


def test_browser_tools_catalog_schema_and_entries():
    doc = json.loads(CATALOG.read_text(encoding="utf-8"))
    assert doc["schema"] == "pvdb-browser-tools/1.0"
    assert doc["runner_manifest"] == "/data/browser_tool_runners.json"
    ws = doc["workspace"]
    assert ws["opfs_root"] == "pvdb-local-workbench"
    assert ws["task_scope"] == "local-browser"
    assert set(ws["directories"]) == {"inputs", "outputs", "tasks", "exports"}
    backends = doc["backends"]
    tools = doc["tools"]
    ids = {t["id"] for t in tools}
    assert {"sdt", "phylo", "consensus", "walrus", "docking"} <= ids
    seen_urls = set()
    for t in tools:
        for key in ("id", "name", "description", "backend", "launch_url", "help_url"):
            assert isinstance(t.get(key), str) and t[key].strip(), (t.get("id"), key)
        assert t["backend"] in backends
        assert t["launch_url"].startswith("/") and not t["launch_url"].startswith("//")
        assert t["launch_url"] not in seen_urls, t["launch_url"]
        seen_urls.add(t["launch_url"])
        assert t["local_only"] is True
        assert isinstance(t.get("input_formats"), list) and t["input_formats"]
        assert isinstance(t.get("output_formats"), list) and t["output_formats"]
    # Ordering is deterministic and unique.
    orders = [t["order"] for t in tools]
    assert orders == sorted(orders) and len(set(orders)) == len(orders)


def test_local_workbench_js_contract_and_syntax():
    text = JS.read_text(encoding="utf-8")
    for token in (
        "pvdb_local_workbench_v1", "pvdb_local_tasks_v1",
        "pvdb-local-workbench", "local-browser",
        "navigator.storage.getDirectory", "createWritable",
        "runTool", "listTasks", "clearFiles", "storageEstimate",
    ):
        assert token in text, token
    # Local tasks must never be posted into the server Task Center.
    for forbidden in ("fetch('/task-center", 'fetch("/task-center', '"/task-center', "'/task-center"):
        assert forbidden not in text, forbidden
    node = shutil.which("node")
    if node:
        proc = subprocess.run([node, "--check", str(JS)], capture_output=True, text=True)
        assert proc.returncode == 0, proc.stderr


def test_local_workbench_page_wiring():
    html = PAGE.read_text(encoding="utf-8")
    for token in (
        "/lib/site-nav.js", "/lib/local-workbench.js", "/data/browser_tools.json",
        'id="catalog-grid"', 'id="files-list"', 'id="tasks-list"',
        'id="input-upload"', 'id="btn-export-tasks"', "PVDBLocalWorkbench",
    ):
        assert token in html, token
    # Browser-local tasks are explicitly separated from the server Task Center.
    assert "local-browser" in html and "/task-center/" in html


def test_local_workbench_runtime_memory_fallback():
    node = shutil.which("node")
    if not node:
        return
    script = r"""
const store = new Map();
globalThis.localStorage = {
  getItem: (k) => (store.has(k) ? store.get(k) : null),
  setItem: (k, v) => { store.set(String(k), String(v)); },
  removeItem: (k) => { store.delete(String(k)); },
};
try { Object.defineProperty(globalThis, 'navigator', { value: {}, configurable: true }); } catch (e) {}
globalThis.fetch = async () => ({ ok: true, json: async () => ({ schema: 'pvdb-browser-tools/1.0', tools: [{ id: 'sdt', launch_url: '/tools/sdt/' }] }) });
const wb = require(process.argv[1]);
(async () => {
  const info = await wb.init();
  if (info.mode !== 'memory') throw new Error('expected memory fallback');
  const desc = await wb.writeFile('inputs', 'a.fa', '>a\nACGTACGT\n', 'text/plain');
  if (!desc.sha256 || desc.size !== 12) throw new Error('bad write descriptor');
  const text = await wb.readText('inputs', 'a.fa');
  if (text !== '>a\nACGTACGT\n') throw new Error('read mismatch');
  const files = await wb.listFiles('inputs');
  if (files.length !== 1 || files[0].name !== 'a.fa') throw new Error('list mismatch');
  const res = await wb.runTool('sdt', { input: { name: 'in.fa', data: '>x\nACGT\n' }, params: { mode: 'sdt' } }, async (ctx) => {
    await ctx.addOutput('out.csv', 'id\n1\n', 'text/csv');
    return { ok: true };
  });
  if (res.task.scope !== 'local-browser' || res.task.status !== 'completed') throw new Error('task scope/status wrong');
  if (res.outputs.length !== 1 || res.outputs[0].name !== 'out.csv') throw new Error('output capture failed');
  if (wb.listTasks().length !== 1) throw new Error('task not listed');
  const out = await wb.readText('outputs', 'out.csv');
  if (out !== 'id\n1\n') throw new Error('output read mismatch');
  try { await wb.writeFile('inputs', '../escape.fa', 'x'); throw new Error('traversal allowed'); } catch (e) {
    if (e.message === 'traversal allowed') throw e;
  }
  const doc = await wb.catalog();
  if (!doc.tools.length) throw new Error('catalog failed');
  wb.removeTask(res.task.id);
  if (wb.listTasks().length !== 0) throw new Error('remove failed');
  console.log(JSON.stringify({ ok: true, mode: wb.mode(), scope: wb.TASK_SCOPE }));
})().catch((err) => { console.error(err && err.stack || err); process.exit(1); });
"""
    proc = subprocess.run([node, "-e", script, str(JS)], cwd=str(ROOT), capture_output=True, text=True)
    assert proc.returncode == 0, proc.stderr
    data = json.loads(proc.stdout.strip().splitlines()[-1])
    assert data["ok"] is True and data["scope"] == "local-browser"


def test_all_browser_tool_pages_include_bridge():
    pages = {
        "sdt": DOCS / "tools" / "sdt" / "index.html",
        "phylo": DOCS / "tools" / "phylo" / "index.html",
        "consensus": DOCS / "tools" / "wasm-consensus" / "index.html",
        "walrus": DOCS / "tools" / "walrus" / "app" / "index.html",
        "docking": DOCS / "docking" / "wasm" / "index.html",
    }
    for tool, page in pages.items():
        assert page.is_file(), tool
        html = page.read_text(encoding="utf-8")
        assert "/lib/local-workbench.js" in html, tool
        assert "/lib/local-tool-bridge.js" in html, tool
    bridge = DOCS / "lib" / "local-tool-bridge.js"
    text = bridge.read_text(encoding="utf-8")
    assert "browser_tool_runners.json" in text and "runnerFor" in text
    for token in (
        "/tools/sdt", "/tools/phylo", "/tools/wasm-consensus", "/tools/walrus",
        "/docking/wasm", "runSdt", "runPhylo", "runConsensus", "runWalrus",
        "runDocking", "consumeLocalJob", "installCapture", "queueLocalJob",
        "recordBridgeResult",
    ):
        assert token in text, token
    node = shutil.which("node")
    if node:
        proc = subprocess.run([node, "--check", str(bridge)], capture_output=True, text=True)
        assert proc.returncode == 0, proc.stderr


def test_local_browser_tool_registry_and_display(tmp_path):
    import sys
    api_dir = ROOT / "src/web/api_gateway"
    if str(api_dir) not in sys.path:
        sys.path.insert(0, str(api_dir))
    from agent_runtime.agent_loop import _build_display
    from agent_runtime.pvdb_tools import ApiClient, build_registry
    from agent_runtime.registry import CallContext
    from agent_runtime.tasks import TaskStore

    reg = build_registry(api=ApiClient("http://127.0.0.1:1/api/v1"),
                         task_store=TaskStore(str(tmp_path / "tasks.db")))
    tool = reg.get("local_browser_tool")
    assert tool is not None and tool.read_only is False and tool.idempotent is False
    assert len(reg.names()) == 66

    nl = chr(10)
    fasta = ">a" + nl + "ACGT" + nl + ">b" + nl + "ACGA" + nl
    payload = {
        "tool": "sdt",
        "title": "Demo SDT",
        "inputs": [{"name": "demo.fa", "content": fasta}],
        "params": {"mode": "prealigned"},
    }
    env_text, is_err = reg.call("local_browser_tool", payload, CallContext(token_id="tok"))
    assert is_err is False
    env = json.loads(env_text)
    req = env["data"]["local_tool_request"]
    assert env["data"]["status"] == "awaiting_browser_execution"
    assert req["tool"] == "sdt" and req["launch_url"] == "/tools/sdt/"
    assert req["task_scope"] == "local-browser" and req["execution"] == "browser-client"
    assert req["inputs"][0]["name"] == "demo.fa" and req["params"]["mode"] == "prealigned"
    display = _build_display("local_browser_tool", env_text)
    assert display["type"] == "local_tool" and display["tool"] == "sdt"
    assert display["inputs"][0]["content"].startswith(">a")

    # Validation: unknown tool, path-like file names, empty content, too-large total.
    for bad in (
        {"tool": "not-a-tool", "inputs": [{"name": "a.fa", "content": ">a" + chr(10) + "A"}]},
        {"tool": "sdt", "inputs": [{"name": "../x.fa", "content": ">a" + chr(10) + "A"}]},
        {"tool": "sdt", "inputs": [{"name": "a.fa", "content": "   "}]},
        {"tool": "sdt", "inputs": []},
        {"tool": "phylo", "inputs": [{"name": "a.fa", "content": "x" * 2000001}]},
    ):
        bad_text, bad_err = reg.call("local_browser_tool", bad, CallContext(token_id="tok"))
        assert bad_err is True, bad
        assert json.loads(bad_text)["error"]["code"] == "invalid_arguments"

def test_local_workbench_job_queue_runtime():
    node = shutil.which("node")
    if not node:
        return
    script = r"""
const store = new Map();
globalThis.localStorage = {
  getItem: (k) => (store.has(k) ? store.get(k) : null),
  setItem: (k, v) => { store.set(String(k), String(v)); },
  removeItem: (k) => { store.delete(String(k)); },
};
try { Object.defineProperty(globalThis, 'navigator', { value: {}, configurable: true }); } catch (e) {}
const wb = require(process.argv[1]);
(async () => {
  await wb.init();
  const nl = String.fromCharCode(10);
  const job = wb.queueLocalJob('sdt', {
    title: 'SDT demo',
    inputs: [{ name: 'demo.fa', content: '>a' + nl + 'ACGT' + nl + '>b' + nl + 'ACGA' + nl }],
    params: { mode: 'prealigned' }
  });
  if (!job.id.startsWith('local_')) throw new Error('bad job id');
  if (wb.listLocalJobs().length !== 1) throw new Error('job not listed');
  const consumed = wb.consumeLocalJob('sdt', job.id);
  if (!consumed || consumed.inputs[0].name !== 'demo.fa') throw new Error('consume failed');
  if (wb.listLocalJobs().length !== 0) throw new Error('job not consumed');
  if (wb.consumeLocalJob('sdt', job.id) !== null) throw new Error('job consumed twice');
  const job2 = wb.queueLocalJob('phylo', { inputs: [{ name: 'x.fa', content: '>x' + nl + 'ACGT' }] });
  const task = wb.createTask('phylo', { id: job2.id, title: 'Phylo demo' });
  if (task.id !== job2.id) throw new Error('task id mismatch');
  wb.recordBridgeResult({ task_id: task.id, tool: 'phylo', status: 'completed', outputs: [] });
  const last = wb.lastBridgeResult();
  if (!last || last.task_id !== task.id) throw new Error('bridge result not recorded');
  const url = wb.jobUrl(job2.id);
  if (url.indexOf('/local-workbench.html?job=' + encodeURIComponent(job2.id)) !== 0) throw new Error('bad job url');
  if (wb.toolPath('consensus') !== '/tools/wasm-consensus/') throw new Error('bad tool path');
  if (wb.toolPath('walrus') !== '/tools/walrus/app/index.html') throw new Error('bad walrus path');
  let threw = false;
  try { wb.queueLocalJob('sdt', { inputs: [] }); } catch (e) { threw = true; }
  if (!threw) throw new Error('empty input should fail');
  console.log(JSON.stringify({ ok: true, protocol: 'local-jobs' }));
})().catch((err) => { console.error(err && err.stack || err); process.exit(1); });
"""
    proc = subprocess.run([node, "-e", script, str(JS)], cwd=str(ROOT), capture_output=True, text=True)
    assert proc.returncode == 0, proc.stderr
    data = json.loads(proc.stdout.strip().splitlines()[-1])
    assert data["ok"] is True


def test_browser_runner_manifest_matches_bridge():
    manifest = json.loads((DOCS / "data" / "browser_tool_runners.json").read_text(encoding="utf-8"))
    assert manifest["schema"] == "pvdb-browser-runners/1"
    assert set(manifest["tools"]) == {"sdt", "phylo", "consensus", "walrus", "docking"}
    for tool, entry in manifest["tools"].items():
        assert entry["path"].startswith("/")
        assert entry["adapter"] == tool
        assert "status" in entry
    bridge = (DOCS / "lib" / "local-tool-bridge.js").read_text(encoding="utf-8")
    assert "/data/browser_tool_runners.json" in bridge
    assert "runnerFor" in bridge and "loadRunnerConfig" in bridge
