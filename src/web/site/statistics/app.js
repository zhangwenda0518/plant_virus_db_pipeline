/* /statistics/ page renderer.
 * Loads /data/statistics.json (snapshot built by scripts/build_statistics.py),
 * then refreshes the visitor map from /data/visitor_map.json when available.
 * Per-dimension coverage lives in /statistics/coverage/ and /statistics/charts/.
 * All dynamic content is inserted with DOM APIs + textContent only.
 */
(function () {
  'use strict';

  var state = {
    doc: null,
    live: null,
    paths: null,
    chart: null
  };

  var ALIAS = {
    'United States': 'United States', 'USA': 'United States', 'U.S.A.': 'United States',
    'Russia': 'Russia', 'Russian Federation': 'Russia',
    'United Kingdom': 'United Kingdom', 'UK': 'United Kingdom',
    'South Korea': 'Korea', 'Korea, Republic of': 'Korea', 'North Korea': 'Dem. Rep. Korea',
    'Czechia': 'Czech Rep.', 'Czech Republic': 'Czech Rep.',
    'Vietnam': 'Vietnam', 'Viet Nam': 'Vietnam',
    'Taiwan': 'Taiwan', 'Iran': 'Iran', 'Bolivia': 'Bolivia', 'Venezuela': 'Venezuela',
    'Tanzania': 'Tanzania', 'DR Congo': 'Dem. Rep. Congo', 'Laos': 'Lao PDR',
    'Brunei': 'Brunei', 'Cape Verde': 'Cape Verde', 'Eswatini': 'Swaziland',
    'North Macedonia': 'Macedonia', 'Micronesia': 'Micronesia', 'Moldova': 'Moldova',
    'Palestine': 'Palestine', "Côte d'Ivoire": "Côte d'Ivoire"
  };

  function lang() {
    try {
      return (window.PVDB_i18n && window.PVDB_i18n.lang()) || 'en';
    } catch (e) {
      return 'en';
    }
  }

  function T(en, zh) {
    return (lang() === 'zh' && zh) ? zh : en;
  }

  function pickLabel(obj) {
    if (!obj) return '';
    if (lang() === 'zh') return obj.label_zh || obj.label || '';
    return obj.label || obj.label_zh || '';
  }

  function fmt(n) {
    if (typeof n !== 'number' || !isFinite(n)) return '\u2014';
    return n.toLocaleString();
  }

  function toNum(v) {
    var n = Number(v);
    return isFinite(n) ? n : 0;
  }

  var UNIT_ZH = {
    records: '条记录',
    labels: '个标签',
    entries: '个条目',
    photos: '张照片',
    pairs: '对',
    compounds: '个化合物',
    models: '个模型',
    proteins: '个蛋白',
    loci: '个位点',
    genes: '个基因',
    sequences: '条序列'
  };

  function unitLabel(unit) {
    var key = String(unit || '');
    if (!key) return '';
    if (lang() === 'zh') return UNIT_ZH[key] || key;
    return key;
  }

  function el(tag, cls, text) {
    var node = document.createElement(tag);
    if (cls) node.className = cls;
    if (text !== undefined && text !== null) node.textContent = String(text);
    return node;
  }

  function clear(node) {
    if (!node) return;
    while (node.firstChild) node.removeChild(node.firstChild);
  }

  function byId(id) {
    return document.getElementById(id);
  }

  function show(node, visible) {
    if (node) node.hidden = !visible;
  }

  function safeHref(href) {
    var s = String(href == null ? '' : href);
    if (s.charAt(0) === '/' && s.charAt(1) !== '/') return s;
    return '/help/releases.html#counts';
  }

  /* ---------------- data scale ---------------- */
  function renderScale(doc) {
    var grid = byId('scale-grid');
    if (!grid) return;
    clear(grid);

    var badge = byId('edition-badge');
    if (badge) {
      var ver = (doc && doc.data_version) ? String(doc.data_version) : '';
      badge.textContent = ver ? (T('Edition ', '版本 ') + ver) : '';
      badge.hidden = !ver;
    }

    var cand = byId('candidate-note');
    if (cand) {
      var ce = doc && doc.candidate_edition;
      if (ce && (ce.edition || ce.status)) {
        var txt = T('Candidate inventory', '候选清单');
        if (ce.edition) txt += ' \u00b7 ' + ce.edition;
        if (ce.status) txt += ' \u00b7 ' + ce.status;
        cand.textContent = txt;
        cand.hidden = false;
      } else {
        cand.textContent = '';
        cand.hidden = true;
      }
    }

    var asof = byId('scale-asof');
    if (asof) {
      asof.textContent = doc.inventory_timestamp ? T('Source statistics generated: ', '来源统计生成时间：') + doc.inventory_timestamp : '';
    }

    var list = (doc && Array.isArray(doc.data_scale)) ? doc.data_scale : [];
    if (!list.length) {
      grid.appendChild(el('p', 'empty-state',
        T('No data-scale entries are available in the current snapshot.',
          '当前快照中没有可用的数据规模条目。')));
      return;
    }

    list.forEach(function (item) {
      if (!item || typeof item !== 'object') return;
      var value = item.value;
      var label = pickLabel(item);
      var unit = unitLabel(item.unit);
      var page = safeHref(item.page);

      var card = document.createElement('a');
      card.className = 'card scale-card';
      card.href = page;
      card.appendChild(el('div', 'scale-value', fmt(value)));
      card.appendChild(el('div', 'scale-label', label));
      card.appendChild(el('div', 'scale-src', (unit ? unit + ' \u00b7 ' : '') + T('Definition', '统计口径')));
      card.setAttribute('aria-label', label + ': ' + fmt(value) + (unit ? ' ' + unit : ''));
      grid.appendChild(card);
    });
  }

  /* ---------------- shared stat card ---------------- */
  function addStat(container, value, label) {
    if (!container) return;
    var box = el('div', 'card stat');
    box.appendChild(el('div', 'stat-value', fmt(toNum(value))));
    box.appendChild(el('div', 'stat-label', label));
    container.appendChild(box);
  }

  function numCell(value) {
    return el('td', 'num', fmt(toNum(value)));
  }

  /* ---------------- service usage ---------------- */
  function labelsByService(usage) {
    var map = {};
    var svcs = (usage && Array.isArray(usage.by_service)) ? usage.by_service : [];
    svcs.forEach(function (s) {
      if (s && s.service) map[s.service] = pickLabel(s);
    });
    return map;
  }

  var CHART_PALETTE = ['#2c6e49', '#c98a2c', '#8e44ad', '#2e86c1'];

  function buildFallbackTable(usage) {
    var host = byId('usage-chart-fallback');
    if (!host) return;
    clear(host);
    var last7 = (usage && usage.last7) || {};
    var dates = Array.isArray(last7.dates) ? last7.dates : [];
    var series = Array.isArray(last7.series) ? last7.series : [];
    var totals = Array.isArray(last7.total) ? last7.total : [];
    var labels = labelsByService(usage);

    var table = document.createElement('table');
    table.className = 'fallback-table';
    table.appendChild(el('caption', '', T('Last 7 days job counts (accessible table)', '最近 7 天任务数（可访问表格）')));

    var thead = document.createElement('thead');
    var headRow = document.createElement('tr');
    headRow.appendChild(el('th', '', T('Date (UTC)', '日期（UTC）')));
    headRow.appendChild(el('th', '', T('Total', '合计')));
    series.forEach(function (s) {
      headRow.appendChild(el('th', '', labels[s.service] || s.service || '\u2014'));
    });
    thead.appendChild(headRow);
    table.appendChild(thead);

    var tbody = document.createElement('tbody');
    dates.forEach(function (d, i) {
      var tr = document.createElement('tr');
      tr.appendChild(el('td', '', String(d)));
      tr.appendChild(el('td', 'num', fmt(toNum(totals[i]))));
      series.forEach(function (s) {
        var vals = Array.isArray(s.values) ? s.values : [];
        tr.appendChild(el('td', 'num', fmt(toNum(vals[i]))));
      });
      tbody.appendChild(tr);
    });
    table.appendChild(tbody);
    host.appendChild(table);
  }

  function renderUsageChart(usage) {
    var canvas = byId('usage-chart');
    var wrap = byId('usage-chart-wrap');
    var fallback = byId('usage-chart-fallback');
    var last7 = (usage && usage.last7) || {};
    var dates = Array.isArray(last7.dates) ? last7.dates : [];
    var series = Array.isArray(last7.series) ? last7.series : [];
    var totals = Array.isArray(last7.total) ? last7.total : [];
    var labels = labelsByService(usage);

    buildFallbackTable(usage);

    if (state.chart) {
      try { state.chart.destroy(); } catch (e) {}
      state.chart = null;
    }

    if (typeof window.Chart !== 'function' || !canvas) {
      show(wrap, false);
      show(fallback, true);
      return;
    }

    show(fallback, false);
    show(wrap, true);
    try {
      var ctx = canvas.getContext('2d');
      if (!ctx) throw new Error('no canvas context');

      var datasets = [{
        type: 'line',
        label: T('Total', '合计'),
        data: dates.map(function (_, i) { return toNum(totals[i]); }),
        borderColor: '#134e6f',
        backgroundColor: 'rgba(19,78,111,.08)',
        borderWidth: 2,
        tension: 0.25,
        pointRadius: 2,
        fill: false,
        order: 0
      }];
      series.slice(0, 4).forEach(function (s, idx) {
        var vals = Array.isArray(s.values) ? s.values : [];
        datasets.push({
          type: 'bar',
          label: labels[s.service] || s.service || '\u2014',
          data: dates.map(function (_, i) { return toNum(vals[i]); }),
          backgroundColor: CHART_PALETTE[idx % CHART_PALETTE.length],
          borderRadius: 3,
          order: 1
        });
      });

      state.chart = new window.Chart(ctx, {
        type: 'bar',
        data: {
          labels: dates.map(function (d) { return String(d).slice(5); }),
          datasets: datasets
        },
        options: {
          responsive: true,
          maintainAspectRatio: false,
          interaction: { mode: 'index', intersect: false },
          plugins: {
            legend: {
              position: 'bottom',
              labels: { boxWidth: 12, font: { size: 11 } }
            }
          },
          scales: {
            x: { grid: { display: false } },
            y: { beginAtZero: true, ticks: { precision: 0 } }
          }
        }
      });
    } catch (e) {
      if (state.chart) {
        try { state.chart.destroy(); } catch (e2) {}
        state.chart = null;
      }
      show(wrap, false);
      show(fallback, true);
    }
  }

  function renderUsage(doc) {
    var usage = (doc && doc.usage) ? doc.usage : null;
    var available = !!(usage && usage.available);
    var loading = byId('usage-loading');
    var badge = byId('usage-source');
    var availBox = byId('usage-available');
    var unavailBox = byId('usage-unavailable');

    show(loading, false);
    if (badge) {
      if (usage && usage.source) {
        badge.textContent = String(usage.source);
        badge.hidden = false;
      } else {
        badge.textContent = '';
        badge.hidden = true;
      }
    }

    if (!available) {
      if (state.chart) {
        try { state.chart.destroy(); } catch (e) {}
        state.chart = null;
      }
      show(availBox, false);
      show(unavailBox, true);
      if (unavailBox) {
        clear(unavailBox);
        unavailBox.appendChild(el('strong', '',
          T('No usage telemetry snapshot yet', '暂无使用量快照')));
        unavailBox.appendChild(el('p','',T('Please check again later.', '请稍后重试。')));
      }
      return;
    }

    show(unavailBox, false);
    show(availBox, true);

    var totals = usage.totals || {};
    var stats = byId('usage-stats');
    if (stats) {
      clear(stats);
      addStat(stats, totals.all, T('Retained jobs', '留存任务'));
      addStat(stats, totals.active, T('Active', '进行中'));
      addStat(stats, totals.done, T('Completed', '已完成'));
      addStat(stats, totals.error, T('Failed', '失败'));
      if (typeof totals.other === 'number') addStat(stats, totals.other, T('Other', '其他'));
    }

    var snap = byId('usage-snapshot');
    if (snap) {
      var parts = [];
      if (doc.generated_at) parts.push(T('Snapshot generated at ', '快照生成时间：') + String(doc.generated_at));
      if (doc.as_of_date) parts.push(T('as of ', '截至 ') + String(doc.as_of_date));
      snap.textContent = parts.join(' \u00b7 ');
    }

    renderUsageChart(usage);

  }

  /* ---------------- visitors ---------------- */
  function currentVisitors() {
    if (state.live && state.live.available !== false) return state.live;
    var v = state.doc && state.doc.visitors;
    if (v && v.available) return v;
    return null;
  }

  function hexToRgb(hex) {
    var h = String(hex || '').replace('#', '');
    if (h.length !== 6) return [0, 0, 0];
    return [
      parseInt(h.slice(0, 2), 16) || 0,
      parseInt(h.slice(2, 4), 16) || 0,
      parseInt(h.slice(4, 6), 16) || 0
    ];
  }

  function mixColor(a, b, t) {
    var A = hexToRgb(a);
    var B = hexToRgb(b);
    var k = Math.max(0, Math.min(1, t));
    return 'rgb(' + A.map(function (x, i) {
      return Math.round(x + (B[i] - x) * k);
    }).join(',') + ')';
  }

  function renderVisitorMap(rows, paths) {
    var host = byId('visitor-map');
    if (!host) return;
    clear(host);
    if (!paths || typeof paths !== 'object' || !Object.keys(paths).length) {
      host.appendChild(el('p', 'empty-state',
        T('World outline data is unavailable.', '世界轮廓数据暂不可用。')));
      return;
    }

    var by = {};
    (rows || []).forEach(function (x) {
      if (!x || !x.name) return;
      var name = ALIAS[x.name] || x.name;
      var v = toNum(x.value);
      by[name] = Math.max(by[name] || 0, v);
    });
    var max = 1;
    Object.keys(by).forEach(function (k) {
      if (by[k] > max) max = by[k];
    });

    var NS = 'http://www.w3.org/2000/svg';
    var svg = document.createElementNS(NS, 'svg');
    svg.setAttribute('viewBox', '0 0 1000 500');
    svg.setAttribute('preserveAspectRatio', 'xMidYMid meet');
    svg.setAttribute('role', 'img');
    svg.setAttribute('aria-label',
      T('World map of unique visitors by country', '按国家/地区划分的独立访客世界地图'));

    Object.keys(paths).forEach(function (name) {
      if (/antarctica/i.test(name)) return;
      var d = paths[name];
      if (typeof d !== 'string' || !d) return;
      var v = by[name] || 0;
      var p = document.createElementNS(NS, 'path');
      p.setAttribute('d', d);
      p.setAttribute('fill', v
        ? mixColor('#dcefe2', '#1f6b4a', Math.pow(v / max, 0.7))
        : '#e8efeb');
      var title = document.createElementNS(NS, 'title');
      title.textContent = name + ': ' + fmt(v) + ' ' +
        T(v === 1 ? 'unique visitor' : 'unique visitors', '位独立访客');
      p.appendChild(title);
      svg.appendChild(p);
    });

    host.appendChild(svg);
    try {
      var bb = svg.getBBox();
      if (bb && bb.width > 0 && bb.height > 0) {
        var pad = 4;
        svg.setAttribute('viewBox',
          (bb.x - pad) + ' ' + (bb.y - pad) + ' ' +
          (bb.width + pad * 2) + ' ' + (bb.height + pad * 2));
      }
    } catch (e) {}
  }

  function renderVisitors() {
    var v = currentVisitors();
    var loading = byId('visitors-loading');
    var badge = byId('visitor-badge');
    var availBox = byId('visitors-available');
    var unavailBox = byId('visitors-unavailable');

    if (!v) {
      show(loading, false);
      show(availBox, false);
      show(unavailBox, true);
      if (badge) { badge.hidden = true; badge.textContent = ''; }
      if (unavailBox) {
        clear(unavailBox);
        unavailBox.appendChild(el('strong', '',
          T('Visitor statistics are unavailable', '访客统计暂不可用')));
        unavailBox.appendChild(el('p', '',
          T('The country-level visitor snapshot has not been generated yet.',
            '尚未生成按国家/地区汇总的访客快照。')));
      }
      return;
    }

    show(loading, false);
    show(unavailBox, false);
    show(availBox, true);

    if (badge) {
      if (v.generated_at) {
        badge.textContent = T('Snapshot: ', '快照：') + String(v.generated_at);
        badge.hidden = false;
      } else {
        badge.textContent = '';
        badge.hidden = true;
      }
    }

    var stats = byId('visitor-stats');
    if (stats) {
      clear(stats);
      addStat(stats, v.unique_visitors, T('Unique visitors', '独立访客'));
      addStat(stats, v.countries, T('Countries / regions', '国家 / 地区'));
      if (typeof v.total_views === 'number') {
        addStat(stats, v.total_views, T('Total views', '总访问量'));
      }
      if (typeof v.today_views === 'number') {
        addStat(stats, v.today_views, T('Today views', '今日访问量'));
      }
    }

    var rawRows = (Array.isArray(v.data) ? v.data : (Array.isArray(v.top) ? v.top : []));
    var rows = [];
    rawRows.forEach(function (x) {
      if (!x || !x.name) return;
      rows.push({ name: String(x.name), value: toNum(x.value) });
    });
    rows.sort(function (a, b) {
      return (b.value - a.value) || a.name.localeCompare(b.name);
    });

    var list = byId('visitor-top');
    if (list) {
      clear(list);
      var top = rows.slice(0, 10);
      if (!top.length) {
        list.appendChild(el('li', 'empty-item',
          T('No country-level data yet.', '暂无国家/地区数据。')));
      } else {
        top.forEach(function (item) {
          var li = document.createElement('li');
          li.appendChild(el('span', 'country-name', item.name));
          li.appendChild(el('strong', 'country-count', fmt(item.value)));
          list.appendChild(li);
        });
      }
    }

    if (state.paths) {
      renderVisitorMap(rows, state.paths);
    } else {
      var host = byId('visitor-map');
      if (host) {
        clear(host);
        host.appendChild(el('p', 'loading',
          T('Loading world outline…', '世界轮廓加载中…')));
      }
    }
  }

  /* ---------------- orchestration ---------------- */
  function renderAll() {
    if (!state.doc) return;
    renderScale(state.doc);
    renderUsage(state.doc);
    renderVisitors();
  }

  function showError(err) {
    var box = byId('load-error');
    var txt = byId('load-error-text');
    show(box, true);
    if (txt) {
      var msg = T('The statistics snapshot is unavailable. Please retry later.', '统计快照暂时不可用，请稍后重试。');
      txt.textContent = msg + ' ';
    }
    var grid = byId('scale-grid');
    if (grid) {
      clear(grid);
      grid.appendChild(el('p', 'empty-state',
        T('Statistics snapshot unavailable.', '统计快照暂不可用。')));
    }
    renderUsage({ usage: { available: false, reason: T('statistics.json could not be loaded', 'statistics.json 加载失败') } });
    show(byId('usage-loading'), false);
    show(byId('visitors-loading'), false);
    show(byId('visitors-available'), false);
    var ubox = byId('visitors-unavailable');
    show(ubox, true);
    if (ubox) {
      clear(ubox);
      ubox.appendChild(el('strong', '',
        T('Statistics snapshot unavailable', '统计快照暂不可用')));
      ubox.appendChild(el('p', '',
        T('Visitor data could not be loaded from /data/statistics.json.',
          '无法从 /data/statistics.json 加载访客数据。')));
    }
  }

  function loadVisitorPaths() {
    fetch('/data/visitor_world_paths.json', { cache: 'force-cache' })
      .then(function (r) {
        if (!r.ok) throw new Error('HTTP ' + r.status);
        return r.json();
      })
      .then(function (d) { state.paths = (d && typeof d === 'object') ? d : {}; })
      .catch(function () { state.paths = {}; })
      .then(function () {
        if (state.doc || state.live) renderVisitors();
      });
  }

  function loadLiveVisitors() {
    fetch('/data/visitor_map.json?ts=' + Date.now(), { cache: 'no-store' })
      .then(function (r) {
        if (!r.ok) throw new Error('HTTP ' + r.status);
        return r.json();
      })
      .then(function (d) {
        if (d && typeof d === 'object' && !Array.isArray(d)) {
          state.live = d;
          renderVisitors();
        }
      })
      .catch(function () { /* keep the embedded snapshot from statistics.json */ });
  }

  function init() {
    document.addEventListener('pvdb:langchange', function () {
      if (state.doc) renderAll(); else if (state.live) renderVisitors();
    });
    loadVisitorPaths();
    fetch('/data/statistics.json', { cache: 'no-store' })
      .then(function (r) {
        if (!r.ok) throw new Error('HTTP ' + r.status);
        return r.json();
      })
      .then(function (d) {
        if (!d || typeof d !== 'object' || Array.isArray(d)) {
          throw new Error('invalid JSON');
        }
        if (d.schema === 'pvdb-statistics/1.0') {
          // Older local inventories have a different data scope and service-level breakdowns.
          d.inventory_timestamp = d.generated_at;
          d.data_scale = (d.data_scale || []).map(function (item) {
            return Object.assign({}, item, {page: '/help/releases.html#counts'});
          });
          if (d.usage) {
            d.usage.by_service = [];
            d.usage.source = '';
            if (d.usage.last7) d.usage.last7.series = [];
          }
        } else if (d.schema !== 'pvdp.public-statistics/1') throw new Error('Independent snapshot');
        state.doc = d;
        renderAll();
        loadLiveVisitors();
      })
      .catch(function (err) { showError(err); loadLiveVisitors(); });
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }
})();
