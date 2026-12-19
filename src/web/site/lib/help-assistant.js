/* Plant Virus DB — contextual tool Help assistant (v1, 2026-12-17)
 *
 * Lightweight, deterministic documentation helper for analysis/tool pages.
 * It explains a tool's program, parameters, output formats and example data
 * from /data/analysis_tools.json (with graceful fallback when the schema is
 * unavailable). It does not run analyses, call an LLM, or give diagnostic
 * conclusions. All rendering uses DOM nodes + textContent (no raw HTML).
 */
(function () {
  'use strict';

  if (window.PVDB_help) return;

  var MAX_LEN = 500;
  var SCHEMA_URL = '/data/analysis_tools.json';

  var PATH_ROUTES = [
    { prefix: '/analyze', tool: 'end_to_end' },
    { prefix: '/taxablast', tool: 'taxablast' },
    { prefix: '/tools/evolution', tool: 'evolution' },
    { prefix: '/identify', tool: 'identify' },
    { prefix: '/metabuli', tool: 'identify' },
    { prefix: '/orfann', tool: 'orfann' },
    { prefix: '/tools/sdt', tool: 'sdt' },
    { prefix: '/tools/phylo', tool: 'phylo' },
    { prefix: '/tools/wasm-consensus', tool: 'consensus' },
    { prefix: '/primers', tool: 'primers' },
    { prefix: '/tools/walrus', tool: 'walrus' }
  ];

  var TOOL_ALIASES = {
    'end-to-end': 'end_to_end',
    'endtoend': 'end_to_end',
    'end_to_end': 'end_to_end',
    'all': 'end_to_end',
    'wasm-consensus': 'consensus',
    'wasm_consensus': 'consensus',
    'viralwasm-consensus': 'consensus',
    'taxablast': 'taxablast',
    'virus-classified': 'taxablast',
    'identify': 'identify',
    'metabuli': 'identify',
    'virus-identify': 'identify',
    'orfann': 'orfann',
    'orf': 'orfann',
    'orf-annotation': 'orfann',
    'primers': 'primers',
    'primer': 'primers',
    'primer-design': 'primers',
    'sdt': 'sdt',
    'phylo': 'phylo',
    'phylogeny': 'phylo',
    'walrus': 'walrus',
    'evolution': 'evolution',
    'virus-evolution': 'evolution'
  };

  var FALLBACK_NAMES = {
    end_to_end: 'End-to-end Analysis',
    taxablast: 'Virus Classified (TaxaBLAST)',
    evolution: 'Virus-Evolution',
    identify: 'Virus-Identify',
    orfann: 'ORF & Protein Annotation',
    sdt: 'Sequence Demarcation Tool (SDT)',
    phylo: 'Phylogeny & Synteny',
    consensus: 'Virus Consensus (WASM)',
    primers: 'Detection Primers',
    walrus: 'WALRUS (HyPhY 3)'
  };

  var FALLBACK_NAMES_ZH = {
    end_to_end: '全流程分析',
    taxablast: '序列分类（TaxaBLAST）',
    evolution: '病毒进化分析',
    identify: '病毒鉴定',
    orfann: 'ORF 与蛋白注释',
    sdt: '序列分界工具（SDT）',
    phylo: '进化树与共线性',
    consensus: '共识序列（WASM）',
    primers: '检测引物',
    walrus: 'WALRUS（HyPhY 3）'
  };

  var LAUNCH_PATHS = {
    end_to_end: '/analyze/',
    taxablast: '/taxablast/',
    evolution: '/tools/evolution/',
    identify: '/identify/',
    orfann: '/orfann/',
    sdt: '/tools/sdt/',
    phylo: '/tools/phylo/',
    consensus: '/tools/wasm-consensus/',
    primers: '/primers/',
    walrus: '/tools/walrus/'
  };

  var STOPWORDS = {
    'a': 1, 'an': 1, 'the': 1, 'and': 1, 'or': 1, 'of': 1, 'to': 1, 'in': 1,
    'on': 1, 'for': 1, 'with': 1, 'from': 1, 'by': 1, 'at': 1, 'as': 1,
    'is': 1, 'are': 1, 'was': 1, 'were': 1, 'be': 1, 'been': 1, 'this': 1,
    'that': 1, 'these': 1, 'those': 1, 'it': 1, 'its': 1, 'our': 1, 'your': 1,
    'my': 1, 'me': 1, 'i': 1, 'we': 1, 'you': 1, 'can': 1, 'could': 1,
    'would': 1, 'should': 1, 'will': 1, 'do': 1, 'does': 1, 'did': 1,
    'what': 1, 'which': 1, 'who': 1, 'how': 1, 'when': 1, 'where': 1,
    'why': 1, 'about': 1, 'there': 1, 'their': 1, 'has': 1, 'have': 1,
    'tell': 1, 'please': 1, 'show': 1, 'give': 1, 'get': 1, 'use': 1,
    'using': 1, 'used': 1, 'work': 1, 'works': 1, 'mean': 1, 'means': 1,
    'value': 1, 'values': 1, 'default': 1, 'defaults': 1, 'advanced': 1,
    'program': 1, 'programs': 1, 'tool': 1, 'tools': 1, 'pipeline': 1,
    'parameter': 1, 'parameters': 1, 'param': 1, 'params': 1,
    'option': 1, 'options': 1, 'setting': 1, 'settings': 1,
    'output': 1, 'outputs': 1, 'result': 1, 'results': 1,
    'format': 1, 'formats': 1, 'file': 1, 'files': 1, 'column': 1,
    'columns': 1, 'example': 1, 'examples': 1, 'input': 1, 'inputs': 1,
    'help': 1, 'doc': 1, 'docs': 1, 'wiki': 1, 'tutorial': 1, 'guide': 1,
    'link': 1, 'links': 1, 'error': 1, 'errors': 1, 'failed': 1, 'fail': 1,
    'failure': 1, 'problem': 1, 'limit': 1, 'limits': 1, 'runtime': 1,
    'kind': 1, 'engine': 1, 'overview': 1, 'many': 1, 'much': 1,
    'list': 1, 'explain': 1, 'description': 1, 'describe': 1, 'details': 1,
    'available': 1, 'supported': 1, 'support': 1, 'does': 1, 'using': 1
  };

  var CSS = [
    '#pvdb-help-btn{position:fixed;right:26px;bottom:92px;width:52px;height:52px;border-radius:50%;border:none;',
    'background:linear-gradient(135deg,#134e6f,#2c6e49);color:#fff;font:700 22px/1 -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif;',
    'cursor:pointer;z-index:9000;box-shadow:0 4px 14px rgba(19,78,111,.35);display:flex;align-items:center;justify-content:center;padding:0;',
    'transition:transform .15s,box-shadow .15s}',
    '#pvdb-help-btn:hover{transform:translateY(-2px);box-shadow:0 7px 18px rgba(19,78,111,.42)}',
    '#pvdb-help-btn:focus-visible,#pvdb-help-panel button:focus-visible,#pvdb-help-panel input:focus-visible{outline:2px solid #7fb69a;outline-offset:2px}',
    '#pvdb-help-panel{position:fixed;right:24px;bottom:156px;width:360px;max-width:calc(100vw - 24px);height:480px;',
    'max-height:calc(100vh - 176px);background:#fff;border:1px solid #d6e1e8;border-radius:14px;box-shadow:0 12px 36px rgba(15,45,65,.22);',
    'z-index:9001;display:none;flex-direction:column;overflow:hidden;color:#2c3e50;',
    'font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,"PingFang SC","Microsoft YaHei",sans-serif}',
    '#pvdb-help-panel.open{display:flex}',
    '#pvdb-help-panel .pvh-head{display:flex;align-items:center;gap:8px;padding:11px 14px;',
    'background:linear-gradient(135deg,#134e6f,#2c6e49);color:#fff;font-size:13.5px;font-weight:700;flex:0 0 auto}',
    '#pvdb-help-panel .pvh-title{flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}',
    '#pvdb-help-panel .pvh-close{background:none;border:none;color:#fff;font-size:20px;line-height:1;cursor:pointer;padding:2px 6px;border-radius:6px}',
    '#pvdb-help-panel .pvh-close:hover{background:rgba(255,255,255,.16)}',
    '#pvdb-help-panel .pvh-msgs{flex:1;overflow-y:auto;padding:12px;background:#f4f6f8;display:flex;flex-direction:column;gap:9px;font-size:12.8px;line-height:1.55}',
    '#pvdb-help-panel .pvh-msg{max-width:92%;padding:8px 10px;border-radius:10px;word-wrap:break-word;white-space:normal}',
    '#pvdb-help-panel .pvh-msg.user{align-self:flex-end;background:#134e6f;color:#fff;border-bottom-right-radius:3px}',
    '#pvdb-help-panel .pvh-msg.bot{align-self:flex-start;background:#fff;border:1px solid #dfe8ee;color:#2c3e50;border-bottom-left-radius:3px;box-shadow:0 1px 3px rgba(20,60,90,.05)}',
    '#pvdb-help-panel .pvh-line{margin:0 0 4px}',
    '#pvdb-help-panel .pvh-line:last-child{margin-bottom:0}',
    '#pvdb-help-panel .pvh-bullet{padding-left:10px;position:relative}',
    '#pvdb-help-panel .pvh-bullet::before{content:"\\2022";position:absolute;left:0;color:#2c6e49}',
    '#pvdb-help-panel .pvh-pre{background:#f2f6f9;border:1px solid #e1e9ef;border-radius:6px;padding:6px 8px;margin:4px 0;',
    'font-family:ui-monospace,Consolas,monospace;font-size:11px;line-height:1.45;white-space:pre-wrap;word-break:break-word;color:#1c3a50}',
    '#pvdb-help-panel code{background:#eef4f8;border-radius:3px;padding:0 3px;font-family:ui-monospace,Consolas,monospace;font-size:11.2px}',
    '#pvdb-help-panel .pvh-msg.user code{background:rgba(255,255,255,.18)}',
    '#pvdb-help-panel .pvh-msg a{color:#1f6fa9;text-decoration:underline}',
    '#pvdb-help-panel .pvh-foot{border-top:1px solid #dfe8ee;background:#fff;padding:8px 10px;display:flex;flex-direction:column;gap:5px;flex:0 0 auto}',
    '#pvdb-help-panel .pvh-input-row{display:flex;gap:6px;align-items:center}',
    '#pvdb-help-panel input#pvdb-help-input{flex:1;min-width:0;border:1px solid #cfdae3;border-radius:9px;padding:8px 9px;font:inherit;font-size:12.5px;color:#1c2b36;background:#fff}',
    '#pvdb-help-panel input#pvdb-help-input:focus{outline:2px solid #7fb69a;border-color:#7fb69a}',
    '#pvdb-help-panel #pvdb-help-send{border:none;border-radius:9px;background:#2c6e49;color:#fff;font:inherit;font-size:12.3px;font-weight:700;padding:8px 11px;cursor:pointer;white-space:nowrap}',
    '#pvdb-help-panel #pvdb-help-send:disabled{opacity:.55;cursor:default}',
    '#pvdb-help-panel .pvh-meta{display:flex;justify-content:space-between;gap:8px;font-size:10.5px;color:#6b7c8c}',
    '@media(max-width:480px){#pvdb-help-btn{right:18px;bottom:88px}#pvdb-help-panel{right:12px;bottom:150px;width:calc(100vw - 24px);max-width:calc(100vw - 24px);height:min(480px,calc(100vh - 168px))}}',
    '@media print{#pvdb-help-btn,#pvdb-help-panel{display:none!important}}'
  ].join('\n');

  var state = {
    toolId: '',
    schema: null,
    schemaError: false,
    schemaPromise: null,
    open: false,
    welcomed: false,
    pending: 0,
    nodes: {}
  };

  var api = {
    open: function () {},
    close: function () {},
    ask: function () { return Promise.resolve(null); },
    currentTool: null
  };
  window.PVDB_help = api;

  /* ---------------- small utilities ---------------- */

  function isZh() {
    try {
      var v = localStorage.getItem('pvdb_lang');
      if (v) return v === 'zh';
    } catch (e) {}
    return false;
  }

  function tr(en, zh) {
    if (isZh()) return zh == null ? en : zh;
    return en;
  }

  function pickStr() {
    for (var i = 0; i < arguments.length; i++) {
      var v = arguments[i];
      if (typeof v === 'string' && v.replace(/^\s+|\s+$/g, '') !== '') {
        return v.replace(/^\s+|\s+$/g, '');
      }
      if (typeof v === 'number' && isFinite(v)) return String(v);
    }
    return '';
  }

  function fmtVal(v) {
    if (v === undefined || v === null) return '';
    if (Array.isArray(v)) {
      var parts = [];
      for (var i = 0; i < v.length; i++) {
        var s = fmtVal(v[i]);
        if (s !== '') parts.push(s);
      }
      return parts.join(', ');
    }
    if (typeof v === 'object') return flattenLines(v, 0).replace(/\s+/g, ' ').replace(/^\s+|\s+$/g, '');
    return String(v).replace(/^\s+|\s+$/g, '');
  }

  function flattenLines(v, depth) {
    depth = depth || 0;
    if (v === undefined || v === null) return '';
    if (depth > 6) return '';
    if (typeof v === 'string') return v;
    if (typeof v === 'number' || typeof v === 'boolean') return String(v);
    if (Array.isArray(v)) {
      var out = [];
      for (var i = 0; i < v.length; i++) {
        var s = flattenLines(v[i], depth + 1);
        if (s) out.push(s);
      }
      return out.join('\n');
    }
    if (typeof v === 'object') {
      if (Object.prototype.hasOwnProperty.call(v, 'en') || Object.prototype.hasOwnProperty.call(v, 'zh') ||
          Object.prototype.hasOwnProperty.call(v, 'en-US') || Object.prototype.hasOwnProperty.call(v, 'zh-CN')) {
        return langPick(v);
      }
      var direct = pickStr(v.text, v.line, v.label, v.title);
      if (direct && !v.path && !v.file && !v.name && !v.description) return direct;
      var path = pickStr(v.path, v.file, v.name, v.key, v.filename);
      var desc = '';
      if (v.description != null) desc = langPick(v.description);
      else if (v.desc != null) desc = langPick(v.desc);
      else if (v.note != null) desc = langPick(v.note);
      if (path) return desc ? (path + ' — ' + desc) : path;
      var keys = Object.keys(v);
      var lines = [];
      for (var k = 0; k < keys.length; k++) {
        var key = keys[k];
        var val = v[key];
        if (val && typeof val === 'object') {
          var sub = flattenLines(val, depth + 1);
          lines.push(sub ? (key + ':\n' + sub) : key);
        } else {
          var sv = fmtVal(val);
          lines.push(sv ? (key + ' — ' + sv) : key);
        }
      }
      return lines.join('\n');
    }
    return '';
  }

  function langPick(v, zhMode) {
    if (v && typeof v === 'object' && !Array.isArray(v)) {
      var en = pickStr(v.en, v['en-US'], v.en_US, v.name_en, v.title_en);
      var zh = pickStr(v.zh, v['zh-CN'], v.zh_CN, v.cn, v.name_zh, v.title_zh);
      if (en || zh) {
        var useZh = zhMode === undefined ? isZh() : !!zhMode;
        return useZh ? (zh || en) : (en || zh);
      }
    }
    return flattenLines(v, 0);
  }

  function toPair(v, zhAlt) {
    var en = '', zh = '';
    if (v && typeof v === 'object' && !Array.isArray(v)) {
      en = pickStr(v.en, v['en-US'], v.en_US, v.name_en, v.title_en);
      zh = pickStr(v.zh, v['zh-CN'], v.zh_CN, v.cn, v.name_zh, v.title_zh);
      if (!zh) zh = pickStr(zhAlt);
      if (!en && !zh && (Object.prototype.hasOwnProperty.call(v, 'en') ||
          Object.prototype.hasOwnProperty.call(v, 'zh') ||
          Object.prototype.hasOwnProperty.call(v, 'en-US') ||
          Object.prototype.hasOwnProperty.call(v, 'zh-CN'))) {
        en = '';
        zh = '';
      } else if (!en && !zh) {
        var f = flattenLines(v, 0);
        en = f;
        zh = f;
      }
    } else if (Array.isArray(v)) {
      var f2 = flattenLines(v, 0);
      en = f2;
      zh = f2;
    } else {
      en = fmtVal(v);
      zh = pickStr(zhAlt) || en;
    }
    if (!en) en = zh;
    if (!zh) zh = en;
    return { en: en, zh: zh };
  }

  function pairText(pair) {
    if (!pair) return '';
    return isZh() ? (pair.zh || pair.en || '') : (pair.en || pair.zh || '');
  }

  function normId(s) {
    return String(s == null ? '' : s).replace(/^\s+|\s+$/g, '').toLowerCase().replace(/\s+/g, '_');
  }

  function resolveAlias(id) {
    var n = normId(id);
    return TOOL_ALIASES[n] || n;
  }

  function safeHref(href) {
    var h = pickStr(href);
    if (!h) return '';
    if (/[\s\\]/.test(h)) return '';
    if (/^\/(?!\/)/.test(h)) return h;
    if (/^https:\/\//i.test(h)) return h;
    return '';
  }

  function anchorId(tool) {
    var id = pickStr(tool && tool.id, state.toolId);
    return encodeURIComponent(id);
  }

  function truncate(s, n) {
    s = String(s == null ? '' : s);
    if (s.length <= n) return s;
    return s.slice(0, Math.max(0, n - 1)) + '…';
  }

  function readLocal(key) {
    try { return pickStr(localStorage.getItem(key)); } catch (e) { return ''; }
  }

  /* ---------------- activation / tool resolution ---------------- */

  function cleanPath(p) {
    p = String(p || '/');
    if (p.length > 1) p = p.replace(/\/+$/, '');
    return p || '/';
  }

  function pathIs(path, route) {
    return path === route || path.indexOf(route + '/') === 0;
  }

  function analyzeToolOverride() {
    var t = '';
    if (typeof window.PVDB_analyze_tool === 'string') t = pickStr(window.PVDB_analyze_tool);
    if (!t) t = readLocal('pvdb_analyze_tool');
    return t;
  }

  function toolFromPath() {
    var p = cleanPath((typeof location !== 'undefined' && location.pathname) || '/');
    for (var i = 0; i < PATH_ROUTES.length; i++) {
      if (pathIs(p, PATH_ROUTES[i].prefix)) {
        if (PATH_ROUTES[i].tool === 'end_to_end') {
          return analyzeToolOverride() || 'end_to_end';
        }
        return PATH_ROUTES[i].tool;
      }
    }
    return '';
  }

  function readMetaTool() {
    try {
      var m = document.querySelector && document.querySelector('meta[name="pvdb-tool"]');
      return m ? pickStr(m.getAttribute('content')) : '';
    } catch (e) { return ''; }
  }

  function readDatasetTool() {
    try {
      var root = document.documentElement;
      return root && root.dataset ? pickStr(root.dataset.pvdbTool) : '';
    } catch (e) { return ''; }
  }

  function initialActivation() {
    var metaTool = readMetaTool();
    var dsTool = readDatasetTool();
    var winTool = pickStr(window.PVDB_TOOL_ID);
    var pathTool = toolFromPath();
    var active = !!(metaTool || dsTool || pathTool);
    if (!active) return { active: false, tool: '' };
    var p = cleanPath((typeof location !== 'undefined' && location.pathname) || '/');
    var analyzeOverride = pathIs(p, '/analyze') ? analyzeToolOverride() : '';
    var chosen = analyzeOverride || metaTool || winTool || dsTool || pathTool || 'end_to_end';
    return { active: true, tool: resolveAlias(chosen) };
  }

  /* ---------------- schema normalization ---------------- */

  function normalizeParams(rawTool) {
    var raw = rawTool.params;
    if (raw == null) raw = rawTool.parameters;
    var items = [];
    if (Array.isArray(raw)) {
      items = raw.slice();
    } else if (raw && typeof raw === 'object') {
      var keys = Object.keys(raw);
      for (var i = 0; i < keys.length; i++) {
        var k = keys[i];
        var v = raw[k];
        if (v && typeof v === 'object' && !Array.isArray(v)) {
          var copy = {};
          var vk = Object.keys(v);
          for (var j = 0; j < vk.length; j++) copy[vk[j]] = v[vk[j]];
          if (!copy.key && !copy.name && !copy.id) copy.key = k;
          items.push(copy);
        } else {
          items.push({ key: k, 'default': v });
        }
      }
    }
    var out = [];
    for (var n = 0; n < items.length; n++) {
      var item = items[n];
      var p = null;
      if (item && typeof item === 'object') p = item;
      else if (typeof item === 'string') p = { key: item };
      if (!p) continue;
      var key = pickStr(p.key, p.name, p.id, p.param, p.slug, p.flag);
      if (!key) continue;

      var labelRaw = p.label != null ? p.label : p.title;
      var label = toPair(labelRaw != null ? labelRaw : pickStr(p.label_en, key),
        pickStr(p.label_zh, p.labelZh, p.zh_label, p.label_en, key));
      if (!label.en) { label.en = key; label.zh = pickStr(p.label_zh, key, key); }

      var helpRaw = null;
      if (p.help != null) helpRaw = p.help;
      else if (p.description != null) helpRaw = p.description;
      else if (p.desc != null) helpRaw = p.desc;
      else if (p.tooltip != null) helpRaw = p.tooltip;
      else if (p.note != null) helpRaw = p.note;
      else if (p.hint != null) helpRaw = p.hint;
      if (helpRaw && typeof helpRaw === 'object' && !Array.isArray(helpRaw)) {
        helpRaw = {
          en: pickStr(helpRaw.en, helpRaw['en-US'], helpRaw.en_US, helpRaw.text),
          zh: pickStr(helpRaw.zh, helpRaw['zh-CN'], helpRaw.zh_CN, helpRaw.cn, helpRaw.text)
        };
      }
      var help = toPair(helpRaw != null ? helpRaw : '', pickStr(p.help_zh, p.helpZh, p.description_zh, p.desc_zh));

      var def = p['default'];
      if (def === undefined) def = p.default_value;
      if (def === undefined) def = p.defaultValue;
      if (def === undefined) def = p.initial;
      var defText = fmtVal(def);

      var options = p.options;
      if (options === undefined) options = p.choices;
      if (options === undefined) options = p['enum'];
      if (options === undefined) options = p.allowed_values;
      if (options === undefined) options = p.allowed;
      var optionInfo = [];
      function addOption(opt) {
        var val = '', lab = '';
        if (opt && typeof opt === 'object' && !Array.isArray(opt)) {
          val = pickStr(opt.value, opt.key, opt.id, opt.name);
          var labRaw = opt.label != null ? opt.label : (opt.text != null ? opt.text : val);
          lab = langPick(labRaw);
          if (!val) val = pickStr(lab, fmtVal(opt));
          if (!lab) lab = val;
        } else {
          val = fmtVal(opt);
          lab = val;
        }
        if (val !== '') optionInfo.push({ value: val, label: lab || val });
      }
      if (Array.isArray(options)) {
        for (var o = 0; o < options.length; o++) addOption(options[o]);
      } else if (options && typeof options === 'object') {
        if (Array.isArray(options.values)) {
          for (var ov = 0; ov < options.values.length; ov++) addOption(options.values[ov]);
        } else {
          var okeys = Object.keys(options);
          for (var ok = 0; ok < okeys.length; ok++) addOption(okeys[ok]);
        }
      } else if (options !== undefined && options !== null && fmtVal(options)) {
        addOption(options);
      }
      var optionValues = [];
      var optionDisplay = [];
      var optionsLower = [];
      for (var oi = 0; oi < optionInfo.length; oi++) {
        var oval = optionInfo[oi].value;
        optionValues.push(oval);
        optionsLower.push(oval.toLowerCase());
        if (oi < 8) optionDisplay.push(oval);
      }
      var optionsText = optionDisplay.join(', ');
      if (optionInfo.length > 8) optionsText += ', …';

      var rangeText = '';
      if (p.range !== undefined && p.range !== null) rangeText = fmtVal(p.range);
      if (!rangeText && p.range_text) rangeText = fmtVal(p.range_text);
      if (!rangeText && p.limits) rangeText = fmtVal(p.limits);
      var unit = fmtVal(p.unit);
      if (!rangeText && p.min !== undefined && p.min !== null && p.max !== undefined && p.max !== null) {
        rangeText = fmtVal(p.min) + '–' + fmtVal(p.max) + (unit ? ' ' + unit : '');
      }
      if (!rangeText && p.min !== undefined && p.min !== null) {
        rangeText = '≥ ' + fmtVal(p.min) + (unit ? ' ' + unit : '');
      }
      if (!rangeText && p.max !== undefined && p.max !== null) {
        rangeText = '≤ ' + fmtVal(p.max) + (unit ? ' ' + unit : '');
      }
      var rangeOptions = rangeText || optionsText || fmtVal(p.type);
      if (rangeText && optionsText && rangeText.indexOf(optionsText) === -1) {
        rangeOptions = rangeText + ' · ' + optionsText;
      }

      var adv = p.advanced === true || p.advanced === 1 || p.advanced === 'true' ||
        p.is_advanced === true || p.isAdvanced === true;

      out.push({
        key: key,
        label: label,
        help: help,
        defaultText: defText,
        rangeText: rangeOptions,
        advanced: adv,
        optionsLower: optionsLower
      });
    }
    return out;
  }

  function outputDescPair(x) {
    var pairs = [['description', 'description_zh'], ['desc', 'desc_zh'], ['note', 'note_zh'], ['help', 'help_zh']];
    for (var i = 0; i < pairs.length; i++) {
      var f = pairs[i][0];
      var zf = pairs[i][1];
      if (x[f] != null || x[zf] != null) {
        var en = x[f] != null ? langPick(x[f], false) : langPick(x[zf], false);
        var zh = x[zf] != null ? langPick(x[zf], true) : langPick(x[f], true);
        if (!en) en = zh;
        if (!zh) zh = en;
        return { en: en, zh: zh };
      }
    }
    return { en: '', zh: '' };
  }

  function normalizeOutputs(rawTool) {
    var raw = rawTool.outputs;
    if (raw == null) raw = rawTool.output_files;
    if (raw == null) raw = rawTool.files;
    if (raw == null) raw = rawTool.result_files;
    var out = [];
    function addItem(x) {
      if (x === undefined || x === null) return;
      if (typeof x === 'string') {
        var s = x.replace(/^\s+|\s+$/g, '');
        if (s) out.push({ text: s, textZh: s });
        return;
      }
      if (typeof x === 'object') {
        var path = pickStr(x.path, x.file, x.name, x.key, x.filename, x.output);
        var dp = outputDescPair(x);
        if (path) {
          out.push({
            text: dp.en ? (path + ' — ' + dp.en) : path,
            textZh: dp.zh ? (path + ' — ' + dp.zh) : path
          });
        } else {
          var f = flattenLines(x, 0);
          if (f) out.push({ text: f, textZh: f });
        }
        return;
      }
      var sv = fmtVal(x);
      if (sv) out.push({ text: sv, textZh: sv });
    }
    if (Array.isArray(raw)) {
      for (var i = 0; i < raw.length; i++) addItem(raw[i]);
    } else if (raw && typeof raw === 'object') {
      if (pickStr(raw.path, raw.file, raw.name, raw.filename)) addItem(raw);
      else {
        var keys = Object.keys(raw);
        for (var k = 0; k < keys.length; k++) {
          var key = keys[k];
          var val = raw[key];
          if (val && typeof val === 'object') {
            var f = flattenLines(val, 0);
            out.push({ text: f ? (key + ' — ' + f) : key, textZh: f ? (key + ' — ' + f) : key });
          } else {
            var sv = fmtVal(val);
            out.push({ text: sv ? (key + ' — ' + sv) : key, textZh: sv ? (key + ' — ' + sv) : key });
          }
        }
      }
    } else if (typeof raw === 'string') {
      var lines = raw.split(/\r?\n/);
      for (var l = 0; l < lines.length; l++) {
        if (lines[l].replace(/\s+/g, '') !== '') {
          var lineText = lines[l].replace(/^\s+|\s+$/g, '');
          out.push({ text: lineText, textZh: lineText });
        }
      }
    }
    return out;
  }

  function normalizeTool(raw) {
    if (!raw || typeof raw !== 'object') return null;
    var id = resolveAlias(pickStr(raw.id, raw.tool_id, raw.slug, raw.tool, raw.name));
    if (!id) return null;
    var nameRaw = raw.name;
    if (nameRaw == null) nameRaw = raw.title;
    if (nameRaw == null) nameRaw = raw.name_en || raw.title_en || '';
    var name = toPair(nameRaw, pickStr(raw.name_zh, raw.nameZh, raw.title_zh, raw.zh_name));
    if (!name.en && raw.name_en) name.en = pickStr(raw.name_en);
    if (!name.zh && raw.name_zh) name.zh = pickStr(raw.name_zh);
    if (!name.en) name.en = pickStr(id);
    if (!name.zh) name.zh = name.en;

    var taglineRaw = raw.tagline;
    if (taglineRaw == null) taglineRaw = raw.description;
    if (taglineRaw == null) taglineRaw = raw.desc;
    if (taglineRaw == null) taglineRaw = raw.summary;
    if (taglineRaw == null) taglineRaw = raw.tag_line;
    if (taglineRaw == null) taglineRaw = raw.subtitle;
    var tagline = toPair(taglineRaw != null ? taglineRaw : '',
      pickStr(raw.tagline_zh, raw.description_zh, raw.desc_zh, raw.summary_zh, raw.subtitle_zh));

    var kindRaw = raw.kind;
    if (kindRaw == null) kindRaw = raw.category;
    if (kindRaw == null) kindRaw = raw.type;
    if (kindRaw == null) kindRaw = raw.group;
    if (kindRaw == null) kindRaw = raw.mode;
    var kind = toPair(kindRaw != null ? kindRaw : '', pickStr(raw.kind_zh, raw.category_zh, raw.type_zh));

    var runtimeRaw = raw.runtime_note;
    if (runtimeRaw == null) runtimeRaw = raw.runtime_notes;
    if (runtimeRaw == null) runtimeRaw = raw.runtime;
    if (runtimeRaw == null) runtimeRaw = raw.estimated_time;
    if (runtimeRaw == null) runtimeRaw = raw.estimate;
    if (runtimeRaw == null) runtimeRaw = raw.etime;
    var runtimeNote = toPair(runtimeRaw != null ? runtimeRaw : '',
      pickStr(raw.runtime_note_zh, raw.runtime_zh, raw.estimated_time_zh));

    var helpUrl = pickStr(raw.help_url, raw.help, raw.docs_url, raw.docs, raw.documentation_url, raw.guide_url);
    if (!safeHref(helpUrl)) helpUrl = '';
    var launchUrl = pickStr(raw.launch_url, raw.url, raw.app_url, raw.route, raw.href);
    if (!safeHref(launchUrl)) launchUrl = '';
    if (!launchUrl) launchUrl = LAUNCH_PATHS[id] || '';

    var ex = (raw.examples && typeof raw.examples === 'object' && !Array.isArray(raw.examples)) ? raw.examples : {};
    var exampleInput = pickStr(
      raw.example_input_url, raw.example_input, raw.example_in, raw.input_example_url,
      ex.input_url, ex.input, ex.input_example_url
    );
    var exampleOutput = pickStr(
      raw.example_output_url, raw.example_output, raw.example_out, raw.output_example_url,
      ex.output_url, ex.output, ex.output_example_url
    );

    var treeRaw = raw.output_tree;
    if (treeRaw == null) treeRaw = raw.outputs_tree;
    if (treeRaw == null) treeRaw = raw.output_tree_text;
    if (treeRaw == null) treeRaw = raw.tree;
    var outputTree = flattenLines(treeRaw != null ? treeRaw : '', 0);

    var inputRaw = null;
    if (raw.input_note != null) inputRaw = raw.input_note;
    else if (raw.input_types != null) inputRaw = raw.input_types;
    else if (raw.input_type != null) inputRaw = raw.input_type;
    else if (raw.limits != null) inputRaw = raw.limits;
    else if (raw.constraints != null) inputRaw = raw.constraints;
    else if (raw.max_input != null) inputRaw = raw.max_input;
    else if (raw.input_limit != null) inputRaw = raw.input_limit;
    else if (raw.accept != null) inputRaw = raw.accept;
    else if (raw.inputs != null) inputRaw = raw.inputs;
    var inputNote = '';
    if (Array.isArray(inputRaw)) {
      var inParts = [];
      for (var ii = 0; ii < inputRaw.length; ii++) {
        var part = fmtVal(inputRaw[ii]);
        if (part) inParts.push(part);
      }
      inputNote = inParts.join(', ');
    } else if (inputRaw != null) {
      inputNote = langPick(inputRaw);
    }
    if (typeof inputNote === 'string') inputNote = inputNote.replace(/\s+/g, ' ').replace(/^\s+|\s+$/g, '');

    var aliases = [];
    var rawAliases = raw.aliases != null ? raw.aliases : raw.alias;
    if (Array.isArray(rawAliases)) {
      for (var a = 0; a < rawAliases.length; a++) {
        if (typeof rawAliases[a] === 'string') aliases.push(resolveAlias(rawAliases[a]));
      }
    } else if (typeof rawAliases === 'string') {
      aliases.push(resolveAlias(rawAliases));
    }

    return {
      id: id,
      name: name,
      tagline: tagline,
      kind: kind,
      runtimeNote: runtimeNote,
      helpUrl: helpUrl,
      launchUrl: launchUrl,
      params: normalizeParams(raw),
      outputs: normalizeOutputs(raw),
      outputTree: outputTree,
      exampleInput: exampleInput,
      exampleOutput: exampleOutput,
      inputNote: inputNote,
      aliases: aliases,
      raw: raw
    };
  }

  function normalizeSchema(raw) {
    var arr = [];
    if (Array.isArray(raw)) {
      arr = raw;
    } else if (raw && typeof raw === 'object') {
      if (Array.isArray(raw.tools)) {
        arr = raw.tools;
      } else if (raw.tools && typeof raw.tools === 'object') {
        var keys = Object.keys(raw.tools);
        for (var i = 0; i < keys.length; i++) {
          var k = keys[i];
          var v = raw.tools[k];
          if (v && typeof v === 'object' && !Array.isArray(v) && !v.id) {
            var copy = {};
            var vk = Object.keys(v);
            for (var j = 0; j < vk.length; j++) copy[vk[j]] = v[vk[j]];
            copy.id = k;
            arr.push(copy);
          } else {
            arr.push(v);
          }
        }
      } else if (raw.id) {
        arr = [raw];
      }
    }
    var tools = [];
    for (var t = 0; t < arr.length; t++) {
      var nt = normalizeTool(arr[t]);
      if (nt) tools.push(nt);
    }
    return { raw: raw, tools: tools };
  }

  function loadSchema() {
    if (state.schemaPromise) return state.schemaPromise;
    if (typeof fetch !== 'function') {
      state.schema = { raw: null, tools: [] };
      state.schemaError = true;
      state.schemaPromise = Promise.resolve(state.schema);
      return state.schemaPromise;
    }
    state.schemaPromise = fetch(SCHEMA_URL, { headers: { Accept: 'application/json' } })
      .then(function (res) {
        if (!res || !res.ok) throw new Error('HTTP ' + (res ? res.status : 'error'));
        return res.json();
      })
      .then(function (data) {
        state.schema = normalizeSchema(data);
        state.schemaError = false;
        updateHeader();
        return state.schema;
      })
      .catch(function () {
        state.schema = { raw: null, tools: [] };
        state.schemaError = true;
        updateHeader();
        return state.schema;
      });
    return state.schemaPromise;
  }

  function schemaReady() {
    return !state.schemaError && !!(state.schema && state.schema.tools && state.schema.tools.length);
  }

  function findTool(id) {
    if (!id || !state.schema || !state.schema.tools) return null;
    var target = resolveAlias(id);
    var tools = state.schema.tools;
    for (var i = 0; i < tools.length; i++) {
      if (tools[i].id === target) return tools[i];
    }
    for (var j = 0; j < tools.length; j++) {
      var al = tools[j].aliases || [];
      for (var k = 0; k < al.length; k++) {
        if (al[k] === target) return tools[j];
      }
    }
    return null;
  }

  function fallbackTool(id) {
    var key = resolveAlias(id) || 'end_to_end';
    var en = FALLBACK_NAMES[key] || key.replace(/_/g, ' ');
    var zh = FALLBACK_NAMES_ZH[key] || en;
    return {
      id: key,
      name: { en: en, zh: zh },
      tagline: { en: '', zh: '' },
      kind: { en: '', zh: '' },
      runtimeNote: { en: '', zh: '' },
      helpUrl: '',
      launchUrl: LAUNCH_PATHS[key] || '',
      params: [],
      outputs: [],
      outputTree: '',
      exampleInput: '',
      exampleOutput: '',
      inputNote: '',
      aliases: [],
      _fallback: true,
      raw: {}
    };
  }

  function activeTool() {
    var found = findTool(state.toolId);
    if (found) return found;
    return fallbackTool(state.toolId);
  }

  function toolName(tool) {
    return pairText(tool && tool.name) || pickStr(tool && tool.id, state.toolId);
  }

  /* ---------------- formatting helpers ---------------- */

  function docsBlock(tool, keys) {
    keys = keys || ['help', 'wiki', 'outputs', 'examples'];
    var id = anchorId(tool);
    var map = {
      help: '[' + tr('Tool guide', '工具指南') + '](' + (safeHref(tool.helpUrl) || '/help/') + ')',
      wiki: '[' + tr('Parameter Wiki', '参数百科') + '](/help/parameter-wiki.html#' + id + ')',
      outputs: '[' + tr('Output Formats', '输出格式') + '](/help/output-formats.html#' + id + ')',
      examples: '[' + tr('Worked examples', '示例输出') + '](/examples/)',
      api: '[' + tr('API & Tools', 'API 与工具') + '](/help/api-tools.html)',
      helpcenter: '[' + tr('Help Center', '帮助中心') + '](/help/)',
      methods: '[' + tr('Methods', '方法') + '](/help/#methods)'
    };
    var parts = [];
    for (var i = 0; i < keys.length; i++) {
      if (map[keys[i]]) parts.push(map[keys[i]]);
    }
    return { type: 'p', text: tr('Docs: ', '文档：') + parts.join(' · ') };
  }

  function formatUrlValue(v) {
    if (!v) return tr('not listed in the documentation index', '文档索引中未列出');
    var href = safeHref(v);
    if (href) {
      var label = tr('Open link', '打开链接');
      return '[' + label + '](' + href + ') (`' + String(v).replace(/`/g, '') + '`)';
    }
    return '`' + String(v).replace(/`/g, '') + '`';
  }

  function formatOutputText(text) {
    return String(text == null ? '' : text).replace(/^\s+|\s+$/g, '');
  }

  function paramLabel(p) {
    return pairText(p.label) || p.key;
  }

  function paramHelp(p) {
    return pairText(p.help);
  }

  /* ---------------- query understanding ---------------- */

  function isGreeting(ql) {
    return /^(hi|hello|hey|你好|您好|嗨|哈喽)( there)?[!！。.，,~～?？\s]*$/.test(ql) ||
      /^(hi|hello|hey)[,，!！\s]+(there|你好)[!！。.~～\s]*$/.test(ql);
  }

  function queryTokens(ql) {
    var raw = String(ql || '').toLowerCase().replace(/[^a-z0-9_\-\u4e00-\u9fff]+/g, ' ').split(/\s+/);
    var out = [];
    function add(tok) {
      if (!tok) return;
      if (out.indexOf(tok) !== -1) return;
      out.push(tok);
    }
    for (var i = 0; i < raw.length; i++) {
      var w = raw[i].replace(/^[_\-]+|[_\-]+$/g, '');
      if (!w) continue;
      if (/^[a-z0-9_\-]+$/.test(w)) {
        if (w.length < 2 || STOPWORDS[w]) continue;
        add(w);
        if (/[_\-]/.test(w)) {
          var parts = w.split(/[_\-]+/);
          for (var p = 0; p < parts.length; p++) {
            if (parts[p].length >= 2 && !STOPWORDS[parts[p]]) add(parts[p]);
          }
        }
      } else if (/[\u4e00-\u9fff]/.test(w) && w.length >= 2) {
        if (!/^(参数|选项|设置|输出|结果|示例|例子|样例|程序|流程|帮助|文档|教程|默认|工具|是什么|做什么|怎么|如何|为什么|没有|失败|报错|限制|输入|变量|配置)$/.test(w)) {
          add(w);
        }
      }
    }
    return out;
  }

  function matchParams(tool, ql) {
    if (!tool || !tool.params || !tool.params.length) return [];
    var tokens = queryTokens(ql);
    var exact = [];
    for (var e = 0; e < tool.params.length; e++) {
      var ek = String(tool.params[e].key || '').toLowerCase();
      if (ek.length >= 2 && (ql === ek || boundaryHas(ql, ek))) exact.push(tool.params[e]);
    }
    if (exact.length) return exact;
    var out = [];
    for (var i = 0; i < tool.params.length; i++) {
      var p = tool.params[i];
      var keyLower = String(p.key || '').toLowerCase();
      var labelEn = String(p.label && p.label.en || '').toLowerCase();
      var labelZh = String(p.label && p.label.zh || '').toLowerCase();
      var hay = keyLower + ' ' + labelEn + ' ' + labelZh;
      var hit = false;
      for (var t = 0; t < tokens.length; t++) {
        var tok = tokens[t];
        if (!tok) continue;
        if (hay.indexOf(tok) !== -1) { hit = true; break; }
        if (keyLower.length >= 3 && tok.indexOf(keyLower) !== -1) { hit = true; break; }
        if (p.optionsLower && p.optionsLower.length) {
          for (var o = 0; o < p.optionsLower.length; o++) {
            if (p.optionsLower[o] === tok) { hit = true; break; }
          }
          if (hit) break;
        }
      }
      if (!hit && labelZh.length >= 2 && ql.indexOf(labelZh) !== -1) hit = true;
      if (!hit && keyLower.length >= 3 && ql.indexOf(keyLower) !== -1) hit = true;
      if (hit) out.push(p);
    }
    return out;
  }

  function boundaryHas(ql, needle) {
    var idx = ql.indexOf(needle);
    if (idx === -1) return false;
    var before = idx === 0 ? '' : ql.charAt(idx - 1);
    var after = idx + needle.length >= ql.length ? '' : ql.charAt(idx + needle.length);
    return !/[a-z0-9_]/.test(before) && !/[a-z0-9_]/.test(after);
  }

  function findNamedTool(ql) {
    var tools = (state.schema && state.schema.tools) || [];
    var best = null;
    for (var i = 0; i < tools.length; i++) {
      var t = tools[i];
      var aliasKeys = [];
      for (var ak in TOOL_ALIASES) {
        if (Object.prototype.hasOwnProperty.call(TOOL_ALIASES, ak) &&
            TOOL_ALIASES[ak] === t.id && ak.length >= 4) {
          aliasKeys.push(ak);
        }
      }
      var ids = [t.id].concat(t.aliases || []).concat(aliasKeys);
      for (var j = 0; j < ids.length; j++) {
        var id = String(ids[j] || '').toLowerCase();
        if (id.length >= 3 && boundaryHas(ql, id)) {
          if (!best || id.length > best.len) best = { tool: t, len: id.length };
        }
      }
      var names = [t.name && t.name.en, t.name && t.name.zh];
      for (var n = 0; n < names.length; n++) {
        var nm = String(names[n] || '').toLowerCase();
        if (nm.length >= 4 && ql.indexOf(nm) !== -1) {
          if (!best || nm.length > best.len) best = { tool: t, len: nm.length };
        }
        var base = nm.replace(/\s*[（(][^）)]*[）)]\s*$/, '').replace(/^\s+|\s+$/g, '');
        if (base.length >= 4 && ql.indexOf(base) !== -1) {
          if (!best || base.length > best.len) best = { tool: t, len: base.length };
        }
      }
    }
    return best;
  }

  function looksLikeToolName(tool, ql) {
    if (!tool) return false;
    var id = String(tool.id || '').toLowerCase();
    var en = String(tool.name && tool.name.en || '').toLowerCase();
    var zh = String(tool.name && tool.name.zh || '').toLowerCase();
    var q = ql.replace(/^\s+|\s+$/g, '');
    if (q === id || q === en || q === zh) return true;
    if (id.length >= 3 && boundaryHas(ql, id)) return true;
    if (en.length >= 4 && ql.indexOf(en) !== -1) return true;
    if (zh.length >= 2 && ql.indexOf(zh) !== -1) return true;
    return false;
  }

  function detectIntent(ql) {
    if (/(error|fail|failed|failure|not working|why no|no result|problem|timeout|too large|超时|失败|报错|出错|没结果|没有结果|为什么|为啥|无法|不能|用不了|卡住|太大)/.test(ql)) {
      return 'error';
    }
    if (/(output|outputs|result|results|format|formats|column|columns|file|files|zip|download|输出|结果|格式|列|文件|下载|产物)/.test(ql)) {
      return 'output';
    }
    if (/(\bhelp\b|docs?|wiki|tutorial|guide|文档|教程|帮助)/.test(ql)) {
      return 'help';
    }
    if (/(program|programs|pipeline|what does|what is|what's|how does|overview|about|tool|kind|runtime|engine|流程|程序|做什么|是什么|介绍|什么工具|引擎|原理)/.test(ql)) {
      return 'program';
    }
    if (/(example|examples|sample|demo|示例|例子|样例|示例数据|输入示例|示例输入|输入|input)/.test(ql)) {
      return 'example';
    }
    if (/(parameter|parameters|param|params|option|options|setting|settings|default|defaults|参数|选项|设置|默认)/.test(ql)) {
      return 'parameters';
    }
    if (/(how|link|links|怎么用|用法|使用|链接)/.test(ql)) {
      return 'help';
    }
    return '';
  }

  /* ---------------- answer builders ---------------- */

  function greetingBlocks(tool) {
    var name = toolName(tool);
    return [
      {
        type: 'p',
        text: tr(
          'Hi — I can explain this tool\'s program, parameters, output formats and example data from the PVDB documentation. I do not run analyses or give diagnostic conclusions.',
          '你好——我可以根据 PVDB 文档解释本工具的程序、参数、输出格式和示例数据。我不执行分析，也不给出诊断结论。'
        )
      },
      {
        type: 'p',
        text: tr(
          'Try: program · parameters · outputs · example · help',
          '可问：程序 · 参数 · 输出 · 示例 · 帮助'
        )
      },
      docsBlock(tool, ['help', 'wiki'])
    ];
  }

  function welcomeBlocks(tool) {
    return [
      {
        type: 'p',
        text: tr(
          'Hi — I can explain this tool\'s program, parameters, output formats and example data from the PVDB documentation. I do not run analyses or give diagnostic conclusions.',
          '你好——我可以根据 PVDB 文档解释本工具的程序、参数、输出格式和示例数据。我不执行分析，也不给出诊断结论。'
        )
      },
      {
        type: 'p',
        text: tr(
          'Try: program · parameters · outputs · example · help',
          '可问：程序 · 参数 · 输出 · 示例 · 帮助'
        )
      },
      docsBlock(tool, ['help', 'wiki'])
    ];
  }

  function schemaUnavailableBlocks(tool) {
    var name = toolName(tool);
    return [
      {
        type: 'p',
        text: tr(
          'The tool documentation index (' + SCHEMA_URL + ') is unavailable right now, so parameter and output metadata cannot be loaded.',
          '工具文档索引（' + SCHEMA_URL + '）当前不可用，无法加载参数与输出元数据。'
        )
      },
      { type: 'p', text: tr('Active tool: ', '当前工具：') + name },
      docsBlock(tool, ['help', 'wiki', 'outputs', 'examples'])
    ];
  }

  function paramMatchBlocks(tool, matches) {
    var name = toolName(tool);
    var blocks = [{
      type: 'p',
      text: '**' + name + '** — ' + tr('matching parameters', '匹配的参数') + ' (' + matches.length + '):'
    }];
    var items = [];
    var limit = Math.min(matches.length, 6);
    for (var i = 0; i < limit; i++) {
      var p = matches[i];
      var line = '**' + paramLabel(p) + '** (`' + p.key + '`) — ' +
        tr('Default', '默认') + ': ' + (p.defaultText !== '' ? '`' + p.defaultText + '`' : '—') + ' · ' +
        tr('Range/Options', '范围/选项') + ': ' + (p.rangeText || '—');
      if (p.advanced) line += ' · ' + tr('Advanced', '高级');
      var help = paramHelp(p);
      if (help) line += ' — ' + help;
      items.push(line);
    }
    blocks.push({ type: 'bullets', items: items });
    if (matches.length > limit) {
      blocks.push({
        type: 'p',
        text: tr('Showing ' + limit + ' of ' + matches.length + ' matches; see the Parameter Wiki for all.',
          '仅显示 ' + matches.length + ' 个匹配中的 ' + limit + ' 个；完整列表见参数百科。')
      });
    }
    blocks.push(docsBlock(tool, ['wiki', 'help']));
    return blocks;
  }

  function parameterListBlocks(tool) {
    var name = toolName(tool);
    var params = tool.params || [];
    if (!params.length) {
      return [
        {
          type: 'p',
          text: '**' + name + '** — ' + tr(
            'no parameter metadata is listed in the documentation index yet. Open the Parameter Wiki and tool guide for details.',
            '文档索引中暂未列出参数元数据。请打开参数百科和工具指南查看详情。'
          )
        },
        docsBlock(tool, ['wiki', 'help'])
      ];
    }
    var blocks = [{
      type: 'p',
      text: '**' + name + '** — ' + tr('parameters', '参数') + ' (' + params.length + '):'
    }];
    var items = [];
    var limit = Math.min(params.length, 12);
    for (var i = 0; i < limit; i++) {
      var p = params[i];
      var line = '**' + paramLabel(p) + '** (`' + p.key + '`) — ' +
        tr('Default', '默认') + ': ' + (p.defaultText !== '' ? '`' + p.defaultText + '`' : '—');
      if (p.advanced) line += ' · ' + tr('Advanced', '高级');
      items.push(line);
    }
    blocks.push({ type: 'bullets', items: items });
    if (params.length > limit) {
      blocks.push({
        type: 'p',
        text: tr('…and ' + (params.length - limit) + ' more in the Parameter Wiki.',
          '…其余 ' + (params.length - limit) + ' 个见参数百科。')
      });
    }
    blocks.push({
      type: 'p',
      text: tr('Ask with a parameter name to see its range, options and help.', '输入参数名可查看其范围、选项与说明。')
    });
    blocks.push(docsBlock(tool, ['wiki', 'help']));
    return blocks;
  }

  function programBlocks(tool) {
    var name = toolName(tool);
    var blocks = [{ type: 'p', text: '**' + name + '**' }];
    var tag = pairText(tool.tagline);
    var kind = pairText(tool.kind);
    var runtime = pairText(tool.runtimeNote);
    if (tag) blocks.push({ type: 'p', text: tag });
    if (kind) blocks.push({ type: 'p', text: tr('Kind', '类型') + ': ' + kind });
    if (runtime) blocks.push({ type: 'p', text: tr('Runtime / notes', '运行说明') + ': ' + runtime });
    if (!tag && !kind && !runtime) {
      blocks.push({
        type: 'p',
        text: tr('No program summary is listed in the documentation index yet.',
          '文档索引中暂未列出该工具的程序说明。')
      });
    }
    var launch = safeHref(tool.launchUrl);
    var links = [];
    if (launch) links.push('[' + tr('Open tool', '打开工具') + '](' + launch + ')');
    links.push('[' + tr('Tool guide', '工具指南') + '](' + (safeHref(tool.helpUrl) || '/help/') + ')');
    links.push('[' + tr('Parameter Wiki', '参数百科') + '](/help/parameter-wiki.html#' + anchorId(tool) + ')');
    blocks.push({ type: 'p', text: links.join(' · ') });
    return blocks;
  }

  function outputBlocks(tool) {
    var name = toolName(tool);
    var blocks = [{ type: 'p', text: '**' + name + '** — ' + tr('outputs', '输出') }];
    var outs = tool.outputs || [];
    if (outs.length) {
      var items = [];
      var limit = Math.min(outs.length, 12);
      for (var i = 0; i < limit; i++) items.push(formatOutputText(isZh() && outs[i].textZh ? outs[i].textZh : outs[i].text));
      blocks.push({ type: 'bullets', items: items });
      if (outs.length > limit) {
        blocks.push({
          type: 'p',
          text: tr('…and ' + (outs.length - limit) + ' more files.', '…以及其余 ' + (outs.length - limit) + ' 个文件。')
        });
      }
    } else {
      blocks.push({
        type: 'p',
        text: tr('No output file list is available in the documentation index; see the Output Formats page.',
          '文档索引中暂无输出文件列表，请查看输出格式页面。')
      });
    }
    if (tool.outputTree) {
      var tree = tool.outputTree.length > 1100 ? (tool.outputTree.slice(0, 1100) + '\n…') : tool.outputTree;
      blocks.push({ type: 'pre', text: tree });
    }
    var line = tr('Column definitions, manifests and download notes: ', '列定义、清单与下载说明：') +
      '[' + tr('Output Formats', '输出格式') + '](/help/output-formats.html#' + anchorId(tool) + ')';
    if (safeHref(tool.exampleOutput)) {
      line += ' · [' + tr('Example output', '示例输出') + '](' + tool.exampleOutput + ')';
    }
    blocks.push({ type: 'p', text: line });
    blocks.push({
      type: 'p',
      text: tr(
        'When a job finishes, open its Result page or Task Center entry to download the ZIP bundle or individual files.',
        '任务完成后，可在结果页或任务中心条目下载 ZIP 包或单个文件。'
      )
    });
    return blocks;
  }

  function exampleBlocks(tool) {
    var name = toolName(tool);
    var blocks = [{ type: 'p', text: '**' + name + '** — ' + tr('example data', '示例数据') }];
    blocks.push({ type: 'p', text: tr('Input example: ', '输入示例：') + formatUrlValue(tool.exampleInput) });
    blocks.push({ type: 'p', text: tr('Output example: ', '输出示例：') + formatUrlValue(tool.exampleOutput) });
    var launch = safeHref(tool.launchUrl);
    var links = [];
    if (launch) links.push('[' + tr('Open tool', '打开工具') + '](' + launch + ')');
    links.push('[' + tr('Worked examples', '示例输出') + '](/examples/)');
    links.push('[' + tr('Tool guide', '工具指南') + '](' + (safeHref(tool.helpUrl) || '/help/') + ')');
    blocks.push({ type: 'p', text: links.join(' · ') });
    return blocks;
  }

  function errorBlocks(tool) {
    var name = toolName(tool);
    var blocks = [{
      type: 'p',
      text: tr('Troubleshooting checklist for ', '故障排查清单：') + '**' + name + '**'
    }];
    if (tool.inputNote) {
      blocks.push({
        type: 'p',
        text: tr('Input rules from the docs: ', '文档中的输入限制：') + truncate(tool.inputNote, 320)
      });
    } else {
      blocks.push({
        type: 'p',
        text: tr(
          'Check the tool guide for accepted file types, sequence count/size limits and required fields before retrying.',
          '重试前请查阅工具指南中的文件类型、序列数量/大小上限和必填字段。'
        )
      });
    }
    blocks.push({
      type: 'bullets',
      items: [
        tr('JobID (from the submit response or Task Center)', 'JobID（提交响应或任务中心中显示）'),
        tr('Tool name and parameters used', '工具名称与使用的参数'),
        tr('Input summary: sequence count, file size, FASTA/FASTQ format', '输入摘要：序列条数、文件大小、FASTA/FASTQ 格式'),
        tr('Browser and operating system', '浏览器与操作系统'),
        tr('Exact error message or failure step', '完整错误信息或失败步骤')
      ]
    });
    var line = tr('Open ', '打开 ') + '[' + tr('Task Center', '任务中心') + '](/task-center/) ' +
      tr('to inspect status and error messages, or read the ', '查看状态与错误信息，或查阅 ') +
      '[' + tr('Tool guide', '工具指南') + '](' + (safeHref(tool.helpUrl) || '/help/') + ') · ' +
      '[' + tr('Help Center', '帮助中心') + '](/help/)';
    blocks.push({ type: 'p', text: line });
    return blocks;
  }

  function helpBlocks(tool) {
    var name = toolName(tool);
    var id = anchorId(tool);
    var blocks = [{ type: 'p', text: '**' + name + '** — ' + tr('documentation', '文档') }];
    var items = [
      '[' + tr('Tool guide', '工具指南') + '](' + (safeHref(tool.helpUrl) || '/help/') + ')',
      '[' + tr('Parameter Wiki', '参数百科') + '](/help/parameter-wiki.html#' + id + ')',
      '[' + tr('Output Formats', '输出格式') + '](/help/output-formats.html#' + id + ')',
      '[' + tr('Worked examples', '示例输出') + '](/examples/)',
      '[' + tr('Help Center', '帮助中心') + '](/help/)'
    ];
    blocks.push({ type: 'bullets', items: items });
    var extra = [];
    if (safeHref(tool.launchUrl)) extra.push('[' + tr('Open tool', '打开工具') + '](' + tool.launchUrl + ')');
    extra.push('[' + tr('Quick start', '快速上手') + '](/help/#quickstart)');
    extra.push('[' + tr('API & Tools', 'API 与工具') + '](/help/api-tools.html)');
    extra.push('[' + tr('Methods', '方法') + '](/help/#methods)');
    if (isZh()) extra.push('[中文教程](/help/tutorial-zh.html)');
    blocks.push({ type: 'p', text: extra.join(' · ') });
    return blocks;
  }

  function fallbackBlocks(tool, ql, q) {
    var name = toolName(tool);
    var blocks = [{
      type: 'p',
      text: tr('I could not find a matching parameter or documented topic for ', '未找到匹配的参数或文档主题：') +
        '“' + truncate(q, 80) + '”.'
    }];
    var params = tool.params || [];
    if (params.length) {
      var names = [];
      var limit = Math.min(params.length, 10);
      for (var i = 0; i < limit; i++) names.push('`' + params[i].key + '`');
      blocks.push({
        type: 'p',
        text: tr('Documented parameters for ', '文档收录的参数：') + '**' + name + '**: ' +
          names.join(', ') + (params.length > limit ? '…' : '')
      });
    }
    var tokens = queryTokens(ql);
    var toolHits = [];
    var tools = (state.schema && state.schema.tools) || [];
    for (var t = 0; t < tools.length && toolHits.length < 6; t++) {
      var hay = (tools[t].id + ' ' + (tools[t].name && tools[t].name.en || '') + ' ' +
        (tools[t].name && tools[t].name.zh || '')).toLowerCase();
      for (var k = 0; k < tokens.length; k++) {
        if (tokens[k].length >= 2 && hay.indexOf(tokens[k]) !== -1) {
          toolHits.push(toolName(tools[t]));
          break;
        }
      }
    }
    if (toolHits.length) {
      blocks.push({ type: 'p', text: tr('Matching tools: ', '匹配的工具：') + toolHits.join(', ') });
    }
    blocks.push({
      type: 'p',
      text: tr('Try one of: program · parameters · outputs · example · help',
        '可以试试：程序 · 参数 · 输出 · 示例 · 帮助')
    });
    blocks.push(docsBlock(tool, ['help', 'wiki', 'outputs', 'examples']));
    return blocks;
  }

  function answerFor(text) {
    var q = String(text == null ? '' : text).replace(/^\s+|\s+$/g, '').slice(0, MAX_LEN);
    var ql = q.toLowerCase();
    return loadSchema().then(function () {
      var ready = schemaReady();
      var active = findTool(state.toolId) || fallbackTool(state.toolId);
      if (isGreeting(ql)) return ready ? greetingBlocks(active) : schemaUnavailableBlocks(active);

      var named = findNamedTool(ql);
      var workTool = active;
      var switched = false;
      var matches = matchParams(active, ql);
      if (!matches.length && named && named.tool && named.tool.id !== active.id) {
        workTool = named.tool;
        switched = true;
        matches = matchParams(workTool, ql);
      }
      if (!matches.length && active._fallback && named && named.tool) {
        workTool = named.tool;
        switched = true;
        matches = matchParams(workTool, ql);
      }
      if (matches.length) return paramMatchBlocks(workTool, matches);

      if (!ready) return schemaUnavailableBlocks(workTool);

      var intent = detectIntent(ql);
      if (intent === 'error') return errorBlocks(workTool);
      if (intent === 'output') return outputBlocks(workTool);
      if (intent === 'program') return programBlocks(workTool);
      if (intent === 'example') return exampleBlocks(workTool);
      if (intent === 'parameters') return parameterListBlocks(workTool);
      if (intent === 'help') return helpBlocks(workTool);
      if (switched || looksLikeToolName(workTool, ql)) return programBlocks(workTool);
      return fallbackBlocks(workTool, ql, q);
    });
  }

  /* ---------------- DOM / UI ---------------- */

  function el(tag, className, text) {
    var node = document.createElement(tag);
    if (className) node.className = className;
    if (text != null) node.textContent = String(text);
    return node;
  }

  function appendInline(parent, text) {
    var src = String(text == null ? '' : text);
    var re = /(\*\*[^*]+\*\*|`[^`]+`|\[[^\]]+\]\([^)]+\))/g;
    var last = 0;
    var m;
    while ((m = re.exec(src))) {
      if (m.index > last) parent.appendChild(document.createTextNode(src.slice(last, m.index)));
      var tok = m[0];
      if (tok.charAt(0) === '*' && tok.charAt(1) === '*') {
        var strong = document.createElement('strong');
        strong.textContent = tok.slice(2, -2);
        parent.appendChild(strong);
      } else if (tok.charAt(0) === '`') {
        var code = document.createElement('code');
        code.textContent = tok.slice(1, -1);
        parent.appendChild(code);
      } else {
        var mm = /^\[([^\]]+)\]\(([^)]+)\)$/.exec(tok);
        var label = mm ? mm[1] : tok;
        var href = mm ? safeHref(mm[2]) : '';
        if (href) {
          var a = document.createElement('a');
          a.href = href;
          a.textContent = label;
          if (/^https:\/\//i.test(href)) {
            a.target = '_blank';
            a.rel = 'noopener';
          }
          parent.appendChild(a);
        } else {
          parent.appendChild(document.createTextNode(mm ? mm[1] : tok));
        }
      }
      last = m.index + tok.length;
    }
    if (last < src.length) parent.appendChild(document.createTextNode(src.slice(last)));
  }

  function scrollMessages() {
    var msgs = state.nodes.msgs;
    if (msgs) msgs.scrollTop = msgs.scrollHeight;
  }

  function addUserMessage(text) {
    var msgs = state.nodes.msgs;
    if (!msgs) return;
    var node = el('div', 'pvh-msg user', String(text));
    msgs.appendChild(node);
    scrollMessages();
  }

  function addBotBlocks(blocks) {
    var msgs = state.nodes.msgs;
    if (!msgs || !blocks) return null;
    var wrap = el('div', 'pvh-msg bot');
    for (var i = 0; i < blocks.length; i++) {
      var block = blocks[i];
      if (!block) continue;
      if (block.type === 'pre') {
        wrap.appendChild(el('div', 'pvh-pre', String(block.text == null ? '' : block.text)));
      } else if (block.type === 'bullets' && Array.isArray(block.items)) {
        for (var b = 0; b < block.items.length; b++) {
          var line = el('div', 'pvh-line pvh-bullet');
          appendInline(line, block.items[b]);
          wrap.appendChild(line);
        }
      } else {
        var p = el('div', 'pvh-line');
        appendInline(p, block.text == null ? '' : block.text);
        wrap.appendChild(p);
      }
    }
    msgs.appendChild(wrap);
    scrollMessages();
    return wrap;
  }

  function blocksToText(blocks) {
    var out = [];
    if (!Array.isArray(blocks)) return '';
    for (var i = 0; i < blocks.length; i++) {
      var b = blocks[i];
      if (!b) continue;
      if (b.type === 'pre') out.push(String(b.text || ''));
      else if (b.type === 'bullets' && Array.isArray(b.items)) {
        for (var j = 0; j < b.items.length; j++) out.push('- ' + String(b.items[j] || ''));
      } else out.push(String(b.text || b || ''));
    }
    return out.join('\n');
  }

  function updateCounter() {
    var input = state.nodes.input;
    var counter = state.nodes.counter;
    if (!input || !counter) return;
    var v = input.value || '';
    if (v.length > MAX_LEN) {
      v = v.slice(0, MAX_LEN);
      input.value = v;
    }
    counter.textContent = v.length + ' / ' + MAX_LEN;
  }

  function setBusy(busy) {
    var send = state.nodes.send;
    if (send) send.disabled = !!busy;
  }

  function updateHeader() {
    var title = state.nodes.title;
    if (!title) return;
    var tool = activeTool();
    title.textContent = tr('Tool Help', '工具帮助') + ' — ' + toolName(tool);
  }

  function openPanel() {
    if (!state.nodes.panel) return;
    if (state.open) return;
    state.open = true;
    state.nodes.panel.classList.add('open');
    state.nodes.panel.setAttribute('aria-hidden', 'false');
    if (state.nodes.btn) state.nodes.btn.setAttribute('aria-expanded', 'true');
    if (!state.welcomed) {
      state.welcomed = true;
      addBotBlocks(welcomeBlocks(activeTool()));
    }
    loadSchema();
    try {
      if (state.nodes.input) state.nodes.input.focus();
    } catch (e) {}
  }

  function closePanel() {
    if (!state.nodes.panel) return;
    if (!state.open) return;
    var hadFocus = false;
    try {
      hadFocus = !!(state.nodes.panel.contains && document.activeElement &&
        state.nodes.panel.contains(document.activeElement));
    } catch (e) {}
    state.open = false;
    state.nodes.panel.classList.remove('open');
    state.nodes.panel.setAttribute('aria-hidden', 'true');
    if (state.nodes.btn) {
      state.nodes.btn.setAttribute('aria-expanded', 'false');
      if (hadFocus) {
        try { state.nodes.btn.focus(); } catch (e2) {}
      }
    }
  }

  function setTool(id) {
    var next = resolveAlias(pickStr(id));
    if (!next) return;
    var old = state.toolId;
    state.toolId = next;
    api.currentTool = next;
    updateHeader();
    if (old && old !== next && state.open && state.welcomed) {
      var tool = activeTool();
      addBotBlocks([{ type: 'p', text: tr('Active tool: ', '当前工具：') + toolName(tool) }]);
    }
  }

  function submitQuestion() {
    if (state.pending > 0) return;
    var input = state.nodes.input;
    if (!input) return;
    var v = String(input.value || '').replace(/^\s+|\s+$/g, '');
    if (v.length > MAX_LEN) v = v.slice(0, MAX_LEN);
    if (!v) return;
    input.value = '';
    updateCounter();
    api.ask(v);
  }

  function apiAsk(text) {
    var q = String(text == null ? '' : text).replace(/^\s+|\s+$/g, '');
    if (q.length > MAX_LEN) q = q.slice(0, MAX_LEN);
    if (!q) return Promise.resolve(null);
    if (state.nodes.panel) openPanel();
    addUserMessage(q);
    state.pending += 1;
    setBusy(true);
    var p = answerFor(q).then(function (blocks) {
      addBotBlocks(blocks);
      return blocksToText(blocks);
    }).catch(function () {
      var fallback = [
        {
          type: 'p',
          text: tr('Sorry — the help lookup failed. Open the Help Center for documentation links.',
            '抱歉——帮助查询失败，请打开帮助中心查看文档链接。')
        },
        { type: 'p', text: '[' + tr('Help Center', '帮助中心') + '](/help/)' }
      ];
      addBotBlocks(fallback);
      return blocksToText(fallback);
    }).then(function (res) {
      state.pending = Math.max(0, state.pending - 1);
      setTimeout(function () {
        if (state.pending <= 0) setBusy(false);
      }, 90);
      return res;
    });
    return p;
  }

  function buildUI() {
    if (state.nodes.btn) return;
    try {
      if (!document.getElementById('pvdb-help-style')) {
        var style = document.createElement('style');
        style.id = 'pvdb-help-style';
        style.textContent = CSS;
        (document.head || document.documentElement).appendChild(style);
      }
    } catch (e) {}

    var btn = document.createElement('button');
    btn.type = 'button';
    btn.id = 'pvdb-help-btn';
    btn.className = 'pvdb-help-launcher';
    btn.setAttribute('aria-label', tr('Tool help', '工具帮助'));
    btn.setAttribute('title', tr('Tool help', '工具帮助'));
    btn.setAttribute('aria-expanded', 'false');
    btn.setAttribute('aria-controls', 'pvdb-help-panel');
    btn.textContent = '?';

    var panel = el('div', 'pvdb-help-panel');
    panel.id = 'pvdb-help-panel';
    panel.setAttribute('role', 'dialog');
    panel.setAttribute('aria-modal', 'false');
    panel.setAttribute('aria-labelledby', 'pvdb-help-title');
    panel.setAttribute('aria-hidden', 'true');

    var head = el('div', 'pvh-head');
    var title = el('span', 'pvh-title');
    title.id = 'pvdb-help-title';
    title.textContent = tr('Tool Help', '工具帮助');
    var closeBtn = el('button', 'pvh-close', '×');
    closeBtn.type = 'button';
    closeBtn.setAttribute('aria-label', tr('Close tool help', '关闭工具帮助'));
    closeBtn.setAttribute('title', tr('Close', '关闭'));
    head.appendChild(title);
    head.appendChild(closeBtn);
    panel.appendChild(head);

    var msgs = el('div', 'pvh-msgs');
    msgs.id = 'pvdb-help-msgs';
    msgs.setAttribute('role', 'log');
    msgs.setAttribute('aria-live', 'polite');
    msgs.setAttribute('aria-label', tr('Help conversation', '帮助对话'));
    panel.appendChild(msgs);

    var foot = el('div', 'pvh-foot');
    var form = el('form', 'pvh-input-row');
    form.setAttribute('novalidate', 'novalidate');
    var input = document.createElement('input');
    input.type = 'text';
    input.id = 'pvdb-help-input';
    input.setAttribute('maxlength', String(MAX_LEN));
    input.setAttribute('autocomplete', 'off');
    input.setAttribute('spellcheck', 'false');
    input.setAttribute('placeholder', tr('Ask about parameters, outputs, example…', '询问参数、输出、示例…'));
    input.setAttribute('aria-label', tr('Ask about this tool', '询问本工具'));
    var send = el('button', '', tr('Send', '发送'));
    send.type = 'submit';
    send.id = 'pvdb-help-send';
    form.appendChild(input);
    form.appendChild(send);
    foot.appendChild(form);
    var meta = el('div', 'pvh-meta');
    var counter = el('span', '', '0 / ' + MAX_LEN);
    counter.id = 'pvdb-help-counter';
    var hint = el('span', '', tr('Enter to send · Esc to close', 'Enter 发送 · Esc 关闭'));
    meta.appendChild(counter);
    meta.appendChild(hint);
    foot.appendChild(meta);
    panel.appendChild(foot);

    var root = document.body || document.documentElement;
    root.appendChild(btn);
    root.appendChild(panel);

    state.nodes = {
      btn: btn,
      panel: panel,
      title: title,
      closeBtn: closeBtn,
      msgs: msgs,
      form: form,
      input: input,
      send: send,
      counter: counter
    };

    btn.addEventListener('click', function () {
      if (state.open) closePanel(); else openPanel();
    });
    closeBtn.addEventListener('click', closePanel);
    input.addEventListener('input', updateCounter);
    form.addEventListener('submit', function (ev) {
      ev.preventDefault();
      submitQuestion();
    });
    input.addEventListener('keydown', function (ev) {
      if (ev.key === 'Enter' && !ev.shiftKey) {
        ev.preventDefault();
        submitQuestion();
      }
    });
    document.addEventListener('keydown', function (ev) {
      if ((ev.key === 'Escape' || ev.key === 'Esc') && state.open) {
        closePanel();
      }
    });
    updateCounter();
  }

  function start() {
    var info = initialActivation();
    if (!info.active) return;
    state.toolId = info.tool || 'end_to_end';
    api.currentTool = state.toolId;
    buildUI();
    updateHeader();
    api.open = openPanel;
    api.close = closePanel;
    api.ask = apiAsk;
    api.setTool = setTool;
  }

  try {
    document.addEventListener('pvdb:toolchange', function (ev) {
      var detail = ev && ev.detail;
      var id = '';
      if (typeof detail === 'string') id = detail;
      else if (detail && typeof detail === 'object') id = pickStr(detail.toolId, detail.tool, detail.id);
      if (id && typeof api.setTool === 'function') api.setTool(id);
    });
  } catch (e) {}

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', start);
  } else {
    start();
  }
})();
