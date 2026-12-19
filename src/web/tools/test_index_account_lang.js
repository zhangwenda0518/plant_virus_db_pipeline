/* Smoke test: homepage topbar account menu follows the language toggle.
 *
 *   node tools/test_index_account_lang.js
 */
'use strict';
const fs = require('fs');
const path = require('path');
const { JSDOM } = require(String.raw`C:\Users\17711\AppData\Roaming\npm\node_modules\jsdom`);

const ROOT = path.resolve(__dirname, '..');
const i18nSrc = fs.readFileSync(path.join(ROOT, 'src/web/site', 'i18n.js'), 'utf8');
const html = fs.readFileSync(path.join(ROOT, 'src/web/site', 'index.html'), 'utf8');
const startRe = /\(function \(\) \{\r?\n  var slot = document\.getElementById\('homeAccount'\);/;
const hit = startRe.exec(html);
const start = hit ? hit.index : -1;
if (start < 0) throw new Error('homepage account script not found');
const end = html.indexOf('</script>', start);
const scriptSrc = html.slice(start, end);

function sleep(ms) { return new Promise(r => setTimeout(r, ms)); }
let failures = 0;
function ok(label, cond, extra) {
  if (!cond) failures++;
  console.log((cond ? 'PASS' : 'FAIL') + '  ' + label + (cond ? '' : '  ' + (extra || '')));
}

async function boot(whoami) {
  const dom = new JSDOM('<!doctype html><html><body><div id="homeAccount"></div></body></html>',
    { url: 'http://localhost/', runScripts: 'outside-only' });
  const w = dom.window;
  w.fetch = function () {
    return Promise.resolve({ ok: true, json: function () { return Promise.resolve(whoami); } });
  };
  w.eval(i18nSrc);
  w.eval(scriptSrc);
  await sleep(120);
  return w;
}

(async function main() {
  let w = await boot({ logged_in: true, email: 'user@example.org', is_admin: true });
  let slot = w.document.getElementById('homeAccount');
  let text = slot.textContent;
  ok('user en shows My jobs', /My jobs/.test(text) && !/我的任务/.test(text), JSON.stringify(text));
  ok('user en shows Admin console', /Admin console/.test(text), JSON.stringify(text));
  ok('user en has no bilingual separator', text.indexOf('｜') === -1, JSON.stringify(text));

  w.PVDB_i18n.setLang('zh');
  await sleep(50);
  slot = w.document.getElementById('homeAccount');
  text = slot.textContent;
  ok('user zh shows 我的任务', /我的任务/.test(text) && !/My jobs/.test(text), JSON.stringify(text));
  ok('user zh shows 管理后台', /管理后台/.test(text) && !/Admin console/.test(text), JSON.stringify(text));
  ok('user zh shows 管理员 badge', /管理员/.test(text), JSON.stringify(text));
  ok('user zh has no bilingual separator', text.indexOf('｜') === -1, JSON.stringify(text));

  w.PVDB_i18n.setLang('en');
  await sleep(50);
  text = w.document.getElementById('homeAccount').textContent;
  ok('toggle back to en', /My jobs/.test(text) && !/我的任务/.test(text), JSON.stringify(text));

  w = await boot({ logged_in: false });
  let guest = w.document.getElementById('homeAccount').textContent;
  ok('guest en', /Sign in/.test(guest) && guest.indexOf('｜') === -1, JSON.stringify(guest));
  w.PVDB_i18n.setLang('zh');
  await sleep(50);
  guest = w.document.getElementById('homeAccount').textContent;
  ok('guest zh', /登录/.test(guest) && !/Sign in/.test(guest), JSON.stringify(guest));

  console.log(failures ? '\n' + failures + ' FAILURE(S)' : '\nALL PASS');
  process.exit(failures ? 1 : 0);
})();
