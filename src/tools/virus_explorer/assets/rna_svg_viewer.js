/* Interactive inline-SVG viewer for Ref virus RNA 2D structures.
 * Pan (drag), zoom (wheel / buttons / pinch), rotate 90°, fit, fullscreen.
 * Works on Dash-rendered nodes: <div class="rna-live-viewer" data-svg="/data/....svg">.
 */
(function () {
  "use strict";
  var MIN_SCALE = 0.08;
  var MAX_SCALE = 30;

  function contentBBox(svg) {
    var nodes = svg.querySelectorAll("path,line,polyline,polygon,circle,ellipse,text");
    var box = null;
    for (var i = 0; i < nodes.length; i++) {
      var n = nodes[i];
      var cs = window.getComputedStyle(n);
      if (!cs) continue;
      if (cs.display === "none" || cs.visibility === "hidden" ||
          parseFloat(cs.opacity) === 0) continue;
      var fillNone = !cs.fill || cs.fill === "none" || cs.fill === "transparent";
      var strokeNone = !cs.stroke || cs.stroke === "none" || cs.stroke === "transparent";
      if (fillNone && strokeNone) continue;
      var b = null;
      try { b = n.getBBox(); } catch (e) { continue; }
      if (!b || (!(b.width > 0) && !(b.height > 0))) continue;
      var m = null;
      try { m = n.getCTM(); } catch (e3) {}
      var xs, ys;
      if (m) {
        var corners = [
          [b.x, b.y], [b.x + b.width, b.y],
          [b.x, b.y + b.height], [b.x + b.width, b.y + b.height]
        ];
        xs = []; ys = [];
        for (var ci = 0; ci < 4; ci++) {
          xs.push(m.a * corners[ci][0] + m.c * corners[ci][1] + m.e);
          ys.push(m.b * corners[ci][0] + m.d * corners[ci][1] + m.f);
        }
      } else {
        xs = [b.x, b.x + b.width];
        ys = [b.y, b.y + b.height];
      }
      var bx0 = Math.min.apply(null, xs), bx1 = Math.max.apply(null, xs);
      var by0 = Math.min.apply(null, ys), by1 = Math.max.apply(null, ys);
      if (!box) {
        box = { x: bx0, y: by0, width: bx1 - bx0, height: by1 - by0 };
      } else {
        var x0 = Math.min(box.x, bx0), y0 = Math.min(box.y, by0);
        var x1 = Math.max(box.x + box.width, bx1);
        var y1 = Math.max(box.y + box.height, by1);
        box.x = x0; box.y = y0; box.width = x1 - x0; box.height = y1 - y0;
      }
    }
    return box;
  }

  function parseSvg(txt) {
    txt = txt.replace(/<\?xml[^>]*\?>/g, "").replace(/<!DOCTYPE[^>]*>/gi, "");
    var doc = new DOMParser().parseFromString(txt, "image/svg+xml");
    var svg = doc.querySelector("svg");
    if (!svg) throw new Error("no <svg> root");
    var scripts = svg.querySelectorAll("script");
    for (var i = 0; i < scripts.length; i++) scripts[i].parentNode.removeChild(scripts[i]);
    var vb = svg.getAttribute("viewBox");
    if (!vb) {
      // RNAplot/VARNA often ship width="100%" height="100%" and no viewBox.
      // Measure the real content in an off-screen probe before choosing a box.
      var probe = document.createElement("div");
      probe.setAttribute("style", "position:absolute;left:-9999px;top:0;width:1200px;height:1200px;overflow:hidden");
      probe.appendChild(svg);
      document.body.appendChild(probe);
      var bb = null;
      try { bb = contentBBox(svg); } catch (e) {}
      if (!bb) { try { bb = svg.getBBox(); } catch (e2) {} }
      document.body.removeChild(probe);
      if (bb && bb.width > 0 && bb.height > 0) {
        var pad = Math.max(bb.width, bb.height) * 0.035;
        vb = [bb.x - pad, bb.y - pad, bb.width + pad * 2, bb.height + pad * 2].join(" ");
      } else {
        vb = "0 0 600 600";
      }
      svg.setAttribute("viewBox", vb);
    }
    var p = vb.trim().split(/[\s,]+/).map(Number);
    var vx = p[0], vy = p[1], vw = p[2], vh = p[3];
    if (!(vw > 0 && vh > 0)) { vx = 0; vy = 0; vw = 600; vh = 600; }
    svg.removeAttribute("width");
    svg.removeAttribute("height");
    svg.setAttribute("preserveAspectRatio", "xMidYMid meet");
    svg.style.width = "100%";
    svg.style.height = "100%";
    svg.style.display = "block";
    return { svg: svg, vw: vw, vh: vh };
  }

  function init(el) {
    if (el.dataset.rnaViewerInit) return;
    el.dataset.rnaViewerInit = "1";
    var src = el.getAttribute("data-svg");
    if (!src) return;
    el.innerHTML = '<div class="rna-live-loading">Loading interactive SVG…</div>';

    fetch(src, { cache: "force-cache" })
      .then(function (r) {
        if (!r.ok) throw new Error("HTTP " + r.status);
        return r.text();
      })
      .then(function (txt) {
        var parsed = parseSvg(txt);
        var stage = document.createElement("div");
        stage.className = "rna-live-stage";
        var canvas = document.createElement("div");
        canvas.className = "rna-live-canvas";
        canvas.style.width = parsed.vw + "px";
        canvas.style.height = parsed.vh + "px";
        canvas.style.marginLeft = (-parsed.vw / 2) + "px";
        canvas.style.marginTop = (-parsed.vh / 2) + "px";
        canvas.appendChild(parsed.svg);

        var bar = document.createElement("div");
        bar.className = "rna-live-bar";
        bar.innerHTML =
          '<button type="button" data-act="out" title="Zoom out">−</button>' +
          '<button type="button" data-act="in" title="Zoom in">+</button>' +
          '<button type="button" data-act="rotl" title="Rotate left 90°">⟲</button>' +
          '<button type="button" data-act="rotr" title="Rotate right 90°">⟳</button>' +
          '<button type="button" data-act="fit" title="Fit / reset">Fit</button>' +
          '<button type="button" data-act="full" title="Fullscreen">⛶</button>' +
          '<span class="rna-live-zoom">1.00×</span>';
        var zoomLabel = bar.querySelector(".rna-live-zoom");
        var hint = document.createElement("div");
        hint.className = "rna-live-hint";

        var _ratio = parsed.vh / parsed.vw;
        var _autoRotate = _ratio > 2.6;
        hint.textContent = (_autoRotate ? "Tall structure auto-rotated · " : "") +
          "drag to pan · wheel / pinch to zoom · ⟲/⟳ rotate · double-click fit";
        if (!_autoRotate) {
          if (_ratio > 2) stage.style.height = "520px";
          else if (_ratio > 1.6) stage.style.height = "460px";
        }
        stage.appendChild(canvas);
        stage.appendChild(bar);
        stage.appendChild(hint);
        el.innerHTML = "";
        el.appendChild(stage);

        var fitScale = 1;
        var scale = 1;
        var panX = 0;
        var panY = 0;
        var deg = _autoRotate ? 90 : 0;
        var interacted = false;

        function apply() {
          canvas.style.transform =
            "translate(" + panX + "px, " + panY + "px) " +
            "scale(" + scale + ") rotate(" + deg + "deg)";
          var rel = fitScale > 0 ? scale / fitScale : 1;
          zoomLabel.textContent = (rel < 10 ? rel.toFixed(2) : rel.toFixed(0)) + "×";
        }

        function fit(keepRotation) {
          var rect = stage.getBoundingClientRect();
          if (!rect.width || !rect.height) return;
          var pad = 34;
          var rotated = keepRotation && Math.abs(deg % 180) === 90;
          var fw = rotated ? parsed.vh : parsed.vw;
          var fh = rotated ? parsed.vw : parsed.vh;
          fitScale = Math.min((rect.width - pad) / fw, (rect.height - pad) / fh);
          if (!(fitScale > 0) || !isFinite(fitScale)) fitScale = 1;
          scale = fitScale;
          panX = 0;
          panY = 0;
          if (!keepRotation) deg = 0;
          interacted = false;
          apply();
        }

        function zoom(factor) {
          var next = Math.max(fitScale * MIN_SCALE,
                              Math.min(fitScale * MAX_SCALE, scale * factor));
          if (!(next > 0)) return;
          scale = next;
          interacted = true;
          apply();
        }

        function toggleFull() {
          if (document.fullscreenElement) {
            document.exitFullscreen();
          } else if (stage.requestFullscreen) {
            stage.requestFullscreen();
          }
        }

        // Drag to pan
        var drag = null;
        stage.addEventListener("pointerdown", function (e) {
          if (e.target.closest(".rna-live-bar")) return;
          if (e.pointerType === "mouse" && e.button !== 0) return;
          drag = { x: e.clientX, y: e.clientY, px: panX, py: panY };
          try { stage.setPointerCapture(e.pointerId); } catch (err) {}
          stage.classList.add("rna-live-dragging");
        });
        stage.addEventListener("pointermove", function (e) {
          if (!drag) return;
          panX = drag.px + (e.clientX - drag.x);
          panY = drag.py + (e.clientY - drag.y);
          interacted = true;
          apply();
        });
        function endDrag(e) {
          drag = null;
          stage.classList.remove("rna-live-dragging");
          try { stage.releasePointerCapture(e.pointerId); } catch (err) {}
        }
        stage.addEventListener("pointerup", endDrag);
        stage.addEventListener("pointercancel", endDrag);

        // Wheel zoom
        stage.addEventListener("wheel", function (e) {
          e.preventDefault();
          zoom(Math.exp(-e.deltaY * (e.deltaMode === 1 ? 0.05 : 0.0016)));
        }, { passive: false });

        // Pinch zoom (two pointers)
        var pointers = new Map();
        var pinch = null;
        stage.addEventListener("pointerdown", function (e) {
          pointers.set(e.pointerId, { x: e.clientX, y: e.clientY });
          if (pointers.size === 2) {
            var pts = Array.from(pointers.values());
            pinch = { dist: Math.hypot(pts[0].x - pts[1].x, pts[0].y - pts[1].y), scale: scale };
            drag = null;
          }
        });
        stage.addEventListener("pointermove", function (e) {
          if (!pointers.has(e.pointerId)) return;
          pointers.set(e.pointerId, { x: e.clientX, y: e.clientY });
          if (!pinch || pointers.size < 2) return;
          var pts = Array.from(pointers.values());
          var dist = Math.hypot(pts[0].x - pts[1].x, pts[0].y - pts[1].y);
          if (pinch.dist > 4) {
            zoom((pinch.scale * (dist / pinch.dist)) / scale);
          }
        });
        function endPointer(e) {
          pointers.delete(e.pointerId);
          if (pointers.size < 2) pinch = null;
        }
        stage.addEventListener("pointerup", endPointer);
        stage.addEventListener("pointercancel", endPointer);

        stage.addEventListener("dblclick", function () { fit(false); });
        bar.addEventListener("click", function (e) {
          var b = e.target.closest("button");
          if (!b) return;
          var act = b.getAttribute("data-act");
          if (act === "in") zoom(1.25);
          else if (act === "out") zoom(0.8);
          else if (act === "rotl") { deg -= 90; interacted = true; fit(true); }
          else if (act === "rotr") { deg += 90; interacted = true; fit(true); }
          else if (act === "fit") fit(false);
          else if (act === "full") toggleFull();
        });
        document.addEventListener("fullscreenchange", function () {
          setTimeout(function () { if (document.fullscreenElement === stage || !document.fullscreenElement) fit(true); }, 80);
        });

        // Fitting after the surrounding <details> opens (it starts hidden).
        var det = el.closest("details");
        if (det) det.addEventListener("toggle", function () { if (det.open) setTimeout(function () { fit(deg !== 0); }, 60); });
        if (window.ResizeObserver) {
          var lastW = 0;
          new ResizeObserver(function () {
            var w = stage.clientWidth;
            if (!w) return;
            if (!interacted && w !== lastW) { lastW = w; fit(deg !== 0); }
          }).observe(stage);
        }
        fit(deg !== 0);
      })
      .catch(function (err) {
        el.innerHTML = '<div class="rna-live-error">Interactive SVG unavailable: ' +
          String(err && err.message ? err.message : err) + "</div>";
      });
  }

  function scan() {
    var nodes = document.querySelectorAll(".rna-live-viewer[data-svg]");
    for (var i = 0; i < nodes.length; i++) init(nodes[i]);
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", scan);
  } else {
    scan();
  }
  new MutationObserver(scan).observe(document.documentElement, { childList: true, subtree: true });
})();
