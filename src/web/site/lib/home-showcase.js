/* ============================================================
 * Plant Virus DB — homepage right-rail showcase
 * ============================================================
 * One compact panel, six slides:
 *   1. Monthly Incremental Update  (/data/incremental_status.json)
 *   2. Symptom Photos              (curated from unified_gallery)
 *   3. Genome Maps                 (gbdraw panel.svg composites)
 *   4. RNA 2D Structures           (RNAplot SVGs)
 *   5. Protein 3D Models           (3Dmol, lazy-loaded from /structures3d/)
 *   6. Virome word cloud           (existing /lib/virome-cloud.js markup)
 *
 * The word cloud no longer owns the bottom of the rail; monthly update is the
 * default so database freshness is visible on the homepage. Slides are plain
 * hidden/shown sections — no carousel library.
 * ============================================================ */
(function () {
  'use strict';

  var STATUS_URL = '/data/incremental_status.json';
  var SHOWCASE_URL = '/data/home_showcase.json';
  var MOL_URL = '/structures3d/vendor/3Dmol-min.js';
  var PAGE_INTERVAL = 9000;
  var PAGE_HOLD = 6000;
  var PHOTO_BATCH = 8;
  var PHOTO_INTERVAL = 9000;
  var GENOME_INTERVAL = 11000;
  var RNA_INTERVAL = 10000;
  var PROTEIN_INTERVAL = 14000;
  var NETWORK_INTERVAL = 12000;
  var ORDER = ['photos', 'genome', 'rna', 'protein', 'map', 'network', 'virome'];

  var current = 'photos';
  var statusData = null;
  var showcase = null;
  var photoStart = 0;
  var genomeStart = 0;
  var rnaStart = 0;
  var proteinStart = 0;
  var networkStart = 0;
  var worldPaths = null;
  var worldPathsPromise = null;
  var mapToken = 0;
  var pageTimer = null;
  var netPZ = null;
  var mapPZ = null;
  var genomePZ = null;
  var pageUserAt = 0;
  var timers = {};
  var hoverPaused = false;
  var viewer3d = null;
  var viewerGradient = null;
  var viewerToken = 0;
  var molPromise = null;
  var resizeTimer = null;

  function $(id) { return document.getElementById(id); }

  function lang() {
    try {
      if (window.PVDB_i18n && PVDB_i18n.lang) return PVDB_i18n.lang();
      return localStorage.getItem('pvdb_lang') || 'en';
    } catch (e) { return 'en'; }
  }

  function t(en, zh) { return lang() === 'zh' ? zh : en; }

  function esc(s) {
    return String(s == null ? '' : s)
      .replace(/&/g, '&amp;').replace(/</g, '&lt;')
      .replace(/>/g, '&gt;').replace(/"/g, '&quot;');
  }

  function fmt(n) {
    return (typeof n === 'number' && isFinite(n)) ? n.toLocaleString() : '—';
  }

  // Pan / zoom for the network graph and RNA diagrams. Mouse drag pans,
  // wheel zooms around the cursor; touch leaves page scrolling untouched.
  function attachPanZoom(viewport, selector, onInteract) {
    if (!viewport) return null;
    var st = { x: 0, y: 0, s: 1, drag: null, moved: false };
    function target() { return viewport.querySelector(selector); }
    function apply() {
      var el = target();
      if (!el) return;
      el.style.transformOrigin = '50% 50%';
      el.style.transform = 'translate(' + st.x + 'px,' + st.y + 'px) scale(' + st.s + ')';
    }
    function reset() { st.x = 0; st.y = 0; st.s = 1; st.drag = null; st.moved = false; apply(); }
    function zoomAt(e) {
      var r = viewport.getBoundingClientRect();
      var cx = e.clientX - (r.left + r.width / 2);
      var cy = e.clientY - (r.top + r.height / 2);
      var next = Math.max(0.7, Math.min(4, st.s * (e.deltaY < 0 ? 1.18 : 1 / 1.18)));
      var k = next / st.s;
      st.x = cx - (cx - st.x) * k;
      st.y = cy - (cy - st.y) * k;
      st.s = next;
      apply();
    }
    viewport.addEventListener('wheel', function (e) {
      if (e.ctrlKey) return;
      e.preventDefault();
      if (onInteract) onInteract();
      zoomAt(e);
    }, { passive: false });
    viewport.addEventListener('pointerdown', function (e) {
      if (e.pointerType !== 'mouse' || e.button !== 0 || !target()) return;
      st.drag = { x: e.clientX, y: e.clientY, ox: st.x, oy: st.y };
      st.moved = false;
      try { viewport.setPointerCapture(e.pointerId); } catch (err) {}
      e.preventDefault();
      if (onInteract) onInteract();
    });
    viewport.addEventListener('pointermove', function (e) {
      if (!st.drag) return;
      var dx = e.clientX - st.drag.x, dy = e.clientY - st.drag.y;
      if (Math.abs(dx) + Math.abs(dy) > 4) st.moved = true;
      st.x = st.drag.ox + dx;
      st.y = st.drag.oy + dy;
      apply();
      if (onInteract) onInteract();
    });
    function end() { st.drag = null; }
    viewport.addEventListener('pointerup', end);
    viewport.addEventListener('pointercancel', end);
    viewport.addEventListener('click', function (e) {
      if (!st.moved) return;
      e.preventDefault();
      e.stopPropagation();
      st.moved = false;
    }, true);
    return { reset: reset };
  }

  // ------------------------------------------------------------- slides
  function revealTab(name) {
    var strip = document.querySelector('#home-showcase .hc-tabs');
    var tab = document.querySelector('.hc-tab[data-slide="' + name + '"]');
    if (!strip || !tab) return;
    var left = tab.offsetLeft - (strip.clientWidth - tab.offsetWidth) / 2;
    try { strip.scrollTo({ left: Math.max(0, left), behavior: 'smooth' }); } catch (e) {}
  }

  function showSlide(name) {
    if (ORDER.indexOf(name) < 0) return;
    var was = current;
    current = name;
    ORDER.forEach(function (n) {
      var slide = $('hc-slide-' + n);
      if (slide) slide.hidden = (n !== name);
      var tab = document.querySelector('.hc-tab[data-slide="' + n + '"]');
      if (tab) {
        tab.classList.toggle('active', n === name);
        tab.setAttribute('aria-selected', n === name ? 'true' : 'false');
        tab.tabIndex = n === name ? 0 : -1;
      }
    });
    revealTab(name);
    stopAllTimers();

    if (was === 'protein' && name !== 'protein' && viewer3d && viewer3d.spin) {
      try { viewer3d.spin(false); } catch (e) {}
    }
    if (name === 'photos') {
      if (!showcase) loadShowcase();
      startTimer('photos', function () { renderPhotos(photoStart + PHOTO_BATCH); }, PHOTO_INTERVAL);
    } else if (name === 'genome') {
      if (!showcase) loadShowcase();
      startTimer('genome', function () { renderGenome(genomeStart + 1); }, GENOME_INTERVAL);
    } else if (name === 'rna') {
      if (!showcase) loadShowcase();
      startTimer('rna', function () { renderRNA(rnaStart + 2); }, RNA_INTERVAL);
    } else if (name === 'protein') {
      if (!showcase) loadShowcase();
      startTimer('protein', function () { renderProtein(proteinStart + 1, true); }, PROTEIN_INTERVAL);
      setTimeout(function () { renderProtein(proteinStart, true); }, 40);
    } else if (name === 'map') {
      if (!showcase) loadShowcase();
      renderMap();
    } else if (name === 'network') {
      if (!showcase) loadShowcase();
      startTimer('network', function () { renderNetwork(networkStart + 1); }, NETWORK_INTERVAL);
      renderNetwork(networkStart);
    } else if (name === 'virome') {
      setTimeout(function () {
        try { window.dispatchEvent(new Event('resize')); } catch (e) {}
      }, 30);
    }
  }

  function step(dir) {
    var i = ORDER.indexOf(current);
    showSlide(ORDER[(i + dir + ORDER.length) % ORDER.length]);
  }

  function markPageInteraction() { pageUserAt = Date.now(); }

  function startPageTimer() {
    if (pageTimer) return;
    pageTimer = setInterval(function () {
      var panel = $('home-showcase');
      if (document.hidden || !panel || panel.matches(':hover, :focus-within') || window.matchMedia('(prefers-reduced-motion: reduce)').matches) return;
      var rect = panel.getBoundingClientRect();
      if (rect.top > innerHeight - 100 || rect.bottom < 100) { pageUserAt = Date.now(); return; }
      if (Date.now() - pageUserAt < PAGE_HOLD) return;
      step(1);
    }, PAGE_INTERVAL);
  }

  function startTimer(name, fn, ms) {
    stopTimer(name);
    timers[name] = setInterval(function () {
      if (hoverPaused || document.hidden || window.matchMedia('(prefers-reduced-motion: reduce)').matches) return;
      var bounds = $('home-showcase').getBoundingClientRect();
      if (bounds.top > innerHeight - 100 || bounds.bottom < 100) return;
      fn();
    }, ms);
  }

  function stopTimer(name) {
    if (timers[name]) { clearInterval(timers[name]); delete timers[name]; }
  }

  function stopAllTimers() {
    Object.keys(timers).forEach(stopTimer);
  }

  // --------------------------------------------------- update slide
  function renderStatus(data) {
    if (!data || !data.months) return;
    statusData = data;

    var months = data.months.slice().sort(function (a, b) {
      return a.since < b.since ? 1 : (a.since > b.since ? -1 : 0);
    });
    var total = data.total_months || months.length;
    var done = data.completed_months || 0;
    var pct = total ? Math.round(done / total * 100) : 0;

    var status = $('hc-up-status');
    if (status) {
      if (data.status === 'complete') {
        status.textContent = '✅ ' + t('All ' + total + ' months completed',
          '全部 ' + total + ' 个月已完成') + ' · ' + pct + '%';
      } else if (data.status === 'running') {
        status.textContent = '⏳ ' + t('Processing ' + done + '/' + total + ' months…',
          '正在处理 ' + done + '/' + total + ' 个月…') + ' · ' + pct + '%';
      } else {
        status.textContent = '📋 ' + done + '/' + total + ' ' + t('months', '个月');
      }
    }
    var fill = $('hc-up-fill');
    if (fill) fill.style.width = pct + '%';

    var boundary = $('hc-up-boundary');
    if (boundary) {
      boundary.textContent = data.last_sync_date
        ? t('Data to ' + data.last_sync_date, '数据截至 ' + data.last_sync_date) : '';
      if (data.updated_at) {
        boundary.title = t('Updated: ', '更新于：') + new Date(data.updated_at).toLocaleString();
      }
    }

    var sum = data.summary || {};
    var totals = $('hc-up-totals');
    if (totals) {
      var cells = [
        [sum.total_new_plant_sequences, t('new sequences', '新增序列')],
        [sum.total_new_taxids != null ? sum.total_new_taxids : sum.new_taxids, t('new taxa', '新增分类')],
        [sum.total_scanned, t('scanned', '累计扫描')]
      ];
      totals.innerHTML = cells.map(function (c) {
        return '<span><b>' + fmt(c[0]) + '</b>' + esc(c[1]) + '</span>';
      }).join('');
    }

    var grid = $('hc-up-months');
    if (grid) {
      var firstIndex = monthIndex(grid);
      grid.innerHTML = months.map(function (m) {
        var seq = m.new_plant_sequences || 0;
        var taxa = (m.new_taxids == null) ? null : (m.new_taxids || 0);
        var label = (m.label || '').trim();
        var shortLabel = m.since && m.until
          ? String(m.since).slice(0, 10) + ' → ' + String(m.until).slice(5, 10)
          : label;
        var pending = m.status !== 'done';
        var icon = pending ? '…' : '✓';
        var tip = label + ' (' + (m.since || '') + ' → ' + (m.until || '') + '): '
          + seq.toLocaleString() + ' ' + t('new plant virus sequences', '新增植物病毒序列')
          + (taxa == null ? '' : ', +' + taxa.toLocaleString() + ' ' + t('taxa', '个新分类单元'))
          + ', ' + (m.scanned || 0).toLocaleString() + ' ' + t('scanned', '条已扫描');
        return '<div class="hc-month' + (pending ? ' pending' : '') + '" title="' + esc(tip) + '">'
          + '<div class="m"><span>' + esc(shortLabel) + '</span><span class="check">' + icon + '</span></div>'
          + '<div class="metric"><span class="v">' + seq.toLocaleString() + '</span><span>' + t('new seqs', '新增序列') + '</span></div>'
          + '<div class="detail"><span class="x">' + (taxa == null ? '—' : '+' + taxa.toLocaleString()) + t(' taxa', ' 分类单元') + '</span>'
          + '<span class="s">' + (m.scanned || 0).toLocaleString() + ' ' + t('scanned', '已扫描') + '</span></div>'
          + '</div>';
      }).join('');
      pageMonths(grid, firstIndex);
    }
    updateMonthNav();
  }

  // ------------------------------------------- update slide scroller
  function pageSize(grid) {
    return 2 * (parseInt(getComputedStyle(grid).getPropertyValue('--columns'), 10) || 3);
  }

  function pageMonths(grid, firstIndex) {
    var cards = Array.from(grid.querySelectorAll('.hc-month'));
    var size = pageSize(grid);
    grid.dataset.size = size;
    var pages = document.createDocumentFragment();
    for (var i = 0; i < cards.length; i += size) {
      var page = document.createElement('div');
      page.className = 'hc-month-page';
      cards.slice(i, i + size).forEach(function (card) { page.appendChild(card); });
      pages.appendChild(page);
    }
    grid.replaceChildren(pages);
    grid.scrollLeft = Math.floor(firstIndex / size) * grid.clientWidth;
    updateMonthNav();
  }

  function monthIndex(grid) {
    return Math.round(grid.scrollLeft / (grid.clientWidth || 1)) * Number(grid.dataset.size || 0);
  }

  function updateMonthNav() {
    var c = $('hc-up-months');
    if (!c) return;
    var count = c.children.length;
    var current = Math.round(c.scrollLeft / (c.clientWidth || 1));
    var hint = $('hc-up-hint');
    var label = count ? (current + 1) + ' / ' + count : '';
    if (hint && hint.textContent !== label) hint.textContent = label;
    $('hc-up-prev').disabled = current <= 0;
    $('hc-up-next').disabled = current >= count - 1;
  }

  function scrollMonths(dir) {
    var c = $('hc-up-months');
    var page = Math.round(c.scrollLeft / c.clientWidth) + dir;
    c.scrollTo({left: page * c.clientWidth,
      behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth'});
  }

  function loadStatus() {
    fetch(STATUS_URL + '?t=' + Date.now())
      .then(function (r) { if (!r.ok) throw new Error('HTTP ' + r.status); return r.json(); })
      .then(renderStatus)
      .catch(function () {
        var status = $('hc-up-status');
        if (status) status.textContent = t('No update data yet', '暂无更新数据');
      });
  }

  // ---------------------------------------------------- photos slide
  function renderPhotos(start) {
    if (!showcase) return;
    var pool = showcase.featured || [];
    var grid = $('hc-photo-grid');
    if (!grid) return;
    if (!pool.length) {
      grid.innerHTML = '';
      return;
    }
    var n = pool.length;
    start = ((start % n) + n) % n;
    photoStart = start;

    var html = '';
    for (var i = 0; i < Math.min(PHOTO_BATCH, n); i++) {
      var p = pool[(start + i) % n];
      var label = p.virus || '';
      if (p.host) label += ' · ' + p.host;
      var href = '/photos/?vr=' + encodeURIComponent(p.virus_key || p.virus || '');
      var tip = p.caption || label;
      if (p.credit) tip += ' — ' + p.credit;
      if (p.source) tip += ' (' + p.source + ')';
      html += '<a class="hc-photo" href="' + href + '"'
        + ' title="' + esc(tip) + '"'
        + ' data-virus="' + esc(p.virus || '') + '">'
        + '<img src="' + esc(p.thumb) + '" loading="lazy" alt="'
        + esc((p.virus || t('Symptom', '症状')) + ' — ' + t('symptom photo', '症状照片')) + '">'
        + '<i>' + esc(p.source || '') + '</i>'
        + '<span>' + esc(label) + '</span></a>';
    }
    grid.innerHTML = html;

    var meta = $('hc-photo-meta');
    if (meta) {
      meta.textContent = t(fmt(n) + ' featured photos', '精选 ' + fmt(n) + ' 张');
    }
  }

  // ---------------------------------------------------- genome slide
  function renderGenome(index) {
    if (!showcase) return;
    var list = showcase.genomes || [];
    if (!list.length) return;
    var n = list.length;
    index = ((index % n) + n) % n;
    genomeStart = index;
    var g = list[index];

    var img = $('hc-genome-img');
    if (img) {
      img.src = g.panel;
      img.alt = g.name + ' — ' + t('genome organisation map', '基因组结构图谱');
    }
    var name = $('hc-genome-name');
    if (name) name.textContent = g.name;
    var fam = $('hc-genome-fam');
    if (fam) fam.textContent = g.family || t('Genome map', '基因组图谱');
    var idx = $('hc-genome-idx');
    if (idx) idx.textContent = (index + 1) + ' / ' + n;
    var link = $('hc-genome-link');
    if (link) link.href = g.url || '/viruspage/';
    var meta = $('hc-genome-meta');
    if (meta) {
      meta.textContent = fmt(showcase.genome_total) + ' '
        + t('composite genome maps', '张组合基因组图谱');
    }
    if (genomePZ) genomePZ.reset();
    var next = list[(index + 1) % n];
    if (next) { var pre = new Image(); pre.src = next.panel; }
  }

  // ------------------------------------------------------- RNA slide
  function renderRNA(start) {
    if (!showcase) return;
    var list = showcase.rna || [];
    var grid = $('hc-rna-grid');
    if (!grid) return;
    if (!list.length) {
      grid.innerHTML = '';
      return;
    }
    var n = list.length;
    start = ((start % n) + n) % n;
    rnaStart = start;
    var take = Math.min(2, n);
    var html = '';
    for (var i = 0; i < take; i++) {
      var r = list[(start + i) % n];
      var title = r.species + ' · ' + r.acc + t(' · drag to pan, scroll to zoom', ' · 拖动平移，滚轮缩放');
      html += '<a class="hc-rna" href="' + esc(r.url || '/features/') + '" title="' + esc(title) + '">'
        + '<span class="im"><img draggable="false" src="' + esc(r.thumb) + '" loading="lazy" alt="'
        + esc(r.species + ' — ' + t('RNA secondary structure', 'RNA 二级结构')) + '"></span>'
        + '<span class="cap">' + esc(r.species) + '<small>' + esc(r.acc)
        + ' · ' + fmt(r.len) + ' nt</small></span></a>';
    }
    grid.innerHTML = html;
    var rnaInteract = function () { stopTimer('rna'); markPageInteraction(); };
    var tiles = grid.querySelectorAll('.hc-rna');
    for (var k = 0; k < tiles.length; k++) attachPanZoom(tiles[k], 'img', rnaInteract);
    var meta = $('hc-rna-meta');
    if (meta) {
      meta.textContent = fmt(showcase.rna_total) + ' '
        + t('predicted 2D structures', '条预测二维结构');
    }
    var next = list[(start + take) % n];
    if (next) { var pre = new Image(); pre.src = next.thumb; }
  }

  // -------------------------------------------------- protein slide
  function proteinList() { return (showcase && showcase.proteins) || []; }

  function renderProteinLabels(index) {
    var list = proteinList();
    if (!list.length) return;
    var n = list.length;
    index = ((index % n) + n) % n;
    proteinStart = index;
    var p = list[index];

    var name = $('hc-protein-name');
    if (name) name.textContent = p.name + ' · ' + p.product;
    var chip = $('hc-protein-plddt');
    if (chip) chip.textContent = 'pLDDT ' + Math.round(p.plddt);
    var meta = $('hc-protein-meta');
    if (meta) {
      meta.textContent = (p.family ? p.family + ' · ' : '') + t('ribbon colored by pLDDT', '飘带按 pLDDT 着色');
    }
    var link = $('hc-protein-link');
    if (link) link.href = p.viewer || '/structures3d/atlas/';
    var box = $('hc-protein');
    if (box) {
      box.setAttribute('aria-label', p.name + ' · ' + p.product + ' — '
        + t('3D protein structure', '蛋白质三维结构'));
    }
    return p;
  }

  function load3Dmol() {
    if (window.$3Dmol) return Promise.resolve();
    if (molPromise) return molPromise;
    molPromise = new Promise(function (resolve, reject) {
      var s = document.createElement('script');
      s.src = MOL_URL;
      s.async = true;
      s.onload = function () { resolve(); };
      s.onerror = function () { reject(new Error('3Dmol load failed')); };
      document.head.appendChild(s);
    });
    return molPromise;
  }

  function setProteinNote(text, isError) {
    var note = $('hc-protein-note');
    if (!note) return;
    if (!text) { note.hidden = true; return; }
    note.hidden = false;
    note.textContent = text;
    note.style.color = isError ? '#b03a5b' : '';
  }

  function ensureViewer() {
    if (viewer3d) return viewer3d;
    var host = $('hc-protein-canvas');
    if (!host) return null;
    viewer3d = window.$3Dmol.createViewer(host, { backgroundColor: 'white' });
    viewerGradient = new window.$3Dmol.Gradient.ROYGB(50, 100);
    return viewer3d;
  }

  function renderProtein(index, shouldLoad, retry) {
    var p = renderProteinLabels(index);
    if (!p || !shouldLoad || current !== 'protein') return;

    var token = ++viewerToken;
    setProteinNote(t('Loading 3D model…', '正在载入三维模型…'));
    load3Dmol().then(function () {
      if (token !== viewerToken || current !== 'protein') return;
      var viewer = ensureViewer();
      if (!viewer) throw new Error('viewer unavailable');
      return fetch(p.pdb).then(function (r) {
        if (!r.ok) throw new Error('HTTP ' + r.status);
        return r.text();
      }).then(function (pdbText) {
        if (token !== viewerToken || current !== 'protein') return;
        viewer.clear();
        viewer.addModel(pdbText, 'pdb');
        viewer.setStyle({}, {
          cartoon: { colorfunc: function (atom) { return viewerGradient.valueToHex(atom.b || 0); } }
        });
        var host = $('hc-protein-canvas');
        viewer.zoomTo();
        viewer.zoom(host && host.clientWidth < 420 ? 1.55 : 2.0);
        viewer.rotate(15, 'y');
        viewer.render();
        if (viewer.spin) viewer.spin('y', 0.55);
        setProteinNote('');
      });
    }).catch(function () {
      if (token !== viewerToken) return;
      // Some local models are not synced to the public structures_fullatom
      // directory. Skip to the next protein once instead of showing a dead slide.
      if (retry !== false && proteinList().length > 1) {
        setProteinNote(t('Model unavailable — loading the next one…',
          '模型不可用——正在载入下一个…'));
        setTimeout(function () {
          if (current === 'protein') renderProtein(index + 1, true, false);
        }, 500);
        return;
      }
      setProteinNote(t('3D viewer unavailable — open the model in the 3D browser.',
        '三维查看器暂不可用——请到 3D 浏览器打开该模型。'), true);
    });
    return p;
  }

  // ------------------------------------------------------ map slide
  function mix(a, b, t) {
    function rgb(h) { h = h.replace('#', ''); return [parseInt(h.slice(0, 2), 16), parseInt(h.slice(2, 4), 16), parseInt(h.slice(4, 6), 16)]; }
    var A = rgb(a), B = rgb(b);
    t = Math.max(0, Math.min(1, t));
    return 'rgb(' + A.map(function (x, i) { return Math.round(x + (B[i] - x) * t); }).join(',') + ')';
  }

  function loadWorldPaths() {
    if (worldPaths) return Promise.resolve(worldPaths);
    if (worldPathsPromise) return worldPathsPromise;
    worldPathsPromise = fetch('/data/visitor_world_paths.json')
      .then(function (r) { if (!r.ok) throw new Error('HTTP ' + r.status); return r.json(); })
      .then(function (data) { worldPaths = data; return data; })
      .catch(function (err) { worldPathsPromise = null; throw err; });
    return worldPathsPromise;
  }

  function renderMap() {
    if (!showcase || !showcase.outbreak) return;
    var ob = showcase.outbreak;
    var host = $('hc-map-svg');
    if (!host) return;
    var note = $('hc-map-note');
    if (note) note.textContent = t('Official alerts · last 12 months', '官方警报 · 近 12 个月');
    var maxEl = $('hc-map-legend-max');
    if (maxEl) maxEl.textContent = ob.max || '';
    var meta = $('hc-map-meta');
    if (meta) {
      meta.textContent = fmt(ob.alerts) + ' ' + t('alerts', '起警报') + ' · '
        + fmt(ob.countries) + ' ' + t('countries', '个国家')
        + (ob.top && ob.top.length ? ' · ' + t('top: ', '最多：') + ob.top[0][0] + ' ' + ob.top[0][1] : '');
    }

    if (!worldPaths) {
      host.innerHTML = '<div style="position:absolute;inset:0;display:flex;align-items:center;justify-content:center;font-size:11px;color:#7b8b98">'
        + esc(t('Loading world map…', '正在载入世界地图…')) + '</div>';
      loadWorldPaths().then(function () {
        if (current === 'map') renderMap();
      }).catch(function () {
        host.innerHTML = '<div style="position:absolute;inset:0;display:flex;align-items:center;justify-content:center;font-size:11px;color:#b03a5b">'
          + esc(t('Map unavailable', '地图暂不可用')) + '</div>';
      });
      return;
    }

    var token = ++mapToken;
    var NS = 'http://www.w3.org/2000/svg';
    var svg = document.createElementNS(NS, 'svg');
    svg.setAttribute('viewBox', '0 0 1000 500');
    svg.setAttribute('preserveAspectRatio', 'xMidYMid meet');
    var max = ob.max || 1;

    Object.keys(worldPaths).forEach(function (name) {
      var count = (ob.by_path && ob.by_path[name]) || 0;
      var p = document.createElementNS(NS, 'path');
      p.setAttribute('d', worldPaths[name]);
      p.setAttribute('fill', count ? mix('#fde7ea', '#b03a5b', Math.pow(count / max, 0.65)) : '#e9eff3');
      p.setAttribute('stroke', '#ffffff');
      p.setAttribute('stroke-width', '0.6');
      p.dataset.name = name;
      p.dataset.count = count || '';
      svg.appendChild(p);
    });

    (ob.points || []).forEach(function (pt) {
      var c = document.createElementNS(NS, 'circle');
      c.setAttribute('cx', pt.x);
      c.setAttribute('cy', pt.y);
      c.setAttribute('r', (3.5 + 8.5 * Math.sqrt(pt.count / max)).toFixed(1));
      c.setAttribute('fill', '#b03a5b');
      c.setAttribute('fill-opacity', '0.82');
      c.setAttribute('stroke', '#ffffff');
      c.setAttribute('stroke-width', '1');
      c.dataset.name = pt.label;
      c.dataset.count = pt.count;
      svg.appendChild(c);
    });

    if (token !== mapToken) return;
    host.innerHTML = '';
    host.appendChild(svg);
    try {
      var bb = svg.getBBox();
      if (bb && bb.width > 0 && bb.height > 0) {
        var pad = 8;
        svg.setAttribute('viewBox', (bb.x - pad) + ' ' + (bb.y - pad) + ' '
          + (bb.width + pad * 2) + ' ' + (bb.height + pad * 2));
      }
    } catch (e) {}
    if (mapPZ) mapPZ.reset();
  }

  // --------------------------------------------------- network slide
  function renderNetwork(index) {
    if (!showcase || !showcase.networks) return;
    var graphs = showcase.networks.graphs || [];
    var host = $('hc-net-svg');
    if (!host || !graphs.length) return;
    var n = graphs.length;
    index = ((index % n) + n) % n;
    networkStart = index;
    var g = graphs[index];

    var meta = $('hc-net-meta');
    if (meta) {
      var full = g.vector + ' · ' + fmt(g.virus_count) + ' '
        + t('viruses', '种病毒') + ' · ' + fmt(showcase.networks.total) + ' '
        + t('virus records with vector + host data', '个病毒有媒介+宿主数据');
      meta.textContent = full;
      meta.title = full;
    }

    var byId = {};
    g.nodes.forEach(function (nd) { byId[nd.id] = nd; });
    var parts = ['<svg viewBox="0 0 100 46" preserveAspectRatio="xMidYMid meet" role="img" aria-label="'
      + esc(g.vector + ' — ' + t('virus-vector-host network', '病毒-媒介-宿主网络')) + '">'];

    (g.links || []).forEach(function (link) {
      var a = byId[link[0]], b = byId[link[1]];
      if (!a || !b) return;
      var isVector = a.type === 'vector' || b.type === 'vector';
      parts.push('<line x1="' + a.x + '" y1="' + a.y + '" x2="' + b.x + '" y2="' + b.y
        + '" stroke="' + (isVector ? '#e6bc7c' : '#a9d9d1')
        + '" stroke-width="' + (isVector ? '0.45' : '0.3')
        + '" stroke-linecap="round"/>');
    });

    g.nodes.forEach(function (nd) {
      var isVec = nd.type === 'vector';
      var isVirus = nd.type === 'virus';
      var r = isVec ? 2.1 : (isVirus ? 1.45 : 0.85);
      var fill = isVec ? '#c97716' : (isVirus ? '#d24a66' : '#1b9d92');
      var inner = '<circle cx="' + nd.x + '" cy="' + nd.y + '" r="' + r
        + '" fill="' + fill + '" stroke="#ffffff" stroke-width="'
        + (isVirus ? '0.4' : '0.25') + '"><title>' + esc(nd.label) + '</title></circle>';
      if (isVirus) {
        var anchor = 'middle', tx = nd.x, ty = nd.y + 3.1;
        var maxLen = 30;
        if (nd.x > 56) { anchor = 'start'; tx = nd.x + 2.1; ty = nd.y + 0.7; maxLen = 18; }
        else if (nd.x < 44) { anchor = 'end'; tx = nd.x - 2.1; ty = nd.y + 0.7; maxLen = 18; }
        else if (nd.y < 20) { ty = nd.y - 2.2; }
        var label = nd.label.length > maxLen ? nd.label.slice(0, maxLen - 1) + '…' : nd.label;
        inner += '<text x="' + tx + '" y="' + ty + '" text-anchor="' + anchor
          + '" font-size="2.05" font-weight="600" fill="#8f2c47">' + esc(label) + '</text>';
      }
      parts.push('<a href="' + esc(nd.url || '/relations/') + '" target="_self">' + inner + '</a>');
    });
    parts.push('</svg>');
    host.innerHTML = parts.join('');
    if (netPZ) netPZ.reset();
  }

  // --------------------------------------------------------- refresh
  function refreshCurrent() {
    markPageInteraction();
    var btn = $('hc-refresh');
    if (btn) {
      btn.classList.remove('spin');
      void btn.offsetWidth;
      btn.classList.add('spin');
      setTimeout(function () { btn.classList.remove('spin'); }, 600);
    }
    if (current === 'update') {
      loadStatus();
    } else if (current === 'photos') {
      renderPhotos(photoStart + PHOTO_BATCH);
    } else if (current === 'genome') {
      renderGenome(genomeStart + 1);
    } else if (current === 'rna') {
      renderRNA(rnaStart + 2);
    } else if (current === 'protein') {
      renderProtein(proteinStart + 1, true);
    } else if (current === 'map') {
      loadShowcase(true);
    } else if (current === 'network') {
      renderNetwork(networkStart + 1);
    } else if (current === 'virome') {
      var shuffle = $('viro-shuffle');
      if (shuffle) shuffle.click();
    }
  }

  // ----------------------------------------------------------- data
  function loadShowcase(force) {
    fetch(SHOWCASE_URL + (force ? '?t=' + Date.now() : ''))
      .then(function (r) { if (!r.ok) throw new Error('HTTP ' + r.status); return r.json(); })
      .then(function (data) {
        // Lead with field photography, retaining all historical plates in rotation.
        const pool = data.featured || [];
        const lead = pool.filter(p => /Bugwood|EPPO|Plantwise/i.test(p.source)).slice(0, PHOTO_BATCH);
        data.featured = lead.concat(pool.filter(p => !lead.includes(p)));
        showcase = data;
        renderPhotos(photoStart);
        renderGenome(genomeStart);
        renderRNA(rnaStart);
        renderProteinLabels(proteinStart);
        renderNetwork(networkStart);
        if (current === 'map') renderMap();
        if (current === 'protein') renderProtein(proteinStart, true);
      })
      .catch(function () {
        var meta = $('hc-photo-meta');
        if (meta) meta.textContent = t('Showcase index unavailable', '展示索引暂不可用');
        setProteinNote(t('Showcase index unavailable', '展示索引暂不可用'), true);
      });
  }

  // ------------------------------------------------------------- init
  function init() {
    var root = $('home-showcase');
    if (!root) return;

    var tabs = root.querySelectorAll('.hc-tab');
    for (var i = 0; i < tabs.length; i++) {
      tabs[i].addEventListener('click', function () {
        markPageInteraction();
        showSlide(this.getAttribute('data-slide'));
      });
    }
    var refresh = $('hc-refresh');
    if (refresh) refresh.addEventListener('click', refreshCurrent);
    var prev = $('hc-prev'), next = $('hc-next');
    if (prev) prev.addEventListener('click', function () { markPageInteraction(); step(-1); });
    if (next) next.addEventListener('click', function () { markPageInteraction(); step(1); });

    // month strip: buttons, wheel-to-horizontal, manual-scroll pause
    var monthBox = $('hc-up-months');
    if (monthBox) {
      monthBox.addEventListener('scroll', updateMonthNav, { passive: true });
      monthBox.addEventListener('keydown', function (event) {
        if (event.key !== 'ArrowLeft' && event.key !== 'ArrowRight') return;
        event.preventDefault();
        scrollMonths(event.key === 'ArrowRight' ? 1 : -1);
      });
      new ResizeObserver(function () {
        var size = pageSize(monthBox);
        if (monthBox.clientWidth && Number(monthBox.dataset.size) !== size) {
          pageMonths(monthBox, monthIndex(monthBox));
        }
        updateMonthNav();
      }).observe(monthBox);
    }
    var upPrev = $('hc-up-prev'), upNext = $('hc-up-next');
    if (upPrev) upPrev.addEventListener('click', function () { scrollMonths(-1); });
    if (upNext) upNext.addEventListener('click', function () { scrollMonths(1); });

    // tab strip: vertical wheel scrolls the tabs horizontally
    var tabStrip = root.querySelector('.hc-tabs');
    if (tabStrip) {
      tabStrip.addEventListener('wheel', function (e) {
        if (e.deltaX || Math.abs(e.deltaY) <= Math.abs(e.deltaX)) return;
        if (tabStrip.scrollWidth - tabStrip.clientWidth > 2) {
          e.preventDefault();
          tabStrip.scrollLeft += e.deltaY;
        }
      }, { passive: false });
    }

    root.addEventListener('keydown', function (e) {
      if (e.key !== 'ArrowLeft' && e.key !== 'ArrowRight') return;
      if (e.target && e.target.tagName === 'INPUT') return;
      e.preventDefault();
      markPageInteraction();
      step(e.key === 'ArrowLeft' ? -1 : 1);
      var active = root.querySelector('.hc-tab.active');
      if (active) active.focus();
    });

    var body = root.querySelector('.hc-body');
    if (body) {
      body.addEventListener('mouseenter', function () { hoverPaused = true; });
      body.addEventListener('mouseleave', function () { hoverPaused = false; });
      body.addEventListener('focusin', function () { hoverPaused = true; });
      body.addEventListener('focusout', function () { hoverPaused = false; });

      var x0 = null, y0 = null, touchScroller = false;
      body.addEventListener('touchstart', function (e) {
        if (e.touches.length !== 1) return;
        x0 = e.touches[0].clientX; y0 = e.touches[0].clientY;
        var t = e.target;
        touchScroller = !!(t && t.closest && t.closest('.hc-up-scroll,.hc-up-ctrl,.hc-tabs'));
      }, { passive: true });
      body.addEventListener('touchend', function (e) {
        if (x0 == null || !e.changedTouches.length) return;
        var dx = e.changedTouches[0].clientX - x0;
        var dy = e.changedTouches[0].clientY - y0;
        x0 = y0 = null;
        if (touchScroller) { touchScroller = false; return; }
        if (Math.abs(dx) > 46 && Math.abs(dx) > Math.abs(dy) * 1.4) {
          markPageInteraction();
          step(dx < 0 ? 1 : -1);
        }
      }, { passive: true });
    }

    window.addEventListener('resize', function () {
      if (resizeTimer) clearTimeout(resizeTimer);
      resizeTimer = setTimeout(function () {
        if (viewer3d && viewer3d.resize) {
          try { viewer3d.resize(); viewer3d.render(); } catch (e) {}
        }
        updateMonthNav();
      }, 180);
    });

    root.addEventListener('touchstart', function () { markPageInteraction(); }, { passive: true });

    var netHost = $('hc-net-svg');
    if (netHost) {
      netHost.title = t('Drag to pan · scroll to zoom', '拖动平移 · 滚轮缩放');
      netPZ = attachPanZoom(netHost, 'svg', function () {
        stopTimer('network');
        markPageInteraction();
      });
    }

    var mapLink = $('hc-map-link');
    if (mapLink) {
      mapLink.title = t('Drag to pan · scroll to zoom', '拖动平移 · 滚轮缩放');
      mapPZ = attachPanZoom(mapLink, 'svg', markPageInteraction);
    }
    var genomeLink = $('hc-genome-link');
    if (genomeLink) {
      genomeLink.title = t('Drag to pan · scroll to zoom', '拖动平移 · 滚轮缩放');
      genomePZ = attachPanZoom(genomeLink, 'img', function () {
        stopTimer('genome');
        markPageInteraction();
      });
    }

    // custom country tooltip on the outbreak map (native <title> is too slow)
    var mapHost = $('hc-map-svg'), mapTip = $('hc-map-tip');
    if (mapHost && mapTip) {
      mapHost.addEventListener('mousemove', function (e) {
        if (e.buttons) { mapTip.hidden = true; return; }
        var el = e.target && e.target.closest ? e.target.closest('path,circle') : null;
        if (!el || !el.dataset || !el.dataset.name) { mapTip.hidden = true; return; }
        var wrap = mapLink.getBoundingClientRect();
        var count = el.dataset.count;
        mapTip.textContent = el.dataset.name
          + (count ? ' · ' + count + ' ' + t('alerts', '起警报') : '');
        mapTip.hidden = false;
        var tw = mapTip.offsetWidth, th = mapTip.offsetHeight;
        mapTip.style.left = Math.max(4, Math.min(wrap.width - tw - 4, e.clientX - wrap.left + 12)) + 'px';
        mapTip.style.top = Math.max(4, Math.min(wrap.height - th - 4, e.clientY - wrap.top + 12)) + 'px';
      });
      mapHost.addEventListener('mouseleave', function () { mapTip.hidden = true; });
    }

    loadStatus();
    loadShowcase();
    showSlide('photos');
    startPageTimer();

    // Keep runtime text in sync when the site language toggles.
    var before = window.PVDB_onLangChange;
    window.PVDB_onLangChange = function (L) {
      if (typeof before === 'function') { try { before(L); } catch (e) {} }
      if (statusData) renderStatus(statusData);
      if (showcase) {
        renderPhotos(photoStart);
        renderGenome(genomeStart);
        renderRNA(rnaStart);
        renderProteinLabels(proteinStart);
        renderNetwork(networkStart);
        if (current === 'map') renderMap();
      }
    };
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }
})();
