// Test toggle click: en->zh->en round trip + zh-first page (docking) in en mode
const { JSDOM } = require(String.raw`C:\Users\17711\AppData\Roaming\npm\node_modules\jsdom`);
const http = require('http');
const fs = require('fs');
const BASE = 'http://127.0.0.1:8788';
function get(path) {
  return new Promise((resolve, reject) => {
    http.get(BASE + path, res => {
      let d = '';
      res.on('data', c => d += c);
      res.on('end', () => resolve(d));
    }).on('error', reject);
  });
}
async function run(path, startLang, clicks, checks) {
  const html = await get(path);
  const dom = new JSDOM(html, { url: BASE + path, runScripts: 'outside-only', pretendToBeVisual: true });
  const { window } = dom;
  window.localStorage.setItem('pvdb_lang', startLang);
  window.eval(fs.readFileSync(String.raw`D:\桌面\C-host_classify\plant_virus_db_pipeline\docs\i18n.js`, 'utf-8'));
  window.document.dispatchEvent(new window.Event('DOMContentLoaded', { bubbles: true }));
  const btn = window.document.getElementById('pvdb-lang-btn');
  const log = [];
  const snap = () => {
    const o = {};
    for (const [k, sel] of Object.entries(checks)) {
      const el = window.document.querySelector(sel);
      o[k] = el ? (el.textContent || '').trim().slice(0, 40) : '(missing)';
    }
    return o;
  };
  log.push({ state: 'init', ...snap() });
  for (let i = 0; i < clicks; i++) {
    btn.click();
    log.push({ state: 'click' + (i + 1), ...snap() });
  }
  return log;
}
(async () => {
  // 1. coverage page: en -> zh -> en
  console.log(JSON.stringify(await run('/coverage/index.html', 'en', 2, {
    gap: 'h2[data-i18n="Gap by dimension|各维度缺口"]',
    opt: '#gap option',
    btn: '#pvdb-lang-btn',
  }), null, 1));
  // 2. docking (zh-first page) in EN mode
  console.log(JSON.stringify(await run('/docking/index.html', 'en', 0, {
    h1: 'h1',
    btn: '#pvdb-lang-btn',
  }), null, 1));
})();
