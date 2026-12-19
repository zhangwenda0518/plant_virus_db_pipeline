const { JSDOM } = require(String.raw`C:\Users\17711\AppData\Roaming\npm\node_modules\jsdom`);
const http = require('http');
const fs = require('fs');
const BASE = 'http://127.0.0.1:8789';
function get(path) {
  return new Promise((resolve, reject) => {
    http.get(BASE + path, res => {
      let d = '';
      res.on('data', c => d += c);
      res.on('end', () => resolve(d));
    }).on('error', reject);
  });
}
async function run(path, lang, checks) {
  const html = await get(path);
  const dom = new JSDOM(html, { url: BASE + path, runScripts: 'outside-only', pretendToBeVisual: true });
  const { window } = dom;
  window.localStorage.setItem('pvdb_lang', lang);
  window.eval(fs.readFileSync(String.raw`D:\桌面\C-host_classify\plant_virus_db_pipeline\docs\i18n.js`, 'utf-8'));
  window.document.dispatchEvent(new window.Event('DOMContentLoaded', { bubbles: true }));
  const res = { path, lang, ok: [], bad: [] };
  for (const c of checks) {
    const el = window.document.querySelector(c.sel);
    const txt = el ? (el.textContent || '').trim().slice(0, 50) : '(missing)';
    (txt.includes(c.want) ? res.ok : res.bad).push(c.sel + ' -> ' + txt);
  }
  return res;
}
(async () => {
  const cases = [
    ['/docking/index.html', 'en', [{ sel: 'h1', want: 'Docking Workbench' }]],
    ['/docking/index.html', 'zh', [{ sel: 'h1', want: '分子对接工作台' }]],
    ['/qpd/index.html', 'en', [{ sel: 'h1', want: 'QPD' }]],
    ['/qpd/index.html', 'zh', [{ sel: 'h1', want: 'QPD' }]],
    ['/control/index.html', 'zh', [{ sel: 'h1', want: '防控' }]],
    ['/help/orfann.html', 'zh', [{ sel: 'h1', want: 'ORF' }]],
    ['/genes/chem/index.html', 'en', [{ sel: 'h1', want: 'Antiviral Chemistry' }]],
    ['/methods.html', 'en', [{ sel: 'h1', want: 'Methods' }]],
    ['/methods.html', 'zh', [{ sel: 'h1', want: '方法' }]],
    ['/taxa/index.html', 'zh', [{ sel: 'option[data-i18n="family|科"]', want: '科' }]],
    ['/mirna/index.html', 'zh', [{ sel: 'h1', want: 'miRNA' }]],
    ['/alerts/index.html', 'zh', [{ sel: 'h1', want: '疫情' }]],
    ['/features/index.html', 'zh', [{ sel: 'h1', want: '序列特征' }]],
    ['/relations/mode/non-persistent/index.html', 'zh', [{ sel: 'span.kind', want: '持久性' }]],
    ['/relations/host/actinidia-chinensis/', 'zh', [{ sel: 'span.kind', want: '宿主' }]],
    ['/coverage/index.html', 'zh', [{ sel: 'h2[data-i18n="Gap by dimension|各维度缺口"]', want: '各维度缺口' }]],
  ];
  let pass = 0, fail = 0;
  for (const [p, lang, checks] of cases) {
    const r = await run(p, lang, checks);
    const ok = r.bad.length === 0;
    ok ? pass++ : fail++;
    console.log((ok ? 'PASS' : 'FAIL'), r.lang, p);
    r.bad.forEach(x => console.log('   bad:', x));
    r.ok.forEach(x => console.log('   ok :', x));
  }
  console.log('----', pass, 'passed,', fail, 'failed');
  process.exit(0);
})().catch(e => { console.error(e); process.exit(1); });
