/* ============================================================
 * Plant Virus DB — Browser-local workbench (OPFS workspace + tool catalog)
 * ============================================================
 * Provides a shared, dependency-free workspace for browser-only PVDB tools
 * (SDT, Phylogeny & Synteny, Consensus, WALRUS, Docking WASM):
 *   - catalog: /data/browser_tools.json (metadata, backend, entry points)
 *   - files:   OPFS root "pvdb-local-workbench" with inputs/outputs/tasks/exports
 *              (in-memory fallback when OPFS is unavailable; tasks still persist
 *              in localStorage metadata)
 *   - tasks:   browser-local task records (scope "local-browser") that are kept
 *              strictly separate from the server Task Center (/task-center)
 *   - runner:  runTool() wraps an input write, output capture and task lifecycle
 *
 * Usage:
 *   var wb = window.PVDBLocalWorkbench;
 *   await wb.init();
 *   await wb.writeFile('inputs', 'sample.fasta', text, 'text/plain');
 *   var res = await wb.runTool('sdt', { params: { mode: 'sdt' } },
 *                              async function (ctx) {
 *                                  await ctx.addOutput('result.csv', csv, 'text/csv');
 *                              });
 *   wb.listTasks(); // [{id:'local_...', scope:'local-browser', ...}]
 * ============================================================ */
(function (global) {
  'use strict';

  var SCHEMA = 'pvdb-browser-tools/1.0';
  var ROOT = 'pvdb-local-workbench';
  var DIRS = ['inputs', 'outputs', 'tasks', 'exports'];
  var META_KEY = 'pvdb_local_workbench_v1';
  var TASKS_KEY = 'pvdb_local_tasks_v1';
  var JOBS_KEY = 'pvdb_local_jobs_v1';
  var RESULT_KEY = 'pvdb_local_bridge_result_v1';
  var CATALOG_URL = '/data/browser_tools.json';
  var TOOL_PATHS = {
    sdt: '/tools/sdt/',
    phylo: '/tools/phylo/',
    consensus: '/tools/wasm-consensus/',
    walrus: '/tools/walrus/app/index.html',
    docking: '/docking/wasm/'
  };
  var TASK_SCOPE = 'local-browser';
  var MAX_TASKS = 100;

  var state = {
    ready: null,
    mode: 'memory',
    opfsRoot: null,
    memFiles: new Map(),
    catalog: null,
    tasks: null,
    listeners: Object.create(null)
  };

  function nowIso() {
    try { return new Date().toISOString(); } catch (e) { return ''; }
  }

  function clone(obj) {
    try { return JSON.parse(JSON.stringify(obj)); } catch (e) { return obj; }
  }

  function safeDir(dir) {
    dir = String(dir || '').replace(/^\/+|\/+$/g, '');
    if (DIRS.indexOf(dir) < 0) throw new Error('unknown workspace directory: ' + dir);
    return dir;
  }

  function safeName(name) {
    var raw = String(name == null ? '' : name).trim();
    // Only the basename is accepted; path separators are rejected.
    if (!raw || raw === '.' || raw === '..' || /[\\/]/.test(raw)) {
      throw new Error('invalid file name');
    }
    raw = raw.replace(/[\u0000-\u001f<>:"|?*]+/g, '_').slice(0, 160);
    if (!raw || raw === '.' || raw === '..') throw new Error('invalid file name');
    return raw;
  }

  function lsGet(key, fallback) {
    try {
      var raw = global.localStorage.getItem(key);
      return raw ? JSON.parse(raw) : fallback;
    } catch (e) { return fallback; }
  }

  function lsSet(key, value) {
    try { global.localStorage.setItem(key, JSON.stringify(value)); } catch (e) { /* quota/private mode */ }
  }

  function emit(event, detail) {
    var handlers = state.listeners[event] || [];
    for (var i = 0; i < handlers.length; i++) {
      try { handlers[i](detail); } catch (e) { /* listener must not break workspace */ }
    }
    try {
      if (typeof global.dispatchEvent === 'function' && typeof global.CustomEvent === 'function') {
        global.dispatchEvent(new global.CustomEvent('pvdb:local-workbench:' + event, { detail: detail }));
      }
    } catch (e) { /* CustomEvent unavailable in some embedded contexts */ }
  }

  function on(event, handler) {
    if (typeof handler !== 'function') return function () {};
    if (!state.listeners[event]) state.listeners[event] = [];
    state.listeners[event].push(handler);
    return function () { off(event, handler); };
  }

  function off(event, handler) {
    var list = state.listeners[event] || [];
    var idx = list.indexOf(handler);
    if (idx >= 0) list.splice(idx, 1);
  }

  async function opfsWriteText(dir, name, text) {
    if (state.mode !== 'opfs' || !state.opfsRoot) return false;
    try {
      var dh = await state.opfsRoot.getDirectoryHandle(safeDir(dir), { create: true });
      var fh = await dh.getFileHandle(safeName(name), { create: true });
      var w = await fh.createWritable();
      await w.write(text);
      await w.close();
      return true;
    } catch (e) { return false; }
  }

  async function opfsReadText(dir, name) {
    if (state.mode !== 'opfs' || !state.opfsRoot) return null;
    try {
      var dh = await state.opfsRoot.getDirectoryHandle(safeDir(dir), { create: false });
      var fh = await dh.getFileHandle(safeName(name), { create: false });
      var file = await fh.getFile();
      return await file.text();
    } catch (e) { return null; }
  }

  function loadTasksSync() {
    if (state.tasks) return state.tasks;
    var fromLs = lsGet(TASKS_KEY, []);
    state.tasks = Array.isArray(fromLs) ? fromLs.filter(function (t) {
      return t && typeof t === 'object' && typeof t.id === 'string';
    }).slice(0, MAX_TASKS) : [];
    return state.tasks;
  }

  function persistTasks() {
    var list = loadTasksSync().slice(0, MAX_TASKS);
    state.tasks = list;
    lsSet(TASKS_KEY, list);
    // OPFS mirror is best-effort; localStorage remains the metadata fallback.
    opfsWriteText('tasks', 'local-tasks.json', JSON.stringify({ schema: TASK_SCOPE + '/1', updated: nowIso(), tasks: list }, null, 2))
      .catch(function () {});
  }

  async function initWorkspace() {
    if (global.navigator && global.navigator.storage &&
        typeof global.navigator.storage.getDirectory === 'function') {
      try {
        var root = await global.navigator.storage.getDirectory();
        state.opfsRoot = await root.getDirectoryHandle(ROOT, { create: true });
        for (var i = 0; i < DIRS.length; i++) {
          await state.opfsRoot.getDirectoryHandle(DIRS[i], { create: true });
        }
        state.mode = 'opfs';
      } catch (e) {
        state.mode = 'memory';
        state.opfsRoot = null;
      }
    } else {
      state.mode = 'memory';
    }
    var tasks = loadTasksSync();
    if (state.mode === 'opfs') {
      var raw = await opfsReadText('tasks', 'local-tasks.json');
      if (raw) {
        try {
          var doc = JSON.parse(raw);
          if (doc && Array.isArray(doc.tasks) && doc.tasks.length) {
            var byId = Object.create(null);
            doc.tasks.concat(tasks).forEach(function (t) {
              if (t && t.id && !byId[t.id]) byId[t.id] = t;
            });
            tasks = Object.keys(byId).map(function (k) { return byId[k]; });
            tasks.sort(function (a, b) {
              return String(b.updated_at || b.created_at || '').localeCompare(String(a.updated_at || a.created_at || ''));
            });
            state.tasks = tasks.slice(0, MAX_TASKS);
            lsSet(TASKS_KEY, state.tasks);
          }
        } catch (e) { /* fall back to localStorage copy */ }
      } else {
        persistTasks();
      }
    }
    var meta = lsGet(META_KEY, {}) || {};
    meta.schema = SCHEMA;
    meta.mode = state.mode;
    meta.last_opened = nowIso();
    lsSet(META_KEY, meta);
    emit('init', { mode: state.mode, root: ROOT });
    return { mode: state.mode, root: ROOT, dirs: DIRS.slice() };
  }

  function init() {
    if (!state.ready) state.ready = initWorkspace();
    return state.ready;
  }

  function mode() { return state.mode; }

  function workspaceInfo() {
    var meta = lsGet(META_KEY, {}) || {};
    return {
      schema: SCHEMA,
      root: ROOT,
      dirs: DIRS.slice(),
      mode: state.mode,
      task_scope: TASK_SCOPE,
      local_tasks: loadTasksSync().length,
      metadata: meta
    };
  }

  async function catalog(force) {
    if (state.catalog && !force) return state.catalog;
    try {
      var res = await global.fetch(CATALOG_URL, { headers: { 'Accept': 'application/json' } });
      if (!res.ok) throw new Error('HTTP ' + res.status);
      var doc = await res.json();
      if (!doc || !Array.isArray(doc.tools)) throw new Error('invalid browser tool catalog');
      state.catalog = doc;
      return doc;
    } catch (e) {
      if (state.catalog) return state.catalog;
      throw e;
    }
  }

  async function getTool(id) {
    var doc = await catalog();
    var tools = doc.tools || [];
    for (var i = 0; i < tools.length; i++) {
      if (tools[i] && tools[i].id === id) return tools[i];
    }
    return null;
  }

  async function sha256Hex(data) {
    var buf;
    if (typeof data === 'string') {
      buf = new TextEncoder().encode(data);
    } else if (data && typeof data.arrayBuffer === 'function') {
      buf = new Uint8Array(await data.arrayBuffer());
    } else if (data instanceof ArrayBuffer) {
      buf = new Uint8Array(data);
    } else if (ArrayBuffer.isView(data)) {
      buf = new Uint8Array(data.buffer, data.byteOffset, data.byteLength);
    } else {
      buf = new TextEncoder().encode(String(data == null ? '' : data));
    }
    try {
      if (global.crypto && global.crypto.subtle) {
        var digest = await global.crypto.subtle.digest('SHA-256', buf);
        var bytes = new Uint8Array(digest);
        var out = '';
        for (var i = 0; i < bytes.length; i++) out += bytes[i].toString(16).padStart(2, '0');
        return out;
      }
    } catch (e) { /* insecure context -> fallback hash */ }
    // Deterministic non-cryptographic fallback for non-secure contexts only.
    var h1 = 0x811c9dc5, h2 = 0x9e3779b9;
    for (var j = 0; j < buf.length; j++) {
      h1 = Math.imul(h1 ^ buf[j], 0x01000193) >>> 0;
      h2 = Math.imul(h2 ^ buf[j], 0x85ebca6b) >>> 0;
    }
    return ('00000000' + h1.toString(16)).slice(-8) + ('00000000' + h2.toString(16)).slice(-8);
  }

  async function toBlob(data, mime) {
    if (data && typeof data.arrayBuffer === 'function' && typeof data.size === 'number' && typeof data.type === 'string') {
      return data;
    }
    if (typeof data === 'string') return new Blob([data], { type: mime || 'text/plain;charset=utf-8' });
    return new Blob([data == null ? '' : data], { type: mime || 'application/octet-stream' });
  }

  async function writeFile(dir, name, data, mime) {
    dir = safeDir(dir);
    name = safeName(name);
    await init();
    var blob = await toBlob(data, mime);
    var hash = await sha256Hex(blob);
    var updated = nowIso();
    if (state.mode === 'opfs' && state.opfsRoot) {
      var dh = await state.opfsRoot.getDirectoryHandle(dir, { create: true });
      var fh = await dh.getFileHandle(name, { create: true });
      var w = await fh.createWritable();
      await w.write(blob);
      await w.close();
    } else {
      state.memFiles.set(dir + '/' + name, { blob: blob, mime: blob.type || mime || 'application/octet-stream', updated: updated });
    }
    var desc = {
      path: '/' + ROOT + '/' + dir + '/' + name,
      dir: dir,
      name: name,
      size: blob.size,
      type: blob.type || mime || 'application/octet-stream',
      mime: blob.type || mime || 'application/octet-stream',
      sha256: hash,
      updated: updated
    };
    emit('change', { action: 'write', file: desc });
    return desc;
  }

  async function readFile(dir, name) {
    dir = safeDir(dir);
    name = safeName(name);
    await init();
    if (state.mode === 'opfs' && state.opfsRoot) {
      var dh = await state.opfsRoot.getDirectoryHandle(dir, { create: false });
      var fh = await dh.getFileHandle(name, { create: false });
      return await fh.getFile();
    }
    var rec = state.memFiles.get(dir + '/' + name);
    if (!rec) throw new Error('file not found: ' + dir + '/' + name);
    return rec.blob;
  }

  async function readText(dir, name) {
    var blob = await readFile(dir, name);
    return await blob.text();
  }

  async function listFiles(dir) {
    await init();
    if (dir != null && dir !== '') dir = safeDir(dir);
    if (state.mode === 'opfs' && state.opfsRoot) {
      var out = [];
      var targets = dir ? [dir] : DIRS;
      for (var t = 0; t < targets.length; t++) {
        var dName = targets[t];
        var dh;
        try { dh = await state.opfsRoot.getDirectoryHandle(dName, { create: false }); } catch (e) { continue; }
        for await (var entry of dh.values()) {
          if (!entry || entry.kind !== 'file') continue;
          var f = await entry.getFile();
          out.push({
            dir: dName, name: entry.name,
            path: '/' + ROOT + '/' + dName + '/' + entry.name,
            size: f.size, type: f.type || 'application/octet-stream',
            updated: f.lastModified ? new Date(f.lastModified).toISOString() : ''
          });
        }
      }
      out.sort(function (a, b) { return (a.dir + '/' + a.name).localeCompare(b.dir + '/' + b.name); });
      return out;
    }
    var list = [];
    state.memFiles.forEach(function (rec, key) {
      var parts = key.split('/');
      if (dir && parts[0] !== dir) return;
      list.push({
        dir: parts[0], name: parts.slice(1).join('/'),
        path: '/' + ROOT + '/' + key,
        size: rec.blob.size, type: rec.mime || rec.blob.type || 'application/octet-stream',
        updated: rec.updated
      });
    });
    list.sort(function (a, b) { return (a.dir + '/' + a.name).localeCompare(b.dir + '/' + b.name); });
    return list;
  }

  async function deleteFile(dir, name) {
    dir = safeDir(dir);
    name = safeName(name);
    await init();
    if (state.mode === 'opfs' && state.opfsRoot) {
      var dh = await state.opfsRoot.getDirectoryHandle(dir, { create: false });
      await dh.removeEntry(name);
    } else {
      if (!state.memFiles.has(dir + '/' + name)) throw new Error('file not found: ' + dir + '/' + name);
      state.memFiles.delete(dir + '/' + name);
    }
    emit('change', { action: 'delete', path: '/' + ROOT + '/' + dir + '/' + name });
    return true;
  }

  async function clearFiles(dir) {
    await init();
    var files = await listFiles(dir);
    var removed = 0;
    for (var i = 0; i < files.length; i++) {
      try {
        await deleteFile(files[i].dir, files[i].name);
        removed++;
      } catch (e) { /* already removed */ }
    }
    return removed;
  }

  // ── Browser bridge jobs (queued locally by the Agent, executed by tool pages) ──
  function loadJobs() {
    var raw = lsGet(JOBS_KEY, []);
    return Array.isArray(raw) ? raw.filter(function (j) {
      return j && typeof j === 'object' && typeof j.id === 'string' && typeof j.tool === 'string';
    }) : [];
  }
  function persistJobs(list) {
    if (list.length > 20) list = list.slice(-20);
    lsSet(JOBS_KEY, list);
    emit('jobs', { count: list.length });
    return list;
  }
  function normalizeJobInputs(options) {
    var raw = [];
    if (options && options.input && typeof options.input === 'object' && !Array.isArray(options.input)) {
      raw = [options.input];
    } else if (options && Array.isArray(options.inputs)) {
      raw = options.inputs;
    }
    var out = [];
    var total = 0;
    for (var i = 0; i < raw.length; i++) {
      var item = raw[i] || {};
      var content = item.content != null ? item.content : item.data;
      if (content == null) continue;
      if (typeof content !== 'string') {
        if (content instanceof Blob) throw new Error('binary input is not supported by queued jobs; use text content');
        content = String(content);
      }
      total += content.length;
      if (content.length > 4 * 1024 * 1024 || total > 4 * 1024 * 1024) {
        throw new Error('queued local job input exceeds 4 MB');
      }
      out.push({
        name: safeName(item.name || ('input_' + (i + 1) + '.txt')),
        content: content,
        mime: String(item.mime || 'text/plain'),
        role: String(item.role || '')
      });
    }
    return out;
  }
  function queueLocalJob(toolId, options) {
    options = options || {};
    var tool = String(toolId || options.tool || '').trim().toLowerCase();
    if (!tool) throw new Error('tool id is required');
    if (TOOL_PATHS[tool] == null && tool.length > 40) throw new Error('invalid tool id');
    if (!/^[a-z0-9_-]{2,40}$/.test(tool)) throw new Error('invalid tool id');
    var inputs = normalizeJobInputs(options);
    if (!inputs.length) throw new Error('at least one text input is required for a local browser job');
    var stamp = nowIso();
    var job = {
      id: 'local_' + Date.now().toString(36) + '_' + Math.random().toString(36).slice(2, 8),
      tool: tool,
      title: String(options.title || tool).slice(0, 160),
      inputs: inputs,
      params: options.params && typeof options.params === 'object' ? clone(options.params) : {},
      status: 'queued',
      created_at: stamp,
      updated_at: stamp
    };
    var list = loadJobs();
    list.push(job);
    persistJobs(list);
    return clone(job);
  }
  function listLocalJobs() {
    return loadJobs().map(function (j) {
      return {
        id: j.id, tool: j.tool, title: j.title, status: j.status,
        created_at: j.created_at, params: clone(j.params || {}),
        input_names: (j.inputs || []).map(function (x) { return x.name; })
      };
    });
  }
  function consumeLocalJob(toolId, jobId) {
    var tool = String(toolId || '').trim().toLowerCase();
    var list = loadJobs();
    var idx = -1;
    if (jobId) {
      for (var i = 0; i < list.length; i++) {
        if (list[i].id === jobId && (!tool || list[i].tool === tool)) { idx = i; break; }
      }
    } else if (tool) {
      for (var j = 0; j < list.length; j++) {
        if (list[j].tool === tool && (list[j].status || 'queued') === 'queued') { idx = j; break; }
      }
    }
    if (idx < 0) return null;
    var job = list.splice(idx, 1)[0];
    persistJobs(list);
    job.status = 'running';
    job.updated_at = nowIso();
    return clone(job);
  }
  function removeLocalJob(jobId) {
    var list = loadJobs();
    var next = list.filter(function (j) { return j.id !== jobId; });
    if (next.length === list.length) return false;
    persistJobs(next);
    return true;
  }
  function clearLocalJobs() {
    persistJobs([]);
    return true;
  }
  function toolPath(toolId) {
    return TOOL_PATHS[String(toolId || '').toLowerCase()] || null;
  }
  function jobUrl(jobId) {
    return '/local-workbench.html?job=' + encodeURIComponent(jobId) + '&autorun=1';
  }
  function recordBridgeResult(result) {
    try {
      lsSet(RESULT_KEY, {
        at: nowIso(),
        task_id: result && result.task_id || '',
        tool: result && result.tool || '',
        status: result && result.status || 'completed',
        outputs: (result && result.outputs) || [],
        error: result && result.error || null
      });
    } catch (e) { /* best-effort */ }
    emit('bridge-result', result || {});
  }
  function lastBridgeResult() {
    return lsGet(RESULT_KEY, null);
  }

  function touchTask(task) {
    task.updated_at = nowIso();
    return task;
  }

  function createTask(toolId, meta) {
    loadTasksSync();
    meta = meta || {};
    var stamp = nowIso();
    var rand = Math.random().toString(36).slice(2, 8);
    var wantedId = meta.id && /^local_[A-Za-z0-9_]+$/.test(String(meta.id)) ? String(meta.id) : null;
    var task = {
      id: wantedId || ('local_' + Date.now().toString(36) + '_' + rand),
      scope: TASK_SCOPE,
      local: true,
      tool: String(toolId || meta.tool || 'unknown'),
      title: String(meta.title || toolId || 'Local browser task').slice(0, 160),
      status: 'running',
      progress: 0,
      stage: '',
      message: '',
      inputs: Array.isArray(meta.inputs) ? clone(meta.inputs) : [],
      params: meta.params && typeof meta.params === 'object' ? clone(meta.params) : {},
      outputs: [],
      error: null,
      created_at: stamp,
      updated_at: stamp,
      finished_at: null,
      elapsed_ms: null
    };
    state.tasks.unshift(task);
    state.tasks = state.tasks.slice(0, MAX_TASKS);
    persistTasks();
    emit('tasks', { action: 'create', task: clone(task) });
    return clone(task);
  }

  function getTask(id) {
    var list = loadTasksSync();
    for (var i = 0; i < list.length; i++) {
      if (list[i] && list[i].id === id) return clone(list[i]);
    }
    return null;
  }

  function updateTask(id, patch) {
    var list = loadTasksSync();
    patch = patch || {};
    for (var i = 0; i < list.length; i++) {
      if (!list[i] || list[i].id !== id) continue;
      var allowed = ['status', 'progress', 'stage', 'message', 'error', 'outputs', 'inputs', 'params', 'finished_at', 'elapsed_ms', 'title'];
      for (var k = 0; k < allowed.length; k++) {
        var key = allowed[k];
        if (Object.prototype.hasOwnProperty.call(patch, key)) list[i][key] = clone(patch[key]);
      }
      if (patch.status === 'completed' || patch.status === 'failed' || patch.status === 'cancelled') {
        list[i].finished_at = list[i].finished_at || nowIso();
        if (list[i].status === 'completed') list[i].progress = 100;
      }
      touchTask(list[i]);
      persistTasks();
      emit('tasks', { action: 'update', task: clone(list[i]) });
      return clone(list[i]);
    }
    return null;
  }

  function finishTask(id, result) {
    result = result || {};
    return updateTask(id, {
      status: result.status || 'completed',
      outputs: result.outputs || [],
      error: result.error || null,
      message: result.message || '',
      elapsed_ms: result.elapsed_ms != null ? result.elapsed_ms : undefined
    });
  }

  function listTasks(filter) {
    var list = loadTasksSync().slice();
    if (filter && filter.tool) {
      list = list.filter(function (t) { return t.tool === filter.tool; });
    }
    if (filter && filter.status) {
      list = list.filter(function (t) { return t.status === filter.status; });
    }
    return clone(list);
  }

  function removeTask(id) {
    var list = loadTasksSync();
    var next = list.filter(function (t) { return !t || t.id !== id; });
    if (next.length === list.length) return false;
    state.tasks = next;
    persistTasks();
    emit('tasks', { action: 'remove', id: id });
    return true;
  }

  function clearTasks() {
    state.tasks = [];
    persistTasks();
    emit('tasks', { action: 'clear' });
    return true;
  }

  function launchUrl(toolId) {
    var doc = state.catalog;
    if (!doc) return null;
    var tools = doc.tools || [];
    for (var i = 0; i < tools.length; i++) {
      if (tools[i] && tools[i].id === toolId) return tools[i].launch_url || null;
    }
    return null;
  }

  async function runTool(toolId, options, runner) {
    if (typeof options === 'function') { runner = options; options = {}; }
    if (typeof runner !== 'function') throw new Error('runTool requires a runner function');
    options = options || {};
    await init();
    var started = Date.now();
    var inputFiles = [];
    var inputs = [];
    if (options.input && typeof options.input === 'object' && !Array.isArray(options.input)) {
      inputs = [options.input];
    } else if (Array.isArray(options.inputs)) {
      inputs = options.inputs;
    }
    for (var i = 0; i < inputs.length; i++) {
      var inp = inputs[i] || {};
      var d = await writeFile('inputs', inp.name || ('input_' + (i + 1) + '.txt'), inp.data != null ? inp.data : '', inp.mime || 'application/octet-stream');
      inputFiles.push({ name: d.name, dir: d.dir, path: d.path, size: d.size, sha256: d.sha256 });
    }
    var task = createTask(toolId, {
      title: options.title || toolId,
      inputs: inputFiles,
      params: options.params || {}
    });
    var outputs = [];
    var ctx = {
      workspace: api,
      task: task,
      inputs: inputFiles,
      async writeInput(name, data, mime) {
        var desc = await writeFile('inputs', name, data, mime);
        inputFiles.push({ name: desc.name, dir: desc.dir, path: desc.path, size: desc.size, sha256: desc.sha256 });
        updateTask(task.id, { inputs: inputFiles });
        return desc;
      },
      async addOutput(name, data, mime) {
        var desc = await writeFile('outputs', name, data, mime);
        outputs.push({ name: desc.name, dir: desc.dir, path: desc.path, size: desc.size, sha256: desc.sha256, mime: desc.mime, updated: desc.updated });
        updateTask(task.id, { outputs: outputs });
        return desc;
      },
      log(message, progress) {
        var patch = { message: String(message == null ? '' : message).slice(0, 300) };
        if (typeof progress === 'number') patch.progress = Math.max(0, Math.min(100, progress));
        updateTask(task.id, patch);
      },
      async readInput(name) {
        return await readText('inputs', name);
      }
    };
    emit('task-start', { task: task });
    try {
      ctx.log('running', 1);
      var result = await runner(ctx);
      var elapsed = Date.now() - started;
      var done = finishTask(task.id, {
        status: 'completed',
        outputs: outputs,
        message: options.message || 'completed',
        elapsed_ms: elapsed
      });
      // Allow a runner to return extra output descriptors without re-writing.
      emit('task-end', { task: done, result: result === undefined ? null : result });
      return { task: done, outputs: outputs, result: result === undefined ? null : result };
    } catch (err) {
      var elapsed2 = Date.now() - started;
      var failed = finishTask(task.id, {
        status: 'failed',
        outputs: outputs,
        error: String((err && err.message) || err || 'local tool failed').slice(0, 500),
        message: 'failed',
        elapsed_ms: elapsed2
      });
      emit('task-end', { task: failed, error: failed ? failed.error : String(err) });
      throw err;
    }
  }

  async function storageEstimate() {
    try {
      if (global.navigator && global.navigator.storage && typeof global.navigator.storage.estimate === 'function') {
        var est = await global.navigator.storage.estimate();
        return { usage: est.usage || 0, quota: est.quota || 0, mode: state.mode };
      }
    } catch (e) { /* unavailable */ }
    return { usage: 0, quota: 0, mode: state.mode };
  }

  var api = {
    SCHEMA: SCHEMA,
    ROOT: ROOT,
    DIRS: DIRS.slice(),
    TASK_SCOPE: TASK_SCOPE,
    CATALOG_URL: CATALOG_URL,
    init: init,
    mode: mode,
    workspaceInfo: workspaceInfo,
    catalog: catalog,
    getTool: getTool,
    writeFile: writeFile,
    readFile: readFile,
    readText: readText,
    listFiles: listFiles,
    deleteFile: deleteFile,
    clearFiles: clearFiles,
    sha256Hex: sha256Hex,
    createTask: createTask,
    updateTask: updateTask,
    finishTask: finishTask,
    listTasks: listTasks,
    getTask: getTask,
    removeTask: removeTask,
    clearTasks: clearTasks,
    runTool: runTool,
    launchUrl: launchUrl,
    toolPath: toolPath,
    queueLocalJob: queueLocalJob,
    listLocalJobs: listLocalJobs,
    consumeLocalJob: consumeLocalJob,
    removeLocalJob: removeLocalJob,
    clearLocalJobs: clearLocalJobs,
    jobUrl: jobUrl,
    recordBridgeResult: recordBridgeResult,
    lastBridgeResult: lastBridgeResult,
    storageEstimate: storageEstimate,
    on: on,
    off: off
  };

  global.PVDBLocalWorkbench = api;
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
})(typeof window !== 'undefined' ? window : (typeof globalThis !== 'undefined' ? globalThis : this));
