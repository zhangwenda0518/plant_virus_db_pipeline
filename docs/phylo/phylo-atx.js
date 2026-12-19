/* phylo-atx.js —— /reference/phylo/ 的树渲染层：用 Archaeopteryx.js 替换 ECharts。
 *
 * 这个文件只做三件事：
 *   1. 把本站的树数据（molecular_trees.json / molecular_own_trees.json /
 *      taxonomy_tree.json）转成 phyloXML —— 叶名走本页原有的种名清洗，
 *      登录号、属（含「未映射」）作为 property 带上，供 Color by / 搜索 /
 *      图例使用；
 *   2. 管理 viewer 生命周期（一个页面同时只有一个 viewer 实例，切标签页 /
 *      换树时必须 destroy 后重建）；
 *   3. 中文覆盖层：Archaeopteryx 的面板是它自己的英文 UI，这里用词典 +
 *      MutationObserver 把可见文案换成中文（不改库源码，升级不冲突）。
 *
 * 依赖：atx/ 下的 d3 v7 / sax / phyloxml / forester / archaeopteryx（LGPL）。
 */
(function (global) {
'use strict';

var ATX = global.archaeopteryx;

/* ── 1. 名称清洗（与 molecular_viewer.js 的 splitLeaf/cleanSp 同一套） ── */
function cleanSp(s) {
  var out = ' ' + String(s).replace(/_/g, ' ') + ' ';
  var prev;
  do {
    prev = out;
    out = out
      .replace(/\b(?:complete|full)\s+(?:genome|cds|sequence|length)\b/gi, ' ')
      .replace(/\bisolate\s+\S+/gi, ' ')
      .replace(/\bstrain\s+\S+/gi, ' ')
      .replace(/\bsegment\s+\S+/gi, ' ')
      .replace(/\bRNA[-\s]dependent\s+RNA\s+polymerase\b/gi, ' ')
      .replace(/\bRdRp\b/gi, ' ')
      .replace(/\btriple\s+gene\s+block\s+protein\s*\d*/gi, ' ')
      .replace(/\s*\([^)]*\)\s*/g, ' ');
  } while (out !== prev);
  out = out.replace(/^[\s_\-–—]+/, '');
  out = out.replace(/^(?:replicase|coat\s+protein|polyprotein|movement\s+protein|helicase|nucleoprotein|polymerase)\b[\s_\-–—]*/i, '');
  return out.replace(/\s+/g, ' ').trim() || String(s).replace(/_/g, ' ');
}

function splitLeaf(name) {
  var s = String(name);
  var m = /^([A-Za-z]{1,4}_?\d{4,9}(?:\.\d+)?)[\s_-]+(.*)$/.exec(s);
  if (m) return { acc: m[1], sp: cleanSp(m[2]) };
  return { acc: '', sp: cleanSp(s) };
}

function esc(s) {
  return String(s == null ? '' : s)
    .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;');
}
function num(v) { return (typeof v === 'number' && isFinite(v)) ? v : null; }

/* phyloXML 的 <color> 只认 RGB（0–1）；本站的科配色是 hsl() 字符串 */
function hsl2rgb(str) {
  var m = /^hsl\(\s*([\d.]+)\s*,\s*([\d.]+)%\s*,\s*([\d.]+)%\s*\)$/.exec(String(str || ''));
  if (!m) return null;
  var h = parseFloat(m[1]) / 360, s = parseFloat(m[2]) / 100, l = parseFloat(m[3]) / 100;
  var q = l < 0.5 ? l * (1 + s) : l + s - l * s;
  var p = 2 * l - q;
  function hue(t) {
    if (t < 0) t += 1; if (t > 1) t -= 1;
    if (t < 1 / 6) return p + (q - p) * 6 * t;
    if (t < 1 / 2) return q;
    if (t < 2 / 3) return p + (q - p) * (2 / 3 - t) * 6;
    return p;
  }
  return [hue(h + 1 / 3), hue(h), hue(h - 1 / 3)];
}

function hsl2hex(str) {
  var rgb = hsl2rgb(str);
  if (!rgb) return null;
  return '#' + rgb.map(function (v) {
    var n = Math.round(Math.max(0, Math.min(1, v)) * 255);
    return (n < 16 ? '0' : '') + n.toString(16);
  }).join('');
}

/* ── 2. 分子树 → phyloXML ──────────────────────────────────────────
 * 规则（与本页现有口径一致）：
 *   · 叶名 = 清洗后的种名；登录号另存 property；
 *   · 属映射：能映射到 MSL41 的写 genus，映射不到的**不写** ——
 *     Archaeopteryx 会把它算进图例的 "no value" 行并画成灰色，
 *     正好等于我们「未映射显式标灰、不做猜测」的口径；
 *   · 支持度 < 阈值的分支**预先合并**成一个叶（[N sequences]），
 *     对应原页的 support filter；没标支持度的分支一律保留。
 */
function molXml(root, opt) {
  opt = opt || {};
  var gm = opt.genus || null;
  var th = (opt.support || 0) / 100;
  var out = ['<?xml version="1.0" encoding="UTF-8"?>',
    '<phyloxml xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" xmlns="http://www.phyloxml.org"',
    ' xsi:schemaLocation="http://www.phyloxml.org http://www.phyloxml.org/1.10/phyloxml.xsd">',
    '<phylogeny rooted="true">'];

  function countTips(n) {
    var ch = n.ch || [];
    if (!ch.length) return 1;
    var c = 0;
    for (var i = 0; i < ch.length; i++) c += countTips(ch[i]);
    return c;
  }

  function clade(n, depth) {
    var ch = n.ch || [];
    var ind = new Array(depth + 1).join(' ');
    var collapsed = ch.length && num(n.s) != null && num(n.s) < th;

    out.push(ind + '<clade>');

    if (!ch.length) {
      if (n.collapsed) {
        // 兼容旧 collapse() 的产物（有 collapsed 计数、没有 children）
        out.push(ind + ' <name>[' + n.collapsed + ' sequences]</name>');
        out.push(ind + ' <property ref="pv:collapsed" datatype="xsd:boolean" applies_to="clade">true</property>');
        var blc = num(n.bl);
        if (blc != null) out.push(ind + ' <branch_length>' + blc + '</branch_length>');
        out.push(ind + '</clade>');
        return;
      }
      var sp = splitLeaf(n.n || '');
      // 与原页一致：超长叶名截断到 46 字符，完整名留在 tooltip 的 accession/名称里
      var lab = sp.sp.length > 46 ? sp.sp.slice(0, 45) + '…' : sp.sp;
      out.push(ind + ' <name>' + esc(lab) + '</name>');
      if (sp.acc) {
        out.push(ind + ' <property ref="pv:accession" datatype="xsd:string" applies_to="clade">'
          + esc(sp.acc) + '</property>');
      }
      var g = gm ? gm[n.n || ''] : null;
      // 自建树没有 MSL41 的属映射，但叶名本身就是「登录号 属名 种名」
      // （如 JF930327 Potexvirus ecspitayae）：按学名后缀解析属名，纯登录号
      // 的叶解析不到 → 进 "no value" 行（灰），不猜测。
      if (!g && !gm) {
        var gm2 = /^([A-Z][a-z0-9-]*virus)(?:\s|$)/.exec(sp.sp);
        if (gm2) g = gm2[1];
      }
      if (g) {
        out.push(ind + ' <property ref="pv:genus" datatype="xsd:string" applies_to="clade">'
          + esc(g) + '</property>');
        out.push(ind + ' <taxonomy><scientific_name>' + esc(sp.sp) + '</scientific_name></taxonomy>');
      }
    } else if (collapsed) {
      out.push(ind + ' <name>[' + countTips(n) + ' sequences]</name>');
      out.push(ind + ' <property ref="pv:collapsed" datatype="xsd:boolean" applies_to="clade">true</property>');
    }

    var bl = num(n.bl);
    if (bl != null) out.push(ind + ' <branch_length>' + bl + '</branch_length>');
    var sup = num(n.s);
    if (sup != null) out.push(ind + ' <confidence type="bootstrap">' + sup + '</confidence>');

    if (ch.length && !collapsed) {
      for (var i = 0; i < ch.length; i++) clade(ch[i], depth + 1);
    }
    out.push(ind + '</clade>');
  }

  clade(root, 0);
  out.push('</phylogeny></phyloxml>');
  return out.join('\n');
}

/* ── 3. 分类学树 → phyloXML ────────────────────────────────────────
 * 节点自带 name / rank / plantCount / children。规则：
 *   · rank 序数 >= depth 的节点按「收起」处理 —— 原页 EXPAND TO 的语义，
 *     展开到科就停，属/种标成末端；
 *   · 只输出含植物病毒的分支（plantCount > 0），非植物骨架默认不画；
 *   · 每一级都带 property rank / plant，科的节点额外带 family（供着色）。
 */
var RANK_ORDER = { root: 0, realm: 1, kingdom: 2, phylum: 3, class: 4, order: 5, family: 6, genus: 7, species: 8 };

function taxTipCount(root, depth, nonPlant) {
  function walk(n) {
    var kids = n.children || [];
    if (kids.length && (RANK_ORDER[n.rank] || 0) >= depth) return 1;
    if (!kids.length) return 1;
    var c = 0;
    for (var i = 0; i < kids.length; i++) {
      if (!nonPlant && !(kids[i].plantCount > 0)) continue;
      c += walk(kids[i]);
    }
    return c;
  }
  return walk(root);
}

function taxXml(root, opt) {
  opt = opt || {};
  var depth = opt.depth || 6;
  var nonPlant = !!opt.nonPlant;
  var out = ['<?xml version="1.0" encoding="UTF-8"?>',
    '<phyloxml xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" xmlns="http://www.phyloxml.org"',
    ' xsi:schemaLocation="http://www.phyloxml.org http://www.phyloxml.org/1.10/phyloxml.xsd">',
    '<phylogeny rooted="true">'];

  function clade(n, ind, fam) {
    var rank = n.rank || 'root';
    var kids = n.children || [];
    var myFam = (rank === 'family') ? n.name : fam;
    var stop = kids.length && (RANK_ORDER[rank] || 0) >= depth;

    out.push(ind + '<clade>');
    out.push(ind + ' <name>' + esc(n.name || '') + '</name>');
    out.push(ind + ' <property ref="pv:rank" datatype="xsd:string" applies_to="clade">'
      + esc(rank) + '</property>');
    out.push(ind + ' <property ref="pv:plants" datatype="xsd:integer" applies_to="clade">'
      + (n.plantCount || 0) + '</property>');
    // 科/属/种都要能按「科」着色：把最近的科祖先挂在每一级上
    if (myFam) {
      out.push(ind + ' <property ref="pv:family" datatype="xsd:string" applies_to="clade">'
        + esc(myFam) + '</property>');
      // 科色写进树文件本身：属性字段在「每个末端都不同」时会被判为标识符而不进
      // Color 菜单（EXPAND TO=科时正好每个末端就是一个科），所以这里用 phyloXML
      // 自带的分支颜色保底，配色与本页原来的分类树一致。
      var rgb = opt.famColor ? hsl2rgb(opt.famColor[myFam]) : null;
      if (rgb) {
        out.push(ind + ' <color><red>' + rgb[0].toFixed(4) + '</red><green>'
          + rgb[1].toFixed(4) + '</green><blue>' + rgb[2].toFixed(4) + '</blue></color>');
      }
      // 标签与节点符号的科色：phyloXML 的 style 属性，viewer 在 Visual Styles
      // 打开时按它上色（<color> 只管枝条）。
      var hex = opt.famColor ? hsl2hex(opt.famColor[myFam]) : null;
      if (hex) {
        out.push(ind + ' <property ref="style:font_color" datatype="xsd:token" applies_to="clade">'
          + hex + '</property>');
      }
    }

    if (kids.length && !stop) {
      for (var i = 0; i < kids.length; i++) {
        var c = kids[i];
        if (!nonPlant && !(c.plantCount > 0)) continue;
        clade(c, ind + ' ', myFam);
      }
    } else if (stop) {
      out.push(ind + ' <property ref="pv:collapsed" datatype="xsd:boolean" applies_to="clade">true</property>');
    }
    out.push(ind + '</clade>');
  }

  clade(root, ' ', null);
  out.push('</phylogeny></phyloxml>');
  return out.join('\n');
}

/* ── 4. viewer 生命周期 ────────────────────────────────────────── */
var CURRENT = null;   // 全站只允许一个 viewer 实例（库的硬约束）

function make(el, xml, fname, cfg) {
  if (!el) return null;
  if (!ATX) return null;
  // 容器还没尺寸（所在标签页是隐藏的）：等它可见再挂，否则 viewer 会按 0×0 初始化
  if (!el.clientWidth || !el.clientHeight) {
    setTimeout(function () {
      if (el.clientWidth && el.clientHeight) make(el, xml, fname, cfg);
    }, 250);
    return null;
  }
  if (CURRENT) {
    try { CURRENT.destroy(); } catch (e) { /* 已卸载 */ }
    CURRENT = null;
  }
  // 另一个标签页里上一次的残留（面板/SVG）一并清掉，
  // 否则「一个实例」的库会把新树画进旧容器。
  // 只清理由本适配层挂过的容器 —— 分类树仍是 ECharts，它的 #chart 不能动
  var hosts = document.querySelectorAll('#chart, #mchart');
  for (var i = 0; i < hosts.length; i++) {
    if (hosts[i] !== el && hosts[i].__atxViewer) {
      hosts[i].innerHTML = '';
      hosts[i].__atxViewer = null;
    }
  }
  el.innerHTML = '';
  var v = ATX.launchArchaeopteryx(el, fname, xml, cfg || {});
  CURRENT = v;
  el.__atxViewer = v;
  if (v && v.ready && v.ready.then) v.ready.then(function () { translate(el); });
  translate(el);
  watch(el);
  return v;
}

function ensureOff(el, names) {
  // viewer 的面板/首帧是异步建的，预设可能在 ready 之后才落定：
  // 观察 8 秒，一旦被重新勾上就再关一次，连续两次确认关闭才收工。
  var tries = 0, stable = 0;
  (function tick() {
    var cb = null;
    var labels = el.querySelectorAll('label');
    for (var i = 0; i < labels.length; i++) {
      if (names.indexOf(labels[i].textContent.trim()) === -1) continue;
      cb = labels[i].querySelector('input[type=checkbox]');
      break;
    }
    if (!cb) { if (++tries < 20) setTimeout(tick, 400); return; }
    if (cb.checked) { cb.click(); stable = 0; }
    else stable++;
    if (stable >= 2) return;
    if (++tries < 20) setTimeout(tick, 400);
  })();
}

function setCheckbox(el, names, checked) {
  var labels = el.querySelectorAll('label');
  for (var i = 0; i < labels.length; i++) {
    var t = labels[i].textContent.trim();
    if (names.indexOf(t) === -1) continue;
    var cb = labels[i].querySelector('input[type=checkbox]');
    if (cb && cb.checked !== checked) cb.click();
    return;
  }
}

function mountMolecular(el, root, opt) {
  var xml = molXml(root, opt);
  var cfg = {
    layout: 'rectangular',
    enableDownloads: true,
    // 初始按属着色（映射不到属的叶进入 "no value" 行 → 灰色）
    initialVisualization: 'pv:genus',
    searchAinitialValue: (opt && opt.q) ? opt.q : null,
    // 窄屏先把面板收起来，别让它盖住树（面板左上角的标签可以再打开）
    collapseControlPanel: window.innerWidth < 900
  };
  var v = make(el, xml, 'molecular.xml', cfg);
  // 本站口径是「完整种名」：关掉短名。viewer 初始化后还会重绘一次，
  // 单次 click 会被覆盖，这里带重试地确认它保持关闭。
  if (v && v.ready && v.ready.then) v.ready.then(function () { ensureOff(el, ['Short Names', '短名称']); });
  return v;
}

function mountTaxonomy(el, root, opt) {
  var xml = taxXml(root, opt);
  var cfg = {
    layout: 'rectangular',
    enableDownloads: true,
    enableSubtreeDeletion: false,
    initialVisualization: 'pv:plants',
    searchAinitialValue: (opt && opt.q) ? opt.q : null,
    collapseControlPanel: window.innerWidth < 900 || !!(opt && opt.collapsePanel)
  };
  var v = make(el, xml, 'taxonomy.xml', cfg);
  if (window.__atxDebug) console.log('ATX mountTaxonomy tips=', opt && opt.tips);
  if (v && v.ready && v.ready.then) {
    v.ready.then(function () {
      enableEmbeddedStyles(el);                              // 树文件里的科色
      ensureOff(el, ['Visualizations', '可视化']);            // 不叠数值渐变
      ensureOff(el, ['Short Names', '短名称']);               // 完整属名/种名
      autoZoomRows(el, opt && opt.tips ? opt.tips : 0);       // 大树的初始密度
    });
  }
  return v;
}

/* 行数多的树（种级 2,600+）在「整幅适应窗口」下每行不到 1px，枝条会糊成一块黑。
   viewer 没有初始纵向缩放的 API，这里在挂载后按叶数补几次 Shift+滚轮，
   把首屏调到一个能读的密度；面板里的 Fit 按钮可随时回到全览。 */
function autoZoomRows(el, tips) {
  if (window.__atxDebug) console.log('ATX autoZoomRows tips=', tips);
  if (tips < 400) return;
  // 首帧刚结束，SVG 还没量出尺寸：等一拍再发滚轮
  setTimeout(function () { autoZoomRowsNow(el, tips); }, 350);
}
function autoZoomRowsNow(el, tips) {
  if (window.__atxDebug) console.log('autoZoom', tips);
  var svg = null;
  var all = el.querySelectorAll('svg');
  for (var i = 0; i < all.length; i++) {
    if (all[i].getBoundingClientRect().width > 600) { svg = all[i]; break; }
  }
  if (!svg) return;
  var steps = Math.min(30, Math.round((tips - 250) / 100));
  var r = svg.getBoundingClientRect();
  for (var k = 0; k < steps; k++) {
    svg.dispatchEvent(new WheelEvent('wheel', {
      deltaY: -120, shiftKey: true, bubbles: true, cancelable: true,
      clientX: r.x + r.width * 0.5, clientY: r.y + r.height * 0.5
    }));
  }
}

/* 树文件里带的颜色（<color>）由面板的「Visual Styles」开关控制，默认不勾；
   本站的分类树就是靠它上色的，挂载后自动勾上。 */
function enableEmbeddedStyles(el) {
  var labels = el.querySelectorAll('label');
  for (var i = 0; i < labels.length; i++) {
    if (labels[i].textContent.trim() !== 'Visual Styles') continue;
    var cb = labels[i].querySelector('input[type=checkbox]');
    if (cb && !cb.checked) cb.click();
    return;
  }
}

/* ── 5. 中文覆盖层 ────────────────────────────────────────────────
 * 词典只收「面板/图例/对话框」的可见文案与 tooltip；查不到的保持英文。
 * 每次 DOM 变化后重跑一遍（面板是运行时构建的），语言切换时可直接回滚。
 */
var ZH = {
  // 面板小标题
  'DISPLAY DATA': '显示数据',
  'Display Data': '显示数据',
  'Int. Labels': '内部标签',
  'Visual Styles': '树内样式',
  'Labels': '标签',
  'Options': '选项',
  'VIEW & TOOLS': '视图与工具',
  'View & Tools': '视图与工具',
  'SIZES': '尺寸',
  'Sizes': '尺寸',
  'SEARCH': '搜索',
  'Search': '搜索',
  'DOWNLOAD': '下载',
  'Download': '下载',
  'Scientific Name': '科学名',
  'Metadata fields…': '元数据字段…',
  'Metadata fields...': '元数据字段…',
  'Visualizations': '可视化',
  'Color by:': '着色依据：',
  'Shape:': '形状：',
  'Metadata fields…': '元数据字段…',
  // 标签开关
  'Node Name': '节点名称',
  'Taxonomy': '分类',
  'Metadata': '元数据',
  'Confidence': '支持度',
  'MAD Values': 'MAD 值',
  'Branch Length': '枝长',
  'Ext. Labels': '附加标签',
  'Auto-hide Labels': '自动隐藏标签',
  'Short Names': '短名称',
  'Support Dots': '支持度圆点',
  'Scale': '比例尺',
  'Scale Axis': '比例尺刻度',
  'Scale Grid': '比例尺网格',
  // 尺寸
  'Font': '字号',
  'Node': '节点',
  'Branch': '枝条',
  // 搜索
  'Search A': '搜索 A',
  'Search B': '搜索 B',
  'Any Text': '任意文本',
  'Clade Size (tips)': '分支大小（末端数）',
  'Number of Children': '子节点数',
  'Depth from Root': '距根深度',
  'Distance from Root': '距根距离',
  'Node Type': '节点类型',
  'contains': '包含',
  'starts with': '开头是',
  'ends with': '结尾是',
  'whole word': '整词',
  'regex': '正则',
  'Match case': '区分大小写',
  'Inverse': '反选',
  'Combine A & B': '组合 A 与 B',
  'independent': '相互独立',
  'A AND B': 'A 且 B',
  'A OR B': 'A 或 B',
  // 下载
  'Name': '文件名',
  'Graphics': '图形',
  'As shown': '按当前视图',
  'Full size': '完整尺寸',
  'Download…': '下载…',
  'Copy Newick': '复制 Newick',
  // 时间轴 / 轨道
  'Time': '时间',
  'Div': '分歧',
  'Track width': '轨道宽度',
  'E-value ≤': 'E 值 ≤',
  'Glow': '发光',
  'Anchor': '锚定',
  'Family': '基因家族',
  'Order columns': '列排序',
  'As in the input': '按输入顺序',
  'Alphabetical': '按字母',
  'Frequency': '按频率',
  'Manual': '手动',
  // 图例
  'no value': '无取值',
  '[by count]': '[按数量]',
  '[A-Z]': '[A-Z]',
  '[colors]': '[按类]',
  '[gradient]': '[渐变]',
  // 字段名（词典里用 property ref 的显示名）
  'Genus': '属',
  'pv:genus': '属',
  'pv:family': '科',
  'pv:rank': '阶元',
  'pv:plants': '植物病毒种数',
  'pv:accession': '登录号',
  'pv:collapsed': '已合并',
  // 对话框 / 状态
  'Close': '关闭',
  'OK': '确定',
  'Cancel': '取消',
  'Apply': '应用',
  'Reset': '重置',
  'Collapse': '收起',
  'Uncollapse': '展开',
  'Select': '选择',
  'None': '无',
  'Legend': '图例',
  'On domains': '显示结构域',
  'On genes': '显示基因',
  'default': '默认'
};

var EN_BACK = typeof WeakMap === 'function' ? new WeakMap() : null;

function lang() {
  var l = (global.PVDB_i18n && global.PVDB_i18n.lang && global.PVDB_i18n.lang()) ||
    (document.documentElement.lang || 'en');
  return l.indexOf('zh') === 0 ? 'zh' : 'en';
}

function trText(node) {
  var t = node.nodeValue;
  var s = t.trim();
  if (!s || s.length > 60) return;
  var hit = ZH[s];
  if (!hit) return;
  if (!EN_BACK.has(node)) EN_BACK.set(node, t);
  var lead = t.match(/^\s*/)[0], tail = t.match(/\s*$/)[0];
  node.nodeValue = lead + hit + tail;
}

function trAttr(el, name) {
  var v = el.getAttribute && el.getAttribute(name);
  if (!v) return;
  var s = v.trim();
  var hit = ZH[s];
  if (!hit) return;
  if (!el.__atxBack) el.__atxBack = {};
  if (!el.__atxBack[name]) el.__atxBack[name] = v;
  el.setAttribute(name, hit);
}

function translate(root) {
  if (!root) return;
  var zh = lang() === 'zh';
  var walk = function (n) {
    if (n.nodeType === 3) {
      if (zh) trText(n);
      else if (EN_BACK && EN_BACK.has(n)) n.nodeValue = EN_BACK.get(n);
      return;
    }
    if (n.nodeType !== 1) return;
    var tag = n.tagName;
    if (tag === 'SCRIPT' || tag === 'STYLE') return;
    ['title', 'placeholder', 'aria-label'].forEach(function (a) {
      if (zh) trAttr(n, a);
      else if (n.__atxBack && n.__atxBack[a]) { n.setAttribute(a, n.__atxBack[a]); delete n.__atxBack[a]; }
    });
    // option 的显示文本是文本节点，交给上面的分支
    for (var c = n.firstChild; c; c = c.nextSibling) walk(c);
  };
  walk(root);
}

var OBS = typeof MutationObserver === 'function' ? new MutationObserver(function (muts) {
  var roots = [];
  for (var i = 0; i < muts.length; i++) {
    var t = muts[i].target;
    if (t && roots.indexOf(t) === -1) roots.push(t);
  }
  if (roots.length) requestAnimationFrame(function () { roots.forEach(translate); });
}) : null;

function watch(el) {
  if (!OBS || !el) return;
  // 同一容器只挂一次（重新 mount 时先 disconnect 旧的）
  if (el.__atxObserved) OBS.disconnect();
  el.__atxObserved = true;
  OBS.observe(el, { childList: true, subtree: true, characterData: true, attributes: true, attributeFilter: ['title', 'placeholder', 'aria-label'] });
}

function retranslate() {
  var els = document.querySelectorAll('#chart, #mchart');
  for (var i = 0; i < els.length; i++) translate(els[i]);
}

global.PVAtx = {
  available: function () { return !!ATX; },
  mountMolecular: mountMolecular,
  mountTaxonomy: mountTaxonomy,
  molXml: molXml,
  taxXml: taxXml,
  taxTipCount: taxTipCount,
  translate: translate,
  retranslate: retranslate,
  lang: lang
};

/* ── 6. 与本页对齐：容器交给 viewer 自己管视口 ──
 * 侧栏里被 viewer 取代的控件（尺寸滑杆/导出/双搜索/图例/详情面板）已经从
 * HTML 里删除，这里只加一个 html.atx 类给 CSS 用（画布改 100% 高、外层不滚动）。 */
function trimUI() {
  document.documentElement.classList.add('atx');
}
if (document.readyState === 'loading') {
  document.addEventListener('DOMContentLoaded', trimUI);
} else {
  trimUI();
}

// 语言切换（i18n.js 的按钮是运行时注入的，用文档级委托兜底）
document.addEventListener('click', function (e) {
  var id = (e.target && e.target.id) || '';
  if (id === 'pvdb-lang-btn' || id === 'pvdb-i18n-btn') {
    setTimeout(function () { retranslate(); }, 60);
  }
}, true);

})(window);
