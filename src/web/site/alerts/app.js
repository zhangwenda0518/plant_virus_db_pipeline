/* Outbreak events + virus regulatory registry.
 * 2026-12-02: the registry was split out of the /alerts/ tabs into its own
 * /regulatory/ page. The same script serves both pages; `data-page` on <body>
 * selects the dataset and the DOM branch. */
(function () {
  'use strict';
  var PAGE = (document.body && document.body.getAttribute('data-page')) || 'events';

  // Old tab links must not pay for the 16 MB event payload before redirecting.
  if (PAGE === 'events' && /^#regulatory$/.test(location.hash || '')) {
    location.replace('/regulatory/' + (location.search || ''));
    return;
  }
  if (PAGE === 'events' && /^#reg-coverage$/.test(location.hash || '')) {
    location.replace('/regulatory/' + (location.search || '') + '#coverage');
    return;
  }

  // Fallback shim: plain substring if /lib/virus-search.js failed to load.
  var VS = window.VirusSearch || {
    matches: function (q, vals) {
      var hay = [].concat(vals).join(' ').toLowerCase();
      return hay.indexOf(String(q).toLowerCase()) !== -1;
    },
    load: function () { return Promise.resolve(false); },
    isLoaded: function () { return false; }
  };

  var PAGE_SIZE = 30;
  var TIER_LABEL = {
    official_report: 'official report', official_alert: 'official alert',
    signal: 'signal', regulatory: 'SPS notification', reference: 'reference'
  };
  var state = {
    rows: [], summary: {}, sources: [],
    q: '', tier: '', source: '', status: '', etype: '', country: '',
    officialOnly: false, virusOnly: true, pv: '', symbol: '', stype: '', member: '', from: '', to: '', page: 1, view: [],
    virusRe: null, plantSet: null,
    regRows: [], regJurs: [], regSummary: {}, regDocs: {},
    regQ: '', regJur: '', regStatus: '', regCountry: '', regPage: 1, regView: [],
    // Same-entity context (?disease=/?virus=/?symptom=, served by /lib/disease-lens.js).
    // contextKeys is a Set of canonical keys; an empty set means "no context filter".
    virus: '', disease: '', symptom: '',
    contextKeys: null, contextInfo: null, contextMode: '', contextError: '',
    qDirty: false, regQDirty: false
  };

  function $(id) { return document.getElementById(id); }
  function esc(s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  }
  function num(v) { return Number(v || 0).toLocaleString('en-US'); }
  function uniq(arr) { return Array.from(new Set(arr.filter(Boolean))); }

  /* ---- same-entity context (docs/lib/disease-lens.js) ------------------ */

  // Fields that may carry a virus / pest / taxon name on an event row.
  // `virus` and `virus_name*` do not exist on today's outbreak_context.json,
  // but are listed so a future schema does not silently drop out of the filter.
  var EVENT_CTX_FIELDS = ['virus', 'virus_name', 'virus_ictv_name', 'virus_name_raw',
    'eppo_code', 'pest_name', 'pest_name_raw', 'taxon', 'taxon_name'];
  // Regulatory registry rows carry the curated virus names + EPPO code.
  var REG_CTX_FIELDS = ['virus', 'virus_name', 'virus_ictv_name', 'virus_name_raw',
    'eppo_code', 'pest_name', 'pest_name_raw', 'taxon', 'taxon_name'];

  function lens() { return window.DiseaseLens || null; }

  // disease-lens.js is loaded with `defer`, so it is guaranteed to have run by
  // DOMContentLoaded — which is also when load() starts. This waiter only
  // covers the case where the script is missing or still arriving.
  function lensReady() {
    if (window.DiseaseLens) return Promise.resolve(window.DiseaseLens);
    return new Promise(function (resolve) {
      var done = false;
      function finish() {
        if (done) return;
        done = true;
        resolve(window.DiseaseLens || null);
      }
      if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', finish);
        window.addEventListener('load', finish);
      } else finish();
    });
  }

  function normKey(s) { return String(s == null ? '' : s).toLowerCase().replace(/[^a-z0-9]/g, ''); }

  // Canonical key through the shared name_map; falls back to a local norm like
  // disease-lens.js does when the index could not be loaded.
  function canon(name) {
    var L = lens();
    if (L && typeof L.canon === 'function') {
      try { return L.canon(name); } catch (e) { /* fall through to normKey */ }
    }
    return normKey(name);
  }

  function contextOn() { return !!(state.contextKeys && state.contextKeys.size); }

  function contextHasKey(key) {
    var keys = state.contextKeys;
    if (!keys || !key) return false;
    return typeof keys.has === 'function' ? keys.has(key) : false;
  }

  // true when any virus-ish field of the row canonicalizes into the context keys
  function matchesContext(row, fields) {
    if (!contextOn()) return false;
    for (var i = 0; i < fields.length; i++) {
      var v = row[fields[i]];
      if (v == null || v === '') continue;
      if (contextHasKey(canon(v))) return true;
    }
    return false;
  }

  // Fallback deep-link query (?disease=&virus=&symptom=) when DiseaseLens is absent.
  function contextQs() {
    var p = new URLSearchParams();
    if (state.disease) p.set('disease', state.disease);
    if (state.virus) p.set('virus', state.virus);
    if (state.symptom) p.set('symptom', state.symptom);
    var qs = p.toString();
    return qs ? '?' + qs : '';
  }

  // 2026-11-24: index.html 的 <head> 里已经把首屏 JSON 的请求发出来了
  // （window.__PVDB_PREFETCH），这里直接接住那个 promise，省掉「等 app.js 下载
  // + 解析完才发请求」的空档；没有预取（或预取失败）时退回现场 fetch。
  function bootFetch(u) {
    var q = window.__PVDB_PREFETCH;
    if (q && q[u]) { var p = q[u]; delete q[u]; return p; }
    return fetch(u, { cache: 'no-cache' });
  }

  // 2026-11-24: 链路上偶发 502/连接中断（实测本地透明代理会插一脚，nginx 日志里
  // 没有对应记录）。原来任一请求失败整页只剩一行错误；这里失败 600ms 后重试一次。
  function fetchJSON(u, retried) {
    return bootFetch(u).then(function (r) {
      if (!r.ok) throw new Error(u + ' → HTTP ' + r.status);
      return r.json();
    }).catch(function (err) {
      if (retried) throw err;
      return new Promise(function (res) { setTimeout(res, 600); })
        .then(function () { return fetchJSON(u, true); });
    });
  }

  function load() {
    if (PAGE === 'regulatory') return loadRegulatoryPage();
    var urls = ['/data/outbreak_context.json', '/data/outbreak_sources.json', '/data/outbreak_summary.json'];
    Promise.all(urls.map(function (u) {
      return fetchJSON(u);
    })).then(function (out) {
      state.rows = out[0] || [];
      state.sources = out[1] || [];
      state.summary = out[2] || {};
      init();
    }).catch(function (err) {
      showLoadError(err, 'outbreak events');
    });
  }

  function loadRegulatoryPage() {
    var urls = ['/data/virus_regulatory_status.json', '/data/virus_regulatory_jurisdictions.json',
      '/data/virus_regulatory_summary.json'];
    Promise.all(urls.map(function (u) {
      return fetchJSON(u);
    })).then(function (out) {
      state.regRows = out[0] || [];
      state.regJurs = out[1] || [];
      state.regSummary = out[2] || {};
      // Optional: local mirror manifest. A failure here must not blank the page.
      return fetchJSON('/data/virus_regulatory_docs.json').catch(function () {
        return { documents: [] };
      });
    }).then(function (docs) {
      state.regDocs = {};
      (docs.documents || []).forEach(function (d) {
        if (d && d.status === 'ok' && d.local_url) state.regDocs[d.source_url] = d;
      });
      init();
    }).catch(function (err) {
      showLoadError(err, 'virus regulatory registry');
    });
  }

  function showLoadError(err, label) {
    var box = $('err');
    if (box) {
      box.hidden = false;
      box.textContent = 'Failed to load ' + label + ': ' + err.message;
    }
    var list = $('list');
    if (list) list.innerHTML = '<div class="panel">Data unavailable.</div>';
    var body = $('regtbody');
    if (body) body.innerHTML = '<tr><td colspan="7" style="padding:24px;color:#8a99a8">Data unavailable.</td></tr>';
  }

  var PLANT_SET_P = null;
  function ensurePlantSet() {
    if (!PLANT_SET_P) {
      PLANT_SET_P = fetch('/data/plant_virus_names.json', { cache: 'no-cache' })
        .then(function (r) { return r.json(); })
        .then(function (d) { state.plantSet = new Set(d.names || []); })
        .catch(function () { PLANT_SET_P = null; });
    }
    return PLANT_SET_P;
  }

  function readUrl() {
    var p = new URLSearchParams(location.search);
    // Lens context params are preserved verbatim (not turned into a search query).
    state.virus = (p.get('virus') || '').trim();
    state.disease = (p.get('disease') || '').trim();
    state.symptom = (p.get('symptom') || '').trim();
    // ?disease= is rendered by the lens bar and is never pre-filled into the
    // search boxes; only ?virus=/?q= seed them (unchanged behaviour).
    state.q = (state.virus || p.get('q') || '').trim();
    state.tier = (p.get('tier') || '').trim();
    state.source = (p.get('source') || '').trim();
    state.status = (p.get('status') || '').trim();
    state.country = (p.get('country') || '').trim();
    state.pv = (p.get('pv') || '').trim();
    state.symbol = (p.get('symbol') || '').trim();
    state.stype = (p.get('stype') || '').trim();
    state.member = (p.get('member') || '').trim();
    if (state.member || state.symbol || state.stype) state.virusOnly = false;
    state.qDirty = false;
    $('q').value = state.q;
    $('tier').value = state.tier;
    $('status').value = state.status;
    $('source').value = state.source;
    $('country').value = state.country;
    if ($('pv')) $('pv').value = state.pv;
    if ($('symbol')) $('symbol').value = state.symbol;
    if ($('stype')) $('stype').value = state.stype;
    if ($('member')) {
      var hasMember = Array.prototype.some.call($('member').options, function (o) { return o.value === state.member; });
      if (state.member && !hasMember) {
        var opt = document.createElement('option');
        opt.value = state.member;
        opt.textContent = state.member + ' (0)';
        $('member').appendChild(opt);
      }
      $('member').value = state.member;
    }
    if ($('virus-only')) $('virus-only').checked = state.virusOnly;
  }

  // 2026-12-02: standalone /regulatory/ page. ?virus= keeps the same context
  // contract as /alerts/; q/jur/status/country are direct deep links.
  function readUrlReg() {
    var p = new URLSearchParams(location.search);
    state.virus = (p.get('virus') || '').trim();
    state.disease = (p.get('disease') || '').trim();
    state.symptom = (p.get('symptom') || '').trim();
    state.regQ = (state.virus || p.get('q') || '').trim();
    state.regQDirty = false;
    state.regJur = (p.get('jur') || '').trim();
    state.regStatus = (p.get('status') || '').trim();
    state.regCountry = (p.get('country') || '').trim();
    if ($('rq')) $('rq').value = state.regQ;
    if ($('rstatus')) $('rstatus').value = state.regStatus;
    if ($('rcountry')) {
      var has = Array.prototype.some.call($('rcountry').options, function (o) { return o.value === state.regCountry; });
      if (state.regCountry && !has) {
        var opt = document.createElement('option');
        opt.value = state.regCountry;
        opt.textContent = state.regCountry + ' (0)';
        $('rcountry').appendChild(opt);
      }
      $('rcountry').value = state.regCountry;
    }
  }

  function writeUrl() {
    var p = new URLSearchParams();
    if (state.q) p.set('q', state.q);
    if (state.tier) p.set('tier', state.tier);
    if (state.source) p.set('source', state.source);
    if (state.status) p.set('status', state.status);
    if (state.country) p.set('country', state.country);
    if (state.pv) p.set('pv', state.pv);
    if (state.symbol) p.set('symbol', state.symbol);
    if (state.stype) p.set('stype', state.stype);
    if (state.member) p.set('member', state.member);
    // Keep the same-entity deep link alive while the tables are filtered.
    if (state.disease) p.set('disease', state.disease);
    if (state.virus) p.set('virus', state.virus);
    if (state.symptom) p.set('symptom', state.symptom);
    try { history.replaceState(null, '', (p.toString() ? '?' + p.toString() : location.pathname) + (location.hash || '')); } catch (e) { /* noop */ }
  }

  // /regulatory/ filter state, kept separate from the events query string.
  function writeRegUrl() {
    var p = new URLSearchParams();
    if (state.regQ) p.set('q', state.regQ);
    if (state.regJur) p.set('jur', state.regJur);
    if (state.regStatus) p.set('status', state.regStatus);
    if (state.regCountry) p.set('country', state.regCountry);
    if (state.disease) p.set('disease', state.disease);
    if (state.virus) p.set('virus', state.virus);
    if (state.symptom) p.set('symptom', state.symptom);
    try { history.replaceState(null, '', (p.toString() ? '?' + p.toString() : location.pathname) + (location.hash || '')); } catch (e) { /* noop */ }
  }

  /* ---- context resolution + notice ------------------------------------- */

  // Rows render normally first (see init); once the layer index resolves the
  // same filter pass is repeated with the canonical key set. Any failure keeps
  // the page fully usable and only logs a warning.
  function resolveContext() {
    if (!state.disease && !state.virus && !state.symptom) return;
    lensReady().then(function (L) {
      if (!L) throw new Error('/lib/disease-lens.js did not load');
      if (typeof L.ready !== 'function' || typeof L.contextInfo !== 'function') {
        throw new Error('/lib/disease-lens.js API is incomplete');
      }
      return L.ready().then(function () {
        var info = L.contextInfo() || {};
        state.contextInfo = info;
        state.contextKeys = info.keys || null;
        if (state.disease && !contextOn()) {
          // Unknown disease id: no keys, so no predicate (and no empty page).
          console.warn('[alerts] disease "' + state.disease + '" is not in the disease layers index; context filter skipped');
          state.contextMode = '';
          state.contextError = '无法识别该病害上下文，已显示全部记录 · Disease context not found in the shared index; showing all records';
        } else if (state.disease) {
          state.contextMode = 'disease';   // hard filter on the disease's virus keys
          state.contextError = '';
        } else if (contextOn()) {
          state.contextMode = 'virus';     // canonical keys OR the ?virus= substring
          state.contextError = '';
        } else {
          state.contextMode = '';          // ?symptom= only: preserved in the URL, no filter here
          state.contextError = '';
        }
        applyCurrent();
        renderContextNotice();
      });
    }).catch(function (err) {
      state.contextKeys = null;
      state.contextInfo = null;
      state.contextMode = '';
      state.contextError = '上下文索引加载失败，已显示全部记录 · Context index failed; showing all records';
      console.warn('[alerts] disease context unavailable, showing unfiltered rows: '
        + (err && err.message ? err.message : err));
      applyCurrent();
      renderContextNotice();
    });
  }

  function renderContextNotice() {
    var el = $('ctxnotice');
    if (!el) return;
    var here = PAGE === 'regulatory' ? '/regulatory/' : '/alerts/';
    if (state.contextError) {
      el.className = 'ctxnotice error';
      el.innerHTML = '<span>' + esc(state.contextError) + '</span>'
        + '<span class="ctxlinks"><a class="clear" href="' + here + '">清除上下文 / Clear</a></span>';
      el.hidden = false;
      return;
    }
    if (!contextOn()) {
      el.hidden = true;
      el.innerHTML = '';
      el.className = 'ctxnotice';
      return;
    }
    var info = state.contextInfo || {};
    var L = lens();
    var photos, control;
    if (L && typeof L.url === 'function') {
      photos = L.url('photos');
      control = L.url('control');
    } else {
      photos = '/photos/' + contextQs();
      control = '/control/' + contextQs();
    }
    var detail = [];
    var label = info.diseaseName || state.disease || info.virusName || state.virus || '';
    if (label) detail.push(esc(label));
    if (state.symptom) detail.push('症状 ' + esc(info.symptomLabel || state.symptom));
    var countHtml = PAGE === 'regulatory'
      ? '<b>' + num(state.regView.length) + '</b> 条法规'
      : '<b>' + num(state.view.length) + '</b> 条事件';
    el.className = 'ctxnotice';
    el.innerHTML = '<span>已按 <b>病害/病毒</b> 上下文筛选 · ' + countHtml + '</span>'
      + (detail.length ? '<span class="ctxd">' + detail.join(' · ') + '</span>' : '')
      + '<span class="ctxlinks">'
      + '<a class="clear" href="' + here + '">清除上下文</a>'
      + '<a href="' + esc(photos) + '">症状照片</a>'
      + '<a href="' + esc(control) + '">防控措施</a>'
      + '</span>';
    el.hidden = false;
  }

  // Keep the shared lens bar in step when the page drops its context through
  // Reset (the bar reads ?disease=/?virus=/?symptom= once, at load).
  function syncLensBar() {
    var L = lens();
    if (!L || !L.ctx || typeof L.render !== 'function') return;
    try {
      L.ctx.disease = state.disease;
      L.ctx.virus = state.virus;
      L.ctx.symptom = state.symptom;
      var mount = document.querySelectorAll('[data-disease-lens]')[0];
      if (mount) L.render(mount);
    } catch (e) { /* the barrier is cosmetic; never block Reset */ }
  }

  function init() {
    if (PAGE === 'regulatory') return initRegInner();
    ensurePlantSet().then(initInner).catch(initInner);
  }

  function initInner() {
    prepareRows();
    buildVirusOptions();
    var s = state.summary;
    var countries = new Set(state.rows.map(function (r) { return r._country; }).filter(Boolean));
    var dates = state.rows.map(function (r) { return r.date; }).filter(Boolean).sort();
    var virusEvents = state.rows.filter(isVirusEvent).length;
    $('meta').textContent = 'Snapshot: ' + (s.generated_at || 'unknown')
      + ' · ' + num(s.total || state.rows.length) + ' events'
      + ' (' + num(virusEvents) + ' virus-linked)'
      + ' · ' + num(countries.size) + ' countries'
      + (dates.length ? ' · latest ' + dates[dates.length - 1] : '');
    buildKpis(countries, virusEvents);
    buildSelects();
    buildVirusOptions();
    buildTimeline();
    buildSources();
    bind();
    bindTabs();
    readUrl();
    apply();
    resolveContext();
  }

  function initRegInner() {
    var s = state.regSummary || {};
    var meta = $('meta');
    if (meta) {
      meta.textContent = 'Snapshot: ' + (s.generated_at || 'unknown')
        + ' · ' + num(s.total_entries || state.regRows.length) + ' entries'
        + ' · ' + num(s.total_viruses) + ' virus names'
        + ' · ' + num(s.jurisdictions_entries) + ' jurisdictions';
    }
    buildRegulatory();
    bindRegulatory();
    bindRegTabs();
    bindRegDetail();
    readUrlReg();
    buildJurTree();   // reflect ?jur= in the tree after URL state is read
    applyReg();
    resolveContext();
  }

  function buildKpis(countries, virusEvents) {
    var s = state.summary || {};
    var items = [
      ['Events', s.total || state.rows.length],
      ['Virus-linked', virusEvents],
      ['SPS notifications', state.rows.filter(isSps).length],
      ['Official', s.official],
      ['Signals', s.signal],
      ['Countries', countries.size],
      ['Live sources', s.sources_live],
      ['Link/manual', s.sources_link_only]
    ];
    $('kpis').innerHTML = items.map(function (it) {
      return '<div class="kpi"><b>' + num(it[1]) + '</b><span>' + esc(it[0]) + '</span></div>';
    }).join('');
  }

  function buildSelects() {
    var sources = state.sources.slice().sort(function (a, b) { return a.name.localeCompare(b.name); });
    $('source').innerHTML = '<option value="">All sources / 全部来源</option>' + sources.map(function (s) {
      return '<option value="' + esc(s.source_id) + '">' + esc(s.name) + ' (' + num(s.n_events) + ')</option>';
    }).join('');
    var spsRows = state.rows.filter(isSps);
    var stypes = uniq(spsRows.map(function (r) { return r._spsType; })).sort();
    if ($('stype')) $('stype').innerHTML = '<option value="">All types / 全部类型</option>' + stypes.map(function (t) {
      return '<option value="' + esc(t) + '">' + esc(t) + '</option>';
    }).join('');
    var members = {};
    spsRows.forEach(function (r) { if (r._member) members[r._member] = (members[r._member] || 0) + 1; });
    if ($('member')) $('member').innerHTML = '<option value="">All members / 全部成员</option>'
      + Object.keys(members).sort().map(function (m) {
        return '<option value="' + esc(m) + '">' + esc(m) + ' (' + num(members[m]) + ')</option>';
      }).join('');
    var types = uniq(state.rows.map(function (r) { return r.event_type; })).sort();
    $('etype').innerHTML = '<option value="">All event types / 全部类型</option>' + types.map(function (t) {
      return '<option value="' + esc(t) + '">' + esc(t) + '</option>';
    }).join('');
    var countries = uniq(state.rows.map(function (r) { return r._country; })).sort();
    $('country').innerHTML = '<option value="">All countries / 全部国家</option>' + countries.map(function (c) {
      return '<option value="' + esc(c) + '">' + esc(c) + ' · ' + esc(countryLabel(c)) + '</option>';
    }).join('');
    $('source').value = state.source;
    $('country').value = state.country;
  }

  function buildVirusOptions() {
    var dl = $('pvlist');
    if (!dl) return;
    var counts = {};
    state.rows.forEach(function (r) {
      var v = (r.virus_ictv_name || '').trim();
      if (v) counts[v] = (counts[v] || 0) + 1;
    });
    var names = Object.keys(counts).filter(function (n) {
      return !state.plantSet || state.plantSet.has(n);
    }).sort(function (a, b) {
      return counts[b] - counts[a] || a.localeCompare(b);
    });
    dl.innerHTML = names.map(function (n) {
      return '<option value="' + esc(n) + '">' + esc(n) + ' (' + counts[n] + ')</option>';
    }).join('');
    if (names.length) {
      var SPECIAL = '^$.*+?()[]{}|' + String.fromCharCode(92);
      var pat = names.map(function (n) {
        var out = '';
        for (var i = 0; i < n.length; i++) {
          var c = n.charAt(i);
          if (SPECIAL.indexOf(c) >= 0) out += String.fromCharCode(92);
          out += c;
        }
        return out;
      }).sort(function (a, b) { return b.length - a.length; }).join('|');
      try { state.virusRe = new RegExp('(?:' + pat + ')', 'i'); }
      catch (e) { state.virusRe = null; }
    }
  }

  function buildTimeline() {
    var counts = {};
    state.rows.forEach(function (r) {
      var m = (r.date || '').slice(0, 7);
      if (m) counts[m] = (counts[m] || 0) + 1;
    });
    // Newest first: the left edge is the latest month. Older months continue to
    // the right, so drag/paging always moves back in time.
    var months = Object.keys(counts).sort().reverse();
    var max = Math.max.apply(null, [1].concat(months.map(function (m) { return counts[m]; })));
    var el = $('timeline');
    if (!el) return;
    el.innerHTML = months.map(function (m) {
      // Cap at 84% so the tallest bar still has room for its tooltip inside
      // the scroll container (overflow-y is hidden by overflow-x:auto).
      var h = Math.max(2, Math.round(counts[m] / max * 84));
      return '<button type="button" class="b" style="height:' + h + '%" data-month="' + m + '"'
        + ' aria-label="' + m + ': ' + counts[m] + ' events / 条" title="' + m + ': ' + counts[m] + '">'
        + '<span>' + m + ': ' + counts[m] + '</span></button>';
    }).join('');
    el.scrollLeft = 0;
    syncTimelineNav();
    syncTimelineSelection();
    requestAnimationFrame(syncTimelineNav);
  }

  function syncTimelineNav() {
    var el = $('timeline');
    var newer = $('tl-newer');
    var older = $('tl-older');
    if (!el || !newer || !older) return;
    var max = el.scrollWidth - el.clientWidth;
    newer.disabled = el.scrollLeft <= 1;
    older.disabled = max <= 1 || el.scrollLeft >= max - 1;
  }

  function timelinePage(dir) {
    var el = $('timeline');
    if (!el) return;
    el.scrollBy({ left: dir * Math.max(240, Math.round(el.clientWidth * 0.88)), behavior: 'smooth' });
  }

  function syncTimelineSelection() {
    var el = $('timeline');
    if (!el) return;
    var sel = (state.from && state.to && state.from.slice(0, 7) === state.to.slice(0, 7))
      ? state.from.slice(0, 7) : '';
    Array.prototype.forEach.call(el.querySelectorAll('.b'), function (b) {
      b.classList.toggle('on', !!sel && b.getAttribute('data-month') === sel);
    });
  }

  function bindTimelineScroll() {
    var el = $('timeline');
    if (!el || el._pvdbDrag) return;
    el._pvdbDrag = true;
    var down = false, startX = 0, startLeft = 0, moved = 0, pid = null, captured = false;

    el.addEventListener('pointerdown', function (e) {
      if (e.button !== 0) return;
      down = true; moved = 0; startX = e.clientX; startLeft = el.scrollLeft; pid = e.pointerId;
      captured = false;
      el.classList.add('dragging');
      // Capture only once this becomes a drag. Capturing on pointerdown would
      // retarget the follow-up click to the container and break bar selection.
    });
    el.addEventListener('pointermove', function (e) {
      if (!down) return;
      var dx = e.clientX - startX;
      if (Math.abs(dx) > 4) moved = Math.abs(dx);
      if (moved > 4) {
        if (!captured && pid !== null) {
          try { el.setPointerCapture(pid); captured = true; } catch (err) {}
        }
        el.scrollLeft = startLeft - dx;
        e.preventDefault();
      }
    });
    function endDrag() {
      if (!down) return;
      down = false;
      el.classList.remove('dragging');
      try { if (captured && pid !== null) el.releasePointerCapture(pid); } catch (err) {}
      if (moved > 6) el._suppressClickUntil = Date.now() + 300;
      pid = null; captured = false;
    }
    el.addEventListener('pointerup', endDrag);
    el.addEventListener('pointercancel', endDrag);
    el.addEventListener('lostpointercapture', endDrag);
    el.addEventListener('scroll', syncTimelineNav, { passive: true });
    window.addEventListener('resize', syncTimelineNav);
    if ($('tl-newer')) $('tl-newer').addEventListener('click', function () { timelinePage(-1); });
    if ($('tl-older')) $('tl-older').addEventListener('click', function () { timelinePage(1); });
  }

  function buildSources() {
    $('srctbody').innerHTML = state.sources.map(function (s) {
      var access = s.access || '';
      return '<tr><td><a href="' + esc(s.homepage || '#') + '" target="_blank" rel="noopener">' + esc(s.name) + '</a></td>'
        + '<td><span class="pill t-' + esc(s.tier) + '">' + esc(TIER_LABEL[s.tier] || s.tier) + '</span></td>'
        + '<td><span class="access ' + esc(access) + '">' + esc(access) + '</span></td>'
        + '<td>' + num(s.n_events) + '</td>'
        + '<td>' + esc((s.last_run_at || '').slice(0, 10) || '—') + '</td>'
        + '<td>' + esc(s.last_status || '—') + '</td>'
        + '<td style="color:#6b7785">' + esc(s.update_note || s.license_note || '') + '</td></tr>';
    }).join('');
  }

  function isVirusEvent(r) {
    if (r.virus_ictv_name) {
      return !state.plantSet || state.plantSet.has(r.virus_ictv_name);
    }
    var text = (r.title || '') + ' ' + (r.pest_name_raw || '') + ' ' + (r.summary || '');
    return state.virusRe ? state.virusRe.test(text) : /virus|viroid/i.test(text);
  }

  function bind() {
    $('q').addEventListener('input', function (e) { state.q = e.target.value.trim(); state.qDirty = true; state.page = 1; apply(); writeUrl(); });
    ['tier', 'source', 'status', 'etype', 'country'].forEach(function (id) {
      $(id).addEventListener('change', function (e) { state[id] = e.target.value; state.page = 1; apply(); writeUrl(); });
    });
    if ($('symbol')) $('symbol').addEventListener('input', function (e) {
      state.symbol = e.target.value.trim();
      if (state.symbol) { state.virusOnly = false; if ($('virus-only')) $('virus-only').checked = false; }
      state.page = 1; apply(); writeUrl();
    });
    ['stype', 'member'].forEach(function (id) {
      var el = $(id);
      if (!el) return;
      el.addEventListener('change', function (e) {
        state[id] = e.target.value;
        if (state[id]) { state.virusOnly = false; if ($('virus-only')) $('virus-only').checked = false; }
        state.page = 1; apply(); writeUrl();
      });
    });
    $('official-only').addEventListener('change', function (e) { state.officialOnly = e.target.checked; state.page = 1; apply(); });
    $('virus-only').addEventListener('change', function (e) { state.virusOnly = e.target.checked; state.page = 1; apply(); });
    if ($('pv')) $('pv').addEventListener('input', function (e) {
      state.pv = e.target.value.trim(); state.page = 1; apply(); writeUrl();
    });
    $('from').addEventListener('change', function (e) { state.from = e.target.value; state.page = 1; apply(); });
    $('to').addEventListener('change', function (e) { state.to = e.target.value; state.page = 1; apply(); });
    $('reset').addEventListener('click', function () {
      state.q = state.tier = state.source = state.status = state.etype = state.country = state.pv = '';
      state.symbol = state.stype = state.member = '';
      state.officialOnly = false; state.virusOnly = true; state.from = state.to = ''; state.page = 1;
      state.qDirty = false;
      // Drop the same-entity predicate together with its URL params, so the
      // history entry written below no longer carries disease/symptom.
      state.disease = state.symptom = state.virus = '';
      state.contextKeys = null; state.contextInfo = null; state.contextMode = ''; state.contextError = '';
      ['q', 'tier', 'source', 'status', 'etype', 'country', 'pv', 'symbol', 'stype', 'member'].forEach(function (id) { if ($(id)) $(id).value = ''; });
      $('official-only').checked = false; $('virus-only').checked = true; $('from').value = ''; $('to').value = '';
      syncLensBar();
      apply(); writeUrl();
    });
    $('list').addEventListener('click', function (e) {
      var btn = e.target.closest ? e.target.closest('.summary-toggle') : null;
      if (!btn) return;
      var p = btn.parentNode.querySelector('.summary');
      if (!p) return;
      var collapsed = p.classList.toggle('clamp');
      btn.textContent = collapsed ? '展开 / More' : '收起 / Less';
    });
    $('csv').addEventListener('click', exportCsv);
    $('prev').addEventListener('click', function () { if (state.page > 1) { state.page--; render(); } });
    $('next').addEventListener('click', function () {
      if (state.page * PAGE_SIZE < state.view.length) { state.page++; render(); }
    });
    bindTimelineScroll();
    $('timeline').addEventListener('click', function (e) {
      var el = $('timeline');
      if (el && Date.now() < (el._suppressClickUntil || 0)) return; // a drag, not a click
      var b = e.target.closest('[data-month]'); if (!b) return;
      var m = b.getAttribute('data-month');
      state.from = m + '-01';
      var d = new Date(m + '-01T00:00:00Z'); d.setUTCMonth(d.getUTCMonth() + 1); d.setUTCDate(0);
      state.to = d.toISOString().slice(0, 10);
      $('from').value = state.from; $('to').value = state.to; state.page = 1; apply();
    });
  }

  // One entry point for the same-entity context pass on either page.
  function applyCurrent() {
    if (PAGE === 'regulatory') applyReg();
    else apply();
  }

  function apply() {
    var q = (state.q || '').trim();
    var ctx = contextOn();
    // Inside a context, the URL-seeded query (?virus=) *is* the context, so it
    // is not re-applied as a substring AND; typing in the box applies it again.
    var applyQ = !!q && (!ctx || state.qDirty);
    state.view = state.rows.filter(function (r) {
      if (state.tier && r.tier !== state.tier) return false;
      if (state.source && r.source_id !== state.source) return false;
      if (state.status && r.status !== state.status) return false;
      if (state.etype && r.event_type !== state.etype) return false;
      if (state.country && (r._country || '') !== state.country) return false;
      if (state.symbol && (!isSps(r) || (r._symbol || '').toLowerCase().indexOf(state.symbol.toLowerCase()) < 0)) return false;
      if (state.stype && (!isSps(r) || r._spsType !== state.stype)) return false;
      if (state.member && (!isSps(r) || (r._member || '') !== state.member)) return false;
      if (state.virusOnly && !isVirusEvent(r)) return false;
      if (state.pv) {
        var hitPv = (r.virus_ictv_name && VS.matches(state.pv, [r.virus_ictv_name]))
          || VS.matches(state.pv, [r.title, r.summary, r.pest_name_raw]);
        if (!hitPv) return false;
      }
      if (state.officialOnly && !r.official) return false;
      if (state.from && (r.date || '') < state.from) return false;
      if (state.to && (r.date || '') > state.to) return false;
      var qMatch = !q || VS.matches(q, [r.title, r.summary, r.pest_name_raw, r.virus_ictv_name,
        r.country_raw, r.country_iso3, r._country, r.source_name, r._symbol, r._spsType]);
      if (ctx) {
        var hit = matchesContext(r, EVENT_CTX_FIELDS);
        if (state.contextMode === 'disease') {
          if (!hit) return false;               // disease context: hard canonical filter
        } else if (!hit && !(q && qMatch)) {
          return false;                          // virus context: canonical keys OR substring
        }
      }
      if (applyQ && !qMatch) return false;
      return true;
    });
    var maxPage = Math.max(1, Math.ceil(state.view.length / PAGE_SIZE));
    if (state.page > maxPage) state.page = maxPage;
    render();
    renderContextNotice();
    syncTimelineSelection();
  }

  function render() {
    var lc = $('listcount'), lt = $('listtotal');
    if (lc) lc.textContent = num(state.view.length);
    if (lt) lt.textContent = num(state.rows.length);
    var clusters = {};
    state.view.forEach(function (r) {
      if (!r.cluster_key) return;
      (clusters[r.cluster_key] = clusters[r.cluster_key] || []).push(r.source_name);
    });
    var start = (state.page - 1) * PAGE_SIZE;
    var slice = state.view.slice(start, start + PAGE_SIZE);
    $('list').innerHTML = slice.length ? slice.map(function (r) {
      var also = uniq((clusters[r.cluster_key] || []).filter(function (x) { return x !== r.source_name; }));
      var sps = isSps(r);
      var sp = sps ? spsParse(r) : null;
      var title = sp ? (sp.title || r.title) : r.title;
      var virus = r.virus_ictv_name
        ? ' · <a href="/viruspage/?q=' + encodeURIComponent(r.virus_ictv_name) + '">' + esc(r.virus_ictv_name) + '</a>'
        : '';
      var headPills;
      if (sps) {
        headPills = '<span class="pill t-' + esc(r.tier) + '">' + esc(TIER_LABEL[r.tier] || r.tier) + '</span>'
          + (sp.symbol
            ? '<span class="sym">' + (r.source_url
              ? '<a href="' + esc(r.source_url) + '" target="_blank" rel="noopener">' + esc(sp.symbol) + '</a>'
              : esc(sp.symbol)) + '</span>'
            : '')
          + (sp.type ? '<span class="pill et">' + esc(sp.type) + '</span>' : '')
          + (r.country_raw ? '<span class="pill et">' + esc(r.country_raw) + '</span>' : '');
      } else {
        headPills = '<span class="pill t-' + esc(r.tier) + '">' + esc(TIER_LABEL[r.tier] || r.tier) + '</span>'
          + '<span class="pill s-' + esc(r.status) + '">' + esc(r.status) + '</span>'
          + '<span class="pill et">' + esc(r.event_type) + '</span>'
          + (r._country ? '<span class="pill et">' + esc(r._country) + '</span>' : '');
      }
      return '<article class="card">'
        + '<div class="card-head">'
        + '<span class="date">' + esc(r.date || 'date unknown') + '</span>'
        + headPills
        + '<h3><a href="' + esc(r.source_url || r.homepage || '#') + '" target="_blank" rel="noopener">' + esc(title) + '</a></h3>'
        + '</div>'
        + '<div class="meta"><span>source: <b>' + esc(r.source_name) + '</b></span>'
        + (!sps && r.pest_name_raw ? '<span>pest: <b>' + esc(r.pest_name_raw) + '</b></span>' : '')
        + (!sps && r.host_name_raw ? '<span>host: <b>' + esc(r.host_name_raw) + '</b></span>' : '')
        + (virus ? '<span>virus:' + virus + '</span>' : '')
        + '<span>revision: ' + num(r.revision) + '</span></div>'
        + (r.summary && r.summary !== r.title && r.summary !== title
          ? '<p class="summary clamp">' + esc(r.summary) + '</p>'
            + '<button type="button" class="summary-toggle" hidden>展开 / More</button>'
          : '')
        + (also.length ? '<div class="cluster">Also reported by: ' + esc(also.join(' · ')) + '</div>' : '')
        + '</article>';
    }).join('') : '<div class="panel" style="color:#8a99a8">No events match these filters.</div>';

    clampSummaries();

    var end = Math.min(start + PAGE_SIZE, state.view.length);
    $('pginfo').textContent = state.view.length
      ? ('Showing ' + (start + 1).toLocaleString() + '–' + end.toLocaleString() + ' of ' + state.view.length.toLocaleString())
      : 'No rows';
    $('prev').disabled = state.page <= 1;
    $('next').disabled = end >= state.view.length;
  }

  // Collapse summaries longer than 3 lines; measurement happens after layout.
  function clampSummaries() {
    Array.prototype.forEach.call($('list').querySelectorAll('.summary'), function (p) {
      var btn = p.parentNode.querySelector('.summary-toggle');
      if (btn && p.scrollHeight > p.clientHeight + 1) btn.hidden = false;
    });
  }

  function exportCsv() {
    var cols = ['event_id', 'date', 'tier', 'source_id', 'source_name', 'symbol', 'notification_type',
      'notifying_member', 'title', 'pest_name_raw', 'virus_ictv_name', 'host_name_raw', 'country_iso3',
      'event_type', 'status', 'official', 'source_url', 'summary', 'revision'];
    var lines = [cols.join(',')];
    state.view.forEach(function (r) {
      var sp = isSps(r) ? spsParse(r) : null;
      lines.push(cols.map(function (c) {
        var v;
        if (c === 'symbol') v = sp ? sp.symbol : '';
        else if (c === 'notification_type') v = sp ? sp.type : '';
        else if (c === 'notifying_member') v = sp ? (r.country_raw || '') : '';
        else v = r[c] == null ? '' : String(r[c]);
        return /[",\n]/.test(v) ? '"' + v.replace(/"/g, '""') + '"' : v;
      }).join(','));
    });
    var blob = new Blob([lines.join('\n')], { type: 'text/csv;charset=utf-8' });
    var a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    a.download = 'outbreak_context_' + new Date().toISOString().slice(0, 10) + '.csv';
    a.click();
    setTimeout(function () { URL.revokeObjectURL(a.href); }, 1000);
  }

  /* ---------- WTO ePing SPS rows (virus-linked only, merged into Events) ---------- */
  function isSps(r) { return !!r && r.category === 'eping_sps'; }

  function isSpsVirus(r) {
    if (!isSps(r)) return false;
    var v = (r.virus_ictv_name || '').trim();
    if (!v) return false;
    return !state.plantSet || state.plantSet.has(v);
  }

  // WTO ePing notifies by member name; the country facet uses ISO3 codes.
  // Keep the 30 plant-virus-linked members explicit so SPS rows join the same
  // country filter as every other event.
  var SPS_MEMBER_ISO3 = {
    'Argentina': 'ARG', 'Armenia': 'ARM', 'Australia': 'AUS', 'Brazil': 'BRA',
    'Canada': 'CAN', 'Chile': 'CHL', 'China': 'CHN', 'Chinese Taipei': 'TWN',
    'Colombia': 'COL', 'Costa Rica': 'CRI', 'European Union': 'EU',
    'Japan': 'JPN', 'Jordan': 'JOR', 'Kazakhstan': 'KAZ', 'Kenya': 'KEN',
    'Korea, Republic of': 'KOR', 'Kyrgyz Republic': 'KGZ', 'New Zealand': 'NZL',
    'Nicaragua': 'NIC', 'Norway': 'NOR', 'Peru': 'PER',
    'Russian Federation': 'RUS', 'Seychelles': 'SYC', 'Slovenia': 'SVN',
    'South Africa': 'ZAF', 'Switzerland': 'CHE', 'Thailand': 'THA',
    'Türkiye': 'TUR', 'United Kingdom': 'GBR', 'United States of America': 'USA'
  };
  var COUNTRY_EXTRA = { EU: 'European Union', NIC: 'Nicaragua', JOR: 'Jordan', KGZ: 'Kyrgyz Republic', SYC: 'Seychelles' };

  // 2026-11-26: 洲归属（ISO3），取自 /data/qpd_countries.json 的 region 字段；
  // 州 → 国家/地区 → 主管机构 三级树与「国家/地区」下拉的 optgroup 共用这一份。
  var REGION_OF = {
    ARG: 'South America', AUS: 'Oceania', AUT: 'Europe', BEL: 'Europe', BGD: 'Asia',
    BGR: 'Europe', BRA: 'South America', CAN: 'North America', CHL: 'South America',
    CHN: 'Asia', COL: 'South America', CYP: 'Europe', CZE: 'Europe', DEU: 'Europe',
    DNK: 'Europe', ECU: 'South America', EGY: 'Africa', ESP: 'Europe', EST: 'Europe',
    EU: 'Europe', FIN: 'Europe', FRA: 'Europe', GBR: 'Europe', GRC: 'Europe',
    HRV: 'Europe', HUN: 'Europe', IDN: 'Asia', IND: 'Asia', IRL: 'Europe',
    ISR: 'Asia', ITA: 'Europe', JPN: 'Asia', KEN: 'Africa', KOR: 'Asia',
    LTU: 'Europe', LUX: 'Europe', LVA: 'Europe', MAR: 'Africa', MEX: 'North America',
    MLT: 'Europe', MYS: 'Asia', NLD: 'Europe', NZL: 'Oceania', PAK: 'Asia',
    PER: 'South America', PHL: 'Asia', POL: 'Europe', PRT: 'Europe', ROU: 'Europe',
    RUS: 'Europe', SAU: 'Asia', SVK: 'Europe', SVN: 'Europe', SWE: 'Europe',
    THA: 'Asia', TUR: 'Europe', UKR: 'Europe', USA: 'North America', VNM: 'Asia',
    ZAF: 'Africa'
  };
  var REGION_ORDER = ['Africa', 'Asia', 'Europe', 'North America', 'Oceania', 'South America', 'Other'];
  var REGION_ZH = {
    Africa: '非洲', Asia: '亚洲', Europe: '欧洲', 'North America': '北美洲',
    Oceania: '大洋洲', 'South America': '南美洲', Other: '其他'
  };
  var COVERAGE_LABEL = {
    entry_level_qpests: 'Entry-level quarantine pest list',
    entry_level_official: 'Entry-level official list',
    entry_level_legacy: 'Entry-level list (legacy import)',
    complete_regulated_list: 'Complete regulated pest list',
    complete_quarantine_list: 'Complete quarantine list',
    complete_annex_ii_iv: 'EU Annex II–IV',
    complete_2007_plus_amendments: '2007 list + amendments',
    partial_prohibited_list: 'Partial prohibited list',
    seed: 'Seed import requirements'
  };

  function regionOf(iso) { return REGION_OF[iso] || 'Other'; }

  function regionTitle(region) {
    return REGION_ZH[region] ? REGION_ZH[region] + ' ' + region : region;
  }

  function spsMemberIso3(name) {
    return SPS_MEMBER_ISO3[String(name || '').trim()] || '';
  }

  function countryLabel(iso) {
    return COUNTRY_EXTRA[iso] || ISO3_NAME[iso] || iso;
  }

  function spsParse(r) {
    var parts = String(r.title || '').split(' · ');
    return {
      symbol: (parts[0] || '').trim(),
      type: (parts[1] || '').trim(),
      title: parts.slice(2).join(' · ').trim() || (r.title || '')
    };
  }

  // Keep only SPS notifications tied to a named plant virus; the other 5,854
  // commodity/trade measures are out of scope for this virus database. Facets
  // are attached once here so filtering stays cheap.
  function prepareRows() {
    var kept = [];
    state.rows.forEach(function (r) {
      if (isSps(r) && !isSpsVirus(r)) return;
      if (isSps(r)) {
        var p = spsParse(r);
        r._symbol = p.symbol;
        r._spsType = p.type;
        r._spsTitle = p.title;
        r._member = r.country_raw || '';
        // SPS country = notifying member, not the origin country in the text.
        r._country = spsMemberIso3(r.country_raw) || r.country_iso3 || '';
      } else {
        r._country = r.country_iso3 || '';
      }
      kept.push(r);
    });
    var dropped = state.rows.length - kept.length;
    state.rows = kept;
    if (!dropped) return;
    var byTier = {}, bySource = {};
    state.rows.forEach(function (r) {
      byTier[r.tier] = (byTier[r.tier] || 0) + 1;
      bySource[r.source_id] = (bySource[r.source_id] || 0) + 1;
    });
    state.summary = Object.assign({}, state.summary, {
      total: state.rows.length,
      official: state.rows.filter(function (r) { return !!r.official; }).length,
      signal: byTier.signal || 0,
      regulatory: byTier.regulatory || 0,
      by_tier: byTier,
      by_source: bySource
    });
    state.sources = state.sources.map(function (s) {
      if (s.source_id !== 'eping') return s;
      var copy = Object.assign({}, s);
      copy.n_events = bySource.eping || 0;
      copy.update_note = (s.update_note || '') + ' Page keeps only plant-virus-linked SPS notifications.';
      return copy;
    });
  }

  // 2026-11-26: 辖区树 —— 洲(可折叠) → 国家/地区(点击筛选) → 主管机构+清单类型(说明行)。
  function buildJurTree() {
    var host = $('rjurtree');
    if (!host) return;
    var jurs = state.regJurs.filter(function (j) { return (j.n_entries || 0) > 0; });
    var groups = {};
    jurs.forEach(function (j) {
      var rg = regionOf(j.jurisdiction_id);
      (groups[rg] = groups[rg] || []).push(j);
    });
    var total = jurs.reduce(function (acc, j) { return acc + (j.n_entries || 0); }, 0);
    var html = '<button type="button" class="jroot' + (state.regJur ? '' : ' on') + '" data-jur="">'
      + '<span class="jn"><span>All jurisdictions / 全部辖区</span>'
      + '<span class="jc">' + num(total) + '</span></span></button>';
    REGION_ORDER.forEach(function (rg) {
      var list = groups[rg];
      if (!list) return;
      list.sort(function (a, b) { return countryLabel(a.jurisdiction_id).localeCompare(countryLabel(b.jurisdiction_id)); });
      var n = list.reduce(function (acc, j) { return acc + (j.n_entries || 0); }, 0);
      var hasActive = list.some(function (j) { return j.jurisdiction_id === state.regJur; });
      html += '<details class="jgrp"' + (hasActive ? ' open' : '') + '>'
        + '<summary>' + esc(regionTitle(rg)) + '<span class="jgc">' + list.length + ' · ' + num(n) + '</span></summary>'
        + '<div class="jbody">' + list.map(function (j) {
          var id = j.jurisdiction_id;
          var name = countryLabel(id) || j.jurisdiction_name || id;
          var meta = [j.authority || '', id === 'EU' ? 'EU-27' : ''].filter(Boolean).join(' · ');
          var tip = (j.jurisdiction_name || name) + (j.coverage ? ' · ' + (COVERAGE_LABEL[j.coverage] || j.coverage) : '');
          return '<button type="button" class="jnode' + (state.regJur === id ? ' on' : '') + '"'
            + ' data-jur="' + esc(id) + '" title="' + esc(tip) + '">'
            + '<span class="jn"><span>' + esc(name) + '</span><span class="jc">' + num(j.n_entries) + '</span></span>'
            + (meta ? '<span class="ja">' + esc(meta) + '</span>' : '')
            + '</button>';
        }).join('') + '</div></details>';
    });
    host.innerHTML = html;
  }

  function buildRegulatory() {
    var s = state.regSummary || {};
    var countries = new Set();
    state.regRows.forEach(function (r) {
      (r.applies_to || []).forEach(function (c) { if (c) countries.add(c); });
    });
    $('regkpis').innerHTML = [
      ['Entries', s.total_entries || state.regRows.length],
      ['Viruses', s.total_viruses],
      ['Countries covered', countries.size],
      ['Jurisdictions with entries', s.jurisdictions_entries],
      ['Official sources registered', s.jurisdictions_registered],
      ['Matched to ICTV', s.matched],
      ['Unmatched raw names', s.unmatched]
    ].map(function (it) {
      return '<div class="kpi"><b>' + num(it[1]) + '</b><span>' + esc(it[0]) + '</span></div>';
    }).join('');

    // 2026-11-26: 辖区改由左侧三级树承载（buildJurTree）。
    buildJurTree();

    // 2026-11-26: 国家/地区按洲 optgroup 分组，显示全称；value 仍是 ISO3。
    var countryList = uniq(Array.from(countries)).filter(function (c) { return c !== 'EU'; })
      .sort(function (a, b) { return countryLabel(a).localeCompare(countryLabel(b)); });
    var cgroups = {};
    countryList.forEach(function (c) {
      var rg = regionOf(c);
      (cgroups[rg] = cgroups[rg] || []).push(c);
    });
    var copts = '<option value="">All countries / 全部国家</option>';
    REGION_ORDER.forEach(function (rg) {
      var list = cgroups[rg];
      if (!list) return;
      copts += '<optgroup label="' + esc(regionTitle(rg)) + '">';
      if (rg === 'Europe') copts += '<option value="EU">European Union (EU-27)</option>';
      copts += list.map(function (c) {
        return '<option value="' + esc(c) + '">' + esc(countryLabel(c)) + '</option>';
      }).join('') + '</optgroup>';
    });
    $('rcountry').innerHTML = copts;

    $('regsrcbody').innerHTML = state.regJurs.map(function (j) {
      var url = (j.official_url || '').trim();
      var srcCell = url
        ? '<a href="' + esc(url) + '" target="_blank" rel="noopener">' + esc(j.authority || url) + '</a>'
        : esc(j.authority || '—');
      return '<tr><td><b>' + esc(j.jurisdiction_name) + '</b> <span class="reg-src">' + esc(j.jurisdiction_id) + '</span></td>'
        + '<td><span class="access ' + (j.coverage === 'source-linked' ? 'link-only' : '') + '">' + esc(j.coverage) + '</span></td>'
        + '<td>' + num(j.n_entries) + '</td><td>' + num(j.n_viruses) + '</td>'
        + '<td>' + srcCell + '</td>'
        + '<td style="color:#6b7785">' + esc(j.notes || '') + '</td></tr>';
    }).join('');

    var covTotal = $('regcovtotal');
    var covEntries = $('regcoventries');
    if (covTotal) covTotal.textContent = state.regJurs.length;
    if (covEntries) {
      covEntries.textContent = state.regJurs.filter(function (j) { return (j.n_entries || 0) > 0; }).length;
    }
  }

  function bindTabs() {
    document.querySelectorAll('.tabs .tab').forEach(function (btn) {
      btn.addEventListener('click', function () { showTab(btn.getAttribute('data-tab'), true); });
    });
    window.addEventListener('hashchange', function () { showTabFromHash(); });
    showTabFromHash();
  }

  function showTabFromHash() {
    var h = (location.hash || '').replace('#', '');
    showTab(h === 'sources' ? 'sources' : 'events', false);
  }

  function showTab(name, setHash) {
    // 2026-11-24: 左侧筛选栏按 tab 切换（CSS: .mrail-group[data-mrailtab]）
    document.body.dataset.tab = name;
    document.querySelectorAll('.tabs .tab').forEach(function (b) {
      b.classList.toggle('on', b.getAttribute('data-tab') === name);
    });
    ['events', 'sources'].forEach(function (n) {
      var el = $('tab-' + n);
      if (el) el.hidden = n !== name;
    });
    if (name === 'events') clampSummaries();
    if (setHash) {
      try { history.replaceState(null, '', location.pathname + location.search + (name === 'events' ? '' : '#' + name)); } catch (e) { /* noop */ }
    }
  }

  // /regulatory/ has two views (entries vs coverage). Keep body[data-tab] as
  // "regulatory" so the left rail keeps working; data-view drives the panes.
  function bindRegTabs() {
    var tabs = document.querySelectorAll('.tabs .tab[data-view]');
    if (!tabs.length) return;
    Array.prototype.forEach.call(tabs, function (btn) {
      btn.addEventListener('click', function () { showRegView(btn.getAttribute('data-view'), true); });
    });
    window.addEventListener('hashchange', showRegViewFromHash);
    showRegViewFromHash();
  }

  function showRegViewFromHash() {
    var h = (location.hash || '').replace('#', '');
    showRegView(h === 'coverage' ? 'coverage' : 'entries', false);
  }

  function showRegView(name, setHash) {
    document.body.dataset.view = name;
    document.querySelectorAll('.tabs .tab[data-view]').forEach(function (b) {
      b.classList.toggle('on', b.getAttribute('data-view') === name);
    });
    ['entries', 'coverage'].forEach(function (n) {
      var el = $('view-' + n);
      if (el) el.hidden = n !== name;
    });
    if (setHash) {
      try {
        history.replaceState(null, '', location.pathname + location.search + (name === 'entries' ? '' : '#' + name));
      } catch (e) { /* noop */ }
    }
  }

  function bindRegulatory() {
    $('rq').addEventListener('input', function (e) { state.regQ = e.target.value.trim(); state.regQDirty = true; state.regPage = 1; applyReg(); writeRegUrl(); });
    if ($('rjurtree')) $('rjurtree').addEventListener('click', function (e) {
      var btn = e.target.closest ? e.target.closest('.jroot,.jnode') : null;
      if (!btn) return;
      state.regJur = btn.getAttribute('data-jur') || '';
      state.regPage = 1;
      Array.prototype.forEach.call($('rjurtree').querySelectorAll('.jroot,.jnode'), function (b) {
        b.classList.toggle('on', b === btn);
      });
      applyReg(); writeRegUrl();
    });
    $('rstatus').addEventListener('change', function (e) { state.regStatus = e.target.value; state.regPage = 1; applyReg(); writeRegUrl(); });
    $('rcountry').addEventListener('change', function (e) { state.regCountry = e.target.value; state.regPage = 1; applyReg(); writeRegUrl(); });
    $('rreset').addEventListener('click', function () {
      state.regQ = state.regJur = state.regStatus = state.regCountry = ''; state.regPage = 1;
      state.regQDirty = false;
      ['rq', 'rstatus', 'rcountry'].forEach(function (id) { $(id).value = ''; });
      buildJurTree();
      applyReg(); writeRegUrl();
    });
    $('rcsv').addEventListener('click', exportRegCsv);
    $('rprev').addEventListener('click', function () { if (state.regPage > 1) { state.regPage--; renderReg(); } });
    $('rnext').addEventListener('click', function () {
      if (state.regPage * PAGE_SIZE < state.regView.length) { state.regPage++; renderReg(); }
    });
  }

  function applyReg() {
    var q = (state.regQ || '').trim();
    var ctx = contextOn();
    var applyQ = !!q && (!ctx || state.regQDirty);
    state.regView = state.regRows.filter(function (r) {
      if (state.regJur && r.jurisdiction_id !== state.regJur) return false;
      if (state.regStatus && r.status_group !== state.regStatus) return false;
      if (state.regCountry) {
        if (state.regCountry === 'EU') {
          if (r.jurisdiction_id !== 'EU') return false;
        } else if ((r.applies_to || []).indexOf(state.regCountry) === -1) return false;
      }
      var qMatch = !q || VS.matches(q, [r.virus_name_raw, r.virus_ictv_name, r.jurisdiction_name,
        r.status_raw, r.section, r.eppo_code, r.family, (r.host_examples || []).join(' ')]);
      if (ctx) {
        var hit = matchesContext(r, REG_CTX_FIELDS);
        if (state.contextMode === 'disease') {
          if (!hit) return false;               // disease context: hard canonical filter
        } else if (!hit && !(q && qMatch)) {
          return false;                          // virus context: canonical keys OR substring
        }
      }
      if (applyQ && !qMatch) return false;
      return true;
    });
    var maxPage = Math.max(1, Math.ceil(state.regView.length / PAGE_SIZE));
    if (state.regPage > maxPage) state.regPage = maxPage;
    renderReg();
    renderContextNotice();
  }

  // Status column: show what the raw label legally means, not the bare code.
  // Short text may be ellipsised by CSS; the full sentence is the hover title.
  var STATUS_GROUP_LABEL = {
    quarantine: '检疫性 (quarantine)',
    rnqp: '非检疫性管制 (RNQP)',
    official_control: '官方控制 (official control)',
    eradicated: '已根除 (eradicated)',
    regulated: '管制 (regulated)',
    non_quarantine_regulated: '非检疫性管制 (non-quarantine regulated)',
    other: '其他/未注明 (other)'
  };
  var STATUS_MEANING = {
    'quarantine pests': ['检疫性有害生物', '检疫性有害生物；来源名单未再细分“未发生 / 已发生”'],
    'quarantine pest': ['检疫性有害生物', '检疫性有害生物；来源名单未再细分“未发生 / 已发生”'],
    'absent': ['检疫性·未发生', '该辖区将其列为“未发生的检疫性有害生物”，目的是防止传入（A1 型）'],
    'abesent': ['检疫性·未发生', '该辖区将其列为“未发生的检疫性有害生物”，目的是防止传入（A1 型；QPests 原文拼写 Abesent）'],
    'a1 list': ['A1 名单·未发生', 'A1 检疫名单：本辖区未发生，作为检疫性有害生物防止传入'],
    'a2 list': ['A2 名单·已发生', 'A2 检疫名单：本辖区已发生，作为检疫性有害生物实施官方控制'],
    'present': ['已发生·官方控制', '本辖区已发生，处于官方控制下的检疫性有害生物（A2 型）'],
    'quarantine pest absent (plagas cuarentenarias ausentes)': ['检疫性·未发生', '哥伦比亚 ICA“plagas cuarentenarias ausentes”：未发生的检疫性有害生物，防止传入'],
    'quarantine pest present under official control (plagas cuarentenarias presentes)': ['已发生·官方控制', '哥伦比亚 ICA“plagas cuarentenarias presentes”：已发生并在官方控制下的检疫性有害生物'],
    'quarantine pest (japan)': ['日本·检疫性有害生物', '日本《植物防疫法》检疫性有害生物名单'],
    'rnqp (annex iv)': ['RNQP·非检疫性管制', '欧盟 2019/2072 Annex IV 非检疫性管制有害生物（RNQP），不属于检疫性有害生物'],
    'regulated non-quarantine pest': ['非检疫性管制有害生物', '非检疫性管制有害生物（RNQP），不属于检疫性有害生物'],
    'unknow': ['来源未注明', '来源名单未给出状态（QPests 原文拼写 Unknow）'],
    'regulated pest (canada)': ['加拿大·管制有害生物', '加拿大 CFIA 管制有害生物名单；不等同于“检疫性有害生物”'],
    'quarantine pest (import list, 2007)': ['检疫性·2007 进口名录', '中国 2007 年进口植物检疫性有害生物名录（农业部公告第 862 号）'],
    'quarantine pest (import list, 2021 amendment)': ['检疫性·2021 增补', '中国 2021 年增补的进口植物检疫性有害生物'],
    'quarantine pest (import list, 2024 amendment)': ['检疫性·2024 增补', '中国 2024 年增补的进口植物检疫性有害生物（公告第 845 号）'],
    'union quarantine pest (annex ii part a)': ['欧盟检疫性·Annex II A', '欧盟 2019/2072 Annex II Part A 联盟检疫性有害生物'],
    'union quarantine pest (annex ii part b)': ['欧盟检疫性·Annex II B', '欧盟 2019/2072 Annex II Part B 联盟检疫性有害生物'],
    'union quarantine pest (non-european isolates, annex ii part a)': ['欧盟检疫性·非欧洲分离株', '仅非欧洲分离株被列入 Annex II Part A 联盟检疫性有害生物'],
    'union quarantine pest (group)': ['欧盟检疫性·类群', '以类群（group）列入欧盟联盟检疫性有害生物'],
    'regulated pest under official control': ['官方控制下的管制有害生物', '受官方控制的管制有害生物'],
    'official_control': ['官方控制', '来源仅标注“官方控制”，未给出更细分类'],
    'prohibited pathogen (korea)': ['韩国·禁止病原', '韩国 APQA 禁止病原（植物检疫）名单；覆盖不完整'],
    'declared disease (first schedule)': ['法定病害·First Schedule', '肯尼亚 1961 年植物保护令 First Schedule 法定病害'],
    'eradicated': ['已根除', '该辖区将该有害生物列为已根除'],
    'non_quarantine_regulated': ['非检疫性管制', '非检疫性管制有害生物（来源仅给出分组标签）']
  };
  function statusText(r) {
    var raw = String(r.status_raw == null ? '' : r.status_raw).trim();
    var hit = STATUS_MEANING[raw.toLowerCase()];
    if (!hit) {
      if (/^union quarantine pest/i.test(raw)) {
        hit = ['欧盟检疫性有害生物', '欧盟联盟检疫性有害生物（来源限定：' + raw + '）'];
      } else if (/^quarantine pest/i.test(raw)) {
        hit = ['检疫性有害生物', '检疫性有害生物（来源限定：' + raw + '）'];
      } else {
        hit = [raw || '来源未注明', raw || '来源未给出状态'];
      }
    }
    var group = STATUS_GROUP_LABEL[r.status_group] || r.status_group || '未注明';
    return {
      short: hit[0],
      meaning: hit[1],
      full: hit[1] + '。原文：' + (raw || '—') + '；归一化分组：' + group
    };
  }
  function statusBadge(r) {
    var t = statusText(r);
    return '<span class="st st-' + esc(r.status_group) + '" title="' + esc(t.full)
      + '" aria-label="' + esc(t.full) + '">' + esc(t.short) + '</span>';
  }

  // Original source + our archived copy (docs/downloads/regulatory/).
  function regSourceLinks(r) {
    var doc = state.regDocs && state.regDocs[r.source_url];
    return '<a href="' + esc(r.source_url) + '" target="_blank" rel="noopener"'
      + ' title="Original source document (external)">official ↗</a>'
      + (doc ? ' · <a href="' + esc(doc.local_url) + '" target="_blank" rel="noopener"'
        + ' title="Archived copy on this server">mirror ↗</a>' : '');
  }

  function renderReg() {
    var start = (state.regPage - 1) * PAGE_SIZE;
    var slice = state.regView.slice(start, start + PAGE_SIZE);
    $('regtbody').innerHTML = slice.length ? slice.map(function (r) {
      var name = r.virus_ictv_name || r.virus_name_raw;
      var entity = r.virus_ictv_name ? '/viruspage/?q=' + encodeURIComponent(r.virus_ictv_name) : '';
      var country = (r.applies_to || []).length === 1 ? r.applies_to[0] : 'EU';
      var countryLink = '/country/?iso3=' + encodeURIComponent(country);
      var enrich = [r.family, (r.host_count ? r.host_count + ' hosts' : ''),
        (r.report_country_count ? r.report_country_count + ' countries' : '')].filter(Boolean).join(' · ');
      return '<tr>'
        + '<td class="v"><a href="/regulatory/" data-regdetail="' + esc(r.status_id) + '" title="Open QPests-style detail">' + esc(name) + '</a>'
        + (r.virus_ictv_name && r.virus_ictv_name !== r.virus_name_raw
          ? '<div class="reg-src">' + esc(r.virus_name_raw) + '</div>' : '')
        + (enrich ? '<div class="reg-src">' + esc(enrich) + '</div>' : '') + '</td>'
        + '<td>' + esc(r.jurisdiction_name) + '<div class="reg-src">'
        + esc((r.applies_to || []).length > 1 ? 'EU-27' : (r.applies_to || [])[0] || '') + '</div></td>'
        + '<td>' + statusBadge(r) + '</td>'
        + '<td>' + (r.year_added || '—') + '<div class="st f-' + esc(r.freshness) + '">' + esc(r.freshness) + '</div></td>'
        + '<td title="' + esc(r.section) + '">' + esc((r.section || '').slice(0, 40)) + '</td>'
        + '<td>' + regSourceLinks(r) + '</td>'
        + '<td><a href="/regulatory/" data-regdetail="' + esc(r.status_id) + '" title="QPests-style detail: Basic Information → Literature">Details</a>'
        + (entity ? ' · <a href="' + entity + '">Entity</a>' : '')
        + ' · <a href="' + countryLink + '">Country</a></td></tr>';
    }).join('') : '<tr><td colspan="7" style="padding:24px;color:#8a99a8">No regulatory rows match these filters.</td></tr>';

    var end = Math.min(start + PAGE_SIZE, state.regView.length);
    $('rpginfo').textContent = state.regView.length
      ? ('Showing ' + (start + 1).toLocaleString() + '–' + end.toLocaleString() + ' of ' + state.regView.length.toLocaleString())
      : 'No rows';
    $('rprev').disabled = state.regPage <= 1;
    $('rnext').disabled = end >= state.regView.length;
  }

  // ---------------------------------------------------------------------------
  // QPests-style regulatory detail (Basic Information / Photos / ... / Literature)
  // ---------------------------------------------------------------------------
  var ENTITY_URL = '/data/virus_entity_lookup.json';
  var entityPromise = null, entityIndex = null;
  var rdLastFocus = null, rdSectionIds = [], rdToken = 0, rdNavLock = 0;
  var RD_SECTIONS = [
    ['basic', 'Basic Information', '基本信息'],
    ['photos', 'Photos', '照片'],
    ['morph', 'Morphological Features', '形态特征'],
    ['hosts', 'Host Plants', '宿主植物'],
    ['status', 'Quarantine Status', '检疫状态'],
    ['distribution', 'Distribution', '分布'],
    ['genomes', 'Genomes', '基因组'],
    ['barcodes', 'Primers', '引物'],
    ['literature', 'Literature', '文献']
  ];

  function normKey(s) {
    return String(s == null ? '' : s).toLowerCase()
      .normalize('NFKD').replace(/[\u0300-\u036f]/g, '')
      .replace(/[^a-z0-9]+/g, ' ').trim();
  }

  function ensureEntityIndex() {
    if (!entityPromise) {
      entityPromise = fetch(ENTITY_URL, { cache: 'no-cache' }).then(function (r) {
        if (!r.ok) throw new Error(ENTITY_URL + ' → HTTP ' + r.status);
        return r.json();
      }).then(function (data) {
        entityIndex = {
          entities: data.entities || {},
          alias: data.alias || {},
          exact: data.exact || {}
        };
        return entityIndex;
      }).catch(function (err) {
        entityPromise = null;
        throw err;
      });
    }
    return entityPromise;
  }

  function resolveEntity(name) {
    if (!entityIndex) return null;
    var raw = String(name == null ? '' : name).trim().toLowerCase();
    if (!raw) return null;
    var exactKey = entityIndex.exact[raw];
    if (exactKey && entityIndex.entities[exactKey]) return entityIndex.entities[exactKey];
    var key = normKey(name);
    if (!key) return null;
    var ent = entityIndex.entities[key];
    if (ent) return ent;
    var alias = entityIndex.alias[key];
    if (alias && entityIndex.entities[alias]) return entityIndex.entities[alias];
    var stripped = normKey(String(name).replace(/\([^)]*\)/g, ''));
    if (stripped && stripped !== key) {
      ent = entityIndex.entities[stripped];
      if (ent) return ent;
      alias = entityIndex.alias[stripped];
      if (alias && entityIndex.entities[alias]) return entityIndex.entities[alias];
    }
    return null;
  }

  function sameVirus(a, b) {
    var ak = normKey(a.virus_ictv_name || a.virus_name_raw);
    var bk = normKey(b.virus_ictv_name || b.virus_name_raw);
    return !!ak && ak === bk;
  }

  function rdKv(label, value) {
    return '<div class="rd-kv"><span>' + esc(label) + '</span><b>' + esc(value == null || value === '' ? '—' : value) + '</b></div>';
  }

  function rdGrid(items) {
    return '<div class="rd-grid">' + items.map(function (it) { return rdKv(it[0], it[1]); }).join('') + '</div>';
  }

  function rdChip(text, href) {
    var body = esc(text);
    if (href) body = '<a href="' + esc(href) + '">' + body + '</a>';
    return '<span class="rd-chip">' + body + '</span>';
  }

  var ISO3_NAME = {"USA":"United States","CAN":"Canada","MEX":"Mexico","GBR":"United Kingdom","FRA":"France","DEU":"Germany","ITA":"Italy","ESP":"Spain","NLD":"Netherlands","BEL":"Belgium","CHE":"Switzerland","AUT":"Austria","POL":"Poland","PRT":"Portugal","GRC":"Greece","CYP":"Cyprus","TUR":"Turkey","RUS":"Russia","UKR":"Ukraine","CHN":"China","JPN":"Japan","KOR":"South Korea","IND":"India","AUS":"Australia","NZL":"New Zealand","BRA":"Brazil","ARG":"Argentina","CHL":"Chile","ZAF":"South Africa","KEN":"Kenya","EGY":"Egypt","MAR":"Morocco","ISR":"Israel","SAU":"Saudi Arabia","IRN":"Iran","PAK":"Pakistan","BGD":"Bangladesh","VNM":"Vietnam","THA":"Thailand","IDN":"Indonesia","MYS":"Malaysia","PHL":"Philippines","COL":"Colombia","PER":"Peru","ECU":"Ecuador","URY":"Uruguay","PRY":"Paraguay","BOL":"Bolivia","CRI":"Costa Rica","GTM":"Guatemala","HND":"Honduras","CUB":"Cuba","DOM":"Dominican Republic","CZE":"Czech Republic","SVK":"Slovakia","HUN":"Hungary","ROU":"Romania","BGR":"Bulgaria","HRV":"Croatia","SRB":"Serbia","SVN":"Slovenia","DNK":"Denmark","SWE":"Sweden","NOR":"Norway","FIN":"Finland","IRL":"Ireland","EST":"Estonia","LVA":"Latvia","LTU":"Lithuania","LUX":"Luxembourg","MLT":"Malta","BLR":"Belarus","KAZ":"Kazakhstan","UZB":"Uzbekistan","GEO":"Georgia","ARM":"Armenia","AZE":"Azerbaijan","TUN":"Tunisia","DZA":"Algeria","LBY":"Libya","ETH":"Ethiopia","NGA":"Nigeria","GHA":"Ghana","UGA":"Uganda","TZA":"Tanzania","ZMB":"Zambia","ZWE":"Zimbabwe","MOZ":"Mozambique","MDG":"Madagascar","LKA":"Sri Lanka","NPL":"Nepal","MMR":"Myanmar","KHM":"Cambodia","LAO":"Laos","SGP":"Singapore","TWN":"Taiwan","HKG":"Hong Kong"};

  function isoName(iso) {
    return ISO3_NAME[iso] || iso;
  }

  function openRegDetail(row) {
    var name = row.virus_ictv_name || row.virus_name_raw;
    var rows = state.regRows.filter(function (x) { return sameVirus(x, row); });
    if (!rows.length) rows = [row];
    var token = ++rdToken;
    rdLastFocus = document.activeElement;
    $('rd-title').textContent = name || '—';
    $('rd-sub').textContent = 'Loading taxonomy and local data…';
    $('rd-nav').innerHTML = '';
    $('rd-content').innerHTML = '<div class="rd-loading">Loading detail…</div>';
    $('rd-entity').hidden = true;
    $('rd-qpests').href = 'https://qpests.insect-genome.com/pests/?category=Viruses%2FViroids&q=' + encodeURIComponent(name || '');
    $('regdetail').hidden = false;
    document.body.style.overflow = 'hidden';
    try { $('rd-close').focus(); } catch (e) { /* noop */ }
    ensureEntityIndex().then(function () {
      if (token !== rdToken) return;
      renderRegDetail(name, rows, resolveEntity(name), row);
    }).catch(function () {
      if (token !== rdToken) return;
      renderRegDetail(name, rows, null, row);
    });
  }

  function closeRegDetail() {
    $('regdetail').hidden = true;
    document.body.style.overflow = '';
    if (rdLastFocus && rdLastFocus.focus) { try { rdLastFocus.focus(); } catch (e) { /* noop */ } }
  }

  function renderRegDetail(name, rows, ent, row) {
    var family = (ent && ent.f) || row.family || '';
    var genus = (ent && ent.g) || row.genus || '';
    var order = (ent && ent.o) || row.order || '';
    var sub = [family, genus, order, rows.length + ' status row' + (rows.length === 1 ? '' : 's')]
      .filter(Boolean).join(' · ');
    $('rd-title').textContent = name || row.virus_name_raw || '—';
    $('rd-sub').textContent = sub;
    if (ent && ent.u) {
      $('rd-entity').hidden = false;
      $('rd-entity').href = String(ent.u).replace(/^\/virus\//, '/viruspage/?q=');
    } else {
      $('rd-entity').hidden = true;
    }

    var body = {
      basic: rdBasic(name, rows, ent, row),
      photos: rdPhotos(name, ent),
      morph: rdMorph(ent),
      hosts: rdHosts(name, ent, row),
      status: rdStatus(rows),
      distribution: rdDistribution(name, ent, row),
      genomes: rdGenomes(name, ent),
      barcodes: rdBarcodes(name, ent),
      literature: rdLiterature(name, ent)
    };

    $('rd-nav').innerHTML = '<div class="rd-nav-title">Contents</div>' + RD_SECTIONS.map(function (s, i) {
      return '<a href="#rd-' + s[0] + '" data-rd="' + s[0] + '"' + (i === 0 ? ' class="on"' : '') + '>'
        + esc(s[1]) + '<small>' + esc(s[2]) + '</small></a>';
    }).join('');
    $('rd-content').innerHTML = RD_SECTIONS.map(function (s) {
      return '<section class="rd-section" id="rd-' + s[0] + '">'
        + '<h3>' + esc(s[1]) + '</h3><div class="rd-zh">' + esc(s[2]) + '</div>'
        + body[s[0]] + '</section>';
    }).join('') + '<p class="rd-note" style="margin-top:18px">Quarantine Status rows come from the curated regulatory registry; taxonomy, hosts, distribution, genomes and literature are local PVDB layers, not copies of QPests detail data.</p>';
    rdSectionIds = RD_SECTIONS.map(function (s) { return 'rd-' + s[0]; });
    $('rd-content').scrollTop = 0;
    setRdNav('basic');
    loadPrimerTable(name);
    loadPhotos(name);
    loadHosts(name);
    loadLiterature(name, ent);
  }

  function rdBasic(name, rows, ent, row) {
    var aliases = ent && ent.a && ent.a.length ? ent.a.join(', ') : '—';
    return rdGrid([
      ['Scientific name', name || row.virus_name_raw],
      ['Official / raw name', row.virus_name_raw || '—'],
      ['Family', (ent && ent.f) || row.family],
      ['Genus', (ent && ent.g) || row.genus],
      ['Order', (ent && ent.o) || row.order],
      ['EPPO code', row.eppo_code || '—'],
      ['Match status', row.match_status || '—'],
      ['Aliases', aliases],
      ['Status rows', rows.length]
    ]);
  }

  function rdPhotos(name, ent) {
    var n = ent ? Number(ent.nph || 0) : null;
    return '<div id="rd-photo-grid"><div class="rd-loading" style="padding:12px 0">Loading photos…</div></div>'
      + '<p class="rd-note" id="rd-photo-count">'
      + (n == null ? '' : '<b>' + num(n) + '</b> photo/symptom records in the index. ')
      + '<a href="/photos/?q=' + encodeURIComponent(name) + '">View all photos ↗</a></p>';
  }

  function rdMorph(ent) {
    var gm = ent && ent.gm ? ent.gm : '—';
    var tp = ent && ent.tp ? ent.tp : '—';
    var len = ent && ent.l ? num(ent.l) + ' nt' : '—';
    return '<div class="rd-empty">Plant viruses/viroids have no morphological description in this registry.</div>'
      + '<p class="rd-note">Molecular features: genome <b>' + esc(gm) + '</b> · topology <b>' + esc(tp)
      + '</b> · length <b>' + esc(len) + '</b>.</p>';
  }

  function rdHosts(name, ent, row) {
    var n = ent ? Number(ent.hc || 0) : Number(row.host_count || 0);
    return '<div id="rd-host-list"><div class="rd-loading" style="padding:12px 0">Loading host range…</div></div>'
      + '<p class="rd-note" id="rd-host-count">'
      + (n ? '<b>' + num(n) + '</b> hosts in the index. ' : '')
      + '<a href="/relations/?q=' + encodeURIComponent(name) + '#hosts">View host tree ↗</a></p>';
  }

  function rdStatus(rows) {
    var groups = {};
    rows.forEach(function (r) { groups[r.status_group] = (groups[r.status_group] || 0) + 1; });
    var summary = '<div class="rd-summary"><span>' + rows.length + ' rows</span>' + Object.keys(groups).map(function (g) {
      return '<span>' + esc(g) + ': ' + groups[g] + '</span>';
    }).join('') + '</div>';
    var sorted = rows.slice().sort(function (a, b) {
      return String(a.jurisdiction_name || '').localeCompare(String(b.jurisdiction_name || ''))
        || String(a.status_group || '').localeCompare(String(b.status_group || ''))
        || String(b.year_added || '').localeCompare(String(a.year_added || ''));
    });
    var table = '<div style="max-height:430px;overflow:auto"><table class="rd-table">'
      + '<thead><tr><th>Jurisdiction</th><th>Status</th><th>Year</th><th>Section</th><th>Source</th></tr></thead><tbody>'
      + sorted.map(function (r) {
        var country = (r.applies_to || []).length === 1 ? r.applies_to[0] : '';
        var jname = r.jurisdiction_name || r.jurisdiction_id;
        var jurLink = r.iso3 ? '<a href="/country/?iso3=' + encodeURIComponent(r.iso3) + '">' + esc(jname) + '</a>' : esc(jname);
        var jur = '<b>' + jurLink + '</b>'
          + '<div class="reg-src">' + esc(r.jurisdiction_id) + (country ? ' · ' + esc(country) : '')
          + ' · ' + esc(r.coverage || '') + '</div>';
        return '<tr><td>' + jur + '</td>'
          + '<td>' + statusBadge(r) + '</td>'
          + '<td>' + (r.year_added || '—') + '</td>'
          + '<td>' + esc(r.section || '—') + '</td>'
          + '<td>' + regSourceLinks(r) + '</td></tr>';
      }).join('') + '</tbody></table></div>';
    return summary + table;
  }

  function rdDistribution(name, ent, row) {
    var n = ent ? Number(ent.nco || 0) : Number(row.report_country_count || 0);
    var ct = (ent && ent.ct) || (row.report_countries_top || []).map(function (x) { return x.iso3; });
    if (!n) return '<div class="rd-empty">No country/region record in the local GenBank metadata.</div>';
    var chips = ct.map(function (iso) {
      return rdChip(isoName(iso), '/country/?iso3=' + encodeURIComponent(iso));
    });
    if (n > ct.length) chips.push('<span class="rd-chip">+' + num(n - ct.length) + ' more</span>');
    return '<p><b>' + num(n) + '</b> countries/regions with records in this database.</p>'
      + '<div class="rd-chips">' + chips.join('') + '</div>'
      + '<p class="rd-note">Based on local GenBank Geo_Location metadata, not official pest distribution.</p>';
  }

  function rdGenomes(name, ent) {
    var nf = ent ? Number(ent.nf || 0) : 0;
    var nc = ent ? Number(ent.nc || 0) : 0;
    var grid = rdGrid([
      ['Genome type', ent && ent.gm],
      ['Topology', ent && ent.tp],
      ['Length', ent && ent.l ? num(ent.l) + ' nt' : '—'],
      ['Full genomes', nf],
      ['Complete genomes', nc]
    ]);
    return grid + (nf
      ? '<p class="rd-note"><a href="/reference/?q=' + encodeURIComponent(name) + '">Open genome reference browser ↗</a></p>'
      : '<div class="rd-empty" style="margin-top:10px">No genome record in the current database.</div>');
  }

  var PRIMER_TYPES = [['PCR', 'PCR'], ['qPCR', 'qPCR'], ['DEGENERATE', 'Degenerate'], ['TILED', 'Tiled']];

  function rdBarcodes(name, ent) {
    var n = ent ? Number(ent.np || 0) : null;
    return '<p><b>' + (n == null ? '—' : num(n)) + '</b> PCR/qPCR primer pairs in the local primer catalog, in four formats: PCR, qPCR, degenerate and tiled.</p>'
      + '<div id="rd-primer-box" data-name="' + esc(name) + '"><div class="rd-loading" style="padding:12px 0">Loading primer pairs…</div></div>'
      + '<p class="rd-note">In this database, virus DNA barcoding is represented by PCR/qPCR primer pairs. '
      + 'Catalog records are in-silico designs/curated entries, not wet-lab validation.</p>';
  }

  function primerCounts(rows) {
    var counts = {};
    rows.forEach(function (p) {
      var t = p.Type || 'other';
      counts[t] = (counts[t] || 0) + 1;
    });
    return counts;
  }

  function primerTypeLabel(type) {
    for (var i = 0; i < PRIMER_TYPES.length; i++) if (PRIMER_TYPES[i][0] === type) return PRIMER_TYPES[i][1];
    return type;
  }

  function primerTableHtml(name, payload, type) {
    var rows = (payload && payload.data) || [];
    var list = rows.filter(function (p) { return (p.Type || 'other') === type; }).slice(0, 8);
    if (!list.length) return '<div class="rd-empty">No ' + esc(primerTypeLabel(type)) + ' primer pairs for this virus.</div>';
    var total = (payload.meta && payload.meta.total) || rows.length;
    var allOfType = rows.filter(function (p) { return (p.Type || 'other') === type; }).length;
    return '<div class="rd-summary"><span>' + num(allOfType) + ' ' + esc(primerTypeLabel(type)) + ' pair' + (allOfType === 1 ? '' : 's') + '</span>'
      + '<span>showing ' + list.length + '</span>'
      + (total > rows.length ? '<span>first ' + num(rows.length) + ' of ' + num(total) + '</span>' : '')
      + '</div>'
      + '<div style="max-height:360px;overflow:auto"><table class="rd-table">'
      + '<thead><tr><th>Pair</th><th>Forward (5′→3′)</th><th>Reverse (5′→3′)</th><th>Product</th><th>Tm F/R</th><th>Method</th></tr></thead><tbody>'
      + list.map(function (p) {
        return '<tr><td>' + esc(p.Pair_ID || '—') + '</td>'
          + '<td><span class="rd-seq">' + esc(p.Fwd_Seq || '—') + '</span></td>'
          + '<td><span class="rd-seq">' + esc(p.Rev_Seq || '—') + '</span></td>'
          + '<td>' + (p.Product ? num(p.Product) + ' bp' : '—') + '</td>'
          + '<td>' + esc([p.Fwd_Tm, p.Rev_Tm].filter(Boolean).join(' / ') || '—') + '</td>'
          + '<td>' + esc(p.Method || '—') + '</td></tr>';
      }).join('') + '</tbody></table></div>';
  }

  function primerSummaryHtml(name, payload) {
    var rows = (payload && payload.data) || [];
    if (!rows.length) return '<div class="rd-empty">No PCR/qPCR primer pair found in the local primer catalog. '
      + '<a href="/primers/?q=' + encodeURIComponent(name) + '">Open primer browser ↗</a></div>';
    var counts = primerCounts(rows);
    var total = (payload.meta && payload.meta.total) || rows.length;
    var types = PRIMER_TYPES.slice();
    Object.keys(counts).forEach(function (t) {
      if (!types.some(function (x) { return x[0] === t; })) types.push([t, t]);
    });
    var selected = types.filter(function (t) { return (counts[t[0]] || 0) > 0; })[0] || types[0];
    var buttons = types.map(function (t) {
      var n = counts[t[0]] || 0;
      return '<button type="button" class="rd-pfmt' + (t[0] === selected[0] ? ' on' : '') + '" data-pfmt="' + esc(t[0]) + '"'
        + (n ? '' : ' disabled') + '>' + esc(t[1]) + '<b>' + num(n) + '</b></button>';
    }).join('');
    return '<div class="rd-summary"><span>' + num(total) + ' primer pair' + (total === 1 ? '' : 's') + '</span>'
      + '<span>' + types.map(function (t) { return esc(t[1]) + ' ' + num(counts[t[0]] || 0); }).join(' · ') + '</span></div>'
      + '<div class="rd-pformats">' + buttons + '</div>'
      + '<div id="rd-primer-table">' + primerTableHtml(name, payload, selected[0]) + '</div>'
      + '<p class="rd-note"><a href="/primers/?q=' + encodeURIComponent(name) + '">View all in primer browser ↗</a></p>';
  }

  var primerCache = {};
  function loadPrimerTable(name) {
    var box = $('rd-primer-box');
    if (!box) return;
    var key = normKey(name);
    if (primerCache[key]) {
      box.innerHTML = primerSummaryHtml(name, primerCache[key]);
      return;
    }
    var url = '/api/v1/primers/catalog?q=' + encodeURIComponent(name)
      + '&page_size=1000&fields=Pair_ID,Species,Type,Fwd_Seq,Rev_Seq,Product,Method,Fwd_Tm,Rev_Tm';
    fetch(url, { cache: 'no-cache' }).then(function (r) {
      if (!r.ok) throw new Error('primer API HTTP ' + r.status);
      return r.json();
    }).then(function (payload) {
      primerCache[key] = payload;
      if (!box.isConnected) return;
      box.innerHTML = primerSummaryHtml(name, payload);
    }).catch(function () {
      if (!box.isConnected) return;
      box.innerHTML = '<div class="rd-empty">Primer API is unavailable in this view; the primer count is in the entity index. '
        + '<a href="/primers/?q=' + encodeURIComponent(name) + '">Open primer browser ↗</a></div>';
    });
  }

  function assetUrl(u) {
    var s = String(u == null ? '' : u).trim();
    if (!s) return '';
    if (/^(https?:)?\/\//i.test(s)) return s;
    return '/' + s.replace(/^\/+/, '');
  }

  var photoCache = {};
  function renderPhotoGrid(name, payload) {
    var box = $('rd-photo-grid');
    if (!box) return;
    var rows = ((payload && payload.data) || []).filter(function (p) { return p.thumb || p.full; });
    if (!rows.length) {
      box.innerHTML = '<div class="rd-empty">No photo record in the local gallery.</div>';
      return;
    }
    box.innerHTML = '<div class="rd-photo-grid">' + rows.slice(0, 8).map(function (p) {
      var thumb = assetUrl(p.thumb || p.full);
      var full = assetUrl(p.full || p.thumb);
      var cap = String(p.caption || '').replace(/\*/g, '').replace(/\s+/g, ' ').trim();
      return '<figure class="rd-photo"><a href="' + esc(full) + '" target="_blank" rel="noopener">'
        + '<img src="' + esc(thumb) + '" loading="lazy" referrerpolicy="no-referrer" alt="' + esc(cap || name) + '"></a>'
        + '<figcaption>' + esc(cap || 'Photo')
        + (p.source ? '<span class="reg-src">' + esc(p.source) + '</span>' : '') + '</figcaption></figure>';
    }).join('') + '</div>';
    var count = $('rd-photo-count');
    if (count) count.innerHTML = '<a href="/photos/?q=' + encodeURIComponent(name) + '">View all photos ↗</a>';
    Array.prototype.forEach.call(box.querySelectorAll('img'), function (img) {
      img.addEventListener('error', function () {
        var fig = img.closest ? img.closest('figure') : null;
        if (fig) fig.style.display = 'none';
      });
    });
  }

  function loadPhotos(name) {
    var box = $('rd-photo-grid');
    if (!box) return;
    var key = normKey(name);
    if (photoCache[key]) { renderPhotoGrid(name, photoCache[key]); return; }
    fetch('/api/v1/gallery/photos?q=' + encodeURIComponent(name) + '&page_size=8', { cache: 'no-cache' })
      .then(function (r) {
        if (!r.ok) throw new Error('gallery API HTTP ' + r.status);
        return r.json();
      }).then(function (payload) {
        photoCache[key] = payload;
        if (!box.isConnected) return;
        renderPhotoGrid(name, payload);
      }).catch(function () {
        if (!box.isConnected) return;
        box.innerHTML = '<div class="rd-empty">Photo API unavailable in this view. '
          + '<a href="/photos/?q=' + encodeURIComponent(name) + '">Open photo browser ↗</a></div>';
      });
  }

  var hostCache = {};
  function renderHosts(name, row) {
    var box = $('rd-host-list');
    if (!box) return;
    if (!row) {
      box.innerHTML = '<div class="rd-empty">No host-range row for this virus.</div>';
      return;
    }
    var hosts = String(row.Host_List || '').split(';').map(function (h) { return h.trim(); }).filter(Boolean);
    var n = Number(row.Num_Hosts || hosts.length);
    var show = hosts.slice(0, 80);
    box.innerHTML = '<div class="rd-summary"><span>' + num(n) + ' hosts</span>'
      + (row.Family ? '<span>' + esc(row.Family) + '</span>' : '') + '</div>'
      + '<div class="rd-chips">' + show.map(function (h) { return rdChip(h); }).join('')
      + (hosts.length > show.length ? '<span class="rd-chip">+' + num(hosts.length - show.length) + ' more</span>' : '')
      + '</div>';
    var count = $('rd-host-count');
    if (count) count.innerHTML = '<a href="/relations/?q=' + encodeURIComponent(name) + '#hosts">View host tree ↗</a>';
  }

  function loadHosts(name) {
    var box = $('rd-host-list');
    if (!box) return;
    var key = normKey(name);
    if (hostCache[key]) { renderHosts(name, hostCache[key]); return; }
    fetch('/api/v1/hosts/range?q=' + encodeURIComponent(name) + '&page_size=5', { cache: 'no-cache' })
      .then(function (r) {
        if (!r.ok) throw new Error('host API HTTP ' + r.status);
        return r.json();
      }).then(function (payload) {
        var rows = (payload && payload.data) || [];
        var want = normKey(name);
        var row = rows.filter(function (x) { return normKey(x.Species) === want; })[0] || rows[0];
        hostCache[key] = row;
        if (!box.isConnected) return;
        renderHosts(name, row);
      }).catch(function () {
        if (!box.isConnected) return;
        box.innerHTML = '<div class="rd-empty">Host API unavailable in this view. '
          + '<a href="/relations/?q=' + encodeURIComponent(name) + '#hosts">Open host tree ↗</a></div>';
      });
  }

  var litCache = {};
  function renderLiterature(name, payload) {
    var box = $('rd-lit-list');
    if (!box) return;
    var papers = (payload && payload.papers) || [];
    if (!papers.length) {
      box.innerHTML = '<div class="rd-empty">No literature record in the local tracker for this query. '
        + '<a href="/litmin/?virus=' + encodeURIComponent(name) + '">Open literature evidence ↗</a></div>';
      return;
    }
    box.innerHTML = '<div class="rd-lit-list">' + papers.slice(0, 8).map(function (p) {
      var link = p.pmid ? 'https://pubmed.ncbi.nlm.nih.gov/' + encodeURIComponent(p.pmid) + '/'
        : (p.doi ? 'https://doi.org/' + encodeURIComponent(p.doi) : '');
      var title = link
        ? '<a href="' + esc(link) + '" target="_blank" rel="noopener">' + esc(p.title || '(no title)') + '</a>'
        : esc(p.title || '(no title)');
      var meta = [p.first_author, p.journal, p.year].filter(Boolean).join(' · ');
      var ids = [p.pmid ? 'PMID ' + p.pmid : '', p.doi ? 'DOI ' + p.doi : ''].filter(Boolean).join(' · ');
      var abs = String(p.abstract || '').replace(/\s+/g, ' ').trim();
      return '<article class="rd-lit"><h4>' + title + '</h4>'
        + (meta ? '<div class="rd-lit-meta">' + esc(meta) + '</div>' : '')
        + (abs ? '<p class="rd-lit-abs">' + esc(abs.slice(0, 280)) + (abs.length > 280 ? '…' : '') + '</p>' : '')
        + (ids ? '<div class="rd-lit-meta">' + esc(ids) + '</div>' : '') + '</article>';
    }).join('') + '</div>';
    var count = $('rd-lit-count');
    if (count) {
      var used = payload && payload._matched_query;
      var aliasNote = used && normKey(used) !== normKey(name) ? ' · matched as ' + esc(used) : '';
      count.innerHTML = '<b>' + num(payload.total || papers.length) + '</b> literature records' + aliasNote + '. '
        + '<a href="/litmin/?virus=' + encodeURIComponent(name) + '">View literature evidence ↗</a>';
    }
  }

  function loadLiterature(name, ent) {
    var box = $('rd-lit-list');
    if (!box) return;
    var key = normKey(name);
    if (litCache[key]) { renderLiterature(name, litCache[key]); return; }
    var queries = [name];
    ((ent && ent.a) || []).forEach(function (a) {
      var s = String(a || '').trim();
      if (s.length >= 5 && s.toLowerCase() !== String(name).toLowerCase()
          && queries.every(function (q) { return q.toLowerCase() !== s.toLowerCase(); })) {
        queries.push(s);
      }
    });
    queries = queries.slice(0, 4);
    function attempt(i) {
      if (i >= queries.length) {
        if (box.isConnected) renderLiterature(name, { papers: [], total: 0 });
        return;
      }
      fetch('/literature/api/papers/filtered?search=' + encodeURIComponent(queries[i]) + '&page=1&page_size=8', { cache: 'no-cache' })
        .then(function (r) {
          if (!r.ok) throw new Error('literature API HTTP ' + r.status);
          return r.json();
        }).then(function (payload) {
          if ((payload.papers || []).length) {
            payload._matched_query = queries[i];
            litCache[key] = payload;
            if (box.isConnected) renderLiterature(name, payload);
          } else {
            attempt(i + 1);
          }
        }).catch(function () {
          if (!box.isConnected) return;
          box.innerHTML = '<div class="rd-empty">Literature API unavailable in this view. '
            + '<a href="/litmin/?virus=' + encodeURIComponent(name) + '">Open literature evidence ↗</a></div>';
        });
    }
    attempt(0);
  }

  function rdLiterature(name, ent) {
    var npa = ent ? Number(ent.npa || 0) : 0;
    var ev = ent ? Number(ent.ev || 0) : 0;
    return '<div id="rd-lit-list"><div class="rd-loading" style="padding:12px 0">Loading literature…</div></div>'
      + '<p class="rd-note" id="rd-lit-count">'
      + (npa || ev ? '<b>' + num(npa) + '</b> literature records · <b>' + num(ev) + '</b> evidence records in the index. ' : '')
      + '<a href="/litmin/?virus=' + encodeURIComponent(name) + '">View literature evidence ↗</a></p>';
  }

  function setRdNav(key) {
    Array.prototype.forEach.call($('rd-nav').querySelectorAll('a[data-rd]'), function (a) {
      a.classList.toggle('on', a.getAttribute('data-rd') === key);
    });
  }

  function rdTrackActive() {
    var content = $('rd-content');
    if (!content || $('regdetail').hidden) return;
    if (Date.now() < rdNavLock) return;
    if (content.scrollTop + content.clientHeight >= content.scrollHeight - 6) {
      var last = rdSectionIds[rdSectionIds.length - 1];
      if (last) setRdNav(last.replace(/^rd-/, ''));
      return;
    }
    var ctop = content.getBoundingClientRect().top;
    var active = rdSectionIds[0] || 'basic';
    rdSectionIds.forEach(function (id) {
      var el = $(id);
      if (el && el.getBoundingClientRect().top - ctop <= 24) active = id.replace(/^rd-/, '');
    });
    setRdNav(active);
  }

  function bindRegDetail() {
    var overlay = $('regdetail');
    if (!overlay) return;
    // Lift the dialog out of the tab pane so its fixed overlay paints above the
    // sticky site header (parent stacking contexts otherwise trap z-index).
    if (overlay.parentNode !== document.body) document.body.appendChild(overlay);
    $('rd-close').addEventListener('click', closeRegDetail);
    overlay.addEventListener('click', function (e) {
      if (e.target === overlay) closeRegDetail();
    });
    document.addEventListener('keydown', function (e) {
      if (e.key === 'Escape' && !overlay.hidden) closeRegDetail();
    });
    $('rd-nav').addEventListener('click', function (e) {
      var a = e.target.closest ? e.target.closest('a[data-rd]') : null;
      if (!a) return;
      e.preventDefault();
      var key = a.getAttribute('data-rd');
      var el = $('rd-' + key);
      var content = $('rd-content');
      if (el && content) {
        var top = el.getBoundingClientRect().top - content.getBoundingClientRect().top + content.scrollTop;
        rdNavLock = Date.now() + 1000;
        content.scrollTo({ top: Math.max(0, top - 10), behavior: 'smooth' });
        setRdNav(key);
      }
    });
    var ticking = false;
    $('rd-content').addEventListener('scroll', function () {
      if (ticking) return;
      ticking = true;
      setTimeout(function () { ticking = false; rdTrackActive(); }, 90);
    });
    $('rd-content').addEventListener('click', function (e) {
      var b = e.target.closest ? e.target.closest('[data-pfmt]') : null;
      if (!b) return;
      var box = $('rd-primer-box');
      if (!box) return;
      var name = box.getAttribute('data-name') || '';
      var payload = primerCache[normKey(name)];
      if (!payload) return;
      var type = b.getAttribute('data-pfmt');
      Array.prototype.forEach.call(box.querySelectorAll('[data-pfmt]'), function (x) {
        x.classList.toggle('on', x === b);
      });
      var table = $('rd-primer-table');
      if (table) table.innerHTML = primerTableHtml(name, payload, type);
    });
    $('regtbody').addEventListener('click', function (e) {
      var a = e.target.closest ? e.target.closest('[data-regdetail]') : null;
      if (!a) return;
      e.preventDefault();
      var id = a.getAttribute('data-regdetail');
      var row = state.regRows.filter(function (x) { return x.status_id === id; })[0];
      if (row) openRegDetail(row);
    });
  }

  function exportRegCsv() {
    var cols = ['status_id', 'jurisdiction_id', 'jurisdiction_name', 'virus_name_raw', 'virus_ictv_name',
      'family', 'host_count', 'report_country_count', 'freshness',
      'status_raw', 'status_meaning', 'status_explanation', 'status_group', 'year_added', 'section', 'source_url', 'applies_to'];
    var lines = [cols.join(',')];
    state.regView.forEach(function (r) {
      var st = statusText(r);
      lines.push(cols.map(function (c) {
        var v;
        if (c === 'status_meaning') v = st.short;
        else if (c === 'status_explanation') v = st.meaning;
        else v = r[c] == null ? '' : (Array.isArray(r[c]) ? r[c].join('|') : String(r[c]));
        return /[",\n]/.test(v) ? '"' + v.replace(/"/g, '""') + '"' : v;
      }).join(','));
    });
    var blob = new Blob([lines.join('\n')], { type: 'text/csv;charset=utf-8' });
    var a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    a.download = 'virus_regulatory_' + new Date().toISOString().slice(0, 10) + '.csv';
    a.click();
    setTimeout(function () { URL.revokeObjectURL(a.href); }, 1000);
  }

  if (window.VirusSearch) VS.load().then(function () {
    if (PAGE === 'regulatory') { if (state.regQ) applyReg(); }
    else if (state.q) { apply(); render(); }
  });

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', load);
  else load();
})();
