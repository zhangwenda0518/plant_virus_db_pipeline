/* Coverage Comparison — group-wise coverage profiles from coverage_matrix.json */
(function () {
  'use strict';

  var DIMS = [
    ['sequence', 'Sequence'], ['complete', 'Complete'], ['host', 'Host'], ['vector', 'Vector'],
    ['primer', 'Primer'], ['structure', 'Structure'], ['photo', 'Photo'], ['symptom', 'Symptom'],
    ['dpv', 'DPV'], ['literature', 'Literature']
  ];
  var state = { rows: [], by: 'family', a: '', b: '' };

  function $(id) { return document.getElementById(id); }
  function esc(s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  }
  function num(v) { var n = Number(v); return isFinite(n) ? n.toLocaleString('en-US') : '–'; }
  function keyOf(r) { return (r[state.by] || 'Unknown').trim() || 'Unknown'; }
  function isUnassigned(k) {
    var v = String(k || '').trim().toLowerCase();
    return v === '' || v === 'unknown' || v === 'unassigned' || v === 'na' || v === 'n/a';
  }
  function labelOf(k) {
    if (state.by === 'plant_scope') return String(k) === '1' ? 'Plant-scope' : 'Not plant-scope';
    return isUnassigned(k) ? 'Unassigned' : k;
  }
  function present(r) { return new Set(r.dims_present || []); }
  function hasDim(r, d) { return present(r).has(d); }
  function pct(rows, d) {
    if (!rows.length) return 0;
    var n = rows.filter(function (r) { return hasDim(r, d); }).length;
    return Math.round(n / rows.length * 1000) / 10;
  }
  function countDim(rows, d) { return rows.filter(function (r) { return hasDim(r, d); }).length; }
  function meanCov(rows) {
    if (!rows.length) return 0;
    return rows.reduce(function (s, r) { return s + (r.n_dims_present || 0); }, 0) / rows.length;
  }

  function load() {
    fetch('/data/coverage_matrix.json', { cache: 'no-cache' }).then(function (r) {
      if (!r.ok) throw new Error('HTTP ' + r.status);
      return r.json();
    }).then(function (rows) {
      state.rows = rows || [];
      init();
    }).catch(function (err) {
      $('err').hidden = false;
      $('err').textContent = 'Failed to load coverage matrix: ' + err.message;
    });
  }

  function readUrl() {
    var p = new URLSearchParams(location.search);
    var by = p.get('by');
    if (['family', 'genus', 'host_domain', 'plant_scope'].indexOf(by) >= 0) state.by = by;
  }

  function writeUrl() {
    var p = new URLSearchParams();
    p.set('by', state.by);
    if (state.a) p.set('a', state.a);
    if (state.b) p.set('b', state.b);
    try { history.replaceState(null, '', '?' + p.toString()); } catch (e) { /* noop */ }
  }

  function init() {
    readUrl();
    $('by').value = state.by;
    buildGroupSelects(true);
    bind();
    render();
  }

  function groups() {
    var map = {};
    state.rows.forEach(function (r) {
      var k = keyOf(r);
      map[k] = (map[k] || 0) + 1;
    });
    return Object.keys(map).map(function (k) { return [k, map[k]]; })
      .sort(function (a, b) {
        var ua = isUnassigned(a[0]) ? 1 : 0, ub = isUnassigned(b[0]) ? 1 : 0;
        return ua - ub || b[1] - a[1] || labelOf(a[0]).localeCompare(labelOf(b[0]));
      });
  }

  function buildGroupSelects(useUrl) {
    var gs = groups();
    var opts = gs.map(function (g) {
      return '<option value="' + esc(g[0]) + '">' + esc(labelOf(g[0])) + ' (' + num(g[1]) + ')</option>';
    }).join('');
    $('a').innerHTML = opts;
    $('b').innerHTML = opts;
    var p = new URLSearchParams(location.search);
    var wantA = useUrl ? p.get('a') : state.a;
    var wantB = useUrl ? p.get('b') : state.b;
    var names = gs.map(function (g) { return g[0]; });
    var named = gs.filter(function (g) { return !isUnassigned(g[0]); }).map(function (g) { return g[0]; });
    var defaults = named.length >= 2 ? named : names;
    state.a = names.indexOf(wantA) >= 0 ? wantA : (defaults[0] || '');
    state.b = names.indexOf(wantB) >= 0 ? wantB : (defaults[1] || defaults[0] || '');
    $('a').value = state.a;
    $('b').value = state.b;
  }

  function bind() {
    $('by').addEventListener('change', function (e) {
      state.by = e.target.value; state.a = ''; state.b = '';
      buildGroupSelects(false); render(); writeUrl();
    });
    $('a').addEventListener('change', function (e) { state.a = e.target.value; render(); writeUrl(); });
    $('b').addEventListener('change', function (e) { state.b = e.target.value; render(); writeUrl(); });
    $('swap').addEventListener('click', function () {
      var t = state.a; state.a = state.b; state.b = t;
      $('a').value = state.a; $('b').value = state.b; render(); writeUrl();
    });
    $('reset').addEventListener('click', function () {
      state.by = 'family'; state.a = ''; state.b = ''; $('by').value = 'family';
      buildGroupSelects(false); render(); writeUrl();
    });
  }

  function rowsFor(group) { return state.rows.filter(function (r) { return keyOf(r) === group; }); }

  function render() {
    var A = rowsFor(state.a), B = rowsFor(state.b);
    $('kpis').innerHTML = [
      ['A · ' + labelOf(state.a), A.length], ['A mean coverage', meanCov(A).toFixed(1) + '/10'],
      ['B · ' + labelOf(state.b), B.length], ['B mean coverage', meanCov(B).toFixed(1) + '/10']
    ].map(function (it) {
      return '<div class="kpi"><b>' + esc(it[1]) + '</b><span>' + esc(it[0]) + '</span></div>';
    }).join('');

    renderHeat();
    renderTable(A, B);
    renderGaps('ga', 'gaTitle', 'Top gaps — ' + state.a, A);
    renderGaps('gb', 'gbTitle', 'Top gaps — ' + state.b, B);
  }

  function renderHeat() {
    var byFam = {};
    state.rows.forEach(function (r) {
      var k = (r.family || 'Unknown').trim() || 'Unknown';
      (byFam[k] = byFam[k] || []).push(r);
    });
    var fams = Object.keys(byFam).map(function (k) { return [k, byFam[k]]; })
      .sort(function (a, b) { return b[1].length - a[1].length; }).slice(0, 15);

    var head = '<tr><th>Family</th><th>Species</th>' + DIMS.map(function (d) { return '<th>' + esc(d[1]) + '</th>'; }).join('') + '</tr>';
    var body = fams.map(function (f) {
      var cells = DIMS.map(function (d) {
        var p = pct(f[1], d[0]);
        var alpha = Math.max(0, Math.min(0.62, p / 100 * 0.62));
        var style = 'background:rgba(44,110,73,' + alpha.toFixed(3) + ');color:' + (p > 55 ? '#fff' : '#234') + ';';
        return '<td class="cell' + (p === 0 ? ' low' : '') + '" style="' + style + '" title="' + esc(f[0]) + ' · ' + esc(d[1]) + ': ' + p + '%">' + (p ? p + '%' : '–') + '</td>';
      }).join('');
      return '<tr><td><b>' + esc(f[0]) + '</b></td><td>' + num(f[1].length) + '</td>' + cells + '</tr>';
    }).join('');
    $('heat').innerHTML = '<table><thead>' + head + '</thead><tbody>' + body + '</tbody></table>';
  }

  function renderTable(A, B) {
    $('cmpbody').innerHTML = DIMS.map(function (d) {
      var ca = countDim(A, d[0]), cb = countDim(B, d[0]);
      var pa = pct(A, d[0]), pb = pct(B, d[0]);
      var delta = Math.round((pa - pb) * 10) / 10;
      var cls = delta > 0 ? 'up' : (delta < 0 ? 'down' : 'flat');
      var label = delta > 0 ? 'A stronger' : (delta < 0 ? 'B stronger' : 'even');
      return '<tr><td>' + esc(d[1]) + '</td>'
        + '<td class="num">' + num(ca) + '</td><td class="num">' + pa + '%</td>'
        + '<td class="num">' + num(cb) + '</td><td class="num">' + pb + '%</td>'
        + '<td class="num delta ' + cls + '">' + (delta > 0 ? '+' : '') + delta + '</td>'
        + '<td><div class="bar" title="A ' + pa + '%"><i class="a" style="width:' + pa + '%"></i></div>'
        + '<div class="bar" style="margin-top:2px" title="B ' + pb + '%"><i class="b" style="width:' + pb + '%"></i></div>'
        + '<span style="font-size:10.5px;color:#8a99a8">' + label + '</span></td></tr>';
    }).join('');
  }

  function renderGaps(id, titleId, title, rows) {
    $(titleId).textContent = title + ' (' + rows.length + ')';
    var top = rows.slice().sort(function (a, b) { return (b.priority_score || 0) - (a.priority_score || 0); }).slice(0, 8);
    $(id).innerHTML = top.map(function (r) {
      var pres = present(r);
      var miss = DIMS.filter(function (d) { return !pres.has(d[0]); }).map(function (d) { return d[1]; });
      var name = encodeURIComponent(r.ictv_name || '');
      return '<li><a href="/viruspage/?q=' + name + '">' + esc(r.ictv_name) + '</a>'
        + ' <span style="color:#8a99a8">· priority ' + (r.priority_score == null ? '–' : Number(r.priority_score).toFixed(1)) + '</span>'
        + (miss.length ? '<div class="miss">missing: ' + esc(miss.join(', ')) + '</div>' : '')
        + '</li>';
    }).join('') || '<li style="color:#8a99a8">No species.</li>';
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', load);
  else load();
})();
