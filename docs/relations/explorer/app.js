/* Relations Explorer — one assertion table, four entry points.
 *
 * Data contract (docs/relations/work/build_assertions.py):
 *   rows[] = {virus, vector, host, persistence, mechanisms[], routes[],
 *             source, dois[], statuses[], vector_label, title, year, quote, scope}
 *
 * The four anchors are GROUP BY choices over the same filtered rows.  Table,
 * network, Sankey and matrix are projections of that same row set, so the
 * denominator shown in the summary is always the denominator used by the view.
 */
'use strict';
(function () {
  function rxT(en, zh) {
    try { if (window.PVDB_i18n && typeof PVDB_i18n.t === 'function') return PVDB_i18n.t(en, zh); } catch (e) {}
    try { return (localStorage.getItem('pvdb_lang') || 'en') === 'zh' ? zh : en; } catch (e) { return en; }
  }
  var DATA_URL = '../data/relations_assertions.json';
  var INDEX_URL = '../entity_index.json';
  var PAGE_SIZE = 50;
  var ANCHOR_LABEL = { virus: '病毒 Virus', vector: '媒介 Vector', transmission: '传播方式 Transmission', host: '宿主 Host' };
  var LAYER_LABEL = { persistence: '持久性 Persistence', mechanism: '机制 Mechanism', route: '途径 Route' };
  var LAYER_SHORT = { persistence: '持久性', mechanism: '机制', route: '途径' };
  var LAYER_ICON = { persistence: '◐', mechanism: '⚙', route: '↗' };
  var MODE_CLASS = { persistence: 'p', mechanism: 'm', route: 'r' };
  var PERSIST_COLOR = { 'Persistent': '#c62828', 'Semi-persistent': '#ef6c00', 'Non-persistent': '#1565c0' };
  var NODE_COLOR = { virus: '#1f6fa9', vector: '#c62828', host: '#2e7d32', mode: '#e65100' };
  var LABEL_LAYER = {};
  function layerForMode(value) {
    var v = String(value || '').trim();
    if (v.charAt(0) === '"' && v.charAt(v.length - 1) === '"') v = v.slice(1, -1);
    return LABEL_LAYER[norm(v)] || '';
  }
  var MODE_SYNONYMS = {
    'nonpersistent': 'non-persistent', 'semipersistent': 'semi-persistent',
    'noncirculative': 'non-circulative', 'nonpropagative': 'non-propagative',
    'seedborne': 'seed-borne', 'seedtransmitted': 'seed-borne',
    'saptransmissible': 'sap-transmissible', 'saptransmitted': 'sap-transmissible',
    'soilborne': 'soil-borne', 'waterborne': 'water-borne'
  };
  var AXES = ['virus', 'vector', 'host', 'persistence', 'mechanism', 'route'];
  var AXIS_LABEL = {
    virus: 'Virus 病毒', vector: 'Vector 媒介', host: 'Host 宿主',
    persistence: 'Persistence 持久性', mechanism: 'Mechanism 机制', route: 'Route 途径'
  };

  var state = {
    anchor: 'virus',
    virus: '', vector: '', host: '', mode: '',
    persistence: '', mechanism: '', route: '',
    doiOnly: false,
    view: 'table', layer: 'persistence',
    page: 1, sort: 'count', dir: 'desc',
    matrixX: '', matrixY: '',
    sankeyTop: 25, sankeyThird: 'vector'
  };

  var DATA = null, META = {}, ROWS = [];
  var VMETA = {}, EMETA = {}, HMETA = {}, DEFS = {};
  var SLUGS = { host: {}, vector: {} };
  var VIRUS_HAY = new Map(), VECTOR_HAY = new Map(), HOST_HAY = new Map(), MODE_HAY = new Map();
  var filtered = [], groups = [], charts = {}, drawerGroup = null, drawerTrigger = null;

  /* ── utilities ─────────────────────────────────────────────────── */
  function $(id) { return document.getElementById(id); }
  function esc(s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  }
  function fmt(n) { return Number(n || 0).toLocaleString('en-US'); }
  function norm(s) {
    return String(s == null ? '' : s).normalize('NFKD')
      .replace(/[\u0300-\u036f]/g, '').toLowerCase()
      .replace(/[^0-9a-z\u4e00-\u9fff]+/g, ' ').trim();
  }
  function terms(s) {
    // Comma/semicolon/pipe = OR inside one field.  A double-quoted token is
    // an exact-match token (used by tag clicks); unquoted tokens are
    // substring searches, which is what a free-text researcher expects.
    var out = [];
    var re = /"([^"]+)"|([^,;|]+)/g;
    var m;
    while ((m = re.exec(String(s == null ? '' : s))) !== null) {
      if (m[1] != null) out.push('"' + m[1].trim() + '"');
      else if (m[2] != null && m[2].trim()) out.push(m[2].trim());
    }
    return out.filter(Boolean);
  }
  function inc(map, key, n) { if (!map) return; map.set(key, (map.get(key) || 0) + (n == null ? 1 : n)); }
  function topEntries(map, n) {
    return Array.from(map.entries()).sort(function (a, b) {
      return b[1] - a[1] || String(a[0]).localeCompare(String(b[0]));
    }).slice(0, n);
  }
  function topKeys(map, n) { return topEntries(map, n).map(function (x) { return x[0]; }); }
  function truncate(s, n) {
    s = String(s == null ? '' : s);
    return s.length > n ? s.slice(0, n - 1) + '…' : s;
  }
  function debounce(fn, ms) {
    var t = null;
    return function () {
      var args = arguments, self = this;
      clearTimeout(t);
      t = setTimeout(function () { fn.apply(self, args); }, ms);
    };
  }
  function slugify(s) {
    return norm(s).replace(/[^a-z0-9]+/g, '-').replace(/^-+|-+$/g, '') || 'mode';
  }
  function doiUrl(doi) { return 'https://doi.org/' + encodeURI(doi); }
  function modeLabels(row) {
    return [row.persistence].concat(row.mechanisms || [], row.routes || []).filter(Boolean);
  }
  function valuesFor(row, axis) {
    if (axis === 'virus') return row.virus ? [row.virus] : [];
    if (axis === 'vector') return row.vector ? [row.vector] : [];
    if (axis === 'host') return row.host ? [row.host] : [];
    if (axis === 'persistence') return row.persistence ? [row.persistence] : [];
    if (axis === 'mechanism') return (row.mechanisms || []).slice();
    if (axis === 'route') return (row.routes || []).slice();
    return [];
  }
  // One evidence pool: the legacy AI-mined LIT layer stays out of the user
  // interface (it was a separate source scope, not a claim type).  Provenance
  // remains in the JSON for audit, but the UI never asks the user to pick a
  // source.
  function visibleRow(row) { return row.source !== 'LIT'; }

  /* ── load ──────────────────────────────────────────────────────── */
  async function load() {
    var responses = await Promise.all([
      fetch(DATA_URL, { cache: 'no-cache' }).then(function (r) {
        if (!r.ok) throw new Error('HTTP ' + r.status + ' for ' + DATA_URL);
        return r.json();
      }),
      fetch(INDEX_URL, { cache: 'no-cache' }).then(function (r) {
        return r.ok ? r.json() : {};
      }).catch(function () { return {}; })
    ]);
    DATA = responses[0];
    SLUGS = responses[1] || { host: {}, vector: {} };
    META = DATA.meta || {};
    ROWS = DATA.rows || [];
    VMETA = DATA.virus_meta || {};
    EMETA = DATA.vector_meta || {};
    HMETA = DATA.host_meta || {};
    DEFS = META.definitions || {};
    buildHaystacks();
  }

  function buildHaystacks() {
    Object.keys(VMETA).forEach(function (name) {
      var m = VMETA[name] || {};
      VIRUS_HAY.set(name, norm([name, m.ictv].concat(m.aliases || []).join(' ')));
    });
    Object.keys(EMETA).forEach(function (name) {
      var m = EMETA[name] || {};
      VECTOR_HAY.set(name, norm([name, m.order, m.family, m.genus].concat(m.aliases || []).join(' ')));
    });
    Object.keys(HMETA).forEach(function (name) {
      var m = HMETA[name] || {};
      HOST_HAY.set(name, norm([name, m.family, m.category, m.group].concat(m.aliases || []).join(' ')));
    });
    ['persistence', 'mechanism', 'route'].forEach(function (layer) {
      ((META.layers && META.layers[layer]) || []).forEach(function (label) {
        LABEL_LAYER[norm(label)] = layer;
      });
    });
    Object.keys(DEFS).forEach(function (label) {
      var d = DEFS[label] || {};
      MODE_HAY.set(label, norm([label, d.en, d.zh].join(' ')));
    });
    ROWS.forEach(function (r) {
      if (r.virus && !VIRUS_HAY.has(r.virus)) VIRUS_HAY.set(r.virus, norm(r.virus));
      if (r.vector && !VECTOR_HAY.has(r.vector)) VECTOR_HAY.set(r.vector, norm(r.vector));
      if (r.host && !HOST_HAY.has(r.host)) HOST_HAY.set(r.host, norm(r.host));
    });
  }

  /* ── filtering and aggregation ─────────────────────────────────── */
  function entityHits(hay, rowName, terms) {
    if (!terms.length) return true;
    var rn = norm(rowName);
    return terms.some(function (t) {
      var exact = t.charAt(0) === '"' && t.charAt(t.length - 1) === '"';
      var needle = norm(exact ? t.slice(1, -1) : t);
      if (!needle) return false;
      if (exact) return rn === needle;
      return hay.indexOf(needle) >= 0;
    });
  }

  function applyFilters() {
    var vT = terms(state.virus);
    var eT = terms(state.vector);
    var hT = terms(state.host);
    var mT = terms(state.mode);
    filtered = ROWS.filter(function (r) {
      if (!visibleRow(r)) return false;
      if (state.doiOnly && !(r.dois && r.dois.length)) return false;
      if (state.persistence && r.persistence !== state.persistence) return false;
      if (state.mechanism && (r.mechanisms || []).indexOf(state.mechanism) < 0) return false;
      if (state.route && (r.routes || []).indexOf(state.route) < 0) return false;
      if (!entityHits(VIRUS_HAY.get(r.virus) || norm(r.virus), r.virus, vT)) return false;
      if (!entityHits(VECTOR_HAY.get(r.vector) || norm(r.vector), r.vector, eT)) return false;
      if (!entityHits(HOST_HAY.get(r.host) || norm(r.host), r.host, hT)) return false;
      if (mT.length) {
        var labels = modeLabels(r);
        var labelNorms = labels.map(norm);
        var mh = labels.map(function (x) { return MODE_HAY.get(x) || norm(x); }).join(' | ');
        var ok = mT.some(function (t) {
          var exact = t.charAt(0) === '"' && t.charAt(t.length - 1) === '"';
          var needle = norm(exact ? t.slice(1, -1) : t);
          if (!needle) return false;
          if (exact) return labelNorms.indexOf(needle) >= 0;
          needle = norm(MODE_SYNONYMS[needle] || needle);
          // Mode labels are a controlled vocabulary: a full canonical label
          // is exact even when typed unquoted, so "Circulative" does not pull
          // in "Non-circulative".  Partial text remains a substring search.
          if (LABEL_LAYER[needle]) return labelNorms.indexOf(needle) >= 0;
          return mh.indexOf(needle) >= 0;
        });
        if (!ok) return false;
      }
      return true;
    });
  }

  function primaryKeys(row) {
    if (state.anchor === 'virus') return row.virus ? [row.virus] : [];
    if (state.anchor === 'vector') return row.vector ? [row.vector] : [];
    if (state.anchor === 'host') return row.host ? [row.host] : [];
    if (state.layer === 'persistence') return row.persistence ? [row.persistence] : [];
    if (state.layer === 'mechanism') return (row.mechanisms || []).slice();
    return (row.routes || []).slice();
  }

  function buildGroups() {
    var map = new Map();
    filtered.forEach(function (r) {
      primaryKeys(r).forEach(function (key) {
        var g = map.get(key);
        if (!g) {
          g = {
            key: key, n: 0,
            viruses: new Map(), vectors: new Map(), hosts: new Map(),
            p: new Map(), m: new Map(), rt: new Map(),
            dois: new Set()
          };
          map.set(key, g);
        }
        g.n += 1;
        inc(g.viruses, r.virus);
        if (r.vector) inc(g.vectors, r.vector);
        if (r.host) inc(g.hosts, r.host);
        if (r.persistence) inc(g.p, r.persistence);
        (r.mechanisms || []).forEach(function (x) { inc(g.m, x); });
        (r.routes || []).forEach(function (x) { inc(g.rt, x); });
        (r.dois || []).forEach(function (d) { g.dois.add(d); });
      });
    });
    groups = Array.from(map.values());
    sortGroups();
  }

  // Rows behind one aggregated row.  Computed on demand so the drawer and the
  // group export always see the full set, not a display-capped sample.
  function rowsForGroup(g) {
    return filtered.filter(function (r) {
      return primaryKeys(r).indexOf(g.key) >= 0;
    });
  }

  function sortGroups() {
    var dir = state.dir === 'asc' ? 1 : -1;
    groups.sort(function (a, b) {
      if (state.sort === 'name') return a.key.localeCompare(b.key) * dir;
      var av, bv;
      if (state.sort === 'viruses') { av = a.viruses.size; bv = b.viruses.size; }
      else if (state.sort === 'vectors') { av = a.vectors.size; bv = b.vectors.size; }
      else if (state.sort === 'hosts') { av = a.hosts.size; bv = b.hosts.size; }
      else if (state.sort === 'dois') { av = a.dois.size; bv = b.dois.size; }
      else { av = a.n; bv = b.n; }
      if (av !== bv) return (av - bv) * dir;
      return a.key.localeCompare(b.key);
    });
  }

  /* ── summary / counts ──────────────────────────────────────────── */
  function updateAnchorCounts() {
    // Anchor badges follow the active filters; the hero chips describe the
    // whole unified evidence pool.
    var base = filtered;
    var scopeBase = ROWS.filter(visibleRow);
    var viruses = new Set(), vectors = new Set(), hosts = new Set(), activeModes = new Set(), allModes = new Set(), dois = new Set();
    base.forEach(function (r) {
      if (r.virus) viruses.add(r.virus);
      if (r.vector) vectors.add(r.vector);
      if (r.host) hosts.add(r.host);
      modeLabels(r).forEach(function (x) { allModes.add(x); });
      valuesFor(r, state.layer).forEach(function (x) { activeModes.add(x); });
    });
    scopeBase.forEach(function (r) { (r.dois || []).forEach(function (d) { dois.add(d); }); });
    /* 表格视图三层同屏：badge 显示三层合计，而不是单选层的数量。 */
    if (state.anchor === 'transmission' && state.view === 'table') {
      allModes.forEach(function (x) { activeModes.add(x); });
    }
    var counts = { virus: viruses.size, vector: vectors.size, host: hosts.size, transmission: activeModes.size };
    document.querySelectorAll('[data-count]').forEach(function (el) {
      el.textContent = fmt(counts[el.getAttribute('data-count')] || 0);
    });
    var transEl = document.querySelector('[data-count="transmission"]');
    if (transEl) {
      var tableMode = state.anchor === 'transmission' && state.view === 'table';
      transEl.title = tableMode
        ? allModes.size + ' labels across all three layers (three-layer table)'
        : activeModes.size + ' in ' + LAYER_LABEL[state.layer] +
          ' · ' + allModes.size + ' labels across all three layers';
    }
    var scopeViruses = new Set(), scopeVectors = new Set(), scopeHosts = new Set();
    scopeBase.forEach(function (r) {
      if (r.virus) scopeViruses.add(r.virus);
      if (r.vector) scopeVectors.add(r.vector);
      if (r.host) scopeHosts.add(r.host);
    });
    $('heroStats').innerHTML = [
      '<span class="chip"><b>' + fmt(scopeBase.length) + '</b> evidence records</span>',
      '<span class="chip"><b>' + fmt(scopeViruses.size) + '</b> viruses</span>',
      '<span class="chip"><b>' + fmt(scopeVectors.size) + '</b> vectors</span>',
      '<span class="chip"><b>' + fmt(scopeHosts.size) + '</b> hosts</span>',
      '<span class="chip"><b>' + fmt(dois.size) + '</b> DOIs</span>'
    ].join('');
    $('heroStats').title = 'Unified evidence-pool totals; the four anchor cards follow the active filters.';
  }

  function renderSummary() {
    var rows = filtered;
    var viruses = new Set(), vectors = new Set(), hosts = new Set(), dois = new Set();
    var mapped = 0, withMode = 0;
    rows.forEach(function (r) {
      if (r.virus) viruses.add(r.virus);
      if (r.vector) vectors.add(r.vector);
      if (r.host) hosts.add(r.host);
      (r.dois || []).forEach(function (d) { dois.add(d); });
      if (r.persistence || (r.mechanisms || []).length || (r.routes || []).length) withMode += 1;
      if (primaryKeys(r).length) mapped += 1;
    });
    var layerTableMode = state.anchor === 'transmission' && state.view === 'table';
    var anchorTerm = state.anchor === 'transmission'
      ? (layerTableMode ? 'mode-mapped' : state.layer + '-mapped')
      : state.anchor + '-mapped';
    if (layerTableMode) mapped = withMode;
    var cov = rows.length ? Math.round(mapped / rows.length * 100) : 0;
    var modeCov = rows.length ? Math.round(withMode / rows.length * 100) : 0;
    var groupCount = groups.length;
    if (layerTableMode) {
      groupCount = ['persistence', 'mechanism', 'route'].reduce(function (s, l) {
        return s + modeLayerStats(l).length;
      }, 0);
    }
    var groupLabel = state.anchor === 'transmission'
      ? (groupCount === 1 ? 'mode label' : 'mode labels')
      : (groupCount === 1 ? 'group' : 'groups');
    $('summary').innerHTML =
      '<span><b>' + fmt(rows.length) + '</b> evidence records</span>' +
      '<span class="sep">·</span><span><b>' + fmt(viruses.size) + '</b> ' + (viruses.size === 1 ? 'virus' : 'viruses') + '</span>' +
      '<span class="sep">·</span><span><b>' + fmt(vectors.size) + '</b> ' + (vectors.size === 1 ? 'vector' : 'vectors') + '</span>' +
      '<span class="sep">·</span><span><b>' + fmt(hosts.size) + '</b> ' + (hosts.size === 1 ? 'host' : 'hosts') + '</span>' +
      '<span class="sep">·</span><span><b>' + fmt(dois.size) + '</b> DOIs</span>' +
      '<span class="sep">·</span><span><b>' + fmt(groupCount) + '</b> ' + groupLabel + '</span>' +
      '<span class="sep">·</span><span class="cov">' + anchorTerm + ' ' + fmt(mapped) + ' (' + cov + '%)</span>' +
      '<span class="sep">·</span><span class="cov">mode/route coverage ' + modeCov + '%</span>' +
      (state.anchor === 'transmission' && state.mode
        ? '<span class="sep">·</span><span class="warn">mode filter selects records; groups list co-occurring labels</span>'
        : '');
  }

  /* ── table ─────────────────────────────────────────────────────── */
  function tableColumns() {
    var p = { key: 'p', label: '持久性 Persistence', sort: null };
    var m = { key: 'm', label: '机制 Mechanism', sort: null };
    var r = { key: 'r', label: '途径 Route', sort: null };
    var ev = { key: 'ev', label: 'Evidence 证据', sort: 'dois' };
    if (state.anchor === 'transmission') {
      return [
        { key: 'name', label: 'Mode 传播方式', sort: 'name' },
        { key: 'layer', label: 'Layer 层' },
        { key: 'def', label: 'Definition 定义' },
        { key: 'viruses', label: 'Viruses 病毒', sort: 'viruses' },
        { key: 'vectors', label: 'Vectors 媒介', sort: 'vectors' },
        { key: 'hosts', label: 'Hosts 宿主', sort: 'hosts' },
        ev
      ];
    }
    if (state.anchor === 'virus') {
      return [
        { key: 'name', label: 'Virus 病毒', sort: 'name' },
        { key: 'taxon', label: 'Family / genus' },
        { key: 'vectors', label: 'Vectors 媒介', sort: 'vectors' },
        { key: 'hosts', label: 'Hosts 宿主', sort: 'hosts' },
        p, m, r, ev
      ];
    }
    if (state.anchor === 'vector') {
      return [
        { key: 'name', label: 'Vector 媒介', sort: 'name' },
        { key: 'taxon', label: 'Order / family' },
        { key: 'viruses', label: 'Viruses 病毒', sort: 'viruses' },
        { key: 'hosts', label: 'Hosts 宿主', sort: 'hosts' },
        p, m, r, ev
      ];
    }
    return [
      { key: 'name', label: 'Host 宿主', sort: 'name' },
      { key: 'taxon', label: 'Family / crop' },
      { key: 'viruses', label: 'Viruses 病毒', sort: 'viruses' },
      { key: 'vectors', label: 'Vectors 媒介', sort: 'vectors' },
      p, m, r, ev
    ];
  }

  function renderHead() {
    var cols = tableColumns();
    $('mainHead').innerHTML = '<tr>' + cols.map(function (c) {
      if (!c.sort) return '<th>' + esc(c.label) + '</th>';
      var on = state.sort === c.sort;
      return '<th data-sort="' + c.sort + '" tabindex="0" aria-sort="' +
        (on ? (state.dir === 'asc' ? 'ascending' : 'descending') : 'none') + '">' +
        esc(c.label) + (on ? '<span class="arr">' + (state.dir === 'asc' ? '▲' : '▼') + '</span>' : '') +
        '</th>';
    }).join('') + '</tr>';
  }

  function partnerTags(map, cls, max, titleFn, field) {
    if (!map || !map.size) return '<span style="color:#b6c3cf">—</span>';
    var items = topEntries(map, max);
    var html = items.map(function (x) {
      var name = x[0], n = x[1];
      var title = name;
      if (titleFn) {
        var t = titleFn(name);
        if (t) title = title + ' — ' + t;
      }
      var display = name;
      if (cls === 'vec' && EMETA[name] && EMETA[name].level === 'type') {
        display = name + ' · type';
        title = name + ' — type-level vector label (not a species)';
      }
      var filterAttr = field
        ? ' data-filter-field="' + field + '" data-filter-value="' + esc(name) + '"'
        : '';
      return '<span class="rx-tag ' + cls + '"' + filterAttr +
        ' title="' + esc(title + (field ? ' · click to filter' : '')) + '">' +
        esc(display) + ' <b>' + n + '</b></span>';
    }).join(' ');
    if (map.size > max) html += ' <span class="rx-tag more">+' + (map.size - max) + '</span>';
    return html;
  }

  function modeTags(map, cls, max, field) {
    if (!map || !map.size) return '<span style="color:#b6c3cf">—</span>';
    var items = topEntries(map, max);
    var html = items.map(function (x) {
      var filterAttr = field
        ? ' data-filter-field="' + field + '" data-filter-value="' + esc(x[0]) + '"' +
          ' data-def-label="' + esc(x[0]) + '"'
        : '';
      return '<span class="rx-tag ' + cls + '"' + filterAttr +
        ' title="' + esc(x[0] + (field ? ' · click to filter' : '')) + '">' +
        esc(x[0]) + ' <b>' + x[1] + '</b></span>';
    }).join('<br>');
    if (map.size > max) html += '<br><span class="rx-tag more">+' + (map.size - max) + '</span>';
    return html;
  }

  function cell(label, html, cls) {
    return '<td' + (cls ? ' class="' + cls + '"' : '') + ' data-label="' + esc(label) + '">' + html + '</td>';
  }

  function primaryHtml(g) {
    var sub = '';
    if (state.anchor === 'virus') {
      var m = VMETA[g.key] || {};
      sub = [m.family, m.genus].filter(Boolean).join(' · ');
    } else if (state.anchor === 'vector') {
      var e = EMETA[g.key] || {};
      sub = [e.order, e.family].filter(Boolean).join(' · ');
      if (e.level === 'type') sub = (sub ? sub + ' · ' : '') + 'type-level';
      else if (e.level && e.level !== 'species') sub = (sub ? sub + ' · ' : '') + e.level;
    } else if (state.anchor === 'host') {
      var h = HMETA[g.key] || {};
      sub = [h.family, h.category, h.group].filter(Boolean).join(' · ');
    } else {
      sub = LAYER_LABEL[state.layer];
    }
    return '<td class="primary" data-label="' + esc(ANCHOR_LABEL[state.anchor]) + '">' +
      '<span class="name">' + esc(g.key) + '</span>' +
      '<span class="sub">' + esc(sub || '—') + ' · <b>' + fmt(g.n) + '</b> evidence records</span></td>';
  }

  function taxonHtml(g) {
    if (state.anchor === 'virus') {
      var m = VMETA[g.key] || {};
      return esc([m.family, m.genus].filter(Boolean).join(' / ') || '—');
    }
    if (state.anchor === 'vector') {
      var e = EMETA[g.key] || {};
      return esc([e.order, e.family].filter(Boolean).join(' / ') || '—');
    }
    var h = HMETA[g.key] || {};
    return esc([h.family, h.category].filter(Boolean).join(' / ') || '—');
  }

  function evidenceHtml(g) {
    var first = Array.from(g.dois)[0] || '';
    return '<td data-label="Evidence 证据"><div class="rx-ev">' +
      '<span class="n">' + fmt(g.dois.size) + ' DOI</span>' +
      (first ? '<a href="' + esc(doiUrl(first)) + '" target="_blank" rel="noopener">' + esc(truncate(first, 28)) + '</a>' : '<span class="st">no DOI</span>') +
      '<button class="rx-open" type="button" data-open="' + encodeURIComponent(g.key) + '">Evidence →</button>' +
      '</div></td>';
  }

  function rowHtml(g) {
    var cells = [];
    if (state.anchor === 'transmission') {
      var def = (DEFS[g.key] || {}).en || '';
      cells.push(primaryHtml(g));
      cells.push(cell('Layer 层', esc(LAYER_LABEL[state.layer])));
      cells.push(cell('Definition 定义', '<span title="' + esc(def) + '">' + esc(truncate(def, 190)) + '</span>', 'def-cell'));
      cells.push(cell('Viruses 病毒', partnerTags(g.viruses, '', 4, null, 'virus'), 'tags'));
      cells.push(cell('Vectors 媒介', partnerTags(g.vectors, 'vec', 3, null, 'vector'), 'tags'));
      cells.push(cell('Hosts 宿主', partnerTags(g.hosts, 'host', 3, null, 'host'), 'tags'));
      cells.push(evidenceHtml(g));
    } else if (state.anchor === 'virus') {
      cells.push(primaryHtml(g));
      cells.push(cell('Family / genus', taxonHtml(g)));
      cells.push(cell('Vectors 媒介', partnerTags(g.vectors, 'vec', 4, function (name) {
        var e = EMETA[name] || {};
        return [e.order, e.family].filter(Boolean).join(' · ');
      }, 'vector'), 'tags'));
      cells.push(cell('Hosts 宿主', partnerTags(g.hosts, 'host', 4, null, 'host'), 'tags'));
      cells.push(cell('持久性 Persistence', modeTags(g.p, 'p', 1, 'persistence')));
      cells.push(cell('机制 Mechanism', modeTags(g.m, 'm', 2, 'mechanism')));
      cells.push(cell('途径 Route', modeTags(g.rt, 'r', 2, 'route')));
      cells.push(evidenceHtml(g));
    } else if (state.anchor === 'vector') {
      cells.push(primaryHtml(g));
      cells.push(cell('Order / family', taxonHtml(g)));
      cells.push(cell('Viruses 病毒', partnerTags(g.viruses, '', 4, null, 'virus'), 'tags'));
      cells.push(cell('Hosts 宿主', partnerTags(g.hosts, 'host', 4, null, 'host'), 'tags'));
      cells.push(cell('持久性 Persistence', modeTags(g.p, 'p', 1, 'persistence')));
      cells.push(cell('机制 Mechanism', modeTags(g.m, 'm', 2, 'mechanism')));
      cells.push(cell('途径 Route', modeTags(g.rt, 'r', 2, 'route')));
      cells.push(evidenceHtml(g));
    } else {
      cells.push(primaryHtml(g));
      cells.push(cell('Family / crop', taxonHtml(g)));
      cells.push(cell('Viruses 病毒', partnerTags(g.viruses, '', 4, null, 'virus'), 'tags'));
      cells.push(cell('Vectors 媒介', partnerTags(g.vectors, 'vec', 4, null, 'vector'), 'tags'));
      cells.push(cell('持久性 Persistence', modeTags(g.p, 'p', 1, 'persistence')));
      cells.push(cell('机制 Mechanism', modeTags(g.m, 'm', 2, 'mechanism')));
      cells.push(cell('途径 Route', modeTags(g.rt, 'r', 2, 'route')));
      cells.push(evidenceHtml(g));
    }
    return '<tr class="rx-row" data-key="' + encodeURIComponent(g.key) + '">' + cells.join('') + '</tr>';
  }

  /* 2026-11-24: 传播方式入口不再用「分组层」单选 —— 三层同屏，各一块表。
     机制层的标签可共存，所以各标签计数不可相加（label hits ≠ records）。 */
  function modeLayerStats(layer) {
    var labels = (META.layers && META.layers[layer]) || [];
    return labels.map(function (label) {
      var sub = filtered.filter(function (r) { return valuesFor(r, layer).indexOf(label) >= 0; });
      var vs = new Set(), es = new Set(), hs = new Set(), ds = new Set();
      sub.forEach(function (r) {
        if (r.virus) vs.add(r.virus);
        if (r.vector) es.add(r.vector);
        if (r.host) hs.add(r.host);
        (r.dois || []).forEach(function (d) { ds.add(d); });
      });
      return {
        label: label, n: sub.length, v: vs.size, e: es.size, h: hs.size,
        d: ds.size, first: Array.from(ds)[0] || ''
      };
    }).filter(function (x) { return x.n > 0; })
      .sort(function (a, b) { return b.n - a.n || a.label.localeCompare(b.label); });
  }

  function renderLayerTables() {
    var html = ['persistence', 'mechanism', 'route'].map(function (layer) {
      var stats = modeLayerStats(layer);
      var hits = stats.reduce(function (s, x) { return s + x.n; }, 0);
      var body = stats.map(function (x) {
        return '<tr>' +
          '<td><span class="rx-mode-name ' + MODE_CLASS[layer] + '"' +
            ' data-filter-field="' + layer + '" data-filter-value="' + esc(x.label) + '"' +
            ' data-def-label="' + esc(x.label) + '" tabindex="0" role="button">' + esc(x.label) + '</span>' +
            '<a class="rx-mode-link" target="_blank" rel="noopener" title="' + rxT('Entry page · definition & evidence', '词条页 · definition & evidence') + '"' +
            ' href="/relations/mode/' + encodeURIComponent(modeSlug(x.label)) + '/">↗</a></td>' +
          '<td class="num">' + fmt(x.n) + '</td>' +
          '<td class="num">' + fmt(x.v) + '</td>' +
          '<td class="num">' + fmt(x.e) + '</td>' +
          '<td class="num">' + fmt(x.h) + '</td>' +
          '<td><div class="rx-ev"><span class="n">' + fmt(x.d) + ' DOI</span>' +
            (x.first ? '<a href="' + esc(doiUrl(x.first)) + '" target="_blank" rel="noopener">' + esc(truncate(x.first, 26)) + '</a>'
                     : '<span class="st">no DOI</span>') +
          '</div></td></tr>';
      }).join('') || '<tr><td colspan="6"><div class="rx-empty">No records match these filters.</div></td></tr>';
      return '<section class="rx-lay-block"><h3>' + LAYER_ICON[layer] + ' ' + esc(LAYER_LABEL[layer]) +
        ' <span class="n">' + fmt(stats.length) + ' labels · ' + fmt(hits) + ' label hits' +
        (layer === 'mechanism' ? ' (not additive)' : '') + '</span></h3>' +
        '<div class="rx-table-wrap"><table><thead><tr>' +
        '<th>Mode 传播方式</th><th>Records</th><th>Viruses 病毒</th><th>Vectors 媒介</th><th>Hosts 宿主</th><th>Evidence 证据</th>' +
        '</tr></thead><tbody>' + body + '</tbody></table></div></section>';
    }).join('');
    $('layerTables').innerHTML = html;
  }

  function renderTable() {
    var layerMode = state.anchor === 'transmission';
    var lt = $('layerTables'), wrap = $('mainTableWrap');
    if (lt) lt.hidden = !layerMode;
    if (wrap) wrap.hidden = layerMode;
    if (layerMode) { renderLayerTables(); return; }
    renderHead();
    var pages = Math.max(1, Math.ceil(groups.length / PAGE_SIZE));
    if (state.page > pages) state.page = pages;
    var start = (state.page - 1) * PAGE_SIZE;
    var slice = groups.slice(start, start + PAGE_SIZE);
    var tbody = $('mainBody');
    if (!slice.length) {
      tbody.innerHTML = '<tr><td colspan="' + tableColumns().length + '"><div class="rx-empty">' +
        'No evidence records match these filters.<br>Try clearing a filter or broadening your search.' +
        '</div></td></tr>';
    } else {
      tbody.innerHTML = slice.map(rowHtml).join('');
    }
    renderPager(pages, start);
  }

  function renderPager(pages, start) {
    var total = groups.length;
    var range = total ? (fmt(start + 1) + '–' + fmt(Math.min(start + PAGE_SIZE, total)) + ' of ' + fmt(total)) : '0 of 0';
    $('pager').innerHTML =
      '<span>' + range + '</span>' +
      '<button type="button" data-page="1" ' + (state.page <= 1 ? 'disabled' : '') + '>« First</button>' +
      '<button type="button" data-page="' + (state.page - 1) + '" ' + (state.page <= 1 ? 'disabled' : '') + '>‹ Prev</button>' +
      '<span>Page <b>' + state.page + '</b> / ' + fmt(pages) + '</span>' +
      '<button type="button" data-page="' + (state.page + 1) + '" ' + (state.page >= pages ? 'disabled' : '') + '>Next ›</button>' +
      '<button type="button" data-page="' + pages + '" ' + (state.page >= pages ? 'disabled' : '') + '>Last »</button>';
  }

  /* ── chips / definitions / view chrome ─────────────────────────── */
  function renderChips() {
    var chips = [];
    function add(key, label, value) {
      chips.push('<span class="rx-chip"><b>' + esc(label) + '</b> ' + esc(value) +
        '<button type="button" data-clear="' + key + '" aria-label="Remove filter">×</button></span>');
    }
    if (state.virus) add('virus', 'Virus', state.virus);
    if (state.vector) add('vector', 'Vector', state.vector);
    if (state.host) add('host', 'Host', state.host);
    if (state.mode) add('mode', 'Mode', state.mode);
    if (state.persistence) add('persistence', 'Persistence', state.persistence);
    if (state.mechanism) add('mechanism', 'Mechanism', state.mechanism);
    if (state.route) add('route', 'Route', state.route);
    if (state.doiOnly) add('doiOnly', 'DOI only', 'yes');
    $('activeChips').innerHTML = chips.join('') ||
      '<span style="color:#a8b6c4;font-size:11px">No filters — showing the unified evidence pool.</span>';
  }

  /* 2026-11-24: 页尾的 definitions 区块已删除 —— 定义改在词条悬浮卡里显示
     （data-def-label），词条实体页从三层表格的 ↗ 进入。 */
  function modeSlug(label) {
    return String(label).toLowerCase().normalize('NFKD')
      .replace(/[^a-z0-9]+/g, '-').replace(/^-+|-+$/g, '').slice(0, 80) || 'mode';
  }

  /* ── hover 定义卡（2026-11-24）──────────────────────────────────
   * 传播方式的定义不再只躺在页尾：任何带 data-def-label 的词条
   * （三层同屏表里的 Mode 名、其它入口表格里的 p/m/r 标签）悬浮即显示
   * 英文定义 + 中文定义 + 当前筛选下的记录数；点击词条本身仍是筛选。 */
  var defPop = null;
  function ensureDefPop() {
    if (defPop) return defPop;
    defPop = document.createElement('div');
    defPop.className = 'rx-defpop';
    document.body.appendChild(defPop);
    return defPop;
  }
  function showDefPop(el) {
    var label = el.getAttribute('data-def-label');
    var d = DEFS[label] || {};
    if (!d.en && !d.zh) return;
    var n = 0;
    filtered.forEach(function (r) { if (modeLabels(r).indexOf(label) >= 0) n += 1; });
    var pop = ensureDefPop();
    pop.innerHTML = '<b>' + esc(label) +
      ' <span style="font-weight:400;color:#8a99a8">' + esc(LAYER_SHORT[layerForMode(label)] || '') + '</span></b>' +
      '<div>' + esc(d.en || '') + '</div>' +
      '<div class="zh">' + esc(d.zh || '') + '</div>' +
      '<div class="n">' + fmt(n) + ' rows · click to filter</div>';
    pop.style.display = 'block';
    var r = el.getBoundingClientRect();
    var w = pop.offsetWidth, h = pop.offsetHeight;
    var left = Math.min(Math.max(8, r.left), Math.max(8, window.innerWidth - w - 8));
    var top = r.bottom + 8;
    if (top + h > window.innerHeight - 8) top = Math.max(8, r.top - h - 8);
    pop.style.left = left + 'px';
    pop.style.top = top + 'px';
  }
  function hideDefPop() { if (defPop) defPop.style.display = 'none'; }
  document.addEventListener('mouseover', function (e) {
    var el = e.target.closest && e.target.closest('[data-def-label]');
    if (el) showDefPop(el); else hideDefPop();
  });
  document.addEventListener('focusin', function (e) {
    var el = e.target.closest && e.target.closest('[data-def-label]');
    if (el) showDefPop(el); else hideDefPop();
  });
  document.addEventListener('scroll', hideDefPop, true);
  window.addEventListener('resize', hideDefPop);

  function updateViewChrome() {
    ['table', 'network', 'sankey', 'matrix'].forEach(function (view) {
      $('view' + view.charAt(0).toUpperCase() + view.slice(1)).hidden = state.view !== view;
    });
    document.querySelectorAll('#viewTabs button').forEach(function (b) {
      var on = b.getAttribute('data-view') === state.view;
      b.classList.toggle('on', on);
      b.setAttribute('aria-selected', on ? 'true' : 'false');
    });
    /* 表格视图三层同屏，不需要再选分组层；网络/桑基/矩阵仍按一层着色。 */
    $('layerBar').hidden = state.anchor !== 'transmission' || state.view === 'table';
    document.querySelectorAll('#layerBar button').forEach(function (b) {
      b.classList.toggle('on', b.getAttribute('data-layer') === state.layer);
    });
    $('btnFit').hidden = state.view === 'table';
    var hints = {
      table: state.anchor === 'transmission'
        ? 'Three layers shown together: persistence, mechanism and route. Click a mode name to filter; hover it for the definition; ↗ opens its detail page. Mechanism label counts are not additive.'
        : 'Click a row for its evidence table. Sort by clicking a column header. Tag numbers are evidence records carrying that partner/label.',
      network: 'Node size = evidence records. Edge colour: red = persistent, orange = semi-persistent, blue = non-persistent, green = virus–host. Click a node to filter.',
      sankey: 'Bands are record paths; the second column link is the bookkeeping continuation of the same record, not a direct vector–host claim.',
      matrix: 'Cell = evidence records for the selected pair. Click a cell to apply both values as filters.'
    };
    $('viewHint').textContent = hints[state.view] || '';
  }

  /* ── charts ────────────────────────────────────────────────────── */
  function ensureChart(id) {
    var el = $(id);
    if (!charts[id]) {
      charts[id] = echarts.init(el, null, { renderer: 'canvas' });
    } else {
      charts[id].resize();
    }
    return charts[id];
  }
  function emptyChart(chart, text) {
    chart.clear();
    chart.setOption({
      graphic: {
        type: 'text', left: 'center', top: 'middle',
        style: { text: text, fill: '#8a99a8', fontSize: 13 }
      }
    });
  }
  function shortName(name, n) {
    return truncate(String(name || ''), n || 22);
  }

  function renderNetwork() {
    var chart = ensureChart('networkChart');
    var note = $('networkNote');
    if (!filtered.length) {
      emptyChart(chart, 'No evidence records match these filters.');
      note.textContent = '';
      return;
    }
    if (state.anchor === 'transmission') {
      renderModeNetwork(chart, note);
      return;
    }
    var vCount = new Map(), eCount = new Map(), hCount = new Map();
    filtered.forEach(function (r) {
      if (r.virus) inc(vCount, r.virus);
      if (r.vector) inc(eCount, r.vector);
      if (r.host) inc(hCount, r.host);
    });
    var vTop = new Set(topKeys(vCount, 55));
    var eTop = new Set(topKeys(eCount, 55));
    var hTop = new Set(topKeys(hCount, 55));
    var nodes = [], nodeMap = new Map();
    function addNode(id, name, ntype, count) {
      if (nodeMap.has(id)) return nodeMap.get(id);
      var top = Array.from(nodeMap.values()).length < 500;
      var node = {
        id: id, name: name, ntype: ntype, value: count,
        category: ntype === 'virus' ? 0 : ntype === 'vector' ? 1 : 2,
        symbolSize: 8 + Math.min(24, Math.log2(count + 1) * 4),
        label: { show: false, formatter: shortName(name, 20), fontSize: 10, color: '#40566b', position: 'right' }
      };
      nodeMap.set(id, node);
      nodes.push(node);
      return node;
    }
    topEntries(vCount, 55).forEach(function (x) { addNode('v:' + x[0], x[0], 'virus', x[1]); });
    topEntries(eCount, 55).forEach(function (x) { addNode('e:' + x[0], x[0], 'vector', x[1]); });
    topEntries(hCount, 55).forEach(function (x) { addNode('h:' + x[0], x[0], 'host', x[1]); });
    // label only the most connected nodes; the rest are readable on hover
    nodes.slice().sort(function (a, b) { return b.value - a.value; }).slice(0, 30).forEach(function (n) {
      n.label.show = true;
    });
    var edges = new Map();
    function addEdge(source, target, row, isHostEdge) {
      var key = source + '||' + target;
      var e = edges.get(key);
      if (!e) {
        e = { source: source, target: target, value: 0, p: new Map(), dois: new Set(), isHostEdge: isHostEdge };
        edges.set(key, e);
      }
      e.value += 1;
      if (row.persistence) inc(e.p, row.persistence);
      (row.dois || []).forEach(function (d) { e.dois.add(d); });
    }
    filtered.forEach(function (r) {
      if (!vTop.has(r.virus)) return;
      var vid = 'v:' + r.virus;
      if (r.vector && eTop.has(r.vector)) addEdge(vid, 'e:' + r.vector, r, false);
      if (r.host && hTop.has(r.host)) addEdge(vid, 'h:' + r.host, r, true);
    });
    var links = Array.from(edges.values()).map(function (e) {
      var dom = topEntries(e.p, 1)[0];
      var color = e.isHostEdge ? '#8bc34a' : (dom ? (PERSIST_COLOR[dom[0]] || '#90a4ae') : '#90a4ae');
      return {
        source: e.source, target: e.target, value: e.value,
        lineStyle: {
          color: color,
          width: 0.8 + Math.min(4, Math.log2(e.value + 1) * 0.9),
          opacity: e.isHostEdge ? 0.35 : 0.62,
          curveness: 0.08
        },
        info: { n: e.value, dominant: dom ? dom[0] : '', dois: Array.from(e.dois).slice(0, 2), hostEdge: e.isHostEdge }
      };
    });
    if (!nodes.length) {
      emptyChart(chart, 'No vector- or host-linked evidence records in this selection.');
      note.textContent = 'No vector- or host-linked records in this selection. Virus-level evidence without a vector/host is table-only.';
      return;
    }
    if (!links.length) {
      emptyChart(chart, 'Entities match, but no vector/host edge survives the current filters.');
      note.textContent = 'Try clearing the vector/host filter.';
      return;
    }
    chart.clear();
    chart.setOption({
      animationDuration: 450,
      tooltip: {
        trigger: 'item',
        formatter: function (p) {
          if (p.dataType === 'edge') {
            var a = nodeMap.get(p.data.source), b = nodeMap.get(p.data.target);
            var info = p.data.info || {};
            var extra = info.hostEdge
              ? 'virus–host co-record'
              : 'virus–vector' + (info.dominant ? ' · ' + info.dominant : '');
            var dois = (info.dois || []).map(function (d) {
              return '<br><span style="font-size:10px;color:#8a99a8">' + esc(d) + '</span>';
            }).join('');
            return '<b>' + esc(a ? a.name : p.data.source) + ' — ' + esc(b ? b.name : p.data.target) + '</b><br>' +
              info.n + ' records<br><span style="color:#8a99a8">' + esc(extra) + '</span>' + dois;
          }
          var d = p.data || {};
          return '<b>' + esc(d.name || p.name) + '</b><br>' + (d.ntype || '') + ' · ' + fmt(d.value) + ' records';
        }
      },
      legend: [{
        data: ['Virus 病毒', 'Vector 媒介', 'Host 宿主'],
        bottom: 0, icon: 'circle', itemWidth: 9, itemHeight: 9, textStyle: { fontSize: 11, color: '#5d6b7a' }
      }],
      series: [{
        type: 'graph', layout: 'force', roam: true, draggable: true,
        data: nodes, links: links,
        categories: [
          { name: 'Virus 病毒', itemStyle: { color: NODE_COLOR.virus } },
          { name: 'Vector 媒介', itemStyle: { color: NODE_COLOR.vector } },
          { name: 'Host 宿主', itemStyle: { color: NODE_COLOR.host } }
        ],
        force: { repulsion: 160, edgeLength: [55, 160], gravity: 0.06 },
        labelLayout: { hideOverlap: true, moveOverlap: 'shiftY' },
        emphasis: { focus: 'adjacency', lineStyle: { width: 3 } },
        itemStyle: { borderColor: '#fff', borderWidth: 1 }
      }]
    }, true);
    chart.off('click');
    chart.on('click', function (p) {
      if (p.dataType !== 'node' || !p.data) return;
      var d = p.data;
      if (d.ntype === 'virus') state.virus = d.name;
      else if (d.ntype === 'vector') state.vector = d.name;
      else if (d.ntype === 'host') state.host = d.name;
      state.page = 1;
      syncInputs();
      render({ push: true });
    });
    note.textContent = 'Showing top 55 viruses / vectors / hosts by record count (nodes: ' + nodes.length +
      ', edges: ' + links.length + '). Node colour: blue = virus, red = vector, green = host. ' +
      'Narrow a filter or search to see the full ego network. Host edges are virus–host co-records, not vector–host contact.';
  }

  function renderModeNetwork(chart, note) {
    var mCount = new Map(), vCount = new Map();
    var pairs = new Map();
    filtered.forEach(function (r) {
      var modes = valuesFor(r, state.layer);
      if (!r.virus || !modes.length) return;
      modes.forEach(function (mode) {
        inc(mCount, mode);
        inc(vCount, r.virus);
        var key = mode + '||' + r.virus;
        var p = pairs.get(key);
        if (!p) { p = { mode: mode, virus: r.virus, n: 0, dois: new Set() }; pairs.set(key, p); }
        p.n += 1;
        (r.dois || []).forEach(function (d) { p.dois.add(d); });
      });
    });
    var modesTop = topKeys(mCount, 30), virusesTop = new Set(topKeys(vCount, 70));
    var nodes = [], nodeMap = new Map();
    modesTop.forEach(function (m) {
      nodeMap.set('m:' + m, {
        id: 'm:' + m, name: m, ntype: 'mode', value: mCount.get(m) || 0,
        category: 0, symbolSize: 12 + Math.min(22, Math.log2((mCount.get(m) || 1) + 1) * 4),
        label: { show: true, formatter: shortName(m, 24), fontSize: 10, color: '#40566b', position: 'right' }
      });
      nodes.push(nodeMap.get('m:' + m));
    });
    virusesTop.forEach(function (v) {
      nodeMap.set('v:' + v, {
        id: 'v:' + v, name: v, ntype: 'virus', value: vCount.get(v) || 0,
        category: 1, symbolSize: 7 + Math.min(18, Math.log2((vCount.get(v) || 1) + 1) * 3.2),
        label: { show: (vCount.get(v) || 0) >= 3, formatter: shortName(v, 20), fontSize: 9, color: '#40566b', position: 'right' }
      });
      nodes.push(nodeMap.get('v:' + v));
    });
    var links = [];
    pairs.forEach(function (p) {
      if (modesTop.indexOf(p.mode) < 0 || !virusesTop.has(p.virus)) return;
      links.push({
        source: 'm:' + p.mode, target: 'v:' + p.virus, value: p.n,
        lineStyle: { color: state.layer === 'mechanism' ? '#8e5bb5' : state.layer === 'route' ? '#5c9c61' : '#5b8fc9', opacity: 0.5, width: 0.8 + Math.log2(p.n + 1) },
        info: { n: p.n, dois: Array.from(p.dois).slice(0, 2) }
      });
    });
    if (!nodes.length || !links.length) {
      emptyChart(chart, 'No mode-labelled evidence records in this selection.');
      note.textContent = 'The active layer (' + LAYER_LABEL[state.layer] + ') has no labels in the filtered rows. Try another layer or clear a filter.';
      return;
    }
    chart.clear();
    chart.setOption({
      tooltip: {
        trigger: 'item',
        formatter: function (p) {
          if (p.dataType === 'edge') {
            var a = nodeMap.get(p.data.source), b = nodeMap.get(p.data.target);
            var info = p.data.info || {};
            return '<b>' + esc(a ? a.name : '') + ' → ' + esc(b ? b.name : '') + '</b><br>' +
              (info.n || p.value) + ' records';
          }
          return '<b>' + esc(p.data.name) + '</b><br>' + (p.data.ntype === 'mode' ? 'mode label' : 'virus') +
            ' · ' + fmt(p.data.value) + ' records';
        }
      },
      legend: [{ data: ['Mode 传播方式', 'Virus 病毒'], bottom: 0, icon: 'circle', itemWidth: 9, itemHeight: 9, textStyle: { fontSize: 11 } }],
      series: [{
        type: 'graph', layout: 'force', roam: true, draggable: true,
        data: nodes, links: links,
        categories: [
          { name: 'Mode 传播方式', itemStyle: { color: NODE_COLOR.mode } },
          { name: 'Virus 病毒', itemStyle: { color: NODE_COLOR.virus } }
        ],
        force: { repulsion: 170, edgeLength: [65, 170], gravity: 0.06 },
        labelLayout: { hideOverlap: true, moveOverlap: 'shiftY' },
        emphasis: { focus: 'adjacency' },
        itemStyle: { borderColor: '#fff', borderWidth: 1 }
      }]
    }, true);
    chart.off('click');
    chart.on('click', function (p) {
      if (p.dataType !== 'node' || !p.data) return;
      if (p.data.ntype === 'mode') state.mode = p.data.name;
      else if (p.data.ntype === 'virus') state.virus = p.data.name;
      state.page = 1;
      syncInputs();
      render({ push: true });
    });
    note.textContent = 'Mode–virus co-occurrence for the active layer (' + LAYER_LABEL[state.layer] +
      '). A virus with two mechanisms appears beside both. Vector and host partners stay in the table and evidence drawer.';
  }

  function renderSankeyControls() {
    var extra = '';
    if (state.anchor === 'transmission' && state.layer !== 'route') {
      extra = '<label>Third column 第三列 <select id="sankeyThird">' +
        '<option value="vector"' + (state.sankeyThird === 'vector' ? ' selected' : '') + '>Vector 媒介</option>' +
        '<option value="host"' + (state.sankeyThird === 'host' ? ' selected' : '') + '>Host 宿主</option>' +
        '</select></label>';
    }
    $('sankeyControls').innerHTML =
      '<label>Top per column 每列上限 <select id="sankeyTop">' +
      [10, 15, 25, 40, 60].map(function (n) {
        return '<option value="' + n + '"' + (state.sankeyTop === n ? ' selected' : '') + '>' + n + '</option>';
      }).join('') + '</select></label>' + extra +
      '<span style="color:#8a99a8">Rows missing any stage are omitted from this view; the table keeps them.</span>';
    var topSel = $('sankeyTop');
    if (topSel) topSel.addEventListener('change', function () {
      state.sankeyTop = parseInt(topSel.value, 10) || 25;
      render();
    });
    var thirdSel = $('sankeyThird');
    if (thirdSel) thirdSel.addEventListener('change', function () {
      state.sankeyThird = thirdSel.value === 'host' ? 'host' : 'vector';
      render();
    });
  }

  function renderSankey() {
    var chart = ensureChart('sankeyChart');
    renderSankeyControls();
    var note = $('sankeyNote');
    if (!filtered.length) {
      emptyChart(chart, 'No evidence records match these filters.');
      note.textContent = '';
      return;
    }
    var stages;
    if (state.anchor === 'virus') stages = ['virus', 'vector', 'host'];
    else if (state.anchor === 'vector') stages = ['vector', 'virus', 'host'];
    else if (state.anchor === 'host') stages = ['host', 'virus', 'vector'];
    else if (state.layer === 'route') stages = ['route', 'virus'];
    else stages = [state.layer, 'virus', state.sankeyThird];

    var links0 = new Map();
    var nodeWeight = stages.map(function () { return new Map(); });
    var skipped = 0, pathCount = 0;
    filtered.forEach(function (r) {
      var vals = stages.map(function (s) { return valuesFor(r, s); });
      if (vals.some(function (v) { return !v.length; })) { skipped += 1; return; }
      if (stages.length === 2) {
        // Route labels are virus-level: a route → virus Sankey is the only
        // honest two-stage view; there is no vector/host stage to draw.
        vals[0].forEach(function (a) {
          vals[1].forEach(function (b) {
            pathCount += 1;
            inc(nodeWeight[0], a); inc(nodeWeight[1], b);
            addSankeyLink(links0, 0, a, b, r);
          });
        });
        return;
      }
      vals[0].forEach(function (a) {
        vals[1].forEach(function (b) {
          vals[2].forEach(function (c) {
            pathCount += 1;
            inc(nodeWeight[0], a); inc(nodeWeight[1], b); inc(nodeWeight[2], c);
            addSankeyLink(links0, 0, a, b, r);
            addSankeyLink(links0, 1, b, c, r);
          });
        });
      });
    });
    function addSankeyLink(store, stage, a, b, r) {
      var key = stage + '||' + a + '||' + b;
      var l = store.get(key);
      if (!l) { l = { stage: stage, a: a, b: b, value: 0, p: new Map(), dois: new Set() }; store.set(key, l); }
      l.value += 1;
      if (r.persistence) inc(l.p, r.persistence);
      (r.dois || []).forEach(function (d) { l.dois.add(d); });
    }
    var keep = nodeWeight.map(function (m) { return new Set(topKeys(m, state.sankeyTop)); });
    var keptLinks = [], omitted = 0;
    links0.forEach(function (l) {
      if (!keep[l.stage].has(l.a) || !keep[l.stage + 1].has(l.b)) { omitted += 1; return; }
      keptLinks.push(l);
    });
    if (!keptLinks.length) {
      emptyChart(chart, 'No complete paths for this view.\nTry increasing “Top per column”, clearing a filter, or using the table.');
      note.textContent = '';
      return;
    }
    // Assign unique node ids per stage; labels stay human-readable.
    var nodes = [], seen = new Set();
    function nodeId(stage, name) { return stage + '|' + name; }
    keep.forEach(function (set, stage) {
      set.forEach(function (name) {
        var id = nodeId(stage, name);
        if (seen.has(id)) return;
        seen.add(id);
        nodes.push({
          name: id,
          label: {
            formatter: shortName(name, 26),
            position: stage === 0 ? 'left' : 'right',
            fontSize: 10,
            color: '#40566b'
          }
        });
      });
    });
    function axisOf(stage) { return stages[stage]; }
    function linkColor(l) {
      var s0 = axisOf(l.stage), s1 = axisOf(l.stage + 1);
      // Transmission anchor: only the mode → virus leg is the layer leg.
      // The virus → vector/host leg below keeps the normal palette.
      if (state.anchor === 'transmission' && l.stage === 0) {
        if (state.layer === 'persistence') return PERSIST_COLOR[l.a] || '#90a4ae';
        if (state.layer === 'mechanism') return '#8e5bb5';
        return '#5c9c61';
      }
      if (state.anchor === 'transmission' && state.layer === 'route') return '#5c9c61';
      if ((s0 === 'virus' && s1 === 'vector') || (s0 === 'vector' && s1 === 'virus')) {
        var dom = topEntries(l.p, 1)[0];
        return dom ? (PERSIST_COLOR[dom[0]] || '#90a4ae') : '#90a4ae';
      }
      if ((s0 === 'virus' && s1 === 'host') || (s0 === 'host' && s1 === 'virus')) return '#b7cfae';
      return '#a9bccb';
    }
    var links = keptLinks.map(function (l) {
      return {
        source: nodeId(l.stage, l.a), target: nodeId(l.stage + 1, l.b), value: l.value,
        lineStyle: { color: linkColor(l), opacity: 0.55, curveness: 0.5, type: l.stage === 1 ? 'dashed' : 'solid' },
        info: { n: l.value, dois: Array.from(l.dois).slice(0, 2), stage: l.stage }
      };
    });
    chart.clear();
    chart.setOption({
      tooltip: {
        trigger: 'item',
        formatter: function (p) {
          if (p.dataType === 'edge') {
            var a = p.data.source.split('|').slice(1).join('|');
            var b = p.data.target.split('|').slice(1).join('|');
            var info = p.data.info || {};
            var label = info.stage === 0 ? 'first link' : 'continuation link';
            return '<b>' + esc(a) + ' → ' + esc(b) + '</b><br>' +
              (info.n || p.value) + ' paths<br><span style="color:#8a99a8">' + label + '</span>';
          }
          var name = p.data.name.split('|').slice(1).join('|');
          return '<b>' + esc(name) + '</b><br>' +
            esc(stages[parseInt(p.data.name.split('|')[0], 10)] || '') + ' · ' + fmt(p.value) + ' paths';
        }
      },
      graphic: stages.length === 3 ? [{
        type: 'text', left: 'center', bottom: 2,
        style: { text: 'Paths are virus–vector–host co-records; dashed legs are NOT vector→host contact.', fill: '#8a99a8', fontSize: 10 }
      }] : [],
      series: [{
        type: 'sankey',
        left: 150, right: 180, top: 18, bottom: 30,
        nodeAlign: 'justify',
        nodeGap: 8,
        nodeWidth: 10,
        draggable: true,
        emphasis: { focus: 'adjacency' },
        data: nodes,
        links: links,
        lineStyle: { color: 'source', opacity: 0.55, curveness: 0.5 },
        label: { color: '#40566b', fontSize: 10 }
      }]
    }, true);
    note.textContent = 'Top ' + state.sankeyTop + ' nodes per column; ' + fmt(omitted) +
      ' low-frequency links hidden. ' + fmt(skipped) + ' records lack a required stage and are not drawn. ' +
      (state.anchor === 'transmission' && state.layer === 'route'
        ? 'Route labels are virus-level: this is a two-stage route → virus view; the data has no vector/host stage for this layer.'
        : (state.anchor === 'transmission'
          ? 'Mode → virus legs use the active-layer colour; virus → vector/host legs keep the persistence palette.'
          : 'Link colour follows persistence for virus–vector legs (red persistent / orange semi / blue non-persistent); ' +
            'green-grey legs are virus–host.'));
  }

  function renderMatrixControls() {
    if (!state.matrixX || !state.matrixY) {
      var d = defaultAxes();
      state.matrixX = d[0]; state.matrixY = d[1];
    }
    function options(selected) {
      return AXES.map(function (a) {
        return '<option value="' + a + '"' + (a === selected ? ' selected' : '') + '>' + esc(AXIS_LABEL[a]) + '</option>';
      }).join('');
    }
    $('matrixControls').innerHTML =
      '<label>X axis <select id="mx">' + options(state.matrixX) + '</select></label>' +
      '<label>Y axis <select id="my">' + options(state.matrixY) + '</select></label>' +
      '<button class="rx-btn ghost" id="mswap" type="button">⇄ Swap</button>' +
      '<span style="color:#8a99a8">Top 22 categories per axis; click a cell to filter both axes.</span>';
    $('mx').addEventListener('change', function (e) { state.matrixX = e.target.value; render(); });
    $('my').addEventListener('change', function (e) { state.matrixY = e.target.value; render(); });
    $('mswap').addEventListener('click', function () {
      var t = state.matrixX; state.matrixX = state.matrixY; state.matrixY = t;
      render();
    });
  }

  function defaultAxes() {
    if (state.anchor === 'vector') return ['virus', 'host'];
    if (state.anchor === 'host') return ['virus', 'vector'];
    if (state.anchor === 'transmission') {
      return state.layer === 'route' ? ['route', 'virus'] : ['virus', 'vector'];
    }
    return ['vector', 'host'];
  }

  function renderMatrix() {
    var chart = ensureChart('matrixChart');
    renderMatrixControls();
    var note = $('matrixNote');
    if (!filtered.length) {
      emptyChart(chart, 'No evidence records match these filters.');
      note.textContent = '';
      return;
    }
    var xAxis = state.matrixX, yAxis = state.matrixY;
    var xCount = new Map(), yCount = new Map();
    var cells = new Map();
    filtered.forEach(function (r) {
      var xs = valuesFor(r, xAxis), ys = valuesFor(r, yAxis);
      xs.forEach(function (x) { inc(xCount, x); });
      ys.forEach(function (y) { inc(yCount, y); });
      xs.forEach(function (x) {
        ys.forEach(function (y) {
          var k = x + '\u0001' + y;
          inc(cells, k);
        });
      });
    });
    var xVals = topKeys(xCount, 22), yVals = topKeys(yCount, 22);
    var xIdx = new Map(), yIdx = new Map();
    xVals.forEach(function (v, i) { xIdx.set(v, i); });
    yVals.forEach(function (v, i) { yIdx.set(v, i); });
    var data = [], max = 0;
    cells.forEach(function (n, k) {
      var parts = k.split('\u0001');
      if (!xIdx.has(parts[0]) || !yIdx.has(parts[1])) return;
      data.push([xIdx.get(parts[0]), yIdx.get(parts[1]), n]);
      if (n > max) max = n;
    });
    if (!data.length) {
      emptyChart(chart, 'No cells for this axis pair.');
      note.textContent = '';
      return;
    }
    chart.clear();
    chart.setOption({
      animationDuration: 350,
      grid: { left: 130, right: 32, top: 24, bottom: 112 },
      tooltip: {
        formatter: function (p) {
          return '<b>' + esc(yVals[p.data[1]]) + ' × ' + esc(xVals[p.data[0]]) + '</b><br>' +
            fmt(p.data[2]) + ' records';
        }
      },
      xAxis: {
        type: 'category', data: xVals, splitArea: { show: true },
        axisLabel: { rotate: 35, fontSize: 10, interval: 0, formatter: function (v) { return shortName(v, 18); } },
        axisLine: { lineStyle: { color: '#cfdae4' } }
      },
      yAxis: {
        type: 'category', data: yVals, inverse: true, splitArea: { show: true },
        axisLabel: { fontSize: 10, interval: 0, formatter: function (v) { return shortName(v, 22); } },
        axisLine: { lineStyle: { color: '#cfdae4' } }
      },
      visualMap: {
        min: 0, max: max || 1, calculable: true, orient: 'horizontal',
        left: 'center', bottom: 6, itemWidth: 12, itemHeight: 100,
        inRange: { color: ['#eef5fa', '#9dc3dd', '#1f6fa9', '#0d3b56'] },
        textStyle: { fontSize: 10, color: '#5d6b7a' }
      },
      series: [{
        type: 'heatmap', data: data,
        label: { show: false },
        emphasis: { itemStyle: { borderColor: '#17324a', borderWidth: 1 } },
        itemStyle: { borderColor: '#fff', borderWidth: 0.5 }
      }]
    }, true);
    chart.off('click');
    chart.on('click', function (p) {
      if (!p.data) return;
      applyAxisFilter(xAxis, xVals[p.data[0]]);
      applyAxisFilter(yAxis, yVals[p.data[1]]);
      state.view = 'table';
      state.page = 1;
      syncInputs();
      render({ push: true });
    });
    note.textContent = 'X: ' + AXIS_LABEL[xAxis] + ' · Y: ' + AXIS_LABEL[yAxis] +
      ' · top 22 categories per axis. Cell = evidence records; a row with several mechanisms/routes contributes to each label. ' +
      (xAxis === 'vector' && yAxis === 'host' || xAxis === 'host' && yAxis === 'vector'
        ? 'A vector×host cell is a virus co-record, NOT evidence that the vector feeds on that host. '
        : '') +
      'Click a cell to apply both values as filters.';
  }

  function applyAxisFilter(axis, value) {
    if (axis === 'virus' || axis === 'vector' || axis === 'host') state[axis] = value;
    else if (axis === 'persistence') state.persistence = value;
    else if (axis === 'mechanism') state.mechanism = value;
    else if (axis === 'route') state.route = value;
  }

  /* ── evidence drawer ───────────────────────────────────────────── */
  function entityLink(name, kind) {
    if (kind === 'virus') return '/viruspage/?q=' + encodeURIComponent(name);
    var slug = (SLUGS[kind] || {})[name];
    if (!slug) {
      var lower = name.toLowerCase();
      Object.keys(SLUGS[kind] || {}).some(function (k) {
        if (k.toLowerCase() === lower) { slug = SLUGS[kind][k]; return true; }
        return false;
      });
    }
    return slug ? '/relations/' + kind + '/' + slug + '/' : '';
  }

  function drawerTools(g) {
    var links = [];
    if (state.anchor === 'virus') {
      var v = entityLink(g.key, 'virus');
      if (v) links.push('<a href="' + esc(v) + '">病毒页 Virus page →</a>');
      links.push('<a href="/vector/?full=1&virus=' + encodeURIComponent(g.key) + '">卡片表 Card table →</a>');
    } else if (state.anchor === 'vector') {
      var e = entityLink(g.key, 'vector');
      if (e) links.push('<a href="' + esc(e) + '">媒介页 Vector page →</a>');
      links.push('<a href="/relations/explorer/?anchor=vector&vector=' + encodeURIComponent('"' + g.key + '"') + '&view=network">三元组网络 Triplet network →</a>');
      links.push('<a href="/vector/?full=1&vector=' + encodeURIComponent(g.key) + '">卡片表 Card table →</a>');
    } else if (state.anchor === 'host') {
      var h = entityLink(g.key, 'host');
      if (h) links.push('<a href="' + esc(h) + '">宿主页 Host page →</a>');
      links.push('<a href="/relations/hosts/?q=' + encodeURIComponent(g.key) + '">宿主树 Host tree →</a>');
      links.push('<a href="/vector/?full=1&host=' + encodeURIComponent(g.key) + '">卡片表 Card table →</a>');
    } else {
      var mode = '/relations/mode/' + slugify(g.key) + '/';
      links.push('<a href="' + esc(mode) + '">传播方式页 Mode page →</a>');
      links.push('<a href="/vector/?full=1&transmission=' + encodeURIComponent(g.key) + '">卡片表 Card table →</a>');
    }
    links.push('<button type="button" id="drawerTsv">下载该组 TSV Download group</button>');
    return links.join('');
  }

  function drawerSummary(items) {
    var viruses = new Map(), vectors = new Map(), hosts = new Map();
    var p = new Map(), m = new Map(), rt = new Map();
    var withHost = 0, withMode = 0;
    items.forEach(function (r) {
      if (r.virus) inc(viruses, r.virus);
      if (r.vector) inc(vectors, r.vector);
      if (r.host) { inc(hosts, r.host); withHost += 1; }
      if (r.persistence) inc(p, r.persistence);
      (r.mechanisms || []).forEach(function (x) { inc(m, x); });
      (r.routes || []).forEach(function (x) { inc(rt, x); });
      if (r.persistence || (r.mechanisms || []).length || (r.routes || []).length) withMode += 1;
    });
    function block(title, map, cls) {
      var items = topEntries(map, 10);
      var html = items.map(function (x) {
        return '<span class="rx-tag ' + cls + '">' + esc(x[0]) + ' <b>' + x[1] + '</b></span>';
      }).join(' ');
      if (map.size > 10) html += ' <span class="rx-tag more">+' + (map.size - 10) + '</span>';
      return '<div class="rx-sum-block"><h4>' + esc(title) + ' <span>' + fmt(map.size) + '</span></h4>' +
        (html || '<span class="quote">—</span>') + '</div>';
    }
    var cells = [];
    if (state.anchor !== 'virus') cells.push(block('Viruses 病毒', viruses, ''));
    if (state.anchor !== 'vector') cells.push(block('Vectors 媒介', vectors, 'vec'));
    if (state.anchor !== 'host') cells.push(block('Hosts 宿主', hosts, 'host'));
    cells.push(block('持久性 Persistence', p, 'p'));
    cells.push(block('机制 Mechanism', m, 'm'));
    cells.push(block('途径 Route', rt, 'r'));
    var coverage = '<div class="rx-drawer-note">' + fmt(items.length) + ' records · ' +
      fmt(withHost) + ' carry a host · ' + fmt(withMode) + ' carry a persistence/mechanism/route label. ' +
      'Blank = not reported, not the negative state.</div>';
    return '<div class="rx-drawer-sum">' + cells.join('') + coverage + '</div>';
  }

  function openDrawer(key) {
    var g = groups.find(function (x) { return x.key === key; });
    if (!g) return;
    drawerGroup = g;
    drawerTrigger = document.activeElement;
    $('drawerKind').textContent = ANCHOR_LABEL[state.anchor] +
      (state.anchor === 'transmission' ? ' · ' + LAYER_LABEL[state.layer] : '');
    $('drawerTitle').textContent = g.key;
    $('drawerMeta').textContent = fmt(g.n) + ' records · ' + fmt(g.viruses.size) + ' ' +
      (g.viruses.size === 1 ? 'virus' : 'viruses') + ' · ' + fmt(g.vectors.size) + ' ' +
      (g.vectors.size === 1 ? 'vector' : 'vectors') + ' · ' + fmt(g.hosts.size) + ' ' +
      (g.hosts.size === 1 ? 'host' : 'hosts') + ' · ' + fmt(g.dois.size) + ' DOI';
    var items = rowsForGroup(g);
    $('drawerTools').innerHTML = drawerTools(g);
    $('drawerBody').innerHTML = drawerSummary(items) + drawerTable(items);
    var tsv = $('drawerTsv');
    if (tsv) tsv.addEventListener('click', function () {
      downloadTSV(items, 'pvdb_relations_' + slugify(g.key) + '_' + dateStamp() + '.tsv');
    });
    $('drawer').hidden = false;
    $('veil').hidden = false;
    document.body.style.overflow = 'hidden';
    // Move focus into the dialog without drawing a harsh default ring on the
    // close button; the drawer itself is the focus target.
    $('drawer').setAttribute('tabindex', '-1');
    $('drawer').focus({ preventScroll: true });
  }

  function drawerTable(items) {
    if (!items.length) return '<p class="rx-empty">No rows.</p>';
    var sorted = items.slice().sort(function (a, b) {
      return String(a.virus).localeCompare(String(b.virus));
    });
    var limit = 400;
    var rows = sorted.slice(0, limit).map(function (r) {
      var vm = VMETA[r.virus] || {}, em = EMETA[r.vector] || {}, hm = HMETA[r.host] || {};
      var dois = (r.dois || []).slice(0, 2).map(function (d) {
        return '<a class="doi" href="' + esc(doiUrl(d)) + '" target="_blank" rel="noopener">' + esc(truncate(d, 34)) + '</a>';
      }).join('<br>');
      if ((r.dois || []).length > 2) dois += '<br><span class="quote">+' + (r.dois.length - 2) + ' more DOI</span>';
      var quote = '';
      if ((r.refs || []).length) {
        // WUR rows are virus-level records: show the reference list, not a
        // single title that may not support the aggregated route label.
        quote = (r.refs || []).slice(0, 3).map(function (ref) {
          var refDoi = ref.doi
            ? ' · <a class="doi" href="' + esc(doiUrl(ref.doi)) + '" target="_blank" rel="noopener">' + esc(truncate(ref.doi, 30)) + '</a>'
            : '';
          return '<div class="quote">' + esc(truncate(ref.title || ref.means || '', 120)) +
            (ref.means ? ' <span style="color:#5f7285">· ' + esc(truncate(ref.means, 70)) + '</span>' : '') +
            refDoi + '</div>';
        }).join('');
        if (r.refs.length > 3) quote += '<div class="quote">+' + (r.refs.length - 3) + ' more references</div>';
      } else if (r.title) {
        quote = '<div class="quote">' + esc(truncate(r.title, 150)) + '</div>';
      } else if (r.quote) {
        quote = '<div class="quote">' + esc(truncate(r.quote, 170)) + '</div>';
      }
      var relation =
        '<b>' + (r.virus ? '<a href="/viruspage/?q=' + encodeURIComponent(r.virus) + '">' + esc(r.virus) + '</a>' : '—') + '</b>' +
        (vm.family ? '<div class="quote">' + esc(vm.family) + '</div>' : '') +
        '<div class="rx-rel-line"><span class="lab">Vector</span>' +
        (r.vector ? esc(r.vector) + (em.order ? ' <span class="quote">(' + esc(em.order) + ')</span>' : '')
          : (r.vector_label ? '<span class="rx-tag">' + esc(r.vector_label) + '</span>' : '—')) + '</div>' +
        '<div class="rx-rel-line"><span class="lab">Host</span>' +
        (r.host ? esc(r.host) + (hm.family ? ' <span class="quote">(' + esc(hm.family) + ')</span>' : '') : '—') + '</div>';
      var transmission =
        '<div class="rx-mode-line"><span class="lab">Persist.</span>' +
        (r.persistence ? '<span class="rx-tag p">' + esc(r.persistence) + '</span>' : '<span class="quote">—</span>') + '</div>' +
        '<div class="rx-mode-line"><span class="lab">Mech.</span>' +
        ((r.mechanisms || []).length ? (r.mechanisms || []).map(function (x) { return '<span class="rx-tag m">' + esc(x) + '</span>'; }).join(' ') : '<span class="quote">—</span>') + '</div>' +
        '<div class="rx-mode-line"><span class="lab">Route</span>' +
        ((r.routes || []).length ? (r.routes || []).map(function (x) { return '<span class="rx-tag r">' + esc(x) + '</span>'; }).join(' ') : '<span class="quote">—</span>') + '</div>';
      return '<tr>' +
        '<td data-label="Relation 关系">' + relation + '</td>' +
        '<td data-label="Transmission 传播方式">' + transmission + '</td>' +
        '<td data-label="Evidence 证据">' + (dois || '<span class="quote">no DOI</span>') + quote + '</td>' +
        '</tr>';
    }).join('');
    return '<div class="rx-table-wrap" style="max-height:none"><table>' +
      '<colgroup><col style="width:46%"><col style="width:30%"><col style="width:24%"></colgroup>' +
      '<thead><tr><th>Relation 关系</th><th>Transmission 传播方式</th><th>Evidence 证据</th></tr></thead>' +
      '<tbody>' + rows + '</tbody></table></div>' +
      (sorted.length > limit ? '<p class="rx-note">Showing first ' + limit + ' of ' + fmt(sorted.length) + ' rows. Use Export TSV for the full filtered set.</p>' : '');
  }

  function closeDrawer() {
    $('drawer').hidden = true;
    $('veil').hidden = true;
    document.body.style.overflow = '';
    drawerGroup = null;
    if (drawerTrigger && drawerTrigger.focus) {
      try { drawerTrigger.focus({ preventScroll: true }); } catch (e) { /* noop */ }
    }
    drawerTrigger = null;
  }

  /* ── export ────────────────────────────────────────────────────── */
  function tsvCell(value) {
    return String(value == null ? '' : value).replace(/\t/g, ' ').replace(/\r?\n/g, ' ').trim();
  }
  function dateStamp() {
    var d = new Date();
    return String(d.getFullYear()) + String(d.getMonth() + 1).padStart(2, '0') +
      String(d.getDate()).padStart(2, '0');
  }
  function downloadTSV(rows, filename) {
    var head = ['Virus', 'Virus family', 'Virus genus', 'Vector', 'Vector order', 'Vector family',
      'Host', 'Host family', 'Persistence', 'Mechanism', 'Route', 'DOIs', 'Title', 'Year', 'Quote'];
    var lines = [head.join('\t')];
    rows.forEach(function (r) {
      var vm = VMETA[r.virus] || {}, em = EMETA[r.vector] || {}, hm = HMETA[r.host] || {};
      lines.push([
        r.virus, vm.family, vm.genus, r.vector, em.order, em.family, r.host, hm.family,
        r.persistence, (r.mechanisms || []).join('; '), (r.routes || []).join('; '),
        (r.dois || []).join('; '), r.title, r.year, r.quote
      ].map(tsvCell).join('\t'));
    });
    var blob = new Blob(['\uFEFF' + lines.join('\r\n')], { type: 'text/tab-separated-values;charset=utf-8' });
    var a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    setTimeout(function () { URL.revokeObjectURL(a.href); a.remove(); }, 500);
  }

  /* ── URL state ─────────────────────────────────────────────────── */
  function readURL() {
    var p = new URLSearchParams(location.search);
    function pick(key, allowed, fallback) {
      var v = p.get(key);
      return allowed.indexOf(v) >= 0 ? v : fallback;
    }
    state.anchor = pick('anchor', ['virus', 'vector', 'transmission', 'host'], 'virus');
    state.virus = p.get('virus') || '';
    state.vector = p.get('vector') || '';
    state.host = p.get('host') || '';
    state.mode = p.get('mode') || '';
    state.persistence = p.get('persistence') || '';
    state.mechanism = p.get('mechanism') || '';
    state.route = p.get('route') || '';
    state.doiOnly = p.get('doi') === '1';
    state.view = pick('view', ['table', 'network', 'sankey', 'matrix'], 'table');
    state.layer = pick('layer', ['persistence', 'mechanism', 'route'], 'persistence');
    if (!p.has('layer') && state.anchor === 'transmission') {
      var modeLayer = layerForMode(state.mode);
      if (modeLayer) state.layer = modeLayer;
    }
    state.page = Math.max(1, parseInt(p.get('page') || '1', 10) || 1);
    state.sort = pick('sort', ['count', 'name', 'viruses', 'vectors', 'hosts', 'dois'], 'count');
    state.dir = p.get('dir') === 'asc' ? 'asc' : 'desc';
    state.matrixX = pick('mx', AXES, '');
    state.matrixY = pick('my', AXES, '');
    state.sankeyThird = p.get('third') === 'host' ? 'host' : 'vector';
    var top = parseInt(p.get('top') || '25', 10);
    state.sankeyTop = [10, 15, 25, 40, 60].indexOf(top) >= 0 ? top : 25;
  }

  function writeURL(push) {
    var p = new URLSearchParams();
    if (state.anchor !== 'virus') p.set('anchor', state.anchor);
    ['virus', 'vector', 'host', 'mode', 'persistence', 'mechanism', 'route'].forEach(function (k) {
      if (state[k]) p.set(k, state[k]);
    });
    if (state.doiOnly) p.set('doi', '1');
    if (state.view !== 'table') p.set('view', state.view);
    if (state.anchor === 'transmission' && state.layer !== 'persistence') p.set('layer', state.layer);
    if (state.view === 'matrix') {
      if (state.matrixX) p.set('mx', state.matrixX);
      if (state.matrixY) p.set('my', state.matrixY);
    }
    if (state.view === 'sankey' && state.anchor === 'transmission') p.set('third', state.sankeyThird);
    if (state.view === 'sankey' && state.sankeyTop !== 25) p.set('top', String(state.sankeyTop));
    if (state.page > 1) p.set('page', String(state.page));
    if (state.sort !== 'count') p.set('sort', state.sort);
    if (state.dir !== 'desc') p.set('dir', state.dir);
    var url = location.pathname + (p.toString() ? '?' + p.toString() : '') + location.hash;
    if (push) history.pushState({}, '', url);
    else history.replaceState({}, '', url);
  }

  function syncInputs() {
    $('fVirus').value = state.virus;
    $('fVector').value = state.vector;
    $('fHost').value = state.host;
    $('fMode').value = state.mode;
    $('fPersistence').value = state.persistence;
    $('fMechanism').value = state.mechanism;
    $('fRoute').value = state.route;
    $('fDoi').checked = state.doiOnly;
    document.querySelectorAll('.rx-anchor').forEach(function (b) {
      var on = b.getAttribute('data-anchor') === state.anchor;
      b.classList.toggle('on', on);
      b.setAttribute('aria-selected', on ? 'true' : 'false');
    });
    document.querySelectorAll('[data-anchor-field]').forEach(function (el) {
      el.classList.toggle('is-anchor', el.getAttribute('data-anchor-field') === state.anchor);
    });
    document.querySelectorAll('#viewTabs button').forEach(function (b) {
      var on = b.getAttribute('data-view') === state.view;
      b.classList.toggle('on', on);
      b.setAttribute('aria-selected', on ? 'true' : 'false');
    });
    document.querySelectorAll('#layerBar button').forEach(function (b) {
      b.classList.toggle('on', b.getAttribute('data-layer') === state.layer);
    });
    $('layerBar').hidden = state.anchor !== 'transmission' || state.view === 'table';
    $('btnFit').hidden = state.view === 'table';
  }

  /* ── render ────────────────────────────────────────────────────── */
  function render(opts) {
    opts = opts || {};
    applyFilters();
    buildGroups();
    updateAnchorCounts();
    renderSummary();
    renderTable();
    renderChips();
    syncInputs();
    updateViewChrome();
    if (state.view === 'network') renderNetwork();
    else if (state.view === 'sankey') renderSankey();
    else if (state.view === 'matrix') renderMatrix();
    if (!opts.skipURL) writeURL(!!opts.push);
  }

  /* ── controls / events ─────────────────────────────────────────── */
  function populateControls() {
    function fill(id, values) {
      var el = $(id);
      el.innerHTML = '<option value="">All 全部</option>' + values.map(function (v) {
        return '<option value="' + esc(v) + '">' + esc(v) + '</option>';
      }).join('');
    }
    fill('fPersistence', (META.layers && META.layers.persistence) || []);
    fill('fMechanism', (META.layers && META.layers.mechanism) || []);
    fill('fRoute', (META.layers && META.layers.route) || []);
    function fillList(id, values, limit) {
      var counts = new Map();
      values.forEach(function (v) { if (v) inc(counts, v); });
      $(id).innerHTML = topEntries(counts, limit).map(function (x) {
        return '<option value="' + esc(x[0]) + '"></option>';
      }).join('');
    }
    fillList('dlVirus', ROWS.map(function (r) { return r.virus; }), 800);
    fillList('dlVector', ROWS.map(function (r) { return r.vector; }), 500);
    fillList('dlHost', ROWS.map(function (r) { return r.host; }), 500);
    fillList('dlMode', Object.keys(DEFS), 50);
  }

  function bindEvents() {
    document.querySelectorAll('.rx-anchor').forEach(function (b) {
      b.addEventListener('click', function () {
        state.anchor = b.getAttribute('data-anchor');
        state.page = 1;
        if (state.anchor === 'transmission' && ['persistence', 'mechanism', 'route'].indexOf(state.layer) < 0) {
          state.layer = 'persistence';
        }
        state.matrixX = ''; state.matrixY = '';
        syncInputs();
        render({ push: true });
      });
    });
    function bindInput(id, key) {
      var el = $(id);
      el.addEventListener('input', debounce(function () {
        state[key] = el.value.trim();
        state.page = 1;
        render();
      }, 180));
    }
    bindInput('fVirus', 'virus');
    bindInput('fVector', 'vector');
    bindInput('fHost', 'host');
    var modeInput = $('fMode');
    modeInput.addEventListener('input', debounce(function () {
      state.mode = modeInput.value.trim();
      if (state.anchor === 'transmission') {
        var layer = layerForMode(state.mode);
        if (layer) state.layer = layer;
      }
      state.page = 1;
      render();
    }, 180));
    [['fPersistence', 'persistence'], ['fMechanism', 'mechanism'], ['fRoute', 'route']].forEach(function (pair) {
      $(pair[0]).addEventListener('change', function (e) {
        state[pair[1]] = e.target.value;
        state.page = 1;
        render({ push: true });
      });
    });
    $('fDoi').addEventListener('change', function (e) {
      state.doiOnly = e.target.checked;
      state.page = 1;
      render();
    });
    $('viewTabs').addEventListener('click', function (e) {
      var b = e.target.closest('button[data-view]');
      if (!b) return;
      state.view = b.getAttribute('data-view');
      syncInputs();
      updateViewChrome();
      render({ push: true });
      setTimeout(function () { Object.keys(charts).forEach(function (k) { charts[k].resize(); }); }, 30);
    });
    $('layerBar').addEventListener('click', function (e) {
      var b = e.target.closest('button[data-layer]');
      if (!b) return;
      state.layer = b.getAttribute('data-layer');
      state.page = 1;
      state.matrixX = ''; state.matrixY = '';
      render({ push: true });
    });
    $('mainHead').addEventListener('click', function (e) {
      var th = e.target.closest('th[data-sort]');
      if (!th) return;
      var sort = th.getAttribute('data-sort');
      if (state.sort === sort) state.dir = state.dir === 'asc' ? 'desc' : 'asc';
      else { state.sort = sort; state.dir = 'desc'; }
      state.page = 1;
      render();
    });
    $('mainHead').addEventListener('keydown', function (e) {
      if (e.key !== 'Enter' && e.key !== ' ') return;
      var th = e.target.closest('th[data-sort]');
      if (!th) return;
      e.preventDefault();
      th.click();
    });
    $('mainBody').addEventListener('click', function (e) {
      var f = e.target.closest('[data-filter-field]');
      if (f) {
        e.preventDefault();
        e.stopPropagation();
        var field = f.getAttribute('data-filter-field');
        var value = f.getAttribute('data-filter-value');
        if (field && value) {
          // Quote the value: tag clicks are exact (type-level "whitefly"
          // must not pull in Bemisia tabaci), while typed text stays fuzzy.
          state[field] = '"' + String(value).replace(/"/g, '') + '"';
          if (field === 'mode') {
            var modeLayer = layerForMode(value);
            if (modeLayer) state.layer = modeLayer;
          }
          state.page = 1;
          syncInputs();
          render({ push: true });
        }
        return;
      }
      var open = e.target.closest('[data-open]');
      if (open) { openDrawer(decodeURIComponent(open.getAttribute('data-open'))); return; }
      var tr = e.target.closest('tr[data-key]');
      if (tr && !e.target.closest('a,button')) openDrawer(decodeURIComponent(tr.getAttribute('data-key')));
    });
    $('mainBody').addEventListener('keydown', function (e) {
      if (e.key !== 'Enter' && e.key !== ' ') return;
      var f = e.target.closest('[data-filter-field]');
      if (!f) return;
      e.preventDefault();
      f.click();
    });
    $('pager').addEventListener('click', function (e) {
      var b = e.target.closest('button[data-page]');
      if (!b) return;
      state.page = parseInt(b.getAttribute('data-page'), 10) || 1;
      render();
      var top = $('viewTable').offsetTop - 20;
      window.scrollTo({ top: top, behavior: 'smooth' });
    });
    $('activeChips').addEventListener('click', function (e) {
      var b = e.target.closest('[data-clear]');
      if (!b) return;
      var key = b.getAttribute('data-clear');
      if (key === 'doiOnly') state.doiOnly = false;
      else state[key] = '';
      state.page = 1;
      syncInputs();
      render();
    });
    $('btnReset').addEventListener('click', function () {
      state.virus = ''; state.vector = ''; state.host = ''; state.mode = '';
      state.persistence = ''; state.mechanism = ''; state.route = '';
      state.doiOnly = false;
      state.page = 1; state.sort = 'count'; state.dir = 'desc';
      syncInputs();
      render({ push: true });
    });
    $('btnCopy').addEventListener('click', function () {
      var text = location.href;
      var done = function () {
        var old = $('btnCopy').textContent;
        $('btnCopy').textContent = rxT('Copied ✓', '已复制 ✓');
        setTimeout(function () { $('btnCopy').textContent = old; }, 1400);
      };
      if (navigator.clipboard && navigator.clipboard.writeText) {
        navigator.clipboard.writeText(text).then(done).catch(function () { window.prompt('Copy this URL', text); });
      } else {
        window.prompt('Copy this URL', text);
      }
    });
    $('btnExport').addEventListener('click', function () {
      downloadTSV(filtered, 'pvdb_relations_records_' + state.anchor + '_' + dateStamp() + '.tsv');
    });
    $('drawerClose').addEventListener('click', closeDrawer);
    $('veil').addEventListener('click', closeDrawer);
    document.addEventListener('keydown', function (e) {
      if (e.key === 'Escape' && !$('drawer').hidden) { closeDrawer(); return; }
      if (e.key === 'Tab' && !$('drawer').hidden) {
        var focusables = Array.prototype.slice.call(
          $('drawer').querySelectorAll('a[href],button:not([disabled]),input,select,textarea,[tabindex]:not([tabindex="-1"])')
        ).filter(function (el) { return el.offsetParent !== null; });
        if (!focusables.length) return;
        var first = focusables[0], last = focusables[focusables.length - 1];
        if (e.shiftKey && document.activeElement === first) {
          e.preventDefault(); last.focus();
        } else if (!e.shiftKey && document.activeElement === last) {
          e.preventDefault(); first.focus();
        }
      }
    });
    window.addEventListener('popstate', function () {
      readURL();
      syncInputs();
      render({ skipURL: true });
    });
    var resize = debounce(function () {
      Object.keys(charts).forEach(function (k) { charts[k].resize(); });
    }, 120);
    window.addEventListener('resize', resize);
    if (window.ResizeObserver) {
      var ro = new ResizeObserver(resize);
      ['networkChart', 'sankeyChart', 'matrixChart'].forEach(function (id) { if ($(id)) ro.observe($(id)); });
    }
  }

  async function init() {
    try {
      await load();
      populateControls();
      readURL();
      syncInputs();
      bindEvents();
      render();
      $('loading').hidden = true;
    } catch (err) {
      console.error('[relations explorer]', err);
      $('loading').hidden = true;
      $('loadError').hidden = false;
      $('loadErrorMsg').textContent = err && err.message ? err.message : String(err);
    }
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
  else init();
})();
