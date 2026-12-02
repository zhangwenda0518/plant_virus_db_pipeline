/* ============================================================
 * Plant Virus DB — 全站统一顶部导航（site-nav v4.4）
 * ============================================================
 * v3:  currentScript 同步期捕获 / 自动学术页脚（data-footer="off" 可关）
 * v3.1/v3.2: 补 Structures / Phylogeny / Workflow / Coverage / Evidence / Methods
 * v4.0（2026-10-30）: 22 项平铺改为四大分组下拉 + Methods 直链
 * v4.1（2026-10-30）: 胶囊顶栏 + 真实三级飞出子菜单（Reference / Structures /
 *     Relations / Genes / Phylogeny / PV-miRNA / Help & Docs）
 * v4.2（2026-10-30）: 三处打磨：
 *     - 分组按钮改用完整名称（Data Resources / Analysis Tools /
 *       Data Quality & Context / Knowledge & Support），与首页分区标题一致；
 *     - 修复触屏笔电（maxTouchPoints>0 且有 hover）三级面板未定位、
 *       盖住二级菜单的 bug：hover 能力改用 matchMedia('(hover: none)') 判定，
 *       三级面板显隐只由 JS 的 .sub-open 控制（先定位后显示）；
 *     - 二级 / 三级菜单条目全部改胶囊外观（999px 圆角、纵排间隙、
 *       面板 18px 圆角 + 描边），整体观感更轻。
 * v4.3（2026-10-31）: Help & Docs 独立为顶级分组——原为 Knowledge & Support
 *     组内的三级飞出子菜单，19 个指南项飞出面板过长且盖住页面内容；
 *     现改为顶栏一级按钮，点开即两级下拉直列全部指南（与其它分组同构，
 *     不再有三级飞出）。Knowledge & Support 组保留 Literature / Knowledge RAG
 *     / Resources 三项。
 * v4.5（2026-11-01）: Analysis Tools 组补 ORF & Protein Annotation
 *     （含 Annotate / Reference Proteins / Protein Clusters 三级）与
 *     Protein Annotation DB —— 此前两个模块在全站导航里缺失，是孤岛。
 * v4.6（2026-11-16）: 新增第五分组「Disease & Resistance|病害与抗性」
 *     （Diseases / Symptom Photos / Antiviral Chemistry / Genes & sRNAs /
 *     miRNA Targets），与首页同名新分区对应；Photos、Genes & sRNAs 从
 *     Data Resources 组移入该组；Data Quality & Context 组补 Control &
 *     Detection（此前防控模块在全站导航缺失）。
 * v4.7（2026-11-16）: Literature Mining（/litmin/）补入 Knowledge & Support
 *     组（此前全站导航缺失，是孤岛）；它挖掘的就是 Literature 追踪的同一
 *     33,325 篇语料，放知识组形成「追踪→挖掘→RAG 问答」链。Coverage 留在
 *     Data Quality & Context（质量套件本体，不随迁）。
 * v4.14（2026-11-17）: miRNA 靶标浏览整合进免疫基因浏览器——/mirna/ 四标签浏览器
 *     以 iframe 内嵌至 gene_browser.html#mirna（embed=1 隐藏页头）；miRNA Targets
 *     从 Analysis Tools 移除，Genes & sRNAs 二级新增「miRNA Targets Browser」。
 * v4.15（2026-11-18）: Literature Mining 入口收敛到 Evidence——一级条目移除，
 *     Evidence 改为二级（Evidence records / Literature evidence）；/litmin/ 定位为
 *     句级证据钻取页，实体卡片、疾病抽屉、基因页与关系页直接深链。
 * v4.16（2026-11-23）: Analysis Tools 组新增 Schematic Atlas（/figures/）——
 *     全库病毒种的模式图库（粒体/基因组/传播/分布示意），模块首次上线。
 * v4.17（2026-11-25）: Analysis Tools 新增 ViralZone（/viralzone/）——SIB
 *     ViralZone 植物病毒科/属 factsheet 的本地镜像（形态、基因组、复制、宿主，
 *     CC BY 4.0，含原文与 ICTV/NCBI/UniProt 外链）。
 * v4.18（2026-11-25）: Data Resources 新增 Families & Genera（/taxa/）——
 *     ICTV Report 科/属章节 + ViralZone + 本地物种/寄主/国家统计的科属知识页，
 *     补上站内长期缺失的“科/属”层（此前只有物种页与分类树）。
 * v4.21（2026-11-26）: Relations（/relations/ 病毒–媒介–宿主）卡片与菜单项从
 *     Data Resources 移入 Disease & Resistance 组末——宿主范围/媒介传播本质上是
 *     病害与抗性证据层，与 Compare/Evidence/Control 同组更顺。
 * v4.22（2026-11-27）: Data Resources 新增 Sequence Features & RNA（/features/）——
 *     残基级蛋白特征轨道 + 全长 RNA 二级结构（RNAfold，2,147 条基因组）。
 *     该页此前线上可访问但全站零入口（无导航、无首页卡、无帮助页），是孤岛。
 * v4.20（2026-11-26）: 首页与导航同步换位——Explorer（/explorer/）卡片/菜单项
 *     从 Data Resources 移入 Analysis Tools 且置顶；Families & Genera（/taxa/）与
 *     SRA Monitor（/sra/）回到 Data Resources（SRA 恢复显示，含 1KP 子项）。
 *     口径：Explorer 是交互式分析入口；科属页与 SRA 监测是被浏览的数据层。
 * v4.22（2026-11-27）: 顶栏新增全站搜索胶囊（Search / Ctrl+K）——点击或快捷键
 *     惰性加载 /lib/command-palette.js（cmdk 概念的原生 JS 复刻：本地模块索引
 *     + /api/v1/search 全库检索，键盘导航、焦点还原）。同时向 palette 暴露
 *     PVDB_nav.GROUPS / FLAT 作为模块数据源。
 * v4.26（2026-12-01）: Analysis Tools 新增 Genome Browser（/tools/vgv/）——
 *     VGV（作者授权）植物病毒适配版：序列 / CDS / 蛋白 / Pfam / GC 轨道，站内唯一基因组浏览器；
 *     原 igv.js 页面（/tools/genome/）已重定向下线。
 * v4.25（2026-12-01）: Analysis Tools 新增 Comparative & Evo（/tools/analyze/）——
 *     Rust/WASM 本地工作台：SDT identity 矩阵 / GC3 / RSCU/ENC / Ka-Ks / π/θ/
 *     Tajima/Fu / mismatch / NJ 树 / RTT / Fitch 迁移；与 MMPV-RNA 的
 *     popgen_analysis.py、utils/dnasp.py 口径逐项对齐，序列不上传。
 * v4.24（2026-12-01）: Analysis Tools 新增 Browser Workbench（/tools/walrus/）——
 *     HyPhy 3 WALRUS 的本地 WASM 镜像：密码子比对 + MG94 进化树 + 重组 ΔBIC
 *     扫描 + 选择压力检验全部在浏览器内完成，序列不上传；仅接受单 CDS。
 * v4.23（2026-11-29）: 双模式（用户 / 开发者）。顶栏注入模式胶囊，开发者模式
 *     才追加 Developer 分组（控制台 / 任务中心 / 服务健康 / 审计入口）。
 *     模式与 UI 由 /lib/mode.js 统一管理；本文件只保证：
 *       ① 同步期先落 html[data-pvdb-mode]，避免开发者区块闪现；
 *       ② 开发者分组始终带 .dev-only，用户模式下 CSS 直接隐藏；
 *       ③ 加载 mode.js（页面已加载则复用）。
 * v4.19（2026-11-25）: 移除 Schematic Atlas（/figures/）——形态已由 ViralZone /
 *     科属页覆盖，基因组由 Explorer/Reference 提供；旧链接 301 → /viralzone/。
 * v4.13（2026-11-17）: 病害与抗性组瘦身——SRA Monitor 暂不显示(含 1KP 子项);
 *     Diseases+Symptom Photos 合并为「病害与症状」(二级: 病毒病害/症状照片);
 *     Alerts 扩为「检疫与疫情」(二级: 疫情上下文/QPD 对照); miRNA Targets 与
 *     Docking 移入 Analysis Tools; Virus Directory 条目入 Data Resources。
 * v4.12（2026-11-17）: Literature Mining（/litmin/）从 Knowledge & Support
 *     移入 Disease & Resistance 组末尾——它挖掘的是媒介传播/宿主关联/产量损失/抗性声明，
 *     属病害与抗性证据层。该组条目已达 12 项，分组细化待定。
 * v4.11（2026-11-17）: Explorer（/explorer/ 病毒浏览器）从 Analysis Tools
 *     移入 Data Resources 组末尾——它本质是数据浏览入口，与 Reference/Structures 同类。
 * v4.10（2026-11-16）: Docking 增加二级菜单——Results（/docking/）与
 *     Online Docking（/docking/run/，上传 PDB+SDF 在线跑 Vina）。
 * v4.13（2026-11-18）: Virus Directory（/viruses/）并入 Reference 两页的筛选栏与
 *     实体卡片；旧入口 301 → /reference/，导航不再单列。
 * v4.12（2026-11-17）: 新增 QPD Benchmark（/qpd/）——808 个 QPD Viruses/Viroids
 *     taxa、231 个国家/地区来源索引、84 个国家/地区有法规文件、方法学与原文入口。
 * v4.9（2026-11-16）: Disease & Resistance 组新增 Docking（/docking/）——
 *     抗病毒化合物 × 病毒蛋白结构的对接结果页（亲和力排名 / 出版图 / 3D 姿势查看器）。
 * v4.8（2026-11-16）: 撤销「Data Quality & Context|数据质量与动态」分组——
 *     SRA Monitor / Compare / Evidence / Alerts / Control & Detection 并入
 *     「Disease & Resistance|病害与抗性」组末尾；Coverage Matrix（/coverage/）
 *     单独移入「Knowledge & Support|知识与支持」组（Knowledge RAG 之后）。
 *     数据覆盖矩阵按用户口径归为知识与支持类资源。
 * v4.4（2026-10-31）: Phylogeny（进化树）条目从 Analysis Tools 组移入
 *     Data Resources 组末尾（SRA Monitor 之后），三级 sub 原样保留。
 * 设计基准：/pamirdb/ 工作台导航（2026-10 线上版）
 *   深蓝→绿 135° 渐变、46px 高、sticky 顶置、当前栏目白底高亮。
 *
 * 用法（放在 <body> 开头，越早越好，i18n.js 才能翻译到它）：
 *   <script src="/lib/site-nav.js"></script>
 * 可选属性：
 *   data-badge="103,642 primers"   右侧徽标文字（可在运行时用
 *                                  PVDB_nav.setBadge('...') 覆盖）
 *   data-active="/primers/"        强制高亮某项（默认按 URL 自动识别）
 *
 * 本脚本会自动补载 /i18n.js（若页面未引入），使全部页面获得
 * 中英切换浮钮；导航文案自带 data-i18n 双语标注。
 * ============================================================ */
(function () {
  'use strict';
  if (window.PVDB_nav) return;

  // 同步执行期一次性抓取 <script> 标签（DOMContentLoaded 之后 currentScript 为 null，
  // data-active / data-badge / data-footer 会静默失效 —— v3 修复）
  var ME = (typeof document.currentScript === 'object' && document.currentScript) || null;

  /* v4.23 双模式：导航注入前先落 html[data-pvdb-mode]，避免开发者分组闪现。
     完整状态管理（写回 / 切换 / 事件）在 /lib/mode.js，这里只做同步预置。 */
  (function earlyMode() {
    var m = null;
    try {
      var hit = /[?&]mode=([^&]+)/.exec(window.location.search || '');
      if (hit) {
        var v = decodeURIComponent(hit[1]).toLowerCase();
        if (v === 'dev' || v === 'developer' || v === 'admin' || v === '1') m = 'dev';
        else if (v === 'user' || v === 'public' || v === '0') m = 'user';
      }
    } catch (e) {}
    if (!m) {
      try {
        var saved = window.localStorage.getItem('pvdb_mode');
        if (saved === 'dev' || saved === 'user') m = saved;
      } catch (e) {}
    }
    /* 2026-12-01 页面密码：会话里没有 token + 解锁标记时，dev 一律按 user 渲染，
       mode.js 载入后会弹密码框；避免 nav 先落 dev 造成内部入口闪现。 */
    if (m === 'dev') {
      var ok = false;
      try {
        ok = window.sessionStorage.getItem('pvdb_dev_unlocked') === '1' &&
             !!window.sessionStorage.getItem('pvdb_admin_token');
      } catch (e) {}
      if (!ok) m = 'user';
    }
    m = m || 'user';
    try { document.documentElement.setAttribute('data-pvdb-mode', m); } catch (e) {}
  })();

  var CSS = [
    '#pvdb-nav{background:linear-gradient(135deg,#134e6f,#1a5276 55%,#0f766e);color:#fff;',
    'min-height:50px;display:flex;align-items:center;flex-wrap:wrap;padding:0 18px;gap:8px;',
    'position:sticky;top:0;z-index:9999;box-shadow:0 2px 8px rgba(0,0,0,.15);',
    'font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif;font-size:13px}',
    '#pvdb-nav .brand{font-weight:700;font-size:15px;margin-right:10px;letter-spacing:.5px;color:#fff;text-decoration:none;flex-shrink:0}',
    '#pvdb-nav .brand span{color:#7dcea0}',
    /* v4.1 胶囊外观：顶栏直链与分组按钮统一胶囊形 */
    '#pvdb-nav>a{color:rgba(255,255,255,.8);text-decoration:none;padding:6px 16px;border-radius:999px;font-size:13px;line-height:1.4;transition:.15s;flex-shrink:0;display:inline-block}',
    '#pvdb-nav>a:hover,#pvdb-nav>a.on,#pvdb-nav>a.active{color:#fff;background:rgba(255,255,255,.22)}',
    '#pvdb-nav .grp{position:relative;flex-shrink:0}',
    '#pvdb-nav .grp-btn{display:inline-flex;align-items:center;gap:6px;background:rgba(255,255,255,.10);border:0;cursor:pointer;color:rgba(255,255,255,.85);padding:6px 16px;border-radius:999px;font-size:13px;line-height:1.4;font-family:inherit;transition:.15s}',
    '#pvdb-nav .grp-btn:hover,#pvdb-nav .grp.open>.grp-btn,#pvdb-nav .grp:focus-within>.grp-btn,#pvdb-nav .grp.on>.grp-btn{color:#fff;background:rgba(255,255,255,.24)}',
    '#pvdb-nav .grp-btn .car{font-size:8px;opacity:.7;transform:translateY(1px);transition:transform .15s}',
    '#pvdb-nav .grp.open .car,#pvdb-nav .grp:focus-within .car{transform:translateY(1px) rotate(180deg)}',
    /* v4.2 菜单放宽 + 全胶囊：面板内条目均为胶囊形（flex 纵排 + 间隙） */
    '#pvdb-nav .menu{position:absolute;top:calc(100% + 6px);left:0;min-width:240px;background:#fff;border-radius:18px;box-shadow:0 14px 36px rgba(10,30,50,.22);padding:10px;display:none;flex-direction:column;gap:3px;z-index:10001;max-height:min(72vh,560px);overflow-y:auto;overflow-x:hidden}',
    '#pvdb-nav .grp.open>.menu,#pvdb-nav .grp:focus-within>.menu{display:flex}',
    '#pvdb-nav .grp.flip>.menu{left:auto;right:0}',
    '#pvdb-nav .menu a{display:flex;align-items:center;justify-content:space-between;gap:10px;color:#243b53;padding:9px 15px;border-radius:999px;font-size:13.5px;line-height:1.5;white-space:nowrap;transition:background .12s,color .12s}',
    '#pvdb-nav .menu a:hover{background:#eaf5ee;color:#1a3a5c}',
    '#pvdb-nav .menu a.on{background:#e2f2e9;color:#256b47;font-weight:600}',
    /* v4.1 三级飞出子菜单（.has-sub 包裹父项 + .sub 面板）；显隐只由 JS 的 .sub-open
     * 控制，保证每次显示前都先跑过 placeSub 定位（触屏笔电 maxTouchPoints>0 也走 hover） */
    '#pvdb-nav .has-sub{position:relative}',
    '#pvdb-nav a.mi-sub-link::after{content:"\\25B8";opacity:.45;font-size:11px;flex-shrink:0;transition:transform .15s}',
    '#pvdb-nav .has-sub:hover>a.mi-sub-link::after,#pvdb-nav .has-sub.sub-open>a.mi-sub-link::after{opacity:.9;transform:translateX(2px)}',
    '#pvdb-nav .sub{position:fixed;min-width:220px;background:#fff;border:1px solid #e8eef3;border-radius:18px;box-shadow:0 14px 36px rgba(10,30,50,.22);padding:10px;display:none;flex-direction:column;gap:3px;z-index:10002;max-height:min(64vh,480px);overflow-y:auto}',
    '#pvdb-nav .sub a{font-size:13px;padding:8px 14px}',
    '#pvdb-nav .has-sub.sub-open>.sub{display:flex}',
    '#pvdb-nav .spacer{flex:1}',
    /* v4.23 双模式：默认隐藏 .dev-only（脚本未加载/JS 失败也不会漏出内部入口） */
    'html:not([data-pvdb-mode="dev"]) .dev-only{display:none!important}',
    'html[data-pvdb-mode="dev"] .user-only{display:none!important}',
    '#pvdb-nav .grp.dev-grp>.grp-btn{background:rgba(180,83,9,.86);border:1px solid rgba(253,230,138,.45)}',
    '#pvdb-nav .grp.dev-grp>.grp-btn:hover,#pvdb-nav .grp.dev-grp.open>.grp-btn{background:#b45309}',
    '#pvdb-nav .grp.dev-grp>.grp-btn .car{color:#fde68a}',
    '#pvdb-nav .dev-dot{width:7px;height:7px;border-radius:50%;background:#fde68a;display:inline-block;flex-shrink:0}',
    '#pvdb-nav .badge{background:rgba(255,255,255,.15);color:#fff;font-size:11px;padding:3px 9px;border-radius:999px;flex-shrink:0}',
    '@media (max-width:860px){#pvdb-nav .badge{display:none}#pvdb-nav .pvdb-search{display:none}}',
        /* v4.22 search pill */
    '#pvdb-nav .pvdb-search{display:inline-flex;align-items:center;gap:6px;background:rgba(255,255,255,.10);border:1px solid rgba(255,255,255,.24);color:rgba(255,255,255,.85);border-radius:999px;padding:4px 12px;font-size:12px;cursor:pointer;font-family:inherit;transition:.15s;flex-shrink:0}',
    '#pvdb-nav .pvdb-search:hover,#pvdb-nav .pvdb-search:focus-visible{background:rgba(255,255,255,.22);color:#fff}',
    '#pvdb-nav .pvdb-search kbd{font-family:inherit;font-size:10px;color:rgba(255,255,255,.85);background:rgba(255,255,255,.16);border:0;border-radius:4px;padding:1px 5px}',
    '#pvdb-nav .pvdb-search svg{display:block}',
'#pvdb-nav #pvdb-lang-slot{position:sticky;right:0;display:flex;align-items:center;margin-left:auto;padding-left:12px;background:#17554a;z-index:3;box-shadow:-8px 0 10px rgba(0,0,0,.14)}',
    '#pvdb-nav #pvdb-lang-btn{border-radius:999px}',
    '#pvdb-nav #pvdb-lang-btn:hover{background:rgba(255,255,255,.28)}',
    /* 2026-11-29 移动端：单行 56px + 汉堡抽屉（此前 860px 平铺高 180px 遮挡正文） */
    '#pvdb-nav .nav-toggle{display:none;background:rgba(255,255,255,.14);border:0;color:#fff;font-size:20px;line-height:1;padding:0;width:44px;height:44px;border-radius:10px;cursor:pointer;margin-left:8px;flex-shrink:0}',
    '#pvdb-nav .nav-toggle:focus-visible{outline:2px solid #fff;outline-offset:2px}',
    '@media (max-width:860px){#pvdb-nav{min-height:56px;padding:0 10px;flex-wrap:nowrap}#pvdb-nav .brand{width:auto;margin:0;font-size:14px;white-space:nowrap}',
    '#pvdb-nav .nav-toggle{display:inline-flex;align-items:center;justify-content:center}',
    '#pvdb-nav .grp,#pvdb-nav>a{display:none}',
    '#pvdb-nav.mopen{position:fixed;inset:0;height:100vh;overflow:auto;flex-wrap:wrap;align-content:flex-start;padding:12px 14px 60px;background:linear-gradient(160deg,#134e6f,#17554a)}',
    '#pvdb-nav.mopen .brand{width:100%;margin-bottom:8px;font-size:16px}',
    '#pvdb-nav.mopen .nav-toggle{position:absolute;top:10px;right:12px}',
    '#pvdb-nav.mopen .grp,#pvdb-nav.mopen>a{display:block;width:100%;margin:3px 0}',
    '#pvdb-nav.mopen .grp-btn{width:100%;justify-content:space-between;min-height:46px;font-size:15px;border-radius:12px;padding:0 16px}',
    '#pvdb-nav.mopen>a{min-height:46px;font-size:15px;border-radius:12px;padding:12px 16px}',
    '#pvdb-nav.mopen .menu{position:static;display:none;box-shadow:none;background:rgba(255,255,255,.10);border-radius:12px;margin:4px 0 8px;max-height:none;overflow:visible}',
    '#pvdb-nav.mopen .grp.open>.menu{display:flex}',
    '#pvdb-nav.mopen .menu a{min-height:44px;background:#fff;font-size:14px}',
    '#pvdb-nav.mopen .sub{position:static;box-shadow:none;background:#f3f8f5;margin:2px 0 4px 10px;border-radius:12px;max-height:none;overflow:visible}',
    '#pvdb-nav.mopen .has-sub>.sub{display:none}#pvdb-nav.mopen .has-sub.sub-open>.sub{display:flex}',
    '#pvdb-nav.mopen #pvdb-lang-slot{position:static;margin:10px 0;background:transparent;box-shadow:none;justify-content:flex-start}',
    'body.pvdb-nav-open{overflow:hidden}}',
    'html{scroll-padding-top:64px}',
    /* v3 学术页脚：数据版本 + 许可 + GitHub + 引用格式（页面已有页脚时自动跳过） */
    '.pvdb-site-footer{margin-top:28px;padding:16px 20px 20px;text-align:center;font-size:12px;color:#5d6b7a;border-top:1px solid #e8eef3;line-height:1.9}',
    '.pvdb-site-footer a{color:#1f6fa9;text-decoration:none}',
    '.pvdb-site-footer a:hover{text-decoration:underline}',
    '.pvdb-site-footer .cite{color:#5d6b7a;font-size:11px}',
'.sr-only{position:absolute;width:1px;height:1px;padding:0;margin:-1px;overflow:hidden;clip:rect(0 0 0 0);white-space:nowrap;border:0}',
'.pvdb-skip{position:absolute;left:-9999px;top:0;background:#fff;color:#12324a;padding:8px 14px;z-index:100000;border-radius:0 0 8px 0}',
'.pvdb-skip:focus{left:0}',
'@media print{table,tr,td,th{break-inside:avoid}}',
  ].join('');

  /* v4.1 分组：与首页四大分区同名同口径；sub = 三级飞出（URL 均为线上实际路由） */
  var GROUPS = [
    { t: 'Sequences & Structures', i: 'Sequences & Structures|序列与结构', items: [
      { t: 'Reference', h: '/reference/', i: 'Reference|参考数据库', sub: [
        { t: 'Reference Home', h: '/reference/', i: 'Reference Home|参考库首页' },
        { t: 'Segmented Genomes', h: '/reference/segmented.html', i: 'Segmented Genomes|分节基因组浏览器' },
        { t: 'Non-segmented Genomes', h: '/reference/nonsegmented.html', i: 'Non-segmented Genomes|无分节基因组浏览器' },
        { t: 'Reference Proteins', h: '/reference/protein/', i: 'Reference Proteins|参考蛋白' },
        { t: 'Download Data', h: '/reference/download.html', i: 'Download Data|数据下载' },
        { t: 'Submit Sequences', h: '/reference/submit.html', i: 'Submit Sequences|序列提交' }
      ]},
      { t: 'Sequence Features & RNA', h: '/features/', i: 'Sequence Features & RNA|序列特征与 RNA 二级结构' },
      { t: 'Structures', h: '/structures3d/', i: 'Structures|蛋白结构', sub: [
        { t: 'RVPSD · AF2 Library', h: '/structures3d/', i: 'RVPSD · AF2 Library|RVPSD · AF2 结构库' },
        { t: 'Structure Atlas (reconciled)', h: '/structures3d/atlas/', i: 'Structure Atlas (reconciled)|结构总览（覆盖对账）' },
        { t: 'VAD Supplement', h: '/structures3d/vad.html', i: 'VAD Supplement|VAD 结构补充' },
        { t: 'Lite Subset Viewer', h: '/structures3d/lite.html', i: 'Lite Subset Viewer|轻量子集查看' }
      ]},
      { t: 'ScanFold RNA Structure', h: '/scanfold/', i: 'ScanFold RNA Structure|ScanFold RNA 结构扫描' },
      { t: 'Browser Workbench', h: '/tools/walrus/', i: 'Browser Workbench|浏览器本地分析', sub: [
        { t: 'HyPhy / WALRUS (WASM)', h: '/tools/walrus/', i: 'HyPhy / WALRUS (WASM)|HyPhy 本地分析' },
        { t: 'Cross-species Gene Catalog', h: '/tools/walrus/genes/', i: 'PlantVirusDB Gene Catalog|PlantVirusDB 基因目录' },
        { t: 'Intraspecific Species Cohorts', h: '/tools/walrus/species/', i: 'Species Cohorts (intraspecific)|种内 cohort' },
        { t: 'Genome → CDS (cawlign Extract)', h: '/tools/walrus/extract/', i: 'cawlign Extract (genome→CDS)|cawlign 参考提取 CDS' },
        { t: 'Comparative & Evo (WASM)', h: '/tools/analyze/', i: 'Comparative & Evo (WASM)|比较基因组与进化动力学' },
        { t: 'Genome Browser (VGV)', h: '/tools/vgv/', i: 'Genome Browser (VGV)|基因组浏览器' }
      ]},
      { t: 'Phylogeny', h: '/phylo/', i: 'Phylogeny|进化树', sub: [
        { t: 'Taxonomy + Molecular Trees', h: '/phylo/', i: 'Taxonomy + Molecular Trees|分类树 + 分子树' },
        { t: 'Family-level Trees', h: '/phylo/molecular/families/', i: 'Family-level Trees|科级分子树' }
      ]},
      { t: 'EVE Landscape', h: '/eve/', i: 'EVE Landscape|EVE 全景' },
      { t: 'Explorer', h: '/explorer/', i: 'Explorer|病毒浏览器' },
    ]},
    { t: 'Virus Profiles', i: 'Virus Profiles|病毒档案', items: [
      { t: 'Virus Profiles', h: '/viruspage/', i: 'Virus Profiles|病毒全档' },
      { t: 'Diseases & Symptoms', h: '/diseases/', i: 'Diseases & Symptoms|病害与症状', sub: [
        { t: 'Viral Diseases', h: '/diseases/', i: 'Viral Diseases|病毒病害' },
        { t: 'Symptom Differential', h: '/differential/', i: 'Symptom Differential|症状鉴别' },
        { t: 'Symptom Photos', h: '/photos/', i: 'Symptom Photos|症状照片' }
      ]},
      { t: 'Relations', h: '/relations/', i: 'Relations|病毒-媒介-宿主', sub: [
        { t: 'Hosts', h: '/relations/host/', i: 'Hosts|宿主' },
        { t: 'Vectors', h: '/relations/vector/', i: 'Vectors|媒介' },
        { t: 'Transmission modes', h: '/relations/mode/', i: 'Transmission modes|传播方式' },
        { t: 'All triplets', h: '/relations/', i: 'All triplets|全部三元组' }
      ]},
      { t: 'Virus Taxonomy', h: '/taxa/', i: 'Virus Taxonomy|病毒分类（科·属·种）' },
      { t: 'ViralZone', h: '/viralzone/', i: 'ViralZone|病毒百科' },
    ]},
    { t: 'Control & Regulation', i: 'Control & Regulation|防治监管', items: [
      { t: 'Quarantine & Outbreak', h: '/alerts/', i: 'Quarantine & Outbreak|检疫与疫情', sub: [
        { t: 'Outbreak Context', h: '/alerts/', i: 'Outbreak Context|疫情上下文' },
        { t: 'Country Regulations', h: '/alerts/#regulatory', i: 'Country Regulations|各国监管' },
        { t: 'QPD Benchmark', h: '/qpd/', i: 'QPD Benchmark|QPD 对照' }
      ]},
      { t: 'Control & Detection', h: '/control/', i: 'Control & Detection|防控与检测' },
      { t: 'Genes & sRNAs', h: '/genes/', i: 'Genes & sRNAs|抗性基因', sub: [
        { t: 'Gene Atlas Home', h: '/genes/', i: 'Gene Atlas Home|基因总览' },
        { t: 'Immune Gene Browser', h: '/genes/gene_browser.html', i: 'Immune Gene Browser|免疫基因图谱浏览器' },
        { t: 'miRNA Targets Browser', h: '/genes/gene_browser.html#mirna', i: 'miRNA Targets Browser|miRNA 靶标浏览' },
        { t: 'Antiviral Chemistry', h: '/genes/chem/', i: 'Antiviral Chemistry|抗病毒化合物' }
      ]},
      { t: 'Primers', h: '/primers/', i: 'Primers|引物' },
      { t: 'PV-miRNA', h: '/pamirdb/', i: 'PV-miRNA|PV-miRNA 预测', sub: [
        { t: 'Prediction Workspace', h: '/pamirdb/', i: 'Prediction Workspace|预测工作台' },
        { t: 'miRNA–Protein Network', h: '/pamirdb/network.html', i: 'miRNA–Protein Network|miRNA-蛋白互作网络' }
      ]},
      { t: 'Docking', h: '/docking/', i: 'Docking|化合物–蛋白对接' },
    ]},
    { t: 'Identification & Annotation', i: 'Identification & Annotation|鉴定与注释', items: [
      { t: 'Virus-Identify', h: '/metabuli/', i: 'Virus-Identify|病毒鉴定' },
      { t: 'SRA Monitor', h: '/sra/', i: 'SRA Monitor|SRA 监测', sub: [
        { t: 'Surveillance Overview', h: '/sra/', i: 'Surveillance Overview|监测概览' },
        { t: 'Virus–Host Detections', h: '/sra/virus', i: 'Virus–Host Detections|病毒 → 宿主域' },
        { t: '1KP Virome', h: '/onekp/', i: '1KP Virome|1KP 病毒组' }
      ]},
      { t: 'Serratus Discovery', h: '/serratus/', i: 'Serratus Discovery|Serratus 病毒发现' },
      { t: 'Workflow', h: '/workflow/', i: 'Workflow|分析流程' },
      { t: 'ORF & Protein Annotation', h: '/orfann/', i: 'ORF & Protein Annotation|ORF 与蛋白注释', sub: [
        { t: 'Annotate a genome', h: '/orfann/', i: 'Annotate a genome|注释序列' },
        { t: 'Reference Proteins', h: '/reference/protein/', i: 'Reference Proteins|参考蛋白' },
        { t: 'Protein Clusters', h: '/reference/protein/reference/cluster', i: 'Protein Clusters|蛋白聚类' }
      ]},
      { t: 'Protein Annotation DB', h: '/protein_annotation/', i: 'Protein Annotation DB|蛋白注释库' },
      { t: 'NCBI Submission', h: '/ncbisub/', i: 'NCBI Submission|NCBI 提交' },
    ]},
    { t: 'Knowledge & Support', i: 'Knowledge & Support|知识与支持', items: [
      { t: 'Literature', h: '/literature/', i: 'Literature|文献追踪' },
      { t: 'Knowledge RAG', h: '/knowledge/', i: 'Knowledge RAG|知识库问答' },
      { t: 'Evidence', h: '/evidence/', i: 'Evidence|证据库', sub: [
        { t: 'Evidence records', h: '/evidence/', i: 'Evidence records|证据记录' },
        { t: 'Literature evidence', h: '/litmin/', i: 'Literature evidence|文献证据' }
      ]},
      { t: 'Resources', h: '/resources.html', i: 'Resources|资源' },
      { t: 'Help & Docs', h: '/help/', i: 'Help & Docs|帮助文档', sub: [
        { t: 'Help Center', h: '/help/', i: 'Help Center|帮助中心' },
        { t: 'Reference Guide', h: '/help/reference.html', i: 'Reference Guide|参考库指南' },
        { t: 'Primers Guide', h: '/help/primers.html', i: 'Primers Guide|引物库指南' },
        { t: 'Explorer Guide', h: '/help/explorer.html', i: 'Explorer Guide|病毒浏览器指南' },
        { t: 'Structures Guide', h: '/help/uniprot3d.html', i: 'Structures Guide|蛋白结构指南' },
        { t: 'Fold Web Guide', h: '/help/fold.html', i: 'Fold Web Guide|自折叠服务指南' },
        { t: 'Relations Guide', h: '/help/relations.html', i: 'Relations Guide|关系库指南' },
        { t: 'Vector Guide', h: '/help/vector.html', i: 'Vector Guide|媒介数据指南' },
        { t: 'Photos Guide', h: '/help/photos.html', i: 'Photos Guide|症状照片指南' },
        { t: 'EVE Guide', h: '/help/eve.html', i: 'EVE Guide|EVE 全景指南' },
        { t: 'Genes Guide', h: '/help/genes.html', i: 'Genes Guide|抗性基因指南' },
        { t: '1KP Guide', h: '/help/onekp.html', i: '1KP Guide|1KP 病毒组指南' },
        { t: 'Phylogeny Guide', h: '/help/phylo.html', i: 'Phylogeny Guide|进化树指南' },
        { t: 'Virus-Identify Guide', h: '/help/metabuli.html', i: 'Virus-Identify Guide|病毒鉴定指南' },
        { t: 'PV-miRNA Guide', h: '/help/pamirdb.html', i: 'PV-miRNA Guide|PV-miRNA 指南' },
        { t: 'Literature Guide', h: '/help/literature.html', i: 'Literature Guide|文献追踪指南' },
        { t: 'Knowledge Guide', h: '/help/knowledge.html', i: 'Knowledge Guide|知识库指南' },
        { t: 'Resources Guide', h: '/help/resources.html', i: 'Resources Guide|资源页指南' },
        { t: 'API Guide', h: '/help/api.html', i: 'API Guide|API 文档' }
      ]},
    ]},
  ];

  /* 不入组的直链 */
  var FLAT = [
    { t: 'Methods', h: '/methods.html', i: 'Methods|方法与局限' }
  ];

  /* v4.23 开发者分组：只在开发者模式渲染可见（CSS 由 .dev-only 兜底）。
     不并入 GROUPS，避免命令面板 / 站点地图在用户模式下暴露内部入口。 */
  var DEV_GROUP = {
    t: 'Developer', i: 'Developer|开发者', dev: true, items: [
      { t: 'Dev Console', h: '/dev/', i: 'Dev Console|开发者控制台' },
      { t: 'Task Center', h: '/metabuli/?tab=tasks', i: 'Task Center|任务中心' },
      { t: 'Service Health', h: '/dev/#health', i: 'Service Health|服务健康' },
      { t: 'API Catalog', h: '/api/v1', i: 'API Catalog|API 目录' },
      { t: 'Coverage Audit', h: '/coverage/', i: 'Coverage Audit|覆盖审计' },
      { t: 'Numbers Ledger', h: '/numbers.html', i: 'Numbers Ledger|数字口径' }
    ]
  };

  function esc(s) {
    return s.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
  }

  // 与 docs/i18n.js 的 markActive 同口径：整串精确匹配，再前缀匹配
  function isActive(href) {
    var path = location.pathname;
    if (href === '/') return path === '/';
    return path === href || path.indexOf(href) === 0;
  }

  function linkHtml(it, activeOverride, withSub) {
    var on = activeOverride ? (it.h === activeOverride) : isActive(it.h);
    var cls = on ? (withSub ? ' class="mi-sub-link on" aria-current="page"' : ' class="on" aria-current="page"')
                 : (withSub ? ' class="mi-sub-link"' : '');
    return '<a href="' + it.h + '"' + cls +
      (it.i ? ' data-i18n="' + esc(it.i) + '"' : '') + '>' + esc(it.t) + '</a>';
  }

  function itemHtml(it, activeOverride) {
    if (it.sub && it.sub.length) {
      var subs = [];
      for (var k = 0; k < it.sub.length; k++) subs.push(linkHtml(it.sub[k], activeOverride));
      return '<div class="has-sub">' + linkHtml(it, activeOverride, true) +
        '<div class="sub">' + subs.join('') + '</div></div>';
    }
    return linkHtml(it, activeOverride);
  }

  function groupHtml(grp, activeOverride) {
    var grpOn = false, links = [];
    for (var k = 0; k < grp.items.length; k++) {
      var a = itemHtml(grp.items[k], activeOverride);
      if (a.indexOf('class="on"') !== -1 || a.indexOf('mi-sub-link on') !== -1) grpOn = true;
      links.push(a);
    }
    var cls = 'grp' + (grpOn ? ' on' : '') + (grp.dev ? ' dev-grp dev-only' : '');
    var dot = grp.dev ? '<span class="dev-dot" aria-hidden="true"></span>' : '';
    // 可翻译文案放在内层 span：i18n.js 直接覆写 textContent，不能吃掉箭头
    return '<div class="' + cls + '">' +
      '<button type="button" class="grp-btn" aria-haspopup="true" aria-expanded="false">' +
      dot + '<span' + (grp.i ? ' data-i18n="' + esc(grp.i) + '"' : '') + '>' + esc(grp.t) + '</span>' +
      '<span class="car" aria-hidden="true">&#9662;</span></button>' +
      '<div class="menu">' + links.join('') + '</div></div>';
  }

  function buildHtml(activeOverride) {
    var out = ['<nav id="pvdb-nav" aria-label="Primary"><a class="brand" href="/">Plant Virus DB</a>'];
    for (var g = 0; g < GROUPS.length; g++) {
      out.push(groupHtml(GROUPS[g], activeOverride));
    }
    /* v4.23：Developer 分组始终渲染，但带 .dev-only —— 用户模式由 CSS 隐藏，
       切到开发者模式后无需重载页面即可出现。 */
    out.push(groupHtml(DEV_GROUP, activeOverride));
    for (var f = 0; f < FLAT.length; f++) {
      out.push(linkHtml(FLAT[f], activeOverride));
    }
    /* v4.22 search pill (Ctrl+K) */
    var isMac = /Mac/i.test(navigator.platform || '');
    out.push('<button type="button" id="pvdb-search-trigger" class="pvdb-search" aria-label="Search (Ctrl+K)">' +
      '<svg viewBox="0 0 24 24" width="13" height="13" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" aria-hidden="true"><circle cx="11" cy="11" r="7"/><path d="M16.5 16.5 21 21"/></svg>' +
      '<span data-i18n="Search|搜索">Search</span>' +
      '<kbd>' + (isMac ? '⌘K' : 'Ctrl+K') + '</kbd></button>');
    out.push('<span class="spacer"></span>');
    out.push('<span id="pvdb-mode-slot"></span>');
    out.push('<span id="pvdb-lang-slot"></span>');
    out.push('<span class="badge" id="pvdb-nav-badge" style="display:none"></span>');
    out.push('</nav>');
    return out.join('');
  }

  function allItems() {
    var list = [];
    for (var g = 0; g < GROUPS.length; g++) {
      var items = GROUPS[g].items;
      for (var k = 0; k < items.length; k++) {
        list.push(items[k]);
        if (items[k].sub) list = list.concat(items[k].sub);
      }
    }
    return list.concat(FLAT);
  }

  function detectActive() {
    var path = location.pathname, items = allItems(), exact = null;
    for (var k = 0; k < items.length; k++) {
      if (items[k].h !== '/' && path === items[k].h) { exact = items[k].h; break; }
    }
    return exact; // null → 无精确项时按前缀在 linkHtml 里逐项判断
  }

  /* v4.2 下拉交互：hover 能力用 matchMedia('(hover: none)') 判定 ——
   * 触屏笔电（maxTouchPoints>0）仍有 hover，必须按桌面路径绑定，
   * 否则三级面板不经 placeSub 定位就会盖住二级菜单（v4.1 线上 bug）。
   * 真无 hover 设备（手机/平板）：点击开合、三级首次点展开再点进入。
   * 三级面板显隐只由 JS 的 .sub-open 控制：先定位、后显示。
   * Esc / 点击页面空白处全部收起；菜单超右缘翻右侧（.flip）。 */
  function bindMenus(nav) {
    var grps = nav.querySelectorAll('.grp');
    var noHover = !!(window.matchMedia && window.matchMedia('(hover: none)').matches);

    function closeAll(except) {
      for (var i = 0; i < grps.length; i++) {
        if (grps[i] === except) continue;
        grps[i].classList.remove('open');
        grps[i].classList.remove('flip');
        var subs = grps[i].querySelectorAll('.has-sub.sub-open');
        for (var j = 0; j < subs.length; j++) subs[j].classList.remove('sub-open');
        var b = grps[i].querySelector('.grp-btn');
        if (b) b.setAttribute('aria-expanded', 'false');
      }
    }

    function place(grp) {
      grp.classList.remove('flip');
      var m = grp.querySelector('.menu');
      if (!m) return;
      var r = m.getBoundingClientRect(); // 调用处菜单已展开，可量测
      if (r.right > window.innerWidth - 8) grp.classList.add('flip');
    }

    function openGrp(grp) {
      closeAll(grp);
      grp.classList.add('open');
      var b = grp.querySelector('.grp-btn');
      if (b) b.setAttribute('aria-expanded', 'true');
      place(grp);
    }

    /* v4.1 三级子菜单 fixed 定位：贴父项右侧，超出右缘翻左侧；
     * fixed 元素不被 .menu 的 overflow 裁剪；窄屏走手风琴不定位。 */
    function placeSub(holder) {
      if (window.innerWidth <= 860) return;
      var link = holder.querySelector('a.mi-sub-link');
      var sub = holder.querySelector('.sub');
      if (!link || !sub) return;
      var r = link.getBoundingClientRect();
      var sw = sub.offsetWidth, sh = sub.offsetHeight;
      var top = Math.min(Math.max(8, r.top - 10), window.innerHeight - sh - 12);
      var left = r.right + 8;
      if (left + sw > window.innerWidth - 8) left = r.left - sw - 8;
      if (left < 8) left = 8;
      sub.style.top = top + 'px';
      sub.style.left = left + 'px';
    }

    function clearSubs(grp) {
      var subs = grp.querySelectorAll('.has-sub.sub-open');
      for (var j = 0; j < subs.length; j++) subs[j].classList.remove('sub-open');
    }

    for (var i = 0; i < grps.length; i++) {
      (function (grp) {
        var btn = grp.querySelector('.grp-btn');
        var t = null;
        if (!noHover) {
          grp.addEventListener('mouseenter', function () {
            if (t) { clearTimeout(t); t = null; }
            openGrp(grp);
          });
          grp.addEventListener('mouseleave', function () {
            t = setTimeout(function () {
              grp.classList.remove('open');
              clearSubs(grp);
              btn.setAttribute('aria-expanded', 'false');
            }, 140);
          });
        }
        btn.addEventListener('click', function () {
          var willOpen = !grp.classList.contains('open');
          closeAll();
          grp.classList.toggle('open', willOpen);
          btn.setAttribute('aria-expanded', willOpen ? 'true' : 'false');
          if (willOpen) place(grp);
        });
        // 三级子菜单：hover 设备 mouseenter 先显示再定位（160ms 延迟收，桥接空隙）；
        // 键盘 focus 同路径；无 hover 设备首次点父项展开、再点才跳转
        var holders = grp.querySelectorAll('.has-sub');
        for (var s = 0; s < holders.length; s++) {
          (function (holder) {
            var link = holder.querySelector('a.mi-sub-link');
            var tt = null;
            function showSub() {
              if (tt) { clearTimeout(tt); tt = null; }
              holder.classList.add('sub-open'); // 先显示（可量测）
              placeSub(holder);                 // 再定位
            }
            function hideSub() {
              tt = setTimeout(function () { holder.classList.remove('sub-open'); }, 160);
            }
            if (!noHover) {
              holder.addEventListener('mouseenter', showSub);
              holder.addEventListener('mouseleave', hideSub);
              link.addEventListener('focus', showSub);
              holder.addEventListener('focusout', function (e) {
                if (!holder.contains(e.relatedTarget)) hideSub();
              });
            }
            link.addEventListener('click', function (e) {
              if (!noHover) { showSub(); return; } // 有 hover：父项点击直接进入
              if (!holder.classList.contains('sub-open')) {
                e.preventDefault();
                clearSubs(grp);
                showSub();
              }
            });
          })(holders[s]);
        }
      })(grps[i]);
    }

    document.addEventListener('click', function (e) {
      var node = e.target;
      while (node && node !== document) {
        if (node.classList && node.classList.contains('grp')) return;
        node = node.parentNode;
      }
      closeAll();
    });
    document.addEventListener('keydown', function (e) {
      if (e.key === 'Escape') closeAll();
    });
  }

  /* 2026-11-29: 移动端汉堡抽屉 —— <=860px 单行 56px 导航，点击展开全屏菜单 */
  function installMobileToggle(nav) {
    var tg = document.createElement('button');
    tg.className = 'nav-toggle';
    tg.type = 'button';
    tg.setAttribute('aria-label', 'Open menu');
    tg.setAttribute('aria-expanded', 'false');
    tg.innerHTML = '<span aria-hidden="true">☰</span>';
    nav.appendChild(tg);
    function setOpen(open) {
      nav.classList.toggle('mopen', open);
      tg.setAttribute('aria-expanded', open ? 'true' : 'false');
      tg.setAttribute('aria-label', open ? 'Close menu' : 'Open menu');
      tg.innerHTML = '<span aria-hidden="true">' + (open ? '✕' : '☰') + '</span>';
      document.body.classList.toggle('pvdb-nav-open', open);
    }
    tg.addEventListener('click', function () { setOpen(!nav.classList.contains('mopen')); });
    nav.addEventListener('click', function (e) {
      var a = e.target.closest ? e.target.closest('a') : null;
      if (a && nav.classList.contains('mopen')) setOpen(false);
    });
    document.addEventListener('keydown', function (e) {
      if (e.key === 'Escape' && nav.classList.contains('mopen')) setOpen(false);
    });
  }

  function inject() {
    if (document.getElementById('pvdb-nav')) return;
    var override = ME && ME.getAttribute('data-active');
    var badgeTxt = ME && ME.getAttribute('data-badge');

    if (!document.getElementById('pvdb-tokens')) {
      var lk = document.createElement('link');
      lk.id = 'pvdb-tokens'; lk.rel = 'stylesheet';
      lk.href = '/lib/design-tokens.css?v=20261130';
      document.head.appendChild(lk);
    }
    var style = document.createElement('style');
    style.id = 'pvdb-nav-style';
    style.textContent = CSS;
    document.head.appendChild(style);

    var holder = document.createElement('div');
    holder.innerHTML = buildHtml(override || detectActive());
    var nav = holder.firstChild;
    document.body.insertBefore(nav, document.body.firstChild);
    injectPrintCSS();
    bindMenus(nav);
    installMobileToggle(nav);
    if (!document.querySelector('.pvdb-skip')) {
      var sk = document.createElement('a');
      sk.className = 'pvdb-skip'; sk.href = '#main';
      sk.textContent = 'Skip to content · 跳到主内容';
      document.body.insertBefore(sk, document.body.firstChild);
    }

    if (badgeTxt) setBadge(badgeTxt);
    bindPalette();
    ensureToast();
    ensureMode();
  }

  /* v4.22: stacked toasts site-wide (lazy script tag, non-blocking) */
  function ensureToast() {
    if (window.PVDB && window.PVDB.toast) return;
    var s = document.createElement('script');
    s.src = '/lib/toast.js';
    document.head.appendChild(s);
  }

  function setBadge(txt) {
    var b = document.getElementById('pvdb-nav-badge');
    if (!b) return;
    if (!txt) { b.style.display = 'none'; return; }
    b.textContent = txt;
    b.style.display = '';
  }

  /* ---- v3 学术页脚：页面没有自己的页脚时，自动补一条全站统一页脚 ----
     内容：平台名 · 数据版本（来自 /lib/site-version.js，build_site_meta.py 生成）
           · MIT 许可 · GitHub · 推荐引用格式（含访问日期）
     关闭方式：<script src="/lib/site-nav.js" data-footer="off">                 */
  /* ---- 2026-11-29: 全站打印样式（审稿人/论文截图场景）---- */
  function injectPrintCSS() {
    if (document.getElementById('pvdb-print-css')) return;
    var st = document.createElement('style');
    st.id = 'pvdb-print-css';
    st.textContent = '@media print{' +
      'body{background:#fff!important;color:#000!important;font-size:11pt}' +
      'nav,.site-nav,#site-nav,.mrail,.mrail-fab,.actions,.cta,.cta2,' +
      'button,.act-btn,.no-print,.pvdb-site-footer,footer{display:none!important}' +
      'main,.mshell,.mmain{max-width:100%!important;width:100%!important;margin:0!important;padding:0!important;display:block!important}' +
      'a{color:#000!important;text-decoration:none}' +
      'table{border-collapse:collapse!important;width:100%!important;font-size:9.5pt!important}' +
      'th,td{border:1px solid #999!important;padding:3px 6px!important}' +
      'h1{font-size:16pt!important}h2{font-size:13pt!important}h3{font-size:11.5pt!important}' +
      '.card,.panel,.box{box-shadow:none!important;border:1px solid #ccc!important}' +
      '.hero,.topbar,.subtitle{background:none!important;color:#000!important}' +
      'td button{display:inline!important}' +
      'table{min-width:0!important}' +
      '}';
    document.head.appendChild(st);
  }

  function injectFooter() {
    // 页面任何层级已有自己的页脚（<footer> / .footer）则不重复注入
    if (document.querySelector('.pvdb-site-footer, footer, .footer')) return;
    if (ME && ME.getAttribute('data-footer') === 'off') return;
    ensureSiteVersion(function () { buildFooter(); });
  }

  function buildFooter() {
    if (document.querySelector('.pvdb-site-footer, footer, .footer')) return;
    var site = window.PVDB_SITE || {};
    var v = site.version ? String(site.version) : '';
    var base = site.base || '';
    var today = new Date().toISOString().slice(0, 10);
    var f = document.createElement('footer');
    f.className = 'pvdb-site-footer';
    var l1 = 'Plant Virus Database Platform'
      + (v ? ' · <span data-i18n="Data version|数据版本">Data version</span> v' + esc(v) : '')
      + ' · <a href="/license.html" data-i18n="Code MIT · Data CC BY 4.0|代码 MIT · 数据 CC BY 4.0">Code MIT · Data CC BY 4.0</a>'
      + ' · <a href="/numbers.html" data-i18n="Numbers|数字口径">Numbers</a>'
      + ' · <a href="/compare/databases.html" data-i18n="Comparison|对比">Comparison</a>'
      + ' · <a href="/citation.html" data-i18n="Cite|引用">Cite</a>'
      + ' · <a href="/about.html" data-i18n="About|关于">About</a>'
      + ' · <a href="https://github.com/zhangwenda0518/plant_virus_db_pipeline" target="_blank" rel="noopener">GitHub</a>';
    var cite = 'Cite as: Plant Virus Database Platform'
      + (v ? ' (data v' + esc(v) + ')' : '')
      + (base ? ', ' + esc(base) + '/' : '')
      + ' · accessed ' + today + '.';
    f.innerHTML = '<div>' + l1 + '</div><div class="cite">' + cite + '</div>';
    document.body.appendChild(f);
  }

  function ensureSiteVersion(cb) {
    if (window.PVDB_SITE) { cb(); return; }
    var s = document.createElement('script');
    s.src = '/lib/site-version.js';
    s.onload = function () { cb(); };
    s.onerror = function () { cb(); }; // 拿不到版本也照常出页脚（缺版本段）
    document.head.appendChild(s);
  }

  window.PVDB_nav = { setBadge: setBadge, GROUPS: GROUPS, FLAT: FLAT, DEV_GROUP: DEV_GROUP };

  /* v4.23: 加载双模式控制器（页面已自带则直接复用） */
  function ensureMode() {
    if (window.PVDB_mode) return;
    var s = document.createElement('script');
    s.src = '/lib/mode.js?v=2';
    s.async = true;
    document.head.appendChild(s);
  }

  /* ---- v4.22: command palette loader (lazy, one script tag) ---- */
  function ensurePalette() {
    if (window.PVDB_palette) return Promise.resolve(window.PVDB_palette);
    return new Promise(function (resolve) {
      var s = document.createElement('script');
      s.src = '/lib/command-palette.js';
      s.onload = function () { resolve(window.PVDB_palette); };
      s.onerror = function () { resolve(null); };
      document.head.appendChild(s);
    });
  }

  function bindPalette() {
    var btn = document.getElementById('pvdb-search-trigger');
    if (btn) btn.addEventListener('click', function () {
      ensurePalette().then(function (p) { if (p) p.open(); });
    });
    document.addEventListener('keydown', function (e) {
      if ((e.ctrlKey || e.metaKey) && (e.key === 'k' || e.key === 'K')) {
        /* palette.js has its own listener once loaded; avoid double-toggle */
        if (!window.PVDB_palette) {
          e.preventDefault();
          ensurePalette().then(function (p) { if (p) p.open(); });
        }
      }
    });
  }

  // i18n 缺位时自动补载：导航双语 + 全站中英浮钮
  function ensureI18n() {
    if (window.PVDB_i18n) return;
    var s = document.createElement('script');
    s.src = '/i18n.js';
    s.onload = function () { if (window.PVDB_i18n && PVDB_i18n.init) PVDB_i18n.init(); };
    document.head.appendChild(s);
  }

  if (document.readyState === 'loading') {
    // 同步注入：保证 i18n.js / 其它脚本在 DOMContentLoaded 时能看到导航
    document.addEventListener('DOMContentLoaded', function () { inject(); injectFooter(); ensureI18n(); });
    // body 已存在时立即插， visual 上避免闪跳
    if (document.body) inject();
  } else {
    inject();
    injectFooter();
    ensureI18n();
  }
})();
