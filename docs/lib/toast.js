/* ============================================================
 * Plant Virus DB - Stack notifications (Sonner-style, vanilla JS)
 * ============================================================
 * Sonner is a React-only stacked-toast library. This module re-
 * creates its core experience with ~200 lines of vanilla JS so
 * the zero-build static pages can use it:
 *   - bottom-right stacked toasts (collapsed shows 6px edge,
 *     hovering the stack fans it out - Sonner's signature move)
 *   - status icons (success / error / info / warning / loading)
 *   - hovering pauses the auto-dismiss timer; click x to close
 *   - promise tracking: loading toast is replaced in place
 *   - narrow screens switch to bottom-center full-width
 *
 * Usage (include once per page):
 *   <script src="/lib/toast.js"></script>
 *   PVDB.toast.success('Saved');
 *   PVDB.toast.error('Failed', {description:'...', action:{label:'Retry',onClick:fn}});
 *   PVDB.toast.info('...');  PVDB.toast.warning('...');
 *   var h = PVDB.toast.loading('Submitting...');
 *   PVDB.toast.promise(fetch(url), {loading:'...', success:'Done', error:'Failed'});
 *   PVDB.toast.dismiss(id);
 * opts: {description, duration (ms, 0 = sticky), action:{label,onClick}}
 * ============================================================ */
(function (global) {
  'use strict';
  if (global.PVDB && global.PVDB.toast) return;

  var LIMIT = 6;                 // max on-screen toasts (oldest dropped)
  var DEFAULT_MS = 4200;
  var ERROR_MS = 6500;

  /* ---- status icons: simple hand-built geometry (24x24 stroke) ---- */
  var ICONS = {
    'circle-check': '<circle cx="12" cy="12" r="9"/><path d="M8.5 12.5l2.5 2.5 4.5-4.5"/>',
    'alert-triangle': '<path d="M12 3.5 3.5 19h17z"/><path d="M12 9.5v4.5"/><path d="M12 16.5h.01"/>',
    'info-circle': '<circle cx="12" cy="12" r="9"/><path d="M12 8.5h.01"/><path d="M12 11v5"/>',
    'loader': '<circle cx="12" cy="12" r="9" opacity=".25"/><path d="M21 12a9 9 0 0 0-9-9"/>',
    'x': '<path d="M18 6l-6 6l6 6"/><path d="M6 6l6 6l-6 6"/>'
  };

  /* ---- kind -> icon / theme color / aria role (site palette) ---- */
  var KIND = {
    success: { icon: 'circle-check',   color: '#2c6e49', role: 'status' },
    error:   { icon: 'alert-triangle', color: '#c0392b', role: 'alert' },
    info:    { icon: 'info-circle',    color: '#1a5276', role: 'status' },
    warning: { icon: 'alert-triangle', color: '#b06000', role: 'alert' },
    loading: { icon: 'loader',         color: '#67707d', role: 'status' }
  };

  var box = null;
  var seq = 0;

  /* ---- inject stylesheet once ---- */
  function ensureStyle() {
    if (document.getElementById('pvdb-toast-style')) return;
    var st = document.createElement('style');
    st.id = 'pvdb-toast-style';
    st.textContent = [
      '#pvdb-toaster{position:fixed;right:20px;bottom:20px;display:flex;flex-direction:column;align-items:flex-end;gap:0;z-index:11000;pointer-events:none}',
      '#pvdb-toaster .pvdb-toast{pointer-events:auto;position:relative;width:min(380px,calc(100vw - 48px));background:#fff;border:1px solid #e3e8ee;border-radius:14px;box-shadow:0 10px 30px rgba(10,30,50,.16);padding:12px 14px;display:flex;gap:10px;align-items:flex-start;margin-bottom:10px;transition:transform .25s cubic-bezier(.21,1.02,.73,1),opacity .2s ease,margin-bottom .25s ease}',
      /* collapsed stack: every toast except the last hides its body behind the previous one, showing a 6px edge */
      '#pvdb-toaster:not(:hover):not(:focus-within) .pvdb-toast:not(:last-child){margin-bottom:-68px;transform:scale(.96);opacity:.85;pointer-events:none}',
      '#pvdb-toaster:hover .pvdb-toast,#pvdb-toaster:focus-within .pvdb-toast{margin-bottom:10px;transform:none;opacity:1;pointer-events:auto}',
      '#pvdb-toaster .pvdb-toast.enter{animation:pvdb-toast-in .28s cubic-bezier(.21,1.02,.73,1)}',
      '@keyframes pvdb-toast-in{from{opacity:0;transform:translateY(14px) scale(.96)}to{opacity:1}}',
      '@keyframes pvdb-toast-out{to{opacity:0;transform:translateY(8px) scale(.97)}}',
      '.pvdb-toast.out{animation:pvdb-toast-out .18s forwards}',
      '#pvdb-toaster .t-ic{width:26px;height:26px;border-radius:50%;display:flex;align-items:center;justify-content:center;flex-shrink:0;margin-top:1px}',
      '#pvdb-toaster .t-ic svg{width:15px;height:15px;stroke-width:2.2}',
      '#pvdb-toaster .t-body{flex:1;min-width:0}',
      '#pvdb-toaster .t-title{font-size:13px;font-weight:600;color:#243b53;line-height:1.45;word-break:break-word}',
      '#pvdb-toaster .t-desc{font-size:12px;color:#5d6b7a;margin-top:2px;line-height:1.5;word-break:break-word}',
      '#pvdb-toaster .t-act{align-self:center;flex-shrink:0;font-size:12px;font-weight:600;color:#2c6e49;background:#eaf5ee;border:0;border-radius:999px;padding:5px 12px;cursor:pointer;font-family:inherit}',
      '#pvdb-toaster .t-act:hover{background:#d8ecdf}',
      '#pvdb-toaster .t-close{flex-shrink:0;border:0;background:none;cursor:pointer;color:#9aa7b4;padding:2px;border-radius:6px;display:none;align-self:flex-start}',
      '.pvdb-toast:hover .t-close{display:block}',
      '#pvdb-toaster .t-close:hover{color:#5d6b7a;background:#f0f3f5}',
      '#pvdb-toaster .t-close svg{width:14px;height:14px;stroke-width:2}',
      '#pvdb-toaster .t-spin{animation:pvdb-toast-spin 1s linear infinite}',
      '@keyframes pvdb-toast-spin{to{transform:rotate(360deg)}}',
      '@media (max-width:640px){#pvdb-toaster{left:14px;right:14px;bottom:14px;align-items:stretch}#pvdb-toaster .pvdb-toast{width:100%}}'
    ].join('');
    document.head.appendChild(st);
  }

  /* ---- svg builder ---- */
  function svg(name, extraCls) {
    return '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"' +
      (extraCls ? ' class="' + extraCls + '"' : '') + ' aria-hidden="true" focusable="false">' + (ICONS[name] || ICONS['info-circle']) + '</svg>';
  }


  /* ---- container ---- */
  function ensureBox() {
    if (box && document.body.contains(box)) return;
    ensureStyle();
    box = document.createElement('div');
    box.id = 'pvdb-toaster';
    box.setAttribute('role', 'region');
    box.setAttribute('aria-label', 'Notifications');
    (document.body || document.documentElement).appendChild(box);
  }

  /* ---- per-toast lifecycle ---- */
  function createToast(kind, title, opts) {
    opts = opts || {};
    var id = ++seq;
    ensureBox();
    var el = document.createElement('div');
    el.className = 'pvdb-toast enter';
    var k = KIND[kind] || KIND.info;
    el.setAttribute('role', k.role);
    el.setAttribute('aria-live', 'polite');
    el.dataset.id = id;

    var ic = document.createElement('div');
    ic.className = 't-ic';
    ic.style.background = k.color + '1a';
    ic.style.color = k.color;
    ic.innerHTML = svg(k.icon, kind === 'loading' ? 't-spin' : '');

    var body = document.createElement('div');
    body.className = 't-body';
    var tt = document.createElement('div');
    tt.className = 't-title';
    tt.textContent = title;
    body.appendChild(tt);
    if (opts.description) {
      var dd = document.createElement('div');
      dd.className = 't-desc';
      dd.textContent = opts.description;
      body.appendChild(dd);
    }

    var btnAct = null;
    if (opts.action && opts.action.label) {
      var act = document.createElement('button');
      act.className = 't-act';
      act.type = 'button';
      act.textContent = opts.action.label;
      act.addEventListener('click', function () {
        if (opts.action.onClick) opts.action.onClick({ id: id });
        close();
      });
      btnAct = act;
    }

    var btnClose = document.createElement('button');
    btnClose.className = 't-close';
    btnClose.type = 'button';
    btnClose.setAttribute('aria-label', 'Dismiss notification');
    btnClose.innerHTML = svg('x');
    btnClose.addEventListener('click', function () { close(); });


    var frag = document.createDocumentFragment();
    frag.appendChild(ic);
    frag.appendChild(body);
    if (btnAct) frag.appendChild(btnAct);
    frag.appendChild(btnClose);
    el.appendChild(frag);
    box.appendChild(el);

    var timer = null;
    var remaining = 0;
    var startedAt = 0;
    function arm(ms) {
      clearTimeout(timer);
      remaining = ms;
      startedAt = Date.now();
      if (ms > 0) timer = setTimeout(close, ms);
    }
    function resume() {
      if (remaining > 0) arm(remaining);
    }
    function pause() {
      clearTimeout(timer);
      remaining = Math.max(0, remaining - (Date.now() - startedAt));
    }
    el.addEventListener('mouseenter', pause);
    el.addEventListener('mouseleave', resume);

    function close() {
      if (!el.parentNode) return;
      clearTimeout(timer); timer = null;
      el.classList.add('out');
      setTimeout(function () {
        if (el.parentNode) el.parentNode.removeChild(el);
      }, 190);
    }
    return { id: id, el: el, close: close, arm: arm };
  }

  /* ---- in-place replacement for the promise API ---- */
  function swapEl(el, kind, title, opts) {
    opts = opts || {};
    el.classList.remove('enter');
    var k = KIND[kind] || KIND.info;
    el.setAttribute('role', k.role);
    var ic = el.querySelector('.t-ic');
    if (ic) {
      ic.style.background = k.color + '1a';
      ic.style.color = k.color;
      ic.innerHTML = svg(k.icon, kind === 'loading' ? 't-spin' : '');
    }
    var tt = el.querySelector('.t-title');
    if (tt && title) tt.textContent = title;
    var dd = el.querySelector('.t-desc');
    if (dd) dd.remove();
    if (opts.description) {
      var nd = document.createElement('div');
      nd.className = 't-desc';
      nd.textContent = opts.description;
      var body = el.querySelector('.t-body');
      if (body) body.appendChild(nd);
    }
  }

  function make(kind, title, opts) {
    var h = createToast(kind, title, opts);
    var ms = opts && opts.duration != null ? opts.duration
           : (kind === 'error' ? ERROR_MS : DEFAULT_MS);
    h.arm(ms);
    return h.id;
  }

  /* ---- public API ---- */
  var api = {
    success: function (t, o) { return make('success', t, o); },
    error:   function (t, o) { return make('error', t, o); },
    info:    function (t, o) { return make('info', t, o); },
    warning: function (t, o) { return make('warning', t, o); },
    loading: function (t, o) { return make('loading', t, o); },
    dismiss: function (id) {
      var els = box ? box.querySelectorAll('.pvdb-toast') : [];
      for (var i = 0; i < els.length; i++) {
        if (String(els[i].dataset.id) === String(id)) {
          if (els[i]._close) els[i]._close();
          return true;
        }
      }
      return false;
    },
    promise: function (p, msgs) {
      msgs = msgs || {};
      var run = typeof p === 'function' ? p : function () { return p; };
      var h = createToast('loading', msgs.loading || 'Working...');
      h.arm(0);   /* sticky until settled */
      var id = h.id;
      var finish = function (kind2, title2, opts2) {
        swapEl(h.el, kind2, title2, opts2);
        h.arm(opts2 && opts2.duration != null ? opts2.duration
            : (kind2 === 'error' ? ERROR_MS : DEFAULT_MS));
      };
      var onOk = function (v) {
        finish('success', msgs.success || 'Done', typeof msgs.success === 'object' ? msgs.success : null);
        return v;
      };
      var onErr = function (e) {
        finish('error', msgs.error || 'Failed', typeof msgs.error === 'object' ? msgs.error : null);
        throw e;
      };
      var out = run();
      if (out && typeof out.then === 'function') out.then(onOk, onErr);
      return { id: id, close: h.close };
    }
  };

  global.PVDB = global.PVDB || {};
  global.PVDB.toast = api;
})(typeof window !== 'undefined' ? window : this);
