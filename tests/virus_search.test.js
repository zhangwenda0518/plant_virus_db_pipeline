#!/usr/bin/env node
/* Regression tests for src/web/site/lib/virus-search.js (shared browser matcher).
 *
 * Run: node tests/virus_search.test.js
 */
'use strict';
const assert = require('assert');
const fs = require('fs');
const path = require('path');

const ROOT = path.dirname(__dirname);
global.window = global;
global.fetch = () => Promise.resolve({
  ok: true,
  json: () => Promise.resolve(JSON.parse(
    fs.readFileSync(path.join(ROOT, 'data', 'site', 'virus_aliases.json'), 'utf8')))
});
require(path.join(ROOT, 'src/web/site', 'lib', 'virus-search.js'));

const VS = global.VirusSearch;
const rows = [
  { virus: 'Tomato spotted wilt virus', ictv: 'Orthotospovirus tomatomaculae' },
  { virus: 'Tomato chlorotic spot virus', ictv: 'Orthotospovirus tomatoflavi' },
  { virus: 'Cucumber mosaic virus', ictv: 'Cucumovirus CMV' },
  { virus: 'Potato leafroll virus', ictv: 'Polerovirus PLRV' },
  { virus: 'Ilarvirus TSV', ictv: 'Ilarvirus TSV' }
];
const fields = r => [r.virus, r.ictv];

(async () => {
  const ok = await VS.load();
  assert.strictEqual(ok, true, 'alias index failed to load');

  // ICTV -> NCBI and NCBI -> ICTV
  assert.strictEqual(VS.matches('Orthotospovirus tomatomaculae', 'Tomato spotted wilt virus'), true);
  assert.strictEqual(VS.matches('Tomato spotted wilt virus', 'Orthotospovirus tomatomaculae'), true);

  // abbreviation
  assert.strictEqual(VS.matches('TSWV', 'Tomato spotted wilt virus'), true);
  assert.strictEqual(VS.matches('PLRV', 'Potato leafroll virus'), true);

  // Chinese input resolves to the same species
  assert.strictEqual(VS.matches('番茄斑萎病毒', 'Tomato spotted wilt virus'), true);
  assert.strictEqual(VS.matches('番茄斑萎病毒', 'Orthotospovirus tomatomaculae'), true);
  assert.strictEqual(VS.matches('黄瓜花叶病毒', 'Cucumber mosaic virus'), true);

  // typo
  assert.strictEqual(VS.matches('tomato spoted wilt', 'Tomato spotted wilt virus'), true);
  assert.strictEqual(VS.matches('orthotospovirus tomatomaculi', 'Orthotospovirus tomatomaculae'), true);

  // neighbour species must not collapse
  assert.strictEqual(VS.matches('Orthotospovirus tomatomaculae', 'Orthotospovirus tomatoflavi'), false);
  assert.strictEqual(VS.matches('TSWV', 'Ilarvirus TSV'), false);

  // accession-like input: literal only
  assert.strictEqual(VS.matches('NC_001234', 'Tomato spotted wilt virus'), false);

  // ranking / filtering
  const ictvHits = VS.filter(rows, 'Orthotospovirus tomatomaculae', fields).map(r => r.virus);
  assert.deepStrictEqual(ictvHits, ['Tomato spotted wilt virus']);

  const ncbiHits = VS.filter(rows, 'Tomato spotted wilt virus', fields).map(r => r.virus);
  assert.deepStrictEqual(ncbiHits, ['Tomato spotted wilt virus']);

  const typoHits = VS.filter(rows, 'tomato spoted wilt', fields).map(r => r.virus);
  assert.deepStrictEqual(typoHits, ['Tomato spotted wilt virus']);

  assert.strictEqual(VS.filter(rows, 'zzzqqq', fields).length, 0);
  assert.strictEqual(VS.filter(rows, 'NC_001234', fields).length, 0);

  // empty query returns everything
  assert.strictEqual(VS.filter(rows, '', fields).length, rows.length);

  // canonicalOf resolves aliases both ways
  assert.ok(VS.canonicalOf('TSWV').length > 0);

  console.log('virus_search.test.js: 18 assertions passed');
})().catch(err => {
  console.error(err && err.stack || err);
  process.exit(1);
});
