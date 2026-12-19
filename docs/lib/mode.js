/* ============================================================
 * Plant Virus DB — account-driven administrator access, v4.0 (2026-12-09)
 * ============================================================
 * 角色只看 /account/whoami 返回的 is_admin / role：
 *   游客 / 普通账号 → 用户视图
 *   admin 账号登录  → 管理员视图，并自动领取跨服务 token
 *
 * 不再读取 URL mode、localStorage 视图或旧的会话解锁标记。
 * 页面标记：<div class="admin-only">…</div> 仅确认管理员后显示。
 * ============================================================ */
(function (global) {
  'use strict';
  if (global.PVDB_mode) return;

  var TOKEN_KEY = 'pvdb_admin_token';
  var WHOAMI_URL = '/account/whoami';
  var TOKEN_URL = '/account/admin-token';
  var accountAdmin = null;
  var listeners = [];
  var started = false;

  function safeGet(store, key) {
    try { return store.getItem(key); } catch (e) { return null; }
  }
  function safeSet(store, key, val) {
    try {
      if (val == null) store.removeItem(key);
      else store.setItem(key, val);
    } catch (e) {}
  }

  function injectStyle() {
    if (document.getElementById('pvdb-mode-style')) return;
    var st = document.createElement('style');
    st.id = 'pvdb-mode-style';
    st.textContent = [
      'html:not([data-pvdb-admin="1"]) .admin-only{display:none!important}',
      'html[data-pvdb-admin="1"] .user-only{display:none!important}'
    ].join('');
    (document.head || document.documentElement).appendChild(st);
  }

  function getAdminToken() {
    return safeGet(global.sessionStorage, TOKEN_KEY) || '';
  }
  function setAdminToken(t) {
    safeSet(global.sessionStorage, TOKEN_KEY, t ? String(t) : null);
    return getAdminToken();
  }
  function clearAdminToken() {
    return setAdminToken(null);
  }
  function headers() {
    var t = getAdminToken();
    return t ? { 'X-PVDB-Admin': t } : {};
  }

  function emit(mode) {
    for (var i = 0; i < listeners.length; i++) {
      try { listeners[i](mode); } catch (e) {}
    }
    try {
      document.dispatchEvent(new CustomEvent('pvdb:modechange', {
        detail: { mode: mode, is_admin: mode === 'admin' }
      }));
    } catch (e) {}
  }

  function pruneAdminNav(isAdmin) {
    /* 非管理员：把管理员导航组从 DOM 移除，而不是只靠 CSS 隐藏。
       管理员身份确认前（null）不动，避免把管理员入口提前删掉。 */
    if (isAdmin !== false) return;
    var nav = document.getElementById('pvdb-nav');
    if (!nav) return;
    var g = nav.querySelector('.admin-grp');
    if (g && g.parentNode) g.parentNode.removeChild(g);
  }

  function watchNav() {
    var tries = 0;
    var t = setInterval(function () {
      pruneAdminNav(accountAdmin);
      if (accountAdmin === true || document.getElementById('pvdb-nav') || ++tries > 20) {
        clearInterval(t);
      }
    }, 100);
  }

  function applyRole(isAdmin) {
    accountAdmin = isAdmin === true;
    try {
      if (accountAdmin) document.documentElement.setAttribute('data-pvdb-admin', '1');
      else document.documentElement.removeAttribute('data-pvdb-admin');
    } catch (e) {}
    if (!accountAdmin) clearAdminToken();
    pruneAdminNav(accountAdmin);
    emit(accountAdmin ? 'admin' : 'user');
  }

  function grabAdminToken() {
    if (!global.fetch || !accountAdmin) return;
    global.fetch(TOKEN_URL, { cache: 'no-store', credentials: 'same-origin' })
      .then(function (r) { return r.ok ? r.json() : null; })
      .then(function (d) { if (d && d.token) setAdminToken(d.token); })
      .catch(function () {});
  }

  function finishAccount(isAdmin) {
    applyRole(isAdmin);
    if (isAdmin === true) grabAdminToken();
  }

  function checkAccount() {
    if (!global.fetch) { finishAccount(null); return; }
    global.fetch(WHOAMI_URL, { cache: 'no-store', credentials: 'same-origin' })
      .then(function (r) {
        if (!r.ok) throw new Error('no account service');
        return r.json();
      })
      .then(function (d) {
        if (!d || typeof d.logged_in === 'undefined') { finishAccount(null); return; }
        finishAccount(!!(d.logged_in && (d.is_admin || d.role === 'admin')));
      })
      .catch(function () { finishAccount(null); });
  }

  function start() {
    if (started) return;
    started = true;
    injectStyle();
    checkAccount();
    watchNav();
  }

  function onChange(fn) {
    if (typeof fn !== 'function') return function () {};
    listeners.push(fn);
    return function () {
      var i = listeners.indexOf(fn);
      if (i >= 0) listeners.splice(i, 1);
    };
  }

  global.PVDB_mode = {
    get: function () { return accountAdmin === true ? 'admin' : 'user'; },
    isAdmin: function () { return accountAdmin; },
    isUnlocked: function () { return !!getAdminToken(); },
    headers: headers,
    getAdminToken: getAdminToken,
    setAdminToken: setAdminToken,
    clearAdminToken: clearAdminToken,
    onChange: onChange,
    preset: function () { return 'user'; },
    init: start
  };

  start();
})(window);
