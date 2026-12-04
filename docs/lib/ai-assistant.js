/* ============================================================
 * PlantVirusDB — Site-wide AI Assistant widget (shared)
 * ============================================================
 * One floating chat widget for every page of the hub. Talks to
 * the unified backend POST /api/chat (proxied by nginx to the
 * Primer Flask server, which grounds answers with live DB
 * records, cross-DB deep links and knowledge-base retrieval).
 *
 * Usage (any page, any sub-path):
 *   <script src="/lib/ai-assistant.js?v=1" data-context="reference_db" defer></script>
 *
 * Attributes:
 *   data-context  persona key sent to /api/chat
 *                 (reference_db|explorer|primers|knowledge|literature|
 *                  metabuli|vector|onekp|pamirdb|structures|fold|hub)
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
 * Task mode (optional): the "Task" toggle in the panel header turns
 * the next message into a controlled task plan (POST /api/agent/plan).
 * The plan card lists steps and a Run button; nothing is submitted to
 * any tool until the user presses Run (POST /api/agent/run with
 * confirm:true). With the toggle off the chat flow above is unchanged.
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
      ['What data does this site offer?', '这个网站有哪些数据？'],
      ['Where can I find primers for a virus?', '在哪里找某个病毒的引物？'],
      ['How many papers are tracked in Literature?', '文献追踪库收录了多少论文？'],
      ['Which database should I use for detection?', '做检测应该用哪个数据库？']
    ],
    reference_db: [
      ['How many plant virus families? Largest ones?', '植物病毒有多少科？最大的科是？'],
      ['Segmented vs non-segmented viruses: differences?', '分节段与非分节段病毒的区别？'],
      ['Main host types of plant viruses?', '植物病毒的主要宿主类型？'],
      ['dsDNA vs ssRNA proportions in plants?', '植物病毒中 dsDNA 与 ssRNA 的比例？']
    ],
    explorer: [
      ['What can I explore on this page?', '这个页面能探索什么？'],
      ['How to read the spatiotemporal map?', '时空分布图怎么看？'],
      ['Explain the CP variation analysis', '解释一下 CP 变异分析'],
      ['How to filter and export data?', '怎么筛选和导出数据？']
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
    metabuli: [
      ['What is metagenomic classification?', '什么是宏基因组分类？'],
      ['What inputs does Metabuli accept?', 'Metabuli 接受什么输入？'],
      ['How to interpret the report?', '结果报告怎么解读？'],
      ['Which databases are used here?', '这里用的是哪个参考库？']
    ],
    vector: [
      ['Which viruses do aphids transmit?', '蚜虫传播哪些病毒？'],
      ['Show whitefly-transmitted virus list', '列出粉虱传播的病毒'],
      ['How is virus-vector-host data curated?', '病毒-媒介-宿主数据怎么来的？'],
      ['Which vector transmits the most viruses?', '哪种媒介传播的病毒最多？']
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
    '#pvai-btn:hover{transform:scale(1.1)}',
    '#pvai-btn img{width:100%;height:100%;border-radius:50%;object-fit:contain;display:block}',
    '#pvai-panel .pvai-header .pvai-ttl{display:inline-flex;align-items:center;gap:8px;min-width:0}',
    '#pvai-panel .pvai-header .pvai-avatar{width:22px;height:22px;border-radius:50%;flex:none;object-fit:contain;background:radial-gradient(circle at 50% 42%,#12805d,#0b6e4f)}',
    '#pvai-panel{position:fixed;bottom:84px;right:24px;width:400px;max-width:calc(100vw - 32px);max-height:520px;background:#fff;border:1px solid #dee2e6;border-radius:12px;box-shadow:0 8px 32px rgba(0,0,0,.15);z-index:9998;display:none;flex-direction:column;font-family:-apple-system,BlinkMacSystemFont,Segoe UI,Roboto,sans-serif}',
    '#pvai-panel .pvai-header{display:flex;justify-content:space-between;align-items:center;padding:10px 16px;border-bottom:1px solid #eee;border-radius:12px 12px 0 0;background:linear-gradient(135deg,#1a5276,#1f6fa9);color:#fff;font-weight:600;font-size:14px}',
    '#pvai-panel .pvai-header .pvai-btns button{background:none;border:none;color:#fff;font-size:16px;cursor:pointer;margin-left:8px}',
    '#pvai-panel .pvai-header .pvai-btns button.pvai-taskbtn{background:rgba(255,255,255,.14);border:1px solid rgba(255,255,255,.55);color:#fff;font-size:11px;line-height:1.7;padding:1px 8px;border-radius:10px;vertical-align:middle}',
    '#pvai-panel .pvai-header .pvai-btns button.pvai-taskbtn.on{background:#fff;color:#1a5276;font-weight:700}',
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
    '#pvai-settings{display:none;padding:10px 12px;border-bottom:1px solid #eee;background:#f8f9fa}',
    '#pvai-settings .pvai-row{display:flex;gap:6px;flex-wrap:wrap}',
    '#pvai-settings input{flex:1;min-width:120px;padding:5px 8px;border:1px solid #dee2e6;border-radius:4px;font-size:12px}',
    '#pvai-settings button{padding:5px 10px;background:#1a5276;color:#fff;border:none;border-radius:4px;font-size:12px;cursor:pointer}',
    '#pvai-presets{display:flex;flex-wrap:wrap;gap:4px;padding:6px 10px;border-bottom:1px solid #eee;background:#fafafa}',
    '#pvai-presets .pvai-pq{background:#fff;border:1px solid #dee2e6;border-radius:14px;padding:3px 10px;font-size:12px;cursor:pointer;color:#555;white-space:nowrap;max-width:180px;overflow:hidden;text-overflow:ellipsis;transition:all .2s}',
    '#pvai-presets .pvai-pq:hover{background:#1a5276;color:#fff;border-color:#1a5276}',
    '#pvai-msgs{flex:1;overflow-y:auto;padding:10px;max-height:360px}',
    '#pvai-msgs .pvai-msg{margin:4px 0;padding:8px 12px;border-radius:10px;font-size:13px;line-height:1.5;max-width:85%;word-break:break-word;white-space:pre-wrap}',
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
  var I18N_TITLE = 'Plant Virus AI Assistant|植物病毒 AI 助手';
  var I18N_GREET = 'Hello! I am the site-wide AI assistant. Ask about viruses, primers, literature or any database on this hub.|你好！我是全站 AI 助手，可以回答病毒学知识、引物、文献或站内任何数据库的问题。';
  var I18N_PH = 'Type a question...|输入你的问题…';
  var I18N_SEND = 'Send|发送';
  var I18N_TASK = 'Task|任务';
  var I18N_TASK_PH = 'Describe a task: design primers, classify a FASTA, look up a species...|描述任务：设计引物、鉴定 FASTA、查询物种…';
  var I18N_TASK_ON = 'Task mode: your message becomes a plan. Nothing runs until you press Run.|任务模式：消息会先生成计划，按下“运行”前不会执行任何操作。';
  var I18N_TASK_OFF = 'Task mode off. Press Send to ask the chat assistant.|已退出任务模式。按“发送”向聊天助手提问。';
  var I18N_RUN = 'Run|运行';
  var I18N_RUN_HINT = 'Nothing runs until you press Run.|按下“运行”前不会执行任何操作。';
  var I18N_RUNNING = 'Running...|运行中…';
  var I18N_DONE = 'Done|已完成';
  var I18N_EXPIRED = 'Plan expired|计划已失效';
  var I18N_USED = 'Plan used — draft a new plan|计划已使用，请重新生成';
  var I18N_ASK_CHAT = 'Ask in chat instead|改用聊天提问';
  var I18N_PASTE_FASTA = 'Paste FASTA / sequence (optional if already included)|粘贴 FASTA / 序列（若已包含则可留空）';
  var I18N_NO_TOOL = 'Task mode is not enabled on this server (HTTP 404). Chat mode still works.|服务器未启用任务模式 (HTTP 404)，聊天模式仍可使用。';
  var I18N_PLAN_FAIL = 'Could not draft a task plan (HTTP |无法生成任务计划 (HTTP ';
  var I18N_RUN_FAIL = 'Run failed (HTTP |运行失败 (HTTP ';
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

  var style = document.createElement('style');
  style.textContent = css;
  document.head.appendChild(style);

  var btn = el('button', '');
  btn.id = 'pvai-btn';
  btn.title = t('AI Assistant', 'AI 助手');
  btn.setAttribute('data-i18n-title', 'AI Assistant|AI 助手');
  btn.setAttribute('aria-label', btn.title);
  var mimg = new Image();
  mimg.src = '/assets/brand/mascot.png';
  mimg.onerror = function(){ btn.textContent = 'AI'; btn.classList.add('pvai-noimg'); };
  btn.appendChild(mimg);

  var panel = el('div', '');
  panel.id = 'pvai-panel';
  panel.innerHTML =
    '<div class="pvai-header"><span class="pvai-ttl"><img class="pvai-avatar" src="/assets/brand/mascot.png" alt="" onerror="this.remove()"><span data-i18n="' + I18N_TITLE + '">' + t('Plant Virus AI Assistant', '植物病毒 AI 助手') + '</span></span>' +
    '<span class="pvai-btns"><button data-pvai="kb" class="pvai-taskbtn" data-i18n-title="KB Q&A mode|知识库问答模式" title="' + t('KB Q&A mode', '知识库问答模式') + '">' + t('KB', '知识库') + '</button>' +
    '<button data-pvai="task" class="pvai-taskbtn" data-i18n="' + I18N_TASK + '" data-i18n-title="Task mode|任务模式" title="' + t('Task mode', '任务模式') + '">' + t('Task', '任务') + '</button>' +
    '<button data-pvai="refresh" data-i18n-title="Clear conversation|清空对话，重新开始" title="' + t('Clear conversation', '清空对话，重新开始') + '">🔄</button>' +
    '<button data-pvai="settings" title="Settings">⚙</button><button data-pvai="close">×</button></span></div>' +
    '<div id="pvai-settings"><div class="pvai-row">' +
    '<input id="pvai-key" type="password" placeholder="DeepSeek API Key (optional)" data-i18n-ph="DeepSeek API Key (optional)|DeepSeek API 密钥（可选）">' +
    '<input id="pvai-model" value="deepseek-chat" style="width:120px;flex:none">' +
    '<button id="pvai-save">' + t('Save', '保存') + '</button>' +
    '</div></div>' +
    '<div id="pvai-presets"></div>' +
    '<div id="pvai-msgs"></div>' +
    '<div id="pvai-inputrow"><input id="pvai-input" placeholder="' + t(I18N_PH.split('|')[0], I18N_PH.split('|')[1]) + '" data-i18n-ph="' + I18N_PH + '">' +
    '<button id="pvai-send">' + t(I18N_SEND.split('|')[0], I18N_SEND.split('|')[1]) + '</button></div>';

  if (INLINE) {
    panel.className = 'pvai-inline';
    panel.style.display = 'flex';
    mountEl.appendChild(panel);
    var closeBtn = panel.querySelector('[data-pvai="close"]');
    if (closeBtn) closeBtn.style.display = 'none';
  } else {
    document.body.appendChild(btn);
    document.body.appendChild(panel);
  }

  var msgs = panel.querySelector('#pvai-msgs');
  var input = panel.querySelector('#pvai-input');
  var conv = [];
  var greetEl = null;   // greeting bubble, refreshed on language switch while conv is empty
  var open = INLINE;
  var busy = false;
  var taskMode = false;
  var taskHintShown = false;
  var taskBtn = panel.querySelector('[data-pvai="task"]');
  var kbMode = false;
  var kbHintShown = false;
  var kbBtn = panel.querySelector('[data-pvai="kb"]');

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

  function setTaskMode(on) {
    taskMode = !!on;
    if (taskMode && kbMode) setKbMode(false);
    if (taskBtn) {
      if (taskMode) taskBtn.classList.add('on'); else taskBtn.classList.remove('on');
    }
    var ph = taskMode ? I18N_TASK_PH : (kbMode ? 'KB Q&A|知识库问答' : I18N_PH);
    input.setAttribute('data-i18n-ph', ph);
    input.placeholder = t(ph.split('|')[0], ph.split('|')[1]);
    if (taskMode && !taskHintShown) {
      taskHintShown = true;
      var hint = addMsg('system', t(I18N_TASK_ON.split('|')[0], I18N_TASK_ON.split('|')[1]));
      hint.setAttribute('data-i18n', I18N_TASK_ON);
    }
    if (open) input.focus();
  }

  function setKbMode(on) {
    kbMode = !!on;
    if (kbMode && taskMode) {
      taskMode = false;
      if (taskBtn) taskBtn.classList.remove('on');
    }
    if (kbBtn) {
      if (kbMode) kbBtn.classList.add('on'); else kbBtn.classList.remove('on');
    }
    var ph = kbMode ? 'KB Q&A|知识库问答' : (taskMode ? I18N_TASK_PH : I18N_PH);
    input.setAttribute('data-i18n-ph', ph);
    input.placeholder = t(ph.split('|')[0], ph.split('|')[1]);
    if (kbMode && !kbHintShown) {
      kbHintShown = true;
      var hint = addMsg('system', t(
        'KB mode: answers come from the plant-virus knowledge base with [n] citations.',
        '知识库模式：回答来自植物病毒知识库，带 [n] 引用标注。'));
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

  function toggle() {
    if (INLINE) { if (input) input.focus(); return; }
    open = !open;
    panel.style.display = open ? 'flex' : 'none';
    if (open) {
      var br = btn.getBoundingClientRect();
      if (br.left + br.width / 2 < window.innerWidth / 2) { panel.style.left = '24px'; panel.style.right = 'auto'; }
      else { panel.style.right = '24px'; panel.style.left = 'auto'; }
    }
    if (open && !msgs.childElementCount) {
      greetEl = addMsg('system', t(I18N_GREET.split('|')[0], I18N_GREET.split('|')[1]));
      greetEl.setAttribute('data-i18n', I18N_GREET);
    }
    if (open) input.focus();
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
        context: CONTEXT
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
  function sendKb(text) {
    addMsg('user', text);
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
          buf += dec.decode(chunk, { stream: true });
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

  // ── Task mode: draft a plan, require an explicit Run ──
  function sendTask(text) {
    addMsg('user', text);
    busy = true;
    showTyping();
    fetch('/api/agent/plan', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        message: text,
        context: CONTEXT,
        conversation: conv.slice(-4)
      })
    }).then(readJsonResponse).then(function (res) {
      hideTyping();
      busy = false;
      var d = res.data;
      if (!d || !d.plan) {
        if (res.status === 404) {
          addMsg('system', t(I18N_NO_TOOL.split('|')[0], I18N_NO_TOOL.split('|')[1]));
        } else if (d && d.error) {
          addMsg('system', d.error);
        } else {
          addMsg('system', t(I18N_PLAN_FAIL.split('|')[0], I18N_PLAN_FAIL.split('|')[1]) + res.status + ')');
        }
        return;
      }
      addPlanCard(d.plan, text);
    }).catch(function (e) {
      hideTyping();
      busy = false;
      addMsg('system', t('Request failed: ', '请求失败：') + e.message);
    });
  }

  function formatPlanResult(taskType, r) {
    if (!r || typeof r !== 'object') return String(r || '');
    if (taskType === 'species_lookup') {
      if (!r.available) {
        return t('Primer database unavailable.', '引物数据库不可用。') + ' ' + (r.reason || '') + '\n' + (r.message || '');
      }
      var out = [];
      if (r.stats) {
        out.push(t('Primer DB overview', '引物数据库概览'));
        out.push('species: ' + (r.stats.species || 0) + ' · primers: ' + (r.stats.primers || 0) + ' · families: ' + (r.stats.families || 0));
        if (r.stats.primer_types) out.push('types: ' + JSON.stringify(r.stats.primer_types));
      }
      if (r.matches) {
        if (!r.matches.length) out.push(t('No matching species in the primer database.', '引物数据库中未找到匹配物种。'));
        r.matches.forEach(function (m) {
          var counts = '';
          if (m.primer_counts) {
            counts = Object.keys(m.primer_counts).map(function (k) { return k + '=' + m.primer_counts[k]; }).join(', ');
          }
          var tax = m.genus ? ' (' + m.genus + (m.family ? ' / ' + m.family : '') + ')' : '';
          out.push(m.species + tax + (counts ? ' — ' + counts : ''));
        });
      }
      return out.join('\n');
    }
    if (taskType === 'dataset_export') {
      return r.answer || (t('Matched ', '匹配 ') + (r.total || 0) + t(' records.', ' 条记录。'));
    }
    if (taskType === 'primer_design') {
      return t('Design job submitted: ', '设计任务已提交：') + r.job_id + '\n' + t('Status: ', '状态：') + r.status;
    }
    if (taskType === 'classify_contigs') {
      return t('Classification job submitted: ', '分类任务已提交：') + r.job_id + '\n' + t('Status: ', '状态：') + r.status;
    }
    if (taskType === 'knowledge_query') {
      return (r.answer_excerpt || '') + '\n' + t('Citations: ', '引用：') + (r.citation_count || 0);
    }
    return JSON.stringify(r);
  }

  function planResultLinks(taskType, r) {
    var out = [];
    var L = (r && r.links) || {};
    if (taskType === 'species_lookup') {
      if (r.pointer) out.push([t('Open primer search', '打开引物检索'), r.pointer]);
      if (r.matches) {
        r.matches.slice(0, 3).forEach(function (m) {
          if (m.url) out.push([m.species, m.url]);
        });
      }
    } else if (taskType === 'primer_design') {
      if (L.design) out.push([t('Open design page', '打开设计页面'), L.design]);
    } else if (taskType === 'classify_contigs') {
      if (L.status) out.push([t('Job status', '任务状态'), L.status]);
      if (L.page) out.push([t('Open Virus-Identify', '打开病毒鉴定'), L.page]);
    } else if (taskType === 'knowledge_query') {
      if (r.link) out.push([t('Open knowledge page', '打开知识库'), r.link]);
    } else if (taskType === 'dataset_export') {
      if (L.fasta) out.push([t('Download FASTA', '下载 FASTA'), L.fasta]);
      if (L.meta) out.push([t('Download metadata TSV', '下载元数据 TSV'), L.meta]);
      if (L.explorer) out.push([t('Open in Explorer', '在 Explorer 打开'), L.explorer]);
    }
    return out;
  }

  function showPlanResult(box, ok, text, links, taskType, raw) {
    box.style.display = 'block';
    box.className = 'pvai-plan-result' + (ok ? '' : ' err');
    box.textContent = '';
    box.appendChild(el('div', '', text || ''));
    (links || []).forEach(function (pair) {
      var href = pair[1];
      if (typeof href !== 'string' || href.charAt(0) !== '/') return;
      var a = el('a', '', pair[0] || href);
      a.href = href;
      a.target = '_blank';
      a.rel = 'noopener';
      box.appendChild(a);
    });
    if (ok && taskType === 'classify_contigs' && raw && raw.job_id) {
      var ib = el('button', 'pvai-interpret', t('Interpret result', '解读结果'));
      ib.onclick = function () { pollClassify(ib, raw.job_id); };
      box.appendChild(ib);
    }
    msgs.scrollTop = msgs.scrollHeight;
  }

  // Poll /api/agent/classify_result/<job_id> and show the interpreted result.
  function pollClassify(btn, jobId) {
    var tries = 0;
    btn.disabled = true;
    function tick() {
      btn.textContent = t('Reading result... ', '读取结果… ') + '(' + tries + ')';
      fetch('/api/agent/classify_result/' + encodeURIComponent(jobId))
        .then(readJsonResponse).then(function (res) {
          var d = res.data;
          if (d && d.done) {
            btn.textContent = t('Interpreted', '已解读');
            addMsg('ai', d.summary || '', d.blocks || []);
            return;
          }
          if (d && d.status) {
            tries++;
            if (tries >= 24) {
              btn.disabled = false;
              btn.textContent = t('Still running - open the status page', '仍在运行，请打开状态页');
              return;
            }
            setTimeout(tick, 5000);
            return;
          }
          btn.disabled = false;
          btn.textContent = t('Failed to read result', '读取结果失败');
        }).catch(function () {
          btn.disabled = false;
          btn.textContent = t('Failed to read result', '读取结果失败');
        });
    }
    tick();
  }

  // ── Research (bounded multi-step) rendering ──
  function terminationLabel(term) {
    if (term === 'insufficient_evidence') return t(I18N_INSUFFICIENT.split('|')[0], I18N_INSUFFICIENT.split('|')[1]);
    if (term === 'max_steps') return t(I18N_MAXSTEPS.split('|')[0], I18N_MAXSTEPS.split('|')[1]);
    return t(I18N_ANSWERED.split('|')[0], I18N_ANSWERED.split('|')[1]);
  }

  function safeHref(url) {
    if (typeof url !== 'string' || !url) return '';
    if (url.charAt(0) === '/') return url;
    if (/^https?:\/\//i.test(url)) return url;
    return '';
  }

  function renderResearchTrace(container, trace) {
    if (!Array.isArray(trace) || !trace.length) return;
    var det = document.createElement('details');
    det.className = 'pvai-trace';
    var sum = document.createElement('summary');
    sum.textContent = t('Trace (', '轨迹（') + trace.length +
      t(I18N_TRACE_STEPS.split('|')[0], I18N_TRACE_STEPS.split('|')[1]);
    det.appendChild(sum);
    var ul = document.createElement('ul');
    trace.forEach(function (step, i) {
      var li = document.createElement('li');
      var idx = (step && typeof step.index === 'number') ? step.index : (i + 1);
      var tool = (step && step.tool) ? String(step.tool) : '?';
      var status = (step && step.status) ? String(step.status) : '?';
      var ms = (step && typeof step.duration_ms === 'number') ? step.duration_ms : 0;
      var summaryText = (step && step.summary) ? String(step.summary) : '';
      li.textContent = idx + '. ' + tool + ' · ' + status + ' · ' + ms + ' ms' +
        (summaryText ? ' — ' + summaryText : '');
      if (status === 'error') li.className = 'pvai-trace-err';
      ul.appendChild(li);
    });
    det.appendChild(ul);
    container.appendChild(det);
  }

  // Renders a research run: the deterministic answer becomes an assistant
  // message (rendered by addMsg like any chat reply), while the result box
  // keeps the termination state, citation links and a compact collapsible trace.
  function showResearchResult(box, r) {
    box.style.display = 'block';
    box.className = 'pvai-plan-result';
    box.textContent = '';
    var head = el('div', '', t(I18N_TERMINATION.split('|')[0], I18N_TERMINATION.split('|')[1]) + terminationLabel(r.termination));
    box.appendChild(head);
    var ledger = Array.isArray(r.evidence_ledger) ? r.evidence_ledger : [];
    if (ledger.length) {
      var counts = { kb: 0, db: 0, web: 0 };
      ledger.forEach(function (f) { if (f && counts.hasOwnProperty(f.kind)) counts[f.kind] += 1; });
      box.appendChild(el('div', '', 'evidence: ' + ledger.length + ' (kb=' + counts.kb + ', db=' + counts.db + ', web=' + counts.web + ')'));
    }
    var cites = Array.isArray(r.citations) ? r.citations : [];
    var seen = {};
    cites.forEach(function (c) {
      if (!c || typeof c !== 'object') return;
      var href = safeHref(c.url);
      if (!href || seen[href]) return;
      seen[href] = true;
      var a = el('a', '', '[' + (c.ref || '?') + '] ' + (c.title || href));
      a.href = href;
      a.target = '_blank';
      a.rel = 'noopener';
      box.appendChild(a);
    });
    renderResearchTrace(box, r.trace);
    if (typeof r.answer === 'string' && r.answer.trim()) {
      addMsg('ai', r.answer.trim());
    }
    msgs.scrollTop = msgs.scrollHeight;
  }

  function runPlan(plan, btn, ta, resultBox) {
    if (!plan || !plan.plan_id || btn.disabled) return;
    btn.disabled = true;
    btn.textContent = t(I18N_RUNNING.split('|')[0], I18N_RUNNING.split('|')[1]);
    var params = {};
    if (ta && ta.value.trim()) params.sequence = ta.value.trim();
    fetch('/api/agent/run', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ plan_id: plan.plan_id, confirm: true, params: params })
    }).then(readJsonResponse).then(function (res) {
      var d = res.data;
      if (d && d.ok && d.result) {
        if (plan.task_type === 'research') {
          showResearchResult(resultBox, d.result);
        } else {
          showPlanResult(resultBox, true, formatPlanResult(plan.task_type, d.result),
            planResultLinks(plan.task_type, d.result), plan.task_type, d.result);
          if (Array.isArray(d.result.blocks)) {
            var bc = renderBlocks(d.result.blocks);
            if (bc) { msgs.appendChild(bc); msgs.scrollTop = msgs.scrollHeight; }
          }
        }
        btn.textContent = t(I18N_DONE.split('|')[0], I18N_DONE.split('|')[1]);
        btn.setAttribute('data-i18n', I18N_DONE);
        return;
      }
      var msg = (d && d.error) ? d.error : (t(I18N_RUN_FAIL.split('|')[0], I18N_RUN_FAIL.split('|')[1]) + res.status + ')');
      showPlanResult(resultBox, false, msg, []);
      var expired = res.status === 410 || (d && d.code === 'plan_expired');
      var consumed = res.status === 409 || (d && (d.code === 'plan_consumed' || d.plan_consumed === true));
      if (expired || consumed) {
        var label = expired ? I18N_EXPIRED : I18N_USED;
        btn.textContent = t(label.split('|')[0], label.split('|')[1]);
        btn.setAttribute('data-i18n', label);
      } else {
        btn.disabled = false;
        btn.textContent = t(I18N_RUN.split('|')[0], I18N_RUN.split('|')[1]);
      }
    }).catch(function (e) {
      showPlanResult(resultBox, false, t('Request failed: ', '请求失败：') + e.message, []);
      btn.disabled = false;
      btn.textContent = t(I18N_RUN.split('|')[0], I18N_RUN.split('|')[1]);
    });
  }

  function addPlanCard(plan, sourceText) {
    var isResearch = plan.task_type === 'research';
    var card = el('div', 'pvai-plan' + (isResearch ? ' pvai-plan-research' : ''));

    var head = el('div', 'pvai-plan-title');
    var headText = el('span', '', pick(plan.title, plan.title_zh) || plan.task_type || 'Plan');
    if (plan.title && plan.title_zh) headText.setAttribute('data-i18n', plan.title + '|' + plan.title_zh);
    head.appendChild(headText);
    var badge = el('span', 'pvai-badge' + (isResearch ? ' pvai-badge-research' : ''), plan.task_type || '');
    if (isResearch) {
      badge.textContent = t(I18N_RESEARCH.split('|')[0], I18N_RESEARCH.split('|')[1]);
      badge.setAttribute('data-i18n', I18N_RESEARCH);
    }
    head.appendChild(badge);
    card.appendChild(head);

    if (isResearch) {
      var rp = plan.params || {};
      var maxSteps = (typeof rp.max_steps === 'number') ? rp.max_steps : 5;
      var webOn = rp.include_web !== false;
      card.appendChild(el('div', 'pvai-research-meta',
        t(I18N_RESEARCH_META.split('|')[0], I18N_RESEARCH_META.split('|')[1]) + maxSteps +
        t(I18N_RESEARCH_META_STEPS.split('|')[0], I18N_RESEARCH_META_STEPS.split('|')[1]) +
        (webOn ? t('on', '开') : t('off', '关'))));
    }

    var stepsEn = plan.steps || [];
    var stepsZh = plan.steps_zh || [];
    var steps = (lang() === 'zh' && stepsZh.length) ? stepsZh : stepsEn;
    if (steps && steps.length) {
      var ol = el('ol', '');
      steps.forEach(function (s, i) {
        var li = el('li', '', s);
        if (stepsEn[i] && stepsZh[i]) li.setAttribute('data-i18n', stepsEn[i] + '|' + stepsZh[i]);
        ol.appendChild(li);
      });
      card.appendChild(ol);
    }

    var params = plan.params || {};
    var lines = [];
    Object.keys(params).sort().forEach(function (k) {
      if (k === 'sequence' || k === 'fasta') return;
      var v = params[k];
      if (v == null || v === '') return;
      if (typeof v === 'object') v = JSON.stringify(v);
      v = String(v);
      if (v.length > 180) v = v.slice(0, 180) + '…';
      lines.push(k + ': ' + v);
    });
    if (plan.has_sequence) lines.push('FASTA: ' + (plan.sequence_length || 0) + ' bp');
    if (lines.length) card.appendChild(el('div', 'pvai-params', lines.join('\n')));

    var notes = pick(plan.notes, plan.notes_zh);
    if (notes) {
      var nd = el('div', 'pvai-notes', notes);
      if (plan.notes && plan.notes_zh) nd.setAttribute('data-i18n', plan.notes + '|' + plan.notes_zh);
      card.appendChild(nd);
    }

    if (plan.requires_confirmation) {
      var needsFasta = (plan.task_type === 'primer_design' || plan.task_type === 'classify_contigs') && !plan.has_sequence;
      var ta = null;
      if (needsFasta) {
        var lab = el('div', 'pvai-fasta-label', t(I18N_PASTE_FASTA.split('|')[0], I18N_PASTE_FASTA.split('|')[1]));
        lab.setAttribute('data-i18n', I18N_PASTE_FASTA);
        card.appendChild(lab);
        var fileInput = el('input', 'pvai-fasta-file');
        fileInput.type = 'file';
        fileInput.accept = '.fasta,.fa,.fna,.txt';
        fileInput.onchange = function () {
          var f = fileInput.files && fileInput.files[0];
          if (!f) return;
          if (f.size > 1048576) {
            addMsg('system', t('FASTA is larger than 1 MB.', 'FASTA 超过 1 MB。'));
            return;
          }
          var rd = new FileReader();
          rd.onload = function () { ta.value = String(rd.result || ''); };
          rd.readAsText(f);
        };
        card.appendChild(fileInput);
        ta = el('textarea', '');
        ta.placeholder = t('>contig1\nACGT...', '>contig1\nACGT…');
        card.appendChild(ta);
      }
      var row = el('div', 'pvai-runrow');
      var runBtn = el('button', 'pvai-run', t(I18N_RUN.split('|')[0], I18N_RUN.split('|')[1]));
      runBtn.setAttribute('data-i18n', I18N_RUN);
      var hint = el('span', 'pvai-runhint', t(I18N_RUN_HINT.split('|')[0], I18N_RUN_HINT.split('|')[1]));
      hint.setAttribute('data-i18n', I18N_RUN_HINT);
      row.appendChild(runBtn);
      row.appendChild(hint);
      card.appendChild(row);
      var resultBox = el('div', 'pvai-plan-result');
      card.appendChild(resultBox);
      runBtn.onclick = function () { runPlan(plan, runBtn, ta, resultBox); };
    } else {
      var row2 = el('div', 'pvai-runrow');
      var chatBtn = el('button', 'pvai-run', t(I18N_ASK_CHAT.split('|')[0], I18N_ASK_CHAT.split('|')[1]));
      chatBtn.setAttribute('data-i18n', I18N_ASK_CHAT);
      chatBtn.onclick = function () {
        setTaskMode(false);
        input.value = sourceText || '';
        var off = addMsg('system', t(I18N_TASK_OFF.split('|')[0], I18N_TASK_OFF.split('|')[1]));
        off.setAttribute('data-i18n', I18N_TASK_OFF);
        input.focus();
      };
      row2.appendChild(chatBtn);
      card.appendChild(row2);
    }

    msgs.appendChild(card);
    msgs.scrollTop = msgs.scrollHeight;
    return card;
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

  function send() {
    var text = input.value.trim();
    if (!text || busy) return;
    if (!taskMode && !/引物|primer/i.test(text) && (RE_DATA_TASK.test(text) || RE_CLASSIFY_TASK.test(text))) {
      setTaskMode(true);
      input.value = '';
      sendTask(text);
      return;
    }
    if (examplesBox && examplesBox.parentNode) {
      examplesBox.parentNode.removeChild(examplesBox);
      examplesBox = null;
    }
    input.value = '';
    if (kbMode) sendKb(text);
    else if (taskMode) sendTask(text);
    else sendChat(text);
  }

  // Launcher: drag to move, click to open. Position is remembered in
  // localStorage and re-clamped on resize. Pointer events cover mouse and
  // touch; a 5px threshold separates drag from click.
  var POS_KEY = 'pvai_btn_pos';
  var dragId = null, moved = false, offX = 0, offY = 0, downX = 0, downY = 0;
  function place(x, y) {
    var w = btn.offsetWidth || 48, h = btn.offsetHeight || 48;
    var x2 = Math.max(4, Math.min(x, window.innerWidth - w - 4));
    var y2 = Math.max(4, Math.min(y, window.innerHeight - h - 4));
    btn.style.left = x2 + 'px'; btn.style.top = y2 + 'px';
    btn.style.right = 'auto'; btn.style.bottom = 'auto';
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
  btn.style.touchAction = 'none';
  btn.addEventListener('pointerdown', function (e) {
    if (e.pointerType === 'mouse' && e.button !== 0) return;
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
  btn.addEventListener('pointerup', function (e) {
    if (dragId !== e.pointerId) return;
    dragId = null;
    if (moved) savePos();
  });
  btn.addEventListener('pointercancel', function () { dragId = null; });
  btn.addEventListener('click', function () {
    if (moved) { moved = false; return; }
    toggle();
  });
  restorePos();
  window.addEventListener('resize', function () {
    var x = parseFloat(btn.style.left), y = parseFloat(btn.style.top);
    if (isFinite(x) && isFinite(y)) place(x, y); else restorePos();
  });
  panel.querySelector('[data-pvai="close"]').onclick = toggle;
  if (taskBtn) taskBtn.onclick = function () { setTaskMode(!taskMode); };
  if (kbBtn) kbBtn.onclick = function () { setKbMode(!kbMode); };
  panel.querySelector('[data-pvai="settings"]').onclick = function () {
    var s = document.getElementById('pvai-settings');
    s.style.display = s.style.display === 'block' ? 'none' : 'block';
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
    addMsg('system', t('Settings saved.', '设置已保存。'));
  };
  panel.querySelector('#pvai-send').onclick = send;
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
      var ph = kbMode ? 'KB Q&A|知识库问答' : (taskMode ? I18N_TASK_PH : I18N_PH);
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
