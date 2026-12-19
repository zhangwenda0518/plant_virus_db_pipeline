/* QPD benchmark page — docs/data/qpd_virus_taxa.json + qpd_countries.json */
(function () {
  'use strict';
  var TAXA_PAGE = 50, COUNTRY_PAGE = 30;
  var state = {
    taxa: [], countries: [],
    tq: '', tphylum: '', tmatch: '', tscope: '', tpage: 1,
    cq: '', cstatus: '', cregion: '', cpage: 1
  };
  function $(id) { return document.getElementById(id); }
  function esc(s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  }
  function num(v) { return Number(v || 0).toLocaleString('en-US'); }
  function uniq(values) {
    var seen = {}, out = [];
    values.forEach(function (v) { if (v && !seen[v]) { seen[v] = 1; out.push(v); } });
    return out.sort(function (a, b) { return a.localeCompare(b); });
  }
  function load() {
    Promise.all([
      fetch('/data/qpd_virus_taxa.json', { cache: 'no-cache' }).then(function (r) {
        if (!r.ok) throw new Error('qpd_virus_taxa.json HTTP ' + r.status); return r.json();
      }),
      fetch('/data/qpd_countries.json', { cache: 'no-cache' }).then(function (r) {
        if (!r.ok) throw new Error('qpd_countries.json HTTP ' + r.status); return r.json();
      })
    ]).then(function (out) {
      state.taxa = out[0].taxa || [];
      state.countries = out[1].countries || [];
      window.QPD_SNAPSHOT = out[0].generated_at || '';
      init();
    }).catch(function (err) {
      $('err').hidden = false;
      $('err').textContent = 'Failed to load QPD data: ' + err.message;
    });
  }
  function init() {
    $('tphylum').innerHTML = '<option value="">All phyla / 全部门</option>'
      + uniq(state.taxa.map(function (x) { return x.qpd_phylum; })).map(function (v) {
        return '<option value="' + esc(v) + '">' + esc(v) + '</option>';
      }).join('');
    $('cregion').innerHTML = '<option value="">All regions / 全部地区</option>'
      + uniq(state.countries.map(function (x) { return x.region; })).map(function (v) {
        return '<option value="' + esc(v) + '">' + esc(v) + '</option>';
      }).join('');
    $('kpis').innerHTML = [
      ['QPD taxa', state.taxa.length],
      ['Viral taxa', state.taxa.filter(function (x) { return x.qpd_is_viral; }).length],
      ['Plant virus taxa', state.taxa.filter(function (x) { return x.qpd_plant_scope === 'plant_virus'; }).length],
      ['Animal/insect viruses', state.taxa.filter(function (x) { return x.qpd_plant_scope === 'animal_virus'; }).length],
      ['Non-viral in QPD', state.taxa.filter(function (x) { return !x.qpd_is_viral; }).length],
      ['Matched locally', state.taxa.filter(function (x) { return x.local_match !== 'none'; }).length],
      ['Plant taxa missing locally', state.taxa.filter(function (x) { return x.qpd_plant_scope === 'plant_virus' && x.local_match === 'none'; }).length],
      ['Countries/regions', state.countries.length],
      ['With files', state.countries.filter(function (c) { return (c.files || []).length || /Download|Multiple/.test(c.regulation_file_status || ''); }).length],
      ['N/A', state.countries.filter(function (c) { return c.regulation_file_status === 'N/A'; }).length]
    ].map(function (it) {
      return '<div class="kpi"><b>' + num(it[1]) + '</b><span>' + esc(it[0]) + '</span></div>';
    }).join('');
    $('snap').textContent = (window.QPD_SNAPSHOT || '2026-11-17');

    $('tq').addEventListener('input', function (e) { state.tq = e.target.value.trim().toLowerCase(); state.tpage = 1; renderTaxa(); });
    $('tphylum').addEventListener('change', function (e) { state.tphylum = e.target.value; state.tpage = 1; renderTaxa(); });
    $('tmatch').addEventListener('change', function (e) { state.tmatch = e.target.value; state.tpage = 1; renderTaxa(); });
    $('tscope').addEventListener('change', function (e) { state.tscope = e.target.value; state.tpage = 1; renderTaxa(); });
    $('treset').addEventListener('click', function () {
      state.tq = state.tphylum = state.tmatch = state.tscope = ''; state.tpage = 1;
      $('tq').value = ''; $('tphylum').value = ''; $('tmatch').value = ''; $('tscope').value = '';
      renderTaxa();
    });
    $('tprev').addEventListener('click', function () { if (state.tpage > 1) { state.tpage--; renderTaxa(); } });
    $('tnext').addEventListener('click', function () { state.tpage++; renderTaxa(); });

    $('cq').addEventListener('input', function (e) { state.cq = e.target.value.trim().toLowerCase(); state.cpage = 1; renderCountries(); });
    $('cstatus').addEventListener('change', function (e) { state.cstatus = e.target.value; state.cpage = 1; renderCountries(); });
    $('cregion').addEventListener('change', function (e) { state.cregion = e.target.value; state.cpage = 1; renderCountries(); });
    $('creset').addEventListener('click', function () {
      state.cq = state.cstatus = state.cregion = ''; state.cpage = 1;
      $('cq').value = ''; $('cstatus').value = ''; $('cregion').value = '';
      renderCountries();
    });
    $('cprev').addEventListener('click', function () { if (state.cpage > 1) { state.cpage--; renderCountries(); } });
    $('cnext').addEventListener('click', function () { state.cpage++; renderCountries(); });

    renderTaxa();
    renderCountries();
  }
  function filteredTaxa() {
    var q = state.tq;
    return state.taxa.filter(function (x) {
      if (state.tphylum && x.qpd_phylum !== state.tphylum) return false;
      if (state.tmatch === 'yes' && x.local_match === 'none') return false;
      if (state.tmatch === 'no' && x.local_match !== 'none') return false;
      if (state.tscope && x.qpd_plant_scope !== state.tscope) return false;
      if (!q) return true;
      return [x.qpd_name, x.qpd_common_name, x.qpd_phylum, x.qpd_class, x.qpd_order,
        x.local_name, x.local_family].join(' ').toLowerCase().indexOf(q) !== -1;
    }).sort(function (a, b) { return a.qpd_name.localeCompare(b.qpd_name); });
  }
  function renderTaxa() {
    var rows = filteredTaxa();
    var pages = Math.max(1, Math.ceil(rows.length / TAXA_PAGE));
    if (state.tpage > pages) state.tpage = pages;
    var start = (state.tpage - 1) * TAXA_PAGE;
    $('taxacount').textContent = '· ' + num(rows.length) + ' / ' + num(state.taxa.length);
    $('trows').innerHTML = rows.slice(start, start + TAXA_PAGE).map(function (x) {
      var local = x.local_match === 'none'
        ? (x.local_canonical
          ? '<span class="tag tag-no">canonical only</span><div class="muted">' + esc(x.local_canonical) + '</div>'
          : '<span class="tag tag-no">no local match</span>')
        : '<a href="' + esc(x.local_url) + '">' + esc(x.local_name) + '</a>'
          + (x.local_family ? '<div class="muted">' + esc(x.local_family) + '</div>' : '');
      var tax = [x.qpd_phylum, x.qpd_class].filter(Boolean).join(' · ');
      return '<tr>'
        + '<td><b>' + esc(x.qpd_name) + '</b>'
        + (x.qpd_is_viral ? '' : ' <span class="tag tag-nonviral">non-viral</span>')
        + (x.qpd_order ? '<div class="muted">' + esc(x.qpd_order) + '</div>' : '') + '</td>'
        + '<td>' + esc(x.qpd_common_name || '—') + '</td>'
        + '<td>' + esc(tax || '—') + '</td>'
        + '<td>' + esc(x.qpd_rank || '—') + '</td>'
        + '<td>' + local + '</td>'
        + '<td><a href="' + esc(x.qpd_url) + '" target="_blank" rel="noopener">QPD ↗</a>'
        + (x.local_url ? ' · <a href="' + esc(x.local_url) + '">Profile</a>' : '') + '</td>'
        + '</tr>';
    }).join('') || '<tr><td colspan="6" class="muted" style="padding:20px">No taxa match.</td></tr>';
    $('tpage').textContent = rows.length ? ('Showing ' + num(start + 1) + '–' + num(Math.min(start + TAXA_PAGE, rows.length)) + ' of ' + num(rows.length)) : 'No rows';
    $('tprev').disabled = state.tpage <= 1;
    $('tnext').disabled = state.tpage >= pages;
  }
  function filteredCountries() {
    var q = state.cq;
    return state.countries.filter(function (c) {
      if (state.cregion && c.region !== state.cregion) return false;
      var hasFiles = (c.files || []).length > 0;
      if (state.cstatus === 'files' && !hasFiles) return false;
      if (state.cstatus === 'na' && c.regulation_file_status !== 'N/A') return false;
      if (!q) return true;
      return [c.country, c.region, c.regulation_file_status].join(' ').toLowerCase().indexOf(q) !== -1;
    }).sort(function (a, b) { return a.country.localeCompare(b.country); });
  }
  function filesHtml(c) {
    var files = c.files || [];
    if (!files.length) return '<span class="muted">—</span>';
    return files.slice(0, 5).map(function (f) {
      var tag = f.kind === 'wto_sps' ? 'tag-wto' : (f.kind === 'qpd_hosted' ? 'tag-qpd' : 'tag-no');
      var label = f.kind === 'wto_sps' ? 'WTO' : (f.kind === 'qpd_hosted' ? 'QPD hosted' : 'file');
      return '<a href="' + esc(f.url) + '" target="_blank" rel="noopener"><span class="tag ' + tag + '">' + label + ' ↗</span></a>';
    }).join('') + (files.length > 5 ? '<div class="muted">+' + (files.length - 5) + ' more</div>' : '');
  }
  function renderCountries() {
    var rows = filteredCountries();
    var pages = Math.max(1, Math.ceil(rows.length / COUNTRY_PAGE));
    if (state.cpage > pages) state.cpage = pages;
    var start = (state.cpage - 1) * COUNTRY_PAGE;
    $('ccount').textContent = '· ' + num(rows.length) + ' / ' + num(state.countries.length);
    $('crows').innerHTML = rows.slice(start, start + COUNTRY_PAGE).map(function (c) {
      var status = c.regulation_file_status || '—';
      var cls = status === 'N/A' ? 'tag-no' : 'tag-ok';
      return '<tr>'
        + '<td><b>' + esc(c.country) + '</b></td>'
        + '<td>' + esc(c.region || '—') + '</td>'
        + '<td><span class="tag ' + cls + '">' + esc(status) + '</span></td>'
        + '<td>' + esc(c.update_time || '—') + '</td>'
        + '<td>' + filesHtml(c) + '</td>'
        + '<td>' + (c.qpd_url ? '<a href="' + esc(c.qpd_url) + '" target="_blank" rel="noopener">QPD ↗</a>' : '—') + '</td>'
        + '</tr>';
    }).join('') || '<tr><td colspan="6" class="muted" style="padding:20px">No countries match.</td></tr>';
    $('cpage').textContent = rows.length ? ('Showing ' + num(start + 1) + '–' + num(Math.min(start + COUNTRY_PAGE, rows.length)) + ' of ' + num(rows.length)) : 'No rows';
    $('cprev').disabled = state.cpage <= 1;
    $('cnext').disabled = state.cpage >= pages;
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', load);
  else load();
})();
