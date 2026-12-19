/* ============================================================
 * Plant Virus DB — Agent Trace
 * ------------------------------------------------------------
 * Renders GET /api/agent/log (redacted JSONL audit trail).
 * No frameworks, no CDN, no external requests besides that API.
 *
 * Grouping rule: entries are grouped into one run by plan_id when
 * present, otherwise run_id, otherwise request_id.  Plan and run
 * calls use different request_ids of their own, but share plan_id,
 * so plan_id is what keeps one logical run on one timeline.
 * ============================================================ */
(function () {
  'use strict';

  var ENDPOINT = '/api/agent/log';
  var state = {
    limit: 200,
    entries: [],
    logPath: '',
    fetchedAt: null,
    error: null,
    loading: false,
    filters: { event: 'all', status: 'all', taskType: 'all', q: '' }
  };

  function $(id) { return document.getElementById(id); }

  function esc(value) {
    return String(value == null ? '' : value)
      .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
  }

  function currentLang() {
    try { return localStorage.getItem('pvdb_lang') === 'zh' ? 'zh' : 'en'; }
    catch (e) { return 'en'; }
  }

  function t(en, zh) { return currentLang() === 'zh' ? zh : en; }

  function fmtTs(ts, withMillis) {
    var s = String(ts || '');
    var m = /^(\d{4}-\d{2}-\d{2})T(\d{2}:\d{2}:\d{2})(?:\.(\d{1,6}))?Z?$/.exec(s);
    if (!m) return s || '—';
    var frac = (withMillis && m[3]) ? '.' + m[3].slice(0, 3) : '';
    var suffix = (m[3] || /Z$/.test(s)) ? 'Z' : '';
    return m[1] + ' ' + m[2] + frac + suffix;
  }

  function fmtClock(d) {
    if (!(d instanceof Date) || isNaN(d.getTime())) return '—';
    return d.toISOString().slice(11, 19) + ' UTC';
  }

  function fmtMs(ms) {
    if (ms == null || ms === '') return '—';
    var n = Number(ms);
    if (!isFinite(n) || n < 0) return '—';
    if (n < 1000) return (n < 10 ? String(Math.round(n * 10) / 10) : String(Math.round(n))) + ' ms';
    return (n / 1000).toFixed(2) + ' s';
  }

  function percentile(values, q) {
    if (!values.length) return null;
    var a = values.slice().sort(function (x, y) { return x - y; });
    if (a.length === 1) return a[0];
    var pos = (a.length - 1) * q;
    var lo = Math.floor(pos);
    var hi = Math.ceil(pos);
    if (lo === hi) return a[lo];
    return a[lo] + (a[hi] - a[lo]) * (pos - lo);
  }

  function unique(list) {
    var seen = Object.create(null);
    var out = [];
    for (var i = 0; i < list.length; i++) {
      var v = list[i];
      if (v == null || v === '') continue;
      var k = String(v);
      if (!seen[k]) { seen[k] = true; out.push(v); }
    }
    return out;
  }

  function statusClass(status) {
    var s = String(status || '').toLowerCase();
    if (s === 'ok' || s === 'success' || s === 'succeeded') return 'ok';
    if (/reject|error|fail|expired|timeout/.test(s)) return 'bad';
    if (s === 'planned') return 'planned';
    return 'other';
  }

  function eventClass(ev) {
    if (ev === 'plan') return 'plan';
    if (ev === 'run') return 'run';
    if (ev === 'research_step') return 'research';
    return 'other';
  }

  function runKey(entry) {
    return entry.plan_id || entry.run_id || entry.request_id || '(unknown)';
  }

  function runKeyLabel(key) {
    var s = String(key);
    if (s.length <= 18) return s;
    return s.slice(0, 10) + '…' + s.slice(-4);
  }

  function matches(entry) {
    var f = state.filters;
    if (f.event !== 'all' && String(entry.event || '') !== f.event) return false;
    var status = String(entry.status || '').toLowerCase();
    if (f.status === 'ok' && status !== 'ok' && status !== 'success' && status !== 'succeeded') return false;
    if (f.status === 'error' && !/error|fail|expired|timeout/.test(status)) return false;
    if (f.status === 'rejected' && !/reject/.test(status)) return false;
    if (f.taskType !== 'all' && String(entry.task_type || '') !== f.taskType) return false;
    if (f.q) {
      var hay;
      try { hay = JSON.stringify(entry).toLowerCase(); }
      catch (e) { hay = String(entry).toLowerCase(); }
      if (hay.indexOf(f.q) < 0) return false;
    }
    return true;
  }

  function groupRuns(entries) {
    var map = Object.create(null);
    for (var i = 0; i < entries.length; i++) {
      var entry = entries[i];
      if (!entry || typeof entry !== 'object') continue;
      var key = String(runKey(entry));
      if (!map[key]) map[key] = { key: key, entries: [] };
      map[key].entries.push(entry);
    }
    var runs = [];
    for (var k in map) {
      if (!Object.prototype.hasOwnProperty.call(map, k)) continue;
      var run = map[k];
      run.entries.sort(function (a, b) { return String(a.ts || '').localeCompare(String(b.ts || '')); });
      run.firstTs = run.entries.length ? run.entries[0].ts : '';
      run.lastTs = run.entries.length ? run.entries[run.entries.length - 1].ts : '';
      run.totalMs = 0;
      for (var j = 0; j < run.entries.length; j++) {
        var n = Number(run.entries[j].duration_ms);
        if (isFinite(n) && n > 0) run.totalMs += n;
      }
      runs.push(run);
    }
    runs.sort(function (a, b) { return String(b.lastTs || '').localeCompare(String(a.lastTs || '')); });
    return runs;
  }

  function shortId(v) {
    var s = String(v || '');
    return s.length > 14 ? s.slice(0, 10) + '…' : s;
  }

  function entryHtml(entry) {
    var ev = String(entry.event || '—');
    var evc = eventClass(entry.event);
    var st = String(entry.status || '—');
    var stc = statusClass(entry.status);
    var out = [];
    out.push('<li class="ev ev-' + evc + '">');
    out.push('<div class="ev-line">');
    out.push('<time class="mono muted" title="' + esc(entry.ts || '') + '">' + esc(fmtTs(entry.ts, true)) + '</time>');
    out.push('<span class="badge ev-' + evc + '">' + esc(ev) + '</span>');
    out.push('<span class="status ' + stc + '">' + esc(st) + '</span>');
    if (entry.task_type) out.push('<span class="muted">' + esc(entry.task_type) + '</span>');
    if (entry.tool) out.push('<span class="chip gray">' + esc(entry.tool) + '</span>');
    out.push('<span class="dur" title="duration_ms">' + esc(fmtMs(entry.duration_ms)) + '</span>');
    out.push('</div>');

    if (entry.output_summary) {
      out.push('<div class="summary">' + esc(entry.output_summary) + '</div>');
    }
    if (entry.error) {
      out.push('<div class="err">' + esc(entry.error) + '</div>');
    }

    var meta = [];
    if (entry.request_id) {
      meta.push('<span class="lbl">request</span><span class="mono" title="' + esc(entry.request_id) + '">' + esc(shortId(entry.request_id)) + '</span>');
    }
    if (entry.run_id && String(entry.run_id) !== String(runKey(entry))) {
      meta.push('<span class="lbl">run</span><span class="mono" title="' + esc(entry.run_id) + '">' + esc(shortId(entry.run_id)) + '</span>');
    }
    if (entry.step != null && entry.step !== '') {
      meta.push('<span class="lbl">step</span><span class="chip">' + esc(entry.step) + '</span>');
    }
    if (entry.state_digest) {
      var digest = String(entry.state_digest);
      meta.push('<span class="lbl">state</span><span class="mono" title="' + esc(digest) + '">' + esc(shortId(digest)) + '</span>');
    }
    if (meta.length) out.push('<div class="meta">' + meta.join('') + '</div>');

    if (Array.isArray(entry.params_keys) && entry.params_keys.length) {
      var keys = [];
      for (var i = 0; i < entry.params_keys.length; i++) {
        keys.push('<span class="chip">' + esc(entry.params_keys[i]) + '</span>');
      }
      out.push('<div class="meta"><span class="lbl">' + esc(t('params', '参数')) + '</span>' + keys.join('') + '</div>');
    }

    var raw;
    try { raw = JSON.stringify(entry, null, 2); }
    catch (e) { raw = String(entry); }
    out.push('<details class="raw"><summary>' + esc(t('Raw JSON', '原始 JSON')) + '</summary><pre>' + esc(raw) + '</pre></details>');
    out.push('</li>');
    return out.join('');
  }

  function runHtml(run) {
    var types = unique(run.entries.map(function (e) { return e.task_type; }));
    var statuses = unique(run.entries.map(function (e) { return e.status; }));
    var chips = [];
    var i;
    for (i = 0; i < types.length && i < 3; i++) chips.push('<span class="chip">' + esc(types[i]) + '</span>');
    if (types.length > 3) chips.push('<span class="chip gray">+' + (types.length - 3) + '</span>');
    chips.push('<span class="chip gray">' + esc(run.entries.length) + ' ' + esc(t('events', '条事件')) + '</span>');
    if (run.totalMs > 0) chips.push('<span class="chip gray">' + esc(fmtMs(run.totalMs)) + '</span>');
    for (i = 0; i < statuses.length && i < 2; i++) {
      var sc = statusClass(statuses[i]);
      chips.push('<span class="chip ' + (sc === 'bad' ? 'red' : sc === 'ok' ? 'green' : 'gray') + '">' + esc(statuses[i]) + '</span>');
    }

    var html = [];
    html.push('<article class="run">');
    html.push('<header class="run-head">');
    html.push('<div class="left">');
    html.push('<span class="run-id" title="' + esc(t('group key', '分组键') + ': ' + run.key) + '">' + esc(runKeyLabel(run.key)) + '</span>');
    html.push(chips.join(''));
    html.push('</div>');
    html.push('<time title="' + esc(run.lastTs || '') + '">' + esc(fmtTs(run.lastTs, false)) + '</time>');
    html.push('</header>');
    html.push('<ol class="timeline">');
    for (var j = 0; j < run.entries.length; j++) html.push(entryHtml(run.entries[j]));
    html.push('</ol>');
    html.push('</article>');
    return html.join('');
  }

  function syncTaskOptions() {
    var sel = $('f-task');
    if (!sel) return;
    var current = state.filters.taskType;
    var types = unique(state.entries.map(function (e) { return e && e.task_type; })).sort();
    var html = ['<option value="all">' + esc(t('All task types', '全部任务类型')) + '</option>'];
    for (var i = 0; i < types.length; i++) {
      html.push('<option value="' + esc(types[i]) + '">' + esc(types[i]) + '</option>');
    }
    sel.innerHTML = html.join('');
    if (types.indexOf(current) >= 0) {
      sel.value = current;
    } else {
      state.filters.taskType = 'all';
      sel.value = 'all';
    }
  }

  function updateSummary(entries, runs) {
    var ok = 0;
    var errors = 0;
    var durations = [];
    for (var i = 0; i < entries.length; i++) {
      var e = entries[i];
      if (!e || typeof e !== 'object') continue;
      var status = String(e.status || '').toLowerCase();
      if (status === 'ok' || status === 'success' || status === 'succeeded') ok += 1;
      if (/reject|error|fail|expired|timeout/.test(status)) errors += 1;
      var n = Number(e.duration_ms);
      if (e.duration_ms != null && e.duration_ms !== '' && isFinite(n) && n >= 0) durations.push(n);
    }
    $('sum-runs').textContent = String(runs.length);
    $('sum-ok').textContent = String(ok);
    $('sum-errors').textContent = String(errors);
    $('sum-errors').className = 'v' + (errors > 0 ? ' bad' : '');
    $('sum-p50').textContent = durations.length ? fmtMs(percentile(durations, 0.5)) : '—';
    $('sum-p95').textContent = durations.length ? fmtMs(percentile(durations, 0.95)) : '—';
    $('sum-updated').textContent = state.fetchedAt ? fmtClock(state.fetchedAt) : '—';

    $('sum-runs').title = t('Runs after filters', '过滤后的运行数');
    $('sum-ok').title = t('Entries with status ok', '状态为 ok 的条目数');
    $('sum-errors').title = t('Entries with status error, failed, timeout, expired or rejected', '状态为 error/failed/timeout/expired/rejected 的条目数');
    $('sum-p50').title = t('Median per-entry duration_ms after filters', '过滤后单条 entry 的 duration_ms 中位数');
    $('sum-p95').title = t('95th percentile per-entry duration_ms after filters', '过滤后单条 entry 的 duration_ms 的 95 分位');
    $('sum-updated').title = t('Time of this fetch (UTC)', '本次拉取时间（UTC）');
  }

  function setStatus(text, isError) {
    var el = $('statusline');
    if (!el) return;
    el.innerHTML = text || '';
    el.className = 'statusline' + (isError ? ' error' : '');
  }

  function statusTextFromLoad() {
    var parts = [];
    parts.push('<b>' + esc(state.entries.length) + '</b> ' + esc(t('entries loaded', '条已加载')));
    if (state.logPath) {
      parts.push(esc(t('source', '来源')) + ': <span class="mono">' + esc(state.logPath) + '</span>');
    }
    parts.push(esc(t('fetched', '拉取于')) + ' ' + esc(fmtClock(state.fetchedAt)));
    return parts.join(' · ');
  }

  function render() {
    syncTaskOptions();
    var filtered = [];
    for (var i = 0; i < state.entries.length; i++) {
      if (state.entries[i] && typeof state.entries[i] === 'object' && matches(state.entries[i])) {
        filtered.push(state.entries[i]);
      }
    }
    var runs = groupRuns(filtered);
    updateSummary(filtered, runs);

    var box = $('runs');
    if (!box) return;
    if (!state.entries.length) {
      if (state.error) {
        box.innerHTML = '<div class="empty bad"><b>' + esc(t('Audit log unavailable.', '审计日志不可用。')) + '</b>'
          + '<span class="sub">' + esc(t('GET /api/agent/log could not be read. The agent service may be down or not deployed here.', '无法读取 GET /api/agent/log。智能体服务可能未运行或未部署到当前站点。')) + '</span></div>';
      } else {
        box.innerHTML = '<div class="empty"><b>' + esc(t('No audit entries yet.', '暂无论审计条目。')) + '</b>'
          + '<span class="sub">' + esc(t('Plan or run an agent task, then refresh this page.', '先运行一次智能体任务，再刷新本页。')) + '</span></div>';
      }
      return;
    }
    if (!filtered.length) {
      box.innerHTML = '<div class="empty"><b>' + esc(t('No entries match the current filters.', '没有条目匹配当前筛选条件。')) + '</b>'
        + '<span class="sub">' + esc(t('Clear the event, status, task type or search filter.', '请清除事件、状态、任务类型或搜索条件。')) + '</span></div>';
      return;
    }
    var html = [];
    for (var j = 0; j < runs.length; j++) html.push(runHtml(runs[j]));
    box.innerHTML = html.join('');
  }

  function setBusy(busy) {
    state.loading = busy;
    var btn = $('btn-refresh');
    if (btn) btn.disabled = busy;
  }

  function load() {
    if (state.loading) return Promise.resolve();
    setBusy(true);
    setStatus(esc(t('Loading the audit log…', '正在加载审计日志…')));
    var url = ENDPOINT + '?limit=' + encodeURIComponent(state.limit);
    return fetch(url, { cache: 'no-store', headers: { 'Accept': 'application/json' } })
      .then(function (res) {
        if (!res.ok) {
          var hint;
          if (res.status === 404) {
            hint = t('Agent log endpoint not found (HTTP 404). The primer service does not expose /api/agent/log on this deployment.',
                     '未找到审计日志端点（HTTP 404）。当前部署的 primer 服务未提供 /api/agent/log。');
          } else if (res.status === 502 || res.status === 503 || res.status === 504) {
            hint = t('Agent service unavailable (HTTP ' + res.status + '). The primer service is down or restarting.',
                     '智能体服务不可用（HTTP ' + res.status + '）。primer 服务已停止或正在重启。');
          } else {
            hint = t('Request failed (HTTP ' + res.status + ').', '请求失败（HTTP ' + res.status + '）。');
          }
          var err = new Error(hint);
          err.status = res.status;
          throw err;
        }
        return res.json();
      })
      .then(function (data) {
        if (!data || data.ok === false) {
          throw new Error((data && (data.error || data.code)) || t('The API returned ok=false.', 'API 返回 ok=false。'));
        }
        state.entries = Array.isArray(data.entries) ? data.entries : [];
        state.logPath = data.log_path ? String(data.log_path) : '';
        state.fetchedAt = new Date();
        state.error = null;
        render();
        setStatus(statusTextFromLoad());
      })
      .catch(function (err) {
        state.error = err;
        render();
        setStatus('<b>' + esc(t('Could not load the audit log.', '无法加载审计日志。')) + '</b> ' + esc(err && err.message ? err.message : String(err)), true);
      })
      .then(function () { setBusy(false); });
  }

  function debounce(fn, ms) {
    var timer = null;
    return function () {
      if (timer) clearTimeout(timer);
      timer = setTimeout(function () { timer = null; fn(); }, ms);
    };
  }

  function bind() {
    $('f-event').addEventListener('change', function () {
      state.filters.event = this.value;
      render();
    });
    $('f-status').addEventListener('change', function () {
      state.filters.status = this.value;
      render();
    });
    $('f-task').addEventListener('change', function () {
      state.filters.taskType = this.value;
      render();
    });
    $('f-limit').addEventListener('change', function () {
      state.limit = parseInt(this.value, 10) || 200;
      load();
    });
    $('f-q').addEventListener('input', debounce(function () {
      state.filters.q = $('f-q').value.trim().toLowerCase();
      render();
    }, 160));
    $('btn-refresh').addEventListener('click', function () { load(); });
  }

  function start() {
    bind();
    load();
  }

  // Re-render JS-generated bilingual strings after the site language toggle.
  var previous = window.PVDB_onLangChange;
  window.PVDB_onLangChange = function (lang) {
    if (typeof previous === 'function') { try { previous(lang); } catch (e) {} }
    render();
  };

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', start);
  } else {
    start();
  }
})();
