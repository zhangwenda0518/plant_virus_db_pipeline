/* ============================================================
 * PlantVirusDB — Site-wide AI Assistant widget (shared)
 * ============================================================
 * One floating chat widget for every page of the hub. Talks to
 * the unified backend POST /api/chat (proxied by nginx to the
 * Primer Flask server, which grounds answers with live DB
 * records, cross-DB deep links and knowledge-base retrieval).
 *
 * Usage (any page, any sub-path):
 *   <script src="/lib/ai-assistant.js?v=16" data-context="reference_db" defer></script>
 *
 * Attributes:
 *   data-context  persona key sent to /api/chat
 *                 (hub|explore|explorer|viruspage|taxa|diseases|alerts|
 *                  regulatory|reference_db|primers|knowledge|literature|
 *                  identify|vector|onekp|pamirdb|structures|fold)
 *   data-presets  optional JSON array of preset questions (strings)
 *
 * Bilingual: reads localStorage pvdb_lang (same key as /i18n.js);
 * texts also carry data-i18n="en|zh" so the i18n toggle keeps
 * working on pages that load i18n.js.
 *
 * API key: stored in localStorage ai_api_key (optional). When the
 * key is empty the backend falls back to its own rate-limited
 * server key, so the widget works out of the box.
 *
 * Agent mode (optional): the "Agent" toggle in the panel header runs the
 * LLM tool-calling loop (POST /api/agent/chat). Read-only tools run
 * automatically; side-effecting jobs (submit/design/classify/cancel/reply)
 * stop for explicit user confirmation before executing. Former Task-mode
 * workflows (primer design, contig classification, knowledge/RAG research,
 * dataset queries, job submission) are now tools inside Agent mode.
 * ============================================================ */
(function () {
  'use strict';
  if (window.__pvAssistantLoaded) return;
  window.__pvAssistantLoaded = true;

  var script = document.currentScript;
  if (!script) { var all = document.querySelectorAll('script[src*="ai-assistant"]'); script = all[all.length - 1]; }
  var CONTEXT = (script && script.getAttribute('data-context')) || 'hub';
  // data-mount="#selector": render the panel inside that element (homepage
  // two-column layout) instead of the floating launcher. The floating button
  // is not created in this mode.
  var MOUNT_SELECTOR = (script && script.getAttribute('data-mount')) || '';
  var mountEl = null;
  if (MOUNT_SELECTOR) {
    try { mountEl = document.querySelector(MOUNT_SELECTOR); } catch (e) { mountEl = null; }
  }
  var INLINE = !!mountEl;
  // Iframed inner pages must not spawn their own floating launcher — the
  // shell page already provides one (2026-11-02, /structures3d/ double ball).
  var EMBEDDED = false;
  try { EMBEDDED = window.self !== window.top; } catch (e) { EMBEDDED = true; }
  if (!INLINE && EMBEDDED) return;
  var PRESETS_OVERRIDE = null;
  try {
    var raw = script && script.getAttribute('data-presets');
    if (raw) PRESETS_OVERRIDE = JSON.parse(raw);
  } catch (e) { /* fall back to context defaults */ }

  function lang() {
    try { return localStorage.getItem('pvdb_lang') === 'zh' ? 'zh' : 'en'; } catch (e) { return 'en'; }
  }
  function t(en, zh) { return lang() === 'zh' ? zh : en; }

  // ── Preset questions per page persona ──
  var PRESETS = {
    hub: [
      ['What does a virus profile contain (AI summary, genome map)?', '病毒档案里有什么（AI 综述、基因组图谱）？'],
      ['Which countries regulate TYLCV? Any recent outbreaks?', '哪些国家对 TYLCV 有检疫要求？最近有疫情吗？'],
      ['How do I explore by country, host or transmission?', '怎么按国家、宿主或传播方式探索？'],
      ['What diseases and symptoms link to Cucumber mosaic virus?', '黄瓜花叶病毒关联哪些病害和症状？'],
      ['Where can I find primers and 3D structures?', '在哪里找引物和 3D 结构？'],
      ['How do I annotate a genome or submit to NCBI?', '基因组注释或 NCBI 提交怎么做？']
    ],
    reference_db: [
      ['How many plant virus families? Largest ones?', '植物病毒有多少科？最大的科是？'],
      ['Segmented vs non-segmented viruses: differences?', '分节段与非分节段病毒的区别？'],
      ['Main host types of plant viruses?', '植物病毒的主要宿主类型？'],
      ['dsDNA vs ssRNA proportions in plants?', '植物病毒中 dsDNA 与 ssRNA 的比例？']
    ],
    explore: [
      ['What are the 10 exploration dimensions?', '10 个探索维度分别是什么？'],
      ['Which countries have the most virus records?', '哪些国家的病毒记录最多？'],
      ['How do I read the time or host dimension?', '时间/宿主维度怎么看？'],
      ['Where are quarantine and control data?', '检疫和防控数据在哪里？']
    ],
    explorer: [
      ['What are the 10 exploration dimensions?', '10 个探索维度分别是什么？'],
      ['How do I open one virus profile?', '怎么打开单个病毒的档案？'],
      ['Where are quarantine and control data?', '检疫和防控数据在哪里？'],
      ['How do I go from a dimension to sequences?', '怎么从维度页跳到序列？']
    ],
    primers: [
      ['Show best primers for Cucumber mosaic virus', '列出黄瓜花叶病毒的最佳引物'],
      ['Explain primer validation scores', '解释引物验证评分的含义'],
      ['Which primer type should I choose?', '应该选哪种引物类型？'],
      ['How to design new primers?', '如何设计新引物？']
    ],
    knowledge: [
      ['What is tomato yellow leaf curl virus?', '什么是番茄黄化曲叶病毒？'],
      ['How to control whitefly-transmitted geminiviruses?', '如何防控粉虱传播的双生病毒？'],
      ['Latest virus detection methods?', '最新的病毒检测方法？'],
      ['Recent new plant virus discoveries?', '近年有哪些新病毒发现？']
    ],
    literature: [
      ['How many papers are tracked?', '追踪库收录了多少论文？'],
      ['What are this week\'s new papers?', '本周有哪些新论文？'],
      ['Find papers on TYLCV resistance', '找一下 TYLCV 抗性相关的论文'],
      ['How to export results for pipelines?', '怎么把结果导出给分析流程用？']
    ],
    identify: [
      ['What is metagenomic classification?', '什么是宏基因组分类？'],
      ['What inputs does Identify accept?', 'Identify 接受什么输入？'],
      ['How to interpret the report?', '结果报告怎么解读？'],
      ['Which databases are used here?', '这里用的是哪个参考库？']
    ],
    vector: [
      ['Which viruses do aphids transmit?', '蚜虫传播哪些病毒？'],
      ['Show whitefly-transmitted virus list', '列出粉虱传播的病毒'],
      ['How is virus-vector-host data curated?', '病毒-媒介-宿主数据怎么来的？'],
      ['Which vector transmits the most viruses?', '哪种媒介传播的病毒最多？']
    ],
    diseases: [
      ['What diseases are linked to TYLCV?', 'TYLCV 关联哪些病害？'],
      ['What do confidence and evidence mean?', 'confidence 和 evidence 字段是什么意思？'],
      ['How do I open a disease dossier?', '怎么打开病害完整档案？'],
      ['Where are symptom photos and control measures?', '症状照片和防控措施在哪里？']
    ],
    alerts: [
      ['What are the latest outbreak reports?', '最近有哪些疫情报告？'],
      ['What does official_alert vs regulatory mean?', 'official_alert 与 regulatory 有什么区别？'],
      ['How do I filter by country or virus?', '怎么按国家或病毒筛选？'],
      ['Where do I check quarantine status?', '在哪里查检疫状态？']
    ],
    regulatory: [
      ['Which countries regulate TYLCV?', '哪些国家对 TYLCV 有检疫要求？'],
      ['What is the difference between quarantine and RNQP?', 'quarantine 与 RNQP 有什么区别？'],
      ['How current is each jurisdiction?', '各辖区数据的新旧程度怎么判断？'],
      ['Where are the official source regulations?', '官方法规原文在哪里看？']
    ],
    taxa: [
      ['What is the taxonomy of TYLCV?', 'TYLCV 的分类地位是什么？'],
      ['How many families, genera and species?', '有多少科、属、种？'],
      ['Where is the AI Summary for a species?', '某个物种的 AI 综述在哪里？'],
      ['How is /taxa/ different from /phylo/?', '/taxa/ 和 /phylo/ 有什么区别？']
    ],
    viruspage: [
      ['What does this profile\'s AI Summary cover?', '这个档案的 AI 综述包含什么？'],
      ['Which countries regulate this virus?', '哪些国家对它有害检疫要求？'],
      ['What diseases and symptoms are linked?', '关联哪些病害和症状？'],
      ['Where are its sequences, primers and structures?', '序列、引物和结构在哪里看？']
    ],
    onekp: [
      ['What is the 1KP virome dashboard?', '1KP 病毒组面板是什么？'],
      ['How many samples are covered?', '覆盖了多少样本？'],
      ['How were viruses identified?', '病毒是如何鉴定的？'],
      ['Can I download the results?', '结果可以下载吗？']
    ],
    pamirdb: [
      ['What is PAmiRDB?', 'PAmiRDB 是什么？'],
      ['How are virus-induced miRNAs predicted?', '病毒 miRNA 是怎么预测的？'],
      ['How to search a virus of interest?', '怎么检索目标病毒？'],
      ['What do the annotation fields mean?', '注释字段是什么意思？']
    ],
    structures: [
      ['How were these structures predicted?', '这些结构是怎么预测出来的？'],
      ['How to use the 3D viewer?', '3D 查看器怎么用？'],
      ['Can I download PDB files?', '可以下载 PDB 文件吗？'],
      ['What is covered in this database?', '这个库覆盖了哪些蛋白？']
    ],
    fold: [
      ['How to submit a folding task?', '怎么提交折叠任务？'],
      ['Why is GPU prediction disabled?', '为什么 GPU 预测不可用？'],
      ['How to import Foldify results?', '怎么导入 Foldify 结果？'],
      ['Where do task results appear?', '任务结果在哪里看？']
    ]
  };
  var presets = PRESETS_OVERRIDE || (PRESETS[CONTEXT] || PRESETS.hub).map(function (p) { return p; });

  // ── CSS (namespaced, self-injected) ──
  var css = [
    '#pvai-btn{position:fixed;bottom:24px;right:24px;width:48px;height:48px;background:radial-gradient(circle at 50% 42%,#12805d,#0b6e4f);color:#fff;border:none;border-radius:50%;font-size:16px;font-weight:700;cursor:pointer;z-index:9999;box-shadow:0 4px 12px rgba(11,110,82,.4);transition:transform .2s;display:flex;align-items:center;justify-content:center;padding:4px}',
    '#pvai-inputrow input{min-width:0}#pvai-inputrow input:focus-visible{outline:2px solid #087368;outline-offset:1px}',
    'body.pvdb-nav-open #pvai-btn,body.pvdb-nav-open #pvai-panel{visibility:hidden}',
    '@media(max-width:520px){#pvai-btn{right:12px;bottom:calc(12px + env(safe-area-inset-bottom));width:44px;height:44px}#pvai-panel:not(.pvai-inline){max-height:calc(100dvh - 88px);right:12px;bottom:calc(68px + env(safe-area-inset-bottom))}#pvai-panel .pvai-header{flex-wrap:wrap;gap:6px;padding:8px 10px}#pvai-panel .pvai-btns{display:flex;align-items:center;flex-wrap:wrap}}',
    '@media(prefers-reduced-motion:reduce){#pvai-btn{transition:none}}',
    '#pvai-btn{touch-action:none;user-select:none;-webkit-user-select:none;-webkit-touch-callout:none;cursor:grab}',
    '#pvai-btn:active{cursor:grabbing}',
    '#pvai-btn img{width:100%;height:100%;border-radius:50%;object-fit:contain;display:block;pointer-events:none;-webkit-user-drag:none}',
    '#pvai-btn[data-running]::after{content:attr(data-running);position:absolute;right:-5px;top:-5px;min-width:18px;height:18px;padding:0 2px;box-sizing:content-box;border:2px solid white;border-radius:20px;background:#145d9c;color:white;font:700 12px/18px system-ui;pointer-events:none}',
    '#pvai-panel.pvai-linked .pvai-header{flex-wrap:wrap;gap:8px}',
    '#pvai-panel.pvai-linked .pvai-ttl{width:100%;flex-wrap:wrap}',
    '#pvai-panel.pvai-linked .pvai-btns{display:flex;align-items:center;flex-wrap:wrap}',
    '#pvai-panel #pvai-tasks,#pvai-panel .pvai-ttl [data-pvai=close]{display:inline-flex;align-items:center;justify-content:center;background:none;color:inherit;border:0;border-radius:8px;cursor:pointer;min-height:30px;font:inherit}',
    '#pvai-panel #pvai-tasks{gap:5px;margin-left:auto;padding:4px 9px;background:#e4f5f1;color:#00665f;font-size:13px;font-weight:600}',
    '#pvai-panel #pvai-tasks[aria-pressed=true] svg{display:none}',
    '#pvai-panel #pvai-tasks:hover,#pvai-panel #pvai-tasks[aria-pressed=true]{background:#006e67;color:white}',
    '#pvai-panel .pvai-ttl [data-pvai=close]{font:22px/1 Arial;width:30px;padding:0}',
    '#pvai-panel .pvai-ttl [data-pvai=close]:hover{background:rgba(120,150,165,.16)}',
    '#pvai-panel.pvai-show-tasks > :not(.pvai-header):not(#pvdb-task-dock),#pvai-panel.pvai-show-tasks .pvai-btns{display:none!important}',
    '@media(max-width:370px){#pvai-panel.pvai-linked .pvai-ttl{gap:4px;font-size:14px}#pvai-panel #pvai-tasks{padding-inline:6px}#pvai-panel #pvai-tasks svg{display:none}}',
    '#pvai-panel .pvai-header .pvai-ttl{display:inline-flex;align-items:center;gap:8px;min-width:0}',
    '#pvai-panel .pvai-header .pvai-avatar{width:22px;height:22px;border-radius:50%;flex:none;object-fit:contain;background:radial-gradient(circle at 50% 42%,#12805d,#0b6e4f)}',
    '#pvai-panel{position:fixed;bottom:84px;right:24px;width:400px;max-width:calc(100vw - 32px);max-height:520px;background:#fff;border:1px solid #dee2e6;border-radius:12px;box-shadow:0 8px 32px rgba(0,0,0,.15);z-index:9998;display:none;flex-direction:column;font-family:-apple-system,BlinkMacSystemFont,Segoe UI,Roboto,sans-serif}',
    '#pvai-panel .pvai-header{display:flex;justify-content:space-between;align-items:center;padding:10px 16px;border-bottom:1px solid #eee;border-radius:12px 12px 0 0;background:#103f60;color:#fff;font-weight:600;font-size:15px}',
    '#pvai-panel .pvai-header .pvai-btns button{background:none;border:none;color:#fff;font-size:16px;cursor:pointer;margin-left:8px}',
    '#pvai-panel .pvai-header .pvai-btns button.pvai-taskbtn{background:rgba(255,255,255,.14);border:1px solid rgba(255,255,255,.55);color:#fff;font-size:11px;line-height:1.7;padding:1px 8px;border-radius:10px;vertical-align:middle}',
    '#pvai-panel .pvai-header .pvai-btns button.pvai-taskbtn.on{background:#fff;color:#1a5276;font-weight:700}',
    '#pvai-panel .pvai-header .pvai-btns button.pvai-uibtn{font-size:10px;padding:1px 6px;margin-left:6px}',
    '#pvai-panel .pvai-header .pvai-btns .pvai-modes{position:relative;display:inline-flex;align-items:center;margin-left:6px;vertical-align:middle}',
    '#pvai-panel .pvai-header .pvai-btns button.pvai-mode-cur{display:inline-flex;align-items:center;gap:4px;background:rgba(255,255,255,.14);border:1px solid rgba(255,255,255,.55);color:#fff;font-size:11px;line-height:1.7;padding:1px 8px;border-radius:10px;margin:0;cursor:pointer;font-family:inherit}',
    '#pvai-panel .pvai-header .pvai-btns button.pvai-mode-cur:hover{background:rgba(255,255,255,.24)}',
    '#pvai-panel .pvai-header .pvai-modes.open button.pvai-mode-cur{background:#fff;color:#1a5276;font-weight:700}',
    '#pvai-panel .pvai-header .pvai-mode-caret{font-size:8px;line-height:1;opacity:.8;transition:transform .15s;display:inline-block}',
    '#pvai-panel .pvai-header .pvai-modes.open .pvai-mode-caret{transform:rotate(180deg)}',
    '#pvai-panel .pvai-header .pvai-btns .pvai-mode-menu{position:absolute;top:calc(100% + 7px);right:0;min-width:132px;display:none;flex-direction:column;gap:2px;background:#fff;border:1px solid #d9e3ea;border-radius:10px;box-shadow:0 10px 28px rgba(8,30,50,.22);padding:4px;z-index:10030}',
    '#pvai-panel .pvai-header .pvai-modes.open .pvai-mode-menu{display:flex}',
    '#pvai-panel .pvai-header .pvai-btns .pvai-mode-menu button.pvai-mode{display:flex;align-items:center;justify-content:space-between;width:100%;background:none;border:0;border-radius:7px;padding:6px 9px;margin:0;color:#1f3b50;font-size:12px;line-height:1.4;font-weight:500;cursor:pointer;text-align:left;font-family:inherit}',
    '#pvai-panel .pvai-header .pvai-btns .pvai-mode-menu button.pvai-mode:hover{background:#f1f5f8;color:#123a55}',
    '#pvai-panel .pvai-header .pvai-btns .pvai-mode-menu button.pvai-mode.on{background:#e8f2f7;color:#1a5276;font-weight:700}',
    '#pvai-panel .pvai-route{font-size:10px;color:#8a99a8;text-align:center;margin:4px 0 2px}',
    '#pvai-panel .pvai-search{display:flex;flex-direction:column;gap:7px}',
    '#pvai-panel .pvai-sr{border:1px solid #e3edf3;border-radius:9px;padding:7px 9px;background:#fbfdff}',
    '#pvai-panel .pvai-sr-title{font-size:12px;font-weight:700;color:#1a5276;line-height:1.4}',
    '#pvai-panel .pvai-sr-title a{color:#1a5276;text-decoration:none}',
    '#pvai-panel .pvai-sr-meta{font-size:9.5px;color:#8a99a8;margin:2px 0}',
    '#pvai-panel .pvai-sr-snip{font-size:11px;color:#5d6b7a;line-height:1.5;margin:3px 0 0}',
    '#pvai-panel .pvai-sr-actions{display:flex;gap:8px;flex-wrap:wrap;margin-top:6px}',
    '#pvai-panel .pvai-sr-actions a,#pvai-panel .pvai-sr-actions button{font-size:10.5px;color:#1f6fa9;background:none;border:0;padding:0;cursor:pointer;text-decoration:none;font-family:inherit}',
    '#pvai-panel .pvai-sr-actions a:hover,#pvai-panel .pvai-sr-actions button:hover{text-decoration:underline}',
    '.pvai-plan{background:#f4f8fb;border:1px solid #cfe0ed;border-left:4px solid #1f6fa9;border-radius:8px;padding:10px 12px;margin:6px 0;max-width:92%;font-size:12.5px;color:#233;line-height:1.45}',
    '.pvai-kbsrc{margin-top:6px;padding:6px 10px;background:#f5f9fc;border:1px solid #e2edf5;border-radius:8px;font-size:11px;color:#4a6274}',
    '.pvai-kbsrc-h{font-weight:700;color:#1a5276;margin-bottom:2px}',
    '.pvai-kbsrc-r{white-space:nowrap;overflow:hidden;text-overflow:ellipsis;line-height:1.6}',
    'sup.pvai-cit{color:#1f6fa9;font-weight:700;font-size:10px}',
    '.pvai-plan .pvai-plan-title{font-weight:700;font-size:13px;color:#12405e;margin-bottom:2px}',
    '.pvai-plan .pvai-badge{display:inline-block;background:#1a5276;color:#fff;border-radius:8px;padding:1px 7px;font-size:10.5px;margin-left:6px;vertical-align:middle;font-weight:400}',
    '.pvai-plan ol{margin:6px 0 6px 18px;padding:0}',
    '.pvai-plan li{margin:2px 0;line-height:1.4}',
    '.pvai-plan .pvai-params{background:#fff;border:1px solid #e3ecf3;border-radius:5px;padding:5px 8px;margin:6px 0;font-family:Consolas,Menlo,monospace;font-size:11px;color:#456;white-space:pre-wrap;word-break:break-word}',
    '.pvai-plan .pvai-notes{color:#7a5b00;background:#fff8e1;border-radius:5px;padding:5px 8px;margin:6px 0;font-size:11.5px}',
    '.pvai-plan .pvai-fasta-label{font-size:11.5px;color:#456;margin:6px 0 3px}',
    '.pvai-plan .pvai-fasta-file{display:block;font-size:11px;margin:2px 0 4px;color:#456}',
    '.pvai-plan button.pvai-interpret{background:#0b6e4f;color:#fff;border:none;border-radius:6px;padding:5px 12px;font-size:12px;cursor:pointer;margin-top:6px}',
    '.pvai-plan button.pvai-interpret:disabled{background:#9bb7ca;cursor:default}',
    '.pvai-plan textarea{width:100%;box-sizing:border-box;min-height:52px;border:1px solid #cfd8de;border-radius:5px;padding:5px 7px;font-family:Consolas,Menlo,monospace;font-size:11px;resize:vertical}',
    '.pvai-plan .pvai-runrow{display:flex;gap:8px;align-items:center;flex-wrap:wrap;margin-top:6px}',
    '.pvai-plan .pvai-runhint{font-size:11px;color:#6b7b87}',
    '.pvai-plan button.pvai-run{background:#1f6fa9;color:#fff;border:none;border-radius:6px;padding:5px 14px;font-size:12px;cursor:pointer}',
    '.pvai-plan button.pvai-run:disabled{background:#9bb7ca;cursor:default}',
    '.pvai-plan .pvai-plan-result{display:none;margin-top:6px;padding:6px 8px;background:#e8f5e9;border-radius:5px;font-size:12px;white-space:pre-wrap;word-break:break-word}',
    '.pvai-plan .pvai-plan-result.err{background:#fdecea;color:#8a1c1c}',
    '.pvai-plan .pvai-plan-result a{display:block;margin-top:3px;color:#1f6fa9}',
    '.pvai-plan.pvai-plan-research{max-width:96%;border-left-color:#0b6e4f}',
    '.pvai-plan .pvai-badge.pvai-badge-research{background:#0b6e4f}',
    '.pvai-plan .pvai-research-meta{font-size:11.5px;color:#2f5d4c;margin:4px 0 6px}',
    '.pvai-plan .pvai-trace{margin-top:6px;font-size:11.5px;color:#456;white-space:normal}',
    '.pvai-plan .pvai-trace summary{cursor:pointer;color:#1f6fa9;font-weight:600}',
    '.pvai-plan .pvai-trace ul{margin:4px 0 0 16px;padding:0}',
    '.pvai-plan .pvai-trace li{margin:2px 0;line-height:1.4;word-break:break-word}',
    '.pvai-plan .pvai-trace .pvai-trace-err{color:#8a1c1c}',
    '.pvai-pres-card{background:linear-gradient(180deg,#fbfdff,#f4f9fc);border:1px solid #d6e6f1;border-left:3px solid #1f6fa9;border-radius:10px;padding:9px 11px;margin:4px 0;font-size:11.5px;color:#2c3e50;overflow-x:auto;box-shadow:0 1px 2px rgba(20,60,90,.05)}',
    '.pvai-pres-bars{margin-top:6px;display:flex;flex-direction:column;gap:3px}',
    '.pvai-pres-bar-row{display:flex;align-items:center;gap:6px;font-size:10.5px}',
    '.pvai-pres-bar-label{flex:0 0 108px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;color:#3f5668}',
    '.pvai-pres-bar-track{flex:1;height:8px;background:#e7f0f6;border-radius:4px;overflow:hidden}',
    '.pvai-pres-bar-fill{display:block;height:100%;background:linear-gradient(90deg,#1f6fa9,#3fa37a);border-radius:4px}',
    '.pvai-pres-bar-val{flex:0 0 auto;font-variant-numeric:tabular-nums;color:#12405e;font-weight:700;min-width:34px;text-align:right}',
    '.pvai-pres-actions{display:flex;gap:6px;flex-wrap:wrap;margin-top:6px}',
    '.pvai-pres-actions button{background:#fff;color:#1f6fa9;border:1px solid #b9d2e3;border-radius:6px;padding:2px 8px;font-size:10.5px;cursor:pointer;font-family:inherit}',
    '.pvai-pres-actions button:hover{background:#eaf3f9}',
    '.pvai-pres-chips{display:flex;gap:4px;flex-wrap:wrap;margin-top:5px}',
    '.pvai-pres-chip{font-size:10px;font-weight:600;background:#e8f3ec;border:1px solid #cfe3d5;border-radius:999px;padding:1px 7px;color:#21553c}',
    '.pvai-pres-head{font-weight:700;color:#12405e;font-size:12px;margin-bottom:3px}',
    '.pvai-pres-meta{color:#7a8b99;font-size:10.5px;margin-bottom:4px}',
    '.pvai-pres-table{border-collapse:collapse;width:100%;font-size:10.5px}',
    '.pvai-pres-table th,.pvai-pres-table td{border-bottom:1px solid #e4edf4;padding:3px 5px;text-align:left;vertical-align:top;white-space:nowrap;max-width:170px;overflow:hidden;text-overflow:ellipsis}',
    '.pvai-pres-table th{color:#1a5276;background:#eef5fa}',
    '.pvai-pres-note{color:#7a5b00;margin-top:4px;font-size:10.5px;white-space:normal}',
    '.pvai-pres-link{color:#1f6fa9;text-decoration:none;margin-right:8px;font-size:11px}', 
    '#pvai-settings{display:none;padding:10px 12px;border-bottom:1px solid #eee;background:#f8f9fa}',
    '#pvai-settings .pvai-row{display:flex;gap:6px;flex-wrap:wrap}',
    '#pvai-settings input{flex:1;min-width:120px;padding:5px 8px;border:1px solid #dee2e6;border-radius:4px;font-size:12px}',
    '#pvai-settings button{padding:5px 10px;background:#1a5276;color:#fff;border:none;border-radius:4px;font-size:12px;cursor:pointer}',
    '#pvai-presets{display:flex;flex-wrap:wrap;gap:4px;padding:6px 10px;border-bottom:1px solid #eee;background:#fafafa}',
    '#pvai-presets .pvai-pq{background:#fff;border:1px solid #dee2e6;border-radius:14px;padding:3px 10px;font-size:12px;cursor:pointer;color:#555;white-space:nowrap;max-width:180px;overflow:hidden;text-overflow:ellipsis;transition:all .2s}',
    '#pvai-presets .pvai-pq:hover{background:#1a5276;color:#fff;border-color:#1a5276}',
    '#pvai-msgs{flex:1;overflow-y:auto;padding:10px;max-height:360px}',
    '#pvai-msgs .pvai-msg{margin:4px 0;padding:8px 12px;border-radius:12px;font-size:15px;line-height:1.65;max-width:90%;word-break:break-word;white-space:pre-wrap}',
    '#pvai-msgs .pvai-user{background:#1a5276;color:#fff;margin-left:auto}',
    '#pvai-msgs .pvai-ai{background:#eaf2f8;color:#333}',
    '#pvai-msgs .pvai-system{background:#fff3cd;color:#856404;text-align:center;max-width:100%;font-size:12px}',
    '#pvai-msgs .pvai-ai a{color:#1f6fa9}',
    '#pvai-msgs .pvai-msg.pvai-mdmsg{white-space:normal}',
    '#pvai-msgs .pvai-md p{margin:0 0 6px}',
    '#pvai-msgs .pvai-md p:last-child{margin-bottom:0}',
    '#pvai-msgs .pvai-md ul,#pvai-msgs .pvai-md ol{margin:4px 0 6px 18px;padding:0}',
    '#pvai-msgs .pvai-md li{margin:2px 0}',
    '#pvai-msgs .pvai-md .pvai-h{font-weight:700;color:#12405e;margin:6px 0 3px}',
    '#pvai-msgs .pvai-md hr{border:none;border-top:1px solid #d8e2ea;margin:6px 0}',
    '#pvai-msgs .pvai-md code{background:rgba(26,82,118,.09);border-radius:3px;padding:0 3px;font-family:Consolas,Menlo,monospace;font-size:12px}',
    '#pvai-msgs .pvai-md pre.pvai-pre{background:#f6f8fa;border:1px solid #e1e8ed;border-radius:6px;padding:6px 8px;margin:6px 0;overflow-x:auto;white-space:pre}',
    '#pvai-msgs .pvai-md pre.pvai-pre code{background:none;padding:0;font-size:11.5px}',
    '#pvai-msgs .pvai-md a{color:#1f6fa9;text-decoration:underline;text-underline-offset:2px;word-break:break-word}',
    '#pvai-msgs .pvai-cards{max-width:100%;margin:0 0 8px}',
    '.pvai-card{background:#fff;border:1px solid #dbe6ee;border-radius:8px;padding:8px 10px;margin:6px 0;font-size:12px;color:#233;line-height:1.45;box-shadow:0 1px 2px rgba(26,82,118,.05)}',
    '.pvai-card-head{display:flex;align-items:baseline;gap:6px;margin-bottom:6px;flex-wrap:wrap}',
    '.pvai-card-title{font-weight:700;color:#12405e;font-size:12.5px}',
    '.pvai-card-sub{color:#6b7b87;font-size:11px}',
    '.pvai-card-badge{margin-left:auto;background:#e8f1f7;color:#1a5276;border-radius:8px;padding:1px 6px;font-size:10px;white-space:nowrap}',
    '.pvai-kv{display:grid;grid-template-columns:78px 1fr;gap:3px 8px;font-size:11.5px;margin:0}',
    '.pvai-kv dt{color:#6b7b87;font-weight:400}',
    '.pvai-kv dd{margin:0;color:#223;word-break:break-word}',
    '.pvai-bar{display:flex;align-items:center;gap:6px;margin:3px 0;font-size:11px}',
    '.pvai-bar-label{width:86px;flex:none;color:#456;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}',
    '.pvai-bar-track{flex:1;height:8px;background:#edf2f6;border-radius:4px;overflow:hidden}',
    '.pvai-bar-fill{display:block;height:100%;background:linear-gradient(90deg,#1f6fa9,#2e9e8f);border-radius:4px;min-width:2px}',
    '.pvai-bar-val{width:46px;flex:none;text-align:right;color:#12405e;font-variant-numeric:tabular-nums}',
    '.pvai-card .pvai-tablescroll{overflow-x:auto}',
    '.pvai-card table{width:100%;border-collapse:collapse;font-size:10.5px;table-layout:auto}',
    '.pvai-card th{text-align:left;color:#456;font-weight:600;border-bottom:1px solid #e3ecf3;padding:2px 3px;white-space:nowrap}',
    '.pvai-card td{border-bottom:1px solid #f0f4f7;padding:3px;vertical-align:top;word-break:break-word}',
    '.pvai-card td.pvai-seq{font-family:Consolas,Menlo,monospace;font-size:10px;color:#345;white-space:pre-wrap;min-width:120px}',
    '.pvai-links{display:flex;flex-wrap:wrap;gap:4px;margin-top:6px}',
    '.pvai-links a{background:#eef5fa;border:1px solid #d6e5f0;border-radius:12px;padding:2px 8px;font-size:11px;color:#1a5276;text-decoration:none}',
    '.pvai-links a:hover{background:#1a5276;color:#fff}',
    '.pvai-photos{display:flex;gap:6px;flex-wrap:wrap}',
    '.pvai-photos a{display:block;width:84px;color:#456;font-size:10px;text-decoration:none}',
    '.pvai-photos img{width:84px;height:60px;object-fit:cover;border-radius:5px;border:1px solid #e1e8ed;display:block;margin-bottom:2px}',
    '.pvai-paper{padding:4px 0;border-bottom:1px solid #f0f4f7}',
    '.pvai-paper:last-child{border-bottom:none;padding-bottom:0}',
    '.pvai-paper a{font-weight:600;color:#1a5276;text-decoration:none;font-size:11.5px}',
    '.pvai-paper a:hover{text-decoration:underline}',
    '.pvai-paper-meta{color:#6b7b87;font-size:10.5px;margin-top:1px}',
    '#pvai-inputrow{display:flex;gap:8px;padding:10px 12px;border-top:1px solid #eee}',
    '#pvai-inputrow input{flex:1;padding:8px 12px;border:1px solid #dee2e6;border-radius:20px;font-size:13px;outline:none}',
    '#pvai-inputrow button{padding:6px 16px;background:linear-gradient(135deg,#1a5276,#1f6fa9);color:#fff;border:none;border-radius:20px;font-size:13px;cursor:pointer}',
    '#pvai-inputrow button.pvai-stopbtn{display:none;padding:6px 12px;background:#b03a2e;border-radius:20px}',
    '#pvai-inputrow button.pvai-stopbtn:not([hidden]){display:inline-block}',
    '#pvai-msgs .pvai-agent-status{font-size:11.5px;padding:4px 10px}',
    '.pvai-typing{display:flex;gap:4px;padding:8px 12px}',
    '.pvai-typing span{width:6px;height:6px;background:#999;border-radius:50%;animation:pvaiPulse 1.4s infinite ease-in-out}',
    '.pvai-typing span:nth-child(2){animation-delay:.2s}',
    '.pvai-typing span:nth-child(3){animation-delay:.4s}',
    '@keyframes pvaiPulse{0%,80%,100%{transform:scale(0)}40%{transform:scale(1)}}',
    '#pvai-panel.pvai-inline{position:static;right:auto;bottom:auto;width:100%;max-width:none;max-height:none;height:auto;flex:1;min-height:0;z-index:1;border-radius:12px;box-shadow:0 6px 24px rgba(26,82,118,.10);display:flex}',
    '#pvai-panel.pvai-inline #pvai-msgs{max-height:none;min-height:0;flex:1}',
    '#pvai-panel.pvai-inline #pvai-settings{flex:0 0 auto}',
    '#pvai-panel.pvai-inline #pvai-presets{display:none}',
    '.pvai-examples{margin:2px 0 6px;border:1px solid #e6eef4;border-radius:10px;background:#fbfdfe;padding:8px}',
    '.pvai-examples .ex-h{font-size:11px;font-weight:700;color:#1f6f63;margin:0 0 6px 2px}',
    '.pvai-example{display:flex;align-items:center;gap:8px;width:100%;text-align:left;background:#fff;border:1px solid #eef2f5;border-radius:8px;padding:6px 8px;margin:0 0 5px;cursor:pointer;font:inherit;color:inherit}',
    '.pvai-example:hover{border-color:#bcd8e8;box-shadow:0 2px 8px rgba(26,82,118,.08)}',
    '.pvai-example .n{flex:0 0 auto;width:18px;height:18px;border-radius:50%;background:#2e9e8b;color:#fff;font-size:10px;font-weight:700;display:flex;align-items:center;justify-content:center}',
    '.pvai-example .t{flex:1;min-width:0;display:flex;flex-direction:column;line-height:1.3}',
    '.pvai-example .t b{font-size:11.5px;color:#1a5276;font-weight:600}',
    '.pvai-example .t small{font-size:10.5px;color:#6b7b87;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}',
    '.pvai-example .go{flex:0 0 auto;font-size:10px;color:#1f6fa9;background:#eef5fa;border:1px solid #d6e5f0;border-radius:10px;padding:1px 7px}',
  ].join('\n');

  // ── DOM ──
  var I18N_TITLE = 'PVDP AI Assistant|PVDP AI 助手';
  var I18N_GREET = 'Ask about PVDP or type /status to check the snapshot and downloads.|你好，我是 PVDP 助手。输入 /status 可核对快照版本和下载状态。';
  var I18N_PH = 'Type a question...|输入你的问题…';
  var I18N_SEND = 'Send|发送';
  var I18N_AGENT = 'Agent|智能体';
  var I18N_AGENT_PH = 'Ask the agent: find a virus, query datasets, design primers, classify a FASTA, submit/export a job...|让智能体调用工具：查病毒、查数据集、设计引物、鉴定 FASTA、提交/导出任务…';
  var I18N_AGENT_ON = 'Agent mode: read-only tools run automatically; side-effecting jobs (submit/classify/design/cancel) wait for your confirmation. Task workflows are now built-in tools.|智能体模式：只读工具自动执行；有副作用的任务（提交/鉴定/设计/取消）会先请求确认。原任务模式功能已并入工具。';
  var I18N_AGENT_OFF = 'Agent mode off. Press Send to ask the chat assistant.|已退出智能体模式。按“发送”向聊天助手提问。';
  var I18N_AGENT_CONFIRM = 'Confirmation required before running:|执行前需要确认：';
  var I18N_AGENT_RUN = 'Run pending calls|执行待确认调用';
  var I18N_AGENT_STEPS = 'Tool steps|工具步骤';
  var I18N_AGENT_NO_TOOL = 'Agent mode is not enabled on this server (HTTP 404).|服务器未启用智能体模式 (HTTP 404)。';
  var I18N_AGENT_FAIL = 'Agent request failed (HTTP |智能体请求失败 (HTTP ';
  var I18N_RUNNING = 'Running...|运行中…';
  // ── Research (multi-step, bounded, read-only) ──
  var I18N_RESEARCH = 'Research|研究';
  var I18N_RESEARCH_META = 'Bounded read-only research · up to |受限只读研究 · 最多 ';
  var I18N_RESEARCH_META_STEPS = ' steps · web evidence: | 步 · 网页证据：';
  var I18N_TRACE = 'Trace|轨迹';
  var I18N_TRACE_STEPS = ' steps)| 步）';
  var I18N_TERMINATION = 'Termination: |结束状态：';
  var I18N_INSUFFICIENT = 'insufficient evidence|证据不足';
  var I18N_MAXSTEPS = 'step budget reached|达到步数上限';
  var I18N_ANSWERED = 'answer|已作答';
  var I18N_CITATIONS = 'Citation links|引用链接';

  function el(tag, cls, text) {
    var e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text != null) e.textContent = text;
    return e;
  }

  // Match the home banner on pages with and without pvdp-interior.css.
  if (!INLINE) {
    var leaf = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 110" fill="none" stroke="#168677" stroke-opacity=".14" stroke-width="1.1">' +
      '<path fill="#70ceb2" fill-opacity=".07" d="M-15 113Q0 42 94 3Q89 97-15 113Z"/>' +
      '<path d="M-8 113Q39 77 94 3M8 100Q9 72 23 55M8 100Q42 96 61 81M26 82Q27 56 42 39M26 82Q56 76 76 60M42 62Q45 39 60 26M42 62Q69 54 85 38M60 42Q65 24 78 14M60 42Q81 33 91 22"/></svg>';
    var network = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 130 110" fill="none" stroke="#448dc2" opacity=".16">' +
      '<path d="M28-4 4 32l29 48h57l29-48L96-5M4 32l86 48 28 44M33 80l49-86M4 128l29-48 86-48"/>' +
      '<g fill="#448dc2"><circle cx="4" cy="32" r="3"/><circle cx="33" cy="80" r="5"/><circle cx="90" cy="80" r="4"/><circle cx="119" cy="32" r="3"/><circle cx="61" cy="31" r="2.5"/></g></svg>';
    css += `
    html body button#pvai-btn[aria-controls] {
      box-sizing:border-box; padding:2px; border:2px solid white; background:linear-gradient(112deg,#b4e9e0,#edfffc 48%,#cde6ff);
      box-shadow:0 0 0 1px #a7d7d5,0 5px 16px #103f6033;
    }
    html body button#pvai-btn[aria-controls]:hover { box-shadow:0 0 0 2px #61b8ae,0 6px 18px #103f6038 }
    html body button#pvai-btn[aria-controls].pvai-noimg { color:#123960 }
    #pvai-panel:not(.pvai-inline) {
      box-sizing:border-box; width:464px; border:1px solid #bfd6e4; border-radius:15px; box-shadow:0 10px 40px #11344d29;
      color:#28485f; font:14px/1.5 var(--pv-ui,"Segoe UI",system-ui,sans-serif); text-align:left;
    }
    #pvai-panel:not(.pvai-inline) .pvai-header {
      flex:none; flex-wrap:wrap; gap:10px; padding:12px 15px; border-radius:14px 14px 0 0; border-bottom:1px solid #cce3e8;
      font-size:17px; color:#123960; background:
        url("data:image/svg+xml,${encodeURIComponent(leaf)}") -32px bottom / auto 100% no-repeat,
        url("data:image/svg+xml,${encodeURIComponent(network)}") right 12% center / auto 100% no-repeat,
        linear-gradient(112deg,#e4f5f2,#f5fcff 42%,#edf5ff);
    }
    #pvai-panel:not(.pvai-inline) .pvai-header .pvai-avatar { width:32px; height:32px; background:none }
    #pvai-panel:not(.pvai-inline) .pvai-header .pvai-ttl { font-weight:700; letter-spacing:-.02em }
    #pvai-panel .pvai-name { color:#007a6e; white-space:nowrap }
    #pvai-panel .pvai-name b { color:#123960; font-weight:inherit }
    #pvai-panel #pvai-tasks { border:1px solid #addad4; background:#f3fffc; color:#00675e; letter-spacing:normal }
    #pvai-panel:not(.pvai-inline) .pvai-header .pvai-btns { display:flex; align-items:center; width:100%; gap:6px; flex-wrap:wrap }
    #pvai-panel:not(.pvai-inline) .pvai-header .pvai-btns .pvai-modes { margin:0 }
    #pvai-panel:not(.pvai-inline) .pvai-header .pvai-mode-menu { left:0; right:auto }
    #pvai-panel:not(.pvai-inline) .pvai-header .pvai-btns :is(button.pvai-taskbtn,button.pvai-mode-cur) {
      margin:0; border:1px solid #bfd8e1; background:#ffffffed; color:#23465f; border-radius:8px;
      min-height:32px; padding:4px 11px; font:600 13px/1.35 var(--pv-ui,"Segoe UI",system-ui,sans-serif);
    }
    #pvai-panel:not(.pvai-inline) .pvai-header .pvai-btns :is(button.pvai-taskbtn,button.pvai-mode-cur):is(:hover,.on,[aria-expanded=true]) { background:#d8f3ec; color:#005f58; border-color:#80c3b8 }
    #pvai-panel:not(.pvai-inline) .pvai-header .pvai-btns > button:not(.pvai-taskbtn) {
      display:inline-grid; place-items:center; width:32px; height:32px; margin:0; padding:0; border-radius:8px; color:#31556d;
    }
    #pvai-panel:not(.pvai-inline) .pvai-header .pvai-btns > button[data-pvai=refresh] { margin-left:auto }
    #pvai-panel:not(.pvai-inline) .pvai-header .pvai-btns > button[data-pvai=refresh]::after { content:none }
    #pvai-panel:not(.pvai-inline) .pvai-header .pvai-btns > button:not(.pvai-taskbtn):is(:hover,[aria-expanded=true]) { background:#d9efed; color:#00665f }
    #pvai-panel:not(.pvai-inline) #pvai-presets {
      display:grid; grid-template-columns:repeat(2,minmax(0,1fr)); gap:7px; padding:12px 14px;
      background:#f6fafc; border-color:#deebf0; min-height:0; max-height:min(230px,30vh); overflow-y:auto; flex:0 1 auto;
    }
    #pvai-panel:not(.pvai-inline) #pvai-presets:empty { display:none }
    #pvai-panel:not(.pvai-inline) #pvai-presets .pvai-pq {
      min-width:0; max-width:none; padding:8px 10px; white-space:normal; overflow-wrap:anywhere; text-align:left;
      font:13px/1.42 var(--pv-ui,"Segoe UI",system-ui,sans-serif); color:#24485f; border:1px solid #d8e7ee; border-radius:8px;
    }
    #pvai-panel:not(.pvai-inline) #pvai-presets .pvai-pq:is(:hover,:focus-visible) { background:white; color:#00635b; border-color:#69b6aa }
    #pvai-panel:not(.pvai-inline) #pvai-msgs { flex:1 1 auto; min-height:74px; padding:10px 14px; max-height:none; overscroll-behavior:contain }
    #pvai-panel:not(.pvai-inline) #pvai-msgs .pvai-system[data-i18n] { text-align:left; color:#135961; background:#edf8f6; font-size:13px }
    #pvai-panel:not(.pvai-inline) #pvai-inputrow { flex:none; padding:12px 14px; border-color:#d9e9ef }
    #pvai-panel:not(.pvai-inline) #pvai-inputrow :is(input,button) { border-radius:9px; min-height:40px; box-sizing:border-box; font-size:14px }
    #pvai-panel:not(.pvai-inline) #pvai-inputrow input { background:#f9fcfd; border-color:#bad5df }
    #pvai-panel:not(.pvai-inline) #pvai-inputrow #pvai-send { background:#00776d; color:white; font-weight:600 }
    #pvai-panel:not(.pvai-inline) #pvai-inputrow #pvai-send:hover { background:#005e57 }
    @media(max-width:520px) {
      #pvai-panel:not(.pvai-inline) .pvai-header { font-size:16px; padding:10px; gap:8px }
      #pvai-panel:not(.pvai-inline) .pvai-header .pvai-btns { gap:4px }
      #pvai-panel:not(.pvai-inline) .pvai-header .pvai-btns :is(button.pvai-taskbtn,button.pvai-mode-cur) { font-size:12px; padding-inline:6px }
      #pvai-panel:not(.pvai-inline) #pvai-presets { grid-template-columns:minmax(0,1fr); max-height:min(220px,30vh) }
      #pvai-panel:not(.pvai-inline) #pvai-inputrow input { font-size:16px }
    }
    @media(max-width:370px) {
      #pvai-panel:not(.pvai-inline) .pvai-header .pvai-avatar { width:24px; height:24px }
      #pvai-panel:not(.pvai-inline) .pvai-header .pvai-btns > button:not(.pvai-taskbtn) { width:26px }
    }
`;
  }

  var style = document.createElement('style');
  style.textContent = css;
  document.head.appendChild(style);

  var btn = el('button', '');
  btn.id = 'pvai-btn';
  btn.title = t('AI Assistant', 'AI 助手');
  btn.setAttribute('data-i18n-title', 'AI Assistant|AI 助手');
  btn.setAttribute('aria-label', btn.title);
  btn.setAttribute('data-i18n-aria', 'AI Assistant|AI 助手');
  btn.setAttribute('aria-controls', 'pvai-panel');
  btn.setAttribute('aria-expanded', 'false');
  var mimg = new Image();
  mimg.draggable = false;
  mimg.alt = '';
  mimg.src = '/assets/brand/mascot.png';
  mimg.onerror = function(){ btn.textContent = 'AI'; btn.classList.add('pvai-noimg'); };
  btn.appendChild(mimg);

  var panel = el('div', '');
  panel.id = 'pvai-panel';
  if (!INLINE) {
    panel.setAttribute('role', 'region');
    panel.setAttribute('data-i18n-aria', I18N_TITLE);
    panel.setAttribute('aria-label', t('PVDP AI Assistant', 'PVDP AI 助手'));
  }
  panel.innerHTML =
    '<div class="pvai-header"><span class="pvai-ttl"><img class="pvai-avatar" src="/assets/brand/mascot.png" alt="" onerror="this.remove()"><span data-i18n="' + I18N_TITLE + '">' + t('PVDP AI Assistant', 'PVDP AI 助手') + '</span></span>' +
    '<span class="pvai-btns"><span class="pvai-modes" data-pvai="modes">' +
    '<button type="button" data-pvai="mode-toggle" class="pvai-mode-cur" aria-haspopup="menu" aria-expanded="false" data-i18n-title="Answer mode|回答模式" title="' + t('Answer mode: Auto', '回答模式：自动') + '"><span data-pvai="mode-cur-label">' + t('Auto', '自动') + '</span><span class="pvai-mode-caret" aria-hidden="true">▾</span></button>' +
    '<span class="pvai-mode-menu" role="menu">' +
    '<button type="button" data-pvai="mode-auto" class="pvai-mode on" role="menuitemradio" aria-checked="true" data-i18n="Auto|自动" data-i18n-title="Auto: route by intent|自动：按问题类型路由" title="' + t('Auto: route by intent', '自动：按问题类型路由') + '">' + t('Auto', '自动') + '</button>' +
    '<button type="button" data-pvai="mode-site" class="pvai-mode" role="menuitemradio" aria-checked="false" data-i18n="Site|站内" data-i18n-title="Site Assistant: live DB + navigation|站内助手：实时数据库 + 站内导航" title="' + t('Site Assistant: live DB + navigation', '站内助手：实时数据库 + 站内导航') + '">' + t('Site', '站内') + '</button>' +
    '<button type="button" data-pvai="mode-deep" class="pvai-mode" role="menuitemradio" aria-checked="false" data-i18n="Deep|深度" data-i18n-title="KB Q&A: evidence + citations|知识库深度问答：证据 + 引用" title="' + t('KB Q&A: evidence + citations', '知识库深度问答：证据 + 引用') + '">' + t('Deep', '深度') + '</button>' +
    '</span></span>' +
    '<button data-pvai="agent" class="pvai-taskbtn" data-i18n="' + I18N_AGENT + '" data-i18n-title="Agent mode: LLM tool calling|智能体模式：LLM 工具调用" title="' + t('Agent mode: LLM tool calling', '智能体模式：LLM 工具调用') + '">' + t('Agent', '智能体') + '</button>' +
    '<button type="button" data-pvai="ui-copilot" class="pvai-taskbtn pvai-uibtn" data-i18n="UI Copilot|页面助手" data-i18n-title="UI Copilot: page controls (Analyze / Local Workbench / Help only; confirmation-gated)|页面助手：页面控件操作（仅分析页 / 本地工作区 / 帮助页；危险操作需确认）" title="' + t('UI Copilot: page controls (Analyze / Local Workbench / Help only; confirmation-gated)', '页面助手：页面控件操作（仅分析页 / 本地工作区 / 帮助页；危险操作需确认）') + '">' + t('UI Copilot', '页面助手') + '</button>' +
    '<button type="button" data-pvai="refresh" data-i18n-aria="Clear conversation|清空对话" aria-label="' + t('Clear conversation', '清空对话') + '" data-i18n-title="Clear conversation|清空对话，重新开始" title="' + t('Clear conversation', '清空对话，重新开始') + '">🔄</button>' +
    '<button type="button" data-pvai="settings" aria-expanded="false" aria-controls="pvai-settings" data-i18n-title="Settings|设置" data-i18n-aria="Settings|设置" title="' + t('Settings', '设置') + '" aria-label="' + t('Settings', '设置') + '">⚙</button>' +
    '<button type="button" data-pvai="close" data-i18n-title="Close assistant|关闭助手" data-i18n-aria="Close assistant|关闭助手" title="' + t('Close assistant', '关闭助手') + '" aria-label="' + t('Close assistant', '关闭助手') + '">×</button></span></div>' +
    '<div id="pvai-settings"><div class="pvai-row">' +
    '<input id="pvai-key" data-i18n-aria="Optional API key|可选 API 密钥" aria-label="' + t('Optional API key', '可选 API 密钥') + '" type="password" placeholder="DeepSeek API Key (optional)" data-i18n-ph="DeepSeek API Key (optional)|DeepSeek API 密钥（可选）">' +
    '<input id="pvai-model" data-i18n-aria="Model|模型" aria-label="' + t('Model', '模型') + '" value="deepseek-chat" style="width:120px;flex:none">' +
    '<button id="pvai-save" data-i18n="Save|保存">' + t('Save', '保存') + '</button>' +
    '<a href="/agent/" target="_blank" rel="noopener" data-i18n="Agent workspace|智能体工作区" style="font-size:13px;color:#006c62;background:#e6f6f2;padding:5px 8px;border-radius:8px;margin-left:6px;white-space:nowrap">' + t('Agent workspace', '智能体工作区') + ' ↗</a>' +
    '</div></div>' +
    '<div id="pvai-presets"></div>' +
    '<div id="pvai-msgs"></div>' +
    '<div id="pvai-inputrow"><input id="pvai-input" data-i18n-aria="Message PVDP AI|向 PVDP AI 提问" aria-label="' + t('Message PVDP AI', '向 PVDP AI 提问') + '" placeholder="' + t(I18N_PH.split('|')[0], I18N_PH.split('|')[1]) + '" data-i18n-ph="' + I18N_PH + '">' +
    '<button type="button" id="pvai-stop" data-i18n="Stop|停止" data-pvai="stop" class="pvai-stopbtn" hidden>' + t('Stop', '停止') + '</button>' +
    '<button id="pvai-send" data-i18n="Send|发送">' + t(I18N_SEND.split('|')[0], I18N_SEND.split('|')[1]) + '</button></div>';

  if (INLINE) {
    panel.className = 'pvai-inline';
    panel.style.display = 'flex';
    mountEl.appendChild(panel);
    var closeBtn = panel.querySelector('[data-pvai="close"]');
    if (closeBtn) closeBtn.style.display = 'none';
  } else {
    var heading = panel.querySelector('.pvai-ttl > span');
    heading.removeAttribute('data-i18n');
    heading.className = 'pvai-name';
    heading.innerHTML = '<b>PVDP</b> <span data-i18n="AI Assistant|AI 助手">' + t('AI Assistant', 'AI 助手') + '</span>';
    var icon = '<svg aria-hidden="true" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">';
    panel.querySelector('[data-pvai="refresh"]').innerHTML = icon + '<path d="M3 11a9 9 0 1 1 2.6 7.4M3 4v7h7"/></svg>';
    panel.querySelector('[data-pvai="settings"]').innerHTML = icon + '<circle cx="12" cy="12" r="3.2"/><path d="M10 2h4l.7 2.5 2.2 1.3 2.5-.6 2 3.5-1.8 2v2.6l1.8 2-2 3.5-2.5-.6-2.2 1.3L14 22h-4l-.7-2.5-2.2-1.3-2.5.6-2-3.5 1.8-2v-2.6l-1.8-2 2-3.5 2.5.6 2.2-1.3Z"/></svg>';
    document.body.appendChild(btn);
    document.body.appendChild(panel);
  }

  var msgs = panel.querySelector('#pvai-msgs');
  var input = panel.querySelector('#pvai-input');
  if (input) {
    // Chrome can restore the saved account email into this chat box.  Keep it
    // readonly until the user interacts, then still reject a bare email value
    // unless the user actually typed/pasted it.
    input.readOnly = true;
    ['focus', 'mousedown', 'keydown', 'touchstart'].forEach(function (ev) {
      input.addEventListener(ev, function () { input.readOnly = false; }, { passive: true });
    });
    ['keydown', 'paste', 'beforeinput'].forEach(function (ev) {
      input.addEventListener(ev, function () { input.dataset.pvdbTyped = '1'; }, { passive: true });
    });
    input.addEventListener('input', function () {
      if (/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(input.value.trim()) && input.dataset.pvdbTyped !== '1') {
        input.value = '';
      }
    });
  }
  var conv = [];
  var greetEl = null;   // greeting bubble, refreshed on language switch while conv is empty
  var open = INLINE;
  var busy = false;
  var agentAbort = null;
  var agentStreamBubble = null;
  var agentStreamText = '';
  var agentStatusEl = null;
  var agentStopped = false;
  var agentMode = false;
  var agentHintShown = false;
  var agentBtn = panel.querySelector('[data-pvai="agent"]');
  var aiMode = 'auto';          // auto | site | deep
  var kbMode = false;           // kept for sendKb compatibility
  var kbHintShown = false;
  var modesWrap = panel.querySelector('[data-pvai="modes"]');
  var modeToggle = panel.querySelector('[data-pvai="mode-toggle"]');
  var modeCurLabel = panel.querySelector('[data-pvai="mode-cur-label"]');
  var modeBtns = panel.querySelectorAll('.pvai-mode-menu .pvai-mode');
  var MODE_LABELS = { auto: ['Auto', '自动'], site: ['Site', '站内'], deep: ['Deep', '深度'] };

  function closeModeMenu() {
    if (modesWrap) modesWrap.classList.remove('open');
    if (modeToggle) modeToggle.setAttribute('aria-expanded', 'false');
  }

  function pick(en, zh) {
    return (lang() === 'zh' && zh) ? zh : (en || zh || '');
  }

  function readJsonResponse(r) {
    return r.text().then(function (tx) {
      var d = null;
      try { d = JSON.parse(tx); } catch (e) {}
      return { status: r.status, data: d };
    });
  }

  function modePh(m) {
    if (m === 'deep') return 'KB Q&A|知识库问答';
    if (m === 'site') return 'Ask about a module, counts, primers, quarantine…|问模块、计数、引物、检疫…';
    return I18N_PH;
  }
  function setPh(ph) {
    input.setAttribute('data-i18n-ph', ph);
    input.placeholder = t(ph.split('|')[0], ph.split('|')[1]);
  }
  function syncModeButtons() {
    for (var i = 0; i < modeBtns.length; i++) {
      var b = modeBtns[i];
      var on = b.getAttribute('data-pvai') === 'mode-' + aiMode;
      if (on) b.classList.add('on'); else b.classList.remove('on');
      b.setAttribute('aria-checked', on ? 'true' : 'false');
    }
    var lb = MODE_LABELS[aiMode] || MODE_LABELS.auto;
    if (modeCurLabel) modeCurLabel.textContent = t(lb[0], lb[1]);
    if (modeToggle) modeToggle.setAttribute('title', t('Answer mode: ', '回答模式：') + t(lb[0], lb[1]));
  }
  function setAiMode(m, silent) {
    aiMode = (m === 'site' || m === 'deep') ? m : 'auto';
    kbMode = (aiMode === 'deep');
    if (aiMode !== 'auto' && agentMode) {
      agentMode = false;
      if (agentBtn) agentBtn.classList.remove('on');
    }
    syncModeButtons();
    closeModeMenu();
    setPh(agentMode ? I18N_AGENT_PH : modePh(aiMode));
    if (aiMode === 'deep' && !kbHintShown && !silent) {
      kbHintShown = true;
      var hint = addMsg('system', t(
        'KB mode: answers come from the plant-virus knowledge base with [n] citations.',
        '知识库模式：回答来自植物病毒知识库，带 [n] 引用标注。'));
    }
    if (open) input.focus();
  }
  function setAgentMode(on) {
    agentMode = !!on;
    closeModeMenu();
    if (agentMode) {
      if (aiMode !== 'auto') {
        aiMode = 'auto';
        kbMode = false;
        syncModeButtons();
      }
    }
    if (agentBtn) {
      if (agentMode) agentBtn.classList.add('on'); else agentBtn.classList.remove('on');
    }
    setPh(agentMode ? I18N_AGENT_PH : modePh(aiMode));
    if (agentMode && !agentHintShown) {
      agentHintShown = true;
      var hint = addMsg('system', t(I18N_AGENT_ON.split('|')[0], I18N_AGENT_ON.split('|')[1]));
      hint.setAttribute('data-i18n', I18N_AGENT_ON);
    }
    if (open) input.focus();
  }

  // ── Minimal safe Markdown for assistant answers ──
  // The model emits **bold**, *italic*, `code`, [label](url), bare URLs and
  // same-site paths such as /primers/. Source text is HTML-escaped before any
  // tag is generated, so model output can never inject markup; anchors only
  // keep http(s) and root-relative hrefs (see safeHref).
  var MD_SLOT_OPEN = '\uE000';
  var MD_SLOT_CLOSE = '\uE001';

  function mdEscape(s) {
    return String(s == null ? '' : s)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;');
  }

  function mdAnchor(href, labelHtml) {
    return safeHref(href)
      ? '<a href="' + href + '" target="_blank" rel="noopener">' + labelHtml + '</a>'
      : labelHtml;
  }

  function mdInline(text) {
    var slots = [];
    function keep(html) { slots.push(html); return MD_SLOT_OPEN + (slots.length - 1) + MD_SLOT_CLOSE; }
    function trailingPunct(url) {
      var m = url.match(/[.,;:!?\])]+$/);
      return m ? m[0] : '';
    }

    var s = mdEscape(text);

    // inline code first, so ** or _ inside it is left alone
    s = s.replace(/`([^`\n]+)`/g, function (m, code) {
      return keep('<code>' + code + '</code>');
    });

    // [label](url) — unsafe protocols keep the original text
    s = s.replace(/\[([^\]\n]+)\]\(([^)\s]+)\)/g, function (m, label, href) {
      return safeHref(href) ? keep(mdAnchor(href, label)) : m;
    });

    // bare http(s) URLs — trailing punctuation stays outside the anchor
    s = s.replace(/(^|[\s(（])(https?:\/\/[^\s<>"']+)/g, function (m, pre, url) {
      var tail = trailingPunct(url);
      if (tail) url = url.slice(0, url.length - tail.length);
      if (url.length < 9) return m;
      return pre + keep(mdAnchor(url, url)) + tail;
    });

    // same-site paths with a query string: /search?q=...
    s = s.replace(/(^|[\s(（·—:：])(\/[A-Za-z][A-Za-z0-9_.\-\/]*\?[^\s<>"']+)/g, function (m, pre, path) {
      var tail = trailingPunct(path);
      if (tail) path = path.slice(0, path.length - tail.length);
      if (path.length < 3) return m;
      return pre + keep(mdAnchor(path, path)) + tail;
    });

    // same-site paths that end with a slash: /reference/, /primers/
    s = s.replace(/(^|[\s(（·—:：])(\/(?!\/)[A-Za-z][A-Za-z0-9_.\-]*(?:\/[A-Za-z0-9_.\-]+)*\/)(?=$|[\s),.;:!?，。；：！？"”』」])/g, function (m, pre, path) {
      return pre + keep(mdAnchor(path, path));
    });

    s = s.replace(/\*\*([^*\n]+)\*\*/g, '<strong>$1</strong>');
    s = s.replace(/__([^_\n]+)__/g, '<strong>$1</strong>');
    s = s.replace(/~~([^~\n]+)~~/g, '<del>$1</del>');
    s = s.replace(/(^|[^*\w])\*([^*\n]+)\*(?![*\w])/g, '$1<em>$2</em>');
    s = s.replace(/(^|[\s(])_([^_\n]+)_(?=[\s).,;:!?]|$)/g, '$1<em>$2</em>');

    return s.replace(/\uE000(\d+)\uE001/g, function (m, n) {
      var hit = slots[+n];
      return hit == null ? '' : hit;
    });
  }

  function mdToHtml(text) {
    var lines = String(text == null ? '' : text).replace(/\r\n?/g, '\n').split('\n');
    var out = [];
    var para = [];
    var i = 0;

    function flush() {
      if (!para.length) return;
      out.push('<p>' + para.map(mdInline).join('<br>') + '</p>');
      para = [];
    }

    function takeList(re) {
      var items = [];
      while (i < lines.length && re.test(lines[i])) {
        var buf = [lines[i].replace(re, '$1')];
        i++;
        while (i < lines.length && lines[i].trim() &&
               !/^\s*[-*+•]\s+/.test(lines[i]) && !/^\s*\d+[.)]\s+/.test(lines[i]) &&
               !/^\s*#{1,6}\s+/.test(lines[i]) && !/^\s*```/.test(lines[i])) {
          buf.push(lines[i]);
          i++;
        }
        items.push('<li>' + buf.map(mdInline).join('<br>') + '</li>');
      }
      return items.join('');
    }

    while (i < lines.length) {
      var line = lines[i];

      if (/^\s*```/.test(line)) {
        flush();
        i++;
        var code = [];
        while (i < lines.length && !/^\s*```/.test(lines[i])) { code.push(lines[i]); i++; }
        if (i < lines.length) i++;
        out.push('<pre class="pvai-pre"><code>' + mdEscape(code.join('\n')) + '</code></pre>');
        continue;
      }

      if (!line.trim()) { flush(); i++; continue; }

      var hm = line.match(/^\s*#{1,6}\s+(.+?)\s*#*\s*$/);
      if (hm) { flush(); out.push('<div class="pvai-h">' + mdInline(hm[1]) + '</div>'); i++; continue; }

      if (/^\s*(?:[-*_])\s*(?:[-*_])\s*(?:[-*_])[\s\-*_]*$/.test(line)) {
        flush(); out.push('<hr>'); i++; continue;
      }

      if (/^\s*[-*+•]\s+/.test(line)) {
        flush(); out.push('<ul>' + takeList(/^\s*[-*+•]\s+(.*)$/) + '</ul>'); continue;
      }
      if (/^\s*\d+[.)]\s+/.test(line)) {
        flush(); out.push('<ol>' + takeList(/^\s*\d+[.)]\s+(.*)$/) + '</ol>'); continue;
      }

      para.push(line);
      i++;
    }
    flush();
    return out.join('');
  }

  // ── Structured answer cards (the "blocks" array from /api/chat) ──
  // Every value is written with textContent and every href goes through
  // safeHref, so database/model text cannot inject markup or a bad scheme.
  function cardHead(card, b, badge) {
    if (!b.title && !b.subtitle) return;
    var head = el('div', 'pvai-card-head');
    if (b.title) head.appendChild(el('span', 'pvai-card-title', String(b.title)));
    if (b.subtitle) head.appendChild(el('span', 'pvai-card-sub', String(b.subtitle)));
    if (badge) head.appendChild(el('span', 'pvai-card-badge', String(badge)));
    card.appendChild(head);
  }

  function kvList(fields) {
    var dl = el('dl', 'pvai-kv');
    (fields || []).forEach(function (f) {
      if (!f) return;
      dl.appendChild(el('dt', '', String(f.label || '')));
      dl.appendChild(el('dd', '', String(f.value == null ? '' : f.value)));
    });
    return dl;
  }

  function linksRow(links) {
    var box = el('div', 'pvai-links');
    (links || []).forEach(function (l) {
      if (!l) return;
      var href = safeHref(l.href);
      if (!href) return;
      var a = el('a', '', String(l.label || href));
      a.href = href;
      a.target = '_blank';
      a.rel = 'noopener';
      box.appendChild(a);
    });
    return box.childElementCount ? box : null;
  }

  function renderBlock(b) {
    if (!b || typeof b !== 'object') return null;
    var card = el('div', 'pvai-card');
    var type = b.type;

    if (type === 'links') {
      cardHead(card, b);
      var lr = linksRow(b.items);
      if (!lr) return null;
      card.appendChild(lr);
      return card;
    }

    if (type === 'species') {
      cardHead(card, b);
      if (b.fields && b.fields.length) card.appendChild(kvList(b.fields));
      var lr = linksRow(b.links);
      if (lr) card.appendChild(lr);
      return card;
    }

    if (type === 'stats' || type === 'fields') {
      cardHead(card, b);
      var items = type === 'stats' ? b.items : b.fields;
      var kv = el('dl', 'pvai-kv');
      var n = 0;
      (items || []).forEach(function (it) {
        if (!it) return;
        kv.appendChild(el('dt', '', String(it.label || '')));
        kv.appendChild(el('dd', '', String(it.value == null ? '' : it.value)));
        n++;
      });
      if (!n) return null;
      card.appendChild(kv);
      return card;
    }

    if (type === 'bars') {
      cardHead(card, b);
      var rows = (b.items || []).filter(function (x) { return x && !isNaN(+x.value); });
      if (!rows.length) return null;
      var max = 0;
      rows.forEach(function (x) { max = Math.max(max, +x.value); });
      max = max || 1;
      rows.forEach(function (x) {
        var row = el('div', 'pvai-bar');
        row.appendChild(el('span', 'pvai-bar-label', String(x.label || '')));
        var track = el('span', 'pvai-bar-track');
        var fill = el('span', 'pvai-bar-fill');
        fill.style.width = Math.max(2, Math.round(100 * (+x.value) / max)) + '%';
        track.appendChild(fill);
        row.appendChild(track);
        row.appendChild(el('span', 'pvai-bar-val', String(x.value)));
        card.appendChild(row);
      });
      return card;
    }

    if (type === 'table') {
      cardHead(card, b);
      var cols = b.columns || [];
      var body = b.rows || [];
      if (!cols.length || !body.length) return null;
      var mono = Array.isArray(b.mono) ? b.mono : [];
      var scroll = el('div', 'pvai-tablescroll');
      var tbl = document.createElement('table');
      var thead = document.createElement('thead');
      var htr = document.createElement('tr');
      cols.forEach(function (c) { htr.appendChild(el('th', '', String(c))); });
      thead.appendChild(htr);
      tbl.appendChild(thead);
      var tbody = document.createElement('tbody');
      body.forEach(function (r) {
        var tr = document.createElement('tr');
        (r || []).forEach(function (cell, ci) {
          tr.appendChild(el('td', mono.indexOf(ci) !== -1 ? 'pvai-seq' : '',
            String(cell == null ? '' : cell)));
        });
        tbody.appendChild(tr);
      });
      tbl.appendChild(tbody);
      scroll.appendChild(tbl);
      card.appendChild(scroll);
      return card;
    }

    if (type === 'photos') {
      cardHead(card, b);
      var wall = el('div', 'pvai-photos');
      (b.items || []).forEach(function (it) {
        if (!it) return;
        var thumb = safeHref(it.thumb);
        if (!thumb) return;
        var a = el('a', '');
        a.href = safeHref(it.href) || thumb;
        a.target = '_blank';
        a.rel = 'noopener';
        var img = document.createElement('img');
        img.src = thumb;
        img.loading = 'lazy';
        img.alt = String(it.caption || 'symptom');
        a.appendChild(img);
        if (it.caption) a.appendChild(el('span', '', String(it.caption)));
        wall.appendChild(a);
      });
      if (!wall.childElementCount) return null;
      card.appendChild(wall);
      return card;
    }

    if (type === 'papers') {
      var list = (b.items || []).filter(function (p) { return p && p.title; });
      if (!list.length) return null;
      cardHead(card, b, list.length + (b.badgeUnit ? ' ' + b.badgeUnit : ''));
      list.forEach(function (p) {
        var row = el('div', 'pvai-paper');
        var href = safeHref(p.href);
        if (href) {
          var a = el('a', '', String(p.title));
          a.href = href;
          a.target = '_blank';
          a.rel = 'noopener';
          row.appendChild(a);
        } else {
          row.appendChild(el('div', '', String(p.title)));
        }
        var meta = [];
        if (p.year) meta.push(String(p.year));
        if (p.author) meta.push(String(p.author));
        if (p.journal) meta.push(String(p.journal));
        if (p.doi) meta.push('DOI ' + p.doi);
        if (meta.length) row.appendChild(el('div', 'pvai-paper-meta', meta.join(' · ')));
        card.appendChild(row);
      });
      return card;
    }

    return null;
  }

  function renderBlocks(list) {
    if (!Array.isArray(list) || !list.length) return null;
    var wrap = el('div', 'pvai-cards');
    list.forEach(function (b) {
      var card = renderBlock(b);
      if (card) wrap.appendChild(card);
    });
    return wrap.childElementCount ? wrap : null;
  }

  function addMsg(role, text, blocks) {
    var isUser = role === 'user';
    var d = el('div', 'pvai-msg pvai-' + (isUser ? 'user' : role === 'ai' ? 'ai' : 'system'));
    if (isUser) {
      d.textContent = text == null ? '' : text;
    } else {
      d.className += ' pvai-mdmsg';
      d.innerHTML = '<div class="pvai-md">' + mdToHtml(text) + '</div>';
    }
    msgs.appendChild(d);
    // Cards returned by /api/chat (species facts, primer charts, links, papers)
    if (!isUser) {
      var cards = renderBlocks(blocks);
      if (cards) msgs.appendChild(cards);
    }
    msgs.scrollTop = msgs.scrollHeight;
    return d;
  }

  function showTyping() {
    var d = el('div', 'pvai-typing');
    d.id = 'pvai-typing';
    d.innerHTML = '<span></span><span></span><span></span>';
    msgs.appendChild(d);
    msgs.scrollTop = msgs.scrollHeight;
  }
  function hideTyping() { var tEl = document.getElementById('pvai-typing'); if (tEl) tEl.remove(); }

  // preset chips
  var presetBox = panel.querySelector('#pvai-presets');
  presets.forEach(function (p) {
    var label = Array.isArray(p) ? (lang() === 'zh' ? p[1] : p[0]) : p;
    var chip = el('button', 'pvai-pq', label);
    chip.setAttribute('data-i18n', Array.isArray(p) ? (p[0] + '|' + p[1]) : p);
    chip.onclick = function () { input.value = Array.isArray(p) ? p[0] : p; send(); };
    presetBox.appendChild(chip);
  });

  function toggle(fromTouch) {
    if (INLINE) { if (input) input.focus(); return; }
    open = !open;
    panel.style.display = open ? 'flex' : 'none';
    btn.setAttribute('aria-expanded', String(open));
    if (!open) { closeModeMenu(); btn.focus({ preventScroll: true }); }
    if (!open && panel.classList.contains('pvai-show-tasks')) window.PVDB_tasks.toggle(false);
    if (open) positionPanel();
    if (open && !msgs.childElementCount) {
      greetEl = addMsg('system', t(I18N_GREET.split('|')[0], I18N_GREET.split('|')[1]));
      greetEl.setAttribute('data-i18n', I18N_GREET);
    }
    if (open && fromTouch !== true && !panel.classList.contains('pvai-show-tasks')) input.focus();
  }

  var uiCopilotBtn = panel.querySelector('[data-pvai="ui-copilot"]');
  var uiCopilotLoading = false;
  function uiCopilotAllowedPage() {
    var p = '';
    try { p = String(window.location.pathname || ''); } catch (e) {}
    return p === '/analyze/' || p === '/analyze' || p === '/local-workbench.html' ||
      p === '/help/' || p === '/help' || p === '/help/index.html';
  }
  function ensurePageCopilot() {
    if (window.PVDBPageCopilot) return Promise.resolve(window.PVDBPageCopilot);
    return new Promise(function (resolve, reject) {
      var sc = document.createElement('script');
      sc.src = '/lib/page-copilot.js?v=20261218e';
      sc.onload = function () {
        if (window.PVDBPageCopilot) resolve(window.PVDBPageCopilot);
        else reject(new Error('page UI copilot unavailable'));
      };
      sc.onerror = function () { reject(new Error('failed to load page UI copilot')); };
      document.head.appendChild(sc);
    });
  }
  function openUiCopilotFromAssistant() {
    if (uiCopilotLoading) return;
    closeModeMenu();
    if (!uiCopilotAllowedPage()) {
      addMsg('system', t(
        'UI Copilot is available on Analyze, Local Workbench and Help hub pages only. It performs page UI actions; data and analysis tasks stay with the main Assistant.',
        'UI Copilot 仅在 Analyze、本地工作区和帮助中心页面可用。它只执行页面 UI 操作；数据查询和分析任务仍由主助手处理。'));
      return;
    }
    uiCopilotLoading = true;
    if (uiCopilotBtn) uiCopilotBtn.classList.add('on');
    ensurePageCopilot().then(function (mod) {
      return mod.open();
    }).then(function () {
      uiCopilotLoading = false;
      if (uiCopilotBtn) uiCopilotBtn.classList.remove('on');
    }).catch(function (err) {
      uiCopilotLoading = false;
      if (uiCopilotBtn) uiCopilotBtn.classList.remove('on');
      addMsg('system', t('Could not start UI Copilot: ', '无法启动 UI Copilot：') + (err && err.message ? err.message : err));
    });
  }

  function routeNote(label) {
    var d = el('div', 'pvai-route', label);
    msgs.appendChild(d);
    msgs.scrollTop = msgs.scrollHeight;
  }

  function siteHref(r) {
    if (r && r.url) return r.url;
    if (!r) return '';
    if (r.source === 'CountryRegs') return '/alerts/#regulatory';
    if (r.source === 'ICTV' || r.source === 'DPV' || r.source === 'ViroidDB') {
      return '/virus360/?q=' + encodeURIComponent(r.title || '');
    }
    return '/knowledge/?mode=search&q=' + encodeURIComponent(r.title || '');
  }

  // Auto routing:
  //   * site/navigation questions -> Site Assistant (/api/chat)
  //   * general/basic questions (e.g. "三七拉丁名") -> Site Assistant (LLM)
  //   * plant-virus/domain mechanism -> Deep KB Q&A
  //   * explicit search or short PVDB domain lookup -> Search cards
  function autoSend(text) {
    var q = String(text || '').trim();
    var low = q.toLowerCase();
    var words = q.split(/\s+/).filter(Boolean);
    var qmark = /[?？]/.test(q);
    var bare = words.length <= 6 && !qmark;
    var siteRe = /(where|how to|how do i|which page|module|download|submit|submission|pipeline|database|api|tutorial|install|primer|quarantine|outbreak|counts?|how many|what does .* contain|profile page|explain the site|3d|structures3d|ncbi)/i;
    var zhSite = /(在哪|怎么|如何|哪里|哪个页面|模块|下载|提交|流程|数据库|接口|教程|引物|检疫|疫情|多少|几个|收录|包含什么|结构库|NCBI)/;
    var deepFirst = /(why|mechanism|compare|difference|evidence|citation|review|how (does|do|is|are|can)|evolution|phylogen|replication|pathogenesis|interaction|resistance)/i;
    var zhDeepFirst = /(为什么|机制|比较|区别|差异|证据|引用|综述|进化|系统发育|复制|致病|互作|抗性)/;
    var deepRe = /(genome|virion|taxonomy|phylogen|protein|replication|transmission|host range|vector|evolution|resistance|interaction|pathogenesis|symptom|disease|infect|cause)/i;
    var zhDeep = /(基因组|病毒粒子|分类|系统发育|蛋白|复制|传播|宿主|介体|进化|抗性|互作|致病|症状|病害|侵染|原因)/;
    var pvdbDomainRe = /(病毒|类病毒|viroid|virus|viral|phage|taxonomy|分类|科属|科名|属名|family|genus|宿主|host|vector|介体|引物|primer|症状|symptom|病害|disease|基因|gene|基因组|genome|蛋白|protein|结构|structure|化合物|compound|文献|literature|paper|accession|序列|sequence|株系|strain|分离物|isolate|检疫|quarantine|疫情|outbreak|sra|photo|照片|抗病毒|antiviral|pdb|docking|对接|orf|ictv|vmr|genbank|refseq)/i;
    var explicitSearchRe = /(搜索|检索|查找|找一下|搜一下|search|find|lookup|browse)/i;
    var hasDomain = pvdbDomainRe.test(q);
    if (siteRe.test(low) || zhSite.test(q)) {
      routeNote(t('Auto → Site Assistant', '自动 → 站内助手'));
      setAiMode('site', true); return sendChat(q);
    }
    if (explicitSearchRe.test(low)) {
      routeNote(t('Auto → Search', '自动 → 检索'));
      return sendSearch(q);
    }
    if (hasDomain) {
      if (deepFirst.test(low) || zhDeepFirst.test(q)) {
        routeNote(t('Auto → Deep Q&A', '自动 → 深度问答'));
        setAiMode('deep', true); return sendKb(q);
      }
      if (deepRe.test(low) || zhDeep.test(q)) {
        routeNote(t('Auto → Deep Q&A', '自动 → 深度问答'));
        setAiMode('deep', true); return sendKb(q);
      }
      if (bare) { routeNote(t('Auto → Search', '自动 → 检索')); return sendSearch(q); }
      if (words.length >= 8) {
        routeNote(t('Auto → Deep Q&A', '自动 → 深度问答'));
        setAiMode('deep', true); return sendKb(q);
      }
      routeNote(t('Auto → Site Assistant', '自动 → 站内助手'));
      setAiMode('site', true); return sendChat(q);
    }
    // Non-PVDB / general knowledge questions always go to the LLM Site Assistant
    // so basic questions (names, translations, definitions) are answered directly.
    routeNote(t('Auto → Site Assistant', '自动 → 站内助手'));
    setAiMode('site', true); return sendChat(q);
  }

  function sendSearch(text) {
    addMsg('user', text);
    busy = true;
    showTyping();
    fetch('/knowledge/search?q=' + encodeURIComponent(text) + '&limit=5')
      .then(function (r) { return r.json(); })
      .then(function (d) {
        hideTyping(); busy = false;
        var box = el('div', 'pvai-msg pvai-ai');
        var wrap = el('div', 'pvai-search');
        var items = (d && d.results) || [];
        if (!items.length) wrap.appendChild(el('div', 'pvai-sr-snip', t('No matching documents.', '没有匹配文档。')));
        items.forEach(function (r) {
          var card = el('div', 'pvai-sr');
          var title = el('div', 'pvai-sr-title');
          var href = siteHref(r);
          if (href) {
            var a = el('a', '', String(r.title || ''));
            a.href = href; a.target = '_blank'; a.rel = 'noopener';
            title.appendChild(a);
          } else {
            title.textContent = String(r.title || '');
          }
          card.appendChild(title);
          var sec = r.taxon ? (r.taxon + (r.section ? ' › ' + r.section : '')) : (r.section || '');
          var meta = [r.source || '', sec].filter(Boolean).join(' · ');
          if (meta) card.appendChild(el('div', 'pvai-sr-meta', meta));
          var snip = String(r.text || '').replace(/^#+\s*/gm, '').replace(/\s+/g, ' ').trim();
          if (snip) card.appendChild(el('div', 'pvai-sr-snip', snip.slice(0, 180) + (snip.length > 180 ? '…' : '')));
          wrap.appendChild(card);
        });
        var acts = el('div', 'pvai-sr-actions');
        var deep = el('button', '', t('Deep answer', '深度回答'));
        deep.onclick = function () { setAiMode('deep', true); sendKb(text, true); };
        acts.appendChild(deep);
        var all = el('a', '', t('Search all results', '查看全部结果'));
        all.href = '/knowledge/?mode=search&q=' + encodeURIComponent(text);
        all.target = '_blank'; all.rel = 'noopener';
        acts.appendChild(all);
        wrap.appendChild(acts);
        box.appendChild(wrap);
        msgs.appendChild(box);
        msgs.scrollTop = msgs.scrollHeight;
      })
      .catch(function (e) {
        hideTyping(); busy = false;
        addMsg('system', t('Search failed: ', '检索失败：') + e.message);
      });
  }

  // Default chat path. Kept byte-for-byte in behaviour; task mode only
  // changes which function send() calls.
  function sendChat(text) {
    addMsg('user', text);
    conv.push({ role: 'user', content: text });
    busy = true;
    showTyping();
    var key = '';
    try { key = localStorage.getItem('ai_api_key') || ''; } catch (e) {}
    var model = 'deepseek-chat';
    try { model = localStorage.getItem('ai_model') || 'deepseek-chat'; } catch (e) {}
    fetch('/api/chat', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        message: text,
        api_key: key,
        model: model,
        conversation: conv.slice(-8),
        context: CONTEXT,
        page_url: (function () { try { return location.href; } catch (e) { return ''; } })()
      })
    }).then(function (r) {
      // 后端恒返回 JSON；非 JSON（反代故障页/网关超时页）时给出可读提示
      return r.text().then(function (tx) {
        var d = null;
        try { d = JSON.parse(tx); } catch (e) {}
        return { status: r.status, data: d };
      });
    }).then(function (res) {
      hideTyping();
      busy = false;
      var reply;
      if (res.data && res.data.reply) reply = res.data.reply;
      else if (res.data && res.data.error) reply = res.data.error;
      else if (res.status === 429) reply = t('Too many requests — please retry in a moment.', '请求过于频繁，请稍后再试。');
      else reply = t('AI service is temporarily unavailable (HTTP ', 'AI 服务暂不可用 (HTTP ') + res.status + ')';
      addMsg('ai', reply, res.data && res.data.blocks);
      conv.push({ role: 'assistant', content: reply });
    }).catch(function (e) {
      hideTyping();
      busy = false;
      addMsg('system', t('Request failed: ', '请求失败：') + e.message);
    });
  }

  // KB mode: stream the plant-virus knowledge base answer (SSE) with citations.
  function sendKb(text, skipUser) {
    if (!skipUser) addMsg('user', text);
    busy = true;
    showTyping();
    var d = el('div', 'pvai-msg pvai-ai pvai-mdmsg');
    d.innerHTML = '<div class="pvai-md"><span class="pvai-typing"><span></span><span></span><span></span></span></div>';
    msgs.appendChild(d);
    var body = d.querySelector('.pvai-md');
    var acc = '';
    var convId = '';
    try { convId = localStorage.getItem('pvai_kb_conv') || ''; } catch (e) {}
    hideTyping();

    function renderMd() {
      var html = mdToHtml(acc);
      html = html.replace(/\[(\d{1,2})\](?![\d\]])/g,
        '<sup class="pvai-cit">[$1]</sup>');
      body.innerHTML = html;
      msgs.scrollTop = msgs.scrollHeight;
    }

    function finish(doneData) {
      if (doneData && doneData.answer) { acc = doneData.answer; }
      renderMd();
      var srcs = doneData && doneData.sources;
      if (srcs && srcs.length) {
        var box = el('div', 'pvai-kbsrc');
        box.appendChild(el('div', 'pvai-kbsrc-h', t('Sources', '来源')));
        srcs.slice(0, 8).forEach(function (s0) {
          var line = (s0.source ? '[' + s0.source + '] ' : '') + (s0.title || '');
          if (s0.section) line += ' — ' + s0.section;
          box.appendChild(el('div', 'pvai-kbsrc-r', line));
        });
        d.appendChild(box);
      }
      if (doneData && doneData.citation_valid === false) {
        d.appendChild(el('div', 'pvai-kbsrc-r',
          t('Warning: some citations may not resolve.', '⚠ 部分引用可能无法对应。')));
      }
      busy = false;
      if (convId) { try { localStorage.setItem('pvai_kb_conv', convId); } catch (e) {} }
      msgs.scrollTop = msgs.scrollHeight;
    }

    fetch('/knowledge/query/stream', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ query: text, conversation_id: convId })
    }).then(function (r) {
      if (!r.ok || !r.body) throw new Error('HTTP ' + r.status);
      var reader = r.body.getReader();
      var dec = new TextDecoder();
      var buf = '';
      function pump() {
        return reader.read().then(function (chunk) {
          if (chunk.done) { finish(null); return; }
          buf += dec.decode(chunk.value, { stream: true });
          var blocks = buf.split('\n\n');
          buf = blocks.pop();
          blocks.forEach(function (blk) {
            var ev = 'message', data = '';
            blk.split(/\r?\n/).forEach(function (line) {
              if (line.indexOf('event:') === 0) ev = line.slice(6).trim();
              else if (line.indexOf('data:') === 0) data += line.slice(5).trim();
            });
            if (!data) return;
            var j = null;
            try { j = JSON.parse(data); } catch (e) { return; }
            if (ev === 'delta' && j.text) {
              acc += j.text;
              renderMd();
            } else if (ev === 'done') {
              if (j.conversation_id) convId = j.conversation_id;
              finish(j);
            } else if (ev === 'error') {
              acc = j.error || 'error';
              renderMd();
            }
          });
          return pump();
        });
      }
      return pump();
    }).catch(function (e) {
      busy = false;
      body.innerHTML = '<p>' + t('KB service unavailable: ', '知识库服务不可用：') + e.message + '</p>';
    });
  }

  function safeHref(url) {
    if (typeof url !== 'string' || !url) return '';
    if (url.charAt(0) === '/') return url;
    if (/^https?:\/\//i.test(url)) return url;
    return '';
  }

  // Inline-mode starter examples: numbered rows that fill the empty chat area
  // and send on click. Data comes from window.PVAI_EXAMPLES (set by the page).
  var examplesBox = null;

  function bi(pair) {
    var p = String(pair == null ? '' : pair);
    var i = p.indexOf('|');
    return i >= 0 ? (lang() === 'zh' ? p.slice(i + 1) : p.slice(0, i)) : p;
  }

  function renderExamples() {
    if (!INLINE || !Array.isArray(window.PVAI_EXAMPLES) || !window.PVAI_EXAMPLES.length) return null;
    var box = el('div', 'pvai-examples');
    box.appendChild(el('div', 'ex-h', t('Examples', '示例')));
    window.PVAI_EXAMPLES.forEach(function (item, i) {
      if (!item || !item.q) return;
      var btn = el('button', 'pvai-example');
      btn.type = 'button';
      btn.appendChild(el('span', 'n', String(i + 1)));
      var tbox = el('span', 't');
      tbox.appendChild(el('b', '', bi(item.t || item.q)));
      tbox.appendChild(el('small', '', lang() === 'zh' ? (item.qzh || item.q) : item.q));
      btn.appendChild(tbox);
      btn.appendChild(el('span', 'go', t('Try', '试试')));
      btn.onclick = function () {
        input.value = lang() === 'zh' ? (item.qzh || item.q) : item.q;
        send();
      };
      box.appendChild(btn);
    });
    if (box.childElementCount <= 1) return null;
    msgs.appendChild(box);
    msgs.scrollTop = msgs.scrollHeight;
    return box;
  }

  var RE_DATA_TASK = /(导出|下载|export|download).{0,40}(序列|fasta|metadata|表格|table|宿主|host|记录|records)|(宿主表|时空|时间分布|空间分布)/i;
  var RE_CLASSIFY_TASK = /(鉴定|分类|identify|classify).{0,40}(>|fasta|contig|序列)/i;
  // Explicit tool/task requests in Auto mode route to Agent (the former Task mode).
  var RE_TOOL_TASK = /(taxablast|treetime|molecular clock|job status|task status|任务状态|任务结果|病毒档案|ai summary|ai 综述|outbreak|疫情|检疫状态|按维度|top countries|top hosts|sra\s*(monitor|监测|records?))/i;

  // Status is read-only. It never starts an agent job or asks a model for numbers.
  async function publicStatus(question) {
    busy = true;
    addMsg('user', question);
    showTyping();
    var abort = new AbortController();
    var timer = setTimeout(function () { abort.abort(); }, 15000);
    async function read(path, digest) {
      var r = await fetch(path, {cache:'no-store', signal:abort.signal, redirect:'error'});
      if (!r.ok) throw Error('unavailable');
      var raw = await r.arrayBuffer();
      if (digest) {
        var hash = new Uint8Array(await crypto.subtle.digest('SHA-256', raw));
        var hex = Array.from(hash, function (v) {return v.toString(16).padStart(2,'0');}).join('');
        if (hex !== digest) throw Error('changed');
      }
      return JSON.parse(new TextDecoder().decode(raw));
    }
    try {
      var data = await read('/api/v1/stats/platform');
      var c = data.inventory, d = data.downloads;
      if (!c || !d || !/^\d{4}-\d{2}-\d{2}-rc\d+$/.test(c.edition) ||
          ![c.manifest_sha256,d.sha256].every(function (s) {return /^[a-f0-9]{64}$/.test(s);}) ||
          !data.generated || !c.status || !d.checked_at) throw Error('invalid');
      var files = await Promise.all([read('/release/' + c.edition + '/manifest.json', c.manifest_sha256),
                                     read('/data/download_manifest.json', d.sha256)]);
      var list = files[1].resources.flatMap(function (r) {return r.files;});
      if (files[0].edition !== c.edition || files[1].verified_at !== d.checked_at ||
          list.length !== d.links || files[1].resources.length !== d.cards ||
          ['verified','size-only','unavailable'].some(function (s) {
            return list.filter(function (f) {return f.status === s;}).length !== d[s.replace('-','_')];
          })) throw Error('inconsistent');
      var box = addMsg('ai', '').querySelector('.pvai-md');
      box.textContent = '';
      function row(key, label, value) {
        var line = el('div', '');
        line.appendChild(el('strong', '', label + ' '));
        var v = el('span', '', String(value));
        v.dataset.pvStatus = key;
        v.style.overflowWrap = 'anywhere';
        line.appendChild(v);
        box.appendChild(line);
      }
      row('generated', t('Live statistics:', '在线统计生成：'), data.generated);
      row('edition', t('Snapshot:', '论文快照：'), c.edition);
      row('status', t('Review status:', '审核状态：'), c.status);
      if (c.status === 'HOLD') box.appendChild(el('div', '', t('Not a final release.', '尚未正式发布。')));
      row('checked_at', t('Download check:', '下载核查时间：'), d.checked_at);
      row('links', t('Links:', '链接总数：'), d.links);
      row('verified', t('With SHA-256:', '有校验值：'), d.verified);
      row('size_only', t('Size only:', '仅文件大小：'), d.size_only);
      row('unavailable', t('Unavailable:', '暂不可用：'), d.unavailable);
      var details = el('details', '');
      details.appendChild(el('summary', '', t('Snapshot SHA-256', '快照清单 SHA-256')));
      var hash = el('code', '', c.manifest_sha256);
      hash.style.overflowWrap = 'anywhere'; hash.dataset.pvStatus = 'manifest_sha256';
      details.appendChild(hash); box.appendChild(details);
      [['/download.html',t('Downloads','下载中心')],
       ['/help/api.html#release-status',t('API & MCP','接口说明')]].forEach(function (item) {
        var a = el('a','',item[1]); a.href = item[0]; box.appendChild(a); box.append('  ');
      });
    } catch (error) {
      addMsg('system', t('Status could not be verified. Retry later or check [downloads](/download.html).',
                        '暂时无法核对版本，请稍后重试，或查看[下载中心](/download.html)。'));
    } finally {
      clearTimeout(timer); hideTyping(); busy = false; msgs.scrollTop = msgs.scrollHeight;
    }
  }

  // ── Agent mode: LLM tool-calling loop (POST /api/agent/chat) ──
  function presVal(v) {
    if (v === null || v === undefined) return '';
    if (typeof v === 'object') { try { return JSON.stringify(v); } catch (e) { return String(v); } }
    return String(v);
  }
  function presCsv(cols, rows) {
    function q(v) {
      v = presVal(v);
      return /[",\n]/.test(v) ? '"' + v.replace(/"/g, '""') + '"' : v;
    }
    var lines = [cols.map(q).join(',')];
    rows.forEach(function (r) {
      lines.push(cols.map(function (c) { return q(r ? r[c] : ''); }).join(','));
    });
    return lines.join('\n') + '\n';
  }
  function presDownload(filename, mime, text) {
    try {
      var blob = new Blob([text], { type: mime });
      var url = URL.createObjectURL(blob);
      var a = document.createElement('a');
      a.href = url;
      a.download = String(filename || 'pvdb_export.txt').replace(/[^A-Za-z0-9_.-]+/g, '_');
      document.body.appendChild(a);
      a.click();
      a.remove();
      setTimeout(function () { try { URL.revokeObjectURL(url); } catch (e) {} }, 1500);
    } catch (e) {
      addMsg('system', t('Export failed: ', '导出失败：') + e.message);
    }
  }
  function ensureLocalWorkbench() {
    if (window.PVDBLocalWorkbench) return Promise.resolve(window.PVDBLocalWorkbench);
    return new Promise(function (resolve, reject) {
      var s = document.createElement('script');
      s.src = '/lib/local-workbench.js?v=20261218d';
      s.onload = function () {
        if (window.PVDBLocalWorkbench) resolve(window.PVDBLocalWorkbench);
        else reject(new Error('local workbench failed to load'));
      };
      s.onerror = function () { reject(new Error('local workbench failed to load')); };
      document.head.appendChild(s);
    });
  }
  function queueAndOpenLocalTool(it, button) {
    if (!it || !it.tool) return;
    if (button) { button.disabled = true; button.textContent = t('Queueing...', '正在排队…'); }
    ensureLocalWorkbench().then(function (wb) {
      return wb.init().then(function () {
        var job = wb.queueLocalJob(it.tool, {
          title: it.title || it.tool_name || it.tool,
          inputs: it.inputs || [],
          params: it.params || {}
        });
        return wb.jobUrl(job.id);
      });
    }).then(function (url) {
      if (button) {
        var a = el('a', 'pvai-pres-link', t('Open local browser workbench', '打开浏览器本地工作区'));
        a.href = url;
        a.target = '_blank';
        a.rel = 'noopener';
        if (button.parentNode) button.parentNode.appendChild(a);
        button.disabled = false;
        button.textContent = t('Queued · open workbench', '已排队 · 打开工作区');
        button.onclick = function () { window.open(url, '_blank'); };
      }
      try {
        var w = window.open(url, '_blank');
        if (w) { try { w.opener = null; } catch (e) {} }
      } catch (e) {}
    }).catch(function (e) {
      if (button) { button.disabled = false; button.textContent = t('Queue failed', '排队失败'); }
      addMsg('system', t('Local tool queue failed: ', '本地工具排队失败：') + (e && e.message ? e.message : e));
    });
  }
  function renderAgentPresentation(parent, items) {
    if (!Array.isArray(items) || !items.length) return;
    var wrap = el('div', 'pvai-msg pvai-ai');
    wrap.appendChild(el('div', 'pvai-pres-meta', t('Results from tools:', '工具返回结果：')));
    items.forEach(function (it) {
      if (!it || typeof it !== 'object') return;
      var card = el('div', 'pvai-pres-card');
      var type = String(it.type || 'raw');
      var snap = it.snapshot ? (' · snapshot ' + String(it.snapshot)) : '';
      if (type === 'table') {
        var total = it.total;
        var head = t('Table', '表格') + ' · ' + (it.dataset || it.tool || '') +
          (total != null ? (' · total ' + String(total)) : '') +
          (it.returned != null ? (' · shown ' + String(it.returned)) : '') + snap;
        card.appendChild(el('div', 'pvai-pres-head', head));
        var cols = Array.isArray(it.columns) ? it.columns : [];
        var rows = Array.isArray(it.rows) ? it.rows : [];
        if (cols.length && rows.length) {
          var tbl = document.createElement('table');
          tbl.className = 'pvai-pres-table';
          var thead = document.createElement('thead');
          var trh = document.createElement('tr');
          cols.forEach(function (c) { trh.appendChild(el('th', '', String(c))); });
          thead.appendChild(trh); tbl.appendChild(thead);
          var tb = document.createElement('tbody');
          rows.forEach(function (r) {
            var tr = document.createElement('tr');
            cols.forEach(function (c) {
              var v = r && Object.prototype.hasOwnProperty.call(r, c) ? presVal(r[c]) : '';
              var td = el('td', '', v);
              td.title = v;
              tr.appendChild(td);
            });
            tb.appendChild(tr);
          });
          tbl.appendChild(tb); card.appendChild(tbl);
        } else {
          card.appendChild(el('div', 'pvai-pres-meta', t('No rows returned.', '无返回行。')));
        }
        // Mini horizontal bar chart for the first numeric column (count preferred)
        if (rows.length > 1) {
          var numCol = null;
          if (cols.indexOf('count') >= 0) numCol = 'count';
          else {
            for (var ci = 0; ci < cols.length; ci++) {
              var c = cols[ci];
              if (rows.every(function (r) { return r && typeof r[c] === 'number'; })) { numCol = c; break; }
            }
          }
          if (numCol) {
            var labelCol = cols.filter(function (c) { return c !== numCol; })[0] || 'row';
            var maxV = 0;
            rows.forEach(function (r) {
              if (r && typeof r[numCol] === 'number' && r[numCol] > maxV) maxV = r[numCol];
            });
            if (maxV > 0) {
              var bars = el('div', 'pvai-pres-bars');
              rows.forEach(function (r) {
                var v = r && typeof r[numCol] === 'number' ? r[numCol] : 0;
                var line = el('div', 'pvai-pres-bar-row');
                line.appendChild(el('span', 'pvai-pres-bar-label', presVal(r ? r[labelCol] : '')));
                var track = el('span', 'pvai-pres-bar-track');
                var fill = el('span', 'pvai-pres-bar-fill');
                fill.style.width = Math.max(3, Math.min(100, 100 * v / maxV)).toFixed(1) + '%';
                track.appendChild(fill);
                line.appendChild(track);
                line.appendChild(el('span', 'pvai-pres-bar-val', presVal(v)));
                bars.appendChild(line);
              });
              card.appendChild(bars);
            }
          }
        }
        // Preview export (bounded to displayed rows; full data via download links)
        var acts = el('div', 'pvai-pres-actions');
        var csvBtn = el('button', '', t('Export CSV', '导出 CSV'));
        csvBtn.onclick = function () {
          presDownload((it.dataset || it.tool || 'pvdb') + '.csv', 'text/csv;charset=utf-8', presCsv(cols, rows));
        };
        var jsonBtn = el('button', '', t('Export JSON', '导出 JSON'));
        jsonBtn.onclick = function () {
          presDownload((it.dataset || it.tool || 'pvdb') + '.json', 'application/json;charset=utf-8',
            JSON.stringify({ dataset: it.dataset || it.tool || '', columns: cols, rows: rows,
                             total: it.total, snapshot: it.snapshot || null }, null, 2));
        };
        acts.appendChild(csvBtn);
        acts.appendChild(jsonBtn);
        card.appendChild(acts);
        if (Array.isArray(it.notes) && it.notes.length) {
          card.appendChild(el('div', 'pvai-pres-note', it.notes.join(' · ')));
        }
      } else if (type === 'profile') {
        card.appendChild(el('div', 'pvai-pres-head', t('Virus profile', '病毒档案') + ' · ' + String(it.name || '') + snap));
        var sec = it.sections && typeof it.sections === 'object' ? it.sections : {};
        var parts = [];
        var keys = Object.keys(sec).slice(0, 14);
        keys.forEach(function (k) { parts.push(k + ': ' + String(sec[k])); });
        card.appendChild(el('div', 'pvai-pres-meta', parts.join(' · ') || t('No section counts.', '无模块计数。')));
        if (keys.length) {
          var chips = el('div', 'pvai-pres-chips');
          keys.forEach(function (k) {
            chips.appendChild(el('span', 'pvai-pres-chip', k + ' ' + String(sec[k])));
          });
          card.appendChild(chips);
        }
      } else if (type === 'task') {
        card.appendChild(el('div', 'pvai-pres-head', t('Task', '任务') + ' · ' + String(it.status || '') + snap));
        var tmeta = [];
        if (it.task_id) tmeta.push('task ' + String(it.task_id));
        if (it.job_id) tmeta.push('job ' + String(it.job_id));
        if (it.progress != null) tmeta.push(String(it.progress) + '%');
        if (it.message) tmeta.push(String(it.message));
        card.appendChild(el('div', 'pvai-pres-meta', tmeta.join(' · ')));
        ['result_url', 'download_url', 'result_page'].forEach(function (k) {
          var href = safeHref(it[k]);
          if (!href) return;
          var a = el('a', 'pvai-pres-link', k.replace('_url', '').replace('_page', ' page'));
          a.href = href; a.target = '_blank'; a.rel = 'noopener';
          card.appendChild(a);
        });
      } else if (type === 'similarity') {
        card.appendChild(el('div', 'pvai-pres-head', t('Similarity search', '相似性检索') + ' · ' +
          String(it.status || '') + '/' + String(it.outcome || '') +
          (it.count != null ? (' · hits ' + String(it.count)) : '') + snap));
        var sm = [];
        if (it.search_id) sm.push('search ' + String(it.search_id));
        card.appendChild(el('div', 'pvai-pres-meta', sm.join(' · ')));
        var hits = Array.isArray(it.hits) ? it.hits : [];
        if (hits.length) {
          var ht = document.createElement('table');
          ht.className = 'pvai-pres-table';
          var hh = document.createElement('tr');
          ['query', 'subject', 'pident', 'evalue', 'lineage'].forEach(function (c) {
            hh.appendChild(el('th', '', c));
          });
          ht.appendChild(hh);
          hits.forEach(function (h) {
            var tr = document.createElement('tr');
            ['query', 'subject', 'pident', 'evalue', 'lineage'].forEach(function (c) {
              tr.appendChild(el('td', '', presVal(h ? h[c] : '')));
            });
            ht.appendChild(tr);
          });
          card.appendChild(ht);
        }
      } else if (type === 'local_tool') {
        card.appendChild(el('div', 'pvai-pres-head', t('Browser-local WASM tool', '浏览器本地 WASM 工具') +
          ' · ' + String(it.tool_name || it.tool || '') + ' · local-browser'));
        var localMeta = [];
        if (it.title) localMeta.push(String(it.title));
        if (it.params && typeof it.params === 'object') {
          var pkeys = Object.keys(it.params);
          if (pkeys.length) localMeta.push('params: ' + pkeys.join(', '));
        }
        var localInputs = Array.isArray(it.inputs) ? it.inputs : [];
        if (localInputs.length) {
          localMeta.push(t('inputs: ', '输入：') + localInputs.map(function (x) { return x && x.name ? x.name : '?'; }).join(', '));
        }
        card.appendChild(el('div', 'pvai-pres-meta', localMeta.join(' · ')));
        card.appendChild(el('div', 'pvai-pres-note', t(
          'Nothing ran on the server. Queue this job in the browser workspace and run the WASM tool locally; inputs, outputs and the local task record stay in this browser.',
          '服务器未执行任何内容。任务会排队到浏览器本地工作区并在本地运行 WASM 工具；输入、输出和本地任务记录都留在当前浏览器。')));
        var localActs = el('div', 'pvai-pres-actions');
        var localRun = el('button', '', t('Run in browser workbench', '在浏览器工作区运行'));
        localRun.type = 'button';
        localRun.onclick = function () { queueAndOpenLocalTool(it, localRun); };
        localActs.appendChild(localRun);
        var localLink = el('a', 'pvai-pres-link', t('Local workspace', '本地工作区'));
        localLink.href = '/local-workbench.html';
        localLink.target = '_blank';
        localLink.rel = 'noopener';
        localActs.appendChild(localLink);
        card.appendChild(localActs);
      } else if (type === 'error') {
        card.appendChild(el('div', 'pvai-pres-head', t('Tool error', '工具错误') + ' · ' + String(it.code || '')));
        card.appendChild(el('div', 'pvai-pres-note', String(it.message || '')));
      } else {
        card.appendChild(el('div', 'pvai-pres-head', String(it.tool || 'result')));
        var pv = it.preview != null ? String(it.preview) : (Array.isArray(it.preview) ? it.preview.map(presVal).join(' · ') : '');
        if (pv) card.appendChild(el('div', 'pvai-pres-meta', pv.slice(0, 300)));
      }
      wrap.appendChild(card);
    });
    parent.appendChild(wrap);
  }

  function renderAgentSteps(parent, steps) {
    if (!Array.isArray(steps) || !steps.length) return;
    var det = el('details', 'pvai-trace');
    var sum = el('summary', '', t(I18N_AGENT_STEPS.split('|')[0], I18N_AGENT_STEPS.split('|')[1]) + ' (' + steps.length + ')');
    det.appendChild(sum);
    var ul = el('ul', '');
    steps.forEach(function (s, i) {
      var li = el('li', '', (s && s.step ? s.step : (i + 1)) + '. ' + (s && s.tool ? s.tool : '?') +
        ((s && s.is_error) ? ' · error' : ' · ok') + ' · ' + ((s && s.result_preview) ? String(s.result_preview).slice(0, 120) : ''));
      if (s && s.is_error) li.className = 'pvai-trace-err';
      ul.appendChild(li);
    });
    det.appendChild(ul);
    parent.appendChild(det);
  }
  function showAgentStop(on) {
    var sb = panel.querySelector('#pvai-stop');
    if (sb) sb.hidden = !on;
  }
  function setAgentStatus(txt) {
    if (!txt) {
      if (agentStatusEl && agentStatusEl.parentNode) agentStatusEl.parentNode.removeChild(agentStatusEl);
      agentStatusEl = null;
      return;
    }
    if (!agentStatusEl || !agentStatusEl.parentNode) {
      agentStatusEl = el('div', 'pvai-msg pvai-system pvai-agent-status');
      msgs.appendChild(agentStatusEl);
    }
    agentStatusEl.textContent = txt;
    msgs.scrollTop = msgs.scrollHeight;
  }
  function hideAgentStatus() { setAgentStatus(''); }
  function ensureAgentBubble() {
    if (!agentStreamBubble || !agentStreamBubble.parentNode) {
      agentStreamBubble = el('div', 'pvai-msg pvai-ai pvai-mdmsg');
      agentStreamBubble.innerHTML = '<div class="pvai-md"></div>';
      msgs.appendChild(agentStreamBubble);
    }
    return agentStreamBubble;
  }
  function appendAgentDelta(delta) {
    if (!delta) return;
    hideTyping();
    var b = ensureAgentBubble();
    agentStreamText += delta;
    var md = b.querySelector('.pvai-md');
    if (md) md.innerHTML = mdToHtml(agentStreamText);
    msgs.scrollTop = msgs.scrollHeight;
  }
  function resetAgentStreamVars() {
    agentStreamBubble = null;
    agentStreamText = '';
    agentStatusEl = null;
  }
  function cleanupAgentRun() {
    agentAbort = null;
    showAgentStop(false);
    hideTyping();
    hideAgentStatus();
    busy = false;
  }
  function stopAgentRequest() {
    if (!agentAbort) return;
    agentStopped = true;
    var a = agentAbort;
    agentAbort = null;
    try { a.abort(); } catch (e) {}
    cleanupAgentRun();
    if (agentStreamBubble && !agentStreamText && agentStreamBubble.parentNode) {
      agentStreamBubble.parentNode.removeChild(agentStreamBubble);
    }
    resetAgentStreamVars();
    addMsg('system', t('Stopped by user.', '已由用户停止。'));
  }
  function finishAgentPayload(d, text) {
    cleanupAgentRun();
    if (!d || !d.ok) {
      if (d && d.code === 'llm_error') {
        addMsg('system', t(I18N_AGENT_FAIL.split('|')[0], I18N_AGENT_FAIL.split('|')[1]) + (d.error || 'LLM error') + ')');
      } else if (d && d.error) {
        addMsg('system', d.error);
      } else {
        addMsg('system', t(I18N_AGENT_FAIL.split('|')[0], I18N_AGENT_FAIL.split('|')[1]) + '?)');
      }
      if (agentStreamBubble && !agentStreamText && agentStreamBubble.parentNode) {
        agentStreamBubble.parentNode.removeChild(agentStreamBubble);
      }
      resetAgentStreamVars();
      return;
    }
    if (d.stopped === 'confirmation_required' && Array.isArray(d.pending_calls) && d.pending_calls.length) {
      var box = el('div', 'pvai-msg pvai-ai');
      var head = el('div', '', t(I18N_AGENT_CONFIRM.split('|')[0], I18N_AGENT_CONFIRM.split('|')[1]) + ' ' +
        d.pending_calls.map(function (c) { return c && c.tool ? c.tool : '?'; }).join(', '));
      box.appendChild(head);
      var btn = el('button', 'pvai-run', t(I18N_AGENT_RUN.split('|')[0], I18N_AGENT_RUN.split('|')[1]));
      btn.onclick = function () {
        if (btn.disabled) return;
        btn.disabled = true;
        btn.textContent = t(I18N_RUNNING.split('|')[0], I18N_RUNNING.split('|')[1]);
        sendAgent(text, true);
      };
      box.appendChild(btn);
      msgs.appendChild(box);
      msgs.scrollTop = msgs.scrollHeight;
      resetAgentStreamVars();
      return;
    }
    if (d.answer) {
      if (!agentStreamBubble || !agentStreamText) {
        addMsg('ai', d.answer);
      } else if (agentStreamText.trim() !== d.answer.trim()) {
        if (agentStreamText.indexOf(d.answer.trim()) < 0) {
          appendAgentDelta((agentStreamText ? '\n\n' : '') + d.answer);
        }
      }
      conv.push({ role: 'user', content: text });
      conv.push({ role: 'assistant', content: d.answer });
      if (conv.length > 12) conv = conv.slice(-12);
    } else if (d.message) {
      addMsg('system', d.message);
    }
    if (Array.isArray(d.presentation) && d.presentation.length) {
      renderAgentPresentation(msgs, d.presentation);
    }
    if (Array.isArray(d.steps) && d.steps.length) {
      var box2 = el('div', 'pvai-msg pvai-ai');
      renderAgentSteps(box2, d.steps);
      msgs.appendChild(box2);
      msgs.scrollTop = msgs.scrollHeight;
    }
    resetAgentStreamVars();
  }
  function sendAgent(text, confirmed) {
    if (!confirmed) addMsg('user', text);
    busy = true;
    agentStopped = false;
    showTyping();
    showAgentStop(true);
    resetAgentStreamVars();
    var key = '';
    try { key = localStorage.getItem('ai_api_key') || ''; } catch (e) {}
    var abort = new AbortController();
    agentAbort = abort;
    var settled = false;
    function finalize(d) {
      if (settled) return;
      settled = true;
      finishAgentPayload(d, text);
    }
    function handleLine(line) {
      line = String(line || '').trim();
      if (!line || settled) return;
      var evt = null;
      try { evt = JSON.parse(line); } catch (e) { return; }
      if (!evt || typeof evt !== 'object') return;
      var type = evt.event, data = evt.data || {};
      if (type === 'text-delta') {
        appendAgentDelta(data.delta || '');
      } else if (type === 'compress-start') {
        setAgentStatus(t('Compressing earlier context...', '正在压缩较早上下文…'));
      } else if (type === 'compress-end') {
        setAgentStatus(t('Context compressed', '上下文已压缩'));
      } else if (type === 'tool-start') {
        setAgentStatus(t('Running tool: ', '正在调用工具：') + (data.tool || '?'));
      } else if (type === 'tool-end') {
        setAgentStatus(t('Tool finished: ', '工具完成：') + (data.tool || '?') + (data.is_error ? ' (error)' : ''));
      } else if (type === 'done') {
        finalize(data);
      } else if (type === 'error') {
        finalize({ ok: false, code: data.code || 'agent_error', error: data.error || 'agent stream error' });
      }
    }
    function pumpStream(res) {
      if (!res.body || typeof res.body.getReader !== 'function') {
        return res.text().then(function (txt) {
          String(txt || '').split('\n').forEach(handleLine);
          if (!settled && !agentStopped) {
            finalize({ ok: false, error: t('Stream ended before done.', '流在完成前中断。') });
          }
        });
      }
      var reader = res.body.getReader();
      var decoder = new TextDecoder();
      var buf = '';
      function pump() {
        return reader.read().then(function (r) {
          if (r.done) {
            try { buf += decoder.decode(); } catch (e) {}
            if (buf.trim()) buf.split('\n').forEach(handleLine);
            if (!settled && !agentStopped) {
              finalize({ ok: false, error: t('Stream ended before done.', '流在完成前中断。') });
            }
            return;
          }
          buf += decoder.decode(r.value, { stream: true });
          var lines = buf.split('\n');
          buf = lines.pop();
          lines.forEach(handleLine);
          if (!settled && !agentStopped) return pump();
        });
      }
      return pump();
    }
    function syncFallback() {
      return fetch('/api/agent/chat', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        signal: abort.signal,
        body: JSON.stringify({
          message: text,
          api_key: key,
          context: CONTEXT,
          conversation: conv.slice(-8),
          confirm_mutating: !!confirmed
        })
      }).then(readJsonResponse).then(function (res) {
        if (!res.data) {
          finalize({ ok: false, error: res.status === 404
            ? t(I18N_AGENT_NO_TOOL.split('|')[0], I18N_AGENT_NO_TOOL.split('|')[1])
            : t(I18N_AGENT_FAIL.split('|')[0], I18N_AGENT_FAIL.split('|')[1]) + res.status + ')' });
        } else {
          finalize(res.data);
        }
      });
    }
    fetch('/api/agent/chat/stream', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'Accept': 'application/x-ndjson' },
      signal: abort.signal,
      body: JSON.stringify({
        message: text,
        api_key: key,
        context: CONTEXT,
        conversation: conv.slice(-8),
        confirm_mutating: !!confirmed
      })
    }).then(function (res) {
      if (res.status === 404) return syncFallback();
      if (!res.ok) {
        return res.text().then(function (txt) {
          var d = null;
          try { d = JSON.parse(txt); } catch (e) {}
          finalize(d || { ok: false, error: t(I18N_AGENT_FAIL.split('|')[0], I18N_AGENT_FAIL.split('|')[1]) + res.status + ')' });
        });
      }
      return pumpStream(res);
    }).catch(function (e) {
      if (agentStopped || (e && e.name === 'AbortError')) return;
      finalize({ ok: false, error: t('Request failed: ', '请求失败：') + (e && e.message ? e.message : e) });
    });
  }

  function send() {
    var text = input.value.trim();
    if (!text || busy) return;
    if (agentMode) {
      input.value = '';
      sendAgent(text, false);
      return;
    }
    if (!agentMode && aiMode === 'auto' && !/引物|primer/i.test(text) &&
        (RE_DATA_TASK.test(text) || RE_CLASSIFY_TASK.test(text) || RE_TOOL_TASK.test(text))) {
      setAgentMode(true);
      input.value = '';
      sendAgent(text, false);
      return;
    }
    if (examplesBox && examplesBox.parentNode) {
      examplesBox.parentNode.removeChild(examplesBox);
      examplesBox = null;
    }
    input.value = '';
    if (/^(?:\/status|(?:pvdp\s*)?(?:release status|platform status|download status|snapshot status|平台状态|下载状态|快照版本|数据版本|版本状态))[?？。!！]?$/i.test(text)) {
      publicStatus(text); return;
    }
    if (aiMode === 'deep') sendKb(text);
    else if (aiMode === 'site') sendChat(text);
    else autoSend(text);
  }

  // Both scripts load independently. Reuse the task companion's actual list
  // and API; the chat DOM stays mounted when switching views.
  function linkTasks() {
    var tasks = window.PVDB_tasks;
    if (INLINE || !tasks || !tasks.attach || panel.classList.contains('pvai-linked')) return;
    var title = panel.querySelector('.pvai-ttl');
    var switcher = el('button', '');
    switcher.id = 'pvai-tasks';
    switcher.type = 'button';
    switcher.setAttribute('aria-controls', 'pvdb-task-dock');
    switcher.innerHTML = '<svg width="16" height="16" viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m2 5 2 2 3-4M10 5h8M2 13l2 2 3-4M10 13h8"/></svg><span></span>';
    switcher.onclick = function () { closeModeMenu(); tasks.toggle(); };
    title.appendChild(switcher);
    title.appendChild(panel.querySelector('[data-pvai="close"]'));
    panel.classList.add('pvai-linked');
    tasks.attach(panel, function (running, total, showing) {
      var label = showing ? t('← Chat', '← 返回对话') : t('Tasks', '任务') + (total ? ' · ' + total : '');
      switcher.lastChild.textContent = label;
      switcher.setAttribute('aria-pressed', String(showing));
      panel.classList.toggle('pvai-show-tasks', showing);
      if (running) btn.setAttribute('data-running', String(running));
      else btn.removeAttribute('data-running');
      btn.title = t('AI Assistant & Tasks · Drag to move', 'AI 助手与任务 · 拖动可移动') +
        (running ? t(' · Running: ', ' · 运行中：') + running : '');
      btn.setAttribute('aria-label', btn.title);
      if (showing && !open) { toggle(); switcher.focus({ preventScroll: true }); }
    });
    btn.removeAttribute('data-i18n-title');
    btn.removeAttribute('data-i18n-aria');
  }
  if (!INLINE) {
    window.addEventListener('pvdb:tasks-ready', linkTasks, { once: true });
    linkTasks();
  }

  // Prefer above or below the launcher. Near mid-screen use the roomier
  // side, or let the panel cover the launcher on a small phone.
  function navBottom() {
    var nav = document.getElementById('pvdb-nav');
    return nav ? Math.max(0, Math.min(window.innerHeight / 3, nav.getBoundingClientRect().bottom)) : 0;
  }
  function positionPanel() {
    if (INLINE || !open) return;
    var r = btn.getBoundingClientRect(), gap = 12;
    var w = document.documentElement.clientWidth, h = window.innerHeight;
    var topEdge = navBottom() + gap, pw = panel.offsetWidth;
    var above = r.top - gap - topEdge, below = h - r.bottom - 2 * gap;
    var left = r.left + r.width / 2 < w / 2 ? r.left : r.right - pw;
    var limit = Math.min(665, h - gap - topEdge);
    panel.style.top = panel.style.bottom = 'auto';
    if (Math.max(above, below) >= Math.min(360, limit)) {
      limit = Math.min(limit, Math.max(above, below));
      if (above >= below) panel.style.bottom = (h - r.top + gap) + 'px';
      else panel.style.top = (r.bottom + gap) + 'px';
    } else {
      if (w - r.right >= pw + 2 * gap) left = r.right + gap;
      else if (r.left >= pw + 2 * gap) left = r.left - gap - pw;
      panel.style.top = Math.max(topEdge, Math.min(h - limit - gap, r.top - limit / 2)) + 'px';
    }
    panel.style.left = Math.max(gap, Math.min(left, w - pw - gap)) + 'px';
    panel.style.right = 'auto';
    panel.style.maxHeight = limit + 'px';
    panel.style.overflowY = 'auto';
  }

  // Launcher: drag to move, click to open. Position is remembered in
  // localStorage and re-clamped on resize. Pointer events cover mouse and
  // touch; a 5px threshold separates drag from click.
  var POS_KEY = 'pvai_btn_pos';
  var dragId = null, moved = false, offX = 0, offY = 0, downX = 0, downY = 0;
  function place(x, y) {
    var w = btn.offsetWidth || 48, h = btn.offsetHeight || 48;
    var x2 = Math.max(8, Math.min(x, document.documentElement.clientWidth - w - 8));
    var y2 = Math.max(navBottom() + 8, Math.min(y, window.innerHeight - h - 8));
    btn.style.left = x2 + 'px'; btn.style.top = y2 + 'px';
    btn.style.right = 'auto'; btn.style.bottom = 'auto';
    positionPanel();
  }
  function savePos() {
    try {
      localStorage.setItem(POS_KEY, JSON.stringify({ x: parseFloat(btn.style.left) || 0, y: parseFloat(btn.style.top) || 0 }));
    } catch (e) {}
  }
  function restorePos() {
    var saved = null;
    try { saved = JSON.parse(localStorage.getItem(POS_KEY) || 'null'); } catch (e) {}
    if (saved && isFinite(saved.x) && isFinite(saved.y)) place(saved.x, saved.y);
  }
  btn.addEventListener('dragstart', function (e) { e.preventDefault(); });
  btn.addEventListener('pointerdown', function (e) {
    if (!e.isPrimary || e.button !== 0 || dragId !== null) return;
    dragId = e.pointerId; moved = false;
    downX = e.clientX; downY = e.clientY;
    var r = btn.getBoundingClientRect();
    offX = e.clientX - r.left; offY = e.clientY - r.top;
    try { btn.setPointerCapture(e.pointerId); } catch (err) {}
  });
  btn.addEventListener('pointermove', function (e) {
    if (dragId !== e.pointerId) return;
    if (!moved && Math.abs(e.clientX - downX) < 5 && Math.abs(e.clientY - downY) < 5) return;
    moved = true;
    place(e.clientX - offX, e.clientY - offY);
  });
  function finishDrag(e) {
    if (dragId !== e.pointerId) return;
    dragId = null;
    if (moved) savePos();
    // Some mobile browsers swallow the first synthetic click after a drag.
    // Handle a stationary touch here and ignore its compatibility click.
    else if (e.type === 'pointerup' && e.pointerType === 'touch') {
      moved = true;
      toggle(true);
    }
  }
  btn.addEventListener('pointerup', finishDrag);
  btn.addEventListener('pointercancel', finishDrag);
  btn.addEventListener('lostpointercapture', finishDrag);
  btn.addEventListener('click', function (e) {
    if (moved && e.detail) { moved = false; return; }
    toggle();
  });
  restorePos();
  window.addEventListener('resize', function () {
    var x = parseFloat(btn.style.left), y = parseFloat(btn.style.top);
    if (isFinite(x) && isFinite(y)) place(x, y); else positionPanel();
  });
  panel.querySelector('[data-pvai="close"]').onclick = toggle;
  if (agentBtn) agentBtn.onclick = function () { setAgentMode(!agentMode); };
  if (uiCopilotBtn) uiCopilotBtn.onclick = function (e) { if (e) e.stopPropagation(); openUiCopilotFromAssistant(); };
  if (modeToggle) modeToggle.onclick = function (e) {
    if (e) e.stopPropagation();
    if (!modesWrap) return;
    var on = modesWrap.classList.toggle('open');
    modeToggle.setAttribute('aria-expanded', on ? 'true' : 'false');
  };
  for (var mi = 0; mi < modeBtns.length; mi++) {
    (function (b) {
      b.onclick = function (e) {
        if (e) e.stopPropagation();
        setAiMode(b.getAttribute('data-pvai').slice(5));
      };
    })(modeBtns[mi]);
  }
  document.addEventListener('click', function (e) {
    if (!modesWrap || !modesWrap.classList.contains('open')) return;
    if (!modesWrap.contains(e.target)) closeModeMenu();
  });
  document.addEventListener('keydown', function (e) {
    if (!e || e.key !== 'Escape' || e.defaultPrevented) return;
    if (modesWrap && modesWrap.classList.contains('open')) {
      closeModeMenu();
      if (modesWrap.contains(e.target)) modeToggle.focus();
    } else if (open && (panel.contains(e.target) || e.target === btn)) {
      var settings = panel.querySelector('[data-pvai="settings"]');
      if (!panel.classList.contains('pvai-show-tasks') && settings.getAttribute('aria-expanded') === 'true') {
        settings.click(); settings.focus();
      } else if (!INLINE) toggle();
    }
  });
  panel.querySelector('[data-pvai="settings"]').onclick = function () {
    var s = document.getElementById('pvai-settings');
    s.style.display = s.style.display === 'block' ? 'none' : 'block';
    this.setAttribute('aria-expanded', String(s.style.display === 'block'));
  };
  // 🔄 清空屏幕输出：回到初始问候 + 示例问题（等同新开一次对话）
  panel.querySelector('[data-pvai="refresh"]').onclick = function () {
    if (busy) {
      addMsg('system', t('Please wait for the current reply to finish, then refresh.',
                         '请等当前回答输出完毕后再清空。'));
      return;
    }
    msgs.innerHTML = '';
    conv.length = 0;
    if (examplesBox && examplesBox.parentNode) {
      examplesBox.parentNode.removeChild(examplesBox);
      examplesBox = null;
    }
    greetEl = addMsg('system', t(I18N_GREET.split('|')[0], I18N_GREET.split('|')[1]));
    greetEl.setAttribute('data-i18n', I18N_GREET);
    examplesBox = renderExamples();
    if (open) input.focus();
  };
  panel.querySelector('#pvai-save').onclick = function () {
    try {
      localStorage.setItem('ai_api_key', document.getElementById('pvai-key').value.trim());
      localStorage.setItem('ai_model', document.getElementById('pvai-model').value.trim() || 'deepseek-chat');
    } catch (e) {}
    document.getElementById('pvai-settings').style.display = 'none';
    panel.querySelector('[data-pvai="settings"]').setAttribute('aria-expanded', 'false');
    addMsg('system', t('Settings saved.', '设置已保存。'));
  };
  panel.querySelector('#pvai-send').onclick = send;
  var stopBtn = panel.querySelector('#pvai-stop');
  if (stopBtn) stopBtn.onclick = stopAgentRequest;
  input.addEventListener('keydown', function (e) { if (e.key === 'Enter') send(); });

  // Inline hosts (homepage two-column layout) start "open": greet immediately
  // and keep the composer ready without stealing focus from the page.
  if (INLINE) {
    greetEl = addMsg('system', t(I18N_GREET.split('|')[0], I18N_GREET.split('|')[1]));
    greetEl.setAttribute('data-i18n', I18N_GREET);
    examplesBox = renderExamples();
  }

  // ── Language switch: refresh regions that JS generates ──
  // Static nodes already carry data-i18n* and are covered by
  // PVDB_i18n.apply(). Rebuilt here:
  //   a) starter examples (inline pages only) — rebuilt in place;
  //   b) composer placeholder — re-picked for the current task/KB mode;
  //   c) greeting bubble — only while the conversation is empty.
  // Conversation turns (conv) are never rewritten, so sent text, answers
  // and [n] citation numbering stay exactly as they were.
  function refreshLang() {
    try {
      if (window.PVDB_i18n && typeof window.PVDB_i18n.apply === 'function') window.PVDB_i18n.apply();
    } catch (e) {}
    try {
      // Rebuild only an area currently on screen: never inject starter
      // examples into a conversation that has already started.
      if (examplesBox && examplesBox.parentNode) {
        var afterEx = examplesBox.nextSibling;
        examplesBox.parentNode.removeChild(examplesBox);
        examplesBox = renderExamples();
        if (examplesBox && afterEx && afterEx.parentNode === msgs) msgs.insertBefore(examplesBox, afterEx);
      }
    } catch (e) { examplesBox = null; }
    try {
      syncModeButtons();
      var ph = agentMode ? I18N_AGENT_PH : modePh(aiMode);
      input.setAttribute('data-i18n-ph', ph);
      input.placeholder = t(ph.split('|')[0], ph.split('|')[1]);
    } catch (e) {}
    try {
      if (!conv.length && greetEl && greetEl.parentNode) {
        greetEl.innerHTML = '<div class="pvai-md">' +
          mdToHtml(t(I18N_GREET.split('|')[0], I18N_GREET.split('|')[1])) + '</div>';
        greetEl.setAttribute('data-i18n', I18N_GREET);
      }
    } catch (e) {}
  }

  var prevLangHandler = window.PVDB_onLangChange;
  window.PVDB_onLangChange = function (L) {
    if (typeof prevLangHandler === 'function') { try { prevLangHandler(L); } catch (e) {} }
    refreshLang();
  };

  // restore saved settings
  try {
    var k = localStorage.getItem('ai_api_key');
    if (k) document.getElementById('pvai-key').value = k;
    var m = localStorage.getItem('ai_model');
    if (m) document.getElementById('pvai-model').value = m;
  } catch (e) {}
})();
