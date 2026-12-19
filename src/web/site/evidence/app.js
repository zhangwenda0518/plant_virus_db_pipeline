/* Evidence Beta — client-side browser for docs/data/evidence.json */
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

  var PAGE_SIZE = 25;
  var STATUS_LABEL = {
    applied: 'applied', pending: 'pending', needs_review: 'needs review',
    reconciled: 'reconciled', extracted: 'extracted'
  };
  var STATUS_RANK = { applied: 1, pending: 2, needs_review: 3, reconciled: 4, extracted: 5 };

  var state = {
    rows: [], summary: {}, q: '', status: '', dimension: '', confidence: '',
    plantOnly: true, flaggedOnly: false, page: 1, view: []
  };

  function $(id) { return document.getElementById(id); }
  function esc(s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  }
  function escRe(s) { return String(s).replace(/[.*+?^${}()|[\]\\]/g, '\\$&'); }
  function num(v) {
    if (v === null || v === undefined || v === '') return '–';
    var n = Number(v);
    return isFinite(n) ? n.toLocaleString('en-US') : esc(v);
  }
  function sourceHref(r) {
    var u = r.source_url || '';
    if (/^https?:\/\//i.test(u)) return u;
    if (r.pmid) return 'https://pubmed.ncbi.nlm.nih.gov/' + r.pmid;
    if (r.doi) return 'https://doi.org/' + r.doi;
    return '';
  }
  function sourceLabel(r) {
    if (r.pmid) return 'PubMed ' + r.pmid;
    if (r.source_kind === 'EPPO') return 'EPPO datasheet';
    if (r.doi) return 'DOI ' + r.doi;
    if (r.source_kind && r.source_kind !== 'None') return r.source_kind;
    return 'Source';
  }
  function highlight(text, terms) {
    var out = esc(text || '');
    var clean = (terms || []).map(function (t) { return String(t || '').trim(); })
      .filter(function (t) { return t.length > 2; })
      .sort(function (a, b) { return b.length - a.length; });
    clean.forEach(function (t) {
      try {
        out = out.replace(new RegExp('(' + escRe(esc(t)) + ')', 'gi'), '<mark>$1</mark>');
      } catch (e) { /* ignore */ }
    });
    return out;
  }

  function load() {
    var urls = ['/data/evidence.json', '/data/evidence_summary.json'];
    Promise.all(urls.map(function (u) {
      return fetch(u, { cache: 'no-cache' }).then(function (r) {
        if (!r.ok) throw new Error(u + ' → HTTP ' + r.status);
        return r.json();
      });
    })).then(function (out) {
      state.rows = out[0] || [];
      state.summary = out[1] || {};
      init();
    }).catch(function (err) {
      $('err').hidden = false;
      $('err').textContent = 'Failed to load evidence data: ' + err.message;
      $('list').innerHTML = '<div class="panel">Data unavailable.</div>';
    });
  }

  function readUrl() {
    var p = new URLSearchParams(location.search);
    state.q = (p.get('virus') || p.get('q') || '').trim();
    state.status = (p.get('status') || '').trim();
    state.dimension = (p.get('dimension') || '').trim();
    $('q').value = state.q;
    $('status').value = state.status;
    $('dimension').value = state.dimension;
  }

  function writeUrl() {
    var p = new URLSearchParams();
    if (state.q) p.set('q', state.q);
    if (state.status) p.set('status', state.status);
    if (state.dimension) p.set('dimension', state.dimension);
    if (state.confidence) p.set('confidence', state.confidence);
    var qs = p.toString();
    try { history.replaceState(null, '', qs ? '?' + qs : location.pathname); } catch (e) { /* noop */ }
  }

  function init() {
    var s = state.summary;
    $('meta').textContent = 'Snapshot: ' + (s.generated_at || 'unknown')
      + ' · ' + num(s.total || state.rows.length) + ' records'
      + (s.plant_scope ? ' · ' + num(s.plant_scope) + ' plant-scope' : '');
    readUrl();
    buildKpis();
    bind();
    apply();
  }

  function buildKpis() {
    var s = state.summary || {};
    var by = s.by_status || {};
    var items = [
      ['Total', s.total || state.rows.length],
      ['Plant scope', s.plant_scope],
      ['Applied', by.applied],
      ['Pending', by.pending],
      ['Needs review', by.needs_review],
      ['Review-flagged', s.review_flagged]
    ];
    $('kpis').innerHTML = items.map(function (it) {
      return '<div class="kpi"><b>' + num(it[1]) + '</b><span>' + esc(it[0]) + '</span></div>';
    }).join('');
  }

  function bind() {
    $('q').addEventListener('input', function (e) {
      state.q = e.target.value.trim(); state.page = 1; apply(); writeUrl();
    });
    $('status').addEventListener('change', function (e) {
      state.status = e.target.value; state.page = 1; apply(); writeUrl();
    });
    $('dimension').addEventListener('change', function (e) {
      state.dimension = e.target.value; state.page = 1; apply(); writeUrl();
    });
    $('confidence').addEventListener('change', function (e) {
      state.confidence = e.target.value; state.page = 1; apply(); writeUrl();
    });
    $('plant-only').addEventListener('change', function (e) {
      state.plantOnly = e.target.checked; state.page = 1; apply();
    });
    $('flagged-only').addEventListener('change', function (e) {
      state.flaggedOnly = e.target.checked; state.page = 1; apply();
    });
    $('reset').addEventListener('click', function () {
      state.q = ''; state.status = ''; state.dimension = ''; state.confidence = '';
      state.plantOnly = true; state.flaggedOnly = false; state.page = 1;
      $('q').value = ''; $('status').value = ''; $('dimension').value = '';
      $('confidence').value = ''; $('plant-only').checked = true; $('flagged-only').checked = false;
      apply(); writeUrl();
    });
    $('csv').addEventListener('click', exportCsv);
    $('prev').addEventListener('click', function () { if (state.page > 1) { state.page--; render(); } });
    $('next').addEventListener('click', function () {
      if (state.page * PAGE_SIZE < state.view.length) { state.page++; render(); }
    });
  }

  function apply() {
    var q = (state.q || '').trim();
    state.view = state.rows.filter(function (r) {
      if (state.plantOnly && !r.in_plant_scope) return false;
      if (state.status && r.status !== state.status) return false;
      if (state.dimension && r.dimension !== state.dimension) return false;
      if (state.confidence) {
        var c = r.confidence || 'unknown';
        if (c !== state.confidence) return false;
      }
      if (state.flaggedOnly && !r.review_flagged) return false;
      if (q && !VS.matches(q, [r.species, r.value, r.quote, r.source_title,
        r.fact_type, r.vector_taxon, r.transmission_mode, r.method])) return false;
      return true;
    });
    state.view.sort(function (a, b) {
      var ra = STATUS_RANK[a.status] || 9, rb = STATUS_RANK[b.status] || 9;
      if (ra !== rb) return ra - rb;
      var sa = (a.species || '').localeCompare(b.species || '', 'en', { sensitivity: 'base' });
      if (sa) return sa;
      return (b.confidence_score || 0) - (a.confidence_score || 0);
    });
    var maxPage = Math.max(1, Math.ceil(state.view.length / PAGE_SIZE));
    if (state.page > maxPage) state.page = maxPage;
    render();
  }

  function checkPill(label, value, good, warn) {
    var v = String(value || '').toLowerCase();
    var cls = good.indexOf(v) >= 0 ? 'ok' : (warn.indexOf(v) >= 0 ? 'warn' : (v ? 'bad' : ''));
    var mark = cls === 'ok' ? '✓' : (cls === 'warn' ? '~' : (cls === 'bad' ? '✗' : '·'));
    return '<span class="chk ' + cls + '">' + esc(label) + ' ' + mark + '</span>';
  }

  function render() {
    var start = (state.page - 1) * PAGE_SIZE;
    var slice = state.view.slice(start, start + PAGE_SIZE);
    $('list').innerHTML = slice.length ? slice.map(function (r) {
      var href = sourceHref(r);
      var terms = [r.species, r.value, r.vector_taxon, r.transmission_mode];
      var checks = [
        checkPill('species', r.check_species_in_quote, ['pass', 'hit_abbrev'], ['partial', 'none']),
        checkPill('value', r.check_value_in_quote, ['pass'], ['partial', 'none']),
        checkPill('dim', r.check_dimension, ['pass'], []),
        checkPill('struct', r.check_structure, ['pass'], [])
      ];
      if (r.detection_strength) {
        checks.push('<span class="chk ' + (r.detection_strength === 'targeted' ? 'ok' : '') + '">detection=' + esc(r.detection_strength) + '</span>');
      }
      if (r.check_value_cover != null) {
        checks.push('<span class="chk">cover ' + Math.round(Number(r.check_value_cover) * 100) + '%</span>');
      }
      var meta = [];
      if (href) meta.push('<a href="' + esc(href) + '" target="_blank" rel="noopener">' + esc(sourceLabel(r)) + ' ↗</a>');
      else meta.push('<span>No source link</span>');
      if (r.authority) meta.push('<span>authority: <b>' + esc(r.authority) + '</b></span>');
      if (r.vector_taxon) meta.push('<span>vector: <b>' + esc(r.vector_taxon) + '</b></span>');
      if (r.transmission_mode) meta.push('<span>mode: <b>' + esc(r.transmission_mode) + '</b></span>');
      if (r.host_status) meta.push('<span>host: <b>' + esc(r.host_status) + '</b></span>');
      if (r.method) meta.push('<span>method: <b>' + esc(r.method) + '</b></span>');
      if (r.taxon) meta.push('<span>taxon: <b>' + esc(r.taxon) + '</b></span>');
      var name = encodeURIComponent(r.species || '');
      return '<article class="card">'
        + '<div class="card-head">'
        + '<h3><a href="/viruspage/?q=' + name + '">' + esc(r.species || '(unknown species)') + '</a></h3>'
        + '<span class="id">' + esc(r.id) + '</span>'
        + '<span class="pill st-' + esc(r.status) + '">' + esc(STATUS_LABEL[r.status] || r.status) + '</span>'
        + '<span class="pill cat">' + esc(r.dimension) + ' / ' + esc(r.fact_type) + '</span>'
        + (r.in_plant_scope ? '' : '<span class="pill nonplant">non-plant</span>')
        + (r.review_flagged ? '<span class="pill st-needs_review">flagged</span>' : '')
        + '</div>'
        + '<div class="value">' + highlight(r.value, terms) + '</div>'
        + '<blockquote class="quote">' + (r.quote ? highlight(r.quote, terms) : '<span style="color:#8a99a8">No supporting quote stored.</span>') + '</blockquote>'
        + '<div class="meta">' + meta.join('') + '</div>'
        + '<div class="checks">' + checks.join('') + '</div>'
        + (r.review_reasons ? '<div class="reasons">Flags: ' + esc(r.review_reasons) + '</div>' : '')
        + (r.recon_note ? '<div class="recon">Recon: ' + esc(r.recon_note) + '</div>' : '')
        + '</article>';
    }).join('') : '<div class="panel" style="color:#8a99a8">No evidence records match these filters.</div>';

    var end = Math.min(start + PAGE_SIZE, state.view.length);
    $('pginfo').textContent = state.view.length
      ? ('Showing ' + (start + 1).toLocaleString() + '–' + end.toLocaleString() + ' of ' + state.view.length.toLocaleString())
      : 'No rows';
    $('prev').disabled = state.page <= 1;
    $('next').disabled = end >= state.view.length;
  }

  function exportCsv() {
    var cols = ['id', 'status', 'species', 'dimension', 'fact_type', 'value', 'quote',
      'source_url', 'pmid', 'doi', 'source_title', 'confidence', 'confidence_score',
      'authority', 'vector_taxon', 'transmission_mode', 'method', 'review_flagged',
      'review_reasons', 'recon_note', 'in_plant_scope'];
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
    a.download = 'plant_virus_evidence_beta_' + new Date().toISOString().slice(0, 10) + '.csv';
    a.click();
    setTimeout(function () { URL.revokeObjectURL(a.href); }, 1000);
  }

  if (window.VirusSearch) {
    VS.load().then(function () { if (state.q) { apply(); render(); } });
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', load);
  else load();
})();
