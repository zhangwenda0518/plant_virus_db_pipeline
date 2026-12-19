/* Smoke test: /viruspage/ module landing is single-language (en / zh).
 *
 *   node tools/test_viruspage_landing_lang.js
 */
'use strict';
const path = require('path');
const http = require('http');
const { spawn } = require('child_process');
const { JSDOM, VirtualConsole } = require(String.raw`C:\Users\17711\AppData\Roaming\npm\node_modules\jsdom`);

const ROOT = path.resolve(__dirname, '..');
const DOCS = path.join(ROOT, 'src/web/site');
const PORT = 8793;
const BASE = 'http://127.0.0.1:' + PORT;
const PAGE = BASE + '/viruspage/';

const sleep = ms => new Promise(r => setTimeout(r, ms));
let failures = 0;
function ok(label, cond, extra) {
  if (!cond) failures++;
  console.log((cond ? 'PASS' : 'FAIL') + '  ' + label + (cond ? '' : '  ' + (extra || '')));
}
function waitServer(timeoutMs) {
  const t0 = Date.now();
  return new Promise((resolve, reject) => {
    (function tick() {
      http.get(PAGE, res => { res.resume(); resolve(); })
        .on('error', () => {
          if (Date.now() - t0 > timeoutMs) return reject(new Error('server did not start'));
          setTimeout(tick, 150);
        });
    })();
  });
}

async function load(lang) {
  const vc = new VirtualConsole();
  const dom = await JSDOM.fromURL(PAGE, {
    runScripts: 'dangerously',
    resources: 'usable',
    pretendToBeVisual: true,
    virtualConsole: vc,
    beforeParse(window) {
      if (lang) window.localStorage.setItem('pvdb_lang', lang);
      window.fetch = function (u, opts) {
        const url = (typeof u === 'string') ? new URL(u, PAGE).toString() : u;
        return fetch(url, opts);
      };
    }
  });
  const w = dom.window, d = w.document;
  const t0 = Date.now();
  while (Date.now() - t0 < 20000) {
    const h = d.querySelector('#landing h1');
    if (h && h.textContent.trim()) break;
    await sleep(100);
  }
  return { w, d, dom };
}

function txt(d, sel) {
  const el = d.querySelector(sel);
  return el ? el.textContent.replace(/\s+/g, ' ').trim() : '(missing)';
}

(async function main() {
  const py = spawn('python', ['-m', 'http.server', String(PORT), '--bind', '127.0.0.1', '--directory', DOCS],
    { cwd: ROOT, stdio: 'ignore' });
  const stop = () => { try { py.kill(); } catch (e) {} };
  process.on('exit', stop);
  await waitServer(15000);

  let { w, d, dom } = await load('en');
  const h1en = txt(d, '#landing h1');
  ok('landing h1 en is English', /module/i.test(h1en) && !/[\u4e00-\u9fff]/.test(h1en), h1en);
  const cardsEn = Array.from(d.querySelectorAll('.module-card b')).map(x => x.textContent.trim());
  ok('module cards en have no CJK', cardsEn.length > 0 && cardsEn.every(s => !/[\u4e00-\u9fff]/.test(s)),
    JSON.stringify(cardsEn));
  const secH2en = txt(d, '#landing section.sec h2');
  ok('landing section h2 en has no CJK', secH2en.length > 0 && !/[\u4e00-\u9fff]/.test(secH2en), secH2en);

  w.PVDB_i18n.setLang('zh');
  await sleep(400);
  const h1zh = txt(d, '#landing h1');
  ok('landing h1 zh is Chinese', /[\u4e00-\u9fff]/.test(h1zh) && !/·/.test(h1zh), h1zh);
  const cardsZh = Array.from(d.querySelectorAll('.module-card b')).map(x => x.textContent.trim());
  ok('module cards zh are single-line no separator', cardsZh.length > 0 && cardsZh.every(s => !/·/.test(s)),
    JSON.stringify(cardsZh));
  const secH2zh = txt(d, '#landing section.sec h2');
  ok('landing section h2 zh has no ASCII word', !/[A-Za-z]{2,}/.test(secH2zh), secH2zh);

  dom.window.close();

  // direct zh load
  ({ w, d, dom } = await load('zh'));
  const h1zh0 = txt(d, '#landing h1');
  ok('fresh zh load h1', /[\u4e00-\u9fff]/.test(h1zh0) && !/·/.test(h1zh0), h1zh0);
  dom.window.close();

  stop();
  console.log(failures ? '\n' + failures + ' FAILURE(S)' : '\nALL PASS');
  process.exit(failures ? 1 : 0);
})();
