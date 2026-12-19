/* Plant Virus DB — site-wide task companion (v1, 2026-12-18)
 *
 * Keeps the current browser's tasks resident across page navigation/reloads:
 *   - tasks are stored in localStorage (`pvdb_tasks_v1`), keyed by Job ID;
 *   - `/task-center/api/jobs` syncs the browser/account's own jobs from every
 *     tool (queue/running/completed/failed/cancelled) every few seconds;
 *   - a task id opened via ?jobID= / ?job= falls back to
 *     `/task-center/api/lookup?jobID=` (works for shared public links too);
 *   - the assistant (or a standalone dock if unavailable) shows status,
 *     progress, elapsed time, the full Job ID (with Copy ID) and a result link;
 *   - when an active task reaches a terminal state a stacked toast fires with
 *     the Job ID and an "Open result" action — on any page of the site.
 *
 * Public API: PVDB_tasks.track(jobId, meta), .untrack(id), .refresh(),
 *             .list(), .open(task), .toggle(open?)
 */
(function (global) {
  'use strict';
  if (global.PVDB_tasks) return;

  var STORE_KEY = 'pvdb_tasks_v1';
  var MAX_TASKS = 20;
  var MAX_AGE_MS = 3 * 86400 * 1000;
  var RECENT_SERVER_MS = 24 * 3600 * 1000;
  var SYNC_ACTIVE_MS = 3500;
  var SYNC_IDLE_MS = 8000;
  var LOOKUP_MS = 4500;

  var ACTIVE = {
    queued: 1, pending: 1, running: 1, working: 1,
    collecting: 1, ingesting: 1, submitted: 1, loading: 1
  };
  var TERMINAL = {
    complete: 1, completed: 1, done: 1, error: 1, failed: 1,
    cancelled: 1, canceled: 1, no_result: 1, missing: 1
  };

  var state = {
    tasks: load(),
    panelOpen: false,
    timer: null,
    syncing: false,
    lastSync: 0,
    rendering: false
  };

  function isZh() {
    try {
      if (global.PVDB_i18n && typeof global.PVDB_i18n.lang === 'function') {
        return String(global.PVDB_i18n.lang()).toLowerCase().indexOf('zh') === 0;
      }
    } catch (e) {}
    try {
      return String(localStorage.getItem('pvdb_lang') || 'en').toLowerCase() === 'zh';
    } catch (e) {}
    return false;
  }

  function tr(en, zh) {
    try {
      if (global.PVDB_i18n && typeof global.PVDB_i18n.t === 'function') {
        var v = global.PVDB_i18n.t(en, zh);
        if (v !== undefined && v !== null && v !== '') return v;
      }
    } catch (e) {}
    return isZh() ? (zh || en) : en;
  }

  function normStatus(value) {
    var s = String(value || '').trim().toLowerCase();
    if (s === 'done' || s === 'completed' || s === 'finished') return 'complete';
    if (s === 'failed') return 'error';
    if (s === 'canceled') return 'cancelled';
    if (s === 'pending') return 'queued';
    if (s === 'working' || s === 'collecting' || s === 'ingesting' || s === 'submitted') return 'running';
    return s || 'queued';
  }

  function isActive(status) { return !!ACTIVE[normStatus(status)]; }
  function isTerminal(status) { return !!TERMINAL[normStatus(status)]; }
  function validId(id) { return /^[A-Za-z0-9._-]{4,128}$/.test(String(id || '')); }

  function safeUrl(url) {
    var u = String(url || '').trim();
    if (!u) return '';
    var low = u.toLowerCase();
    if (low.indexOf('http://') === 0 || low.indexOf('https://') === 0) return u;
    if (u.charAt(0) === '/' && u.charAt(1) !== '/' && u.indexOf('\\') === -1) return u;
    return '';
  }

  function statusText(status) {
    var s = normStatus(status);
    if (s === 'queued' || s === 'loading') return tr('Queued', '排队中');
    if (s === 'running') return tr('Running', '运行中');
    if (s === 'complete') return tr('Completed', '已完成');
    if (s === 'error') return tr('Failed', '失败');
    if (s === 'cancelled') return tr('Cancelled', '已取消');
    if (s === 'no_result') return tr('No result', '无结果');
    if (s === 'missing') return tr('Not found / expired', '未找到 / 已过期');
    return s || tr('Queued', '排队中');
  }

  function normalizeTask(raw) {
    raw = raw || {};
    var progress = raw.progress;
    if (progress === null || progress === undefined || progress === '' || !isFinite(Number(progress))) {
      progress = null;
    } else {
      progress = Math.max(0, Math.min(100, Math.round(Number(progress))));
    }
    return {
      job_id: String(raw.job_id || ''),
      title: String(raw.title || ''),
      service: String(raw.service || ''),
      url: safeUrl(raw.url),
      status: normStatus(raw.status),
      message: String(raw.message || ''),
      progress: progress,
      stage: String(raw.stage || ''),
      created: Number(raw.created) || 0,
      updated: Number(raw.updated) || 0,
      added: Number(raw.added) || Date.now(),
      checked: Number(raw.checked) || 0,
      missing: !!raw.missing,
      external: !!raw.external
    };
  }

  function cloneTask(t) {
    return {
      job_id: t.job_id, title: t.title, service: t.service, url: t.url,
      status: t.status, status_text: statusText(t.status), message: t.message,
      progress: t.progress, stage: t.stage, created: t.created, updated: t.updated,
      added: t.added, missing: !!t.missing, external: !!t.external
    };
  }

  function load() {
    var raw = [];
    try { raw = JSON.parse(localStorage.getItem(STORE_KEY) || '[]'); } catch (e) { raw = []; }
    if (!Array.isArray(raw)) return [];
    var out = [];
    raw.forEach(function (item) {
      if (!item || !validId(item.job_id)) return;
      out.push(normalizeTask(item));
    });
    return out.slice(0, MAX_TASKS);
  }

  function save() {
    try { localStorage.setItem(STORE_KEY, JSON.stringify(state.tasks)); } catch (e) {}
  }

  function findIndex(id) {
    for (var i = 0; i < state.tasks.length; i++) {
      if (state.tasks[i].job_id === id) return i;
    }
    return -1;
  }

  function trimTasks() {
    var kept = [];
    state.tasks.sort(function (a, b) {
      var aa = isActive(a.status) ? 0 : 1;
      var bb = isActive(b.status) ? 0 : 1;
      if (aa !== bb) return aa - bb;
      return (b.updated || b.added) - (a.updated || a.added);
    });
    state.tasks.forEach(function (t) {
      if (kept.length >= MAX_TASKS) return;
      if (!isActive(t.status) && t.added && Date.now() - t.added > MAX_AGE_MS) return;
      kept.push(t);
    });
    state.tasks = kept;
  }

  function emit(changes) {
    try {
      var ev = new CustomEvent('pvdb:tasks-updated', {
        detail: { tasks: state.tasks.map(cloneTask), changes: changes || [] }
      });
      global.dispatchEvent(ev);
    } catch (e) {}
  }

  function hasActiveOwn() {
    return state.tasks.some(function (t) { return isActive(t.status) && !t.external; });
  }

  function hasActiveAny() {
    return state.tasks.some(function (t) { return isActive(t.status); });
  }

  function hasPendingExternal() {
    return state.tasks.some(function (t) { return t.status === 'loading' || (t.external && !isTerminal(t.status)); });
  }

  /* ------------------------------------------------------------ storage API */

  function track(jobId, meta) {
    var id = String(jobId || '').trim();
    if (!validId(id)) return null;
    meta = meta || {};
    var idx = findIndex(id);
    var now = Date.now();
    var task;
    if (idx >= 0) {
      task = state.tasks[idx];
    } else {
      task = normalizeTask({ job_id: id, status: meta.status || 'queued', added: now });
      state.tasks.unshift(task);
    }
    if (meta.title !== undefined && meta.title !== null && meta.title !== '') task.title = String(meta.title);
    if (meta.service !== undefined && meta.service !== null && meta.service !== '') task.service = String(meta.service);
    if (meta.url !== undefined && meta.url !== null) {
      var u = safeUrl(meta.url);
      if (u) task.url = u;
    }
    if (meta.status !== undefined && meta.status !== null && meta.status !== '') {
      task.status = normStatus(meta.status);
    }
    if (meta.message !== undefined && meta.message !== null) task.message = String(meta.message);
    if (meta.stage !== undefined && meta.stage !== null) task.stage = String(meta.stage);
    if (meta.progress !== undefined && meta.progress !== null && meta.progress !== '') {
      var p = Number(meta.progress);
      if (isFinite(p)) task.progress = Math.max(0, Math.min(100, Math.round(p)));
    }
    if (meta.created !== undefined && meta.created !== null && meta.created !== '') {
      task.created = Number(meta.created) || task.created;
    }
    if (meta.updated !== undefined && meta.updated !== null && meta.updated !== '') {
      task.updated = Number(meta.updated) || task.updated;
    }
    if (meta.external !== undefined) task.external = !!meta.external;
    if (meta.checked !== undefined) task.checked = Number(meta.checked) || 0;
    if (meta.missing !== undefined) task.missing = !!meta.missing;
    trimTasks();
    save();
    render();
    emit([{ job_id: id, prev: task.status, status: task.status, task: cloneTask(task), notify: false }]);
    schedule(120);
    return task;
  }

  function untrack(jobId) {
    var id = String(jobId || '');
    var idx = findIndex(id);
    if (idx < 0) return false;
    state.tasks.splice(idx, 1);
    save();
    render();
    emit([{ job_id: id, removed: true, notify: false }]);
    schedule(200);
    return true;
  }

  function openTask(task) {
    if (!task) return;
    var id = task.job_id || task;
    var url = safeUrl(task.url) || ('/task-center/?jobID=' + encodeURIComponent(id));
    global.location.href = url;
  }

  /* ------------------------------------------------------------- server sync */

  function progressFromPayload(job) {
    var p = job.progress;
    if ((p === null || p === undefined || p === '') && job.meta && typeof job.meta === 'object') {
      p = job.meta.progress;
    }
    if (p === null || p === undefined || p === '' || !isFinite(Number(p))) return null;
    return Math.max(0, Math.min(100, Math.round(Number(p))));
  }

  function stageFromPayload(job) {
    if (job.stage) return String(job.stage);
    if (job.meta && typeof job.meta === 'object' && job.meta.stage) return String(job.meta.stage);
    return '';
  }

  function applyServerJob(job, opts) {
    if (!job || !validId(job.job_id)) return null;
    opts = opts || {};
    var id = String(job.job_id);
    var nextStatus = normStatus(job.status);
    var nowSec = Date.now() / 1000;
    var ts = Number(job.updated || job.created || 0);
    var isRecent = ts && (nowSec - ts) < (RECENT_SERVER_MS / 1000);
    var idx = findIndex(id);
    var task;
    var change = null;
    if (idx >= 0) {
      task = state.tasks[idx];
      var prev = task.status;
      task.status = nextStatus;
      if (job.title) task.title = String(job.title);
      if (job.service) task.service = String(job.service);
      var u = safeUrl(job.url);
      if (u) task.url = u;
      if (job.message !== undefined && job.message !== null) task.message = String(job.message);
      var prog = progressFromPayload(job);
      if (prog !== null) task.progress = prog;
      var stg = stageFromPayload(job);
      if (stg) task.stage = stg;
      if (job.created) task.created = Number(job.created) || task.created;
      if (job.updated) task.updated = Number(job.updated) || task.updated;
      task.checked = 1;
      task.external = false;
      task.missing = false;
      if (isActive(prev) && prev !== 'loading' && isTerminal(nextStatus) && opts.notify !== false) {
        change = {
          job_id: id, prev: prev, status: nextStatus, task: cloneTask(task),
          notify: true, kind: nextStatus === 'complete' ? 'success'
            : nextStatus === 'error' ? 'error' : (nextStatus === 'cancelled' ? 'info' : 'info')
        };
      }
    } else {
      if (!isActive(nextStatus) && !isRecent && !opts.force) return null;
      task = normalizeTask({
        job_id: id,
        title: job.title || '',
        service: job.service || '',
        url: job.url || '',
        status: nextStatus,
        message: job.message || '',
        progress: progressFromPayload(job),
        stage: stageFromPayload(job),
        created: job.created || 0,
        updated: job.updated || job.created || 0,
        added: Date.now(),
        checked: 1,
        external: false,
        missing: false
      });
      state.tasks.unshift(task);
      change = { job_id: id, prev: '', status: nextStatus, task: cloneTask(task), notify: false };
    }
    return change || { job_id: id, prev: '', status: nextStatus, task: cloneTask(task), notify: false };
  }

  function fetchJson(url, timeoutMs) {
    return new Promise(function (resolve, reject) {
      var opts = { cache: 'no-store', credentials: 'same-origin', headers: { 'Accept': 'application/json' } };
      var timer = null;
      function done() { if (timer) { clearTimeout(timer); timer = null; } }
      if (typeof AbortController !== 'undefined') {
        var ctrl = new AbortController();
        opts.signal = ctrl.signal;
        timer = setTimeout(function () { try { ctrl.abort(); } catch (e) {} }, timeoutMs || 9000);
      }
      fetch(url, opts).then(function (res) {
        done();
        return res.text().then(function (txt) {
          var data = null;
          try { data = txt ? JSON.parse(txt) : null; } catch (e) {}
          resolve({ status: res.status, ok: res.ok, data: data });
        });
      }).catch(function (err) { done(); reject(err); });
    });
  }

  function fireCompletionToast(change) {
    var task = change.task || {};
    var id = task.job_id || change.job_id;
    var isSuccess = change.status === 'complete';
    var isError = change.status === 'error';
    var kind = isSuccess ? 'success' : isError ? 'error' : 'info';
    var title = isSuccess ? tr('Task completed', '任务已完成')
      : isError ? tr('Task failed', '任务失败')
      : tr('Task cancelled', '任务已取消');
    var head = task.title ? String(task.title).slice(0, 80) + ' · ' : '';
    var desc = head + tr('Task ID: ', '任务 ID：') + id;
    if (isError && task.message) desc += ' · ' + String(task.message).slice(0, 100);

    function show() {
      try {
        if (!(global.PVDB && global.PVDB.toast)) return;
        var opts = {
          description: desc,
          duration: isError ? 9000 : 7000,
          action: {
            label: tr('Open result', '打开结果'),
            onClick: function () { openTask(task); }
          }
        };
        if (typeof global.PVDB.toast[kind] === 'function') global.PVDB.toast[kind](title, opts);
        else if (typeof global.PVDB.toast.info === 'function') global.PVDB.toast.info(title, opts);
      } catch (e) {}
    }

    if (global.PVDB && global.PVDB.toast) {
      show();
      return;
    }
    // toast.js is normally injected by site-nav.js; load lazily if this page
    // does not include the shared nav (or it is still loading).
    var existing = document.querySelector('script[src*="/lib/toast.js"]');
    if (existing) {
      var tries = 0;
      var wait = setInterval(function () {
        tries += 1;
        if (global.PVDB && global.PVDB.toast) {
          clearInterval(wait);
          show();
        } else if (tries > 30) {
          clearInterval(wait);
        }
      }, 150);
      return;
    }
    var s = document.createElement('script');
    s.src = '/lib/toast.js';
    s.onload = show;
    document.head.appendChild(s);
  }

  function refreshExternal() {
    var targets = state.tasks.filter(function (t) {
      return t.status === 'loading' || (t.external && !isTerminal(t.status));
    });
    if (!targets.length) return Promise.resolve();
    var chain = Promise.resolve();
    targets.forEach(function (t) {
      chain = chain.then(function () {
        return fetchJson('/task-center/api/lookup?jobID=' + encodeURIComponent(t.job_id), 8000)
          .then(function (res) {
            if (res.status === 404) {
              var idx = findIndex(t.job_id);
              if (idx >= 0) {
                var task = state.tasks[idx];
                if (!isTerminal(task.status)) {
                  task.status = 'missing';
                  task.missing = true;
                  task.checked = 1;
                  task.updated = Date.now() / 1000;
                }
              }
              return;
            }
            if (!res.ok || !res.data || !res.data.ok || !res.data.job) return;
            var job = res.data.job;
            var change = applyServerJob(job, { force: true, notify: true });
            if (change && change.notify) {
              pendingToasts.push(change);
            }
          })
          .catch(function () {});
      });
    });
    return chain;
  }

  var pendingToasts = [];

  function refresh() {
    if (state.syncing) return Promise.resolve();
    state.syncing = true;
    var changes = [];
    var hadActive = hasActiveAny();
    return fetchJson('/task-center/api/jobs?limit=200', 9000)
      .then(function (res) {
        if (res.ok && res.data && res.data.ok && Array.isArray(res.data.jobs)) {
          var seen = {};
          res.data.jobs.forEach(function (job) {
            if (!job || !validId(job.job_id)) return;
            seen[job.job_id] = 1;
            var ch = applyServerJob(job, { notify: true });
            if (ch) changes.push(ch);
          });
          // Active own tasks missing from the account list are either expired or
          // shared/public jobs opened from another browser; fall back to lookup.
          state.tasks.forEach(function (t) {
            if (seen[t.job_id]) return;
            if (!t.external && isActive(t.status) && t.job_id) {
              t.external = true;
            }
          });
          state.lastSync = Date.now();
        }
        return refreshExternal();
      })
      .catch(function () { return refreshExternal(); })
      .then(function () {
        state.syncing = false;
        trimTasks();
        var toasts = [];
        changes.forEach(function (c) {
          if (c.notify) toasts.push(c);
        });
        while (pendingToasts.length) toasts.push(pendingToasts.shift());
        save();
        render();
        emit(changes);
        toasts.forEach(fireCompletionToast);
        schedule();
        if (hadActive && !hasActiveAny() && typeof global.requestAnimationFrame === 'function') {
          try { global.requestAnimationFrame(function () { render(); }); } catch (e) {}
        }
      });
  }

  function schedule(immediateMs) {
    if (state.timer) { clearTimeout(state.timer); state.timer = null; }
    var delay;
    if (immediateMs !== undefined) {
      delay = Math.max(50, Number(immediateMs) || 50);
    } else if (hasActiveAny() || hasPendingExternal()) {
      delay = SYNC_ACTIVE_MS;
    } else {
      delay = SYNC_IDLE_MS;
    }
    if (document.hidden && immediateMs === undefined) delay = Math.max(delay, 30000);
    state.timer = setTimeout(function () {
      state.timer = null;
      if (document.hidden) { schedule(); return; }
      refresh();
    }, delay);
  }

  /* ------------------------------------------------------------------- UI */

  var CSS = [
    '#pvdb-task-dock{position:fixed;left:18px;bottom:18px;z-index:9997;font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif;font-size:12.5px;color:#1f3442}',
    '#pvdb-task-dock[hidden]{display:none!important}',
    '#pvdb-task-dock *{box-sizing:border-box}',
    '#pvdb-task-toggle{display:inline-flex;align-items:center;gap:7px;border:1px solid #c9d9e4;background:#fff;color:#17506f;border-radius:999px;padding:8px 13px;font:inherit;font-weight:600;cursor:pointer;box-shadow:0 6px 18px rgba(10,40,60,.16);transition:background .15s,border-color .15s,box-shadow .15s;max-width:min(330px,calc(100vw - 96px))}',
    '#pvdb-task-toggle:hover,#pvdb-task-toggle:focus-visible{background:#f2f9f6;border-color:#8fbfae;outline:none}',
    '#pvdb-task-dock.open #pvdb-task-toggle{background:#17506f;color:#fff;border-color:#17506f}',
    '#pvdb-task-toggle .tk-dot{width:8px;height:8px;border-radius:50%;background:#2c6e49;flex:none}',
    '#pvdb-task-toggle .tk-dot.active{background:#d97706;animation:tk-pulse 1.3s infinite}',
    '@keyframes tk-pulse{0%,100%{opacity:1}50%{opacity:.35}}',
    '#pvdb-task-toggle .tk-spin{width:12px;height:12px;border:2px solid #c9d9e4;border-top-color:#17506f;border-radius:50%;animation:tk-spin .9s linear infinite;flex:none}',
    '@keyframes tk-spin{to{transform:rotate(360deg)}}',
    '#pvdb-task-toggle .tk-label{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}',
    '#pvdb-task-toggle .tk-count{background:#e7f3ee;color:#1d5d42;border-radius:999px;padding:1px 7px;font-size:11px;font-weight:700;flex:none}',
    '#pvdb-task-dock.open #pvdb-task-toggle .tk-count{background:rgba(255,255,255,.2);color:#fff}',
    '#pvdb-task-panel{position:absolute;left:0;bottom:48px;width:min(380px,calc(100vw - 28px));max-height:min(62vh,520px);overflow-y:auto;background:#fff;border:1px solid #d5e2ea;border-radius:14px;box-shadow:0 16px 40px rgba(8,32,52,.24);display:none}',
    '#pvdb-task-dock.open #pvdb-task-panel{display:block}',
    '#pvdb-task-panel .tk-head{display:flex;align-items:center;gap:8px;padding:10px 12px;border-bottom:1px solid #edf2f5;position:sticky;top:0;background:#fbfdfc;border-radius:14px 14px 0 0}',
    '#pvdb-task-panel .tk-head b{font-size:13px;color:#153d57}',
    '#pvdb-task-panel .tk-head a{margin-left:auto;color:#1f6fa9;text-decoration:none;font-size:11.5px;font-weight:600}',
    '#pvdb-task-panel .tk-head a:hover{text-decoration:underline}',
    '#pvdb-task-panel .tk-close{border:0;background:none;color:#7b8c99;font-size:17px;line-height:1;cursor:pointer;padding:2px 4px;border-radius:6px}',
    '#pvdb-task-panel .tk-close:hover{background:#eef3f6;color:#334}',
    '#pvdb-task-panel .pvdb-task-item{padding:10px 12px;border-bottom:1px solid #f0f4f7}',
    '#pvdb-task-panel .pvdb-task-item:last-child{border-bottom:0}',
    '#pvdb-task-panel .pvdb-task-item.tk-done{opacity:.86}',
    '#pvdb-task-panel .pvdb-task-item .tk-row1{display:flex;align-items:center;gap:6px;min-width:0}',
    '#pvdb-task-panel .pvdb-task-item .tk-title{font-weight:600;color:#203c50;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;flex:1;min-width:0}',
    '#pvdb-task-panel .pvdb-task-item .tk-badge{font-size:10.5px;font-weight:700;border-radius:999px;padding:2px 7px;white-space:nowrap;flex:none;background:#eef1f0;color:#51635c}',
    '#pvdb-task-panel .pvdb-task-item .tk-badge.running,#pvdb-task-panel .pvdb-task-item .tk-badge.loading{background:#e6f0fb;color:#1c5d99}',
    '#pvdb-task-panel .pvdb-task-item .tk-badge.complete{background:#e7f4ec;color:#256b47}',
    '#pvdb-task-panel .pvdb-task-item .tk-badge.error,#pvdb-task-panel .pvdb-task-item .tk-badge.missing{background:#fdecea;color:#b3261e}',
    '#pvdb-task-panel .pvdb-task-item .tk-badge.cancelled{background:#f1f5f9;color:#64748b}',
    '#pvdb-task-panel .pvdb-task-item .tk-idrow{display:flex;align-items:center;gap:6px;margin-top:5px}',
    '#pvdb-task-panel .pvdb-task-item .tk-id{font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;font-size:11px;color:#48606f;word-break:break-all;user-select:all;flex:1;min-width:0}',
    '#pvdb-task-panel .pvdb-task-item .tk-copy{border:1px solid #cfd8dc;background:#fff;color:#2c6e49;border-radius:6px;padding:2px 7px;font:inherit;font-size:10.5px;cursor:pointer;flex:none}',
    '#pvdb-task-panel .pvdb-task-item .tk-copy:hover{background:#eef7f1;border-color:#9fc8b0}',
    '#pvdb-task-panel .pvdb-task-item .tk-bar{height:4px;background:#e9eff3;border-radius:999px;overflow:hidden;margin-top:6px}',
    '#pvdb-task-panel .pvdb-task-item .tk-bar i{display:block;height:100%;background:linear-gradient(90deg,#134e6f,#1f6b4a)}',
    '#pvdb-task-panel .pvdb-task-item .tk-meta{color:#6b7f8e;font-size:11px;margin-top:5px;line-height:1.5;overflow-wrap:anywhere}',
    '#pvdb-task-panel .pvdb-task-item .tk-actions{display:flex;gap:8px;align-items:center;margin-top:6px}',
    '#pvdb-task-panel .pvdb-task-item .tk-actions a{color:#1f6fa9;text-decoration:none;font-size:11.5px;font-weight:600}',
    '#pvdb-task-panel .pvdb-task-item .tk-actions a:hover{text-decoration:underline}',
    '#pvdb-task-panel .pvdb-task-item .tk-actions button.tk-remove{margin-left:auto;border:0;background:none;color:#8b9aa5;font-size:11px;cursor:pointer;padding:2px 4px;border-radius:5px}',
    '#pvdb-task-panel .pvdb-task-item .tk-actions button.tk-remove:hover{color:#b3261e;background:#fdecea}',
    '#pvdb-task-panel .tk-empty{padding:18px 14px;color:#6b7f8e;font-size:12px;text-align:center}',
    '@media(max-width:640px){#pvdb-task-dock{left:10px;bottom:calc(10px + env(safe-area-inset-bottom))}#pvdb-task-toggle{padding:7px 10px;font-size:12px}#pvdb-task-panel{bottom:44px}}',
    '#pvai-panel #pvdb-task-dock{position:static;min-height:0;overflow:auto;overscroll-behavior:contain;text-align:left}',
    '#pvai-panel #pvdb-task-panel{position:static;width:100%;max-height:none;overflow:visible;border:0;box-shadow:none}',
    '#pvai-panel #pvdb-task-panel .tk-head{z-index:1;background:#f3f8fa;border-radius:0;padding:12px 16px}',
    '#pvai-panel #pvdb-task-panel .tk-head a{font-size:13px}',
    '#pvai-panel #pvdb-task-panel .pvdb-task-item{padding:14px 16px;font-size:14px}',
    '#pvai-panel #pvdb-task-panel :is(.tk-id,.tk-meta,.tk-copy,.tk-remove,.tk-badge){font-size:12px}',
    '#pvai-panel #pvdb-task-panel .tk-actions a{font-size:13px} ',
    '#pvai-panel #pvdb-task-panel .tk-empty{padding:36px 12px;font-size:14px}',
    '@media print{#pvdb-task-dock{display:none!important}}'
  ].join('');

  function el(tag, cls, text) {
    var n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text !== undefined && text !== null) n.textContent = String(text);
    return n;
  }

  function ensureDock() {
    if (!document.body) return null;
    if (!document.getElementById('pvdb-task-style')) {
      var st = document.createElement('style');
      st.id = 'pvdb-task-style';
      st.textContent = CSS;
      document.head.appendChild(st);
    }
    var root = document.getElementById('pvdb-task-dock');
    if (root) return root;
    root = document.createElement('div');
    root.id = 'pvdb-task-dock';
    root.setAttribute('role', 'region');
    root.setAttribute('aria-label', tr('Task status', '任务状态'));
    document.body.appendChild(root);
    root.addEventListener('click', onDockClick);
    return root;
  }

  function copyText(text) {
    try {
      if (navigator.clipboard && global.isSecureContext) {
        return navigator.clipboard.writeText(text).then(function () { return true; }).catch(function () { return false; });
      }
    } catch (e) {}
    try {
      var ta = document.createElement('textarea');
      ta.value = text;
      ta.setAttribute('readonly', '');
      ta.style.position = 'fixed';
      ta.style.left = '-9999px';
      document.body.appendChild(ta);
      ta.select();
      var ok = false;
      try { ok = document.execCommand && document.execCommand('copy'); } catch (e2) { ok = false; }
      ta.remove();
      return Promise.resolve(!!ok);
    } catch (e3) {
      return Promise.resolve(false);
    }
  }

  function elapsedText(task) {
    if (!isActive(task.status)) return '';
    var start = Number(task.created) ? Number(task.created) * 1000 : (task.added || Date.now());
    if (start > Date.now()) start = task.added || Date.now();
    var secs = Math.max(0, Math.round((Date.now() - start) / 1000));
    if (secs < 60) return secs + 's';
    var m = Math.floor(secs / 60), s = secs % 60;
    if (m < 60) return m + 'm ' + (s < 10 ? '0' : '') + s + 's';
    return Math.floor(m / 60) + 'h ' + (m % 60) + 'm';
  }

  function sortedTasks() {
    return state.tasks.slice().sort(function (a, b) {
      var aa = isActive(a.status) ? 0 : 1;
      var bb = isActive(b.status) ? 0 : 1;
      if (aa !== bb) return aa - bb;
      return (b.updated || b.added) - (a.updated || a.added);
    });
  }

  var updateLauncher = null;
  function attach(panel, update) {
    var root = ensureDock();
    if (!root) return;
    panel.appendChild(root);
    updateLauncher = update;
    render();
  }

  function render() {
    if (state.rendering) return;
    if (!document.body) return;
    state.rendering = true;
    try {
      var root = ensureDock();
      if (!root) return;
      var activeCount = state.tasks.filter(function (t) { return isActive(t.status); }).length;
      if (updateLauncher) {
        updateLauncher(activeCount, state.tasks.length, state.panelOpen);
        root.setAttribute('aria-label', tr('Task status', '任务状态'));
      }
      if (updateLauncher ? !state.panelOpen : !state.tasks.length) {
        root.hidden = true;
        root.innerHTML = '';
        root.classList.remove('open');
        state.panelOpen = false;
        return;
      }
      var scroll = root.scrollTop;
      var focused = updateLauncher && root.contains(document.activeElement) ? document.activeElement : null;
      root.hidden = false;
      var tasks = sortedTasks();
      root.classList.toggle('open', !!state.panelOpen);

      var frag = document.createDocumentFragment();
      if (!updateLauncher) {
        var toggle = el('button', 'pvdb-task-toggle');
        toggle.type = 'button';
        toggle.id = 'pvdb-task-toggle';
        toggle.setAttribute('data-action', 'toggle');
        toggle.setAttribute('aria-expanded', state.panelOpen ? 'true' : 'false');
        toggle.setAttribute('aria-controls', 'pvdb-task-panel');
        if (activeCount) {
          var sp = el('span', 'tk-spin');
          sp.setAttribute('aria-hidden', 'true');
          toggle.appendChild(sp);
        } else {
          var dot = el('span', 'tk-dot');
          dot.setAttribute('aria-hidden', 'true');
          toggle.appendChild(dot);
        }
        var label = activeCount
          ? tr('Tasks', '任务') + ' · ' + activeCount + ' ' + tr('running', '运行中')
          : tr('Tasks', '任务');
        toggle.appendChild(el('span', 'tk-label', label));
        if (!activeCount) toggle.appendChild(el('span', 'tk-count', String(state.tasks.length)));
        frag.appendChild(toggle);
      }

      var panel = el('div', 'tk-panel');
      panel.id = 'pvdb-task-panel';
      var head = el('div', 'tk-head');
      head.appendChild(el('b', '', tr('Recent tasks', '最近任务')));
      var tc = el('a', '', tr('Task Center', '任务中心'));
      tc.href = '/task-center/';
      head.appendChild(tc);
      var close = el('button', 'tk-close', '×');
      close.type = 'button';
      close.setAttribute('data-action', 'close');
      close.setAttribute('aria-label', tr('Close', '关闭'));
      if (!updateLauncher) head.appendChild(close);
      panel.appendChild(head);

      if (!tasks.length) {
        panel.appendChild(el('div', 'tk-empty', tr('No recent tasks', '暂无最近任务')));
      } else {
        tasks.forEach(function (t) {
          var item = el('div', 'pvdb-task-item ' + (isActive(t.status) ? 'tk-active' : 'tk-done'));
          item.setAttribute('data-job-id', t.job_id);
          item.setAttribute('data-status', t.status);
          var row1 = el('div', 'tk-row1');
          var title = el('span', 'tk-title', t.title || t.service || t.job_id);
          if (t.title) title.title = t.title;
          row1.appendChild(title);
          row1.appendChild(el('span', 'tk-badge ' + t.status, statusText(t.status)));
          item.appendChild(row1);

          var idrow = el('div', 'tk-idrow');
          idrow.appendChild(el('code', 'tk-id', t.job_id));
          var copyBtn = el('button', 'tk-copy', tr('Copy ID', '复制 ID'));
          copyBtn.type = 'button';
          copyBtn.setAttribute('data-action', 'copy-id');
          copyBtn.setAttribute('data-job-id', t.job_id);
          idrow.appendChild(copyBtn);
          item.appendChild(idrow);

          if (isActive(t.status)) {
            if (t.progress !== null && t.progress !== undefined) {
              var bar = el('div', 'tk-bar');
              var fill = el('i');
              fill.style.width = Math.max(3, Math.min(100, Number(t.progress) || 0)) + '%';
              bar.appendChild(fill);
              item.appendChild(bar);
            }
            var bits = [];
            var elap = elapsedText(t);
            if (elap) bits.push(elap);
            if (t.stage) bits.push(t.stage);
            if (t.progress !== null && t.progress !== undefined) bits.push(t.progress + '%');
            if (bits.length) item.appendChild(el('div', 'tk-meta', bits.join(' · ')));
          } else if (t.message && (t.status === 'error' || t.status === 'missing')) {
            item.appendChild(el('div', 'tk-meta', String(t.message).slice(0, 140)));
          }

          var actions = el('div', 'tk-actions');
          var open = el('a', '', isActive(t.status) ? tr('View status', '查看进度') : tr('Open result', '打开结果'));
          open.href = t.url || ('/task-center/?jobID=' + encodeURIComponent(t.job_id));
          open.setAttribute('data-action', 'open');
          open.setAttribute('data-job-id', t.job_id);
          actions.appendChild(open);
          var lookup = el('a', '', tr('Lookup', '任务中心查看'));
          lookup.href = '/task-center/?jobID=' + encodeURIComponent(t.job_id);
          actions.appendChild(lookup);
          var rm = el('button', 'tk-remove', tr('Remove', '移除'));
          rm.type = 'button';
          rm.setAttribute('data-action', 'remove');
          rm.setAttribute('data-job-id', t.job_id);
          actions.appendChild(rm);
          item.appendChild(actions);
          panel.appendChild(item);
        });
      }
      frag.appendChild(panel);
      root.innerHTML = '';
      root.appendChild(frag);
      if (updateLauncher) {
        root.scrollTop = scroll;
        if (focused) {
          var controls = root.querySelectorAll('a,button');
          for (var i = 0; i < controls.length; i++) {
            var c = controls[i];
            if (c.className === focused.className && c.href === focused.href &&
                c.getAttribute('data-job-id') === focused.getAttribute('data-job-id')) {
              c.focus({ preventScroll: true });
              break;
            }
          }
        }
      }
    } finally {
      state.rendering = false;
    }
  }

  function onDockClick(e) {
    var target = e.target;
    if (!target || !target.closest) return;
    var control = target.closest('[data-action]');
    if (!control) return;
    var action = control.getAttribute('data-action');
    var jobId = control.getAttribute('data-job-id') || '';
    if (action === 'toggle') {
      state.panelOpen = !state.panelOpen;
      render();
      return;
    }
    if (action === 'close') {
      state.panelOpen = false;
      render();
      return;
    }
    if (action === 'copy-id') {
      e.preventDefault();
      var original = control.textContent;
      copyText(jobId).then(function (ok) {
        control.textContent = ok ? tr('Copied', '已复制') : tr('Copy failed', '复制失败');
        setTimeout(function () { control.textContent = original; }, 1400);
      });
      return;
    }
    if (action === 'remove') {
      e.preventDefault();
      e.stopPropagation();
      untrack(jobId);
      return;
    }
    if (action === 'open') {
      // Let the anchor navigate normally; this also closes the panel state on
      // unload naturally.
    }
  }

  /* ---------------------------------------------------------- auto & events */

  function trackFromUrl() {
    try {
      var q = new URLSearchParams(global.location.search);
      var keys = ['jobID', 'job_id', 'jobId', 'job'];
      var id = '';
      for (var i = 0; i < keys.length; i++) {
        var v = q.get(keys[i]);
        if (v && validId(v)) { id = v; break; }
      }
      if (!id) return;
      var path = global.location.pathname || '/';
      var service = '';
      if (path.indexOf('/analyze') === 0) service = 'analyze';
      else if (path.indexOf('/taxablast') === 0) service = 'taxablast';
      else if (path.indexOf('/tools/evolution') === 0) service = 'evolution';
      var idx = findIndex(id);
      if (idx >= 0) return; // already tracked; sync/lookup will refresh it
      var url = '';
      if (service === 'analyze') url = '/analyze/?jobID=' + encodeURIComponent(id);
      else if (service === 'taxablast') url = '/taxablast/?job=' + encodeURIComponent(id);
      else if (service === 'evolution') url = '/tools/evolution/?jobID=' + encodeURIComponent(id);
      track(id, { service: service, status: 'loading', url: url, external: service ? false : true });
    } catch (e) {
      // Ignore malformed query strings.
    }
  }

  function init() {
    trackFromUrl();
    render();
    refresh();
    global.addEventListener('storage', function (e) {
      if (e && e.key === STORE_KEY) {
        state.tasks = load();
        render();
      }
    });
    document.addEventListener('visibilitychange', function () {
      if (!document.hidden) refresh();
    });
    global.addEventListener('focus', function () { refresh(); });
    global.addEventListener('pvdb:langchange', function () { render(); });
    // Periodically refresh the relative elapsed label of running tasks.
    setInterval(function () {
      if (document.hidden || state.rendering) return;
      if (hasActiveAny() && state.panelOpen) render();
    }, 1000);
  }

  global.PVDB_tasks = {
    version: '1.1',
    attach: attach,
    track: track,
    untrack: untrack,
    refresh: refresh,
    list: function () { return state.tasks.map(cloneTask); },
    open: openTask,
    toggle: function (open) {
      state.panelOpen = (open === undefined) ? !state.panelOpen : !!open;
      render();
    }
  };

  if (global.dispatchEvent && global.CustomEvent) global.dispatchEvent(new CustomEvent('pvdb:tasks-ready'));
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }
})(window);
