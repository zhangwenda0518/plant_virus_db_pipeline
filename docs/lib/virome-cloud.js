/* ============================================================
 * Plant Virus DB — homepage virome cloud
 * ============================================================
 * Reads /data/virome_cloud.json (scripts/build_virome_cloud.py),
 * lays the terms out as a clickable word cloud and connects each
 * term to (a) an inline detail card and (b) the site-wide search
 * box (#gsq), so a cloud click is also a search entry point.
 *
 * Deliberately dependency-free: the layout is a simple Archimedean
 * spiral with bounding-box collision checks, re-run on resize.
 * ============================================================ */
(function () {
  'use strict';

  var DATA = null;
  var loading = false;
  var selected = null;
  var seed = 0.0;
  var active = { virus: true, family: true, host: true, vector: true };

  var LIMIT = { virus: 46, family: 20, host: 20, vector: 16 };

  var TYPE_LABEL = {
    virus: ['Viruses', '病毒'],
    family: ['Families', '病毒科'],
    host: ['Hosts', '宿主科'],
    vector: ['Vectors', '传毒媒介']
  };
  var TYPE_ACTION = {
    virus: ['Open Explorer profile + AI summary', '打开 Explorer 档案 + AI 摘要'],
    term: ['Open', '打开'],
    family: ['Open phylogeny', '打开系统发育'],
    host: ['Open EVE host view', '打开 EVE 宿主视图'],
    vector: ['Open vector–host relations', '打开媒介-宿主关系']
  };

  function el(tag, cls, text) {
    var n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text !== undefined) n.textContent = text;
    return n;
  }

  function fmt(n) {
    return (typeof n === 'number' && isFinite(n)) ? n.toLocaleString() : '';
  }

  function lang() {
    try {
      if (window.PVDB_i18n && PVDB_i18n.lang) return PVDB_i18n.lang();
      return localStorage.getItem('pvdb_lang') || 'en';
    } catch (e) { return 'en'; }
  }

  function t(en, zh) { return lang() === 'zh' ? zh : en; }

  function typeLabel(type) {
    var p = TYPE_LABEL[type] || [type, type];
    return lang() === 'zh' ? p[1] : p[0];
  }

  function actionLabel(type) {
    var p = TYPE_ACTION[type] || ['Open', '打开'];
    return lang() === 'zh' ? p[1] : p[0];
  }

  function searchTerm(q) {
    var input = document.getElementById('gsq');
    if (!input) return;
    input.value = q;
    try { input.dispatchEvent(new Event('input', { bubbles: true })); } catch (e) {}
    try { input.focus({ preventScroll: true }); } catch (e) { input.focus(); }
    try { input.scrollIntoView({ behavior: 'smooth', block: 'center' }); } catch (e) {}
  }

  // ---------------------------------------------------------------- layout
  function overlaps(x, y, w, h, placed) {
    var pad = 6;
    for (var i = 0; i < placed.length; i++) {
      var p = placed[i];
      if (x < p.x + p.w + pad && x + w + pad > p.x &&
          y < p.y + p.h + pad && y + h + pad > p.y) return true;
    }
    return false;
  }

  function place(w, h, W, H, placed) {
    var cx = W / 2, cy = H / 2;
    var angle = seed;
    var radius = 0;
    for (var i = 0; i < 3600; i++) {
      var x = cx + Math.cos(angle) * radius * 1.12 - w / 2;
      var y = cy + Math.sin(angle) * radius * 0.60 - h / 2;
      if (x >= 5 && y >= 5 && x + w <= W - 5 && y + h <= H - 5 &&
          !overlaps(x, y, w, h, placed)) {
        return { x: x, y: y };
      }
      angle += 0.17;
      radius += 0.34;
    }
    return null;
  }

  function sizeFor(term, loW, hiW) {
    var span = Math.log(hiW + 1) - Math.log(loW + 1);
    var ratio = span > 0 ? (Math.log(term.w + 1) - Math.log(loW + 1)) / span : 0.5;
    ratio = Math.max(0, Math.min(1, ratio));
    var lo = term.t === 'virus' ? 12 : 10;
    var hi = term.t === 'virus' ? 27 : 18.5;
    return Math.round((lo + ratio * (hi - lo)) * 10) / 10;
  }

  function layout() {
    var box = document.getElementById('virome-cloud');
    if (!box || !DATA) return;
    var W = box.clientWidth || 0;
    var H = box.clientHeight || 0;
    if (W < 80 || H < 80) return;

    // 2026-12-07: the cloud now sits in a ~220px-tall homepage carousel slide
    // instead of a 330px card. Fewer terms + slightly smaller type keep the
    // layout from clipping at the panel edges.
    var compact = H < 250 || W < 560;
    var limits = compact
      ? { virus: 30, family: 13, host: 13, vector: 9 }
      : LIMIT;
    var fontScale = compact ? 0.9 : 1;
    // Full-size cloud pans ±5% of the box; in the narrow carousel slide that
    // clips edge terms against overflow:hidden, so keep only the per-term float.
    box.classList.toggle('compact', compact);

    while (box.firstChild) box.removeChild(box.firstChild);

    // All terms live in one panning layer so the whole cloud can drift
    // slowly (CSS .viro-layer) without touching per-term positioning.
    var layer = el('div', 'viro-layer');
    box.appendChild(layer);

    var groups = {};
    (DATA.terms || []).forEach(function (term) {
      if (!active[term.t]) return;
      (groups[term.t] = groups[term.t] || []).push(term);
    });
    Object.keys(groups).forEach(function (type) {
      groups[type].sort(function (a, b) { return b.w - a.w || a.n.localeCompare(b.n); });
      groups[type] = groups[type].slice(0, limits[type] || 60);
    });

    var placed = [];
    var pending = [];
    var order = ['virus', 'family', 'host', 'vector'];
    var scales = {};
    order.forEach(function (type) {
      var list = groups[type];
      if (list && list.length) {
        scales[type] = { lo: list[list.length - 1].w, hi: list[0].w };
      }
    });
    // 2 viruses : 1 family : 1 host : 1 vector per round — viruses stay the
    // focus; families/hosts/vectors each keep a slot so none gets crowded out.
    var ordered = [];
    var vi = 0, fi = 0, hi = 0, gi = 0;
    var vlist = groups.virus || [], flist = groups.family || [],
        hlist = groups.host || [], glist = groups.vector || [];
    while (vi < vlist.length || fi < flist.length || hi < hlist.length || gi < glist.length) {
      for (var r = 0; r < 2 && vi < vlist.length; r++) ordered.push(vlist[vi++]);
      if (fi < flist.length) ordered.push(flist[fi++]);
      if (hi < hlist.length) ordered.push(hlist[hi++]);
      if (gi < glist.length) ordered.push(glist[gi++]);
    }
    ordered.forEach(function (term) {
      var sc = scales[term.t];
      if (!sc) return;
      var probe = el('button', 'viro-term ' + term.t, term.n);
      probe.type = 'button';
      probe.style.fontSize = (Math.round(sizeFor(term, sc.lo, sc.hi) * fontScale * 10) / 10) + 'px';
      layer.appendChild(probe);
      var w = probe.offsetWidth;
      var h = probe.offsetHeight;
      var pos = place(w, h, W, H, placed);
      if (!pos) { layer.removeChild(probe); return; }
      probe.style.left = pos.x + 'px';
      probe.style.top = pos.y + 'px';
      probe.style.setProperty('--fd', (6 + Math.random() * 4).toFixed(2) + 's');
      probe.style.setProperty('--fdel', (-Math.random() * 9).toFixed(2) + 's');
      probe.title = term.s || term.n;
      probe.setAttribute('data-term', term.n);
      probe.setAttribute('aria-label',
        term.n + ' — ' + typeLabel(term.t) + (term.w ? ' — ' + fmt(term.w) : ''));
      probe.addEventListener('click', function () { select(term, probe); });
      placed.push({ x: pos.x, y: pos.y, w: w, h: h });
      pending.push({ node: probe, index: pending.length });
    });

    pending.forEach(function (item) {
      setTimeout(function () {
        if (item.node.parentNode) item.node.classList.add('placed');
      }, Math.min(420, item.index * 9));
    });

    if (!placed.length) {
      var empty = el('div', 'viro-empty', t('No terms in this view.', '当前视图没有可显示的词。'));
      box.appendChild(empty);
    } else if (selected) {
      var nodes = box.querySelectorAll('.viro-term');
      for (var j = 0; j < nodes.length; j++) {
        if (nodes[j].getAttribute('data-term') === selected.n) {
          nodes[j].classList.add('sel');
          break;
        }
      }
    }
  }

  // ---------------------------------------------------------------- detail
  function clearSelection() {
    var prev = document.querySelectorAll('.viro-term.sel');
    for (var i = 0; i < prev.length; i++) prev[i].classList.remove('sel');
  }

  function chip(text, href) {
    var a = el('a', 'viro-chip', text);
    a.href = href;
    if (href.charAt(0) === '/') { a.target = '_self'; }
    return a;
  }

  function select(term, node) {
    selected = term;
    clearSelection();
    if (node) node.classList.add('sel');

    var box = document.getElementById('viro-detail');
    if (!box) return;
    while (box.firstChild) box.removeChild(box.firstChild);
    box.hidden = false;

    var head = el('div', 'viro-dtitle');
    head.appendChild(el('b', null, term.n));
    head.appendChild(el('span', 'viro-tag', typeLabel(term.t)));
    box.appendChild(head);
    if (term.s) box.appendChild(el('div', 'viro-dsub', term.s));

    if (term.t === 'virus' && term.c) {
      var chips = el('div', 'viro-chips');
      var c = term.c, x = term.x || {};
      if (c.full) chips.appendChild(chip(fmt(c.full) + t(' seqs', ' 条序列'), term.u));
      if (c.ref) chips.appendChild(chip(fmt(c.ref) + t(' refs', ' 条参考'), term.u));
      if (c.primers) chips.appendChild(chip(fmt(c.primers) + t(' primers', ' 对引物'), x.primers || '/primers/'));
      if (c.structures) chips.appendChild(chip(fmt(c.structures) + t(' structures', ' 个结构'), '/structures3d/atlas/'));
      if (c.photos) chips.appendChild(chip(fmt(c.photos) + t(' photos', ' 张照片'), '/photos/?q=' + encodeURIComponent(term.n)));
      if (c.papers) chips.appendChild(chip(fmt(c.papers) + t(' papers', ' 篇文献'), '/literature/?search=' + encodeURIComponent(term.n)));
      if (chips.childNodes.length) box.appendChild(chips);
    }
    if (term.t === 'vector') {
      var gchips = el('div', 'viro-chips');
      gchips.appendChild(chip(fmt(term.w) + t(' viruses transmitted', ' 种病毒经它传播'), term.u));
      if (gchips.childNodes.length) box.appendChild(gchips);
    }

    var acts = el('div', 'viro-acts');
    var go = el('a', 'viro-act primary', actionLabel(term.t) + ' →');
    go.href = term.u;
    acts.appendChild(go);

    var search = el('button', 'viro-act', t('Search all records', '检索全部记录'));
    search.type = 'button';
    search.addEventListener('click', function () { searchTerm(term.n); });
    acts.appendChild(search);
    box.appendChild(acts);

    try { box.scrollIntoView({ behavior: 'smooth', block: 'nearest' }); } catch (e) {}
  }

  // ------------------------------------------------------------------ load
  function ensureDetail() {
    var box = document.getElementById('viro-detail');
    if (box && !selected) box.hidden = true;
  }

  function load() {
    if (DATA || loading) { if (DATA) layout(); return; }
    loading = true;
    fetch('/data/virome_cloud.json?ts=' + Date.now())
      .then(function (r) { if (!r.ok) throw new Error('HTTP ' + r.status); return r.json(); })
      .then(function (d) {
        DATA = d;
        loading = false;
        layout();
        ensureDetail();
      })
      .catch(function () {
        loading = false;
        var box = document.getElementById('virome-cloud');
        if (box) {
          while (box.firstChild) box.removeChild(box.firstChild);
          box.appendChild(el('div', 'viro-empty',
            t('Virome cloud data is unavailable.', '病毒全景数据暂不可用。')));
        }
      });
  }

  function labels() {
    var togs = document.querySelectorAll('.viro-tog');
    for (var i = 0; i < togs.length; i++) {
      var inp = togs[i].querySelector('input');
      var span = togs[i].querySelector('span[data-i18n-label]');
      if (inp && span) span.textContent = typeLabel(inp.getAttribute('data-vtype'));
    }
    var sh = document.getElementById('viro-shuffle');
    if (sh) sh.title = t('Reshuffle the cloud', '重新排布词云');
    if (selected) select(selected, document.querySelector('.viro-term.sel'));
  }

  function init() {
    var box = document.getElementById('virome-cloud');
    if (!box) return;

    var togs = document.querySelectorAll('.viro-tog input[data-vtype]');
    for (var i = 0; i < togs.length; i++) {
      togs[i].addEventListener('change', function () {
        active[this.getAttribute('data-vtype')] = this.checked;
        selected = null;
        ensureDetail();
        layout();
      });
    }

    var sh = document.getElementById('viro-shuffle');
    if (sh) sh.addEventListener('click', function () {
      seed += 0.9;
      layout();
    });

    var rid = null;
    function relayout() {
      if (rid) clearTimeout(rid);
      rid = setTimeout(layout, 160);
    }
    window.addEventListener('resize', relayout);
    if (window.ResizeObserver) {
      try { new ResizeObserver(relayout).observe(box); } catch (e) {}
    }

    var before = window.PVDB_onLangChange;
    window.PVDB_onLangChange = function (L) {
      if (typeof before === 'function') { try { before(L); } catch (e) {} }
      labels();
    };

    load();
    setTimeout(layout, 400);
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }
})();
