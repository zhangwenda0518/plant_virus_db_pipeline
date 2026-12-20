/* Global geographic distribution component for /explore/countries/ (2026-12-19)
   Flat ECharts world choropleth + interactive orthographic globe (Canvas 2D). */
(function () {
  'use strict';
  function isZh() { try { return (localStorage.getItem('pvdb_lang') || 'en') === 'zh'; } catch (e) { return false; } }
  function T(en, zh) { return isZh() ? zh : en; }
  function esc(s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) {
      return ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c];
    });
  }
  var LEVELS = [['ord', 'Order', '目'], ['fam', 'Family', '科'], ['gen', 'Genus', '属'], ['species', 'Species', '种']];
  var state = { view: 'globe', level: 'fam', taxon: null, continent: 'Global', search: '' };
  var geo = null, geojson = null;
  var countryByName = {}, contByKey = {};
  var flatChart = null, mapRegistered = false, echartsPromise = null;
  var shapes = []; // country polygon rings in unit-sphere vectors
  var DEFAULT_YAW = -1.57, DEFAULT_PITCH = 0.15;
  var globe = { yaw: DEFAULT_YAW, pitch: DEFAULT_PITCH, zoom: 1, dragging: false, lastX: 0, lastY: 0, moved: 0,
                hits: [], dots: [], vals: new Map(), hoverCi: -1, kbCi: -1, lastCont: null,
                raf: null, anim: null, W: 0, H: 0, DPR: 1 };

  function $(id) { return document.getElementById(id); }
  function levelLabel(lev) {
    for (var i = 0; i < LEVELS.length; i++) if (LEVELS[i][0] === lev) return T(LEVELS[i][1], LEVELS[i][2]);
    return lev;
  }
  function contLabel(key) {
    if (key === 'Global') return T('Global', '全球');
    var c = contByKey[key];
    if (!c) return key;
    return isZh() ? (c.zh || c.en) : c.en;
  }
  function scopeLabel() {
    if (state.taxon === null) return T('All', '全部');
    if (state.taxon === '') return T('Unclassified', '未分类');
    return state.taxon;
  }
  function metricText() {
    return state.taxon === null
      ? T('color = taxa richness at this rank per country', '着色 = 每国该层级类群数')
      : T('color = species richness per country', '着色 = 每国物种数');
  }

  function ensureEcharts() {
    if (window.echarts) return Promise.resolve();
    if (echartsPromise) return echartsPromise;
    echartsPromise = new Promise(function (resolve, reject) {
      var s = document.createElement('script');
      s.src = '/lib/echarts.min.js';
      s.onload = function () { resolve(); };
      s.onerror = function () { echartsPromise = null; reject(new Error('echarts load failed')); };
      document.head.appendChild(s);
    });
    return echartsPromise;
  }

  function countryValues() {
    var vals = new Map();
    if (state.taxon !== null) {
      var rows = (geo.taxa[state.level] || {})[state.taxon] || [];
      rows.forEach(function (r) { vals.set(r[0], { value: r[1], species: r[1], records: r[2] }); });
    } else {
      geo.countries.forEach(function (c, i) {
        vals.set(i, { value: (c.taxa_counts && c.taxa_counts[state.level]) || 0, species: c.species, records: c.records });
      });
    }
    return vals;
  }

  function tooltipHtml(c, v) {
    var nm = c ? c.name : '';
    var html = '<b>' + esc(nm) + '</b><br>' + esc(levelLabel(state.level)) + ' · ' + esc(scopeLabel()) + '<br>' +
      esc(T('Species', '物种')) + ': <b>' + Number(v.species || 0).toLocaleString() + '</b> · ' +
      esc(T('Records', '记录')) + ': <b>' + Number(v.records || 0).toLocaleString() + '</b>';
    if (state.taxon === null) {
      html += '<br>' + esc(T('Taxa at this rank', '该层级类群数')) + ': <b>' + Number(v.value || 0).toLocaleString() + '</b>';
    }
    return html;
  }

  /* ---------------- controls / list / cards ---------------- */
  function renderViewTabs() {
    var el = $('gvViewTabs'); if (!el) return;
    el.innerHTML = '';
    function addLabel(view, label) {
      var b = document.createElement('button');
      b.type = 'button';
      b.className = 'gv-sw-label' + (state.view === view ? ' on' : '');
      b.textContent = label;
      b.setAttribute('aria-pressed', state.view === view ? 'true' : 'false');
      b.onclick = function () { setView(view); };
      el.appendChild(b);
    }
    function setView(view) {
      if (state.view === view) return;
      state.view = view;
      renderViewTabs();
      renderActiveView();
    }
    addLabel('globe', T('Globe', '地球'));
    var sw = document.createElement('button');
    sw.type = 'button';
    sw.className = 'gv-switch' + (state.view === 'flat' ? ' map' : '');
    sw.setAttribute('role', 'switch');
    sw.setAttribute('aria-checked', state.view === 'flat' ? 'true' : 'false');
    sw.setAttribute('aria-label', T('Switch between Globe and Map', '切换地球 / 平铺地图'));
    sw.title = T('Switch between Globe and Map', '切换地球 / 平铺地图');
    sw.innerHTML = '<span class="gv-knob"></span>';
    sw.onclick = function () { setView(state.view === 'globe' ? 'flat' : 'globe'); };
    el.appendChild(sw);
    addLabel('flat', T('Map', '地图'));
  }
  function renderLevelTabs() {
    var el = $('gvLevels'); if (!el) return;
    el.innerHTML = '';
    LEVELS.forEach(function (lv) {
      var b = document.createElement('button');
      b.textContent = T(lv[1], lv[2]);
      b.type = 'button';
      b.setAttribute('aria-pressed', String(state.level === lv[0]));
      if (state.level === lv[0]) b.className = 'on';
      b.onclick = function () {
        state.level = lv[0]; state.taxon = null; state.search = '';
        if ($('gvSearch')) $('gvSearch').value = '';
        renderAll();
        el.querySelector('button.on').focus({preventScroll: true});
      };
      el.appendChild(b);
    });
  }
  function renderContTabs() {
    var el = $('gvContTabs'); if (!el) return;
    el.innerHTML = '';
    var keys = ['Global'].concat((geo.continents || []).map(function (c) { return c.key; }));
    keys.forEach(function (key) {
      var b = document.createElement('button');
      b.textContent = contLabel(key);
      b.type = 'button';
      b.setAttribute('aria-pressed', String(state.continent === key));
      if (state.continent === key) b.className = 'on';
      b.onclick = function () {
        state.continent = key;
        renderContTabs(); renderCards(); renderHead(); renderActiveView();
        el.querySelector('button.on').focus({preventScroll: true});
      };
      el.appendChild(b);
    });
  }
  function renderList() {
    var el = $('gvList'); if (!el) return;
    el.innerHTML = '';
    var meta = (geo.taxa_meta && geo.taxa_meta[state.level]) || [];
    var cnt = $('gvListCount');
    if (cnt) cnt.textContent = meta.length.toLocaleString();
    var q = (state.search || '').trim().toLowerCase();
    function addItem(label, count, active, fn) {
      var d = document.createElement('button');
      d.type = 'button';
      d.tabIndex = active ? 0 : -1;
      d.setAttribute('aria-pressed', String(active));
      d.className = 'gv-item' + (active ? ' on' : '');
      d.innerHTML = '<span>' + esc(label) + '</span><span class="n">' + (count == null ? '' : Number(count).toLocaleString()) + '</span>';
      d.onclick = function () {
        var scroll = el.scrollTop;
        fn();
        el.scrollTop = scroll;
        var current = el.querySelector('.gv-item.on');
        if (current) current.focus({preventScroll:true});
      };
      el.appendChild(d);
    }
    addItem(T('All', '全部'), meta.length, state.taxon === null, function () { state.taxon = null; renderAll(); });
    var rows = meta.filter(function (r) {
      var lab = r[0] === '' ? T('Unclassified', '未分类') : r[0];
      return !q || lab.toLowerCase().indexOf(q) >= 0;
    });
    rows.slice(0, 160).forEach(function (r) {
      var lab = r[0] === '' ? T('Unclassified', '未分类') : r[0];
      addItem(lab, r[1], state.taxon === r[0], function () { state.taxon = r[0]; renderAll(); });
    });
    if (rows.length > 160) {
      var more = document.createElement('div');
      more.className = 'gv-empty';
      more.textContent = T('… ' + (rows.length - 160) + ' more (use search)', '… 其余 ' + (rows.length - 160) + ' 个（可搜索）');
      el.appendChild(more);
    }
    if (!el.querySelector('.gv-item.on')) el.querySelector('.gv-item').tabIndex = 0;
  }
  function renderCards() {
    var box = $('gvCards'); if (!box) return;
    box.innerHTML = '';
    var stats = new Map();
    if (state.taxon === null) {
      ((geo.cont_all || {})[state.level] || []).forEach(function (r) {
        stats.set(r[0], { taxa: r[1], species: r[2], records: r[3], countries: r[4] });
      });
    } else {
      (((geo.cont_taxa || {})[state.level] || {})[state.taxon] || []).forEach(function (r) {
        stats.set(r[0], { taxa: null, species: r[1], records: r[2], countries: r[3] });
      });
    }
    (geo.continents || []).forEach(function (c, idx) {
      var st = stats.get(idx) || { species: 0, records: 0, countries: 0, taxa: 0 };
      var d = document.createElement('div');
      d.className = 'gv-card' + (state.continent === c.key ? ' on' : '');
      d.innerHTML = '<div class="gc-name">' + esc(contLabel(c.key)) + '</div>' +
        '<div class="gc-stat">' + esc(T('Species', '物种')) + ' <b>' + Number(st.species).toLocaleString() + '</b> · ' +
        esc(T('Records', '记录')) + ' <b>' + Number(st.records).toLocaleString() + '</b><br>' +
        esc(T('Countries', '国家/地区')) + ' <b>' + st.countries + '</b>' +
        (state.taxon === null ? ' · ' + esc(T('Taxa at rank', '该层级类群')) + ' <b>' + st.taxa + '</b>' : '') + '</div>';
      d.onclick = function () {
        state.continent = (state.continent === c.key) ? 'Global' : c.key;
        renderContTabs(); renderCards(); renderHead(); renderActiveView();
      };
      box.appendChild(d);
    });
  }
  function renderHead() {
    var el = $('gvHead'); if (!el) return;
    var main, sub;
    if (state.taxon === null) {
      main = T('Global Geographic Distribution', '全球地理分布');
      sub = levelLabel(state.level) + ' · ' + contLabel(state.continent);
    } else {
      main = scopeLabel();
      sub = levelLabel(state.level) + ' · ' + contLabel(state.continent);
    }
    var italic = state.taxon !== null && state.level === 'species' ? ' italic' : '';
    el.innerHTML = '<div class="gv-title-main' + italic + '" title="' + esc(main) + '">' + esc(main) + '</div>' +
      '<div class="gv-title-sub">' + esc(sub) + '</div>';
  }
  function renderLegend() {
    var el = $('gvLegend'); if (!el) return;
    var vals = countryValues();
    var maxVal = 0;
    vals.forEach(function (v) { if (v.value > maxVal) maxVal = v.value; });
    var unit = state.taxon === null ? T('taxa', '类群') : T('species', '物种');
    el.innerHTML = '<div class="gv-lg-title">' + esc(T('Legend', '图例')) + '</div>' +
      '<div class="gv-lg-scale"><span>' + esc(T('Low', '低')) + '</span><span>' + esc(T('High', '高')) + '</span></div>' +
      '<div class="gv-lg-grad"></div>' +
      '<div class="gv-lg-range">0 – ' + Number(maxVal).toLocaleString() + ' ' + esc(unit) + '</div>' +
      '<div class="gv-lg-row"><span class="gv-lg-swatch no"></span><span>' + esc(T('No records', '无记录')) + '</span></div>' +
      '<div class="gv-lg-note">' + esc(metricText()) + '</div>';
  }

  /* ---------------- flat ECharts map ---------------- */
  function renderFlat() {
    if (state.view !== 'flat' || !geo) return;
    var box = $('gvFlat'); if (!box) return;
    ensureEcharts().then(function () {
      if (state.view !== 'flat') return;
      if (!mapRegistered && window.echarts) {
        window.echarts.registerMap('gvWorld', geojson);
        mapRegistered = true;
      }
      if (!flatChart) flatChart = window.echarts.init(box, null, { renderer: 'canvas' });
      var vals = countryValues();
      var data = [];
      geo.countries.forEach(function (c, i) {
        if (!c.map) return;
        var v = vals.get(i) || { value: 0, species: 0, records: 0 };
        data.push({ name: c.map, value: v.value, species: v.species, records: v.records, _ci: i });
      });
      var maxVal = 1;
      data.forEach(function (d) { if (d.value > maxVal) maxVal = d.value; });
      var cont = state.continent !== 'Global' ? contByKey[state.continent] : null;
      var opt = {
        backgroundColor: '#eef5fa',
        visualMap: {
          min: 0, max: maxVal, left: 10, bottom: 10, calculable: true, itemWidth: 10, itemHeight: 90,
          textStyle: { color: '#5c6b62', fontSize: 10 },
          text: [T('High', '高'), T('Low', '低')],
          inRange: { color: ['#e8f3ec', '#7bbf92', '#1f6b4a'] },
          outOfRange: { color: ['#f2f5f3'] }
        },
        tooltip: {
          trigger: 'item', backgroundColor: 'rgba(255,255,255,.97)', borderColor: '#d9e2da',
          textStyle: { color: '#1d2b24', fontSize: 12 },
          formatter: function (p) {
            if (!p.data) return esc(p.name || '');
            var c = geo.countries[p.data._ci];
            return tooltipHtml(c, p.data);
          }
        },
        series: [{
          type: 'map', map: 'gvWorld', roam: true, nameProperty: 'name',
          zoom: cont ? cont.zoom : 1.28,
          center: cont ? cont.center : [10, 16],
          scaleLimit: { min: 0.8, max: 16 },
          data: data,
          itemStyle: { areaColor: '#f2f5f3', borderColor: '#ffffff', borderWidth: 0.75 },
          emphasis: { itemStyle: { areaColor: '#1f6b4a', borderColor: '#153d2c', borderWidth: 0.8 }, label: { show: false } },
          select: { disabled: true }
        }]
      };
      flatChart.setOption(opt, true);
      flatChart.resize();
    }).catch(function (err) {
      var el = $('gvHead');
      if (el) el.textContent = T('Failed to load map library: ', '地图库加载失败：') + err;
    });
  }

  /* ---------------- globe (orthographic canvas) ---------------- */
  function ringToVecs(ring) {
    var out = [];
    for (var i = 0; i < ring.length; i++) {
      var lat = ring[i][1], lon = ring[i][0];
      var la = lat * Math.PI / 180, lo = lon * Math.PI / 180, cl = Math.cos(la);
      out.push([cl * Math.sin(lo), Math.sin(la), cl * Math.cos(lo)]);
    }
    return out;
  }
  function collectShapes() {
    shapes = [];
    if (!geojson) return;
    geojson.features.forEach(function (f) {
      var g = f.geometry; if (!g) return;
      var name = (f.properties && f.properties.name) || '';
      var c = countryByName[name];
      var polys = g.type === 'Polygon' ? [g.coordinates] : (g.type === 'MultiPolygon' ? g.coordinates : []);
      var rings = [];
      polys.forEach(function (poly) {
        (poly || []).forEach(function (ring) {
          if (ring && ring.length > 2) rings.push(ringToVecs(ring));
        });
      });
      if (rings.length) shapes.push({ name: name, ci: c ? c._i : null, rings: rings });
    });
  }
  function mixColor(t) {
    // #e8f3ec -> #7bbf92 -> #1f6b4a
    t = Math.max(0, Math.min(1, t));
    var a, b, q;
    if (t < 0.5) { a = [232, 243, 236]; b = [123, 191, 146]; q = t / 0.5; }
    else { a = [123, 191, 146]; b = [31, 107, 74]; q = (t - 0.5) / 0.5; }
    return 'rgb(' + Math.round(a[0] + (b[0] - a[0]) * q) + ',' +
      Math.round(a[1] + (b[1] - a[1]) * q) + ',' +
      Math.round(a[2] + (b[2] - a[2]) * q) + ')';
  }
  function resizeGlobe() {
    var canvas = $('gvGlobe'); if (!canvas) return;
    var wrap = canvas.parentElement;
    var r = wrap.getBoundingClientRect();
    globe.DPR = Math.min(window.devicePixelRatio || 1, 2);
    globe.W = Math.max(1, Math.round(r.width));
    globe.H = Math.max(1, Math.round(r.height));
    canvas.width = Math.round(globe.W * globe.DPR);
    canvas.height = Math.round(globe.H * globe.DPR);
    canvas.getContext('2d').setTransform(globe.DPR, 0, 0, globe.DPR, 0, 0);
  }
  function clipRingZ(rv) {
    var out = [], n = rv.length;
    if (n < 3) return out;
    var prev = rv[n - 1], prevIn = prev[2] >= 0;
    for (var i = 0; i < n; i++) {
      var cur = rv[i], curIn = cur[2] >= 0;
      if (curIn) {
        if (!prevIn) {
          var t = prev[2] / (prev[2] - cur[2]);
          out.push([prev[0] + (cur[0] - prev[0]) * t, prev[1] + (cur[1] - prev[1]) * t, 0]);
        }
        out.push(cur);
      } else if (prevIn) {
        var t2 = prev[2] / (prev[2] - cur[2]);
        out.push([prev[0] + (cur[0] - prev[0]) * t2, prev[1] + (cur[1] - prev[1]) * t2, 0]);
      }
      prev = cur; prevIn = curIn;
    }
    return out;
  }
  function animateGlobeTo(targetYaw, targetPitch) {
    var dy = targetYaw - globe.yaw;
    dy = Math.atan2(Math.sin(dy), Math.cos(dy));
    var dp = Math.max(-1.45, Math.min(1.45, targetPitch)) - globe.pitch;
    globe.anim = { sy: globe.yaw, sp: globe.pitch, dy: dy, dp: dp, t0: performance.now(), dur: 650 };
    requestGlobeDraw();
  }
  function focusContinentOnGlobe() {
    var c = state.continent !== 'Global' ? contByKey[state.continent] : null;
    if (!c || !c.center) {
      animateGlobeTo(DEFAULT_YAW, DEFAULT_PITCH);
      return;
    }
    var lon = c.center[0], lat = c.center[1];
    var la = lat * Math.PI / 180, lo = lon * Math.PI / 180;
    var v = [Math.cos(la) * Math.sin(lo), Math.sin(la), Math.cos(la) * Math.cos(lo)];
    var targetYaw = Math.atan2(-v[0], v[2]);
    var z1 = Math.sqrt(v[0] * v[0] + v[2] * v[2]);
    var targetPitch = Math.atan2(v[1], z1);
    animateGlobeTo(targetYaw, targetPitch);
  }
  function stepGlobeAnim() {
    if (!globe.anim) return false;
    var a = globe.anim, k = Math.min(1, (performance.now() - a.t0) / a.dur);
    var e = k < 0.5 ? 2 * k * k : 1 - Math.pow(-2 * k + 2, 2) / 2;
    globe.yaw = a.sy + a.dy * e;
    globe.pitch = a.sp + a.dp * e;
    if (k >= 1) { globe.anim = null; return false; }
    return true;
  }
  function globeFrame() {
    globe.raf = null;
    if (state.view !== 'globe') return;
    var animating = stepGlobeAnim();
    drawGlobe();
    if (animating) requestGlobeDraw();
  }
  function requestGlobeDraw() {
    if (!geo || state.view !== 'globe' || globe.raf) return;
    globe.raf = requestAnimationFrame(globeFrame);
  }
  function drawGlobe() {
    var canvas = $('gvGlobe'); if (!canvas) return;
    var ctx = canvas.getContext('2d');
    var W = globe.W, H = globe.H;
    if (canvas.width !== Math.round(W * globe.DPR) || canvas.height !== Math.round(H * globe.DPR)) resizeGlobe();
    ctx.clearRect(0, 0, W, H);
    var cx = W / 2, cy = H / 2 + 4;
    var R = Math.min(W * 0.42, H * 0.40) * globe.zoom;
    var cyaw = Math.cos(globe.yaw), syaw = Math.sin(globe.yaw);
    var cp = Math.cos(globe.pitch), sp = Math.sin(globe.pitch);
    function rotVec(x, y, z) {
      var x1 = x * cyaw + z * syaw;
      var z1 = -x * syaw + z * cyaw;
      var y2 = y * cp - z1 * sp;
      var z2 = y * sp + z1 * cp;
      return [x1, y2, z2];
    }
    function projectLonLat(lon, lat) {
      var la = lat * Math.PI / 180, lo = lon * Math.PI / 180, cl = Math.cos(la);
      var r = rotVec(cl * Math.sin(lo), Math.sin(la), cl * Math.cos(lo));
      return [cx + r[0] * R, cy - r[1] * R, r[2]];
    }
    // ocean sphere with soft atmosphere
    var grad = ctx.createRadialGradient(cx - R * 0.32, cy - R * 0.38, R * 0.08, cx, cy, R * 1.02);
    grad.addColorStop(0, '#f7fbff'); grad.addColorStop(0.55, '#e7f2fc'); grad.addColorStop(1, '#d2e5f5');
    ctx.save();
    ctx.shadowColor = 'rgba(40,80,120,.18)'; ctx.shadowBlur = 22; ctx.shadowOffsetY = 8;
    ctx.fillStyle = grad; ctx.beginPath(); ctx.arc(cx, cy, R, 0, Math.PI * 2); ctx.fill();
    ctx.restore();
    ctx.save(); ctx.beginPath(); ctx.arc(cx, cy, R - 0.4, 0, Math.PI * 2); ctx.clip();

    // graticule
    ctx.strokeStyle = 'rgba(90,130,165,.16)'; ctx.lineWidth = 0.75;
    var lat, lon, p, first;
    for (lat = -60; lat <= 60; lat += 30) {
      first = true; ctx.beginPath();
      for (lon = -180; lon <= 180; lon += 6) {
        p = projectLonLat(lon, lat);
        if (p[2] > 0) {
          if (first) { ctx.moveTo(p[0], p[1]); first = false; } else ctx.lineTo(p[0], p[1]);
        } else first = true;
      }
      ctx.stroke();
    }
    for (lon = -180; lon < 180; lon += 30) {
      first = true; ctx.beginPath();
      for (lat = -90; lat <= 90; lat += 6) {
        p = projectLonLat(lon, lat);
        if (p[2] > 0) {
          if (first) { ctx.moveTo(p[0], p[1]); first = false; } else ctx.lineTo(p[0], p[1]);
        } else first = true;
      }
      ctx.stroke();
    }

    // country choropleth fill (clipped to visible hemisphere)
    var vals = countryValues();
    var maxVal = 1;
    vals.forEach(function (v) { if (v.value > maxVal) maxVal = v.value; });
    var hits = [], dots = [], hoverPath = null;
    for (var si = 0; si < shapes.length; si++) {
      var sh = shapes[si];
      var path = new Path2D();
      var hitRings = [];
      var minx = 1e9, miny = 1e9, maxx = -1e9, maxy = -1e9, pts = 0;
      for (var ri = 0; ri < sh.rings.length; ri++) {
        var ring = sh.rings[ri];
        var rotRing = new Array(ring.length);
        var anyVis = false;
        for (var k = 0; k < ring.length; k++) {
          var r3 = rotVec(ring[k][0], ring[k][1], ring[k][2]);
          rotRing[k] = r3;
          if (r3[2] >= 0) anyVis = true;
        }
        if (!anyVis) continue;
        var clipped = clipRingZ(rotRing);
        if (clipped.length < 3) continue;
        var ring2d = [];
        for (var ci2 = 0; ci2 < clipped.length; ci2++) {
          var q = clipped[ci2];
          var sx = cx + q[0] * R, sy = cy - q[1] * R;
          ring2d.push([sx, sy]);
          if (sx < minx) minx = sx; if (sx > maxx) maxx = sx;
          if (sy < miny) miny = sy; if (sy > maxy) maxy = sy;
          pts++;
        }
        if (ring2d.length < 3) continue;
        hitRings.push(ring2d);
        path.moveTo(ring2d[0][0], ring2d[0][1]);
        for (var j = 1; j < ring2d.length; j++) path.lineTo(ring2d[j][0], ring2d[j][1]);
        path.closePath();
      }
      if (!hitRings.length || pts < 3) continue;
      var vv = sh.ci != null ? vals.get(sh.ci) : null;
      var hasVal = !!(vv && vv.value > 0);
      var t = hasVal ? Math.min(1, vv.value / maxVal) : 0;
      ctx.fillStyle = hasVal ? mixColor(t) : '#f2f5f3';
      ctx.fill(path, 'evenodd');
      ctx.strokeStyle = 'rgba(255,255,255,.86)';
      ctx.lineWidth = 0.75;
      ctx.stroke(path);
      if (sh.ci != null && sh.ci === globe.hoverCi) hoverPath = path;
      if (sh.ci != null) {
        hits.push({ ci: sh.ci, rings: hitRings, area: Math.max(1, (maxx - minx) * (maxy - miny)),
                    bbox: [minx, miny, maxx, maxy] });
      }
      if (hasVal && sh.ci != null) {
        var bw = maxx - minx, bh = maxy - miny;
        if (bw * bh < 90 || bw < 7 || bh < 7) {
          var dx = (minx + maxx) / 2, dy = (miny + maxy) / 2;
          dots.push({ ci: sh.ci, x: dx, y: dy, r: 2.0 + 2.8 * t, t: t, v: vv });
        }
      }
    }
    if (hoverPath) {
      ctx.strokeStyle = 'rgba(20,60,45,.92)';
      ctx.lineWidth = 1.8;
      ctx.stroke(hoverPath);
    }
    // small-country markers (still hoverable)
    for (var di = 0; di < dots.length; di++) {
      var d = dots[di];
      ctx.fillStyle = mixColor(d.t);
      ctx.beginPath(); ctx.arc(d.x, d.y, d.r, 0, Math.PI * 2); ctx.fill();
      ctx.strokeStyle = 'rgba(255,255,255,.95)'; ctx.lineWidth = 0.85; ctx.stroke();
    }
    ctx.restore();
    // sphere rim
    ctx.strokeStyle = 'rgba(125,165,195,.55)'; ctx.lineWidth = 1.1;
    ctx.beginPath(); ctx.arc(cx, cy, R, 0, Math.PI * 2); ctx.stroke();

    globe.hits = hits; globe.dots = dots; globe.vals = vals;
    if (globe.kbCi >= 0) showGlobeTip(globe.kbCi);
  }
  function pointInRing(px, py, ring) {
    var inside = false;
    for (var i = 0, j = ring.length - 1; i < ring.length; j = i++) {
      var xi = ring[i][0], yi = ring[i][1], xj = ring[j][0], yj = ring[j][1];
      if (((yi > py) !== (yj > py)) && (px < (xj - xi) * (py - yi) / (yj - yi) + xi)) inside = !inside;
    }
    return inside;
  }
  function pointInRings(px, py, rings) {
    var inside = false;
    for (var r = 0; r < rings.length; r++) if (pointInRing(px, py, rings[r])) inside = !inside;
    return inside;
  }
  function globeHit(mx, my) {
    var best = -1, bestD = 1e9, i, d, dx, dy, d2, lim;
    for (i = 0; i < globe.dots.length; i++) {
      d = globe.dots[i]; dx = d.x - mx; dy = d.y - my; d2 = dx * dx + dy * dy;
      lim = Math.max(d.r + 5, 9);
      if (d2 <= lim * lim && d2 < bestD) { bestD = d2; best = d.ci; }
    }
    if (best >= 0) return best;
    var bestArea = 1e18;
    for (i = 0; i < globe.hits.length; i++) {
      var h = globe.hits[i], bb = h.bbox;
      if (mx < bb[0] || mx > bb[2] || my < bb[1] || my > bb[3]) continue;
      if (h.area >= bestArea) continue;
      if (pointInRings(mx, my, h.rings)) { bestArea = h.area; best = h.ci; }
    }
    return best;
  }
  function showGlobeTip(ci) {
    var tip = $('gvGlobeTip');
    if (!tip) return false;
    if (ci < 0 || !geo) { tip.style.display = 'none'; return false; }
    var pt = null, i;
    for (i = 0; i < globe.dots.length; i++) {
      if (globe.dots[i].ci === ci) { pt = { x: globe.dots[i].x, y: globe.dots[i].y }; break; }
    }
    if (!pt) {
      for (i = 0; i < globe.hits.length; i++) {
        if (globe.hits[i].ci === ci) {
          var bb = globe.hits[i].bbox;
          pt = { x: (bb[0] + bb[2]) / 2, y: (bb[1] + bb[3]) / 2 };
          break;
        }
      }
    }
    if (!pt) { tip.style.display = 'none'; return false; }
    var c = geo.countries[ci];
    var v = globe.vals.get(ci) || { value: 0, species: 0, records: 0 };
    tip.innerHTML = tooltipHtml(c, v);
    tip.style.display = 'block';
    var tw = tip.offsetWidth || 200, th = tip.offsetHeight || 60;
    var tx = pt.x + 14, ty = pt.y + 14;
    if (tx + tw > globe.W - 8) tx = pt.x - tw - 12;
    if (ty + th > globe.H - 8) ty = pt.y - th - 12;
    tip.style.left = Math.max(6, tx) + 'px';
    tip.style.top = Math.max(6, ty) + 'px';
    return true;
  }
  function initGlobeEvents() {
    var canvas = $('gvGlobe'); if (!canvas) return;
    var tip = $('gvGlobeTip');
    var live = document.getElementById('gvKbStatus');
    if (!live && canvas.parentElement) {
      live = document.createElement('div');
      live.id = 'gvKbStatus';
      live.className = 'sr-only';
      live.setAttribute('role', 'status');
      live.setAttribute('aria-live', 'polite');
      live.style.cssText = 'position:absolute;width:1px;height:1px;padding:0;margin:-1px;overflow:hidden;clip:rect(0,0,0,0);white-space:nowrap;border:0';
      canvas.parentElement.appendChild(live);
    }
    function announceGlobe(text) { if (live) live.textContent = text; }
    function announceCountry(ci) {
      if (!geo || ci < 0 || !geo.countries[ci]) return;
      var c = geo.countries[ci];
      var v = globe.vals.get(ci) || { value: 0, species: 0, records: 0 };
      announceGlobe(c.name + ': ' + T('Species', '物种') + ' ' + Number(v.species || 0).toLocaleString() +
        ', ' + T('Records', '记录') + ' ' + Number(v.records || 0).toLocaleString());
    }
    function cycleFocusCountry(step) {
      if (!geo) return;
      var seen = {}, visible = [];
      function add(ci) {
        if (ci == null || ci < 0 || seen[ci]) return;
        if (!geo.countries[ci]) return;
        seen[ci] = true; visible.push(ci);
      }
      globe.hits.forEach(function (h) { add(h.ci); });
      globe.dots.forEach(function (d) { add(d.ci); });
      if (!visible.length) {
        globe.kbCi = -1; globe.hoverCi = -1;
        if (tip) tip.style.display = 'none';
        announceGlobe(T('No countries are visible. Rotate the globe and try again.', '当前视野内没有国家，请旋转地球后重试。'));
        return;
      }
      visible.sort(function (a, b) {
        var va = (globe.vals.get(a) || {}).value || 0;
        var vb = (globe.vals.get(b) || {}).value || 0;
        return vb - va || String(geo.countries[a].name).localeCompare(String(geo.countries[b].name));
      });
      var idx = visible.indexOf(globe.kbCi);
      var next = idx < 0 ? 0 : (idx + ((step || 1) < 0 ? visible.length - 1 : 1)) % visible.length;
      globe.kbCi = visible[next];
      globe.hoverCi = globe.kbCi;
      globe.anim = null;
      requestGlobeDraw();
      showGlobeTip(globe.kbCi);
      announceCountry(globe.kbCi);
    }
    canvas.addEventListener('pointerdown', function (e) {
      globe.dragging = true; globe.moved = 0; globe.lastX = e.clientX; globe.lastY = e.clientY;
      globe.anim = null; globe.hoverCi = -1; globe.kbCi = -1;
      requestGlobeDraw();
      canvas.classList.add('dragging');
      try { canvas.setPointerCapture(e.pointerId); } catch (_) {}
      if (tip) tip.style.display = 'none';
    });
    canvas.addEventListener('pointermove', function (e) {
      var wrap = canvas.parentElement.getBoundingClientRect();
      var mx = e.clientX - wrap.left, my = e.clientY - wrap.top;
      if (globe.dragging) {
        var dx = e.clientX - globe.lastX, dy = e.clientY - globe.lastY;
        globe.moved += Math.abs(dx) + Math.abs(dy);
        globe.yaw += dx * 0.006;
        globe.pitch = Math.max(-1.45, Math.min(1.45, globe.pitch + dy * 0.006));
        globe.lastX = e.clientX; globe.lastY = e.clientY;
        requestGlobeDraw();
        return;
      }
      if (globe.kbCi >= 0) globe.kbCi = -1;
      var ci = globeHit(mx, my);
      if (ci !== globe.hoverCi) {
        globe.hoverCi = ci;
        requestGlobeDraw();
      }
      canvas.style.cursor = ci >= 0 ? 'pointer' : 'grab';
      if (ci >= 0) {
        var c = geo.countries[ci];
        var v = globe.vals.get(ci) || { value: 0, species: 0, records: 0 };
        if (tip) {
          tip.innerHTML = tooltipHtml(c, v);
          tip.style.display = 'block';
          var tw = tip.offsetWidth || 200, th = tip.offsetHeight || 60;
          var tx = mx + 14, ty = my + 14;
          if (tx + tw > globe.W - 8) tx = mx - tw - 12;
          if (ty + th > globe.H - 8) ty = my - th - 12;
          tip.style.left = Math.max(6, tx) + 'px'; tip.style.top = Math.max(6, ty) + 'px';
        }
      } else if (tip) tip.style.display = 'none';
    });
    function endDrag(e) {
      globe.dragging = false; canvas.classList.remove('dragging');
      canvas.style.cursor = '';
      try { canvas.releasePointerCapture(e.pointerId); } catch (_) {}
    }
    canvas.addEventListener('pointerup', endDrag);
    canvas.addEventListener('pointercancel', endDrag);
    canvas.addEventListener('pointerleave', function () {
      if (globe.kbCi < 0 && tip) tip.style.display = 'none';
      if (!globe.dragging && globe.hoverCi !== -1 && globe.kbCi < 0) {
        globe.hoverCi = -1; requestGlobeDraw();
      }
      if (!globe.dragging) canvas.style.cursor = '';
    });
    canvas.addEventListener('wheel', function (e) {
      e.preventDefault();
      globe.zoom = Math.max(0.65, Math.min(2.6, globe.zoom * (e.deltaY < 0 ? 1.1 : 0.9)));
      requestGlobeDraw();
    }, { passive: false });
    canvas.addEventListener('dblclick', function () {
      globe.zoom = 1; globe.yaw = DEFAULT_YAW; globe.pitch = DEFAULT_PITCH; globe.hoverCi = -1; globe.kbCi = -1;
      globe.anim = null; if (tip) tip.style.display = 'none'; requestGlobeDraw();
    });
    canvas.addEventListener('keydown', function (e) {
      if (state.view !== 'globe' || !geo) return;
      if (e.altKey || e.ctrlKey || e.metaKey) return;
      var STEP = 0.16, handled = true;
      switch (e.key) {
        case 'ArrowLeft': globe.yaw -= STEP; break;
        case 'ArrowRight': globe.yaw += STEP; break;
        case 'ArrowUp': globe.pitch = Math.min(1.45, globe.pitch + STEP); break;
        case 'ArrowDown': globe.pitch = Math.max(-1.45, globe.pitch - STEP); break;
        case '+': case '=': globe.zoom = Math.min(2.6, globe.zoom * 1.1); break;
        case '-': case '_': globe.zoom = Math.max(0.65, globe.zoom * 0.9); break;
        case '0': case 'Home':
          globe.zoom = 1; globe.yaw = DEFAULT_YAW; globe.pitch = DEFAULT_PITCH;
          globe.hoverCi = -1; globe.kbCi = -1; globe.anim = null;
          if (tip) tip.style.display = 'none';
          announceGlobe(T('Globe view reset.', '地球视角已重置。'));
          break;
        case 'Enter': case ' ': case 'Space': case 'Spacebar':
          e.preventDefault();
          cycleFocusCountry(e.shiftKey ? -1 : 1);
          return;
        case 'Escape':
          if (globe.kbCi >= 0 || globe.hoverCi >= 0) {
            globe.kbCi = -1; globe.hoverCi = -1;
            if (tip) tip.style.display = 'none';
          } else handled = false;
          break;
        default: handled = false;
      }
      if (!handled) return;
      e.preventDefault();
      globe.anim = null;
      requestGlobeDraw();
      if (globe.kbCi >= 0) showGlobeTip(globe.kbCi);
    });
    canvas.addEventListener('focus', function () {
      if (!live) return;
      if (globe.kbCi >= 0) announceCountry(globe.kbCi);
      else announceGlobe(T('Use arrow keys to rotate the globe, plus and minus to zoom, and Enter or Space to select a visible country.',
        '使用方向键旋转地球，加减号缩放，按 Enter 或空格选择当前可见国家。'));
    });
    if (window.ResizeObserver) {
      new ResizeObserver(function () {
        if (state.view === 'globe') { resizeGlobe(); requestGlobeDraw(); }
      }).observe(canvas.parentElement);
    }
  }

  /* ---------------- view switching / all ---------------- */
  function renderActiveView() {
    var flat = $('gvFlat'), gw = $('gvGlobeWrap');
    var wrap = gw ? gw.parentElement : null;
    if (wrap) wrap.classList.toggle('is-flat', state.view === 'flat');
    if (state.view === 'flat') {
      if (gw) gw.classList.remove('on');
      if (flat) flat.style.display = 'block';
      renderFlat();
    } else {
      if (flat) flat.style.display = 'none';
      if (gw) gw.classList.add('on');
      resizeGlobe();
      if (globe.lastCont !== state.continent) {
        globe.lastCont = state.continent;
        focusContinentOnGlobe();
      }
      requestGlobeDraw();
    }
  }
  function renderAll() {
    if (!geo) return;
    renderViewTabs(); renderLevelTabs(); renderContTabs(); renderList(); renderCards();
    renderHead(); renderLegend(); renderActiveView();
  }

  // One tab stop for the result list. Arrow keys move the focus; Enter and
  // Space still use the same click handler as a pointer.
  function listKeys(e) {
    if (!['ArrowUp','ArrowDown','Home','End'].includes(e.key)) return;
    var items = Array.from(e.currentTarget.querySelectorAll('button.gv-item'));
    var i = items.indexOf(e.target);
    if (i < 0) return;
    e.preventDefault();
    var last = items.length - 1;
    var next = e.key === 'Home' ? 0 : e.key === 'End' ? last : Math.max(0, Math.min(last, i + (e.key === 'ArrowDown' ? 1 : -1)));
    items[i].tabIndex = -1;
    items[next].tabIndex = 0;
    items[next].focus({preventScroll: true});
    items[next].scrollIntoView({block: 'nearest'});
  }

  function boot() {
    if ($('gvList')) $('gvList').addEventListener('keydown', listKeys);
    var search = $('gvSearch');
    if (search) {
      search.placeholder = T('Search taxon', '搜索类群');
      search.setAttribute('aria-label', T('Search taxon', '搜索类群'));
      search.addEventListener('input', function () { state.search = search.value; if (geo) renderList(); });
    }
    window.addEventListener('resize', function () {
      if (state.view === 'flat') { if (flatChart) flatChart.resize(); }
      else if (state.view === 'globe') { resizeGlobe(); requestGlobeDraw(); }
    });
    window.addEventListener('pvdb:langchange', function () {
      if (!geo) return;
      if (search) {
        search.placeholder = T('Search taxon', '搜索类群');
        search.setAttribute('aria-label', T('Search taxon', '搜索类群'));
      }
      var st = document.querySelector('.gv-side-title');
      if (st) st.textContent = T('Taxa', '类群');
      renderAll();
    });
    Promise.all([
      fetch('./geo.json').then(function (r) { if (!r.ok) throw new Error('geo.json'); return r.json(); }),
      fetch('./world_countries.geojson').then(function (r) { if (!r.ok) throw new Error('world_countries.geojson'); return r.json(); })
    ]).then(function (res) {
      geo = res[0]; geojson = res[1];
      // The map is built independently of the Explore table. Expose its own
      // timestamp for the figure caption without re-fetching the map data.
      $('geoPanel').dataset.generated = (geo.meta && geo.meta.generated) || '';
      $('geoPanel').dispatchEvent(new Event('pvdp:geo-ready'));
      countryByName = {}; contByKey = {};
      geo.countries.forEach(function (c, i) { c._i = i; if (c.map) countryByName[c.map] = c; });
      geo.continents.forEach(function (c) { contByKey[c.key] = c; });
      collectShapes();
      initGlobeEvents();
      renderAll();
    }).catch(function (err) {
      var el = $('gvHead');
      if (el) el.textContent = T('Failed to load geographic data: ', '地理数据加载失败：') + err;
    });
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', boot);
  else boot();
})();
