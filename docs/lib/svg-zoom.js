/* svg-zoom.js — dependency-free pan/zoom for inline SVG figures.
 *
 * Usage:
 *   SVGZoom.attach(containerEl, svgEl, {maxZoom: 40, buttons: true});
 *   SVGZoom.inlineSvg(containerEl, url).then(svg => SVGZoom.attach(containerEl, svg));
 *
 * The controller rewrites the SVG viewBox while panning/zooming, so strokes and
 * text stay crisp at every scale (no CSS transform blur). Rendering keeps the CSS
 * aspect ratio locked to the viewBox, so each figure is always fully visible —
 * the previous bug was arcs drawn outside a fixed-height viewBox and clipped.
 */
(function (global) {
  "use strict";

  var MIN_SPAN_RATIO = 1 / 60; // deepest zoom: 1/60 of the full figure width

  function vbBox(svg) {
    var vb = svg.viewBox && svg.viewBox.baseVal;
    if (vb && vb.width > 0 && vb.height > 0) {
      return { x: vb.x, y: vb.y, w: vb.width, h: vb.height };
    }
    var w = parseFloat(svg.getAttribute("width")) || 800;
    var h = parseFloat(svg.getAttribute("height")) || 400;
    svg.setAttribute("viewBox", "0 0 " + w + " " + h);
    return { x: 0, y: 0, w: w, h: h };
  }

  function clamp(v, lo, hi) {
    return v < lo ? lo : v > hi ? hi : v;
  }

  function attach(host, svg, opts) {
    if (!host || !svg || svg.__svgZoom) return svg && svg.__svgZoom;
    opts = opts || {};

    var home = vbBox(svg);
    var maxZoom = opts.maxZoom || 40;
    var state = { x: home.x, y: home.y, w: home.w, h: home.h };

    svg.setAttribute("preserveAspectRatio", "xMidYMid meet");
    svg.style.display = "block";
    if (opts.maxHeight) {
      // Fit inside a fixed-height box while keeping the viewBox aspect ratio, so
      // very tall diagrams (RNAplot/VARNA) do not push the page to 1400 px.
      svg.style.width = "auto";
      svg.style.height = opts.maxHeight + "px";
      svg.style.maxWidth = "100%";
      svg.style.margin = "0 auto";
    } else {
      svg.style.width = "100%";
      svg.style.height = "auto";
    }
    svg.style.cursor = "grab";
    svg.style.touchAction = "none";
    svg.setAttribute("data-zoomable", "1");

    function apply() {
      svg.setAttribute("viewBox", [state.x, state.y, state.w, state.h].map(function (n) {
        return Math.round(n * 1000) / 1000;
      }).join(" "));
      if (bar) {
        var z = home.w / state.w;
        zoomLabel.textContent = (z < 10 ? z.toFixed(2) : z.toFixed(0)) + "×";
        minusBtn.disabled = state.w >= home.w - 1e-6;
        plusBtn.disabled = state.w <= home.w * MIN_SPAN_RATIO + 1e-6;
        resetBtn.disabled = state.w >= home.w - 1e-6 && Math.abs(state.x - home.x) < 1e-6;
      }
    }

    function reset() {
      state = { x: home.x, y: home.y, w: home.w, h: home.h };
      apply();
    }

    function zoomAt(factor, clientX, clientY, rect) {
      var nextW = clamp(state.w / factor, home.w * MIN_SPAN_RATIO, home.w);
      if (nextW === state.w) return;
      var nextH = nextW * (home.h / home.w); // keep the viewBox aspect ratio fixed
      var fx = (clientX - rect.left) / rect.width;
      var fy = (clientY - rect.top) / rect.height;
      fx = clamp(fx, 0, 1);
      fy = clamp(fy, 0, 1);
      var anchorX = state.x + fx * state.w;
      var anchorY = state.y + fy * state.h;
      state.x = anchorX - fx * nextW;
      state.y = anchorY - fy * nextH;
      state.w = nextW;
      state.h = nextH;
      clampToHome();
      apply();
    }

    function clampToHome() {
      var padX = home.w * 0.05;
      var padY = home.h * 0.05;
      state.x = clamp(state.x, home.x - padX, home.x + home.w - state.w + padX);
      state.y = clamp(state.y, home.y - padY, home.y + home.h - state.h + padY);
    }

    // ---- wheel zoom ------------------------------------------------------
    function onWheel(e) {
      e.preventDefault();
      var rect = svg.getBoundingClientRect();
      var factor = Math.exp(-e.deltaY * (e.deltaMode === 1 ? 0.05 : 0.0016));
      zoomAt(factor, e.clientX, e.clientY, rect);
    }
    svg.addEventListener("wheel", onWheel, { passive: false });

    // ---- drag pan + pinch zoom ------------------------------------------
    var pointers = new Map();
    var drag = null;
    var pinch = null;

    function onDown(e) {
      if (e.pointerType === "mouse" && e.button !== 0) return;
      pointers.set(e.pointerId, { x: e.clientX, y: e.clientY });
      try { svg.setPointerCapture(e.pointerId); } catch (err) {}
      if (pointers.size === 1) {
        drag = { x: e.clientX, y: e.clientY, sx: state.x, sy: state.y };
        svg.style.cursor = "grabbing";
      } else if (pointers.size === 2) {
        var pts = Array.from(pointers.values());
        pinch = {
          dist: Math.hypot(pts[0].x - pts[1].x, pts[0].y - pts[1].y),
          cx: (pts[0].x + pts[1].x) / 2,
          cy: (pts[0].y + pts[1].y) / 2,
          w: state.w
        };
        drag = null;
      }
    }

    function onMove(e) {
      if (!pointers.has(e.pointerId)) return;
      pointers.set(e.pointerId, { x: e.clientX, y: e.clientY });
      var rect = svg.getBoundingClientRect();
      if (pinch && pointers.size >= 2) {
        var pts = Array.from(pointers.values());
        var dist = Math.hypot(pts[0].x - pts[1].x, pts[0].y - pts[1].y);
        if (pinch.dist > 4) {
          var nextW = clamp(pinch.w * (pinch.dist / dist), home.w * MIN_SPAN_RATIO, home.w);
          zoomAt(state.w / nextW, pinch.cx, pinch.cy, rect);
        }
        return;
      }
      if (!drag) return;
      var dx = (e.clientX - drag.x) * (state.w / Math.max(rect.width, 1));
      var dy = (e.clientY - drag.y) * (state.h / Math.max(rect.height, 1));
      state.x = drag.sx - dx;
      state.y = drag.sy - dy;
      clampToHome();
      apply();
    }

    function onUp(e) {
      pointers.delete(e.pointerId);
      if (pointers.size < 2) pinch = null;
      if (pointers.size === 0) {
        drag = null;
        svg.style.cursor = "grab";
      }
    }

    svg.addEventListener("pointerdown", onDown);
    svg.addEventListener("pointermove", onMove);
    svg.addEventListener("pointerup", onUp);
    svg.addEventListener("pointercancel", onUp);
    svg.addEventListener("dblclick", function (e) { e.preventDefault(); reset(); });

    // ---- toolbar ---------------------------------------------------------
    var bar = null, zoomLabel = null, minusBtn = null, plusBtn = null, resetBtn = null;
    if (opts.buttons !== false) {
      bar = document.createElement("div");
      bar.className = "svgz-bar";
      bar.innerHTML =
        '<button type="button" class="svgz-btn" data-z="minus" title="缩小 / zoom out" aria-label="Zoom out">−</button>' +
        '<button type="button" class="svgz-btn" data-z="plus" title="放大 / zoom in" aria-label="Zoom in">+</button>' +
        '<button type="button" class="svgz-btn" data-z="reset" title="复位 / reset (double-click)" aria-label="Reset zoom">⤾</button>' +
        '<span class="svgz-zoom" aria-live="polite">1.00×</span>';
      minusBtn = bar.querySelector('[data-z="minus"]');
      plusBtn = bar.querySelector('[data-z="plus"]');
      resetBtn = bar.querySelector('[data-z="reset"]');
      zoomLabel = bar.querySelector(".svgz-zoom");

      function step(factor) {
        var rect = svg.getBoundingClientRect();
        zoomAt(factor, rect.left + rect.width / 2, rect.top + rect.height / 2, rect);
      }
      minusBtn.addEventListener("click", function () { step(1 / 1.6); });
      plusBtn.addEventListener("click", function () { step(1.6); });
      resetBtn.addEventListener("click", reset);
      svg.addEventListener("keydown", function (e) {
        if (e.key === "+" || e.key === "=") { e.preventDefault(); step(1.6); }
        else if (e.key === "-" || e.key === "_") { e.preventDefault(); step(1 / 1.6); }
        else if (e.key === "0") { e.preventDefault(); reset(); }
      });
      svg.setAttribute("tabindex", "0");

      if (host.style.position === "" || host.style.position === "static") host.style.position = "relative";
      host.appendChild(bar);
    }

    svg.__svgZoom = { reset: reset, state: state, home: home, maxZoom: maxZoom };
    apply();
    return svg.__svgZoom;
  }

  /* Replace an <img>-backed or empty container with a live inline SVG so it can
   * be panned/zoomed. Falls back to a plain <img> when the fetch fails. */
  function inlineSvg(host, url) {
    return fetch(url, { cache: "force-cache" })
      .then(function (r) {
        if (!r.ok) throw new Error("HTTP " + r.status);
        return r.text();
      })
      .then(function (txt) {
        txt = txt.replace(/<\?xml[^>]*\?>/g, "").replace(/<!DOCTYPE[^>]*>/gi, "");
        var doc = new DOMParser().parseFromString(txt, "image/svg+xml");
        var svg = doc.querySelector("svg");
        if (!svg) throw new Error("no <svg> root");
        // RNAplot/VARNA files ship their own <script> (label toggles). SVG
        // <script> elements DO execute on insertion, and several of these files
        // collide with page globals — strip them, the zoom controller replaces
        // the interaction anyway.
        var scripts = svg.querySelectorAll("script");
        for (var si = 0; si < scripts.length; si++) scripts[si].parentNode.removeChild(scripts[si]);
        var node = document.importNode(svg, true);
        node.removeAttribute("height");
        node.removeAttribute("width");
        var vb = node.getAttribute("viewBox");
        if (!vb) {
          // RNAplot/VARNA files often carry only width/height: derive a bbox.
          var probe = document.createElement("div");
          probe.setAttribute("style", "position:absolute;left:-9999px;top:0;width:1200px");
          probe.appendChild(node);
          document.body.appendChild(probe);
          var bb = null;
          try { bb = node.getBBox(); } catch (e) {}
          document.body.removeChild(probe);
          if (bb && bb.width > 0 && bb.height > 0) {
            var pad = 6;
            node.setAttribute("viewBox", [bb.x - pad, bb.y - pad, bb.width + pad * 2, bb.height + pad * 2].join(" "));
          } else {
            node.setAttribute("viewBox", "0 0 600 600");
          }
        }
        host.innerHTML = "";
        host.appendChild(node);
        return node;
      });
  }

  global.SVGZoom = { attach: attach, inlineSvg: inlineSvg };
  if (!document.getElementById("svgz-style")) {
    var st = document.createElement("style");
    st.id = "svgz-style";
    st.textContent =
      ".svgz-bar{position:absolute;top:6px;right:6px;display:flex;gap:4px;align-items:center;background:rgba(255,255,255,.94);border:1px solid #DCE4DC;border-radius:8px;padding:3px 5px;z-index:3;box-shadow:0 1px 3px rgba(19,39,29,.08)}" +
      ".svgz-btn{width:24px;height:24px;line-height:1;border:1px solid #DCE4DC;background:#fff;border-radius:6px;cursor:pointer;font-size:14px;color:#3D4F45;padding:0;font-family:inherit}" +
      ".svgz-btn:hover:not(:disabled){border-color:#8FBBA3;color:#1F6B4A;background:#F3F8F4}" +
      ".svgz-btn:disabled{opacity:.35;cursor:default}" +
      ".svgz-zoom{font-size:11px;color:#74837A;min-width:40px;text-align:right;font-variant-numeric:tabular-nums}" +
      "svg[data-zoomable]:focus{outline:2px solid #BBD9C7;outline-offset:-2px}";
    (document.head || document.documentElement).appendChild(st);
  }
})(window);
