/* Explore-by-dimension — shared renderer for /explore/ and its sub-pages. */

/* embed=1: hide the global site nav and the dimension nav so the page can be
 * embedded by the Full DB dimension wrappers without double chrome. */
try {
  if (new URLSearchParams(location.search).get("embed") === "1") {
    document.documentElement.classList.add("pvdb-embed");
  }
} catch (e) { /* noop */ }
(function () {
  "use strict";

  /* Follow the site-wide language choice (i18n.js stores pvdb_lang). */
  function isZh() {
    try { return (localStorage.getItem("pvdb_lang") || "en") === "zh"; }
    catch (e) { return false; }
  }
  try { document.documentElement.lang = isZh() ? "zh-CN" : "en"; } catch (e) {}
  function T(en, zh) { return isZh() ? zh : en; }
  /* Label from an index field pair, e.g. value_label_en / value_label_zh. */
  function pick(d, base) {
    return isZh() ? (d[base + "_zh"] || d[base + "_en"]) : (d[base + "_en"] || d[base + "_zh"]);
  }
  /* Value-column label: value_label (i = 1), value2_label, value3_label. */
  function vLabel(d, i) {
    if (i === 2 && state.dim === 'host' && state.hostLevel !== 'species') return T('Host species', '宿主种数');
    return pick(d, "value" + (i > 1 ? i : "") + "_label") || (i < 2 ? T("Count", "数量") : "");
  }
  document.addEventListener("pvdb:langchange", function () { location.reload(); });

  var DATA_URL = "/data/explore/explore_index.json";
  var HUB_URL = "/data/explore/explore_hub.json";
  var DIM_URL = "/data/explore/explore_dim_";
  var PAGES = {
    countries: "country",
    time: "time",
    hosts: "host",
    genome: "genome",
    structure: "structure",
    symptoms: "symptom",
    taxonomy: "taxonomy",
    vectors: "vector",
    transmission: "transmission",
    control: "control",
    quarantine: "quarantine"
  };
  var ORDER = ["taxonomy", "structure", "genome", "time", "country", "host",
               "symptom", "vector", "transmission", "control", "quarantine"];
  var META = {
    country: { icon: "🌍", path: "countries/", zh: "国家 / 地区" },
    time: { icon: "📈", path: "time/", zh: "时间段" },
    host: { icon: "🌱", path: "hosts/", zh: "宿主植物" },
    genome: { icon: "🧬", path: "genome/", zh: "分子类型" },
    structure: { icon: "🧩", path: "structure/", zh: "节段 / 非节段" },
    symptom: { icon: "🍂", path: "symptoms/", zh: "症状" },
    taxonomy: { icon: "📚", path: "taxonomy/", zh: "病毒科 / 属" },
    vector: { icon: "🐛", path: "vectors/", zh: "媒介" },
    transmission: { icon: "🔁", path: "transmission/", zh: "传播方式" },
    control: { icon: "🛡️", path: "control/", zh: "管控方式" },
    quarantine: { icon: "🚨", path: "quarantine/", zh: "检疫病毒" }
  };

  var state = { dim: null, rows: [], filtered: [], sort: "value_desc",
                q: "", rank: "all", granularity: "year",
                status: "all", family: "", hostLevel: "species",
                page: 1, pageSize: 50 };
  var payload = null;
  var ctx, ui, figures;

  function currentRows() {
    var d = payload.dimensions[state.dim];
    if (state.dim === "time") {
      if (state.granularity === "decade") return d.rows_decade || d.rows;
      if (state.granularity === "five_year") return d.rows_5year || d.rows;
    }
    if (state.dim === "host") {
      if (state.hostLevel === "genus") return d.rows_genus || d.rows;
      if (state.hostLevel === "family") return d.rows_family || d.rows;
      if (state.hostLevel === "order") return d.rows_order || d.rows;
    }
    return d.rows;
  }

  function readUrlState() {
    var p;
    try { p = new URLSearchParams(location.search); } catch (e) { return; }
    if (p.get("q")) state.q = p.get("q");
    var sorts = ['value_desc', 'value_asc', 'name_asc'];
    if (payload.dimensions[state.dim].value2_label_en) sorts.push('value2_desc');
    if (state.dim === 'time') {
      sorts.push('time_asc', 'time_desc'); state.sort = 'time_asc';
      if (['year', 'decade', 'five_year'].includes(p.get('granularity'))) state.granularity = p.get('granularity');
    }
    if (sorts.includes(p.get('sort'))) state.sort = p.get('sort');
    if (state.dim === 'taxonomy') {
      if (['family', 'genus'].includes(p.get('rank'))) state.rank = p.get('rank');
      state.family = p.get('family') || '';
    }
    if (state.dim === 'quarantine' && p.get('status')) state.status = p.get('status');
    if (state.dim === 'host' && p.get('level')) state.hostLevel = p.get('level');
    var page = Number(p.get('page'));
    if (Number.isSafeInteger(page) && page > 0) state.page = page;
  }

  function writeUrlState() {
    if (!state.dim) return;
    var p = new URLSearchParams();
    if (state.q) p.set("q", state.q);
    if (state.sort !== (state.dim === 'time' ? 'time_asc' : 'value_desc')) p.set('sort', state.sort);
    if (state.page > 1) p.set('page', state.page);
    if (state.rank && state.rank !== "all" && !(state.dim === "taxonomy" && state.family)) {
      p.set("rank", state.rank);
    }
    if (state.dim === "time" && state.granularity !== "year") p.set("granularity", state.granularity);
    if (state.dim === "quarantine" && state.status !== "all") p.set("status", state.status);
    if (state.dim === "taxonomy" && state.family) p.set("family", state.family);
    if (state.dim === "host" && state.hostLevel !== "species") p.set("level", state.hostLevel);
    var existing = new URLSearchParams(location.search);
    ['embed', 'snapshot'].forEach(function (key) { if (existing.has(key)) p.set(key, existing.get(key)); });
    var qs = p.toString();
    var url = location.pathname + (qs ? "?" + qs : "") + location.hash;
    try { history.replaceState(null, "", url); } catch (e) { /* noop */ }
  }

  function esc(s) {
    return String(s == null ? "" : s)
      .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;").replace(/'/g, "&#39;");
  }
  function fmt(n) {
    if (n == null || n === "") return "—";
    var x = Number(n);
    return isFinite(x) ? x.toLocaleString("en-US") : esc(n);
  }
  function fmtRaw(n) {
    if (n == null || n === "") return "—";
    return esc(String(n));
  }
  function isNarrow() {
    try { return window.innerWidth < 760; } catch (e) { return false; }
  }
  function enc(s) { return encodeURIComponent(String(s == null ? "" : s)); }
  function $id(id) { return document.getElementById(id); }
  function pageKey() {
    var parts = location.pathname.split("/").filter(Boolean);
    var last = parts.length ? parts[parts.length - 1].toLowerCase() : "";
    if (last === "index.html") last = parts[parts.length - 2] || "";
    return PAGES[last] || null;
  }
  function virusLink(name) {
    return "/viruspage/?q=" + enc(name);
  }
  function exampleHref(kind, name) {
    if (kind === "vector") return "/relations/?tab=vector&q=" + enc(name);
    if (kind === "family") return "/taxa/?taxon=" + enc(name);
    if (kind === "country") return "/country/?iso3=" + enc(name);
    return virusLink(name);
  }

  var PALETTE = ["#1f6b4a", "#2f8f63", "#57a8c4", "#e0a458", "#c05a5a",
                 "#7b6bb0", "#4f8f8a", "#d08c60", "#8a9a5b", "#b56576",
                 "#5a7d9a", "#9b7e46"];

  function truncate(s, n) {
    s = String(s == null ? "" : s);
    return s.length > n ? s.slice(0, n - 1) + "…" : s;
  }
  function shortLabel(s, n) { return truncate(s, n || 26); }

  function _hex(h) {
    h = h.replace("#", "");
    return [parseInt(h.slice(0, 2), 16), parseInt(h.slice(2, 4), 16), parseInt(h.slice(4, 6), 16)];
  }
  function _mix(a, b, t) {
    var A = _hex(a), B = _hex(b);
    return "rgb(" + A.map(function (x, i) {
      return Math.round(x + (B[i] - x) * Math.max(0, Math.min(1, t)));
    }).join(",") + ")";
  }
  function greenShade(v, max) {
    var t = max > 0 ? Math.min(1, v / max) : 0;
    return _mix("#dcefe2", "#1f6b4a", Math.pow(t, 0.75));
  }

  /* Plotly is 3.6 MB / ~1.1 MB br. Load it off the critical path and start the
     download in parallel with the JSON index instead of blocking first paint. */
  var PLOTLY_PROMISE = null;
  function ensurePlotly() {
    if (window.Plotly) return Promise.resolve();
    if (!PLOTLY_PROMISE) {
      PLOTLY_PROMISE = new Promise(function (resolve, reject) {
        var s = document.createElement("script");
        s.src = "/lib/plotly.min.js";
        s.async = true;
        s.onload = function () { resolve(); };
        s.onerror = function () { PLOTLY_PROMISE = null; reject(new Error("Plotly failed to load")); };
        document.head.appendChild(s);
      });
    }
    return PLOTLY_PROMISE;
  }
  function plotChart(id, traces, layout, config) {
    ensurePlotly().then(function () {
      if (!$id(id) || (id === 'chart' && !state.filtered.length)) return;
      if (id === 'chart' && !layout.height) layout.height = isNarrow() ? 360 : 405;
      return window.Plotly.newPlot(id, traces, layout, config);
    }).catch(function () {
      var el = document.getElementById(id);
      if (el) el.innerHTML = '<div class="notice" role="status">' + T("Chart unavailable. Reload this page to try again.", "图表暂时无法显示，请刷新页面重试。") + '</div>';
    });
  }

  function chartLayout(extra) {
    var base = {
      paper_bgcolor: "rgba(0,0,0,0)",
      plot_bgcolor: "rgba(0,0,0,0)",
      font: { family: "Inter, -apple-system, Segoe UI, sans-serif", color: "#1d2b24", size: 12 },
      hoverlabel: { bgcolor: "#143d2c", font: { color: "#ffffff", size: 12 } }
    };
    if (extra) for (var k in extra) base[k] = extra[k];
    return base;
  }

  function renderDonut(rows, unit) {
    var sorted = rows.slice().sort(function (a, b) { return b.value - a.value; });
    var total = sorted.reduce(function (s, r) { return s + (Number(r.value) || 0); }, 0);
    var trace = {
      type: "pie", hole: 0.58,
      labels: sorted.map(function (r) { return r.label; }),
      values: sorted.map(function (r) { return r.value; }),
      customdata: sorted.map(function (r) { return r; }),
      marker: {
        colors: sorted.map(function (r, i) { return PALETTE[i % PALETTE.length]; }),
        line: { color: "#ffffff", width: 2 }
      },
      textinfo: "percent",
      /* slices under 5% pile up at the top of the ring; hover still shows them */
      texttemplate: sorted.map(function (r) { return r.value / (total || 1) >= 0.05 ? "%{percent}" : " "; }),
      textfont: { size: 11 },
      sort: false,
      hovertemplate: "<b>%{label}</b><br>" + esc(unit) + ": %{value}<br>%{percent}<extra></extra>"
    };
    plotChart("chart", [trace], chartLayout({
      margin: { l: 8, r: 12, t: 10, b: 10 },
      legend: isNarrow() ? { orientation: 'h', x: 0, y: -0.05, font: { size: 11 } } :
        { orientation: "v", x: 1.02, y: 0.5, font: { size: 12 } },
      annotations: [{
        text: "<b>" + fmt(total) + "</b><br><span style='font-size:11px;color:#5c6b62'>" + esc(unit) + "</span>",
        showarrow: false, font: { size: 20, color: "#1f6b4a" }
      }]
    }), { displayModeBar: false, responsive: true });
    $id('chartNote').textContent = T('Percentages use the sum of visible categories. Toggle a category in the legend to change the denominator.',
      '占比以当前可见类别的合计数为分母。点击图例隐藏或显示类别时，分母随之变化。');
  }

  function _hierarchy(rows, parentOf, rootName, unit, groupLimit, leafLimit) {
    var groups = new Map();
    rows.forEach(function (r) {
      var g = parentOf(r) || T("Unspecified", "未指定");
      if (!groups.has(g)) groups.set(g, []);
      groups.get(g).push(r);
    });
    var groupKeys = Array.from(groups.keys()).sort(function (a, b) {
      var sa = groups.get(a).reduce(function (s, r) { return s + r.value; }, 0);
      var sb = groups.get(b).reduce(function (s, r) { return s + r.value; }, 0);
      return sb - sa;
    });
    var keep = groupKeys.slice(0, groupLimit);
    var grand = rows.reduce(function (s, r) { return s + r.value; }, 0) || 1;
    var restKeys = groupKeys.slice(groupLimit);

    var labels = [rootName], parents = [""], ids = ["root"], values = [0],
        colors = ["#eef4ef"], custom = [rootName];
    var total = 0;
    keep.forEach(function (g, gi) {
      var items = groups.get(g).slice().sort(function (a, b) { return b.value - a.value; });
      var gid = "g" + gi;
      var gsum = items.reduce(function (s, r) { return s + r.value; }, 0);
      var gmax = Math.max.apply(null, items.map(function (r) { return r.value; }).concat([1]));
      labels.push(gsum / grand >= 0.03 ? truncate(g, 28) : ""); parents.push("root"); ids.push(gid);
      values.push(gsum); colors.push("#cfe5d6"); custom.push(g);
      var top = items.slice(0, leafLimit);
      top.forEach(function (r, ri) {
        labels.push(ri < 2 && r.value / grand >= 0.02 ? truncate(r.label, 32) : ""); parents.push(gid); ids.push(gid + "r" + ri);
        values.push(r.value); colors.push(greenShade(r.value, gmax)); custom.push(r.label);
      });
      var rest = items.slice(leafLimit);
      if (rest.length) {
        var restSum = rest.reduce(function (s, r) { return s + r.value; }, 0);
        labels.push(T("Other", "其他")); parents.push(gid); ids.push(gid + "other");
        values.push(restSum); colors.push("#e7f0ea");
        custom.push(isZh() ? (g + " 其他 " + rest.length + " " + unit + "：" + restSum) : ("Other in " + g + " — " + rest.length + " " + unit + ": " + restSum));
      }
      total += gsum;
    });
    if (restKeys.length) {
      var otherSum = 0, otherN = 0;
      restKeys.forEach(function (g) {
        var items = groups.get(g);
        otherN += items.length;
        otherSum += items.reduce(function (s, r) { return s + r.value; }, 0);
      });
      labels.push(T("Other groups", "其他类群")); parents.push("root"); ids.push("gother");
      values.push(otherSum); colors.push("#cfe5d6");
      custom.push(isZh() ? ("其他类群 — " + restKeys.length + " 个类群，" + otherN + " " + unit + "：" + otherSum) : ("Other groups — " + restKeys.length + " groups, " + otherN + " " + unit + ": " + otherSum));
      total += otherSum;
    }
    values[0] = total;
    return { labels: labels, parents: parents, ids: ids, values: values,
             colors: colors, custom: custom, total: total };
  }

  function renderSunburst(rows, opts) {
    var h = _hierarchy(rows, opts.parentOf, opts.rootName, opts.unit,
                       opts.groupLimit || 12, opts.leafLimit || 8);
    plotChart("chart", [{
      type: "sunburst",
      labels: h.labels, parents: h.parents, ids: h.ids, values: h.values,
      customdata: h.custom,
      marker: { colors: h.colors, line: { color: "#ffffff", width: 1 } },
      branchvalues: "total",
      maxdepth: 3,
      insidetextorientation: "radial",
      textinfo: "label",
      textfont: { size: 11 },
      hovertemplate: "<b>%{customdata}</b><br>" + esc(opts.unit) + ": %{value}<extra></extra>"
    }], chartLayout({
      height: isNarrow() ? 350 : 465,
      margin: { l: 10, r: 10, t: 10, b: 10 }
    }), { displayModeBar: false, responsive: true });
    $id("chartNote").textContent = isZh() ?
      "旭日图：内环 = " + opts.groupLabel + "，外环 = " + opts.leafLabel + "（每组前 " + (opts.leafLimit || 8) +
      " 个，其余归入“其他”）。展示前 " + (opts.groupLimit || 12) + " 组，其余组另行合并。面积表示关联数，跨组不去重。" :
      "Sunburst: inner ring = " + opts.groupLabel + ", outer ring = " + opts.leafLabel + " (top " + (opts.leafLimit || 8) +
      " per group). Top " + (opts.groupLimit || 12) + " groups shown; remaining items and groups are pooled. Area counts links, not distinct species across groups.";
  }

  function renderTreemapFlat(rows, rootName, unit) {
    var sorted = rows.slice().sort(function (a, b) { return b.value - a.value; }).slice(0, 22);
    var total = sorted.reduce(function (s, r) { return s + r.value; }, 0);
    var max = Math.max.apply(null, sorted.map(function (r) { return r.value; }).concat([1]));
    var labels = [rootName], parents = [""], ids = ["root"], values = [total],
        colors = ["#eef4ef"], custom = [rootName];
    sorted.forEach(function (r, i) {
      labels.push(r.value / (total || 1) >= 0.025 ? truncate(r.label, 24) : ""); parents.push("root"); ids.push("t" + i);
      values.push(r.value); colors.push(greenShade(r.value, max)); custom.push(r.label);
    });
    plotChart("chart", [{
      type: "treemap", labels: labels, parents: parents, ids: ids, values: values,
      customdata: custom,
      marker: { colors: colors, line: { color: "#ffffff", width: 2 } },
      branchvalues: "total",
      textinfo: "label",
      hovertemplate: "<b>%{customdata}</b><br>" + esc(unit) + ": %{value}<extra></extra>",
      pathbar: { visible: true }
    }], chartLayout({ margin: { l: 4, r: 4, t: 4, b: 4 }, height: 380 }),
      { displayModeBar: false, responsive: true });
    $id("chartNote").textContent = isZh() ?
      "矩形树图：面积 = " + esc(unit) + "。悬停查看精确数量，点击色块放大。当 GenBank 记录不一致时，同一物种可能出现在多个类别下。" :
      "Treemap: area = " + esc(unit) +
      ". Hover for the exact count; click a block to zoom in. A species can appear under more than one category when its GenBank records disagree.";
  }

  function renderTaxonomyTreemap(d) {
    var rows = state.filtered;
    if (state.rank === 'genus' || !rows.some(r => r.rank === 'family')) { renderBar(rows, d); return; }
    var fams = rows.filter(function (r) { return r.rank === "family"; })
      .sort(function (a, b) { return b.value - a.value; }).slice(0, 18);
    var famSet = {};
    fams.forEach(function (f) { famSet[f.label] = 1; });
    var genera = rows.filter(function (r) {
      return r.rank === "genus" && famSet[r.sub];
    });
    var total = fams.reduce(function (s, f) { return s + f.value; }, 0) || 1;
    var labels = [T("Families", "科")], parents = [""], ids = ["root"], values = [0],
        colors = ["#eef4ef"], custom = [T("All families", "全部科")];
    function push(label, parent, id, value, color, hover, minShare) {
      labels.push(value / total >= (minShare || 0.006) ? label : "");
      parents.push(parent); ids.push(id); values.push(value); colors.push(color);
      custom.push(hover);
    }
    fams.forEach(function (f, i) {
      var fid = "f" + i;
      var kids = genera.filter(function (g) { return g.sub === f.label; })
        .sort(function (a, b) { return b.value - a.value; });
      var kidSum = kids.reduce(function (s, g) { return s + g.value; }, 0);
      var kmax = Math.max.apply(null, kids.map(function (g) { return g.value; }).concat([1]));
      push(truncate(f.label, 26), "root", fid, f.value, "#b9d8c4",
          isZh() ? (f.label + " — " + f.value + " 个物种") : (f.label + " — " + f.value + " species"), 0.004);
      kids.slice(0, 6).forEach(function (g, j) {
        push(truncate(g.label, 24), fid, fid + "g" + j, g.value, greenShade(g.value, kmax),
          isZh() ? (g.label + " — " + g.value + " 个物种") : (g.label + " — " + g.value + " species"), 0.012);
      });
      var restSum = kids.slice(6).reduce(function (s, g) { return s + g.value; }, 0);
      var other = restSum + (f.value - kidSum);
      if (other > 0) {
        push(T("other genera", "其他属"), fid, fid + "other", other, "#e7f0ea",
          isZh() ? (f.label + " — 其他属：" + other) : (f.label + " — other genera: " + other), 0.012);
      }
    });
    values[0] = fams.reduce(function (s, f) { return s + f.value; }, 0);
    plotChart("chart", [{
      type: "treemap", labels: labels, parents: parents, ids: ids, values: values,
      customdata: custom,
      marker: { colors: colors, line: { color: "#ffffff", width: 2 } },
      branchvalues: "total",
      textinfo: "label",
      textfont: { size: 10 },
      tiling: { pad: 2 },
      hovertemplate: "<b>%{customdata}</b><extra></extra>",
      pathbar: { visible: true }
    }], chartLayout({ margin: { l: 4, r: 4, t: 4, b: 4 }, height: 500 }),
      { displayModeBar: false, responsive: true });
    $id('chartNote').textContent = T('Area represents species counts. Showing up to 18 family labels by species count. Select a family to see available genera.',
      '面积表示物种数，按此数量最多展示 18 个科标签。点击科可查看对应的属。');
  }

  function renderBubble(rows, d) {
    var sorted = rows.slice().sort(function (a, b) { return b.value - a.value; });
    var maxV = Math.max.apply(null, sorted.map(function (r) { return r.value; }).concat([1]));
    var texts = sorted.map(function (r, i) { return i < 12 ? shortLabel(r.label, 16) : ""; });
    plotChart("chart", [{
      type: "scatter", mode: "markers+text",
      x: sorted.map(function (r) { return r.value2; }),
      y: sorted.map(function (r) { return r.value; }),
      text: texts,
      /* alternate above / below so neighbours in a cluster stop overlapping */
      textposition: sorted.map(function (r, i) { return i < 12 ? (i % 2 ? "bottom center" : "top center") : "none"; }),
      textfont: { size: 10, color: "#3f5147" },
      customdata: sorted.map(function (r) { return r.label; }),
      marker: {
        size: sorted.map(function (r) { return 9 + 34 * Math.sqrt((r.value || 0) / maxV); }),
        color: sorted.map(function (r) { return r.value; }),
        colorscale: [[0, "#e6f2e9"], [0.5, "#57b07e"], [1, "#1f6b4a"]],
        showscale: true,
        colorbar: { title: T("Viruses", "病毒数"), thickness: 10, len: 0.65 },
        line: { color: "#ffffff", width: 1.5 },
        opacity: 0.9
      },
      hovertemplate: T("<b>%{customdata}</b><br>Viruses: %{y}<br>Evidence records: %{x}<extra></extra>",
        "<b>%{customdata}</b><br>病毒数: %{y}<br>证据记录: %{x}<extra></extra>")
    }], chartLayout({
      margin: { l: 56, r: 70, t: 18, b: 46 },
      xaxis: { title: T("Evidence records", "证据记录"), gridcolor: "#edf3ee", zeroline: false },
      yaxis: { title: T("Viruses", "病毒数"), gridcolor: "#edf3ee", zeroline: false },
      hovermode: "closest"
    }), { displayModeBar: false, responsive: true });
    $id("chartNote").textContent = T("Bubble size = viruses; x = evidence records. Hover a bubble for the symptom and exact counts.",
      "气泡大小 = 病毒数；横轴 = 证据记录数。悬停查看症状与精确数量。");
  }

  // The export and the on-screen table share the same filtered rows, across pages.
  function displayLabel(row) {
    if (isZh() && state.dim === 'time' && /^\d{4}s$/.test(row.label)) return row.label.slice(0, 4) + ' 年代';
    return row.label;
  }

  function displaySub(row) {
    if (isZh() && state.dim === 'time' && row.sub === '5-year period') return '五年期';
    if (isZh() && state.dim === 'time' && /^\d{4}s$/.test(row.sub)) return row.sub.slice(0, 4) + ' 年代';
    return row.sub || '';
  }

  function tableData(localized) {
    var d = payload.dimensions[state.dim];
    var secondary = state.dim === 'host' && state.hostLevel !== 'species' ? 'Host species' : d.value2_label_en;
    var columns = localized ? [nameColumnLabel(state.dim), T('Group', '分组'), vLabel(d, 1), vLabel(d, 2), vLabel(d, 3)] :
      ['label', 'sub', d.value_label_en || 'value', secondary, d.value3_label_en, 'tags', 'examples', 'href'];
    var keep = columns.map((_, i) => i).filter(i => columns[i]);
    return [keep.map(i => columns[i])].concat(state.filtered.map(function (r) {
      var data = [localized ? displayLabel(r) : r.label, localized ? displaySub(r) : r.sub, r.value, r.value2, r.value3];
      if (!localized) data.push((r.tags || []).join('; '), (r.examples || []).join('; '), r.href || '');
      return keep.map(i => data[i]);
    }));
  }

  function countLine(dim, d, totals) {
    var n = d.count == null ? d.rows.length : d.count;
    if (dim === 'country') return '<b>' + fmt(n) + '</b> ' + T('labels', '个地理标签') + ' · ' + fmt(totals.countries) + ' ISO-3';
    if (dim === "time") return "<b>" + fmt(n) + "</b> " + T("years with records", "有记录年份");
    if (dim === 'host') return esc(ui.hostScope());
    if (dim === "genome") return "<b>" + fmt(n) + "</b> " + T("molecule types", "分子类型");
    if (dim === "structure") return "<b>" + fmt(n) + "</b> " + T("structure classes", "结构类型");
    if (dim === "symptom") return "<b>" + fmt(n) + "</b> " + T("symptom labels", "症状标签");
    if (dim === "taxonomy") return "<b>" + fmt(totals.family_labels || totals.families) + "</b> " +
      T("family labels", "科标签") + " · <b>" + fmt(totals.genus_labels || totals.genera) + "</b> " +
      T("genus labels", "属标签");
    if (dim === "vector") return "<b>" + fmt(n) + "</b> " + T("vector taxa", "媒介类群");
    if (dim === "transmission") return "<b>" + fmt(n) + "</b> " + T("transmission routes", "传播途径");
    if (dim === "control") return "<b>" + fmt(n) + "</b> " + T("control strategies", "防控策略");
    if (dim === "quarantine") return "<b>" + fmt(totals.quarantine_viruses ?? n) + "</b> " +
      T("regulated species", "个受管制物种");
    return "<b>" + fmt(n) + "</b> entities";
  }

  function dimCount(dim, n) {
    n = n || 0;
    if (dim === 'country') return fmt(n) + ' ' + T('location labels', '地理标签');
    if (dim === "time") return fmt(n) + " " + T("years", "年");
    if (dim === 'host') return ui.hostScope();
    if (dim === "genome") return fmt(n) + " " + T("types", "类型");
    if (dim === "structure") return fmt(n) + " " + T("classes", "类");
    if (dim === "symptom") return fmt(n) + " " + T("labels", "标签");
    if (dim === "taxonomy") return fmt(payload.totals.family_labels || payload.totals.families) + " " +
      T("family labels", "科标签") + " · " + fmt(payload.totals.genus_labels || payload.totals.genera) + " " +
      T("genus labels", "属标签");
    if (dim === "vector") return fmt(n) + " " + T("vectors", "媒介");
    if (dim === "transmission") return fmt(n) + " " + T("routes", "途径");
    if (dim === "control") return fmt(n) + " " + T("strategies", "策略");
    if (dim === "quarantine") return fmt(payload.totals.quarantine_viruses || n) + " " +
      T("viruses", "病毒");
    return fmt(n);
  }

  /* Title and row count for a dimension tile. A per-dimension slice carries
     the other dimensions only as counts in payload.nav. */
  function navMeta(dim) {
    var d = payload.dimensions[dim];
    if (d) return { n: (d.rows || []).length, en: d.title_en || "", zh: d.title_zh || "" };
    var x = (payload.nav && payload.nav[dim]) || {};
    return { n: x.n || 0, en: x.en || "", zh: x.zh || META[dim].zh || "" };
  }

  function renderDimNav() {
    var el = $id("dimNav");
    if (!el) return;
    el.innerHTML = ORDER.map(function (dim) {
      var m = META[dim], cur = dim === state.dim, meta = navMeta(dim);
      return '<a class="dimnav-card' + (cur ? ' current' : '') +
        '" href="/explore/' + m.path + '"' + (cur ? ' aria-current="page"' : '') + '>' +
        '<span class="ic" aria-hidden="true">' + m.icon + '</span><span style="min-width:0">' +
        '<span class="t">' + esc(isZh() ? (meta.zh || meta.en) : (meta.en || meta.zh)) + '</span>' +
        '<span class="n">' + esc(dimCount(dim, meta.n)) + '</span></span></a>';
    }).join("");
  }

  // Older /1 slices precede the terminology correction. Keep their numbers and
  // timestamp unchanged while using the same labels as newly built snapshots.
  function normalizeLabels(dims) {
    if (dims.time) {
      var d = dims.time;
      d.value2_label_en = 'Species first recorded'; d.value2_label_zh = '库内首次记录物种数';
      d.value3_label_en = 'Location labels'; d.value3_label_zh = '地理标签数';
      d.desc_en = 'GenBank records and species first recorded in this snapshot, grouped by year, five years or decade.';
      d.desc_zh = '按年、五年或十年查看 GenBank 记录与库内首次记录物种数。';
      if (d.heatmap) {
        d.heatmap.note_en = 'Earliest dated record per species, by decade. Top 15 family labels; remaining labels are grouped.';
        d.heatmap.note_zh = '每个物种按最早有效年份归入对应年代。展示前 15 个科标签，其余合并。';
      }
    }
    if (dims.taxonomy) {
      dims.taxonomy.desc_en = 'Family and genus labels in the directory, with species and record counts.';
      dims.taxonomy.desc_zh = '目录中的科属标签及对应物种数和记录数。';
    }
    if (dims.quarantine) {
      dims.quarantine.value2_label_en = 'Status count';
      dims.quarantine.value2_label_zh = '状态数';
    }
  }

  function kpiValues(dim, d, totals) {
    var rows = dim === "host" ? currentRows() : d.rows;
    var sum1 = 0, sum2 = 0, sum3 = 0;
    rows.forEach(function (r) {
      sum1 += Number(r.value) || 0;
      sum2 += Number(r.value2) || 0;
      sum3 += Number(r.value3) || 0;
    });
    var inDb = [T("Viruses in database", "库内病毒"), totals.species];
    if (dim === "country") {
      return [
        [T('Location labels', '地理标签'), rows.length],
        [T('Records with location', '有地理标签的记录'), sum2],
        [T("Country–virus regulated links", "国家–病毒管制关联"), sum3],
        inDb
      ];
    }
    if (dim === "time") {
      return [
        [T("Years with records", "有记录年份"), totals.years || rows.length],
        [T('Dated records', '有有效年份的记录'), sum1],
        [T('Species first recorded', '库内首次记录物种数'), sum2],
        [T("Span", "跨度"), (totals.year_min || "—") + "–" + (totals.year_max || "—")]
      ];
    }
    if (dim === "taxonomy") {
      return [
        [T("Family labels", "科标签"), rows.filter(function (r) { return r.rank === "family"; }).length],
        [T("Genus labels", "属标签"), rows.filter(function (r) { return r.rank === "genus"; }).length],
        [T("Records", "记录数"), totals.records],
        inDb
      ];
    }
    if (dim === "control") {
      return [
        [T("Strategies", "策略"), rows.length],
        [T("Viruses with control records", "有防治记录的病毒"), totals.control_viruses],
        [T("Regulated species", "受管制物种"), totals.regulated],
        [T("Relations", "关系数"), sum2]
      ];
    }
    if (dim === "quarantine") {
      return [
        [T('Regulated species', '受管制物种'), rows.length],
        [T("Jurisdiction links", "辖区关联"), sum1],
        [T("Status links", "状态关联"), sum2],
        inDb
      ];
    }
    if (dim === "host") {
      var lvl = {
        species: T("Host species", "宿主种"), genus: T("Host genera", "宿主属"),
        family: T("Host families", "宿主科"), order: T("Host orders", "宿主目")
      }[state.hostLevel] || T("Hosts", "宿主");
      return [
        [lvl + T(' shown', '（展示）'), rows.length],
        [T('Links in displayed subset', '所示子集内的关联'), sum1],
        [T("Host species in database", "库内宿主"), totals.hosts],
        inDb
      ];
    }
    var list = [[T("Entities", "条目"), rows.length], [T("Virus–entity links", "病毒–条目关联"), sum1]];
    if (d.value2_label_en) list.push([vLabel(d, 2) + T(" (total)", "（合计）"), sum2]);
    list.push(inDb);
    return list;
  }

  function renderMap(rows) {
    var pts = rows.filter(function (r) { return r.iso3 && r.value; });
    var trace = {
      type: "choropleth",
      locationmode: "ISO-3",
      locations: pts.map(function (r) { return r.iso3; }),
      z: pts.map(function (r) { return r.value; }),
      text: pts.map(function (r) { return r.label; }),
      colorscale: [[0, "#e6f2e9"], [0.25, "#c3e0cc"], [0.55, "#7bbf92"], [1, "#1f6b4a"]],
      zmin: 0,
      colorbar: { title: T("Viruses", "病毒数"), thickness: 12, len: 0.8 },
      marker: { line: { color: "#ffffff", width: 0.4 } },
      hovertemplate: T("<b>%{text}</b><br>%{z} viruses<extra></extra>", "<b>%{text}</b><br>%{z} 个病毒<extra></extra>")
    };
    plotChart("chart", [trace], chartLayout({
      margin: { l: 0, r: 0, t: 8, b: 0 },
      geo: {
        showframe: false, showcoastlines: true, coastlinecolor: "#cfdcd4",
        showland: true, landcolor: "#f6f8f5", showocean: true, oceancolor: "#ffffff",
        showlakes: true, lakecolor: "#eef5f1",
        projection: { type: "natural earth" }, bgcolor: "rgba(0,0,0,0)"
      }
    }), { displayModeBar: false, responsive: true });
    $id("chartNote").textContent = isZh() ? (rows.length + " 个国家 / 地区中有 " + pts.length + " 个带 ISO-3 编码并已绘制；拖动缩放，悬停查看唯一病毒数。其余见下表。") : (pts.length + " of " + rows.length +
      " countries have ISO-3 codes and are plotted; drag to zoom and hover for unique-virus counts. The rest remain in the table.");
  }

  /* opts.colorByRatio paints the bars by value2 / value (e.g. relations per
     virus on the control page) instead of a flat colour. */
  function renderBar(rows, d, opts) {
    opts = opts || {};
    var narrow = isNarrow();
    var top = rows.slice(0, 22).reverse();
    var positions = top.map(function (_, i) { return i; });
    var labels = top.map(function (r) {
      var lab = r.label;
      if (r.sub && (state.dim === "symptom" || state.dim === "transmission")) {
        lab = lab + " · " + r.sub;
      }
      var lim = narrow ? 20 : 34;
      return lab.length > lim ? lab.slice(0, lim - 2) + "…" : lab;
    });
    var v2 = vLabel(d, 2) || T("Relations", "关系数");
    var trace = {
      type: "bar", orientation: "h",
      x: top.map(function (r) { return r.value; }),
      y: positions,
      marker: opts.colorByRatio ? {
        color: top.map(function (r) { return r.value ? (Number(r.value2) || 0) / r.value : 0; }),
        colorscale: [[0, "#dcefe2"], [0.5, "#57b07e"], [1, "#1f6b4a"]],
        showscale: !narrow,
        colorbar: { title: T("Relations / virus", "关系数 / 病毒"), thickness: 10, len: 0.65 },
        line: { color: "#1f6b4a", width: 0.4 }
      } : { color: "#2f8f63", line: { color: "#1f6b4a", width: 0.4 } },
      customdata: top.map(function (r) { return [displayLabel(r), r.value2]; }),
      text: top.map(function (r) { return fmt(r.value); }),
      textposition: "outside",
      cliponaxis: false,
      hovertemplate: "<b>%{customdata[0]}</b><br>" + esc(vLabel(d, 1)) + ": %{x}" +
        (opts.colorByRatio ? "<br>" + esc(v2) + ": %{customdata[1]}" : "") + "<extra></extra>"
    };
    plotChart("chart", [trace], {
      height: Math.max(280, top.length * 24 + 62),
      margin: { l: narrow ? 114 : 230, r: narrow ? 32 : 40, t: 8, b: 48 },
      xaxis: { title: vLabel(d, 1), gridcolor: "#edf3ee", zeroline: false },
      // A truncated label is not a unique category. Keep each bar on its own row.
      yaxis: { tickmode: 'array', tickvals: positions, ticktext: labels, showgrid: false,
               zeroline: false, tickfont: { size: narrow ? 10 : 11 } },
      paper_bgcolor: "rgba(0,0,0,0)",
      plot_bgcolor: "rgba(0,0,0,0)",
      bargap: 0.25
    }, { displayModeBar: false, responsive: true });
    var scope = T('First ' + top.length + ' of ' + rows.length + ' entries in the current table order. Bar length: ' + vLabel(d, 1) + '.',
      '按表格当前排序展示前 ' + top.length + ' / ' + rows.length + ' 个条目。条形长度：' + vLabel(d, 1) + '。');
    if (opts.colorByRatio) scope += T(' Colour = relations per virus. Hover for both counts.',
      ' 颜色 = 每个病毒的关系数。悬停查看两项数量。');
    $id('chartNote').textContent = scope;
  }

  function renderTimeChart(rows, d) {
    var ordered = rows.slice().sort(function (a, b) {
      return (a.sort_key || 0) - (b.sort_key || 0);
    });
    var x = ordered.map(function (r) { return r.sort_key; });
    var labels = ordered.map(function (r) { return displayLabel(r); });
    var records = ordered.map(function (r) { return r.value; });
    var firstRecords = ordered.map(function (r) { return r.value2; });
    var traces = [
      {
        type: "bar", name: vLabel(d, 1) || T("Records", "记录数"),
        x: x, y: records,
        marker: {
          color: records,
          colorscale: [[0, "#e4f2e8"], [0.45, "#8bc9a3"], [1, "#2f8f63"]],
          line: { color: "rgba(31,107,74,.25)", width: 0.4 }
        },
        hovertemplate: T("<b>%{customdata}</b><br>Records: %{y}<extra></extra>", "<b>%{customdata}</b><br>记录数: %{y}<extra></extra>"),
        customdata: labels, yaxis: "y"
      },
      {
        type: "scatter", mode: "lines+markers", name: vLabel(d, 2),
        x: x, y: firstRecords,
        line: { color: "#a01a1a", width: 2.2, shape: "linear" },
        marker: { size: 4.5, color: "#a01a1a", line: { color: "#ffffff", width: 0.8 } },
        fill: "tozeroy", fillcolor: "rgba(160,26,26,0.06)",
        hovertemplate: '<b>%{customdata}</b><br>' + vLabel(d, 2) + ': %{y}<extra></extra>',
        customdata: labels, yaxis: "y2"
      }
    ];
    plotChart("chart", traces, chartLayout({
      margin: { l: 55, r: 59, t: 55, b: 45 },
      xaxis: {
        title: state.granularity === 'year' ? T('Year', '年份') : T('Period start year', '时间段起始年份'),
        gridcolor: "#edf3ee", zeroline: false, tickformat: 'd',
        rangeslider: { visible: true, thickness: 0.07, bgcolor: "#f4faf6" }
      },
      yaxis: { title: vLabel(d, 1) || T("Records", "记录数"), gridcolor: "#edf3ee", zeroline: false },
      yaxis2: { title: vLabel(d, 2), overlaying: "y",
                side: "right", showgrid: false, zeroline: false },
      legend: { orientation: 'h', y: 1.04, yanchor: 'bottom', x: 0, font: { size: 11 } },
      hovermode: "x unified"
    }), { displayModeBar: false, responsive: true });
    var span = state.granularity === 'decade' ? (r => r.sub) : (r => r.label);
    var bounds = span(ordered[0]) + (ordered.length > 1 ? ' → ' + span(ordered[ordered.length - 1]) : '');
    $id('chartNote').textContent = bounds + T(' · Bars (left): GenBank records. Line (right): species first recorded. The final year in the snapshot may be incomplete.',
      ' · 柱形（左轴）：GenBank 记录数。折线（右轴）：库内首次记录物种数。快照末年可能不完整。');
  }

  function actionFor(dim, r) {
    if (r.href) return '<a href="' + esc(r.href) + '" target="_blank" rel="noopener">' +
      T("Open ↗", "打开 ↗") + "</a>";
    return '<a href="#" data-detail="1">' + T("Details", "详情") + "</a>";
  }

  function nameColumnLabel(dim) {
    return {
      country: T("Country / region", "国家 / 地区"), time: T("Time period", "时间段"),
      host: T("Host plant", "宿主植物"), genome: T("Molecular type", "分子类型"),
      structure: T("Structure", "节段结构"), symptom: T("Symptom", "症状"), taxonomy: T("Name", "名称"),
      vector: T("Vector", "媒介"), transmission: T("Route", "传播途径"), control: T("Strategy", "策略"),
      quarantine: T("Virus", "病毒")
    }[dim] || T("Entity", "条目");
  }

  function coverageBadges(r) {
    if (!r.coverage) return "";
    var c = r.coverage, out = [];
    var q = "?q=" + enc(r.label);
    [["📄", c.papers, T("papers", "文献"), "/literature/"],
     ["🖼", c.photos, T("photos", "照片"), "/photos/"],
     ["⚠", c.outbreaks, T("outbreaks", "疫情"), "/alerts/"],
     ["🧾", c.evidence, T("evidence", "证据"), "/evidence/"]].forEach(function (x) {
      var n = Number(x[1]) || 0;
      if (!n) return;
      out.push('<a class="badge" href="' + x[3] + q + '" target="_blank" rel="noopener" title="' +
        esc(x[2]) + ": " + n + '">' + x[0] + " " + fmt(n) + "</a>");
    });
    return out.length ? '<div class="badges">' + out.join("") + "</div>" : "";
  }

  function tableColumns(dim, d) {
    var cols = [{ k: "rank", label: "#", cls: "rank" },
                { k: "name", label: nameColumnLabel(dim) }];
    cols.push({ k: "value", label: vLabel(d, 1), cls: "num" });
    if (d.value2_label_en) cols.push({ k: "value2", label: vLabel(d, 2), cls: "num" });
    if (d.value3_label_en) cols.push({ k: "value3", label: vLabel(d, 3), cls: "num" });
    cols.push({ k: "tags", label: dim === "quarantine" ? T("Statuses", "状态") : T("Top groups", "主要类群") });
    cols.push({ k: "examples", label: dim === "quarantine" ? T("Top jurisdictions", "主要辖区") : T("Examples", "示例") });
    cols.push({ k: "action", label: "" });
    return cols;
  }

  function renderTable() {
    var d = payload.dimensions[state.dim];
    var rows = state.filtered;
    var total = rows.length;
    var size = state.pageSize || 50;
    var pages = Math.max(1, Math.ceil(total / size));
    if (state.page > pages) state.page = pages;
    if (state.page < 1) state.page = 1;
    var start = (state.page - 1) * size;
    var slice = rows.slice(start, start + size);
    var cols = tableColumns(state.dim, d);
    var head = "<thead><tr>" + cols.map(function (c) {
      return '<th scope="col">' + esc(c.label) + '</th>';
    }).join("") + "</tr></thead>";

    var body = slice.map(function (r, i) {
      var abs = start + i;
      var nameLabel = cols[1].label;
      var name = '<div class="name">' + esc(displayLabel(r)) +
        (r.sub ? '<span class="sub">' + esc(displaySub(r)) + "</span>" : "") +
        (r.flag ? '<span class="chip muted flag">' +
          esc(isZh() && r.flag_zh ? r.flag_zh : r.flag) + "</span>" : "") +
        coverageBadges(r) + "</div>";
      var ex = (r.examples || []).slice(0, 3).map(function (x) {
        return '<a class="chip alt" href="' + exampleHref(r.example_kind, x) +
          '" target="_blank" rel="noopener">' + esc(x) + "</a>";
      }).join("");
      var more = (r.examples || []).length > 3 ?
        ' <span class="chip muted">+' + (r.examples.length - 3) + "</span>" : "";
      var tagList = (isZh() && r.tags_zh) ? r.tags_zh : (r.tags || []);
      var tags = tagList.map(function (t, idx) {
        if (!t || /^unknown$/i.test(t)) return "";
        var key = (r.status_keys || [])[idx] || "";
        return '<button type="button" class="chip chip-btn" data-tag="' + esc(t) + '"' +
          (key ? ' data-status-key="' + esc(key) + '"' : "") + ">" + esc(t) + "</button>";
      }).filter(Boolean).slice(0, 4).join("");
      var cells = {
        rank: '<td class="rank" data-label="#">' + (abs + 1) + "</td>",
        name: '<td data-label="' + esc(nameLabel) + '">' + name + "</td>",
        value: '<td class="num" data-label="' + esc(vLabel(d, 1)) + '">' + fmt(r.value) + "</td>",
        value2: '<td class="num" data-label="' + esc(vLabel(d, 2)) + '">' + fmt(r.value2) + "</td>",
        value3: '<td class="num" data-label="' + esc(vLabel(d, 3)) + '">' +
          (state.dim === "quarantine" ? fmtRaw(r.value3) : fmt(r.value3)) + "</td>",
        tags: '<td data-label="' + esc(cols[cols.length - 3].label) + '"><div class="tags">' + tags + "</div></td>",
        examples: '<td data-label="' + esc(cols[cols.length - 2].label) + '"><div class="examples">' + ex + more + "</div></td>",
        action: '<td class="actions" data-label="">' + actionFor(state.dim, r) + "</td>"
      };
      return '<tr data-idx="' + abs + '">' + cols.map(function (c) { return cells[c.k]; }).join("") + "</tr>";
    }).join("");

    var pager = pages > 1 ? '<div class="pager" role="navigation" aria-label="' + T('Table pages', '表格分页') + '">' +
      '<button type="button" class="btn" data-page="prev"' + (state.page <= 1 ? " disabled" : "") + ">" +
        T("← Prev", "← 上一页") + "</button>" +
      '<span class="pageinfo">' + (start + 1) + "–" + Math.min(start + size, total) +
        (isZh() ? " / 共 " : " of ") + fmt(total) +
        (isZh() ? " · 第 " + state.page + " / " + pages + " 页" : " · page " + state.page + " / " + pages) + "</span>" +
      '<button type="button" class="btn" data-page="next"' + (state.page >= pages ? " disabled" : "") + ">" +
        T("Next →", "下一页 →") + "</button></div>" : "";

    $id("tableWrap").innerHTML = '<table aria-label="' + esc(isZh() ? (d.title_zh || d.title_en) : d.title_en) +
      '">' + head + "<tbody>" + body + "</tbody></table>" + pager;
    if (!total) {
      $id("tableWrap").innerHTML = '<div class="empty">' +
        T("No matching entities. Clear the search.", "没有匹配的条目，请清空搜索。") + "</div>";
      return;
    }
    Array.prototype.forEach.call(document.querySelectorAll("#tableWrap tbody tr"), function (tr) {
      tr.addEventListener("click", function (ev) {
        if (ev.target.closest("button")) return;
        var a = ev.target.closest("a");
        if (a) {
          if (a.getAttribute("data-detail")) {
            ev.preventDefault();
            openDetail(state.filtered[Number(tr.getAttribute("data-idx"))]);
          }
          return;
        }
        openDetail(state.filtered[Number(tr.getAttribute("data-idx"))]);
      });
    });
    Array.prototype.forEach.call(document.querySelectorAll("#tableWrap .chip-btn"), function (btn) {
      btn.addEventListener("click", function (ev) {
        ev.preventDefault();
        ev.stopPropagation();
        if (state.dim === "quarantine" && btn.getAttribute("data-status-key")) {
          state.status = btn.getAttribute("data-status-key");
          var sel = $id("statusFilter");
          if (sel) sel.value = state.status;
        } else {
          state.q = btn.getAttribute("data-tag") || "";
          var q = $id("q");
          if (q) q.value = state.q;
        }
        applyFilters();
      });
    });
    Array.prototype.forEach.call(document.querySelectorAll("#tableWrap [data-page]"), function (btn) {
      btn.addEventListener("click", function () {
        state.page += btn.getAttribute("data-page") === "next" ? 1 : -1;
        renderTable(); writeUrlState();
        var wrap = $id("tableWrap");
        if (wrap && wrap.scrollIntoView) {
          var reduce = false;
          try { reduce = window.matchMedia("(prefers-reduced-motion: reduce)").matches; } catch (e) {}
          wrap.scrollIntoView({ behavior: reduce ? "auto" : "smooth", block: "start" });
        }
      });
    });
  }

  function openDetail(r) {
    if (!r) return;
    var d = payload.dimensions[state.dim];
    var box = $id("detail");
    var ex = (r.examples || []).map(function (x) {
      return '<a class="chip alt" href="' + exampleHref(r.example_kind, x) +
        '" target="_blank" rel="noopener">' + esc(x) + "</a>";
    }).join("");
    var familyBtn = "";
    if (state.dim === "taxonomy" && r.rank === "family") {
      var nGen = (payload.dimensions.taxonomy.rows || []).filter(function (x) {
        return x.rank === "genus" && String(x.sub || "") === r.label;
      }).length;
      if (nGen) familyBtn = '<button class="btn" id="familyDrill" type="button">' +
        T("Show " + nGen + " genera", "查看 " + nGen + " 个属") + "</button>";
    }
    box.innerHTML =
      "<h3>" + esc(displayLabel(r)) + "</h3>" +
      '<div class="meta">' + esc(displaySub(r)) + "</div>" +
      '<div class="tags">' +
        '<span class="chip">' + esc(vLabel(d, 1)) + ": " + fmt(r.value) + "</span>" +
        (d.value2_label_en ? '<span class="chip">' + esc(vLabel(d, 2)) + ": " + fmt(r.value2) + "</span>" : "") +
        (d.value3_label_en ? '<span class="chip">' + esc(vLabel(d, 3)) + ": " +
          (state.dim === "quarantine" ? fmtRaw(r.value3) : fmt(r.value3)) + "</span>" : "") +
      "</div>" +
      coverageBadges(r) +
      (ex ? '<p class="small" style="margin:10px 0 4px"><b>' +
        (state.dim === "quarantine" ? T("Top jurisdictions", "主要辖区") : T("Examples", "示例")) +
        '</b></p><div class="examples">' + ex + "</div>" : "") +
      '<div class="actions2">' +
        familyBtn +
        (r.href ? '<a href="' + esc(r.href) + '" target="_blank" rel="noopener">' + T("Open full view ↗", "打开完整视图 ↗") + "</a>" : "") +
        '<button class="btn" id="detailClose" type="button">' + T("Close", "关闭") + "</button>" +
      "</div>";
    box.hidden = false;
    $id("detailClose").addEventListener("click", function () { box.hidden = true; });
    if ($id("familyDrill")) {
      $id("familyDrill").addEventListener("click", function () {
        state.family = r.label;
        state.rank = "genus";
        state.sort = "value_desc";
        $id('sort').value = state.sort;
        var rf = $id("rankFilter");
        if (rf) rf.value = "genus";
        box.hidden = true;
        applyFilters();
      });
    }
    box.scrollIntoView({ behavior: "smooth", block: "start" });
  }

  function applyFilters(restorePage) {
    var q = state.q.toLowerCase();
    var all = currentRows();
    var rows = all.slice();
    if (state.dim === "taxonomy") {
      if (state.family) {
        rows = rows.filter(function (r) {
          return r.rank === "genus" && String(r.sub || "") === state.family;
        });
      } else if (state.rank !== "all") {
        rows = rows.filter(function (r) { return r.rank === state.rank; });
      }
    }
    if (state.dim === "quarantine" && state.status !== "all") {
      rows = rows.filter(function (r) {
        return (r.status_keys || []).indexOf(state.status) >= 0;
      });
    }
    if (q) {
      rows = rows.filter(function (r) {
        return String(r.search || (r.label + " " + (r.sub || ""))).toLowerCase().indexOf(q) >= 0;
      });
    }
    var sort = state.sort;
    rows.sort(function (a, b) {
      if (state.dim === "taxonomy" && state.rank === "all" && !state.family) {
        var ra = a.rank === "family" ? 0 : 1, rb = b.rank === "family" ? 0 : 1;
        if (ra !== rb) return ra - rb;
      }
      if (sort === "time_asc") return (a.sort_key || 0) - (b.sort_key || 0);
      if (sort === "time_desc") return (b.sort_key || 0) - (a.sort_key || 0);
      if (sort === "name_asc") return String(a.label).localeCompare(String(b.label));
      if (sort === "value_asc") return (a.value - b.value) || String(a.label).localeCompare(String(b.label));
      if (sort === "value2_desc") return ((b.value2 || 0) - (a.value2 || 0)) || (b.value - a.value);
      return (b.value - a.value) || String(a.label).localeCompare(String(b.label));
    });
    state.filtered = rows;
    if (restorePage !== true) state.page = 1;
    renderTable();
    $id('csvBtn').disabled = !rows.length;
    $id("resultMeta").textContent = rows.length + " / " + all.length + T(" entities", " 个条目");
    var d = payload.dimensions[state.dim];
    // Use the active slice even when a deep link initially selects another rank or period.
    $id('dataNote').textContent = T(fmt(all.length) + ' rows before filtering. Snapshot: ',
      '筛选前共 ' + fmt(all.length) + ' 行。数据快照：') + ui.fmtStamp;
    var secondary = $id('sort').querySelector('[value="value2_desc"]');
    if (secondary && d.value2_label_en) {
      secondary.removeAttribute('data-i18n');
      secondary.textContent = T('Sort: ', '排序：') + vLabel(d, 2) + ' ↓';
    } else if (secondary) secondary.remove();
    if (!rows.length && !window.PVDB_GEO_PANEL) {
      if (window.Plotly && $id('chart').data) window.Plotly.purge('chart');
      $id('chart').innerHTML = '<div class="empty">' + T('No chart data for these filters.', '当前筛选条件无数据。') + '</div>';
      $id('chartNote').textContent = '';
    } else if (state.dim === "country") {
      /* /explore/countries/ uses the richer geoview component (flat map + globe). */
      if (!window.PVDB_GEO_PANEL) renderMap(rows);
    }
    else if (state.dim === "time") renderTimeChart(rows, d);
    else if (state.dim === "host") {
      var hl = (isZh() ? {
        species: ["宿主属", "宿主属", "宿主种"],
        genus: ["宿主科", "宿主科", "宿主属"],
        family: ["宿主目", "宿主目", "宿主科"],
        order: ["宿主类群", "宿主类群", "宿主目"]
      } : {
        species: ["Host genera", "host genus", "host species"],
        genus: ["Host families", "host family", "host genera"],
        family: ["Host orders", "host order", "host families"],
        order: ["Host groups", "host group", "host orders"]
      })[state.hostLevel] ||
        (isZh() ? ["宿主类群", "宿主类群", "宿主分类单元"] : ["Host taxa", "host group", "host taxon"]);
      renderSunburst(rows, {
        parentOf: function (r) { return r.sub; }, rootName: hl[0],
        unit: T("Viruses", "病毒数"), groupLabel: hl[1], leafLabel: hl[2],
        groupLimit: 12, leafLimit: 6
      });
    }
    else if (state.dim === "genome") renderTreemapFlat(rows, T("Molecular types", "分子类型"), T("Viruses", "病毒数"));
    else if (state.dim === "structure") renderDonut(rows, T("Viruses", "病毒数"));
    else if (state.dim === "symptom") renderBubble(rows, d);
    else if (state.dim === "taxonomy") renderTaxonomyTreemap(d);
    else if (state.dim === "vector") renderSunburst(rows, {
      parentOf: function (r) {
        var o = String(r.sub || "").split(",")[0].trim();
        return o || T("Unspecified", "未指定");
      },
      rootName: T("Vector orders", "媒介目"), unit: T("Viruses", "病毒数"),
      groupLabel: T("vector order", "媒介目"), leafLabel: T("vector species", "媒介种"),
      groupLimit: 10, leafLimit: 6
    });
    else if (state.dim === "transmission") renderSunburst(rows, {
      parentOf: function (r) { return r.sub; }, rootName: T("Transmission groups", "传播类群"),
      unit: T("Viruses", "病毒数"), groupLabel: T("route group", "途径类群"), leafLabel: T("route", "途径"),
      groupLimit: 12, leafLimit: 6
    });
    else if (state.dim === "control") renderBar(rows, d, { colorByRatio: true });
    else renderBar(rows, d);
    if (restorePage === true) renderMatrix(d);
    if (ctx.updateScope) ctx.updateScope();
    if (ctx.refreshChartSource) ctx.refreshChartSource();
    renderActiveFilters();
    writeUrlState();
  }

  function renderActiveFilters() {
    var el = $id("activeFilter");
    if (!el) return;
    var parts = [];
    if (state.dim === "taxonomy" && state.family) {
      parts.push({
        label: T("Family", "科") + ": " + state.family,
        clear: function () {
          state.family = "";
          state.rank = "all";
          var rf = $id("rankFilter");
          if (rf) rf.value = "all";
        }
      });
    }
    if (state.dim === "quarantine" && state.status !== "all") {
      var opt = (payload.dimensions.quarantine.status_options || []).filter(function (o) {
        return o.key === state.status;
      })[0];
      parts.push({
        label: T("Status", "状态") + ": " +
          (opt ? (isZh() ? opt.label_zh : opt.label) : state.status),
        clear: function () {
          state.status = "all";
          var s = $id("statusFilter");
          if (s) s.value = "all";
        }
      });
    }
    el.innerHTML = parts.map(function (p, i) {
      return '<span class="chip active-chip">' + esc(p.label) +
        '<button type="button" data-i="' + i + '" aria-label="' + T('Clear ', '清除：') + esc(p.label) + '">×</button></span>';
    }).join("");
    Array.prototype.forEach.call(el.querySelectorAll("button"), function (b) {
      b.addEventListener("click", function () {
        parts[Number(b.getAttribute("data-i"))].clear();
        applyFilters();
      });
    });
  }

  function renderMatrix(d) {
    var panel = $id("matrixPanel"), el = $id("matrix");
    if (!panel || !el) return;
    if (!d || !d.matrix) { panel.hidden = true; return; }
    var m = d.matrix, zh = isZh();
    panel.hidden = false;
    $id("matrixTitle").textContent = zh ? (m.title_zh || m.title_en) : m.title_en;
    plotChart("matrix", [{
      type: "heatmap", x: m.x, y: m.y, z: m.z,
      colorscale: [[0, "#f2f8f3"], [0.35, "#b9dcc4"], [1, "#1f6b4a"]],
      hovertemplate: "<b>%{y} × %{x}</b><br>" + T("Viruses", "病毒数") + ": %{z}<extra></extra>",
      colorbar: { title: T("Viruses", "病毒数"), thickness: 10, len: 0.7 }
    }], chartLayout({
      height: Math.max(380, 26 * m.y.length + 150),
      margin: { l: isNarrow() ? 92 : 175, r: 20, t: 10, b: isNarrow() ? 150 : 125 },
      xaxis: { tickangle: -35, tickfont: { size: isNarrow() ? 9 : 10 },
               title: zh ? (m.x_label_zh || "") : (m.x_label_en || "") },
      yaxis: { autorange: "reversed", tickfont: { size: isNarrow() ? 9 : 10 },
               title: zh ? (m.y_label_zh || "") : (m.y_label_en || "") }
    }), { displayModeBar: false, responsive: true });
    $id("matrixNote").textContent = zh ? (m.note_zh || "") : (m.note_en || "");
  }

  function renderFamilyHeatmap(d) {
    var panel = $id("familyHeatmapPanel"), el = $id("familyHeatmap");
    if (!panel || !el) return;
    if (!d || !d.heatmap) { panel.hidden = true; return; }
    var m = d.heatmap, zh = isZh();
    panel.hidden = false;
    plotChart("familyHeatmap", [{
      type: "heatmap", x: m.x, y: m.y, z: m.z,
      colorscale: [[0, "#f2f8f3"], [0.35, "#b9dcc4"], [1, "#1f6b4a"]],
      hovertemplate: "<b>%{y} · %{x}</b><br>" + vLabel(d, 2) + ": %{z}<extra></extra>",
      colorbar: { title: T("Species", "物种"), thickness: 10, len: 0.7 }
    }], chartLayout({
      height: Math.max(460, 28 * m.y.length + 140),
      margin: { l: isNarrow() ? 96 : 150, r: 20, t: 10, b: 60 },
      xaxis: { tickfont: { size: 10 }, title: T("Decade", "十年") },
      yaxis: { autorange: "reversed", tickfont: { size: isNarrow() ? 9 : 10 },
               title: T("Virus family", "病毒科") }
    }), { displayModeBar: false, responsive: true });
    $id("familyHeatmapNote").textContent = zh ? (m.note_zh || "") : (m.note_en || "");
  }

  function renderHostLevels(d) {
    var wrap = $id("hostLevelWrap"), sel = $id("hostLevel");
    if (!wrap || !sel || !d.levels) return;
    var zh = isZh();
    wrap.hidden = false;
    sel.innerHTML = d.levels.map(function (o) {
      return '<option value="' + esc(o.key) + '">' +
        esc(zh ? o.label_zh : o.label_en) + "</option>";
    }).join("");
    if (!d.levels.some(function (o) { return o.key === state.hostLevel; })) {
      state.hostLevel = "species";
    }
    sel.value = state.hostLevel;
    sel.addEventListener("change", function (e) {
      state.hostLevel = e.target.value;
      updateKpis();
      applyFilters();
    });
  }

  function renderStatusFilter(d) {
    var wrap = $id("statusFilterWrap"), sel = $id("statusFilter");
    if (!wrap || !sel || !d.status_options) return;
    var zh = isZh();
    wrap.hidden = false;
    sel.innerHTML = '<option value="all">' + T("All statuses", "全部状态") + "</option>" +
      d.status_options.map(function (o) {
        return '<option value="' + esc(o.key) + '">' +
          esc(zh ? o.label_zh : o.label) + " (" + fmt(o.count) + ")</option>";
      }).join("");
    if (!d.status_options.some(function (o) { return o.key === state.status; })) {
      state.status = "all";
    }
    sel.value = state.status;
    sel.addEventListener("change", function (e) {
      state.status = e.target.value;
      applyFilters();
    });
  }

  function updateKpis() {
    var d = payload.dimensions[state.dim];
    $id("kpis").innerHTML = kpiValues(state.dim, d, payload.totals).map(function (k) {
      return '<div class="kpi"><b>' + fmt(k[1]) + "</b><span>" + esc(k[0]) + "</span></div>";
    }).join("");
  }

  function renderRegulatory(rows) {
    var wrap = $id("regWrap");
    if (!wrap || !rows || !rows.length) return;
    var body = rows.map(function (r) {
      return "<tr><td>" + esc(r.label) + '</td><td class="num">' + fmt(r.value) + "</td><td>" +
        (r.href ? '<a href="' + esc(r.href) + '" target="_blank" rel="noopener">' +
          T("Open ↗", "打开 ↗") + "</a>" : "—") +
        "</td></tr>";
    }).join("");
    wrap.innerHTML = "<div class='table-wrap'><table><caption class='muted small' style='caption-side:top;text-align:left;padding:8px 10px'>" +
      T("Regulatory status counts and the 30 jurisdictions with the most regulated viruses.",
        "各监管状态的数量，以及受管制病毒最多的 30 个辖区。") + "</caption>" +
      "<thead><tr><th>" + T("Regulatory status / jurisdiction", "监管状态 / 辖区") + "</th><th>" +
      T("Viruses", "病毒数") + "</th><th></th></tr></thead>" +
      "<tbody>" + body + "</tbody></table></div>";
  }

  function renderDimension(dim) {
    state.dim = dim;
    var d = payload.dimensions[dim], m = META[dim];
    var zh = isZh();
    var pageTitle = zh ? (d.title_zh || d.title_en) : d.title_en;
    document.title = pageTitle + T(" · Virus Explorer · PVDP", " · 病毒浏览器 · PVDP");
    $id("crumb").innerHTML = '<a href="/explore/">' + T("Virus Explorer", "病毒浏览器") + "</a> / " + esc(pageTitle);
    $id("title").textContent = pageTitle;
    var tz = $id("titleZh");
    if (tz) { tz.textContent = ""; tz.style.display = "none"; }
    $id("desc").textContent = zh ? (d.desc_zh || d.desc_en) : d.desc_en;
    var dz = $id("descZh");
    if (dz) { dz.textContent = ""; dz.style.display = "none"; }
    var qInput = $id("q");
    if (qInput && state.q) qInput.value = state.q;
    $id("kpis").innerHTML = kpiValues(dim, d, payload.totals).map(function (k) {
      return '<div class="kpi"><b>' + fmt(k[1]) + "</b><span>" + esc(k[0]) + "</span></div>";
    }).join("");
    renderDimNav();

    if (dim === "taxonomy") {
      $id("rankFilterWrap").hidden = false;
      var rankSel = $id("rankFilter");
      if (state.family) {
        state.rank = "genus";
        rankSel.value = "genus";
      } else {
        rankSel.value = state.rank;
      }
      rankSel.addEventListener("change", function (e) {
        state.rank = e.target.value;
        state.family = "";
        applyFilters();
      });
    }
    if (dim === "control" || dim === "quarantine") {
      $id("regPanel").hidden = false;
      renderRegulatory(d.regulatory || []);
    }
    if (dim === "quarantine") {
      renderStatusFilter(d);
    }
    if (dim === "host") {
      renderHostLevels(d);
    }
    if (dim === "time") {
      var pWrap = $id("periodFilterWrap");
      if (pWrap) pWrap.hidden = false;
      var pSel = $id("periodFilter");
      if (pSel) {
        pSel.value = state.granularity;
        pSel.addEventListener("change", function (e) {
          state.granularity = e.target.value;
          state.sort = "time_asc";
          $id("sort").value = "time_asc";
          applyFilters();
        });
      }
      var sortSel = $id("sort");
      [["time_asc", T("Sort: time (old → new)", "排序：时间（早 → 晚）")],
       ["time_desc", T("Sort: time (new → old)", "排序：时间（晚 → 早）")]]
        .reverse().forEach(function (pair) {
          var opt = document.createElement("option");
          opt.value = pair[0]; opt.textContent = pair[1];
          sortSel.insertBefore(opt, sortSel.firstChild);
        });
      sortSel.value = state.sort;
    } else {
      var sortSel2 = $id("sort");
      if (sortSel2) sortSel2.value = state.sort;
    }

    var sort = $id("sort");
    sort.addEventListener("change", function (e) {
      state.sort = e.target.value;
      applyFilters();
    });
    var q = $id("q");
    var timer = null;
    q.addEventListener("input", function () {
      clearTimeout(timer);
      timer = setTimeout(function () {
        state.q = q.value.trim();
        applyFilters();
      }, 150);
    });
    ctx.flush = function () {
      clearTimeout(timer);
      if (q.value.trim() !== state.q) { state.q = q.value.trim(); applyFilters(); }
    };
    $id('csvBtn').addEventListener('click', function () { ctx.flush(); ui.exportTable('csv'); });
    applyFilters(true);
    if (dim === 'time') renderFamilyHeatmap(d);
    figures.installDimensions();
  }

  function boot() {
    var dim = pageKey();
    if (dim && !window.PVDB_GEO_PANEL) ensurePlotly().catch(function () {});
    fetch(dim ? DIM_URL + dim + ".json" : HUB_URL, { cache: "no-cache" })
      .then(function (r) {
        if (!r.ok) throw new Error("HTTP " + r.status);
        return r.json();
      })
      .catch(function () {
        /* Rolling deploy: the hub summary or a dimension slice may not be
           deployed yet — fall back to the full index so the page still renders. */
        return fetch(DATA_URL, { cache: "no-cache" }).then(function (r) {
          if (!r.ok) throw new Error("HTTP " + r.status);
          return r.json();
        });
      })
      .then(function (data) {
        payload = data;
        normalizeLabels(data.dimensions);
        state.dim = dim;
        if (dim) {
          readUrlState();
          $id('title').textContent = pick(payload.dimensions[dim], 'title');
        }
        ctx = { T, esc, fmt, isZh, $id, payload, state, META, ORDER, countLine, getTable: tableData };
        ui = window.PVExploreResearch(ctx);
        figures = window.PVExploreFigures(ctx, ui);
        if (dim) renderDimension(dim);
        else window.PVExploreHub(ctx, ui, figures);
      })
      .catch(function (err) {
        console.error('Explore:', err);
        if ($id('overview')) $id('overview').hidden = true;
        if ($id('stats')) { $id('stats').setAttribute('aria-busy', 'false'); $id('stats').textContent = ''; }
        if (dim) $id('title').textContent = T('Virus Explorer', '病毒浏览器');
        var host = $id("cards") || $id("tableWrap") || document.body;
        host.innerHTML = '<div class="notice" role="alert">' +
          T("The topic index is unavailable. Please reload the page or try again later.",
            "暂时无法加载主题索引，请刷新页面或稍后重试。") + "</div>";
      });
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", boot);
  } else {
    boot();
  }
})();
