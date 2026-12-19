/* Smoke test: /relations/hosts/ bilingual rendering + PVDB_onLangChange chain.
 *
 *   node tools/test_hosts_i18n.js
 *
 * Starts a local http.server on src/web/site/ (port 8791), loads the page with jsdom,
 * waits for app.js to finish its fetches, then checks KPI / table header /
 * pager / filter count / modal copy in en and zh, and finally simulates a
 * language switch through PVDB_i18n.setLang() -> PVDB_onLangChange.
 */
'use strict';
const path = require('path');
const fs = require('fs');
const http = require('http');
const { spawn } = require('child_process');
const { JSDOM, VirtualConsole } = require(String.raw`C:\Users\17711\AppData\Roaming\npm\node_modules\jsdom`);

const ROOT = path.resolve(__dirname, '..');
const DOCS = path.join(ROOT, 'src/web/site');
const PORT = 8791;
const BASE = 'http://127.0.0.1:' + PORT;
const PAGE = BASE + '/relations/hosts/';

function sleep(ms) { return new Promise(r => setTimeout(r, ms)); }

function waitServer(timeoutMs) {
  const t0 = Date.now();
  return new Promise((resolve, reject) => {
    (function tick() {
      http.get(BASE + '/relations/hosts/', res => { res.resume(); resolve(); })
        .on('error', () => {
          if (Date.now() - t0 > timeoutMs) return reject(new Error('server did not start'));
          setTimeout(tick, 150);
        });
    })();
  });
}

async function waitFor(fn, timeoutMs, label) {
  const t0 = Date.now();
  for (;;) {
    let v = null;
    try { v = fn(); } catch (e) { v = null; }
    if (v) return v;
    if (Date.now() - t0 > timeoutMs) throw new Error('timeout waiting for ' + label);
    await sleep(120);
  }
}

const results = [];
function check(name, got, want) {
  const ok = String(got).indexOf(want) !== -1;
  results.push({ ok, name, got: String(got).slice(0, 160), want });
  console.log((ok ? 'PASS ' : 'FAIL ') + name + ' -> ' + JSON.stringify(String(got).slice(0, 160)));
  return ok;
}

/* index.html inline script sanity: only the JSON-LD block, must parse. */
function checkInlineScripts() {
  const html = fs.readFileSync(path.join(DOCS, 'relations/hosts/index.html'), 'utf8');
  const re = /<script\b([^>]*)>([\s\S]*?)<\/script>/gi;
  let m, inline = 0, js = 0, jsonld = 0;
  const opens = (html.match(/<script\b/gi) || []).length;
  const closes = (html.match(/<\/script>/gi) || []).length;
  while ((m = re.exec(html))) {
    const attrs = m[1] || '';
    const body = m[2] || '';
    if (/\bsrc\s*=/.test(attrs) || !body.trim()) continue;
    inline++;
    if (/application\/ld\+json/i.test(attrs)) {
      jsonld++;
      JSON.parse(body);
    } else {
      js++;
      new Function(body); // syntax-only parse
    }
  }
  check('inline scripts: <script> tags balanced', opens === closes ? 'ok' : opens + ' vs ' + closes, 'ok');
  check('inline scripts: JSON-LD parses (' + jsonld + ' block, ' + js + ' JS block)',
        inline === jsonld ? 'ok' : 'unexpected js=' + js, 'ok');
}

async function main() {
  checkInlineScripts();

  const py = spawn('python', ['-m', 'http.server', String(PORT), '--bind', '127.0.0.1', '--directory', DOCS],
                   { cwd: ROOT, stdio: 'ignore' });
  const stop = () => { try { py.kill(); } catch (e) {} };
  process.on('exit', stop);
  await waitServer(8000);

  const vc = new VirtualConsole();
  const pageErrors = [];
  vc.on('jsdomError', e => pageErrors.push(String(e && e.message || e)));
  vc.on('error', (...a) => pageErrors.push(a.join(' ')));

  const dom = await JSDOM.fromURL(PAGE, {
    runScripts: 'dangerously',
    resources: 'usable',
    pretendToBeVisual: true,
    virtualConsole: vc,
    beforeParse(window) {
      window.fetch = function (u, opts) {
        const url = (typeof u === 'string') ? new URL(u, PAGE).toString() : u;
        return fetch(url, opts);
      };
    }
  });
  const w = dom.window, d = w.document;
  const txt = sel => { const el = d.querySelector(sel); return el ? el.textContent.replace(/\s+/g, ' ').trim() : '(missing)'; };
  const attr = (sel, a) => { const el = d.querySelector(sel); return el ? el.getAttribute(a) : '(missing)'; };

  await waitFor(() => d.querySelectorAll('#kpis .kpi').length === 6, 30000, 'KPI cards');
  await waitFor(() => d.querySelectorAll('#tbody tr').length > 1, 30000, 'table rows');

  console.log('\n--- EN (default) ---');
  check('KPI[0] label', txt('#kpis .kpi:nth-child(1) span'), 'Hosts');
  check('KPI[4] label', txt('#kpis .kpi:nth-child(5) span'), 'Cultivated hosts');
  check('table header Host', txt('th[data-i18n="Host|寄主"]'), 'Host');
  check('table header Viruses', txt('th[data-i18n="Viruses|病毒数"]'), 'Viruses');
  check('Viruses th title (en)', attr('th[data-i18n="Viruses|病毒数"]', 'title'), 'GenBank virus count + literature supplements');
  check('count line', txt('#cnt'), 'hosts ·');
  check('pager', txt('#pager'), 'Page 1 /');
  check('pager rows', txt('#pager'), 'rows');
  check('tree rendered', d.querySelectorAll('#htree .row').length > 3 ? 'ok' : 'empty', 'ok');
  check('top families', txt('#topfams'), 'hosts ·');

  /* filter first, so the switch can prove filters survive re-render */
  const q = d.getElementById('q');
  q.value = 'Solanum';
  q.dispatchEvent(new w.Event('input', { bubbles: true }));
  await waitFor(() => txt('#cnt b') !== '(missing)' && txt('#cnt b') !== '3,260', 8000, 'filter applied');
  const enCnt = txt('#cnt');
  const enPage = w.__hosts && w.__hosts.page;
  console.log('  filtered count line: ' + enCnt);

  console.log('\n--- switch to ZH via PVDB_i18n.setLang ---');
  check('localStorage before', w.localStorage.getItem('pvdb_lang') || '(unset)', '(unset)');
  let hookCalls = 0;
  const prevHook = w.PVDB_onLangChange;
  w.PVDB_onLangChange = function (L) { hookCalls++; return prevHook.call(this, L); };
  w.PVDB_i18n.setLang('zh');
  await sleep(250);

  check('hook invoked through chain', hookCalls, '1');
  check('KPI[0] label zh', txt('#kpis .kpi:nth-child(1) span'), '寄主');
  check('KPI[1] label zh', txt('#kpis .kpi:nth-child(2) span'), '科');
  check('table header Host zh', txt('th[data-i18n="Host|寄主"]'), '寄主');
  check('table header Viruses zh', txt('th[data-i18n="Viruses|病毒数"]'), '病毒数');
  check('Viruses th title (zh)', attr('th[data-i18n="Viruses|病毒数"]', 'title'), '点击数字弹窗看完整清单');
  check('count line zh', txt('#cnt'), '个寄主');
  check('pager zh', txt('#pager'), '第 1');
  check('pager rows zh', txt('#pager'), '行');
  check('top families zh', txt('#topfams'), '个寄主 ·');
  check('search input value kept', d.getElementById('q').value, 'Solanum');
  check('state.page kept', String(w.__hosts.page), String(enPage));
  check('row count kept (approx)', txt('#cnt').split(' ')[0], enCnt.split(' ')[0]);
  check('facet first option zh', txt('#cat option:first-child'), '全部类别');
  check('facet fam value kept', d.getElementById('cat').value, w.__hosts.cat);

  console.log('\n--- ZH modal (host virus list) ---');
  const vbtn = d.querySelector('#tbody button.vcount');
  check('virus-count button present', vbtn ? 'yes' : 'no', 'yes');
  vbtn.dispatchEvent(new w.MouseEvent('click', { bubbles: true }));
  await sleep(60);
  check('modal opens', d.querySelector('.hmodal') && !d.querySelector('.hmodal').hidden ? 'shown' : 'hidden', 'shown');
  check('modal title zh', txt('.hmodal .mh'), '病毒清单 ·');
  check('modal head zh', txt('.hmodal .msub'), '文献补充');
  w.PVDB_i18n.setLang('en');
  await sleep(120);
  check('modal re-rendered in en', txt('.hmodal .mh'), 'Virus list ·');
  check('modal back to en head', txt('.hmodal .msub'), 'literature supplement');
  const modalX = d.querySelector('.hmodal-x');
  if (modalX) modalX.dispatchEvent(new w.MouseEvent('click', { bubbles: true }));
  await sleep(60);
  check('modal closed', d.querySelector('.hmodal').hidden ? 'closed' : 'open', 'closed');

  console.log('\n--- back to EN ---');
  check('KPI[0] label en', txt('#kpis .kpi:nth-child(1) span'), 'Hosts');
  check('count line en', txt('#cnt'), 'hosts ·');
  check('pager en', txt('#pager'), 'Page 1 /');
  check('facet first option en', txt('#cat option:first-child'), 'All categories');
  check('localStorage after', w.localStorage.getItem('pvdb_lang'), 'en');

  console.log('\n--- taxon chip re-render (tree selection survives switch) ---');
  const famRow = d.querySelector('#htree .row[data-rank="1"]');
  check('family row present', famRow ? 'yes' : 'no', 'yes');
  famRow.dispatchEvent(new w.MouseEvent('click', { bubbles: true }));
  await sleep(120);
  check('tchip en', txt('#tchip'), 'Family:');
  check('tchip clear en', txt('#tchip'), 'Clear ×');
  const taxon = String(w.__hosts.taxon && w.__hosts.taxon.name);
  w.PVDB_i18n.setLang('zh');
  await sleep(200);
  check('tchip zh', txt('#tchip'), '科:');
  check('tchip clear zh', txt('#tchip'), '清除 ×');
  check('taxon kept across switch', String(w.__hosts.taxon && w.__hosts.taxon.name), taxon);
  check('tree expansion kept', d.querySelectorAll('#htree .row.open').length > 0 ? 'ok' : 'collapsed', 'ok');
  const tclear = d.getElementById('tclear');
  if (tclear) tclear.dispatchEvent(new w.MouseEvent('click', { bubbles: true }));
  await sleep(120);
  check('tchip cleared', d.getElementById('tchip').className, 'tchip');

  console.log('\n--- empty state ---');
  const q2 = d.getElementById('q');
  q2.value = 'zzzzzz';
  q2.dispatchEvent(new w.Event('input', { bubbles: true }));
  await waitFor(() => txt('#tbody').indexOf('寄主') !== -1, 8000, 'empty state zh');
  check('empty state zh', txt('#tbody'), '没有符合条件的寄主。');
  w.PVDB_i18n.setLang('en');
  await sleep(300);
  check('empty state en', txt('#tbody'), 'No hosts match this filter.');
  q2.value = '';
  q2.dispatchEvent(new w.Event('input', { bubbles: true }));
  await sleep(400);

  console.log('\n--- evidence modal + virus detail modal ---');
  w.PVDB_i18n.setLang('zh');
  await sleep(200);
  const evbtn = d.querySelector('#tbody button.evbtn');
  check('evidence button present', evbtn ? 'yes' : 'no', 'yes');
  if (evbtn) {
    evbtn.dispatchEvent(new w.MouseEvent('click', { bubbles: true }));
    await sleep(80);
    check('evidence modal title zh', txt('.hmodal .mh'), '文献证据 ·');
    check('evidence modal section zh', txt('.hmodal'), 'LIT-AUDIT');
    const evHost = evbtn.getAttribute('data-evhost');
    w.PVDB_i18n.setLang('en');
    await sleep(150);
    check('evidence modal title en', txt('.hmodal .mh'), 'Literature evidence ·');
    check('evidence modal host kept', txt('.hmodal .mh'), evHost);
    const x2 = d.querySelector('.hmodal-x');
    if (x2) x2.dispatchEvent(new w.MouseEvent('click', { bubbles: true }));
    await sleep(60);
  }

  w.PVDB_i18n.setLang('zh');
  await sleep(200);
  const vbtn2 = d.querySelector('#tbody button.vcount');
  vbtn2.dispatchEvent(new w.MouseEvent('click', { bubbles: true }));
  await sleep(80);
  const vlink = d.querySelector('.hmodal button.vlink');
  check('virus name link present', vlink ? 'yes' : 'no', 'yes');
  if (vlink) {
    vlink.dispatchEvent(new w.MouseEvent('click', { bubbles: true }));
    await sleep(80);
    check('virus modal back zh', txt('.hmodal .mback'), '返回');
    check('virus modal grid zh', txt('.hmodal .mgrid'), '科');
    check('virus modal section zh', txt('.hmodal h4'), '文献证据');
    w.PVDB_i18n.setLang('en');
    await sleep(150);
    check('virus modal back en', txt('.hmodal .mback'), 'Back to');
    check('virus modal grid en', txt('.hmodal .mgrid'), 'Family');
    const x3 = d.querySelector('.hmodal-x');
    if (x3) x3.dispatchEvent(new w.MouseEvent('click', { bubbles: true }));
    await sleep(60);
    check('virus modal closed', d.querySelector('.hmodal').hidden ? 'closed' : 'open', 'closed');
  }
  w.PVDB_i18n.setLang('zh');
  await sleep(120);

  const bad = results.filter(r => !r.ok);
  console.log('\n==== ' + (results.length - bad.length) + ' passed, ' + bad.length + ' failed ====');
  if (bad.length) bad.forEach(b => console.log('  FAILED: ' + b.name + ' got=' + b.got + ' want~=' + b.want));

  /* Second pass: fresh load with pvdb_lang=zh already in localStorage. */
  console.log('\n--- fresh page load with lang=zh ---');
  const vc2 = new VirtualConsole();
  const dom2 = await JSDOM.fromURL(PAGE, {
    runScripts: 'dangerously',
    resources: 'usable',
    pretendToBeVisual: true,
    virtualConsole: vc2,
    beforeParse(window) {
      window.localStorage.setItem('pvdb_lang', 'zh');
      window.fetch = function (u, opts) {
        const url = (typeof u === 'string') ? new URL(u, PAGE).toString() : u;
        return fetch(url, opts);
      };
    }
  });
  const w2 = dom2.window, d2 = dom2.window.document;
  const txt2 = sel => { const el = d2.querySelector(sel); return el ? el.textContent.replace(/\s+/g, ' ').trim() : '(missing)'; };
  await waitFor(() => d2.querySelectorAll('#kpis .kpi').length === 6, 30000, 'KPI cards (zh load)');
  await waitFor(() => d2.querySelectorAll('#tbody tr').length > 1, 30000, 'table rows (zh load)');
  check('zh load: html lang', d2.documentElement.getAttribute('lang'), 'zh-CN');
  check('zh load: KPI[0]', txt2('#kpis .kpi:nth-child(1) span'), '寄主');
  check('zh load: table header', txt2('th[data-i18n="Host|寄主"]'), '寄主');
  check('zh load: pager', txt2('#pager'), '第 1');
  check('zh load: count line', txt2('#cnt'), '个寄主');
  check('zh load: facet option', txt2('#cat option:first-child'), '全部类别');
  check('zh load: footer', txt2('footer'), '宿主树由本地宿主范围数据');
  check('zh load: HOST TREE label', txt2('.treecol .th span'), '寄主树');

  const bad2 = results.filter(r => !r.ok);
  console.log('\n==== FINAL: ' + (results.length - bad2.length) + ' passed, ' + bad2.length + ' failed ====');
  if (bad2.length) bad2.forEach(b => console.log('  FAILED: ' + b.name + ' got=' + b.got + ' want~=' + b.want));
  if (pageErrors.length) {
    console.log('page errors (non fatal unless above failed):');
    pageErrors.slice(0, 8).forEach(e => console.log('  ! ' + e));
  }
  dom2.window.close();
  dom.window.close();
  stop();
  process.exit(bad2.length ? 1 : 0);
}

main().catch(e => { console.error('TEST ERROR', e); process.exit(1); });
