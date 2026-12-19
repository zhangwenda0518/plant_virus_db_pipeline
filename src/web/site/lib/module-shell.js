/* module-shell.js — 窄屏下把 .mrail 变成可开关的浮层。
 * 桌面端不做任何事（CSS 里 .mrail-fab 默认 display:none）。
 */
(function () {
  'use strict';
  function init() {
    var rail = document.querySelector('.mrail');
    if (!rail || document.querySelector('.mrail-fab')) return;
    var btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'mrail-fab';
    btn.textContent = 'Filters';
    btn.setAttribute('data-i18n', 'Filters|筛选');
    btn.setAttribute('aria-expanded', 'false');
    function isNarrow() {
      return window.matchMedia('(max-width:920px)').matches;
    }
    btn.addEventListener('click', function () {
      if (!isNarrow()) return;
      var open = rail.classList.toggle('open');
      btn.setAttribute('aria-expanded', open ? 'true' : 'false');
    });
    document.addEventListener('click', function (e) {
      if (!isNarrow() || !rail.classList.contains('open')) return;
      if (rail.contains(e.target) || btn.contains(e.target)) return;
      rail.classList.remove('open');
      btn.setAttribute('aria-expanded', 'false');
    });
    document.addEventListener('keydown', function (e) {
      if (e.key === 'Escape' && rail.classList.contains('open')) {
        rail.classList.remove('open');
        btn.setAttribute('aria-expanded', 'false');
      }
    });
    document.body.appendChild(btn);
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
  else init();
})();
