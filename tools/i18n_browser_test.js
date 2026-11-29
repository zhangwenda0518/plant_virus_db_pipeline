// jsdom-based functional test of the language toggle on key pages
const { JSDOM } = require(String.raw`C:\Users\17711\AppData\Roaming\npm\node_modules\jsdom`);
const http = require('http');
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

async function testPage(path, checks) {
  const html = await get(path);
  const dom = new JSDOM(html, { url: BASE + path, runScripts: 'outside-only', pretendToBeVisual: true });
  const { window } = dom;
  // pre-set language preference
  window.localStorage.setItem('pvdb_lang', 'zh');
  // run i18n.js from disk
  const fs = require('fs');
  const i18n = fs.readFileSync(String.raw`D:\桌面\C-host_classify\plant_virus_db_pipeline\docs\i18n.js`, 'utf-8');
  window.eval(i18n);
  // fire DOMContentLoaded handlers
  window.document.dispatchEvent(new window.Event('DOMContentLoaded', { bubbles: true }));
  const out = { path, ok: [], bad: [] };
  for (const c of checks) {
    const el = window.document.querySelector(c.sel);
    let txt = el ? (el.textContent || '').trim().slice(0, 60) : '(missing)';
    if (c.want && txt.includes(c.want)) out.ok.push(c.sel + ' -> ' + txt);
    else out.bad.push(c.sel + ' got: ' + txt + ' want~' + c.want);
  }
  out.lang = window.document.documentElement.lang;
  out.btn = (window.document.getElementById('pvdb-lang-btn') || {}).textContent;
  return out;
}

(async () => {
  const cases = [
    ['/relations/host/actinidia-chinensis/index.html', [
      { sel: 'span.kind', want: '宿主' },
      { sel: '.kpi .kpi span', want: '病毒记录' },
      { sel: 'h1', want: 'Actinidia' },
    ]],
    ['/relations/mode/non-persistent/index.html', [
      { sel: 'h2[data-i18n="Partners|相关实体"]', want: '相关实体' },
      { sel: 'span.kind', want: '持久性' },
    ]],
    ['/coverage/index.html', [
      { sel: 'h2[data-i18n="Gap by dimension|各维度缺口"]', want: '各维度缺口' },
      { sel: '#gap option', want: '全部' },
    ]],
    ['/taxa/index.html', [
      { sel: 'span[data-i18n="family|科"]', want: '科' },
    ]],
    ['/index.html', [
      { sel: 'h1', want: '病毒' },
    ]],
  ];
  for (const [path, checks] of cases) {
    const r = await testPage(path, checks);
    console.log('====', r.path, 'html.lang =', r.lang, 'toggle =', JSON.stringify(r.btn));
    r.ok.forEach(x => console.log('  OK  ', x));
    r.bad.forEach(x => console.log('  FAIL', x));
  }
  process.exit(0);
})().catch(e => { console.error('ERR', e); process.exit(1); });
