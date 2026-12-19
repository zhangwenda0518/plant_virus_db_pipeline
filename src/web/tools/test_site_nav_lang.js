/* Smoke test: site-nav account menu / guest link follow the language toggle.
 *
 *   node tools/test_site_nav_lang.js
 */
'use strict';
const fs = require('fs');
const path = require('path');
const { JSDOM } = require(String.raw`C:\Users\17711\AppData\Roaming\npm\node_modules\jsdom`);

const ROOT = path.resolve(__dirname, '..');
const i18nSrc = fs.readFileSync(path.join(ROOT, 'src/web/site', 'i18n.js'), 'utf8');
const navSrc = fs.readFileSync(path.join(ROOT, 'src/web/site', 'lib', 'site-nav.js'), 'utf8');

function sleep(ms) { return new Promise(r => setTimeout(r, ms)); }
let failures = 0;
function ok(label, cond, extra) {
  if (!cond) failures++;
  console.log((cond ? 'PASS' : 'FAIL') + '  ' + label + (cond ? '' : '  ' + (extra || '')));
}

async function boot(whoami) {
  const dom = new JSDOM('<!doctype html><html><body><div id="pvdb-account-slot"></div></body></html>',
    { url: 'http://localhost/', runScripts: 'outside-only' });
  const w = dom.window;
  w.fetch = function () {
    return Promise.resolve({ ok: true, json: function () { return Promise.resolve(whoami); } });
  };
  w.eval(i18nSrc);
  w.eval(navSrc);
  await sleep(120);
  return w;
}

(async function main() {
  // logged-in user
  let w = await boot({ logged_in: true, email: 'user@example.org', is_admin: false });
  let slot = w.document.getElementById('pvdb-account-slot');
  let text = slot.textContent;
  ok('logged-in en shows My jobs', /My jobs/.test(text) && !/我的任务/.test(text), JSON.stringify(text));
  ok('logged-in en has no bilingual separator', text.indexOf('｜') === -1, JSON.stringify(text));

  w.PVDB_i18n.setLang('zh');
  await sleep(50);
  slot = w.document.getElementById('pvdb-account-slot');
  text = slot.textContent;
  ok('logged-in zh shows 我的任务', /我的任务/.test(text) && !/My jobs/.test(text), JSON.stringify(text));
  ok('logged-in zh shows 退出登录', /退出登录/.test(text) && !/Sign out/.test(text), JSON.stringify(text));
  ok('logged-in zh has no bilingual separator', text.indexOf('｜') === -1, JSON.stringify(text));
  const summary = slot.querySelector('summary');
  ok('summary title follows language', summary && summary.getAttribute('title') === '账号菜单',
    summary && summary.getAttribute('title'));

  w.PVDB_i18n.setLang('en');
  await sleep(50);
  text = w.document.getElementById('pvdb-account-slot').textContent;
  ok('toggle back to en', /My jobs/.test(text) && !/我的任务/.test(text), JSON.stringify(text));

  // guest
  w = await boot({ logged_in: false });
  let guestText = w.document.getElementById('pvdb-account-slot').textContent;
  ok('guest en', /Sign in/.test(guestText) && guestText.indexOf('｜') === -1, JSON.stringify(guestText));
  w.PVDB_i18n.setLang('zh');
  await sleep(50);
  guestText = w.document.getElementById('pvdb-account-slot').textContent;
  ok('guest zh', /登录/.test(guestText) && !/Sign in/.test(guestText), JSON.stringify(guestText));

  console.log(failures ? '\n' + failures + ' FAILURE(S)' : '\nALL PASS');
  process.exit(failures ? 1 : 0);
})();
