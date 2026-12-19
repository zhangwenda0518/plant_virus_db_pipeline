/* rna-figure.js — shared RNA secondary-structure figures (arc / mountain / dot-bracket).
 *
 * One implementation for /features/ and /viruspage/, so the two pages cannot
 * drift apart again.
 *
 * Geometry contract (this is what used to break):
 *   The arc height is derived from the pair span with a monotone sqrt mapping and
 *   is capped by maxArcH, and the SVG viewBox height is computed as
 *   padTop + maxArcH + axisH.  Every arc therefore stays inside the viewBox —
 *   previously a full-span pair got radius = span/2 in pixels (~550 px for a
 *   200 nt window) inside a 240 px tall viewBox and was clipped off the top.
 */
(function (global) {
  "use strict";

  /* 2026-12-07: SVG æ ç­¾è·éç«ç¹è¯­è¨ */
  function T(en, zh) {
    var l = "zh";
    try { if (global.PVDB_i18n && typeof global.PVDB_i18n.lang === "function") l = global.PVDB_i18n.lang(); } catch (e) {}
    return (l === "zh" && zh) ? zh : en;
  }

  var PALETTE = {
    rf: "#1F6B4A",      // RNAfold only
    bp: "#C05A2E",      // BPfold only
    both: "#1C7293",    // both tools agree
    cons: "#14532D"     // consensus
  };
  var LABEL = {
    rf: ["RNAfold only", "仅 RNAfold"],
    bp: ["BPfold only", "仅 BPfold"],
    both: ["Both tools agree", "双工具一致"],
    cons: ["Consensus pairs", "共识对"]
  };
  function label(k) { var p = LABEL[k]; return p ? T(p[0], p[1]) : k; }

  function pairs(dbn) {
    var st = [], out = [];
    for (var i = 0; i < dbn.length; i++) {
      var c = dbn.charAt(i);
      if (c === "(") st.push(i);
      else if (c === ")" && st.length) out.push([st.pop(), i]);
    }
    out.sort(function (a, b) { return (a[1] - a[0]) - (b[1] - b[0]) || a[0] - b[0]; });
    return out;
  }

  function niceStep(len, target) {
    var raw = Math.max(1, len / (target || 10));
    var mag = Math.pow(10, Math.floor(Math.log10(raw)));
    var cands = [1, 2, 5, 10].map(function (k) { return k * mag; });
    for (var i = 0; i < cands.length; i++) if (cands[i] >= raw) return cands[i];
    return mag * 10;
  }

  function esc(s) {
    return String(s == null ? "" : s)
      .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
  }

  /* opts: {len, pairs:[{i,j,c}], width, title, ariaLabel, showAxis=true} */
  function arcSvg(opts) {
    var L = Math.max(1, opts.len || 1);
    var W = opts.width || 1160;
    var padL = 56, padR = 22, padTop = 34, axisH = 62;
    var plotW = W - padL - padR;
    var maxArcH = Math.max(90, Math.min(300, Math.round(plotW * 0.34)));
    var baseY = padTop + maxArcH;
    var H = baseY + axisH;

    var x = function (i) { return padL + i * (plotW / Math.max(L - 1, 1)); };
    var yOf = function (span) {
      return 8 + (maxArcH - 8) * Math.sqrt(Math.max(0, span) / Math.max(L - 1, 1));
    };

    var s = ['<svg viewBox="0 0 ' + W + ' ' + H + '" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="' +
      esc(opts.ariaLabel || "RNA secondary structure arc plot") + '">'];

    // tick gridlines
    var step = niceStep(L, 10);
    for (var t = 0; t < L; t += step) {
      var tx = x(t);
      s.push('<line x1="' + tx.toFixed(1) + '" y1="' + padTop + '" x2="' + tx.toFixed(1) + '" y2="' + baseY +
        '" stroke="#EDF1EB" stroke-width="1"/>');
      s.push('<text x="' + tx.toFixed(1) + '" y="' + (baseY + 16) + '" font-size="10.5" fill="#74837A" text-anchor="middle">' +
        (t + 1) + '</text>');
    }

    // baseline
    s.push('<line x1="' + padL + '" y1="' + baseY + '" x2="' + (W - padR) + '" y2="' + baseY +
      '" stroke="#3D4F45" stroke-width="1.5"/>');
    s.push('<text x="' + (padL - 8) + '" y="' + (baseY + 4) + '" font-size="11.5" fill="#3D4F45" text-anchor="end">5′</text>');
    s.push('<text x="' + (W - padR + 6) + '" y="' + (baseY + 4) + '" font-size="11.5" fill="#3D4F45">3′</text>');
    s.push('<text x="' + (W / 2) + '" y="' + (H - 12) + '" font-size="11" fill="#74837A" text-anchor="middle">' + T("Position (nt)", "位置（nt）") + '</text>');

    // arcs — longest first so short (inner) arcs stay on top
    var list = (opts.pairs || []).slice().sort(function (a, b) {
      return (b.j - b.i) - (a.j - a.i);
    });
    var drawn = 0;
    for (var k = 0; k < list.length; k++) {
      var p = list[k];
      var i0 = Math.min(p.i, p.j), i1 = Math.max(p.i, p.j);
      var x1 = x(i0), x2 = x(i1);
      var span = i1 - i0;
      if (span < 1) continue;
      var h = yOf(span);
      var color = PALETTE[p.c] || PALETTE.rf;
      var op = p.op != null ? p.op : 0.78;
      var sw = p.c === "both" ? 1.5 : 1.15;
      var d;
      if (x2 - x1 < 1.2) {
        d = 'M ' + x1.toFixed(1) + ' ' + baseY + ' L ' + (x1 + 0.8).toFixed(1) + ' ' + (baseY - h).toFixed(1);
      } else {
        var rx = (x2 - x1) / 2;
        d = 'M ' + x1.toFixed(1) + ' ' + baseY + ' A ' + rx.toFixed(1) + ' ' + h.toFixed(1) +
            ' 0 0 1 ' + x2.toFixed(1) + ' ' + baseY;
      }
      s.push('<path d="' + d + '" stroke="' + color + '" stroke-width="' + sw +
        '" fill="none" opacity="' + op + '" stroke-linecap="round">' +
        '<title>' + esc((i0 + 1) + "–" + (i1 + 1) + T(" · span ", " · 跨距 ") + (span + 1) + " nt" +
          (p.prob != null ? " · p=" + Number(p.prob).toFixed(2) : "") +
          (p.c ? " · " + label(p.c) : "")) + '</title></path>');
      drawn++;
    }

    if (!drawn) {
      s.push('<text x="' + (W / 2) + '" y="' + (baseY - 20) + '" font-size="13" fill="#74837A" text-anchor="middle">' + T("No base pairs to draw", "该序列没有可绘制的碱基配对") + '</text>');
    }

    s.push('<text x="' + padL + '" y="' + (padTop - 12) + '" font-size="10.5" fill="#8A9A93">' + T("Arc height ∝ √(span) · longest pair ", "弧高 ∝ √(跨距) · 最长配对 ") +
      (drawn ? (list[0].j - list[0].i) + ' nt' : '—') + T(" · total ", " · 共 ") + drawn + T(" pairs", " 对") + '</text>');

    s.push("</svg>");
    return s.join("");
  }

  /* Pairing-depth profile. */
  function mountainSvg(opts) {
    var L = Math.max(1, opts.len || 1);
    var W = opts.width || 1160;
    var padL = 56, padR = 22, padTop = 22, padB = 46;
    var H = 170, plotW = W - padL - padR;
    var baseY = H - padB;
    var plotH = baseY - padTop;

    var arr = new Array(L).fill(0);
    (opts.pairs || []).forEach(function (p) {
      var a = Math.min(p.i, p.j), b = Math.max(p.i, p.j);
      for (var i = a; i < b && i < L; i++) arr[i]++;
    });
    var maxD = Math.max(1, Math.max.apply(null, arr));
    var x = function (i) { return padL + i * (plotW / Math.max(L - 1, 1)); };
    var y = function (v) { return baseY - (v / maxD) * plotH; };

    var pts = arr.map(function (v, i) { return x(i).toFixed(1) + "," + y(v).toFixed(1); }).join(" ");
    var s = ['<svg viewBox="0 0 ' + W + ' ' + H + '" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="' +
      esc(opts.ariaLabel || "RNA pairing depth profile") + '">'];
    for (var g = 0; g <= 4; g++) {
      var gy = baseY - (g / 4) * plotH;
      s.push('<line x1="' + padL + '" y1="' + gy.toFixed(1) + '" x2="' + (W - padR) + '" y2="' + gy.toFixed(1) + '" stroke="#EDF1EB"/>');
      s.push('<text x="' + (padL - 8) + '" y="' + (gy + 3.5).toFixed(1) + '" font-size="10" fill="#74837A" text-anchor="end">' +
        Math.round((g / 4) * maxD) + '</text>');
    }
    s.push('<polyline points="' + pts + '" fill="none" stroke="#1F6B4A" stroke-width="1.4"/>');
    s.push('<line x1="' + padL + '" y1="' + baseY + '" x2="' + (W - padR) + '" y2="' + baseY + '" stroke="#9FB2A6"/>');

    var step = niceStep(L, 10);
    for (var t = 0; t < L; t += step) {
      s.push('<text x="' + x(t).toFixed(1) + '" y="' + (baseY + 16) + '" font-size="10.5" fill="#74837A" text-anchor="middle">' + (t + 1) + '</text>');
    }
    s.push('<text x="' + (W / 2) + '" y="' + (H - 8) + '" font-size="11" fill="#74837A" text-anchor="middle">' + T("Position (nt) · max nesting depth ", "位置（nt） · 最大嵌套深度 ") + maxD + '</text>');
    s.push("</svg>");
    return s.join("");
  }

  /* Inject an SVG string into `host` and wire pan/zoom + toolbar. */
  function mount(host, svgString, opts) {
    if (!host) return null;
    host.innerHTML = svgString;
    var svg = host.querySelector("svg");
    if (svg && global.SVGZoom) global.SVGZoom.attach(host, svg, opts);
    return svg;
  }

  function legend(classes) {
    return '<div class="rna-legend">' + (classes || ["rf"]).map(function (c) {
      return '<span class="rna-lg"><span class="rna-sw" style="background:' + (PALETTE[c] || "#95A5A6") + '"></span>' +
        label(c) + "</span>";
    }).join("") + "</div>";
  }

  global.RNAFigure = {
    pairs: pairs,
    arcSvg: arcSvg,
    mountainSvg: mountainSvg,
    mount: mount,
    legend: legend,
    PALETTE: PALETTE,
    LABEL: label,
    esc: esc
  };
})(window);
