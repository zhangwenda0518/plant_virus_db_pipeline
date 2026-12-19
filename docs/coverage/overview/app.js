/* docs/overview/app.js
 *
 * Draws the nine dataset-overview panels from /data/overview.json.
 *
 * The JSON is produced by scripts/build_overview.py from the files the site
 * actually ships, so this file never computes a headline number and never
 * carries one: it only turns arrays into axes.
 *
 * Panels are clickable — each one opens the module it summarises.
 */
(function () {
  'use strict';

  var INK = '#1a5276', INK2 = '#2c6e49', MUTED = '#5d6b7a', GRID = '#e3e8ee';
  var PALETTE = ['#1a5276', '#2c6e49', '#c0392b', '#8e44ad', '#d68910', '#1f6fa9', '#7dcea0', '#95a5a6'];
  var SOURCE_COLORS = ['#1a5276', '#2d6fa5', '#4a8ec2'];
  var charts = {};
  var DATA = null;

  function t(en, zh) {
    if (window.PVDB_i18n && window.PVDB_i18n.t) return window.PVDB_i18n.t(en, zh);
    try {
      if ((localStorage.getItem('pvdb_lang') || 'en') === 'zh' && zh) return zh;
    } catch (e) { /* ignore */ }
    return en;
  }

  var NAV = {
    A: '/full/', B: '/reference/', C: '/control/', D: '/genes/',
    E: '/relations/', F: '/photos/', G: '/regulatory/', H: '/control/',
    I: '/coverage/'
  };

  function fmt(n) {
    if (n == null) return '—';
    return Number(n).toLocaleString();
  }

  function base(extra) {
    var o = {
      responsive: true,
      maintainAspectRatio: false,
      animation: { duration: 320 },
      plugins: {
        legend: { labels: { color: MUTED, boxWidth: 11, boxHeight: 11, font: { size: 10.5 } } },
        tooltip: {
          backgroundColor: 'rgba(22,48,70,.94)',
          titleFont: { size: 12 }, bodyFont: { size: 12 },
          padding: 8, displayColors: false
        }
      },
      scales: {
        x: { ticks: xTicks(), grid: { display: false } },
        y: { ticks: { color: MUTED, font: { size: 10 } }, grid: { color: GRID } }
      }
    };
    return Object.assign(o, extra || {});
  }

  function canvas(id) {
    var el = document.getElementById('cv-' + id);
    if (!el) return null;
    if (charts[id]) { try { charts[id].destroy(); } catch (e) { /* ignore */ } }
    return el;
  }

  function emptyState(id, text) {
    var el = document.getElementById('cv-' + id);
    if (!el) return;
    var box = el.parentElement;
    if (box) box.innerHTML = '<div class="chart-empty">' + text + '</div>';
    el.removeAttribute('id');
  }

  function card(p, sub, chips) {
    var letter = p.id;
    var html = '<section class="panel" data-panel="' + letter + '">' +
      '<div class="panel-head"><span class="letter">' + letter + '</span>' +
      '<h2>' + (t(p.title, p.title_zh) || p.title) + '</h2></div>' +
      '<p class="sub">' + (sub || '') + '</p>' +
      '<div class="chips">' + (chips || '') + '</div>' +
      '<div class="chartbox">' +
      '<canvas id="cv-' + letter + '" role="img" aria-label="' + p.title + '"></canvas></div>' +
      '<div class="src" title="' + (p.sources || []).join('\n') + '">' +
      (p.sources || []).join(' · ') + '</div></section>';
    return html;
  }

  function subOf(p) {
    var d = p.data || {};
    var oid = p.old_id || p.id;
    if (oid === 'A') return fmt(d.total) + ' ' + t('records with a release year, 2006–2025. Click to open the full layer.', '条记录有公开年份（2006–2025）。点击进入全量层。');
    if (oid === 'B') return t('Counts are plotted on a log scale; three orders of magnitude fit one axis.', '数量级跨三个数量级，用对数轴。');
    if (oid === 'C') return t('Design rows per type; LAMP counted from the served set table.', '各类设计记录数；LAMP 按对外发布的套数表计。');
    if (oid === 'D') return t('Curated gene classes and chemical entries, log scale.', '策展基因类别与化合物条目，对数轴。');
    if (oid === 'E') return t('Host, vector and transmission layers on one axis.', '宿主、介体、传播三层同轴对比。');
    if (oid === 'F') return '';
    if (oid === 'G') return t('Regulatory entries and curated disease entities, log scale.', '检疫条目与策展病害实体，对数轴。');
    if (oid === 'H') return t('Viruses covered per strategy; hover for relation counts.', '各策略覆盖的病毒数；悬停看关系条数。');
    if (oid === 'I') return fmt((p.data || {}).species_total) + t(' species in the snapshot; bar length = species with at least one record.', ' 个物种（快照）；柱长 = 至少有一条记录的物种数。');
    return '';
  }

  function chipsOf(p) {
    var d = p.data || {};
    var oid = p.old_id || p.id;
    if (oid === 'F') {
      return '<span><b>' + fmt(d.photos) + '</b> ' + t('photos', '张照片') + '</span>' +
             '<span><b>' + fmt(d.hosts) + '</b> ' + t('hosts', '个宿主') + '</span>' +
             '<span><b>' + fmt(d.sources) + '</b> ' + t('sources', '类来源') + '</span>';
    }
    if (oid === 'H' && d.summary) {
      return '<span><b>' + fmt(d.summary.strategies) + '</b> ' + t('strategies', '类策略') + '</span>' +
             '<span><b>' + fmt(d.summary.viruses) + '</b> ' + t('viruses', '个病毒') + '</span>' +
             '<span><b>' + fmt(d.summary.relations) + '</b> ' + t('relations', '条关系') + '</span>';
    }
    if (oid === 'I') {
      return '<span><b>' + fmt(d.species_total) + '</b> ' + t('species in the snapshot', '个物种（快照）') + '</span>';
    }
    return '';
  }

  // ------------------------------------------------------------ panels
  function drawA(p) {
    var el = canvas(p.id); if (!el) return;
    var d = p.data;
    if (!d || !d.years) { emptyState('A', t('Release-year table not available.', '缺少公开年份表。')); return; }
    charts[p.id] = new Chart(el, {
      type: 'bar',
      data: {
        labels: d.years,
        datasets: d.types.map(function (ty, i) {
          return {
            label: ty, data: d.series[ty],
            backgroundColor: PALETTE[i % PALETTE.length],
            borderWidth: 0, maxBarThickness: 18,
            stack: 'y'
          };
        })
      },
      options: base({
        plugins: {
          legend: { position: 'bottom', labels: { color: MUTED, boxWidth: 11, boxHeight: 11, font: { size: 10 } } },
          tooltip: {
            backgroundColor: 'rgba(22,48,70,.94)',
            callbacks: {
              title: function (it) { return it[0].label; },
              label: function (c) { return c.dataset.label + ': ' + fmt(c.raw); },
              footer: function (it) {
                var s = it.reduce(function (a, c) { return a + (c.raw || 0); }, 0);
                return t('total ', '合计 ') + fmt(s);
              }
            }
          }
        },
        scales: {
          x: { stacked: true, ticks: xTicks(), grid: { display: false } },
          y: { stacked: true, grace: '22%', ticks: { color: MUTED, font: { size: 10 } }, grid: { color: GRID },
               title: { display: true, text: t('GenBank records', 'GenBank 记录'), color: MUTED, font: { size: 10 } } }
        }
      })
    });
  }

  function drawB(p) {
    var el = canvas(p.id); if (!el) return;
    var d = p.data;
    if (!d) { emptyState('B', t('Reference artefacts not available.', '缺少参考层文件。')); return; }
    charts[p.id] = new Chart(el, {
      type: 'bar',
      data: {
        labels: d.labels,
        datasets: [{
          data: d.values,
          backgroundColor: d.labels.map(function (_, i) { return [INK2, INK2, '#8e44ad', '#1f6fa9', '#16a085', '#8e44ad'][i % 6]; }),
          borderRadius: 3, maxBarThickness: 34
        }]
      },
      options: base({
        plugins: {
          legend: { display: false },
          tooltip: { backgroundColor: 'rgba(22,48,70,.94)', callbacks: { label: function (c) { return fmt(c.raw); } } }
        },
        scales: {
          x: { ticks: xTicks(), grid: { display: false } },
          y: { type: 'logarithmic', grace: '25%', ticks: { color: MUTED, font: { size: 10 }, maxTicksLimit: 5, callback: function (v) { return v >= 1000 ? (v / 1000) + 'k' : v; } }, grid: { color: GRID } }
        }
      })
    });
  }

  function drawC(p) {
    var el = canvas(p.id); if (!el) return;
    var d = p.data;
    if (!d) { emptyState('C', t('Primer tables not available.', '缺少引物表。')); return; }
    charts[p.id] = new Chart(el, {
      type: 'bar',
      data: {
        labels: d.labels,
        datasets: [{
          data: d.values,
          backgroundColor: d.labels.map(function (l) { return l === 'LAMP' ? '#2c6e49' : '#1a5276'; }),
          borderRadius: 3, maxBarThickness: 40
        }]
      },
      options: base({
        plugins: {
          legend: { display: false },
          tooltip: { backgroundColor: 'rgba(22,48,70,.94)', callbacks: { label: function (c) { return fmt(c.raw); } } }
        },
        scales: {
          x: { ticks: xTicks(), grid: { display: false } },
          y: { type: 'logarithmic', grace: '25%', ticks: { color: MUTED, font: { size: 10 }, maxTicksLimit: 5, callback: function (v) { return v >= 1000 ? (v / 1000) + 'k' : v; } }, grid: { color: GRID } }
        }
      })
    });
  }

  function drawD(p) {
    var el = canvas(p.id); if (!el) return;
    var d = p.data;
    if (!d) { emptyState('D', t('Gene tables not available on this host.', '本机缺少基因数据。')); return; }
    charts[p.id] = new Chart(el, {
      type: 'bar',
      data: {
        labels: d.labels,
        datasets: [{
          data: d.values,
          backgroundColor: ['#1a5276', '#2d6fa5', '#4a8ec2', '#8e44ad', '#d68910'],
          borderRadius: 3, maxBarThickness: 38
        }]
      },
      options: base({
        plugins: {
          legend: { display: false },
          tooltip: { backgroundColor: 'rgba(22,48,70,.94)', callbacks: { label: function (c) { return fmt(c.raw); } } }
        },
        scales: {
          x: { ticks: xTicks(), grid: { display: false } },
          y: { type: 'logarithmic', grace: '25%', ticks: { color: MUTED, font: { size: 10 }, maxTicksLimit: 5, callback: function (v) { return v >= 1000 ? (v / 1000) + 'k' : v; } }, grid: { color: GRID } }
        }
      })
    });
  }

  function drawE(p) {
    var el = canvas(p.id); if (!el) return;
    var d = p.data;
    if (!d) { emptyState('E', t('Host/vector tables not available.', '缺少宿主/介体表。')); return; }
    var colorFor = function (label) {
      if (/host/i.test(label)) return INK2;
      if (/vector|transmission/i.test(label)) return '#d68910';
      return '#8e44ad';
    };
    charts[p.id] = new Chart(el, {
      type: 'bar',
      data: {
        labels: d.labels,
        datasets: [{
          data: d.values,
          backgroundColor: d.labels.map(colorFor),
          borderRadius: 3, maxBarThickness: 26
        }]
      },
      options: base({
        plugins: {
          legend: { display: false },
          tooltip: { backgroundColor: 'rgba(22,48,70,.94)', callbacks: { label: function (c) { return fmt(c.raw); } } }
        },
        scales: {
          x: { ticks: xTicks(), grid: { display: false } },
          y: { type: 'logarithmic', grace: '25%', ticks: { color: MUTED, font: { size: 10 }, maxTicksLimit: 5, callback: function (v) { return v >= 1000 ? (v / 1000) + 'k' : v; } }, grid: { color: GRID } }
        }
      })
    });
  }

  function drawF(p) {
    var el = canvas(p.id); if (!el) return;
    var d = p.data;
    if (!d) { emptyState('F', t('Photo gallery not available.', '缺少照片库。')); return; }
    charts[p.id] = new Chart(el, {
      type: 'bar',
      data: {
        labels: d.labels,
        datasets: [{
          data: d.values,
          backgroundColor: PALETTE,
          borderRadius: 3, maxBarThickness: 34
        }]
      },
      options: base({
        plugins: {
          legend: { display: false },
          tooltip: {
            backgroundColor: 'rgba(22,48,70,.94)',
            callbacks: {
              label: function (c) {
                var pctv = d.photos ? Math.round(c.raw / d.photos * 1000) / 10 : 0;
                return fmt(c.raw) + ' ' + t('photos', '张') + ' (' + pctv + '%)';
              }
            }
          }
        },
        scales: {
          x: { ticks: xTicks(), grid: { display: false } },
          y: { ticks: { color: MUTED, font: { size: 10 } }, grid: { color: GRID } }
        }
      })
    });
  }

  function drawG(p) {
    var el = canvas(p.id); if (!el) return;
    var d = p.data;
    if (!d) { emptyState('G', t('Regulatory/disease summaries not available.', '缺少检疫/病害汇总。')); return; }
    charts[p.id] = new Chart(el, {
      type: 'bar',
      data: {
        labels: d.labels,
        datasets: [{
          data: d.values,
          backgroundColor: d.labels.map(function (l) { return /^Quarantine|Jurisdiction/i.test(l) ? INK : INK2; }),
          borderRadius: 3, maxBarThickness: 24
        }]
      },
      options: base({
        plugins: {
          legend: { display: false },
          tooltip: { backgroundColor: 'rgba(22,48,70,.94)', callbacks: { label: function (c) { return fmt(c.raw); } } }
        },
        scales: {
          x: { ticks: xTicks(), grid: { display: false } },
          y: { type: 'logarithmic', ticks: { color: MUTED, font: { size: 10 }, maxTicksLimit: 5, callback: function (v) { return v >= 1000 ? (v / 1000) + 'k' : v; } }, grid: { color: GRID } }
        }
      })
    });
  }

  function drawH(p) {
    var el = canvas(p.id); if (!el) return;
    var d = p.data;
    if (!d) { emptyState('H', t('Control-strategy table not available.', '缺少防控策略表。')); return; }
    charts[p.id] = new Chart(el, {
      type: 'bar',
      data: {
        labels: d.labels,
        datasets: [{
          label: t('Viruses covered', '覆盖病毒数'),
          data: d.values,
          backgroundColor: '#1a5276',
          borderRadius: 3, maxBarThickness: 16
        }]
      },
      options: base({
        plugins: {
          legend: { display: false },
          tooltip: {
            backgroundColor: 'rgba(22,48,70,.94)',
            callbacks: {
              label: function (c) {
                var rel = d.relations ? d.relations[c.dataIndex] : null;
                return fmt(c.raw) + ' ' + t('viruses', '个病毒') + (rel ? ' · ' + fmt(rel) + ' ' + t('relations', '条关系') : '');
              }
            }
          }
        },
        scales: {
          x: { ticks: xTicks(), grid: { display: false } },
          y: { ticks: { color: MUTED, font: { size: 10 } }, grid: { color: GRID } }
        }
      })
    });
  }

  function drawI(p) {
    var el = canvas(p.id); if (!el) return;
    var d = p.data;
    if (!d) { emptyState('I', t('Coverage summary not available.', '缺少覆盖汇总。')); return; }
    var pct = d.pct || [];
    charts[p.id] = new Chart(el, {
      type: 'bar',
      data: {
        labels: d.labels,
        datasets: [{
          data: d.values,
          backgroundColor: d.values.map(function (_, i) {
            var pv = pct[i] == null ? 0 : pct[i];
            return pv >= 80 ? INK2 : pv >= 50 ? '#1f6fa9' : '#c0392b';
          }),
          borderRadius: 3, maxBarThickness: 20
        }]
      },
      options: base({
        plugins: {
          legend: { display: false },
          tooltip: {
            backgroundColor: 'rgba(22,48,70,.94)',
            callbacks: {
              label: function (c) {
                var pv = pct[c.dataIndex];
                return fmt(c.raw) + ' / ' + fmt(d.species_total) +
                  (pv == null ? '' : ' (' + pv + '%)');
              }
            }
          }
        },
        scales: {
          x: { ticks: xTicks(), grid: { display: false } },
          y: {
            suggestedMax: d.species_total * 1.02,
            ticks: {
              color: MUTED, font: { size: 10 },
              callback: function (v) { return v >= 1000 ? (v / 1000) + 'k' : v; }
            },
            grid: { color: GRID }
          }
        }
      })
    });
  }


  // ------------------------------------------------------------ value labels
  // Chart.js ships no datalabels plugin here, so draw the totals ourselves:
  // above a vertical bar, at the end of a horizontal one, and on top of a stack.
  var valueLabels = {
    id: 'valueLabels',
    afterDatasetsDraw: function (chart) {
      var opts = (chart.options.plugins || {}).valueLabels || {};
      if (opts.enabled === false) return;
      var ctx = chart.ctx;
      var area = chart.chartArea || { top: 0, right: chart.width, bottom: chart.height, left: 0 };
      var horizontal = chart.options.indexAxis === 'y';
      var stacked = !!(chart.options.scales.x && chart.options.scales.x.stacked);
      var n = chart.data.labels.length;
      ctx.save();
      ctx.font = '600 ' + (n > 12 ? 8 : 9.5) + 'px -apple-system,Segoe UI,Roboto,sans-serif';
      ctx.fillStyle = '#34495e';
      ctx.textBaseline = horizontal ? 'middle' : 'alphabetic';

      if (stacked) {
        // twenty yearly totals do not fit horizontally: rotate them, and let
        // the y-axis grace in drawA reserve the headroom they need
        ctx.textAlign = 'left';
        ctx.textBaseline = 'middle';
        for (var i = 0; i < n; i++) {
          var total = 0, topY = Infinity, anchor = null;
          chart.data.datasets.forEach(function (ds, di) {
            total += ds.data[i] || 0;
            var el = chart.getDatasetMeta(di).data[i];
            if (el && el.y < topY) { topY = el.y; anchor = el; }
          });
          if (!total || !anchor) continue;
          ctx.save();
          ctx.translate(anchor.x, topY - 3);
          ctx.rotate(-Math.PI / 3);
          ctx.fillText(fmt(total), 0, 0);
          ctx.restore();
        }
      } else if (!horizontal && n > 14) {
        // twenty bins: any inline label collides with the category ticks, so
        // leave the numbers to the tooltip instead of drawing noise
        ctx.restore();
        return;
      } else {
        chart.data.datasets.forEach(function (ds, di) {
          var meta = chart.getDatasetMeta(di);
          if (meta.hidden) return;
          meta.data.forEach(function (el, idx) {
            var v = ds.data[idx];
            if (v == null) return;
            var txt = fmt(v);
            if (horizontal) {
              var w = ctx.measureText(txt).width;
              var x = el.x + 4;
              if (x + w > area.right) {
                // no room outside: draw inside the bar, in white, right-aligned
                ctx.save();
                ctx.textAlign = 'right';
                ctx.fillStyle = '#ffffff';
                ctx.fillText(txt, el.x - 5, el.y);
                ctx.restore();
              } else {
                ctx.textAlign = 'left';
                ctx.fillText(txt, x, el.y);
              }
            } else {
              ctx.textAlign = 'center';
              var ty = el.y - 4;
              if (ty - 9 < area.top) {
                // no headroom above the bar: put the label inside it, in white
                ctx.save();
                ctx.fillStyle = '#ffffff';
                ctx.fillText(txt, el.x, el.y + 11);
                ctx.restore();
              } else {
                ctx.fillText(txt, el.x, ty);
              }
            }
          });
        });
      }
      ctx.restore();
    }
  };
  if (window.Chart) Chart.register(valueLabels);


  // vertical axes have little room: shorten tick text, keep the full label in tooltips
  function tickShort(v) {
    var s = String(v == null ? '' : v);
    return s.length > 24 ? s.slice(0, 23) + '…' : s;
  }

  // one slanted style for every vertical axis
  function xTicks() {
    return { color: '#34495e', font: { size: 8.5 }, minRotation: 45, maxRotation: 45,
             autoSkip: true, autoSkipPadding: 3,
             callback: function (v) { return tickShort(this.getLabelForValue(v)); } };
  }

  function logTick(v) {
    if (v >= 1000000) return (v / 1000000) + 'M';
    if (v >= 1000) return (v / 1000) + 'k';
    return v;
  }

  // Generic bar renderer: panels J..S carry {type, labels, values} and nothing
  // bespoke, so one function covers all of them.
  function drawGeneric(p) {
    var el = canvas(p.id);
    if (!el) return;
    var d = p.data || {};
    var labels = d.labels || [], vals = d.values || [];
    if (!labels.length) { emptyState(p.id, t('No data in this snapshot.', '这份快照没有该数据。')); return; }
    var horiz = false;                    // every bar chart is vertical for consistency
    var log = /Log/.test(p.type || '');
    var axisTicks = { color: MUTED, font: { size: 10 }, maxTicksLimit: 6, callback: function (v) { return log ? logTick(v) : v; } };
    var series = d.series || [];
    var datasets = series.length
      ? series.map(function (sr, i) {
          return { label: sr.name, data: sr.values,
                   backgroundColor: PALETTE[i % PALETTE.length],
                   borderRadius: 3, maxBarThickness: 34 };
        })
      : [{
          data: vals,
          backgroundColor: labels.map(function (_, i) { return PALETTE[i % PALETTE.length]; }),
          borderRadius: 3,
          maxBarThickness: 30
        }];
    charts[p.id] = new Chart(el, {
      type: 'bar',
      data: { labels: labels, datasets: datasets },
      options: base({
        indexAxis: horiz ? 'y' : 'x',
        plugins: {
          legend: { display: series.length > 1, position: 'bottom',
                    labels: { color: MUTED, boxWidth: 11, boxHeight: 11, font: { size: 10 } } },
          tooltip: { backgroundColor: 'rgba(22,48,70,.94)', callbacks: { label: function (c) { return fmt(c.raw); } } }
        },
        scales: horiz ? {
          x: { type: log ? 'logarithmic' : 'linear', ticks: axisTicks, grid: { color: GRID } },
          y: { ticks: { color: '#34495e', font: { size: 9.5 } }, grid: { display: false } }
        } : {
          x: { ticks: xTicks(), grid: { display: false } },
          y: { type: log ? 'logarithmic' : 'linear', ticks: axisTicks, grid: { color: GRID } }
        }
      })
    });
  }

  // keyed by the stable `render` field, not by panel letter: the panels are
  // re-lettered whenever the reading order changes

  // Gene classes are 100% stacked: the bar shows composition, the axis label
  // carries the absolute total, tooltips give counts.
  // 100% stacks must re-derive the shares when a series is toggled off
  function renormalise(chart) {
    var counts = chart.$counts || [];
    var n = chart.data.datasets.length;
    chart.data.datasets.forEach(function (ds, di) {
      ds.data = ds.data.map(function (_, gi) {
        if (chart.getDatasetMeta(di).hidden) return 0;
        var vis = 0;
        for (var k = 0; k < n; k++) {
          if (!chart.getDatasetMeta(k).hidden) vis += (counts[k] && counts[k][gi]) || 0;
        }
        var c = (counts[di] && counts[di][gi]) || 0;
        return vis ? Math.round(c / vis * 1000) / 10 : 0;
      });
    });
  }

  function drawGeneStack(p) {
    var el = canvas(p.id); if (!el) return;
    var d = p.data || {};
    var groups = d.groups || [];
    if (!groups.length) { emptyState(p.id, t('No gene rows.', '没有基因记录。')); return; }
    var families = [];
    groups.forEach(function (g) {
      (g.parts || []).forEach(function (pt) {
        if (families.indexOf(pt[0]) < 0) families.push(pt[0]);
      });
    });
    var showLegend = families.length <= 4;   // few series: legend; many: label the bars
    var datasets = families.map(function (f, i) {
      var counts = groups.map(function (g) {
        var hit = (g.parts || []).filter(function (x) { return x[0] === f; })[0];
        return hit ? hit[1] : 0;
      });
      return {
        label: f,
        data: groups.map(function (g, gi) {
          return g.total ? Math.round(counts[gi] / g.total * 1000) / 10 : 0;
        }),
        backgroundColor: PALETTE[i % PALETTE.length],
        borderWidth: 0,
        counts: counts
      };
    });

    // white text on dark fills, ink on light fills
    function inkFor(hex) {
      var h = String(hex).replace('#', '');
      if (h.length === 3) h = h[0] + h[0] + h[1] + h[1] + h[2] + h[2];
      var r = parseInt(h.slice(0, 2), 16), g = parseInt(h.slice(2, 4), 16), b = parseInt(h.slice(4, 6), 16);
      return (0.299 * r + 0.587 * g + 0.114 * b) > 165 ? '#1f2d3a' : '#ffffff';
    }

    charts[p.id] = new Chart(el, {
      type: 'bar',
      data: {
        labels: groups.map(function (g) { return g.label + ' · ' + fmt(g.total); }),
        datasets: datasets
      },
      options: base({
        layout: { padding: { top: 4 } },
        plugins: {
          legend: {
            display: showLegend, position: 'bottom',
            labels: { color: MUTED, boxWidth: 10, boxHeight: 10, font: { size: 9.5 } },
            onClick: function (evt, item, legend) {
              var chart = legend.chart;
              var meta = chart.getDatasetMeta(item.datasetIndex);
              meta.hidden = !meta.hidden;
              renormalise(chart);
              chart.update();
            }
          },
          valueLabels: { enabled: false },
          tooltip: {
            backgroundColor: 'rgba(22,48,70,.94)',
            callbacks: {
              label: function (c) {
                var n = (c.dataset.counts || [])[c.dataIndex] || 0;
                return c.dataset.label + ': ' + fmt(n) + ' (' + c.raw + '%)';
              }
            }
          }
        },
        scales: {
          x: { stacked: true, ticks: xTicks(), grid: { display: false } },
          y: { stacked: true, max: 100, ticks: { color: MUTED, font: { size: 10 }, callback: function (v) { return v + '%'; } }, grid: { color: GRID } }
        }
      }),
      plugins: [{
        id: 'stackLabels',
        afterDatasetsDraw: function (chart) {
          var ctx = chart.ctx;
          ctx.save();
          ctx.textAlign = 'center';
          ctx.textBaseline = 'middle';
          chart.data.datasets.forEach(function (ds, di) {
            var meta = chart.getDatasetMeta(di);
            if (meta.hidden) return;
            meta.data.forEach(function (elem, i) {
              var pctv = ds.data[i];
              if (!pctv) return;
              var h = Math.abs(elem.base - elem.y);
              ctx.font = '600 9.5px -apple-system,Segoe UI,Roboto,sans-serif';
              if (h < 16) return;
              ctx.fillStyle = inkFor(ds.backgroundColor);
              ctx.fillText(pctv + '%', elem.x, (elem.base + elem.y) / 2);
            });
          });
          ctx.restore();
        }
      }]
    });
    charts[p.id].$counts = datasets.map(function (ds) { return ds.counts; });
  }

  // Absolute stacked bars (e.g. photos per symptom x tissue), with column totals.
  function drawStackAbs(p) {
    var el = canvas(p.id); if (!el) return;
    var d = p.data || {};
    var labels = d.labels || [], series = d.series || [];
    if (!labels.length || !series.length) {
      emptyState(p.id, t('No data in this snapshot.', '这份快照没有该数据。'));
      return;
    }
    charts[p.id] = new Chart(el, {
      type: 'bar',
      data: {
        labels: labels,
        datasets: series.map(function (sr, i) {
          return { label: sr.name, data: sr.values,
                   backgroundColor: PALETTE[i % PALETTE.length], borderWidth: 0,
                   maxBarThickness: 34 };
        })
      },
      options: base({
        plugins: {
          legend: { position: 'bottom',
                    labels: { color: MUTED, boxWidth: 10, boxHeight: 10, font: { size: 9 } } },
          valueLabels: { enabled: false },
          tooltip: {
            backgroundColor: 'rgba(22,48,70,.94)',
            callbacks: {
              label: function (c) { return c.dataset.label + ': ' + fmt(c.raw); },
              footer: function (items) {
                var sum = items.reduce(function (a, c) { return a + (c.raw || 0); }, 0);
                return t('column total ', '本列合计 ') + fmt(sum);
              }
            }
          }
        },
        scales: {
          x: { stacked: true, ticks: xTicks(), grid: { display: false } },
          y: { stacked: true, ticks: { color: MUTED, font: { size: 10 } }, grid: { color: GRID } }
        }
      }),
      plugins: [{
        id: 'stackTotals',
        afterDatasetsDraw: function (chart) {
          var ctx = chart.ctx, area = chart.chartArea;
          var totals = (chart.data.datasets[0] || {}).data.map(function (_, i) {
            return chart.data.datasets.reduce(function (a, ds) { return a + (ds.data[i] || 0); }, 0);
          });
          ctx.save();
          ctx.font = '600 9.5px -apple-system,Segoe UI,Roboto,sans-serif';
          ctx.fillStyle = '#34495e';
          ctx.textAlign = 'center';
          ctx.textBaseline = 'bottom';
          chart.getDatasetMeta(chart.data.datasets.length - 1).data.forEach(function (elem, i) {
            if (totals[i]) ctx.fillText(fmt(totals[i]), elem.x, Math.max(area.top + 10, elem.y - 3));
          });
          ctx.restore();
        }
      }]
    });
  }

  var DRAW = {
    stacked: drawA, refLog: drawB, primerLog: drawC, immunityLog: drawD,
    hostvec: drawE, photos: drawF, quarantine: drawG, control: drawH,
    coveragePct: drawI, geneStack: drawGeneStack, stackAbs: drawStackAbs
  };

  // ------------------------------------------------------------ page
  function render(payload) {
    DATA = payload;
    var panels = payload.panels || [];
    var grid = document.getElementById('grid');
    var meta = document.getElementById('meta');
    if (meta) {
      meta.textContent = t('Snapshot ', '快照 ') + (payload.generated || '—') +
        ' · ' + payload.available + '/' + payload.total + t(' panels available', ' 个面板可用');
    }
    if (!grid) return;
    var secs = payload.sections || [];
    var bySec = {};
    panels.forEach(function (p) { (bySec[p.section || 1] = bySec[p.section || 1] || []).push(p); });
    var toc = document.getElementById('toc');
    if (toc) {
      toc.innerHTML = secs.map(function (s) {
        return '<a href="#sec-' + s.id + '"><span class="n">' + s.id + '</span>' +
          t(s.title, s.title_zh) + '<span class="c">' + (bySec[s.id] || []).length + '</span></a>';
      }).join('');
    }
    grid.innerHTML = secs.map(function (s) {
      var inner = (bySec[s.id] || []).map(function (p) {
        return card(p, t(p.sub, p.sub_zh) || subOf(p), chipsOf(p));
      }).join('');
      return '<section class="sec" id="sec-' + s.id + '">' +
        '<div class="sec-head"><span class="num">' + s.id + '</span>' +
        '<h2>' + t(s.title, s.title_zh) + '</h2>' +
        '<span class="cnt">' + (bySec[s.id] || []).length + ' ' + t('panels', '个面板') + '</span></div>' +
        '<div class="grid">' + inner + '</div></section>';
    }).join('');
    panels.forEach(function (p) {
      if (p.available === false) {
        emptyState(p.id, p.reason || t('Source file not present on this host.', '本机缺少该源文件。'));
        return;
      }
      try {
        if (p.render && DRAW[p.render]) DRAW[p.render](p);
        else if (p.type) drawGeneric(p);
        else emptyState(p.id, t('No renderer for this panel.', '该面板暂无绘图器。'));
      } catch (e) {
        emptyState(p.id, t('Panel failed to draw: ', '绘图失败：') + e.message);
      }
    });
    // scrollspy for the section sidebar
    if ('IntersectionObserver' in window) {
      var links = {};
      (document.querySelectorAll('#toc a') || []).forEach(function (a) {
        links[a.getAttribute('href').slice(1)] = a;
      });
      var obs = new IntersectionObserver(function (entries) {
        entries.forEach(function (e) {
          if (e.isIntersecting && links[e.target.id]) {
            Object.keys(links).forEach(function (k) { links[k].classList.remove('on'); });
            links[e.target.id].classList.add('on');
          }
        });
      }, { rootMargin: '-15% 0px -70% 0px' });
      document.querySelectorAll('.sec').forEach(function (s) { obs.observe(s); });
    }

    // click a panel -> open its module (but let legend / tooltip clicks work)
    grid.querySelectorAll('.panel').forEach(function (sec) {
      var pid = sec.getAttribute('data-panel');
      var panelData = (DATA.panels || []).filter(function (x) { return x.id === pid; })[0] || {};
      var href = panelData.nav || NAV[pid];
      if (!href) return;
      sec.style.cursor = 'pointer';
      sec.addEventListener('click', function (ev) {
        if (ev.target.closest('canvas')) return;   // canvas clicks are chart interactions
        location.href = href;
      });
    });
  }

  function load() {
    fetch('../../data/overview.json?t=' + Date.now(), { cache: 'no-cache' })
      .then(function (r) { if (!r.ok) throw new Error('HTTP ' + r.status); return r.json(); })
      .then(render)
      .catch(function (err) {
        var grid = document.getElementById('grid');
        if (grid) grid.innerHTML = '<section class="panel"><div class="chart-empty">' +
          t('Could not load /data/overview.json (', '无法加载 /data/overview.json（') + err.message + ')</div></section>';
      });
  }

  // ------------------------------------------------------------ export
  function exportPng() {
    if (!DATA) return;
    var cols = 3, cellW = 640, cellH = 400, pad = 24, head = 86;
    var rows = Math.ceil(DATA.panels.length / cols);
    var W = (cellW + pad) * cols + pad;
    var H = head + (cellH + pad) * rows + pad;
    var cv = document.createElement('canvas');
    cv.width = W * 2;          // 2x for a crisp figure
    cv.height = H * 2;
    var ctx = cv.getContext('2d');
    ctx.scale(2, 2);
    ctx.fillStyle = '#ffffff';
    ctx.fillRect(0, 0, W, H);

    ctx.fillStyle = '#134e6f';
    ctx.font = 'bold 22px -apple-system,Segoe UI,Roboto,sans-serif';
    ctx.fillText(t('Dataset Overview', '数据概况'), pad, 40);
    ctx.fillStyle = '#5d6b7a';
    ctx.font = '13px -apple-system,Segoe UI,Roboto,sans-serif';
    ctx.fillText(t('Snapshot ', '快照 ') + (DATA.generated || ''), pad, 62);

    DATA.panels.forEach(function (p, i) {
      var cx = pad + (i % cols) * (cellW + pad);
      var cy = head + Math.floor(i / cols) * (cellH + pad);
      ctx.fillStyle = '#1a5276';
      ctx.font = 'bold 13px -apple-system,Segoe UI,Roboto,sans-serif';
      ctx.fillText(p.id + '  ' + p.title, cx + 6, cy + 16);
      var src = document.getElementById('cv-' + p.id);
      if (src && src.tagName === 'CANVAS' && src.width) {
        try {
          // contain-fit: never squash the chart, just centre it in its cell
          var maxW = cellW - 8, maxH = cellH - 52;
          var k = Math.min(maxW / src.width, maxH / src.height);
          var dw = src.width * k, dh = src.height * k;
          ctx.drawImage(src, cx + 4 + (maxW - dw) / 2, cy + 24 + (maxH - dh) / 2, dw, dh);
        } catch (e) { /* ignore */ }
      }
      ctx.fillStyle = '#95a3b0';
      ctx.font = '9px -apple-system,Segoe UI,Roboto,sans-serif';
      ctx.fillText((p.sources || []).join(' · ').slice(0, 110), cx + 6, cy + cellH - 6);
    });

    var a = document.createElement('a');
    a.download = 'dataset_overview_' + (DATA.generated || '').replace(/[^0-9]/g, '').slice(0, 12) + '.png';
    a.href = cv.toDataURL('image/png');
    a.click();
  }

  function exportJson() {
    var blob = new Blob([JSON.stringify(DATA, null, 1)], { type: 'application/json' });
    var a = document.createElement('a');
    a.download = 'overview.json';
    a.href = URL.createObjectURL(blob);
    a.click();
    setTimeout(function () { URL.revokeObjectURL(a.href); }, 2000);
  }

  document.addEventListener('pvdb:langchange', function () { if (DATA) render(DATA); });

  document.addEventListener('DOMContentLoaded', function () {
    var png = document.getElementById('dl-png');
    var js = document.getElementById('dl-json');
    if (png) png.addEventListener('click', exportPng);
    if (js) js.addEventListener('click', exportJson);
    load();
  });
})();
