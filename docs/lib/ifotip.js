/* Hover/focus info tooltips: .ifodot + sibling .iftip.
 * The CSS-only version pinned the card above the dot, so near the top of a
 * page it overflowed past the viewport/header. This keeps the markup but
 * positions the card with fixed coordinates, clamped to the viewport. */
(function () {
  'use strict';
  var active = null;

  function hide() {
    if (!active) return;
    active.style.display = 'none';
    active.style.position = '';
    active.style.left = active.style.top = active.style.bottom = '';
    active.style.maxHeight = '';
    active.style.overflow = '';
    active = null;
  }

  function show(dot) {
    var wrap = dot.parentNode;
    var tip = wrap && wrap.querySelector ? wrap.querySelector('.iftip') : null;
    if (!tip) return;
    if (active && active !== tip) hide();
    var r = dot.getBoundingClientRect();
    tip.style.display = 'block';
    tip.style.position = 'fixed';
    tip.style.bottom = 'auto';
    tip.style.maxHeight = '60vh';
    tip.style.overflow = 'auto';
    var tw = tip.offsetWidth, th = tip.offsetHeight;
    var vw = window.innerWidth, vh = window.innerHeight;
    var left = Math.min(Math.max(8, r.left), Math.max(8, vw - tw - 8));
    var top = r.bottom + 8;
    if (top + th > vh - 8) top = Math.max(8, r.top - th - 8);
    tip.style.left = left + 'px';
    tip.style.top = top + 'px';
    active = tip;
  }

  document.addEventListener('mouseover', function (e) {
    var dot = e.target.closest && e.target.closest('.ifodot');
    if (dot) show(dot);
    else if (!e.target.closest || !e.target.closest('.iftip')) hide();
  });
  document.addEventListener('mouseout', function (e) {
    var dot = e.target.closest && e.target.closest('.ifodot');
    if (!dot) return;
    /* 从「i」移进弹层时不要把弹层关掉 */
    var to = e.relatedTarget;
    if (to && to.closest && (to.closest('.iftip') || to.closest('.ifwrap'))) return;
    hide();
  });
  document.addEventListener('focusin', function (e) {
    var dot = e.target.closest && e.target.closest('.ifodot');
    if (dot) show(dot);
  });
  document.addEventListener('focusout', hide);
  document.addEventListener('click', function (e) {
    var dot = e.target.closest && e.target.closest('.ifodot');
    if (dot) { show(dot); return; }
    if (!e.target.closest || !e.target.closest('.iftip')) hide();
  });
  window.addEventListener('scroll', function (e) {
    /* 在弹层内部滚动（长文）不关闭 */
    if (active && e.target && active.contains && active.contains(e.target)) return;
    hide();
  }, true);
  window.addEventListener('resize', hide);
})();
