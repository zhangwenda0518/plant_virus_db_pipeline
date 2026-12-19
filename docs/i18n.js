/* ============================================================
 * Plant Virus DB — i18n v6.0 (English / 中文 toggle)
 * ============================================================
 * data-i18n="English|中文"  -> textContent
 * data-i18n-html="En|中"    -> innerHTML
 * data-i18n-ph="En|中"      -> placeholder
 * data-i18n-title="En|中"   -> title
 * data-i18n-doc="En Title|中文标题" on <html> or body -> document.title
 * 兜底：写死的「English｜中文」「English | 中文」「English / 中文」
 *       文本与 title/placeholder/aria-label 也按当前语言择一显示
 *       （含 innerHTML 动态插入内容，见 localizeTree）。
 * data-i18n-aria="En|中"    -> aria-label
 * Language persists in localStorage (pvdb_lang). Toggle injected
 * into #pvdb-lang-slot (site-nav), fallback floating button.
 * JS helpers: PVDB_i18n.lang() .t(en,zh) .setLang(L) .apply() .localize(root)
 * ============================================================ */
(function () {
  'use strict';
  if (window.PVDB_i18n && window.PVDB_i18n.init) return;
  var KEY = 'pvdb_lang', memoryLang = null;

  function lang() {
    if (memoryLang) return memoryLang;
    try { return localStorage.getItem(KEY) || 'en'; } catch (e) { return 'en'; }
  }

  function pair(v) {
    if (v == null) return null;
    var i = v.indexOf('|');
    if (i < 0) return { en: v, zh: null };
    return { en: v.slice(0, i), zh: v.slice(i + 1) };
  }

  function pick(t, L) {
    if (!t) return null;
    if (L !== 'zh' || !t.zh) return t.en;
    // Previously generated relation pages embed the legacy label inside markup.
    return t.zh.replace(/四维 Explorer/g, '四维关联浏览器')
      .replace(/在 Explorer 中/g, '在关联浏览器中').replace(/>Explorer<\/a>/g, '>关联浏览器</a>');
  }

  /* ============================================================
   * 硬编码中文对照兜底（v6.0, 2026-12-06）
   * ------------------------------------------------------------
   * 有些页面/脚本把「English｜中文」直接写死在文本或 title 里，
   * 不经过 data-i18n，导致语言切换后仍中英混排。这里统一兜底：
   *   - 仅处理「整段文字恰由一个分隔符切成两半，且恰有一半含中文」的情况；
   *   - 支持全角 ｜、半角 " | "、斜杠 " / " 三种分隔符；
   *     " / " 仅在两侧分别为“纯英文/纯中文”时切分（避免拆开
   *     Potyviridae / Potyvirus 这类拉丁学名）；
   *     中间点 " · " 是站内常用的“标签 · 值”分隔，不做语言切分。
   *   - 文本节点与 title / placeholder / aria-label 属性都处理；
   *   - 原文缓存在节点上，切换语言时重新选边，不丢失另一种语言。
   * 两侧同语种（纯英文 | 纯英文、中文｜中文）一律不动，避免误伤正文。
   * ============================================================ */
  var CJK_RE = /[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]/;
  var LATIN_RE = /[A-Za-z]/;
  /* ｜ / " | " 松匹配（中文侧可含英文术语）；" / " 严匹配（两侧纯语种） */
  var SEPARATORS = [
    { sep: '\uff5c', strict: false },
    { sep: ' | ', strict: false },
    { sep: '|', strict: false },
    { sep: '\n', strict: false },
    { sep: ' / ', strict: true }
  ];
  var PAIR_SKIP = 'script,style,noscript,textarea,code,pre,math,'
    + '[contenteditable]:not([contenteditable="false"]),[translate="no"],kbd,samp,#pvdb-lang-btn,[data-i18n-skip]';

  function latinOnly(s) { return LATIN_RE.test(s) && !CJK_RE.test(s); }
  function cjkOnly(s) { return CJK_RE.test(s) && !LATIN_RE.test(s); }

  function pairParts(s) {
    if (!s || s.length > 240) return null;
    var lead = (s.match(/^\s*/) || [''])[0];
    var trail = (s.match(/\s*$/) || [''])[0];
    var core = s.slice(lead.length, s.length - trail.length);
    if (!core) return null;
    var parts = null, strict = false;
    for (var i = 0; i < SEPARATORS.length; i++) {
      var sp = core.split(SEPARATORS[i].sep);
      if (sp.length === 2) { parts = sp; strict = SEPARATORS[i].strict; break; }
    }
    if (!parts) return null;
    var a = parts[0].trim(), b = parts[1].trim();
    if (!a || !b) return null;
    var en, zh;
    if (strict) {
      /* 斜杠：只有两侧分别是纯英文/纯中文才当作对照 */
      if (latinOnly(a) && cjkOnly(b)) { en = a; zh = b; }
      else if (cjkOnly(a) && latinOnly(b)) { en = b; zh = a; }
      else return null;
    } else {
      var ca = CJK_RE.test(a), cb = CJK_RE.test(b);
      if (ca === cb) return null;            /* 同语种，不是对照 */
      en = ca ? b : a; zh = ca ? a : b;
      if (!LATIN_RE.test(en) || !CJK_RE.test(zh)) return null;
    }
    return { en: lead + en + trail, zh: lead + zh + trail };
  }

  /* 文本节点：返回应显示的整段文本；不是对照返回 null */
  function pickPair(node, value, L) {
    var st = node.__pvdbPair;
    if (st && (value === st.en || value === st.zh)) {
      return (L === 'zh') ? st.zh : st.en;
    }
    var p = pairParts(value);
    if (!p) return null;
    node.__pvdbPair = p;
    return (L === 'zh') ? p.zh : p.en;
  }

  /* 词汇精确匹配：原文与译文缓存在节点上，切换语言可逆。 */
  function vocabPick(node, value, L) {
    if (!VOCAB) return null;
    var st = node.__pvdbVocab;
    if (st && st.en === st.zh) st = null;
    if (st && (value === st.en || value === st.zh)) {
      var out = (L === 'zh') ? st.zh : st.en;
      if (!(L === 'en' && CJK_RE.test(out))) return out;
      value = st.zh;
    }
    var lead = (value.match(/^\s*/) || [''])[0];
    var trail = (value.match(/\s*$/) || [''])[0];
    var core = value.slice(lead.length, value.length - trail.length);
    if (!core) return null;
    var key = core.replace(/\s+/g, ' ').trim();
    // Dashboard counters change when filters, sorting or group sizes change.
    if (L === 'en' && location.pathname === '/variants/dashboard.html') {
      var label = key.replace(/^显示 ([\d,]+) · 排序 (\S+) ([↑↓])$/, 'Showing $1 · Sorted by $2 $3')
        .replace(/^([\d,]+ \/ [\d,]+) 行 · 排序 (\S+) ([↑↓])$/, '$1 rows · Sorted by $2 $3')
        .replace(/^([\d,]+ \/ [\d,]+) 事件$/, '$1 events')
        .replace(/^可见 ([\d,]+ \/ [\d,]+) 弧$/, '$1 arcs visible')
        .replace(/^([\d,]+ \/ [\d,]+) 行 · ([\d,]+) 候选$/, '$1 rows · $2 candidates')
        .replace(/^([\d,]+) 行 × ([\d,]+) 列 · ([\d,]+) 个差异格$/, '$1 rows × $2 columns · $3 differences')
        .replace(/^内部节点 · ([\d,]+) 个后代叶 · 主地区 (.+)$/, 'Internal node · $1 descendant leaves · Main region: $2');
      if (label !== key) {
        node.__pvdbVocab = {en: lead + label + trail, zh: value};
        return node.__pvdbVocab.en;
      }
    }
    var target = (L === 'zh') ? VOCAB.en2zh[key] : VOCAB.zh2en[key];
    if (target === key) target = null;
    if (!target && L === 'en') target = patternEn(key);
    if (!target && L === 'zh') target = patternZh(key);
    if (!target) return null;
    node.__pvdbVocab = (L === 'zh') ? { en: value, zh: lead + target + trail } : { en: lead + target + trail, zh: value };
    return lead + target + trail;
  }

  /* 动态数字串：常见分页器/计数行的反向翻译 */
  var PATTERN_RULES = [
    [/^第\s*([\d,]+)\s*\/\s*([\d,]+)\s*页$/, function (m) { return 'Page ' + m[1] + ' / ' + m[2]; }],
    [/^共\s*([\d,]+)\s*条$/, function (m) { return m[1] + ' records'; }],
    [/^候选检索 · Serratus RdRP v230110 \| ([\d,]+) 科口径 · ([\d,]+) 科可检出 \| ([\d,]+) 植物病毒科候选$/,
      function (m) { return 'Candidate search · Serratus RdRP v230110 | ' + m[1] + ' families in scope · ' + m[2] + ' detectable | ' + m[3] + ' plant-virus-family candidates'; }],
    [/^([\d,]+) 个科 · 有检出的 ([\d,]+)$/, function (m) { return m[1] + ' families · ' + m[2] + ' detected'; }],
    [/^含病毒信号 ([\d,]+) 条记录$/, function (m) { return m[1] + ' records with virus signal'; }],
    [/^含植物病毒 ([\d,]+) 条记录$/, function (m) { return m[1] + ' records with plant viruses'; }],
    [/^植物侧 ([\d,]+) · 昆虫侧 ([\d,]+)$/, function (m) { return 'Plant side ' + m[1] + ' · insect side ' + m[2]; }],
    [/^第 ([\d,]+)–([\d,]+) 条 \/ 共 ([\d,]+)$/, function (m) { return 'Rows ' + m[1] + '–' + m[2] + ' of ' + m[3]; }],
    [/^第 ([\d,]+) \/ ([\d,]+) 页 · 共 ([\d,]+) 条$/, function (m) { return 'Page ' + m[1] + ' / ' + m[2] + ' · ' + m[3] + ' records'; }],
    [/^([\d,]+) 个$/, function (m) { return m[1]; }],
    [/^严格档 ([\d,]+)$/, function (m) { return 'Strict tier ' + m[1]; }],
    [/^占全部昆虫 Run ([\d,]+)$/, function (m) { return 'of all insect runs ' + m[1]; }],
    [/^占全部植物 Run ([\d,]+)$/, function (m) { return 'of all plant runs ' + m[1]; }],
    [/^证据最强的 ([\d,]+) 条\/页$/, function (m) { return 'Top ' + m[1] + ' strongest per page'; }],
    [/^([\d,]+) 科口径 · ([\d,]+) 个 run$/, function (m) { return m[1] + ' families in scope · ' + m[2] + ' runs'; }],
    [/^([\d,]+) 科中 RdRP 可见$/, function (m) { return 'RdRP detectable in ' + m[1] + ' families'; }],
    [/^([\d,]+) 纯科内属未定 · 新种候选 ([\d,]+)$/, function (m) { return m[1] + ' pure-family genus-unassigned · ' + m[2] + ' new-species candidates'; }],
    [/^Top ([\d,]+) · run 数$/, function (m) { return 'Top ' + m[1] + ' · runs'; }],
    [/^([\d,]+) 属 \/ ([\d,]+) OTU$/, function (m) { return m[1] + ' genera / ' + m[2] + ' OTUs'; }],
    [/^([\d,]+) 种$/, function (m) { return m[1] + ' species'; }],
    [/^([\d,]+) 个植物病毒科 → 属 → OTU（左侧树导航）$/, function (m) { return m[1] + ' plant virus families → genera → OTUs (left tree)'; }],
    [/^([\d,]+) 个植物病毒科 · Serratus RdRP 检出与门1-4 筛选漏斗$/, function (m) { return m[1] + ' plant virus families · Serratus RdRP detection and gates 1–4 funnel'; }],
    [/^([\d,]+) 科 \+ 真菌对照$/, function (m) { return m[1] + ' families + fungal control'; }],
    [/^([\d,]+) 工具$/, function (m) { return m[1] + ' tools'; }],
    [/^([\d,]+) 成员$/, function (m) { return m[1] + ' members'; }],
    [/^([\d,]+) 条$/, function (m) { return m[1] + ' records'; }],
    [/^已知近缘（([\d,]+)）$/, function (m) { return 'Known relatives (' + m[1] + ')'; }],
    [/^新种候选（([\d,]+)）$/, function (m) { return 'New-species candidates (' + m[1] + ')'; }],
    [/^新属候选（([\d,]+)）$/, function (m) { return 'New-genus candidates (' + m[1] + ')'; }],
    [/^新科\/高阶候选（([\d,]+)）$/, function (m) { return 'New-family/higher candidates (' + m[1] + ')'; }],
    [/^混合科属未定（([\d,]+)）$/, function (m) { return 'Mixed family/genus unassigned (' + m[1] + ')'; }],
    [/^identity 缺失（([\d,]+)）$/, function (m) { return 'Missing identity (' + m[1] + ')'; }],
    [/^门1-4 通过 ([\d,]+)$/, function (m) { return 'Gates 1–4 passed: ' + m[1]; }],
    [/^代表序列 gz（([\d,]+) 条 · ([\d.]+)MB）$/, function (m) { return 'Representative sequences gz (' + m[1] + ' records · ' + m[2] + ' MB)'; }],
    [/^未压缩 FASTA（([\d.]+)MB）$/, function (m) { return 'Uncompressed FASTA (' + m[1] + ' MB)'; }],
    [/^([\d,]+)工具$/, function (m) { return m[1] + ' tools'; }],
    [/^contig 序列 gz（本地镜像 ([\d,]+) \/ ([\d,]+) 条）$/, function (m) { return 'contig sequences gz (local mirror ' + m[1] + ' / ' + m[2] + ')'; }],
    [/^([\d,]+) 科$/, function (m) { return m[1] + ' families'; }],
    [/^([\d,]+) 个植物病毒科候选$/, function (m) { return m[1] + ' plant-virus-family candidates'; }],
    [/^([\d,]+) 个植物科 · ([\d,]+) 个物种。点科展开属，点属看种与 run。$/, function (m) { return m[1] + ' plant families · ' + m[2] + ' species. Click a family to expand genera; click a genus to list species and runs.'; }],
    [/^未选择筛选 · ([\d,]+) 张照片$/, function (m) { return 'No filters · ' + m[1] + ' photos'; }],
    [/^Host:\s*(.+)$/, function (m) { var k = m[1].trim(); return 'Host: ' + ((VOCAB && VOCAB.zh2en[k]) || k); }],
    [/^([\u4e00-\u9fff][^A-Za-z]{0,12})\s+([A-Za-z][A-Za-z0-9 \/&'’\-\.]{0,30})(\s*\([\d,]+\))?$/, function (m) { return m[2] + (m[3] || ''); }],
    [/^([\u4e00-\u9fff][\u4e00-\u9fff\s]{0,12}) \(([\d,]+)\)$/, function (m) { var k = m[1].trim(); var en = (VOCAB && VOCAB.zh2en[k]) || k; return en + ' (' + m[2] + ')'; }],
    [/^([\d,]+) 对$/, function (m) { return m[1] + ' pairs'; }],
    [/^([\d,]+) 套$/, function (m) { return m[1] + ' sets'; }],
    [/^对 · ([\d,]+) 种$/, function (m) { return 'pairs · ' + m[1] + ' species'; }],
    [/^套 · ([\d,]+) 种$/, function (m) { return 'sets · ' + m[1] + ' species'; }],
    [/^显示 ([\d,]+) \/ ([\d,]+) 种可检测病毒$/, function (m) { return 'Showing ' + m[1] + ' / ' + m[2] + ' detectable viruses'; }],
    [/^共 ([\d,]+) 种病毒有检测能力（设计层）$/, function (m) { return m[1] + ' viruses have detection capability (design layer)'; }],
    [/^全部 ([\d,]+)$/, function (m) { return 'All ' + m[1]; }],
    [/^媒介 ([\d,]+)$/, function (m) { return 'Vectors ' + m[1]; }],
    [/^宿主 ([\d,]+)$/, function (m) { return 'Hosts ' + m[1]; }],
    [/^条 · ([\d,]+) 种$/, function (m) { return 'records · ' + m[1] + ' species'; }],
    [/^([\d,]+) 条有结构化合物 · 文献证据 \+ 外部结构回填$/, function (m) { return m[1] + ' structured compounds · literature evidence + external structure backfill'; }],
    [/^([\d,]+) 条有结构$/, function (m) { return m[1] + ' structured'; }],
    [/^([\d,]+) 病毒 \| ([\d,]+) 篇文献 \| ([\d,]+) 活性$/, function (m) { return m[1] + ' viruses | ' + m[2] + ' papers | ' + m[3] + ' activities'; }],
    [/^([\u4e00-\u9fff·]+) \(([\d,]+)\)$/, function (m) { var k = m[1].trim(); var en = (VOCAB && VOCAB.zh2en[k]) || k; return en + ' (' + m[2] + ')'; }],
    [/^([A-Za-z][A-Za-z0-9 \/&'’\-–—\.:,()]{1,60})\s*·\s*([\u4e00-\u9fff][\s\S]*)$/, function (m) { return m[1].trim(); }],
    [/^([A-Za-z][A-Za-z0-9 \/&'’\-–—\.:,()]{1,60})\s+([\u4e00-\u9fff][\s\S]*)$/, function (m) { return m[1].trim(); }],
    [/^([\d,]+) \/ ([\d,]+) 病害$/, function (m) { return m[1] + ' / ' + m[2] + ' diseases'; }],
    [/^([A-Za-z][\s\S]{20,500}?)\s*·\s*([\u4e00-\u9fff][\s\S]*)$/, function (m) { return m[1].trim(); }],
    [/^([\d,]+) 病毒$/, function (m) { return m[1] + ' viruses'; }],
    [/^([\d,]+) 篇文献$/, function (m) { return m[1] + ' papers'; }],
    [/^([\d,]+) 活性$/, function (m) { return m[1] + ' activities'; }],
    [/^([\u4e00-\u9fff·\/]+) \(([\d,]+)\)$/, function (m) { var k = m[1].trim(); var en = (VOCAB && VOCAB.zh2en[k]) || k; return en + ' (' + m[2] + ')'; }],
    [/^([A-Za-z][A-Za-z0-9 \/&'’\-–—\.:,()]{1,80}?)\s*\/\s*([\s\S]*[\u4e00-\u9fff][\s\S]*)$/, function (m) { return m[1].trim(); }],
    [/^([A-Za-z][\s\S]{1,80}?)\s*／\s*([\s\S]*[\u4e00-\u9fff][\s\S]*)$/, function (m) { return m[1].trim(); }],
    [/^([\d,]+) pre-computed predictions \((v7[^)]*)\) · 自研比对 \+ 启发式复核（非外部工具） · host-filtered$/, function (m) { return m[1] + ' pre-computed predictions (' + m[2] + ') · in-house alignment + heuristic review (no external tools) · host-filtered'; }],
    [/^([\d,]+) photos · 显示 ([\d,]+) \/ showing ([\d,]+)$/, function (m) { return m[1] + ' photos · showing ' + m[2] + ' / ' + m[3]; }],
    [/^([一-鿿][一-鿿 \/、·\-]*)\s+([A-Za-z][A-Za-z \/-]*?)\s*-\s*([\d,]+) photos$/, function (m) { return m[2] + ' - ' + m[3] + ' photos'; }],
    [/^文献代号已按 DOI 解析：([\s\S]+)$/, function (m) { return 'Literature code resolved via DOI: ' + m[1]; }],
    [/^数据源 NCBI SRA STAT \+ 元数据 · 植物声明 Run ([\d,]+) · 昆虫声明 Run ([\d,]+) · 构建 ([\s\S]+)$/, function (m) { return 'Data source NCBI SRA STAT + metadata · plant-declared runs ' + m[1] + ' · insect-declared runs ' + m[2] + ' · built ' + m[3]; }],
    [/^([;.·\s]*[A-Za-z][\s\S]*?)\s*·\s*[一-鿿][\s\S]*$/, function (m) { return m[1].trim(); }],
    [/^(.+?)。原文：([\s\S]*?)；归一化分组：([\s\S]+)$/, function (m) { var k = m[1].trim(); var en = (VOCAB && VOCAB.zh2en[k]) || patternEn(k) || k; var gk = m[3].trim(); var grp = (VOCAB && VOCAB.zh2en[gk]) || patternEn(gk) || gk; return en + '. Original: ' + (m[2] || '—') + '; normalized group: ' + grp; }],
    [/^([\d,]+) 张症状照片 · ([\s\S]*?) —— 点击打开症状图片视图$/, function (m) { return m[1] + ' symptom photos · ' + m[2] + ' — click to open the symptom photo view'; }],
    [/^([\d,]+) 条同病毒\/病害\/宿主\/症状\/组织记录已合并$/, function (m) { return m[1] + ' records merged (same virus / disease / host / symptom / tissue)'; }],
    [/^([\d,]+) 条同病毒\/宿主\/症状记录已合并$/, function (m) { return m[1] + ' records merged (same virus / host / symptom)'; }],
    [/^未选择筛选 · ([\d,]+) 张照片$/, function (m) { return 'No filters selected · ' + m[1] + ' photos'; }],
    [/^([一-鿿][一-鿿 \/、·\-]*)\s+([A-Za-z][A-Za-z \/-]*?)\s*\(([\d,]+)\)$/, function (m) { return m[2] + ' (' + m[3] + ')'; }],
    [/^([一-鿿][一-鿿 \/、·\-]*)\s*\(([\d,]+)\)$/, function (m) { var k = m[1].trim(); var en = (VOCAB && VOCAB.zh2en[k]) || k; return en + ' (' + m[2] + ')'; }],
    [/^(.*?)株系:\s*(.*)$/, function (m) { return m[1] + 'lineage: ' + m[2]; }],
    [/^· ([\d,]+) viruses · 图片 ([\d,]+) · 防控 ([\d,]+) · 检疫 ([\d,]+)$/, function (m) { return '· ' + m[1] + ' viruses · photos ' + m[2] + ' · control ' + m[3] + ' · quarantine ' + m[4]; }],
    [/^([\s\S]*?)北京: 中国医学科学院药用植物研究所([\s\S]*)$/, function (m) { return m[1] + 'Beijing: Institute of Medicinal Plant Development, Chinese Academy of Medical Sciences' + m[2]; }],
    [/^([\s\S]*?)\|\s*媒介与传播方式分列展示、分面筛选：媒介 = 病毒由谁传播，传播方式 = 以什么机制传播，二者是正交属性（同一媒介可用不同机制传同一种病毒）。\s*\|$/, function (m) { return m[1] + '| Vectors and transmission modes are shown separately with faceted filtering: vector = who transmits the virus; transmission mode = by what mechanism; the two are orthogonal (the same vector can transmit the same virus by different mechanisms). |'; }],
    [/^viruses · VH triplets ([\d,]+) · LIT edges ([\d,]+) · LIT-only 沉底在最后一组（([\d,]+)，可用 Source 筛选 "Curated only" 隐藏）$/, function (m) { return 'viruses · VH triplets ' + m[1] + ' · LIT edges ' + m[2] + ' · LIT-only at the bottom of the last group (' + m[3] + '; hide with Source filter "Curated only")'; }],
    [/^([\d,]+) — VH 三元组的复核等级；LIT-AUDIT 为 ([\d,]+) 篇语料上的人工抽检层（([\d,]+) 条），与旧 LIT 批次并列，不覆盖 curated；未复核不等于无效。$/, function (m) { return m[1] + ' — review tier of VH triplets; LIT-AUDIT is a manual spot-check layer over ' + m[2] + ' papers (' + m[3] + ' records), parallel to the old LIT batch and not overriding curated; not reviewed does not mean invalid.'; }],
    [/^参考库 · ([\d,]+) 条蛋白$/, function (m) { return 'Reference library · ' + m[1] + ' proteins'; }],
    [/^（([\d,]+) 科基线 ([\d,]+) · 覆盖 ([\d,]+) \/ ([\d,]+) 科 · 另含基线外\/未定科 ([\d,]+) 条）$/, function (m) { return '(' + m[1] + '-family baseline: ' + m[2] + ' · coverage ' + m[3] + ' / ' + m[4] + ' families · plus ' + m[5] + ' out-of-baseline/unclassified proteins)'; }],
    [/^([\d,]+) 条蛋白 · ([\d,]+) 个种$/, function (m) { return m[1] + ' proteins · ' + m[2] + ' species'; }],
    [/^暗物质已获证据（([\d.]+)%）$/, function (m) { return 'Dark matter with evidence (' + m[1] + '%)'; }],
    [/^其中基线外 ([\d,]+) 条 （([\d,]+) 个非基线科 ([\d,]+) 条 \+ 未定科 ([\d,]+) 条）一并收录，可用科\/属筛选单独查看。$/, function (m) { return m[1] + ' out-of-baseline proteins (' + m[3] + ' from ' + m[2] + ' non-baseline families + ' + m[4] + ' unclassified) are included; filter by family/genus to view them separately.'; }],
    [/^([\d,]+) 条结果 · 第 ([\d,]+) \/ ([\d,]+) 页$/, function (m) { return m[1] + ' results · page ' + m[2] + ' / ' + m[3]; }],
    [/^42 科基线内 GenBank 标注为 hypothetical 的 ([\d,]+) 条蛋白中，([\d,]+) 条已获至少一条独立证据（同源簇传播 \/ 株系同源 \/ nr \/ Swiss-Prot \/ RVDB \/ Pfam），剩余 ([\d,]+) 条仍为 E0：有比对命中，但命中本身没有功能名（nr 自命中 100%、RVDB 无功能描述、Swiss-Prot 均为 Uncharacterized）。$/, function (m) { return 'Of the ' + m[1] + ' proteins annotated as hypothetical in the 42-family baseline, ' + m[2] + ' have at least one independent evidence line (homolog-cluster propagation / strain homology / nr / Swiss-Prot / RVDB / Pfam); the remaining ' + m[3] + ' are still E0: they have BLAST hits, but the hits themselves have no functional name (nr self-hits 100%, RVDB has no functional description, Swiss-Prot are all \"Uncharacterized\").'; }],
    [/^([\d,]+) 蛋白$/, function (m) { return m[1] + ' proteins'; }],
    [/^([\d,]+) 项$/, function (m) { return m[1] + ' items'; }],
    [/^([\d,]+) 个植物病毒种 · ([\d,]+) 个蛋白结构$/, function (m) { return m[1] + ' plant virus species · ' + m[2] + ' protein structures'; }],
    [/^([\d,]+) 个病毒种 · ([\d,]+) 个蛋白结构（缺失补充 \+ RVPSD 对照版）$/, function (m) { return m[1] + ' virus species · ' + m[2] + ' protein structures (gap supplement + RVPSD comparison)'; }],
    [/^结构来源：$/, function () { return 'Structure source:'; }],
    [/^蛋白：$/, function () { return 'Protein:'; }],
    [/^未加载结构$/, function () { return 'No structure loaded'; }],
    [/^左侧选择一个物种开始浏览$/, function () { return 'Select a species on the left to start browsing'; }],
    [/^\(未定科\) \(([\d,]+)\)$/, function (m) { return '(unclassified family) (' + m[1] + ')'; }],
    [/^([\s\S]*?)中华人民共和国进境植物检疫性有害生物名录 \(2007, 农业部公告第862号\)([\s\S]*)$/, function (m) { return m[1] + "List of Quarantine Pests for Imported Plants of the People's Republic of China (2007, Ministry of Agriculture Announcement No. 862)" + m[2]; }],
    [/^检疫性有害生物（来源限定：([\s\S]+)）$/, function (m) { return "Quarantine pest (source qualifier: " + m[1] + ")"; }],
    [/^欧盟检疫性有害生物（来源限定：([\s\S]+)）$/, function (m) { return "EU quarantine pest (source qualifier: " + m[1] + ")"; }],
  ];

  /* ncbisub server-generated checklist / warning text (2026-12-18).
     Scoped to /ncbisub/ so the risky generic mixed-text heuristics do not
     truncate these messages to their first ASCII token. */
  var NCBISUB_RULES = [
    [/^(\d+) 秒后自动跳转到提交包页面…$/, function (m) { return m[1] + ' s until automatic redirect to the submission package page…'; }],
    [/^(\d+) 个 CDS 均以终止密码子结束$/, function (m) { return m[1] + ' CDS all end with a stop codon'; }],
    [/^(\d+) 个 CDS 均含终止密码子（其中 (\d+) 个为 orfann 坐标口径，stop 已并入坐标）$/, function (m) { return m[1] + ' CDS all contain stop codons (' + m[2] + ' use the ORFANN coordinate convention with the stop merged into the coordinates)'; }],
    [/^(\d+) 个 CDS 无终止密码子且不贴 contig 边界（frameshift\/注释错误，无法自动标 partial）: (.+)$/, function (m) { return m[1] + ' CDS lack a stop codon and are not at a contig boundary (frameshift / annotation error; cannot mark partial automatically): ' + m[2]; }],
    [/^(\d+) 个边缘截断 CDS 尚未标 partial（table2asn 会报 SEQ_FEAT\.NoStop）: (.+)$/, function (m) { return m[1] + ' edge-truncated CDS are not yet marked partial (table2asn reports SEQ_FEAT.NoStop): ' + m[2]; }],
    [/^(\d+) 个 CDS 无终止密码子但位于 contig 末端，已按 NCBI partial CDS 标注（3' 延伸到 contig 末端）: (.+)$/, function (m) { return m[1] + " CDS lack a stop codon but are at a contig end; marked as NCBI partial CDS (3' extended to the contig end): " + m[2]; }],
    [/^(\d+) 条 ERROR: (.+)$/, function (m) { return m[1] + ' ERROR(s): ' + m[2]; }],
    [/^0 ERROR，(\d+) warning$/, function (m) { return '0 ERROR, ' + m[1] + ' warning(s)'; }],
    [/^table2asn 未配置\/未运行，没有 \.val 可核对$/, function () { return 'table2asn is not configured / not run; no .val to check'; }],
    [/^table2asn 状态 (.+)，没有可确认的 \.val$/, function (m) { return 'table2asn status ' + m[1] + '; no confirmable .val'; }],
    [/^包内无 featuretable\.tbl\/sequences\.fsa，跳过$/, function () { return 'No featuretable.tbl / sequences.fsa in the package; skipped'; }],
    [/^未发现 placeholder\/TODO\/占位$/, function () { return 'No placeholder/TODO markers found'; }],
    [/^(\d+) 位作者均非占位$/, function (m) { return m[1] + ' author(s), none are placeholders'; }],
    [/^占位作者: (.+)$/, function (m) { return 'Placeholder authors: ' + m[1]; }],
    [/^authors 为空$/, function () { return 'authors is empty'; }],
    [/^(\d+) 条序列 organism 均有效$/, function (m) { return m[1] + ' sequence(s) all have valid organisms'; }],
    [/^同 organism 的 isolate 一致$/, function () { return 'Isolate is consistent within each organism'; }],
    [/^(.+): 部分序列 isolate 为空（(.+)）$/, function (m) { return m[1] + ': some sequences have an empty isolate (' + m[2] + ')'; }],
    [/^(.+): 多条序列均未填 isolate$/, function (m) { return m[1] + ': multiple sequences have no isolate'; }],
    [/^(\d+)\/(\d+) 条缺失（推荐填写，NCBI 会追问）: (.+)$/, function (m) { return m[1] + '/' + m[2] + ' missing (recommended; NCBI will ask): ' + m[3]; }],
    [/^全部已填写$/, function () { return 'All filled in'; }],
    [/^(\d+)\/(\d+) 条有 BioProject\/BioSample$/, function (m) { return m[1] + '/' + m[2] + ' have BioProject/BioSample'; }],
    [/^均未填写（可选；有值可加速审核）$/, function () { return 'None filled in (optional; values speed up review)'; }],
    [/^isolate 模式不强制 reads 关联 SRA（可选加分项）$/, function () { return 'Isolate mode does not require reads linked to SRA (optional plus)'; }],
    [/^NCBI 对宏基因组组装的 UViG 要求 reads 存入 SRA 并关联 BioProject\/BioSample；缺失: (.+)$/, function (m) { return 'NCBI requires reads for metagenome-assembled UViGs to be deposited in SRA and linked to BioProject/BioSample; missing: ' + m[1]; }],
    [/^(\d+) 条序列均关联 BioProject\/BioSample\/SRA$/, function (m) { return m[1] + ' sequence(s) all linked to BioProject/BioSample/SRA'; }],
    [/^检测到占位\/未分类 organism: (.+)。BankIt 提交时 organism 选不在分类库 → 走新分类元提案表单，占位种名 \{genus\} sp\. ctXXXX 可替换为提案名$/, function (m) { return 'Placeholder / unclassified organism detected: ' + m[1] + '. In BankIt, select that the organism is not in the taxonomy database → use the new taxonomy proposal form; the placeholder name {genus} sp. ctXXXX can be replaced with the proposed name'; }],
    [/^未发现需要新分类元提案的 organism$/, function () { return 'No organism requires a new taxonomy proposal'; }],

    [/^template\.sbt 作者 (.+) 没有可用 ASCII 形式，已替换为 (.+)$/, function (m) { return 'template.sbt author has no usable ASCII form; replaced with ' + m[2]; }],
    [/^template\.sbt 作者 (.+) 含非 ASCII 字符，已处理为 (.+)$/, function (m) { return 'template.sbt author contains non-ASCII characters; processed to ' + m[2]; }],
    [/^template\.sbt 的 (.+) 含非 ASCII 字符，已按 NCBI ASN\.1 要求移除: (.+) -> (.+)$/, function (m) { return 'template.sbt ' + m[1] + ' contains non-ASCII characters; removed as required by NCBI ASN.1: ' + m[2] + ' -> ' + m[3]; }],
    [/^template\.sbt 的 (.+) 使用了中性占位 (.+)，提交前必须替换$/, function (m) { return 'template.sbt ' + m[1] + ' uses the neutral placeholder ' + m[2] + '; replace before submission'; }],
    [/^template\.sbt 未提供 authors，使用 submitter_name 作为作者$/, function () { return 'template.sbt authors not provided; using submitter_name as the author'; }],
    [/^comments\.cmt 的 seq_meth 未提供，使用占位 'not_provided'$/, function () { return "comments.cmt seq_meth not provided; using placeholder 'not_provided'"; }],
    [/^comments\.cmt 的 project_name 未提供，使用占位$/, function () { return 'comments.cmt project_name not provided; using placeholder'; }],
    [/^comments\.cmt 的 Assembly Method 未提供，使用占位 (.+)（提交前替换）$/, function (m) { return 'comments.cmt Assembly Method not provided; using placeholder ' + m[1] + ' (replace before submission)'; }],
    [/^comments\.cmt 的 Assembly Method 版本未知，写成 '(.+) v\. unknown'（提交前替换）$/, function (m) { return "comments.cmt Assembly Method version unknown; written as '" + m[1] + " v. unknown' (replace before submission)"; }],
    [/^comments\.cmt 的 Sequencing Technology 未提供，使用占位 (.+)$/, function (m) { return 'comments.cmt Sequencing Technology not provided; using placeholder ' + m[1]; }],
    [/^comments\.cmt 的 Annotation Software 版本为占位 not_provided（提交前替换）$/, function () { return 'comments.cmt Annotation Software version is placeholder not_provided (replace before submission)'; }],
    [/^comments\.cmt 的 (.+) 补齐为三段格式: (.+)$/, function (m) { return 'comments.cmt ' + m[1] + ' padded to three-part format: ' + m[2]; }],
    [/^comments\.cmt 含非 ASCII 字符（table2asn 只接受 ASCII），已移除: (.+)$/, function (m) { return 'comments.cmt contains non-ASCII characters (table2asn accepts ASCII only); removed: ' + m[1]; }],
    [/^comments\.cmt 忽略未映射的 file_level 键: (.+)$/, function (m) { return 'comments.cmt ignored unmapped file_level keys: ' + m[1]; }],
    [/^comments\.cmt（Genome-Assembly-Data）忽略未映射的 file_level 键: (.+)$/, function (m) { return 'comments.cmt (Genome-Assembly-Data) ignored unmapped file_level keys: ' + m[1]; }],
    [/^没有 CDS 行\/feature table：包内不含 featuretable\.tbl$/, function () { return 'No CDS rows / feature table: featuretable.tbl is not included in the package'; }],
    [/^authors 未提供：\.val 将含 BadSubmissionAuthorName ERROR；请在 edit 页填写真实作者后 rebuild$/, function () { return 'authors not provided: .val will contain BadSubmissionAuthorName ERROR; fill in real authors on the edit page and rebuild'; }],
    [/^序列 (.+) 没有 genus，organism 维持占位 (.+)，提交前必须替换$/, function (m) { return 'Sequence ' + m[1] + ' has no genus; organism stays at placeholder ' + m[2] + ' and must be replaced before submission'; }],
    [/^序列 (.+) organism 缺失：占位种名已生成 (.+)，提交前可替换为新种提案名$/, function (m) { return 'Sequence ' + m[1] + ' is missing an organism: placeholder species name generated (' + m[2] + '); replace with a proposed species name before submission'; }],
    [/^序列 (.+) 没有 organism，defline 使用占位 (.+)$/, function (m) { return 'Sequence ' + m[1] + ' has no organism; defline uses placeholder ' + m[2]; }],
    [/^序列 (.+): multi-span CDS (.+) 在 v1 按单 span (\d+)\.\.(\d+) 写出$/, function (m) { return 'Sequence ' + m[1] + ': multi-span CDS ' + m[2] + ' written as a single span ' + m[3] + '..' + m[4] + ' in v1'; }],
    [/^没有基因组序列（genomes 为空）$/, function () { return 'No genome sequences (genomes is empty)'; }],
    [/^hold_until (.+) 早于今天，NCBI 会按立即公开处理$/, function (m) { return 'hold_until ' + m[1] + ' is earlier than today; NCBI treats it as immediate release'; }],
    [/^pub_status=unpublished 时 ref_journal\/ref_year\/doi 不写入 Citations 块；如需发表引用请把 pub_status 改成 in_press\/published$/, function () { return 'With pub_status=unpublished, ref_journal/ref_year/doi are not written to the Citations block; set pub_status to in_press/published if you need a citation'; }],
    [/^批次 (.+) · 分组 '(.+)'$/, function (m) { return 'Batch ' + m[1] + " · group '" + m[2] + "'"; }],
    [/^分组 '(.+)' 构建失败，已跳过: (.+)$/, function (m) { return "Group '" + m[1] + "' failed to build; skipped: " + m[2]; }],
    [/^分组 '(.+)' 的 metadata 没有匹配任何序列，已跳过$/, function (m) { return "Group '" + m[1] + "' metadata matched no sequences; skipped"; }],
    [/^有 (\d+) 条序列没有 metadata 行，已归入 '(.+)' 组$/, function (m) { return m[1] + " sequence(s) have no metadata row; grouped under '" + m[2] + "'"; }],
    [/^分组 '(.+)' 的 metadata 行 (.+) 没有匹配的序列，已忽略该行$/, function (m) { return "Group '" + m[1] + "' metadata row " + m[2] + ' matched no sequence; row ignored'; }],
    [/^所有分组均无匹配序列$/, function () { return 'No group has matching sequences'; }],
    [/^批量构建没有生成任何包（(.+)）$/, function (m) { return 'Batch build generated no packages (' + m[1] + ')'; }],
    [/^identify 无可用导出$/, function () { return 'identify has no usable export'; }],
    [/^identify 不可用，已降级为占位 organism：(.+)$/, function (m) { return 'identify unavailable; degraded to placeholder organisms: ' + m[1]; }],
    [/^identify 调用异常，已降级为占位 organism：(.+)$/, function (m) { return 'identify call failed; degraded to placeholder organisms: ' + m[1]; }],
    [/^identify 不可用：organism 全部使用占位命名，提交前需替换$/, function () { return 'identify unavailable: all organisms use placeholder names; replace before submission'; }]
  ];
  function ncbisubEn(core) {
    var pre = core.match(/^\[([^\]]+)\] (.+)$/);
    if (pre) {
      var inner = ncbisubEn(pre[2]);
      if (inner) return '[' + pre[1] + '] ' + inner;
    }
    for (var i = 0; i < NCBISUB_RULES.length; i++) {
      var m = core.match(NCBISUB_RULES[i][0]);
      if (m) return NCBISUB_RULES[i][1](m);
    }
    return null;
  }

  function patternEn(core) {
    if (location.pathname.indexOf('/ncbisub') === 0) {
      var nc = ncbisubEn(core);
      if (nc) return nc;
    }
    if (/^\/diseases(?:\/index\.html|\/)?$/.test(location.pathname)) {
      var hint = core.replace(/^点击查看 ([\d,]+) 条句级证据$/, 'Click to view evidence sentences: $1')
        .replace(/^该病毒关联 ([\d,]+) 条句级证据$/, 'Evidence sentences for this virus: $1')
        .replace(/^(.+) · ([\d,]+) 条句级证据（点击查看）$/, '$1 · Evidence sentences: $2 (click to view)')
        .replace(/^(.+)：([\d,]+) 条句级证据$/, '$1: $2 evidence sentences')
        .replace(/^([\d,]+) 条同病毒\/病害\/宿主\/症状\/组织记录已合并$/, 'Records merged by virus, disease, host, symptom and tissue: $1')
        .replace(/^([\d,]+) 条同病毒\/宿主\/症状记录已合并$/, 'Records merged by virus, host and symptom: $1')
        .replace(/^([\d,]+) 条出处链接（症状\/组织 token 可点）$/, 'Source links: $1 (click symptom or tissue labels)');
      if (hint !== core) return hint;
    }
    for (var i = 0; i < PATTERN_RULES.length; i++) {
      var m = core.match(PATTERN_RULES[i][0]);
      if (m) return PATTERN_RULES[i][1](m);
    }
    return null;
  }

  /* A few data-driven English labels still need a Chinese form in zh mode. */
  var ZH_PATTERN_RULES = [
    [/^([\d,]+) ICTV species$/, function (m) { return m[1] + ' 个 ICTV 物种'; }],
    [/^LAMP Six-Primer Sets \(([\d,]+)\)$/, function (m) { return 'LAMP 六引物组（' + m[1] + '）'; }],
    [/^([\d,]+) total$/, function (m) { return '共 ' + m[1] + ' 条'; }],
    [/^Showing ([\d,–-]+) of ([\d,]+)$/, function (m) { return '显示第 ' + m[1] + ' 条，共 ' + m[2] + ' 条'; }],
    [/^\(([\d,]+) countries · ([\d,]+) pairs · ([\d,]+) viruses · ([\d,]+) docs\)$/, function (m) { return '（' + m[1] + ' 个国家 · ' + m[2] + ' 对 · ' + m[3] + ' 种病毒 · ' + m[4] + ' 份文档）'; }]
  ];
  function patternZh(core) {
    var status = core.match(/^Curated layer active: ([\d,]+) manually reviewed links \/ ([\d,]+) diseases; ([\d,]+) rejected links are hidden by default\.$/);
    if (status) return '人工复核数据：' + status[1] + ' 条关联，涉及 ' + status[2] + ' 种病害；默认隐藏 ' + status[3] + ' 条未通过的关联。';
    status = core.match(/^Validated layer active: ([\d,]+) supported \/ ([\d,]+) candidate \/ ([\d,]+) rejected links in the index\.$/);
    if (status) return '验证数据：有证据支持 ' + status[1] + ' 条，候选 ' + status[2] + ' 条，未通过 ' + status[3] + ' 条。';
    if (/^\/(i|virus)\//.test(location.pathname)) {
      var page = core.replace(/ — Plant Virus Database Platform$/, ' — 植物病毒数据库平台')
        .replace(/^(.*) isolate (.+ \(PVDB-I\w+\) — 植物病毒数据库平台)$/, '$1 分离物 $2')
        .replace(/^isolate (.+)$/, '分离物 $1')
        .replace(/^· snapshot ([\d-]+)$/, '· 数据快照 $1')
        .replace(/^Member accessions \((\d+)\)$/, '成员登录号（$1）')
        .replace(/^([0-3]\/3) \(host, country, date\)$/, '$1（宿主、国家、日期）')
        .replace(/^, snapshot ([\d-]+)\. See$/, '，快照 $1。参见')
        .replace(/^Plant Virus Database Platform \(IMPLAD, CAMS\) · isolate layer snapshot ([\d-]+) ·$/, '植物病毒数据库平台（IMPLAD, CAMS）· 分离物数据快照 $1 ·')
        .replace(/^Snapshot ([\d-]+) · ([\d,]+) published entities · ([\d,]+) member accessions · ([\d,]+) with two or more segments$/, '快照 $1 · 已发布 $2 份档案 · $3 个成员登录号 · $4 份档案含至少两个片段');
      if (page !== core) return page;
      if (/^[\d,]+ (hosts|primers|lamp)(, [\d,]+ (hosts|primers|lamp))*$/.test(core)) {
        return core.replace(/ hosts/g,' 个宿主').replace(/ primers/g,' 条引物').replace(/ lamp/g,' 条 LAMP 记录');
      }
    }
    var family = core.match(/^unclassified ([A-Za-z]+) ·$/);
    if (family) return '未分类的 ' + family[1] + ' ·';
    var snapshot = core.match(/^snapshot ([\d-]+)$/);
    if (snapshot) return '数据快照 ' + snapshot[1];
    var foot = core.match(/^Plant Virus Database Platform \(IMPLAD, CAMS\) · snapshot ([\d-]+) ·$/);
    if (foot) return '植物病毒数据库平台（IMPLAD, CAMS）· 快照 ' + foot[1] + ' ·';
    var archive = core.match(/^Full archive · ([\d,]+) metadata rows$/);
    if (archive) return '完整归档 · ' + archive[1] + ' 行元数据';
    var unit = core.match(/^([\d,]+) (resources|labels|seq|rows|cols|groups|records)( · [\d.]+ (?:MiB|MB))?( · unpaired)?$/);
    if (unit) return unit[1] + ' ' + ({resources:'项资源',labels:'个标签',seq:'条序列',rows:'行',cols:'列',groups:'组',records:'条记录'})[unit[2]] + (unit[3] || '') + (unit[4] ? ' · 未配对' : '');
    var rel = core.match(/^Generated from the unified relations evidence layer \(snapshot ([\w.-]+)\)\. Counts are evidence records, not GenBank accession counts\. ·$/);
    if (rel) return '数据来自统一关联证据层（快照 ' + rel[1] + '）。统计单位为证据记录，而非 GenBank 登录号。·';
    var title = core.match(/^(.+) (—|·) (Host|Vector|Mechanism|Route|Transmission|Persistence) (?:\||—) Plant Virus DB$/);
    if (title && VOCAB && VOCAB.en2zh[title[3]]) return title[1] + ' ' + title[2] + ' ' + VOCAB.en2zh[title[3]] + ' — 植物病毒数据库';
    var count = core.match(/^(Persistent|Semi-persistent|Non-persistent|Circulative|Non-circulative|Propagative|Non-propagative) (\([\d,]+\))$/);
    if (count && VOCAB && VOCAB.en2zh[count[1]]) return VOCAB.en2zh[count[1]] + ' ' + count[2];
    for (var i = 0; i < ZH_PATTERN_RULES.length; i++) {
      var z = core.match(ZH_PATTERN_RULES[i][0]);
      if (z) return ZH_PATTERN_RULES[i][1](z);
    }
    var m = core.match(/^EVE host family · (eudicot|gymnosperm|monocot) · ([\d,]+) EVE loci$/);
    if (m) {
      var map = { eudicot: '真双子叶', gymnosperm: '裸子植物', monocot: '单子叶' };
      return 'EVE 宿主类群 · ' + (map[m[1]] || m[1]) + ' · ' + m[2] + ' 个 EVE 位点';
    }
    return null;
  }

  /* 属性：title / placeholder / aria-label */
  function localizeAttr(el, attr, L) {
    if (el.closest(PAIR_SKIP) || el.hasAttribute(MARKS[attr])) return;
    var cur = el.getAttribute(attr);
    if (cur == null || !cur) return;
    var store = el.__pvdbPairAttrs || (el.__pvdbPairAttrs = {});
    var st = store[attr];
    var next = null;
    if (st && (cur === st.en || cur === st.zh)) {
      var cand = (L === 'zh') ? st.zh : st.en;
      if (!(L === 'en' && CJK_RE.test(cand))) next = cand;
      else if (st.zh) cur = st.zh;
    }
    if (next == null) {
      if (VOCAB) {
        var key = cur.replace(/\s+/g, ' ').trim();
        var vt = (L === 'zh') ? VOCAB.en2zh[key] : VOCAB.zh2en[key];
        if (vt) {
          store[attr] = (L === 'zh') ? { en: cur, zh: vt } : { en: vt, zh: cur };
          next = vt;
        }
      }
      if (next == null && L === 'en' && CJK_RE.test(cur)) {
        var pe = patternEn(cur.replace(/\s+/g, ' ').trim());
        if (pe && pe !== cur) {
          store[attr] = { en: pe, zh: cur };
          next = pe;
        }
      }
      if (next == null && L === 'zh') {
        var pz = patternZh(cur.replace(/\s+/g, ' ').trim());
        if (pz) {
          store[attr] = { en: cur, zh: pz };
          next = pz;
        }
      }
      if (next == null) {
        var p = pairParts(cur);
        if (!p) return;
        store[attr] = p;
        next = (L === 'zh') ? p.zh : p.en;
      }
    }
    if (next != null && next !== cur) el.setAttribute(attr, next);
  }

  var MARKS = {title:'data-i18n-title', placeholder:'data-i18n-ph', 'aria-label':'data-i18n-aria', alt:'data-i18n-alt'};
  var ATTRS = Object.keys(MARKS);
  var TEXT_SKIP = PAIR_SKIP + ',[data-i18n-html],[data-i18n*="|"]';
  function translateText(node, L) {
    var val = node.nodeValue, parent = node.parentElement;
    if (!val || !parent || parent.closest(TEXT_SKIP)) return;
    // Never run translation guesses on accession rows or original names.
    if (/^\/(i|virus)\//.test(location.pathname)) {
      if (parent.matches('h1') && parent.querySelector('small,span.zh') && !/^\/i\/(index\.html)?$/.test(location.pathname)) return;
      var cell = parent.closest('td');
      if (cell && !node.__pvdbVocab) {
        if (location.pathname.indexOf('/i/') === 0 && !/^(sequence-derived \(not a culture voucher\)|GenBank (title|\/isolate qualifier)|[0-3]\/3 \(host, country, date\))$/.test(val.trim())) return;
        if (location.pathname.indexOf('/virus/') === 0 && cell.cellIndex && !/^(NCBI \/ GenBank metadata|no in-snapshot counts|[\d,]+ (hosts|primers|lamp)\b)/.test(val.trim())) return;
      }
    }
    var out = node.__pvdbPair ? pickPair(node, val, L) : null;
    if (out == null) out = vocabPick(node, val, L);
    if (out == null) out = pickPair(node, val, L);
    if (out != null && out !== val) {
      if (parent.matches('option:not([value])')) parent.value = parent.value;
      node.nodeValue = out;
    }
  }

  /* 2026-12-07: 全站 UI 词汇（来源 tools/i18n_vocab*.py），精确匹配单语文案 */
  var VOCAB = null;

  function localizeTree(root, L) {
    if (!root) return;
    L = L || lang();
    /* 0) 观察器直接送来文本节点（characterData 变化） */
    if (root.nodeType === 3) {
      translateText(root, L);
      return;
    }
    if (root.querySelectorAll) applyMarks(root, L);
    /* 1) title / placeholder / aria-label */
    var els = null;
    if (root.nodeType === 1 || root.nodeType === 9 || root.nodeType === 11) {
      if (root.nodeType === 1 && root.matches) {
        for (var a0 = 0; a0 < ATTRS.length; a0++) {
          if (root.hasAttribute(ATTRS[a0])) localizeAttr(root, ATTRS[a0], L);
        }
      }
      els = root.querySelectorAll('[title],[placeholder],[aria-label],[alt]');
      for (var i = 0; i < els.length; i++) {
        for (var a = 0; a < ATTRS.length; a++) {
          if (els[i].hasAttribute(ATTRS[a])) localizeAttr(els[i], ATTRS[a], L);
        }
      }
    }
    /* 2) 文本节点 */
    if (!document.createTreeWalker) return;
    var walker = document.createTreeWalker(root, 4), node;
    while ((node = walker.nextNode())) translateText(node, L);
  }

  /* 动态渲染（innerHTML / textContent / insertBefore）也要跟上：
     监听新增节点、文本变化与标题类属性，合并成一次批量处理。 */
  var pairObserver = null;
  var pairQueue = [];
  var pairTimer = null;

  function flushPairs() {
    pairTimer = null;
    var roots = pairQueue;
    pairQueue = [];
    if (!roots.length) return;
    var L = lang();
    for (var i = 0; i < roots.length; i++) {
      try { localizeTree(roots[i], L); } catch (e) {}
    }
  }

  function schedulePair(root) {
    if (!root) return;
    pairQueue.push(root);
    if (pairTimer) return;
    pairTimer = setTimeout(flushPairs, 120);
  }

  function observePairs() {
    if (pairObserver || !window.MutationObserver || !document.body) return;
    pairObserver = new MutationObserver(function (muts) {
      for (var i = 0; i < muts.length; i++) {
        var m = muts[i];
        if (m.type === 'childList') {
          for (var j = 0; j < m.addedNodes.length; j++) schedulePair(m.addedNodes[j]);
        } else {
          schedulePair(m.target);
        }
      }
    });
    pairObserver.observe(document.body, {
      childList: true, subtree: true, characterData: true,
      attributes: true, attributeFilter: ATTRS.concat(Object.values(MARKS), 'data-i18n', 'data-i18n-html')
    });
  }

  var SELECT = '[data-i18n],' + Object.values(MARKS).map(function(k){ return '[' + k + ']'; }).join(',');
  function applyMarks(root, L) {
    function updateHtml(el) {
      var html = pick(pair(el.getAttribute('data-i18n-html')), L);
      if (html != null && el.__appliedHtml !== html && !el.closest('[translate="no"],[data-i18n-skip]')) {
        el.innerHTML = html;
        el.__appliedHtml = html;
      }
    }
    if (root.matches && root.matches('[data-i18n-html]')) updateHtml(root);
    root.querySelectorAll('[data-i18n-html]').forEach(updateHtml);
    function update(el) {
      if (el.closest('[data-i18n-skip],[translate="no"],[contenteditable]')) return;
      var txt = pick(pair(el.getAttribute('data-i18n')), L);
      if (txt && (!el.__lastLabel || el.__lastLabel !== txt)) {
        el.__lastLabel = txt;
        if (el.matches('option:not([value])')) el.value = el.value;
        if (!el.children.length && el.textContent !== txt) el.textContent = txt;
        else if (el.firstChild && el.firstChild.nodeType === 3 && el.firstChild.nodeValue !== txt) el.firstChild.nodeValue = txt;
      }
      ATTRS.forEach(function(attr) {
        var value = pick(pair(el.getAttribute(MARKS[attr])), L);
        if (value && el.getAttribute(attr) !== value) el.setAttribute(attr, value);
      });
    }
    if (root.matches && root.matches(SELECT)) update(root);
    root.querySelectorAll(SELECT).forEach(update);
  }

  function apply() {
    var L = lang();
    var docMark = document.querySelector('[data-i18n-doc]');
    if (docMark && !document.querySelector('title[data-i18n]')) {
      var td = pair(docMark.getAttribute('data-i18n-doc'));
      var vd = pick(td, L);
      if (vd && document.title !== vd) document.title = vd;
    }
    document.documentElement.lang = (L === 'zh') ? 'zh-CN' : 'en';
    var btn = document.getElementById('pvdb-lang-btn');
    if (btn) {
      btn.textContent = (L === 'zh') ? 'EN' : '中文';
      btn.lang = L === 'zh' ? 'en' : 'zh-CN';
      btn.title = (L === 'zh') ? '切换到英文' : 'Switch to Chinese';
      btn.setAttribute('aria-label', btn.title);
    }
    /* v6.0: 兜底处理写死的中英对照（含动态插入的 DOM） */
    try { localizeTree(document, L); } catch (e) {}
  }

  function t(en, zh) { return (lang() === 'zh' && zh) ? zh : en; }

  function setLang(L) {
    L = L === 'zh' ? 'zh' : 'en';
    try { localStorage.setItem(KEY, L); memoryLang = null; } catch (e) { memoryLang = L; }
    loadVocab();
    apply();
    if (window.PVDB_onLangChange) {
      try { window.PVDB_onLangChange(L); } catch (e) {}
    }
    /* v5.1: 让非文本节点（模式胶囊等自绘控件）也能跟随语言切换 */
    try {
      document.dispatchEvent(new CustomEvent('pvdb:langchange', { detail: { lang: L } }));
    } catch (e) {}
  }

  function injectToggle() {
    if (document.getElementById('pvdb-lang-btn')) return;
    /* iframe 内不挂浮钮；语言仍跟随同源 localStorage */
    try { if (window.self !== window.top) return; } catch (e) { return; }
    var b = document.createElement('button');
    b.id = 'pvdb-lang-btn';
    b.textContent = (lang() === 'zh') ? 'EN' : '中文';
    b.title = (lang() === 'zh') ? '切换到英文' : 'Switch to Chinese';
    b.onclick = function () { setLang(lang() === 'zh' ? 'en' : 'zh'); };
    var slot = document.getElementById('pvdb-lang-slot');
    if (slot) {
      b.className = 'pvdb-lang-inline';
      b.style.cssText = 'height:26px;min-width:44px;padding:0 10px;border-radius:13px;'
        + 'border:1px solid rgba(255,255,255,.45);background:rgba(255,255,255,.12);'
        + 'color:#fff;font-size:11.5px;font-weight:600;cursor:pointer;font-family:inherit;line-height:1';
      slot.appendChild(b);
    } else {
      b.style.cssText = 'position:fixed;left:18px;bottom:18px;z-index:99999;'
        + 'width:44px;height:44px;border-radius:50%;border:1px solid rgba(255,255,255,.35);'
        + 'background:linear-gradient(135deg,#1a5276,#2e86c1);color:#fff;font-size:13px;'
        + 'font-weight:600;cursor:pointer;box-shadow:0 4px 12px rgba(26,82,118,.4);font-family:inherit';
      document.body.appendChild(b);
    }
  }

  function markActive() {
    var path = location.pathname;
    var links = document.querySelectorAll('nav a[href]');
    var exact = null;
    for (var j = 0; j < links.length; j++) {
      var b = links[j];
      if (b.classList.contains('brand')) continue;
      var bh = b.getAttribute('href');
      if (!bh || bh === '#') continue;
      var bt = bh.split('?')[0].split('#')[0];
      if (bt !== '/' && path === bt) { exact = b; break; }
    }
    for (var i = 0; i < links.length; i++) {
      var a = links[i];
      var href = a.getAttribute('href');
      if (!href || href === '#') continue;
      var target = href.split('?')[0].split('#')[0];
      var isActive;
      if (target === '/') isActive = (path === '/');
      else if (exact) isActive = (a === exact);
      else isActive = path === target || path.indexOf(target) === 0;
      if (isActive && !a.classList.contains('brand')) a.classList.add('active');
    }
  }

  function mergeVocab(d) {
    if (!d || !d.zh2en) return;
    if (!VOCAB) VOCAB = { zh2en: Object.create(null), en2zh: Object.create(null) };
    var k;
    for (k in d.zh2en) if (d.zh2en.hasOwnProperty(k)) VOCAB.zh2en[k] = d.zh2en[k];
    for (k in d.en2zh) if (d.en2zh.hasOwnProperty(k)) VOCAB.en2zh[k] = d.en2zh[k];
    // Page-specific labels take priority over the shared vocabulary.
    if (d.pages) {
      var path = location.pathname.replace(/\/$/, '/index.html');
      if (path === '/help') path = '/help/index.html';
      var local = d.pages[path] || d.pages[path + '/index.html'];
      if (local) {
        Object.assign(VOCAB.zh2en, local.zh2en);
        Object.assign(VOCAB.en2zh, local.en2zh);
      }
    }
    apply();
  }

  /* 2026-12-07 perf: one in-flight fetch per URL, shared across duplicate
     script evaluations. Previously every page view sent Date.now()+random
     with cache:'no-store' — a guaranteed 62 KB download (twice on pages that
     evaluate this file twice, e.g. /primers/ and /knowledge/). A stable
     versioned URL + 'no-cache' lets nginx answer 304 when unchanged. */
  function fetchJsonOnce(url) {
    if (!window.fetch) return Promise.resolve(null);
    var cache = window.__pvdbVocabFetch || (window.__pvdbVocabFetch = {});
    if (cache[url]) return cache[url];
    cache[url] = fetch(url, { cache: 'no-cache' })
      .then(function (r) { return r.ok ? r.json() : null; })
      .catch(function () { return null; });
    return cache[url];
  }

  var VOCAB_LOADED = false, VOCAB_LOADING = false;
  function loadVocab() {
    if (VOCAB_LOADED || VOCAB_LOADING) return Promise.resolve();
    VOCAB_LOADING = true;
    return fetchJsonOnce('/data/i18n_vocab.json?v=20261218f')
      .then(function (d) { mergeVocab(d); VOCAB_LOADED = true; VOCAB_LOADING = false; })
      .catch(function () { VOCAB_LOADING = false; });
  }
  function loadModuleVocab() {
    var p = location.pathname;
    var file = null;
    if (p === '/photos' || p === '/photos/' || p === '/photos.html') file = '/data/i18n_photos.json';
    else if (p.indexOf('/genes/chem') === 0 || p === '/chem/' || p === '/chem/index.html') file = '/data/i18n_chem.json';
    else if (p.indexOf('/structures3d/atlas') === 0) file = '/data/i18n_atlas.json';
    if (!file) return;
    fetchJsonOnce(file + '?v=20261207b')
      .then(function (d) { mergeVocab(d); });
  }

  var initialized = false;
  function init() {
    if (initialized) return;
    initialized = true;
    injectToggle();
    apply();
    loadVocab();
    loadModuleVocab();
    setTimeout(apply, 800);
    setTimeout(apply, 2500);
    setTimeout(apply, 5000);
    setTimeout(apply, 10000);
    markActive();
    observePairs();
    window.addEventListener('storage', function(e) {
      if (e.key !== KEY) return;
      memoryLang = null;
      apply();
      document.dispatchEvent(new CustomEvent('pvdb:langchange', {detail:{lang:lang()}}));
    });
  }

  window.PVDB_i18n = {
    init: init, apply: apply, setLang: setLang, lang: lang, t: t,
    localize: localizeTree
  };

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }
})();
