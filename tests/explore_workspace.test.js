/* Run with node --test tests/explore_workspace.test.js (jsdom on NODE_PATH).
 * No network or browser profile: the real UI modules run in a disposable DOM.
 */
'use strict';
const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { JSDOM } = require('jsdom');
const base = path.resolve(__dirname, '..');
const site = path.join(base, 'src/web/site');
const load = name => fs.readFileSync(path.join(site, 'explore', name), 'utf8');
const readIndex = name => JSON.parse(fs.readFileSync(path.join(base, 'data/site/explore', name), 'utf8'));
const ready = () => new Promise(resolve => setImmediate(resolve));

async function mount(t, route = '', lang = 'en', change) {
  const url = new URL('https://example.test/explore/' + route);
  const page = url.pathname.slice('/explore/'.length);
  const { window: w } = new JSDOM(load(page + 'index.html'), { url, runScripts: 'outside-only' });
  t.after(() => w.close());
  const doc = w.document, fetched = [], artifacts = [], clipboard = [];
  const $ = s => doc.querySelector(s);
  w.localStorage.setItem('pvdb_lang', lang);
  w.TextEncoder = TextEncoder;
  w.Blob = Blob;
  w.fetch = async uri => {
    const file = uri.split('/').at(-1); fetched.push(file);
    const source = file === 'site_stats.json' ? {} : readIndex(file);
    if (change) change(file, source);
    return { ok: true, json: async () => source };
  };
  w.ResizeObserver = class { observe() {} };
  w.requestAnimationFrame = fn => fn();
  w.Plotly = { newPlot: (id, traces, layout, config) => { Object.assign(doc.getElementById(id), { data: traces, layout, config }); }, purge: id => { doc.getElementById(id).data = null; } };
  w.HTMLDialogElement.prototype.showModal = function () { this.setAttribute('open', ''); };
  w.HTMLDialogElement.prototype.close = function () { this.dispatchEvent(new w.Event('close')); };
  w.URL.createObjectURL = b => { artifacts.push(b); return 'blob:example'; };
  w.HTMLAnchorElement.prototype.click = function () {};
  Object.defineProperty(w.navigator, 'clipboard', { value: { writeText: async str => clipboard.push(str) } });
  for (const s of doc.querySelectorAll('script[src^="/explore/"]')) {
    const name = new URL(s.src).pathname.split('/').at(-1);
    if (name !== 'differential.js') w.eval(load(name));
  }
  await ready(); await ready();
  assert.ok($('#viewActions .ex-btn'));
  assert.equal($('main [role="alert"]'), null);
  function type(value) {
    const input = $('#dimension-search') || $('#q'); input.value = value;
    input.dispatchEvent(new w.Event('input'));
  }
  const visible = () => Array.from(doc.querySelectorAll('#cards > article:not([hidden])'), e => e.dataset.topic);
  return { $, w, visible, type, artifacts, clipboard, fetched };
}

for (const lang of ['en', 'zh']) {
  test('bilingual topics, aliases, grouping, compact mode and reset: ' + lang, async t => {
    const { $, visible, type, fetched, w } = await mount(t, '', lang);
    assert.deepEqual(fetched, ['explore_hub.json']);
    assert.equal(visible().length, 12);
    assert.ok($('#qualityChart svg') && $('#trendChart svg'));
    for (const q of ['HOST', '宿主', '寄主']) { type(q); assert.ok(visible().includes('host')); }
    for (const q of ['time period', '年份']) { type(q); assert.deepEqual(visible(), ['time']); }
    type('nothing-to-match'); assert.deepEqual(visible(), []);
    $('#topic-empty button').click(); assert.equal(visible().length, 12);
    $('[data-group="records"]').click(); assert.deepEqual(visible(), ['time', 'country']);
    $('[data-mode="list"]').click(); assert.equal($('#cards').dataset.layout, 'list');
    assert.equal(new URL(w.location.href).searchParams.get('view'), 'list');
    $('[data-span="all"]').click(); assert.equal(new URL(w.location.href).searchParams.get('range'), 'all');
    $('[data-save="time"]').click(); $('[data-group="saved"]').click(); assert.deepEqual(visible(), ['time']);
    $('[data-save="time"]').click(); assert.deepEqual(visible(), []);
  });
}

test('record coverage, report and snapshot log use one dated population', async t => {
  const { $, artifacts } = await mount(t);
  $('#qualityOpen').click(); await ready();
  assert.equal($('.ex-coverage-table tbody').rows.length, 4);
  $('.ex-coverage-table button').click();
  const report = JSON.parse(await artifacts.pop().text());
  for (const r of report.record_coverage) assert.equal(r.n + r.gap, report.totals.records);
  assert.equal(report.species_with_dated_records, readIndex('explore_hub.json').overview.first_records);
  assert.match(report.denominator, /ISO-3 is a subset/);
  const totals = readIndex('explore_hub.json').totals;
  assert.ok($('.ex-defs').textContent.includes('Observed years: ' + totals.year_min + '–' + totals.year_max));
  assert.equal(report.history[0].generated_at, report.generated_at);
  assert.equal(new Set(report.history.map(r => r.generated_at)).size, report.history.length);
});

test('older hubs load only matching summary slices, mismatches leave navigation available', async t => {
  const withoutOverview = (name, data) => { if (name === 'explore_hub.json') delete data.overview; };
  const a = await mount(t, '', 'en', withoutOverview);
  assert.ok(a.$('#qualityChart svg'));
  assert.equal(a.fetched.includes('explore_index.json'), false);
  const b = await mount(t, '', 'en', (name, data) => {
    withoutOverview(name, data);
    if (name === 'explore_dim_time.json') data.generated_at = '1999-01-01T00:00:00Z';
  });
  assert.equal(b.$('#qualityChart svg'), null);
  assert.equal(b.visible().length, 12);
});

test('time table restores nondefault sorting, granularity, embed state and fragment', async t => {
  const { $, w, artifacts, clipboard, type } = await mount(t, 'time/?embed=1&sort=value_desc&granularity=decade#entries');
  assert.equal($('#periodFilter').value, 'decade');
  assert.equal($('#sort').value, 'value_desc');
  assert.equal(w.location.hash, '#entries');
  assert.equal(new URL(w.location.href).searchParams.get('embed'), '1');
  $('#viewActions button[title="Copy a link to this view"]').click();
  const link = new URL(clipboard.pop());
  assert.equal(link.searchParams.get('embed'), null);
  assert.equal(link.searchParams.get('sort'), 'value_desc');
  assert.ok(link.searchParams.get('snapshot'));
  assert.equal(link.hash, '#entries');
  $('#csvBtn').click();
  const csv = (await artifacts.pop().text()).split('\r\n');
  assert.match(csv[0], /Species first recorded/);
  assert.equal(csv.length - 1, readIndex('explore_dim_time.json').dimensions.time.rows_decade.length);
  type('no-matching-result'); $('#viewActions button:last-child').click();
  assert.equal($('#csvBtn').disabled, true);
  assert.equal($('.ex-content .ex-actions button').disabled, true);
});

test('snapshot mismatch is disclosed and invalid options do not corrupt page state', async t => {
  const { $, w } = await mount(t, 'time/?snapshot=other&sort=bad&granularity=wrong&page=99999');
  assert.match($('.ex-heading + .notice').textContent, /another snapshot/);
  assert.equal($('#sort').value, 'time_asc');
  assert.equal($('#periodFilter').value, 'year');
  assert.equal(new URL(w.location.href).searchParams.get('page'), '2');
});

async function unzipStored(blob) {
  const bytes = Buffer.from(await blob.arrayBuffer());
  const files = {}, seen = new Set();
  let p = 0;
  function crc32(data) {
    let c = 0xffffffff;
    for (const b of data) { c ^= b; for (let k = 0; k < 8; k++) c = (c >>> 1) ^ ((c & 1) ? 0xedb88320 : 0); }
    return (c ^ 0xffffffff) >>> 0;
  }
  while (p + 30 <= bytes.length && bytes.readUInt32LE(p) === 0x04034b50) {
    assert.equal(bytes.readUInt16LE(p + 8), 0, 'stored ZIP entry');
    assert.equal(bytes.readUInt16LE(p + 6) & 0x800, 0x800, 'UTF-8 names');
    const size = bytes.readUInt32LE(p + 18), nameLen = bytes.readUInt16LE(p + 26), extra = bytes.readUInt16LE(p + 28);
    const start = p + 30 + nameLen + extra;
    const name = bytes.subarray(p + 30, p + 30 + nameLen).toString('utf8'), data = bytes.subarray(start, start + size);
    assert.equal(seen.has(name), false);
    assert.equal(crc32(data), bytes.readUInt32LE(p + 14));
    seen.add(name); files[name] = data.toString('utf8');
    p = start + size;
  }
  assert.equal(bytes.readUInt32LE(p), 0x02014b50);
  const centralStart = p;
  let count = 0;
  while (p + 46 <= bytes.length && bytes.readUInt32LE(p) === 0x02014b50) {
    const nameLen = bytes.readUInt16LE(p + 28), extra = bytes.readUInt16LE(p + 30), comment = bytes.readUInt16LE(p + 32);
    assert.ok(seen.has(bytes.subarray(p + 46, p + 46 + nameLen).toString('utf8')));
    count++; p += 46 + nameLen + extra + comment;
  }
  assert.equal(bytes.readUInt32LE(p), 0x06054b50, 'end of central directory');
  assert.equal(bytes.readUInt16LE(p + 8), count, 'entries on this disk');
  assert.equal(bytes.readUInt16LE(p + 10), seen.size, 'total entries');
  assert.equal(bytes.readUInt32LE(p + 16), centralStart, 'central directory offset');
  return files;
}

test('home ZIP carries topic state, dated annual data and an explicit denominator', async t => {
  const { $, w, artifacts } = await mount(t, '');
  $('#viewActions button:last-child').click();
  Array.from(w.document.querySelectorAll('.ex-dialog[open] .ex-actions button')).find(b => b.textContent.includes('.zip')).click();
  assert.equal(artifacts.length, 1);
  const zip = await unzipStored(artifacts.pop());
  assert.deepEqual(Object.keys(zip).sort(), ['README.txt', 'annual.csv', 'citation.bib', 'citation.ris', 'coverage.csv', 'data.csv', 'metadata.json']);
  const hub = readIndex('explore_hub.json'), meta = JSON.parse(zip['metadata.json']);
  assert.equal(meta.schema, 'pvdp-explore-export/1');
  assert.equal(meta.view, 'overview');
  assert.equal(meta.snapshot, hub.generated_at);
  assert.deepEqual(meta.snapshot_totals, hub.totals);
  assert.deepEqual(meta.view_state, { group: 'all', query: '', layout: 'grid', annual_range: '30', topics: ['taxonomy', 'structure', 'genome', 'time', 'country', 'host', 'symptom', 'vector', 'transmission', 'control', 'quarantine', 'profile'] });
  assert.equal(meta.row_count, 12);
  assert.equal(meta.history, undefined);
  assert.ok(meta.sources.time);
  const csv = zip['data.csv'].replace(/^\ufeff/, '').split('\r\n');
  assert.equal(csv[0], 'topic,title,scope,path');
  assert.equal(csv.length, 13);
  const annual = zip['annual.csv'].replace(/^\ufeff/, '').split('\r\n');
  assert.equal(annual[0], 'year,records');
  assert.equal(annual.length, hub.overview.annual.length + 1);
  assert.equal(annual.at(-1), hub.overview.annual.at(-1).join(','));
  const coverage = zip['coverage.csv'].replace(/^\ufeff/, '').split('\r\n');
  assert.equal(coverage[0], 'field,included,not_counted,total');
  assert.deepEqual(coverage.slice(1).map(line => line.split(',')[0]), ['year', 'molecule', 'location', 'iso3']);
  for (const line of coverage.slice(1)) {
    const [field, included, gap, total] = line.split(',');
    assert.equal(Number(included) + Number(gap), Number(total), field);
    assert.equal(Number(total), hub.totals.records);
  }
  assert.match(zip['citation.bib'], /note = \{Data snapshot .* UTC; accessed /);
  assert.match(zip['citation.ris'], /^TY  - DATA/);
});

test('figure tables export plotted period rows and coverage values', async t => {
  const { $, artifacts } = await mount(t, '');
  const hub = readIndex('explore_hub.json');
  $('#trendFigure .ex-figure-tools button[title="View data table"]').click();
  let dialog = $('dialog.ex-dialog[open]');
  assert.match(dialog.textContent, /Records by year/);
  dialog.querySelector('.ex-content > .ex-btn').click();
  const lines = (await artifacts.pop().text()).replace(/^\ufeff/, '').split('\r\n');
  const latest = hub.overview.annual.at(-1)[0], earliest = hub.overview.annual[0][0];
  const expected = Math.min(30, latest - earliest + 1);
  assert.equal(lines[0], 'Year,GenBank records');
  assert.equal(lines.length, expected + 1);
  assert.equal(lines[1].split(',')[0], String(latest - expected + 1));
  assert.equal(lines.at(-1).split(',')[0], String(latest));
  assert.equal(lines.slice(1).reduce((sum, line) => sum + Number(line.split(',')[1]), 0), hub.overview.annual.filter(row => row[0] >= latest - 29).reduce((sum, row) => sum + row[1], 0));
  dialog.querySelector('.ex-dialog-head .ex-btn').click();
  assert.equal($('dialog.ex-dialog[open]'), null);
  $('#qualityFigure .ex-figure-tools button[title="View data table"]').click();
  dialog = $('dialog.ex-dialog[open]');
  dialog.querySelector('.ex-content > .ex-btn').click();
  const coverage = (await artifacts.pop().text()).replace(/^\ufeff/, '').split('\r\n');
  assert.equal(coverage[0], 'Field,Included,Not counted,Records,Coverage');
  assert.equal(coverage.length, 5);
  for (const row of coverage.slice(1)) {
    const [field, included, gap, total, percent] = row.split(',');
    assert.ok(field.length > 0);
    assert.equal(Number(included) + Number(gap), Number(total));
    assert.equal(Number(total), hub.totals.records);
    assert.match(percent, /^\d+\.\d\d%$/);
  }
  const full = $('#trendFigure .ex-figure-tools button[title="Full screen"]');
  full.click();
  assert.ok($('dialog.ex-expanded #trendChart'));
  assert.equal(full.getAttribute('aria-expanded'), 'true');
  full.click();
  assert.equal($('dialog.ex-expanded'), null);
  assert.ok($('#trendFigure #trendChart'));
});

test('time chart labels first records and exports the whole filtered subset', async t => {
  const data = readIndex('explore_dim_time.json').dimensions.time;
  const { $, w, artifacts } = await mount(t, 'time/?granularity=decade&q=20&sort=value_desc#entries');
  assert.equal($('#chart').data[0].name, 'Records');
  assert.equal($('#chart').data[1].name, 'Species first recorded');
  assert.equal($('#chart').data[0].yaxis, 'y');
  assert.equal($('#chart').data[1].yaxis, 'y2');
  assert.equal($('#chart').layout.xaxis.title, 'Period start year');
  assert.match($('#chartNote').textContent, /2020–2026.*Bars \(left\).*Line \(right\)/);
  assert.ok($('#dataNote').textContent.startsWith(data.rows_decade.length + ' rows before filtering. Snapshot: '));
  const sorted = data.rows_decade.filter(row => row.search.toLowerCase().includes('20')).sort((a, b) => (b.value - a.value) || String(a.label).localeCompare(String(b.label)));
  assert.equal($('#tableWrap tbody tr .sub').textContent, sorted[0].sub);
  $('#viewActions button:last-child').click();
  const buttons = () => Array.from(w.document.querySelectorAll('.ex-dialog[open] .ex-actions button'));
  buttons().find(b => b.textContent.includes('.zip')).click();
  const zip = await unzipStored(artifacts.pop());
  const meta = JSON.parse(zip['metadata.json']), csv = zip['data.csv'].replace(/^\ufeff/, '').split('\r\n');
  const filtered = data.rows_decade.filter(row => row.search.toLowerCase().includes('20'));
  assert.ok(filtered.length > 0 && filtered.length < data.rows_decade.length);
  assert.equal(meta.row_count, filtered.length);
  assert.equal(csv.length, filtered.length + 1);
  assert.equal(csv[0], 'label,sub,Records,Species first recorded,Location labels,tags,examples,href');
  assert.deepEqual(meta.view_state, { query: '20', sort: 'value_desc', page: 1, page_size: 50, granularity: 'decade' });
  assert.equal(meta.filters.q, '20'); assert.equal(meta.filters.granularity, 'decade'); assert.equal(meta.filters.snapshot, meta.snapshot);
  assert.match(meta.columns[3], /Species first recorded/);
  assert.equal(meta.annual_scope, undefined);
  buttons().find(b => b.textContent === 'TSV').click();
  const tsv = Buffer.from(await artifacts.pop().arrayBuffer());
  assert.deepEqual(Array.from(tsv.subarray(0, 3)), [0xef, 0xbb, 0xbf]);
  assert.ok(tsv.toString('utf8').slice(1).startsWith('label\tsub\tRecords\tSpecies first recorded\tLocation labels\ttags\texamples\thref\r\n'));
  const zh = await mount(t, 'time/?granularity=decade', 'zh');
  assert.equal(zh.$('#chart').data[1].name, '库内首次记录物种数');
  assert.equal(zh.$('#chart').layout.xaxis.title, '时间段起始年份');
  assert.equal(zh.$('#chart').data[0].customdata[0], '1900 年代');
  assert.match(zh.$('#tableWrap tbody tr .name').textContent, /^\d{4} 年代/);
  assert.match(zh.$('#chartNote').textContent, /^1900–1909 → 2020–2026.*柱形（左轴）/);
  assert.equal(zh.$('#tableWrap tbody tr .sub').textContent, data.rows_decade[0].sub.replace(/^(\d{4})s$/, '$1 年代'));
  assert.ok(zh.$('#dataNote').textContent.startsWith('筛选前共 ' + data.rows_decade.length + ' 行。数据快照：'));
});

test('bar charts keep distinct rows when long labels truncate or repeat', async t => {
  const { $ } = await mount(t, 'control/');
  const trace = $('#chart').data[0], layout = $('#chart').layout;
  assert.equal(trace.orientation, 'h');
  assert.ok(trace.y.length > 0 && trace.x.length === trace.y.length);
  assert.ok(trace.y.every(Number.isInteger));
  assert.equal(new Set(trace.y).size, trace.y.length);
  assert.deepEqual(layout.yaxis.tickvals, trace.y);
  assert.equal(layout.yaxis.ticktext.length, trace.y.length);
  assert.equal(layout.yaxis.tickmode, 'array');
  assert.ok(trace.customdata.every(row => row.length === 2 && typeof row[0] === 'string'));
  assert.match(trace.hovertemplate, /%\{customdata\[0\]\}/);
  assert.match($('#chartNote').textContent, /First \d+ of \d+ entries in the current table order.*relations per virus/);
});

test('fallback rejects mismatched totals; saved views stay in the browser', async t => {
  const mismatch = (name, data) => {
    if (name === 'explore_hub.json') delete data.overview;
    if (name === 'explore_dim_country.json') data.totals.records += 1;
  };
  const old = await mount(t, '', 'en', mismatch);
  assert.equal(old.fetched.includes('explore_index.json'), false);
  assert.equal(old.$('#qualityChart svg'), null);
  assert.equal(old.visible().length, 12);
  const { $, w, clipboard, artifacts } = await mount(t, '');
  $('[data-save="time"]').click(); $('[data-group="saved"]').click();
  assert.deepEqual(Array.from(w.document.querySelectorAll('#cards > article:not([hidden])'), e => e.dataset.topic), ['time']);
  $('[title="Copy a link to this view"]').click(); await ready();
  const link = new URL(clipboard.pop());
  assert.equal(link.searchParams.get('group'), null);
  assert.equal(link.searchParams.get('view'), 'grid');
  assert.equal(link.searchParams.get('snapshot'), readIndex('explore_hub.json').generated_at);
  $('#viewActions button:last-child').click();
  Array.from(w.document.querySelectorAll('.ex-dialog[open] .ex-actions button')).find(b => b.textContent.includes('.zip')).click();
  const zip = await unzipStored(artifacts.pop()), meta = JSON.parse(zip['metadata.json']);
  assert.deepEqual(meta.view_state.topics, ['time']);
  assert.equal(meta.row_count, 1);
  assert.match(meta.selection, /Saved and recent topics stay in this browser/);
  assert.match(zip['README.txt'], /Saved and recent topics stay in this browser/);
});

test('BibTeX escapes ampersands in a dimension title', async t => {
  const { $, w, artifacts } = await mount(t, 'taxonomy/?rank=genus');
  assert.equal($('#title').textContent, 'Family & genus');
  Array.from(w.document.querySelectorAll('#viewActions button')).find(b => b.textContent === 'Cite').click();
  Array.from(w.document.querySelectorAll('.ex-dialog[open] .ex-actions button')).find(b => b.textContent === 'BibTeX').click();
  const bib = await artifacts.pop().text();
  assert.match(bib, /title = \{\{PVDP Virus Explorer: Family \\& genus\}\}/);
  assert.match(bib, /url = \{https:\/\/example\.test\/explore\/taxonomy\/\?rank=genus&snapshot=/);
  assert.match(bib, /note = \{Data snapshot .* UTC; accessed \d{4}-\d\d-\d\d\}/);
});
