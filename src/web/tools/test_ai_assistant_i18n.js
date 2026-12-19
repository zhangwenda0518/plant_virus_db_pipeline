/* jsdom smoke test: src/web/site/lib/ai-assistant.js language switching.
 *
 * Minimal page = i18n.js + ai-assistant.js only. Verifies that
 * PVDB_onLangChange refreshes the JS-generated regions:
 *   - static data-i18n title (via PVDB_i18n.apply())
 *   - greeting bubble while the conversation is empty
 *   - composer placeholder for the current KB/task mode
 *   - inline starter examples (window.PVAI_EXAMPLES)
 * and that already-sent conversation turns are never rewritten.
 *
 * Run: node tools/test_ai_assistant_i18n.js
 */
'use strict';

const fs = require('fs');
const path = require('path');

let JSDOM;
try {
  JSDOM = require('jsdom').JSDOM;
} catch (e) {
  JSDOM = require(String.raw`C:\Users\17711\AppData\Roaming\npm\node_modules\jsdom`).JSDOM;
}

const DOCS = path.join(__dirname, '..', 'src/web/site');
const I18N_JS = path.join(DOCS, 'i18n.js');
const AI_JS = path.join(DOCS, 'lib', 'ai-assistant.js');

const HTML = '<!doctype html><html><head><meta charset="utf-8"></head><body>' +
  '<div id="ai-mount"></div>' +
  '<script src="/lib/ai-assistant.js" data-context="hub" data-mount="#ai-mount"></script>' +
  '</body></html>';

const results = [];
function check(name, got, want) {
  const ok = want instanceof RegExp ? want.test(got) : got === want;
  results.push({ name, got, want: String(want), ok });
  console.log((ok ? 'PASS ' : 'FAIL ') + name + ' -> ' + JSON.stringify(got));
}

async function main() {
  const dom = new JSDOM(HTML, {
    url: 'http://localhost/',
    runScripts: 'outside-only',
    pretendToBeVisual: true
  });
  const { window } = dom;
  const doc = window.document;

  window.localStorage.setItem('pvdb_lang', 'zh');
  window.PVAI_EXAMPLES = [
    { q: 'Show the best primers', qzh: '列出最佳引物', t: 'Primer design|引物设计' }
  ];
  // Keep send() offline: the reply is irrelevant, we only need the user turn.
  window.fetch = function () {
    return Promise.resolve({ status: 200, text: function () { return Promise.resolve('{"reply":"ok"}'); } });
  };
  // Chain probe: the widget must call the previously installed handler.
  window.PVDB_onLangChange = function (L) { window.__prevLangSeen = L; };

  window.eval(fs.readFileSync(I18N_JS, 'utf8'));
  doc.dispatchEvent(new window.Event('DOMContentLoaded', { bubbles: true }));
  window.eval(fs.readFileSync(AI_JS, 'utf8'));

  function text(sel) {
    const el = doc.querySelector(sel);
    return el ? el.textContent.trim() : '(missing)';
  }
  const ph = function () { return doc.getElementById('pvai-input').placeholder; };
  const TITLE = '#pvai-panel .pvai-ttl span[data-i18n]';
  const GREET = '#pvai-msgs .pvai-system';
  const EX_HEAD = '#pvai-msgs .pvai-examples .ex-h';
  const EX_TITLE = '#pvai-msgs .pvai-examples .pvai-example .t b';

  // ── zh baseline (inline mount, empty conversation) ──
  check('zh static title', text(TITLE), '植物病毒 AI 助手');
  check('zh greeting', text(GREET), /你好/);
  check('zh placeholder (default)', ph(), '输入你的问题…');
  check('zh examples header', text(EX_HEAD), '示例');
  check('zh example title', text(EX_TITLE), '引物设计');

  // Placeholder depends on mode: enter KB mode, still zh.
  doc.querySelector('[data-pvai="kb"]').click();
  check('zh placeholder (kb mode)', ph(), '知识库问答');
  check('zh kb hint appended', text('#pvai-msgs .pvai-system:last-of-type'), /知识库模式/);

  // ── switch to en through the public hook ──
  window.localStorage.setItem('pvdb_lang', 'en');
  window.PVDB_onLangChange('en');

  check('en chained prev handler called', window.__prevLangSeen || '', 'en');
  check('en static title', text(TITLE), 'Plant Virus AI Assistant');
  check('en greeting (empty conv)', text(GREET), /Hello!/);
  check('en placeholder (kb mode)', ph(), 'KB Q&A');
  check('en examples header', text(EX_HEAD), 'Examples');
  check('en example title', text(EX_TITLE), 'Primer design');
  check('en preset chip translated', text('#pvai-presets .pvai-pq'), /What data does this site offer\?/);

  // Leave KB mode again: default composer placeholder follows the mode.
  doc.querySelector('[data-pvai="kb"]').click();
  check('en placeholder (default)', ph(), 'Type a question...');

  // ── conversation must not be rewritten ──
  doc.querySelector('#pvai-msgs .pvai-examples .pvai-example').click();
  await new Promise(function (r) { setTimeout(r, 30); });
  check('user turn sent in en', text('#pvai-msgs .pvai-user'), 'Show the best primers');
  check('assistant turn present', text('#pvai-msgs .pvai-ai'), 'ok');
  check('examples removed after send', doc.querySelector('#pvai-msgs .pvai-examples') === null, true);

  window.localStorage.setItem('pvdb_lang', 'zh');
  window.PVDB_onLangChange('zh');
  check('zh user turn unchanged', text('#pvai-msgs .pvai-user'), 'Show the best primers');
  check('zh assistant turn unchanged', text('#pvai-msgs .pvai-ai'), 'ok');
  check('zh no examples re-injected', doc.querySelector('#pvai-msgs .pvai-examples') === null, true);

  dom.window.close();

  // ── floating launcher (no data-mount): greeting is created on open ──
  const fdom = new JSDOM(HTML.replace(' data-mount="#ai-mount"', ''), {
    url: 'http://localhost/',
    runScripts: 'outside-only',
    pretendToBeVisual: true
  });
  const fw = fdom.window;
  fw.localStorage.setItem('pvdb_lang', 'zh');
  fw.eval(fs.readFileSync(I18N_JS, 'utf8'));
  fw.document.dispatchEvent(new fw.Event('DOMContentLoaded', { bubbles: true }));
  fw.eval(fs.readFileSync(AI_JS, 'utf8'));
  fw.document.getElementById('pvai-btn').click();
  const fGreet = function () {
    const el = fw.document.querySelector('#pvai-msgs .pvai-system');
    return el ? el.textContent.trim() : '(missing)';
  };
  check('floating zh greeting on open', fGreet(), /你好/);
  fw.localStorage.setItem('pvdb_lang', 'en');
  fw.PVDB_onLangChange('en');
  check('floating en greeting after switch', fGreet(), /Hello!/);
  check('floating en placeholder', fw.document.getElementById('pvai-input').placeholder, 'Type a question...');
  fdom.window.close();

  const bad = results.filter(function (r) { return !r.ok; });
  console.log('\nSUMMARY ' + (results.length - bad.length) + ' passed, ' + bad.length + ' failed');
  if (bad.length) {
    bad.forEach(function (r) {
      console.log('  FAILED: ' + r.name + ' | got ' + JSON.stringify(r.got) + ' | want ' + r.want);
    });
    process.exitCode = 1;
  }
}

main().catch(function (e) {
  console.error('SMOKE TEST CRASHED:', e && e.stack || e);
  process.exitCode = 1;
});
