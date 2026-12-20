/* ============================================================
 * Plant Virus DB — 全站统一顶部导航（site-nav v4.45）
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
 *     ICTV Report 科/属章节 + ViralZone + 本地物种/宿主/国家统计的科属知识页，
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
 * v4.26a（2026-12-03）: 下线 Comparative & Population Genetics（/tools/analyze/）——
 *     用户判定对数据库门户无额外价值（需手工粘贴 FASTA，与 Evolution 入口重叠）；
 *     目录归档，旧 URL 301 → /tools/evolution/，导航与首页卡片同步移除。
 * v4.26b（2026-12-03）: 入口定名——WALRUS Workbench → Virus-Genetics；
 *     Evolution Timeline → Virus-Evolution (TreeTime)，与 Virus-Identify 命名族一致。
 * v4.24（2026-12-01）: Analysis Tools 新增 Browser Workbench（/tools/walrus/）——
 *     HyPhy 3 WALRUS 的本地 WASM 镜像：密码子比对 + MG94 进化树 + 重组 ΔBIC
 *     扫描 + 选择压力检验全部在浏览器内完成，序列不上传；仅接受单 CDS。
 * v4.32（2026-12-09）: 管理员角色取代旧视图开关。内部入口统一使用
 *     .admin-only，只有 /account/whoami 确认 is_admin 后才显示。
 *     不再读取 URL mode、localStorage 视图或旧的会话解锁标记。
 * v4.19（2026-11-25）: 移除 Schematic Atlas（/figures/）——形态已由 ViralZone /
 *     科属页覆盖，基因组由 Explorer/Reference 提供；旧链接 301 → /viralzone/。
 * v4.13（2026-11-17）: 病害与抗性组瘦身——SRA Monitor 暂不显示(含 1KP 子项);
 *     病害与症状提升为顶级分组 (病毒病害/症状鉴别/症状照片);
 *     Alerts 扩为「检疫与疫情」(二级: 疫情事件/检疫状态/QPD 对照); miRNA Targets 与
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
 *     SRA Monitor / Compare / Evidence / Alerts / Control Measures 并入
 *     「Disease & Resistance|病害与抗性」组末尾；Coverage Matrix（/coverage/）
 *     单独移入「Knowledge & Support|知识与支持」组（Knowledge RAG 之后）。
 *     数据覆盖矩阵按用户口径归为知识与支持类资源。
 * v4.4（2026-10-31）: Phylogeny（进化树）条目从 Analysis Tools 组移入
 *     Data Resources 组末尾（SRA Monitor 之后），三级 sub 原样保留。
 * v4.27（2026-12-06）: 修复 1366–1599 px 折成两行——1380 px 以下走汉堡抽屉
 *     （原 860），1381–1599 走单行紧凑样式（图标搜索 + 窄分组按钮 +
 *     访客标签 "Sign in"），≥1600 保持原始宽松样式。
 * v4.28（2026-12-06）: ScanFold 从组内一级条目收进「Sequence Features & RNA」
 *     三级子菜单（RNA Structure Browser / ScanFold），与首页移除独立卡片同步；
 *     /scanfold/ 保留为唯一运行入口，数据库内结果继续在 /features/ 按记录浏览。
 * v4.29（2026-12-06）: 账号菜单 / 登录入口 / 跳转链接改为按当前语言单语渲染
 *     （此前写死「My jobs｜我的任务」等对照文案，切换语言后仍中英并排）；
 *     监听 pvdb:langchange 即时重绘，登录态与展开状态保持不变。
 * v4.30（2026-12-07）: Help & Docs 新增 SRA Monitor Guide（/sra/methods）——
 *     SRA 监测的方法与口径从模块页签移入帮助信息，模块内只保留数据页签。
 * v4.31（2026-12-07）: 下拉菜单视觉收敛（顶栏不动）——
 *     ① 修复条目下划线泄漏：页面级 a{text-decoration:underline}（Bootstrap 等）
 *        会覆写菜单项，导航内显式清零；
 *     ② 菜单项从 999px 胶囊改为 9px 圆角行，hover / 当前项由高饱和薄荷绿
 *        改为低饱和蓝青底（#f1f5f8 / #eaf3f1），与深蓝顶栏同族；
 *     ③ 面板加 1px 内描边 + 双层柔和投影，展开时 140ms 淡入；飞出面板同步；
 *        长菜单滚动条收细。
 * v4.32（2026-12-07）: Identification & Analysis 新增 Sequence Tools 二级分组——
 *     Consensus Genome（/tools/wasm-consensus/）、Sequence Demarcation（/tools/sdt/）、
 *     Phylogeny & Synteny（/tools/phylo/）。三页此前只能从首页卡片进入，
 *     站内导航无入口；本次同时给三页补上站内顶栏与统一 hero。
 *     另修 ≤480px 顶栏溢出 18px（汉堡按钮被裁）：收窄 padding、访客只留 Sign in。
 * v4.33（2026-12-07）: 首分组更名「Sequences & Structures|序列与结构」→
 *     「Sequences & Evolution|序列与演化」——组内已有 Virus-Genetics /
 *     Virus-Evolution / Phylogeny / EVE 等演化类条目，"Structures" 覆盖不全；
 *     首页同名分区标题同步（/index.html）。
 * v4.34（2026-12-07）: Identification & Analysis 新增 Virus Classified（/taxablast/）——
 *     TaxaBLAST 此前只在 /identify/ 的 tab 里可达，全站导航/首页无入口；本次补一级条目，
 *     首页 Identification & Analysis 分区同步新增卡片。
 * v4.35（2026-12-07）: 首分组名改回「Sequences & Structures|序列与结构」（撤销 v4.33）——
 *     首页同名分区标题同步回退；ScanFold / Virus-Genetics / Virus-Evolution 三张卡片
 *     移入 Identification & Analysis（导航条目暂留本组，二级菜单入口不变）。
 * v4.36（2026-12-07）: 结构类工具重组——ScanFold 在线工具与 Docking 内的
 *     序列同源建模合并为独立「Virus Structure|病毒结构预测」（/virus-structure/，
 *     两个 tab：#rna / #protein）。「Sequence Features & RNA」二级组收敛为
 *     RNA Structure Browser 一级条目；/scanfold/ 改为跳转页，/docking/ 只保留对接。
 * v4.37（2026-12-07）: Virus Structure 的 Methods & scope 移入帮助中心——
 *     新增 /help/virus-structure.html（参数范围、DOPE 解读、局限、引用与对接回传），
 *     Help & Docs 二级菜单与 Help Center 卡片同步；工具页只留入口链接。
 * v4.38（2026-12-07）: Help & Docs 补 ORF & Protein Annotation Guide 与中文教程；
 *     Help Center 增加 Virus Profiles / Taxonomy / ViralZone / RNA features /
 *     Virus Classified / Sequence Tools / Virus-Genetics / Virus-Evolution /
 *     Serratus / Workflow / Protein Annotation DB / NCBI Submission / Task Center /
 *     Diseases / Control / Chemistry 卡片，并统一 Reference / Relations / Vector /
 *     Literature / Photos / Structures 的 2026-12-07 口径与截图。
 *     新增 /help/virus-profile.html（五模块逐页说明、搜索筛选、解释边界）。
 * v4.39（2026-12-08）: 首页分区与导航对齐——Detection Primers 改名
 *     「Primer Database|引物数据库」并移入 Sequences & Structures；PV-miRNA 与
 *     Docking 移入 Identification & Analysis；Reference 仪表盘拆分 Ref / Full
 *     两个页面（/reference/ 与 /reference/full.html），导航 Reference 二级菜单
 *     新增 Full DB 入口；分节段 / 非分节段合并为单一 Sequences 页面
 *     （/reference/sequences.html，页内 Segmented ⇄ Non-segmented 切换），
 *     旧 segmented.html / nonsegmented.html 跳转到合并页。Full DB 独立为
 *     一级入口（/reference/full.html，页内 Dashboard / Sequences / Time /
 *     Geography / Host 五段）。
 * v4.40（2026-12-09）: Sequences & Structures 新增「Isolate Entities (PVDB-I)」
 *     （/i/）——按「物种 + GenBank 分离物/株系编号」分组的序列派生实体层，
 *     12,008 个实体（11,845 个已发布页面，163 个待复核），同时提供
 *     /api/v1/isolates 与 /i/sitemap.xml。
 * v4.41（2026-12-11）: 导航按首页卡片重排——六个分组收敛为首页的五个分区
 *     （Sequences & Structures / Viruses & Knowledge / Diseases & Control /
 *     Identification & Analysis / Data & Support），组名、条目名与顺序逐一对齐
 *     /index.html 卡片；Virus Explorer（/explore/）此前全站无入口，本次补入。
 *     Virus Profiles / Control & Regulation 两个独立分组取消，其条目并回
 *     对应分区；不在首页卡片上的二级页收进所属卡片的 sub 菜单。
 *     Admin 组同步首页管理分区（补 Task Center、TE & EVE Database）。
 * v4.42（2026-12-12）: 首页头部去重——原来导航条下方还压着一条深色 .topbar
 *     （平台全名 + 定位 + 检索 + 登录），与导航里的品牌、账号重复，首屏出现
 *     两条深色横栏。现改为：导航条是唯一贴顶栏（品牌/分组/账号/语言），
 *     首页页头降级为浅色「平台名 + 定位 + 全局检索」（.page-head），与内页
 *     「导航 + 浅色 h1 页头」同构；首页导航不再隐藏账号槽，检索胶囊仍隐藏
 *     （页头已有大检索框，避免一页两个检索入口）。
 * v4.43（2026-12-19）: Identification & Analysis 下拉用分组小标题收纳 12 个工具——
 *     Identification & Annotation（Identify / Consensus / Classified / Annotation /
 *     Submission）、Structure & Interactions（Structure / Docking / miRNA）、
 *     Comparison & Evolution（SDT / Phylogeny / Evolution / Genetics）；
 *     组内顺序与三级菜单不变，命令面板跳过标题项。
 * v4.44（2026-12-19）: Sequences & Structures 命名规范化，并与参考库 module
 *     subnav 统一：全称不用 DB 缩写（Reference Database / Full Database /
 *     Primer Database）、集合名词统一复数（RNA Structures / Protein Structures）；
 *     参考库 subnav 同名同序（Reference Database / Sequences / RNA Structures /
 *     Reference Proteins / Protein Structures / Virus Globe / Virus Phylogeny）。
 * v4.45（2026-12-19）: Coverage 从 Admin 公开并整合进 Statistics 套件——
 *     Statistics 二级菜单统一为 Platform statistics / Coverage matrix /
 *     Coverage charts / Dataset overview / Data atlas；/coverage/ 不再带
 *     admin 标记，五个页面共用同一条 Statistics & Coverage 标签栏。
 * v4.47（2026-12-19）: 统一 Statistics 单入口——Coverage 矩阵/图表/概况迁至
 *     /statistics/coverage/、/statistics/charts/、/statistics/overview/；
 *     旧 /coverage/* 仅保留跳转；导航只保留 Statistics 一个入口。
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

  /* 管理员入口默认由 .admin-only 隐藏，身份确认后由 mode.js 显示。 */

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
    /* v4.31 下拉面板收敛（顶栏胶囊保持原样）：
     *  - 页面级 a{text-decoration:underline}（Bootstrap/自定义页）会漏进菜单，显式清零；
     *  - 条目改 9px 圆角行（顶栏胶囊 / 面板行两级层次），hover 与当前项用低饱和蓝青底；
     *  - 面板 1px 内描边 + 双层柔和投影，展开只做 opacity 淡入——菜单内 .sub 是 fixed
     *    定位，任何 transform/filter/backdrop-filter 都会给后代建 containing block，
     *    导致飞出面板被 .menu 的 overflow 裁剪，故菜单动画不碰 transform。 */
    '#pvdb-nav .menu{position:absolute;top:calc(100% + 6px);left:0;min-width:236px;background:rgba(255,255,255,.985);border:1px solid rgba(16,48,70,.08);border-radius:14px;box-shadow:0 18px 40px -16px rgba(8,32,52,.34),0 3px 10px rgba(8,32,52,.06);padding:8px;display:none;flex-direction:column;gap:2px;z-index:10001;max-height:min(72vh,560px);overflow-y:auto;overflow-x:hidden}',
    '#pvdb-nav .grp.open>.menu{display:flex;animation:pvdb-menu-in .14s ease-out}',
    '#pvdb-nav :focus-visible{outline:3px solid #ffdc80;outline-offset:2px}',
    '#pvdb-nav,#pvdb-nav *{box-sizing:border-box}',
    '.pvdb-site-footer{overflow-wrap:anywhere} .pvdb-skip:focus{position:fixed} [data-pvdp-content]{scroll-margin-top:72px}',
    '@keyframes pvdb-menu-in{from{opacity:0}to{opacity:1}}',
    '#pvdb-nav .grp.flip>.menu{left:auto;right:0}',
    '#pvdb-nav .menu a{display:flex;align-items:center;justify-content:space-between;gap:10px;color:#22405a;padding:8px 12px;border-radius:9px;font-size:13px;line-height:1.45;white-space:nowrap;text-decoration:none!important;transition:background .12s,color .12s}',
    '#pvdb-nav .menu a:hover,#pvdb-nav .menu a:focus-visible{background:#f1f5f8;color:#123a55}',
    '#pvdb-nav .menu a:focus-visible{outline:2px solid #1c7f95;outline-offset:-2px}',
    '#pvdb-nav .menu a.on{background:#eaf3f1;color:#0f5e57;font-weight:600}',
    '#pvdb-nav .menu a.on:hover{background:#e2efec}',
    /* v4.43 分组小标题：Identification & Analysis 下拉内三段收纳 */
    '#pvdb-nav .menu-sec{padding:6px 12px 2px;font-size:10.5px;font-weight:700;letter-spacing:.06em;text-transform:uppercase;color:#71869a;line-height:1.4;pointer-events:none;user-select:none;white-space:nowrap}',
    '#pvdb-nav .menu-sec ~ .menu-sec{margin-top:4px;padding-top:9px;border-top:1px solid #e7eef4}',
    /* v4.31 父项与飞出面板同状态高亮，展开关系一眼可见 */
    /* v4.1 三级飞出子菜单（.has-sub 包裹父项 + .sub 面板）；显隐只由 JS 的 .sub-open
     * 控制，保证每次显示前都先跑过 placeSub 定位（触屏笔电 maxTouchPoints>0 也走 hover） */
    '#pvdb-nav .has-sub{position:relative}',
    '#pvdb-nav .grp .menu:not(.am-menu){background:#f5f9fb;padding:8px;gap:2px}',
    '#pvdb-nav .grp .menu:not(.am-menu) a{min-height:42px;padding:8px 12px;font:400 15px/1.42 system-ui,sans-serif;border-radius:9px}',
    '#pvdb-nav .grp .menu .has-sub>a.mi-sub-link{font-weight:600;padding-right:46px;color:#254660}',
    '#pvdb-nav .grp .menu .has-sub:is(:hover,.sub-open,:focus-within)>a.mi-sub-link,#pvdb-nav .grp .menu:not(.am-menu) a:is(.on,:hover,:focus-visible){background:#def3ee;color:#006c62}',
    '#pvdb-nav .nav-expand{position:absolute;right:0;top:0;width:40px;height:42px;padding:0;border:none;border-radius:9px;display:grid;place-items:center;background:transparent;color:#507284;cursor:pointer}',
    '#pvdb-nav .nav-expand:hover{background:#cbeae6}#pvdb-nav .nav-expand:before{content:"";width:7px;height:7px;box-sizing:border-box;border:solid currentColor;border-width:2px 2px 0 0;transform:rotate(45deg)}',
    '#pvdb-nav:not(.mopen) .opens-left.sub-open>.nav-expand:before{transform:rotate(225deg)}#pvdb-nav.mopen .sub-open>.nav-expand:before{transform:rotate(135deg)}',
    '#pvdb-nav .sub{position:fixed;min-width:212px;background:rgba(255,255,255,.985);border:1px solid rgba(16,48,70,.08);border-radius:14px;box-shadow:0 18px 40px -16px rgba(8,32,52,.34),0 3px 10px rgba(8,32,52,.06);padding:8px;display:none;flex-direction:column;gap:2px;z-index:10002;max-height:min(64vh,480px);overflow-y:auto}',
    '#pvdb-nav .has-sub.sub-open>.sub{display:flex;animation:pvdb-sub-in .14s cubic-bezier(.2,.7,.3,1)}',
    '@keyframes pvdb-sub-in{from{opacity:0;transform:translateY(-4px)}to{opacity:1;transform:none}}',
    '#pvdb-nav .sub a{font-size:12.8px;padding:7px 12px}',
    /* v4.31 面板滚动条收细（默认滚动条在白色面板上很抢眼） */
    '#pvdb-nav .menu,#pvdb-nav .sub{scrollbar-width:thin;scrollbar-color:#c9d6df transparent}',
    '#pvdb-nav .menu::-webkit-scrollbar,#pvdb-nav .sub::-webkit-scrollbar{width:8px}',
    '#pvdb-nav .menu::-webkit-scrollbar-thumb,#pvdb-nav .sub::-webkit-scrollbar-thumb{background:#d4dfe7;border-radius:99px;border:2px solid transparent;background-clip:padding-box}',
    '@media (prefers-reduced-motion:reduce){#pvdb-nav .grp.open>.menu,#pvdb-nav .grp:focus-within>.menu,#pvdb-nav .has-sub.sub-open>.sub{animation:none}}',
    '#pvdb-nav .spacer{flex:1}',
    /* 管理员入口默认隐藏；脚本未加载或身份未确认时也不会显示。 */
    'html:not([data-pvdb-admin="1"]) .admin-only{display:none!important}',
    'html[data-pvdb-admin="1"] .user-only{display:none!important}',
    '#pvdb-nav .grp.admin-grp>.grp-btn{background:rgba(180,83,9,.86);border:1px solid rgba(253,230,138,.45)}',
    '#pvdb-nav .grp.admin-grp>.grp-btn:hover,#pvdb-nav .grp.admin-grp.open>.grp-btn{background:#b45309}',
    '#pvdb-nav .grp.admin-grp>.grp-btn .car{color:#fde68a}',
    '#pvdb-nav .admin-dot{width:7px;height:7px;border-radius:50%;background:#fde68a;display:inline-block;flex-shrink:0}',
    '#pvdb-nav .badge{background:rgba(255,255,255,.15);color:#fff;font-size:11px;padding:3px 9px;border-radius:999px;flex-shrink:0}',
    /* !important: the base .pvdb-search rule below is later in the sheet and
       would otherwise re-show it in the drawer at <1200px. */
    '@media (max-width:1199px){#pvdb-nav .badge{display:none}#pvdb-nav .pvdb-search{display:none!important}}',
    '#pvdb-nav .pv-mobile-search{display:none}',
        /* v4.22 search pill */
    '#pvdb-nav .pvdb-search{display:inline-flex;align-items:center;gap:6px;background:rgba(255,255,255,.10);border:1px solid rgba(255,255,255,.24);color:rgba(255,255,255,.85);border-radius:999px;padding:4px 12px;font-size:12px;cursor:pointer;font-family:inherit;transition:.15s;flex-shrink:0}',
    '#pvdb-nav .pvdb-search:hover,#pvdb-nav .pvdb-search:focus-visible{background:rgba(255,255,255,.22);color:#fff}',
    '#pvdb-nav .pvdb-search kbd{font-family:inherit;font-size:10px;color:rgba(255,255,255,.85);background:rgba(255,255,255,.16);border:0;border-radius:4px;padding:1px 5px}',
    '#pvdb-nav .pvdb-search svg{display:block}',
/* v4.31: 去掉语言槽的实色 #17554a 色块与硬阴影——旧版为两行导航遮罩所留，
   现在 1200px 以上均为单行，实色块在渐变顶上十分抢眼；透明后直接透出顶栏底色。 */
    '#pvdb-nav #pvdb-lang-slot{position:sticky;right:0;display:flex;align-items:center;margin-left:auto;padding-left:12px;background:transparent;z-index:3}',
    '#pvdb-nav #pvdb-lang-btn{border-radius:999px}',
    '#pvdb-nav #pvdb-lang-btn:hover{background:rgba(255,255,255,.28)}',
    /* 2026-12-05: platform SSO account slot (guest mode always allowed) */
    '#pvdb-nav .pvdb-account-slot{display:inline-flex;align-items:center;gap:5px;flex-shrink:0}',
    '#pvdb-nav .pvdb-account-slot a,#pvdb-nav .pvdb-account-slot button{display:inline-flex;align-items:center;gap:4px;padding:5px 11px;border-radius:999px;border:1px solid rgba(255,255,255,.28);background:rgba(255,255,255,.10);color:rgba(255,255,255,.9);font:inherit;font-size:12px;line-height:1.3;text-decoration:none;cursor:pointer;transition:.15s;max-width:190px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}',
    '#pvdb-nav .pvdb-account-slot a:hover,#pvdb-nav .pvdb-account-slot button:hover{background:rgba(255,255,255,.24);color:#fff}',
    '#pvdb-nav .pvdb-account-slot .acct-mail{font-weight:600}',
    '#pvdb-nav .pvdb-account-slot .acct-my{display:none}',
    /* v2 account menu: one control instead of "Sign in" + "USER" pills */
    '#pvdb-nav .pvdb-acct{position:relative}',
    '#pvdb-nav .pvdb-acct>summary{list-style:none;display:inline-flex;align-items:center;gap:6px;padding:4px 10px 4px 5px;border-radius:999px;border:1px solid rgba(255,255,255,.28);background:rgba(255,255,255,.10);color:rgba(255,255,255,.94);font-size:12px;line-height:1.3;cursor:pointer;transition:.15s;max-width:220px}',
    '#pvdb-nav .pvdb-acct>summary::-webkit-details-marker{display:none}',
    '#pvdb-nav .pvdb-acct>summary:hover,#pvdb-nav .pvdb-acct[open]>summary{background:rgba(255,255,255,.24);color:#fff}',
    '#pvdb-nav .pvdb-acct .acct-avatar{width:22px;height:22px;border-radius:50%;display:grid;place-items:center;background:rgba(255,255,255,.22);font-size:10.5px;font-weight:800;flex:none}',
    '#pvdb-nav .pvdb-acct .acct-mail{overflow:hidden;text-overflow:ellipsis;white-space:nowrap;font-weight:600}',
    '#pvdb-nav .pvdb-acct .acct-my{display:none}',
    '#pvdb-nav .pvdb-acct .acct-caret{font-size:9px;opacity:.75;transition:transform .15s}',
    '#pvdb-nav .pvdb-acct[open] .acct-caret{transform:rotate(180deg)}',
    '#pvdb-nav .pvdb-acct-pop{position:absolute;right:0;top:calc(100% + 8px);min-width:224px;background:#fff;color:#0f172a;border:1px solid #e2e8f0;border-radius:10px;box-shadow:0 16px 40px rgba(6,24,38,.28);padding:6px;z-index:10060}',
    '#pvdb-nav .pvdb-acct-who{padding:8px 10px 9px;border-bottom:1px solid #f1f5f9;margin-bottom:5px}',
    '#pvdb-nav .pvdb-acct-who b{display:block;font-size:12.5px;word-break:break-all}',
    '#pvdb-nav .pvdb-acct-who span{display:block;font-size:11px;color:#64748b;margin-top:1px}',
    '#pvdb-nav .pvdb-acct-pop a,#pvdb-nav .pvdb-acct-pop button{display:flex;width:100%;align-items:center;gap:7px;padding:7px 10px;border:0;border-radius:7px;background:none;color:#334155;font:inherit;font-size:12.5px;text-align:left;text-decoration:none;cursor:pointer;max-width:none}',
    '#pvdb-nav .pvdb-acct-pop a:hover,#pvdb-nav .pvdb-acct-pop button:hover{background:#f1f5f9;color:#0f172a}',
    '#pvdb-nav .pvdb-acct-pop .acct-danger{color:#b91c1c}',
    '@media (max-width:1199px){#pvdb-nav .pvdb-account-slot{margin-left:auto}#pvdb-nav .pvdb-acct .acct-mail{display:none}#pvdb-nav .pvdb-acct .acct-my{display:inline}#pvdb-nav .pvdb-account-slot a,#pvdb-nav .pvdb-account-slot button{max-width:120px;padding:5px 9px}#pvdb-nav .pvdb-acct-pop{position:fixed;right:10px;top:58px;left:auto;max-width:calc(100vw - 20px)}}',
    /* 2026-11-29 移动端：单行 56px + 汉堡抽屉（此前 860px 平铺高 180px 遮挡正文） */
    '#pvdb-nav .nav-toggle{display:none;background:rgba(255,255,255,.14);border:0;color:#fff;font-size:20px;line-height:1;padding:0;width:44px;height:44px;border-radius:10px;cursor:pointer;margin-left:8px;flex-shrink:0}',
    '#pvdb-nav .nav-toggle:focus-visible{outline:2px solid #fff;outline-offset:2px}',
    '@media (max-width:1199px){#pvdb-nav{min-height:56px;padding:0 10px;flex-wrap:nowrap}#pvdb-nav .brand{width:auto;margin:0;font-size:14px;white-space:nowrap}',
    '#pvdb-nav .nav-toggle{display:inline-flex;align-items:center;justify-content:center}',
    '#pvdb-nav .grp,#pvdb-nav>a:not(.brand){display:none}',
    '#pvdb-nav.mopen{position:fixed;inset:0;height:100vh;overflow:auto;flex-wrap:wrap;align-content:flex-start;padding:12px 14px 60px;background:linear-gradient(160deg,#134e6f,#17554a)}',
    '#pvdb-nav .pv-mobile-search{display:none}',
    '#pvdb-nav.mopen .pv-mobile-search{display:flex;align-items:center;justify-content:center;gap:8px;width:100%;min-height:46px;margin:3px 0 8px;padding:0 16px;border:1px solid rgba(255,255,255,.35);border-radius:12px;background:rgba(255,255,255,.12);color:#fff;font:inherit;font-size:15px;cursor:pointer}',
    '#pvdb-nav.mopen .pv-mobile-search:hover,#pvdb-nav.mopen .pv-mobile-search:focus-visible{background:rgba(255,255,255,.22)}',
    '#pvdb-nav.mopen .brand{width:100%;margin-bottom:8px;font-size:16px}',
    '#pvdb-nav.mopen .nav-toggle{position:absolute;top:10px;right:12px}',
    '#pvdb-nav.mopen .grp,#pvdb-nav.mopen>a{display:block;width:100%;margin:3px 0}',
    '#pvdb-nav.mopen .grp-btn{width:100%;justify-content:space-between;min-height:46px;font-size:15px;border-radius:12px;padding:0 16px}',
    '#pvdb-nav.mopen>a{min-height:46px;font-size:15px;border-radius:12px;padding:12px 16px}',
    '#pvdb-nav.mopen .menu{position:static;display:none;animation:none;box-shadow:none;background:rgba(255,255,255,.10);border-radius:12px;margin:4px 0 8px;max-height:none;overflow:visible}',
    '#pvdb-nav.mopen .grp.open>.menu{display:flex}',
    '#pvdb-nav.mopen .menu a{min-height:44px;background:#fff;font-size:14px}',
    '#pvdb-nav.mopen .menu-sec{color:rgba(255,255,255,.75);padding:8px 14px 2px;text-transform:none;letter-spacing:.04em;font-size:12px}',
    '#pvdb-nav.mopen .menu-sec ~ .menu-sec{border-top-color:rgba(255,255,255,.18)}',
    '#pvdb-nav.mopen .sub{position:static;box-shadow:none;background:#f3f8f5;margin:2px 0 4px 10px;border-radius:12px;max-height:none;overflow:visible}',
    '#pvdb-nav.mopen .has-sub>.sub{display:none;animation:none}#pvdb-nav.mopen .has-sub.sub-open>.sub{display:flex;animation:none}',
    '#pvdb-nav.mopen #pvdb-lang-slot{position:static;margin:10px 0;background:transparent;box-shadow:none;justify-content:flex-start}',
    'body.pvdb-nav-open{overflow:hidden}}',
    /* Desktop: 1200–1599 px 单行紧凑模式（此前该区间折成两行，账号/语言掉到第二行）。
       搜索收成图标（Ctrl+K 仍可用）、分组按钮与品牌略窄、访客标签收成 Sign in。 */
    '@media (min-width:1200px) and (max-width:1599px){',
    '#pvdb-nav{gap:6px;padding:0 14px}#pvdb-nav .badge{display:none}',
    '#pvdb-nav .pvdb-acct .acct-mail{max-width:104px}',
    '#pvdb-nav .pvdb-search{font-size:0;padding:4px 9px;gap:0}',
    '#pvdb-nav .pvdb-search kbd{display:none}',
    '#pvdb-nav .pvdb-search svg{display:block}',
    '#pvdb-nav .grp-btn{padding:6px 12px;font-size:12.5px}',
    '#pvdb-nav .brand{font-size:14px;margin-right:6px}',
    '#pvdb-nav #pvdb-lang-slot{padding-left:6px}',
    '#pvdb-nav .acct-reg{display:none}}',
    /* v4.32: ≤480px 顶栏溢出 18px（汉堡被裁）——收窄内边距、访客标签只留 Sign in。 */
    '@media(min-width:1200px) and (max-width:1399px){#pvdb-nav .grp-btn{padding:7px 9px}#pvdb-nav .pvdb-acct .acct-mail{display:none}#pvdb-nav .pvdb-acct .acct-my{display:inline}#pvdb-nav #pvdb-lang-slot{padding-left:0}}',
    '@media(min-width:1200px){#pvdb-nav .menu a{min-height:34px}#pvdb-nav .brand{font-size:16px}#pvdb-nav .menu{overscroll-behavior:contain}}',
    '@media (max-width:480px){#pvdb-nav{padding:0 8px}#pvdb-nav .acct-reg{display:none}',
    '#pvdb-nav .nav-toggle{margin-left:2px;width:40px;height:40px}}',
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
  /* v4.41 分组：与首页 5 个卡片分区一一对应（2026-12-11 首页口径）
     组名 / 条目名 / 顺序 = /index.html 的 <h2 class="sec"> 与卡片 <h3>；
     不在首页卡片上的二级页面收进对应卡片的 sub（Reference / Taxonomy /
     Phylogeny / Literature / Annotation / Help 等），不再单开一级分组。 */
  var GROUPS = [
    { t: 'Sequences & Structures', i: 'Sequences & Structures|序列与结构', items: [
      { t: 'Reference Database', h: '/reference/', i: 'Reference Database|参考数据库', sub: [
        { t: 'Dashboard', h: '/reference/', i: 'Dashboard|概览', exact: true },
        { t: 'Sequences', h: '/reference/sequences.html', i: 'Sequences|序列浏览' },
        { t: 'Proteins', h: '/reference/protein/', i: 'Proteins|蛋白质' },
        { t: 'Structures', h: '/structures3d/', i: 'Structures|结构' },
        { t: 'Globe', h: '/reference/globe/', i: 'Globe|全球分布' },
        { t: 'Phylogeny', h: '/reference/phylo/', i: 'Phylogeny|系统发育' }
      ]},
      { t: 'Full Database', h: '/full/', i: 'Full Database|完整数据库', sub: [
        { t: 'Dashboard', h: '/full/', i: 'Dashboard|概览', exact: true },
        { t: 'Sequences', h: '/full/sequences.html', i: 'Sequences|序列浏览' },
        { t: 'Time', h: '/full/time.html', i: 'Time|时间分布' },
        { t: 'Geography', h: '/explore/countries/', i: 'Geography|国家与地区' },
        { t: 'Distribution', h: '/full/geography.html', i: 'Distribution|地理分布' },
        { t: 'Host', h: '/full/host.html', i: 'Host|宿主' }
      ]},
      { t: 'Reference Proteins', h: '/reference/protein/', i: 'Reference Proteins|参考蛋白' },
      { t: 'RNA Structures', h: '/features/', i: 'RNA Structures|RNA 结构' },
      { t: 'Protein Structures', h: '/structures3d/', i: 'Protein Structures|蛋白结构' },
      { t: 'Primer Database', h: '/primers/', i: 'Primer Database|引物数据库' },
    ]},
    { t: 'Viruses & Knowledge', i: 'Viruses & Knowledge|病毒与知识', items: [
      { t: 'Virus Profile', h: '/viruspage/', i: 'Virus Profile|病毒全档' },
      { t: 'Virus Taxonomy', h: '/taxa/', i: 'Virus Taxonomy|病毒分类（科·属·种）' },
      { t: 'Virus Phylogeny', h: '/reference/phylo/', i: 'Virus Phylogeny|病毒系统发育', sub: [
        { t: 'Taxonomy + Molecular Trees', h: '/reference/phylo/', i: 'Taxonomy + Molecular Trees|分类树 + 分子树' },
        { t: 'Family-level Trees', h: '/reference/phylo/molecular/families/', i: 'Family-level Trees|科级分子树' },
        { t: 'Phylogeny & Synteny', h: '/tools/phylo/', i: 'Phylogeny & Synteny|进化树与共线性' },
        { t: 'Marker-Gene Tree', h: '/tools/phylo-marker/', i: 'Marker-Gene Tree|Marker 基因树' },
        { t: 'EVE Landscape', h: '/eve/', i: 'EVE Landscape|EVE 全景' }
      ]},
      { t: 'Virus Explorer', h: '/explore/', i: 'Virus Explorer|病毒浏览器' },
      { t: 'Literature Tracker', h: '/literature/', i: 'Literature Tracker|文献追踪', sub: [
        { t: 'Literature Tracker', h: '/literature/', i: 'Literature Tracker|文献追踪' },
        { t: 'Evidence Records', h: '/evidence/', i: 'Evidence Records|证据记录' },
        { t: 'Literature Evidence', h: '/litmin/', i: 'Literature Evidence|文献证据' }
      ]},
      { t: 'Knowledge RAG', h: '/knowledge/', i: 'Knowledge RAG|知识库问答' },
    ]},
    { t: 'Diseases & Control', i: 'Diseases & Control|病害与防控', items: [
      { t: 'Diseases & Symptoms', h: '/diseases/', i: 'Diseases & Symptoms|病害与症状', sub: [
        { t: 'Viral Diseases', h: '/diseases/', i: 'Viral Diseases|病毒病害' },
        { t: 'Symptom Photos', h: '/photos/', i: 'Symptom Photos|症状照片' },
        { t: 'Symptom Differential', h: '/explore/symptoms/#differential', i: 'Symptom Differential|症状鉴别' }
      ]},
      { t: 'Hosts & Transmission', h: '/relations/', i: 'Hosts & Transmission|宿主与传播', sub: [
        { t: 'Hosts', h: '/relations/?tab=host', i: 'Hosts|宿主' },
        { t: 'Vectors', h: '/relations/?tab=vector', i: 'Vectors|媒介' },
        { t: 'Transmission modes', h: '/relations/?tab=mode', i: 'Transmission modes|传播方式' },
        { t: 'All triplets', h: '/relations/?tab=triplet', i: 'All triplets|全部三元组' }
      ]},
      { t: 'Outbreaks & Control', h: '/alerts/', i: 'Outbreaks & Control|疫情与防控', sub: [
        { t: 'Outbreak Events', h: '/alerts/', i: 'Outbreak Events|疫情事件' },
        { t: 'Quarantine Status', h: '/regulatory/', i: 'Quarantine Status|检疫状态' },
        { t: 'Control Measures', h: '/control/', i: 'Control Measures|防控措施' }
      ]},
      { t: 'Resistance & Antivirals', h: '/genes/', i: 'Resistance & Antivirals|抗性与抗病毒化合物', sub: [
        { t: 'Dashboard', h: '/genes/', i: 'Dashboard|仪表盘', exact: true },
        { t: 'NLR', h: '/genes/gene_browser.html#nlr', i: 'NLR|NLR' },
        { t: 'sRNA', h: '/genes/gene_browser.html#srna', i: 'sRNA|sRNA' },
        { t: 'UPS', h: '/genes/gene_browser.html#ups', i: 'UPS|UPS' },
        { t: 'miRNA', h: '/genes/gene_browser.html#mirna', i: 'miRNA|miRNA' },
        { t: 'Antiviral Chemistry', h: '/genes/chem/', i: 'Antiviral Chemistry|抗病毒化合物' },
        { t: 'Downloads', h: '/genes/gene_browser.html#downloads', i: 'Downloads|下载' }
      ]},
    ]},
    { t: 'Identification & Analysis', i: 'Identification & Analysis|鉴定与分析', items: [
      { t: 'Analysis Workbench', h: '/analyze/', i: 'Analysis Workbench|分析工作台', sub: [
        { t: 'Open workbench', h: '/analyze/', i: 'Open workbench|打开工作台' },
        { t: 'Saved catalogue check', h: '/help/saved-result.html', i: 'Saved catalogue check|已保存的清单核查结果' },
        { t: 'Parameter Wiki', h: '/help/parameter-wiki.html', i: 'Parameter Wiki|参数 Wiki' },
        { t: 'Output Formats', h: '/help/output-formats.html', i: 'Output Formats|输出格式' }
      ]},
      { t: 'SRA STAT', h: '/sra/', i: 'SRA STAT|SRA STAT 监测', admin: true, sub: [
        { t: 'Surveillance Overview', h: '/sra/', i: 'Surveillance Overview|监测概览' },
        { t: 'Virus–Host Detections', h: '/sra/virus', i: 'Virus–Host Detections|病毒 → 宿主域' },
        { t: '1KP Virome', h: '/onekp/', i: '1KP Virome|1KP 病毒组', admin: true }
      ]},
      { t: 'Serratus Discovery', h: '/serratus/', i: 'Serratus Discovery|Serratus 病毒发现', admin: true },
      { sec: true, t: 'Identification & Annotation', i: 'Identification & Annotation|鉴定与注释' },
      { t: 'Virus-Identify', h: '/identify/', i: 'Virus-Identify|病毒鉴定' },
      { t: 'Virus Consensus', h: '/tools/wasm-consensus/', i: 'Virus Consensus|病毒共识序列' },
      { t: 'Virus Classified', h: '/taxablast/', i: 'Virus Classified|序列分类（TaxaBLAST）' },
      { t: 'Virus Annotation', h: '/orfann/', i: 'Virus Annotation|病毒注释', sub: [
        { t: 'ORF & Protein Annotation', h: '/orfann/', i: 'ORF & Protein Annotation|ORF 与蛋白注释' },
        { t: 'Protein Annotation DB', h: '/protein_annotation/', i: 'Protein Annotation DB|蛋白注释库' }
      ]},
      { t: 'Virus-Submission', h: '/ncbisub/', i: 'Virus-Submission|病毒提交' },
      { sec: true, t: 'Structure & Interactions', i: 'Structure & Interactions|结构与互作' },
      { t: 'Virus Structure', h: '/virus-structure/', i: 'Virus Structure|病毒结构预测', sub: [
        { t: 'RNA Secondary Structure (ScanFold)', h: '/virus-structure/#rna', i: 'RNA Secondary Structure (ScanFold)|RNA 二级结构（ScanFold）' },
        { t: 'Protein Homology Modeling', h: '/virus-structure/#protein', i: 'Protein Homology Modeling|蛋白同源建模' }
      ]},
      { t: 'Virus-Docking', h: '/docking/', i: 'Virus-Docking|病毒-化合物对接', sub: [
        { t: 'Docking Workbench', h: '/docking/', i: 'Docking Workbench|分子对接工作台' },
        { t: 'Research Tools', h: '/docking/tools/', i: 'Research Tools|研究工具' },
        { t: 'Browser Docking (WASM)', h: '/docking/wasm/', i: 'Browser Docking (WASM)|浏览器对接' }
      ]},
      { t: 'Virus-miRNA', h: '/pamirdb/', i: 'Virus-miRNA|病毒 miRNA 预测', sub: [
        { t: 'Prediction Workspace', h: '/pamirdb/', i: 'Prediction Workspace|预测工作台' },
        { t: 'miRNA–Protein Network', h: '/pamirdb/network.html', i: 'miRNA–Protein Network|miRNA-蛋白互作网络' }
      ]},
      { sec: true, t: 'Comparison & Evolution', i: 'Comparison & Evolution|比较与进化' },
      { t: 'Virus SDT', h: '/tools/sdt/', i: 'Virus SDT|病毒 SDT' },
      { t: 'Virus Phylogeny', h: '/tools/phylo/', i: 'Virus Phylogeny|病毒系统发育', sub: [
        { t: 'Phylogeny & Synteny', h: '/tools/phylo/', i: 'Phylogeny & Synteny|进化树与共线性' },
        { t: 'Marker-Gene Tree', h: '/tools/phylo-marker/', i: 'Marker-Gene Tree|Marker 基因树' }
      ]},
      { t: 'Virus-Evolution', h: '/tools/evolution/', i: 'Virus-Evolution|病毒进化' },
      { t: 'Virus-Genetics', h: '/tools/walrus/app/index.html', i: 'Virus-Genetics|病毒遗传学', sub: [
        { t: 'HyPhy / WALRUS (WASM)', h: '/tools/walrus/app/index.html', i: 'HyPhy / WALRUS (WASM)|HyPhy 本地分析' },
        { t: 'Cross-species Gene Catalog', h: '/tools/walrus/genes/', i: 'PlantVirusDB Gene Catalog|PlantVirusDB 基因目录' },
        { t: 'Intraspecific Species Cohorts', h: '/tools/walrus/species/', i: 'Species Cohorts (intraspecific)|种内 cohort' },
        { t: 'Genome → CDS (cawlign Extract)', h: '/tools/walrus/extract/', i: 'cawlign Extract (genome→CDS)|cawlign 参考提取 CDS' }
      ]},
    ]},
    { t: 'Data & Support', i: 'Data & Support|数据与支持', items: [
      { t: 'Statistics', h: '/statistics/', i: 'Statistics|数据统计', directLink: true, sub: [
        { t: 'Platform statistics', h: '/statistics/', i: 'Platform statistics|平台统计' },
        { t: 'Coverage matrix', h: '/statistics/coverage/', i: 'Coverage matrix|覆盖矩阵' },
        { t: 'Coverage charts', h: '/statistics/charts/', i: 'Coverage charts|覆盖统计图' },
        { t: 'Dataset overview', h: '/statistics/overview/', i: 'Dataset overview|数据概况' },
        { t: 'Data atlas', h: '/statistics/atlas/', i: 'Data atlas|数据全景' }
      ]},
      { t: 'Download Data', h: '/download.html', i: 'Download Data|数据下载' },
      { t: 'Submit Data', h: '/submit.html', i: 'Submit Data|数据提交' },
      { t: 'Other Resources', h: '/resources.html', i: 'Other Resources|其他资源' },
      { t: 'Help & Documentation', h: '/help/', i: 'Help & Documentation|帮助文档', sub: [
        { t: 'Help Center', h: '/help/', i: 'Help Center|帮助中心' },
        { t: 'Examples', h: '/help/#examples', i: 'Examples|使用示例' },
        { t: 'API / MCP / Skills', h: '/help/api.html', i: 'API / MCP / Skills|API / MCP / 智能体技能' },
        { t: 'Methods', h: '/help/#methods', i: 'Methods|建库与方法' },
        { t: 'Cite PVDP', h: '/citation.html', i: 'Cite PVDP|引用 PVDP' },
        { t: 'Implementation & Architecture', h: '/help/implementation.html', i: 'Implementation & Architecture|实现与架构', paletteOnly: true },
        { t: 'Parameter Wiki', h: '/help/parameter-wiki.html', i: 'Parameter Wiki|参数 Wiki', paletteOnly: true },
        { t: 'Output Formats', h: '/help/output-formats.html', i: 'Output Formats|输出格式', paletteOnly: true },
        { t: 'Tool API Reference', h: '/help/api-tools.html', i: 'Tool API Reference|工具 API 参考', paletteOnly: true },
        { t: 'Workflow & Methods', h: '/workflow/', i: 'Workflow & Methods|分析流程与方法', paletteOnly: true },
        { t: 'Virus Profiles Guide', h: '/help/virus-profile.html', i: 'Virus Profiles Guide|病毒档案指南', paletteOnly: true },
        { t: 'Reference Guide', h: '/help/reference.html', i: 'Reference Guide|参考库指南', paletteOnly: true },
        { t: 'Detection Primers Guide', h: '/help/primers.html', i: 'Detection Primers Guide|检测引物指南', paletteOnly: true },
        { t: 'Structures Guide', h: '/help/uniprot3d.html', i: 'Structures Guide|蛋白结构指南', paletteOnly: true },
        { t: 'Fold Web Guide', h: '/help/fold.html', i: 'Fold Web Guide|自折叠服务指南', paletteOnly: true },
        { t: 'Virus Structure Guide', h: '/help/virus-structure.html', i: 'Virus Structure Guide|病毒结构预测指南', paletteOnly: true },
        { t: 'Relations Guide', h: '/help/relations.html', i: 'Relations Guide|关系库指南', paletteOnly: true },
        { t: 'Vector Guide', h: '/help/vector.html', i: 'Vector Guide|媒介数据指南', paletteOnly: true },
        { t: 'Photos Guide', h: '/help/photos.html', i: 'Photos Guide|症状照片指南', paletteOnly: true },
        { t: 'EVE Guide', h: '/help/eve.html', i: 'EVE Guide|EVE 全景指南', paletteOnly: true },
        { t: 'Genes Guide', h: '/help/genes.html', i: 'Genes Guide|抗性基因指南', paletteOnly: true },
        { t: '1KP Guide', h: '/help/onekp.html', i: '1KP Guide|1KP 病毒组指南', admin: true, paletteOnly: true },
        { t: 'SRA STAT Guide', h: '/sra/methods', i: 'SRA STAT Guide|SRA 监测方法与口径', admin: true, paletteOnly: true },
        { t: 'Phylogeny Guide', h: '/help/phylo.html', i: 'Phylogeny Guide|进化树指南', paletteOnly: true },
        { t: 'Virus-Identify Guide', h: '/help/identify.html', i: 'Virus-Identify Guide|病毒鉴定指南', paletteOnly: true },
        { t: 'Virus Classified Guide', h: '/help/taxablast.html', i: 'Virus Classified Guide|序列分类指南', paletteOnly: true },
        { t: 'Virus-miRNA Guide', h: '/help/pamirdb.html', i: 'Virus-miRNA Guide|病毒 miRNA 指南', paletteOnly: true },
        { t: 'Literature Guide', h: '/help/literature.html', i: 'Literature Guide|文献追踪指南', paletteOnly: true },
        { t: 'Knowledge Guide', h: '/help/knowledge.html', i: 'Knowledge Guide|知识库指南', paletteOnly: true },
        { t: 'Resources Guide', h: '/help/resources.html', i: 'Resources Guide|资源页指南', paletteOnly: true },
        { t: 'Virus Annotation Guide', h: '/help/orfann.html', i: 'Virus Annotation Guide|病毒注释指南', paletteOnly: true },
        { t: 'Tutorial', h: '/help/tutorial-zh.html', i: 'Tutorial|入门教程', paletteOnly: true }
      ]},
      { t: 'Privacy Policy', h: '/privacy.html', i: 'Privacy Policy|隐私政策', paletteOnly: true },
      { t: 'Terms of Use', h: '/terms.html', i: 'Terms of Use|使用条款', paletteOnly: true },
    ]},
  ];

  /* 不入组的直链（2026-12-06: Methods 已并入 /help/#methods，从导航栏移除） */
  var FLAT = [];

  /* 管理员分组：仅管理员账号可见（.admin-only 兜底）。
     不并入 GROUPS，避免命令面板 / 站点地图在用户模式下暴露内部入口。 */
  var ADMIN_GROUP = {
    t: 'Admin', i: 'Admin|管理', admin: true, items: [
      { t: 'Admin Console', h: '/dev/', i: 'Admin Console|管理控制台' },
      { t: 'Task Center', h: '/task-center/', i: 'Task Center|任务中心' },
      { t: 'Admin Task Center', h: '/identify/?tab=tasks', i: 'Admin Task Center|管理任务中心' },
      { t: 'Service Health', h: '/dev/#health', i: 'Service Health|服务健康' },
      { t: 'API Catalog', h: '/api/v1', i: 'API Catalog|API 目录' },
      { t: 'Numbers Ledger', h: '/numbers.html', i: 'Numbers Ledger|数字口径' },
      { t: 'TE & EVE Database', h: '/te/', i: 'TE & EVE Database|TE 与 EVE 数据库' }
    ]
  };

  function esc(s) {
    return s.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
  }

  /* 2026-12-06: 导航自建控件（账号菜单、登录入口、跳转链接）不再写死
     「English｜中文」，统一按当前语言只显示单语；i18n.js 未就绪时
     直接读 localStorage，保证首屏也不混排。 */
  function tr(en, zh) {
    var L = null;
    try { L = window.PVDB_i18n && PVDB_i18n.lang && PVDB_i18n.lang(); } catch (e) {}
    if (!L) { try { L = localStorage.getItem('pvdb_lang'); } catch (e) {} }
    return (L === 'zh' && zh) ? zh : en;
  }

  // 与 docs/i18n.js 的 markActive 同口径：整串精确匹配，再前缀匹配
  // Hash links (e.g. /help/#methods, /dev/#health) match on their path
  // portion, and highlight only when the current hash matches too.
  function isActive(href) {
    if (!href) return false;
    var hashAt = href.indexOf('#');
    var targetPath = hashAt >= 0 ? href.slice(0, hashAt) : href;
    var targetHash = hashAt >= 0 ? href.slice(hashAt) : '';
    var path = location.pathname;
    if (targetPath === '/') return path === '/' && (!targetHash || location.hash === targetHash);
    var pathMatch = path === targetPath || path.indexOf(targetPath) === 0;
    if (!pathMatch) return false;
    if (!targetHash) return true;
    return location.hash === targetHash;
  }

  function linkHtml(it, activeOverride, withSub) {
    var on = it.exact ? (location.pathname === it.h || location.pathname === it.h + 'index.html') : (activeOverride ? it.h === activeOverride : isActive(it.h));
    var classes = [];
    if (on) classes.push(withSub ? 'mi-sub-link on' : 'on');
    else if (withSub) classes.push('mi-sub-link');
    if (it.admin) classes.push('admin-only');
    var cls = classes.length
      ? ' class="' + classes.join(' ') + '"' + (on ? ' aria-current="page"' : '')
      : '';
    return '<a href="' + it.h + '"' + cls +
      (it.i ? ' data-i18n="' + esc(it.i) + '"' : '') + '>' + esc(it.t) + '</a>';
  }

  function itemHtml(it, activeOverride) {
    if (it.sec) {
      return '<div class="menu-sec' + (it.admin ? ' admin-only' : '') + '"' +
        (it.i ? ' data-i18n="' + esc(it.i) + '"' : '') + '>' + esc(it.t) + '</div>';
    }
    if (it.sub && it.sub.length) {
      var subs = [];
      for (var k = 0; k < it.sub.length; k++) {
        if (!it.sub[k].paletteOnly) subs.push(linkHtml(it.sub[k], activeOverride));
      }
      return '<div class="has-sub' + (it.admin ? ' admin-only' : '') + '">' + linkHtml(it, activeOverride, true) +
        '<button type="button" class="nav-expand" aria-expanded="false" data-i18n-aria="'+esc(it.i||it.t)+'" aria-label="'+esc(it.t)+'"></button>'+
        '<div class="sub">' + subs.join('') + '</div></div>';
    }
    return linkHtml(it, activeOverride);
  }

  // Use the original section markers so the command palette keeps its flat links.
  function analysisMenu(items, active) {
    var sections = [], extras = [], current;
    items.forEach(function (item) {
      if (item.sec) {
        current = {label:item, links:[]};
        sections.push(current);
      } else if (current) {
        current.links.push(item);
      } else if (item.h === '/analyze/' && item.sub) {
        // Workbench is a normal flyout category, not a full-width tool row.
        sections.push({label:item, links:item.sub});
      } else {
        extras.push(item);
      }
    });
    var selected = sections.findIndex(function (section) {
      return section.links.some(function (item) {
        return [item].concat(item.sub || []).some(function (x) {
          return active ? x.h === active : isActive(x.h);
        });
      });
    });
    // Keep identification tools visible when entering from outside Analysis.
    if (selected < 0) selected = sections.findIndex(function (section) { return section.label.sec; });
    if (selected < 0) selected = 0;
    function tool(item, id) {
      var link = linkHtml(item,active);
      if (!item.sub) return link;
      var name = item.i.split('|');
      var prompt = 'More: '+name[0]+'|更多：'+name[1];
      return '<div class="am-tool'+(item.admin?' admin-only':'')+'"><div class="am-row">'+link+
        '<button type="button" class="am-more" aria-expanded="false" aria-controls="'+id+'" data-i18n-aria="'+esc(prompt)+'" aria-label="'+esc(tr('More: '+name[0],'更多：'+name[1]))+'"><span aria-hidden="true">›</span></button></div>'+
        '<div class="am-children" id="'+id+'" hidden>'+item.sub.map(function (sub){return linkHtml(sub,active);}).join('')+'</div></div>';
    }
    var header=extras.map(function (x,i){return tool(x,'pv-am-extra-'+i);}).join('');
    return '<div class="am-head admin-only">'+header+'</div><div class="am-grid" style="--am-count:'+sections.length+'">'+sections.map(function (section,i) {
      var id='pv-am-'+i, label=section.label;
      var first=section.links[0], name=label.i.split('|');
      var hint='Show tools: '+name[0]+'|显示工具：'+name[1];
      return '<div class="am-choice" style="--row:'+(i+1)+'">'+
        '<a class="am-destination" href="'+esc(first.h)+'" data-i18n="'+esc(label.i)+'" data-i18n-title="'+esc(first.i)+'" title="'+esc(first.t)+'">'+esc(label.t)+'</a>'+
        '<button class="am-category" type="button" id="'+id+'-btn" aria-controls="'+id+'" aria-expanded="'+(selected===i)+'" data-i18n-aria="'+esc(hint)+'" aria-label="'+esc(tr.apply(null,hint.split('|')))+'"><span aria-hidden="true">›</span></button></div>'+
        '<div class="am-panel" role="group" aria-labelledby="'+id+'-btn" id="'+id+'"'+(selected===i?'':' hidden')+'>'+section.links.map(function (x,j){return tool(x,id+'-'+j);}).join('')+'</div>';
    }).join('')+'</div>';
  }

  function bindAnalysis(menu) {
    var cats = Array.from(menu.querySelectorAll('.am-category'));
    var hoverTimer, toolTimer, expanded, preview;
    function showTool(btn, hover) {
      clearTimeout(toolTimer);
      if (expanded && expanded !== btn) {
        expanded.setAttribute('aria-expanded','false');
        expanded.parentElement.nextElementSibling.hidden = true;
      }
      expanded = btn;
      preview = hover;
      if (btn) {
        btn.setAttribute('aria-expanded','true');
        btn.parentElement.nextElementSibling.hidden = false;
      }
    }
    function reset() {
      clearTimeout(hoverTimer);
      showTool(null);
    }
    function select(btn) {
      reset();
      cats.forEach(function (other) {
        other.setAttribute('aria-expanded', String(other===btn));
        other.parentElement.nextElementSibling.hidden = other!==btn;
      });
    }
    cats.forEach(function (btn,i) {
      btn.parentElement.addEventListener('pointerenter',function(e){
        if (e.pointerType!=='mouse' || innerWidth<1200 || menu.querySelector('.am-panel :focus-visible')) return;
        clearTimeout(hoverTimer);
        hoverTimer=setTimeout(function(){select(btn);},110);
      });
      btn.parentElement.addEventListener('pointerleave',function(){clearTimeout(hoverTimer);});
      btn.addEventListener('click',function(){select(btn);});
      btn.parentElement.addEventListener('keydown',function(e){
        if (['ArrowUp','ArrowDown','ArrowRight','Home','End'].indexOf(e.key)<0) return;
        e.preventDefault();
        if(e.key==='ArrowRight'){select(btn);btn.parentElement.nextElementSibling.querySelector('a').focus();return;}
        var next = e.key==='Home'?0:e.key==='End'?cats.length-1:(i+(e.key==='ArrowDown'?1:-1)+cats.length)%cats.length;
        select(cats[next]);cats[next].focus();
      });
    });
    // A short delay lets the pointer cross adjacent rows on its way to column 3.
    menu.querySelectorAll('.am-panel > a, .am-panel .am-row').forEach(function(row){
      var btn = row.querySelector('.am-more');
      row.addEventListener('pointerenter',function(e){
        if (e.pointerType!=='mouse' || innerWidth<1200 || menu.querySelector('.am-children :focus-visible')) return;
        clearTimeout(toolTimer);
        if (expanded !== btn) toolTimer=setTimeout(function(){showTool(btn,true);},110);
      });
      row.addEventListener('pointerleave',function(){clearTimeout(toolTimer);});
    });
    menu.querySelectorAll('.am-more').forEach(function(btn){
      btn.addEventListener('click',function(e){
        // The first pointer click confirms a hover preview instead of closing it.
        showTool(expanded===btn && !(preview && e.detail) ? null : btn);
      });
    });
    menu.addEventListener('keydown',function(e){
      var row=e.target.closest('.am-row');
      if(e.key==='ArrowRight' && row){
        e.preventDefault();showTool(row.querySelector('.am-more'));
        row.nextElementSibling.querySelector('a').focus();return;
      }
      var children=e.target.closest('.am-children');
      if(e.key==='ArrowLeft' && children){
        e.preventDefault();children.previousElementSibling.querySelector('a').focus();showTool(null);return;
      }
      if(e.key==='ArrowDown' && e.target.closest('.am-head') && !e.target.closest('.am-children')){
        e.preventDefault();menu.querySelector('.am-category[aria-expanded=true]').focus();return;
      }
      var panel=e.target.closest('.am-panel');
      if(!panel)return;
      if(e.key==='ArrowLeft'){e.preventDefault();showTool(null);panel.previousElementSibling.querySelector('.am-category').focus();return;}
      if(e.key!=='ArrowDown' && e.key!=='ArrowUp')return;
      if(!children) showTool(null);
      var links=Array.from((children || panel).querySelectorAll('a')).filter(function(a){return a.offsetWidth;});
      var index=links.indexOf(e.target);if(index<0)return;
      e.preventDefault();links[(index+(e.key==='ArrowDown'?1:-1)+links.length)%links.length].focus();
    });
    return reset;
  }

  var overviewSlugs = {
    'Sequences & Structures':'sequences', 'Viruses & Knowledge':'knowledge',
    'Diseases & Control':'diseases'
  };
  function groupHtml(grp, activeOverride) {
    var slug = overviewSlugs[grp.t];
    var href = slug ? '/overview/' + slug + '/' : '';
    var here = href && location.pathname.replace(/index[.]html$/, '') === href;
    var overview = href ? '<a class="pv-overview" href="'+href+'"'+(here?' aria-current="page"':'')+'>' +
      '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" aria-hidden="true"><path d="M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h7v7h-7z"/></svg>' +
      '<span data-i18n="Overview|概览">Overview</span></a>' : '';
    var analysis = grp.items.some(function(it){return it.sec;}) && grp.t === 'Identification & Analysis';
    var grpOn = !!here, links = [];
    for (var k = 0; k < grp.items.length; k++) {
      // Keep secondary destinations in the search catalogue, not the dropdown.
      var item = grp.items[k];
      if (item.paletteOnly) continue;
      var a = item.directLink ? linkHtml(item, activeOverride) : itemHtml(item, activeOverride);
      if (a.indexOf('class="on"') !== -1 || a.indexOf('mi-sub-link on') !== -1) grpOn = true;
      links.push(a);
    }
    var cls = 'grp' + (grpOn ? ' on' : '') + (grp.admin ? ' admin-grp admin-only' : '');
    var dot = grp.admin ? '<span class="admin-dot" aria-hidden="true"></span>' : '';
    // 可翻译文案放在内层 span：i18n.js 直接覆写 textContent，不能吃掉箭头
    return '<div class="' + cls + '">' +
      '<button type="button" class="grp-btn" aria-haspopup="true" aria-expanded="false">' +
      dot + '<span' + (grp.i ? ' data-i18n="' + esc(grp.i) + '"' : '') + '>' + esc(grp.t) + '</span>' +
      '<span class="car" aria-hidden="true">&#9662;</span></button>' +
      '<div class="menu' + (analysis ? ' am-menu' : '') + '">' + overview + (analysis ? analysisMenu(grp.items,activeOverride) : links.join('')) + '</div></div>';
  }

  function buildHtml(activeOverride) {
    var out = ['<nav id="pvdb-nav" aria-label="Primary"><a class="brand" href="/" title="Plant Virus Database Platform"><img class="pvdp-mark" width="40" height="40" src="/pvdp-08d.svg" alt=""><span class="pvdp-word" translate="no">PVDP<small>Plant Virus Database Platform</small></span></a>'];
    out.push('<a class="pv-main pv-home" href="/"'+ (['/', '/index.html'].includes(location.pathname)?' aria-current="page"':'') +'><svg aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M3 11 12 3l9 8v10h-6v-7H9v7H3Z"/></svg><span data-i18n="Home|首页">Home</span></a>');
    for (var g = 0; g < GROUPS.length; g++) {
      out.push(groupHtml(GROUPS[g], activeOverride));
    }
    out.push('<a class="pv-main pv-agent" href="/agent/"'+ (location.pathname.startsWith('/agent/')?' aria-current="page"':'') +'><svg aria-hidden="true" viewBox="0 0 24 24" fill="currentColor"><path d="M10 2Q10 12 0 12Q10 12 10 23Q10 12 21 12Q10 12 10 2M19 0Q19 5 14 5Q19 5 19 10Q19 5 24 5Q19 5 19 0"/></svg><span data-i18n="Agent|智能体">Agent</span></a>');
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
    out.push('<span id="pvdb-account-slot" class="pvdb-account-slot"></span>');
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
        if (items[k].sec) continue;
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
    var analysis = nav.querySelector('.am-menu');
    var resetAnalysis = analysis && bindAnalysis(analysis);
    var grps = nav.querySelectorAll('.grp');
    var noHover = !!(window.matchMedia && window.matchMedia('(hover: none)').matches);

    function closeAll(except) {
      for (var i = 0; i < grps.length; i++) {
        if (grps[i] === except) continue;
        grps[i].classList.remove('open');
        grps[i].classList.remove('flip');
        clearSubs(grps[i]);
        var b = grps[i].querySelector('.grp-btn');
        if (b) b.setAttribute('aria-expanded', 'false');
      }
    }

    function place(grp) {
      grp.classList.remove('flip');
      var m = grp.querySelector('.menu');
      if (!m) return;
      if (m === analysis && innerWidth >= 1200) {
        // Reserve room before hovering so the first two columns never move.
        var x = grp.getBoundingClientRect().left;
        m.style.setProperty('--am-left', Math.min(0, document.documentElement.clientWidth - x - 918) + 'px');
        return;
      }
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
      if (window.innerWidth < 1200) return;
      var link = holder.querySelector('a.mi-sub-link');
      var sub = holder.querySelector('.sub');
      if (!link || !sub) return;
      var r = link.getBoundingClientRect();
      var sw = sub.offsetWidth, sh = sub.offsetHeight;
      var helpMenu = link.getAttribute('href') === '/help/';
      var anchorTop = helpMenu ? holder.parentElement.getBoundingClientRect().top : r.top - 10;
      var top = Math.min(Math.max(8, anchorTop), window.innerHeight - sh - 12);
      var left = r.right + 8;
      if (left + sw > window.innerWidth - 8) left = r.left - sw - 8;
      if (left < 8) left = 8;
      holder.classList.toggle('opens-left', left < r.left);
      sub.style.top = top + 'px';
      sub.style.left = left + 'px';
    }

    function collapseSub(holder) {
      holder.classList.remove('sub-open');
      holder.querySelector('.nav-expand').setAttribute('aria-expanded','false');
    }
    function clearSubs(grp) {
      if (analysis && grp === analysis.parentElement) resetAnalysis();
      var subs = grp.querySelectorAll('.has-sub.sub-open');
      for (var j = 0; j < subs.length; j++) collapseSub(subs[j]);
    }

    if (analysis) window.addEventListener('resize', function(){
      if (analysis.parentElement.classList.contains('open')) place(analysis.parentElement);
    });
    for (var i = 0; i < grps.length; i++) {
      (function (grp) {
        var btn = grp.querySelector('.grp-btn');
        var t = null, hoveredOnly = false;
        if (!noHover) {
          grp.addEventListener('mouseenter', function () {
            if (t) { clearTimeout(t); t = null; }
            if (!nav.classList.contains('mopen') && !grp.classList.contains('open')) { hoveredOnly = true; openGrp(grp); }
          });
          grp.addEventListener('mouseleave', function () {
            if (nav.classList.contains('mopen')) return;
            t = setTimeout(function () {
              if (grp.contains(document.activeElement)) return;
              grp.classList.remove('open');
              clearSubs(grp);
              btn.setAttribute('aria-expanded', 'false');
            }, 140);
          });
        }
        grp.addEventListener('focusout', function (e) {
          if (e.relatedTarget && !grp.contains(e.relatedTarget) && grp.classList.contains('open')) closeAll();
        });
        btn.addEventListener('keydown', function (e) {
          if (e.key !== 'ArrowDown') return;
          e.preventDefault();
          openGrp(grp);
          var first = Array.from(grp.querySelectorAll('.menu a')).find(function(a){ return a.offsetWidth; });
          if (first) first.focus();
        });
        btn.addEventListener('click', function (e) {
          var overview = grp.querySelector('.pv-overview, .am-menu .am-choice > a[href="/analyze/"]');
          // Desktop label opens the hub; arrow, touch and keyboard toggle the menu.
          if (overview && e.detail && !noHover && innerWidth >= 1200 && !e.target.closest('.car') && e.clientX < btn.getBoundingClientRect().right - 26) {
            if (e.ctrlKey || e.metaKey) window.open(overview.href,'_blank','noopener');
            else location.assign(overview.href);
            return;
          }
          var willOpen = !grp.classList.contains('open') || (hoveredOnly && !!e.detail && !nav.classList.contains('mopen'));
          hoveredOnly = false;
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
            var toggle = holder.querySelector('.nav-expand');
            toggle.addEventListener('click', function(e) {
              e.preventDefault();
              if (holder.classList.contains('sub-open') && nav.classList.contains('mopen')) collapseSub(holder);
              else showSub();
            });
            var tt = null;
            function showSub() {
              if (tt) { clearTimeout(tt); tt = null; }
              if (!holder.classList.contains('sub-open')) clearSubs(grp);
              toggle.setAttribute('aria-expanded','true');
              holder.classList.add('sub-open'); // 先显示（可量测）
              placeSub(holder);                 // 再定位
            }
            function hideSub() {
              tt = setTimeout(function () { collapseSub(holder); }, 160);
            }
            if (!noHover) {
              holder.addEventListener('mouseenter', function(){if (!nav.classList.contains('mopen')) showSub();});
              holder.addEventListener('mouseleave', function(){if (!nav.classList.contains('mopen')) hideSub();});
              link.addEventListener('focus', function(){if (!nav.classList.contains('mopen')) showSub();});
              holder.addEventListener('focusout', function (e) {
                if (!holder.contains(e.relatedTarget)) hideSub();
              });
            }
            link.addEventListener('click', function (e) {
              if (!noHover && !nav.classList.contains('mopen')) { showSub(); return; } // 有 hover：父项点击直接进入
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
      if (e.key !== 'Escape') return;
      var active = nav.querySelector('.grp.open:focus-within > .grp-btn');
      closeAll();
      if (active) active.focus();
    });
  }

  /* 2026-11-29: 移动端汉堡抽屉 —— <1200px 单行 56px 导航，点击展开全屏菜单 */
  function installMobileToggle(nav) {
    var tg = document.createElement('button');
    tg.className = 'nav-toggle';
    tg.type = 'button';
    tg.setAttribute('aria-label', tr('Open menu', '打开菜单'));
    tg.setAttribute('aria-expanded', 'false');
    tg.innerHTML = '<span aria-hidden="true">☰</span>';
    nav.appendChild(tg);
    // Small-screen shortcuts belong in the drawer, not over forms and tables.
    // Reuse the real launchers, which can load asynchronously after the nav.
    var tools = document.createElement('div');
    tools.className = 'pv-page-tools';
    tools.hidden = true;
    var shortcuts = [
      ['pv-rail-open', 'Tools sidebar', '工具侧栏'],
      ['pvdb-help-btn', 'Tool help', '工具帮助'],
      ['pvai-btn', 'Ask about this page', '询问当前页面']
    ].map(function (entry) {
      var button = document.createElement('button');
      button.type = 'button';
      button.dataset.launcher = entry[0];
      button.setAttribute('data-i18n', entry[1] + '|' + entry[2]);
      button.textContent = tr(entry[1], entry[2]);
      button.addEventListener('click', function () {
        setOpen(false);
        tg.focus({preventScroll:true});
        var original = document.getElementById(entry[0]);
        if (original && original.getAttribute('aria-expanded') !== 'true') original.click();
      });
      tools.appendChild(button);
      return button;
    });
    (nav.querySelector('a.pv-agent') || tg).after(tools);
    // Mobile drawer search entry (the header .pvdb-search is hidden <=1199px).
    var mobileSearch = document.createElement('button');
    mobileSearch.type = 'button';
    mobileSearch.className = 'pv-mobile-search';
    mobileSearch.setAttribute('data-i18n', 'Search|搜索');
    mobileSearch.textContent = tr('Search', '搜索');
    mobileSearch.addEventListener('click', function () {
      setOpen(false);
      ensurePalette().then(function (p) { if (p && typeof p.open === 'function') p.open(); });
    });
    var brandEl = nav.querySelector('.brand');
    if (brandEl && brandEl.parentNode) brandEl.after(mobileSearch);
    else nav.appendChild(mobileSearch);
    var openerFocus = null;
    var inertNodes = [];
    function inertBackground(on) {
      if (on) {
        inertNodes = [];
        var parent = nav.parentNode;
        if (!parent) return;
        Array.prototype.forEach.call(parent.children, function (child) {
          if (child === nav) return;
          var tag = child.tagName;
          if (tag === 'SCRIPT' || tag === 'STYLE' || tag === 'LINK' || tag === 'TEMPLATE') return;
          if (!child.inert) {
            try { child.inert = true; inertNodes.push(child); } catch (e) {}
          }
        });
      } else {
        inertNodes.forEach(function (node) { try { node.inert = false; } catch (e) {} });
        inertNodes = [];
      }
    }
    function setOpen(open, restoreFocus) {
      var wasOpen = nav.classList.contains('mopen');
      if (open && !wasOpen) {
        openerFocus = document.activeElement && document.activeElement !== document.body ? document.activeElement : tg;
        nav.setAttribute('role', 'dialog');
        nav.setAttribute('aria-modal', 'true');
        inertBackground(true);
      } else if (!open && wasOpen) {
        nav.removeAttribute('role');
        nav.removeAttribute('aria-modal');
        inertBackground(false);
        if (restoreFocus) {
          var target = openerFocus && document.contains(openerFocus) ? openerFocus : tg;
          try { target.focus({ preventScroll: true }); } catch (e) { try { target.focus(); } catch (_) {} }
        }
      }
      shortcuts.forEach(function (button) {
        button.hidden = !open || !document.getElementById(button.dataset.launcher);
      });
      tools.hidden = !open || shortcuts.every(function (button) { return button.hidden; });
      nav.classList.toggle('mopen', open);
      tg.setAttribute('aria-expanded', open ? 'true' : 'false');
      tg.setAttribute('aria-label', open ? tr('Close menu', '关闭菜单') : tr('Open menu', '打开菜单'));
      tg.innerHTML = '<span aria-hidden="true">' + (open ? '✕' : '☰') + '</span>';
      document.body.classList.toggle('pvdb-nav-open', open);
    }
    tg.addEventListener('click', function (e) {
      var opening = !nav.classList.contains('mopen');
      setOpen(opening);
      if (!opening) { try { tg.focus({ preventScroll: true }); } catch (_) {} }
      else if (!e.detail) nav.querySelector('.grp-btn').focus();
    });
    document.addEventListener('pvdb:langchange', function () {
      tg.setAttribute('aria-label', nav.classList.contains('mopen') ? tr('Close menu', '关闭菜单') : tr('Open menu', '打开菜单'));
      mobileSearch.textContent = tr('Search', '搜索');
    });
    window.addEventListener('resize', function () {
      if (innerWidth >= 1200 && nav.classList.contains('mopen')) setOpen(false);
    });
    nav.addEventListener('click', function (e) {
      var a = e.target.closest ? e.target.closest('a') : null;
      if (a && !e.defaultPrevented && nav.classList.contains('mopen')) setOpen(false);
    });
    document.addEventListener('keydown', function (e) {
      if (!nav.classList.contains('mopen')) return;
      if (e.key === 'Escape') {
        e.preventDefault();
        setOpen(false, true);
        return;
      }
      if (e.key !== 'Tab') return;
      var list = [];
      Array.prototype.forEach.call(nav.querySelectorAll(
        'a[href],button:not([disabled]),input:not([disabled]),select:not([disabled]),textarea:not([disabled]),[tabindex]:not([tabindex="-1"])'
      ), function (el) {
        if (el.hidden || el.disabled) return;
        if (!el.getClientRects || !el.getClientRects().length) return;
        list.push(el);
      });
      if (!list.length) return;
      var first = list[0], last = list[list.length - 1];
      var active = document.activeElement;
      if (e.shiftKey) {
        if (active === first || !nav.contains(active)) { e.preventDefault(); last.focus(); }
      } else if (active === last || !nav.contains(active)) {
        e.preventDefault(); first.focus();
      }
    });
  }

  /* v4.28: 浏览器会把保存的登录邮箱自动填进它认为是“用户名”的检索框
     （Chrome 会忽略 autocomplete="off"）。这里只保护检索框，不碰登录/注册的
     email/password 输入：先 readonly 阻止自动填充，聚焦时解锁；自动填充的值
     在 300/1500 ms 后清掉（URL 参数等真实值不受影响）。 */
  function installAutofillGuard() {
    // `input:not([type])` matters: a missing type attribute defaults to text in
    // the DOM but does NOT match the CSS [type="text"] selector (SRA #ttree-q).
    var SELECTOR = 'input:not([type]), input[type="search"], input[type="text"]';
    var EMAIL_RE = /^[^@\s]+@[^@\s]+\.[^@\s]+$/;
    function isEmailParam(v) {
      return EMAIL_RE.test(String(v == null ? '' : v).trim());
    }
    // Several tools serialise the live search box into ?q=; a credential that
    // Chrome autofills would then be restored on every reload even after the
    // input itself is cleared.  Strip bare-email values from the URL and keep
    // them out of any later replaceState/pushState call.
    function scrubUrlString(url) {
      try {
        var u = new URL(url, location.href);
        if (u.origin !== location.origin) return url;
        var dirty = false;
        ['q', 'query', 'search', 'virus', 'aq'].forEach(function (k) {
          if (isEmailParam(u.searchParams.get(k))) {
            u.searchParams.delete(k);
            dirty = true;
          }
        });
        return dirty ? u.pathname + u.search + u.hash : url;
      } catch (e) { return url; }
    }
    function scrubEmailParams() {
      try {
        var clean = scrubUrlString(location.href);
        if (clean !== location.href) history.replaceState(history.state, '', clean);
      } catch (e) {}
    }
    if (!window.__pvdbUrlEmailGuard) {
      window.__pvdbUrlEmailGuard = true;
      ['replaceState', 'pushState'].forEach(function (fn) {
        var orig = history[fn];
        history[fn] = function (state, title, url) {
          if (url != null) url = scrubUrlString(String(url));
          return orig.call(history, state, title, url);
        };
      });
      scrubEmailParams();
    }
    function looksLikeSearch(el) {
      if (el.type === 'search') return true;
      var hay = [el.id, el.name, el.className, el.placeholder,
                 el.getAttribute('aria-label'), el.getAttribute('title')]
        .join(' ').toLowerCase();
      if (/email|username|password|login|account|账号|邮箱|密码|用户/.test(hay)) return false;
      // Includes Chinese filter wording used by the SRA tree ("筛选/过滤") and
      // ids/classes ending in -q, otherwise Chrome fills saved emails into
      // plain text filter boxes such as #ttree-q.
      return /search|query|filter|buscar|检索|搜索|筛选|过滤|(^|[\s_-])q($|[\s_-])/.test(hay);
    }
    function protect(el) {
      if (el.dataset.pvdbAutofillGuard) return;
      el.dataset.pvdbAutofillGuard = '1';
      el.setAttribute('autocomplete', 'off');
      el.setAttribute('autocapitalize', 'off');
      el.setAttribute('autocorrect', 'off');
      el.setAttribute('spellcheck', 'false');
      // Do not lock an input the page has already autofocused (otherwise no
      // later focus event would ever unlock it).
      if (!el.hasAttribute('readonly') && document.activeElement !== el) {
        el.setAttribute('readonly', 'readonly');
        el.dataset.pvdbAutofillLocked = '1';
      }
      function unlock() {
        clearAutofill();  // catch a value that landed after the initial timers
        // Chrome can fill on focus (password manager), so re-check shortly
        // after unlocking; typed markers keep genuine input intact.
        setTimeout(clearAutofill, 150);
        setTimeout(clearAutofill, 600);
        if (el.dataset.pvdbAutofillLocked === '1') {
          el.removeAttribute('readonly');
          delete el.dataset.pvdbAutofillLocked;
        }
      }
      ['focus', 'mousedown', 'touchstart', 'keydown'].forEach(function (ev) {
        el.addEventListener(ev, unlock, { passive: true });
      });
      // Mark real user editing only; Chrome autofill may fire `input` but not
      // keydown/beforeinput, so a restored email is still cleared below.
      ['keydown', 'paste'].forEach(function (ev) {
        el.addEventListener(ev, function () { el.dataset.pvdbTyped = '1'; }, { passive: true });
      });
      el.addEventListener('beforeinput', function () {
        el.dataset.pvdbTyped = '1';
      }, { passive: true });
      function clearAutofill() {
        try {
          var v = (el.value || '').trim();
          // Chrome sometimes restores the saved account email without setting
          // :-webkit-autofill (form restore / DataTables re-render), and an
          // autofill-triggered input event can race the typed flag.  A search
          // box should never keep a bare email address.
          if (el.matches(':-webkit-autofill') || (EMAIL_RE.test(v) && !el.dataset.pvdbTyped)) {
            var hadValue = el.value !== '';
            el.value = '';
            scrubEmailParams();
            if (hadValue) {
              // Let the page's own state store see an empty search term, so it
              // also drops the value from its in-memory filter and URL.
              try { el.dispatchEvent(new Event('input', { bubbles: true })); } catch (e) {}
            }
          }
        } catch (e) {}
      }
      setTimeout(clearAutofill, 300);
      setTimeout(clearAutofill, 1500);
      setTimeout(clearAutofill, 3000);
      setTimeout(clearAutofill, 6000);
      setTimeout(clearAutofill, 12000);
      // Back/forward cache restore and tab re-focus can bring a filled value
      // back without firing input.
      window.addEventListener('pageshow', clearAutofill);
      document.addEventListener('visibilitychange', function () {
        if (!document.hidden) clearAutofill();
      });
    }
    function scan() {
      var list = document.querySelectorAll(SELECTOR);
      for (var i = 0; i < list.length; i++) {
        if (looksLikeSearch(list[i])) protect(list[i]);
      }
    }
    scan();
    setTimeout(scan, 500);
    setTimeout(scan, 2000);
    // DataTables / reference tables build their filter input after data loads;
    // protect inputs added later too (childList only — our own attribute
    // writes do not re-trigger it).
    var scanTimer = null;
    function scheduleScan() {
      if (scanTimer) return;
      scanTimer = setTimeout(function () { scanTimer = null; scan(); }, 200);
    }
    if (window.MutationObserver && document.body) {
      new MutationObserver(scheduleScan).observe(document.body, {
        childList: true, subtree: true
      });
    }
  }

  // On touch screens, reveal the active tab without moving the page vertically.
  function keepCurrentTabVisible() {
    var bar = document.querySelector('body > nav.pvdb-subnav');
    if (!bar) return;
    function reveal() {
      var item = bar.querySelector('[aria-current="page"],.active,.on');
      if (!item || bar.scrollWidth <= bar.clientWidth) return;
      var tab = item.getBoundingClientRect(), frame = bar.getBoundingClientRect();
      if (tab.left < frame.left || tab.right > frame.right) {
        bar.scrollLeft += (tab.left + tab.right - frame.left - frame.right) / 2;
      }
    }
    reveal();
    if (window.ResizeObserver) new ResizeObserver(reveal).observe(bar);
    document.addEventListener('pvdb:langchange', function() { requestAnimationFrame(reveal); });
  }

  // The two public directories share a responsive topic list and the same
  // column headers, including when phones show one table row at a time.
  function installResourceDirectory() {
    var topics = document.querySelector('.pv-resource-index details.toc');
    if (!topics) return;
    var narrow = matchMedia('(max-width: 960px)');
    function syncTopics() { topics.open = !narrow.matches; }
    narrow.addEventListener('change', syncTopics);
    syncTopics();
    topics.addEventListener('click', function (event) {
      if (narrow.matches && event.target.closest('a[href^="#"]')) topics.open = false;
    });
    // Preserve column labels when the table is read vertically on a phone.
    document.querySelectorAll('.pv-resource-index table').forEach(function (table) {
      var heads = table.querySelectorAll('tr:first-child th');
      if (!heads.length) return;
      table.classList.add('resource-list');
      table.setAttribute('role', 'table');
      table.querySelectorAll('tr').forEach(function (row) {
        row.setAttribute('role','row');
        Array.from(row.cells).forEach(function (cell, i) {
          if (cell.tagName === 'TH') { cell.scope = 'col'; cell.setAttribute('role','columnheader'); return; }
          cell.setAttribute('role','cell');
          if (i < 2 || !heads[i]) return;
          var names = (heads[i].dataset.i18n || heads[i].textContent).split('|');
          cell.dataset.en = names[0]; cell.dataset.zh = names[1] || names[0];
        });
      });
    });
  }

  function installSkipLink() {
    document.querySelectorAll('nav.pvdb-subnav a[href="/structures3d/atlas/"]').forEach(function(a){a.href='/structures3d/';});
    keepCurrentTabVisible();
    installResourceDirectory();
    // Some documents include a skip link after this script. Wait for the full DOM.
    var sk = document.querySelector('.pvdb-skip, a.skip[href^="#"], a.skip-link[href^="#"]');
    var target = (sk && sk.hash && document.getElementById(sk.hash.slice(1))) ||
      document.querySelector('main,[role="main"]') || document.getElementById('main') ||
      document.querySelector('h1, #app');
    if (!target) return;
    if (!target.id) target.id = document.getElementById('main') ? 'pvdp-content' : 'main';
    target.setAttribute('data-pvdp-content', '');
    if (!target.hasAttribute('tabindex')) target.tabIndex = -1;
    if (!sk) {
      sk = document.createElement('a');
      sk.className = 'pvdb-skip';
      sk.setAttribute('data-i18n', 'Skip to content|跳到主内容');
      sk.textContent = tr('Skip to content', '跳到主内容');
    }
    sk.href = '#' + target.id;
    document.body.insertBefore(sk, document.body.firstChild);
  }

  // Select the outer frame once, before styles load. Width belongs to a task,
  // not a generic .wrap (which can also be a dialog, embedded tool or table).
  function layoutFor(area, path) {
    if (/^(about|license|privacy|terms|citation|submit|i|virus|404)$/.test(area) || path === '/numbers.html') return 'reading';
    if (area === 'help') {
      if (path === '/help/resources.html') return 'overview';
      if (/\/(api|api-tools|parameter-wiki|output-formats|implementation)\.html$/.test(path)) return 'guide';
      return /^\/help\/?(index\.html)?$/.test(path) ? 'directory' : 'reading';
    }
    if (/^(methods|examples|history|country|evidence)$/.test(area) || path === '/compare/databases.html' ||
        /^\/relations\/(mode|host|vector)\//.test(path) || path === '/diseases/dossier.html') return 'guide';
    if (/^(globe|agent|tools|viewer|vgv-viewer|compare|taxa|relations|sequences|distribution|network|phylo|docking|variants|diseases|numbers|pamirdb|eve|viralzone|analyze)$/.test(area)) return 'workspace';
    if (area === 'structures3d' && !/^\/structures3d\/(atlas\/)?(index\.html)?$/.test(path)) return 'workspace';
    if (area === 'sra' && /\/(virus|host|runs|samples)\b/.test(path)) return 'workspace';
    if (/^\/(full|reference|explore)\/(?!index\.html$).+/.test(path)) return 'workspace';
    return 'overview';
  }

  // The portal and inner pages share one wordmark, navigation and breakpoints.
  // Keep the original GROUPS (full names, links and access flags) for the palette.
  function presentSite(nav) {
    var area = location.pathname.split('/')[1].replace(/\.html$/, '') || 'page';
    // The public /reference/ mount serves several distinct views whose
    // source files also work at their short paths in local previews.
    if (document.body.classList.contains('home')) area = 'home';
    if (area === 'reference') {
      var view = location.pathname.split('/')[2] || '';
      if (view === 'phylo' || view === 'globe') area = view;
      if (view === 'sequences.html') area = 'sequences';
    }
    document.documentElement.setAttribute('data-pvdp-view', area);
    document.documentElement.setAttribute('data-pvdp-layout', layoutFor(area, location.pathname));
    var sheet = document.createElement('link');
    sheet.id = 'pvdp-interior';
    sheet.rel = 'stylesheet';
    sheet.href = '/lib/pvdp-interior.css?v=fb6b5fed4652';
    document.head.appendChild(sheet);

    var logo = nav.querySelector('a.brand');
    logo.setAttribute('aria-label', 'PVDP');
    logo.setAttribute('data-i18n-title', 'Plant Virus Database Platform|植物病毒数据库平台');
    var labels = {
      'Sequences & Structures': ['Sequences', 'M3 6a9 3 0 1 0 18 0a9 3 0 1 0-18 0M3 6v12a9 3 0 0 0 18 0V6M3 12a9 3 0 0 0 18 0'],
      'Viruses & Knowledge': ['Knowledge', 'M12 6Q7 3 2 5v14q5-2 10 1q5-3 10-1V5q-5-2-10 1V20'],
      'Diseases & Control': ['Diseases', 'M12 22Q3 18 3 10V5l9-3 9 3v5q0 8-9 12M8 12l3 3 5-6'],
      'Identification & Analysis': ['Analysis', 'M3 3v18h18M8 16v-5m5 5V5m5 11V8'],
      'Data & Support': ['Resources', 'M3 12a9 9 0 1 0 18 0a9 9 0 1 0-18 0M9 9a3 3 0 1 1 4 3l-1 1v1m0 3v.2']
    };
    nav.querySelectorAll('.grp:not(.admin-grp) > .grp-btn').forEach(function (btn) {
      var text = btn.querySelector('[data-i18n]');
      if (!text) return;
      var pair = text.getAttribute('data-i18n').split('|');
      var label = labels[pair[0]];
      if (!label) return;
      btn.setAttribute('data-i18n-title', pair.join('|'));
      btn.title = tr(pair[0], pair[1]);
      text.setAttribute('data-i18n', label[0] + '|' + pair[1]);
      text.textContent = tr(label[0], pair[1]);
      btn.insertAdjacentHTML('afterbegin', '<svg aria-hidden="true" class="pvdp-symbol" width="19" height="19" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="' + label[1] + '"/></svg>');
    });
    // With both scripts in the head, a deferred i18n script can run before
    // DOMContentLoaded. Move its real button rather than creating a second one.
    var language = document.getElementById('pvdb-lang-btn');
    var slot = nav.querySelector('#pvdb-lang-slot');
    if (language && slot && !nav.contains(language)) {
      language.removeAttribute('style');
      language.classList.add('pvdb-lang-inline');
      slot.appendChild(language);
    }
    nav.setAttribute('data-i18n-aria', 'Primary navigation|主导航');
    nav.setAttribute('aria-label', tr('Primary navigation', '主导航'));

    // Cross-listed guides and route aliases need one active group. No menu
    // links, permission classes or account actions are added or removed here.
    var groups = nav.querySelectorAll('.grp:not(.admin-grp)');
    var sectionMap = {
      'reference_index': 'Sequences', 'sequences': 'Sequences',
      'virus': 'Knowledge', 'virus360': 'Knowledge', 'phylo': 'Knowledge', 'globe': 'Knowledge',
      'network': 'Diseases',
      'photos': 'Diseases', 'vector': 'Diseases', 'country': 'Diseases',
      'tools': 'Analysis', 'local-workbench': 'Analysis',
      'help': 'Resources', 'about': 'Resources', 'license': 'Resources',
      'compare': 'Resources', 'methods': 'Resources', 'history': 'Resources',
      'api-demo': 'Resources', 'examples': 'Resources'
    };
    var preferred = sectionMap[area];
    var selected = preferred && Array.prototype.find.call(groups, function (group) {
      var label = group.querySelector('.grp-btn [data-i18n]');
      return label && label.getAttribute('data-i18n').split('|')[0] === preferred;
    });
    if (!selected) selected = nav.querySelector('.grp.on:not(.admin-grp)');
    if (selected) groups.forEach(function (group) {
      group.classList.toggle('on', group === selected);
    });
    if(area==='agent') groups.forEach(function(g){g.classList.remove('on');});
    var search = nav.querySelector('#pvdb-search-trigger');
    if (!search) return;
    search.setAttribute('data-i18n-aria', 'Search (Ctrl+K)|搜索 (Ctrl+K)');
    search.setAttribute('data-i18n-title', 'Search (Ctrl+K)|搜索 (Ctrl+K)');
    search.title = tr('Search (Ctrl+K)', '搜索 (Ctrl+K)');
  }

  function installSectionRail(nav) {
    if (window.top !== window.self || document.getElementById('pv-analysis-rail')) return;
    var group=GROUPS.find(function(g){return g.t==='Identification & Analysis';});
    if (!group) return;
    var categories=[], selected, match;
    function path(href) {return href.split('#')[0].replace(/index\.html$/, '').replace(/\/$/,'');}
    var current=path(location.pathname);
    group.items.forEach(function(item){
      if(item.sec){categories.push({label:item,items:[]});return;}
      if(!categories.length || item.admin)return;
      var category=categories[categories.length-1];category.items.push(item);
      [item].concat(item.sub||[]).forEach(function(child){
        if(!child.admin && path(child.h)===current && (!match || (location.hash && child.h===location.pathname+location.hash))){
          match=child;selected=category;
        }
      });
    });
    var workbench=group.items.find(function(item){return item.h==='/analyze/';});
    if(workbench && current===path(workbench.h)) match=workbench;
    if(!match)return;
    var root=document.documentElement, body=document.body;
    var rail=document.createElement('aside'), trigger=document.createElement('button');
    rail.id='pv-analysis-rail';rail.setAttribute('aria-labelledby','pv-rail-title');
    trigger.id='pv-rail-open';trigger.type='button';trigger.setAttribute('aria-controls',rail.id);
    function label(pair){var a=pair.split('|');return '<span data-i18n="'+esc(pair)+'">'+esc(tr(a[0],a[1]))+'</span>';}
    function link(it){return '<a href="'+esc(it.h)+'"'+(match===it?' aria-current="page"':'')+'>'+label(it.i)+'</a>';}
    trigger.innerHTML='<span aria-hidden="true">☰</span>'+label('Tools|工具');
    rail.innerHTML='<div class="pa-heading"><strong id="pv-rail-title">'+label('Analysis|分析工具')+'</strong><button type="button" aria-label="Close sidebar" data-i18n-aria="Close sidebar|收起侧栏">‹</button></div>'+
      (workbench?'<div class="pa-base">'+link(workbench)+'</div>':'')+categories.map(function(cat){
      return '<details'+(cat===selected?' open':'')+'><summary>'+label(cat.label.i)+'</summary>'+cat.items.map(function(item){
        var children=(item.sub||[]).filter(function(sub){return !sub.admin && sub.h!==item.h;});
        var sub=children.length?'<details class="pa-more"'+(children.includes(match)?' open':'')+'><summary aria-label="'+esc(item.t)+'" data-i18n-aria="'+esc(item.i)+'"><span aria-hidden="true">›</span></summary>'+children.map(link).join('')+'</details>':'';
        return '<div class="pa-item'+(sub?' pa-parent':'')+'">'+link(item)+sub+'</div>';
      }).join('')+'</details>';
    }).join('');
    body.classList.add('pv-with-analysis');
    nav.after(trigger,rail);
    var wide=matchMedia(match===workbench?'(min-width: 1200px)':'(min-width: 1366px)'), close=rail.querySelector('button');
    function setVisible(open,focus){
      rail.hidden=!open;trigger.hidden=open;
      trigger.setAttribute('aria-expanded',String(open));
      body.classList.toggle('pv-rail-space',open && wide.matches);
      if(focus)(open?close:trigger.offsetWidth?trigger:nav.querySelector('.nav-toggle')).focus({preventScroll:true});
    }
    function reset(){
      var collapsed=false;
      try{collapsed=localStorage.getItem('pvdp.sidebar')==='closed';}catch(_){}
      setVisible(wide.matches && !collapsed,false);
    }
    function toggle(open){
      if(wide.matches)try{localStorage.setItem('pvdp.sidebar',open?'open':'closed');}catch(_){}
      setVisible(open,true);
    }
    function size(){if(!nav.classList.contains('mopen'))root.style.setProperty('--pv-rail-top',Math.ceil(nav.getBoundingClientRect().height)+'px');}
    close.onclick=function(){toggle(false);};trigger.onclick=function(){toggle(true);};
    document.addEventListener('keydown',function(e){
      if(e.key==='Escape' && !rail.hidden && (rail.contains(e.target)|| !wide.matches))toggle(false);
    });
    document.addEventListener('pointerdown',function(e){
      if(!wide.matches && !rail.hidden && !rail.contains(e.target) && !trigger.contains(e.target))setVisible(false,false);
    });
    if(window.ResizeObserver)new ResizeObserver(size).observe(nav);
    wide.addEventListener('change',reset);size();reset();
  }

  // Consolidate old PNG, inline and app-specific icons on shared-nav pages.
  function installBrandIcons() {
    function setIcon(rel, href, type, sizes) {
      var links = document.head.querySelectorAll('link[rel~="' + rel + '"]');
      var link = links[0] || document.createElement('link');
      for (var i = 1; i < links.length; i++) links[i].remove();
      link.rel = rel;
      link.type = type;
      link.setAttribute('sizes', sizes);
      link.removeAttribute('media');
      if (link.getAttribute('href') !== href) link.href = href;
      if (!link.parentNode) document.head.appendChild(link);
    }
    setIcon('icon', '/favicon.svg?v=08d1', 'image/svg+xml', 'any');
    setIcon('apple-touch-icon', '/apple-touch-icon.png?v=08d1', 'image/png', '180x180');
  }
  installBrandIcons();
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', installBrandIcons, { once: true });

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
    style.textContent = CSS + "\n#pvdb-nav>a.brand:has(>.pvdp-mark),body.home #pvdb-nav>a.brand:has(>.pvdp-mark){display:inline-flex;flex-direction:row;align-items:center;gap:7px;white-space:nowrap;line-height:1}\n#pvdb-nav>a.brand>.pvdp-mark{width:1.27em;height:1.27em;max-width:none;flex:none;object-fit:contain}\n#pvdb-nav>a.brand>.pvdp-word{display:block;color:#102f4a;font:700 1em/.98 Georgia,\"Times New Roman\",serif;letter-spacing:-.035em}\n#pvdb-nav>a.brand>.pvdp-word small{display:none;font:normal 11px/1.15 Georgia,serif;letter-spacing:0;color:inherit;margin-top:3px}\n@media(min-width:1680px){#pvdb-nav>a.brand>.pvdp-word small{display:block}#pvdb-nav>a.brand>.pvdp-mark{width:1.45em;height:1.45em}}\n@media(max-width:620px){#pvdb-nav>a.brand>.pvdp-mark{width:25px;height:25px}}\n" + [
      "body.pv-with-analysis{margin:0}body.pv-rail-space{--pa-width:clamp(240px,17.4vw,272px);padding-left:var(--pa-width)!important;box-sizing:border-box}",
      "body.pv-rail-space>#pvdb-nav{margin-left:calc(-1 * var(--pa-width))!important;width:calc(100% + var(--pa-width))!important;max-width:none!important}",
      "#pv-analysis-rail,#pv-rail-open{position:fixed;top:var(--pv-rail-top,76px);left:0;z-index:9900;box-sizing:border-box;color:#203f58;background:#fff;font:14px/1.45 system-ui,sans-serif;text-align:left;letter-spacing:normal}",
      "#pv-analysis-rail[hidden],#pv-rail-open[hidden]{display:none!important}",
      "#pv-analysis-rail{width:var(--pa-width,min(288px,86vw));bottom:0;border-right:1px solid #dce7ee;padding:10px 12px 30px;overflow:auto;overscroll-behavior:contain;scrollbar-width:thin}",
      "#pv-analysis-rail *{box-sizing:border-box}",
      "#pv-analysis-rail .pa-heading{display:flex;align-items:center;justify-content:space-between;padding:4px 7px 13px 10px;font-size:18px}",
      "#pv-analysis-rail button,#pv-rail-open{border:1px solid #d7e5ea;cursor:pointer;border-radius:9px;background:#f3faf9;color:#006e66}",
      "#pv-analysis-rail button{font:23px/1 system-ui;width:32px;height:32px;padding:0}",
      "#pv-rail-open{top:45vh;writing-mode:vertical-rl;padding:10px 5px;box-shadow:0 2px 9px #1239571a;display:flex;gap:6px;align-items:center;border-radius:0 9px 9px 0;font-weight:600}",
      "#pv-analysis-rail details{margin:0;padding:0;border:0;border-radius:0;background:none;box-shadow:none}",
      "#pv-analysis-rail>details,#pv-analysis-rail .pa-base{border-top:1px solid #e4edf2;padding:7px 0}",
      "#pv-analysis-rail summary{cursor:pointer;list-style:none;display:flex;justify-content:space-between;align-items:center;gap:8px;color:#254861;font-size:14px;font-weight:650;background:transparent;margin:0;padding:12px 8px}",
      "#pv-analysis-rail summary::-webkit-details-marker{display:none}",
      "#pv-analysis-rail>details>summary:after{content:'›';font-size:19px;line-height:1;color:#477085}",
      "#pv-analysis-rail>details[open]>summary:after{transform:rotate(90deg)}",
      "#pv-analysis-rail>details[open]>summary{color:#00756b}",
      "#pv-analysis-rail .pa-item{position:relative;margin:2px 0}",
      "#pv-analysis-rail a{display:block;text-decoration:none;color:#36536b;padding:10px 8px 10px 16px;font-size:14px;border-radius:8px;overflow-wrap:anywhere}",
      "#pv-analysis-rail .pa-parent>a{margin-right:32px}",
      "#pv-analysis-rail a:hover,#pv-analysis-rail summary:hover{background:#f0f7fa;border-radius:8px}",
      "#pv-analysis-rail a[aria-current]{color:#006960;background:#dff4f0;font-weight:650;box-shadow:inset 3px 0 #00877b}",
      "#pv-analysis-rail .pa-more summary{position:absolute;right:0;top:0;height:38px;width:32px;justify-content:center;padding:0;font-size:17px}",
      "#pv-analysis-rail .pa-more[open] summary span{transform:rotate(90deg)}",
      "#pv-analysis-rail .pa-more a{font-size:13px;margin-left:16px;padding:8px 12px}",
      "#pv-analysis-rail :focus-visible,#pv-rail-open:focus-visible{outline:2px solid #00766d;outline-offset:-2px}",
      "@media(max-width:1365px){#pv-analysis-rail{box-shadow:10px 0 32px #1239571c}}",
      "@media print{#pv-analysis-rail,#pv-rail-open{display:none!important}body.pv-rail-space{--pa-width:0px;padding-left:0!important}}",

      "#pvdb-nav .grp>.menu.am-menu{width:606px;max-width:calc(100vw - 24px);padding:0;gap:0;background:#fff;color:#183d56;border:1px solid #dbe6ee;box-shadow:0 14px 36px #12395221;border-radius:14px;overscroll-behavior:contain}",
      "#pvdb-nav .am-grid{display:grid;grid-template-columns:296px minmax(0,1fr);grid-template-rows:repeat(var(--am-count),max-content) 1fr;align-items:start;flex:none;padding:10px;--am-height:44px;--am-gap:4px;background:linear-gradient(to right,#f5f9fc 305px,#e0e9ef 305px 306px,#fff 306px)}",
      "#pvdb-nav .am-menu [hidden]{display:none!important}",
      "#pvdb-nav .am-category,#pvdb-nav .am-more{border:0;background:transparent;color:#254660;cursor:pointer;font:600 15px/1.42 system-ui,sans-serif;display:flex;align-items:center;justify-content:space-between;gap:10px;text-align:left;border-radius:9px}",
      "#pvdb-nav .am-choice{grid-column:1;grid-row:var(--row);margin:0 10px var(--am-gap) 0;min-height:var(--am-height);display:flex;align-items:stretch;border-radius:9px}#pvdb-nav .am-choice:has([aria-expanded=true]){background:#def3ee;color:#006c62}#pvdb-nav .am-menu .am-choice a.am-destination{flex:1;min-width:0;display:flex;align-items:center;font:600 15px/1.42 system-ui,sans-serif;white-space:normal;padding:8px 4px 8px 12px;color:inherit}#pvdb-nav .am-choice a.am-destination:hover{text-decoration:underline;text-underline-offset:4px}#pvdb-nav .am-choice .am-category{width:40px;padding:0;justify-content:center;flex:none}#pvdb-nav .am-choice .am-category:hover{background:#cbeae6}",
      "#pvdb-nav .am-grid .am-choice:not(:has([aria-expanded=true])):is(:hover,:focus-within){background:#e6f5f2}#pvdb-nav .am-grid .am-choice>a.am-destination{background:transparent}#pvdb-nav .am-menu .am-choice .am-category span,#pvdb-nav .am-menu .am-more span{display:grid;place-items:center;width:18px;height:18px;font-size:0}#pvdb-nav .am-menu :is(.am-category,.am-more) span:before{content:'';display:block;width:7px;height:7px;border:solid currentColor;border-width:2px 2px 0 0;transform:rotate(45deg)}",
      "#pvdb-nav .am-category span:last-child{font:23px/1 system-ui;color:#507284}",
      "#pvdb-nav .am-more:hover{color:#006c62;background:#def3ee}",
      "#pvdb-nav .am-panel{grid-column:2;grid-row:1/-1;padding-left:10px;min-width:0;display:flex;flex-direction:column;gap:var(--am-gap)}",
      "#pvdb-nav .am-menu a{padding:10px 12px;min-height:42px;white-space:normal;overflow-wrap:anywhere;line-height:1.35;font-size:15px;color:#24445c;text-align:left}",
      "#pvdb-nav .am-menu .am-panel>a,#pvdb-nav .am-menu .am-row>a{display:flex;align-items:center;min-height:var(--am-height);padding:8px 12px;font:400 15px/1.42 system-ui,sans-serif;border-radius:9px}#pvdb-nav .am-row{display:flex;align-items:center}#pvdb-nav .am-row>a{min-width:0;flex:1}",
      "#pvdb-nav .am-menu button:focus-visible{outline:2px solid #057575;outline-offset:-2px}",
      "#pvdb-nav .am-more{justify-content:center;width:40px;height:var(--am-height);flex:none;padding:0;font-size:20px}",
      "#pvdb-nav .am-more[aria-expanded=true] span{transform:rotate(90deg)}",
      "#pvdb-nav .am-children{border-left:2px solid #b5dbd5;margin:2px 6px 6px 14px;padding-left:5px}",
      "#pvdb-nav .am-children a{font-size:14px;min-height:36px;padding:8px;color:#446379}",
      "#pvdb-nav .am-row:has(.am-more[aria-expanded=true]),#pvdb-nav .am-row:has(.am-more[aria-expanded=true])>a{background:#def3ee;color:#006c62;border-radius:9px}",
      "@media(min-width:1200px){",
      "#pvdb-nav .grp>.menu.am-menu{left:var(--am-left,0)}",
      "#pvdb-nav .grp>.menu.am-menu:has(.am-panel:not([hidden]) .am-children:not([hidden])){width:906px}",
      "#pvdb-nav .am-grid{position:relative;grid-template-columns:296px 288px}",
      "#pvdb-nav .am-panel .am-more[aria-expanded=true] span{transform:none;color:#006c62}",
      "#pvdb-nav .am-panel .am-children{position:absolute;inset:0 0 0 604px;display:flex;flex-direction:column;gap:var(--am-gap);margin:0;padding:10px;border-left:1px solid #e0e9ef;overflow-y:auto;overscroll-behavior:contain;scrollbar-width:thin}",
      "#pvdb-nav .am-panel .am-children a{flex:none;min-height:var(--am-height);padding:8px 12px;color:#24445c;font:400 15px/1.42 system-ui,sans-serif}",
      "#pvdb-nav .am-panel .am-children a:is(:hover,:focus-visible,.on){background:#def3ee;color:#006c62}",
      "}",
      "#pvdb-nav .am-head{border-bottom:1px solid #dfebef;padding:5px 12px;flex:none}",
      "#pvdb-nav .am-head>.am-tool>.am-row>a{color:#006d65;font-size:15px;font-weight:650}#pvdb-nav .am-more span{font:23px/1 system-ui;color:#507284}",
      "@media(max-width:1199px){#pvdb-nav.mopen .grp>.am-menu{width:100%;max-width:100%;max-height:none;overflow:visible;background:white}#pvdb-nav .am-grid{display:block;padding:5px;background:white}#pvdb-nav .am-choice{width:100%;margin:0;min-height:var(--am-height)}#pvdb-nav .am-category[aria-expanded=true] span:last-child{transform:rotate(90deg)}#pvdb-nav .am-panel{padding:4px 0 6px 10px}#pvdb-nav.mopen .am-menu a{color:#234962;padding:9px 10px;white-space:normal}#pvdb-nav .am-more{width:42px;height:42px}}",

      "@media(min-width:1200px) and (max-width:1340px){html body #pvdb-nav:not(.mopen) .grp>.grp-btn{padding-inline:4px!important}html body #pvdb-nav:not(.mopen)>.brand{font-size:26px!important}html body #pvdb-nav:not(.mopen)>.brand svg{width:35px;height:35px}html body #pvdb-nav:not(.mopen) .acct-my{display:none!important}}",
      "#pvdb-nav a.pv-main{display:inline-flex;align-items:center;justify-content:center;flex:none;gap:6px;background:transparent;color:#24465c;font:600 16px/1.3 system-ui,sans-serif;min-height:40px;text-decoration:none;padding:0 10px;border-radius:10px;white-space:nowrap}",
      "#pvdb-nav a.pv-main svg{width:18px;height:18px;color:#008579}",
      "#pvdb-nav a.pv-main:is(:hover,:focus-visible,[aria-current]),#pvdb-nav a.pv-agent{color:#006c62;background:#e6f6f2}",
      "#pvdb-nav a.pv-agent:is(:hover,[aria-current]){box-shadow:inset 0 0 0 1px #54b9a9}",
      "#pvdb-nav #pvdb-search-trigger{display:inline-flex!important;align-items:center;justify-content:center;flex:none;min-width:38px;height:38px;padding:0 9px!important;border-radius:10px;border:1px solid #dbe7ed;background:#f6f9fb!important;color:#19465b!important;cursor:pointer}",
      "#pvdb-nav #pvdb-search-trigger span{display:none}#pvdb-nav #pvdb-search-trigger svg{width:18px;height:18px;color:#007c73}",
      "#pvdb-nav #pvdb-search-trigger kbd{color:#345368;font-size:12px;margin-left:5px}",
      "#pvdb-nav .pvdb-acct-pop{max-height:min(72vh,560px);overflow:auto;overscroll-behavior:contain}",
      "#pvdb-nav .pv-admin-menu{border-block:1px solid #dce8ee;margin:5px 0;padding:4px 0}",
      "#pvdb-nav .pv-admin-menu>summary{font-size:14px;color:#006960;font-weight:650;cursor:pointer;padding:8px}",
      "@media(min-width:1200px){html body #pvdb-nav:not(.mopen){padding-inline:clamp(16px,2vw,56px);gap:clamp(4px,.65vw,16px);flex-wrap:nowrap}#pvdb-nav>.brand{margin-right:auto!important}#pvdb-nav .acct-mail{max-width:100px;overflow:hidden;text-overflow:ellipsis}}",
      "@media(max-width:1599px){#pvdb-nav #pvdb-search-trigger kbd{display:none!important}#pvdb-nav .acct-reg{display:none!important}}",
      "@media(min-width:1200px) and (max-width:1440px){html body #pvdb-nav:not(.mopen){padding-inline:15px;gap:5px}html body #pvdb-nav:not(.mopen) .grp>.grp-btn,html body #pvdb-nav a.pv-main{padding-inline:7px;font-size:14px;gap:5px}html body #pvdb-nav .acct-mail{max-width:66px}#pvdb-nav .badge{display:none}}",
      "@media(max-width:1199px){#pvdb-nav:not(.mopen) a.pv-home{display:none!important}#pvdb-nav:not(.mopen) a.pv-agent{margin-left:auto;min-height:36px;font-size:14px}#pvdb-nav.mopen a.pv-main{background:#e6f6f2;color:#075c59}#pvdb-nav:not(.mopen) #pvdb-account-slot{margin-left:0}}",
      "@media(max-width:580px){html body #pvdb-nav:not(.mopen){padding-inline:6px;gap:4px}#pvdb-nav:not(.mopen) a.pv-agent{padding-inline:7px}#pvdb-nav:not(.mopen) #pvdb-account-slot{display:none!important}#pvdb-nav.mopen .pvdb-acct-pop{position:static;max-width:85vw}#pvdb-nav:not(.mopen) a.pv-agent svg{display:none}}",
      "@media(max-width:370px){#pvdb-nav:not(.mopen) a.pv-agent{font-size:12px;padding-inline:4px}#pvdb-nav:not(.mopen) #pvdb-search-trigger{padding:0!important;min-width:30px;width:30px}html body #pvdb-nav:not(.mopen)>.brand{font-size:18px!important;gap:3px}html body #pvdb-nav:not(.mopen)>.brand svg{width:25px;height:25px}}"
    ].join('\n');
    style.textContent += '#pvdb-nav .grp>.menu>a.pv-overview{display:flex;align-items:center;justify-content:flex-start!important;gap:9px;color:#006e65;font-weight:700;border-bottom:1px solid #d9e7ed;border-radius:7px 7px 0 0;padding:11px 13px;margin-bottom:5px}#pvdb-nav .menu.am-menu>a.pv-overview{margin:5px 8px 0}#pvdb-nav .menu>a.pv-overview:is(:hover,:focus-visible,[aria-current]){background:#e2f4f0}';
    document.head.appendChild(style);

    var holder = document.createElement('div');
    holder.innerHTML = buildHtml(override || detectActive());
    var nav = holder.firstChild;
    presentSite(nav);
    document.body.insertBefore(nav, document.body.firstChild);
    injectPrintCSS();
    bindMenus(nav);
    installMobileToggle(nav);
    installSectionRail(nav);
    initAccount();
    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', installSkipLink, {once:true});
    else installSkipLink();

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
    b.title = txt;
    b.style.display = '';
  }

  /* 2026-12-05: platform SSO — the account service signs the pvdb_sso cookie;
     this slot only reflects login state, it never blocks guest use.
     v2: one account menu (My jobs / password / admin console / sign out)
     instead of separate Sign in and mode pills. */
  function initAccount() {
    if (!document.getElementById('pvdb-account-slot')) return;
    var current = null;

    function guestHtml() {
      /* Return to the page the visitor was reading after signing in, instead
         of dumping everyone on the bare /account/ console. */
      var next = encodeURIComponent(location.pathname + location.search);
      return '<a href="/account/login?next=' + next +
        '" title="' + esc(tr('Some features require sign-in or administrator access.', '部分功能需登录或具备管理员权限。')) + '">' +
        esc(tr('Sign in', '登录')) + '<span class="acct-reg">' +
        esc(tr(' / Register', ' / 注册')) + '</span></a>';
    }

    function userHtml(d) {
      var email = esc(d.email || '');
      var admin = !!(d.is_admin || d.role === 'admin');
      var initial = admin ? 'A' : 'U';  // role avatar, not the email's first digit
      var prev = document.getElementById('pvdbAcct');
      var open = !!(prev && prev.open);
      return '<details class="pvdb-acct" id="pvdbAcct"' + (open ? ' open' : '') + '>' +
        '<summary title="' + esc(tr('Account menu', '账号菜单')) + '">' +
          '<span class="acct-avatar" aria-hidden="true">' + initial + '</span>' +
          '<span class="acct-mail">' + email + '</span>' +
          '<span class="acct-my">' + esc(tr('Account', '账号')) + '</span>' +
          '<span class="acct-caret" aria-hidden="true">▼</span>' +
        '</summary>' +
        '<div class="pvdb-acct-pop">' +
          '<div class="pvdb-acct-who"><b>' + email + '</b><span>' +
            esc(admin ? tr('Administrator', '管理员') : tr('User', '用户')) + '</span></div>' +
          '<a href="/account/">' + esc(tr('My jobs', '我的任务')) + '</a>' +
          '<a href="/task-center/">' + esc(tr('Task Center', '任务中心')) + '</a>' +
          '<a href="/account/password">' + esc(tr('Change password', '修改密码')) + '</a>' +
          (admin ? '<details class="pv-admin-menu"><summary>'+esc(tr('Administration','管理中心'))+'</summary>' +
            '<a href="/admin/">'+esc(tr('Admin console','管理后台'))+'</a>' +
            ADMIN_GROUP.items.filter(function(it){return it.h!=='/task-center/';}).map(function(it){
              var names=it.i.split('|');return '<a href="'+esc(it.h)+'">'+esc(tr(names[0],names[1]))+'</a>';
            }).join('')+'</details>' : '') +
          '<button type="button" id="pvdb-sso-logout" class="acct-danger">' +
            esc(tr('Sign out', '退出登录')) + '</button>' +
        '</div>' +
      '</details>';
    }

    function render() {
      var slot = document.getElementById('pvdb-account-slot');
      if (!slot) return;
      slot.innerHTML = current ? userHtml(current) : guestHtml();
    }

    document.addEventListener('keydown',function(e){
      var box=document.getElementById('pvdbAcct');
      if(e.key==='Escape' && box && box.open){
        box.open=false;box.querySelector('summary').focus();e.preventDefault();
      }
    });
    /* one delegated handler survives every re-render */
    document.addEventListener('click', function (e) {
      var box = document.getElementById('pvdbAcct');
      if (!box) return;
      var logout = e.target && e.target.closest ? e.target.closest('#pvdb-sso-logout') : null;
      if (logout && box.contains(logout)) {
        fetch('/account/logout', { method: 'POST', credentials: 'same-origin' })
          .then(function () { location.reload(); });
        return;
      }
      if (box.open && !box.contains(e.target)) box.removeAttribute('open');
    });

    /* 语言切换后重绘，菜单只保留当前语言 */
    document.addEventListener('pvdb:langchange', render);

    fetch('/account/whoami', { cache: 'no-store', credentials: 'same-origin' })
      .then(function (r) { if (!r.ok) throw new Error('no auth'); return r.json(); })
      .then(function (d) {
        current = d.logged_in ? d : null;
        render();
      })
      .catch(function () { current = null; render(); });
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
      '.hero,.topbar,.page-head,.subtitle{background:none!important;color:#000!important}' +
      'td button{display:inline!important}' +
      'table{min-width:0!important}' +
      '}';
    document.head.appendChild(st);
  }

  function appendLegalToExistingFooter(f) {
    // 已有自定义页脚的页面（help/工具页等）补上 Privacy / Terms 入口，不重复注入整条页脚
    if (!f || f.querySelector('a[href="/privacy.html"]')) return;
    try {
      var s = document.createElement('span');
      s.className = 'pvdb-footer-legal';
      s.style.cssText = 'display:inline-block;margin-left:8px;font-size:11px;opacity:.85;white-space:nowrap';
      s.innerHTML = ' · <a href="/privacy.html" data-i18n="Privacy|隐私政策">Privacy</a>'
        + ' · <a href="/terms.html" data-i18n="Terms|使用条款">Terms</a>';
      f.appendChild(s);
    } catch (e) {}
  }

  function injectFooter() {
    if (document.querySelector('.pvdb-site-footer')) return;
    // 页面任何层级已有自己的页脚（<footer> / .footer）则不重复注入，只补法务链接
    var existing = document.querySelector('footer, .footer');
    if (existing) { appendLegalToExistingFooter(existing); return; }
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
    var l1 = 'PVDP'
      + (v ? ' · <span data-i18n="Pipeline build|构建日期">Pipeline build</span> ' + esc(v) : '')
      + ' · <a href="/license.html" data-i18n="Licenses by source|各来源许可">Licenses by source</a>'
      + ' · <a href="/help/api.html" data-i18n="API / MCP / Skills|API / MCP / 智能体技能">API / MCP / Skills</a>'
      + ' · <a href="/compare/databases.html" data-i18n="Comparison|对比">Comparison</a>'
      + ' · <a href="/citation.html" data-i18n="Cite|引用">Cite</a>'
      + ' · <a href="/about.html" data-i18n="About|关于">About</a>'
      + ' · <a href="/privacy.html" data-i18n="Privacy|隐私政策">Privacy</a>'
      + ' · <a href="/terms.html" data-i18n="Terms|使用条款">Terms</a>'
      + ' · <a href="https://github.com/zhangwenda0518/pvdp" target="_blank" rel="noopener">GitHub</a>';
    var cite = '<span data-i18n="Cite website|引用网站">Cite website</span>: Plant Virus Database Platform (PVDP)'
      + (base ? ', ' + esc(base) + '/' : '')
      + ' · <span data-i18n="Accessed|访问日期">Accessed</span> ' + today + '.';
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

  window.PVDB_nav = { setBadge: setBadge, GROUPS: GROUPS, FLAT: FLAT, ADMIN_GROUP: ADMIN_GROUP };

  /* v4.32: 加载管理员角色控制器（页面已自带则直接复用） */
  function ensureMode() {
    if (window.PVDB_mode) return;
    var s = document.createElement('script');
    s.src = '/lib/mode.js?v=6';
    s.async = true;
    document.head.appendChild(s);
  }

  /* ---- v4.22: command palette loader (lazy, one script tag) ---- */
  function ensurePalette() {
    if (window.PVDB_palette) return Promise.resolve(window.PVDB_palette);
    return new Promise(function (resolve) {
      var s = document.createElement('script');
      s.src = '/lib/command-palette.js?v=20261218pc';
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
      if (!e.defaultPrevented && !e.repeat && !e.isComposing && (e.ctrlKey || e.metaKey) && (e.key === 'k' || e.key === 'K')) {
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
    s.src = '/i18n.js?v=9';
    s.onload = function () { if (window.PVDB_i18n && PVDB_i18n.init) PVDB_i18n.init(); };
    document.head.appendChild(s);
  }

  /* ---- 2026-12-06: 全站 AI 助手自动挂载 ----
     只要页面用了统一导航，就自动补全站悬浮助手（与页脚/i18n 同策略）。
     页面已显式引入 /lib/ai-assistant.js 时不重复；助手自身也有幂等守卫。
     iframe 内不挂，避免 /structures3d/ 一类内嵌页出现双层浮钮。 */
  function assistantContext() {
    var p = location.pathname;
    if (p.indexOf('/reference') === 0) return 'reference_db';
    if (p.indexOf('/explorer') === 0) return 'explorer';
    if (p.indexOf('/primers') === 0) return 'primers';
    if (p.indexOf('/knowledge') === 0) return 'knowledge';
    if (p.indexOf('/literature') === 0 || p.indexOf('/litmin') === 0) return 'literature';
    if (p.indexOf('/identify') === 0 || p.indexOf('/metabuli') === 0) return 'identify';
    if (p.indexOf('/relations') === 0 || p.indexOf('/network') === 0 || p.indexOf('/vector') === 0) return 'vector';
    if (p.indexOf('/onekp') === 0) return 'onekp';
    if (p.indexOf('/pamirdb') === 0 || p.indexOf('/mirna') === 0) return 'pamirdb';
    if (p.indexOf('/structures3d') === 0 || p.indexOf('/uniprot3d') === 0) return 'structures';
    if (p.indexOf('/fold') === 0) return 'fold';
    return 'hub';
  }

  function ensureAssistant() {
    if (window.__pvAssistantLoaded) return;
    try { if (window.self !== window.top) return; } catch (e) { return; }
    if (location.pathname.startsWith('/agent/')) return;
    if (document.querySelector('script[src*="/lib/ai-assistant"]')) return;
    var s = document.createElement('script');
    s.src = '/lib/ai-assistant.js?v=71d487672b79';
    s.defer = true;
    s.setAttribute('data-context', assistantContext());
    document.head.appendChild(s);
  }

  /* ---- 2026-12-17: contextual tool help (scoped to tool docs/parameters) ----
     Loaded only on analysis/tool pages so the floating launcher does not
     clutter data-browsing pages. The assistant module itself is idempotent
     and answers from /data/analysis_tools.json (no model call). */
  function isToolPage() {
    var p = location.pathname;
    var routes = ['/analyze', '/taxablast', '/tools/evolution', '/identify', '/orfann',
      '/tools/sdt', '/tools/phylo', '/tools/wasm-consensus', '/primers', '/tools/walrus'];
    for (var i = 0; i < routes.length; i++) {
      if (p === routes[i] || p.indexOf(routes[i] + '/') === 0) return true;
    }
    return false;
  }

  function ensureToolHelp() {
    if (window.PVDB_help) return;
    try { if (window.self !== window.top) return; } catch (e) { return; }
    if (document.querySelector('script[src*="/lib/help-assistant"]')) return;
    if (!isToolPage()) return;
    var s = document.createElement('script');
    s.src = '/lib/help-assistant.js?v=1';
    s.defer = true;
    document.head.appendChild(s);
  }

  /* ---- 2026-12-18: site-wide task companion (resident tasks + toasts) ----
     Loaded on every non-iframe page; localStorage-backed, polls
     /task-center/api/jobs. Pages that already include /lib/tasks.js are
     detected so the script is never loaded twice. */
  function ensureTasks() {
    if (window.PVDB_tasks) return;
    try { if (window.self !== window.top) return; } catch (e) { return; }
    if (document.querySelector('script[src*="/lib/tasks.js"]')) return;
    var s = document.createElement('script');
    s.src = '/lib/tasks.js?v=562d02a46486';
    s.defer = true;
    document.head.appendChild(s);
  }

  function earlyInject() {
    if (!document.body || document.getElementById('pvdb-nav')) return;
    inject();
    installAutofillGuard();
  }

  if (document.readyState === 'loading') {
    // 同步注入：保证 i18n.js / 其它脚本在 DOMContentLoaded 时能看到导航
    document.addEventListener('DOMContentLoaded', function () {
      inject(); injectFooter(); ensureI18n(); ensureAssistant(); ensureToolHelp(); ensureTasks(); installAutofillGuard();
    });
    // body 一出现就注入，避免等底部脚本/资源导致导航晚到闪跳
    if (document.body) {
      earlyInject();
    } else if (window.MutationObserver) {
      var bodyObs = new MutationObserver(function () {
        if (document.body) { bodyObs.disconnect(); earlyInject(); }
      });
      bodyObs.observe(document.documentElement, { childList: true });
      document.addEventListener('DOMContentLoaded', function () { bodyObs.disconnect(); }, { once: true });
    }
  } else {
    inject();
    injectFooter();
    ensureI18n();
    ensureAssistant();
    ensureToolHelp();
    ensureTasks();
    installAutofillGuard();
  }
})();
// Public-page handoff only: never copy table cells, query text, form data or job identifiers.
(function(){
  if(location.pathname.startsWith('/agent/'))return;
  document.addEventListener('click',function(e){
    var a=e.target.closest&&e.target.closest('a[href]');if(!a||a.origin!==location.origin||a.pathname!=='/agent/')return;
    try{
      var path=location.pathname.replace(/index\.html$/,'');
      if(path==='/tools/walrus/app/')path='/tools/walrus/';
      if(path.length>100)return;
      var meta={path:path,ts:Date.now(),filters:[],tables:[]},url=new URL(location.href);
      var modules={
        '/taxonomy/':['按分类版本和阶元统计，异名不能重复计算','rank namemode scope'],
        '/stats/':['先说明全库或参考库，分组和不一定等于总体','scope category'],
        '/reference/phylo/':['树上显示的节点不是平台物种总量','scope rank'],
        '/virus-structure/':['区分实验结构与预测模型，多个来源可能重合','source family'],
        '/primers/':['目录条目与独立物种的计数单位不同','family species type'],
        '/taxablast/':['匹配列表是当前报告的可见子集，并非分类目录','rank'],
        '/identify/':['区分候选条目和已核实记录','scope'],
        '/orfann/':['注释项是推断结果，不能代替实验证据','category'],
        '/tools/evolution/':['区分绘图分组与实际记录数','scope'],
        '/tools/phylo/':['树的展示分组不是总体分类计数','refFamily refGenus'],
        '/tools/sdt/':['说明矩阵指标和显示排序，颜色本身不是统计显著性','orderMode metricSelect colorScheme scaleMode'],
        '/tools/wasm-consensus/':['页面示例与当前生成结果分开说明',''],
        '/tools/walrus/':['区分示例视图与已完成的项目结果',''],
        '/docking/':['候选构象排序不是实验证据',''],
        '/ncbisub/':['区分预览、提交和正式收录状态',''],
        '/help/output-formats.html':['格式示例不是已完成任务的实际文件',''],
        '/help/api.html':['区分接口分页返回数量与目录记录总数',''],
        '/statistics/coverage/':['覆盖维度须区分缺失和不适用','hostsrc gap family'],
        '/alerts/':['报道条目不是独立事件','tier source stype member status etype country'],
        '/regulatory/':['辖区清单不代表实际分布','rstatus rcountry'],
        '/relations/':['关系边不是独立实体','fpers fmech fFam fGenus fGrp'],
        '/hosts/':['区分寄主名称与关联记录','fpers fmech fFam fGenus fGrp'],
        '/diseases/':['区分候选关联与已核实证据','evidence source confidence scope mFamily mGrade mReview'],
        '/taxa/':['同一分类版本和阶元下比较','rank namemode scope group'],
        '/literature/':['题录按文献标识去重，月份不是取样日期','monthYear ragMode'],
        '/control/':['排序不代表证据强度','sortControl'],
        '/evidence/':['区分证据条目与来源数','status dimension confidence'],
        '/eve/':['前N项不是完整分布','topn'],
        '/phylo/':['区分展示层级与完整数据范围','depth displayPreset msourceSel mfamSel mtreeSel'],
        '/pamirdb/':['预测条目不是实验验证','sel-mfam sel-mgen sel-sp sel-vf sel-vg f-tier'],
        '/photos/':['图片数不等于独立样本数','source'],
        '/genes/':['按来源中的基因标识符计数','family species'],
        '/features/':['注释条目不能等同实验验证','type'],
        '/reference/globe/':['地点记录只反映已有资料','country year'],
        '/viruspage/':['档案名称与物种名须分开','family genus'],
        '/statistics/':['核对全库与参考库统计范围','scope'],
        '/explore/':['区分当前分页和总记录数','family genus species'],
        '/knowledge/':['检索片段不能代表完整论文','source'],
        '/analyze/':['预期文件说明不表示任务已执行','type']
      };
      var cfg=modules[path];
      if(!cfg)return;
      if(cfg){
        meta.filters.push('口径：'+cfg[0]);
        cfg[1].split(' ').forEach(function(id){
          var x=document.getElementById(id);
          if(!x||x.tagName!=='SELECT'||!x.offsetWidth||!x.value)return;
          var value=x.selectedOptions[0].text.trim();
          if(/^[\p{L}\p{N} _.,()/:+-]{1,80}$/u.test(value))meta.filters.push(id+'='+value);
        });
      }
      ['year','family','genus','species','country','page','page_size','type','scope','category','rank','status'].forEach(function(k){
        var sel=document.querySelector('select[name="'+k+'"],select#'+k+',select#filter-'+k);
        var v=sel&&sel.offsetWidth?sel.value:url.searchParams.get(k);
        if(v&&/^[\p{L}\p{N} _.,()-]{1,65}$/u.test(v))meta.filters.push(k+'='+v);
      });
      Array.from(document.querySelectorAll('main table, table.dataTable, [role=main] table')).filter(function(x){return x.offsetWidth;}).slice(0,3).forEach(function(table){
        var cols=Array.from(table.querySelectorAll('thead th')).slice(0,10).map(function(x){return x.textContent.trim();}).filter(function(c){return /^[\p{L}\p{N} _()/.-]{1,36}$/u.test(c);});
        if(cols.length)meta.tables.push({cols:cols,rows:Array.from(table.querySelectorAll('tbody tr')).filter(function(r){return r.offsetHeight;}).length});
      });
      meta.filters=Array.from(new Set(meta.filters));
      sessionStorage.setItem('pvdp:public-view',JSON.stringify(meta));
    }catch(ignore){}
  },true);
})();
