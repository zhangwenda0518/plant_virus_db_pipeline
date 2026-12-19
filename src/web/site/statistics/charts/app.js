/* docs/statistics/charts/app.js
 *
 * Diagnostic charts for the coverage snapshot. Everything is derived from the
 * same /data/coverage_summary.json + /data/coverage_matrix.json that feed the
 * matrix, so a chart can never tell a different story than the rows.
 *
 * Per-dimension presence counts live on /statistics/coverage/ (KPI cards + gap bars);
 * this page carries only diagnostics: layer split, missing-module counts,
 * composite completeness/density, evidence confidence, sequence depth and
 * records-versus-coverage.
 */
(function () {
  'use strict';

  var INK = '#1a5276';
  var INK2 = '#2c6e49';
  var MUTED = '#5d6b7a';
  var GRID = '#e3e8ee';
  var ACCENT = '#c0392b';
  var charts = [];
  var bound = false;

  function t(en, zh) {
    if (window.PVDB_i18n && window.PVDB_i18n.t) return window.PVDB_i18n.t(en, zh);
    try {
      if ((localStorage.getItem('pvdb_lang') || 'en') === 'zh' && zh) return zh;
    } catch (e) { /* ignore */ }
    return en;
  }

  function pct(part, whole) {
    if (!whole) return 0;
    return Math.round((part / whole) * 1000) / 10;
  }

  function unavailable(id, en, zh) {
    var c = document.getElementById(id);
    if (!c) return;
    var box = c.parentElement;
    if (box) box.innerHTML = '<div class="chart-empty">' + t(en, zh) + '</div>';
  }

  function destroyAll() {
    charts.forEach(function (c) { try { c.destroy(); } catch (e) { /* ignore */ } });
    charts = [];
  }

  function applyGap(gap) {
    if (!gap) return;
    location.href = '/statistics/coverage/?gap=' + encodeURIComponent(gap);
  }

  function searchSpecies(name) {
    if (!name) return;
    location.href = '/statistics/coverage/?q=' + encodeURIComponent(name);
  }

  function baseOptions(extra) {
    var o = {
      responsive: true,
      maintainAspectRatio: false,
      animation: { duration: 350 },
      plugins: {
        legend: { labels: { color: MUTED, boxWidth: 12, font: { size: 11 } } },
        tooltip: {
          backgroundColor: 'rgba(22,48,70,.94)',
          titleFont: { size: 12 },
          bodyFont: { size: 12 },
          padding: 9,
          displayColors: false
        }
      },
      scales: {
        x: { ticks: { color: MUTED, font: { size: 10.5 } }, grid: { color: GRID } },
        y: { ticks: { color: MUTED, font: { size: 10.5 } }, grid: { color: GRID } }
      }
    };
    return Object.assign(o, extra || {});
  }

  function drawLayers(summary) {
    var el = document.getElementById('ch-layers');
    var lm = summary.layer_metrics;
    if (!el) return;
    if (!lm || !lm.official) {
      unavailable('ch-layers',
        'This snapshot predates the official/pending split; re-run the coverage audit to populate it.',
        '这份快照还没有官方/待归并分层；重跑覆盖审计后即可显示。');
      return;
    }
    var order = ['has_ref_sequence', 'has_complete_genome', 'has_any_host', 'has_vector_taxon',
      'has_primer', 'has_structure', 'has_photo', 'has_symptom', 'has_dpv', 'has_literature'];
    var labels = ['Sequence', 'Complete', 'Host', 'Vector', 'Primer', 'Structure', 'Photo', 'Symptom', 'DPV', 'Literature'];
    var zh = ['序列', '完整基因组', '宿主', '介体', '引物', '结构', '照片', '症状', 'DPV', '文献'];
    var off = order.map(function (k) { return lm.official[k] ? lm.official[k].pct : null; });
    var pend = order.map(function (k) { return lm.pending && lm.pending[k] ? lm.pending[k].pct : null; });

    charts.push(new Chart(el, {
      type: 'bar',
      data: {
        labels: labels.map(function (l, i) { return t(l, zh[i]); }),
        datasets: [
          { label: t('ICTV MSL41 species (', 'ICTV MSL41 物种（') + lm.official_species.toLocaleString() + ')', data: off, backgroundColor: '#1a5276', borderRadius: 3, maxBarThickness: 14 },
          { label: t('Non-MSL41 records (', '非 MSL41 记录（') + lm.pending_records.toLocaleString() + ')', data: pend, backgroundColor: '#7fb3d5', borderRadius: 3, maxBarThickness: 14 }
        ]
      },
      options: baseOptions({
        plugins: {
          legend: { position: 'bottom', labels: { color: MUTED, boxWidth: 12, font: { size: 11 } } },
          tooltip: {
            backgroundColor: 'rgba(22,48,70,.94)',
            callbacks: { label: function (ctx) { return ctx.dataset.label + ': ' + ctx.raw + '%'; } }
          }
        },
        scales: {
          x: { ticks: { color: MUTED, font: { size: 10 }, maxRotation: 45, minRotation: 0 }, grid: { display: false } },
          y: { max: 100, ticks: { callback: function (v) { return v + '%'; }, color: MUTED, font: { size: 10.5 } }, grid: { color: GRID } }
        }
      })
    }));
  }

  function drawMissing(summary) {
    var el = document.getElementById('ch-missing');
    var dist = summary.missing_dims_distribution;
    if (!el || !dist) return;
    var keys = Object.keys(dist).map(Number).sort(function (a, b) { return a - b; });
    charts.push(new Chart(el, {
      type: 'bar',
      data: {
        labels: keys.map(function (k) { return k + ' ' + t('missing', '项缺失'); }),
        datasets: [{
          label: t('Species', '物种数'),
          data: keys.map(function (k) { return dist[String(k)]; }),
          backgroundColor: keys.map(function (k) { return k <= 2 ? '#2c6e49' : k <= 4 ? '#1f6fa9' : k <= 6 ? '#d68910' : '#c0392b'; }),
          borderRadius: 4,
          maxBarThickness: 40
        }]
      },
      options: baseOptions({
        plugins: {
          legend: { display: false },
          tooltip: {
            backgroundColor: 'rgba(22,48,70,.94)',
            callbacks: {
              label: function (ctx) {
                var n = ctx.raw, tot = summary.species_total || 1;
                return n.toLocaleString() + ' ' + t('species', '个物种') + ' (' + pct(n, tot) + '%)';
              }
            }
          }
        },
        scales: {
          x: { ticks: { color: MUTED, font: { size: 10.5 } }, grid: { display: false } },
          y: { ticks: { color: MUTED, font: { size: 10.5 } }, grid: { color: GRID } }
        },
        onClick: function (evt, els) {
          if (els.length && els[0].index >= 6) applyGap('any');
        }
      })
    }));
  }

  function drawComposite(id, summary, key, missingEn, missingZh, colors) {
    var el = document.getElementById(id);
    if (!el) return;
    var dist = summary && summary[key];
    if (!dist) { unavailable(id, missingEn, missingZh); return; }
    var keys = ['0', '1', '2', '3', '4'].filter(function (k) { return k in dist; });
    if (!keys.length) { unavailable(id, missingEn, missingZh); return; }
    var total = keys.reduce(function (a, k) { return a + (dist[k] || 0); }, 0);
    charts.push(new Chart(el, {
      type: 'bar',
      data: {
        labels: keys.map(function (k) { return k + '/4'; }),
        datasets: [{
          label: t('Species', '物种数'),
          data: keys.map(function (k) { return dist[k]; }),
          backgroundColor: keys.map(function (k) { return colors[Number(k)] || '#7fb3d5'; }),
          borderRadius: 4,
          maxBarThickness: 42
        }]
      },
      options: baseOptions({
        plugins: {
          legend: { display: false },
          tooltip: {
            backgroundColor: 'rgba(22,48,70,.94)',
            callbacks: {
              label: function (ctx) {
                return ctx.raw.toLocaleString() + ' ' + t('species', '个物种') +
                  ' (' + pct(ctx.raw, total) + '%)';
              }
            }
          }
        },
        scales: {
          x: { ticks: { color: MUTED, font: { size: 10.5 } }, grid: { display: false } },
          y: { ticks: { color: MUTED, font: { size: 10.5 } }, grid: { color: GRID } }
        }
      })
    }));
  }

  function drawCompleteness(summary) {
    drawComposite('ch-completeness', summary, 'core_completeness_distribution',
      'Core completeness distribution is not available in this snapshot.',
      '这份快照没有核心完整度分布。',
      ['#c0392b', '#d68910', '#d68910', '#1f6fa9', '#2c6e49']);
  }

  function drawCuration(summary) {
    drawComposite('ch-curation', summary, 'curation_density_distribution',
      'Curation density distribution is not available in this snapshot.',
      '这份快照没有策展密度分布。',
      ['#c9d2da', '#7fb3d5', '#d68910', '#1f6fa9', '#2c6e49']);
  }

  function drawConfidence(summary) {
    var el = document.getElementById('ch-confidence');
    var cc = summary.confidence_counts;
    if (!el || !cc) return;
    var dims = [
      { k: 'host', en: 'Host', zh: '宿主' },
      { k: 'vector', en: 'Vector', zh: '介体' },
      { k: 'symptom', en: 'Symptom', zh: '症状' },
      { k: 'structure', en: 'Structure', zh: '结构' }
    ].filter(function (d) { return cc[d.k]; });
    var tiers = [
      { k: 'established', en: 'established', zh: '确证', c: '#2c6e49' },
      { k: 'probable', en: 'probable', zh: '可能', c: '#7fb3d5' },
      { k: 'contested', en: 'contested', zh: '存疑', c: '#d68910' },
      { k: 'unknown', en: 'unknown', zh: '未知', c: '#c9d2da' }
    ];
    charts.push(new Chart(el, {
      type: 'bar',
      data: {
        labels: dims.map(function (d) { return t(d.en, d.zh); }),
        datasets: tiers.map(function (tt) {
          return {
            label: t(tt.en, tt.zh),
            data: dims.map(function (d) { return cc[d.k][tt.k] || 0; }),
            backgroundColor: tt.c,
            borderWidth: 0
          };
        })
      },
      options: baseOptions({
        indexAxis: 'y',
        plugins: {
          legend: { position: 'bottom', labels: { color: MUTED, boxWidth: 12, font: { size: 11 } } },
          tooltip: {
            backgroundColor: 'rgba(22,48,70,.94)',
            callbacks: {
              label: function (ctx) {
                var row = dims[ctx.dataIndex];
                var tot = Object.keys(cc[row.k]).reduce(function (a, k) { return a + (cc[row.k][k] || 0); }, 0);
                return ctx.dataset.label + ': ' + ctx.raw.toLocaleString() + ' (' + pct(ctx.raw, tot) + '%)';
              }
            }
          }
        },
        scales: {
          x: { stacked: true, ticks: { color: MUTED, font: { size: 10.5 } }, grid: { color: GRID } },
          y: { stacked: true, ticks: { color: '#34495e', font: { size: 11 } }, grid: { display: false } }
        }
      })
    }));
  }

  function drawBuckets(summary) {
    var el = document.getElementById('ch-buckets');
    var b = summary.full_sequence_buckets;
    if (!el || !b) return;
    var order = ['0', '1-2', '3-10', '11-50', '51-200', '200+'].filter(function (k) { return k in b; });
    charts.push(new Chart(el, {
      type: 'bar',
      data: {
        labels: order.map(function (k) { return k + (k === '0' ? '' : ' ' + t('records', '条')); }),
        datasets: [{
          label: t('Species', '物种数'),
          data: order.map(function (k) { return b[k]; }),
          backgroundColor: order.map(function (k) { return k === '0' ? '#c0392b' : '#1f6fa9'; }),
          borderRadius: 4,
          maxBarThickness: 46
        }]
      },
      options: baseOptions({
        plugins: {
          legend: { display: false },
          tooltip: {
            backgroundColor: 'rgba(22,48,70,.94)',
            callbacks: { label: function (ctx) { return ctx.raw.toLocaleString() + ' ' + t('species', '个物种'); } }
          }
        },
        scales: {
          x: { ticks: { color: MUTED, font: { size: 10.5 } }, grid: { display: false } },
          y: { ticks: { color: MUTED, font: { size: 10.5 } }, grid: { color: GRID } }
        }
      })
    }));
  }

  function drawScatter(rows) {
    var el = document.getElementById('ch-scatter');
    if (!el || !rows || !rows.length) return;
    var pts = [];
    rows.forEach(function (r) {
      var n = r.n_full || 0, d = r.n_dims_present;
      if (n > 0 && d != null) {
        pts.push({ x: n, y: d, name: r.ictv_name || '', fam: r.family || '' });
      }
    });
    charts.push(new Chart(el, {
      type: 'scatter',
      data: {
        datasets: [{
          label: t('Species', '物种'),
          data: pts,
          pointRadius: 1.8,
          pointHoverRadius: 5,
          backgroundColor: 'rgba(31,111,169,.42)',
          borderWidth: 0
        }]
      },
      options: baseOptions({
        plugins: {
          legend: { display: false },
          tooltip: {
            backgroundColor: 'rgba(22,48,70,.94)',
            callbacks: {
              title: function (items) { return items.length ? items[0].raw.name : ''; },
              label: function (ctx) {
                var p = ctx.raw;
                return [p.fam, (p.x).toLocaleString() + ' ' + t('sequence records', '条序列记录'),
                  p.y + ' / 10 ' + t('dimensions covered', '个维度有数据'),
                  t('click to search', '点击搜索')].filter(Boolean);
              }
            }
          }
        },
        scales: {
          x: {
            type: 'logarithmic',
            title: { display: true, text: t('Sequence records (log)', '序列记录数（对数）'), color: MUTED, font: { size: 10.5 } },
            ticks: { color: MUTED, font: { size: 10 } },
            grid: { color: GRID }
          },
          y: {
            min: 0, max: 10, ticks: { stepSize: 2, color: MUTED, font: { size: 10 } },
            title: { display: true, text: t('Dimensions covered', '覆盖维度数'), color: MUTED, font: { size: 10.5 } },
            grid: { color: GRID }
          }
        },
        onClick: function (evt, els) {
          if (els.length) searchSpecies(pts[els[0].index].name);
        }
      })
    }));
  }

  function render(data) {
    if (!window.Chart) return;
    destroyAll();
    var s = data.summary || {};
    drawLayers(s);
    drawMissing(s);
    drawCompleteness(s);
    drawCuration(s);
    drawConfidence(s);
    drawBuckets(s);
    drawScatter(data.rows || []);
    var note = document.getElementById('chart-note');
    if (note) {
      note.textContent = t('Snapshot ', '快照 ') + (s.generated_at || '—') +
        ' · ' + (s.species_total || 0).toLocaleString() + t(' species', ' 个物种') +
        ' · ' + t('same snapshot as the coverage matrix', '与覆盖矩阵同一份快照');
    }
  }

  function boot() {
    Promise.all([
      fetch('/data/coverage_matrix.json?t=' + Date.now(), { cache: 'no-cache' }).then(function (r) { return r.json(); }),
      fetch('/data/coverage_summary.json?t=' + Date.now(), { cache: 'no-cache' }).then(function (r) { return r.json(); }),
      // optional: the official/pending split rebuilt from the published matrix
      fetch('/data/coverage_layers.json?t=' + Date.now(), { cache: 'no-cache' })
        .then(function (r) { return r.ok ? r.json() : null; })
        .catch(function () { return null; })
    ]).then(function (out) {
      var summary = out[1] || {};
      if (!summary.layer_metrics && out[2] && out[2].official) {
        summary.layer_metrics = out[2];
      }
      window.__cov = { rows: out[0] || [], summary: summary };
      render(window.__cov);
    }).catch(function (err) {
      var n = document.getElementById('chart-note');
      if (n) n.textContent = 'Could not load coverage data: ' + err.message;
    });
  }

  document.addEventListener('pvdb:langchange', function () {
    if (window.__cov) render(window.__cov);
  });

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', boot);
  } else {
    boot();
  }
  bound = true;
})();
