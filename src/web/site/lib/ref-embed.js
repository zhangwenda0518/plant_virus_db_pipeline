/* Inline embedded viewer for Reference Database subnav (Virus Globe / Virus Phylogeny), 2026-12-19
   Keeps the Reference subnav in place and opens the chosen module in an iframe
   instead of navigating away. Supports #globe / #phylo deep links and back/forward. */
(function () {
  'use strict';
  var META = {
    globe: { embed: '/reference/globe/?embed=1', standalone: '/reference/globe/', en: 'Virus Globe', zh: '病毒分子星图' },
    phylo: { embed: '/reference/phylo/?embed=1', standalone: '/reference/phylo/', en: 'Virus Phylogeny', zh: '病毒系统发育' }
  };
  var inline, frame, openLink, backBtn, activeView = null, initialActive = null;

  function $(id) { return document.getElementById(id); }
  function isZh() { try { return (localStorage.getItem('pvdb_lang') || 'en') === 'zh'; } catch (e) { return false; } }
  function viewFromHash() {
    var h = (location.hash || '').replace(/^#/, '').toLowerCase();
    return META[h] ? h : null;
  }
  function setActiveSubnav(view) {
    var links = document.querySelectorAll('nav.pvdb-subnav a');
    links.forEach(function (a) {
      a.classList.remove('active');
      a.removeAttribute('aria-current');
    });
    if (view) {
      var cur = document.querySelector('nav.pvdb-subnav a[data-ref-view-link="' + view + '"]');
      if (cur) { cur.classList.add('active'); cur.setAttribute('aria-current', 'page'); }
    } else if (initialActive) {
      initialActive.classList.add('active');
      initialActive.setAttribute('aria-current', 'page');
    }
  }
  function openView(view, pushHistory) {
    var meta = META[view];
    if (!meta) return;
    if (pushHistory) {
      try { history.pushState({ refView: view }, '', '#' + view); }
      catch (e) { location.hash = view; }
    }
    activeView = view;
    document.body.classList.add('ref-inline-mode');
    if (inline) inline.setAttribute('data-view', view);
    document.querySelectorAll('.ref-inline [data-ref-title]').forEach(function (el) {
      el.hidden = el.getAttribute('data-ref-title') !== view;
    });
    if (frame.getAttribute('data-view') !== view) {
      frame.setAttribute('data-view', view);
      frame.title = (isZh() ? meta.zh : meta.en) + ' — Plant Virus Reference Database';
      frame.src = meta.embed;
    }
    if (openLink) openLink.href = meta.standalone;
    setActiveSubnav(view);
    try { window.scrollTo({ top: 0, behavior: 'auto' }); } catch (e) { window.scrollTo(0, 0); }
  }
  function closeInline(updateHistory) {
    activeView = null;
    document.body.classList.remove('ref-inline-mode');
    if (inline) inline.removeAttribute('data-view');
    setActiveSubnav(null);
    if (updateHistory) {
      try { history.replaceState(null, '', location.pathname + location.search); } catch (e) {}
    }
  }
  function syncFromLocation() {
    var v = viewFromHash();
    if (v) openView(v, false);
    else closeInline(false);
  }

  function boot() {
    initialActive = document.querySelector('nav.pvdb-subnav a.active');
    inline = $('refInline'); frame = $('refInlineFrame');
    openLink = $('refInlineOpen'); backBtn = $('refInlineBack');
    if (!inline || !frame) return;
    document.querySelectorAll('nav.pvdb-subnav a[data-ref-view-link]').forEach(function (a) {
      a.addEventListener('click', function (e) {
        if (e.metaKey || e.ctrlKey || e.shiftKey || e.altKey || e.button) return;
        e.preventDefault();
        openView(a.getAttribute('data-ref-view-link'), true);
      });
    });
    var home = document.querySelector('nav.pvdb-subnav a[data-ref-home]');
    if (home) {
      home.addEventListener('click', function (e) {
        if (!activeView || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey || e.button) return;
        e.preventDefault();
        closeInline(true);
      });
    }
    if (backBtn) backBtn.addEventListener('click', function () { closeInline(true); });
    window.addEventListener('popstate', syncFromLocation);
    window.addEventListener('hashchange', syncFromLocation);
    window.addEventListener('pvdb:langchange', function () {
      if (!activeView) return;
      var meta = META[activeView];
      if (meta && frame) frame.title = (isZh() ? meta.zh : meta.en) + ' — Plant Virus Reference Database';
    });
    syncFromLocation();
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', boot);
  else boot();
})();
