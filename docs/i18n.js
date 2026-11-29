/* ============================================================
 * Plant Virus DB — i18n v5.0 (English / 中文 toggle)
 * ============================================================
 * data-i18n="English|中文"  -> textContent
 * data-i18n-html="En|中"    -> innerHTML
 * data-i18n-ph="En|中"      -> placeholder
 * data-i18n-title="En|中"   -> title
 * data-i18n-doc="En Title|中文标题" on <html> or body -> document.title
 * Language persists in localStorage (pvdb_lang). Toggle injected
 * into #pvdb-lang-slot (site-nav), fallback floating button.
 * JS helpers: PVDB_i18n.lang() .t(en,zh) .setLang(L) .apply()
 * ============================================================ */
(function () {
  'use strict';
  var KEY = 'pvdb_lang';

  function lang() {
    try { return localStorage.getItem(KEY) || 'en'; } catch (e) { return 'en'; }
  }

  function pair(v) {
    if (v == null) return null;
    var i = v.indexOf('|');
    if (i < 0) return { en: v, zh: null };
    return { en: v.slice(0, i), zh: v.slice(i + 1) };
  }

  function pick(t, L) {
    if (!t) return null;
    return (L === 'zh' && t.zh) ? t.zh : t.en;
  }

  function applyAttr(attr, target, L) {
    var els = document.querySelectorAll('[' + attr + ']');
    for (var i = 0; i < els.length; i++) {
      var t = pair(els[i].getAttribute(attr));
      if (!t) continue;
      var v = pick(t, L);
      if (v) els[i].setAttribute(target, v);
    }
  }

  function apply() {
    var L = lang();
    var els = document.querySelectorAll('[data-i18n]');
    for (var i = 0; i < els.length; i++) {
      var el = els[i];
      var t = pair(el.getAttribute('data-i18n'));
      if (!t) continue;
      var txt = pick(t, L);
      if (txt != null) el.textContent = txt;
    }
    var elsH = document.querySelectorAll('[data-i18n-html]');
    for (var j = 0; j < elsH.length; j++) {
      var el2 = elsH[j];
      var t2 = pair(el2.getAttribute('data-i18n-html'));
      if (!t2) continue;
      var v2 = pick(t2, L);
      if (v2 != null) el2.innerHTML = v2;
    }
    applyAttr('data-i18n-ph', 'placeholder', L);
    applyAttr('data-i18n-title', 'title', L);
    var docMark = document.querySelector('[data-i18n-doc]');
    if (docMark) {
      var td = pair(docMark.getAttribute('data-i18n-doc'));
      var vd = pick(td, L);
      if (vd) document.title = vd;
    }
    document.documentElement.lang = (L === 'zh') ? 'zh-CN' : 'en';
    var btn = document.getElementById('pvdb-lang-btn');
    if (btn) {
      btn.textContent = (L === 'zh') ? 'EN' : '中文';
      btn.title = (L === 'zh') ? 'Switch to English' : '切换到中文';
    }
  }

  function t(en, zh) { return (lang() === 'zh' && zh) ? zh : en; }

  function setLang(L) {
    try { localStorage.setItem(KEY, L); } catch (e) {}
    apply();
    if (window.PVDB_onLangChange) {
      try { window.PVDB_onLangChange(L); } catch (e) {}
    }
  }

  function injectToggle() {
    if (document.getElementById('pvdb-lang-btn')) return;
    var b = document.createElement('button');
    b.id = 'pvdb-lang-btn';
    b.textContent = (lang() === 'zh') ? 'EN' : '中文';
    b.title = (lang() === 'zh') ? 'Switch to English' : '切换到中文';
    b.onclick = function () { setLang(lang() === 'zh' ? 'en' : 'zh'); };
    var slot = document.getElementById('pvdb-lang-slot');
    if (slot) {
      b.className = 'pvdb-lang-inline';
      b.style.cssText = 'height:26px;min-width:44px;padding:0 10px;border-radius:13px;'
        + 'border:1px solid rgba(255,255,255,.45);background:rgba(255,255,255,.12);'
        + 'color:#fff;font-size:11.5px;font-weight:600;cursor:pointer;font-family:inherit;line-height:1';
      slot.appendChild(b);
    } else {
      b.style.cssText = 'position:fixed;left:18px;bottom:18px;z-index:99999;'
        + 'width:44px;height:44px;border-radius:50%;border:1px solid rgba(255,255,255,.35);'
        + 'background:linear-gradient(135deg,#1a5276,#2e86c1);color:#fff;font-size:13px;'
        + 'font-weight:600;cursor:pointer;box-shadow:0 4px 12px rgba(26,82,118,.4);font-family:inherit';
      document.body.appendChild(b);
    }
  }

  function markActive() {
    var path = location.pathname;
    var links = document.querySelectorAll('nav a[href]');
    var exact = null;
    for (var j = 0; j < links.length; j++) {
      var b = links[j];
      if (b.classList.contains('brand')) continue;
      var bh = b.getAttribute('href');
      if (!bh || bh === '#') continue;
      var bt = bh.split('?')[0].split('#')[0];
      if (bt !== '/' && path === bt) { exact = b; break; }
    }
    for (var i = 0; i < links.length; i++) {
      var a = links[i];
      var href = a.getAttribute('href');
      if (!href || href === '#') continue;
      var target = href.split('?')[0].split('#')[0];
      var isActive;
      if (target === '/') isActive = (path === '/');
      else if (exact) isActive = (a === exact);
      else isActive = path === target || path.indexOf(target) === 0;
      if (isActive && !a.classList.contains('brand')) a.classList.add('active');
    }
  }

  function init() {
    apply();
    injectToggle();
    markActive();
  }

  window.PVDB_i18n = { init: init, apply: apply, setLang: setLang, lang: lang, t: t };

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }
})();
