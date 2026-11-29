/* ============================================================
 * Plant Virus DB - site-wide icon helper (Bootstrap Icons)
 * ============================================================
 * The site already vendors Bootstrap Icons (bootstrap-icons.css +
 * fonts/bootstrap-icons.woff2, 1996 glyphs). This thin wrapper
 * gives pages a declarative way to drop icons in:
 *
 *   <link rel="stylesheet" href="/lib/bootstrap-icons.css">
 *   [data-icon] elements are auto-mounted on DOMContentLoaded;
 *   call PVDB_icon.mount(rootEl) again after dynamic DOM updates.
 *
 *   <span data-icon="search"></span>
 *   PVDB_icon.get('box-arrow-up-right');  -> HTML string
 *   PVDB_icon.mount(document);            -> re-scan
 * Glyph reference: https://icons.getbootstrap.com/
 * ============================================================ */
(function (global) {
  'use strict';
  if (global.PVDB_icon) return;

  function esc(s) {
    return s.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
  }

  function get(name, extraCls) {
    var safe = String(name).replace(/[^a-z0-9-]/g, '');
    return '<i class="bi bi-' + safe + ' pvdb-ic' + (extraCls ? ' ' + extraCls : '') +
      '" aria-hidden="true" focusable="false"></i>';
  }

  function mount(root) {
    root = root || document;
    var els = root.querySelectorAll('[data-icon]');
    for (var i = 0; i < els.length; i++) {
      var el = els[i];
      if (el.dataset.iconDone) continue;
      var nm = el.getAttribute('data-icon');
      el.dataset.iconDone = '1';
      var label = el.textContent;
      el.innerHTML = get(nm) + (label ? '<span class="pvdb-ic-txt">' + esc(label) + '</span>' : '');
      el.classList.add('pvdb-ic-host');
    }
  }

  function ensureStyle() {
    if (document.getElementById('pvdb-icons-style')) return;
    var st = document.createElement('style');
    st.id = 'pvdb-icons-style';
    st.textContent = '.pvdb-ic{font-size:1em;line-height:1;vertical-align:-0.125em;display:inline-block}' +
      '.pvdb-ic-host{display:inline-flex;align-items:center;gap:6px}';
    document.head.appendChild(st);
  }

  global.PVDB_icon = { get: get, mount: mount };

  /* auto-mount on DOM ready (inside the IIFE: needs get/mount in scope) */
  function boot() { ensureStyle(); mount(document); }
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', boot);
  } else {
    boot();
  }
})(typeof window !== 'undefined' ? window : this);

if (typeof document !== 'undefined' && document.addEventListener) {
  var boot = function () { ensureStyle(); mount(document); };
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', boot);
  } else {
    boot();
  }
}
