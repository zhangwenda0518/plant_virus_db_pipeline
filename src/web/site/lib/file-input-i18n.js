/* Replace native <input type="file"> controls with language-aware labels.
 *
 * Browsers localize the native "Choose file / No file chosen" text using the
 * browser UI language, which leaks Chinese into English pages (and vice
 * versa). This script hides the native control and renders a custom button +
 * filename label that follows the site's pvdb_lang setting.
 */
(function () {
  'use strict';
  if (window.__pvdbFileInput) return;
  window.__pvdbFileInput = true;

  function lang() {
    var l = 'en';
    try { l = localStorage.getItem('pvdb_lang') || 'en'; } catch (e) {}
    try { if (window.PVDB_i18n && PVDB_i18n.lang) l = PVDB_i18n.lang(); } catch (e) {}
    return l === 'zh' ? 'zh' : 'en';
  }
  function t(en, zh) { return lang() === 'zh' ? zh : en; }

  var css = document.createElement('style');
  css.textContent =
    '.pvdb-file-native{position:absolute!important;width:1px!important;height:1px!important;' +
    'padding:0!important;border:0!important;opacity:0!important;overflow:hidden!important;' +
    'clip:rect(0 0 0 0)!important;white-space:nowrap!important}' +
    '.pvdb-file-pick{display:flex;align-items:center;gap:10px;flex-wrap:wrap}' +
    '.pvdb-file-btn{padding:6px 14px;border:1px solid #9db2c4;border-radius:7px;' +
    'background:#fff;color:#1a5276;font:inherit;font-size:13px;cursor:pointer}' +
    '.pvdb-file-btn:hover{border-color:#1f6fa9;background:#f4f8fb}' +
    '.pvdb-file-name{font-size:12.5px;color:#667788;word-break:break-all}';
  (document.head || document.documentElement).appendChild(css);

  function enhance(input) {
    if (!input || input.dataset.pvdbFile) return;
    if (input.hidden || input.getAttribute('aria-hidden') === 'true') return;
    if (input.classList.contains('file-native')) return;
    var cls = ' ' + (input.className || '') + ' ';
    if (/(?:sr-only|visually-hidden|hidden)/.test(cls)) return;
    var st = input.getAttribute('style') || '';
    if (/display\s*:\s*none/i.test(st)) return;
    try { if (getComputedStyle(input).display === 'none') return; } catch (e) {}
    input.dataset.pvdbFile = '1';
    input.classList.add('pvdb-file-native');

    var wrap = document.createElement('span');
    wrap.className = 'pvdb-file-pick';
    var btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'pvdb-file-btn';
    var name = document.createElement('span');
    name.className = 'pvdb-file-name';

    input.parentNode.insertBefore(wrap, input);
    wrap.appendChild(input);
    wrap.appendChild(btn);
    wrap.appendChild(name);

    function refresh() {
      btn.textContent = t('Choose file', '选择文件');
      if (!input.files || !input.files.length) name.textContent = t('No file chosen', '未选择任何文件');
    }
    btn.addEventListener('click', function () { input.click(); });
    input.addEventListener('change', function () {
      name.textContent = (input.files && input.files[0])
        ? input.files[0].name
        : t('No file chosen', '未选择任何文件');
    });
    document.addEventListener('pvdb:langchange', refresh);
    window.addEventListener('storage', refresh);
    refresh();
  }

  function init() {
    var list = document.querySelectorAll('input[type="file"]');
    for (var i = 0; i < list.length; i++) enhance(list[i]);
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
  else init();

  if (window.MutationObserver && document.body) {
    new MutationObserver(function (muts) {
      for (var i = 0; i < muts.length; i++) {
        var added = muts[i].addedNodes;
        for (var j = 0; j < added.length; j++) {
          var n = added[j];
          if (!n || n.nodeType !== 1) continue;
          if (n.matches && n.matches('input[type="file"]')) enhance(n);
          if (n.querySelectorAll) {
            var inner = n.querySelectorAll('input[type="file"]');
            for (var k = 0; k < inner.length; k++) enhance(inner[k]);
          }
        }
      }
    }).observe(document.body, { childList: true, subtree: true });
  }
})();
