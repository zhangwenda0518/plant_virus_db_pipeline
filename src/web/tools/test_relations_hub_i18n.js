'use strict';
/* jsdom smoke test: src/web/site/relations/index.html bilingual inline rendering.
 *
 * Prereq (serve src/web/site/):
 *   cd docs && python -m http.server 8792 --bind 127.0.0.1
 * Run:
 *   node tools/test_relations_hub_i18n.js
 *
 * Covers: en/zh KPI + table header + tab placeholder, chained
 * PVDB_onLangChange re-render, and preservation of q / family / page / tab.
 */
const { JSDOM } = require(String.raw`C:\Users\17711\AppData\Roaming\npm\node_modules\jsdom`);
const http = require('http');
const fs = require('fs');
const path = require('path');

const BASE = 'http://127.0.0.1:8792';
const I18N_JS = path.resolve(__dirname, '..', 'src/web/site', 'i18n.js');

function get(p) {
  return new Promise((resolve, reject) => {
    http.get(BASE + p, (res) => {
      const chunks = [];
      res.on('data', (c) => chunks.push(c));
      res.on('end', () => resolve({
        status: res.statusCode,
        body: Buffer.concat(chunks).toString('utf8')
      }));
    }).on('error', reject);
  });
}

function makeFetch(win) {
  return function (url) {
    const u = String(url);
    const full = /^https?:/.test(u) ? u : BASE + u;
    return new Promise((resolve, reject) => {
      http.get(full, (res) => {
        const chunks = [];
        res.on('data', (c) => chunks.push(c));
        res.on('end', () => {
          const buf = Buffer.concat(chunks);
          resolve({
            ok: res.statusCode >= 200 && res.statusCode < 300,
            status: res.statusCode,
            json: () => Promise.resolve(JSON.parse(buf.toString('utf8'))),
            text: () => Promise.resolve(buf.toString('utf8'))
          });
        });
      }).on('error', reject);
    });
  };
}

function sleep(ms) { return new Promise((r) => setTimeout(r, ms)); }
async function waitFor(fn, label, timeout) {
  const t0 = Date.now();
  while (Date.now() - t0 < (timeout || 15000)) {
    try { if (fn()) return true; } catch (e) { /* retry */ }
    await sleep(40);
  }
  throw new Error('timeout waiting for ' + label);
}

function text(el) { return el ? String(el.textContent || '').trim() : ''; }

function fire(win, el, type) {
  el.dispatchEvent(new win.Event(type, { bubbles: true }));
}

async function loadPage(lang) {
  const res = await get('/relations/');
  if (res.status !== 200) throw new Error('GET /relations/ -> ' + res.status);
  const dom = new JSDOM(res.body, {
    url: BASE + '/relations/',
    runScripts: 'outside-only',
    pretendToBeVisual: true
  });
  const win = dom.window;
  win.localStorage.setItem('pvdb_lang', lang);
  win.fetch = makeFetch(win);
  /* sentinel: the page must chain to the previously installed hook, not replace it */
  win.__prevHookCalls = 0;
  win.PVDB_onLangChange = function () { win.__prevHookCalls++; };

  win.eval(fs.readFileSync(I18N_JS, 'utf8'));

  const m = res.body.match(/<script>\s*'use strict';[\s\S]*?<\/script>/);
  if (!m) throw new Error('inline relations script not found');
  win.eval(m[0].replace(/^<script>/, '').replace(/<\/script>$/, ''));

  await waitFor(() => win.document.querySelectorAll('#kpis .kpi').length === 8, 'KPIs');
  await waitFor(() => win.document.querySelectorAll('#tableWrap tbody tr').length > 0, 'table rows');
  return win;
}

const results = [];
function check(name, cond, detail) {
  results.push({ name, ok: !!cond, detail: detail == null ? '' : String(detail) });
}

function kpiText(d) { return text(d.querySelector('#kpis .kpi')); }
function headText(d, key) { return text(d.querySelector('#tableWrap th[data-k="' + key + '"]')); }
function activeTab(d) {
  const b = d.querySelector('#tabs button.on');
  return b ? b.getAttribute('data-tab') : '(none)';
}

(async () => {
  /* ---------- english page ---------- */
  let w = await loadPage('en');
  let d = w.document;
  check('en: KPI label', kpiText(d).includes('GenBank sequences'), kpiText(d));
  check('en: virus name header', headText(d, 'name') === 'Virus', headText(d, 'name'));
  check('en: tab placeholder', d.getElementById('q').placeholder.includes('Search virus name'), d.getElementById('q').placeholder);
  check('en: active tab', activeTab(d) === 'virus', activeTab(d));

  /* set q + family + page 2, then switch language and verify nothing resets */
  const q = d.getElementById('q');
  q.value = 'Closter';
  fire(w, q, 'input');

  const famSel = d.getElementById('fFam');
  const famVal = Array.prototype.some.call(famSel.options, (o) => o.value === 'Closteroviridae')
    ? 'Closteroviridae' : famSel.options[1].value;
  famSel.value = famVal;
  fire(w, famSel, 'change');

  const p2 = d.querySelector('#pager button[data-p="2"]');
  if (p2 && !p2.disabled) p2.click();
  const pageBefore = text(d.querySelector('#pager span b'));
  const rowsBefore = d.querySelectorAll('#tableWrap tbody tr').length;
  const countBefore = text(d.getElementById('count'));
  check('en: filtered rows before switch', rowsBefore > 0 && rowsBefore <= 50, rowsBefore);
  check('en: page 2 before switch', pageBefore === '2', pageBefore);

  w.PVDB_i18n.setLang('zh');
  check('zh: previous hook chained', w.__prevHookCalls > 0, w.__prevHookCalls);
  check('zh: KPI label', kpiText(d).includes('GenBank 序列（条）'), kpiText(d));
  check('zh: virus name header', headText(d, 'name') === '病毒', headText(d, 'name'));
  check('zh: tab placeholder', d.getElementById('q').placeholder.includes('搜索病毒名'), d.getElementById('q').placeholder);
  check('zh: q preserved', d.getElementById('q').value === 'Closter', d.getElementById('q').value);
  const famAfter = d.getElementById('fFam');
  check('zh: family preserved', famAfter && famAfter.value === famVal, famAfter && famAfter.value);
  check('zh: page preserved', text(d.querySelector('#pager span b')) === pageBefore, text(d.querySelector('#pager span b')));
  check('zh: row count preserved', d.querySelectorAll('#tableWrap tbody tr').length === rowsBefore,
    d.querySelectorAll('#tableWrap tbody tr').length);
  check('zh: count line keeps filter', text(d.getElementById('count')).includes('Closter'), text(d.getElementById('count')));
  check('zh: count line localised', text(d.getElementById('count')).includes('条'),
    countBefore + ' -> ' + text(d.getElementById('count')));

  w.PVDB_i18n.setLang('en');
  check('en again: header', headText(d, 'name') === 'Virus', headText(d, 'name'));
  check('en again: q still', d.getElementById('q').value === 'Closter', d.getElementById('q').value);
  check('en again: page still', text(d.querySelector('#pager span b')) === pageBefore,
    text(d.querySelector('#pager span b')));

  /* ---------- zh-first load ---------- */
  w = await loadPage('zh');
  d = w.document;
  check('zh load: KPI label', kpiText(d).includes('GenBank 序列（条）'), kpiText(d));
  check('zh load: header', headText(d, 'name') === '病毒', headText(d, 'name'));
  check('zh load: placeholder', d.getElementById('q').placeholder.includes('搜索病毒名'), d.getElementById('q').placeholder);

  /* ---------- tab state + tab-specific placeholder ---------- */
  w = await loadPage('en');
  d = w.document;
  d.querySelector('#tabs button[data-tab="host"]').click();
  check('tab: host active', activeTab(d) === 'host', activeTab(d));
  check('tab: host header en', headText(d, 'name') === 'Host', headText(d, 'name'));
  check('tab: host placeholder en', d.getElementById('q').placeholder.includes('Search host name'),
    d.getElementById('q').placeholder);

  w.PVDB_i18n.setLang('zh');
  check('tab: host still active after switch', activeTab(d) === 'host', activeTab(d));
  check('tab: host header zh', headText(d, 'name') === '宿主', headText(d, 'name'));
  check('tab: host placeholder zh', d.getElementById('q').placeholder.includes('搜索宿主名'),
    d.getElementById('q').placeholder);
  check('tab: tree hint zh', text(d.getElementById('treeHint')) === '目 → 科 → 属 → 种',
    text(d.getElementById('treeHint')));
  check('tab: family select zh', text(d.querySelector('#fFam option')) === '全部科 Family',
    text(d.querySelector('#fFam option')));

  /* ---------- mode tab (renderModeSections) ---------- */
  w = await loadPage('en');
  d = w.document;
  d.querySelector('#tabs button[data-tab="mode"]').click();
  check('mode en: section header', text(d.querySelector('#tableWrap .mblock thead th')) === 'Mode',
    text(d.querySelector('#tableWrap .mblock thead th')));
  check('mode en: count line', text(d.getElementById('count')).includes('mode labels'),
    text(d.getElementById('count')));

  w.PVDB_i18n.setLang('zh');
  check('mode zh: section header', text(d.querySelector('#tableWrap .mblock thead th')) === '传播方式',
    text(d.querySelector('#tableWrap .mblock thead th')));
  check('mode zh: count line', text(d.getElementById('count')).includes('个传播方式标签'),
    text(d.getElementById('count')));
  check('mode zh: layer heading', text(d.querySelector('#tableWrap .mblock h3')).includes('持久性'),
    text(d.querySelector('#tableWrap .mblock h3')));

  /* ---------- modal re-render on language switch ---------- */
  w = await loadPage('en');
  d = w.document;
  const firstRow = d.querySelector('#tableWrap tbody tr[data-name]');
  firstRow.click();
  await waitFor(() => !d.getElementById('modal').hidden && d.querySelector('#modalBody .msub'), 'virus modal');
  check('modal en: msub', text(d.querySelector('#modalBody .msub')).includes('GenBank host layer primary'),
    text(d.querySelector('#modalBody .msub')));

  w.PVDB_i18n.setLang('zh');
  await waitFor(() => text(d.querySelector('#modalBody .msub')).includes('GenBank 宿主层为主'), 'modal zh');
  check('modal zh: msub', text(d.querySelector('#modalBody .msub')).includes('GenBank 宿主层为主'),
    text(d.querySelector('#modalBody .msub')));
  check('modal zh: still open', !d.getElementById('modal').hidden);

  /* ---------- report ---------- */
  let bad = 0;
  for (const r of results) {
    if (!r.ok) bad++;
    console.log((r.ok ? 'PASS ' : 'FAIL ') + r.name + (r.detail ? '  [' + r.detail + ']' : ''));
  }
  console.log('\n' + (results.length - bad) + '/' + results.length + ' checks passed');
  process.exit(bad ? 1 : 0);
})().catch((e) => {
  console.error('ERROR', e && e.stack ? e.stack : e);
  process.exit(1);
});
