/* docs/statistics/atlas/app.js
 *
 * Draws the PVDP Data Atlas from /data/data_atlas.json. Every panel reads the
 * same file that scripts/build_data_atlas.py rebuilt from the site's shipped
 * snapshots, so the atlas cannot disagree with /coverage/, /relations/, /chem/
 * or /statistics/.
 *
 * Visual vocabulary follows the connected-system evidence-atlas style:
 * soft botanical palette, eyebrow/title/tag panels, custom ECharts option
 * builders (treemap, sunburst, scatter, radar, bubble matrix, Sankey,
 * raincloud custom series, rose, funnel) and a KPI strip.
 */
(function () {
  'use strict';

  var FONT = '-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,"PingFang SC","Microsoft YaHei",sans-serif';
  var PALETTE = ['#087e80', '#3d8b57', '#c56e1e', '#65539b', '#356c9a', '#b27320', '#a84e3b'];
  var X5 = ['#087e80', '#3d8b57', '#c56e1e', '#65539b', '#356c9a', '#b27320', '#a84e3b'];
  var METRIC_COLORS = ['#6a9b67', '#d1874a', '#49a09a', '#c69b36', '#4f7ca7',
    '#745e9e', '#b86559', '#2f8b82', '#8c7864', '#3d8b57', '#356c9a', '#b27320'];
  var ROSE_COLORS = ['#087e80', '#3d8b57', '#c56e1e', '#65539b', '#356c9a', '#b27320', '#a84e3b', '#2f8b82', '#8c7864'];

  var TREEMAP_GROUP_COLORS = {
    'Pathogen and crop biology': '#c56e1e',
    'Molecular and chemical evidence': '#356c9a',
    'Media and sequence assets': '#3d8b57'
  };
  var TREEMAP_CHILD_COLORS = {
    'Pathogen and crop biology': ['#d4822f', '#b85a18', '#e09a4f', '#9c4610', '#eca862', '#873c0c'],
    'Molecular and chemical evidence': ['#487fb8', '#2b6599', '#6a9fd0', '#1f5280', '#85b3dc'],
    'Media and sequence assets': ['#4d9e63', '#2f8049', '#6fbb84', '#287a3f', '#5aad70']
  };

  var GROUP_ZH = {
    'Pathogen and crop biology': '病原与作物生物学',
    'Molecular and chemical evidence': '分子与化学证据',
    'Media and sequence assets': '序列与媒体资源'
  };
  var GROUP_SHORT = {
    'Pathogen and crop biology': 'Pathogen & crop',
    'Molecular and chemical evidence': 'Molecular & chemical',
    'Media and sequence assets': 'Media & sequence'
  };
  var ENTITY_ZH = {
    'Viruses': '病毒', 'Host plants': '宿主植物', 'Diseases': '病害', 'Vector taxa': '介体分类单元',
    'Symptom records': '症状记录', 'Control strategies': '防控策略',
    'Compounds': '化合物', 'Compound-virus links': '化合物-病毒关联',
    'Structure models': '结构模型', 'Immunity genes': '免疫基因', 'Core miRNA edges': '核心 miRNA 靶向边',
    'Archive sequences': '归档序列记录', 'Reference records': '参考记录', 'Photos': '症状照片',
    'Papers tracked': '追踪文献', 'Primer pairs': '引物对'
  };
  var HOST_CAT_ZH = {
    'Food crops': '粮食作物', 'Cash crops': '经济作物', 'Horticultural crops': '园艺作物',
    'Forage & green manure': '饲料与绿肥', 'Wild / Other': '野生 / 其他', 'Other orders': '其他目'
  };

  var charts = [];
  var DATA = null;

  function t(en, zh) {
    if (window.PVDB_i18n && window.PVDB_i18n.t) return window.PVDB_i18n.t(en, zh);
    try {
      if ((localStorage.getItem('pvdb_lang') || 'en') === 'zh' && zh) return zh;
    } catch (e) { /* ignore */ }
    return en;
  }

  function esc(s) {
    return String(s == null ? '' : s).replace(/&/g, '&amp;').replace(/</g, '&lt;')
      .replace(/>/g, '&gt;').replace(/"/g, '&quot;');
  }

  function fmt(n) {
    return Number(n || 0).toLocaleString('en-US');
  }

  function compact(n) {
    return new Intl.NumberFormat('en-US', { notation: 'compact', maximumFractionDigits: 1 }).format(Number(n) || 0);
  }

  function rgba(hex, alpha) {
    var h = String(hex || '').replace('#', '');
    if (h.length === 3) h = h.split('').map(function (c) { return c + c; }).join('');
    if (h.length !== 6) return 'rgba(47,122,85,' + alpha + ')';
    var int = parseInt(h, 16);
    return 'rgba(' + ((int >> 16) & 255) + ',' + ((int >> 8) & 255) + ',' + (int & 255) + ',' + alpha + ')';
  }

  function toolbox(name) {
    return {
      right: 12, top: 9,
      iconStyle: { borderColor: '#527064' },
      emphasis: { iconStyle: { borderColor: '#174f35' } },
      feature: {
        saveAsImage: {
          name: name, pixelRatio: 2, backgroundColor: '#fffdf7',
          title: t('Export PNG', '导出 PNG')
        }
      }
    };
  }

  function metricLabel(m) {
    return t(m.label, m.label_zh || m.label);
  }

  function initChart(id, option) {
    var el = document.getElementById(id);
    if (!el || !window.echarts) return null;
    var chart = window.echarts.init(el, null, { renderer: 'canvas' });
    chart.setOption(option, true);
    charts.push(chart);
    return chart;
  }

  function clearCharts() {
    charts.forEach(function (c) { try { c.dispose(); } catch (e) { /* ignore */ } });
    charts = [];
  }

  // ------------------------------------------------------------ treemap
  function colorizeTreemap(groups) {
    return (groups || []).map(function (g, gi) {
      var base = TREEMAP_GROUP_COLORS[g.name] || PALETTE[gi % PALETTE.length];
      var childPalette = TREEMAP_CHILD_COLORS[g.name] || PALETTE;
      var children = (g.children || []).slice().sort(function (a, b) { return b.value - a.value; })
        .map(function (ch, ci) {
          var color = childPalette[ci % childPalette.length] || base;
          return {
            name: t(ch.name, ENTITY_ZH[ch.name] || ch.name),
            value: ch.value,
            itemStyle: { color: color, borderColor: color, borderWidth: 0, gapWidth: 0 }
          };
        });
      var total = children.reduce(function (a, c) { return a + c.value; }, 0);
      return {
        name: t(GROUP_SHORT[g.name] || g.name, GROUP_ZH[g.name] || g.name),
        value: total,
        itemStyle: { color: base, borderColor: base, borderWidth: 0, gapWidth: 0 },
        children: children
      };
    });
  }

  function treemapOption(data) {
    var n7 = { show: true, height: 26, color: '#fff', fontWeight: 700, fontSize: 12, align: 'center', verticalAlign: 'middle', position: 'inside' };
    var r7 = { show: true, formatter: '{b}\n{c}', fontWeight: 600, color: '#fff', fontSize: 12, align: 'center', verticalAlign: 'middle', position: 'inside' };
    return {
      textStyle: { fontFamily: FONT },
      animationDuration: 650,
      tooltip: {
        formatter: function (p) {
          return esc(p.name) + '<br/><b>' + fmt(p.value) + '</b> ' + t('records', '条记录');
        }
      },
      series: [{
        type: 'treemap', roam: false, nodeClick: 'zoomToNode',
        left: 14, right: 14, top: 36, bottom: 12,
        breadcrumb: {
          top: 6, left: 14, height: 24, emptyItemWidth: 0,
          itemStyle: {
            color: '#edf1ed', borderColor: '#b8c9ba', borderWidth: 1, borderRadius: 3, shadowBlur: 0,
            textStyle: { color: '#1f5735', fontSize: 11, fontWeight: 600 }
          },
          emphasis: { itemStyle: { color: '#3d8b57', borderColor: '#3d8b57', textStyle: { color: '#fff' } } }
        },
        label: r7, upperLabel: n7, itemStyle: { borderWidth: 0, gapWidth: 0 },
        levels: [
          { itemStyle: { borderWidth: 0, gapWidth: 0 }, upperLabel: n7 },
          { itemStyle: { borderWidth: 0, gapWidth: 0 }, upperLabel: Object.assign({}, n7, { fontWeight: 600 }), label: r7 }
        ],
        data: colorizeTreemap(data.entityTreemap)
      }]
    };
  }

  // ------------------------------------------------------ family scatter
  function familyOption(data) {
    var rows = data.virusFamilyScatter || [];
    var maxSeq = rows.reduce(function (m, r) { return Math.max(m, r.sequence_accessions || 0); }, 1);
    return {
      textStyle: { fontFamily: FONT },
      color: ['#087e80'],
      animationDuration: 600,
      grid: { left: 44, right: 24, top: 42, bottom: 52, containLabel: true },
      tooltip: {
        trigger: 'item',
        formatter: function (p) {
          var r = p.data && p.data.raw;
          if (!r) return '';
          return '<b>' + esc(r.family) + '</b><br/>' +
            t('Viruses', '病毒数') + ': ' + fmt(r.virus_count) + '<br/>' +
            t('Avg hosts / virus', '每病毒平均宿主') + ': ' + r.avg_hosts + '<br/>' +
            t('Disease relations', '病害关联') + ': ' + fmt(r.disease_relations) + '<br/>' +
            t('Sequences', '序列记录') + ': ' + fmt(r.sequence_accessions) + '<br/>' +
            t('Structures', '结构蛋白') + ': ' + fmt(r.target_structures) + '<br/>' +
            t('Images', '图像记录') + ': ' + fmt(r.image_records);
        }
      },
      xAxis: {
        name: t('Virus records by family', '科内病毒记录数'), type: 'value',
        nameLocation: 'middle', nameGap: 28,
        axisLabel: { color: '#667269', fontSize: 10.5 },
        nameTextStyle: { color: '#667269', fontSize: 11 },
        splitLine: { lineStyle: { color: '#e2e9df' } }
      },
      yAxis: {
        name: t('Average hosts per virus', '每病毒平均宿主数'), type: 'value',
        nameTextStyle: { color: '#667269', fontSize: 11 },
        axisLabel: { color: '#667269', fontSize: 10.5 },
        splitLine: { lineStyle: { color: '#e2e9df' } }
      },
      visualMap: {
        min: 0, max: maxSeq, dimension: 3, orient: 'horizontal', left: 'center', bottom: 6,
        text: [t('more sequences', '序列更多'), t('fewer', '更少')],
        textStyle: { color: '#667269', fontSize: 10 },
        inRange: { color: ['#d7e9db', '#3d8b57', '#087e80'] }
      },
      series: [{
        name: t('Virus families', '病毒科'), type: 'scatter',
        data: rows.map(function (r) {
          return {
            name: r.family,
            value: [r.virus_count, r.avg_hosts, r.disease_relations, r.sequence_accessions],
            raw: r
          };
        }),
        symbolSize: function (val) { return Math.max(10, Math.min(68, Math.sqrt(val[2] || 1) * 1.2)); },
        emphasis: { focus: 'self', label: { show: true, formatter: function (p) { return p.name; }, position: 'top' } }
      }]
    };
  }

  // -------------------------------------------------------- host sunburst
  var HOST_CAT_WRAP = {
    'Horticultural crops': 'Horticultural\ncrops',
    'Forage & green manure': 'Forage &\ngreen manure',
    'Wild / Other': 'Wild /\nOther',
    'Other orders': 'Other\norders'
  };

  function localizeSunburst(nodes) {
    return (nodes || []).map(function (n) {
      var catName = t(n.name, HOST_CAT_ZH[n.name] || n.name);
      if (catName === 'Horticultural crops' || catName === 'Forage & green manure' || catName === 'Wild / Other' || catName === 'Other orders') {
        catName = HOST_CAT_WRAP[catName] || catName;
      }
      return {
        name: catName,
        value: n.value,
        children: (n.children || []).map(function (c) {
          return { name: t(c.name, HOST_CAT_ZH[c.name] || c.name), value: c.value };
        })
      };
    });
  }

  function hostOption(data) {
    return {
      textStyle: { fontFamily: FONT },
      color: ['#3d8b57', '#6aa96e', '#087e80', '#b27320', '#c56e1e', '#356c9a', '#65539b'],
      animationDuration: 600,
      tooltip: {
        formatter: function (p) {
          return esc(String(p.name).replace(/\n/g, ' ')) + '<br/><b>' + fmt(p.value) + '</b> ' + t('hosts', '个宿主');
        }
      },
      series: [{
        type: 'sunburst', radius: [0, '92%'], sort: 'desc', nodeClick: 'rootToNode',
        label: { rotate: 'radial', minAngle: 8, color: '#fff', fontSize: 10 },
        itemStyle: { borderColor: '#fff', borderWidth: 2 },
        levels: [
          {},
          { r0: '12%', r: '48%', label: { rotate: 0, fontWeight: 700, color: '#fff', fontSize: 10.5, lineHeight: 12 } },
          { r0: '48%', r: '92%', label: { align: 'right', color: '#fff', fontSize: 9 } }
        ],
        data: localizeSunburst(data.hostSunburst)
      }]
    };
  }

  // ---------------------------------------------------------- coverage radar
  function radarOption(data) {
    var cr = data.coverageRadar || { indicators: [], values: [] };
    return {
      textStyle: { fontFamily: FONT },
      color: ['#087e80'],
      animationDuration: 600,
      tooltip: {
        trigger: 'item',
        formatter: function (p) {
          var vals = p.value || [];
          return (cr.indicators || []).map(function (ind, i) {
            return t(ind.name, ind.name_zh) + ': <b>' + (vals[i] == null ? '—' : vals[i] + '%') + '</b> (' +
              fmt(ind.count) + ' / ' + fmt(ind.total) + ')';
          }).join('<br/>');
        }
      },
      radar: {
        radius: '68%',
        indicator: (cr.indicators || []).map(function (ind) {
          return { name: t(ind.name, ind.name_zh), max: ind.max || 100 };
        }),
        splitArea: { areaStyle: { color: ['#f5f8f2', '#edf5ea'] } },
        axisName: { color: '#405448', fontSize: 11 },
        axisLine: { lineStyle: { color: '#d3e0d5' } },
        splitLine: { lineStyle: { color: '#d3e0d5' } }
      },
      series: [{
        type: 'radar', areaStyle: { opacity: 0.22 },
        lineStyle: { width: 2 },
        data: [{ name: t('Coverage %', '覆盖率 %'), value: cr.values || [] }]
      }]
    };
  }

  // ------------------------------------------------ source contribution field
  function sourceMatrixOption(data) {
    var sm = data.sourceMatrix || { metrics: [], sources: [], heatmap: [] };
    var metrics = sm.metrics || [];
    var sources = sm.sources || [];
    var points = (sm.heatmap || []).map(function (h) {
      var mi = h[0], si = h[1], score = h[2], value = h[3];
      var s = sources[si];
      if (!s) return null;
      return {
        value: [mi, si, score, value],
        source: s.source, domain: s.domain,
        itemStyle: {
          color: s.color, opacity: 0.82, borderColor: '#ffffff', borderWidth: 1.5,
          shadowBlur: score > 65 ? 12 : 4, shadowColor: rgba(s.color, 0.18)
        },
        label: { color: score > 52 ? '#ffffff' : '#254034' }
      };
    }).filter(Boolean);

    return {
      textStyle: { fontFamily: FONT },
      animationDuration: 900,
      toolbox: toolbox('pvdp-source-contribution-field'),
      grid: { left: 196, right: 44, top: 54, bottom: 128 },
      tooltip: {
        confine: true,
        formatter: function (p) {
          var d = p.data;
          if (!d || !d.value) return '';
          var m = metrics[d.value[0]] || { label: '', label_zh: '' };
          return '<strong>' + esc(d.source) + '</strong><br/>' +
            esc(metricLabel(m)) + ': <b>' + fmt(d.value[3]) + '</b><br/>' +
            '<small>' + esc(d.domain) + '</small><br/>' +
            t('Relative coverage', '相对覆盖') + ': ' + Number(d.value[2] || 0).toFixed(1) + ' / 100';
        }
      },
      xAxis: {
        type: 'category', data: metrics.map(metricLabel),
        axisTick: { show: false }, axisLine: { lineStyle: { color: '#bdcbc2' } },
        axisLabel: { interval: 0, rotate: 32, margin: 16, color: '#40564b', fontSize: 10 },
        splitLine: { show: true, lineStyle: { color: '#e1e9e2', type: 'dashed' } }
      },
      yAxis: {
        type: 'category', inverse: true, data: sources.map(function (s) { return s.source; }),
        axisTick: { show: false }, axisLine: { show: false },
        axisLabel: { color: '#324b3f', fontSize: 11, width: 176, overflow: 'truncate' },
        splitLine: { show: true, lineStyle: { color: '#e7ede8', type: 'dotted' } }
      },
      series: [{
        name: t('Source contribution', '来源贡献'), type: 'scatter', data: points,
        symbolSize: function (val) { return 9 + Math.sqrt((val[2] || 0) / 100) * 47; },
        label: {
          show: true, position: 'inside', fontSize: 8, fontWeight: 800,
          formatter: function (p) {
            var v = p.value || [];
            return (v[2] || 0) >= 42 ? compact(v[3]) : '';
          }
        },
        emphasis: { scale: 1.22, itemStyle: { borderColor: '#174f35', borderWidth: 2, opacity: 1 } }
      }],
      graphic: [{
        type: 'group', right: 32, bottom: 22,
        children: [
          { type: 'circle', shape: { cx: 12, cy: 12, r: 12 }, style: { fill: 'rgba(47,122,85,.26)', stroke: '#2f7a55' } },
          { type: 'circle', shape: { cx: 62, cy: 12, r: 20 }, style: { fill: 'rgba(47,122,85,.42)', stroke: '#2f7a55' } },
          { type: 'text', style: { x: 92, y: 8, text: t('Bubble area = relative log coverage', '气泡面积 = 相对对数覆盖'), fill: '#66786f', font: '600 10px sans-serif' } }
        ]
      }]
    };
  }

  // ----------------------------------------------------------- evidence Sankey
  function sankeyOption(data) {
    var ev = data.evidenceComposition || { sources: [], metrics: [] };
    var metricZh = {};
    ((data.sourceMatrix && data.sourceMatrix.metrics) || []).forEach(function (m) { metricZh[m.key] = m.label_zh; });
    var nodes = [];
    var links = [];
    ev.sources.forEach(function (s) {
      nodes.push({
        name: s.source, depth: 0, domain: s.domain,
        itemStyle: { color: s.color },
        label: { position: 'right', color: '#334c40' }
      });
    });
    ev.metrics.forEach(function (m, idx) {
      var label = t(m.label, metricZh[m.key] || m.label);
      var nodeName = 'Evidence · ' + label;
      var sumLog = 0;
      nodes.push({
        name: nodeName, displayName: label, depth: 1, rawTotal: m.total_support,
        itemStyle: { color: METRIC_COLORS[idx % METRIC_COLORS.length] },
        label: { position: 'right', color: '#334c40' }
      });
      (m.sources || []).forEach(function (src) {
        var v = Math.log10(src.raw + 1);
        sumLog += v;
        links.push({ source: src.source, target: nodeName, value: v, raw: src.raw, rawPercent: src.percent });
      });
      links.push({ source: nodeName, target: ev.target || 'PVDP', value: sumLog, raw: m.total_support, evidenceOutput: true });
    });
    nodes.push({
      name: ev.target || 'PVDP', depth: 2,
      itemStyle: { color: '#174f35' },
      label: { position: 'left', color: '#174f35', fontWeight: 850, fontSize: 12 }
    });

    return {
      textStyle: { fontFamily: FONT },
      animationDuration: 1000,
      toolbox: toolbox('pvdp-evidence-sankey'),
      tooltip: {
        confine: true,
        formatter: function (p) {
          if (p.dataType === 'edge' && p.data) {
            var d = p.data;
            if (d.evidenceOutput) {
              return '<strong>' + esc(String(d.source).replace('Evidence · ', '')) + ' → ' + esc(ev.target || 'PVDP') + '</strong><br/>' +
                fmt(d.raw) + ' ' + t('supporting records', '条支持记录');
            }
            return '<strong>' + esc(d.source) + ' → ' + esc(String(d.target).replace('Evidence · ', '')) + '</strong><br/>' +
              fmt(d.raw) + ' ' + t('records', '条记录') + ' · ' + Number(d.rawPercent || 0).toFixed(1) + '% ' + t('of layer support', '占该层支持');
          }
          var n = p.data;
          if (!n) return '';
          if (n.domain) return '<strong>' + esc(n.name) + '</strong><br/>' + esc(n.domain);
          if (n.rawTotal) return '<strong>' + esc(n.displayName || n.name) + '</strong><br/>' + fmt(n.rawTotal) + ' ' + t('supporting records', '条支持记录');
          return '<strong>' + esc(ev.target || 'PVDP') + '</strong><br/>' + t('Normalized integrated evidence layer', '规范化整合证据层');
        }
      },
      series: [{
        type: 'sankey', left: 44, right: 86, top: 38, bottom: 38,
        nodeWidth: 17, nodeGap: 11, nodeAlign: 'justify', layoutIterations: 48, draggable: true,
        emphasis: { focus: 'adjacency' },
        label: { fontSize: 10, fontWeight: 700, formatter: function (p) { return p.data.displayName || p.data.name || ''; } },
        itemStyle: { borderColor: '#fffdf7', borderWidth: 1.5, borderRadius: 4 },
        lineStyle: { color: 'gradient', curveness: 0.52, opacity: 0.34 },
        data: nodes, links: links
      }]
    };
  }

  // ------------------------------------------------------------ raincloud
  function raincloudOption(data) {
    var mw = data.molecularWeight || { groups: [], display_cap: 1450, reference_weight: 500 };
    var groups = mw.groups || [];
    var baselines = [1.08, 0.16];
    var series = [];

    groups.forEach(function (g, idx) {
      var b = baselines[idx] !== undefined ? baselines[idx] : 0.16;
      var tip = function () {
        return '<strong>' + esc(t(g.label, g.label_zh)) + '</strong><br/>' +
          'n = ' + fmt(g.count) + '<br/>' +
          t('Median', '中位数') + ': <b>' + Number(g.median).toFixed(2) + ' Da</b><br/>' +
          'IQR: ' + Number(g.q1).toFixed(2) + '–' + Number(g.q3).toFixed(2) + ' Da<br/>' +
          '5th–95th: ' + Number(g.p05).toFixed(2) + '–' + Number(g.p95).toFixed(2) + ' Da';
      };

      series.push({
        name: t(g.label, g.label_zh) + ' density',
        type: 'custom', coordinateSystem: 'cartesian2d', z: 2,
        tooltip: { formatter: tip },
        renderItem: function (params, api) {
          var tops = g.density.map(function (d) { return api.coord([d[0], b + d[1] * 0.42]); });
          var bottoms = g.density.slice().reverse().map(function (d) { return api.coord([d[0], b]); });
          return {
            type: 'polygon',
            shape: { points: tops.concat(bottoms) },
            style: {
              fill: {
                type: 'linear', x: 0, y: 0, x2: 0, y2: 1,
                colorStops: [{ offset: 0, color: rgba(g.color, 0.68) }, { offset: 1, color: rgba(g.color, 0.08) }]
              },
              stroke: g.color, lineWidth: 2.3
            }
          };
        },
        data: [[idx, b]]
      });

      series.push({
        name: t(g.label, g.label_zh) + ' observations',
        type: 'scatter', coordinateSystem: 'cartesian2d', z: 4,
        symbolSize: 3.5, itemStyle: { color: g.color, opacity: 0.23 },
        tooltip: { show: false },
        data: (g.sample || []).map(function (v, i) {
          return [v, b - 0.055 - ((i * 17) % 13) * 0.006];
        })
      });

      series.push({
        name: t(g.label, g.label_zh) + ' quantiles',
        type: 'custom', coordinateSystem: 'cartesian2d', z: 7,
        tooltip: { formatter: tip },
        renderItem: function (params, api) {
          var y = b - 0.205;
          var p05 = api.coord([g.p05, y]);
          var q1 = api.coord([g.q1, y]);
          var med = api.coord([g.median, y]);
          var q3 = api.coord([g.q3, y]);
          var p95 = api.coord([g.p95, y]);
          return {
            type: 'group',
            children: [
              { type: 'line', shape: { x1: p05[0], y1: p05[1], x2: p95[0], y2: p95[1] }, style: { stroke: g.color, lineWidth: 2 } },
              { type: 'line', shape: { x1: p05[0], y1: p05[1] - 6, x2: p05[0], y2: p05[1] + 6 }, style: { stroke: g.color, lineWidth: 2 } },
              { type: 'line', shape: { x1: p95[0], y1: p95[1] - 6, x2: p95[0], y2: p95[1] + 6 }, style: { stroke: g.color, lineWidth: 2 } },
              { type: 'rect', shape: { x: q1[0], y: q1[1] - 9, width: Math.max(3, q3[0] - q1[0]), height: 18, r: 5 }, style: { fill: rgba(g.color, 0.22), stroke: g.color, lineWidth: 2 } },
              { type: 'line', shape: { x1: med[0], y1: med[1] - 12, x2: med[0], y2: med[1] + 12 }, style: { stroke: g.color, lineWidth: 3 } }
            ]
          };
        },
        data: [[idx, b]]
      });
    });

    series.push({
      type: 'line', coordinateSystem: 'cartesian2d', data: [[0, -0.18]], symbol: 'none', silent: true,
      lineStyle: { opacity: 0 },
      markLine: {
        silent: true, symbol: ['none', 'none'],
        label: {
          show: true, formatter: t('Lipinski reference · 500 Da', 'Lipinski 参考线 · 500 Da'),
          color: '#a4553f', backgroundColor: 'rgba(255,247,239,.95)', borderRadius: 5, padding: [4, 7]
        },
        lineStyle: { color: '#c66f53', type: 'dashed', width: 1.5 },
        data: [{ xAxis: mw.reference_weight }]
      }
    });

    return {
      textStyle: { fontFamily: FONT },
      animationDuration: 930,
      toolbox: toolbox('pvdp-molecular-weight-raincloud'),
      grid: { left: 64, right: 32, top: 70, bottom: 60 },
      tooltip: { confine: true },
      xAxis: {
        type: 'value', min: 0, max: mw.display_cap,
        name: t('Molecular weight (Da)', '分子量 (Da)'), nameLocation: 'middle', nameGap: 39,
        nameTextStyle: { color: '#667269', fontSize: 11 },
        axisLabel: { color: '#607269' },
        axisLine: { lineStyle: { color: '#bac9bf' } },
        splitLine: { lineStyle: { color: '#e4ebe5' } }
      },
      yAxis: {
        type: 'value', min: -0.18, max: 1.58,
        axisLabel: { show: false }, axisTick: { show: false },
        axisLine: { show: false }, splitLine: { show: false }
      },
      graphic: groups.map(function (g, idx) {
        var scope = g.scope === 'plant_virus_direct'
          ? t('Plant-virus direct evidence', '植物病毒直接证据')
          : t('General antiviral background', '通用抗病毒背景');
        return {
          type: 'group', left: 22, top: idx === 0 ? 88 : '61%',
          children: [
            { type: 'circle', shape: { cx: 6, cy: 7, r: 5 }, style: { fill: g.color } },
            {
              type: 'text',
              style: {
                x: 17, y: 0,
                text: t(g.label, g.label_zh) + '\n' + scope,
                fill: g.color, font: '700 11px sans-serif', lineHeight: 15
              }
            }
          ]
        };
      }),
      series: series
    };
  }

  // --------------------------------------------------- small-molecule scatter
  function moleculeScatterOption(data) {
    var rows = data.moleculeScatter || [];
    var allNames = ['ChEMBL', 'PubChem', 'Curated'];
    var colors = ['#65539b', '#c56e1e', '#356c9a'];
    var seriesNames = allNames.filter(function (name) {
      return rows.some(function (r) { return r.value[3] === name; });
    });
    var presentColors = seriesNames.map(function (name) { return colors[allNames.indexOf(name)]; });
    return {
      textStyle: { fontFamily: FONT },
      color: presentColors,
      animationDuration: 600,
      legend: { top: 4, textStyle: { color: '#667269', fontSize: 11 } },
      grid: { left: 52, right: 24, top: 58, bottom: 76, containLabel: true },
      dataZoom: [{ type: 'inside' }, { type: 'slider', bottom: 12, height: 18 }],
      tooltip: {
        trigger: 'item',
        formatter: function (p) {
          var v = p.value;
          if (!v) return '';
          return '<b>' + esc(v[4]) + '</b><br/>' +
            t('Public ID', '公开编号') + ': ' + esc(v[5]) + '<br/>' +
            'MW: ' + v[0] + ' · LogP: ' + v[1] + ' · TPSA: ' + v[2] + '<br/>' +
            t('Source', '来源') + ': ' + esc(v[3]) + '<br/>' +
            t('Virus links', '病毒关联') + ': ' + fmt(v[6]) + ' · ' +
            t('Activity pairs', '活性文献对') + ': ' + fmt(v[7]) + ' · ' +
            t('Papers', '文献') + ': ' + fmt(v[8]);
        }
      },
      xAxis: {
        name: t('Molecular weight', '分子量'), type: 'value',
        nameLocation: 'middle', nameGap: 28,
        nameTextStyle: { color: '#667269', fontSize: 11 },
        axisLabel: { color: '#667269', fontSize: 10.5 },
        splitLine: { lineStyle: { color: '#e2e9df' } }
      },
      yAxis: {
        name: 'AlogP', type: 'value',
        nameTextStyle: { color: '#667269', fontSize: 11 },
        axisLabel: { color: '#667269', fontSize: 10.5 },
        splitLine: { lineStyle: { color: '#e2e9df' } }
      },
      series: seriesNames.map(function (name) {
        return {
          name: name, type: 'scatter', large: true, largeThreshold: 2000, progressive: 4000,
          data: rows.filter(function (r) { return r.value[3] === name; }),
          symbolSize: function (val) { return Math.max(4, Math.min(22, 4 + Math.sqrt(Number(val[2] || 0)) / 3)); },
          emphasis: { focus: 'series' }
        };
      })
    };
  }

  // ------------------------------------------------------------ vector rose
  function vectorRoseOption(data) {
    return {
      textStyle: { fontFamily: FONT },
      color: ROSE_COLORS,
      animationDuration: 600,
      tooltip: {
        trigger: 'item',
        formatter: function (p) {
          return esc(p.name) + '<br/><b>' + fmt(p.value) + '</b> (' + Number(p.percent || 0).toFixed(1) + '%)';
        }
      },
      legend: { bottom: 6, left: 'center', itemGap: 14, textStyle: { color: '#667269', fontSize: 12 } },
      series: [{
        type: 'pie', radius: '58%', center: ['50%', '44%'],
        itemStyle: { borderColor: '#fff', borderWidth: 2 },
        label: { show: true, formatter: '{b}\n{d}%', fontSize: 11, color: '#304438' },
        labelLine: { show: true, length: 14, length2: 10, smooth: true },
        data: (data.vectorRose || []).map(function (r) {
          return { name: r.name === 'Other' ? t('Other', '其他') : r.name, value: r.value };
        })
      }]
    };
  }

  // --------------------------------------------------------------- funnel
  function funnelOption(data) {
    return {
      textStyle: { fontFamily: FONT },
      color: ['#3d8b57', '#356c9a', '#c56e1e', '#a84e3b', '#65539b'],
      animationDuration: 700,
      tooltip: {
        trigger: 'item',
        formatter: function (p) {
          return esc(p.name) + '<br/><b>' + fmt(p.value) + '</b>';
        }
      },
      series: [{
        type: 'funnel', left: '8%', top: 24, bottom: 16, width: '84%',
        minSize: '18%', maxSize: '100%', sort: 'descending', gap: 3,
        label: {
          position: 'inside', color: '#fff', fontWeight: 700,
          formatter: function (p) { return p.name + '\n' + fmt(p.value); }
        },
        data: (data.sequenceFunnel || []).map(function (r) {
          return { name: t(r.name, r.name_zh || r.name), value: r.value };
        })
      }]
    };
  }

  // ----------------------------------------------------------- page chrome
  function renderKpis(items) {
    var el = document.getElementById('kpi-strip');
    if (!el) return;
    el.innerHTML = (items || []).map(function (k) {
      var label = t(k.label, k.label_zh);
      var inner = '<b>' + fmt(k.value) + '</b><span>' + esc(label) + '</span>';
      var style = '--accent:' + esc(k.color);
      var title = k.note ? ' title="' + esc(k.note) + '"' : '';
      if (k.href) {
        return '<a class="kpi-rainbow__tile" style="' + style + '" href="' + esc(k.href) + '"' + title + '>' + inner + '</a>';
      }
      return '<article class="kpi-rainbow__tile" style="' + style + '"' + title + '>' + inner + '</article>';
    }).join('');
  }

  function renderMwSummary(data) {
    var el = document.getElementById('mw-summary');
    if (!el || !data.molecularWeight) return;
    el.innerHTML = (data.molecularWeight.groups || []).map(function (g) {
      return '<article class="stats-mw-summary__card" style="--cloud:' + esc(g.color) + '">' +
        '<span>' + esc(t(g.label, g.label_zh)) + '</span>' +
        '<strong>' + Number(g.median).toFixed(2) + ' Da</strong>' +
        '<small>n = ' + fmt(g.count) +
        ' · IQR ' + Number(g.q1).toFixed(2) + '–' + Number(g.q3).toFixed(2) + ' Da' +
        ' · ' + Number(g.under_500_percent).toFixed(1) + '% ' + t('at or below 500 Da', '≤ 500 Da') +
        '</small></article>';
    }).join('');
  }

  function renderMeta(data) {
    var el = document.getElementById('atlas-meta');
    if (!el) return;
    el.textContent = t('Snapshot ', '快照 ') + (data.generated_at || '—') +
      ' · ' + t('edition ', '版本 ') + (data.edition || '—') +
      ' · ' + t('all panels recomputed from shipped data files', '所有面板均从线上数据文件重算');
  }

  function render(data) {
    if (!window.echarts) {
      var err = document.getElementById('atlas-error');
      if (err) { err.textContent = 'ECharts failed to load.'; err.hidden = false; }
      return;
    }
    clearCharts();
    renderMeta(data);
    renderKpis(data.kpis);
    renderMwSummary(data);
    initChart('ch-treemap', treemapOption(data));
    initChart('ch-family', familyOption(data));
    initChart('ch-hosts', hostOption(data));
    initChart('ch-radar', radarOption(data));
    initChart('ch-sources', sourceMatrixOption(data));
    initChart('ch-sankey', sankeyOption(data));
    initChart('ch-raincloud', raincloudOption(data));
    initChart('ch-molecules', moleculeScatterOption(data));
    initChart('ch-vectors', vectorRoseOption(data));
    initChart('ch-funnel', funnelOption(data));
  }

  var resizeTimer = null;
  window.addEventListener('resize', function () {
    clearTimeout(resizeTimer);
    resizeTimer = setTimeout(function () {
      charts.forEach(function (c) { try { c.resize(); } catch (e) { /* ignore */ } });
    }, 140);
  });

  document.addEventListener('pvdb:langchange', function () {
    if (DATA) render(DATA);
  });

  function boot() {
    var loading = document.getElementById('atlas-loading');
    var body = document.getElementById('atlas-body');
    var errBox = document.getElementById('atlas-error');
    fetch('/data/data_atlas.json?t=' + Date.now(), { cache: 'no-cache' })
      .then(function (r) {
        if (!r.ok) throw new Error('HTTP ' + r.status);
        return r.json();
      })
      .then(function (data) {
        if (!data || !data.schema) throw new Error(t('Unexpected atlas payload', '数据全景数据格式异常'));
        DATA = data;
        if (loading) loading.hidden = true;
        if (body) body.hidden = false;
        render(data);
      })
      .catch(function (err) {
        if (loading) loading.hidden = true;
        if (errBox) {
          errBox.textContent = t('Could not load the data atlas: ', '无法加载数据全景：') + (err && err.message ? err.message : err);
          errBox.hidden = false;
        }
      });
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', boot);
  } else {
    boot();
  }
})();
