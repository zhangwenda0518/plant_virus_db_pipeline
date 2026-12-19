/* 图表交互：网络图 + 桑基图，点击后展示对应数据表格
 * 依赖 ECharts（/lib/echarts.min.js）与 PVDB_table（sra_table.js）
 */
(function () {
  'use strict';

  var COLORS = ['#1f6fa9', '#1f8a5f', '#b8860b', '#6b4f9e', '#b0413e',
                '#2d8fa8', '#8a6d3b', '#4a7c59', '#7b5ea7', '#c2673a',
                '#3f7fbf', '#5a9e6f', '#a8863c', '#8a5fa8', '#a85f5f'];

  function esc(s) {
    return String(s == null ? '' : s)
      .replace(/&/g, '&amp;').replace(/</g, '&lt;')
      .replace(/>/g, '&gt;').replace(/"/g, '&quot;');
  }

  function fmt(n) {
    if (n == null || n === '') return '';
    var v = Number(n);
    return isFinite(v) ? v.toLocaleString('en-US') : String(n);
  }

  // ---------------------------------------------------------------- 网络图
  /* cfg: {
   *   el, edges:[{src,dst,n_runs,...}], leftLabel, rightLabel,
   *   onSelect: function(sel)  // sel = {type:'node'|'edge', name, side, ...}
   * }
   */
  function network(cfg) {
    var el = typeof cfg.el === 'string' ? document.querySelector(cfg.el) : cfg.el;
    if (!el || !window.echarts) return;

    var edges = cfg.edges || [];
    var leftSet = {}, rightSet = {};
    edges.forEach(function (e) {
      leftSet[e.src] = (leftSet[e.src] || 0) + e.n_runs;
      rightSet[e.dst] = (rightSet[e.dst] || 0) + e.n_runs;
    });
    var leftNodes = Object.keys(leftSet).sort(function (a, b) { return leftSet[b] - leftSet[a]; });
    var rightNodes = Object.keys(rightSet).sort(function (a, b) { return rightSet[b] - rightSet[a]; });

    var maxL = Math.max.apply(null, leftNodes.map(function (n) { return leftSet[n]; }).concat([1]));
    var maxR = Math.max.apply(null, rightNodes.map(function (n) { return rightSet[n]; }).concat([1]));

    var nodes = [], links = [];
    leftNodes.forEach(function (n) {
      nodes.push({
        name: n, category: 0,
        symbolSize: 8 + 26 * Math.sqrt(leftSet[n] / maxL),
        value: leftSet[n]
      });
    });
    rightNodes.forEach(function (n) {
      nodes.push({
        name: n, category: 1,
        symbolSize: 8 + 26 * Math.sqrt(rightSet[n] / maxR),
        value: rightSet[n]
      });
    });
    var maxE = Math.max.apply(null, edges.map(function (e) { return e.n_runs; }).concat([1]));
    edges.forEach(function (e) {
      links.push({
        source: e.src, target: e.dst,
        value: e.n_runs,
        lineStyle: { width: 0.6 + 4.5 * Math.sqrt(e.n_runs / maxE) },
        _raw: e
      });
    });

    var chart = echarts.init(el, null, { renderer: 'canvas' });
    chart.setOption({
      backgroundColor: '#fff',
      tooltip: {
        formatter: function (p) {
          if (p.dataType === 'edge') {
            var r = p.data._raw;
            return '<b>' + esc(r.src) + ' → ' + esc(r.dst) + '</b><br>' +
              'Run：' + fmt(r.n_runs) + '<br>' +
              '病毒种：' + fmt(r.n_virus_species) + '<br>' +
              'spots：' + fmt(r.spots);
          }
          return '<b>' + esc(p.name) + '</b><br>' +
            (p.category === 0 ? (cfg.leftLabel || '左') : (cfg.rightLabel || '右')) +
            ' · 合计 Run：' + fmt(p.value) + '<br><i>点击筛选</i>';
        }
      },
      legend: [{ data: [cfg.leftLabel || '左侧', cfg.rightLabel || '右侧'], top: 4 }],
      series: [{
        type: 'graph',
        layout: 'none',
        roam: true,
        draggable: true,
        categories: [{ name: cfg.leftLabel || '左侧' }, { name: cfg.rightLabel || '右侧' }],
        data: nodes,
        links: links,
        // 左右分栏布局：左侧节点 x=80，右侧 x=520
        // ECharts graph 的 none 布局需要手动给 x/y
        edgeSymbol: ['none', 'arrow'],
        edgeSymbolSize: 4,
        label: {
          show: true,
          position: 'right',
          fontSize: 10,
          formatter: function (p) { return p.name; }
        },
        lineStyle: { color: 'source', curveness: 0.18, opacity: 0.45 },
        emphasis: {
          focus: 'adjacency',
          lineStyle: { opacity: 0.95, width: 3 }
        }
      }]
    });

    // 手动计算左右分栏坐标（按权重纵向排布）
    function layout() {
      var h = el.clientHeight || 620;
      var pad = 40;
      var usable = h - pad * 2;
      var opts = chart.getOption();
      var data = opts.series[0].data;

      function place(list, x) {
        var total = 0;
        list.forEach(function (n) { total += Math.sqrt(n.value); });
        var y = pad;
        list.forEach(function (n) {
          var share = Math.sqrt(n.value) / (total || 1);
          n.x = x;
          n.y = y + usable * share / 2;
          y += usable * share;
        });
      }
      var L = data.filter(function (n) { return n.category === 0; })
                  .sort(function (a, b) { return b.value - a.value; });
      var R = data.filter(function (n) { return n.category === 1; })
                  .sort(function (a, b) { return b.value - a.value; });
      place(L, 130);
      place(R, 520);

      chart.setOption({ series: [{ data: data }] });
    }
    layout();

    chart.on('click', function (p) {
      if (p.dataType === 'edge') {
        cfg.onSelect && cfg.onSelect({
          type: 'edge', src: p.data.source, dst: p.data.target,
          raw: p.data._raw
        });
      } else if (p.dataType === 'node') {
        cfg.onSelect && cfg.onSelect({
          type: 'node', name: p.name,
          side: p.data.category === 0 ? 'left' : 'right',
          value: p.data.value
        });
      }
    });

    window.addEventListener('resize', function () { chart.resize(); layout(); });
    return chart;
  }

  // ---------------------------------------------------------------- 桑基图
  /* cfg: { el, flows:[{host_family, virus_family, virus_genus, n_runs,...}],
   *        hostLabel, onSelect: function(sel) }
   * sel = {type:'host'|'vfam'|'vgenus'|'link', ...}
   */
  function sankey(cfg) {
    var el = typeof cfg.el === 'string' ? document.querySelector(cfg.el) : cfg.el;
    if (!el || !window.echarts) return;

    var flows = cfg.flows || [];
    var hostSum = {}, vfamSum = {}, vgenSum = {};
    flows.forEach(function (f) {
      hostSum[f.host_family] = (hostSum[f.host_family] || 0) + f.n_runs;
      vfamSum[f.virus_family] = (vfamSum[f.virus_family] || 0) + f.n_runs;
      vgenSum[f.virus_genus] = (vgenSum[f.virus_genus] || 0) + f.n_runs;
    });

    function topKeys(obj, k) {
      return Object.keys(obj).sort(function (a, b) { return obj[b] - obj[a]; }).slice(0, k);
    }
    var hosts = topKeys(hostSum, cfg.maxHosts || 18);
    var vfams = topKeys(vfamSum, cfg.maxVfams || 12);
    var vgens = topKeys(vgenSum, cfg.maxVgens || 26);
    var hSet = {}, fSet = {}, gSet = {};
    hosts.forEach(function (h) { hSet[h] = 1; });
    vfams.forEach(function (v) { fSet[v] = 1; });
    vgens.forEach(function (g) { gSet[g] = 1; });

    // 聚合到三层，超出 top-N 的归入「其他」
    var a1 = {}, a2 = {};
    flows.forEach(function (f) {
      var h = hSet[f.host_family] ? f.host_family : '其他宿主';
      var vf = fSet[f.virus_family] ? f.virus_family : '其他病毒科';
      var vg = gSet[f.virus_genus] ? f.virus_genus : '其他病毒属';
      a1[h + '\u0001' + vf] = (a1[h + '\u0001' + vf] || 0) + f.n_runs;
      a2[vf + '\u0001' + vg] = (a2[vf + '\u0001' + vg] || 0) + f.n_runs;
    });

    var names = {};
    function addName(n) { names[n] = 1; }
    var links = [], linkMeta = [];
    Object.keys(a1).forEach(function (k) {
      var p = k.split('\u0001');
      addName(p[0]); addName(p[1]);
      links.push({ source: p[0], target: p[1], value: a1[k] });
      linkMeta.push({ stage: 1, host: p[0], vfam: p[1], value: a1[k] });
    });
    Object.keys(a2).forEach(function (k) {
      var p = k.split('\u0001');
      addName(p[0]); addName(p[1]);
      links.push({ source: p[0], target: p[1], value: a2[k] });
      linkMeta.push({ stage: 2, vfam: p[0], vgenus: p[1], value: a2[k] });
    });

    var nodes = Object.keys(names).map(function (n) {
      var depth = hSet[n] || n === '其他宿主' ? 0
                : (fSet[n] || n === '其他病毒科' ? 1 : 2);
      return { name: n, depth: depth, itemStyle: { color: COLORS[depth * 4 % COLORS.length] } };
    });

    var chart = echarts.init(el, null, { renderer: 'canvas' });
    chart.setOption({
      backgroundColor: '#fff',
      tooltip: {
        trigger: 'item',
        formatter: function (p) {
          if (p.dataType === 'edge') {
            return '<b>' + esc(p.data.source) + ' → ' + esc(p.data.target) + '</b><br>' +
              'Run：' + fmt(p.data.value) + '<br><i>点击筛选明细</i>';
          }
          return '<b>' + esc(p.name) + '</b><br>Run 合计：' + fmt(p.value) + '<br><i>点击筛选</i>';
        }
      },
      series: [{
        type: 'sankey',
        left: 8, right: 120, top: 16, bottom: 16,
        nodeWidth: 14,
        nodeGap: 9,
        data: nodes,
        links: links,
        emphasis: { focus: 'adjacency' },
        label: { fontSize: 10, color: '#1a2b3c' },
        lineStyle: { color: 'gradient', opacity: 0.42, curveness: 0.5 }
      }]
    });

    chart.on('click', function (p) {
      if (p.dataType === 'edge') {
        var m = null;
        for (var i = 0; i < links.length; i++) {
          if (links[i].source === p.data.source && links[i].target === p.data.target) {
            m = linkMeta[i]; break;
          }
        }
        cfg.onSelect && cfg.onSelect({
          type: 'link', source: p.data.source, target: p.data.target,
          meta: m, value: p.data.value
        });
      } else if (p.dataType === 'node') {
        var nm = p.name;
        var kind = (hSet[nm] || nm === '其他宿主') ? 'host'
                 : (fSet[nm] || nm === '其他病毒科' ? 'vfam' : 'vgenus');
        cfg.onSelect && cfg.onSelect({ type: 'node', name: nm, kind: kind, value: p.value });
      }
    });

    window.addEventListener('resize', function () { chart.resize(); });
    return chart;
  }

  window.PVDB_chart = { network: network, sankey: sankey, esc: esc, fmt: fmt };
})();
