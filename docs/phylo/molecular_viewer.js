/* molecular_viewer.js —— 「ICTV 分子进化树」视图。
 *
 * 2026-12：渲染层换成 Archaeopteryx.js（见 phylo-atx.js）。本文件只负责
 * **数据与控件**：数据源切换、科/树选择、支持度阈值、统计条、说明条、URL 参数。
 * 画树、缩放、折叠、搜索、导出全部由 viewer 提供。
 *
 * 删掉的旧渲染层：drawPhylogram / drawRadial / 画布尺寸 / 滚轮缩放 / 拖动平移 /
 * PNG 导出 / 右侧详情面板 / 属图例 —— 这些能力已由 viewer 面板提供
 * （矩形·环形·无根布局、Collapse、Search A/B、Download SVG/Newick…）。
 */
(function () {
'use strict';

var DATA = null, DATA_ICTV = null, DATA_OWN = null, OWN_P = null, GEN = null;
var SRC = 'ictv';
var state = {source: 'ictv', fam: '', treeId: '', support: 0, q: ''};
var RENDER_T = null;

function $(id) { return document.getElementById('m' + id); }

function isZh() {
  var l = (window.PVDB_i18n && window.PVDB_i18n.lang && window.PVDB_i18n.lang()) ||
    document.documentElement.lang || 'en';
  return l.indexOf('zh') === 0;
}
function T(en, zh) { return isZh() ? zh : en; }
function esc(s) {
  return String(s == null ? '' : s)
    .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
}

/* ── 说明条（ⓘ 浮层内容）───────────────────────────────────── */
function ownNoticeHtml() {
  return '<div class="in"><div class="mk">i</div><div class="tx">'
    + T('<b>Self-built trees</b> — 85 trees / 33 families / 6,205 tips built by this project: '
      + 'single-gene, full-genome and multi-gene supermatrix trees (MAFFT → trimAl → IQ-TREE, UFBoot 1000). '
      + 'Different markers in the same family can give different topologies (e.g. Secoviridae Pro-Pol vs RdRp); '
      + 'check the marker in the tree name and prefer the supermatrix when available. '
      + 'Full report: <a href="molecular/own/RESULTS.md" target="_blank" rel="noopener">RESULTS.md</a>.',
      '<b>自建树 Self-built</b> —— 本项目自己跑的科级树：<b>85 棵 / 33 科 / 6,205 个末端</b>。'
      + '单基因、全长与多基因串联超矩阵（MAFFT → trimAl → IQ-TREE，UFBoot 1000）。'
      + '同一科不同标记的树拓扑可能不同（如 Secoviridae 的 Pro-Pol 与 RdRp 结论相反），'
      + '读图请先看树名里的标记；有超矩阵的科优先看超矩阵。'
      + '原始报告：<a href="molecular/own/RESULTS.md" target="_blank" rel="noopener">RESULTS.md</a>。')
    + '</div></div>';
}

var NOTICE_ICTV = null;

function setSourceNotice(src) {
  var box = $('molNotice');
  if (!box) return;
  if (!NOTICE_ICTV) NOTICE_ICTV = box.innerHTML;
  box.innerHTML = (src === 'own') ? ownNoticeHtml() : NOTICE_ICTV;
  var about = $('aboutNote');
  if (about) {
    about.textContent = (src === 'own')
      ? T('Self-built trees: GenBank records → CDS/marker extraction → MAFFT → trimAl → IQ-TREE (UFBoot 1000). Branch lengths are substitutions per site; node labels are UFBoot support. Different markers in the same family can give different topologies — check the marker on the tree name; prefer the supermatrix when available.',
          '本项目自建树：GenBank 记录 → CDS/标记基因 → MAFFT → trimAl → IQ-TREE（UFBoot 1000）。枝长=替换/位点，节点数字=UFBoot 支持度。同一科不同标记的树拓扑可能不同，读图先看树名里的标记；有超矩阵的科优先看超矩阵。')
      : T('These are official molecular phylogenies (maximum-likelihood trees) released by ICTV Report chapters — branch lengths are substitutions per site, and node labels are support values. This is a different thing from the taxonomy tree: here every node is a real split inferred from sequences.',
          '本页是 ICTV 报告章节官方发布的分子系统发育树（最大似然树）——枝长为每位点替换数，节点标注为支持度。它与分类学树不是一回事：这里的每个节点都是由序列推断出的真实分化事件。');
  }
}

/* ── 数据 ───────────────────────────────────────────────────── */
function loadIctv() { return fetch('molecular_trees.json').then(function (r) { return r.json(); }); }
function loadGenus() {
  return fetch('molecular/genus_map.json')
    .then(function (r) { return r.ok ? r.json() : null; })
    .catch(function () { return null; });
}
function loadOwn() {
  if (DATA_OWN) return Promise.resolve(DATA_OWN);
  if (!OWN_P) OWN_P = fetch('molecular_own_trees.json').then(function (r) {
    if (!r.ok) throw new Error('HTTP ' + r.status);
    return r.json();
  });
  return OWN_P;
}

function currentFamily() {
  for (var i = 0; i < DATA.families.length; i++) {
    if (DATA.families[i].family === state.fam) return DATA.families[i];
  }
  return null;
}
function currentTree() {
  var f = currentFamily();
  if (!f) return null;
  for (var i = 0; i < f.trees.length; i++) {
    if (f.trees[i].id === state.treeId) return f.trees[i];
  }
  return f.trees[0] || null;
}
function treeGenus() {
  if (!GEN || !GEN.trees) return null;
  var tid = state.treeId;
  if (tid && typeof tid === 'object') tid = tid.id || '';
  return GEN.trees[tid || ''] || null;
}

function fillFamilySelect() {
  var sel = $('famSel');
  if (!sel) return;
  sel.innerHTML = '';
  DATA.families.forEach(function (f) {
    var o = document.createElement('option');
    o.value = f.family;
    o.textContent = f.family + ' (' + f.trees.length + ')';
    sel.appendChild(o);
  });
}
function fillTreeSelect() {
  var sel = $('treeSel');
  if (!sel) return;
  sel.innerHTML = '';
  var f = currentFamily();
  if (!f) return;
  f.trees.forEach(function (t) {
    var o = document.createElement('option');
    o.value = t.id;
    o.textContent = (t.label || t.id) + ' — ' + (t.stats && t.stats.leaves ? t.stats.leaves : 0) + ' tips';
    sel.appendChild(o);
  });
  sel.value = state.treeId;
}

/* ── 渲染：数据 → phyloXML → viewer ────────────────────────── */
function render() {
  if (!DATA || !window.PVAtx || !PVAtx.available()) return;
  var t = currentTree();
  if (!t) return;
  var famNow = currentFamily();
  $('chartTitle').textContent = t.own
    ? ((famNow ? famNow.family + ' · ' : '') + (t.label || t.id))
    : (t.id + (t.fig ? ' · Figure ' + t.fig : ''));
  var tg = treeGenus();
  // 传**原始树**：支持度合并由 phylo-atx.js 在生成 phyloXML 时做一次
  PVAtx.mountMolecular($('chart'), t.tree, {
    genus: tg && tg.genus ? tg.genus : null,
    support: state.support,
    q: state.q
  });
}
function renderSoon() {
  clearTimeout(RENDER_T);
  RENDER_T = setTimeout(render, 150);
}

/* ── 选择器 / URL 参数 ──────────────────────────────────────── */
function prepare(useUrl) {
  if (!DATA || !DATA.families || !DATA.families.length) {
    $('loading').innerHTML = '<div class="emptyhint">No trees found.</div>';
    return;
  }
  var fams = DATA.families, totalTrees = 0, totalLeaves = 0, binary = 0;
  fams.forEach(function (f) {
    totalTrees += f.trees.length;
    f.trees.forEach(function (t) {
      totalLeaves += t.stats.leaves;
      if (t.stats.binary) binary++;
    });
  });
  $('s-fam').textContent = fams.length;
  $('s-tree').textContent = totalTrees;
  $('s-leaf').textContent = totalLeaves.toLocaleString();
  $('s-bin').textContent = binary + '/' + totalTrees;

  var wantFam = null, wantTree = null;
  if (useUrl) {
    var q = new URLSearchParams(location.search);
    wantFam = q.get('family');
    wantTree = q.get('tree');
    if (q.get('sup')) state.support = Math.max(0, Math.min(100, parseInt(q.get('sup'), 10) || 0));
    state.q = (q.get('q') || '').toLowerCase();
  } else {
    state.q = '';
  }

  fillFamilySelect();
  var f0 = null;
  for (var i = 0; i < fams.length; i++) if (fams[i].family === wantFam) f0 = fams[i];
  if (!f0) {
    // 默认挑一棵中等规模的树（约 60 个末端），避免一上来就是 578 个末端
    var best = null;
    fams.forEach(function (f) {
      f.trees.forEach(function (t) {
        var d = Math.abs(t.stats.leaves - 60);
        if (!best || d < best.d) best = {f: f, t: t, d: d};
      });
    });
    f0 = best ? best.f : fams[0];
    state.treeId = wantTree || (best ? best.t.id : f0.trees[0].id);
  } else {
    state.treeId = wantTree || f0.trees[0].id;
  }
  state.fam = f0.family;
  if (!state.treeId) state.treeId = f0.trees[0].id;

  $('famSel').value = state.fam;
  fillTreeSelect();
  $('supRange').value = state.support;
  $('supVal').textContent = state.support;
}

/* ── 数据源切换 ────────────────────────────────────────────── */
function applySource(src, initial) {
  SRC = state.source = (src === 'own') ? 'own' : 'ictv';
  DATA = (SRC === 'own') ? DATA_OWN : DATA_ICTV;
  if (!DATA || !DATA.families || !DATA.families.length) return;

  var ss = $('sourceSel');
  if (ss) ss.value = SRC;
  var all = $('allFams');
  if (all) all.style.display = (SRC === 'own') ? 'none' : '';
  var hint = $('datasetHint');
  if (hint) hint.style.display = (SRC === 'own') ? 'none' : '';
  setSourceNotice(SRC);

  if (!initial) {
    state.fam = ''; state.treeId = ''; state.q = '';
    var p = new URLSearchParams(location.search);
    if (SRC === 'own') p.set('source', 'own'); else p.delete('source');
    p.delete('family'); p.delete('tree'); p.delete('q');
    history.replaceState(null, '', location.pathname + (p.toString() ? '?' + p.toString() : '') + location.hash);
  }
  prepare(initial !== false);
  render();
  // 深链 ?source=own 时数据在标签页显示之后才到：补一次首次挂载
  if (window.PV && PV.molWanted && $('chartScroll').style.display !== 'block') PV.molStart();
}

function switchSource(src) {
  if (src === SRC) return;
  if (src === 'own') {
    loadOwn().then(function (d) {
      DATA_OWN = d;
      applySource('own', false);
    }).catch(function (e) {
      $('loading').style.display = 'block';
      $('loading').innerHTML = '<div class="emptyhint">Failed to load molecular_own_trees.json<br>' + esc(e) + '</div>';
    });
  } else {
    applySource('ictv', false);
  }
}

/* ── 控件 ──────────────────────────────────────────────────── */
function bindUI() {
  $('sourceSel').addEventListener('change', function () { switchSource(this.value); });
  $('famSel').addEventListener('change', function () {
    state.fam = this.value;
    var f = currentFamily();
    state.treeId = f.trees[0].id;
    fillTreeSelect();
    render();
  });
  $('treeSel').addEventListener('change', function () {
    state.treeId = this.value;
    render();
  });
  $('supRange').addEventListener('input', function () {
    state.support = parseInt(this.value, 10) || 0;
    $('supVal').textContent = state.support;
    renderSoon();
  });
}

/* ── 启动 ──────────────────────────────────────────────────── */
window.PV = window.PV || {};
var PV = window.PV;

/* 顶栏标签页控制器切到「Molecular trees」时调用；数据未就绪时只登记意愿 */
PV.molStart = function () {
  PV.molWanted = true;
  if (!DATA) return;
  $('loading').style.display = 'none';
  $('chartScroll').style.display = 'block';
  $('chart').style.display = 'block';
  render();
};

Promise.all([loadIctv(), loadGenus()]).then(function (res) {
  DATA_ICTV = res[0];
  DATA = DATA_ICTV;
  GEN = res[1];
  if (!DATA.families || !DATA.families.length) {
    $('loading').innerHTML = '<div class="emptyhint">No trees found.</div>';
    return;
  }
  bindUI();
  var wantOwn = new URLSearchParams(location.search).get('source') === 'own';
  if (wantOwn) {
    loadOwn().then(function (d) {
      DATA_OWN = d;
      applySource('own', true);
    }).catch(function () {
      prepare(true);
      setSourceNotice('ictv');
    });
  } else {
    prepare(true);
    setSourceNotice('ictv');
    if (PV.molWanted) PV.molStart();   // 深链 ?view=molecular：数据晚到，补一次首次挂载
  }
}).catch(function (e) {
  $('loading').innerHTML = '<div class="emptyhint">Failed to load molecular_trees.json<br>' + esc(e) + '</div>';
});

// 语言切换：说明条是动态生成的，i18n.js 管不到；viewer 面板由 phylo-atx.js 翻译
document.addEventListener('click', function (e) {
  var id = (e.target && e.target.id) || '';
  if (id === 'pvdb-lang-btn' || id === 'pvdb-i18n-btn') {
    setTimeout(function () { setSourceNotice(SRC); }, 0);
  }
}, true);

})();
