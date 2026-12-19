/* protein-tracks.js — residue-level protein feature tracks (UniProt reference + ViralMap prediction).
 *
 * Extracted from /features/ when the protein track block moved to
 * /reference/protein/tracks (2026-12-01), so the renderer lives in one place.
 *
 * Usage:
 *   ProteinTracks.render(hostEl, entity);      // entity from sequence_features.json
 *   ProteinTracks.renderStats(hostEl, stats);  // vmap_library_stats.json
 *
 * Requires /lib/svg-zoom.js for pan/zoom (degrades to a plain SVG without it).
 */
(function (global) {
  "use strict";

  var COLORS = {
    signal_peptide: "#E67E22", transmembrane: "#8E44AD", topo_domain: "#D7E3F4",
    cytoplasmic: "#5D6D7E", extracellular: "#48C9B0", chain: "#2980B9",
    n_glycosylation: "#27AE60", furin_cleavage: "#C0392B", chain_cleavage: "#E74C3C",
    disulfide: "#C0392B", region: "#95A5A6", comp_bias: "#BDC3C7",
    disorder: "#7F8C8D", coiled_coil: "#F39C12"
  };
  var TYPE_ZH = {
    signal_peptide: "信号肽", transmembrane: "跨膜", topo_domain: "拓扑域", cytoplasmic: "胞质",
    extracellular: "胞外", chain: "链", n_glycosylation: "N-糖基化", furin_cleavage: "弗林切割",
    chain_cleavage: "链切割", disulfide: "二硫键", region: "区域", comp_bias: "偏性区域",
    disorder: "无序区", coiled_coil: "卷曲螺旋"
  };
  var TYPE_EN = {
    signal_peptide: "Signal peptide", transmembrane: "Transmembrane", topo_domain: "Topological domain",
    cytoplasmic: "Cytoplasmic", extracellular: "Extracellular", chain: "Chain",
    n_glycosylation: "N-glycosylation", furin_cleavage: "Furin cleavage",
    chain_cleavage: "Chain cleavage", disulfide: "Disulfide bond", region: "Region",
    comp_bias: "Compositional bias", disorder: "Disordered region", coiled_coil: "Coiled coil"
  };
  var STATS_EN = {
    sp: "Signal peptide", tm: "Transmembrane", cy: "Cytoplasmic", ex: "Extracellular",
    ng: "N-glycosylation", fr: "Furin cleavage", ch: "Chain cleavage", db: "Disulfide bond",
    cc: "Coiled coil", dr: "Disordered region"
  };
  function isZh() {
    var l = "en";
    try { l = localStorage.getItem("pvdb_lang") || "en"; } catch (e) {}
    try { if (global.PVDB_i18n && PVDB_i18n.lang) l = PVDB_i18n.lang(); } catch (e) {}
    return l === "zh";
  }
  function label(type) { return (isZh() ? TYPE_ZH[type] : TYPE_EN[type]) || type; }
  var TRACK_H = 26, GAP = 40;

  function esc(s) {
    return String(s == null ? "" : s)
      .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
  }

  /* host: container element. entity: one object from sequence_features.json. */
  function render(host, entity, opts) {
    if (!host || !entity) return;
    opts = opts || {};
    var ref = (entity.segments || []).filter(function (s) { return s.source_tool === "uniprot"; })[0];
    var vm = (entity.segments || []).filter(function (s) { return s.source_tool === "vmap"; })[0];
    var refT = (ref && ref.tracks) || [];
    var vmT = (vm && vm.tracks) || [];
    var L = Math.max(entity.length || 1, 1);

    var W = 1160, padL = 64, padR = 18, plotW = W - padL - padR;
    var scale = function (x) { return padL + (x - 1) * (plotW / Math.max(L - 1, 1)); };

    // lane packing: greedy interval packing keeps overlapping intervals readable
    var all = refT.concat(vmT);
    var lanes = [], placed = [];
    all.filter(function (t) { return t.end > t.start; })
      .sort(function (a, b) { return a.start - b.start; })
      .forEach(function (t) {
        var lane = 0;
        while (lanes[lane] && lanes[lane].some(function (x) { return x[1] >= t.start; })) lane++;
        if (!lanes[lane]) lanes[lane] = [];
        lanes[lane].push([t.start, t.end]);
        placed.push([t, lane]);
      });
    all.filter(function (t) { return t.end === t.start; })
      .forEach(function (t, k) { placed.push([t, k % 2]); });

    var laneCount = Math.max(3, placed.reduce(function (m, x) { return Math.max(m, x[1] + 1); }, 3));
    var axisH = 30, refH = laneCount * TRACK_H, vmH = Math.max(laneCount, 3) * TRACK_H;
    var H = axisH + 26 + refH + GAP + vmH + 34;
    var step = Math.max(10, Math.ceil(L / 9 / 10) * 10);

    var s = ['<svg viewBox="0 0 ' + W + " " + H + '" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="' +
      esc(entity.name + " residue feature tracks") + '">'];

    for (var x = 1; x <= L; x += step) {
      s.push('<line x1="' + scale(x).toFixed(1) + '" y1="' + axisH + '" x2="' + scale(x).toFixed(1) +
        '" y2="' + (H - 20) + '" stroke="#EDF1EB"/>');
      s.push('<text x="' + scale(x).toFixed(1) + '" y="18" font-size="10.5" fill="#74837A" text-anchor="middle">' + x + "</text>");
    }
    s.push('<text x="54" y="18" font-size="11" fill="#74837A" text-anchor="end">aa</text>');

    var refTop = axisH + 22, vmTop = axisH + 22 + refH + GAP;
    s.push('<text x="4" y="' + (refTop - 6) + '" font-size="11.5" fill="#1F6B4A" font-weight="700">' + (isZh() ? '参考层 · UniProt' : 'Reference layer · UniProt') + '</text>');
    s.push('<text x="4" y="' + (vmTop - 6) + '" font-size="11.5" fill="#1C7293" font-weight="700">' + (isZh() ? '预测层 · ViralMap' : 'Prediction layer · ViralMap') + '</text>');

    placed.forEach(function (pair) {
      var t = pair[0], lane = pair[1];
      var isVM = vmT.indexOf(t) >= 0;
      var y = (isVM ? vmTop : refTop) + lane * TRACK_H;
      var x1 = scale(t.start), x2 = scale(t.end + 1);
      var bw = Math.max(x2 - x1, 3), h = TRACK_H - 10;
      var fill = COLORS[t.type] || "#95A5A6";
      s.push("<g><title>" + esc(label(t.type) + " " +
        (t.start === t.end ? t.start : t.start + "–" + t.end) +
        (t.label && t.label !== t.type ? "\n" + t.label : "") +
        "\n" + (isVM ? (isZh() ? "预测层 · ViralMap" : "Prediction layer · ViralMap") : (isZh() ? "参考层 · UniProt (curated)" : "Reference layer · UniProt (curated)"))) + "</title>");
      s.push('<rect x="' + x1.toFixed(1) + '" y="' + y + '" width="' + bw.toFixed(1) + '" height="' + h +
        '" rx="3" fill="' + fill + '" opacity="' + (isVM ? 0.9 : 0.62) + '"/>');
      if (t.end - t.start > 16 && t.end - t.start < 90) {
        var lab = label(t.type);
        s.push('<text x="' + (x1 + bw / 2).toFixed(1) + '" y="' + (y + 11) +
          '" font-size="10" text-anchor="middle" fill="#fff">' +
          esc(lab.length > 6 ? lab.slice(0, 6) : lab) + "</text>");
      }
      s.push("</g>");
    });
    s.push("</svg>");

    host.innerHTML = s.join("");
    var svg = host.querySelector("svg");
    if (svg && global.SVGZoom) global.SVGZoom.attach(host, svg, {});
    return svg;
  }

  /* ViralMap library-level class distribution (features_by_class / proteins_by_class). */
  function renderStats(host, stats) {
    if (!host || !stats || !stats.features_by_class) return;
    var order = ["dr", "tm", "ex", "ch", "cc", "cy", "sp", "db", "ng", "fr"];
    var max = Math.max.apply(null, order.map(function (k) { return stats.features_by_class[k] || 0; }).concat([1]));
    host.innerHTML = order.map(function (k) {
      var v = stats.features_by_class[k] || 0;
      // proteins_by_class only covers a subset of classes (ch/cy/ex/cc are absent in
      // vmap_library_stats.json); showing "0 蛋白" there would read as "no protein has
      // this feature", so print the site count alone when the protein count is unknown.
      var np = (stats.proteins_by_class || {})[k];
      var right = (np == null)
        ? v.toLocaleString("en-US") + (isZh() ? " 处" : " sites")
        : v.toLocaleString("en-US") + (isZh() ? " 处 / " : " sites / ") + np.toLocaleString("en-US") + (isZh() ? " 蛋白" : " proteins");
      return '<div class="pt-bar"><span class="pt-l">' + esc(isZh() ? ((stats.labels || {})[k] || k) : (STATS_EN[k] || k)) + "</span>" +
        '<span class="pt-track"><span class="pt-fill" style="width:' + Math.max(2, Math.round(v / max * 100)) +
        "%;background:" + (COLORS[k] || "#95A5A6") + '"></span></span>' +
        '<span class="pt-v">' + right + "</span></div>";
    }).join("");
  }

  global.ProteinTracks = { render: render, renderStats: renderStats, COLORS: COLORS, TYPE_ZH: TYPE_ZH, TYPE_EN: TYPE_EN, esc: esc };
})(window);
