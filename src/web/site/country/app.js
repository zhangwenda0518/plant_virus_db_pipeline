/* Country view — virus regulatory status + reported viruses + recent outbreak context */
(function () {
  'use strict';
  var state = {
    status: [], jurs: [], events: [], reported: {}, memberIndex: null, qpdFiles: null,
    countryNames: {}, iso3: 'CHN',
    covq: '', covfilter: '', regq: '', regstatus: '', reportedAll: false, eventsAll: false
  };
  function $(id) { return document.getElementById(id); }
  function esc(s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  }
  function num(v) { return Number(v || 0).toLocaleString('en-US'); }
  function nameFor(iso) {
    if (!iso) return '';
    return state.countryNames[String(iso).toUpperCase()] || iso;
  }
  function load() {
    var urls = ['/data/virus_regulatory_status.json', '/data/virus_regulatory_jurisdictions.json',
      '/data/outbreak_context.json', '/data/virus_country_reported.json', '/data/wto_member_index.json',
      '/data/qpd_country_files.json', '/data/country_names.json'];
    Promise.all(urls.map(function (u) {
      return fetch(u, { cache: 'no-cache' }).then(function (r) {
        if (!r.ok) throw new Error(u + ' → HTTP ' + r.status);
        return r.json();
      });
    })).then(function (out) {
      state.status = out[0] || [];
      state.jurs = out[1] || [];
      state.events = out[2] || [];
      state.reported = out[3] || {};
      state.memberIndex = out[4] || {};
      state.qpdFiles = out[5] || {};
      state.countryNames = (out[6] || {}).names || {};
      init();
    }).catch(function (err) {
      $('err').hidden = false;
      $('err').textContent = 'Failed to load country data: ' + err.message;
    });
  }
  function init() {
    var countries = new Set(['EU']);
    state.jurs.forEach(function (j) {
      if (j.iso3) countries.add(j.iso3);
      (j.applies_to || []).forEach(function (c) { if (c) countries.add(c); });
    });
    Object.keys(state.reported || {}).forEach(function (c) { if (c) countries.add(c); });
    state.events.forEach(function (e) { if (e.country_iso3) countries.add(e.country_iso3); });
    var list = Array.from(countries).sort();
    var p = new URLSearchParams(location.search);
    state.iso3 = (p.get('iso3') || 'CHN').toUpperCase();
    if (list.indexOf(state.iso3) === -1) state.iso3 = 'CHN';
    $('iso3').innerHTML = list.map(function (c) {
      var j = sourceFor(c);
      var label = nameFor(c) || (j ? (j.jurisdiction_name || c) : c);
      return '<option value="' + esc(c) + '">' + esc(label) + '</option>';
    }).join('');
    $('iso3').value = state.iso3;
    $('iso3').addEventListener('change', function (e) {
      state.iso3 = e.target.value;
      state.reportedAll = false;
      state.eventsAll = false;
      state.regq = '';
      state.regstatus = '';
      $('regq').value = '';
      $('regstatus').value = '';
      try { history.replaceState(null, '', '?iso3=' + encodeURIComponent(state.iso3)); } catch (e2) { /* noop */ }
      render();
    });
    $('covq').addEventListener('input', function (e) { state.covq = e.target.value.trim().toLowerCase(); renderCoverage(); });
    $('covfilter').addEventListener('change', function (e) { state.covfilter = e.target.value; renderCoverage(); });
    $('covcsv').addEventListener('click', downloadCoverageCsv);
    $('regq').addEventListener('input', function (e) { state.regq = e.target.value.trim().toLowerCase(); render(); });
    $('regstatus').addEventListener('change', function (e) { state.regstatus = e.target.value; render(); });
    $('reported').addEventListener('click', function (e) {
      if (e.target && e.target.id === 'reported-toggle') { state.reportedAll = !state.reportedAll; render(); }
    });
    $('events').addEventListener('click', function (e) {
      if (e.target && e.target.id === 'events-toggle') { state.eventsAll = !state.eventsAll; render(); }
    });
    render();
  }
  function rowsFor(iso) {
    return state.status.filter(function (r) {
      if (iso === 'EU') return r.jurisdiction_id === 'EU';
      if ((r.iso3 || '') === iso) return true;
      return (r.applies_to || []).indexOf(iso) !== -1;
    });
  }
  function sourceFor(iso) {
    return state.jurs.find(function (j) {
      if (iso === 'EU') return j.jurisdiction_id === 'EU';
      if ((j.iso3 || '') === iso) return true;
      return (j.applies_to || []).indexOf(iso) !== -1;
    });
  }
  function virusEvents(iso) {
    return state.events.filter(function (e) {
      if (e.country_iso3 !== iso) return false;
      return !!e.virus_ictv_name || /virus|viroid/i.test(e.title || '');
    });
  }
  function coverageKind(j) {
    var c = j.coverage || '';
    if (c.indexOf('complete_') === 0) return ['entry', 'Entry-level · complete'];
    if (c.indexOf('partial_') === 0) return ['partial', 'Entry-level · partial'];
    if (c === 'seed') return ['seed', 'Entry-level · seed'];
    if (c === 'entry_level_qpests') return ['entry', 'Entry-level · QPests'];
    if (c === 'entry_level_official') return ['entry', 'Entry-level · official'];
    if (c === 'entry_level_legacy') return ['partial', 'Entry-level · legacy'];
    if (c === 'source-linked') return ['source', 'Source-linked only'];
    return ['source', c || 'unknown'];
  }
  function coverageTag(j) {
    var k = coverageKind(j);
    return '<span class="covtag cov-' + esc(k[0]) + '" title="' + esc(j.coverage || '') + '">' + esc(k[1]) + '</span>';
  }
  function eventsForJur(j) {
    var isos = j.jurisdiction_id === 'EU' ? (j.applies_to || []).slice() : [j.iso3];
    return state.events.filter(function (e) {
      return isos.indexOf(e.country_iso3) !== -1 && (!!e.virus_ictv_name || /virus|viroid/i.test(e.title || ''));
    }).length;
  }
  function coverageRows() {
    var q = state.covq;
    return state.jurs.slice().sort(function (a, b) {
      var d = Number(b.n_entries || 0) - Number(a.n_entries || 0);
      return d || (a.jurisdiction_name || '').localeCompare(b.jurisdiction_name || '');
    }).filter(function (j) {
      var kind = coverageKind(j)[0];
      if (state.covfilter === 'entry' && kind === 'source') return false;
      if (state.covfilter === 'source' && kind !== 'source') return false;
      if (!q) return true;
      return [j.jurisdiction_name, j.jurisdiction_id, j.iso3, j.region, j.authority, j.list_name, j.coverage]
        .join(' ').toLowerCase().indexOf(q) !== -1;
    });
  }
  function csvCell(v) {
    var s = String(v == null ? '' : v);
    return /[",\n]/.test(s) ? '"' + s.replace(/"/g, '""') + '"' : s;
  }
  function downloadCoverageCsv() {
    var head = ['jurisdiction', 'id', 'iso3', 'region', 'coverage', 'coverage_label', 'own_entries',
      'viruses', 'reported_top40', 'outbreak_events', 'last_checked', 'official_url'];
    var lines = [head.join(',')];
    coverageRows().forEach(function (j) {
      var iso = j.jurisdiction_id === 'EU' ? 'EU' : (j.iso3 || '');
      lines.push([j.jurisdiction_name, j.jurisdiction_id, j.iso3, j.region, j.coverage,
        coverageKind(j)[1], j.n_entries || 0, j.n_viruses || 0,
        (state.reported[iso] || []).length, eventsForJur(j), j.last_checked, j.official_url]
        .map(csvCell).join(','));
    });
    var blob = new Blob([lines.join('\n')], { type: 'text/csv;charset=utf-8' });
    var a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    a.download = 'pvdb_jurisdiction_coverage.csv';
    document.body.appendChild(a); a.click(); a.remove();
    setTimeout(function () { URL.revokeObjectURL(a.href); }, 1000);
  }
  function renderCoverage() {
    var rows = coverageRows();
    var entry = state.jurs.filter(function (j) { return coverageKind(j)[0] !== 'source'; }).length;
    $('covkpis').innerHTML = [
      ['Jurisdictions', state.jurs.length], ['Entry-level', entry],
      ['Source-linked', state.jurs.length - entry], ['Curated rows', state.status.length]
    ].map(function (it) {
      return '<div class="kpi"><b>' + num(it[1]) + '</b><span>' + esc(it[0]) + '</span></div>';
    }).join('');
    $('covbody').innerHTML = rows.map(function (j) {
      var iso = j.jurisdiction_id === 'EU' ? 'EU' : (j.iso3 || '');
      var reported = (state.reported[iso] || []).length;
      var ev = eventsForJur(j);
      var href = j.official_url ? '<a href="' + esc(j.official_url) + '" target="_blank" rel="noopener" onclick="event.stopPropagation()">official ↗</a>' : '—';
      return '<tr data-iso="' + esc(iso) + '">'
        + '<td><b>' + esc(j.jurisdiction_name || j.jurisdiction_id) + '</b>'
        + (j.list_name ? '<div style="font-size:10.5px;color:#8a99a8">' + esc(j.list_name) + '</div>' : '') + '</td>'
        + '<td>' + esc(j.region || '—') + '</td>'
        + '<td>' + coverageTag(j) + '</td>'
        + '<td class="num">' + num(j.n_entries) + '</td>'
        + '<td class="num">' + num(j.n_viruses) + '</td>'
        + '<td class="num">' + num(reported) + '</td>'
        + '<td class="num">' + num(ev) + '</td>'
        + '<td>' + esc(j.last_checked || '—') + '</td>'
        + '<td>' + href + '</td></tr>';
    }).join('') || '<tr><td colspan="9" class="empty">No jurisdiction matches this filter.</td></tr>';
    Array.prototype.forEach.call($('covbody').querySelectorAll('tr[data-iso]'), function (tr) {
      tr.addEventListener('click', function () {
        var iso = tr.getAttribute('data-iso');
        if (!iso) return;
        state.iso3 = iso;
        state.reportedAll = false;
        state.eventsAll = false;
        state.regq = '';
        state.regstatus = '';
        $('regq').value = '';
        $('regstatus').value = '';
        $('iso3').value = iso;
        try { history.replaceState(null, '', '?iso3=' + encodeURIComponent(iso)); } catch (e) { /* noop */ }
        render();
        window.scrollTo({ top: 0, behavior: 'smooth' });
      });
    });
  }
  function render() {
    var iso = state.iso3;
    var rows = rowsFor(iso);
    var events = virusEvents(iso);
    var src = sourceFor(iso);
    var quarantine = rows.filter(function (r) { return r.status_group === 'quarantine'; }).length;
    var rnqp = rows.filter(function (r) { return r.status_group === 'rnqp'; }).length;
    var viruses = new Set(rows.map(function (r) { return r.virus_ictv_name || r.virus_name_raw; }));
    var reported = state.reported[iso] || [];
    var mi = (state.memberIndex && state.memberIndex.members) || [];
    var member = mi.find(function (m) { return m.iso3 === iso; });
    var spsInfo = $('spsinfo'), spsLink = $('spsLink');
    if (spsInfo && spsLink) {
      if (member) {
        spsInfo.innerHTML = '<b>' + num(member.n) + '</b> SPS notifications · notifying member: <b>' + esc(member.member) + '</b>'
          + (member.latest ? ' · latest ' + esc(member.latest) : '') + '. Each row links to the WTO document.';
        spsLink.href = '/alerts/?member=' + encodeURIComponent(member.member) + '&sps=1';
        spsLink.hidden = false;
      } else {
        spsInfo.innerHTML = 'No WTO ePing notifying-member record matched this jurisdiction yet. '
          + '<a href="/alerts/?sps=1">Browse all SPS notifications →</a>';
        spsLink.hidden = true;
      }
    }
    var qf = (state.qpdFiles && state.qpdFiles.countries) || [];
    var isoAlias = { USA: 'United States of America', EU: 'European Union', KOR: 'Republic of Korea',
      RUS: 'Russian Federation', IRN: 'Iran', LAO: "Lao People's Democratic Republic", MDA: 'Moldova',
      CZE: 'Czechia', NLD: 'Netherlands', DEU: 'Germany', FRA: 'France', GBR: 'United Kingdom' };
    var want = isoAlias[iso] || ((src && src.jurisdiction_name) || iso);
    var rec = qf.find(function (r) { return (r.country || '').toLowerCase() === want.toLowerCase(); });
    var rfInfo = $('regfileinfo'), rfQpd = $('regFileQpd');
    if (rfInfo && rfQpd) {
      if (rec && rec.found_docs && rec.found_docs.length && (!rec.files || !rec.files.length)) {
        rfInfo.innerHTML = rec.found_docs.map(function (f) {
          return '<a href="' + esc(f.url) + '" target="_blank" rel="noopener">' + esc(f.title || f.provider || 'document') + ' ↗</a>';
        }).join(' · ') + ' <span class="muted">(auto-found &amp; judged · ' + esc(rec.found_docs[0].verdict || '') + ' — verify before citing)</span>';
        rfQpd.href = rec.qpd_url || '#'; rfQpd.hidden = false;
      } else if (rec && rec.files && rec.files.length) {
        rfInfo.innerHTML = rec.files.map(function (f) {
          return '<a href="' + esc(f.url) + '" target="_blank" rel="noopener">' + esc(f.label || 'Download') + ' ↓</a>';
        }).join(' · ') + ' <span class="muted">(QPD-hosted copy — verify against the official national text)</span>';
        rfQpd.href = rec.qpd_url || '#'; rfQpd.hidden = false;
      } else if (rec) {
        var wt = (rec.wto_docs || []).map(function (w) {
          return '<a href="' + esc(w.url) + '" target="_blank" rel="noopener">' + esc(w.symbol || 'WTO doc') + '</a>';
        }).join(' · ');
        rfInfo.innerHTML = (wt
          ? 'No QPD-hosted file; latest WTO SPS notification documents for <b>' + esc(rec.wto_member || rec.country) + '</b>: ' + wt
          : 'QPD has no hosted regulation file and no WTO SPS document matched for this country/region yet.')
          + ' <a href="' + esc(rec.qpd_url) + '" target="_blank" rel="noopener">QPD country page ↗</a>';
        rfQpd.hidden = true;
      } else {
        rfInfo.innerHTML = 'Not matched to a QPD country/region record. '
          + '<a href="https://qpests.insect-genome.com/countries/" target="_blank" rel="noopener">QPD countries ↗</a>';
        rfQpd.hidden = true;
      }
    }

    $('banner').innerHTML = rows.length
      ? '<b>' + esc(nameFor(iso)) + ':</b> ' + num(rows.length) + ' official regulatory rows from '
        + esc(src ? (src.list_name || src.authority) : 'official sources') + '. '
        + (iso !== 'EU' && (src && src.jurisdiction_id === 'EU')
          ? 'These are EU-level rules; national additions are not yet curated. ' : '')
        + (src && src.last_checked ? 'Last checked ' + esc(src.last_checked) + '. ' : '')
        + 'Regulatory status is not an outbreak report.'
      : '<b>' + esc(nameFor(iso)) + ':</b> no entry-level regulatory rows curated yet. '
        + (src ? 'Official source registered: ' + esc(src.authority || '') + '. ' : 'No official source registered yet. ')
        + (src && src.last_checked ? 'Last checked ' + esc(src.last_checked) + '. ' : '')
        + 'A missing row means not yet curated, not “non-regulated”.';
    $('sourceLink').href = src ? src.official_url : '#';
    $('sourceLink').style.display = src ? '' : 'none';
    $('alertsLink').href = '/alerts/?country=' + encodeURIComponent(iso);

    $('kpis').innerHTML = [
      ['Regulatory rows', rows.length], ['Viruses', viruses.size],
      ['Quarantine', quarantine], ['RNQP', rnqp], ['Outbreak reports', events.length],
      ['Reported viruses (top)', reported.length]
    ].map(function (it) {
      return '<div class="kpi"><b>' + num(it[1]) + '</b><span>' + esc(it[0]) + '</span></div>';
    }).join('');

    var tableRows = rows.filter(function (r) {
      if (state.regstatus && r.status_group !== state.regstatus) return false;
      if (!state.regq) return true;
      return [r.virus_name_raw, r.virus_ictv_name, r.section, r.status_raw, r.jurisdiction_name]
        .join(' ').toLowerCase().indexOf(state.regq) !== -1;
    });
    $('regcount').textContent = rows.length ? 'Showing ' + num(tableRows.length) + ' of ' + num(rows.length) + ' rows' : '';
    $('statusbody').innerHTML = tableRows.length ? tableRows.map(function (r) {
      var name = r.virus_ictv_name || r.virus_name_raw;
      var entity = r.virus_ictv_name ? '/viruspage/?q=' + encodeURIComponent(r.virus_ictv_name) : '';
      return '<tr><td><b>' + (entity ? '<a href="' + entity + '">' + esc(name) + '</a>' : esc(name)) + '</b>'
        + (r.virus_ictv_name && r.virus_ictv_name !== r.virus_name_raw
          ? '<div style="font-size:10.5px;color:#8a99a8">' + esc(r.virus_name_raw) + '</div>' : '') + '</td>'
        + '<td>' + esc(r.jurisdiction_name) + '</td>'
        + '<td><span class="st st-' + esc(r.status_group) + '">' + esc(r.status_raw) + '</span></td>'
        + '<td>' + (r.year_added || '—') + '</td>'
        + '<td>' + esc((r.section || '').slice(0, 38)) + '</td>'
        + '<td><a href="' + esc(r.source_url) + '" target="_blank" rel="noopener">official ↗</a></td>'
        + '<td>' + (entity ? '<a href="' + entity + '">Entity</a>' : '—') + '</td></tr>';
    }).join('') : '<tr><td colspan="7" class="empty">No regulatory rows match this filter.</td></tr>';

    var evShown = state.eventsAll ? events : events.slice(0, 15);
    $('events').innerHTML = evShown.length ? evShown.map(function (e) {
      return '<div class="ev"><span class="d">' + esc(e.date || 'date unknown') + '</span>'
        + '<a href="' + esc(e.source_url || '#') + '" target="_blank" rel="noopener">' + esc(e.title) + '</a>'
        + '<div class="s">' + esc(e.source_name) + ' · ' + esc(e.tier) + ' · ' + esc(e.status) + '</div></div>';
    }).join('') + (events.length > 15 ? '<button id="events-toggle" style="margin-top:8px;border:1px solid #cfdae4;border-radius:8px;padding:5px 9px;background:#fff;cursor:pointer;font-size:11.5px">'
      + (state.eventsAll ? 'Show first 15' : 'Show all ' + events.length) + '</button>' : '')
      : '<div class="empty">No outbreak-context events for this country in the current snapshot.</div>';

    var repShown = state.reportedAll ? reported : reported.slice(0, 20);
    $('reported').innerHTML = repShown.length ? repShown.map(function (x) {
      return '<div class="ev"><a href="/viruspage/?q=' + encodeURIComponent(x.virus) + '">' + esc(x.virus) + '</a>'
        + ' <span class="s">' + num(x.count) + ' records</span></div>';
    }).join('') + (reported.length > 20 ? '<button id="reported-toggle" style="margin-top:8px;border:1px solid #cfdae4;border-radius:8px;padding:5px 9px;background:#fff;cursor:pointer;font-size:11.5px">'
      + (state.reportedAll ? 'Show top 20' : 'Show all ' + reported.length) + '</button>' : '')
      : '<div class="empty">No virus sequence records for this country in the current snapshot.</div>';

    renderCoverage();
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', load);
  else load();
})();
