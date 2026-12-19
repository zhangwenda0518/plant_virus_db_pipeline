/* Plant Virus DB — search-box autofill guard.
 *
 * Chrome ignores autocomplete="off" and can fill the saved account email into
 * the first text/search box it considers a username field (e.g. the virus
 * profile search).  pages that load site-nav.js get this inline; this file is
 * for a handful of standalone pages (mirna, variants dashboard, mirrored
 * regulatory pages).  Login/email/password inputs are deliberately excluded.
 *
 * Strategy: lock search boxes readonly until focus (browsers skip readonly in
 * autofill), then clear any value marked by :-webkit-autofill at 300/1500 ms.
 * Values supplied by the page (URL query, server render) are not touched.
 */
(function () {
  'use strict';
  if (window.__pvdbAutofillGuard) return;
  window.__pvdbAutofillGuard = true;

  function install() {
    // `input:not([type])` matters: a missing type attribute defaults to text in
    // the DOM but does NOT match the CSS [type="text"] selector (SRA #ttree-q).
    var SELECTOR = 'input:not([type]), input[type="search"], input[type="text"]';
    var EMAIL_RE = /^[^@\s]+@[^@\s]+\.[^@\s]+$/;
    function isEmailParam(v) {
      return EMAIL_RE.test(String(v == null ? '' : v).trim());
    }
    // A search box serialised into ?q= would restore an autofilled credential
    // on every reload. Strip bare-email values and keep them out of any later
    // replaceState/pushState call.
    function scrubUrlString(url) {
      try {
        var u = new URL(url, location.href);
        if (u.origin !== location.origin) return url;
        var dirty = false;
        ['q', 'query', 'search', 'virus', 'aq'].forEach(function (k) {
          if (isEmailParam(u.searchParams.get(k))) {
            u.searchParams.delete(k);
            dirty = true;
          }
        });
        return dirty ? u.pathname + u.search + u.hash : url;
      } catch (e) { return url; }
    }
    function scrubEmailParams() {
      try {
        var clean = scrubUrlString(location.href);
        if (clean !== location.href) history.replaceState(history.state, '', clean);
      } catch (e) {}
    }
    if (!window.__pvdbUrlEmailGuard) {
      window.__pvdbUrlEmailGuard = true;
      ['replaceState', 'pushState'].forEach(function (fn) {
        var orig = history[fn];
        history[fn] = function (state, title, url) {
          if (url != null) url = scrubUrlString(String(url));
          return orig.call(history, state, title, url);
        };
      });
      scrubEmailParams();
    }

    function looksLikeSearch(el) {
      if (el.type === 'search') return true;
      var hay = [el.id, el.name, el.className, el.placeholder,
                 el.getAttribute('aria-label'), el.getAttribute('title')]
        .join(' ').toLowerCase();
      if (/email|username|password|login|account|账号|邮箱|密码|用户/.test(hay)) return false;
      // Includes Chinese filter wording used by tree/filter panels ("筛选/过滤")
      // and ids/classes ending in -q.
      return /search|query|filter|buscar|检索|搜索|筛选|过滤|(^|[\s_-])q($|[\s_-])/.test(hay);
    }

    function protect(el) {
      if (el.dataset.pvdbAutofillGuard) return;
      el.dataset.pvdbAutofillGuard = '1';
      el.setAttribute('autocomplete', 'off');
      el.setAttribute('autocapitalize', 'off');
      el.setAttribute('autocorrect', 'off');
      el.setAttribute('spellcheck', 'false');

      // Do not lock an input the page has already autofocused (otherwise no
      // later focus event would ever unlock it).
      if (!el.hasAttribute('readonly') && document.activeElement !== el) {
        el.setAttribute('readonly', 'readonly');
        el.dataset.pvdbAutofillLocked = '1';
      }

      function unlock() {
        clearAutofill();  // catch a value that landed after the initial timers
        // Chrome can fill on focus (password manager), so re-check shortly
        // after unlocking; typed markers keep genuine input intact.
        setTimeout(clearAutofill, 150);
        setTimeout(clearAutofill, 600);
        if (el.dataset.pvdbAutofillLocked === '1') {
          el.removeAttribute('readonly');
          delete el.dataset.pvdbAutofillLocked;
        }
      }
      ['focus', 'mousedown', 'touchstart', 'keydown'].forEach(function (ev) {
        el.addEventListener(ev, unlock, { passive: true });
      });
      // Mark real user editing only; Chrome autofill may fire `input` but not
      // keydown/beforeinput, so a restored email is still cleared below.
      ['keydown', 'paste'].forEach(function (ev) {
        el.addEventListener(ev, function () { el.dataset.pvdbTyped = '1'; }, { passive: true });
      });
      el.addEventListener('beforeinput', function () {
        el.dataset.pvdbTyped = '1';
      }, { passive: true });

      function clearAutofill() {
        try {
          var v = (el.value || '').trim();
          // Chrome sometimes restores the saved account email without setting
          // :-webkit-autofill (form restore / table re-render).  A search box
          // should never keep a bare email address.
          if (el.matches(':-webkit-autofill') || (EMAIL_RE.test(v) && !el.dataset.pvdbTyped)) {
            var hadValue = el.value !== '';
            el.value = '';
            scrubEmailParams();
            if (hadValue) {
              // Let the page state (and its ?q= serialiser) observe an empty
              // term too, not just the DOM input.
              try { el.dispatchEvent(new Event('input', { bubbles: true })); } catch (e) {}
            }
          }
        } catch (e) {}
      }
      setTimeout(clearAutofill, 300);
      setTimeout(clearAutofill, 1500);
      setTimeout(clearAutofill, 3000);
      setTimeout(clearAutofill, 6000);
      setTimeout(clearAutofill, 12000);
      // Back/forward cache restore and tab re-focus can bring a filled value
      // back without firing input.
      window.addEventListener('pageshow', clearAutofill);
      document.addEventListener('visibilitychange', function () {
        if (!document.hidden) clearAutofill();
      });
    }

    function scan() {
      var list = document.querySelectorAll(SELECTOR);
      for (var i = 0; i < list.length; i++) {
        if (looksLikeSearch(list[i])) protect(list[i]);
      }
    }

    scan();
    setTimeout(scan, 500);
    setTimeout(scan, 2000);
    // Inputs created later by DataTables / reference tables.
    var scanTimer = null;
    function scheduleScan() {
      if (scanTimer) return;
      scanTimer = setTimeout(function () { scanTimer = null; scan(); }, 200);
    }
    if (window.MutationObserver && document.body) {
      new MutationObserver(scheduleScan).observe(document.body, {
        childList: true, subtree: true
      });
    }
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', install);
  } else {
    install();
  }
})();
