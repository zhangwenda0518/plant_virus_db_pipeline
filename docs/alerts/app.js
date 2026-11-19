/* Outbreak Context — browser for docs/data/outbreak_context.json */
(function () {
  'use strict';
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
    signal: 'signal', regulatory: 'regulatory', reference: 'reference'
  };
  var state = {
    rows: [], summary: {}, sources: [],
    q: '', tier: '', source: '', status: '', etype: '', country: '',
    officialOnly: false, virusOnly: true, pv: '', member: '', from: '', to: '', page: 1, view: [],
    virusRe: null, plantSet: null,
    regRows: [], regJurs: [], regSummary: {},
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

  function load() {
    var urls = ['/data/outbreak_context.json', '/data/outbreak_sources.json', '/data/outbreak_summary.json',
      '/data/virus_regulatory_status.json', '/data/virus_regulatory_jurisdictions.json',
      '/data/virus_regulatory_summary.json'];
    Promise.all(urls.map(function (u) {
      return fetch(u, { cache: 'no-cache' }).then(function (r) {
        if (!r.ok) throw new Error(u + ' → HTTP ' + r.status);
        return r.json();
      });
    })).then(function (out) {
      state.rows = out[0] || [];
      state.sources = out[1] || [];
      state.summary = out[2] || {};
      state.regRows = out[3] || [];
      state.regJurs = out[4] || [];
      state.regSummary = out[5] || {};
      init();
    }).catch(function (err) {
      $('err').hidden = false;
      $('err').textContent = 'Failed to load outbreak context: ' + err.message;
      $('list').innerHTML = '<div class="panel">Data unavailable.</div>';
    });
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
    state.member = (p.get('member') || '').trim();
    if (state.member) state.virusOnly = false;
    state.qDirty = false;
    $('q').value = state.q;
    $('tier').value = state.tier;
    $('status').value = state.status;
    $('source').value = state.source;
    $('country').value = state.country;
    if ($('pv')) $('pv').value = state.pv;
    state.regQ = state.q;
    state.regQDirty = false;
    $('rq').value = state.regQ;
  }

  function writeUrl() {
    var p = new URLSearchParams();
    if (state.q) p.set('q', state.q);
    if (state.tier) p.set('tier', state.tier);
    if (state.source) p.set('source', state.source);
    if (state.status) p.set('status', state.status);
    if (state.country) p.set('country', state.country);
    if (state.pv) p.set('pv', state.pv);
    if (state.member) p.set('member', state.member);
    // Keep the same-entity deep link alive while the tables are filtered.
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
        apply();
        applyReg();
        renderContextNotice();
      });
    }).catch(function (err) {
      state.contextKeys = null;
      state.contextInfo = null;
      state.contextMode = '';
      state.contextError = '上下文索引加载失败，已显示全部记录 · Context index failed; showing all records';
      console.warn('[alerts] disease context unavailable, showing unfiltered rows: '
        + (err && err.message ? err.message : err));
      apply();
      applyReg();
      renderContextNotice();
    });
  }

  function renderContextNotice() {
    var el = $('ctxnotice');
    if (!el) return;
    if (state.contextError) {
      el.className = 'ctxnotice error';
      el.innerHTML = '<span>' + esc(state.contextError) + '</span>'
        + '<span class="ctxlinks"><a class="clear" href="/alerts/">清除上下文 / Clear</a></span>';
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
    el.className = 'ctxnotice';
    el.innerHTML = '<span>已按 <b>病害/病毒</b> 上下文筛选 · <b>' + num(state.view.length)
      + '</b> 条事件 / <b>' + num(state.regView.length) + '</b> 条法规</span>'
      + (detail.length ? '<span class="ctxd">' + detail.join(' · ') + '</span>' : '')
      + '<span class="ctxlinks">'
      + '<a class="clear" href="/alerts/">清除上下文</a>'
      + '<a href="' + esc(photos) + '">症状照片</a>'
      + '<a href="' + esc(control) + '">防控与检测</a>'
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
    ensurePlantSet().then(initInner).catch(initInner);
  }

  function initInner() {
    buildVirusOptions();
    var s = state.summary;
    var countries = new Set(state.rows.map(function (r) { return r.country_iso3; }).filter(Boolean));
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
    buildRegulatory();
    bind();
    bindRegulatory();
    bindNotifications();
    bindRegDetail();
    bindTabs();
    readUrl();
    if (state.member) {
      notif.country = state.member;
      notif.plantOnly = false;
      var nc = $('ncountry');
      if (nc) nc.value = state.member;
      var np = $('nplant');
      if (np) np.checked = false;
      var sb = document.getElementById('spsblock');
      if (sb) sb.open = true;
      var vo = $('virus-only');
      if (vo) vo.checked = false;
      renderNotifications();
    }
    apply();
    applyReg();
    resolveContext();
  }

  function buildKpis(countries, virusEvents) {
    var s = state.summary || {};
    var items = [
      ['Events', s.total || state.rows.length],
      ['Virus-linked', virusEvents],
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
    var types = uniq(state.rows.map(function (r) { return r.event_type; })).sort();
    $('etype').innerHTML = '<option value="">All event types / 全部类型</option>' + types.map(function (t) {
      return '<option value="' + esc(t) + '">' + esc(t) + '</option>';
    }).join('');
    var countries = uniq(state.rows.map(function (r) { return r.country_iso3; })).sort();
    $('country').innerHTML = '<option value="">All countries / 全部国家</option>' + countries.map(function (c) {
      return '<option value="' + esc(c) + '">' + esc(c) + '</option>';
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
    var months = Object.keys(counts).sort().slice(-30);
    var max = Math.max.apply(null, [1].concat(months.map(function (m) { return counts[m]; })));
    $('timeline').innerHTML = months.map(function (m) {
      var h = Math.max(2, Math.round(counts[m] / max * 68));
      return '<div class="b" style="height:' + h + 'px" data-month="' + m + '"><span>' + m + ': ' + counts[m] + '</span></div>';
    }).join('');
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
      $(id).addEventListener('change', function (e) { state[id === 'etype' ? 'etype' : id] = e.target.value; state.page = 1; apply(); writeUrl(); });
    });
    $('official-only').addEventListener('change', function (e) { state.officialOnly = e.target.checked; state.page = 1; apply(); });
    $('virus-only').addEventListener('change', function (e) { state.virusOnly = e.target.checked; state.page = 1; apply(); });
    if ($('pv')) $('pv').addEventListener('input', function (e) {
      state.pv = e.target.value.trim(); state.page = 1; apply(); writeUrl();
    });
    $('from').addEventListener('change', function (e) { state.from = e.target.value; state.page = 1; apply(); });
    $('to').addEventListener('change', function (e) { state.to = e.target.value; state.page = 1; apply(); });
    $('reset').addEventListener('click', function () {
      var seededRegQ = !state.regQDirty;   // reg search was only carrying the URL query
      state.q = state.tier = state.source = state.status = state.etype = state.country = state.pv = '';
      state.officialOnly = false; state.virusOnly = true; state.from = state.to = ''; state.page = 1;
      state.qDirty = false;
      // Drop the same-entity predicate together with its URL params, so the
      // history entry written below no longer carries disease/symptom.
      state.disease = state.symptom = state.virus = '';
      state.contextKeys = null; state.contextInfo = null; state.contextMode = ''; state.contextError = '';
      ['q', 'tier', 'source', 'status', 'etype', 'country', 'pv'].forEach(function (id) { if ($(id)) $(id).value = ''; });
      $('official-only').checked = false; $('virus-only').checked = true; $('from').value = ''; $('to').value = '';
      if (seededRegQ) { state.regQ = ''; state.regQDirty = false; $('rq').value = ''; state.regPage = 1; }
      syncLensBar();
      apply(); applyReg(); writeUrl();
    });
    $('csv').addEventListener('click', exportCsv);
    $('prev').addEventListener('click', function () { if (state.page > 1) { state.page--; render(); } });
    $('next').addEventListener('click', function () {
      if (state.page * PAGE_SIZE < state.view.length) { state.page++; render(); }
    });
    $('timeline').addEventListener('click', function (e) {
      var b = e.target.closest('[data-month]'); if (!b) return;
      var m = b.getAttribute('data-month');
      state.from = m + '-01';
      var d = new Date(m + '-01T00:00:00Z'); d.setUTCMonth(d.getUTCMonth() + 1); d.setUTCDate(0);
      state.to = d.toISOString().slice(0, 10);
      $('from').value = state.from; $('to').value = state.to; state.page = 1; apply();
    });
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
      if (state.country && r.country_iso3 !== state.country) return false;
      if (state.member && (r.country_raw || '') !== state.member) return false;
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
        r.country_raw, r.country_iso3, r.source_name]);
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
  }

  function render() {
    var clusters = {};
    state.view.forEach(function (r) {
      if (!r.cluster_key) return;
      (clusters[r.cluster_key] = clusters[r.cluster_key] || []).push(r.source_name);
    });
    var start = (state.page - 1) * PAGE_SIZE;
    var slice = state.view.slice(start, start + PAGE_SIZE);
    $('list').innerHTML = slice.length ? slice.map(function (r) {
      var also = uniq((clusters[r.cluster_key] || []).filter(function (x) { return x !== r.source_name; }));
      var virus = r.virus_ictv_name
        ? ' · <a href="/virus/' + encodeURIComponent(r.virus_ictv_name) + '">' + esc(r.virus_ictv_name) + '</a>'
        : '';
      return '<article class="card">'
        + '<div class="card-head">'
        + '<span class="date">' + esc(r.date || 'date unknown') + '</span>'
        + '<span class="pill t-' + esc(r.tier) + '">' + esc(TIER_LABEL[r.tier] || r.tier) + '</span>'
        + '<span class="pill s-' + esc(r.status) + '">' + esc(r.status) + '</span>'
        + '<span class="pill et">' + esc(r.event_type) + '</span>'
        + (r.country_iso3 ? '<span class="pill et">' + esc(r.country_iso3) + '</span>' : '')
        + '<h3><a href="' + esc(r.source_url || r.homepage || '#') + '" target="_blank" rel="noopener">' + esc(r.title) + '</a></h3>'
        + '</div>'
        + '<div class="meta"><span>source: <b>' + esc(r.source_name) + '</b></span>'
        + (r.pest_name_raw ? '<span>pest: <b>' + esc(r.pest_name_raw) + '</b></span>' : '')
        + (r.host_name_raw ? '<span>host: <b>' + esc(r.host_name_raw) + '</b></span>' : '')
        + (virus ? '<span>virus:' + virus + '</span>' : '')
        + '<span>revision: ' + num(r.revision) + '</span></div>'
        + (r.summary && r.summary !== r.title ? '<p class="summary">' + esc(r.summary) + '</p>' : '')
        + (also.length ? '<div class="cluster">Also reported by: ' + esc(also.join(' · ')) + '</div>' : '')
        + '</article>';
    }).join('') : '<div class="panel" style="color:#8a99a8">No events match these filters.</div>';

    var end = Math.min(start + PAGE_SIZE, state.view.length);
    $('pginfo').textContent = state.view.length
      ? ('Showing ' + (start + 1).toLocaleString() + '–' + end.toLocaleString() + ' of ' + state.view.length.toLocaleString())
      : 'No rows';
    $('prev').disabled = state.page <= 1;
    $('next').disabled = end >= state.view.length;
  }

  function exportCsv() {
    var cols = ['event_id', 'date', 'tier', 'source_id', 'source_name', 'title', 'pest_name_raw',
      'virus_ictv_name', 'host_name_raw', 'country_iso3', 'event_type', 'status', 'official',
      'source_url', 'summary', 'revision'];
    var lines = [cols.join(',')];
    state.view.forEach(function (r) {
      lines.push(cols.map(function (c) {
        var v = r[c] == null ? '' : String(r[c]);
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

  /* ---------- SPS notifications (WTO ePing layer) ---------- */
  var NPAGE_SIZE = 25;
  var notif = { q: '', type: '', country: '', pv: '', from: '', to: '', plantOnly: true, page: 1, view: [], open: -1 };

  function notifRows() {
    return state.rows.filter(function (r) { return r.category === 'eping_sps'; });
  }

  function notifParse(r) {
    var parts = String(r.title || '').split(' · ');
    return {
      symbol: (parts[0] || '').trim(),
      type: (parts[1] || '').trim(),
      title: parts.slice(2).join(' · ').trim() || (r.title || '')
    };
  }

  function buildNotifications() {
    var all = notifRows();
    var types = uniq(all.map(function (r) { return notifParse(r).type; })).filter(Boolean).sort();
    var members = uniq(all.map(function (r) { return r.country_raw; })).filter(Boolean).sort();
    if ($('ntype')) $('ntype').innerHTML = '<option value="">All types / 全部类型</option>' + types.map(function (t) {
      return '<option value="' + esc(t) + '">' + esc(t) + '</option>';
    }).join('');
    if ($('ncountry')) $('ncountry').innerHTML = '<option value="">All members / 全部通报成员</option>' + members.map(function (c) {
      return '<option value="' + esc(c) + '">' + esc(c) + '</option>';
    }).join('');
    renderNotifications();
  }

  function notifMatchesPlant(r) {
    if (r.virus_ictv_name) return !state.plantSet || state.plantSet.has(r.virus_ictv_name);
    var text = (r.title || '') + ' ' + (r.summary || '');
    if (state.virusRe && state.virusRe.test(text)) return true;
    return /plant|phytosanitary|seed|nursery|tomato|potato|fruit|vegetable/i.test(text);
  }

  function renderNotifications() {
    var rows = notifRows().filter(function (r) {
      var p = notifParse(r);
      if (notif.plantOnly && !notifMatchesPlant(r)) return false;
      if (notif.type && p.type !== notif.type) return false;
      if (notif.country && r.country_raw !== notif.country) return false;
      if (notif.pv) {
        var hitPv = (r.virus_ictv_name && VS.matches(notif.pv, [r.virus_ictv_name]))
          || VS.matches(notif.pv, [r.title, r.summary]);
        if (!hitPv) return false;
      }
      if (notif.q) {
        var hay = [r.title, r.summary, r.pest_name_raw, r.country_raw].join(' ');
        if (hay.toLowerCase().indexOf(notif.q.toLowerCase()) < 0) return false;
      }
      if (notif.from && (r.date || '') < notif.from) return false;
      if (notif.to && (r.date || '') > notif.to) return false;
      return true;
    }).sort(function (a, b) { return (b.date || '').localeCompare(a.date || ''); });

    notif.view = rows;
    renderNotifAnalysis(rows);
    var start = (notif.page - 1) * NPAGE_SIZE;
    var slice = rows.slice(start, start + NPAGE_SIZE);
    $('nbody').innerHTML = slice.length ? slice.map(function (r, i) {
      var p = notifParse(r);
      var idx = start + i;
      var virus = r.virus_ictv_name
        ? '<a href="/virus/' + encodeURIComponent(r.virus_ictv_name) + '">' + esc(r.virus_ictv_name) + '</a>'
        : '—';
      var link = r.source_url
        ? '<a href="' + esc(r.source_url) + '" target="_blank" rel="noopener">official ↗</a>'
        : '—';
      var member = r.country_raw
        ? '<a href="#" data-nmember="' + esc(r.country_raw) + '">' + esc(r.country_raw) + '</a>'
        : '—';
      var main = '<tr class="nrow" data-nidx="' + idx + '"><td style="white-space:nowrap;font-family:monospace;font-size:11px">'
        + (r.source_url ? '<a href="' + esc(r.source_url) + '" target="_blank" rel="noopener">' + esc(p.symbol) + '</a>' : esc(p.symbol)) + '</td>'
        + '<td style="max-width:520px"><a href="#" data-nopen="' + idx + '">' + esc(p.title) + '</a></td>'
        + '<td>' + member + '</td>'
        + '<td style="font-size:11px">' + esc(p.type || '—') + '</td>'
        + '<td style="white-space:nowrap">' + esc(r.date || '—') + '</td>'
        + '<td>' + virus + '</td><td>' + link + '</td></tr>';
      if (notif.open === idx) {
        var ctx = r.virus_ictv_name
          ? '<a href="/alerts/?pv=' + encodeURIComponent(r.virus_ictv_name) + '">all events for this virus ↗</a>'
            + ' · <a href="/control/?virus=' + encodeURIComponent(r.virus_ictv_name) + '">control &amp; detection ↗</a>'
          : '';
        main += '<tr class="ndetail"><td colspan="7" style="background:#f6fafc;border-left:4px solid #2e86c1">'
          + '<div style="font-size:12px;line-height:1.7">'
          + '<div><b>Symbol:</b> ' + esc(p.symbol) + ' · <b>Type:</b> ' + esc(p.type || '—')
          + ' · <b>Member:</b> ' + esc(r.country_raw || '—') + ' · <b>Date:</b> ' + esc(r.date || '—') + '</div>'
          + '<div style="margin-top:6px"><b>Description:</b> ' + esc(r.summary || p.title) + '</div>'
          + (ctx ? '<div style="margin-top:6px">' + ctx + '</div>' : '')
          + '<div style="margin-top:6px"><a href="' + esc(r.source_url || '#') + '" target="_blank" rel="noopener">WTO document ↗</a>'
          + ' · <a href="#" data-nclose="1">close</a></div>'
          + '</div></td></tr>';
      }
      return main;
    }).join('') : '<tr><td colspan="7" style="color:#8a99a8;padding:14px">No notifications match these filters.</td></tr>';

    var end = Math.min(start + NPAGE_SIZE, rows.length);
    $('ninfo').textContent = rows.length ? ('Showing ' + (start + 1) + '–' + end + ' of ' + rows.length.toLocaleString()) : 'No rows';
    $('nprev').disabled = notif.page <= 1;
    $('nnext').disabled = end >= rows.length;

    var all = notifRows();
    var plantN = 0, members = {};
    all.forEach(function (r) {
      if (r.virus_ictv_name && (!state.plantSet || state.plantSet.has(r.virus_ictv_name))) plantN++;
      if (r.country_raw) members[r.country_raw] = 1;
    });
    var dates = all.map(function (r) { return r.date; }).filter(Boolean).sort();
    $('nkpis').innerHTML = [
      ['SPS notifications', all.length],
      ['Plant-virus linked', plantN],
      ['Notifying members', Object.keys(members).length],
      ['Latest', dates.length ? dates[dates.length - 1] : '—']
    ].map(function (it) {
      return '<div class="kpi"><b>' + esc(String(it[1])) + '</b><span>' + esc(it[0]) + '</span></div>';
    }).join('');
  }

  function barRows(items, opts) {
    opts = opts || {};
    if (!items.length) return '<div style="font-size:11px;color:#8a99a8">No data</div>';
    var max = items[0][1] || 1;
    return items.map(function (it) {
      var label = opts.link
        ? '<a href="#" ' + opts.link + '="' + esc(it[0]) + '">' + esc(it[0]) + '</a>'
        : esc(it[0]);
      return '<div class="bar-row"><span class="lbl" title="' + esc(it[0]) + '">' + label + '</span>'
        + '<span class="track"><span class="fill" style="width:' + Math.max(2, Math.round(it[1] / max * 100)) + '%"></span></span>'
        + '<span class="val">' + num(it[1]) + '</span></div>';
    }).join('');
  }

  function renderNotifAnalysis(rows) {
    var years = {}, members = {}, viruses = {}, types = {};
    rows.forEach(function (r) {
      var y = (r.date || '').slice(0, 4);
      if (y) years[y] = (years[y] || 0) + 1;
      if (r.country_raw) members[r.country_raw] = (members[r.country_raw] || 0) + 1;
      var pp = notifParse(r);
      if (pp.type) types[pp.type] = (types[pp.type] || 0) + 1;
      if (r.virus_ictv_name && (!state.plantSet || state.plantSet.has(r.virus_ictv_name))) {
        viruses[r.virus_ictv_name] = (viruses[r.virus_ictv_name] || 0) + 1;
      }
    });
    var ykeys = Object.keys(years).sort();
    if (ykeys.length > 16) ykeys = ykeys.slice(-16);
    $('nyears').innerHTML = barRows(ykeys.map(function (y) { return [y, years[y]]; }));
    $('nmembers').innerHTML = barRows(Object.keys(members).map(function (k) { return [k, members[k]]; })
      .sort(function (a, b) { return b[1] - a[1]; }).slice(0, 10), { link: 'data-nmember' });
    $('nviruses').innerHTML = barRows(Object.keys(viruses).map(function (k) { return [k, viruses[k]]; })
      .sort(function (a, b) { return b[1] - a[1]; }).slice(0, 10), { link: 'data-npv' });
    $('ntypes').innerHTML = barRows(Object.keys(types).map(function (k) { return [k, types[k]]; })
      .sort(function (a, b) { return b[1] - a[1]; }).slice(0, 8));
  }

  function bindNotifications() {
    if (!$('nq')) return;
    $('nq').addEventListener('input', function (e) { notif.q = e.target.value.trim(); notif.page = 1; renderNotifications(); });
    ['ntype', 'ncountry'].forEach(function (id) {
      $(id).addEventListener('change', function (e) { notif[id === 'ntype' ? 'type' : 'country'] = e.target.value; notif.page = 1; renderNotifications(); });
    });
    $('npv').addEventListener('input', function (e) { notif.pv = e.target.value.trim(); notif.page = 1; renderNotifications(); });
    $('nfrom').addEventListener('change', function (e) { notif.from = e.target.value; notif.page = 1; renderNotifications(); });
    $('nto').addEventListener('change', function (e) { notif.to = e.target.value; notif.page = 1; renderNotifications(); });
    $('nplant').addEventListener('change', function (e) { notif.plantOnly = e.target.checked; notif.page = 1; renderNotifications(); });
    $('nreset').addEventListener('click', function () {
      notif = { q: '', type: '', country: '', pv: '', from: '', to: '', plantOnly: true, page: 1, view: [] };
      $('nq').value = ''; $('ntype').value = ''; $('ncountry').value = ''; $('npv').value = '';
      $('nfrom').value = ''; $('nto').value = ''; $('nplant').checked = true;
      renderNotifications();
    });
    $('nanalysis').addEventListener('click', function (e) {
      var t = e.target;
      if (!t || !t.getAttribute) return;
      if (t.getAttribute('data-nmember')) {
        e.preventDefault();
        notif.country = t.getAttribute('data-nmember');
        if ($('ncountry')) $('ncountry').value = notif.country;
        notif.page = 1; renderNotifications();
      } else if (t.getAttribute('data-npv')) {
        e.preventDefault();
        notif.pv = t.getAttribute('data-npv');
        if ($('npv')) $('npv').value = notif.pv;
        notif.page = 1; renderNotifications();
      }
    });
    $('nbody').addEventListener('click', function (e) {
      var t = e.target;
      if (t && t.getAttribute) {
        if (t.getAttribute('data-nopen') !== null) {
          e.preventDefault();
          var i = parseInt(t.getAttribute('data-nopen'), 10);
          notif.open = (notif.open === i ? -1 : i);
          renderNotifications();
          return;
        }
        if (t.getAttribute('data-nmember')) {
          e.preventDefault();
          notif.country = t.getAttribute('data-nmember');
          if ($('ncountry')) $('ncountry').value = notif.country;
          notif.page = 1; renderNotifications();
          return;
        }
        if (t.getAttribute('data-nclose')) { e.preventDefault(); notif.open = -1; renderNotifications(); }
      }
    });
    if ($('ncsv')) $('ncsv').addEventListener('click', function () {
      var cols = ['date', 'title', 'country_raw', 'source_url', 'summary', 'virus_ictv_name'];
      var lines = [cols.join(',')];
      notif.view.forEach(function (r) {
        lines.push(cols.map(function (c) {
          var v = r[c] == null ? '' : String(r[c]);
          var nl = String.fromCharCode(10);
          var needsQuote = v.indexOf('"') >= 0 || v.indexOf(',') >= 0 || v.indexOf(nl) >= 0;
          return needsQuote ? '"' + v.split('"').join('""') + '"' : v;
        }).join(','));
      });
      var blob = new Blob([lines.join(String.fromCharCode(10))], { type: 'text/csv;charset=utf-8' });
      var a = document.createElement('a');
      a.href = URL.createObjectURL(blob);
      a.download = 'sps_notifications_' + new Date().toISOString().slice(0, 10) + '.csv';
      a.click();
      setTimeout(function () { URL.revokeObjectURL(a.href); }, 1000);
    });
    $('nprev').addEventListener('click', function () { if (notif.page > 1) { notif.page--; renderNotifications(); } });
    $('nnext').addEventListener('click', function () { if (notif.page * NPAGE_SIZE < notif.view.length) { notif.page++; renderNotifications(); } });
    buildNotifications();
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

    var jurs = state.regJurs.filter(function (j) { return (j.n_entries || 0) > 0; });
    $('rjur').innerHTML = '<option value="">All jurisdictions / 全部辖区</option>' + jurs.map(function (j) {
      return '<option value="' + esc(j.jurisdiction_id) + '">' + esc(j.jurisdiction_name)
        + ' (' + num(j.n_entries) + ')</option>';
    }).join('');

    var countryList = uniq(Array.from(countries)).sort();
    $('rcountry').innerHTML = '<option value="">All countries / 全部国家</option>'
      + '<option value="EU">EU-27 (EU regulation)</option>'
      + countryList.map(function (c) { return '<option value="' + esc(c) + '">' + esc(c) + '</option>'; }).join('');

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
    if (h === 'reg-coverage') h = 'sources';
    showTab(h === 'regulatory' || h === 'sources' ? h : 'events', false);
  }

  function showTab(name, setHash) {
    if (name !== 'regulatory' && $('regdetail') && !$('regdetail').hidden) closeRegDetail();
    document.querySelectorAll('.tabs .tab').forEach(function (b) {
      b.classList.toggle('on', b.getAttribute('data-tab') === name);
    });
    ['events', 'regulatory', 'sources'].forEach(function (n) {
      var el = $('tab-' + n);
      if (el) el.hidden = n !== name;
    });
    if (setHash) {
      try { history.replaceState(null, '', location.pathname + location.search + (name === 'events' ? '' : '#' + name)); } catch (e) { /* noop */ }
    }
    if (name === 'regulatory') applyReg();
  }

  function bindRegulatory() {
    $('rq').addEventListener('input', function (e) { state.regQ = e.target.value.trim(); state.regQDirty = true; state.regPage = 1; applyReg(); });
    $('rjur').addEventListener('change', function (e) { state.regJur = e.target.value; state.regPage = 1; applyReg(); });
    $('rstatus').addEventListener('change', function (e) { state.regStatus = e.target.value; state.regPage = 1; applyReg(); });
    $('rcountry').addEventListener('change', function (e) { state.regCountry = e.target.value; state.regPage = 1; applyReg(); });
    $('rreset').addEventListener('click', function () {
      state.regQ = state.regJur = state.regStatus = state.regCountry = ''; state.regPage = 1;
      state.regQDirty = false;
      ['rq', 'rjur', 'rstatus', 'rcountry'].forEach(function (id) { $(id).value = ''; });
      applyReg();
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

  function renderReg() {
    var start = (state.regPage - 1) * PAGE_SIZE;
    var slice = state.regView.slice(start, start + PAGE_SIZE);
    $('regtbody').innerHTML = slice.length ? slice.map(function (r) {
      var name = r.virus_ictv_name || r.virus_name_raw;
      var entity = r.virus_ictv_name ? '/virus/' + encodeURIComponent(r.virus_ictv_name) : '';
      var country = (r.applies_to || []).length === 1 ? r.applies_to[0] : 'EU';
      var countryLink = '/country/?iso3=' + encodeURIComponent(country);
      var enrich = [r.family, (r.host_count ? r.host_count + ' hosts' : ''),
        (r.report_country_count ? r.report_country_count + ' countries' : '')].filter(Boolean).join(' · ');
      return '<tr>'
        + '<td class="v"><a href="#regulatory" data-regdetail="' + esc(r.status_id) + '" title="Open QPests-style detail">' + esc(name) + '</a>'
        + (r.virus_ictv_name && r.virus_ictv_name !== r.virus_name_raw
          ? '<div class="reg-src">' + esc(r.virus_name_raw) + '</div>' : '')
        + (enrich ? '<div class="reg-src">' + esc(enrich) + '</div>' : '') + '</td>'
        + '<td>' + esc(r.jurisdiction_name) + '<div class="reg-src">'
        + esc((r.applies_to || []).length > 1 ? 'EU-27' : (r.applies_to || [])[0] || '') + '</div></td>'
        + '<td><span class="st st-' + esc(r.status_group) + '">' + esc(r.status_raw) + '</span></td>'
        + '<td>' + (r.year_added || '—') + '<div class="st f-' + esc(r.freshness) + '">' + esc(r.freshness) + '</div></td>'
        + '<td title="' + esc(r.section) + '">' + esc((r.section || '').slice(0, 40)) + '</td>'
        + '<td><a href="' + esc(r.source_url) + '" target="_blank" rel="noopener">official ↗</a></td>'
        + '<td><a href="#regulatory" data-regdetail="' + esc(r.status_id) + '" title="QPests-style detail: Basic Information → Literature">Details</a>'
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
    ['hosts', 'Host Plants', '寄主植物'],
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

  var ISO3_NAME = {"USA":"United States","CAN":"Canada","MEX":"Mexico","GBR":"United Kingdom","FRA":"France","DEU":"Germany","ITA":"Italy","ESP":"Spain","NLD":"Netherlands","BEL":"Belgium","CHE":"Switzerland","AUT":"Austria","POL":"Poland","PRT":"Portugal","GRC":"Greece","TUR":"Turkey","RUS":"Russia","UKR":"Ukraine","CHN":"China","JPN":"Japan","KOR":"South Korea","IND":"India","AUS":"Australia","NZL":"New Zealand","BRA":"Brazil","ARG":"Argentina","CHL":"Chile","ZAF":"South Africa","KEN":"Kenya","EGY":"Egypt","MAR":"Morocco","ISR":"Israel","SAU":"Saudi Arabia","IRN":"Iran","PAK":"Pakistan","BGD":"Bangladesh","VNM":"Vietnam","THA":"Thailand","IDN":"Indonesia","MYS":"Malaysia","PHL":"Philippines","COL":"Colombia","PER":"Peru","ECU":"Ecuador","URY":"Uruguay","PRY":"Paraguay","BOL":"Bolivia","CRI":"Costa Rica","GTM":"Guatemala","HND":"Honduras","CUB":"Cuba","DOM":"Dominican Republic","CZE":"Czech Republic","SVK":"Slovakia","HUN":"Hungary","ROU":"Romania","BGR":"Bulgaria","HRV":"Croatia","SRB":"Serbia","SVN":"Slovenia","DNK":"Denmark","SWE":"Sweden","NOR":"Norway","FIN":"Finland","IRL":"Ireland","EST":"Estonia","LVA":"Latvia","LTU":"Lithuania","BLR":"Belarus","KAZ":"Kazakhstan","UZB":"Uzbekistan","GEO":"Georgia","ARM":"Armenia","AZE":"Azerbaijan","TUN":"Tunisia","DZA":"Algeria","LBY":"Libya","ETH":"Ethiopia","NGA":"Nigeria","GHA":"Ghana","UGA":"Uganda","TZA":"Tanzania","ZMB":"Zambia","ZWE":"Zimbabwe","MOZ":"Mozambique","MDG":"Madagascar","LKA":"Sri Lanka","NPL":"Nepal","MMR":"Myanmar","KHM":"Cambodia","LAO":"Laos","SGP":"Singapore","TWN":"Taiwan","HKG":"Hong Kong"};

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
      $('rd-entity').href = ent.u;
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
          + '<td><span class="st st-' + esc(r.status_group) + '">' + esc(r.status_raw) + '</span></td>'
          + '<td>' + (r.year_added || '—') + '</td>'
          + '<td>' + esc(r.section || '—') + '</td>'
          + '<td><a href="' + esc(r.source_url) + '" target="_blank" rel="noopener">official ↗</a></td></tr>';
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
      'status_raw', 'status_group', 'year_added', 'section', 'source_url', 'applies_to'];
    var lines = [cols.join(',')];
    state.regView.forEach(function (r) {
      lines.push(cols.map(function (c) {
        var v = r[c] == null ? '' : (Array.isArray(r[c]) ? r[c].join('|') : String(r[c]));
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

  if (window.VirusSearch) VS.load().then(function () { if (state.q) { apply(); render(); applyReg(); } });

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', load);
  else load();
})();
