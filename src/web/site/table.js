// Shared table logic for /reference/sequences.html (Segmented / Non-Segmented tabs)
// i18n helper: pick zh when the page language is Chinese (set by /i18n.js)
function T(en, zh) {
  try { return (window.PVDB_i18n && PVDB_i18n.lang() === 'zh') ? zh : en; } catch (e) { return en; }
}
let currentTable = null, currentRows = [], currentFields = [], currentIsSeg = false;
/* Default = Final Reference layer. ?scope=full opens the same browser on the
 * full GenBank layer (used by the embedded Full DB Sequences section). */
let currentSource = (function () {
  try {
    if (window.PVDB_TABLE_SCOPE === 'full') return 'full';
    return new URLSearchParams(location.search).get('scope') === 'full' ? 'full' : 'ref';
  } catch (e) { return 'ref'; }
})();
let currentBlobs = [];
let currentEntityRows = [];
let refFieldIdx = {};
let hostSourceMap = null, hostSourcePromise = null;
let filterMap = null;
let filterReady = false;
let filterLoading = false;

/* Table rows are rendered from a view layer. On the segmented page the
 * default view merges all segments of one virus into a single row that can be
 * expanded to the per-segment records (2026-11-24). */
let currentView = [];
let groupByVirus = true;
let openGroups = new Set();
/* Display column order: field indexes, with Segment_std moved next to Segment
 * so the raw label and its standardised form sit side by side. */
let currentDisplayIdx = [];

/* Per-column filters driven by the <select> row under the table header.
 * Draft value: field name -> string | {min, max}. */
const colFilterState = {};
const COL_FILTER_SELECTS = ['Segment', 'Segment_std', 'Sequence_Type', 'Category',
  'Topology', 'Molecule_type', 'Molecule_Type2', 'Nuc_Completeness', 'Host_Source'];

const refState = { q: '', family: '', genus: '', hostsrc: '', reg: '', asset: '', sort: 'species', taxonSpecies: null };
const ASSET_BITS = {
  genome: 1, primers: 2, structures: 4, photos: 8,
  dpv: 16, symptom: 32, vector: 64, outbreak: 128
};

const SOURCES = {
  // Sequence-level non-redundant layer (8,575 unique molecules; see
  // scripts/dedupe_ref_sequences.py).  The clustered parent table remains
  // downloadable for provenance.
  ref: { file: '/data/Plant_Virus_Ref.nr.Info.tsv', label: 'Final Reference' },
  // The full layer is pre-split by Category so the browser only downloads the
  // tab the user is looking at (segmented ~1.2 MB gz, non-segmented ~3.8 MB gz).
  fullSeg: { file: '/data/Plant_Virus_Full.Segmented.Info.tsv', label: 'Full Database' },
  fullNon: { file: '/data/Plant_Virus_Full.NonSegmented.Info.tsv', label: 'Full Database' },
  full: { file: '/data/Plant_Virus_Full.Info.tsv', label: 'Full Database' }
};

function normKey(s) {
  return String(s == null ? '' : s).toLowerCase()
    .normalize('NFKD').replace(/[\u0300-\u036f]/g, '')
    .replace(/[^a-z0-9]+/g, ' ').trim();
}

function escapeHtml(str) {
  const div = document.createElement('div'); div.textContent = str; return div.innerHTML;
}

function escapeAttr(str) {
  return escapeHtml(str).replace(/"/g, '&quot;');
}

function hostSourceText(v) {
  v = String(v || '').toLowerCase();
  if (v === 'ictv') return 'ICTV';
  if (v === 'ncbi') return 'NCBI';
  if (v === 'other') return 'OTHER';
  return '–';
}
function hostSourceTitle(v) {
  v = String(v || '').toLowerCase();
  if (v === 'ictv') return T('Matched to ICTV VMR MSL41 Host source', '匹配 ICTV VMR MSL41 Host source');
  if (v === 'ncbi') return T('Latest NCBI update / GenBank metadata (not yet synced to ICTV VMR MSL41)', 'NCBI 最新更新（ICTV VMR 尚未同步）/ GenBank 记录元数据');
  if (v === 'other') return T('curated / literature / unknown host', '人工整理/文献/宿主未定');
  return '';
}
function hostSourceBadge(v) {
  const k = String(v || '').toLowerCase();
  const cls = ['ictv', 'ncbi', 'other'].indexOf(k) !== -1 ? k : 'none';
  return '<span class="pvdb-hs pvdb-hs-' + cls + '" title="' + escapeAttr(hostSourceTitle(k)) + '">' +
    escapeHtml(hostSourceText(k)) + '</span>';
}
function ensureHostSource() {
  if (!hostSourcePromise) {
    hostSourcePromise = fetch('/data/ref_host_source.json', { cache: 'no-cache' })
      .then(function (r) { return r.ok ? r.json() : null; })
      .then(function (d) { hostSourceMap = (d && d.by_accession) || {}; return hostSourceMap; })
      .catch(function () { return null; });
  }
  return hostSourcePromise;
}

/* Chrome can restore a saved account email into the filter box even with
 * autocomplete=off.  If that value is then written to ?q=, every reload brings
 * the email back.  A bare address is never a valid virus/host search term, so
 * treat it as autofill unless the user actually typed or pasted it. */
function looksLikeEmail(v) {
  return /^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(String(v == null ? '' : v).trim());
}

function debounce(fn, ms) {
  let timer = null;
  return function () {
    const args = arguments, self = this;
    clearTimeout(timer);
    timer = setTimeout(function () { fn.apply(self, args); }, ms);
  };
}

/* ── entity filter index (/data/virus_filter_index.json) ───────────── */
async function loadFilterIndex() {
  if (filterReady || filterLoading) return;
  filterLoading = true;
  try {
    const resp = await fetch('/data/virus_filter_index.json', { cache: 'no-cache' });
    if (!resp.ok) throw new Error('HTTP ' + resp.status);
    const data = await resp.json();
    const map = new Map();
    (data.rows || []).forEach(function (row) {
      const key = normKey(row[0]);
      if (key && !map.has(key)) map.set(key, row);
    });
    Object.keys(data.alias || {}).forEach(function (key) {
      if (!map.has(key)) {
        const row = (data.rows || [])[data.alias[key]];
        if (row) map.set(key, row);
      }
    });
    filterMap = map;
    filterReady = true;
    rebuildBlobs();
    populateRefOptions();
    const reg = document.getElementById('ref-reg');
    const asset = document.getElementById('ref-asset');
    if (reg) reg.disabled = false;
    if (asset) asset.disabled = false;
    if (currentTable && (refState.reg || refState.asset)) currentTable.draw();
  } catch (err) {
    console.warn('PVDB filter index unavailable:', err);
    const note = document.getElementById('ref-index-note');
    if (note) {
      note.hidden = false;
      note.textContent = T(
        'Entity index unavailable — regulation and asset filters are disabled. Re-run scripts/build_virus_directory.py.',
        '实体索引不可用——法规与资产筛选已禁用，请重跑 scripts/build_virus_directory.py。');
    }
  } finally {
    filterLoading = false;
  }
}

function entityRowFor(name) {
  if (!filterMap || !name) return null;
  const key = normKey(name);
  if (!key) return null;
  let row = filterMap.get(key);
  if (row) return row;
  // 去掉括号里的株系/分离物后再试一次
  const stripped = normKey(String(name).replace(/\([^)]*\)/g, ''));
  if (stripped && stripped !== key) return filterMap.get(stripped) || null;
  return null;
}

function rowSpecies(row) {
  if (!row) return '';
  const idx = refFieldIdx;
  return row[idx.ictv] || row[idx.canonical] || row[idx.ncbi] || row[idx.vname] || '';
}

function rowEntity(row) {
  return entityRowFor(rowSpecies(row)) ||
    entityRowFor(row[refFieldIdx.canonical]) ||
    entityRowFor(row[refFieldIdx.ncbi]);
}

// 搜索 blob：表格字段 + 实体别名（缩写/常用名），使 TOBRFV 之类也能命中。
// 合并视图下取该病毒全部节段字段的并集，保证按任一登录号/节段都能命中。
function rebuildBlobs() {
  if (!currentView.length) { currentBlobs = []; currentEntityRows = []; return; }
  currentEntityRows = new Array(currentView.length);
  currentBlobs = currentView.map(function (view, i) {
    const parts = [];
    view.members.forEach(function (r) {
      [refFieldIdx.ictv, refFieldIdx.canonical, refFieldIdx.ncbi, refFieldIdx.vname,
       refFieldIdx.family, refFieldIdx.genus, refFieldIdx.host, refFieldIdx.geo,
       refFieldIdx.accession, refFieldIdx.segment].forEach(function (idx) {
        if (idx >= 0 && r[idx]) parts.push(r[idx]);
      });
    });
    const head = view.members[0];
    const ent = entityRowFor(rowSpecies(head)) ||
      entityRowFor(head[refFieldIdx.canonical]) ||
      entityRowFor(head[refFieldIdx.ncbi]);
    currentEntityRows[i] = ent;
    if (ent && ent[5]) parts.push(ent[5].join(' '));
    return parts.join(' ').toLowerCase();
  });
}

/* ── filter bar ────────────────────────────────────────────────────── */
function buildRefBar() {
  const host = document.getElementById('ref-filterbar');
  if (!host || host.dataset.built === '1') return;
  host.dataset.built = '1';
  host.innerHTML =
    '<input id="ref-q" type="search" autocomplete="off" readonly ' +
      'onfocus="this.readOnly=false" onmousedown="this.readOnly=false" ' +
      'onkeydown="this.readOnly=false" ontouchstart="this.readOnly=false" ' +
      'placeholder="' + escapeAttr(T('Search virus, family, genus, host…', '搜索病毒、科、属、宿主…')) + '">' +
    '<select id="ref-family"><option value="">' + escapeHtml(T('All families', '全部科')) + '</option></select>' +
    '<select id="ref-genus"><option value="">' + escapeHtml(T('All genera', '全部属')) + '</option></select>' +
    '<select id="ref-hostsrc">' +
      '<option value="">' + escapeHtml(T('All host sources', '全部宿主来源')) + '</option>' +
      '<option value="ictv">ICTV VMR MSL41</option>' +
      '<option value="ncbi">NCBI / GenBank (not yet synced to VMR)</option>' +
      '<option value="other">OTHER (curated / literature / unknown)</option>' +
    '</select>' +
    '<select id="ref-reg">' +
      '<option value="">' + escapeHtml(T('All regulation', '全部法规状态')) + '</option>' +
      '<option value="1">' + escapeHtml(T('Regulated only', '有条目')) + '</option>' +
      '<option value="0">' + escapeHtml(T('Not curated', '未整理')) + '</option>' +
    '</select>' +
    '<select id="ref-asset" disabled>' +
      '<option value="">' + escapeHtml(T('All data assets', '全部数据')) + '</option>' +
      '<option value="genome">' + escapeHtml(T('Complete genome', '完整基因组')) + '</option>' +
      '<option value="primers">' + escapeHtml(T('Primers', '引物')) + '</option>' +
      '<option value="structures">' + escapeHtml(T('3D models', '3D 模型')) + '</option>' +
      '<option value="photos">' + escapeHtml(T('Photos', '照片')) + '</option>' +
      '<option value="dpv">DPV</option>' +
      '<option value="symptom">' + escapeHtml(T('Symptoms', '症状')) + '</option>' +
      '<option value="vector">' + escapeHtml(T('Vectors', '介体')) + '</option>' +
      '<option value="outbreak">' + escapeHtml(T('Outbreak context', '疫情上下文')) + '</option>' +
    '</select>' +
    '<select id="ref-sort">' +
      '<option value="species">' + escapeHtml(T('Sort: species', '排序：物种')) + '</option>' +
      '<option value="accession">' + escapeHtml(T('Sort: accession', '排序：登录号')) + '</option>' +
      '<option value="year">' + escapeHtml(T('Sort: year (newest)', '排序：年份（新→旧）')) + '</option>' +
      '<option value="length">' + escapeHtml(T('Sort: length (longest)', '排序：长度（长→短）')) + '</option>' +
    '</select>' +
    '<button id="ref-reset" type="button">Reset</button>' +
    '<a class="pvdb-refbar-csv" href="/data/virus_entity_index.csv" download ' +
      'title="' + escapeAttr(T('Species-level entity list (CSV)', '物种级实体清单（CSV）')) + '">' +
      escapeHtml(T('Entity CSV', '物种 CSV')) + '</a>' +
    '<span class="pvdb-refbar-count" id="ref-count">—</span>' +
    '<div class="pvdb-refbar-hint">' + T(
      'Click a species name for its entity card; the card links to the virus profile. ' +
      'Family/genus follow MSL41; regulation and asset filters are species-level, so a match returns all records of that species. ' +
      'The dropdowns under the header filter a single column directly; Reset clears them. Text search needs at least 2 characters.',
      '点击物种名打开实体卡片；卡片内可跳转病毒全档。科/属按 MSL41；法规与数据资产是物种级筛选，命中后返回该物种的全部记录；' +
      '表头下方的下拉框可直接按该列筛选（长度列填最短/最长），Reset 一并清除；文本搜索至少 2 个字符。') + '</div>' +
    '<div class="pvdb-refbar-hint" id="ref-index-note" hidden></div>';

  const q = document.getElementById('ref-q');
  const family = document.getElementById('ref-family');
  const genus = document.getElementById('ref-genus');
  const hostsrc = document.getElementById('ref-hostsrc');
  const reg = document.getElementById('ref-reg');
  const asset = document.getElementById('ref-asset');
  const sort = document.getElementById('ref-sort');
  const reset = document.getElementById('ref-reset');
  if (filterReady) asset.disabled = false;

  q.value = looksLikeEmail(refState.q) ? '' : refState.q;
  if (looksLikeEmail(refState.q)) refState.q = '';
  if (hostsrc) hostsrc.value = refState.hostsrc;
  reg.value = refState.reg;
  asset.value = refState.asset;
  sort.value = refState.sort;

  // User input marker shared with the autofill guard in /lib/site-nav.js, so a
  // deliberately typed address is still searchable.
  ['keydown', 'paste', 'beforeinput'].forEach(function (ev) {
    q.addEventListener(ev, function () { q.dataset.pvdbTyped = '1'; }, { passive: true });
  });
  const applyQ = debounce(function () {
    refState.q = q.value.trim();
    applyRefFilters();
  }, 220);
  q.addEventListener('input', function () {
    const v = q.value.trim();
    if (looksLikeEmail(v) && q.dataset.pvdbTyped !== '1') {
      // Credential autofill, not a search: clear it before the debounce can
      // copy it into refState and history.replaceState().
      q.value = '';
      if (looksLikeEmail(refState.q)) {
        refState.q = '';
        applyRefFilters();
      }
      return;
    }
    applyQ();
  });
  family.addEventListener('change', function () {
    refState.taxonSpecies = null;
    if (window.PVDBTaxonomy) window.PVDBTaxonomy.clearActive();
    refState.family = family.value;
    applyRefFilters();
  });
  genus.addEventListener('change', function () {
    refState.taxonSpecies = null;
    if (window.PVDBTaxonomy) window.PVDBTaxonomy.clearActive();
    refState.genus = genus.value;
    applyRefFilters();
  });
  if (hostsrc) hostsrc.addEventListener('change', function () { refState.hostsrc = hostsrc.value; applyRefFilters(); });
  reg.addEventListener('change', function () { refState.reg = reg.value; applyRefFilters(); });
  asset.addEventListener('change', function () { refState.asset = asset.value; applyRefFilters(); });
  sort.addEventListener('change', function () { refState.sort = sort.value; applyRefSort(); });
  reset.addEventListener('click', function () {
    refState.q = ''; refState.family = ''; refState.genus = ''; refState.hostsrc = '';
    refState.reg = ''; refState.asset = ''; refState.sort = 'species';
    refState.taxonSpecies = null;
    if (window.PVDBTaxonomy) window.PVDBTaxonomy.clearActive();
    clearColumnFilters();
    q.value = ''; family.value = ''; genus.value = ''; if (hostsrc) hostsrc.value = ''; reg.value = '';
    asset.value = ''; sort.value = 'species';
    writeRefUrl();
    applyRefSort();
  });
}

function populateRefOptions() {
  const family = document.getElementById('ref-family');
  const genus = document.getElementById('ref-genus');
  if (!family || !genus) return;
  const fams = new Set(), gens = new Set();
  const seen = new Set();
  currentView.forEach(function (view) {
    const row = view.members[0];
    const name = rowSpecies(row);
    const key = name ? normKey(name) : '';
    if (key && seen.has(key)) return;
    if (key) seen.add(key);
    const ent = name ? entityRowFor(name) : null;
    const f = (ent && ent[1]) || (refFieldIdx.family >= 0 ? row[refFieldIdx.family] : '');
    const g = (ent && ent[2]) || (refFieldIdx.genus >= 0 ? row[refFieldIdx.genus] : '');
    if (f && f !== 'Unknown') fams.add(f);
    if (g && g !== 'Unknown') gens.add(g);
  });
  fillSelect(family, Array.from(fams).sort(), T('All families', '全部科'), refState.family);
  fillSelect(genus, Array.from(gens).sort(), T('All genera', '全部属'), refState.genus);
}

function fillSelect(sel, values, allLabel, current) {
  const keep = current || sel.value;
  sel.innerHTML = '<option value="">' + escapeHtml(allLabel) + '</option>' +
    values.map(function (v) { return '<option value="' + escapeAttr(v) + '">' + escapeHtml(v) + '</option>'; }).join('');
  if (keep && values.indexOf(keep) !== -1) sel.value = keep;
  else sel.value = '';
}

function applyRefFilters() {
  writeRefUrl();
  if (currentTable) currentTable.draw();
}

/* Taxonomy sidebar calls this with the species under the clicked node.
 * Species are normalised because full-database rows may append isolate tags. */
function setRefTaxonFilter(speciesNames, label) {
  if (!speciesNames || !speciesNames.length) {
    refState.taxonSpecies = null;
  } else {
    refState.taxonSpecies = new Set(speciesNames.map(normKey));
  }
  refState.family = '';
  refState.genus = '';
  const fam = document.getElementById('ref-family');
  const gen = document.getElementById('ref-genus');
  if (fam) fam.value = '';
  if (gen) gen.value = '';
  applyRefFilters();
}
window.setRefTaxonFilter = setRefTaxonFilter;

function applyRefSort() {
  writeRefUrl();
  if (!currentTable) return;
  const map = {
    species: [colPos(refFieldIdx.speciesIdx), 'asc'],
    accession: [colPos(refFieldIdx.accession), 'asc'],
    year: [colPos(refFieldIdx.year), 'desc'],
    length: [colPos(refFieldIdx.length), 'desc']
  };
  const target = map[refState.sort] || map.species;
  if (target[0] >= 0) currentTable.order([[target[0], target[1]]]).draw();
  else currentTable.draw();
}

function writeRefUrl() {
  const p = new URLSearchParams();
  // Never serialise a bare email into ?q= (autofill leak; a reload would
  // restore it even after the input itself was cleared).
  if (refState.q && !looksLikeEmail(refState.q)) p.set('q', refState.q);
  if (refState.family) p.set('family', refState.family);
  if (refState.genus) p.set('genus', refState.genus);
  if (refState.hostsrc) p.set('hostsrc', refState.hostsrc);
  if (refState.reg) p.set('reg', refState.reg);
  if (refState.asset) p.set('asset', refState.asset);
  if (refState.sort !== 'species') p.set('sort', refState.sort);
  const qs = p.toString();
  try { history.replaceState(null, '', qs ? location.pathname + '?' + qs : location.pathname); } catch (e) { /* noop */ }
}

function readRefUrl() {
  const p = new URLSearchParams(location.search);
  refState.q = (p.get('q') || p.get('virus') || '').trim();
  if (looksLikeEmail(refState.q)) {
    // An earlier autofill was captured into the URL; drop it and rewrite the
    // address bar so a reload/bookmark cannot restore the address.
    refState.q = '';
    p.delete('q');
    p.delete('virus');
    const qs = p.toString();
    try { history.replaceState(null, '', qs ? location.pathname + '?' + qs : location.pathname); } catch (e) { /* noop */ }
  }
  refState.family = (p.get('family') || '').trim();
  refState.genus = (p.get('genus') || '').trim();
  refState.hostsrc = (p.get('hostsrc') || '').trim().toLowerCase();
  refState.reg = (p.get('reg') || '').trim();
  refState.asset = (p.get('asset') || '').trim();
  const s = (p.get('sort') || '').trim();
  if (s && ['species', 'accession', 'year', 'length'].indexOf(s) !== -1) refState.sort = s;
}

function updateRefCount() {
  if (!currentTable) return;
  const el = document.getElementById('ref-count');
  if (!el) return;
  const ids = currentTable.rows({ search: 'applied' }).indexes().toArray();
  const species = new Set();
  let records = 0;
  for (let i = 0; i < ids.length; i++) {
    const view = currentView[ids[i]];
    if (!view) continue;
    records += view.members.length;
    for (let j = 0; j < view.members.length; j++) {
      const key = normKey(rowSpecies(view.members[j]));
      if (key) species.add(key);
    }
  }
  el.textContent = records.toLocaleString() + T(' records · ', ' 条记录 · ') +
    species.size.toLocaleString() + T(' species', ' 个物种');
}

/* ── custom filter + entity links ──────────────────────────────────── */
function installRefSearch() {
  if (window.__pvdbRefSearchInstalled) return;
  window.__pvdbRefSearchInstalled = true;
  $.fn.dataTable.ext.search.push(function (settings, data, dataIndex) {
    if (!settings.nTable || settings.nTable.id !== 'table') return true;
    const view = currentView[dataIndex];
    if (!view) return true;
    const row = view.members[0];

    if (refState.q && refState.q.length >= 2) {
      const blob = currentBlobs[dataIndex] || '';
      if (blob.indexOf(refState.q.toLowerCase()) === -1) return false;
    }

    if (refState.taxonSpecies && refState.taxonSpecies.size) {
      const hit = view.members.some(function (m) {
        return refState.taxonSpecies.has(normKey(rowSpecies(m)));
      });
      if (!hit) return false;
    }

    const ent = currentEntityRows[dataIndex] || null;
    if (refState.family) {
      const fam = (ent && ent[1]) || (refFieldIdx.family >= 0 ? row[refFieldIdx.family] : '');
      if (fam !== refState.family) return false;
    }
    if (refState.genus) {
      const gen = (ent && ent[2]) || (refFieldIdx.genus >= 0 ? row[refFieldIdx.genus] : '');
      if (gen !== refState.genus) return false;
    }
    if (refState.hostsrc && refFieldIdx.hostSource >= 0) {
      const hit = view.members.some(function (m) {
        return String(m[refFieldIdx.hostSource] || '').toLowerCase() === refState.hostsrc;
      });
      if (!hit) return false;
    }
    if (refState.reg) {
      const count = ent ? ent[3] : 0;
      if (refState.reg === '1' && !(count > 0)) return false;
      if (refState.reg === '0' && count > 0) return false;
    }
    if (refState.asset) {
      const mask = ent ? ent[4] : 0;
      if (!(mask & ASSET_BITS[refState.asset])) return false;
    }
    if (!matchesColumnFilters(view)) return false;
    return true;
  });

  document.addEventListener('click', function (e) {
    const trigger = e.target.closest('.pvdb-entity-link, .pvdb-entity-i');
    if (!trigger) return;
    e.preventDefault();
    const cell = trigger.closest('td');
    const link = cell ? cell.querySelector('.pvdb-entity-link') : trigger;
    if (link && link.dataset.entity && window.PVDBEntityCard) {
      let genomes = [];
      try { genomes = JSON.parse(link.dataset.genomes || '[]') || []; } catch (err) { genomes = []; }
      window.PVDBEntityCard.open(link.dataset.entity, { genomes: genomes });
    }
  });
}

/* Expand / collapse a virus row on the segmented page. */
function installGroupHandlers() {
  if (window.__pvdbGroupHandlersInstalled) return;
  window.__pvdbGroupHandlersInstalled = true;
  document.addEventListener('click', function (e) {
    const caret = e.target.closest('.pvdb-grp-caret');
    if (caret) {
      e.preventDefault();
      if (!currentTable) return;
      const tr = caret.closest('tr');
      if (!tr) return;
      const idx = currentTable.row(tr).index();
      if (idx >= 0) toggleGroupChild(idx);
      return;
    }
    const collapse = e.target.closest('.pvdb-seg-collapse');
    if (collapse) {
      e.preventDefault();
      if (!currentTable) return;
      const row = collapse.closest('tr');
      const prev = row && row.previousElementSibling;
      if (!prev) return;
      const idx = currentTable.row(prev).index();
      if (idx >= 0) toggleGroupChild(idx);
    }
  });
}

/* ── table loading ─────────────────────────────────────────────────── */
async function loadTable(tableId, isSegmented) {
  currentIsSeg = isSegmented;
  let src = currentSource === 'full'
    ? (isSegmented ? SOURCES.fullSeg : SOURCES.fullNon)
    : SOURCES.ref;
  document.getElementById('loading').style.display = '';
  document.getElementById('tableWrap').style.display = 'none';
  document.getElementById('toolbar').style.display = 'none';

  let resp = await fetch(src.file + '?v=3');
  // Split files may not exist on an older deployment: fall back to the full file.
  if (!resp.ok && currentSource === 'full' && src !== SOURCES.full) {
    src = SOURCES.full;
    resp = await fetch(src.file + '?v=3');
  }
  if (!resp.ok) {
    if (currentSource === 'full' && resp.status === 404) {
      document.getElementById('loading').innerHTML = '<p style="color:#856404;background:#fff3cd;padding:12px;border-radius:6px">' + T('Full database (211K rows) only available on', '完整库（21.1 万条）仅在') + ' <a href="https://plantvirusdb.top/reference/" target="_blank">' + T('production server', '生产服务器') + '</a>' + T('. Showing Ref database below.', ' 上提供，下面展示参考库。') + '</p>';
      currentSource = 'ref';
      return loadTable(tableId, isSegmented);
    }
    document.getElementById('loading').innerHTML = '<p style="color:red">' + src.file + ' not found</p>'; return;
  }
  const text = await resp.text();
  const hsLookup = currentSource === 'ref' ? await ensureHostSource() : null;

  Papa.parse(text, {
    header: true, skipEmptyLines: true, delimiter: '\t',
    complete(results) {
      const baseFields = results.meta.fields;
      const fields = baseFields.slice();
      const useHs = !!(hsLookup && currentSource === 'ref');
      if (useHs) fields.push('Host_Source');
      const hasCategory = baseFields.includes('Category');
      const rows = [];
      for (const row of results.data) {
        const arr = baseFields.map(f => (row[f] != null ? String(row[f]) : ''));
        if (useHs) arr.push(String(hsLookup[(row['Accession'] || '').trim()] || ''));
        const cat = hasCategory ? (row['Category'] || '') : null;
        if (hasCategory) {
          if (isSegmented && cat.startsWith('Segmented')) rows.push(arr);
          else if (!isSegmented && cat.startsWith('NonSegmented')) rows.push(arr);
        } else {
          const s = (row['Segment'] || '').trim();
          const hs = s.length > 0 && !/^\d+$/.test(s);
          if ((isSegmented && hs) || (!isSegmented && !hs)) rows.push(arr);
        }
      }
      currentRows = rows;
      currentFields = fields;

      const speciesIdx = fields.findIndex(f => f === 'Species_ICTV');
      refFieldIdx = {
        ictv: speciesIdx,
        speciesIdx: speciesIdx >= 0 ? speciesIdx : fields.findIndex(f => f === 'Species_Canonical'),
        canonical: fields.findIndex(f => f === 'Species_Canonical'),
        ncbi: fields.findIndex(f => f === 'Species_NCBI'),
        vname: fields.findIndex(f => f === 'Virus name(s)'),
        family: fields.findIndex(f => f === 'VMR_Family'),
        genus: fields.findIndex(f => f === 'VMR_Genus'),
        host: fields.findIndex(f => f === 'Host'),
        hostSource: fields.indexOf('Host_Source'),
        geo: fields.findIndex(f => f === 'Geo_Location'),
        accession: fields.findIndex(f => f === 'Accession'),
        segment: fields.findIndex(f => f === 'Segment'),
        segmentStd: fields.findIndex(f => f === 'Segment_std'),
        year: fields.findIndex(f => f === 'Collection_Date'),
        release: fields.findIndex(f => f === 'Release_Date'),
        category: fields.findIndex(f => f === 'Category'),
        seqType: fields.findIndex(f => f === 'Sequence_Type'),
        vmrSpecies: fields.findIndex(f => f === 'VMR_Species'),
        length: fields.findIndex(f => f === 'Length'),
        speciesCol: (speciesIdx >= 0 ? speciesIdx : 1) + 1
      };

      // Read URL state once, then build/refresh the filter bar.
      if (!currentFields.__pvdbUrlRead) {
        readRefUrl();
        currentFields.__pvdbUrlRead = true;
      }
      buildRefBar();
      document.getElementById('loading').style.display = 'none';
      document.getElementById('tableWrap').style.display = '';

      buildGroupToggle();
      renderViewRows();
      notifyTaxonomyScope();

      document.getElementById('selectedCount').textContent = '';
      document.getElementById('toolbar').style.display = '';
      document.querySelectorAll('.src-toggle').forEach(b => b.classList.toggle('active', b.dataset.src === currentSource));
      document.querySelectorAll('.seq-btn').forEach(b => b.classList.toggle('active', (b.dataset.seg === '1') === currentIsSeg));
    }
  });
}

/* ── segmented ⇄ virus view layer ──────────────────────────────────── */

function isGroupedView() { return !!groupByVirus; }

/* One row per virus on both browsers: segmented viruses merge their segments,
 * non-segmented viruses merge their isolate records.  Grouping is what keeps
 * the table from looking like it contains duplicate viruses. */
function groupKeyOf(name) {
  const raw = String(name == null ? '' : name);
  const stripped = raw.replace(/\[[^\]]*\]/g, ' ').replace(/\([^)]*\)/g, ' ');
  return normKey(stripped) || normKey(raw);
}

/* Species key for grouping.  Species_ICTV can carry isolate suffixes
 * ("Dioscorea bacilliform virus Cu1Da") and old labels, so prefer the
 * canonical species when present.  Guard the known canonical over-merge:
 * PEVYV1/5/6/10, TPV1/2, CPPV1/2 and CBTV1/2 were collapsed because the
 * canonical builder used to strip trailing digits; when the trailing numbers
 * differ, trust Species_ICTV instead. */
function groupSpecies(row) {
  const canonIdx = refFieldIdx.canonical, ictvIdx = refFieldIdx.ictv, ncbiIdx = refFieldIdx.ncbi;
  const canon = canonIdx >= 0 ? String(row[canonIdx] || '').trim() : '';
  const ictv = ictvIdx >= 0 ? String(row[ictvIdx] || '').trim() : '';
  if (!canon) return ictv || (ncbiIdx >= 0 ? String(row[ncbiIdx] || '').trim() : '');
  const cm = canon.match(/(\d+)\s*$/);
  const im = ictv.match(/(\d+)\s*$/);
  if (cm && im && cm[1] !== im[1]) return ictv;
  return canon;
}

/* Prefer the best-supported representative as the group's first member:
 * complete molecule > current ICTV name > RefSeq > newest.  Mirrors
 * scripts/dedupe_ref_sequences.py. */
function completenessRank(row) {
  const idx = refFieldIdx.category;
  const cat = idx >= 0 ? String(row[idx] || '') : '';
  const suffix = cat.indexOf('_') >= 0 ? cat.slice(cat.indexOf('_') + 1) : cat;
  const order = { Complete: 0, Partial_Genome: 1, CDS_Fragment: 2, Other_Partial: 3, Partial_taxid: 4 };
  return order[suffix] == null ? 9 : order[suffix];
}

function memberCompare(a, b) {
  const catA = completenessRank(a), catB = completenessRank(b);
  if (catA !== catB) return catA - catB;
  const vmrIdx = refFieldIdx.vmrSpecies;
  if (vmrIdx >= 0) {
    const aCur = String(a[refFieldIdx.ictv] || '').trim() && String(a[refFieldIdx.ictv] || '').trim() === String(a[vmrIdx] || '').trim();
    const bCur = String(b[refFieldIdx.ictv] || '').trim() && String(b[refFieldIdx.ictv] || '').trim() === String(b[vmrIdx] || '').trim();
    if (aCur !== bCur) return aCur ? -1 : 1;
  }
  const aRef = /RefSeq/i.test(String(a[refFieldIdx.seqType] || '')) ? 0 : 1;
  const bRef = /RefSeq/i.test(String(b[refFieldIdx.seqType] || '')) ? 0 : 1;
  if (aRef !== bRef) return aRef - bRef;
  const relIdx = refFieldIdx.release;
  if (relIdx >= 0) {
    const dA = Date.parse(String(a[relIdx] || '')) || 0;
    const dB = Date.parse(String(b[relIdx] || '')) || 0;
    if (dA !== dB) return dB - dA;
  }
  return String(a[refFieldIdx.accession] || '').localeCompare(String(b[refFieldIdx.accession] || ''));
}

function segLabel(row) {
  const idx = refFieldIdx.segmentStd >= 0 ? refFieldIdx.segmentStd : refFieldIdx.segment;
  return (idx >= 0 ? row[idx] : '') || '';
}

function segCompare(a, b) {
  return String(a || '').localeCompare(String(b || ''), undefined, { numeric: true, sensitivity: 'base' });
}

function buildViewRows() {
  openGroups = new Set();
  if (!isGroupedView()) {
    currentView = currentRows.map(function (row) {
      return { kind: 'row', key: '', members: [row] };
    });
    return;
  }
  const map = new Map();
  currentRows.forEach(function (row) {
    const name = groupSpecies(row) || '';
    const key = groupKeyOf(name) || ('acc:' + (row[refFieldIdx.accession] || ''));
    let group = map.get(key);
    if (!group) {
      group = { kind: 'group', key: key, species: name, members: [], speciesIdx: -1 };
      map.set(key, group);
    }
    if (!group.species && name) group.species = name;
    group.members.push(row);
  });
  currentView = Array.from(map.values()).sort(function (a, b) {
    return String(a.species).localeCompare(String(b.species));
  });
  /* The first member is the row's displayed accession and the first entry in
   * the expanded detail.  Keep the best-supported record there. */
  currentView.forEach(function (group) {
    group.members.sort(memberCompare);
    if (!group.species) group.species = rowSpecies(group.members[0]) || '';
  });
  currentView.forEach(function (group) {
    const head = group.members[0];
    group.speciesIdx = (refFieldIdx.ictv >= 0 && head[refFieldIdx.ictv]) ? refFieldIdx.ictv
      : (refFieldIdx.canonical >= 0 && head[refFieldIdx.canonical]) ? refFieldIdx.canonical
      : refFieldIdx.ncbi;
  });
}

function distinctValues(members, idx) {
  const vals = [], seen = Object.create(null);
  members.forEach(function (row) {
    const v = String(row[idx] == null ? '' : row[idx]).trim();
    if (!v || seen[v]) return;
    seen[v] = 1;
    vals.push(v);
  });
  return vals;
}

function distinctCell(members, idx, limit) {
  const vals = distinctValues(members, idx);
  if (!vals.length) return '';
  const max = limit || 2;
  let html = escapeHtml(vals.slice(0, max).join(' / '));
  if (vals.length > max) {
    html += ' <span class="pvdb-grp-more" title="' +
      escapeAttr(vals.slice(max).join(', ')) + '">+' + (vals.length - max) + '</span>';
  }
  return html;
}

function categoryCell(members, idx) {
  const counts = new Map();
  members.forEach(function (row) {
    const v = String(row[idx] || '').trim();
    if (!v) return;
    counts.set(v, (counts.get(v) || 0) + 1);
  });
  if (!counts.size) return '';
  return Array.from(counts.entries()).map(function (entry) {
    return escapeHtml(entry[0]) +
      (entry[1] > 1 ? ' <span class="pvdb-grp-more">×' + entry[1] + '</span>' : '');
  }).join(' ');
}

function totalLengthCell(members, idx) {
  let sum = 0, n = 0;
  members.forEach(function (row) {
    const v = parseFloat(String(row[idx] || '').replace(/,/g, ''));
    if (!isNaN(v)) { sum += v; n += 1; }
  });
  if (!n) return '';
  return '<span title="' +
    escapeAttr(currentIsSeg
      ? T('Sum over ' + n + ' segment records', n + ' 条节段记录合计')
      : T('Sum over ' + n + ' isolate records', n + ' 条分离株记录合计')) + '">' +
    sum.toLocaleString() + '</span>';
}

function segmentChips(members, idx) {
  // On a merged row the Segment column shows the standardised names from
  // Segment_std (the "correction"); the raw source label stays in the tooltip.
  const stdIdx = refFieldIdx.segmentStd;
  const preferStd = idx === refFieldIdx.segment && stdIdx >= 0;
  const labels = new Map();  // label -> Set(raw labels it came from)
  members.forEach(function (row) {
    const raw = String(row[idx] == null ? '' : row[idx]).trim();
    const std = preferStd ? String(row[stdIdx] == null ? '' : row[stdIdx]).trim() : '';
    const label = std || raw;
    if (!label) return;
    if (!labels.has(label)) labels.set(label, new Set());
    if (raw && raw !== label) labels.get(label).add(raw);
  });
  if (!labels.size) return '';
  const vals = Array.from(labels.keys()).sort(segCompare);
  const max = 8;
  let html = vals.slice(0, max).map(function (v) {
    const raw = Array.from(labels.get(v) || []);
    const title = raw.length
      ? ' title="' + escapeAttr(T('source label: ', '原始值：') + raw.join(', ')) + '"'
      : '';
    return '<span class="pvdb-seg-chip"' + title + '>' + escapeHtml(v) + '</span>';
  }).join('');
  if (vals.length > max) {
    html += ' <span class="pvdb-grp-more" title="' +
      escapeAttr(vals.slice(max).join(', ')) + '">+' + (vals.length - max) + '</span>';
  }
  return html;
}

function viewGenomes(view) {
  const out = [], seen = Object.create(null);
  view.members.forEach(function (row) {
    const acc = String(row[refFieldIdx.accession] || '').trim();
    if (!acc || seen[acc]) return;
    seen[acc] = 1;
    out.push({ acc: acc, seg: String(segLabel(row) || '').trim() });
  });
  out.sort(function (a, b) {
    return segCompare(a.seg, b.seg) || segCompare(a.acc, b.acc);
  });
  return out;
}

function speciesCellHtml(view) {
  const best = view.species || '';
  return '<span class="pvdb-grp-species"><a href="#" class="pvdb-entity-link" data-entity="' +
    escapeAttr(best) + '" data-genomes="' + escapeAttr(JSON.stringify(viewGenomes(view))) +
    '">' + escapeHtml(best) + '</a><span class="pvdb-entity-i" title="' +
    escapeAttr(T('Open entity card', '打开实体卡片')) + '">&#9432;</span>' +
    '<span class="pvdb-grp-badge">' + view.members.length +
    escapeHtml(currentIsSeg ? T(' seg', ' 段') : T(' records', ' 条')) + '</span></span>';
}

function truncate(text, n) {
  const s = String(text || '');
  return s.length > n ? s.slice(0, n - 1) + '…' : s;
}

function groupCellHtml(view, idx) {
  const members = view.members;
  if (idx === view.speciesIdx) return speciesCellHtml(view);
  if (idx === refFieldIdx.accession) {
    const first = String(members[0][idx] || '').trim();
    if (!first) return '';
    let html = '<a href="https://www.ncbi.nlm.nih.gov/nuccore/' +
      encodeURIComponent(first) + '" target="_blank" rel="noopener">' +
      escapeHtml(first) + '</a>';
    if (members.length > 1) {
      html += ' <span class="pvdb-grp-more">+' + (members.length - 1) + '</span>';
    }
    return html;
  }
  if (idx === refFieldIdx.hostSource) {
    const vals = distinctValues(members, idx);
    if (!vals.length) return '';
    return vals.map(hostSourceBadge).join(' ');
  }
  if (idx === refFieldIdx.length) return totalLengthCell(members, idx);
  if (idx === refFieldIdx.segmentStd || idx === refFieldIdx.segment) return segmentChips(members, idx);
  if (currentFields[idx] === 'Category') return categoryCell(members, idx);
  if (currentFields[idx] === 'GenBank_Title') {
    const titles = distinctValues(members, idx);
    if (!titles.length) return '';
    let html = '<span title="' + escapeAttr(titles.join(' · ')) + '">' +
      escapeHtml(truncate(titles[0], 70)) + '</span>';
    if (titles.length > 1) html += ' <span class="pvdb-grp-more">+' + (titles.length - 1) + '</span>';
    return html;
  }
  if (idx === refFieldIdx.ictv || idx === refFieldIdx.canonical || idx === refFieldIdx.ncbi) {
    return distinctCell(members, idx, 1);
  }
  return distinctCell(members, idx, 2);
}

function buildDisplayOrder() {
  currentDisplayIdx = currentFields.map(function (f, i) { return i; });
  const segIdx = refFieldIdx.segment;
  const stdIdx = refFieldIdx.segmentStd;
  if (segIdx >= 0 && stdIdx >= 0 && stdIdx !== segIdx + 1) {
    const rest = currentDisplayIdx.filter(function (i) { return i !== stdIdx; });
    rest.splice(rest.indexOf(segIdx) + 1, 0, stdIdx);
    currentDisplayIdx = rest;
  }
  const hsIdx = refFieldIdx.hostSource;
  if (hsIdx >= 0) {
    const rest = currentDisplayIdx.filter(function (i) { return i !== hsIdx; });
    const anchor = refFieldIdx.host;
    let pos = anchor >= 0 ? rest.indexOf(anchor) : rest.indexOf(refFieldIdx.speciesIdx);
    if (pos < 0) pos = rest.indexOf(refFieldIdx.speciesIdx);
    if (pos >= 0) rest.splice(pos + 1, 0, hsIdx);
    else rest.push(hsIdx);
    currentDisplayIdx = rest;
  }
}

/* DataTables column position (1-based: +1 for the checkbox column). */
function colPos(fieldIdx) {
  const p = currentDisplayIdx.indexOf(fieldIdx);
  return p < 0 ? -1 : p + 1;
}

function buildDataRows() {
  return currentView.map(function (view, i) {
    let cells;
    if (view.kind === 'group') {
      cells = currentDisplayIdx.map(function (idx) { return groupCellHtml(view, idx); });
    } else {
      const row = view.members[0];
      cells = currentDisplayIdx.map(function (idx) {
        const value = row[idx] || '';
        if (idx === refFieldIdx.speciesIdx) {
          const best = rowSpecies(row);
          return '<a href="#" class="pvdb-entity-link" data-entity="' + escapeAttr(best) +
            '" data-genomes="' + escapeAttr(JSON.stringify([{
              acc: String(row[refFieldIdx.accession] || '').trim(),
              seg: String(segLabel(row) || '').trim()
            }])) + '">' + escapeHtml(value) + '</a><span class="pvdb-entity-i" title="' +
            escapeAttr(T('Open entity card', '打开实体卡片')) + '">&#9432;</span>';
        }
        if (idx === refFieldIdx.accession) {
          return '<a href="https://www.ncbi.nlm.nih.gov/nuccore/' +
            encodeURIComponent(value) + '" target="_blank" rel="noopener">' +
            escapeHtml(value) + '</a>';
        }
        if (idx === refFieldIdx.hostSource) return value ? hostSourceBadge(value) : '';
        return escapeHtml(value);
      });
    }
    const caret = view.kind === 'group'
      ? '<button type="button" class="pvdb-grp-caret" aria-label="' +
        escapeAttr(T('Expand segments', '展开节段')) + '">&#9656;</button>'
      : '';
    return ['<input type="checkbox" class="rowCheck" data-idx="' + i + '">' + caret].concat(cells);
  });
}

const DETAIL_FIELDS = ['Segment', 'Segment_std', 'Accession', 'Proteins', 'Length',
  'Nuc_Completeness', 'Sequence_Type', 'Topology', 'Molecule_type', 'Collection_Date', 'Host',
  'Host_Source', 'Country', 'Country_Subdivision', 'Geo_Location', 'GenBank_Title'];

function segmentDetailHtml(view) {
  const members = view.members.slice().sort(function (a, b) {
    return segCompare(segLabel(a), segLabel(b)) || segCompare(a[refFieldIdx.accession], b[refFieldIdx.accession]);
  });
  // 'Proteins' is a virtual column fed lazily from /reference/protein/.
  const cols = DETAIL_FIELDS.filter(function (f) {
    return f === 'Proteins' || currentFields.indexOf(f) !== -1;
  });
  // Segmented detail header leads with the segment count, then the labels.
  // Records can outnumber segments when a segment has several isolates.
  const segNames = [];
  members.forEach(function (row) {
    const s = String(segLabel(row) || '').trim();
    if (s && segNames.indexOf(s) === -1) segNames.push(s);
  });
  segNames.sort(segCompare);
  let segText = '';
  if (segNames.length) {
    segText = segNames.length + T(' segments', ' 个节段') +
      ' (' + segNames.join(' / ') + ')';
    if (members.length !== segNames.length) {
      segText += ' · ' + members.length + T(' records', ' 条记录');
    }
  } else {
    segText = members.length + (currentIsSeg
      ? T(' segment records', ' 条节段记录')
      : T(' isolate records', ' 条分离株记录'));
  }
  let html = '<div class="pvdb-seg-detail"><div class="pvdb-seg-detail-head">' +
    escapeHtml(view.species) + '<span class="pvdb-seg-detail-n">' +
    escapeHtml(segText) + '</span>' +
    (members.length > 1 ? '<button type="button" class="pvdb-seg-collapse" data-collapse="' +
      escapeAttr(view.key) + '">' + escapeHtml(T('Collapse', '收起')) + '</button>' : '') +
    '</div>';
  html += '<table class="pvdb-seg-table"><thead><tr>' +
    cols.map(function (f) {
      const label = f === 'Proteins' ? T('Proteins', '参考蛋白') : (f === 'Host_Source' ? T('Host source', '宿主来源') : f);
      return '<th>' + escapeHtml(label) + '</th>';
    }).join('') + '</tr></thead><tbody>';
  members.forEach(function (row) {
    const acc = String(row[refFieldIdx.accession] || '');
    html += '<tr>' + cols.map(function (f) {
      if (f === 'Proteins') {
        return '<td class="pvdb-seg-prot" data-acc="' + escapeAttr(acc) + '">…</td>';
      }
      const idx = currentFields.indexOf(f);
      const value = row[idx] || '';
      if (f === 'Accession' && value) {
        return '<td><a href="https://www.ncbi.nlm.nih.gov/nuccore/' +
          encodeURIComponent(value) + '" target="_blank" rel="noopener">' +
          escapeHtml(value) + '</a></td>';
      }
      if (f === 'Length' && value && !isNaN(parseFloat(value))) {
        return '<td>' + parseFloat(value).toLocaleString() + '</td>';
      }
      if (f === 'Host_Source') {
        return '<td>' + (value ? hostSourceBadge(value) : '') + '</td>';
      }
      return '<td>' + escapeHtml(value) + '</td>';
    }).join('') + '</tr>';
  });
  return html + '</tbody></table></div>';
}

function childRowHtml(view) {
  return '<tr class="pvdb-seg-child"><td colspan="' + (currentFields.length + 1) + '">' +
    segmentDetailHtml(view) + '</td></tr>';
}

/* Fill the per-segment protein count lazily from /reference/protein/.
 * One small API call per accession, cached on the card side. */
function hydrateProteinCells(childTr) {
  if (!childTr) return;
  childTr.querySelectorAll('.pvdb-seg-prot[data-acc]').forEach(function (cell) {
    const acc = (cell.dataset.acc || '').trim();
    if (!acc) { cell.textContent = '–'; return; }
    if (!window.PVDBEntityCard || typeof window.PVDBEntityCard.proteinGenome !== 'function') {
      cell.innerHTML = '<a href="/reference/protein/reference/genome/' +
        encodeURIComponent(acc) + '" target="_blank" rel="noopener">↗</a>';
      return;
    }
    window.PVDBEntityCard.proteinGenome(acc).then(function (g) {
      const rows = (g && g.rows) || [];
      if (!rows.length) { cell.textContent = '–'; return; }
      cell.innerHTML = '<a href="/reference/protein/reference/genome/' +
        encodeURIComponent(acc) + '" target="_blank" rel="noopener" title="' +
        escapeAttr(T('Open proteins for this genome', '打开该基因组的参考蛋白')) + '">' +
        rows.length + escapeHtml(T(' proteins', ' 个蛋白')) + ' ↗</a>';
    });
  });
}

function toggleGroupChild(idx) {
  if (!currentTable) return;
  const view = currentView[idx];
  if (!view || view.kind !== 'group') return;
  const tr = $(currentTable.row(idx).node());
  if (!tr.length) return;
  if (openGroups.has(view.key)) {
    openGroups.delete(view.key);
    tr.removeClass('pvdb-grp-open');
    tr.next('tr.pvdb-seg-child').remove();
  } else {
    openGroups.add(view.key);
    tr.addClass('pvdb-grp-open');
    tr.after(childRowHtml(view));
    hydrateProteinCells(tr.next('tr.pvdb-seg-child')[0]);
  }
}

function restoreOpenChildren() {
  if (!isGroupedView() || !currentTable) return;
  $(currentTable.table().node()).find('tr.pvdb-seg-child').remove();
  const api = currentTable;
  api.rows({ page: 'current' }).every(function () {
    const view = currentView[this.index()];
    if (!view || view.kind !== 'group' || !openGroups.has(view.key)) return;
    const tr = $(this.node());
    if (!tr.length) return;
    tr.addClass('pvdb-grp-open');
    tr.after(childRowHtml(view));
    hydrateProteinCells(tr.next('tr.pvdb-seg-child')[0]);
  });
}

function groupToggleEl() {
  const count = document.getElementById('countText');
  if (!count) return null;
  let el = document.getElementById('segGroupToggleWrap');
  if (!el) {
    el = document.createElement('label');
    el.className = 'pvdb-group-toggle';
    el.id = 'segGroupToggleWrap';
    el.innerHTML = '<input type="checkbox" id="segGroupToggle"><span>' +
      escapeHtml(T('Group by virus', '按病毒合并')) + '</span>';
    count.parentNode.insertBefore(el, count);
    el.querySelector('input').addEventListener('change', function () {
      groupByVirus = this.checked;
      if (currentIsSeg) renderViewRows();
    });
  }
  return el;
}

function buildGroupToggle() {
  const el = groupToggleEl();
  if (!el) return;
  el.style.display = '';
  el.querySelector('input').checked = groupByVirus;
  const label = el.querySelector('span');
  if (label) label.textContent = T('Group by virus', '按病毒合并');
  el.title = currentIsSeg
    ? T('Merge all segments of one virus into one row; expand the row to list each segment record.',
        '把一个病毒的所有节段合并为一行，展开行查看各节段记录。')
    : T('Merge all isolate records of one virus into one row; expand the row to list each record.',
        '把一个病毒的所有分离株记录合并为一行，展开行查看各条记录。');
}

function renderViewRows() {
  buildViewRows();
  rebuildBlobs();
  populateRefOptions();
  renderDataTable();
  notifyTaxonomyScope();
  if (refState.sort !== 'species') applyRefSort();
}

function notifyTaxonomyScope() {
  if (!window.PVDBTaxonomy || typeof window.PVDBTaxonomy.setScope !== 'function') return;
  const species = new Set(), display = new Map();
  currentRows.forEach(function (row) {
    const name = rowSpecies(row);
    const key = normKey(name);
    if (!key) return;
    species.add(key);
    if (!display.has(key)) display.set(key, name);
  });
  window.PVDBTaxonomy.setScope({
    key: currentIsSeg ? 'segmented' : 'nonsegmented',
    species: species,
    display: display
  });
}

/* ── per-column filters (select row under the header) ──────────────── */

function matchesColumnFilters(view) {
  for (const field in colFilterState) {
    const filter = colFilterState[field];
    const idx = currentFields.indexOf(field);
    if (idx < 0 || filter == null) continue;
    if (typeof filter === 'string') {
      // A group matches when any of its segment records carries the value,
      // i.e. "show viruses that have a circular / Segmented_Complete record".
      const hit = view.members.some(function (row) {
        return String(row[idx] == null ? '' : row[idx]) === filter;
      });
      if (!hit) return false;
    } else {
      let value;
      if (view.kind === 'group' && field === 'Length') {
        // The grouped cell shows the summed genome length; filter on that.
        let sum = 0, n = 0;
        view.members.forEach(function (row) {
          const v = parseFloat(String(row[idx] || '').replace(/,/g, ''));
          if (!isNaN(v)) { sum += v; n += 1; }
        });
        if (!n) return false;
        value = sum;
      } else {
        value = parseFloat(String(view.members[0][idx] || '').replace(/,/g, ''));
      }
      if (isNaN(value)) return false;
      if (filter.min != null && value < filter.min) return false;
      if (filter.max != null && value > filter.max) return false;
    }
  }
  return true;
}

function makeColumnSelect(field, idx) {
  const counts = new Map();
  currentRows.forEach(function (row) {
    const v = String(row[idx] == null ? '' : row[idx]).trim();
    if (!v) return;
    counts.set(v, (counts.get(v) || 0) + 1);
  });
  if (!counts.size) return null;
  const vals = Array.from(counts.keys()).sort(function (a, b) {
    const d = counts.get(b) - counts.get(a);
    return d !== 0 ? d : segCompare(a, b);
  });
  const sel = document.createElement('select');
  sel.className = 'pvdb-cf-select';
  sel.dataset.field = field;
  sel.title = T('Filter by ', '按 ') + field + T(' — values ordered by record count', ' 筛选（按记录数排序）');
  const active = colFilterState[field];
  if (active != null && typeof active === 'string' && vals.indexOf(active) === -1) {
    delete colFilterState[field];
  }
  let html = '<option value="">' + escapeHtml(T('All', '全部')) + '</option>';
  vals.forEach(function (v) {
    const label = field === 'Host_Source' ? hostSourceText(v) : v;
    html += '<option value="' + escapeAttr(v) + '"' +
      (colFilterState[field] === v ? ' selected' : '') + '>' + escapeHtml(label) + '</option>';
  });
  sel.innerHTML = html;
  sel.addEventListener('change', function () {
    if (this.value) colFilterState[field] = this.value;
    else delete colFilterState[field];
    if (currentTable) currentTable.draw();
  });
  return sel;
}

function makeLengthRange() {
  const wrap = document.createElement('span');
  wrap.className = 'pvdb-cf-range';
  const cur = colFilterState.Length || {};
  const min = document.createElement('input');
  min.type = 'number'; min.min = '0'; min.step = '1';
  min.placeholder = T('min', '最短');
  const max = document.createElement('input');
  max.type = 'number'; max.min = '0'; max.step = '1';
  max.placeholder = T('max', '最长');
  if (cur.min != null) min.value = cur.min;
  if (cur.max != null) max.value = cur.max;
  const apply = debounce(function () {
    const lo = min.value === '' ? null : parseFloat(min.value);
    const hi = max.value === '' ? null : parseFloat(max.value);
    if ((lo == null || isNaN(lo)) && (hi == null || isNaN(hi))) delete colFilterState.Length;
    else colFilterState.Length = {
      min: (lo == null || isNaN(lo)) ? null : lo,
      max: (hi == null || isNaN(hi)) ? null : hi
    };
    if (currentTable) currentTable.draw();
  }, 280);
  min.addEventListener('input', apply);
  max.addEventListener('input', apply);
  wrap.appendChild(min);
  wrap.appendChild(max);
  return wrap;
}

function buildColumnFilters() {
  if (!currentTable) return;
  const header = currentTable.table().header();
  const old = header.querySelector('tr.pvdb-colfilter');
  if (old) old.remove();
  const tr = document.createElement('tr');
  tr.className = 'pvdb-colfilter';
  const ncols = currentFields.length + 1;
  for (let c = 0; c < ncols; c++) {
    const th = document.createElement('th');
    const fieldIdx = c > 0 ? currentDisplayIdx[c - 1] : -1;
    const field = fieldIdx >= 0 ? currentFields[fieldIdx] : '';
    if (c === 0) {
      th.className = 'pvdb-cf-empty';
    } else if (field === 'Length') {
      th.appendChild(makeLengthRange());
    } else if (COL_FILTER_SELECTS.indexOf(field) !== -1) {
      const idx = fieldIdx;
      if (distinctValues(currentRows, idx).length <= 400) {
        const filterSelect = makeColumnSelect(field, idx);
        if (filterSelect) th.appendChild(filterSelect);
      }
    }
    tr.appendChild(th);
  }
  header.appendChild(tr);
  // Drop stale state for columns that no longer expose a control (e.g. after
  // switching to the Full DB where a field has too many distinct values).
  const controlled = {};
  tr.querySelectorAll('.pvdb-cf-select').forEach(function (sel) { controlled[sel.dataset.field] = 1; });
  if (tr.querySelector('.pvdb-cf-range')) controlled.Length = 1;
  Object.keys(colFilterState).forEach(function (k) {
    if (!controlled[k]) delete colFilterState[k];
  });
  syncColumnFilterVisibility();
  currentTable.columns.adjust();
}

function syncColumnFilterVisibility() {
  if (!currentTable) return;
  const tr = currentTable.table().header().querySelector('tr.pvdb-colfilter');
  if (!tr) return;
  const cells = tr.children;
  currentTable.columns().every(function (i) {
    if (cells[i]) cells[i].style.display = this.visible() ? '' : 'none';
  });
}

function clearColumnFilters() {
  Object.keys(colFilterState).forEach(function (k) { delete colFilterState[k]; });
  document.querySelectorAll('#table .pvdb-cf-select').forEach(function (sel) { sel.value = ''; });
  document.querySelectorAll('#table .pvdb-cf-range input').forEach(function (inp) { inp.value = ''; });
}

function renderDataTable() {
  const fields = currentFields;
  buildDisplayOrder();
  if (currentTable) { currentTable.destroy(); currentTable = null; }
  $('#tableWrap').empty();
  const tbl = document.createElement('table');
  tbl.id = 'table';
  tbl.className = 'display'; tbl.style.width = '100%';
  document.getElementById('tableWrap').appendChild(tbl);

  const cols = [{ title: '<input type="checkbox" id="selectAll" onclick="toggleAll(this)">', orderable: false, width: '58px' },
    ...currentDisplayIdx.map((fi) => ({ title: fields[fi] === 'Host_Source' ? T('Host source', '宿主来源') : fields[fi] }))];

  currentTable = $(tbl).DataTable({
    data: buildDataRows(), columns: cols, deferRender: true,
    pageLength: 50, lengthMenu: [[25, 50, 100, 500, -1], [25, 50, 100, 500, T('All', '全部')]],
    language: {
      search: T('Search:', '搜索：'),
      lengthMenu: T('Show _MENU_ entries', '显示 _MENU_ 条'),
      info: T('Showing _START_ to _END_ of _TOTAL_ entries', '显示第 _START_–_END_ 条，共 _TOTAL_ 条'),
      infoEmpty: T('No entries', '无记录'),
      infoFiltered: T('(filtered from _MAX_ total entries)', '（从 _MAX_ 条中筛选）'),
      zeroRecords: T('No matching records found', '未找到匹配记录'),
      paginate: { first: T('First', '首页'), last: T('Last', '末页'),
                  next: T('Next', '下一页'), previous: T('Previous', '上一页') }
    },
    order: [[colPos(refFieldIdx.speciesIdx), 'asc']],
    dom: 'Br<"pv-table-window"t>ip',
    buttons: [
      { extend: 'colvis', text: T('Columns', '列') },
      { text: T('CSV Selected', '导出所选 CSV'), action: function() { exportSelected('csv'); } },
      { text: T('TSV Selected', '导出所选 TSV'), action: function() { exportSelected('tsv'); } },
      { text: T('Copy Selected', '复制所选'), action: function() { exportSelected('copy'); } }
    ],
    columnDefs: [{ targets: [0], searchable: false, render: (d) => d }],
    initComplete: function () {
      // Scroll only the grid. Export controls and pagination stay in the page flow.
      const viewport = this.api().table().node().parentElement;
      viewport.tabIndex = 0;
      viewport.setAttribute('role', 'region');
      viewport.setAttribute('aria-labelledby', 'tableTitle');
      this.api().columns.adjust().draw();
      updateRefCount();
    },
    drawCallback: function () {
      restoreOpenChildren();
      syncColumnFilterVisibility();
    }
  });
  buildColumnFilters();
  currentTable.on('draw', debounce(updateRefCount, 120));
  updateRefCount();

  // Fix alignment after tab switch or resize
  $(window).off('resize.pvdbRef').on('resize.pvdbRef', function() {
    if (currentTable) currentTable.columns.adjust().draw();
  });

  const sp = new Set();
  currentRows.forEach(function (row) {
    const key = normKey(rowSpecies(row));
    if (key) sp.add(key);
  });
  let summaryText = currentRows.length.toLocaleString() + T(' records', ' 条记录');
  if (isGroupedView()) {
    summaryText += ' · ' + currentView.length.toLocaleString() + T(' viruses', ' 个病毒');
  } else {
    summaryText += ' · ' + sp.size.toLocaleString() + T(' species', ' 个物种');
  }
  document.getElementById('countText').textContent = summaryText;
}

function toggleAll(el) {
  const checked = el.checked;
  document.querySelectorAll('.rowCheck').forEach(cb => { cb.checked = checked; });
  updateSelectedCount();
}
document.addEventListener('change', function(e) { if (e.target.classList.contains('rowCheck')) updateSelectedCount(); });

function selectedViews() {
  const out = [];
  document.querySelectorAll('.rowCheck:checked').forEach(cb => {
    const i = parseInt(cb.dataset.idx);
    if (i >= 0 && i < currentView.length) out.push(currentView[i]);
  });
  return out;
}

function getSelected() {
  const sel = [];
  selectedViews().forEach(function (view) {
    view.members.forEach(function (row) { sel.push(row); });
  });
  return sel;
}
function updateSelectedCount() {
  const n = document.querySelectorAll('.rowCheck:checked').length;
  document.getElementById('selectedCount').textContent = n > 0 ? T(n + ' selected', '已选 ' + n + ' 条') : '';
}

function copyToClipboard(text) {
  if (navigator.clipboard && navigator.clipboard.writeText) {
    navigator.clipboard.writeText(text);
  } else {
    const ta = document.createElement('textarea');
    ta.value = text; ta.style.position = 'fixed'; ta.style.opacity = '0';
    document.body.appendChild(ta); ta.select();
    document.execCommand('copy');
    document.body.removeChild(ta);
  }
}

function visibleRowIndexes() {
  return currentTable.rows({ filter: 'applied' }).indexes().toArray();
}

function exportSelected(fmt) {
  const rows = getSelected();
  const sep = fmt === 'tsv' ? '\t' : ',';
  const header = currentFields.join(sep);
  let body;
  if (rows.length) {
    body = rows.map(v => v.map(function (x) {
      return sep !== '\t' ? '"' + String(x).replace(/"/g, '""') + '"' : x;
    }).join(sep)).join('\n');
  } else {
    // Export every record passing the current filters — raw TSV values, not
    // display HTML. In grouped view a virus contributes all of its segments.
    const ids = visibleRowIndexes();
    const out = [];
    ids.forEach(function (i) {
      const view = currentView[i];
      if (!view) return;
      view.members.forEach(function (row) {
        out.push(row.map(function (x) {
          return sep !== '\t' ? '"' + String(x).replace(/"/g, '""') + '"' : x;
        }).join(sep));
      });
    });
    body = out.join('\n');
  }
  if (fmt === 'copy') {
    copyToClipboard(header + '\n' + body);
    if (rows.length) alert(T(rows.length + ' rows copied to clipboard', '已复制 ' + rows.length + ' 行到剪贴板'));
    return;
  }
  const ext = fmt === 'tsv' ? '.tsv' : '.csv';
  const mime = fmt === 'tsv' ? 'text/tab-separated-values' : 'text/csv';
  downloadBlob(header + '\n' + body, 'selected' + ext, mime);
}

function downloadBlob(content, filename, mime) {
  const blob = new Blob([content], { type: mime + ';charset=utf-8' });
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a'); a.href = url; a.download = filename; a.click();
  URL.revokeObjectURL(url);
}

function switchSource(src) {
  if (src === currentSource) return;
  currentSource = src;
  loadTable('#table', currentIsSeg);
}

/* Merged Sequences page (2026-12-08): Segmented ⇄ Non-segmented replaces the
 * former Ref/Full switch. The mode lives in ?type=seg|nonseg so the view is
 * linkable and survives reload. */
function switchSequenceType(isSegmented) {
  if (isSegmented === currentIsSeg) return;
  try {
    const u = new URL(location.href);
    u.searchParams.set('type', isSegmented ? 'seg' : 'nonseg');
    history.replaceState(null, '', u);
  } catch (e) { /* noop */ }
  document.querySelectorAll('.seq-btn').forEach(b => b.classList.toggle('active', (b.dataset.seg === '1') === isSegmented));
  loadTable('#table', isSegmented);
}

// 语言切换后重建表格，让 DataTables 自身生成的界面文案跟着变
window.PVDB_onLangChange = function () {
  const host = document.getElementById('ref-filterbar');
  if (host) { host.dataset.built = ''; host.innerHTML = ''; }
  if (currentTable) loadTable('#table', currentIsSeg);
};

// Install the shared custom search early (jQuery is loaded before this file).
installRefSearch();
installGroupHandlers();
// 慢连接/省流量：筛选索引推迟到首次交互再拉（0.79MB），否则立即加载。
function deferFilterIndex() {
  const c = navigator.connection;
  return !!(c && (c.saveData || /(^|-)2g$/.test(c.effectiveType || '')));
}
if (deferFilterIndex()) {
  const kick = function () { loadFilterIndex(); };
  ['pointerdown', 'focusin', 'keydown'].forEach(function (ev) {
    document.addEventListener(ev, kick, { capture: true, once: true });
  });
} else {
  loadFilterIndex();
}
// 先渲染筛选栏骨架（选项等数据到位后再填），避免大表加载期间页面顶部空白。
document.addEventListener('DOMContentLoaded', function () {
  readRefUrl();
  buildRefBar();
});
