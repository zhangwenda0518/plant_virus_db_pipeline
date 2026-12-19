/* Regression check: real pages, after i18n init, should have no visible
 * "English｜中文" pairs left in text or title/placeholder/aria-label.
 *
 *   node tools/test_i18n_pages.js
 */
'use strict';
const fs = require('fs');
const path = require('path');
const { JSDOM } = require(String.raw`C:\Users\17711\AppData\Roaming\npm\node_modules\jsdom`);

const ROOT = path.resolve(__dirname, '..');
const i18nSrc = fs.readFileSync(path.join(ROOT, 'src/web/site', 'i18n.js'), 'utf8');

const PAGES = [
  'src/web/site/index.html',
  'src/web/site/photos.html',
  'src/web/site/tools/evolution/index.html',
  'src/web/site/tools/evolution/app/index.html',
  'src/web/site/tools/evolution/database.html',
  'src/web/site/tools/vgv/select_sequences/index.html',
  'src/web/site/tools/vgv/showcase/index.html',
  'src/web/site/tools/vgv/index.html',
  'src/web/site/tools/walrus/extract/index.html',
  'src/web/site/country/index.html',
  'src/web/site/coverage/index.html',
  'src/web/site/evidence/index.html',
  'src/web/site/relations/index.html',
  'src/web/site/relations/hosts/index.html',
  'src/web/site/docking/index.html',
  'src/web/site/docking/wasm/index.html',
  'src/web/site/qpd/index.html',
  'src/web/site/alerts/index.html',
  'src/web/site/regulatory/index.html',
  'src/web/site/network/index.html',
  'src/web/site/history/index.html',
  'src/web/site/variants/index.html',
  'src/web/site/tools/vgv/mul/index.html',
  'src/web/site/segmented.html',
  'src/web/site/nonsegmented.html',
  'src/web/site/phylo/index.html',
  'src/web/site/diseases/dossier.html',
  'src/web/site/tools/analyze/index.html',
  'src/web/site/tools/genome/index.html',
  'src/web/site/tools/vgv/circular/index.html',
  'src/web/site/docking/run/index.html',
  'src/web/site/viruspage/methods.html',
  'src/web/site/mirna/index.html',
  'src/web/site/diseases/index.html',
  'src/web/site/explore/index.html',
  'src/web/site/explore/symptoms/index.html'
];

const CJK = /[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]/;
const LATIN = /[A-Za-z]/;
const latinOnly = s => LATIN.test(s) && !CJK.test(s);
const cjkOnly = s => CJK.test(s) && !LATIN.test(s);

function isPair(s) {
  s = String(s || '').trim();
  if (!s || s.length > 240) return false;
  for (const sep of ['｜', ' | ', ' / ']) {
    const parts = s.split(sep);
    if (parts.length !== 2) continue;
    const a = parts[0].trim(), b = parts[1].trim();
    if (!a || !b) continue;
    if (sep === ' / ') {
      if ((latinOnly(a) && cjkOnly(b)) || (cjkOnly(a) && latinOnly(b))) return true;
    } else {
      const ca = CJK.test(a), cb = CJK.test(b);
      if (ca !== cb && LATIN.test(ca ? b : a)) return true;
    }
  }
  return false;
}

function leftover(doc) {
  const hits = [];
  const walker = doc.createTreeWalker(doc.body, 4, {
    acceptNode(n) {
      const p = n.parentElement;
      if (!p) return 1;
      if (p.closest && p.closest('script,style,noscript,textarea,code,pre,svg,math,[data-i18n],[data-i18n-html]')) return 2;
      return 1;
    }
  });
  let n;
  while ((n = walker.nextNode())) {
    if (isPair(n.nodeValue)) hits.push('text: ' + n.nodeValue.trim());
  }
  const els = doc.querySelectorAll('[title],[placeholder],[aria-label]');
  for (const el of els) {
    for (const a of ['title', 'placeholder', 'aria-label']) {
      const v = el.getAttribute(a);
      if (isPair(v)) hits.push(a + ': ' + v);
    }
  }
  return hits;
}

let failures = 0;
for (const rel of PAGES) {
  const html = fs.readFileSync(path.join(ROOT, rel), 'utf8');
  const dom = new JSDOM(html, { url: 'http://localhost/', runScripts: 'outside-only' });
  const w = dom.window;
  w.eval(i18nSrc);
  for (const lang of ['en', 'zh']) {
    w.PVDB_i18n.setLang(lang);
    const hits = leftover(w.document);
    if (hits.length) {
      failures++;
      console.log('FAIL  ' + rel + ' [' + lang + '] ' + hits.length + ' leftover');
      hits.slice(0, 5).forEach(h => console.log('      ' + h));
    } else {
      console.log('PASS  ' + rel + ' [' + lang + ']');
    }
  }
  dom.window.close();
}
console.log(failures ? '\n' + failures + ' PAGE/LANG FAILURE(S)' : '\nALL PAGES CLEAN');
process.exit(failures ? 1 : 0);
