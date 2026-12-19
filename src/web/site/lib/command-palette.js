/* ============================================================
 * Plant Virus DB - command palette (Ctrl/Cmd+K)
 * ============================================================
 * cmdk-style quick launcher, re-created in vanilla JS (the
 * original library is React-only). Sources:
 *   (1) site modules from PVDB_nav.GROUPS (local, instant)
 *   (2) /api/v1/search over the global index (debounced/abortable)
 * Keyboard: arrows / Enter / Esc; focus restored on close.
 * Loaded lazily by site-nav.js; standalone use:
 *   <script src="/lib/command-palette.js"></script>
 *   PVDB_palette.open('tomato')
 * ============================================================ */
(function (global) {
  'use strict';
  if (global.PVDB_palette) return;

  var API = '/api/v1/search';
  var DEBOUNCE_MS = 350;
  var MIN_REMOTE = 2;
  var REMOTE_LIMIT = 8;

  var built = false, openState = false;
  var overlayEl, inputEl, listEl, statusEl;
  var items = [], activeIdx = -1, lastQ = null;
  var debounceTimer = null, abortCtrl = null, lastFocus = null;
  var moduleIndex = [];

  /* ---- styles ---- */
  function ensureStyle() {
    if (document.getElementById('pvdb-pal-style')) return;
    var st = document.createElement('style');
    st.id = 'pvdb-pal-style';
    st.textContent =
      '@keyframes pvdbPalIn{from{opacity:0;transform:translateY(-8px) scale(.98)}to{opacity:1}}' +
      '@keyframes pvdbPalSpin{to{transform:rotate(360deg)}}' +
      '.pvdb-pal-ov{position:fixed;inset:0;background:rgba(15,35,50,.45);z-index:10050;display:flex;justify-content:center;align-items:flex-start;padding:12vh 16px 16px}' +
      '.pvdb-pal-panel{width:min(640px,100%);max-height:70vh;background:#fff;border-radius:16px;box-shadow:0 24px 64px rgba(10,30,50,.35);display:flex;flex-direction:column;overflow:hidden;animation:pvdbPalIn .18s cubic-bezier(.21,1.02,.73,1)}' +
      '.pvdb-pal-head{display:flex;align-items:center;gap:10px;padding:14px 16px;border-bottom:1px solid #eef2f5}' +
      '.pvdb-pal-head svg{color:#2c6e49;flex-shrink:0}' +
      '.pvdb-pal-head input{flex:1;border:0;outline:0;font-size:15px;font-family:inherit;color:#243b53;background:transparent;min-width:0}' +
      '.pvdb-pal-head kbd{font-size:10.5px;color:#5d6b7a;background:#f0f3f5;border:1px solid #dde3e8;border-bottom-width:2px;border-radius:5px;padding:1px 6px;font-family:inherit}' +
      '.pvdb-pal-list{flex:1;overflow-y:auto;padding:8px}' +
      '.pvdb-pal-grp{font-size:10.5px;font-weight:700;color:#8a97a5;text-transform:uppercase;letter-spacing:.6px;padding:10px 10px 4px}' +
      '.pvdb-pal-item{display:flex;align-items:center;gap:10px;padding:9px 10px;border-radius:10px;cursor:pointer;font-size:13.5px;color:#243b53}' +
      '.pvdb-pal-item:hover{background:#f0f6fa}.pvdb-pal-item.on{box-shadow:inset 3px 0 #087268}.pvdb-pal-head:focus-within{box-shadow:inset 0 -2px #087268}' +
      '@media(min-width:1024px){.pvdb-pal-panel .pvdb-pal-list .pi-lb{font-size:14px;white-space:normal;overflow-wrap:anywhere}.pvdb-pal-item .pi-sub{font-size:12px;color:#536a7c}.pvdb-pal-foot{font-size:12px;color:#465f72}}' +
      '.pvdb-pal-item.on{background:#eaf5ee;color:#1f5b3d}' +
      '.pvdb-pal-item .pi-ic{width:26px;height:26px;border-radius:8px;background:#f0f4f2;color:#2c6e49;display:flex;align-items:center;justify-content:center;flex-shrink:0;font-size:14px}' +
      '.pvdb-pal-item.on .pi-ic{background:#d8ecdf}' +
      '.pvdb-pal-item .pi-main{flex:1;min-width:0}' +
      '.pvdb-pal-item .pi-lb{font-weight:600;line-height:1.35;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}' +
      '.pvdb-pal-item .pi-sub{font-size:11px;color:#7b8a99;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;margin-top:1px}' +
      '.pvdb-pal-item .pi-badge{flex-shrink:0;font-size:10px;font-weight:700;letter-spacing:.3px;padding:2px 8px;border-radius:999px;background:#eef2f5;color:#5d6b7a;text-transform:uppercase}' +
      '.pvdb-pal-item.on .pi-badge{background:#d8ecdf;color:#2c6e49}' +
      '.pvdb-pal-foot{display:flex;align-items:center;gap:14px;padding:9px 16px;border-top:1px solid #eef2f5;font-size:11px;color:#8a97a5}' +
      '.pvdb-pal-foot .pvdb-pal-status{margin-left:auto}' +
      '.pvdb-pal-spin{width:13px;height:13px;border:2px solid #d8ecdf;border-top-color:#2c6e49;border-radius:50%;display:inline-block;animation:pvdbPalSpin .8s linear infinite}' +
      '@media (max-width:640px){.pvdb-pal-ov{padding:6vh 10px 10px}.pvdb-pal-panel{max-height:82vh}}';
    document.head.appendChild(st);
  }

  function isAdmin() {
    if (window.PVDB_mode && typeof window.PVDB_mode.isAdmin === 'function') {
      return window.PVDB_mode.isAdmin() === true;
    }
    return document.documentElement.getAttribute('data-pvdb-admin') === '1';
  }

  /* ---- module index from PVDB_nav (flattened) ---- */
  function buildModuleIndex() {
    if (moduleIndex.length) return;
    var nav = global.PVDB_nav;
    var groups = nav && nav.GROUPS ? nav.GROUPS.slice() : [];
    if (nav && nav.ADMIN_GROUP && isAdmin()) groups.push(nav.ADMIN_GROUP);
    var flat = nav && nav.FLAT ? nav.FLAT : [];
    if (!groups.length) {
      groups = [
        { t: 'Site', items: [
          { t: 'Home', h: '/' },
          { t: 'Reference', h: '/reference/' },
          { t: 'Virus Explorer', h: '/explore/' },
          { t: 'Primers', h: '/primers/' },
          { t: 'Help', h: '/help/' }
        ] }
      ];
    }
    var g, k, s;
    for (g = 0; g < groups.length; g++) {
      var gLabel = groups[g].t;
      var gItems = groups[g].items || [];
      for (k = 0; k < gItems.length; k++) {
        if (gItems[k].sec || !gItems[k].h) continue;
        moduleIndex.push({ label: gItems[k].t, href: gItems[k].h, group: gLabel, parent: '', admin: !!gItems[k].admin });
        if (gItems[k].sub) {
          for (s = 0; s < gItems[k].sub.length; s++) {
            moduleIndex.push({ label: gItems[k].sub[s].t, href: gItems[k].sub[s].h, group: gLabel, parent: gItems[k].t, admin: !!(gItems[k].sub[s].admin || gItems[k].admin) });
          }
        }
      }
    }
    for (k = 0; k < flat.length; k++) {
      moduleIndex.push({ label: flat[k].t, href: flat[k].h, group: 'Methods', parent: '' });
    }
  }

  document.addEventListener('pvdb:modechange', function () {
    moduleIndex.length = 0;
  });

  function normStr(s) {
    return String(s || '').toLowerCase().replace(/[^a-z0-9\u4e00-\u9fff]+/g, ' ').trim();
  }

  function scoreModule(mod, q) {
    var lb = mod._n || (mod._n = normStr(mod.label));
    var nq = normStr(q);
    if (!nq) return 1;
    if (lb === nq) return 100;
    if (lb.indexOf(nq) === 0) return 80;
    var idx = lb.indexOf(nq);
    if (idx > 0) return 60 - Math.min(30, idx);
    var li = 0, ok = true, i;
    for (i = 0; i < nq.length; i++) {
      li = lb.indexOf(nq.charAt(i), li);
      if (li === -1) { ok = false; break; }
      li++;
    }
    if (ok) return 40 - Math.min(20, nq.length);
    if (normStr((mod.parent || '') + ' ' + (mod.group || '')).indexOf(nq) >= 0) return 30;
    return 0;
  }

  /* ---- Job ID detection (opens Task Center job lookup) ---- */
  function detectJobId(q) {
    var raw = String(q || '').trim();
    if (!raw) return '';
    var m = /^job[:：]?\s*([A-Za-z0-9][A-Za-z0-9_-]{5,})$/i.exec(raw);
    if (m) return m[1];
    if (/^[A-Za-z0-9][A-Za-z0-9_-]{7,}$/.test(raw) && /[_-]/.test(raw) && /\d/.test(raw)) {
      return raw;
    }
    return '';
  }

  function makeJobItem(id) {
    var href = '/task-center/?jobID=' + encodeURIComponent(id);
    return {
      label: 'Open Job ID: ' + id,
      sub: 'Task Center job lookup',
      type: 'JOB',
      badge: 'JOB',
      group: 'Job lookup',
      href: href,
      remote: false
    };
  }

  /* ---- remote search ---- */
  function remoteSearch(q, onDone) {
    if (abortCtrl) abortCtrl.abort();
    abortCtrl = new AbortController();
    var mine = abortCtrl;
    fetch(API + '?q=' + encodeURIComponent(q) + '&limit=' + REMOTE_LIMIT, { signal: mine.signal })
      .then(function (r) {
        if (!r.ok) throw new Error('http ' + r.status);
        return r.json();
      })
      .then(function (d) {
        if (mine.signal.aborted) return;
        onDone(d && d.data ? d.data : []);
      })
      .catch(function () {
        if (mine.signal.aborted) return;
        onDone(null);
      });
  }

  var TYPE_LABEL = {
    virus: 'Virus', isolate: 'Isolate', family: 'Family', structure: 'Structure',
    primer: 'Primer', paper: 'Paper', gene: 'Gene', photo: 'Photo',
    compound: 'Compound', host: 'Host', pamir: 'miRNA', module: 'Module'
  };

  function esc(s) {
    return s.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
  }

  /* ---- DOM ---- */
  function buildDom() {
    if (built) return;
    built = true;
    ensureStyle();
    overlayEl = document.createElement('div');
    overlayEl.className = 'pvdb-pal-ov';
    overlayEl.innerHTML =
      '<div class="pvdb-pal-panel" role="dialog" aria-modal="true" aria-label="Site search">' +
      '<div class="pvdb-pal-head">' +
      '<svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" aria-hidden="true"><circle cx="11" cy="11" r="7"/><path d="M16.5 16.5 21 21"/></svg>' +
      '<input type="text" role="combobox" aria-expanded="true" aria-autocomplete="list" aria-controls="pvdp-options" placeholder="Search modules, viruses, genes, papers..." autocomplete="off" spellcheck="false" aria-label="Search query">' +
      '<kbd>esc</kbd></div>' +
      '<div id="pvdp-options" class="pvdb-pal-list" role="listbox" aria-label="Results"></div>' +
      '<div class="pvdb-pal-foot"><span>&uarr;&darr; navigate &middot; &#8629; open &middot; esc close</span>' +
      '<span class="pvdb-pal-status" role="status"></span></div>' +
      '</div>';
    inputEl = overlayEl.querySelector('input');
    listEl = overlayEl.querySelector('.pvdb-pal-list');
    statusEl = overlayEl.querySelector('.pvdb-pal-status');
    bindEvents();
  }

  function renderItems() {
    var html = [], g = null, i, it;
    for (i = 0; i < items.length; i++) {
      it = items[i];
      if (it.group !== g) {
        g = it.group;
        html.push('<div class="pvdb-pal-grp">' + esc(g) + '</div>');
      }
      var badgeText = it.badge || (it.type ? (TYPE_LABEL[it.type] || it.type) : '');
      var badge = badgeText ? '<span class="pi-badge">' + esc(badgeText) + '</span>' : '';
      var sub = it.sub ? '<div class="pi-sub">' + esc(it.sub) + '</div>' : '';
      var icon = it.remote
        ? '<span class="pi-ic"><svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><path d="M12 3v18M5 10l7-7 7 7"/></svg></span>'
        : '<span class="pi-ic"><svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><path d="M9 6l6 6-6 6"/></svg></span>';
      html.push('<div class="pvdb-pal-item" id="pvdp-option-' + i + '" role="option" aria-selected="false" data-idx="' + i + '">' + icon +
        '<div class="pi-main"><div class="pi-lb">' + esc(it.label) + '</div>' + sub + '</div>' +
        badge + '</div>');
    }
    if (!items.length) {
      html.push('<div class="pvdb-pal-grp" style="padding-top:18px">No results</div>');
    }
    listEl.innerHTML = html.join('');
    listEl.scrollTop = 0;
    inputEl.removeAttribute('aria-activedescendant');
    activeIdx = -1;
  }

  function setActive(idx, scroll) {
    var rows = listEl.querySelectorAll('.pvdb-pal-item');
    if (!rows.length) return;
    if (activeIdx >= 0 && rows[activeIdx]) {
      rows[activeIdx].classList.remove('on');
      rows[activeIdx].setAttribute('aria-selected', 'false');
    }
    activeIdx = Math.max(0, Math.min(rows.length - 1, idx));
    rows[activeIdx].classList.add('on');
    rows[activeIdx].setAttribute('aria-selected', 'true');
    inputEl.setAttribute('aria-activedescendant', rows[activeIdx].id);
    if (scroll !== false) rows[activeIdx].scrollIntoView({ block: 'nearest' });
  }

  function runSearch() {
    var q = inputEl.value.trim();
    var key = 'q:' + q.toLowerCase();
    if (key === lastQ) return;
    lastQ = key;
    if (abortCtrl) abortCtrl.abort();
    items = [];
    var jobId = detectJobId(q);
    if (jobId) items.push(makeJobItem(jobId));
    var scored = [];
    var i, s;
    for (i = 0; i < moduleIndex.length; i++) {
      if (moduleIndex[i].admin && !isAdmin()) continue;
      s = scoreModule(moduleIndex[i], q || '');
      if (s > 0) scored.push([s, moduleIndex[i]]);
    }
    scored.sort(function (a, b) { return b[0] - a[0]; });
    for (i = 0; i < scored.length && i < 6; i++) items.push(scored[i][1]);
    /* tag local rows so rendering can pick the right icon */
    for (i = 0; i < items.length; i++) items[i].remote = false;
    renderItems();
    if (!q || jobId || q.length < MIN_REMOTE) setActive(0, false);
    if (q.length >= MIN_REMOTE) {
      statusEl.innerHTML = '<span class="pvdb-pal-spin"></span>';
      clearTimeout(debounceTimer);
      debounceTimer = setTimeout(function () {
        remoteSearch(q, function (recs) {
          if (!openState || lastQ !== key) return;
          statusEl.innerHTML = '';
          if (recs === null) {
            statusEl.textContent = 'search unavailable';
            if (activeIdx < 0 && items.length === 1) setActive(0, false);
            return;
          }
          var mapped = [], j;
          for (j = 0; j < recs.length; j++) {
            var rec = recs[j];
            mapped.push({
              remote: true,
              label: rec.n || 'record',
              sub: rec.s || '',
              type: rec.t || '',
              group: 'Global index',
              href: rec.u || ''
            });
          }
          var selected = activeIdx;
          items = items.concat(mapped);
          renderItems();
          // Preserve deliberate keyboard selection. Never guess between multiple records.
          var exact = items.filter(function (it) { return it.label.toLowerCase() === q.toLowerCase(); });
          if (selected >= 0) setActive(selected, true);
          else if (items.length === 1) setActive(0, false);
          else if (exact.length === 1 && !items.some(function (it) { return it.remote && it !== exact[0]; })) setActive(items.indexOf(exact[0]), false);
          else if (items.length > 1) statusEl.textContent = /^zh/i.test(document.documentElement.lang) ? '请选择一项' : 'Select a result';
        });
      }, DEBOUNCE_MS);
    } else {
      clearTimeout(debounceTimer);
      if (abortCtrl) abortCtrl.abort();
      statusEl.innerHTML = '';
    }
  }

  function choose(idx) {
    var it = items[idx];
    if (!it || !it.href) return;
    closePalette();
    location.href = it.href;
  }

  function onKey(e) {
    if (e.isComposing || e.keyCode === 229) return;
    if (e.key === 'PageDown' || e.key === 'PageUp') {
      e.preventDefault();
      var row = listEl.querySelector('.pvdb-pal-item');
      var step = Math.max(1, Math.floor(listEl.clientHeight / (row ? row.offsetHeight : 48)) - 1);
      setActive(Math.max(0,activeIdx) + (e.key === 'PageDown' ? step : -step));
    }
    else if (e.key === 'ArrowDown') { e.preventDefault(); setActive(activeIdx + 1); }
    else if (e.key === 'ArrowUp') { e.preventDefault(); setActive(activeIdx < 0 ? items.length - 1 : activeIdx - 1); }
    else if (e.key === 'Enter') { e.preventDefault(); choose(activeIdx); }
    else if (e.key === 'Escape') { e.preventDefault(); closePalette(); }
  }

  function bindEvents() {
    overlayEl.addEventListener('mousedown', function (e) {
      if (e.target === overlayEl) closePalette();
    });
    inputEl.addEventListener('input', runSearch);
    inputEl.addEventListener('keydown', onKey);
    listEl.addEventListener('click', function (e) {
      var row = e.target.closest('.pvdb-pal-item');
      if (row) choose(parseInt(row.getAttribute('data-idx'), 10));
    });
    overlayEl.addEventListener('keydown', function (e) {
      if (e.key === 'Tab') { e.preventDefault(); inputEl.focus(); }
    });
  }

  function openPalette(prefill) {
    buildModuleIndex();
    buildDom();
    if (openState) return;
    openState = true;
    lastFocus = document.activeElement;
    document.documentElement.style.overflow = 'hidden';
    document.body.appendChild(overlayEl);
    lastQ = null;
    var chinese = /^zh/i.test(document.documentElement.lang);
    inputEl.placeholder = chinese ? '搜索模块、病毒、基因、文献…' : 'Search modules, viruses, genes or papers…';
    inputEl.setAttribute('aria-label', chinese ? '站内搜索' : 'Search PVDP');
    overlayEl.querySelector('.pvdb-pal-foot span').textContent = chinese ? '↑↓ 选择 · 翻页键跳转 · 回车打开 · Esc 关闭' : '↑↓ Select · PgUp/PgDn Jump · Enter Open · Esc Close';
    inputEl.value = prefill || '';
    runSearch();
    inputEl.focus();
  }

  function closePalette() {
    if (!openState) return;
    openState = false;
    clearTimeout(debounceTimer);
    if (abortCtrl) abortCtrl.abort();
    document.documentElement.style.overflow = '';
    if (overlayEl.parentNode) overlayEl.parentNode.removeChild(overlayEl);
    if (lastFocus && lastFocus.focus) {
      try { lastFocus.focus(); } catch (e2) { /* detached */ }
    }
  }

  var api = {
    open: function (q) { openPalette(q); },
    close: closePalette,
    toggle: function (q) { if (openState) closePalette(); else openPalette(q); },
    isOpen: function () { return openState; },
    detectJobId: detectJobId
  };
  global.PVDB_palette = api;

  global.addEventListener('keydown', function (e) {
    if (!e.defaultPrevented && !e.repeat && !e.isComposing && (e.ctrlKey || e.metaKey) && (e.key === 'k' || e.key === 'K')) {
      e.preventDefault();
      api.toggle();
    }
  });
})(typeof window !== 'undefined' ? window : this);
