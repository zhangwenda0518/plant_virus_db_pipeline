/* Data Coverage Matrix — client-side browser for docs/data/coverage_matrix.json */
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

  var DIMS = [
    { key: 'sequence', label: 'Sequence' },
    { key: 'complete', label: 'Complete genome' },
    { key: 'host', label: 'Host range' },
    { key: 'vector', label: 'Vector' },
    { key: 'primer', label: 'Primer' },
    { key: 'structure', label: 'Structure' },
    { key: 'photo', label: 'Photo' },
    { key: 'symptom', label: 'Symptom text' },
    { key: 'dpv', label: 'DPV entry' },
    { key: 'literature', label: 'Literature' }
  ];
  var GAPS = [
    ['gap_seq', 'Sequence'], ['gap_host', 'Host'], ['gap_vector', 'Vector'],
    ['gap_primer', 'Primer'], ['gap_structure', 'Structure'], ['gap_photo', 'Photo'],
    ['gap_dpv', 'DPV'], ['gap_literature', 'Literature'], ['gap_geo', 'Geography'],
    ['gap_meta', 'Metadata']
  ];
  // 20261122 semantics v3: per-dimension absence_kind / confidence / scope.
  var ABSENCE_DIMS = [
    { key: 'host', label: 'Host' },
    { key: 'vector', label: 'Vector' },
    { key: 'symptom', label: 'Symptom' },
    { key: 'structure', label: 'Structure' }
  ];
  var PAGE_SIZE = 50;

  var state = {
    rows: [], summary: {}, q: '', family: '', gap: '', pos: '', hostsrc: '',
    flags: { vector: false, photo: false, symptom: false, dpv: false, evidence: false },
    sort: 'priority_score', dir: -1, page: 1, view: []
  };

  function $(id) { return document.getElementById(id); }
  function esc(s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  }
  function num(v) {
    if (v === null || v === undefined || v === '') return '–';
    var n = Number(v);
    return isFinite(n) ? n.toLocaleString('en-US') : esc(v);
  }
  // ---- semantics v3 helpers (fall back to legacy rendering when absent) ----
  function absenceValue(r, dim) {
    var key = dim + '_absence';
    if (!r || !Object.prototype.hasOwnProperty.call(r, key)) return null;
    var v = r[key];
    return v == null ? '' : String(v);
  }
  function semParts(r, dim) {
    var absence = absenceValue(r, dim);
    if (absence === null) return '';
    var parts = ['absence: ' + (absence || 'present')];
    var conf = r[dim + '_confidence'];
    if (conf) parts.push('confidence: ' + conf);
    var scope = r[dim + '_scope'];
    if (scope) parts.push('scope: ' + scope);
    return parts.join(' · ');
  }
  function semTooltip(r) {
    return ABSENCE_DIMS.map(function (d) {
      var text = semParts(r, d.key);
      return text ? d.label + ': ' + text : '';
    }).filter(Boolean).join('; ');
  }
  function absenceMarks(r) {
    var out = '';
    ABSENCE_DIMS.forEach(function (d) {
      var absence = absenceValue(r, d.key);
      if (absence === 'not_applicable') {
        out += '<span title="' + esc(d.label + ': not applicable — biologically no such dimension')
          + '" style="display:inline-block;margin-left:3px;font-size:10px;padding:1px 4px;'
          + 'border-radius:6px;background:#eef1f5;color:#5d6b7a">∅</span>';
      } else if (absence === 'not_characterised') {
        out += '<span title="' + esc(d.label + ': source explicitly not characterised (unknown/unresolved/not determined)')
          + '" style="display:inline-block;margin-left:3px;font-size:10px;padding:1px 4px;'
          + 'border-radius:6px;background:#fff4e0;color:#8a5a00">?</span>';
      }
    });
    return out;
  }
  function cmp(a, b) {
    if (a === b) return 0;
    if (a === null || a === undefined || a === '') return 1;
    if (b === null || b === undefined || b === '') return -1;
    if (typeof a === 'number' && typeof b === 'number') return a - b;
    return String(a).localeCompare(String(b), 'en', { sensitivity: 'base' });
  }
  function presentSet(r) { return new Set(r.dims_present || []); }
  function positive(r, key) {
    switch (key) {
      case 'has_ref_sequence': return (r.n_full || 0) > 0;
      case 'has_complete_genome': return (r.n_complete || 0) > 0;
      case 'has_any_host': return ((r.n_hosts_curated || 0) + (r.n_hosts_metadata || 0)) > 0;
      case 'has_vector': return (r.has_vector_taxon != null ? r.has_vector_taxon : r.has_vector || 0) === 1;
      case 'has_vector_taxon': return (r.has_vector_taxon != null ? r.has_vector_taxon : (r.vector_status === 'vector_taxon' ? 1 : 0)) === 1;
      case 'has_primer': return (r.primers_count || 0) > 0;
      case 'has_structure': return (r.structure_proteins || 0) > 0;
      case 'has_photo': return (r.photos_count || 0) > 0;
      case 'has_symptom': return (r.has_symptom || 0) === 1;
      case 'symptom_candidate': return (r.symptom_candidate || 0) === 1;
      case 'symptom_candidate_needs_review': return (r.symptom_candidate_needs_review || 0) === 1;
      case 'has_dpv': return (r.has_dpv || 0) === 1;
      case 'has_literature': return (r.n_papers || 0) > 0;
      case 'has_epmc': return (r.n_epmc || 0) > 0;
      default: return true;
    }
  }

  function load() {
    var urls = ['/data/coverage_matrix.json', '/data/coverage_summary.json'];
    Promise.all(urls.map(function (u) {
      return fetch(u, { cache: 'no-cache' }).then(function (r) {
        if (!r.ok) throw new Error(u + ' → HTTP ' + r.status);
        return r.json();
      });
    })).then(function (out) {
      state.rows = out[0] || [];
      state.summary = out[1] || {};
      window.__cov = { rows: state.rows, summary: state.summary };
      init();
      document.dispatchEvent(new CustomEvent('coverage:ready', {
        detail: window.__cov
      }));
    }).catch(function (err) {
      $('err').hidden = false;
      $('err').textContent = 'Failed to load coverage data: ' + err.message;
      $('tbody').innerHTML = '<tr><td colspan="15" style="padding:24px;color:#a33">Data unavailable.</td></tr>';
    });
  }

  function readUrl() {
    var p = new URLSearchParams(location.search);
    state.q = (p.get('q') || p.get('virus') || '').trim();
    state.family = (p.get('family') || '').trim();
    state.gap = (p.get('gap') || '').trim();
    state.pos = (p.get('pos') || '').trim();
    state.hostsrc = (p.get('hostsrc') || '').trim().toLowerCase();
    $('q').value = state.q;
    $('gap').value = state.gap;
    if ($('hostsrc')) $('hostsrc').value = state.hostsrc;
  }

  function writeUrl() {
    var p = new URLSearchParams();
    if (state.q) p.set('q', state.q);
    if (state.family) p.set('family', state.family);
    if (state.gap) p.set('gap', state.gap);
    if (state.pos) p.set('pos', state.pos);
    if (state.hostsrc) p.set('hostsrc', state.hostsrc);
    var qs = p.toString();
    try { history.replaceState(null, '', qs ? '?' + qs : location.pathname); } catch (e) { /* noop */ }
  }

  function init() {
    var s = state.summary;
    $('meta').textContent = 'Snapshot: ' + (s.generated_at || 'unknown')
      + ' · ' + num(s.matrix_rows || state.rows.length) + ' entries'
      + (s.plant_scope_true ? ' (' + num(s.plant_scope_true) + ' plant-scope)' : '')
      + (s.evidence_total ? ' · ' + num(s.evidence_total) + ' evidence records' : '')
      + (s.symptom_candidate_counts ? ' · ' + num(s.symptom_candidate_counts.candidate) + ' symptom candidates' : '')
      + (s.host_source_counts ? ' · Host source: ICTV ' + num(s.host_source_counts.ictv || 0)
        + ' / NCBI ' + num(s.host_source_counts.ncbi || 0)
        + ' / OTHER ' + num(s.host_source_counts.other || 0) : '');
    readUrl();
    buildKpis();
    buildGapBars();
    buildFamilySelect();
    bind();
    apply();
  }

  function buildKpis() {
    var s = state.summary;
    var items = [
      { key: '', label: 'Species entries', value: s.species_total || state.rows.length },
      { key: 'has_ref_sequence', label: 'With sequence', value: s.has_ref_sequence },
      { key: 'has_complete_genome', label: 'Complete genome', value: s.has_complete_genome },
      { key: 'has_vector', label: 'With vector', value: s.has_vector_taxon != null ? s.has_vector_taxon : s.has_vector },
      { key: 'has_primer', label: 'With primer', value: s.has_primer },
      { key: 'has_structure', label: 'With structure', value: s.has_structure },
      { key: 'has_photo', label: 'With photo', value: s.has_photo },
      { key: 'has_symptom', label: 'With symptom', value: s.has_symptom },
      { key: 'symptom_candidate', label: 'Symptom candidate', value: (s.symptom_candidate_counts || {}).candidate },
      { key: 'symptom_candidate_needs_review', label: 'Symptom needs review', value: (s.symptom_candidate_counts || {}).needs_review },
      { key: 'has_dpv', label: 'With DPV', value: s.has_dpv },
      { key: 'has_literature', label: 'With literature', value: s.has_literature },
      { key: 'has_epmc', label: 'With EPMC', value: s.has_epmc }
    ];
    $('kpis').innerHTML = items.map(function (it) {
      return '<button class="kpi' + (state.pos === it.key && it.key ? ' on' : '') + '" data-pos="' + esc(it.key) + '">'
        + '<b>' + num(it.value) + '</b><span>' + esc(it.label) + '</span></button>';
    }).join('');
  }

  function buildGapBars() {
    var total = state.summary.species_total || state.rows.length || 1;
    var gaps = state.summary.gap_counts || {};
    var v2 = state.summary.gap_counts_v2 || null;
    function gapCount(key) {
      if (!v2) return Number(gaps[key] || 0);
      if (key === 'gap_vector') return Number(v2.gap_vector_taxon != null ? v2.gap_vector_taxon : gaps[key] || 0);
      if (key === 'gap_structure') return Number(v2.gap_structure_applicable != null ? v2.gap_structure_applicable : gaps[key] || 0);
      return Number(v2[key] != null ? v2[key] : gaps[key] || 0);
    }
    $('gapbars').innerHTML = GAPS.map(function (g) {
      var count = gapCount(g[0]);
      var pct = Math.round(count / total * 1000) / 10;
      return '<div class="gapbar' + (state.gap === g[0] ? ' on' : '') + '" data-gap="' + g[0] + '">'
        + '<span class="lbl" title="' + esc(g[1]) + '">' + esc(g[1]) + '</span>'
        + '<span class="track"><span class="fill" style="width:' + Math.min(100, pct) + '%"></span></span>'
        + '<span class="num">' + num(count) + ' · ' + pct + '%</span></div>';
    }).join('');
  }

  function buildFamilySelect() {
    var fams = {};
    state.rows.forEach(function (r) { if (r.family) fams[r.family] = (fams[r.family] || 0) + 1; });
    var opts = Object.keys(fams).sort().map(function (f) {
      return '<option value="' + esc(f) + '">' + esc(f) + ' (' + fams[f] + ')</option>';
    }).join('');
    $('family').innerHTML = '<option value="">All families / 全部科</option>' + opts;
    $('family').value = state.family;
  }

  function bind() {
    $('q').addEventListener('input', function (e) {
      state.q = e.target.value.trim(); state.page = 1; apply(); writeUrl();
    });
    $('family').addEventListener('change', function (e) {
      state.family = e.target.value; state.page = 1; apply(); writeUrl();
    });
    $('gap').addEventListener('change', function (e) {
      state.gap = e.target.value; state.pos = ''; state.page = 1; apply(); writeUrl();
    });
    $('hostsrc').addEventListener('change', function (e) {
      state.hostsrc = e.target.value; state.page = 1; apply(); writeUrl();
    });
    [['f-vector', 'vector'], ['f-photo', 'photo'], ['f-symptom', 'symptom'], ['f-dpv', 'dpv'], ['f-evidence', 'evidence']]
      .forEach(function (pair) {
        $(pair[0]).addEventListener('change', function (e) {
          state.flags[pair[1]] = e.target.checked; state.page = 1; apply();
        });
      });
    $('reset').addEventListener('click', function () {
      state.q = ''; state.family = ''; state.gap = ''; state.pos = ''; state.hostsrc = ''; state.page = 1;
      state.flags = { vector: false, photo: false, symptom: false, dpv: false, evidence: false };
      $('q').value = ''; $('family').value = ''; $('gap').value = ''; $('hostsrc').value = '';
      ['f-vector', 'f-photo', 'f-symptom', 'f-dpv', 'f-evidence'].forEach(function (id) { $(id).checked = false; });
      apply(); writeUrl();
    });
    $('csv').addEventListener('click', exportCsv);
    $('prev').addEventListener('click', function () { if (state.page > 1) { state.page--; render(); } });
    $('next').addEventListener('click', function () {
      if (state.page * PAGE_SIZE < state.view.length) { state.page++; render(); }
    });
    $('kpis').addEventListener('click', function (e) {
      var card = e.target.closest('[data-pos]'); if (!card) return;
      var key = card.getAttribute('data-pos');
      state.pos = (state.pos === key) ? '' : key;
      state.gap = ''; $('gap').value = ''; state.page = 1;
      apply(); writeUrl();
    });
    $('gapbars').addEventListener('click', function (e) {
      var bar = e.target.closest('[data-gap]'); if (!bar) return;
      var key = bar.getAttribute('data-gap');
      state.gap = (state.gap === key) ? '' : key;
      state.pos = ''; $('gap').value = state.gap; state.page = 1;
      apply(); writeUrl();
    });
    document.querySelectorAll('th[data-sort]').forEach(function (th) {
      th.addEventListener('click', function () {
        var key = th.getAttribute('data-sort');
        if (state.sort === key) state.dir = -state.dir;
        else { state.sort = key; state.dir = (key === 'ictv_name' || key === 'family') ? 1 : -1; }
        state.page = 1; apply();   // 2026-11-29 fix: 排序在 apply() 内完成，点表头必须重跑 apply
      });
    });
  }

  function apply() {
    buildKpis();
    buildGapBars();
    var q = (state.q || '').trim();
    state.view = state.rows.filter(function (r) {
      if (q && !VS.matches(q, [r.ictv_name, r.family, r.genus, r.ncbi_names])) return false;
      if (state.family && r.family !== state.family) return false;
      if (state.hostsrc && String(r.host_source || '').toLowerCase() !== state.hostsrc) return false;
      if (state.pos && !positive(r, state.pos)) return false;
      if (state.gap === 'any') { if ((r.n_dims_present || 0) >= 10) return false; }
      else if (state.gap) {
        var gapKey = state.gap;
        if (gapKey === 'gap_vector' && r.gap_vector_taxon != null) gapKey = 'gap_vector_taxon';
        if (gapKey === 'gap_structure' && r.gap_structure_applicable != null) gapKey = 'gap_structure_applicable';
        if (Number(r[gapKey] || 0) !== 1) return false;
      }
      if (state.flags.vector && (r.has_vector_taxon != null ? r.has_vector_taxon : r.has_vector || 0) !== 1) return false;
      if (state.flags.photo && (r.photos_count || 0) <= 0) return false;
      if (state.flags.symptom && (r.has_symptom || 0) !== 1) return false;
      if (state.flags.dpv && (r.has_dpv || 0) !== 1) return false;
      if (state.flags.evidence && (r.evidence_count || 0) <= 0) return false;
      return true;
    });
    state.view.sort(function (a, b) {
      var v = cmp(a[state.sort], b[state.sort]);
      return v === 0 ? cmp(a.ictv_name, b.ictv_name) : v * state.dir;
    });
    var maxPage = Math.max(1, Math.ceil(state.view.length / PAGE_SIZE));
    if (state.page > maxPage) state.page = maxPage;
    render();
  }

  function hostSourceLabel(v) {
    v = String(v || '').toLowerCase();
    if (v === 'ictv') return 'ICTV';
    if (v === 'ncbi') return 'NCBI';
    if (v === 'other') return 'OTHER';
    return '–';
  }
  function hostSourceTitle(v) {
    v = String(v || '').toLowerCase();
    if (v === 'ictv') return 'Matched to ICTV VMR MSL41 Host source';
    if (v === 'ncbi') return 'NCBI latest update / GenBank metadata (not yet matched in ICTV VMR MSL41)';
    if (v === 'other') return 'curated / literature / unknown host';
    return '';
  }

  function render() {
    var start = (state.page - 1) * PAGE_SIZE;
    var slice = state.view.slice(start, start + PAGE_SIZE);
    $('tbody').innerHTML = slice.length ? slice.map(function (r) {
      var pres = presentSet(r);
      var missing = DIMS.filter(function (d) { return !pres.has(d.key); }).map(function (d) { return d.label; });
      var cov = r.n_dims_present || 0;
      var covClass = cov >= 8 ? 'high' : (cov >= 5 ? 'mid' : 'low');
      var name = encodeURIComponent(r.ictv_name || '');
      var sem = semTooltip(r);
      var hostSem = semParts(r, 'host');
      var vectorSem = semParts(r, 'vector');
      var structureSem = semParts(r, 'structure');
      var structureAbsence = absenceValue(r, 'structure');
      var hostTitle = 'curated ' + num(r.n_hosts_curated) + ' / metadata ' + num(r.n_hosts_metadata)
        + (r.host_source ? ' · source ' + hostSourceLabel(r.host_source) : '')
        + (hostSem ? ' · ' + hostSem : '');
      var vectorTitle = 'vector status: ' + (r.vector_status || 'n/a')
        + (vectorSem ? ' · ' + vectorSem : '');
      var structureCell = structureAbsence === 'not_applicable'
        ? '<span title="' + esc(structureSem || 'not applicable') + '">n/a</span>'
        : num(r.structure_proteins);
      var covTitle = 'Missing: ' + (missing.join(', ') || 'none') + (sem ? ' · ' + sem : '');
      var links = '<a href="/viruspage/?q=' + name + '" title="Open entity page">Entity</a>';
      if ((r.evidence_count || 0) > 0) {
        links += ' · <a href="/evidence/?virus=' + name + '" title="Candidate evidence records">Evidence</a>';
      }
      return '<tr>'
        + '<td class="vname"><a href="/viruspage/?q=' + name + '">' + esc(r.ictv_name) + '</a>'
        + ((r.evidence_count || 0) > 0 ? '<span class="evbadge" title="Candidate evidence records">' + num(r.evidence_count) + ' ev</span>' : '')
        + '</td>'
        + '<td class="fam" title="' + esc(r.genus || '') + '">' + esc(r.family || '–') + '</td>'
        + '<td class="num">' + num(r.n_full) + '</td>'
        + '<td class="num">' + num(r.n_complete) + '</td>'
        + '<td class="num" title="' + esc(hostTitle) + '">' + num(r.n_hosts_curated || r.n_hosts_metadata) + '</td>'
        + '<td><span class="hs-tag hs-' + esc(String(r.host_source || '').toLowerCase() || 'none') + '" title="' + esc(hostSourceTitle(r.host_source)) + '">' + esc(hostSourceLabel(r.host_source)) + '</span></td>'
        + '<td class="num" title="' + esc(vectorTitle) + '">' + num(r.n_vector_rel) + '</td>'
        + '<td class="num">' + num(r.primers_count) + '</td>'
        + '<td class="num">' + structureCell + '</td>'
        + '<td class="num">' + num(r.photos_count) + '</td>'
        + '<td class="num">' + ((r.has_dpv || 0) === 1 ? '✓' : '–') + '</td>'
        + '<td class="num" title="tracked / Europe PMC: ' + num(r.n_papers) + ' / ' + num(r.n_epmc) + '">' + num(r.n_papers) + '</td>'
        + '<td><span class="covbadge ' + covClass + '" title="' + esc(covTitle) + '">' + cov + '/10</span>'
        + absenceMarks(r) + '</td>'
        + '<td class="num">' + (r.priority_score == null ? '–' : Number(r.priority_score).toFixed(1)) + '</td>'
        + '<td style="white-space:nowrap">' + links + '</td>'
        + '</tr>';
    }).join('') : '<tr><td colspan="15" style="padding:30px;text-align:center;color:#8a99a8">No species match these filters.</td></tr>';

    var end = Math.min(start + PAGE_SIZE, state.view.length);
    $('pginfo').textContent = state.view.length
      ? ('Showing ' + (start + 1).toLocaleString() + '–' + end.toLocaleString() + ' of ' + state.view.length.toLocaleString())
      : 'No rows';
    $('prev').disabled = state.page <= 1;
    $('next').disabled = end >= state.view.length;
    document.querySelectorAll('th[data-sort]').forEach(function (th) {
      var on = th.getAttribute('data-sort') === state.sort;
      th.textContent = th.textContent.replace(/ [▲▼]$/, '') + (on ? (state.dir > 0 ? ' ▲' : ' ▼') : '');
    });
  }

  function exportCsv() {
    var cols = ['ictv_name', 'family', 'genus', 'n_full', 'n_complete', 'n_hosts_curated', 'host_source', 'n_vector_rel',
      'primers_count', 'structure_proteins', 'photos_count', 'has_dpv', 'n_papers', 'n_epmc', 'has_epmc', 'n_dims_present',
      'priority_score', 'evidence_count'];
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
    a.download = 'plant_virus_coverage_' + new Date().toISOString().slice(0, 10) + '.csv';
    a.click();
    setTimeout(function () { URL.revokeObjectURL(a.href); }, 1000);
  }

  // ICTV / NCBI alias index: search keeps working before it lands (plain
  // substring), then upgrades to alias + fuzzy matching.
  if (window.VirusSearch) {
    VS.load().then(function () { if (state.q) { apply(); render(); } });
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', load);
  else load();
})();
