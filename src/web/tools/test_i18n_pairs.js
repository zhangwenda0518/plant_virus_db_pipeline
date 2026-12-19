/* Smoke test: hardcoded "English｜中文" pairs collapse to one language.
 *
 *   node tools/test_i18n_pairs.js
 *
 * Covers static text, title/placeholder/aria-label attributes, dynamic
 * innerHTML insertion (MutationObserver path), and the language toggle.
 */
'use strict';
const fs = require('fs');
const path = require('path');
const { JSDOM } = require(String.raw`C:\Users\17711\AppData\Roaming\npm\node_modules\jsdom`);

const ROOT = path.resolve(__dirname, '..');
const i18nSrc = fs.readFileSync(path.join(ROOT, 'src/web/site', 'i18n.js'), 'utf8');

function sleep(ms) { return new Promise(r => setTimeout(r, ms)); }

let failures = 0;
function eq(label, got, want) {
  const ok = got === want;
  if (!ok) failures++;
  console.log((ok ? 'PASS' : 'FAIL') + '  ' + label + (ok ? '' : '  got=' + JSON.stringify(got) + ' want=' + JSON.stringify(want)));
}

(async function main() {
  const dom = new JSDOM(`<!doctype html><html><head>
<title>Virus-Evolution｜病毒进化 — VGV</title>
</head><body>
<h1 id="h1">Virus-Evolution｜病毒进化</h1>
<button id="btn" title="Collapse sidebar｜收起侧栏" aria-label="Collapse sidebar｜收起侧栏">Collapse｜收起</button>
<p id="plain">Regions｜地区</p>
<p id="both-en">A｜B</p>
<p id="both-zh">中文｜中文</p>
<p id="three">A｜B｜C</p>
<p id="label-value">病毒清单 · Solanum lycopersicum</p>
<p id="slash">Global search / 全局检索</p>
<p id="slash-tax">Potyviridae / Potyvirus · 数据快照</p>
<aside id="ariael" aria-label="Filters · 筛选" data-i18n-aria="Filters|筛选">x</aside>
<span data-i18n="Animal/insect viruses|Animal/insect viruses / 动物昆虫病毒" id="bk">Animal/insect viruses</span>
<span data-i18n="Task Center|任务中心" id="tag">Task Center</span>
<svg width="200" height="30"><text id="svgtxt" x="0" y="20">Collection date｜采集时间</text></svg>
</body></html>`, { url: 'http://localhost/', runScripts: 'outside-only' });

  const w = dom.window;
  w.eval(i18nSrc);
  await sleep(30);

  // default language is en
  eq('default lang', w.PVDB_i18n.lang(), 'en');
  eq('title text en', w.document.getElementById('h1').textContent, 'Virus-Evolution');
  eq('title tag en', w.document.title, 'Virus-Evolution');
  eq('button text en', w.document.getElementById('btn').textContent, 'Collapse');
  eq('title attr en', w.document.getElementById('btn').getAttribute('title'), 'Collapse sidebar');
  eq('aria-label en', w.document.getElementById('btn').getAttribute('aria-label'), 'Collapse sidebar');
  eq('plain pair en', w.document.getElementById('plain').textContent, 'Regions');
  eq('both-en untouched', w.document.getElementById('both-en').textContent, 'A｜B');
  eq('both-zh untouched', w.document.getElementById('both-zh').textContent, '中文｜中文');
  eq('three-part untouched', w.document.getElementById('three').textContent, 'A｜B｜C');
  eq('label · value untouched (en)', w.document.getElementById('label-value').textContent, '病毒清单 · Solanum lycopersicum');
  eq('slash pair en', w.document.getElementById('slash').textContent, 'Global search');
  eq('slash taxonomy untouched', w.document.getElementById('slash-tax').textContent, 'Potyviridae / Potyvirus · 数据快照');
  eq('data-i18n-aria en', w.document.getElementById('ariael').getAttribute('aria-label'), 'Filters');
  eq('bilingual data-i18n en', w.document.getElementById('bk').textContent, 'Animal/insect viruses');
  eq('data-i18n en', w.document.getElementById('tag').textContent, 'Task Center');
  eq('svg label en', w.document.getElementById('svgtxt').textContent, 'Collection date');

  // dynamic insertion after init -> observer must localize
  const dyn = w.document.createElement('div');
  dyn.innerHTML = '<span id="dyn">My jobs｜我的任务</span>';
  w.document.body.appendChild(dyn);
  await sleep(250);
  eq('dynamic en', w.document.getElementById('dyn').textContent, 'My jobs');

  // characterData update after init -> observer must localize
  w.document.getElementById('plain').firstChild.nodeValue = 'Hosts｜寄主';
  await sleep(250);
  eq('characterData en', w.document.getElementById('plain').textContent, 'Hosts');

  // switch to zh
  w.PVDB_i18n.setLang('zh');
  await sleep(30);
  eq('title text zh', w.document.getElementById('h1').textContent, '病毒进化');
  eq('title tag zh', w.document.title, '病毒进化 — VGV');
  eq('button text zh', w.document.getElementById('btn').textContent, '收起');
  eq('title attr zh', w.document.getElementById('btn').getAttribute('title'), '收起侧栏');
  eq('aria-label zh', w.document.getElementById('btn').getAttribute('aria-label'), '收起侧栏');
  eq('plain pair zh', w.document.getElementById('plain').textContent, '寄主');
  eq('both-en still untouched', w.document.getElementById('both-en').textContent, 'A｜B');
  eq('label · value untouched (zh)', w.document.getElementById('label-value').textContent, '病毒清单 · Solanum lycopersicum');
  eq('slash pair zh', w.document.getElementById('slash').textContent, '全局检索');
  eq('slash taxonomy untouched zh', w.document.getElementById('slash-tax').textContent, 'Potyviridae / Potyvirus · 数据快照');
  eq('data-i18n-aria zh', w.document.getElementById('ariael').getAttribute('aria-label'), '筛选');
  eq('bilingual data-i18n zh', w.document.getElementById('bk').textContent, '动物昆虫病毒');
  eq('dynamic zh', w.document.getElementById('dyn').textContent, '我的任务');
  eq('data-i18n zh', w.document.getElementById('tag').textContent, '任务中心');
  eq('svg label zh', w.document.getElementById('svgtxt').textContent, '采集时间');

  // dynamic insertion while in zh
  const dyn2 = w.document.createElement('div');
  dyn2.id = 'dyn2';
  dyn2.textContent = 'Sign out｜退出登录';
  w.document.body.appendChild(dyn2);
  await sleep(250);
  eq('dynamic zh insert', w.document.getElementById('dyn2').textContent, '退出登录');

  // switch back to en
  w.PVDB_i18n.setLang('en');
  await sleep(30);
  eq('title text back en', w.document.getElementById('h1').textContent, 'Virus-Evolution');
  eq('dynamic back en', w.document.getElementById('dyn').textContent, 'My jobs');
  eq('dynamic zh insert back en', w.document.getElementById('dyn2').textContent, 'Sign out');

  console.log(failures ? '\n' + failures + ' FAILURE(S)' : '\nALL PASS');
  process.exit(failures ? 1 : 0);
})();
