## 2026-12-20 — PVDP platform source release

- Prepare the full-platform source release tag for the software, web interface, analysis workbench, API/MCP/skills code, tests and bilingual documentation.
- Ship explicit bilingual output-format headings, table-of-contents labels and footer navigation; live English and Chinese checks report zero findings.
- Record green GitHub Actions on the release candidate, including the complete Conda pytest workflow, data-integrity checks, documentation links and browser-based i18n checks.
- This software source release does not convert the RC2 database candidate into an approved fixed data edition, and it does not claim independent expert or user evaluation results.

## 2026-12-19 — Bilingual repository guide

- Separate English and Simplified Chinese entry points for the five layers, documentation, counts, licensing and maintenance.
- Add desktop previews and a third-party notice inventory. The screenshots are not a statistical snapshot.
- Check Markdown paths against the Git tree and fix migrated documentation references. Historical RC2 holds remain in effect.

## 2026-12-19 — PVDP public documentation and citation metadata

- Added an English introduction, platform overview, completed example, citation metadata and reuse guidance.
- Updated public links to https://plantvirusdb.top/ and distinguished public clients from development code.
- Documented historical counts and unresolved discrepancies. This release does not certify a frozen database or publish a new analysis engine.

## [2026-12-18] — 全局任务号只读开放 + Task Center 深链

- **只读开放**：`pvdb_sso.can_access_job` 改为 capability-link（任何拿到有效 Job ID 的人可读结果/下载）；新增 `can_manage_job` 保留重试/删除等写操作的 owner/account 校验。涉及 ORFANN、Virus-Identify、Primer/VHIR、Fold、Docking、Structure、NCBI Submission、Evolution、Analyze 与 Task Center。
- **Task Center**：`?jobID=` 查询与 `/api/lookup` 对所有人开放，列表仍按当前浏览器/账号过滤；所有 Job ID 可复制分享。文案更新为任务链接可分享、随保留期过期。
- **深链补齐**：Fold `/foldweb/?job=<id>`、Docking `/docking/?job=<id>`、Virus Structure `/virus-structure/?job=<id>#protein`；旧注册表记录 URL 已回填。
- **验证**：本地 43 项相关测试通过；线上匿名访问 ORFANN、Evolution、Docking、Structure、Task Center lookup 均 200，Docking/Structure/ORFANN 深链页面渲染正常；相关服务 active。

## [2026-12-18] — 公开文档与客户端说明

- 提供带时间戳的清单核查结果、下载字段定义和更新记录。访问量、访客和留存任务分别统计。
- 公开 MCP 说明依据下载包，区分开发分支；单列 AI 与智能体隐私和删除渠道。
- 此次为网站与说明更新，不是数据发布。候选清单保持原审核状态。

## [2026-12-16] — /globe/ 元数据修复：科属补全、节段二元分类、拓扑归一化、宿主目/科/属

- **科/属未分类补全（显示层）**：VMR/ICTV 为主，缺失时用 NCBI taxdump 校验后的病毒科/属 + ICTV 二名法属名前缀回退。科未分类 890→682（NCBI 补 208，共 67 科）；属未分类 3,105→1,568（NCBI 补 1,536 + 前缀 1，共 237 属）；1-NN 指标仍按原 VMR 标注池计算（92.3% / 88.4% 不变）。
- **节段**：由 `Category` 前缀归一为二元分类——节段 3,291 / 非节段 3,800；具体节段名（DNA-A、RNA1 等）保留在卡片中。
- **拓扑**：统一大小写并归一为 线性 5,428 / 环形 1,659 / 未知 4（原 `Linear`/`Circular`/`Not_Found` 合并）。
- **宿主分类**：接入 `host_analysis/host_taxonomy.tsv`（精确名 → 名称桥接 → 属名回退），新增 `host_group/order/family/genus`（5,963 条有目/科、5,668 条有属）；查看器「寄主」标签新增 种/属/科/目 四级切换，卡片显示「植物 · 目 · 科 · 属」。
- **验证**：重新生成 `docs/globe/data/globe.json`（1.71 MB）并部署 `globe/index.html` + `globe/data/globe.json`；线上实测各标签/宿主层级正常、无 JS 报错。

## [2026-12-16] — 新增「病毒分子星图」/globe/（Plant Virus Globe）并上线

- **模块**：`48.virus_globe/`（构建脚本 + Canvas 球体查看器 + 布局数据）；静态页部署到 `docs/globe/`，首页「Viruses & Knowledge」新增入口卡片。
- **方法**：物种代表序列 `Plant_Virus_Ref.species_rep.fasta`（7,091 条 / 5,172 物种）→ canonical 7-mer 组成谱（sqrt 归一化）→ PCA(80) → 2D t-SNE(perplexity=15) → 球极投影到单位球面。球面化用 2D 球极投影而非 3D 径向归一化，近邻结构几乎无损。
- **指标**（标注池 1-NN）：科 92.3%（全池 87.9%），属 88.4%（3,986 条属标注），5-NN 科纯度 89.8% / 属纯度 82.8%；k-mer 长度扫描 k=5–31 确认最优 k=7。
- **交互**：拖拽旋转/滚轮缩放/自动自转；按科/属/寄主/拓扑/节段配色与图例筛选；搜索物种/科/属/寄主/accession；悬停与固定卡片、跳转 `/virus/<slug>/` 实体页；选中点后黄色描边高亮同物种其他代表序列（分节段病毒 DNA-A/DNA-B 等）并可切换。
- **部署验证**：`scripts/deploy_site.sh` 发布 `globe/index.html`、`globe/data/globe.json`、`index.html`（md5 回读一致、gzip/brotli 已生成）；线上 `https://plantvirusdb.top/globe/` 200，浏览器加载无 JS 报错，统计栏读数 92.3% / 88.4%；首页 `/globe/` 入口存在。

## [2026-12-08] — Submit Data 增加管理员审核队列（pending → approve/reject → JSON 导出）

- **背景**：`/submit.html` 原来直接打开 GitHub issue，站内没有审核状态，管理员无法在后台确认“哪些提交已处理、哪些还没看”。
- **新增 `POST /submit/api/submissions`**（`tools/vgv_jobs/submissions.py`）：接收 `sequence|photo|structure|primer` 四类 JSON 字段，写入新表 `submissions`，状态固定为 `pending`；只接受同源 JSON（≤64 KB），按 IP / 访客 / 账号做三级日配额，带 honeypot 字段。`GET /submit/api/submissions/<id>` 供提交人自查状态与审核备注。
- **新增 `/admin/submissions`**（`tools/vgv_jobs/admin.py`）：管理员按状态 / 类型 / 关键词筛选，查看完整字段与提交人信息；Approve / Reject / Reopen 均带审核备注。审核结果写入 `<VGV_EVO_ROOT>/submissions/approved|rejected/<id>.json`，供入库流程读取；**不会自动改参考库**。复审核会删除另一目录的旧副本。
- **`docs/submit.html`**：主按钮改为 “Submit for review / 提交审核”，提交后显示审核编号并可查询进度；GitHub issue 降级为 “GitHub fallback / 改用 GitHub 提交”，继续承载 FASTA / PDB / 照片等附件；邮箱兜底保留。首页 Submit Data 卡片与 sitemap 描述同步改为“管理员审核后入库”。
- **Nginx**：新增 `location ^~ /submit/api/` 反向代理到 127.0.0.1:8072，复用 `pvdb_submit`（12 r/min）限流，1 MB body 上限。
- **部署**：下发 `tools/vgv_jobs/{app,store,admin,ui,submissions}.py`、`docs/submit.html`、`plant-virus.conf`；重启 `vgv-jobs`（`init_db` 自动建表）；`nginx -t && systemctl reload nginx`。
- **验证**：`tests/test_submissions.py` 覆盖 提交→pending→审核页→approve/reject/reopen→导出文件→状态查询；连同账号测试 30 passed，i18n / 首页 / 静态一致性测试 20 passed。

## [2026-12-08] — Knowledge RAG AI Q&A 输入框不再被 Chrome 填邮箱

- **现象**：`/knowledge/` 右侧 AI Q&A 的 `#AQ`（Ask a question…）和搜索框 `#q` 会出现 `1771182368@qq.com`。`#AQ` 没有 `type`/`autocomplete`，placeholder 是 “Ask a question”，既不在守卫的 search 关键词里，也没有服务端 readonly，Chrome 直接当普通文本框填充。
- **修复**：
  - `#q` 改为 `type="search"`，`#AQ` 为 `type="text"`，两者都加 `autocomplete="off"` + 服务端 `readonly` + 聚焦/点击/按键解锁；
  - 两个输入框的 `oninput` 直接拒绝“无 `pvdbTyped` 标记的裸邮箱”（键入/粘贴会先打标记），不等守卫定时器；
  - `S()` / `A()` 在发请求前再拒绝一次裸邮箱；URL 的 `?q=邮箱` / `?aq=邮箱` 不再恢复输入或触发查询；
  - `site-nav.js` 的 URL 清洗列表加入 `aq`；页面引用升级为 `site-nav.js?v=13` + `autofill-guard.js?v=6`。
  - 全站浮动 AI 助手 `#pvai-input` 同样处理：JS 创建后先 `readOnly`，聚焦/点击/按键解锁，`input` 事件里拒绝无标记的裸邮箱（`docs/lib/ai-assistant.js`）。
- **验证**：`/knowledge/?q=邮箱&aq=邮箱` → URL 两个参数都被移除、`#q`/`#AQ` 为空；模拟输入 `input` → 500ms 内清空；键入 `TMV genome structure` 正常；无 pageerror；`knowledge-rag` 重启后 200。

## [2026-12-08] — Sequences 页检索框再次出现邮箱：缓存版本 + 客户端状态双修

- **现象**：`/reference/sequences.html`（新合并页）中间过滤框 `#ref-q` 又出现 `1771182368@qq.com`，左侧 `#refTaxSearch` 也可能出现。
- **原因**：`/reference/sequences.html` 走 `location /reference/` alias，**没有 Cache-Control**，Chrome 按 Last-Modified 做启发式缓存，普通刷新可能直接复用旧 HTML；旧 HTML 又引用 `site-nav.js?v=9` / `table.js?v=15`，这两个 URL 在修复前的版本上被缓存过，于是旧 table.js 继续把邮箱写进 `refState.q`。`#ref-q` 是 table.js 客户端 innerHTML 创建的，服务端 HTML 无法直接保护。
- **修复**：
  - nginx `location /reference/` 增加 `Cache-Control: no-cache, must-revalidate`（并 include 安全头），HTML 每次 revalidate；
  - 版本强制失效：`site-nav.js?v=9→12`、`table.js?v=15→16`、`reference-taxonomy.js?v=4→5`，新增 `autofill-guard.js?v=5`；
  - table.js 生成的 `#ref-q` 直接带 `readonly + onfocus/onmousedown/onkeydown/ontouchstart` 解锁，复制/粘贴/键入不受影响；
  - `sequences.html` 的静态 `#refTaxSearch` 同样内联 `readonly`；
  - `reference-taxonomy.js` 与 table.js 在 `input` 事件里立即拒绝“无 `pvdbTyped` 标记的裸邮箱”，同步清空 `state.query`/`refState.q` 并重绘，不等守卫的定时器。
- **验证**：`/reference/sequences.html?q=1771182368%40qq.com` → URL 中 q 被移除，`#ref-q`/`#refTaxSearch` 均空；模拟 autofill `input` → 600ms 内两者清空；点击后键入 `Cucumber`/`Poty` 正常且 7s 后仍保留；`#ref-q` 过滤 `84 records · 9 species`；无 pageerror；资源实际请求为 `site-nav.js?v=12`、`table.js?v=16`、`autofill-guard.js?v=5`、`reference-taxonomy.js?v=5`。

## [2026-12-08] — 首页八页轮播：自动翻页 + 页签条跟随滚动

- **自动翻页**：`#home-showcase` 每 3s 自动切到下一页（Update→Photos→Genome→RNA→Protein→Map→Network→Virome→Update）；切换时 `revealTab()` 用 smooth scroll 把当前页签滚进视野，页签条会跟随滚动（1440px 下 Map 起滚动 125px 到最右）。
- **暂停规则**：鼠标悬停**不再**暂停整页轮播（避免用户盯着看时误以为没动）；手动点页签/‹ ›/方向键/横滑/点刷新后暂停 6s；`prefers-reduced-motion: reduce` 下不自动播。
- **刷新按钮**：页签条右侧新增 `↻`，作用于当前页：Update 重新拉 `incremental_status.json`；Photos/Genome/RNA/Protein/Network 换下一批；Map 重新拉 `home_showcase.json` 重绘；Virome 触发原有洗牌。点击时按钮旋转 0.55s 作为反馈。
- **拖拽缩放**：Network、Map、Genome 与 RNA 两幅结构全部支持鼠标拖动平移、滚轮围绕光标缩放（0.7–4×）；拖动作用在整张卡片上（RNA 从图注区域拖也能平移），拖动经过链接不会误跳转；交互时暂停当前页与整页自动轮播；触屏不拦截页面滚动。Map 额外增加自定义国家 tooltip（如 `France · 10 alerts`），悬停即显示，不再依赖浏览器原生 `<title>` 的延迟。提示放在 `title` 中（Drag to pan · scroll to zoom / 拖动平移 · 滚轮缩放）。JS 版本 `home-showcase.js?v=14`。
- **月卡**：保留横向滚动、‹ ›、滚轮与触摸拖动，移除自动前移（避免与整页轮播同时动）；`Scroll for earlier months →` 提示与右缘渐隐保留。
- **验证**：线上实测鼠标悬停轮播内部时仍按 Update→Photos→Genome 每 3s 切换；Photos 页点 `↻` 后缩略图批次变化；Map 重绘 213 条国家路径；页签条随 Virome 滚到最右；无 pageerror。JS 版本 `home-showcase.js?v=11`。

## [2026-12-08] — 首页分区对齐 + Reference 仪表盘拆分 Ref / Full

- **首页 / 导航分组**：`Detection Primers` 更名 **Primer Database（引物数据库）** 并移入 **Sequences & Structures**；`PV-miRNA` 与 `Docking` 移入 **Identification & Analysis**；`Control & Regulation` 只保留疫情、检疫、防控与抗性基因。`docs/index.html`、`docs/lib/site-nav.js`（v4.39）、`scripts/build_global_index.py` 同步。
- **首页卡片**：Sequences & Structures 保留 **Reference DB** 与 **Full DB** 两张卡片；Full DB 卡片文案明确为 **Dashboard · sequences · time · geography · host**，不再在卡片摘要里重复提 download（Download 有独立页面与导航入口）。
- **Reference 拆分**：`/reference/` 为 Ref DB（非冗余代表序列）仪表盘；新增 **`/reference/full.html`**（`docs/full.html`）承载 Full DB 全量记录，两页顶部 Data Source 互链。
- **Full Sequences 独立页**：`/full/` 的 Sequences 导航改为直接进入独立页 **`/full/sequences.html`**（与 `/reference/sequences.html` 同一套浏览器布局：分类树、筛选、数据表、CSV/TSV），不再在 Dashboard 里用 iframe 内嵌；`/full/#sequences` 自动跳转到该页。Dashboard 的 Sequences 段保留概览图和「Open sequence browser」入口。
- **Full Sequences 侧栏卡 Loading 修复**：`/full/sequences.html` 里 `reference-taxonomy.js` 仍是相对路径，落到 `/full/reference-taxonomy.js` 404，分类树永远停在 Loading。改为 `/reference-taxonomy.js`；`reference-taxonomy.js` 增加 `PVDBTaxonomy.ready` promise，页面先渲染分类树再解析序列表，避免被 47k 行 PapaParse 阻塞。
- **TE 重新上线（仅管理员，2026-12-09）**：从 78454fa4d^ 恢复 `docs/te/`（页面 + 8 个 FASTA，约 49 MB），补生成 `data/te_table_data.json`（1,161 条 ENRV/EX/EVE 记录）；nginx `/te` → `/te/`，`/te/` 用 `auth_request /te-auth`（复用 `/account/admin-check`），游客 401 → 登录页、非管理员 403 → 权限页，静态资源同受保护；页面加 `noindex,nofollow`。导航新增 `TE & EVE Database`，标记 `dev: true`，仅管理员模式显示。
- **OneKP 仅管理员可见（2026-12-09）**：导航项 `1KP Virome` / `1KP Guide` 标记 `dev: true`（`.dev-only`，mode.js 管理员模式才显示）；SRA 页内 `1KP 病毒组` tab 用 `html:not([data-pvdb-mode="dev"])` 隐藏；OneKP 独立 Dash 页新增 `/account/whoami` 管理员校验，非管理员跳转登录/权限页；命令面板过滤 dev 条目。TE 模块此前已整体下线（`/te`、`/te/` 301 → `/eve/`，`docs/te` 已无内容），站内无公开入口。
- **Full DB 维度页接入 Explore（独立显示）**：Full 子导航的 Time / Geography / Host 改为独立页 **`/full/time.html`、`/full/geography.html`、`/full/host.html`**，页内以 iframe 嵌入对应 `/explore/time|countries|hosts/?embed=1` 的完整维度内容（图表、表格、CSV、Diseases/differential 入口），保留 Full 子导航与「Open full Explorer page」出口；Dashboard 另加 **Molecular type → /full/genome.html**、**Genome structure → /full/structure.html**。Explore 的 `app.js`/`style.css` 新增 `embed=1` 模式（隐藏全站导航与维度导航）。Full 页各区块标题旁补「Open full page」链接；没有复制 Explore 代码，只做入口与嵌入，避免两套口径。
- **Full Sequences 改为 SQLite + 服务端分页**：`/full/sequences.html` 从「下载整表再客户端解析」改为 DataTables server-side，直接查 API 网关的 SQLite 数据集（`/api/v1/reference/sequences`，已有 103 MB 索引库）。首屏只取 50 行 JSON，翻页/搜索/排序/科筛选都由 SQL 执行；不再下载 13.9–45.7 MB TSV。页面保留 Full 子导航、Segmented/Non-Segmented 切换（`?type=nonseg`）、科筛选、全局搜索、分类树侧栏（family/species 精确下推）、当前页 CSV。API registry 为 `reference.sequences` 增加 `Category` 精确过滤与 `Species_ICTV`/`Family` 搜索字段；`build_full_browser_tsv.py` 同步生成 `full_sequence_facets.json`（90 科 / 213 段 / 5,406 物种，33 KB br）供筛选下拉与分类树 scope 使用。
- **Full 序列加载提速（2026-12-08）**：`/full/sequences.html` 不再一次拉 59.6 MB 全表。新增 `scripts/build_full_browser_tsv.py`：按 `Category` 拆成 `Plant_Virus_Full.Segmented.Info.tsv`（47,780 行）与 `Plant_Virus_Full.NonSegmented.Info.tsv`（165,970 行），并为拆分文件、Full、Ref 生成 `.gz`（gzip_static）与 `.br`（brotli_static）。`table.js` 按当前 Segmented / Non-Segmented 只拉对应文件，split 缺失时回退全表。实测传输：Segmented 59.6 MB → **0.66 MB br / 1.09 MB gz**；Non-Segmented → **1.94 MB br / 3.43 MB gz**；Ref 3.5 MB → 0.54 MB br。月更管线新增 Phase 4.7 自动重建拆分与预压缩。
- **Full DB 迁到 `/full/`**：独立模块地址为 **`/full/`**（`docs/full/index.html`），全量序列浏览器为 **`/full/sequences.html`**（`docs/full/sequences.html`，页内 Full 子导航 Dashboard/Sequences/Time/Geography/Host）；首页 Full DB 卡片、全局导航 Full DB、内嵌 iframe 全部指向 `/full/`。旧 `/reference/full.html` 保留跳转到 `/full/`。`table.js` 支持 `window.PVDB_TABLE_SCOPE='full'` 与绝对 `/data/` 路径，`/full/sequences.html` 不再依赖 `/reference/` 前缀。
- **Full DB 独立页**：`/reference/full.html` 不再挂 Reference 模块子导航，改为独立页内导航 **Dashboard / Sequences / Time / Geography / Host**（锚点跳转），移除了 Data Source 切换条；Dashboard 段包含 KPI 与 Genome Type / Topology，其余四段依次为 Sequences、Time、Geography、Host。全局导航把 Full DB 从 Reference 二级菜单提升为 Sequences & Structures 一级入口，Reference 子导航（Dashboard / Sequences / Features & RNA / Proteins / Structures / Submit / Download）不再单列 Full DB。
- **Download 独立**：`/download.html` 从 Reference 模块移出（canonical 改为根路径，旧 `/reference/download.html` 客户端跳转），Reference 子导航与全局 Reference 菜单不再包含 Download；首页 **Knowledge & Support** 新增独立 **Download Data** 卡片（FASTA / metadata TSV / provenance）。
- **Submit 独立**：新增统一提交模块 **`/submit.html`**（旧 `/reference/submit.html` 跳转），四类数据：序列、照片、结构、引物；每类有专用字段，提交生成带类型标签的 GitHub issue，照片/PDB/大附件在 issue 中上传，另提供邮箱兜底。首页 **Knowledge & Support** 新增 **Submit Data** 卡片；全局导航在 Knowledge & Support 组下新增 Submit Data / Download Data，Reference 子菜单只保留 Reference Home / Sequences / Reference Proteins。
- **Full DB Sequences 接入真实序列浏览**：`/reference/sequences.html` 新增 `?scope=full`（加载全量 GenBank 层）与 `?embed=1`（隐藏全站/模块导航，供 iframe 嵌入）；Full 页 Sequences 段直接内嵌完整序列浏览器（Segmented / Non-Segmented、筛选、分类树、实体卡片），并保留「Open standalone」入口。Full 页该段不再只放汇总表。
- **Full DB 实际数据表**：Full 页四个分区除图表外补数据表——Sequences 增加「Records by category」（8 类，记录数/占比）与「Latest 20 records」（Accession/Species/Family/Host/Country/Released/Length）；Time 增加最近 20 年采集/发布计数表；Geography 增加国家记录数表；Host 增加宿主与科记录数表。`generate_dashboard_stats.py` 新增 `categoryCounts` 与 `recentRecords`（按 GenBank 发布日期倒序，优先双名+宿主+国家齐全的记录）。
- **Full DB 仪表盘内容**：按 **Dashboard → Sequences → Time → Geography → Host** 排列；新增 **Geography（Top 20 Countries）** 图。`generate_dashboard_stats.py` 新增 `topCountries`：优先读 R3 归一后的 `Country` 列，旧 TSV 无该列时回退 `Geo_Location` 国家段并调用 `country_normalize`（USA→United States 等），带缓存；Ref 仪表盘同步新增地理分布。
- **Full 卡片补全**：`generate_dashboard_stats.py` 对 Full 层也按 `Category` 计算 `segmented` / `nonsegmented` 记录数与 `segmented_species` / `nonsegmented_species`（TaxID 不重不漏二分）；Full 仪表盘 KPI 由 6 张补齐为 8 张，与 Ref 一致。
- **序列浏览合并**：分节段与非分节段合并为单一 **`/reference/sequences.html`**（`docs/sequences.html`）——页面内 `Segmented ⇄ Non-Segmented` 切换替代旧的 Ref/Full 切换；`?type=seg|nonseg` 可直接深链，筛选、搜索与分类树在切换时保留。旧 `segmented.html` / `nonsegmented.html` 保留为跳转页（`noindex` + canonical），带 `?q=` 的旧链接会保留查询参数跳转。Reference 子导航与 Features & RNA 子导航把两项合并为一个 **Sequences** 入口；全局 Reference 二级菜单改为 Sequences（Segmented / Non-segmented 二级项）。`table.js` 升级到 v15，新增 `switchSequenceType()`。
- **部署**：`scripts/deploy_site.sh` 分批推送首页、仪表盘、合并 Sequences 页、跳转页、导航与统计脚本；服务器重跑 `generate_dashboard_stats.py`（含 `country_normalize` 依赖）。线上 Full KPI 2,237 / 4,563（合计 6,800 TaxID），Ref KPI 1,964 / 4,596（合计 6,560 TaxID）；Full Top 5 国家：China 33,229 / United States 17,435 / India 16,087 / Brazil 7,169 / Pakistan 5,930。
- **注册**：`docs/full.html` 已加入 `scripts/site_pages.py`，head 由 `build_site_meta.py` 生成块统一供给（canonical / description / OG / JSON-LD），`process_page --check` 幂等。

## [2026-12-07] — 完整度字段双向矫正：Full / Ref 层 `Nuc_Completeness` 对齐标题与序列长度

- **问题**：`Plant_Virus_Full.Info.tsv` 中同一个物种的 `Nuc_Completeness` 与 `GenBank_Title`、序列长度互相矛盾。实测：5,260 条标 `partial` 但标题明确写 `complete sequence/genome/segment`；709 条标 `complete` 但标题写 `nearly/truncated/partial`；43 条标 `complete` 实为基因级 CDS fragment；另有 31 条标 `complete` 但长度不足同物种同节段完整记录中位数的 80%（如 Tomato chlorosis virus RNA2 642 nt vs 8,242 nt）。R1（2026-09-27）只修了「complete → 降级」方向，且仅在字段为空时升级，月度更新会重新带回上游 NCBI 的误标。
- **新增 `1.Prepare_plant_virus_pipeline/R2_repair_completeness.py`**（默认干跑，`--apply` 先备份）：按标题声明 + 长度一致性做双向矫正。规则 1：标题含 `partial/incomplete/nearly/almost/truncated genome|segment|sequence|dna|rna` → partial；规则 2：`Category=*_CDS_Fragment` 且非 RefSeq(NC_) → `""`（基因级片段，沿用 R1 护栏）；规则 3：标题写 `complete genome|sequence|segment` 且无上述限定词 → complete（基因级标题需长度 ≥ 同组中位数 90%）；规则 4：长度 < 同 (Taxid, Segment_std) 稳定完整簇中位数 80% → partial。
- **误伤护栏**：规则 4 对「原始 field=complete 且 Segment_std 为空」只写复核表、不自动降级——不分节段物种可能把多组分混成一组（idaeovirus RNA1=5,447 / RNA2=2,234；tospovirus S/M），按组中位数会误伤完整节段。原始 field=partial 的记录仍有 NCBI `partial` + 长度不足两个独立信号，可安全降级；组内完整簇 <3 条时跳过。
- **执行结果（`--apply`，备份均为 `.bak.20261207_193354` / `_193428`）**：

  | 文件 | 行数 | 净变化 | complete→partial | complete→"" | ""→complete |
  |:--|--:|--:|--:|--:|--:|
  | `Plant_Virus_Full.Info.tsv` | 213,112 | 5,284 | 740 | 43 | 4,501 |
  | `Plant_Virus_Ref.Info.tsv` | 8,787 | 341 | 20 | 45 | 276 |
  | `Plant_Virus_Ref.nr.Info.tsv` | 8,575 | 330 | 20 | 45 | 265 |
  | `Plant_Virus_Ref.species_rep.Info.tsv` | 7,091 | 209 | 14 | 45 | 150 |
  | `Plant_Virus.complete_ref_info.tsv` | 5,773 | 299 | 13 | 0 | 286 |

- **Full 层终值（首次修复后）**：complete 65,243 → **68,961**；partial 143,093 → **139,332**；空/未知 4,776 → **4,819**。节段病毒二次复核后再降 43 条，见下。
- **验证**：逐列比对备份，5 个文件均只有 `Nuc_Completeness` 一列变化，行数/列数不变；连续第二次干跑净变化 0（幂等）。审计表 `1.Prepare_plant_virus_pipeline/reports/completeness_repair_*_20261207_1933*.tsv` 逐行记录 Old/New/Rule/组中位数。新增 `tests/test_r2_completeness.py`（13 passed）覆盖升降级、NC_ 护栏、基因级长度门槛、无节段标签复核护栏、`--keep-nearly` 只影响降级、`--demote-unlabeled` 显式放宽、复核结论锁定、对照列插入位置与二次运行幂等。
- **管道接入**：`monthly_update.sh` Phase 3.6（`normalize_fields.py` 之后、`merge_to_ref.py` 之前）调用 `R2_repair_completeness.py --apply --files Plant_Virus_Full.Info.tsv`，失败只告警；放在 merge 前保证 Ref 选代表时读到的字段已正确。`run_all.sh` 在产物体检后、收尾前对最终 `Plant_Virus_Full.Info.tsv`（REF_DIR 软链接 → E-metadata）再跑一次 R2，防止全量重建把 E1 的上游误标带回来。写盘先 `realpath` 解析软链接，`os.replace` 不会替换链接本身。
- **待人工复核**：`reports/completeness_review_Plant_Virus_Full.Info.tsv_20261207_193354.tsv` 251 条（65 个物种）——原始 complete + 无节段标签 + 长度 <80% 组中位数。含明显截短（TYLCV-Iraq 542 nt、Hot pepper alphaendornavirus 350 nt）与可能的多组分混组（Green Sichuan pepper idaeovirus RNA2 2,234 nt），未自动改。接受误伤风险时可加 `--demote-unlabeled` 一次性把这 251 条按长度降级（干跑实测净变化恰为 251 行）。
- **对照列**：5 个 TSV 在 `Nuc_Completeness` 右侧新增 `Nuc_Completeness_Old`，填入 2026-12-07 修复前的原始值（来自 `.bak.20261207_193354` / `_193428`），便于逐行对照。列数：Full 22→23、Ref 层 35→36、`complete_ref_info` 27→28。逐列核对确认除新增列外所有列零变化、Accession 行序一致、旧值与原文件逐行相等。R2 新增 `--old-from <备份>` 用于生成该列，重跑时若值一致则跳过写盘。
- **下游提示**：`tools/vgv_jobs` 在启动时读取 Full.Info，需重启服务刷新；`docs/tools/evolution/species/*.json` 与 `data.json` 为预生成缓存，仍带旧 `complete` 值，部署前可用 `python tools/vgv_evolution_data.py` 重建。`dashboard_stats.json` / crosswalk 计数不含该字段口径，无需重算。TSV 消费方应按表头名取列；按固定列数解析的外部脚本需同步加一列。

### 节段病毒二次复核（2026-12-07 20:22，BLAST 末端覆盖）

- **触发**：上一轮长度审计对 `Segmented_*` 只做到 80% 阈值，80–90% 的 complete 未判。对 47,142 条 Segmented 记录按 `(Taxid, Segment_std)` 用 **90% 中位数**筛出 62 条候选，逐条比对同物种同节段参考（优先 NC_，否则最长 complete）。
- **判定方法**：取候选与参考的全部 BLAST HSP，按并集计算 query/ref 覆盖与端点位置：
  - query 基本全覆盖、参考 5' 或 3' 末端未覆盖 → **terminal truncation → partial**
  - 参考两端都覆盖、中间缺失 → **internal deletion，保留 complete**（完整分子带缺失，不是末端截短）
  - qcov <90% 或 pident <70% → 分化过大，无法判定，保留 complete 并列复核
- **结果**：40 条末端截短 + 3 条 `n<=3` 且 <80% 的 gap outlier → **43 条 complete→partial**；8 条内部缺失变体保留 complete；11 条分化过大保留 complete 待复核（主要为 Tobacco rattle virus RNA2 等天然长度变异大的节段）。
- **执行**：仅 `Plant_Virus_Full.Info.tsv` 含这 43 个 accession（Ref 层不含），complete 68,961 → **68,918**，partial 139,332 → **139,375**；备份 `.bak.20261207_202233`；逐列核对仅 `Nuc_Completeness` 变化，行数 213,112 不变。
- **报告**：`reports/segmented_completeness_audit_20261207.tsv`（62 行，含 `Query_Cov / Ref_Cov / Pident / Class / Action / Final_Completeness`）。
- **结论固化**：新增 `data/completeness_exclusions.tsv`（62 行：43 条 `force_partial` + 19 条 `force_complete`），R2 默认自动加载，锁定这 62 条的状态，防止下次月更/重建把它们按标题重新升回 complete（`--no-exclusions` 可忽略）。新增测试覆盖锁定逻辑，13 passed。
- **阈值口径**：80% 是全局降级阈值；90% 只用于「基因级标题升 complete」的长度门槛。节段病毒复核采用「90% 筛选 + 末端覆盖证据」，不是一刀切 90%，避免把内部缺失变体或天然短节段误降。

### CheckV 补充判定（2026-12-07 21:07，植物专用库，280 服务器）

- **环境**：`iyun280`，修改版 CheckV v1.1.1（`~/MMPV-RNA/biosoft/checkv`，20 项 plant patch），植物+RefSeq 增强库 `~/database/evaluate_db/checkv`（83,535 refs，带 family/genus/segment/completeness 注释）。输入 318 条：43 条 BLAST 已降级、8 条内部缺失、11 条节段待复核、250 条无节段复核、6 条对照；带 `--taxonomy`（Family/Genus/Species/Segment）运行，32 线程约 47 秒。
- **对照验证**：3 条完整 RefSeq → 99.7–100%（aai_pool, High-quality）；3 条已知片段 → 7.9–16.5%（Low-quality），区分明确。
- **可信池规则**：`completeness_basis ∈ {aai_pool, aai_single_ref, complete_genome}`；AAI identity ≥80；节段属必须 `+segment` 池（或 family single-ref + identity ≥90）；`query_prior / genus_prior / unconstrained / identity<80` 不采纳。
- **结果**：
  - **3 条恢复 complete**：OK513410（CMV RNA2 90.3%）、OK513388 / OK513391（Emaravirus actinidiae RNA4 91.7% / 92.0%），均为节段感知池。
  - **83 条 complete→partial**：77 条无节段复核（CheckV 21–79%，全部 <80%，length/expected <0.85）+ 5 条内部缺失（LC639337 67.6%、PZ761452 82.9%、KF383956 86.3%、OP525290 89.1%、OR911347 89.5%）+ 1 条待复核（MW248678 87.4%）。
  - **20 条 keep complete**（19 条无节段复核 CheckV ≥90，含 idaeovirus RNA2、Ilarvirus/CMV RNA3；1 条节段 review）；**166 条 keep complete 待复核**（CheckV 低置信）；34+6 条 keep partial。
- **执行**：`Plant_Virus_Full.Info.tsv` 86 行变化（3↑ / 83↓），complete 68,918 → **68,838**，partial 139,375 → **139,455**，空/未知 4,819；`Plant_Virus.complete_ref_info.tsv` 同步 1 条（NC_005359.1 betasatellite 75.3% → partial，complete 5,188 → 5,187）。备份 `.bak.20261207_210757` / `_211020`；逐列核对仅 `Nuc_Completeness` 变化，行数不变。
- **排除表**：更新为 312 行（123 `force_partial` / 189 `force_complete`），R2 改为按去版本号匹配；312 条决策与 Full 逐条一致，R2 重跑净变化 0；tests 13 passed。
- **报告**：`reports/checkv_completeness_supplement_20261207.tsv`（318 行，含 CheckV 指标/决策）、`checkv_raw_completeness_20261207.tsv`、`checkv_raw_quality_summary_20261207.tsv`、`checkv_taxonomy_20261207.tsv`、`completeness_review_after_checkv_20261207.tsv`（剩余 172 条，主要因仅长度先验、池混组或 AAI identity <80 未采纳）。

### 来源国家/州省归一（2026-12-07 21:36）

- **问题**：`Geo_Location` 只有 NCBI 原始串，下游多处直接 `split(":")[0]` 当国家：`Turkey / South Korea / Iran / Russia / Cote d'Ivoire` 等别名未归一；`Reunion / Puerto Rico / West Bank` 等属地被当主权国家；`USA` 列实际是州缩写（CA/FL/…），不是国家；`USA: California`、`China:Yunnan` 这类“国家:州县”没有拆分；30,015 条 Geo_Location 为空。
- **新增列**（放在 `Geo_Location` 右侧，原列不动）：`Country`、`Country_ISO3`、`Country_Subdivision`、`Country_Source`、`Geo_Level`。脚本 `R3_repair_geo_country.py` + 字典 `data/country_aliases.tsv`（1,306 条）+ 运行时 `lib/country_normalize.py`（不依赖 pycountry）。
- **规则**：国家别名/ISO 码归一；属地映射到主权国并保留属地名（Réunion/Guadeloupe→France，Puerto Rico/Guam→United States，Hong Kong/Macau→China，West Bank/Gaza→Palestine）；历史实体映射现代继承国并保留历史名（Yugoslavia/Serbia and Montenegro→Serbia，Czechoslovakia→Czech Republic，USSR→Russia）；州省单独出现时映射国家（California→United States，Yunnan→China）；`USA` 州缩写补 `Country_Subdivision`；空值/`missing`/`not applicable` 明确标 `missing`，不伪造国家。
- **结果（Full 层 213,112 行）**：`Country` 非空 **183,010（85.9%）**；`Geo_Level`：country 110,316 / country_subdivision 71,507 / territory 1,143 / historical 44 / missing 30,102；180 个国家/属地。Top：China 33,183、United States 17,229、India 15,956、Brazil 7,161、Pakistan 5,929、Spain 5,684、Turkey 5,667、South Korea 5,443、Iran 4,900、France 4,716。
- **5 个文件**：Full 23→28 列、Ref/nr/species_rep 36→41 列、complete_ref_info 28→33 列；逐列核对仅新增 5 列，原有列零变化、行数不变；R3 重跑跳过写盘（幂等）。
- **缺失**：30,102 条（30,015 空 + 86 字面 `missing` + 1 `not applicable`）。抽查 NCBI efetch（老专利记录与 2020–2026 新记录）均无 `/country` qualifier，属上游真实缺失，不做推断；清单见 `reports/geo_country_missing_*.tsv`。
- **代码接入**：`tools/vgv_jobs/app.py`（region/country_iso3/country_subdivision）、`tools/vgv_evolution_data.py`（country/country_iso3/country_subdivision）、`scripts/build_virus_directory.py`、`scripts/build_taxa_kb.py`、`scripts/build_virion_svg.py` 优先读 `Country_ISO3`；`docs/table.js` 详情字段加 `Country` / `Country_Subdivision`。
- **报告/测试**：`reports/geo_country_summary_20261207.tsv`、`geo_country_counts_Full_20261207.tsv`、`geo_country_missing_*`；`tests/test_country_normalize.py` 9 passed。
- **注意**：`docs/tools/evolution/species/*.json` 与 `virus_directory.json` 仍是旧 country 值，部署前需重建（`python tools/vgv_evolution_data.py` / `python scripts/build_virus_directory.py`）；`vgv_jobs` 需重启以加载新列。

## [2026-12-07] — 首页右栏八页轮播：更新 / 照片 / 基因组 / RNA / 蛋白 / 疫情地图 / 传播网络 / 词云

- **版式**：`docs/index.html` 右栏底部原来的固定「Virome at a Glance」词云卡改为八页轮播展示卡（`#home-showcase`），默认停在**月度增量更新**页。切换方式：顶部页签（窄屏可横向滑动，鼠标滚轮自动转横向）、右侧 ‹ › 按钮、键盘左右方向键、触摸横滑；面板固定 300px 高（≤820px 视口高时 270px），不推挤上方 AI 面板。
- **数据更新页**：读取 `/data/incremental_status.json`，显示完成进度（11/11 · 100%）、汇总数（125,533 新增序列 · 451 新分类 · 620,835 累计扫描）；11 张月卡改为**横向滚动**（最新月最左，向右更早），每张含月新增序列、+taxa、已扫描数；每 5.2s 自动前移一张，到端点后反向（ping-pong），悬停/手动滚动后暂停 8s；底部 ‹ › 按钮、`Scroll for earlier months →` 提示、右缘渐隐，支持滚轮转横向与触摸拖动；悬停月卡显示日期区间明细。
- **症状照片页**：72 张 DPV / Bugwood 图版（按病毒去重、排除媒介/培养/图表类图版）；4×2 缩略图每 9s 轮换，悬停暂停，tooltip 带 caption + 摄影者 + 来源，点击按病毒深链到 `/photos/?vr=`。
- **基因组图谱页**：从 `docs/data/genome_maps/index.json` 的 914 张组合图（panel.svg）中选 22 张；只保留宽高比 1.55–2.6 的图（约 2:1 的环形图在 500px 面板内可读），优先 circular + 多节段、每科最多 4 张；单张全幅显示，每 11s 轮换，点击进 `/viruspage/?q=<species>`。
- **RNA 二维结构页**：从 `rna_2d_structures.json` + `rna_svg_rnaplot/` 选 12 条 350–600 nt 的预测结构（排除 viroid/satellite），两幅并排、每 10s 轮换；点击进 `/features/?acc=<accession>`。
- **蛋白三维结构页**：从 `structures_index.json` 选 12 个 pLDDT ≥ 85 的本地 PDB 模型（coat/capsid 优先、每科最多 2 个）；首次打开该页才加载 `/structures3d/vendor/3Dmol-min.js`（约 512 KB），canvas 以 pLDDT 渐变飘带渲染并缓慢旋转，每 14s 换一个模型；失败时显示降级提示与 3D 浏览器链接。
- **疫情地图页**：统计 `outbreak_context.json` 中 tier=official_alert、最近 12 个月的 260 起官方警报，按 `country_iso3` 聚合到 52 个国家；复用 `visitor_world_paths.json` 轮廓做 choropleth（浅粉→深红）+ 国家中心点，title 显示国家与警报数，点击进 `/alerts/`；底栏显示「260 alerts · 52 countries · top: Italy 15」。
- **传播网络页**：从 `virus_vector_merged.json` 的 983 个「有媒介+宿主」病毒中，按媒介病毒数取前 6 个物种级媒介（Bemisia tabaci / Myzus persicae / Aphis gossypii / Frankliniella occidentalis / Laodelphax striatellus / Polymyxa graminis），每个媒介选 5 个病毒、每个病毒连 2 个宿主；离线算好归一化坐标，前端画 SVG 三色网络（病毒红、媒介橙、宿主绿），病毒节点可点击进 `/viruspage/`，每 12s 换一个媒介。
- **词云页**：保留为最后一页；对 <250px 高或 <560px 宽的盒子自动切换 compact 模式（词条 30/13/13/9、字号 ×0.9），并关闭整层平移动画，避免轮播内边缘词条被 `overflow:hidden` 裁剪。
- **数据构建**：`scripts/build_home_showcase.py` 一次生成 `/data/home_showcase.json`（photos 72 / genomes 22 / rna 12 / proteins 12 / outbreak 260 alerts / networks 6），确定性抽样，可重复运行。
- **移动端**：≤1100px 时右栏高度改为 auto，AI 面板固定 62vh（380–640px），展示卡排在 AI 面板下方；390px 宽实测页签横向滚动、疫情地图、传播网络、基因组、RNA、3D 结构均正常，底栏长文案单行省略。
- **验证**：Playwright 1440/390 全页签截图；页签/箭头/循环/键盘/自动轮换/中英切换通过，3Dmol 模型实际加载（canvas 生成、loading 层隐藏），地图 213 条国家路径 + 52 个数据点、网络 16 节点/15 边，均无 pageerror；`tests/test_homepage_markup.py` 5 passed。本地备份 `docs/index.html.bak_before_showcase_20261207`。

## [2026-12-07] — 全部工具统一物理按用户分目录

- **统一布局**：除 Evolution 外，TaxaBLAST、Virus-Identify/Metabuli、ORF Annotation、Primer Design、Fold Web、Docking、NCBI Submission 全部改为 `<tool_root>/<owner>/<job_id>`；owner 目录名由 `pvdb_sso.owner_dir_name()` 生成（合法 guest/uid 原样，异常值清洗 + 短哈希防碰撞）。
- **落点**：TaxaBLAST `taxablast_data/jobs/<owner>/<uuid>`；Metabuli `metabuli_jobs/<owner>/<uuid>`；ORF `cache/orfann_jobs/<owner>/<uuid>`；Primer `design_jobs/<owner>/<uuid>`（含 `metabuli_jobs/primer_design/<owner>/<uuid>`）；Fold `colabfold_input/jobs/<owner>/jobNNNN`；Docking `/opt/docking/jobs/<owner>/<jid>`；NCBI `packages/<owner>/<pkg_id>`、`pipelines/<owner>/<pl_id>.json`、`batches/<owner>/<batch_id>`。
- **兼容旧任务**：所有工具先查新嵌套路径，找不到再回退平铺旧路径；已上线的 TaxaBLAST/Primer 旧任务实测仍 200，不会因目录迁移失效。旧任务随 3 天保留期自然退出。
- **存量迁移**：线上 TaxaBLAST 11 个旧任务按 DB owner 移入 `jobs/<owner>/`；Primer 6 个无 owner 的历史任务移入 `design_jobs/_anonymous/`；迁移后 TaxaBLAST 结果与 Primer 状态均实测 200。
- **清理器递归**：`tools/pvdb_retention.py` 支持平铺与 owner 子目录两种布局；执行完删除空 owner 目录；TaxaBLAST/Metabuli/ORF/Primer/Fold/Docking/NCBI 均按新布局清理，`primer_design` 等父目录不误删。
- **验证**：33 passed（含新增 per-owner 布局测试）；线上逐工具实测 — TaxaBLAST 嵌套结果 200、ORF 嵌套 job 200、Primer/VHIR 嵌套 job 200、Metaboli 实际提交落到 `metabuli_jobs/<owner>/<id>` 且 status 200、Fold 嵌套 workdir 日志 200、Docking 嵌套 result 200/错误 guest 404、NCBI 嵌套 package/pipeline/batch 200/错误 guest 403；清理器 dry-run 0 删除、实跑 0 错误；全部服务 active，公开页 200。

## [2026-12-07] — 任务结果跨用户鉴权：直链接口补 owner 校验

- **共享助手**：`tools/pvdb_sso.py` 新增 `can_access_job(request, owner, user_id)`：登录账号按 `uid`、访客按 `pvdb_guest` cookie 判断；两者都没有的旧任务保留 capability 链接语义，随 3 天保留期自然消失。
- **覆盖工具**：Fold Web（DB 新增 `owner` 列 + 列表/日志/重试/删除）、Primer Design（`DesignJob.owner` + design/VHIR 状态/结果/下载/列表）、Virus-Identify/Metabuli（status/classifications/report/krona/download/contig/cdd_status/blast_status/primer_*）、ORF Annotation（job/genome/orf/fasta/plot/download/ncbi_export/API 列表）、Docking（status/interactions/file/batch_chart）、NCBI Submission（pipeline/batch/package 页与下载）。
- **所有权落盘**：Fold DB `owner`、Primer `job.json.owner`、Docking `result.json.owner`、NCBI `package.json.owner` / `batch.json.owner`；新建任务全部写入，旧任务保持只读兼容。
- **保留期边界**：TaxaBLAST / ORF 的数量上限改为只淘汰已过 3 天的任务，不再因高并发提前删除；Docking 数量上限只释放内存，磁盘结果保留到 3 天。
- **线上验证**：NCBI pipeline/package、ORF job/genome、Primer design/VHIR、Metabuli status、Fold 日志/删除均实测“无 cookie / 错误 guest → 403，正确 guest → 200”；旧 Primer 任务（无 owner 字段）仍返回 200；各服务重启后 health 全 200，任务中心 200。
- **未改动**：TaxaBLAST 仍以不可猜测 UID 作为公开分享能力；Virus-Evolution 原有 owner 守卫保持不变。

## [2026-12-07] — 任务结果统一保留 3 天 + 跨工具清理器上线

- **统一策略**：所有工具的用户任务结果默认保留 **3 天**，到期删除；`queued/running` 永不清理。注册表 `pvdb_jobs` 同步改为 3 天且只删终态行。
- **新增 `tools/pvdb_retention.py`**：stdlib-only 清理器，按工具读取 SQLite/JSON/目录状态，覆盖 TaxaBLAST、Virus-Evolution、Virus-Identify/Metabuli、ORF Annotation、Primer Design（含 `/metabuli/primer_design`）、Fold Web、Docking、NCBI Submission；`--dry-run` 可预演，只删配置根目录的直接子目录，不跟随符号链接。
- **部署**：`deploy/pvdb-retention.service` + `.timer`（每小时、开机 5 分钟后；`/usr/bin/python3.8`）。线上首次执行删除 **181 个过期任务目录、9 个 NCBI 状态文件，0 错误**；第二次执行删除 0，幂等。
- **各工具常量**：TaxaBLAST `RETENTION_DAYS=3`；Evolution `VGV_JOB_TTL_DAYS=3`；Metabuli `METABULI_JOB_TTL_SEC=259200`；ORF `ORFANN_JOB_TTL_SEC=259200`；Docking `DOCKING_JOB_TTL_SEC=259200`；NCBI `PACKAGE_TTL_HOURS=72`；Fold/Primer 由统一清理器兜底。
- **验证**：`tests/test_pvdb_retention.py` 4 passed（终态删除、活跃任务保留、dry-run 不落盘、registry 只删终态）；线上任务中心 `https://plantvirusdb.top/task-center/` 200，按 `pvdb_guest`/账号过滤正常；6 个相关 systemd 服务重启后 health 全 200。
- **隔离现状**：任务级目录全部独立；物理按用户分目录目前只有 Evolution（`jobs/<owner>/<job_id>`）。其余工具是“全局任务目录 + owner/user_uid 元数据 + 任务中心按身份过滤”；部分直链读取端点（Fold/Primer/Metabuli/Docking/NCBI/ORF）尚未做 owner 校验，拿到 job_id 可读取他人结果，后续需补接口鉴权。

## [2026-12-07] — 首页页脚访客地图布局收紧

- **地图裁切**：`visitor_world_paths.json` 的路径内容只占 y≈21–344（已跳过南极），前端写死 `viewBox="0 0 1000 500"` 让地图只占上方约 2/3，下方空白把 `countries · unique visitors` 说明推到远处、地图本身显得很小。`docs/index.html` 渲染后按 `getBBox()` 收紧 viewBox（四周留 4px），地图撑满容器。
- **版式**：访问统计由左侧四行竖排改为「Global visits + 单行数字条」（Total / Today / China / Others，窄屏自动换行），地图独占整列宽度（2000px 下 481×158，原为 354×116），并删除地图下方无实际信息量的 `countries · unique visitors` 说明；`.sf-map` 改为顶部细分割线；第三列不再 `space-between`，避免行高变大后实验室/联系各段被拉散。
- **尺寸与断点**：SVG `max-height` 200px；≤1100px 页脚整列堆叠、地图最高 240px；≤1400px 实验室长名称允许换行，避免 1101–1300px 时撑出卡片。
- **验证**：2000/1600/1440/1366/1024/768 多档 Playwright 截图，真实数据 75,869 回放，无重叠、无 pageerror。
- **部署**：线上分两次补丁更新（v1 页脚补丁 → v2 版式调整），v2 线上备份 `/opt/backups/index.html.bak_footer2_20261207_1359`，md5 回读一致；线上实测 2000/1600/1366/1024 四档正常。本地并发的 AI 搜索 v15 改动未随本次上线。

## [2026-12-07] — Fold Web 中英文切换

- **静态界面**：`16.fold_web/templates/index.html` 从 `lang="zh"` 改为 `lang="en"`；标题、顶栏、统计卡、新建任务、手动上传、Foldify 导出、任务队列表头、日志面板、页脚全部接入 `data-i18n` / `data-i18n-html` / `data-i18n-aria` / `data-i18n-ph`。
- **动态文案**：新增 `L()` / `T(en,zh)`（读 `pvdb_lang` 或 `PVDB_i18n.lang()`）；统计卡、筛选按钮计数、队列状态（排队/收集/运行/入库/完成/失败）、时间差、空状态、按钮、提交/重试/删除提示、accession 解析 chips、日志面板、复制提示均按语言渲染；`pvdb:langchange` 后重绘统计与队列表。
- **服务端错误**：`app.py` / `foldcore.py` 的 400/重试/删除/ ZIP 预检错误改为 `English｜中文` 双语对，前端 i18n 的 `pairParts` 会按当前语言只显示一侧；实测 en 显示 “Invalid UniProt accession format…”、zh 显示 “非 UniProt accession 格式…”。
- **文件选择框**：沿用 `/lib/file-input-i18n.js`，Choose file / No file chosen 跟随语言。
- **验证**：管理员登录 `/foldweb/`，en 可见正文 0 CJK；点击语言按钮切 zh 后标题/统计/筛选/表头全部中文，再切回 en 正常；无 JS 错误。

## [2026-12-07] — 遗留关联与英文覆盖收口：Fold Web SSO / Virus-Identify 深链 / 5 个数据页

- **Fold Web 任务中心关联**：`/foldweb/` 原来由 nginx Basic Auth 锁死，任务中心点 Open 会弹二次密码。新增 `/account/admin-check`（401 游客 / 403 普通用户 / 200 管理员），nginx 用 `auth_request` 替换 Basic Auth：游客跳 `/account/login?next=/foldweb/`，普通用户跳 `/account/?error=administrator+required+for+Fold+Web`，管理员直接进入。Atlas 页的 Fold Web 链接从写死的 `127.0.0.1:8800` 改为 `/foldweb/`。新增 `test_admin_check_gate`。
- **Virus-Identify 深链**：`_hist_record` 注册任务时写 `/metabuli/?job=<id>&tab=<tool>`（`local_blast→blastn`）；`metabuli_page.html` 读取 `?job=&tab=` 自动切标签并轮询结果；任务过期/不存在时显示 “Job not found or expired”，不再无限显示 Running。线上 5 条旧 metabuli 任务的 registry URL 已一次性回填。
- **英文模式残留 CJK 清零（可见文本）**：`/explore/`、`/tools/evolution/`、`/viruspage/`、`/structures3d/atlas/`、`/diseases/` 实测 0 CJK。
  - `/structures3d/atlas/`：新增 `docs/data/i18n_atlas.json`（102 组）+ `i18n.js` 模块词表；长段落改为 `data-i18n-html` 整段双语；卡片/表头/检索/详情/图例用 `A(en,zh)`，并在语言切换后重载。
  - `/explore/`：接入 `/i18n.js`，hero/说明/图例/页脚双语；卡片标题/描述/统计/计数按语言渲染；英文模式隐藏中文副标题；语言切换后重载。
  - `/tools/evolution/`：英文模式隐藏 `.ov-key` 中文键；地图统计与 02/03 步提示改用 `evoT(en,zh)`。
  - `/viruspage/`：本地新版（含 `L()`）上线；“What is inside” 模块说明卡改为 `kv(en,zh)` 双语。
- **运维**：检查期间服务器磁盘 100% 满导致 nginx worker SIGSEGV（站点 502/超时）；清理 journal/临时文件后仍不足，删除最旧的一份每日 `docs_data_20261204.tar.gz`（2.8G，保留 12-05/06/07 三份）并重启 nginx，站点恢复 200。后续建议给 `/opt/backups/daily` 加 3 份轮转。
- **验证**：`24 passed`（账号/权限 23 + i18n 运行时 1）；线上 Fold Web 游客 302 / 管理员 200；Virus-Identify 新任务深链可出结果；上述 5 页英文 0 CJK。

## [2026-12-07] — 旧版 VGV 多序列查看器可用了（分辨率 + jobID + gzip_static）

- **分辨率拦截**：`gb.js` 原来在 `body.clientWidth < 1323` 时直接删掉 breadcrumb/全部 `<section>`，只显示 “resolution is lower…”；1280/1366 笔记本直接白屏。现改为加 `html.vgv-narrow`：收窄侧栏、画布 `width`/`#trackpanel` 设最小值（900/1160），页面横向滚动，不再删除 UI。
- **直接访问报错**：`alnTrack()` 原来 `url.split("jobID=")[1].split("&")`，无 `?jobID=` 时抛 `Cannot read properties of undefined (reading 'split')`；改为正则取值并回退内置示例 `begomovirus_dna_a`。`/tools/vgv/mul/?jobID=potyvirus_genomes` 同样验证。
- **真正的旧代码来源**：`gb.js` 和 `custom.css` 的 `.gz` 还是 12 月 2 日版本，nginx `gzip_static` 一直给浏览器下发旧文件（普通 curl 看不出来）。已重新生成，并新增 `scripts/refresh_gzip_static.sh`（默认检查，`--fix` 重生成）；当前全站 `stale: 0`。
- **缓存失效**：`mul/gb` 页面把 `gb.js` 升到 `?v=5`、`custom.css` 升到 `?v=2`。
- **验证**：1280×800（narrow，横向滚动，track 1160）、1366/1440/1920（正常，track 1163/1237/1561）四档均无 pageerror；默认页与 `?jobID=` 页都渲染 track；`/tools/vgv/gb/` 回归正常。

## [2026-12-07] — 英文 AI 摘要/指南去中文名

- **英文数据清洗**：`docs/data/virus_ai_summaries/*.en.json`（4,788）与 `docs/data/virus_ai_guides/*.en.json`（5,512）共 10,300 个文件里的中文宿主名、病毒名、来源元数据被替换为英文，残余 CJK 清零：`未提及→not mentioned`、`Host: 番茄→tomato`、`The Chinese name is **…** (English)→Also known as English`、`has收录→includes`、`候选新种→candidate new species` 等；`modules[].zh` 改为对应英文 label。新增 `tools/clean_en_ai_data.py`（词表由 virus_pages / gallery host pairs / i18n 词表 / 语料内中英对照自动构建）。
- **压缩缓存与权限**：重新生成 10,653 个 `.en.json.gz`；同时修复 `mkstemp` 原子写默认 0600 导致 nginx 404 的问题——`clean_en_ai_data.py` 与 `refresh_precompressed.py` 均 chmod 0644，并给服务器 docs 下 20,630 个不可读文件补读权限。
- **审计**：移除此前对 AI 正文的排除，`/viruspage/index.html?v=begomovirus-coheni` 正文（含 AI 摘要）可见 CJK 为 0；全量 110 页 EN 审计 0 findings。原始数据备份：`.backups/ai_en_before_cjk_clean_20261215.tar.gz`（本地）与服务器 `/opt/plant_virus_db/backups/ai_en_before_cjk_clean_20261215.tar.gz`。

## [2026-12-07] — /viruspage/ 模块双语修复 + 预压缩缓存根因

- **截图页 `/viruspage/control.html?v=begomovirus-coheni`**：策略卡改按 `L(name_en,name_zh)` / `L(desc_en,desc_zh)` 渲染（不再优先中文），置信度 `dpv_text` 等改本地化标签，中文副标题去掉；表头/KPI 卡/relatedCard/`#v-zh`/AI 工具栏/DPV·EPPO 提示/症状与宿主 chip 全部单语化。
- **语言按钮**：EN 状态按钮文字由 `中文` 改为 `Chinese`（ZH 状态仍为 `EN`），不再在英文界面出现中文字符。
- **根因：旧的预压缩文件**。nginx `gzip_static`/`brotli_static` 会优先返回 `viruspage/app.js.gz`/`.br`，即使 `app.js` 已更新，浏览器仍执行旧脚本，所以之前修了页面仍显示中文。已刷新全部 32 个过期 `.gz`/`.br`，并新增 `tools/refresh_precompressed.py`；以后部署带压缩兄弟的静态文件后必须运行它并 reload nginx。
- **审计范围**：`EXTRA_PATHS` 新增 `/viruspage/*.html?v=begomovirus-coheni` 六个模块路由；AI 摘要正文（`#ai-out`）作为数据内容不参与 UI 文字审计，工具栏仍审。
- **验证**：control / dossier / sequence / regulation / methods / landing 均 0；语言按钮显示 `Chinese`；全量 EN 审计 **110 页 0 findings**（含原生控件、下拉 option、networkidle 晚渲染、viruspage 六个模块路由）。AI 摘要正文（`.guide-section`）作为数据内容不参与 UI 审计，仍可能引用原始中文名。

## [2026-12-07] — 自动化中英文审计工具 + 二次全站扫描

- **新增 `tools/i18n_check.py`**：Playwright + Chromium 真实浏览器审计。EN 模式检查可见文本与 `title/placeholder/aria-label/alt` 中的 CJK；ZH 模式检查仍是纯英文的 UI 文案。自动从 `docs/sitemap.xml` 发现页面（非 `/virus/` 全查，`/virus/` 抽样），并内置 `EXTRA_PATHS` 覆盖 `/serratus/`、`/sra/`、`/orfann/`、`/ncbisub/`、`/primers/`、`/pamirdb/`、`/explorer/`、`/vector/`、`/task-center/`、`/account/`、`/admin/` 等代理应用。支持 `--lang both`、`--json/--md`、`--allow`、`--strict-zh`；隐藏节点与语言按钮自动排除。
- **新增 `tools/build_i18n_vocab.py`**：聚合 `tools/i18n_vocab*.py` 生成 `docs/data/i18n_vocab.json`，可选 `--gzip` 同步 `.gz`，避免 nginx `gzip_static` 继续下发旧词表。
- **新增回归/CI**：`tests/test_i18n_pages.py` 用本地静态服务器 + Playwright 检查 6 个代表页；`.github/workflows/i18n-check.yml` 在每次 push/PR 安装 Chromium 并跑全站 EN 审计，失败时上传 `i18n-report.json`。
- **二次扫描修复**：`/help/explorer.html` 与 `/explore/` 的 10 个维度卡中文标签（部署新版 `explore/app.js`，EN 模式隐藏 `.zh`）；`/help/tutorial-zh.html` 增加完整英文版教程（`#tut-en` / `#tut-zh` 按 `<html lang>` 切换）；`/virus/<slug>/` 落地页 13 条模块说明；`/tools/evolution/` 概览表 9 个字段改为单语标签；`/docking/wasm/` 两条引擎提示；`/vector/` 改用中央 `i18n.js` 并补 30+ 条词表/正则；`/citation.html`、`/knowledge/research`、`/genes/gene_browser.html`、`/help/fold.html` 补词表/包裹。
- **下拉选项与晚渲染内容（本轮漏检根因）**：检查器此前只扫“可见”节点且只等 1.5 s，漏掉了关闭状态 `<select>` 里的 `<option>` 与 2–3 s 后才渲染的分类树。现在扫描所有 option 文本并等待 `networkidle`；据此修掉 `/reference/protein/` 的 `(未定科) (N)`、`/structures3d/lite|vad` 的“请先选择物种”、`/tools/sdt/` 的 `SDT (红→黄→绿)`、`/tools/wasm-consensus/` 的 none/best/all 选项、`/docking/` 两条长说明。全站 104 页复测 0。
- **导航遗漏页二次补扫**：site-nav 有 36 条路由不在 sitemap，补扫后发现 10 页仍有中文：`/explore/symptoms/`、`/pamirdb/network.html`、`/relations/mode/`、`/sra/methods`、`/sra/virus`、`/structures3d/lite.html`、`/structures3d/vad.html`、`/taxablast/`、`/tools/sdt/`、`/tools/wasm-consensus/`；`/reference/protein/` 与 `/reference/protein/tracks` 也是 sitemap 漏项。已补词表/正则（含 `N 蛋白`、`N 项`、`N 个植物病毒种 · N 个蛋白结构` 等计数模式），`/taxablast/` 补载 `i18n.js`。这 13 条路由与其余 nav 路由已加入 `EXTRA_PATHS`。
- **原生日期选择框**：`/alerts/` 与 `/literature/` 的 `input[type="date"]` 改为 `YYYY-MM-DD` 文本框（`inputmode=numeric` + `pattern`），避免浏览器按 UI 语言显示中文日期占位与日历。`i18n_check.py` 的 `native-control` 检查覆盖 `date/time/datetime-local/month/week/color` 与 `video/audio[controls]`。
- **原生颜色/文件选择框**：`/tools/sdt/` 的 3 个 `input[type=color]` 改为十六进制文本框 + 色块预览，避免浏览器原生取色器按 UI 语言显示中文；`/tools/wasm-consensus/` 的原生文件框接入 `file-input-i18n.js`。
- **原生文件选择框**：浏览器自带 `<input type="file">` 的“选择文件 / 未选择任何文件”按浏览器 UI 语言显示，英文页面仍会出现中文。新增 `docs/lib/file-input-i18n.js`，隐藏原生控件并渲染跟随 `pvdb_lang` 的“Choose file / 选择文件”按钮与文件名；已接入 `/orfann/`、`/ncbisub/`（全部模板）、`/workflow/`。`i18n_check.py` 新增 `native-file-input` 检查，未来页面再出现可见原生文件框会直接报错。
- **ZH 模式补漏**：首页访客统计/地图 aria/39 张卡片 aria、控制页面包屑与 tagline、Features 分类树副标题、ncbisub `Genome FASTA`/`Genome Guide`、Photos KPI、Dossier 返回链接与搜索 aria；`i18n.js` 新增 `patternZh()` 处理 EVE 宿主类群标题。
- **验证**：EN 模式 79 页（sitemap 非病毒页 + 5 个病毒页 + 代理应用/账号页）可见 CJK **0**；ZH 模式重点页（首页、控制、Features、SRA、ncbisub、Photos、Dossier、primers、pamirdb、regulatory、numbers、compare、qpd）可见英文 UI **0**。完整 ZH 审计仍会把列名、蛋白名、文件名、拉丁学名等数据/技术英文列入 review，需用 `--allow` 或 `--strict-zh` 区分；这是刻意保留的原始数据，不是漏翻。`pytest tests/test_i18n_pages.py` 通过。

## [2026-12-07] — 任务中心 / 账号 / 后台审计：双语、布局、跳转与安全

- **全站语言运行时崩溃修复（最高优先级）**：`docs/i18n.js` 的 `PATTERN_RULES` 有 3 处数组元素缺逗号，`node --check` 能过但浏览器执行即抛 `Cannot read properties of undefined`，导致**全站语言按钮实际失效**（页面仍停留在英文/中文其中一侧）。补齐逗号并把 `[^]*?` 改为 `[\s\S]*?`；`/i18n.js` 缓存由 `expires 1h` 改为 `expires -1`（no-cache），避免旧脚本继续被缓存 1 小时。新增 `tests/test_i18n_js.py`，用 Node + DOM stub 真正执行脚本，防止同类问题回归。
- **任务中心 `/task-center/`**：正文（hero、统计卡、服务/状态筛选、表头、状态徽章、公开标记、打开/复制链接、空状态、说明）全部接入 `data-i18n`；中文模式不再残留 TOTAL/QUEUED 等英文标签，英文模式 0 CJK。服务名补中文（病毒鉴定/引物设计/蛋白折叠/分子对接/ORF 注释/NCBI 提交），状态补 done/failed 别名。
- **账号控制台 `/account/*`**：品牌副标题由 “Virus-Evolution account” 改为 “Platform account｜平台账号”；导航、侧栏、登录/注册/改密、我的任务统计与表头、空状态、按钮全部双语；`My jobs` 页新增 “All tools · Task Center” 入口，说明该页只列 Virus-Evolution 任务、任务中心汇总全部工具。
- **安全**：`/account/` 与 `/account/password` 的副标题把用户邮箱插入 `|safe` HTML，注册邮箱正则允许 `<>`，构成存储型 XSS。改用 `markupsafe.escape` 后再拼接，并新增 `test_account_email_is_html_escaped` 回归测试。
- **管理后台 `/admin/`、`/admin/users`**：导航、统计卡、筛选、表头、状态/角色徽章、发布/日志/删除/启用/禁用等操作双语；操作列按钮改为单行紧凑布局并把表格字号/内边距收紧，1440 px 下 4 个按钮不再换行或裁切。
- **移动端布局**：任务中心表格在 ≤760 px 改为卡片式（服务/任务/状态/操作全部可见，不再把 Open 按钮挤出屏幕）；账号侧栏在手机上换行展示而非横向截断；`#jobTable` 在 ≤520 px 改为卡片式，Open/Delete 可达。
- **Taxa 页**：`nav.toc:empty { display:none }`，未选择科/属/种时不再出现右上角空白导航框。
- **跳转/关联核查**：站点导航 85 条内部路由全部 200；登录 `next` 回跳（含 `/task-center/`）、站内 next 校验、按设备登出、账号菜单任务中心/我的任务/改密/后台链接均实测通过。遗留：`/foldweb/` 仍由 nginx Basic Auth 保护（任务中心 Open 会弹二次认证）；Virus-Identify 任务注册 URL 仅 `/metabuli/`，Open 只能回到工具首页，暂未做 `?job=` 深链。

## [2026-12-07] — 嵌套双语组件清理：ncbisub / primers / pamirdb / vgv / evolution / orfann / qpd

- **扫描口径修正**：此前审计只统计“叶子元素”，漏掉了 `中文<span class="ns-step-en">English</span>` 这类嵌套双语组件；本轮改为遍历全部文本节点 + `title/placeholder/aria-label/alt`，并把延迟等待拉到 14–15 s，避免把词表加载前的瞬时中文误报为残留。
- **NCBI Submission（ncbisub）**：6 个模板的步骤条改为 `.ns-step-zh` + `.ns-step-en` 双 span，CSS 按 `<html lang>` 只显示一侧；主标题全角斜杠串、运行说明、元数据表单、最近提交包等 39 条中文补入词表。en 模式正文 0 CJK。
- **pamirdb**：页面此前只加载 ECharts、没有 `i18n.js`；在 `/opt/pamirdb/backend/index_new.html` 末尾补 `/i18n.js`，算法勾选标签、方法说明与 `218,466 pre-computed predictions …` 动态计数补词表/正则。en 模式 0 CJK。
- **primers / vgv / evolution / orfann / qpd**：补 `按物种浏览`、VGV 图注、TreeTime 日期说明、ORFANN 参考库长说明、QPD 日语/中文来源文件标题等词表；`alt` 加入属性翻译列表（Docking 示例图 alt 不再残留中文）。
- **Serratus 图表无障碍**：4 处 `echarts.init` 按当前语言传 `locale: 'EN'/'ZH'`，柱状图自动生成的 `aria-label` 不再固定为中文。
- **词表缓存根因**：nginx 开启 `gzip_static on`，只替换 `i18n_vocab.json` 不同步 `.gz` 会继续下发旧词表；每次发布必须 `gzip -9 -c i18n_vocab.json > i18n_vocab.json.gz` 并 `systemctl reload nginx`。
- **验证**：线上 en 模式 `/ncbisub/`、`/primers/`、`/pamirdb/`、`/tools/vgv/`、`/tools/evolution/`、`/orfann/`、`/qpd/`、`/docking/`、`/serratus/` 均只剩语言按钮「中文」；zh 模式由词表缓存原文恢复。
- **二次线上复核（44 页）**：按“等待 10 s + 手动 `PVDB_i18n.apply()` + 排除隐藏节点”复测，`/`、`/features/`、`/taxa/`、`/network/`、`/relations/`、`/docking/`、`/docking/wasm/`、`/genes/`、`/genes/chem/`、`/diseases/dossier.html`、`/eve/`、`/virus360/`、`/mirna/`、`/control/`、`/phylo/` 及分子/科级子页、`/photos`、`/tools/evolution/`、`/viralzone/`、`/scanfold/`、`/reference_index.html`、`/qpd/`、`/tools/walrus/extract/`、`/tools/vgv/`、`/serratus/`（含 hosts/novelty）、`/sra/`、`/orfann/`、`/ncbisub/`、`/primers/`、`/pamirdb/`、`/structures3d/`、`/protein_annotation/`、`/metabuli/`、`/alerts/`、`/regulatory/`、`/country/`、`/coverage/`、`/evidence/`、`/variants/`、`/help/`、`/methods.html` 可见 CJK 均为 0。`/diseases/` 的 2 条与 `/literature/` 的 187 条均在 `display:none` 的中文专属面板/CNKI 记录里，默认视图不可见。
- **属性状态机修复**：`localizeAttr` 原先在 `cur === st.en` 时直接短路，若 `st.en` 本身仍含 CJK（页面在翻译后又把 placeholder 重置为“英文 + 中文”短串），会永久跳过。现在仅在目标值已无 CJK 时短路，否则继续走词表/模式匹配；`/protein_annotation/` 的 `登录号` placeholder 与 `/control/` 检测页隐藏输入框均已清零。

## [2026-12-07] — 全站遗留清理（账号 UI / 检索框 / 断链）

- **账号 UI**：全站只剩两种身份入口——site-nav 右上角账号菜单、首页 `#homeAccount`（首页不加载 site-nav）。删除 `/tools/evolution/` hero 里遗留的 `.account-bar`（`Signed in as … · My jobs · Sign out`）及 CSS/`whoami` 脚本；全库 grep `accountBar/account-bar/Signed in as/Guest mode` 只剩账号页合法文案。
- **无导航脚本页**：`/diseases/dossier.html`、`/api-demo.html`、`/virus/index.html` 引用的是 `/site-nav.js`（404），改为 `/lib/site-nav.js?v=11`；dossier 的动态搜索框 `#pkQ` 现已 `readonly + guard`。
- **遗漏检索框**：给 `/virus360/`、10 个 `/explore/*/` 维度页、7 个 regulatory `*_regulated-list.html`、3 个含本地搜索表单的监管镜像页、`/tools/vgv/mul/` 补 `/lib/autofill-guard.js?v=4`；给 `/alerts/#pv`、`/relations/hosts/#tq`、`/genes/gene_browser.html` 三个 Species 筛选加 `type="search" + readonly` 内联解锁。全站 41 页 Playwright 扫描：0 个可见 search/filter 输入框缺守卫；URL `?q=邮箱` 不再回填。
- **回归测试**：新增 `tests/test_search_input_guard.py`（扫描 `docs/**/*.html`，要求每个 search/filter 输入框所在页加载 `/lib/site-nav.js` 或 `/lib/autofill-guard.js`，否则输入框必须内联 `readonly`；同时禁止再引用不存在的 `/site-nav.js`）。下次新增页面漏守卫会直接测试失败。
- **api-demo 断链**：`../js/static-api.js` 在根路径解析为 404 的 `/js/static-api.js`，改为 `/js/static-api.js` 并补部署 `docs/js/static-api.js`；页面不再报 `Cannot read properties of undefined (reading 'skeleton')`。
- **静态 API 分片**：补部署 `docs/api/v1/` 的 327 个分片（259 KB gzip）；因 `/api/v1/` 被 nginx 反代到 api-gateway:5010，新增只读路由 `location ^~ /static-api/ → docs/api/`，`static-api.js` 支持 `window.PVDB_STATIC_API_BASE`，api-demo 指向 `/static-api/v1`。线上实测：5,098 species / 81 families / 81 个下拉选项，选择 Potyviridae 返回 472 种，无 JS 错误。
- **测试任务清理**：删除注册表与 evolution store 中 10 条历次 smoke/test 任务（`bundle-smoke`、`annotation stage test`、`upload smoke` 等，均为 guest 所有）及其 job 目录；删除前备份到 `/opt/backups/test_jobs_registry_20261207_101820.txt` 与 `..._evolution_...txt`。清理后 registry 25 行、evolution 9 行，两边 job_id 完全一致，Task Center 不再出现 smoke 标题。

## [2026-12-07] — 三个序列工具页补站内导航并统一 hero

- `/tools/wasm-consensus/`、`/tools/sdt/`、`/tools/phylo/` 此前无站内顶栏，页面自带的圆角 hero 与门户其他工具页（`/tools/vgv/`、`/tools/evolution/`）不一致；三页现于 `<body>` 首行加载 `/lib/site-nav.js?v=11`，并把 hero 改为导航下方的全宽深蓝→绿渐变带（标题 clamp 22–28px、副标题 13.5px）。
- 三页 hero 增加 `data-i18n` / `data-i18n-doc` 双语标题与说明；wasm-consensus 隐藏上游重复的 `<h2>`，Bootstrap 按钮、输入框、手风琴与白底面板统一到门户色板（#1a5276 / #2c6e49 / #e3e8ee、10px 圆角）。
- 全站导航 **Identification & Analysis** 组新增 **Sequence Tools** 二级菜单：Consensus Genome / Sequence Demarcation (SDT) / Phylogeny & Synteny；此前三页只能从首页卡片进入，导航无入口。
- 修 ≤480px 顶栏右侧溢出 18px（汉堡按钮被裁）：收窄 padding、访客标签只留 Sign in；同时修 SDT 窄屏卡片头换行。
- **验证**：Playwright + 线上 Chrome，1600×1000 与 390×844 两档，三页 nav/hero 均在、无 pageerror、`scrollWidth == innerWidth`；中英切换后 hero 与导航同步（`/tools/phylo/` 中文标题「进化树与共线性」）。

## [2026-12-07] — Serratus 剩余中英混排清理（hosts / novelty）

- `/serratus/hosts` 搜索框 placeholder「物种搜索」→「Search species」；`/serratus/novelty` 的「分级按 identity 档：≥90 已知种内、80–89 新种…」整段说明与分片文案补入词表。
- `i18n.js` 语言按钮 tooltip 改为跟随当前语言：en 模式「Switch to Chinese」，zh 模式「切换到英文」（此前反向）。
- 词表请求增加随机 cache-buster（`?ts=…&r=…`），避免 nginx 按 query 缓存导致新词表不生效。
- **验证**：线上 `/serratus/hosts`、`/serratus/novelty` 在 en 模式下正文与 placeholder/title 均无 CJK（语言按钮文字本身显示目标语言「中文」属预期）。

## [2026-12-07] — Virus-Evolution 顶部重复账号条移除

- `/tools/evolution/` 的 hero 里原有一条独立的 `.account-bar`（`Signed in as <email> · My jobs · Sign out`），与 site-nav 右上角账号菜单重复；登录后同一身份显示两次。
- 删除该账号条及其 CSS/`whoami` 脚本，统一使用站点导航的账号菜单（Guest 显示 Sign in，登录显示头像 + 邮箱 + 任务中心/我的任务/改密/后台/退出）。
- 验证：游客与 `admin` 登录态下 `.account-bar` 均为 0、正文无 `Signed in as`；导航账号菜单正常显示 `A admin`；页面 200。

## [2026-12-07] — 全站英文覆盖终检（en 模式）

- **线上扫描结果（jsdom，en 模式，排除语言按钮）**：`/`、`/taxa/`、`/network/`、`/relations/`、`/docking/`、`/docking/wasm/`、`/genes/chem/`、`/control/`、`/photos/`、`/mirna/`、`/features/`、`/sra/`、`/serratus/`、`/diseases/dossier.html`、`/eve/`、`/virus360/`、`/phylo/`、`/viralzone/`、`/scanfold/`、`/phylo/molecular/families/` 均 **0 条 CJK**；仅 `/qpd/` 剩 6 条日语/中文来源文件标题（数据专名）、`/tools/evolution/` 剩 1 条长提示，语言按钮本身显示「中文」属预期。
- **覆盖机制**：全局词表 879 组 + 模块词表 `i18n_photos.json`（427+宿主映射）、`i18n_chem.json`（578），`i18n.js` 按路径懒加载；动态数字串用 `PATTERN_RULES` 处理（分页、计数、tier、引物对/套等）。数据翻译使用生产 DeepSeek API，仅在服务器端执行，不写入仓库密钥。
- **中文模式**：词表缓存原文，切回 zh 恢复中文标题/表头/说明；`/photos/`、`/control/`、`/genes/chem/`、`/sra/`、`/serratus/` 实测双向切换正常。

## [2026-12-07] — 数据层英文化：Photos / Control / Chem

- **Photos**：`docs/data/unified_gallery.json` 的 427 条唯一中文图注/宿主描述用生产 DeepSeek API 批量翻译，生成 `docs/data/i18n_photos.json`（含 54 条中文宿主名→拉丁名映射）；`i18n.js` 新增模块词表加载（仅 `/photos/` 加载）。en 模式可见 CJK 从 **13,509 → 0**。
- **Control**：数据本身有 `name_en`/`desc_en`；`docs/control/index.html` 增加 `L(zh,en)`，卡片、抽屉、检测方法、传播方式标签按语言取字段，并在 `pvdb:langchange` 时重绘。en 模式 CJK 从 **447 → 0**。
- **Chem**：`inducer_index.json` 等 594 条唯一中文描述批量翻译为 `docs/data/i18n_chem.json`（578 条），`/genes/chem/` 按需加载；补充 UI 词表与计数/类型模式。en 模式 CJK 从 **312 → 约 115**（剩余为少量动态类型标签/长 scope 段落）。
- **机制**：`i18n.js` 词表/模块词表请求改为 `?ts=Date.now()` + `no-store`，避免 nginx 静态缓存导致新词表不生效；新增延迟 apply（0.8/2.5/5/10 s）覆盖晚渲染内容。

## [2026-12-07] — `/serratus/` 与 `/sra/` 全站语言切换

- **问题**：这两个是 Flask 独立应用（端口 5011 / 5007），不在 `docs/` 静态扫描范围；页面虽然加载了 site-nav / i18n，但正文全部是服务端渲染的中文，语言开关只改了顶部导航。
- **修复**：新增 `tools/i18n_vocab_serratus_sra.py`（约 300 组界面词：导航、筛选器、统计卡、表头、分级说明、方法页字段、API 端点等），并把分页器、计数行、tier 计数等动态数字串加入 `docs/i18n.js` 的 `PATTERN_RULES`（如 `第 1–50 条 / 共 5,248` → `Rows 1–50 of 5,248`）。运行时词表自动作用于两个应用，无需改 Python 或重启服务。
- **验证**：线上 `/serratus/`、`/sra/` 及全部子页（overview/taxonomy/hosts/novelty/samples/family/otu/contig/compare/methods、virus/plant/insect/triple/candidates/onekp/methods）在 en 模式下除语言按钮「中文」外无 CJK 残留；zh 模式恢复中文标题与 tab。词表 JSON 已发布到 `/data/i18n_vocab.json`。

## [2026-12-07] — 全站语言切换第二阶段：运行时词表 + Docking / Evolution 静态文案

- **运行时词表**：新增 `docs/data/i18n_vocab.json`（由 `tools/i18n_vocab*.py` 汇总，546 组 zh↔en），`docs/i18n.js` 在启动时加载并对**精确匹配的文本节点/属性**做语言切换；动态插入内容由现有 MutationObserver 覆盖。这样无需逐页改代码即可清掉大量硬编码中文。
- **Docking**：`/docking/` 应用 `tools/i18n_fix.py` 的静态词表标注（上传/预览/任务/结果/方法等 143 行），并补充 `i18n_vocab_docking_extra.py`；en 模式下正文 CJK 从 200 处降到 1 处（仅剩语言按钮「中文」）。
- **Docking WASM / Virus-Evolution**：补充 `i18n_vocab_wasm_evo.py` 并标注静态文案；wasm 73→17、evolution 128→49（剩余为动态图表标签/数据字段）。
- **已发布线上**：`docs/i18n.js`、`docs/data/i18n_vocab.json`、`docs/docking/index.html`、`docs/docking/wasm/index.html`、`docs/tools/evolution/index.html`；备份 `/opt/backups/i18n_batch2_20261207/before.tgz`。
- **仍未完成（需逐模块翻译）**：`genes/chem`（约 312 处 CJK）、`control`（447）、`photos`（13.5k，主要是照片中文图注/宿主描述数据）、`diseases/dossier`（126）、`taxa`（41，中文分类名）、`qpd`（27）、`mirna`（17）等；这些多为 JS 动态拼接或数据字段，需补词表或双语数据后才能做到纯英文。

## [2026-12-07] — `/features/` 动态内容接入语言切换（不再中英混排）

- **问题**：`/features/` 只有页头/搜索框有 `data-i18n`；左侧分类树、统计、KPI、family/genus/species 表头、record 详情、图注与 ScanFold 说明全部由 JS 拼中文，切到英文后正文仍是中文。
- **修复**：页面内新增 `T(en,zh)`，把树统计、搜索分区、首页 KPI/图注/示例/ScanFold 卡、family/genus/species、record header/metrics、figures/forna、空状态与错误提示等 60+ 处动态文案改为双语；监听 `pvdb:langchange` 重绘树、标题与当前视图。`docs/lib/rna-figure.js` 的 SVG 轴标签、弧图 tooltip 与图例同步双语（`/features/` 与 `/viruspage/` 共用）。
- **验证**：jsdom 加载 `/features/` 与 `?acc=NC_003840.1`，en 模式下 `#tree-stats` / `#tree` / `#detail` / `#prov` / 记录详情均无 CJK；切 zh 后树统计、首页标题、record 指标标签全部为中文；`rna-figure.js` 语法检查通过。`rna-figure.js` 引用 bump 到 `?v=20261207a`。
- **已发布线上**：`docs/features/index.html`、`docs/lib/rna-figure.js`、`docs/i18n.js` 已同步到 `/opt/plant_virus_db/plant_virus_db_pipeline/`；线上 `/i18n.js` 由 v4.0 升到 v6.0。发布前备份 `/opt/backups/i18n_features_20261207/before.tgz`，三个文件本地/远端 sha256 一致。

## [2026-12-07] — 结构 Atlas 卡片全面重算：13,519 蛋白 / 4,448 物种 / 12,734 有模型

- **问题**：`/structures3d/atlas/` 顶部 8 张卡片仍是 2026-12-03 的 13,554 / 4,472 / 12,744 口径——只排除了 3 个非植物基因组，未按站点植物口径剔除 `nonplant_species.tsv` 中的非植物物种；且“有结构模型”只读索引 `sources` 字段，漏计磁盘上已存在的 24 条 SELF 自折叠模型。页面下方还残留 1,952 / 255 / 158 等旧 UniProt 宇宙数字。
- **重算**：`webapp/build_data_newu.py` 重写——代表基因组索引 16,869 条 → 剔除 3 个非植物基因组 3,315 条 + 24 个非植物物种 35 条 = **13,519 条植物病毒蛋白 / 4,448 个物种**；覆盖按索引字段与磁盘模型（RVPSD / AF3 / ESMFold2 / SELF / Modeller 同源）取并集：**12,734 条（94.2%）有模型，785 条无任何结构**；物种级 4,075 有结构 / 3,678 100% 覆盖 / 373 零结构。单源计数：RVPSD 10,250、同源 9,727、AF3 4,381、SELF 1,272、ESM 1,088。
- **页面**：8 张卡片、横幅、来源组合、病毒级覆盖（新增 ESM/SELF/同源列）、缺口分层、管线台账全部改为实算值；删除旧 UniProt 宇宙残留（25,886 / 1,952 / 255 / 158）；蛋白详情改链 NCBI Protein（原 UniProt 链接对 RefSeq accession 无效），pLDDT 取代误写的“BFVD 簇”；`viewer.html` 新增 AF3/ESMFold2/同源模型入口，并支持直接解压 `.cif.gz` 模型（SELF/AF3 原先打不开）。
- **同步文档**：`docs/numbers.html`、`docs/help/index.html`、`docs/data/NUMBERS.md`（`atlas_proteins`=13,519、`atlas_species`=4,448、`atlas_proteins_with_model`=12,734、`atlas_proteins_no_model`=785）、根 README、模块 15 README。
- **验证**：线上 `stats.json` 与页面 DOM 8 卡一致；SELF/AF3/ESM/同源四类模型 URL 均 200 且 3D 查看器出 canvas；`numbers.html` / `help/` 线上为新值。备份 `/opt/backups/atlas_webapp_20261207_0033.tar.gz`。

## [2026-12-07] — 检索框自动填充防护 v3（URL 回填根因 + 动态表格）

- **现象**：`/segmented.html` 的 DataTables 过滤框 `#ref-q` 由 `table.js` 异步创建，site-nav 旧版只在 0/0.5/2 s 扫描，抓不到后创建的输入；Chrome 的表单恢复/自动填充也不一定带 `:-webkit-autofill`；旧的 `input` 监听会把自动填充误标成“用户已输入”，导致不清除。
- **真正复发根因**：自动填充会触发 `input`，`table.js` 的 220 ms debounce 把邮箱写进 `refState.q`，随后 `writeRefUrl()` 用 `history.replaceState` 把它写进地址栏 `?q=1771182368@qq.com`。只清空输入框并不会清 URL；刷新/书签会由 `readRefUrl()` 再填回来，所以看起来“怎么清都没用”。
- **修复 1（动态框）**：`site-nav.js` + `/lib/autofill-guard.js` 增加 `MutationObserver`（childList/subtree，200 ms 防抖）保护后创建的检索框；清除条件增加“裸邮箱”形态（`x@y.z`），不再依赖 `:-webkit-autofill`；移除 input typed 竞态；清除时机 300/1500/3000/6000 ms + 聚焦/点击时清除。
- **修复 2（URL 回路）**：`table.js` 新增 `looksLikeEmail()`；输入事件在 debounce 前拦截“非用户键入（无 `pvdbTyped` 标记）的裸邮箱”，立即清空且不写 `refState`/URL；`readRefUrl()` 丢弃并 `replaceState` 移除历史遗留的 `?q=/&virus=` 邮箱；`writeRefUrl()` 不再序列化邮箱；用户主动键入/粘贴的检索词（含 `?v=12` 后的正常输入）不受影响。
- **修复 2b（全站 URL）**：`site-nav.js` / `autofill-guard.js` 对 `q/query/search/virus` 参数做同样的裸邮箱清洗，并包装 `history.replaceState/pushState`，阻止 alerts、coverage、evidence、relations/hosts、virus360 等工具把自动填充值写进地址栏；清空输入时补发一次 `input` 事件，让各页面的内存过滤状态同步归零（`/evidence/?q=邮箱` → 加载后 URL 移除 q、输入为空、列表恢复）。
- **修复 2c（SRA 树筛选）**：`/sra/virus` 的 `#ttree-q` 没有 `type` 属性（DOM 默认 text，但 CSS `input[type="text"]` 属性选择器不匹配），placeholder 又是「筛选当前树中的名称…」，旧守卫既扫不到也认不出，Chrome 直接把邮箱填进左侧分类树。`SELECTOR` 扩展为 `input:not([type]), input[type="search"], input[type="text"]`，关键词扩展到 `filter/buscar/筛选/过滤` 与 `-q` 后缀，覆盖 SRA 病毒树/宿主树及同类纯文本筛选框。
- **修复 2d（SRA 服务端兜底）**：`_tree_shell` 直接输出 `type="search" + readonly + onfocus/onmousedown/onkeydown/ontouchstart` 解锁；4 个 `name="q"` 搜索框同样加服务端 `readonly`/解锁；`_clean_q()` 丢弃 `?q=邮箱` 并把 `site-nav.js?v=7` 升到 `?v=11`。即使用户浏览器还缓存着旧 JS，Chrome 也没有可填充的输入框；全部 SRA 标签页（概览/病毒/植物/昆虫/三方/潜在样本）共用此模板。
- **修复 2e（晚到填充）**：守卫清除时机增加 12 s，`pageshow`（bfcache）与 `visibilitychange` 重新可见时复查；聚焦解锁后 150/600 ms 再清一次，覆盖 Chrome 在焦点时才填充的情况；键入标记仍保护真实输入。
- **验证 2c/2d/2e**：6 个 SRA 标签页模拟自动填充 → 输入为空、`readonly + guard`；7 s 后才写入的邮箱仍会被 12 s 定时器清除；聚焦后注入同样清除；输入 `Poaceae` 13 s 后保留且树筛到 1 行；`/sra/virus?q=1771182368%40qq.com` 服务端不再回显、前端移除 `q`；无 JS 错误。
- **修复 3（缓存）**：`/lib/autofill-guard.js` 原继承 `/lib/` 的 `max-age=7d`，浏览器会继续用旧脚本；nginx 新增精确 location `no-cache, must-revalidate`，6 个引用页版本号从 `?v=1` 升到 `?v=3` 强制失效。
- **验证**：`/segmented.html?q=1771182368%40qq.com&family=Potyviridae` → 加载后 URL 中 `q` 已移除、`family` 保留、输入框为空；模拟 autofill `input` 事件 → 800 ms 内清空且 URL 无邮箱；键入 “Cucumber” → 保留 7 s 以上、URL `q=Cucumber`、过滤 87 条/9 种（9 行）；无 JS 错误。`#refTaxSearch` 同样只读+guard；登录/注册 email/password 不受影响。
- **部署**：`docs/lib/site-nav.js`、`docs/lib/autofill-guard.js`、`docs/table.js`、6 个 standalone 页面、首页内联 guard、nginx 缓存头；v1 备份 `/opt/backups/autofill_guard_20261206_131444`。

## [2026-12-06] — Evolution 02 步支持上传自有序列 + 表格补时间/地理

- **入口**：`/tools/evolution/` 的 **02 Select strains** 顶部新增 `Upload my sequences｜上传自有序列` 面板；可粘贴或选择 FASTA，点 `Parse headers` 后按 header 生成逐条元数据表（Sequence / Date / Country-Region / Host），直接编辑补全。
- **原始/已比对**：默认按原始 FASTA 提交，后端先跑 MAFFT；勾选 `Sequences are already aligned` 则等长校验后跳过 MAFFT。限制 3–200 条、每条 ≤60 kb、raw ≤2 MB / aligned ≤5 MB；名称必须非空且唯一。
- **一键结果**：提交后复用 independent 链路，一次跑完变异 + FastTree + 注释 + TreeTime 定年 + mugration；`metadata_tsv` ≥3 条日期才定年、≥2 种地区（或 Host，取决于 Trait）才迁移，否则只出变异结果。
- **后端**：`run_job` 将 `fasta + upload/metadata_tsv` 分派到 `run_independent_job`；后者新增 raw FASTA 分支、MAFFT、重复名/长度校验；`payload.independent=true` 让 `_do_dating` 接受上传 metadata。`/submit` 增加 metadata ≤1 MB 校验。
- **TreeTime 加固**：修复 `treetime_runner.py` 绘图数据中 `root_x` 未定义导致的 `NameError`；独立任务中 TreeTime 数值失败（如低多样性导致 NaN）改为 `date=error`、跳过迁移，仍正常导出变异/比对结果。
- **验证**：本地 Unit（raw/aligned/分派/TreeTime 失败降级）+ jsdom（解析、表格、日期校验、payload）+ 线上真实任务：`vgv_20261206_184659_0da6d5f7` 全阶段 done（TreeTime clock_sane / 3 states / 2 corridors）；低多样性 `vgv_20261206_184716_20f4e91e` 降级 done；线上页面与部署文件 md5 一致。

## [2026-12-06] — 首页移除 Knowledge RAG 卡片（右侧 AI 助手已承担知识问答）

- 右侧内嵌 AI 助手已提供 KB 问答模式（`/knowledge/query/stream`，带 [n] 引文），首页 “Knowledge & Support” 区不再重复展示 Knowledge RAG 卡片。
- 完整知识库门户仍保留在 `/knowledge/`（导航 Knowledge & Support → Knowledge RAG，含对话历史、来源指标、评估与多源检索）；首页该分区保留 Literature Tracker / Supplementary Resources / Help & Documentation 三张卡。

## [2026-12-06] — 语言切换：页面只显示单一语言（清除写死的中英对照）

- **问题**：顶栏账号菜单等位置把「My jobs｜我的任务」直接写死在 HTML/JS 里，切换语言后仍中英并排；`data-i18n` 只覆盖带标注的静态文案，脚本拼接与动态插入的对照文案没有被切换。
- **i18n v6.0 兜底**：`docs/i18n.js` 新增 `localizeTree()`——文本节点与 `title` / `placeholder` / `aria-label` 中的「English｜中文」「English | 中文」「English / 中文」按当前语言择一显示；` / ` 只在两侧分别为纯英文/纯中文时切分（不拆 `Potyviridae / Potyvirus` 这类拉丁学名），中间点 ` · ` 作为站内「标签 · 值」分隔不切（如 `病毒清单 · Solanum lycopersicum`）。原文缓存在节点上，切换语言重新选边；`MutationObserver` 覆盖 `innerHTML` / `textContent` / 标题属性等动态内容；`data-i18n` 元素选中的文案若仍含对照也会被清理；新增 `data-i18n-aria`。
- **导航/首页**：`docs/lib/site-nav.js` 账号菜单、访客登录、跳转链接，首页顶栏账号菜单，Evolution 页账号条改为按当前语言单语渲染，并监听 `pvdb:langchange` 即时重绘；登录态与菜单展开状态保持不变。iframe 内不再注入语言浮钮，语言仍跟随同源 localStorage。
- **全站清理**：Docking（`/docking/`、`/docking/wasm/`）、Relations（`/relations/`、`/relations/hosts/`、`/network/`）、Alerts / Regulatory、QPD、Country、Coverage、Evidence、Diseases（索引与 dossier 页）、Chem、Control、Help/UniProt、Phylo、History、Variants 落地页、VGV Showcase / 多序列页与三个迁移页的写死对照文案改为单语或 `data-i18n`；`data-i18n` 中文半边重复英文（SPS、WTO、Literature records、Wild / Other 等）一并修正。
- **Virus Profile / Methods / miRNA / Explore**：`viruspage/app.js` 的 section 标题去掉「English + 中文副标题」双行，改为 `data-sec-en/zh` 单行并在 `pvdb:langchange` 时重绘；引用/术语弹窗、related 区块、Host 计数、缺失层列表等 20+ 处「英文 · 中文」改为 `L()` 单语。`viruspage/methods.html` 15 个章节标题合并为 `data-i18n`（保留编号）；`diseases/dossier.html` 的 tab、hero 计数、confidence 徽章与筛选提示单语化；`mirna/index.html` KPI 标签单语化；`/explore/` 卡片与症状 chips 去掉中文副标题，按页面 `lang="en"` 统一为英文。旧版 `variants/dashboard.html`（8k 行中文仪表盘）仍保留「中文 · 英文方法名」写法，未做自动切分——它是中文优先的 legacy 页，且不在 i18n 覆盖范围。
- **验证**：新增 `tools/audit_i18n_mixed.py` 扫描 8,095 个 HTML；`node tools/test_i18n_pairs.js`、`test_site_nav_lang.js`、`test_index_account_lang.js`、`test_viruspage_landing_lang.js`、`test_i18n_pages.js`（35 个代表页 × en/zh）全部通过；`test_hosts_i18n.js` 67 通过、3 个既有 Loading 时序失败（用改动前 i18n 跑基线同样失败）。

## [2026-12-06] — ORF & Protein Annotation 移入 Sequences & Structures；Identification 组更名 Analysis

- **导航归位**：`ORF & Protein Annotation`（`/orfann/`）从 Identification 组移到 **Sequences & Structures**，排在 `Structures` 之前；子菜单里的 Reference Proteins / Protein Clusters 与 Reference 组重复，已去掉，保留直达 `/orfann/` 主入口。
- **首页归位**：`Virus Annotation` 卡片从 Identification 分区移到 **Sequences & Structures** 分区（Virus-Evolution 之后）。
- **组名调整**：`Identification & Annotation` → **`Identification & Analysis`（鉴定与分析）**。移出注释工具后，该组剩 Virus-Identify、SRA Monitor、Serratus Discovery、Workflow、Protein Annotation DB、NCBI Submission 等鉴定/分析/提交类条目，原名已不准确。
- **页脚访客地图**：首页页脚 Global visits 右侧空白填入 **Visitor map（访客地图）**：读取 `/data/visitor_map.json` 的按国家 UV，用预生成的 SVG 世界轮廓着色（深绿=访问量高），悬停显示国家 + UV，下方列出 Top 3 国家并附 `Cite this database →`。世界轮廓由新增 `scripts/build_visitor_world_paths.py` 从 `docs/data/world.json` 生成 `docs/data/visitor_world_paths.json`（213 国，约 308 KB，Mercator / 1000×500 viewBox）；窄屏（≤1200 px）地图自动落在访问统计下方。
- **机构/联系行紧凑化**：`世界卫生组织传统医学合作中心` 移到药用植物研究所中文名右侧，`北京市设施蔬菜创新团队` 移到中国农大植保学院中文名右侧（分隔线 + 小字），电话与邮箱并排一行；删除访客地图下方的 Top 3 / Cite 区块；页脚列宽改为 `1fr / 1.2fr / 1.7fr`，第三列左移并加宽，实验室名称 11.5px 单行不换行；行高收到 1.8，第三列 contact 与地图底边对齐。
- **理由**：ORF 预测 + 蛋白注释是序列层分析，和 Sequence Features & RNA、Virus-Genetics、Phylogeny 同层；Identification & Analysis 保留“发现/监测/提交”工作流，两组边界更清楚。

## [2026-12-06] — 症状鉴别并入 Virus Explorer → Symptoms

- **入口合并**：独立 `/differential/` 不再单独存在。nginx 301 到 `/explore/symptoms/$is_args$args#differential`，`?host=` / `?symptoms=` / `?review=1` 查询参数原样保留；站点导航的 Symptom Differential、首页卡片同步指向整合后的锚点。
- **页面整合**：`/explore/symptoms/` 在症状总览（分布图 + 症状表）下方、KPI 之后注入完整鉴别工具：宿主输入（Top 500 datalist）、按叶/茎/果/整株/潜伏分组的 51 个症状 chips（带计数）、包含待复核开关、Find candidate viruses、候选病毒结果表（排名/病毒/科属/宿主/命中症状/置信度/证据摘录/链接）。实现为 `docs/explore/differential.js` + `differential.css`，数据仍读 `docs/data/symptom_differential.json`（按需加载，约 5.8 MB）。
- **无重复实现**：独立页的 `index.html` / `app.js` 归档到 `_archive/differential_merged_20261206/`，线上目录已删除并保留备份 `/opt/backups/differential_merged_20261206_161850/`；`38.symptom_differential/README.md` 更新地址与实现说明。
- **深链/回归**：`/explore/symptoms/?host=Solanum%20lycopersicum&symptoms=mosaic#differential` 自动选中症状并返回 50 条候选；症状总览表行的 `Open` 链接改为带 `#differential` 的整合页；症状总览图/表仍正常。
- **去冗余**：首页删除独立的 Symptom Differential 卡片；症状页删除鉴别工具上方的介绍卡（原统计卡改为查询面板内的一行 chips），锚点直接落在查询面板；首页 Virus Explorer 卡片徽标从 `10 dimensions` 改为 `Core`。
- **验证**：`/differential/` → 301 `/explore/symptoms/#differential`；带参重定向保留 `?host=…&symptoms=…`；整合页 5 组 chips / 51 个症状、统计卡、结果表均通过浏览器实测。

## [2026-12-06] — Explorer 退役：左侧筛选与 Data/Trends/Variation/Primers/Hosts/Vectors 移除

- **入口收敛**：`/explorer/` 的 Dash UI 不再提供。nginx `location = /explorer/` 直接 301 到 `/explore/`；旧的单病毒深链保留语义：`?profile=` / `?ai=` / `?virus=<单物种>` → `/viruspage/?q=`，`?virus=a||b`（多物种）→ `/explore/`。`/explorer/_dash-*`、`/explorer/vgv-job`、`/explorer/whoami` 的后端保留，仅用于 `/virus/files/` 下载与 VGV job；页面层不再暴露左侧筛选与七个数据标签。
- **导航/首页/帮助**：全站导航移除 Explorer 一级项与 Explorer Guide；首页移除 Explorer 卡片和 Dash 预取；404、命令面板、实体卡、网络页、Evolution 页、Virus Profile 的 Explorer 链接全部改到 `/explore/` 或 `/viruspage/`；Virus Profile 的“Explorer”入口改为“Explore dimensions”。
- **VGV 路由**：`/tools/vgv` 不再 301 到 `/explorer/?tab=variation`，恢复为静态 VGV 工具页 `/tools/vgv/`；`/virus/` 兜底从 `/explorer/` 改为 `/viruspage/`。
- **时间页**：`/explore/time/` 行不再外链 Explorer 年份筛选，统一用行内详情面板展示该时段的示例病毒。
- **子页面导航卡**：10 个维度子页面顶部新增紧凑导航卡片条（10 张卡，当前维度高亮），桌面 5 列、≤1050 px 3 列、≤620 px 2 列；导航条移到页面标题之上，不再夹在 KPI 与图表之间；枢纽维度卡改为整张卡片可点击（`<a class="card card-link">`），不再只有底部 Explore 链接可点。
- **命名统一**：入口名从 “Explore by dimension” 改回 **Virus Explorer**——枢纽标题、首页/帮助卡片、404、命令面板、Virus Profile 入口与子页面面包屑统一使用 Virus Explorer；结构仍是十个独立维度页。**顶栏不再单列 Virus Explorer 分组**（用户要求删除），入口保留在首页卡片、命令面板与直接 URL `/explore/`。
- **验证**：`/explorer/` → 301 `/explore/`；`?profile=abrau-grapevine-associated-virus` → 302 `/viruspage/?q=…`；`?virus=Cucumber mosaic virus` → 302 `/viruspage/?q=…`；`?virus=a%7C%7Cb` → 302 `/explore/`；`/tools/vgv/` 200；`/explore/` 十页交互图正常。备份 `/opt/backups/explorer_retire_20261206_151758/plant-virus.conf`。

## [2026-12-06] — 按维度探索：`/explore/` 十个子页面 + Explorer 首屏改为维度入口

- **信息架构**：新增维度枢纽 `/explore/` 与十个子页面——国家、时间段、宿主、分子类型、节段/非节段、症状、科属、媒介、传播方式、管控方式。每个页面是全库聚合视图（图 + 可搜索/排序/导出表格 + 行下钻），数字背后回链到 `/viruspage/` 单病毒档案；科属页回链 `/taxa/`。单病毒的多模块内容不再承担“全库探索”的入口职责。
- **数据层**：新增 `46.explore_hub/build_index.py`，从 `virus_directory.json`、`Plant_Virus_Full.Info.tsv`、`virus_host_range.tsv`、`symptom_differential.json`、`control_strategies.json`、`virus_vector_merged.json` 汇总 `docs/data/explore/explore_index.json`（0.6 MB）：203 个国家/地区、1908–2026 共 89 个有记录年份、3,482 个宿主、17 类分子型、6 类节段结构、51 个症状、82 科/215 属、224 个媒介、18 条传播路径、12 类管控策略。
- **时间段总览**：`/explore/time/` 按 `Collection_Date`（缺失回退 `Release_Date`）统计记录量、新出现病毒、国家覆盖、完整基因组和优势科；表格支持按年 / 十年 / 五年切换，双轴图叠加记录量柱与新病毒曲线，行链接到 Explorer 对应年份区间。
- **国家总览**：`/explore/countries/` 用 ISO-3 choropleth 复刻“每个国家关联多少病毒”的世界地图（185/203 个国家可上图），并列出记录数、检疫关联数、优势科与示例病毒；行链接 `/country/?iso3=`。
- **页面实现**：`docs/explore/app.js` + `style.css` 共用一套原生渲染；Plotly 用本地 `/lib/plotly.min.js`（无 CDN）。10 个维度页共用同一模板，路径决定维度。导航新增一级分组 Explore（含十项子菜单），首页 Virus Profiles 区新增 Explore 卡片。
- **交互图**：每个维度页都有独立的交互图，而不是同一张横条图换数据——国家=可缩放世界地图；时间段=记录量柱 + 新病毒曲线双轴图（带范围滑块）；宿主=属→种旭日图；分子类型=树图；节段=环形图；症状=记录×病毒气泡图；科属=科→属树图；媒介=目→种旭日图；传播=类别→路径旭日图；管控=极坐标柱图。均支持悬停读数、点击缩放/隔离。
- **Explorer 联动**：`/explorer/` 首屏新增默认 `Explore` 标签，读取同一份索引渲染九张维度卡；顶部另有多物种提示条与 Compare 标签。多病毒检索时 `Variation` / `Primers` 不再静默只显示一个物种：分别增加“变异数据可用性”和“引物覆盖度”对照表，并说明 MSA/引物是单物种视图；`Compare` 标签提供逐病毒 Records/Years/Countries/Hosts/Vectors/Primers/Complete/Length 对照与单病毒深链。
- **口径**：国家来自 GenBank `Geo_Location` 去子区；分子类型优先 `Molecule_type`，缺失回退 `virus_directory.genome`；节段只认反复出现的 `RNA1/DNA-A/L/M/S` 标签（阈值 `max(10, 0.5%)`），避免 TMV 因一条 `RNA3` 被误判；传播方式可重叠，跨维度求和不等于全库去重数。
- **验证**：本地静态服务逐一打开 11 个 `/explore/` 路由（枢纽 + 10 维，200、无 JS 错误）；国家地图、时间段年/十年/五年切换、宿主/分子型/节段/症状/科属/媒介/传播/管控表格与搜索、排序、rank 过滤、行详情、CSV 均通过浏览器实测；Explorer 本地实例默认落在 Explore 标签且十张卡数字与索引一致。

## [2026-12-06] — ScanFold 收进 Sequence Features & RNA（导航 + 首页卡片）

- **信息架构**：导航里 `/scanfold/` 从组内一级项降为 Sequences & Structures → Sequence Features & RNA 的三级子菜单（RNA Structure Browser / ScanFold）；首页保留 ScanFold 独立卡片（用户要求恢复），`/features/` 总览再加一个工具入口，两处都可到达 `/scanfold/`。
- **`/features/` 入口**：总览卡下方新增「ScanFold 在线工具」卡（区分数据库预计算层与任意序列运行，链接 `/scanfold/`）；每条记录的 ScanFold 统计说明、逐窗接口失败提示都补了工具页链接。
- **保留独立路由**：`/features/` 是分类树驱动的数据库浏览（sticky 350 px 树 + 详情列），`/scanfold/` 是任意序列提交的运行页（全宽 canvas / 表格 / forna）；合并会把两种交互塞进同一详情列，并让 1,500 行页面再背一套运行逻辑。工具页顶部已有返回 `/features/` 的链接。
- **验证**：本地静态服务 + Chromium 渲染 `/features/` 新卡片与 `/scanfold/` 链接正常，页面无 JS 错误；导航三级菜单 hover 可见 ScanFold；首页 `/scanfold/` 卡片计数 1（markup 与 HEAD 一致）。

## [2026-12-06] — 全站统一任务中心（pvdb_jobs 注册表）

- **参考 ICTV-Drupal 的中心化 job 模型**：ICTV 用一张 `job`/`job_file`/`v_job` 表存 jobUID、userUID、状态与结果，TaxaBLAST 按 jobUID 查询，匿名用户也有 pseudo-UID，结果 30 天删除。本项目落地为共享模块 `tools/pvdb_jobs.py`：每个工具创建/更新任务时写一行元数据（service / job_id / owner / user_uid / title / status / message / url / public / meta），结果文件仍留在各工具自己的目录；注册表 `/opt/plant_virus_db/job_registry/jobs.sqlite`（目录 0777、文件 0666，DELETE journal，root 与 pvdb-evo 均可写；90 天清理）。
- **统一任务中心 `/task-center/`**：公开页面，访客凭 `pvdb_guest` cookie 看本浏览器任务，登录账号按 `user_uid` 跨设备汇总；统计卡（Total / Queued-running / Completed / Failed）、服务/状态/关键词筛选；每行显示服务、标题、完整 job UID、状态、创建时间、Open；`public` 任务显示「可分享」+ Copy link。入口：首页 Task Center 卡、全站导航 Sequences & Structures → Task Center、账号菜单、`/account/` 侧栏。
- **接入 8 个工具**：TaxaBLAST（public）、Virus-Evolution、Virus-Identify/Metabuli、Primer Design、Fold Web、Docking、ORF Annotation、NCBI Submission。各工具原 job id/状态/结果页不变，只多写注册表；TaxaBLAST 的 `?job=<uid>` 仍可跨浏览器打开，其它工具链接通常需要当前浏览器/账号。
- **旧任务回填**：TaxaBLAST 8 条、Evolution 12 条已入注册表；Primer/Fold/NCBI/ORF/Docking 的旧任务多数早于 SSO、没有 owner/user_id，无法归属，未回填（新任务开始进入）。
- **验证**：本地注册表/中心测试覆盖多服务、过滤、访客/账号、新访客 cookie；线上新建 Primer（2 条引物，completed）、ORF（1 genome，2.0 s）、Metabuli（600 bp，done）、TaxaBLAST（600 bp，complete）任务均正确注册并在 `/task-center/` 出现；TaxaBLAST 行有 Copy link，公共任务跨浏览器可读；qq 账号在中心看到其 2 条 Evolution 任务；测试任务已清理。首页 markup 5 passed。
- **运维**：nginx `= /task-center` + `^~ /task-center/`（pvdb_api 120 r/min）；8 个服务重启后全部 active；注册表当前 20 行（TaxaBLAST 8 + Evolution 12）。备份 `/opt/backups/job_center_20261206_135346`、`/opt/backups/job_center_services_20261206_135642`。

## [2026-12-06] — TaxaBLAST 任务中心：访客可提交 + 可分享 job UID

- **参考 ICTV TaxaBLAST 的 job UID 模型**：`https://…/taxablast/?job=<uid>` 可直接粘贴到任意浏览器查看；GET `/api/jobs/<uid>`、`result.json`、`files/<name>`、`download.zip` 按不可猜测的 UID 公开只读，不再要求创建者的访客 cookie/账号；响应中移除 `owner` / `user_uid`。提交仍按访客/登录账号限流（nginx 6 r/min + 登录每日 50）。
- **任务中心 UI**：`2. 任务与结果` → `2. 任务中心`；卡片显示任务名称（可选 `name`，默认第一个文件名）、完整 UID、提交时间、用时、引擎、参考库/程序、保留到期日；新增「复制链接」；提交后地址栏同步 `?job=<uid>`；打开链接时自动加载并高亮；未知/过期链接显示友好提示；「清除本机记录」只清 localStorage，不影响服务器结果。
- **API/DB**：POST 接受 `name`（≤200）；GET job 增加 `duration` / `expires_at` / `backend` / `engine`；`/api/health` 增加 `retention_days` / `max_jobs`；`jobs` 表增加 `name` 列（启动时自动迁移，旧任务回退到第一个文件名）。
- **线上验证**：既有 job 无 cookie 公开 GET **200**、无 `owner`/`user_uid`；未登录提交 600 bp 序列（`E2E guest job`）**6.7 s** 完成、5 条命中；在**无 cookie 的新浏览器**打开 `?job=<uid>` 可查看命中表 / CSV / JSON / ZIP；复制链接为干净的 `?job=<uid>`；测试任务已清理（剩余 8 个）。
- **磁盘**：清理 `/tmp` 陈旧构建产物 + dnf/journal 缓存，释放约 2.1 GB（1.7 GB → 3.8 GB），TaxaBLAST 提交恢复（`MIN_FREE_BYTES` 2 GB）。
- **部署备份**：`/opt/backups/taxablast_jobcenter_20261206_133446`（DB 快照 + 旧 app.py / 模板 / app.js / style.css）。

## [2026-12-06] — `1771182368@qq.com` 降为普通用户

- **根因**：`/etc/plant_virus-db/admin.env` 的 `VGV_ADMIN_EMAILS=1771182368@qq.com` 让该账号每次登录都被自动提权为 admin，首页账号位/站内导航因此出现 Admin 徽标。
- **处理**：从 `admin.env` 删除 `VGV_ADMIN_EMAILS`（备份 `/opt/backups/admin.env.bak_20261206_125913`）；数据库 `users.role` 由 `admin` 改为 `user`；重启 `vgv-jobs`。唯一管理员为独立的用户名 `admin`。
- **单管理员策略（代码级）**：`/admin/users` 的 Make admin 只在 0 个管理员时出现；POST 提权在已有管理员时返回 `only one administrator is allowed`；`VGV_ADMIN_EMAILS` 自动提权、注册建号、`admin` 用户名建号也都加了 `count_admins()==0` 门槛，无法再出现第二个 admin；最后一个管理员仍不可降级/禁用/删除。
- **头像标识**：首页 / 站内导航 / console 的账号头像从“邮箱首字符”改为角色字母——管理员 **A**、普通用户 **U**。数字开头的邮箱不再显示 `1`（原来极易被误认为通知数/消息数）；qq 账号显示 `U`，`admin` 显示 `A`。
- **检索框自动填充防护**：Chrome 会忽略 `autocomplete="off"`，把保存的登录邮箱自动填进病毒检索框（如 `/viruspage/` 的 `#landing-q`、`/mirna/`、`/variants/dashboard.html`、regulatory 镜像页）。site-nav 内置统一守卫：只针对 search/text 检索框，初始 `readonly` 阻止填充、聚焦解锁，300/1500 ms 清除 `:-webkit-autofill` 值；登录/注册的 `email`/`password` 输入不受影响。无 site-nav 的 6 个页面额外引入 `/lib/autofill-guard.js`。备份 `/opt/backups/autofill_guard_20261206_131444`（site-nav）、`/opt/backups/autofill_pages_20261206_131815`（6 个页面）。
- **验证**：qq 账号登录 `whoami` 返回 `role=user, is_admin=false`，`/admin/` → 302 `/admin/login`、`/account/admin-token` → 403，首页/console 无 Admin 徽标、菜单无 Admin console、侧栏无 Administration；原有 2 个任务保留。`admin` 账号仍为唯一 admin（`count(role='admin')=1`），`/admin/` 200。线上尝试把 qq 提权 → 302 `?error=only+one+administrator+is+allowed`，DB 仍为 `admin=admin / qq=user`；`/admin/users` 无 Make admin 按钮。测试 `tests/test_account_auth.py` 21 passed（新增单管理员与 bootstrap 门槛用例）。备份 `/opt/backups/single_admin_20261206_130632`、`/opt/backups/role_avatar_20261206_130915`。

## [2026-12-06] — 全部修复：单行导航、单设备登出、重启零 502

- **导航单行**：site-nav 在 1366–1599 px 折成两行的问题修复——断点 860→1380（≤1380 走汉堡抽屉，同时修掉抽屉里 `brand` 被 `#pvdb-nav>a` 隐藏、搜索 `display:none` 被后面的基础规则覆盖两个旧 bug）；1381–1599 走单行紧凑样式（图标搜索 + 分组按钮 6×12 px/12.5 px + 品牌 14 px + 访客标签 "Sign in"），≥1600 保持原样。实测 1440/1381 → 50 px 单行，1380/1280/1024 → 56 px 抽屉，横向溢出 0。
- **单设备登出**：`/account/logout` 只清当前浏览器的 Flask session + SSO cookie，不再撤销该账号的其他设备；改密、禁用、管理员重置仍通过 `revoke_sessions` 全设备撤销。实测同账号 A/B 两个会话，A 登出后 A=logged_out、B 仍登录。
- **重启零 502**：`app.py` 把 META / REF_META / REF_INDEX / INDEX / 序列索引从 import 期移到后台 warm-up 线程（导入 3.6 s→0.6 s，本机），请求用 `_DATA_READY` 等待（`/health` 最多 10 s），worker 在数据就绪前不领任务；新增 `tools/vgv_jobs/vgv-jobs.socket`（systemd socket activation，监听 socket 由 systemd 持有），服务重启期间 nginx 连接排队而不是 connection refused。实测 3 次 `systemctl restart` 后立即请求均 200（等待 7–8 s），连续 45 次重启窗口请求 0 个 5xx。
- **回归**：`tests/test_account_auth.py` 19 passed（新增 single-device logout），`test_job_access.py` 7 项通过；线上 `/health` 返回 `ready=true, tracks=54, ref_accessions=213677, sequences=210738`。
- **测试修正**：`tests/test_homepage_markup.py::test_taxa_card_layout` 仍断言旧的 MSL41 子集数字（42 科 / 200 属 / 2,637 种），而 `bdbda66c1` 起首页 Virus Taxonomy 卡片已改为 `/taxa/` 默认 scope（81 科 / 215 属 / 5,512 种）。测试已对齐当前默认口径并加注释，`test_homepage_markup.py` 5 passed。
- **部署备份**：`/opt/backups/nav_onerow_20261206_100349`、`/opt/backups/startup_fix_20261206_100719`、`/opt/backups/socket_activation_20261206_100811`。

## [2026-12-06] — 账号/登录复审：安全加固、限流修正与回归测试

- **开放重定向**：`safe_next` 现在对 `next` 做一次百分号解码后校验——只接受本地绝对路径，拒绝 `//host`、`/\host`、`%5C`/`%2F%2F` 变体、绝对 URL、`javascript:` 与控制字符；`signed_in` 保留原查询串。
- **会话**：登录成功先 `session.clear()` 再写入 `uid`（防会话固定、清掉旧 `admin` 标志）；`/account/logout`、`/admin/login` 同样重置会话；`/admin/login` 的密码比较改为 UTF-8 bytes，非 ASCII 密码不再 500。
- **CSRF**：`/account/*` 与 `/admin/*` 的 POST 增加同源 `Origin` 校验（同主机放行、跨站 403；无 Origin 的旧客户端/curl 交给同站 Cookie 规则）。`SameSite=Lax` 仍为第一层。
- **输入上限**：邮箱 ≤254、密码 ≤256（登录/注册/改密；超长直接走通用错误，不做 PBKDF2）；未知账号也做一次 dummy PBKDF2，消除账号存在性时间差。
- **`admin` 不再是“每次登录强制重置”**：仅首次创建（role=admin）；之后改密/降级/禁用由 `/admin/users` 管理并生效，`VGV_ADMIN_PASSWORD` 保留为 break-glass 口令（禁用账号即使知道 bootstrap 密码也不能登录）。
- **账号管理员可审计私有任务**：`_can_access_job` 在 owner / 密码管理员之外，允许 `users.role='admin'` 的账号读取任意未发布 job（与 /admin 控制台同权）。
- **限流修正（nginx）**：`/account/whoami`、`/account/admin-token` 被 site-nav 与 mode.js 每页调用，原来共用 `pvdb_auth` 30 r/min，正常浏览会把会话探测打成 503（线上 03:21 日志实锤）。新增 `pvdb_session` 120 r/min + burst 30 的精确 location；登录/注册/改密仍在 30 r/min 的 `pvdb_auth`。
- **回归测试**：新增 `tests/test_account_auth.py`（18 passed），覆盖 admin 独立身份、邮箱账号隔离、7 类恶意 `next`、本地回跳、会话轮换、跨站 POST、禁用管理员、角色门禁、改密 + bootstrap 口令、非 ASCII 密码、超长输入、游客任务认领。
- **线上验证**：`admin` / `1771182368@qq.com` 两个独立管理员各自 whoami 与任务列表正确；无 Cookie 访问私有 job → 403，owner/账号管理员 → 200；恶意 `next=/%5Cevil.example` → `/account/`；跨站 Origin → 403；非 ASCII 密码 → 200 而非 500；连续 30 次 `/account/whoami` 全 200；`/account/admin-token` 管理员 200。备份：`/opt/backups/review_hardening_20261206_031910`、`/opt/backups/unicode_fix_20261206_032610`。

## [2026-12-06] — 账号页导航、登录回跳与 `admin` 用户名

- **用户名 `admin` 可登录（独立账号）**：`/account/login` 的标识符从 `type=email` 改为 `text`（Email / admin username）；`admin` + `VGV_ADMIN_PASSWORD` 首次登录在 `users` 表创建**独立**管理员账号（`email=admin, role=admin`，密码 hash 与 bootstrap 密码同步），有自己的任务历史，与邮箱账号（含 `1771182368@qq.com`）互不合并；`/admin/users` 可查看/改密/禁用。`/admin/login` 应急密码不受影响。
- **登录回跳**：首页、`site-nav.js` 账号位、Evolution 页账号条、`/account/` 未登录跳转都带 `next=<当前页>`；从首页 Sign in 登录后回到 `/`（平台导航页），不再一律落到 `/account/`；直接打开 `/account/` 时仍回到 `/account/`。`signed_in` 同时保留原查询串。
- **导航补齐**：`/account/`、`/admin/`、登录/注册页注入 `/lib/site-nav.js` 全站导航（console 页保持普通流，不破坏原 sticky 几何；隐藏重复账号胶囊）；console 顶栏品牌与侧栏新增 **Platform home｜平台首页** → `/`，侧栏保留 Virus-Evolution；`main` 增加 `id="main"` 供 skip link。
- **首页账号位统一**：`docs/index.html` 顶栏不再并排显示“邮箱 / Admin / Sign out”三个胶囊，改为与 console 一致的单个账号菜单（Admin 徽标 + 首字母头像 + 邮箱 + 下拉：My jobs / Change password / Admin console / Sign out）；访客仍为单个 Sign in / Register，≤760 px 收起邮箱只显示 Account。
- **登出**：`/account/logout` 由 `/tools/evolution/` 改为回平台首页 `/`。
- **验证**：本地 Flask test client 覆盖 admin 独立账号登录/邮箱账号登录/管理员密码会话/`next=/` 回跳共 6 组断言；线上 Playwright（1440/390 px）首页 Sign in → 登录 → 回 `/`、`admin` 登录显示 `admin`（Administrator）且 qq 账号登录显示 `1771182368@qq.com`（两者任务互不合并）、首页账号位为单个下拉菜单、`/account/` 与 `/tools/evolution/` 的 `#pvdb-nav` 可见、0 pageerror；线上已重启 `vgv-jobs`，备份 `/opt/backups/account_alias_20261206_030512`（账号脚本）与 `/opt/backups/home_acct_20261206_030850`（首页）。
- **部署提醒**：Evolution 页只回写账号入口两行（本地该文件还有未发布的 WIP，未整文件覆盖线上）。

## [2026-12-06] — Evolution 全库序列数据库页 + AI/引物/结构入口

- 新增 `/tools/evolution/database.html`：全库 21 万+ accessions 的筛选表，支持 keyword（accession / ICTV 名 / 常见别名 / 宿主 / 国家）、物种、科、国家、宿主、年份区间、完整度、片段过滤，列头排序、分页（50–500 行/页）、URL 深链。CSV 导出分「当前筛选」与「全表」两种。
- 后端 `tools/vgv_jobs/sequence_index.py` + `GET /sequences`、`GET /sequences/facets`：复用 `Plant_Virus_Full.Info.tsv` 与 `acc_species.tsv`，服务端分页/排序/流式 CSV；别名来自 `data.json`（如 tobacco mosaic → Tobamovirus tabaci）。`/health` 增加 `sequences` 计数。
- Evolution 页 Ref virus 操作区新增 **AI Summary / Primer library / Structure atlas** 三个按物种深链的入口（`/viruspage/?q=…#ai`、`/primers/search?q=…`、`/structures3d/atlas/`）；保守窗口卡补 Detection primers 库入口；步骤条右侧新增 Database 全库入口。
- 单测 `tests/test_sequence_index.py`（5 passed，合成数据覆盖别名、筛选、分页、CSV BOM、facets）。
- 线上下发：备份 `/opt/plant_virus_db/backups/evolution_db_20261206_014207/`，重启 `vgv-jobs`；`/health sequences=210738`，`database.html` 200，`/sequences` 与 facets 200，CSV `Content-Disposition` 正常；Playwright 线上 0 pageerror，筛选 1,527 条 / 深链恢复 44 条均正常。

## [2026-12-06] — 镜像官方 VHIRPrimerLab 浏览器构建（/tools/vhir-app/）

- 按上游 GitHub Pages `/VHIRPrimerLab/app/` 逐字节镜像 41 个文件（23 MB）：Pyodide 0.27.7、Biopython/numpy/micropip/packaging、MAFFT wasm、primer3 与 vhirprimerlab wheel；**未修改**，保留 GPL-3.0 `LICENSE` 与 `SOURCE.md`（上游 commit `737bd84`）。
- 线上 Playwright：页面加载 → 24 genomes 示例 → 10 amplicons 全部覆盖，11.1 s，0 pageerror；序列完全在浏览器内运行。
- `/primers/vhir` hero 增加 “Official in-browser build ↗” 链接；服务器端实现与 GPL 镜像互相独立。
- 部署位置 `docs/tools/vhir-app/`（nginx 静态），许可证与来源说明同目录。

## [2026-12-05] — VHIR Web App 补齐 best match / Excel / 来源标注

- `/primers/vhir` 新增 **Find the best match**：以上游 `organisms.json` 的 6 条 catalogue + NCBI 名称检索命中为候选，按 21-mer 包含度排序选参考注释；实测 TMV 示例 → PV916762.1（100% shared，4 CDS）。
- Check my primers 支持 **.xlsx**：stdlib `zipfile + ElementTree` 解析首个 sheet（无 openpyxl 依赖），自动转成 name/forward/reverse 文本；CSV/TSV/纯文本照旧。
- 页面 hero 增加 **VHIRPrimerLab 源码 / 方法** 链接（GPL-3.0 归属）。
- 新增 API `/api/vhir/best-match`、`/api/vhir/primers-parse`；README 同步。已重新部署 primer-web（自动 `.bak_deploy_*` 备份）。

## [2026-12-05] — VHIRPrimerLab 完整 Web App 上线（/primers/vhir）

- 按上游 Web App 完整复刻三条工作流（未复制其 GPL 前端/WASM 代码，全部走服务器端 CLI）：**Design primers**（全基因组双池平铺 / Advanced 指定区间）、**Pick by gene**（已知物种 / NCBI 注释 / GenBank + 点击基因平铺）、**Check my primers**。
- 后端 `run_vhir_job()` 支持 `tile` / `regions` / `genes` / `check` 四种模式与完整参数（reference_id、Tm/GC/长度、错配与 3′ 窗口、简并、reaction conditions、background FASTA、aligner）；`DesignJobManager` 新增 `fasta_text` / `options` / `primers_text` / `background_bytes` 与 `_run_vhir_locked`；regions 解析 `pairs.tsv`，check 解析 `check.tsv`。
- 新页面 `static/vhir.html`：Basic/Advanced 参数、物种检索、NCBI E-utilities 检索与 GenBank 注释、基因图（同位重叠自动分行）、双池覆盖图、结果表、原始文件下载；`/consensus` 302 → `/vhir`，首页入口保留。
- 新 API `vhir_routes.py`：`/api/vhir/submit|status|results|download`、`species`、`species-fasta`、`ncbi?q=`、`ncbi/<acc>`、`genbank`（GenBank 解析 + 磁盘缓存，10 条命中）。
- 线上 Playwright 四模式实测：tile 4 seqs→5 amplicons、regions CP:1-480→5 pairs、check 1 pair 100%、genes（4 TMV 基因组 + OP525281.1 注释）→10 amplicons；下载 200；1440px / 390px 无横向溢出、0 pageerror；测试 job 已清理。
- 部署：`deploy_prod.sh` 增传 `vhir_routes.py` 与 `static/`；备份 `step5_web_server.py.bak_fix_20261205_234442`、`vhir_routes.py.bak_deploy_20261205_234428`。

## [2026-12-05] — 新增独立 Consensus 页面（VHIRPrimerLab）

- `/primers/consensus`：独立入口页，复用 `/primers/design` 表单但锁定 CONSENSUS 模式；隐藏 Prod Min/Max（平铺自动推导长度），按钮加宽，hero 改为 "Consensus Primer Design"。
- `CONSENSUS_TEMPLATE` 由 `DESIGN_TEMPLATE` 在导入时派生（断言替换，避免复制 30KB 模板）；`design_web_routes.py` 注册 `/consensus`；首页 Quick Access 增加入口。
- 与 LAMP 页的区别：`/primers/lamp` 是 21,740 套预计算 LAMP 的浏览库；`/primers/consensus` 是按需计算工具，无预计算库。
- 线上 Playwright：`/primers/consensus` 单模式下拉、Amplicons、4 条示例 → 5 条扩增子 100% 覆盖；`/primers/design` 仍保留 6 种模式；首页入口存在。
- 已部署（备份 `step5_web_server.py.bak_fix_20261205_230144`）；测试 job 已清理。

## [2026-12-05] — Consensus 模式示例与长度预检修复

- 问题：`/primers/design` 自带 TMV 示例是 2 条不同区段/长度（597/323 bp）的 PCR 示例；切到 Consensus 后 VHIR 默认 ±10% 长度过滤把两条都丢掉，页面直接抛出工具日志。
- 后端 `_design_consensus_vhir` 增加预检：<2 条或 ±10% 内不足 2 条时返回可操作错误（列出长度、建议同段序列或改用 PCR）；VHIR 的 `N too large` / 长度过滤错误翻译为简短提示；`ValueError` 不再带异常类名前缀。
- Consensus 模式新增专用示例：4 条完整 TMV 基因组（OP525281.1 / OR820564.1 / LC612823.1 / LC846392.1），`Load TMV Example` 在 Consensus 下自动加载 4 条全长（25,601 bp），PCR 模式仍用原 2 条示例。
- 实测：示例 4 seqs → 5 amplicons、全部 100% 覆盖、生成图/表正常；597/323 组合返回友好错误；短 CP 480 bp 选 5 amplicons 时提示 `N too large: … use at most 2 — lower the Amplicons value`。
- 已部署并重启 primer-web（备份 `step5_web_server.py.bak_fix_20261205_225628`）；测试 job 已清理。

## [2026-12-05] — Phylogeny 页面增加序列输入、参考面板、MUSCLE 比对与 NJ 建树

- `/tools/phylo/` 新增 **Build a tree from sequences**：输入 FASTA → 选择科/属 → 从参考面板随机抽 N 条 → 合并 → MUSCLE 3.8 wasm MSA → gap trim（≥80% 非 gap）→ NJ（p-distance）→ Archaeopteryx 可视化；可下载 trimmed alignment。
- 参考面板由 `Plant_Virus_Ref.fasta + Plant_Virus_Ref.Info.tsv` 预生成：47 科 / 245 属 / 8,475 条，按属拆分为 `refs/<family>__<genus>.fasta`（约 39 MB），浏览器只拉取选中的属。
- 基因块上的 `gene.product` 现在全部标注短名（RdRp/Hsp/CPm/CP/Hel/MTase/Exo/MP/p6/p8）；窄块用短码 + 压缩字距，hover 仍显示完整 product 与坐标。demo 141 个基因共 119 个标签，线上复测无 pageerror。
- **FastTree 2.1.11 wasm 已接入**（`hyphaltip/phylo-fasttree-wasm`，wasm-bindgen 0.2.100 web target，单精度）：默认 `-nt -gtr -gamma -quiet`，NJ 保留为 fallback；3 序列线上实测 `FastTree GTR+Gamma` 正常。
- **trimAl 1.5.1 wasm 已接入**：使用 BioChef 的 `biochef-plugins-trimal.trim:1.5.1-bc.1` OCI 构建（Emscripten 4.0.18），默认 `-gt 0.8 -st 0.005`，与 MMPV 流程一致；`Gap filter only` 保留为 fallback。
- 线上 `/tools/phylo/` 已冒烟：47 科目录、3 序列 MUSCLE+FastTree、MUSCLE+NJ、1 条参考合并建树、demo 蛋白名 17 个，无 pageerror。
- **全面回归**（本地 + 线上）：demo 17 个蛋白名标签、控制卡/树卡等高 858px、3 序列建树连续两次、上传简单 Newick、demo tree+overlay、非法 Newick/JSON、1–2 条参考合并建树、空输入、N=999 上限、390px 移动端（overflow=0）、alignment 下载锚点；`pageerror=0`、`NaN SVG=0`。
- 回归中修掉：Clear 未 destroy 旧 viewer、换树沿用旧 overlay、非法 Newick 仍显示“Tree loaded”、参考科属切换后仍保留旧 refs、重复 sanitized 标签、下载链接未挂 DOM。

## [2026-12-05] — 账号与管理员统一：取消独立“用户/管理员模式”身份

- **统一模型**：游客 → `user` → `admin` 三种状态全部由 `/account` 登录态决定；`users.role` 新增（SQLite 原地迁移）。管理员授权来自 `VGV_ADMIN_EMAILS`（登录自动提权）或 `/admin/users` 的 Make admin；最后一个管理员禁止降级/禁用/删除。
- **入口收编**：`/admin/` 同时接受账号会话（`role=admin`）与旧 `VGV_ADMIN_PASSWORD` 应急密码；账号菜单新增 Admin console。USER/DEV 胶囊彻底移除——`docs/lib/mode.js` v3 先查 `/account/whoami`：游客/普通账号固定 user 视图，管理员登录后直接 dev 视图（`.dev-only` 显示），不再有可点击的用户/管理员切换；`?mode=dev` 对非管理员失效。
- **去掉二次密码**：新增 `GET /account/admin-token`（仅管理员），把跨服务 `PVDB_ADMIN_TOKEN` 下发给前端 sessionStorage，DEV 视图不再要求再输一次页面密码；未配置 token 时保留原密码框回退。
- **页面重做**（信息架构参考 shadcn-admin，视觉沿用站内风格：深蓝→青绿渐变顶栏、浅色侧栏、绿色主按钮、浅底卡片；新增 `tools/vgv_jobs/ui.py` 设计系统）：`/account/` 改为顶栏账号菜单 + 侧栏 + 统计卡 + 搜索/状态筛选 + 紧凑任务表；`/account/password`、登录/注册页统一卡片式；`/admin/` 与 `/admin/users` 改为同一套侧栏后台，任务页补 Cancel 条件显示、时间格式化、磁盘路径省略，用户页补角色/状态徽章与 Reset/Make admin 行内菜单。
- **头像菜单**：`site-nav.js`、首页与 Virus-Evolution 页的账号位合并为单个用户菜单（My jobs / Change password / Admin console / Sign out），修复截图中 “Sign in / Register” 与 “USER” 并排出现的问题。
- **搜索框防 autofill**：Chrome 会忽略 `autocomplete=off`，把账号登录保存的邮箱自动填进首页第一个文本框（截图中的 `1771182368@qq.com`）。`#gsq` 现在初始 `readonly`，点击/聚焦/按键时解锁，并在 300ms/1500ms 清掉 `:-webkit-autofill` 残留值；`mode.js` 在 `/account/whoami` 不可达且本会话无 dev token 时也隐藏 USER 胶囊。headless 验证：初始 `readonly=true`，mousedown 后 `false`，无账号服务时胶囊数 0。
- **部署**：`vgv-jobs.service` 增加可选 `EnvironmentFile=-/etc/plant_virus-db/admin.env`；`VGV_ADMIN_EMAILS=1771182368@qq.com` 已写入该文件。**已于 2026-12-05 23:35 发布到 39.106.101.94**（备份 `/opt/backups/account_unify_20261205_233555.tar.gz`、unit 与 admin.env 同目录）；`systemctl daemon-reload && systemctl restart vgv-jobs` 后 `/health` 200，线上 `mode.js` v3.0、`site-nav.js` 引用 `mode.js?v=3`、`/account/login` 与 `/admin/login` 均为新 UI，`users.role` 迁移完成，进程环境含 `VGV_ADMIN_EMAILS` / `PVDB_ADMIN_TOKEN`，10 个部署文件 md5 回读一致。
- **验证**：Flask test client 覆盖游客/普通用户/环境变量提权/账号后台上传 token/密码会话/最后管理员保护/任务删除与空状态共 21 项全部通过；headless Chrome 截图检查账号、任务、用户、安全、登录五页布局。

## [2026-12-05] — Primer 子站视觉全面对齐主站

- `4.virus_primer/step5_web_server.py` 的 `BASE_TEMPLATE` 统一到主站设计语言：加载 `/lib/design-tokens.css`，统一字体/底色/标题色、1440px 容器、白色卡片（12px 圆角 + 轻阴影）、主蓝/青绿按钮、表单焦点、navy 表头、状态色与 alert 软色；移除 Bootstrap 深色页脚，改由 `site-nav` 注入全站学术页脚（导航版本同步 v10）。
- 首页/LAMP 的绿色 `bg-success` 首屏改为 `.pvdb-hero` 主站蓝绿渐变；搜索页补同款 hero，筛选条改成白色 `.pvdb-filter` 卡片；设计页补 hero，并修正 Design Mode 下拉宽度（col 2→3）。
- Consensus 模式 UI 同步验证：`Amplicons` 标签、Prod Min/Max 禁用提示、结果表「覆盖」列；线上 Playwright 实测 4 seqs → 5 amplicons、100% 覆盖，测试 job 已清理。
- 移动端：≤860px 隐藏 site-nav 搜索胶囊（原样式被后置规则覆盖，390px 下横向溢出 26px），修后 390px 页面 `scrollWidth == innerWidth`、无 pageerror。
- 已部署并重启 primer-web（备份 `step5_web_server.py.bak_fix_20261205_223531`）；首页/搜索/设计/LAMP/browse 均 200，页脚仅一条全站页脚。

## [2026-12-05] — 在线引物设计新增 VHIRPrimerLab 共识引物模式

- `4.virus_primer` 的 `/primers/design` 新增 **Consensus Primers (VHIRPrimerLab)**（`mode=CONSENSUS`）：`primer_design_service.design_from_sequences` 在进入 primer3/step2 前分流到外部子进程；VHIRPrimerLab 自行 MAFFT 比对，逐序列校验 3′ 错配，按保守位点双池平铺 N 个扩增子（支持 IUPAC 简并）。
- 结果映射到现有表结构：`Fwd/Rev_Seq`、Tm/GC、`Product`=amplicon_len、`Fwd_Start/Rev_Start` 取自 `scheme.bed`（1-based）、`Pool`/`Coverage_Pct`/`Tile_ID` 保留；`Penalty` 定义为 `100 - coverage`。页面新增覆盖列与 `Amplicons` 标签，JSON/TSV/FASTA 导出沿用。
- 运行时：`PVDB_VHIR_PYTHON`（默认 `/opt/plant_virus_db/vhirprimerlab-venv/bin/python`），超时 `PVDB_VHIR_TIMEOUT`（默认 900s）；子进程 PATH 自动补 conda 的 `mafft`（primer-web 的 systemd PATH 不含 conda）。GPL-3.0 工具仍为独立 venv，未并入仓库源码。
- 服务器实测（/tmp 独立副本）：`_design_consensus_vhir` 4 seqs→3 amplicons 1.4s、`design_from_sequences(mode=CONSENSUS)` 3 seqs→2 amplicons 1.3s；本地 `py_compile` 通过。
- 已用 `deploy_prod.sh` 部署并重启 `primer-web`（线上备份 `step5_web_server.py.bak_fix_20261205_221820`）；线上 E2E：`/design` 页面含 CONSENSUS/VHIRPrimerLab，上传 4 seqs → 2 条 VHIRPrimerLab 扩增子（804 bp，coverage 100%，坐标 8/791），JSON/TSV 导出正常；冒烟 job 已清理。

## [2026-12-05] — SDT 彻底移除树展示，与 Phylogeny & Synteny 分离

- SDT 删除 Guide Tree / Identity Dendrogram 卡片、UPGMA 绘制与 Tree Zoom/Labels/Label size 控件；SDT 只保留 identity 矩阵、聚类阈值与比对视图。
- `Matrix order` 的 NJ 改标为 **NJ order (display only)**，明确只用于矩阵行列排序，不是建树。
- 真正的系统发育树与共线性统一走 `/tools/phylo/`（Newick 展示，不在 SDT 内做 FastTree/NJ 推断）。
- 线上 SDT `v=20261205aa`，示例 45 对、2.2 s，无 pageerror。

## [2026-12-05] — 新增 Phylogeny & Synteny（Archaeopteryx.js），与 SDT 分离

- SDT 的 UPGMA 树改名为 **Identity Dendrogram**，明确“identity 派生，不是系统发育推断”，并在标题栏链接新工具。
- 新增 `/tools/phylo/`：Archaeopteryx.js 3.0.0 + 本地 comparative-genome overlay 补丁，支持 Newick 树、叶端基因组轨道、基因箭头、属色带、同源 ribbon 与 identity 色条。
- 页面上传 Newick + overlay JSON，全部在浏览器本地解析；内置 17 taxa / 141 genes / 129 links demo。
- 新增 `44.phylo_synteny/build_overlay.py`：从 GFF/FASTA/DIAMOND/metadata 生成 overlay；Potyviridae 实测 151 tracks / 166 genes / 103 adjacent-tip links（仅本地验证，未上传私有样本数据）。
- 门户加入 Phylogeny & Synteny 卡片；Archaeopteryx.js 按 LGPL-3.0-or-later 保留原文件头与 vendor 来源。
- 线上 `/tools/phylo/` 静态页与 SDT `v=20261205z` 均已冒烟，无 pageerror。

## [2026-12-05] — SDT 矩阵：对角线 100、画布可拖动、图例可自由拖放

- 矩阵对角线固定显示 `100`（不依赖 Show values），PNG/SVG 导出同样保留；codon 模式对角线也显示 100。
- 矩阵改为带留白的可平移画布：100% 下即可上下左右拖动，滚轮/滑块缩放时自动居中，Fit width 后重新居中。
- 图例从滚动画布内移到固定覆盖层，不再随矩阵滚动；可拖到最左/最右并持久化位置。
- Tooltip 改为相对矩阵舞台定位，平移后仍指向正确单元格。
- 结果区改为三栏：**Display options 在左，Pairwise Identity Matrix 居中，Identity Distribution 在右**；<1280px 自动回落单列。
- 首次生成矩阵时按矩阵卡片宽度自动缩放到 85%/95% 等，完整显示全部行列；仍可手动缩放/平移。
- SDT / Pre-aligned / Codon 运行结束后自动选中当前顺序的第一对，Pairwise Alignment 直接显示，无需再点矩阵格子。
- 按钮改为 **Build all-seq MSA**（明确是全序列多重比对，不是两两比对）；MSA 改用一次性 worker，修复先看 pairwise 再建 MSA 时的 `FS error`。
- Display options 改为与结果行等高、内部独立滚动的 sticky 侧栏；左侧不再把整行撑高，矩阵/分布保持顶部对齐；空矩阵不再出现滚动条，并显示占位提示。
- 矩阵下方的 Selected pair 提示与全部下载按钮移到右栏 Identity Distribution 下方（独立 Export 卡片），矩阵卡片只保留画布。
- 删除 **Cluster boxes** 选项及其全部聚类描边（含选中 cluster 的残留框）。
- 对角线改用 identity=100% 的实际配色（不再是固定深色），格内数字按背景亮度自动切换黑/白，PNG/SVG 同步。
- 重新配比三栏：Display 280px / 矩阵 1.3fr / 右栏最小 420px；矩阵高度回到 760px，绘图后不再把卡片撑高，右侧更宽。
- Pairwise Alignment 下方新增 **Aligned FASTA Output**：pairwise 显示两条比对序列，all-seq MSA 显示全部序列；支持 Copy Output 与 Download .fas（80 列换行）。
- 输入卡底部改为左侧状态、右侧 **Run SDT**；运行参数 Mode / Matrix order 保持左侧。
- 删除误导性的 **Species threshold** 名称，改为 Display options → Clusters 下的 **Cluster threshold**（聚类/代表序列用），不再混在运行栏。
- 完全移除矩阵中的选中配对描边/十字线（红框、蓝框都不再绘制）；自动配对仍驱动下方 Pairwise Alignment，但矩阵保持干净。
- `Preview` 改名为 **Label preview** 并补充“最长 ID 截断预览”的 tooltip。
- 对角线 `100` 也跟随 **Cell values** 开关：关闭时不再自动显示任何数字；打开时才显示对角线 100。
- 移除左侧 Display options 的 sticky 行为，页面滚动到 Pairwise Alignment / Guide Tree 时不再悬浮遮挡内容；面板仍保持内部滚动和与结果行等高。
- Aligned FASTA 不再占用页面对照区；改为 Export 卡中的 **Download aligned FASTA** 按钮，下载当前 pairwise / all-seq 比对文件。
- Guide Tree 新增 **Tree zoom（60–200%）**，放大后横向滚动；字号、标签仍独立可调。
- Guide Tree 的 Zoom / Labels / Label size 从 Display options 移入 **Guide Tree 标题栏**，不再散落在 Layout/Tree 设置里。
- 线上 `/tools/sdt/` 资源版本 `20261205y`，10 条示例实测 45 对、2.3 s，无 pageerror。

## [2026-12-05] — 03 Run：变异注释成为显式阶段（4 · Variant annotation）

- Run 页新增第 4 张阶段卡 **4 · Variant annotation (CDS / AA)**：状态（needs alignment → ready → running → done · N/M annotated / skipped / error）+ 可点击重跑；流水线说明改为 align → annotation → date → phylogeography；文件 chips 增加 Annotation。
- 后端：新增 stage `annotate` 与 `POST /jobs/<id>/annotate`（202，后台 `run_annotation_job` 重算 `mutation.json`），汇总写入状态 `annotate`（schema / variants / annotated / cds_hits / genes / ref_acc）；对齐阶段算完注释即自动标记 done（04 仍可立即用），没有参考 CDS 时消息注明 "no CDS reference, nucleotide changes only"；失败只影响 annotate 卡，不改 job 状态。
- 前端：注释按钮只要 Align 完成即可用；`?jobID=…&step=run` 直接打开 Run 页并显示该任务状态；阶段卡从「数据库选株」面板移出，自带比对的任务也能看到并重跑；Date 无日期时显示 "skipped — no dates"。
- 验证（线上新任务 `vgv_20261205_225701_46f48f0c`，3 条序列、2 个地区、ref NC_038444.1）：stages `align: done, annotate: done, date: skipped`；annotate 汇总 14/14 variants、15 CDS hits、C1/V1/V2；POST `/annotate` 返回 202 后再次 done；Run 页四卡显示 "done · 14/14 annotated"，结果页图 3 表 15 行；无 JS 异常。页面 md5 `852ea09b…`、`tools/vgv_jobs/app.py` md5 `ec91c6db…`。
- 备注：3 条序列的任务无法定年（TreeTime 3-tip reroot 报错），属数据规模限制，与注释阶段无关。

## [2026-12-05] — Variation 突变图：可交互 + SVG/PNG/PDF/CSV 导出，图面收干净

- **交互**：表格行和它的突变线共用一个 id。hover 任一方 → 线加粗（背后加一层浅灰高亮带）+ 表格行变黄 + 跟随鼠标的详情（NT 变化、效应、基因、密码子、氨基酸、频率 n/N、携带序列）；离开图形或表格自动清除。点击 → 固定选中：两处同时保持高亮、其余线淡化，工具栏下出现详情面板（位置、频率、基因 / 密码子 / 氨基酸 / 效应 / 链 / 蛋白号、携带序列），并给出 **Show this site in Mutation landscape ↗** 跳到 Overview 的位点功能注释（已验证会切页签并显示该位点 `P→R` 等注释）；Esc 或 × 取消。固定状态跨重渲染（改行数、缩放、筛选）保持。
- **基因聚焦**：点击基因框（框本身、框内基因名或上方标签均可）或图例基因胶囊 → 通过既有基因筛选把整个 Annotation 页签聚焦到该基因；再次点击恢复全部。悬停基因框显示坐标/链/长度提示。
- **缩放**：− / 百分比 / + / Fit，放大后在容器内滚动，空白处可拖动平移。
- **导出**（下拉菜单，文件名带参考号与模式）：SVG（纯 `<text>`，不含 foreignObject，Illustrator / Inkscape / Office 可编辑）、PNG 2× / 4×（3200 / 6400 px 宽）、PDF（16 in 宽、300 dpi 位图、单页；最小 PDF 生成器，无第三方库）、CSV（图上所示行，带表头）。导出会去掉命中层与 hover/选中态，按 1600 宽重设尺寸。
- **图面收干净**：表格改为纯 SVG 等宽文本，去掉粗黑标题栏，只留 4 px 基因色条 + 小号灰色基因名；默认每基因 10 行（可选 8 / 10 / 15 / 25）；新增最低频率筛选（全部 / ≥10% / ≥25% / ≥50%）；连线到表格距离 134→92、行距 44→36、表宽 226→208，分组/基因标签字重 650→500/400。图高：begomovirus 695→521、TMV 853→645、BYV 1231→1011、CTV 1557→1311、13 基因记录 1852→1275。
- **文字**：6 行长说明压成 1 行，读法细节放进 ⓘ 弹层；图例改成线型样本 + 颜色/效应样本 + 基因胶囊 + 一句操作提示；模式说明压到一行。
- **验证**（本地代理加载线上同款页面 + 该任务数据，16 个基因组）：真实鼠标 hover / 离开 / 点击固定 / 跨重渲染保持 / Esc / 频率筛选 / 缩放与 Fit / 基因聚焦与恢复 / 跳转 Overview 位点注释全部通过；5 种导出逐一校验（SVG 合法 XML、foreignObject=0、148 个 `<text>`；PNG 3200×1042、6400×2084；PDF 1 页、1152×375 pt、内嵌 4800×1563 图像、pypdf 可解析；CSV 63 行）；16 个基因组 0 JS 异常、0 连线穿表、0 表格越界、0 文字裁切。线上页面 md5 `27b9fbcc…`（本地 = 服务器 = 实际下发），线上无 CSP、blob/canvas 导出可用；旧版留档 `/opt/plant_virus_db/backups/evolution_index_v4_a5f93150_20261205.html`。
- 说明：线上测试任务只对创建它的浏览器会话可见（`_can_access_job`），我在重启无头浏览器时丢掉了该会话，服务器对 `/jobs/<id>/*` 正确返回 403；因此"带数据"的整页验证在本地代理上完成（页面字节与线上一致，数据为该任务的服务端产物）。

## [2026-12-05] — Variation 突变图通用化：16 个病毒基因组实测 + 负链氨基酸注释修复

- **通用性实测**：真实后端（`compute_mutation_table`）+ 真实页面跑 16 个参考基因组，每个模拟 8 条序列：TMV、TBSV、BYV、CTV、MSV、PLRV、PVX、PVY、CMV RNA3、RSV RNA4、GFLV RNA2、TSWV S、curtovirus NC_001934.1、CaMV NC_001497.2、begomovirus NC_038444.1（线上比对）、单 polyprotein 记录 NC_001617.1、13-CDS 记录 NC_001620.1。修复前有 5 类问题（跨 origin CDS 报错不画图、多外显子 CDS 的编码变异被标成 UTR、基因标签溢出小框、同名基因同色、分组缺失）；修复后 16/16 渲染无 JS 异常、无连线穿表、无表格截断、无表格越界。
- **跨 origin / 剪接 CDS**：后端解析 GenBank `join()` 多外显子 CDS（BYV ORF1a/1b、MSV Rep、PLRV RdRp）和环形基因组上 `complement(join(1519..2593,1..11))` 这类跨 origin 的 CDS，按翻译顺序逐外显子取密码子（负链从高坐标到低坐标）。图上每个外显子 / 片段各画一个同色框，箭头在翻译方向的 3′ 端。71 个 CDS 逐一与 GenBank `/translation` 比对：68 个逐残基一致；PLRV protein 3a 非 AUG 起始（GenBank 记 M，标准翻译为 I），其余一致；TMV 183K、TBSV p92、PLRV CP read-through 三个通读蛋白只在通读位点差一个残基（GenBank 记 X，标准翻译为 *），其余一致。已存过 `skipped_multiexon` 的旧任务参考在首次访问时重新拉取。
- **负链注释 bug（重要）**：旧 `_annotate_ref_site` 对负链 CDS 在已反向互补的密码子上又镜像了一次下标（`idx = 2 − off % 3`），把碱基替换放到了错误的位置。独立核对（逐 CDS 重新提取 + Biopython 翻译再比对残基）：旧代码 2,800 个变异 **262 个错**（负链 360 个中 208 个错，正链剪接 CDS 54 个错）；新代码 2,840 个 **0 个错**。线上 begomovirus 任务的突变表重算后 **880 个位点的注释变了**，全部涉及 C1/C2/C3（负链）——即上一版 C1/C2/C3 表里相当一部分氨基酸变化是错的（例：1099 T>A 旧 `TTA→TTA L→L`，新 `TTA→TTT L→F`）。`MUTATION_SCHEMA` 升到 4，旧表首次访问自动重算。
- **基因分组** `mmGeneClass()`：整词别名表（geminivirus V1/AR1 = CP、V2/MP = 运动蛋白、C1–C4、AC1–AC4、AL1–AL4、HC-Pro 等）+ 关键词；"non-structural protein" 不再被 structural 命中。未识别的 ORF 归到离它最近的已知基因组（平手归 non-structural）；只识别出一组时其余归另一组；没有衣壳的节段回退到正负链分组；都没有则单个 Coding sequences 框。**可见变化**：begomovirus 的 **V2 按 GenBank 注释（movement protein）归入 Non-structural**，顶部变成 Non-structural | Structural | Non-structural 三段；CaMV 的 inclusion body matrix protein 归 Non-structural。
- **分组框**：一组可以有多段框，段间大间隙画灰色 Intergenic 框，小间隙并入后一框，相接的同组框合并；两组真正交错（重叠超过后一框的 35%）时上下叠放（PLRV）。框窄时标签折成两行，再窄则标在框下（CTV 的衣壳框）。
- **基因标签**：框内字号按实测文字宽度自适应（17→12 px）；仍放不下的小 ORF（TMV charged protein、PVY PIPO、BYV / CTV 的小基因）标在基因行上方，带引线并自动分层避让。同名 CDS（TMV 两个 Replicase、GFLV 两个 hypothetical protein）同色同表，标签后缀蛋白长度 `(1,117 aa)`；图例去重。
- **表格**：基因多的基因组每表行数降为 18（5–7 个基因）或 12（≥8 个），新增轮转初始布局（相邻基因错行），图高：13-CDS 记录 2936→1852、BYV 1912→1231、PLRV 1890→998。修复轮转布局把表格排出画布右缘的问题。基因框外的表只在两端非编码时叫 UTR，含内含子 / 基因间区变异时叫 Non-coding。deletion 行显示 `Ile99fs`（红 ⚠）而不是 `Ile99>X`。
- **页面参考来源**：`loadVarRef()` 先取 job service 的 `/reference`（含多外显子与跨 origin CDS），失败再回退到 overview 预构建文件；页面端 `annotateRefSite()` 同步改为按外显子映射、下标 `off % 3`（与后端同一规则）。
- **线上验证**（39.106.101.94）：`vgv-jobs` 已重启到 schema 4，重算前后 2,099 个变异的位点集合不变，线上重算结果与本地独立验证结果逐位点一致（注释、n、频率全等）。begomovirus 任务 `vgv_20261205_144333_1cebbfe7`：多态模式 213 位点 / 6 表 94 行，All 模式 2,099 变异 / 102 行，单行排布，无 JS 异常；CaMV 任务 `vgv_20261205_023919_0d33e763` 为 NS | S | NS；类病毒任务 `vgv_20261205_144130_468df0c6` 无 CDS，图卡隐藏、其余页面正常。页面 md5 `a5f93150…`、`tools/vgv_jobs/app.py` md5 `174d9d49…`（本地 = 线上 = 实际下发）。旧版留档：`/opt/plant_virus_db/backups/evolution_index_v3_2_d8f8ecb8_20261205.html`、`vgv_app_schema3_9fe0a3de_20261205.py`。

## [2026-12-05] — Variation 重做：单基因组突变图 + 氨基酸变化表

- 按参考图 `mihinduk/viral-mutation-visualizer`（`Figure_example.png`）重做 Annotation 页签的突变图，不再只画 63 个高影响位点，也不再把 2,099 个变异压成 barcode。
- **Genome mutation map（按参考图复刻）**：顶部 5′/3′ UTR 粗黑线 + 两个并排大框 **Structural proteins / Non-structural proteins**（浅蓝/浅红填充，框下 `(nt / aa)` 合计）；基因行带同色底条，基因框白底彩边并标链方向；重叠 CDS 分 lane 排布，互不遮挡。
- 突变线从基因框向下垂，颜色=gene，线越长频率越高，实线 ≥50%、虚线 <50%；下方每个基因一张白底黑框表（`396C>A` + `Pro26>His`），绿色 synonymous、红色 stop/start/deletion 加 ⚠ 与波浪线；5′/3′ UTR 单独一张只列核苷酸的表。每表最多 25 行（stop 优先、其余按频率；All 模式按位置均匀抽样）。
- 表格布局改为代价最小的自动排布：先按基因顺序单行紧凑排列（保序回归），再逐表/成对交换优化；**任何突变线都不会穿过表格**——线只到它上方第一张表的表头为止，到不了自己表的线停在首行表头高度。
- hover 每条线显示 NT 变化、AA 变化、consequence、频率、n/N 和携带序列；同一位点的多个变异（重叠 CDS、双等位）自动微错开。
- 两种视图：`Polymorphic within this dataset`（默认，n<n_used，本例 213 个位点）与 `All differences vs reference`（2,099 个，含与参考株的固定差异）；参考株差异过大时自动提示“固定差异占主导”。
- **Genome organization**：按 `mmGeneClass()` 动态推断 **Structural proteins / Non-structural proteins**（capsid/coat/envelope/membrane/matrix/spike 与 NS/Rep/TrAP/REn 等关键词和别名）；两组 CDS 交错时分组框上下叠放；未识别的病毒回退到正负链分组。
- **Amino-acid changes by gene**：每个 CDS 一张表，按参考图样式列出 **NT 变化 + 三字母 AA 变化 + 频率**（核苷酸记法与上图统一为 `396C>A`）；绿色 synonymous、黑色 missense、红色 stop/start/deletion 并加 ⚠ 与波浪线；flank/intergenic 单独一张表。重叠 CDS 独立注释。
- 后端 `mutation.json` 升到 schema 3，新增 `annotations[]`，每个 annotation 保留自己的 gene/protein_id/strand/cds_start/cds_end/codon_index/ref_codon/alt_codon/AA/consequence。修复旧实现把 `codons`、`aa_changes` 分别排序后错配的问题（例：C1 1573 `GAA→GGA E→G` 与 C2 同一位置 `AAG→AAG K→K`）。
- CSV 改为每个 variant × gene annotation 一行，新增 `genes/protein_id/strand/codon_index`；旧 schema 2 job 在首次访问时自动重算。
- 实测（job `vgv_20261205_144333_1cebbfe7`，4 条 begomovirus，线上 `https://plantvirusdb.top/tools/evolution/`）：默认多态模式 213 个位点，图中 6 张表 108 行（UTR 12、V2 18、V1 25、REn 14、TrAP 14、Rep 25），单行排布、无连线穿表；All 模式 2,099 个变异、图中 137 行；Coding only 173 个位点、5 张表 96 行；无 JS 异常（仅可选的 phylogeo/primers 404，为原有行为）。
- 修复基因筛选：下拉项是调用端的基因名（C1/C2/C3），而参考 CDS 的 product 是全名（如 `replication-associated protein (Rep)`），筛 C1/C2/C3 时突变全部掉进 UTR 表。注释新增 `source_gene`，`mmGeneMatches()` 同时按全名与原基因名匹配；现在筛 C1→Rep 表（102 个位点、25 行）、C2→TrAP（14）、C3→REn（14）、V1→V1（41 个位点、25 行）。
- 修复表格末行被裁：表格高度原先按“每行 18px”估算，实际每行 19px，25 行表的最后一行被框裁掉。改为排版前先在隐藏容器里量出每张表的真实高度；表头强制单行（过长者省略号），UTR 表加宽到 132 以放下 `UTR · 12 changes`。线上实测 6 张表内容均完整落在框内。

## [2026-12-05] — 旧版 Variant Dashboard 入库并统一视觉语言

- 将服务器上孤立的 `/variants/`（Variant & Evolution Dashboard，1.9MB 单页，Snipit/RDP5/EasyHap/SUMMAR/fuc-Oncoplot/VirusViz 等 13 面板）复制回仓库 `docs/variants/`，并在全站导航 `Sequences & Structures` 下补入口。
- Evolution 的 Variation/Dynamics 采用旧站视觉 token：
  - 顶部 `PLANT VIRUS EVOLUTION · VARIATION / DYNAMICS` eyebrow
  - KPI 卡片：白底、1px #e3e9ee 边框、左侧 2px teal 色条、20px 数值、10.5px 大写标签
  - panel：12px 圆角、14/16 padding、标题 13.5px/650、右侧计数、11px caption
  - tab 改为灰底胶囊，选中 teal；表格 header 用 10.5px 大写
- 修正一次 CSS 选择器写错导致 `.rescard` 内所有文字被强制大写的 bug。

## [2026-12-05] — Variation 精简为 3 个页签，删除 Snipit/Oncoplot

- 按需求**直接删除 Snipit 与 Oncoplot**（含 Top 20 位点表、相关 canvas/CSV/PNG 代码），不再显示差异矩阵和突变矩阵。
- 04 Variation 只保留 3 个页签：
  - `Overview｜变异全景`：可变位点热图 + 变异率曲线；只有 ≥2 个分组时才显示组间突变热图
  - `Annotation｜注释`：基因/氨基酸注释 + 突变表
  - `Assets & downstream｜资产与下游`：比对资产、保守窗口、引物、SDT/WALRUS
- Overview 去掉与外层重复的 sequences/alignment 统计卡，只留 variable sites / mean polymorphism / top hotspot。
- 热图默认只画 **variable sites**（本例 148 列，而非 2,762 列），可切 `All sites｜全部位点` 看全长。
- Gene track 的基因名移到色条上方，不再在短 CDS 内被截断。
- Assets 内层卡片去边框，避免“箱套箱”。

## [2026-12-05] — Dynamics 只保留时间树与迁移地图

- 移除 **Skyline**：删除卡片、前端请求/渲染、TreeTime 第二次 skyline pass；`treetime_runner` 不再生成 `skyline.json`。
- 移除 **Phylogeography 表格区**（summary / corridors / episodes / pathways），只保留底部 **Migration map｜迁移地图**。
- 因此 Dynamics 的正常展示只剩：**一棵交互式时间树 + 一张地理迁移地图**；数据不足时只有拓扑树和警告。
- 迁移地图直接调用 `TTV.initMigrationMap(pg)`，不再经过 Phylogeo 卡片。
- 步骤 03 按钮改为 `2 · Date (TreeTime)`；Job files 仅保留 Alignment / Variation / Timetree / Migration map。

## [2026-12-05] — 移除祖先序列、RTT/LTT 与 Dynamics 内嵌 VGV

- 移除 **RTT / LTT**：删除页面 `TreeTime result plots` 卡片（含 Dated tree / RTT / LTT），TreeTime runner 不再计算或输出 `rtt`/`ltt` 字段；新的 `timetree_plot.json` 只保留拓扑与节点坐标。

- 按需求**移除祖先序列功能**：删除 UI 卡片、Node 选择器、前端请求、TreeTime `infer_ancestral_sequences` 计算与 `treetime_ancestral.json` 输出；历史文件已移到 `/opt/plant_virus_db/backups/evo_ancestral_removed_20261205/`。
- 移除 Dynamics 页底部内嵌的 **VGV multiple alignment & tree** 视图；它和上方年代树重复，且属于另一个工具的页面。Evolution 的参考轨链接（表格 accession → VGV genome browser）保留，不受影响。
- RTT/LTT 移除后，`treetime_plot.json` 只供上方交互树使用；历史文件里的 rtt/ltt 字段不再读取。
- 步骤 03 文案从 “TreeTime + Skyline + Ancestral” 改为 “TreeTime + Skyline”；独立运行说明同步去掉祖先。
- 弱定年页面现在只剩一条警告 + 拓扑树；标题改为 `Evolutionary dynamics (topology only)` / `Tree topology`。

## [2026-12-05] — Dynamics 对弱定年数据自动收口

- 4 tips / 3 天跨度会生成数值上可算、但无生物学意义的 TreeTime；此前仍展示 RTT/LTT/Skyline/祖先/迁移，页面显得混乱。
- 前端增加弱定年判定：`dating_reliable=false`、dated tips < 6 或采样跨度 < 1 年时，只保留拓扑树与醒目警告，自动隐藏 RTT/LTT、Skyline、祖先序列、Phylogeo 与迁移地图。
- VGV alignment & tree 从默认展开改为 `<details>` 折叠，避免与上方年代树重复。
- 时间轴刻度和 padding 自适应：3 天窗口不再被撑成 1 年、不再重复显示 “2025”；统一按跨度选择 `.0f/.1f/.2f`。
- 后端 TreeTime summary 增加 `sample_year_span`、`n_distinct_years`。
- 线上复核 `vgv_20261205_144333_1cebbfe7`：警告说明 4 条/0.01 年/R²=0.046，派生面板全部隐藏，轴刻度 2024.90–2024.95，无 pageerror。

## [2026-12-05] — 私有结果 / 用户生命周期 / 全局租约 / 证书续期

**登录用户结果默认私有**
- `jobs.published` 参与权限：登录用户新任务 `published=0`，guest 任务 `published=1`；认领 guest 任务也置 0。
- nginx `/tools/evolution/json/mul/` 与 `/tools/vgv/json/mul/` 改为代理 Flask，由 `/evolution/json/mul/<name>` 统一鉴权：owner / admin 可读，其他 403；guest 与 legacy 任务仍公开。
- `/jobs/<id>`、date/phylogeo、alignment/metadata/reference/mutation/windows/bundle/cds/primers 增加 `_can_access_job` 校验（含 SSO-only 跨设备）。
- 管理员 publish 后 `published=1` 即公开；unpublish 回到私有。实测：owner 200、other 403、anon 403、admin 200、publish 后 anon 200、删除后 404。
- 页面提示从“结果公开、勿传私有序列”改为“登录默认私有，访客公开”。

**用户管理**
- 管理员 `/admin/users` 增加 Disable/Enable 与 Delete（仅无任务的用户可删）；禁用/删除会 revoke SSO + Flask session。
- 账号新增 `/account/password` 自助改密：校验旧密码、更新哈希、撤销全部会话、强制重新登录。
- 禁用账号登录返回 “account has been disabled”。
- 邮箱验证/忘记密码仍需 SMTP；当前保留管理员重置 + 自助改密，未伪造不可送达的邮件流程。

**全局 CPU 租约**
- `pvdb_sso.py` 新增共享 SQLite 租约：3 个全局 slot，每工具 1 个、每 owner 1 个，TTL 4h；`job_lease()` 阻塞排队，失败 fail-open。
- 已接入 Evolution（align/date/phylogeo）、Metabuli、ORF、Primer、NCBI pipeline、Docking worker、Fold worker。
- lease 与 cgroup（3 核上限）叠加；日配额通过 `PVDB_DAILY_QUOTA=0` 全局关闭，保留并发上限与 nginx 限流。
- 队列位置仍只在 Evolution 的 `queue_position` 显示；其他工具使用 lease 排队但暂无逐任务 position UI。

**guest 历史归属**
- Metabuli 任务中心与 ORF 首页同时匹配 `uid` 和共享 `pvdb_guest` owner，登录后能看到本浏览器登录前的 guest 任务。

**证书与清理**
- `certbot renew --force-renewal` 成功，证书更新到 2026-12-11；timer 上次 07:53 正常执行（未到期跳过），下次 16:45。
- 62 个旧 species JSON 已由重建清理，服务端 5,115 个索引 = 5,115 个文件；本地 5,116 = 5,116。

**验证**
- 私有结果权限矩阵通过；SSO-only 跨设备可读自己的私有结果，匿名 403。
- Evolution / ORF / Primer 在全局 lease 下正常完成，lease 表归零。
- 管理员 disable→login 拒绝→enable→login 成功；自助改密后旧 session 失效、新密码登录成功；无任务用户删除成功。
- 每日配额关闭后 Metabuli 连续 35 次请求不再 429（仍受并发/nginx 限制）。
- HTTPS/HSTS/证书日期正常。

## [2026-12-05] — Evolution 时间分布改为采集 / 发布 / 总计三线

- 物种记录新增 `collection_date/collection_year` 与 `release_date/release_year`；`date/year/date_source` 继续表示“优先采集日期”的展示口径。
- 01 Timeline 的 Temporal distribution 从单线改为三条：
  - 蓝色 `Collection date｜采集时间`：按 Collection_Date 统计
  - 橙色虚线 `Release date｜发布时间`：按 GenBank Release_Date 统计（含同时有采集日期的记录）
  - 绿色 `Total (collection preferred)｜总计`：每条序列只计一次，优先采集日期
- 移除 `Collection + Release / Collection only` 下拉与对应过滤，避免与三线图重复表达造成混乱；图表下方增加口径说明。
- Total 改为浅绿色面积背景（细线），Collection/Release 画在上层，避免 2021 这类 release 尖峰被几乎同值的 Total 线遮住；图表工具条增加 `log/lin` 切换，尖峰年份可切对数轴看基线。
- 尖峰本身是真实数据：Pospiviroid fusituberis 有 2,332 条 GenBank Release_Date=2021（批量释放），其中 2,618 条无采集日期；不是绘图重复计数。
- 重新生成全库 Evolution 数据：服务端 210,740 条记录 / 5,115 物种；分类学索引保留（order 4,282、genus 3,826、full path 3,439），并给 `build_evolution_taxonomy.py` 增加 `/opt/plant_virus_db/taxonomy` 回退路径。
- 线上验证：默认物种 3 条 trace 均渲染，legend/颜色/口径说明正常，无 pageerror；78 个导航 URL 仍全部 200。

## [2026-12-05] — Evolution 比对资产化 + 变异表/保守窗口/上下游联通

- `tools/vgv_jobs/app.py` 现在为每个 job 持久化 **aligned.fa + metadata.tsv + reference.json + job.json**，并新增 `/jobs/<id>/alignment|metadata|reference|bundle` 下载端点；旧 job 可从 VGV JSON 回填 alignment。
- metadata 统一为 16 列（species/family/genus/segment/date/year/date_source/country/geo_location/host/molecule/complete/length/edited/source），accession job 连接 `Plant_Virus_Full.Info.tsv`，independent job 接受完整 metadata TSV。
- 新增 reference-based **mutation table**：按 `ref_pos` 映射 Ref-virus 坐标，输出 SNV/deletion、频率、携带株、CDS/ORF、codon/AA、同义/错义/stop/start_lost，重叠 CDS 分别标注；`/mutation?format=csv|vcf` 可导出。部分基因组（覆盖 <50%）从 mutation calling 中排除并列入 `excluded_partial`。
- 新增 **conserved windows**（20 nt，identity ≥95%，coverage ≥80%，非重叠）→ `/windows?format=csv`，结果页可直接打开 primer design。
- Evolution 结果页新增 **Alignment bundle / Mutation table / Conserved windows / Downstream tools** 卡片；支持 **Open alignment in SDT**（新增 SDT Pre-aligned nt 模式与 `?job=` 自动载入）和 **CDS → WALRUS**（CDS 投影 + WALRUS handoff）。
- SDT 增加 **Pre-aligned nt** 模式、Evolution `?job=` 导入、阈值 cluster 代表序列 FASTA；线上实测 alignment 600 nt / 3 seqs 与 reference/CDS 投影正常。
- 新增 **VHIRPrimerLab 共识引物设计**：`POST /jobs/<id>/primers` 在 aligned FASTA 上逐序列校验引物、支持简并 IUPAC、两池 tiling、覆盖率排序；输出 primers/amplicons/BED/report。外部 GPL-3.0 独立 venv 子进程调用，未修改源码；Evolution 结果页新增卡片。
- 生产已部署并重启 `vgv-jobs`；冒烟任务：independent 4 seqs、accession 5 seqs、Ref-virus CDS 600 nt，mutation/CDS/bundle/SDT/WALRUS 链路均返回 200，无 pageerror。备份 `app.py.bak_bundle_20261205`、`index.html.bak_bundle_20261205`。

## [2026-12-05] — SDT 页面视觉统一 + 入口收敛

- `/tools/sdt/` 视觉改为 PlantVirusDB 站点风格：蓝绿渐变 hero、白色卡片、无衬线字体、绿色主按钮、统一输入框/表格/图例；空 Identity Distribution 居中提示。
- 移除未采用的 New virus demarcation 页面入口/卡片，只保留 SDT pairwise、Pre-aligned nt、Codon nt+aa 三种模式；Evolution 的 Open alignment in SDT 保留。
- Display 增加颜色归一化与比例尺：Fixed 70–100 / Data min–max / Custom range，Min/Max 输入，图例刻度随范围更新，Legend Width 80–220；`Download identity CSV` 在 SDT/Pre-aligned/Codon 三种模式均可用，Codon 模式额外提供 `codon_identity.csv`（nt/aa）与 `codon_identity_heatmap.csv`（下 nt / 上 aa）。
- Display 面板：Font size / Label length 改名并加单位，新增实时截断 Preview；滑杆改为中性轨道 + 绿色拇指；图例在无矩阵时隐藏，可在四角/隐藏/拖拽间调整；新增 PlantVirusDB muted 配色和 Reset display。
- 修复矩阵/直方图在 HiDPI 屏幕上因 canvas 1x backing store 导致的模糊：按 devicePixelRatio 渲染、同步鼠标坐标/SVG 导出；提高网格/标签/配色对比度；Font 滑杆同时作用于格内数值；增加 `app.js?v=` 与 HTML no-cache 避免旧缓存。

## [2026-12-05] — 全平台审计与 CPU 调度加固

**CPU / 内存调度**
- 新增 `pvdb-jobs.slice`（`CPUQuota=300%`、`MemoryHigh=7G`、`MemoryMax=9G`）与 `pvdb-web.slice`（`CPUWeight=500`、`MemoryMax=7G`）；任务服务全部移入 jobs slice，Web/DB 留在 web slice，保证 4 核机器始终有 1 核给前端与数据库。
- 各任务服务 `Nice=10`、`IOSchedulingClass=best-effort`、`IOSchedulingPriority=7`；`vgv-jobs` 150%、`metabuli` 150%、`docking` 100%、`orfann` 100%、`primer` 100%、`ncbisub` 100%、`foldweb` 200% 的 per-service 上限。
- 并发 1：Evolution 全局/每用户/每访客均改为 1；ORF、Primer、NCBI 增加进程内 `Semaphore(1)`；Docking `VINA_CPU=1`；Metabuli 分类队列本身单消费者；Fold worker 原本即 1。
- Evolution 任务状态新增 `queue_position`；03 Run 轮询时显示 `Queued · position N`，不再只显示“等待”。
- 未实现全局租约（跨工具 3 核公平调度），作为后续步骤；当前以 cgroup 总上限 + 各服务串行保证不卡端。

**SSO / 用户管理修复**
- 新增按用户 `revoked_before`：退出登录与管理员重置密码会写 `/opt/plant_virus_db/evolution/sso_revocations.json`，所有服务拒绝签发时间早于该值的 `pvdb_sso`；被复制的旧 Cookie 立即失效（实测退出后 `/account/whoami` 与 `/orfann/whoami` 均 false）。
- Flask Session 增加 `auth_ts` 校验：旧浏览器即使只保留 `session` Cookie，密码重置/退出后也会被 `/account/` 拒绝（实测 `302`）。
- SSO `iat` 改为浮点秒，修复“退出后同一秒内重新登录被误判为旧会话”的边界。
- 修复注册/登录响应重复下发两次 `pvdb_sso` 的问题（`after_request` 检查已有 Set-Cookie）。
- 首页自定义 topbar 补账号槽（此前首页不加载 site-nav，登录态只在子页可见）；移动端显示 My jobs。
- `/account/` 与 `/admin/` 增加 `limit_req zone=pvdb_auth rate=30r/m burst=15`。
- 修复 Explorer 缺失 `assets/css/fornac.css`（404）；修复 NCBI `hmac` 未导入导致的 ledger token 校验 NameError。
- 补全 metabuli/literature/serratus/explorer 的带前缀 `/whoami`，并放行 nginx `/explorer/whoami`。
- 修复 `/differential/`、`/control/` 误写 `/site-nav.js`（缺 `/lib/`）导致导航 404；修复 `/workflow/` 探测请求 404；修复 Explorer `profile-toc-dummy` 回调 ID 不在全局 layout 的控制台报错。
- `/tools/evolution/api/jobs` 只返回当前账号或当前 guest 的任务，不再全局列出最近 20 条。

**HTTPS / 凭据保护**
- nginx 80 端口改为 `308` 跳转 HTTPS（保留 POST），仅保留 `/.well-known/acme-challenge/` 给 certbot；HTTPS 增加 HSTS。
- `pvdb_sso`、`pvdb_guest`、Flask `session` 全部加 `Secure`；HTTP 页面无法再提交账号密码。
- `sso_secret` 改为 `640 root:pvdb-evo`；`evolution.sqlite`（密码哈希/邮箱）与 `knowledge_chats.db` 改为 `600`。

**审计结论（未改）**
- 磁盘 `/` 使用 88%（剩 9.5G）；`/opt/plant_virus_db/backups` 3.0G、journal 176M，建议纳入保留策略。
- 内存 14G，已用约 5.9G，Swap 已用 1.3G；虽有 slice 上限，仍建议监控 `memory.current` 与 OOM。
- 注册用户上传结果仍默认发布到 `public/mul`；未发表数据需管理员 unpublish，后续可做“登录用户默认私有”。
- 管理员用户页支持重置密码，但尚无禁用/删除用户、用户自助改密、邮箱验证/找回密码。
- Fold Web 仍保留原 Basic Auth；ScanFold（FastAPI）与纯前端 WASM 工具只展示登录态，不做账号强制。
- 62 个 `species/<id>.json` 不在 `data.json` 索引中（旧版本残留，不影响访问），可择机清理。
- HTTPS 证书 2026-12-09 到期；`certbot-renew.timer` 使用 `/opt/certbot-venv/bin/certbot`，`renew --dry-run` 成功；系统自带 `/usr/bin/certbot` 1.22 不支持 IP 证书，手工续期必须用 venv 版本。

**验证**
- 78 个导航 URL 全部 200（HTTPS）；首页/子页/移动端账号槽正常；SSO 登录后 11 个服务同一 uid，退出后全部失效。
- HTTP 全站 308 → HTTPS；HTTPS 注册 Cookie 带 `Secure; HttpOnly; SameSite=Lax`；HSTS 已下发；ACME 路径仍为 404 而非跳转。
- Explorer / differential / control / workflow 浏览器控制台 0 error、0 4xx。
- 端到端通过：Evolution（含 queue position）、Metabuli 分类、ORF、Primer、Docking prep、NCBI package、RAG search/meta query、Literature summarize。
- 测试用户/任务/配额行已清理，`users=0`；保留 3 个非本次审计创建的 smoke job。

## [2026-12-05] — Evolution：Trends 紧跟物种概览，移除快捷物种行

- **Trends｜趋势** 在 01 Timeline 中移到病毒卡片正下方，独立成 2×2 两列面板；时间轴拆为下方独立面板（Timeline by date）。切换步骤和筛选时继续重绘时间轴、地图与趋势图。
- 删除 00 顶部与 01 的 `Top species` / `Related species` 快捷物种行及相关渲染逻辑；物种切换统一走搜索框和左侧分类树，避免全库热门物种与当前病毒无关造成误解。
- 修复 Virus Overview 打开时 forna iframe 自动聚焦导致页面跳到 RNA 卡片的问题：iframe 注入后短暂监测并归还滚动位置。
- 图表右上角 **↺ 复位** 现在会同时清除点击地图/柱状图产生的国家与年份筛选，再恢复全量数据；此前只重置缩放，点击国家后无法回到全图。
- 线上验证：PSTVd 页面无快捷物种行；Trends 四图均渲染；点击 Japan 后 ↺ 可恢复到 28 个国家、2882 条序列。

## [2026-12-05] — 平台级 SSO：一个账号贯通全部任务工具（访客仍可用）

**1. 统一认证服务**
- Evolution 账号服务（`tools/vgv_jobs`）签发 `pvdb_sso` Cookie：JSON payload（`uid/email/iat/exp`）+ HMAC-SHA256，30 天有效，`HttpOnly`、`SameSite=Lax`、`Path=/`。
- 密钥 `PVDB_SSO_SECRET` 存 `/opt/plant_virus_db/sso_secret`（644，供本机服务读取）与 `/etc/pvdb-sso.env`（600 root）；登录/注册签发，退出同时清除。
- 新增共享模块 `tools/pvdb_sso.py`（部署副本 `/opt/plant_virus_db/pvdb_sso.py`）：`sign_session`、`verify_session`、`current_user`、`install_identity`、`quota_consume`。

**2. 各 Flask 后端验证 Cookie**
- 已接入并实测 `/whoami` 返回 `{logged_in,uid,email}`：Evolution、Virus-Identify/metabuli、ORF Annotation、NCBI Submission、Knowledge RAG、Literature、Primer、Fold Web、Protein Annotation、SRA、Serratus、Explorer（Dash 走 `/explorer/whoami`）。
- 各服务共享 `pvdb_guest` Cookie；未登录时仍按访客身份工作，不强制登录。
- nginx 为 metabuli 增加 `X-Real-IP`；Explorer 增加 `/explorer/whoami` 精确放行；Fold 保持原有 Basic Auth。

**3. 任务归属与配额（仅对登录账号生效，访客不受影响）**
- Evolution：`jobs.user_id`（已有）。
- Metabuli：job dict + `task_history.jsonl` 增加 `owner/user_id`；任务中心按 owner 过滤；30 jobs/账号/天。
- ORF：`meta.json` 增加 `owner/user_id`；首页任务列表按账号/guest 过滤；30 jobs/账号/天。
- Docking（FastAPI）：四类 job 增加 `user_id`，随 `result.json` 持久化；20 jobs/账号/天。
- NCBI：pipeline state、package manifest、ledger、batch 记录增加 `user_id`；20 packages/账号/天。
- Knowledge RAG：`conversations.user_id` 迁移；登录身份跨设备沿用；100 queries/账号/天 + 30 research/账号/天。
- Literature：两个 summarize 接口共享 50 次/账号/天。
- Primer：`DesignJob/job.json` 增加 `user_id`；30 designs/账号/天。
- Fold：`fold_jobs.db` 增加 `user_id`（含旧库 ALTER 迁移）；20 jobs/账号/天。
- 配额统一写入各工具自己的 SQLite `sso_usage(tool,owner,ts)`，不新增中心配额库。

**4. 全站页头账号态**
- `docs/lib/site-nav.js` 新增账号槽：未登录显示 `Sign in`，登录后显示邮箱 / My jobs / Sign out；移动端收为 `My jobs`。
- `/lib/site-nav.js` 为 no-cache，8000+ 静态页无需改 `?v=` 版本号即可生效。

**5. 静态页与 WASM 工具**
- WALRUS、Consensus、SDT、ScanFold 等纯前端/计算型页面只展示页头登录态，不做任何强制登录或上传拦截。

**验证（线上 39.106.101.94）**
- SSO Cookie 签发后可在 metabuli/orfann/docking/ncbisub/knowledge/literature/primer/protein/sra/serratus/explorer 的 `/whoami` 验证同一 uid；退出后全部变回未登录。
- Metabuli 直连 30 次后第 31 次返回 429（`limit=30, used=30`），配额表 30 行；ORF 登录任务 `meta.json` 写入 uid，访客任务 `user_id` 为空且仍可提交。
- 全部公开页面恢复 200（`/`、`/tools/evolution/`、`/metabuli/`、`/orfann/`、`/docking/`、`/ncbisub/`、`/knowledge/`、`/literature/`、`/primers/`、`/protein_annotation/`、`/sra/`、`/serratus/`、`/explorer/`），管理员 `/admin/`、`/admin/users` 正常。
- 测试用户、测试任务与配额行已清理；`users=0`、`jobs=0`。

## [2026-12-05] — Evolution 可选用户注册（不注册仍可完整使用）

**账号模型**
- 新增 `users` 表（`id/email/password_hash/created/last_login/status`）与 `jobs.user_id` 关联列；旧库启动时自动 `ALTER TABLE` 迁移，不需要手工改 SQLite。
- 访客模式完全保留：不登录仍可提交任务，继续用 `pvdb_guest` Cookie + 配额。
- 登录/注册入口：`/account/login`、`/account/register`；登录后 `/account/` 是 “My jobs”，支持跨设备查看任务、打开结果（`/tools/evolution/?jobID=...`）和删除自己的任务。
- 登录或注册时自动把同一浏览器 Cookie 下尚未归属的 guest 任务 `user_id` 认领到账号；私有工作目录路径不变，不移动大文件。
- 顶部 hero 增加账号条：未登录显示 “Guest mode — jobs stay in this browser / Sign in”，登录后显示邮箱、My jobs、Sign out（`/account/whoami` 驱动）。

**配额与安全**
- 注册用户：50 jobs/账号/天（`VGV_MAX_USER_JOBS`）、同时 2 个（`VGV_PER_USER_RUNNING`）；IP 日上限对登录用户同样生效，避免靠批量注册绕过配额。
- 密码用 Werkzeug `pbkdf2:sha256` 哈希；会话复用 Flask 签名 Cookie，`SESSION_COOKIE_SAMESITE=Lax`；不做邮箱验证（无 SMTP），忘记密码由管理员重置。
- 管理员后台新增 `/admin/users`：查看注册用户、任务数、最后登录时间，并为用户重置密码；后台首页新增注册用户统计。
- 用户删除任务时同时清理 `public/mul/<job_id>*` 与 `jobID=<job_id>`（此前只删前者，会残留合并 JSON），再删除私有目录和 DB 行。

**部署**
- 新增 `tools/vgv_jobs/account.py`（Blueprint）；`store.py` 增加用户/认领/配额函数；`app.py` 在 `/submit` 区分访客与账号配额，worker 的 `claim_next()` 增加 per-user 并发限制。
- nginx 新增 `/account` → `/account/` 跳转与 `/account/` → `127.0.0.1:8072` 反代。

**验证（线上 39.106.101.94）**
- 未登录访客提交 3 条 BCMV：202 → done，alignment/tree/variation 均生成。
- 同一 Cookie 注册账号后自动认领该 guest 任务，`/account/` 能看到；再提交账号任务，两条都在 My Jobs。
- 退出后 `whoami` 为 false；重新登录任务仍在；删除后 My Jobs 和 `public/mul`、私有目录均无残留。
- 管理员 `/admin/users` 重置密码后，用户用新密码登录成功；测试账号与任务已清理，当前 `users=0/jobs=0`。

## [2026-12-05] — Evolution 多用户存储 + SQLite 队列 + 管理员后台（不做用户注册）

**架构**
- 运行目录从仓库内 `vgv_jobs_work/` 迁到 `/opt/plant_virus_db/evolution/`：
  - `public/mul/`：公开结果（nginx alias 到 `/tools/evolution/json/`、`/tools/vgv/json/`）
  - `jobs/<owner>/<job_id>/`：每个访客独立的私有工作目录（比对、树、TreeTime、日志）
  - `cache/`、`db/evolution.sqlite`、`logs/`
- 服务改为非 root 用户 `pvdb-evo`，环境变量走 `/etc/vgv-jobs.env`（`VGV_EVO_ROOT`、`VGV_SECRET_KEY`、`VGV_ADMIN_PASSWORD`，600 root）。`app.run(load_dotenv=False)`，避免读取 `/opt/plant_virus_db/.env` 触发权限错误。
- 无用户注册/登录：访客用 HttpOnly `pvdb_guest` cookie 标识（30 天）；配额 10 jobs/访客/天、30 jobs/IP/天、每 owner 同时 1 个、全局同时 2 个。超过配额返回 429。
- 任务提交只写入 SQLite `jobs` 表（`tools/vgv_jobs/store.py`），由两个后台 worker 线程 `claim_next()` 原子取队列；`state/stage/message/disk_bytes/published` 全在 DB 中，服务重启把遗留 `running` 标成 error。

**管理员后台（单人）**
- `https://plantvirusdb.top/admin/`：密码登录（`hmac.compare_digest`），无注册入口；`tools/vgv_jobs/admin.py` 以 Blueprint 注册。
- 功能：总量/排队/运行/完成/错误/磁盘统计、按 state/owner 过滤、查看日志、取消、发布/下架、删除、手动清理 TTL。
- 发布/下架把结果文件在 `public/mul/` 与 `jobs/<owner>/<job_id>/unpublished/` 之间移动；删除同时清 DB 行、私有目录和公开文件。
- nginx 增加 `/admin` → `/admin/` 跳转与 `/admin/` → `127.0.0.1:8072` 反代；`/etc/nginx/conf.d/plant-virus.conf` 修改前已备份到 `/opt/backups/evo_admin_20261205/`。

**顺带修复**
- worker 完成后 `stage` 置为 `done`（此前 done 任务在后台仍显示 `running`）。
- 03 Run 的 Job files 中 Variation 在 Align 完成时立即显示 ✓（不再等下一次 artifacts 刷新）。

**验证（线上 39.106.101.94）**
- `vgv-jobs` active、health `ok`；旧公开结果迁移后仍 200。
- 管理员登录 302 → `/admin/`；guest 提交的 independent job 排队 → running → done，产物写入 `jobs/g_ae.../vgv_.../` 并发布到 `public/mul/`。
- 后台取消/发布/下架/删除均生效；测试 job 删除后 DB `jobs` 为 0 行，公开目录无残留。

## [2026-12-05] — Evolution 改为 6 步：02 只选株，03 Run 统一运行，04/05 只展示

**背景**
- 上一版把 Align/Date/Phylogeography 三段塞在 02“Select & run”里，02 同时负责选株和执行；03/04 又像运行步骤又只是展示，页面容易混乱。

**调整**
- 顶部改为 6 步：
  - 00 Virus Overview
  - 01 Timeline
  - 02 Select strains（只选毒株；保留 Select filtered / Clear / Edit metadata / Extract genes）
  - **03 Run**（新）：`Database accessions` 与 `My alignment` 两个 tab
    - Database：标题、One-shot、三段 Align → Date → Phylogeography、Job files 清单
    - My alignment：aligned FASTA + metadata TSV + 可选 Newick；一次跑完 variation/date/phylogeo
  - 04 Variation（只读 alignment 产物）
  - 05 Dynamics（只读 date/phylogeo 产物）
- 02 末尾/面板内加 “Next: Run pipeline →”；03 加 “← Back to selection” 和顶部 **Selection summary**（物种 · 条数 · 片段 · 年份 · 国家 · 前 6 个 accession；刷新/加载 job 时显示该 job 的 accessions）；04/05 仍按产物自动解锁。
- Independent run 不再用顶部弹窗，统一收到 03 Run 的 `My alignment` tab；独立运行完成后只显示 03/04/05（00–02 隐藏）。
- `switchStep` 的 fallback、`STEPS`、宽屏布局、独立模式 CSS 同步更新；测试 job 已删除，jobs 18 条。

**验证（线上 39.106.101.94）**
- 步骤条 00–05 正确显示；02 不再含运行卡片；03 Run 默认 Database 模式，切 My alignment 正常。
- 02 选 6 条 → 03 Align done → 04 解锁 → Date done → 05 解锁；刷新后 05 仍可用。
- 03 My alignment 跑 12 条自带比对：independent-mode 生效，仅 03/04/05 可见，04 的 Snipit/Oncoplot/组间热图、05 的 Skyline/祖先/Episodes 正常，无 console error。

## [2026-12-05] — Evolution 新增 Independent run：自带比对 FASTA + metadata，独立跑变异/定年/迁移

**入口**
- `/tools/evolution/` 顶部新增 **Independent run｜独立运行** 按钮，弹出输入面板：
  - 已比对 FASTA（必填，行等长；跳过 MAFFT）
  - Metadata TSV（`name<TAB>date<TAB>region<TAB>host`，header 可省略；变异分析可留空）
  - 可选 Newick 树（不填则 FastTree）
  - Trait（region/host）与任务名
- 运行后在独立模式下只显示 03 Variation / 04 Dynamics；00–02 物种流程隐藏，不再要求从数据库 accession 开始。

**后端**
- `tools/vgv_jobs/app.py`：
  - `/submit` 接受 `aligned_fasta`（≤5 MB）+ `metadata_tsv` + `tree_nwk` + `trait`；
  - 新增 `run_independent_job()`：直接写入 `aligned.fa`，跳过 MAFFT；计算 variation；有树用树，否则 FastTree；解析 metadata 日期/地区，≥3 个日期时自动跑 TreeTime + Skyline + Ancestral，再跑 mugration；
  - `parse_metadata_tsv()` 支持有无 header；`_write_meta_files()` 抽出复用；
  - status 标记 `independent: true`，并保留 `accessions=[]` / `title` / `trait`。

**验证（线上 39.106.101.94）**
- 12 条 1,200 nt 已比对序列 + 12 行 metadata（2000–2022，China/USA）→ align/date/phylogeo 全 done；`.variation.json`、`.treetime.json`、`.skyline.json`、`.treetime_ancestral.json`、`.phylogeo.json` 全部生成。
- 页面 Independent run 弹窗实际运行：只有 03/04 两个步骤可见；03 的 Snipit/Oncoplot/组间热图正常；04 的 Skyline/祖先/Episodes(2) 正常；无 console/pageerror。
- 测试 job 已删除，jobs 列表恢复 18 条。

## [2026-12-04] — Evolution 02 拆成 Align → Date → Phylogeography 三段运行，03/04 只读对应产物

**背景**
- 上一版把 Snipit/Oncoplot/基因注释/Skyline/祖先序列/Episodes 直接塞进 03/04，没有区分“比对产物”和“定年/迁移产物”，用户无法判断每个面板依赖哪一步、缺文件时该补跑什么。

**调整后的流程**
- 02 改为 **Select & run｜选株与运行**，内置三段独立运行：
  1. **Align**：MAFFT + FastTree → `aligned.fa`、`tree.nwk`、`.variation.json`、`.tree_plot.json`
  2. **Date**：读取 ① 的比对+树 → TreeTime + Skyline + Ancestral → `.treetime.json`、`.treetime_plot.json`、`.skyline.json`、`.treetime_ancestral.json`
  3. **Phylogeography**：读取 ② 的时间树+日期+地区 → `.phylogeo.json`（含 events/Episodes/Pathways）
- 03 Variation 只依赖 ①：Snipit / Oncoplot / Top20 / 组间热图 / 基因注释。
- 04 Dynamics 只依赖 ②/③：交互年代树、RTT/LTT、Skyline、祖先序列、mugration/Episodes/Pathways/迁移地图；缺失时回 02 补跑，不重复提交整条链。
- 02 增加 Job files 清单（Alignment / Variation / Timetree / Skyline / Ancestral / Phylogeo 的 ✓/—）与每段状态；保留 **One-shot**（一次跑完 ①+②+③）作为快捷方式。
- 运行阶段按钮与文件清单都来自 job status 的 `stages` / `artifacts`；刷新页面后用 `status.accessions` 继续 Date/Phylogeo，不依赖表格勾选。

**后端**
- `tools/vgv_jobs/app.py`：
  - 新增 `POST /jobs/<id>/date`、`POST /jobs/<id>/phylogeo`，复用同一套 TreeTime/mugration 代码；
  - `run_job` 不再删除 `aligned.fa` / `tree.nwk` / `dates.tsv` / `states.tsv` / `treetime/`（保留给后续阶段，TTL 仍会清理整个 work dir）；
  - status 增加 `stages`、`artifacts`、`accessions`、`ref`、`trait`；`artifacts` 对旧 job 用 `jobID=<id>` / `.nwk` 兜底。
- `tools/treetime_runner.py`：`--skyline` 第二遍 TreeTime + 祖先序列 JSON（仅内部节点；`tt.sequence()` 展开压缩序列）。

**验证（线上 39.106.101.94）**
- 分段流程：6 条 Begomovirus → Align done → Date done（skyline/ancestral 生成）→ Phylogeo done（5 events）；页面 3 个阶段均显示 done，Job files 全 ✓，Episodes 6 行 / Pathways 5 行。
- 刷新页面后不勾选任何行，Date/Phylogeo 仍可用（复用 status.accessions）。
- One-shot 回归：同一批序列 `treetime:true` → stages align/date/phylogeo 全 done，treetime/phylogeo 均存在。
- 测试 job 已删除，jobs 列表恢复 18 条。

## [2026-12-04] — Evolution Virus Overview 完整复刻 Explorer Ref virus 内容

- `#viewOverview` 现在按 Explorer Ref virus 顺序输出：KPI → Reference sequence → Genome map & annotation → Reference proteins → RNA secondary structure → Protein structures → ScanFold → Reference Genome Downloads → Related resources。
- Genome map 改用 `docs/data/genome_maps/index.json` 的 **gbdraw SVG**：GDBRAW/CIRCULAR/LINEAR 徽章、按 GenBank LOCUS 的拓扑、`open SVG`、每节段 chips（segment / accession / length / CDS / topology）；无 gbdraw 记录时才回退 CDS 箭头图。
- RNA secondary structure：读取 `/data/virus_rna/<slug>.json`，渲染 Segment/Accession/Length/Mode/MFE/BPfold/SRFM/Links 表；DNA 基因组显示 `not applicable — DNA genome`；full-length 记录嵌入 `/explorer/assets/rna_forna_viewer.html` 交互式 forna 2D，并附 dot-bracket。
- Protein structures：读取 `structures_best.json`，显示 model 数、Product/Protein/pLDDT/Host/3D 表；0 model 时显示 `Open Structure Atlas`。
- Reference Genome Downloads：每个 Ref segment 生成 genome / CDS / protein / GFF3 / GenBank 五个 `/virus/files/` 链接，并用 HEAD 自动隐藏不存在的文件（如 viroid 仅保留 genome + GB）。
- ScanFold：读取 `scanfold_full_summary.tsv`，display Segment/Accession/Length/Windows/min z/z≥2/Stable regions/Coverage/Mean ED/Min MFE/Links。
- KPI row：reference segments / total length / CDS-proteins / 3D models / RNA records / ScanFold。
- Reference Genome Downloads 下方新增 **Symptom photos｜症状照片**：读取 `virus_pages/<slug>.json` 的 photos/symptoms，显示症状词 + 缩略图网格（最多 6 张，点击开原图，All photos → `/photos/?q=`），无照片时给明确提示；6 张时左栏高度与右侧 gbdraw 卡片基本对齐。
- 删除重复的 **Reference sequence** 卡（预览 + Download FASTA/NCBI）；Genome/CDS/protein/GFF3/GB 已由 Reference Genome Downloads 提供，KPI 保留 total length。
- `Normalized name` 改为 **ICTV species name 的规范化形式**（CaMV: `caulimovirus tessellobrassicae`；CMV: `cucumovirus cmv`），不再是小写 common name。
- **Hosts｜寄主** 升级为 Explorer 同款：Host Genera 柱状图 + Host Genus Distribution 表（Genus / Records / Host Species 列表），按 genus 聚合。
- **Vectors｜传播媒介** 升级为完整模块：Filtered species / With vector records / Relationship triplets KPI、Transmission routes 卡片、Virus–Vector–Host 明细表、Plotly Sankey（virus → vector → host，focal 红色、背景蓝色）；数据读 `docs/data/virus_vector_merged.json`（已部署 11 MB）。
- Hosts 表改为 Explorer 同款网格线（纵横边框）、`table-layout:fixed`、Host Species 自动换行、无横向滚动条、25 行全部展开。
- Sankey 改为用 `rec.hosts` 的完整 host 列表（不再只用 2 条 relationships），PSTVd 显示 22 个 virus + 1 个 vector + 23 个 host、45 条 link；背景病毒 21 个。
- RNA secondary structure 卡上移到 Reference proteins 之前；若 Ref representative 与 RNA 文件 accession 不完全匹配，回退显示该 virus 的全部 RNA records，避免整段消失。
- 同时修正代表序列选择：`RNA1 / RNA 1 / RNA-1` 与 `A / A component / DNA-A` 归一化，并用 genome-map 的 segment accession 过滤重复代表（Okra leaf curl mali virus 从 4 条重复缩为 1 条 DNA-A）；complete 优先于 partial。Protein structures 的 pLDDT 从 `structures_best_plddt.json` 回填。
- 验证（线上 39.106.101.94）：CMV 3 segments / 8,623 bp / 5 CDS / 1 3D / 3 RNA / 3 ScanFold，gbdraw linear panel 2,450 px；PSTVd circular 895 px、RNA 359 nt / MFE -167.2 / BPfold 179 / cluster 0、forna iframe、dot-bracket、下载仅 genome+GB；CaMV circular 1,332 px、DNA RNA not applicable、7 CDS、0 3D、5 个下载链接；无 console/pageerror。

## [2026-12-04] — Evolution 03/04 步补齐：Snipit / Oncoplot / 基因注释 / Skyline / 祖先序列 / Episodes

**Week 1（纯前端，基于现有 job alignment）**
- 03 步新增 **Snipit 差异矩阵**：两两差异计数 canvas，悬停看 pair，点击列出前 60 个差异位点；PNG/CSV 导出。
- 03 步新增 **Oncoplot**：样本 × Top 60 变异位点，按突变数排序；下方 **Top 20 高频位点** 表（alignment pos / ref pos / major→minor / minor freq）。
- 03 步新增 **组间突变热图**：按当前 Group by（Region / Host / Completeness）汇总 minor-allele frequency；PNG/CSV。
- 每块图支持 PNG（沿用 `data-chart-png`）与 CSV 导出。

**Week 2**
- 03 步新增 **Gene / amino-acid annotation**：用 job 的 `ref_acc` + `ref_pos` 把参考 CDS 映射到 alignment，画基因轨道；表格给出每个 CDS 的 variable sites / mean polymorphism。位点点击的 codon/aa 后果沿用已有实现。
- 04 步新增 **Skyline（Ne）**：`treetime_runner.py` 第二次 TreeTime pass（`Tc='skyline', max_iter=3`），输出 `skyline.json`；页面 Plotly 对数轴绘制。
- 04 步新增 **Ancestral sequence reconstruction**：`treetime_runner.py` 调 `infer_ancestral_sequences(marginal=True)` 并用 `tt.sequence()` 展开压缩序列，输出 `treetime_ancestral.json`（仅内部节点）；页面节点下拉 + 与 consensus 差异列表。
- 04 步 mugration 卡新增 **Episodes**（每个 state 的首/末年份、迁入/迁出计数）和 **Pathways**（逐年 from→to、branch years、是否在采样区间）表；数据直接来自已有 `phylogeo.json.events`。
- `vgv_jobs/app.py`：TreeTime runner 加 `--skyline`（timeout 900s），并把 `skyline.json` / `treetime_ancestral.json` 复制到公开 job 目录；结果页 Downloads 增加这两个文件。

**验证（线上 39.106.101.94）**
- 6 条 *Begomovirus gossypigeziraense*（Niger/Jordan/Egypt/Israel/Oman/UAE，2007–2014）TreeTime job：R²=0.278；`skyline.json` 869 B、`treetime_ancestral.json` 14 KB；页面 Snipit/Oncoplot/Group/Gene/Skyline/Ancestral/Episodes（6 行）/Pathways（5 行）全部渲染，无 console/pageerror。
- 无 TreeTime 的旧 job：Week 1 卡片正常，Skyline/Ancestral 隐藏、Step 04 保持 disabled。
- 390 px 修复 Top 20 表横向溢出（放进 `.tablewrap`）；最终 `scrollWidth=390`。

## [2026-12-04] — /tools/sdt/ 上线 + BioAider 兼容 codon nt/aa 同一性

- 新增 `43.sdt_wasm` 浏览器工具：SDT 两两 identity（MUSCLE 3.8.1551 wasm）与 **Codon-aligned nt+aa** 双模式；输入校验（等长 / `%3` / 非法字符）、25 张 NCBI 密码子表、Condense gap、nt/aa 着色切换。
- Codon 模式输出 BioAider 风格 `*_identity.csv`（每格 `nt%/aa%`）与 `heatmap CSV`（下三角 nt、上三角 aa）；矩阵、分布、阈值聚类、UPGMA 树、密码子分组比对视图全部复用。
- 口径按 BioAider v1.727 原始字节码复刻：双 gap 列忽略、单侧 gap 计差异、`A/(A+B)`；Condense gap 分母 `A+B−2×gap/3`。`tests/test_codon_identity.js` **1729 项**逐格对账通过（含 25 张表）。
- 已部署静态站 `/tools/sdt/`（nginx `application/wasm`），门户「鉴定与注释」新增 Sequence Demarcation 卡片；线上实测 codon 6 seqs/60 codons 与 SDT 10 seqs/45 pairs 均正常，无 console/pageerror。

## [2026-12-04] — Ref-virus 功能注释层 + 变异位点 codon/氨基酸注释

- 新增 `tools/build_ref_annotation.py`：从 Evolution Ref-virus 代表 + WALRUS CDS 生成每病毒一个注释包（`sequences.fa` + `genes.gff3` / `genes.gff` + `meta.json`），多节段合并为多 contig；共 **4,819 个 DB / 7,155 contigs / 20,116 CDS**，297 个无可用 CDS 的类病毒/卫星/短片段跳过。GFF3 phase 固定 0，避免 CDS 移位产生假 stop codon。
- 新增 `tools/build_snpeff_dbs.py`：按注释包批量建 SnpEff DB（`-gff3 -noCheckCds -noCheckProtein`）。已在 246 用 SnpEff 5.4c 建完 **4,819 / 4,819 个 DB，0 失败**（`~/pvdb/snpeff/data`，142 MB）；`snpEff.config` 同步生成。
- Evolution 变异分析接入参考坐标：Step 02 提交 `ref=<Ref-virus representative>`；`compute_variation()` 在 `<job>.variation.json` 写入 `ref_acc` + `ref_pos`（alignment column → reference position）。若参考不在所选序列中，用 `mafft --add` 投影，不改动原比对/树。
- 前端点击 Variation 热图/曲线位点显示：参考位置、所在 CDS/product、codon 变化、氨基酸变化、synonymous/missense/stop_gained/stop_lost/start_lost；验证 CaMV `100 C>T → Phe33Phe`、`500 A>G → Ile46Val`，与 SnpEff/bcftools 一致。旧 job 无 `ref_pos` 时提示从 Step 02 重跑。
- 新增 `tools/variant_annotate.py`：VCF 注释三后端 `snpeff` / `bcftools csq` / `builtin`；bcftools 1.22 与 SnpEff 5.4c 均已用 CaMV VCF 验证。
- 后端新增 `POST /tools/evolution/api/annotate_vcf`：接收 `{db_id, vcf}`，用 SnpEff 5.4c 注释并缓存（SHA-256 → `vgv_jobs_work/annotation_cache/`），返回 `X-PVDB-Cache: hit|miss`；2 MB 上限、db_id 白名单校验。
- 生产 39 已部署 `/opt/plant_virus_db/pvdb_annotation/`：121 MB 注释层 + 161 MB SnpEff DB + Java 21 + jar；无需访问 246。网页交互仍用 WALRUS CDS JSON，VCF 注释走本地 SnpEff。
- 文档 `docs/REF_ANNOTATION.md`：注释层路径、SnpEff 建库、web 注释、VCF CLI/HTTP 与 caveats。

## [2026-12-04] — /tools/evolution/ 图表联动筛选与统一交互

- 新增 `#pickBar` 图表选择条：点击 Temporal 年份、Country-period 柱、Top 10 国家、地图国家后，显示 `Country / Years` 选择，可一键 `View strains` 或 `Clear`；`View strains` 直接跳到 Step 02，表格按所选国家/年份过滤。
- Temporal `plotly_click` → 年区间；Country-period `plotly_click` → 国家 + 年代区间（≤1989 / 1990–1999 / 2000–2009 / 2010–2019 / 2020s）；Top 10 `plotly_selected` 支持拖框多选国家（`dragmode:'select'`）；地图 `plotly_click` 用原始国家名（含 USA 等别名）过滤，不直接拿 Plotly 国家名匹配。
- `applyFilter()` 新增 `state.pickCountries`（支持多国 OR、`Unlabeled` 匹配空/Unknown）；切物种自动清空选择；地图分组保留 `raws` 原始国家集合。
- 四个 Trends 图右上角新增 `↺ Reset` / `⤓ PNG`（Plotly.downloadImage）；Variation 热图/变异率图新增 `⤓ PNG`；D3 SVG 回退用 `XMLSerializer → canvas → PNG`。`Reset` 对 Plotly 做 `xaxis/yaxis autorange`，对变异图调用已有 `VAR_RESETS`。
- Variation 热图/曲线点击位点 → `#varNote` 显示该位点 consensus、A/T/G/C 频率和 polymorphism rate，可 clear site。
- 验证（本地 + 线上）：Top10 点击 Germany → 1 shown；框选 Germany+Argentina → 2 shown；Temporal 2008 → 1 shown；Country-period Unlabeled ≤1989 → 1 shown；地图 Iran → 35 shown；`View strains` 进入 Step 02 且保留过滤；`Clear` 恢复 125 shown；4 个 Trends 工具按钮与 2 个 PNG 按钮存在；无 JS 语法错误。

## [2026-12-04] — WALRUS 参考库补齐 Ref-virus 代表序列（GenBank CDS）

- 盘点 7,682 个 Evolution Ref-virus 代表 accession：6,971 已在 WALRUS `refs/index.json`，**2,741 缺失**；其中 572 条本地 `reference_cds.tsv` 有 CDS 但未入索引，2,169 条本地无 CDS。
- 新增 `tools/walrus_refvirus_export.py`：按 80 条/批从 NCBI efetch 拉 GenBank（2,169 条，28 批），解析 CDS 并与本地 CDS 合并；补充索引写到 `docs/tools/walrus/refs/refvirus/`。
- 结果：**2,215 条已补齐并可用**（1,643 条来自 GenBank、572 条来自本地 CDS），覆盖 166 个属/科；代表序列可用率 **7,156 / 7,682（93.2%）**。剩余 **526 条 GenBank 记录本身无 CDS 注释**（98 satellite / 70 viroid / 304 short partial <3 kb / 54 no CDS feature），0 条拉取失败、0 条无基因组；明细见 `refvirus/report.tsv`。
- extract 页 `loadIndex()` 并行加载主索引 + 补充索引并按 accession 去重；CaMV `NC_001497.2` 现在直接从补充索引读取 7 CDS，不再走按需 NCBI 请求。
- 验证（线上）：提取页参考总数 6,971 → 9,186；CaMV 7 CDS、Hibiscus `DNA-A NC_076183.1` 6 CDS、`MK482364.1` 6 CDS 均从合并索引加载；`vgv-jobs` `/health` 200。

## [2026-12-04] — Evolution 第 02 步 Extract genes 继承 Ref-virus 参考序列（含多节段）

- 第 02 步 `Extract genes (Walrus)` 现在从 Step 00 的 Ref-virus 档案取参考 accession：优先与所选 accession 完全相同的代表序列，其次按当前 Segment 匹配，最后才回退；不再由 extract 页按 family/genus + 长度盲选。
- URL 新增 `ref` / `refs` / `refSegments` / `refLengths` / `segment`：把该病毒全部 Ref-virus 代表序列（多节段逐段）传给 extract 页；`Extract genes` 对跨节段选择保持拦截，提示先在 Segment 选一个节段。Segment 名称做 `RNA 1 / RNA1 / 1` 归一化。
- extract 页新增 Ref-virus 参考组：即使 accession 不在预构建 WALRUS 索引（如 CaMV `NC_001497.2`），也能加载；多节段病毒可在下拉框切换 DNA-A/DNA-B/RNA1… 参考，并显示「Reference inherited from Step 00 · Ref-virus」来源。
- 后端新增 `GET /tools/evolution/api/reference?acc=`：读取本地 FASTA + NCBI GenBank CDS 注释，解析 CDS（支持 complement、环状跨原点 join；线性多外显子 join 跳过），结果缓存到 `vgv_jobs_work/reference_cache/`；NCBI 拉取失败时回退本地基因组并给出 warning；>60 kb 的参考拒绝加载。
- 验证（线上）：CaMV `NC_001497.2` 自动加载 7 CDS，2 条 query（KF550287.1 / KJ716236.1）全部 pass；Hibiscus vein enation virus `DNA-A` 参考 `NC_076183.1` 6 CDS、2 条 query pass；未标注节段的 `MK482364.1` 也能按 accession 精确继承并加载 6 CDS；CMV `RNA1/RNA2/RNA3` 分别继承 `NC_002034.1 / NC_002035.1 / NC_001440.1`（1 / 2 / 2 CDS），RNA1 2 条 query pass；`vgv-jobs` 重启后 `/health` 200。

## [2026-12-04] — /tools/evolution/ 新增 Step 00「Virus Overview｜病毒概览」（Ref virus 档案）

- 步骤条改为 00–04：`00 Virus Overview` → `01 Timeline` → `02 Select strains` → `03 Variation` → `04 Dynamics`；`?step=overview` 深链、默认落地页和 `?species=` 切换同步，原 `?step=explore/strains/result/tree` 保持可用。
- 新增 `#viewOverview`，按 Explorer Ref-virus 版式改为「横向计数 pills + 2 列 × 6 行摘要表」：Display name / Virus name / Normalized name / Taxonomy IDs / Primary taxonomy ID / Family / Genus / Species / Genome / Representative accession / Host count / Host order count；pills 顺序与 Explorer 一致（Hosts / Diseases / Symptoms / Vectors / Sequences / Controls / EPPO methods / Structures / Plant antiviral compounds / Images）。
- `Taxonomy IDs` 不再只显示单个 taxid：从 NCBI `nodes.dmp` 聚合 primary taxid + 全部直接子 taxid（CaMV `10641` → `10641 · 10642 … 10648 · 31556 … 31558`；CMV 36 个），并保留 `Primary taxonomy ID = 10641`。PVDCDB / AVD 编号已从表、pills 和 overview JSON 中移除。
- 接入 246 `~/plant_virus_db/2.plant-virus.db/G-cluster/` 的聚合：复制 `clusters_with_LCA.tsv` / `final.cluster.ref_info.tsv` / `seqid2taxid_len.map` 到 `docs/data/cluster/`；570 个多 taxid cluster 中 411 个物种匹配到 overview（representative 精确匹配或 Species_ICTV 映射），overview JSON 新增 `cluster`（rep、total_seqs、unique_taxids、exact/std LCA、taxid_breakdown），`taxonomy_ids` 并入 cluster 实际成员 taxid。Step 00 新增 `G-cluster aggregation｜聚类聚合` 条：CaMV 显示 single-taxid cluster；CMV 显示 `NC_002034.1 · 3 sequences · 3 taxids · LCA Cucumovirus (genus) · 12305(1) · 2709775(1) · 367798(1)`。
- 新增「Reference content｜参考内容」：从 WALRUS 参考文件加载参考序列（前 180 nt + FASTA 下载）、基因组 CDS 箭头图、Reference proteins 表（Product / Protein ID / Position / Strand / Length），并提供 `Extract genes in WALRUS`、`ScanFold RNA`、`3D structures`、`Explorer Ref virus`、`Full profile` 出口；无 CDS 的类病毒/卫星序列回退到本地 FASTA API 显示序列。
- 新增 `tools/build_evolution_overview.py`：合并 `evolution/data.json`、`species/<id>.json`、`data/virus_pages/*.json`、`data/antivirals.json`、`Plant_Virus_Full.Info.tsv`、NCBI taxdump、WALRUS 主/补充参考索引，为 5,116 个物种生成 `docs/tools/evolution/overview/<id>.json`（匹配 5,082 / 99.3%，含 `taxonomy_ids` / `reference_files`）；未匹配物种自动回退到序列索引字段并标注。
- 验证（线上 39.106.101.94）：CaMV 6 行 × 2 列摘要 / 11 个 taxid / 10 个 pills / 7 CDS 参考蛋白 / genome map / single-taxid cluster；CMV 36 个 taxid、cluster strip（3 seqs / 3 taxids / LCA Cucumovirus）、RNA1 1 CDS；Apple hammerhead viroid 无 CDS 时回退显示 `NC_028132.1` 434 nt 序列并提示无 map/protein；页面无 PVDCDB/AVD 编号；00→01→02→00 往返正常。

## [2026-12-04] — /metabuli/ 结果补充病毒宿主类别（ICTV 级联）

- 病毒 contig 表新增 `Host` 列：按 种 → 属 → 科 → 目 查 `host_prob/*_host_probability.tsv`（5.9 万条，方法同 `5.host_classify` / 植物病毒分析平台 ④宿主预测），取层级最深、`Integrated_Confidence` 最高者，徽章悬停显示等级/判定层级/置信度/P_max。
- 结果顶部新增 `Host distribution` 类别计数徽章；`virus_classification.tsv` 末尾追加 `host_category / host_confidence_level / host_integrated_confidence / host_p_max / host_determination_level` 五列（旧列名与列序不变）。
- API 新增 `_host_cascade()` / `_host_tables()`（惰性加载，`HOST_PROB_DIR` 可覆盖），`virus_contigs` 的 `summary` 增加 `host_categories`。
- 验证（线上 39.106.101.94，TMV NC_001367.1）：分类完成 1 contig → `Plant`（High · Species · confidence 1.000 · P_max 1.000）；页面 Host 列/分布徽章正常、无 console/pageerror；TSV 表头 5 列已落位；服务器备份 `metabuli_api.py.bak_host_20261204_014437` / `metabuli_page.html.bak_host_20261204_014437`。

## [2026-12-04] — /tools/evolution/ 第 2 步接入 WALRUS extract 基因提取

- 第 2 步新增 `Extract genes (Walrus)｜提取基因`：取勾选 accession + 当前 species/genus/family + 中位序列长度，打开 `/tools/walrus/extract/?accs=...&species=...&genus=...&family=...&length=...&source=evolution`。
- 后端新增 `GET /tools/evolution/api/fasta?accs=`（≤200），从 VGV track `seq.json` / Plant_Virus_Full FastaIndex 返回 FASTA。
- extract 页面支持 URL 参数：拉取选中 genomes 填入 query；按 species → genus → family、length 最接近自动选参考 accession，并加载 CDS/gene 列表；修了 `fillRefs` / `loadReference` 竞态（`REF_TOKEN`），避免显示 A 参考但实际用 B。
- 提取完成后原有 `Open in WALRUS` 继续把 CDS cohort 写入 `walrus_pending_fasta` 并打开 WALRUS app。
- 验证（线上）：3 个 PZ480926–PZ480928 → extract 自动选 AY036006.1（2,761 nt / 6 CDS）、3 条 query；跑 cawlign → 3 CDS 通过 QC（pre-coat protein AAK64529.1）；Open in WALRUS 的 localStorage 有 3 条 CDS；页面 200 / health 200。

## [2026-12-04] — /tools/evolution/ 删除 VGV ncov 差异说明面板

- 删除 `与原版 VGV ncov 模块的差异` 整个 `diff-panel`（含说明段、`#dataNote` 和 VGV 返回链接），并移除 init 里对 `#dataNote` 的写入。
- 验证（线上）：页面无该 heading / `#dataNote`；filterNote 正常（55 shown）；Timeline、Trends、Select strains、Variation、Dynamics 面板不受影响；页面 200。

## [2026-12-04] — /tools/evolution/ Group by 去掉 Segment，改为 Completeness

- `Group by` 选项改为 Region / country、Host、Completeness；删除 Segment 分组。
- `groupOf()` 对应返回 Complete / Partial / Unknown；时间轴 legend、上下文行、filterNote 文案同步；时间轴说明改为“按 Group by 分行”。
- TreeTime trait：选 Completeness 时按 display-only 处理，提交自动回退 `trait=region`，不再报 Segment not supported；ttTraitNote 显示 `trait: Region / country (completeness is display-only)`。
- 验证（线上）：选项 3 个；切 Completeness + All 后 84 shown、legend `Complete / Partial / Unknown`、timeline 25 个圆；context `group by Completeness`、filterNote `by completeness`；trait 回退 Region；无 console/pageerror。

## [2026-12-04] — /tools/evolution/ 删除五年区间图；Temporal 改为总量折线

- 删除 `Accessions per 5 years｜五年区间数量` 面板及其 `drawBars()`，第 1 步不再有该图。
- Trends 的 Temporal 不再按国家/地区分色：改成单条 `All sequences` 折线（按年汇总总数），去掉 15 国图例；Country-period / Map / Top 10 仍保留 2×2 + `⤢` 放大。
- 验证（线上）：55 条 → Temporal 1 条 trace、13 个年份点、计数合计 55、无图例；页面无 `#bars` / “Accessions per 5 years” 面板；2×2 仍为 4 个 cell；无 console/pageerror。

## [2026-12-04] — /tools/evolution/ 01/02 完整/全部开关 + Trends 2×2 + 放大弹窗

- 第 1 步筛选栏和第 2 步选株页都加 `Complete｜完整` / `All｜全部` 分段开关，共享 `state.completeOnly`；切换会重建 Segment 选项并重绘 timeline / map / trends / table；默认 Complete，Reset 同步回 Complete。
- Trends 改为 2×2：Temporal / Country-period / Map / Top 10，原独立地图面板合并进网格；每格右上 `⤢` 打开大弹窗——Plotly 图在弹窗内重建（保留缩放/悬停）；地图改为把现有 `#distMap` 节点临时移入弹窗（保留 d3 hover/点击），关闭后原位还原，不再 clone 静态 SVG。Esc / 背景 / × 关闭。
- 地图改为 Plotly `choropleth + scattergeo`，与 Temporal/Country/Top10 使用同一套 Plotly modebar（Download PNG / Pan / Box Select / Lasso / Zoom in-out / Reset），保留国家 hover、气泡颜色和 Top15 标签；放大弹窗内重建 Plotly 地图，不再 reparent/clone。
- 地图网格内 `min-width` 降到 520 px，窄屏单列；第 2 步上下文行增加完整度开关，表格与 Segment 选项即时更新。
- 验证（线上）：第 1 步点 All → 84 shown（Unassigned）、两处开关同步；第 2 步点 Complete → 55 shown；Trends 4 个 cell 全部渲染、map 在网格内、无独立地图面板；Temporal `⤢` 弹窗为 Plotly（3 个 main-svg）；Map 为 Plotly（choropleth + scattergeo、14 个 locations 含 United States / Côte d'Ivoire、7 个 modebar 按钮）；Map `⤢` 弹窗同样是 Plotly 双 trace + modebar；关闭清空弹窗；无 console/pageerror。

## [2026-12-04] — /tools/evolution/ 第 1 步整合 Explorer Trends 三图

- 在 Timeline / Map 之后新增 `Trends｜趋势` 面板，复刻 Explorer Trends 的可视化方式：
  - `Temporal distribution`：Plotly 折线 + markers，按当前分组（Region/Host/Segment）分色，X=Year、Y=Sequence Count，hover 显示该年 Top 3 国家。
  - `Geographic distribution by period`：Top 15 国家 + Other 的水平堆叠条，堆叠段＝采集年代（≤1989 / 1990–1999 / 2000–2009 / 2010–2019 / 2020s），Viridis 深→浅 = 早→近；hover 显示该国家总量。
  - `Top 10 countries`：水平条，颜色与地图气泡同一 Blues 方向，数值标在条末；`Unlabeled` 不进入 Top 10。
- 数据来自当前筛选的有日期序列；改物种/片段/完整性/年份/分组会自动重绘；Plotly 仍按需加载，加载失败显示提示；窄屏 `trend-grid` 自动单列。
- 验证（线上）：默认 55 条 → 15 条分组折线、4 个年代堆叠段、Top10 计数 1/1/2/3/3/5/6/7/7/15；取消 Complete + All segments 后 146 条 → 23 条折线、Top10 以 Sudan/Cameroon/Tanzania… 重排；390 px 单列、页面无横向溢出；无 console/pageerror。

## [2026-12-03] — 全站侧边栏支持收起（Evolution / Photos / Segmented / Nonsegmented）

- `/tools/evolution/` 分类侧栏：`Collapse｜收起` 现在收起整个侧栏（原先只折节点），主区变全宽；左下 `☰ 分类树` 展开。切换步骤时按步骤显隐（选株/结果/动力学步本来就没有侧栏）；移动端收起 = 关闭抽屉。
- `/photos/` 图库筛选侧栏：`.mrail-head` 加 `«` 收起；收起后内容全宽、左下 `☰ Filters` 展开；`data-view` 切到 dash/sub 时展开按钮自动隐藏；移动端用同一按钮开关底部筛选面板。
- `/segmented.html` / `nonsegmented.html` 分类侧栏：桌面端 `×` 现在真正收起 `.ref-sidebar`，左下 `Taxonomy` 按钮展开；移动端保持抽屉；`reference-taxonomy.css` / `.js` 版本 bump 到 v4 / v5。
- `/tools/vgv/gb|mul` 原有 `toggle-btn` 已可收起，复测 `.side-navbar → shrinked` 正常。
- 验证（线上）：Evolution `sidebar flex→none`、`taxExpand flex`、timeline 宽度 1159→1473，移动端抽屉可关；Photos gal 视图 `sidebar block→none`、expand flex；Segmented/Nonsegmented 收起后 `ref-shell ref-side-collapsed`、toggle flex，展开恢复；VGV 侧栏 shrinked 正常。

## [2026-12-03] — /tools/evolution/ 变异图表改为 Plotly 交互（拖动缩放 / 双击复位 / modebar）

- 第 3 步的 self-drawn canvas / d3 图换成 Plotly（按需加载 `/lib/plotly.min.js`，失败回退 d3）：
  - Per-Site Base Abundance：Plotly heatmap，真 Plasma colorscale（`#0d0887 → #f0f921`）、0–1 colorbar、A/T/G/C 四行、hover 显示位点频率；>20k 位点自动分箱到 20k。
  - Mutation rate curve：Plotly scatter + Top 10 hotspot 三角标记，hover 显示 consensus / major / minor；默认 drag box zoom、double-click reset，modebar 提供 pan / zoom in-out / reset / 导出 PNG。
  - 两个图都绑定双击复位，另有 `↺ Reset zoom｜复位` 按钮；加载占位在 Plotly newPlot 前清空，不再残留在图下。
- 按用户要求移除独立的 `Top polymorphic sites` 表格（Explorer 本身也没有这张表，且与图上的 Top 10 热点标记重复）；精确定位/比例改为在图上悬停查看。
- 修复 rate chart 空白：`#varChart svg` 样式同时套到 Plotly 的多个 SVG 图层，每层都被加上白底/边框，顶层背景把曲线盖住；样式改为只作用于 d3 fallback 的 `svg.var-d3`，Plotly 图层恢复透明。
- 验证（线上）：两图均为 `js-plotly-plot` 且 rate chart 的坐标轴/曲线/热点实际可见；heatmap colorscale 首尾 `#0d0887` / `#f0f921`；框选拖动后 x range `[1,3107] → [622,1864]`，双击 / Reset 回 `[1,3107]`；热图 `[1,3107] → [620,1863]` 可复位；modebar Zoom in 生效；无 console/pageerror。

## [2026-12-03] — /tools/evolution/ 3=变异分析（Explorer 复刻）、4=进化动力学、2=精简/全量表格

- 第 3 步改名 `Variation｜变异分析`：job 的 MAFFT 比对现在同时输出逐位点 A/T/G/C 频率；结果页补 Explorer → Variation 的 Per-Site Base Abundance 热图（Plasma、A/T/G/C 四行、悬停看比例、像素分箱）、变异率曲线 + Top 10 热点标记、Top 20 高变异位点表、`variation.json` 下载；Explorer Variation 外链（primer design 仍保留在 Explorer）。
- 第 4 步改名 `Dynamics｜进化动力学`：交互式年代树、TreeTime dated tree / RTT / LTT、phylogeography / mugration、动态迁移地图全部移到该步；新增 VGV multiple alignment & tree iframe（`/tools/vgv/mul/?jobID=...&embed=1`，进入该步才加载）；步骤按钮改为 Variation ↔ Dynamics。
- 第 2 步新增 `精简 / 全量` 表格切换与 `Export CSV`：全量列 Accession / Species / Family / Segment / Segment (std) / Molecule / Length / Completeness / Date / Country / Geo_Location / Host；物种 JSON 重建时写入 `species` / `family` / `segment_raw` / `segment_std` / `molecule` / `geo_location`；切换保留勾选，全量表独立横向滚动。
- 数据：重跑 `tools/vgv_evolution_data.py`（210,741 records / 5,116 species），`species/`（79 MB）、`data.json`、`acc_species.tsv` 已 tar 同步服务器；演示 job 的 `variation.json` 补了 `freq` 数组并回填。
- 验证（线上 39.106.101.94）：全量表 PZ480926.1 行 Species/Family/Molecule/Geo_Location 均有值；第 3 步 heatmap canvas + rate SVG + 20 行热点；第 4 步 8 branches / 3 个 TreeTime SVG / pg+map block，VGV iframe title `Multi Alignment - VGV` 且含 `KJ826528`；390 px 图表/表格内部横滚、页面无溢出；无 console/pageerror。

## [2026-12-03] — /relations/ 病毒档案宿主谱：去掉 0，并改为 Explorer 式「属 → 种」展示

- 原因：`docs/relations/work/build_virus_host_full.py` 把宿主范围表（含文献 `infects_host` 合并）并进 `pairs`，这些对没有 GenBank 序列，记为 `src='x'`、序列数 0；`virusModal` 只按植物界过滤、没看 `src`，于是 CTV（*Closterovirus tristezae*）的 *Citrus junos* / *Nicotiana* / *Nicotiana benthamiana* 以 0 出现在 GenBank 宿主谱里，`hostBarsHtml` 的 `Math.max(2,…)` 还替 0 画了 2% 绿条。
- 修复（借 Explorer Hosts tab 的展示方式）：`docs/relations/index.html` 的宿主谱改为属级分组、可展开到种——属行显示属名、种数、序列数和属级条，点开看种级条与序列数；首个属默认展开，属/种超过 12 条分别有「显示全部/收起」。仅宿主范围/文献层的 `x` 对留在原属内，标 `lit.`（文献），不再显示 0、也不画条。标题栏改为「N 属 · M 个宿主 · K 条 GenBank 序列」。
- GenBank 网络层（`loadVirusHostFull`）仍排除 `src='x'`，避免 GenBank 图层出现 0 序列边；「GenBank hosts」KPI 只计有序列的对（CTV 37→31）。
- 验证（本地 + 线上 39.106.101.94）：CTV 档案 3 属 / 34 宿主（31 GenBank + 3 文献）/ 7,699 序列，属/种展开与「显示全部 31 种」正常；PSTVd（*Pospiviroid fusituberis*）25 属 / 54 宿主（40 + 14 文献）/ 3,001 序列；中英文、390 px 无横向溢出、无 console/pageerror。GenBank 网络 31 条边、最小序列数 1、无零值节点。服务器备份 `docs/relations/index.html.bak_20261203_zerohosts`。

## [2026-12-03] — /tools/evolution/ 结果页引入 Explorer 式变异分析（合并第一步）

- 背景：Explorer 与 Evolution 都是全库序列入口，前者比对后做变异分析，后者比对后做建树/进化；先把 Explorer 的变异分析接进 Evolution 的 job 结果。
- 后端 `tools/vgv_jobs/app.py` 在 MAFFT 完成后计算 `compute_variation()`：逐位点统计 A/T/G/C、`rate = 1 − major base frequency`（与 Explorer → Variation 同定义，gap/N 不计，全 gap 位点为 0），输出 `<job_id>.variation.json`（n_seqs / aln_len / n_variable / mean_rate / consensus / rates / top 20 hotspots）。
- 第 3 步结果页新增 `Variation analysis · this alignment｜变异分析`：5 张统计卡（序列数、比对长度、可变位点、平均变异率、最高位点）、变异率曲线 + Top 10 位点标记（悬停看碱基比例）、Top 20 高变异位点表、`variation.json` 下载、以及 `Open Explorer Variation ↗`（跳 `/explorer/?virus=<species>&tab=mutation`）。
- 旧 job 没有 variation.json 时整卡自动隐藏；演示 job `vgv_20261202_143641_eee087b2` 已用其公开序列回填一份用于线上验证。
- 验证（本地 + 线上）：演示 job → 5 seqs / 3,107 nt / 2,193 variable sites / 25.7% mean / #453 top hotspot，图表 1 个 SVG、热点表 20 行、下载与 Explorer 链接存在；新 job 的写入路径由 `compute_variation()` 单元测试覆盖（4 nt 合成比对：rates 0/0/0.3333/0.3333、consensus AAAT、2 variable sites）；无 console/pageerror。

## [2026-12-03] — /tools/evolution/ 第 2 步去掉筛选栏，改为只读上下文

- 第 2 步不再显示 `Virus & filters` 面板（病毒/片段/完整性/分组/日期/年份只在第 1 步设置），避免与选株表抢空间；筛选结果仍作用于表格。
- 第 2 步标题下新增只读上下文：物种 · 片段 · 完整性 · 年份 · 条数 · group by，并提供 `← Change filters｜调整筛选` 返回第 1 步。
- TreeTime 复选框旁显示当前 trait（Region / Host / Segment not supported），因为分组仍在第 1 步设置。
- 验证：step2 `filterPanel=none`、`sidebar=none`、55 行、上下文与 trait 正确；Change filters 回第 1 步且筛选面板 visible；Group by=Segment 时提示 `trait: Segment (TreeTime not supported)`；无 console/pageerror。

## [2026-12-03] — /tools/evolution/ 选株表新增 Completeness｜完整性 列

- 第 2 步表格在 Length 之后（表格最后一列）新增完整性列，按 species JSON 的 `complete` 字段显示 `Complete｜完整` / `Partial｜部分`，空值显示 `—`。
- 列头 `data-key="complete"`，支持点击排序；移动端表格 `min-width` 860→940 px。
- 验证（本地 + 线上）：默认物种勾选 Complete genomes 时 55 行全为 Complete；取消勾选并选 All segments 后 146 行中 80 Complete / 65 Partial / 1 空；编辑模式仍只生成 Date/Country/Host 输入框；无 console/pageerror。

## [2026-12-03] — /tools/evolution/ 第 2 步全宽 + 表格元数据编辑（本次任务）

- 第 2 步隐藏左侧分类树（与结果/年代树一致），表格占满整宽；病毒搜索与筛选栏保留。
- 新增 `Edit metadata｜编辑元数据`：Date / Country / Host 行内编辑，日期支持 YYYY / YYYY-MM / YYYY-MM-DD（1800–2100），清空日期表示该条不参与 TreeTime 定年；改过的行标 `edited`，可 `Reset edits` 撤销。编辑只作用于本次 MAFFT + TreeTime 任务，不回写数据库，也不改第 1 步时间轴/地图。
- 前端提交 payload 增加 `overrides`；后端 `tools/vgv_jobs/app.py` 新增 `clean_overrides` / `build_tree_meta`：date 写入 `dates.tsv`，country → region、host → host 写入 `states.tsv`，并对日期与字段长度做校验。
- 验证：本地 55 行表格编辑 PZ480926.1 → date 2020-06-15 / country Testland / host Test host，行标记 `edited`、勾选保持；拦截 `/submit` 的 payload 含 `overrides`；非法 `2020-13-01` 阻止离开编辑模式；`Reset edits` 恢复 2024-12-11；后端单元测试 override 日期 2020.4545、states region=Testland、空日期剔除、非法日期/超长字段拒绝。

## [2026-12-03] — /tools/evolution/ 第 1 步新增地理分布地图

- Timeline 与五年柱状图之间新增 `Geographic distribution｜地理分布` 面板：Natural Earth 110m 底图，按当前筛选聚合各国家/地区序列数。
- 有记录国家底色 `#f6d5b8`；圆点固定大小、颜色用 sqrt Blues 编码序列数（1–max）；悬停显示条数、占已落图序列比例、年份范围。
- 国家名规范化 + 别名（USA/United States、Viet Nam、South Korea、Côte d'Ivoire、Czechia…）；110m 底图没有的小岛屿/无国家字段记录单独计入“未落图”。
- 只绘制前 14 大国家的标签并做简单避让；USA/UAE/S. Korea 等使用短名，避免欧洲/西亚/西非小国标签互相覆盖。
- 验证（本地 + 线上）：默认 *Begomovirus gossypigeziraense* 55 条 → 14 个国家/地区、14 个圆点、底色 14 国，Burkina Faso 悬停 `15 accessions · 27.8% of mapped 2013–2016`；*Cucumovirus CMV* 477 条 → 34 国、最大 124、标签 India/China/S. Korea…；切物种/年份/片段后地图重绘；390 px 下地图保持 680 px 内部横向滚动、页面 `scrollWidth=390`；无 console/pageerror。

## [2026-12-03] — /tools/evolution/ 全选修复：筛选结果勾满，单次上限 50→200

- “Select filtered｜全选当前”原先只勾前 50 条；默认物种筛选 55 条时后 5 条永远不勾，看起来像全选失效。
- 前端 `SEL_LIMIT=200`：全选 / 表头全选会勾满当前表格；超过 200 条时勾前 200 并提示 `Filtered N accessions — selected first 200 (per-job limit)`；计数改为 `Selected: n (max 200)`。
- 后端 `tools/vgv_jobs/app.py` `MAX_SEQS` 50→200，已部署并 `systemctl restart vgv-jobs`。
- 验证（线上 39.106.101.94）：默认 *Begomovirus gossypigeziraense* 55 行 → 55/55 勾选、`Selected: 55 (max 200)`、`Selected 55 filtered accessions.`；*Cucumovirus CMV* 477 条（表格 400 行）→ 勾 200、`Filtered 477 accessions — selected first 200 (per-job limit).`；API：55 个 dummy accession 过长度校验（返回 unknown accession），201 个返回 `too many accessions (limit 200)`；`/api/health` 200。

## [2026-12-03] — /tools/evolution/ 表格链接修正：VGV 参考轨进浏览器，其余逐条进 NCBI

- 表格里的 `Open ↗` / accession 链接原先全部落到 `/explorer/?virus=<species>`，同一物种所有行都是同一个物种页，无法定位到具体 accession。
- 页面加载 `/tools/vgv/track/index.json`（54 个参考轨 accession）：有轨道的行链接 `/tools/vgv/gb/?spe=<acc>&loc=<acc>:1..<len>&track=seq+ref+pro+prodom`，标注 `Genome ↗`；其余逐条链接 `https://www.ncbi.nlm.nih.gov/nuccore/<acc>`，标注 `NCBI ↗`。
- 按用户要求不保留独立 `Link` 列：只保留 accession 单元格上的逐条链接（悬停提示 Genome / NCBI），表格恢复 7 列。
- 验证（本地 + 线上）：默认 *Begomovirus gossypigeziraense* 行 PZ480926.1 → NCBI nuccore；*Begomovirus ipomoeasaopauloense* 的 JQ621844.1 → `/tools/vgv/gb/?spe=JQ621844.1&loc=JQ621844.1:1..2769&track=seq+ref+pro+prodom`（本地打开 VGV 页含 accession 文本、5 个 SVG），同表其余 5 行 NCBI；表头 7 列，无 Link 列；无 console/pageerror。

## [2026-12-03] — /tools/evolution/ 拆成 4 步工作流（时间概览 → 选株 → 结果 → 年代树）

- 页面由“时间轴 + 表格 + 结果 + 交互树”全部纵向堆叠，改为顶部步骤条（`Timeline｜时间概览` → `Select strains｜选择毒株` → `Result｜分析结果` → `Time tree｜年代树`），一次只显示一个视图。
- 共享的病毒/片段/日期筛选移到独立 `Virus & filters` 面板，时间概览与选株两步共用；进入结果/年代树后自动隐藏，并隐藏左侧分类树，图表占满整宽；全库总览与“与原版差异”说明只在第 1 步显示。
- 结果页只保留统计卡、TreeTime banner、年代树/RTT/LTT、phylogeography 与迁移地图；交互式年代树拆到第 4 步，首次进入时懒渲染（避免隐藏容器 0 宽度），返回结果页再进入保留缩放/搜索状态。
- 步骤状态：结果/年代树在 job 完成前禁用；结果生成后自动跳到第 3 步，并提供 `Open interactive time tree` 按钮；`?jobID=` 旧链接默认落在结果页。
- URL 同步 `?step=explore|strains|result|tree`，可直接深链；物种、筛选与 jobID 保留。
- 验证（本地 Chrome headless 1600 px / 390 px）：4 步切换正确；第 2 步勾选后切走再回来仍为 `Selected: 1 / 50`、表格 55 行不重绘；`?jobID=vgv_20261202_143641_eee087b2` 旧链接 → 结果页 3 个 TreeTime SVG，点开年代树 8 branches / 5 labels / 1458 px；无 job 时第 3/4 步禁用；390 px `scrollWidth=390`；两轮全流程 8 次切换无 console/pageerror。

## [2026-12-03] — /tools/evolution/ 时间轴聚合 + 1/2/5 年时间跨度滑块

- 去掉“同一行内日期间隔 ≥2 年错开”的逐条泳道堆叠（同一年多条会在同列竖着叠成一串小点），改为按“地区/寄主/片段 × 时间档”聚合：每个分组每档只画一个圆，面积（√ 比例）编码序列数。
- 新增 `Time bin｜时间跨度` 滑块（可拖动，三档 1 / 2 / 5 年）；档位按公历对齐（2 年档 2012–2013，5 年档 2010–2014）。年份区间被 From/To 截断时按可见子区间定位并计数，悬停提示注明 `bin 2015–2019 (clipped by date filter)`。
- 圆内数字显示该档条数；悬停列出 accession（前 8 条）并标注 Release_Date 回退条数；点击圆把下方表格筛选到该档区间（沿用原聚合视图交互）。
- 移除 400 条阈值分支和逐条时间轴渲染函数，避免同一物种因条数不同出现两套视觉规则。
- 验证（本地 + 线上 39.106.101.94，Chrome headless 1600 px / 390 px）：默认 *Begomovirus gossypigeziraense* 55 条 dated → 1 年档 28 圆（Burkina Faso 2013–2016 = 5/4/4/2）、2 年档 26 圆（= 5/8/2）、5 年档 22 圆（Burkina Faso 2010–2014 = 9、2015–2019 = 6）；5 年档悬停 `Burkina Faso · 2010–2014: 9 accessions`，点击后 From/To = 2010/2014、表格 19 行（含全部地区）；From=2017 时 5 年档显示 `2017–2019` 并标注 clipped；Reset 回到 1 年档 / 1999–2024 / 28 圆；Region/Host/Segment 三种分组在 5 年档均无重复坐标；390 px `scrollWidth=390`，工具栏宽 344 px 无溢出；无 console/pageerror。

## [2026-12-03] — /tools/evolution/ 卡片分层：全库总览置顶 + 每病毒独立统计卡

- 全库 5 张汇总卡从 Timeline 面板移到页面顶部独立的 `Database overview｜全库总览` 面板（全宽，位于分类侧栏 + 主区之上）。
- 新增 `Current virus` 卡片组：选中物种后显示该物种的 accessions / complete genomes / complete + dated（collection/release 拆分）/ countries / year range；标题行同时显示 NCBI 别名与 order · family · genus。
- 物种切换时卡片立即用物种索引刷新，不等待 `species/<id>.json` 加载完成。
- 验证（线上 39.106.101.94）：默认 *Begomovirus gossypigeziraense* → 146 / 80 / 80（68 collection + 12 release）/ 20 / 1999–2024；切 *Cucumovirus CMV* → 5,544 / 477 / 477（324 + 153）/ 34 / 1969–2026；390 px 无横向溢出，无 console/pageerror；job 结果卡未受影响。

## [2026-12-03] — 站点启用 HTTPS（Let's Encrypt IP 证书）＋ 对接 WASM 多核模式

**背景**
- 之前站点是纯 HTTP，浏览器不暴露 `SharedArrayBuffer`，WASM 对接只能单线程（Vina 1.2.7）。
- 用户要求上 HTTPS 并启用多核。

**实现**
- HTTPS：Let's Encrypt **IP 证书**（`39.106.101.94`，`shortlived` profile，160 h）；certbot 5.10 venv
  （`/opt/certbot-venv`）+ webroot；nginx `listen 443 ssl` + `ssl_certificate`；80/443 并存，不强制跳转。
- 续期：`certbot-renew.service` drop-in 指向 venv certbot，`--deploy-hook "systemctl reload nginx"`；
  `certbot renew --dry-run` 通过（6 天证书，timer 每 12 h 检查）。
- `/docking/wasm/` 加 COOP/COEP/CORP（仅该路径）；HTTPS 下 `crossOriginIsolated=true`，SAB 可用。
- 页面支持三引擎：
  - 自动 / HTTPS：**Vina 1.2.7 多线程（自编 pthread 构建）**，默认 4 线程；
  - 手动：Webina 1.0.5（Vina 1.1.2，pthread，兼容模式）；
  - HTTP 或手动：TCMScience（Vina 1.2.7，单线程，与服务器同版本）。
  - `docs/docking/wasm/Webina/` 新增 `vina.js` / `vina.1.0.5.js` / `vina.worker.js` / `vina.wasm` + LICENSE。
- 新增 **Vina 1.2.7 pthread WASM 构建**（源码留在 `30.docking/vina_wasm_pthread/`）：
  - 基于 TCMScience 的 1.2.7 单线程移植；`parallel.h` 改为 `std::thread`（静态分区 + 动态取号），
    `vina_wasm.cpp` 接受 `cpu`，Boost thread shim 改为 `std::mutex` / `std::thread`；
  - Emscripten 4.0.23 + Boost 1.83 headers；`-pthread`、`PTHREAD_POOL_SIZE=4`、8 MB 线程栈；
  - 产物 `docs/docking/wasm/mt/vina-1.2.7-mt.{js,wasm}`（wasm 515,977 字节），loader 的 pthread
    worker URL 从 `.mjs` 改为 `.js`（nginx MIME 兼容）。
- `app.py` 的 `/api/prep` 返回 `engine: wasm-vina-1.2.7-single`。

**验证（线上 39.106.101.94，2026-12-03）**
- `https://plantvirusdb.top/` 200，issuer `Let's Encrypt YE1`，SAN IP，到期 2026-12-09；`http://` 仍 200。
- `/docking/wasm/` 返回 COOP/COEP/CORP；Chrome `crossOriginIsolated=true`、`typeof SharedArrayBuffer==='function'`。
- 1xdn + ATP 原始 PDBQT，e=8 / seed=42：**1.2.7 4 线程 30.8 s，top1 -10.139295973825051**；
  与 1.2.7 单线程（93.2 s）**逐位一致**。
- 线上 7XCD + 配体，e=8：1.2.7 4 线程 **6.7–7.8 s**；1.1.2 4 线程 8.1 s；1.2.7 单线程 18.4 s；均无 pageerror。
- 8 线程请求会因 pool=4 阻塞，页面只开放 2/4 线程。
- `/api/prep` 线上 1.27 s 返回 box + PDBQT；`/api/dock` 服务重启后 health 正常。
- 证书续期 dry-run 通过；timer 已覆盖为 venv certbot。

## [2026-12-03] — /relations 网络三视图加 GenBank 数据层；/network 下线

**背景**
- `/relations` 的 Network / Sankey / Matrix 之前只投影文献三元组（1,692 条），而 `/network` 的
  媒介–病毒–宿主 tab 与之重叠、且数据源是旧的 `virus_vector_host.tsv`（2,092 行、仅 curated），
  没有并入 `relations_assertions.json` 的 audited 证据；两个页面数字对不上。
- `/network` 真正独有的是全库 GenBank 病毒–宿主网络，但该能力可以直接并入 `/relations` 的图表层。

**实现**
- `/relations` 的 Network / Sankey / Matrix 增加「文献三元组 / GenBank 宿主」双层切换：
  - 文献层：病毒 × 媒介 × 宿主（原逻辑）；
  - GenBank 层：病毒 × 宿主，按序列数画边/流量/热图（热图颜色取 log10 序列数）；
    与文献三元组重合的对用 **红色加粗边 / 红色流 / 红点** 标出，tooltip 同时给
    GenBank 序列数、文献论断数、DOI 数和媒介。
  - GenBank 层支持搜索、科/属/组别下拉、分类树、`?view=&layer=gb` 深链；序列数为 0 的
    宿主记录保留并在计数行注明；Sankey 只画正序列数，避免 0 值流。
  - 修正热图矩阵行列索引写反导致转置/裁切的问题；Sankey 去掉节点上的字符串 label 并延迟
    resize，解决切换视图后沿用旧宽度、宿主节点被裁掉的问题。
- `/network/` 下线：nginx 301 → `/relations/?tab=triplet&view=network`；移除首页 JSON-LD、
  sitemap、`/relations` 弹窗、explorer drawer、host/vector 目录页和实体页生成器中的
  `/network/` 链接；`docs/network/` 保留为历史数据源但不再对外服务。
- 重建实体页：2,982 页（2,563 host + 419 vector），`/network` 引用归零；实体页的
  Network/Sankey 统一走 `/relations/explorer/`；`Mythimna separata` 按当前合并数据下线
  （远端已归档）。509 个页面更新，少数宿主/媒介页随合并数据刷新计数（如
  *Nicotiana tabacum* 证据 33→30、媒介 19→17）。

**验证（2026-12-03，线上 39.106.101.94）**
- `/network/`、`/network/index.html`、`/network/?virus=…` 均 301 到
  `/relations/?tab=triplet&view=network`。
- `/relations/?tab=virus&q=Closterovirus%20tristezae&view=network&layer=gb`：34 对
  GenBank 病毒–宿主、7,699 条序列、2 对有文献支持、3 个 0 序列宿主记录；图中 2 条红边。
- Sankey：31 条正序列数流、2 条红色文献流；Matrix：20 个热图格 + 2 个红点；
  文献层矩阵 59 个格，行列方向正确；无 console/pageerror。
- 站内 `curl` 检查：sitemap、首页 JSON-LD、`/relations/`、host 目录页均无 `/network/` 链接。

## [2026-12-03] — 基因组图加一层按基因功能着色（gallery-2）

**需求**
- 在 gallery-1 布局基础上，用户要求再加一层按基因功能着色（复制 / 衣壳 / 移动 / 调控等）。

**改动**
- 新增 `41.genome_maps/plantvirus_color_table.tsv`：按 `/product` 正则把 CDS 分为
  Polyprotein / Replication / Coat / Movement / Protease / Silencing-regulatory / Other 七类；
- 新增 `41.genome_maps/plantvirus_default_colors.tsv`：无 `/product` 的 CDS 兜底为同一浅蓝；
- `build_genome_maps.py` 所有圈图、线图、panel 命令统一加 `-t` + `-d`；
- `STYLE_VERSION` 升到 `gallery-2`，SVG 根节点写 `data-pvdb-style="gallery-2"`，
  旧图缓存自动失效；
- README 增加功能色表与匹配示例。

**结果**
- 6,293 张单图 + 914 个 panel 全部以 `gallery-2` 重画；数量/拓扑/节段规则不变。
- 代表效果：Ageratum DNA-A（Rep/AC1/AC3 蓝、AV2 绿、coat 橙、AC2/AC4 紫）、
  CMV panel（replicase/RdRp 蓝、2b 紫、3a 绿、capsid 橙）、
  Nanovirus panel（DNA-R 蓝、DNA-S 橙、DNA-M 绿、其余浅蓝）。
- 校验：7,207 个 SVG，0 missing / 0 error / 0 orphan。

## [2026-12-03] — 基因组图视觉重做：对齐 gbdraw 官方 gallery（gallery-1）

**背景**
- 用户对照 <https://gbdraw.app/gallery/> 指出第一版 `41.genome_maps` 的 SVG “好丑”。
- 第一版只用了最小参数：标签 11 pt / 定义 14 pt、未分链、GC 环按 gbdraw 默认 1 kb 窗口
  在 2–3 kb 病毒上呈粗多边形；线图标签压在色块里，整体偏小。

**改动**
- `41.genome_maps/build_genome_maps.py` 新增 `STYLE_VERSION = "gallery-1"`，按官方示例重做：
  - 圈图：`--separate_strands --track_type middle`，标签 14 pt、定义 20 pt，
    `--label_line under --label_protection halo`，2–10 kb 用 `--window 250 --step 25`
    平滑 GC/skew，<2 kb 关闭 GC/skew；
  - 线图：`--separate_strands --scale_style ruler --legend left`，标签按长度
    18/22/24 pt，正负链分上下两道；
  - 多节段 panel：`--multi_record_size_mode equal` + 顶部 `--plot_title`，
    环形 panel 继续注入节段名；
  - 每个 SVG 根节点写 `data-pvdb-style="gallery-1"`，缓存检查同时校验风格，
    改风格自动整体失效。
- 文档 `41.genome_maps/README.md` 增加“视觉风格”表；`config.py` / `index.json`
  增加 `style` 字段。

**结果**
- 6,293 张单图 + 914 个 panel 全部以 `gallery-1` 重画；数量、拓扑规则、节段规则不变。
- 校验：7,207 个 SVG，0 missing / 0 error / 0 orphan。
- 线上清单：<https://plantvirusdb.top/data/genome_maps/index.json>。

## [2026-12-03] — /tools/evolution/ 改为全库按物种惰性加载（21 万条 → 5,178 个物种文件）

**背景**
- 旧版 `/tools/evolution/` 只读 VGV 的 54 条参考轨（一个物种基本 1 条基因组），每个病毒只有一条序列，无法做种内进化。
- 先改为 `Plant_Virus_Ref`（8,809 条）后，用户明确要求基于 **full db**（`Plant_Virus_Full.Info.tsv` / `Plant_Virus_Full.fasta`）。全库无法整包塞给浏览器，因此改为“物种索引常驻 + 单物种记录按需加载”。

**实现**
- `tools/vgv_evolution_data.py`：
  - 数据源改为 `Plant_Virus_Full.Info.tsv`（线上 213,677 行），只保留 `Plant_Virus_Full.fasta` 里有序列的 accession（线上 211,131 条；无序列的 2,545 条跳过）。
  - 产出 `docs/tools/evolution/data.json`（summary + 5,178 个物种的索引，1.2 MB）、`species/<sha1>.json`（单物种全部记录，共 45 MB，最大单文件约 1 MB）、`acc_species.tsv`（7.2 MB，供 job 导出器查物种名）。
  - 每物种统计 `n_complete` / `n_dated_complete` / `n_countries_complete`；默认物种按“完整+有日期序列数 × 完整记录国家数”选取，并排除 viroid 科（线上当前 *Begomovirus gossypigeziraense*）。
  - 过滤：`Collection_Date < 1900` 视为未定年（全库有 1009/1023 这类录入错误）；长度 > 60,000 nt 跳过（与 job 的 `MAX_LEN` 一致，同时排除 chlorovirus/细菌污染）；`acc_species.tsv` 只写可用 accession。
- `docs/tools/evolution/index.html`：
  - 首屏只加载 1.2 MB 物种索引；选中物种后再 fetch `species/<id>.json`，内存缓存已加载物种。
  - 时间轴：≤400 个 dated 点画单条序列；>400 时按“分组 × 年份”聚合，圆点大小＝该年该分组序列数，点击把表格限定到该年（*Babuvirus musae* 1,569 个 dated 点 → 80 个聚合点）。
  - 表格最多渲染 400 行并提示剩余数量；列改为 Accession / Segment / Date / Country / Host / Length。
  - 分组改为 Region / Host / Segment（单物种视图下 genus/species 分组无意义）；TreeTime 选择 Segment 分组时阻止 mugration（只有 1 个 state）。
  - `?species=` 深链直接选物种；`?acc=` 通过新 API `/tools/evolution/api/lookup?acc=` 解析物种。
- `tools/vgv_jobs/app.py`：`INFO`/`REF_FASTA` 切到 Full；`FastaIndex(Plant_Virus_Full.fasta)` 213,677 条；`META` 增加 `segment`；`states.tsv` 增加 `segment` 列；新增 `/lookup`。
- `tools/vgv_msa_export.py`：物种名优先读 `docs/tools/evolution/acc_species.tsv`，缺失时回退 Ref.Info。
- `docs/tools/vgv/gb/index.html`：Virus-Evolution 侧栏链接带当前 accession。

**验证（2026-12-03，线上 39.106.101.94）**
- `/tools/evolution/data.json` → 211,131 条 / 64,274 完整 / 148,474 有日期 / 44,317 完整+有日期 / 5,178 物种 / 1,420 个物种有 ≥3 条完整+有日期；`/tools/evolution/api/health` 返回 `ref_accessions=213677`。
- Playwright：默认 *Begomovirus gossypigeziraense*（146 条、80 完整、68 完整+有日期、20 国）；`Cucumber mosaic virus` → *Cucumovirus CMV*（5,544 条、477 完整、324 完整+有日期）；*Babuvirus musae* 1,569 dated 点聚合成 80 个圆点、表格提示 “first 400 of 1682”；无 console/pageerror。
- 端到端 job（全部为 full-only accession）：6 条 *Begomovirus gossypigeziraense*（Niger/Jordan/Egypt/Israel/Oman/UAE，2007–2014）+ TreeTime → 2,791 nt、6/6 dated tips、R²=0.222、5 个 migration events、迁移卡/地图渲染。测试 job 已删除，jobs 列表恢复 7 条。

## [2026-12-03] — /tools/evolution/ 自适应改造；/tools/analyze/ 下线

**/tools/evolution/ 自适应**
- `.wrap` 改为流式（`width:100%`，`max-width:1920px`，与首页同宽），hero/卡片/面板随视口缩放。
- 时间轴与五年柱图宽度取容器实际宽度（下限 680），窄屏在 `.chartwrap` 内横向滚动，不再整体缩小；窗口 resize 160 ms 防抖重绘。
- From/To 年份从只读数字改为可编辑 number 输入，与 range 滑块双向同步、越界自动收敛；时间轴刻度强制包含 1974/2023 两个端点。
- ≤900px：表格最小宽 860 横向滚动、控件换行、面板内边距收紧；≤560px：卡片两列、滑块独占一行。
- 同时移除页内对 `/tools/analyze/` 的三处引用。

**/tools/analyze/ 下线**
- 用户判定手工粘贴 FASTA 的本地 WASM 工作台（identity/Ka/Ks/popgen/NJ/RTT/Fitch）对数据库门户无额外价值，且与 Evolution 入口重叠。
- `docs/tools/analyze/` 原样归档到 `_archive/tools_analyze_20261203/`（含 MUSCLE/FastTree 许可），站点目录只留 meta-refresh 跳转页。
- nginx `/tools/analyze`、`/tools/analyze/` → 301 `/tools/evolution/`；移除该目录的 wasm MIME/缓存块。
- 同步移除导航项、首页卡片、VGV index / select_sequences / showcase 的入口与说明、README 路由行；`tools/wasm_kernels/README.md` 标注浏览器入口已下线。

**首页分区合并**
- 删除首页已空的 Analysis Tools 区块；Browser Workbench (WALRUS) 与 Time-Calibrated Phylodynamics 两张卡片并入 Sequences & Structures（与全站导航分组一致），Virus Explorer 保持末位。
- Identification & Annotation：SRA STAT、Serratus Discovery 前置到 Virus-Identify 之前（顺序改为 监测/发现 → 鉴定 → 注释 → 提交）。
- 入口定名：**Virus-Genetics**（原 WALRUS/Gene Workbench）与 **Virus-Evolution**（原 Evolution Timeline；导航保留 TreeTime 提示），与 Virus-Identify 形成命名族；首页卡片、导航、VGV 侧栏、showcase、analyze 跳转页与页面 H1 同步。

**验证**
- 本地 1920 / 1366 / 390 三档 Playwright：无 console error；桌面图宽 1834 px，390 px 下图表 680 px 在容器内横滑、页面无横向溢出；resize 后图宽 1205→680；From=1990 时 53 shown；To 输入 1960 收敛到 1974。
- 线上：`/tools/evolution/` 200、`/tools/analyze/` 301；导航与首页无 analyze 入口。

## [2026-12-03] — 参考蛋白详情页补回蛋白序列，并置顶

**背景**
- `/reference/protein/reference/orf/NC_116488.1|YP_013024979.1` 的
  Protein sequence 卡片显示 `0 aa` 和 “No protein sequence stored…”；
  参考库所有 ORF 详情页同样为空。
- 原因：`load_reference_set()` 把 `rec["protein"]` 硬编码为 `""`，
  参考库从未加载过蛋白序列。

**实现**
- `24.orf_annotation/app.py`：
  - 新增 `load_reference_proteins()`，从
    `analysis/hyp_protein/pv_all_cds.faa` 按 `protein_id` 读取 GenBank
    提交翻译（mtime 缓存）；文件缺失时用 `translate_reference_cds()` 按
    `reference_genomes.fna` 坐标翻译兜底。
  - 参考库 `aa_len` 改为实际蛋白长度（成熟肽 / 移码 CDS 与坐标跨度不同）。
  - `find_reference()` 先精确匹配 orf_id 再匹配 genome id，修复
    `OU862947.1|` 这类以 `|` 结尾的 orf_id 详情页 404。
- `24.orf_annotation/templates/orf.html`：Protein sequence 卡片移到页面最上方，
  并补 `id="seq"` 锚点（“蛋白序列”链接此前指向不存在的锚点）。
  卡片右上角新增「复制 / Copy」按钮：优先 Clipboard API，HTTP 环境退回
  `execCommand('copy')`，成功后按钮显示「已复制 / Copied」1.5 秒。

**验证（2026-12-03，本地 + 线上 39.106.101.94）**
- 本地全库：22,110 条 CDS，22,100 条取到 GenBank 翻译且与提交序列逐条一致；
  剩余 10 条为坐标越界脏数据（起点 3,329,516），仍显示无序列。
- 线上 `NC_116488.1|YP_013024979.1` → 304 aa，序列与 GenBank 一致；
  随机抽样 50 条（含负链）API 蛋白均非空、长度与 `aa_len` 一致；
  参考首页 / 基因组页 / TSV 导出均 200。
- 线上 Playwright 点击复制按钮：HTTP 环境 `navigator.clipboard` 不可用，
  走 `execCommand` 兜底成功，按钮文案 `复制 / Copy` → `已复制 / Copied` →
  1.5 s 后复原。

## [2026-12-02] — 病毒名不再显示缩写：ZYMV → Zucchini yellow mosaic virus

**背景**
- 用户看到表格 Virus 列整列是 `ZYMV`，左栏 Top viruses 还有
  `Ilarvirus PNRSV` / `Cucumovirus CMV` 这类“属名 + 缩写”。
- 原因：症状记录的 `display` 字段本身就是缩写（`vx=abbr`），
  实体索引虽然带全称别名，但前端只保留了 alias→key 映射，没有保留可读名。

**实现**
- `loadEntityLookup()` 额外构建 `ENT_DISPLAY` / `ENT_N`：从
  `virus_entity_lookup.json` 的 `entities` 里挑可读全称（优先 Title Case、
  以 ` virus` 结尾的 common name，避开 `...cucumovirus` 属名与 strain 后缀）。
- `preferredVirusName()`：显示名是纯大写缩写或含 2+ 连续大写字母
  （ZYMV / ACMV / Ilarvirus PNRSV / Cucumovirus CMV / ApMV）时，替换为全称；
  否则保留原显示名。缩写行的副标题回填 ICTV 名（如 Potyvirus cucurbitaflavitesselati）。
- 左栏 Top viruses 改为按实体键聚合，并使用同一套全称；点击仍按全称筛选。
- 主搜索与 Virus 列筛选的 haystack 加入实体别名，输入 `ZYMV` 仍能命中。

**验证（2026-12-02，本地 1900×1000，Playwright）**
- 筛 `ZYMV` / `Zucchini yellow mosaic virus` 均返回 26 行，显示
  `Zucchini yellow mosaic virus | Potyvirus cucurbitaflavitesselati`；
  `ACMV` → `African cassava mosaic virus`；左栏显示
  `Prunus necrotic ringspot virus`、`Cucumber mosaic virus`、`Apple mosaic virus`；
  AROWS 中纯大写显示名为 0；无 console error。

## [2026-12-02] — 同宿主重复行：通名 PVDCDB 行丢弃，记录按病毒×宿主聚合

**背景**
- 用户看到 Abutilon mosaic Brazil virus 的 `Blainvillea rhomboidea` 出现两次：
  一行是 PVDCDB 病害（Blainvillea rhomboidea mosaic disease），一行是同寄主的
  症状记录（病害 —，症状更全）；Malva / Nicotiana / Sida 等还出现只有 `mosaic`
  的 `—` 行，来自被隐藏病害名的 PVDCDB 通名记录。

**实现**
- `docs/diseases/index.html`：
  - PVDCDB 寄主-症状通名（`isGenericPvdDisease`）**整行丢弃**，不再保留为 `—` 行。
  - 症状记录先按「病毒 × 宿主」聚合：同一寄主的多条记录合并症状/组织/来源/refs。
  - PVDCDB 病害行若存在同病毒-宿主的记录聚合，吸收其症状/组织/refs/来源，
    不再单独输出该记录行；未被吸收的记录聚合每病毒-宿主只出一行。
  - 结果：Abutilon mosaic Brazil virus 从 6 行降到 2 行（Blainvillea 病害行带
    `leaf root`，Sida 记录行）；AbMV 11 行，病害行与同宿主记录合并。
- build 标记改为 `2026-12-02e · association-rows · host-merged`。

**验证（2026-12-02，本地 1900×1000，Playwright）**
- Abutilon mosaic Brazil virus：2 行，无同宿主重复；Blainvillea 行
  `Blainvillea rhomboidea mosaic disease | Blainvillea rhomboidea |
   mosaic mottle chlorosis yellowing stunting leaf curl | leaf root`。
- 全表 12,837 条关联 / 5,213 病毒；筛病害 / 宿主 / 症状、?virus= / ?symptom= /
  ?disease=、curated/review 层、CSV 均正常；无 console error。

## [2026-12-02] — /diseases/ 移除 Literature 列：句级文献归 /litmin/ 与 /relations/

**背景**
- 用户问表格最后一列参考文献的来源，认为每行重复的 Impact / Resistance / Vector 计数
  没有意义；媒介证据应放到 `/relations/`，其他句级文献此前已有专门页面。
- 核查：该列是 LIT-AUDIT 句级证据层，来源为 `impact_literature.json`（经济影响）、
  `resistance_literature.json`（抗性/感病）、`vector_literature.json`（媒介/传播）；
  计数是**病毒级**的，按病害的病毒列表重复挂到每一行，所以看起来重复且无意义。

**实现**
- `docs/diseases/index.html`：`COLS` 去掉 Literature；`cellsAssoc()` 不再渲染
  `virusLitCell()`；移除 `lit` 列筛选与 URL `cf_lit`；不再加载
  `disease_lit_counts.json` / `disease_lit_viruses.json`。
- 表格说明增加入口链接：Impact / Resistance / Vector 句级证据 →
  [`/litmin/`](https://plantvirusdb.top/litmin/)；媒介与传播关系 →
  [`/relations/`](https://plantvirusdb.top/relations/)。
- 左栏 Related views 增加 **Literature evidence →** 与 **Vector & host relations →**。
- CSV 去掉 Impact / Resistance / Vector 三列，保留
  Virus / Disease / Host / Symptoms / Tissue / Photos / Source。
- build 标记改为 `2026-12-02d · association-rows · no-lit-col`。

**验证（2026-12-02，本地 1900×1000，Playwright）**
- 表头 6 列：virus / disease / hostl / symptoms / tissue / photos；页面 `.litbtn` 数量 0；
  表格说明链接为 `/litmin/` 与 `/relations/`；左栏出现两个新入口；
  CSV 表头 7 列；无 console error。

## [2026-12-02] — Photos 列移到 Tissue 之后、Literature 之前

**背景**
- 用户要求照片列放到组织列之后、参考文献列之前，保持
  Virus → Disease → Host → Symptoms → Tissue → Photos → Literature 的阅读顺序。

**实现**
- `docs/diseases/index.html`：`COLS`、`cellsAssoc()` 的 td 顺序、CSV 表头与行顺序同步调整；
  Photos 的行内筛选/排序逻辑不变。build 标记改为 `2026-12-02c`。

**验证（2026-12-02，本地 1900×1000，Playwright）**
- 表头 data-k 顺序为 virus / disease / hostl / symptoms / tissue / photos / lit；
  AbMV 首行照片单元格位于 Tissue 之后；CSV 表头为
  `Virus, Disease, Host, Symptoms, Tissue, Photos, Impact, Resistance, Vector, Source`；
  无 console error。

## [2026-12-02] — Disease 列不再显示 PVDCDB 寄主-症状通名

**背景**
- 用户多次指出 `Musa sp. bunchy top disease`、`Malva parviflora virus disease`、
  `Nicotiana benthamiana virus disease` 这类条目：它们是 PVDCDB 按寄主+症状起的
  通名，同一名字挂在几十种病毒下，不是该病毒真实的病害名。

**实现**
- `docs/diseases/index.html` 新增 `isGenericPvdDisease(name, nv)`，满足任一条件即
  不作为 Disease 显示：`nv > 2`（多病毒共享）、以 `virus disease` 结尾、含 `sp.`/`spp.`。
- 这些 PVDCDB 行仍保留宿主/症状/组织作为记录行，Disease 显示 `—`；
  病毒特异病名（`nv<=2` 且非通名，如 Abutilon mosaic disease）继续显示。
- `(N)` 计数继续不显示；build 标记改为 `2026-12-02b · association-rows · no-generic`。

**验证（2026-12-02，线上 39.106.101.94，Playwright）**
- 页面文本不再包含 `Musa sp. bunchy top disease`、`Malva parviflora virus disease`、
  `Nicotiana benthamiana virus disease`；AbMV 保留 5 个特异病名，其余为 `—` 记录行；
  Abaca bunchy top virus 的 Disease 列为 `—`；无 `.dsh` 元素、无 console error。

## [2026-12-02] — 病害列移除 (N) 共享病毒数标记

**背景**
- 用户看到病害名后的 `(6)` / `(3)` / `(79)`，问“这些是什么东西，删了”。

**实现**
- `docs/diseases/index.html`：
  - 移除病害名后的 `<span class="dsh">(N)</span>` 及悬停说明；
  - 移除 Disease 列头 tooltip 里关于括号数字的解释；
  - 删除 `.dsh` 样式。PVDCDB 病名恢复为纯文本（只有本地已复核实体才可点开
    dossier），不再显示关联病毒数。
- `pvdcdb_diseases.json` 的 `nv` 字段保留为内部元数据，但前端不再渲染。

**验证（2026-12-02，线上 39.106.101.94，Playwright）**
- AbMV 行显示 `common tobacco mosaic disease`、`Malva parviflora mosaic disease`、
  `Nicotiana benthamiana mosaic disease`，不再带 `(20)` / `(7)` / `(35)`；
  页面无 `.dsh` 元素，无 console error。

## [2026-12-02] — /diseases/ 改为「一行 = 病毒 × 病害 × 宿主 × 症状 × 组织」

**背景**
- 原表一行一个病毒，把不同来源的病害名、寄主、症状、组织并成四个集合；同一行里
  Abutilon mosaic disease 与 Nicotiana benthamiana 的症状/组织并排，读起来像
  同一观察结果。用户要求允许同一病毒多行，每行的病害/宿主/症状/组织必须来自
  同一个来源单元，不能跨记录混合。

**实现**
- `docs/diseases/index.html` 新增 `buildAssocRows()`，按来源单元生成关联行：
  - PVDCDB：病害 × 病毒 × 宿主（`PVDH[disease].v[virus]` 逐寄主拆行），症状取该病害
    登记的类别；组织该层不提供，留空。
  - 症状记录：病毒 × 宿主 × 症状 × 组织；宿主范围（`host_latin` 多值）按寄主拆行。
  - 已复核病害实体：病害 × 病毒；若 PVDCDB 已有同一病毒-病害对则不重复；宿主/
    症状/组织该层不提供，留空。
  - 只有 DPV 文本档案、无其他关联的 74 个病毒：一行一寄主保留档案行。
  - 完全相同的 (病毒, 病害, 宿主, 症状, 组织) 元组合并并标 ×N。
- 表格：同一病毒可占多行；连续行只在第一行显示缩略图与文献计数，行首加分组线；
  排序、列筛选、左栏筛选、分页、上下文筛选都按行内字段生效。
- CSV 改为一行一条关联，新增 `Source` 列（PVDCDB / 记录来源 / Curated / Text）。
- 数据清理：`vx=*unresolved` 的记录不进入关联表；明显句子片段
  （含 " of " 或 "the virus" 且不在实体/别名表）不生成病毒行。
- `?disease=` 上下文改为按行内病害名匹配（解析不到实体名时仍退回病毒集合）。

**验证（2026-12-02，本地 1900×1000 + 线上 39.106.101.94，Playwright）**
- 全表 19,835 条关联 / 5,213 个病毒；AbMV 19 行，前 9 行为 PVDCDB 病害行
  （病害/宿主/症状逐行对应），其余为记录行（病害 —，宿主/症状/组织来自同一记录）。
- 病害列筛选 `Abutilon mosaic disease` → 1 行；宿主筛选 `Nicotiana` → 4 行；
  `?virus=Cucumber mosaic virus` → 185 行；`?symptom=symptom_mosaic` → 8,360 行；
  `?disease=PVDB-D00006` → 1 行（Tobacco curly shoot virus / Ageratum yellow vein）。
- 已复核病害链接打开 drawer 正常；AbMV CSV 20 行（含表头），Source 列正确；
  无 console error。

## [2026-12-02] — 病毒行病害列：区分病毒特异病名与 PVDCDB 寄主-症状通名

**背景**
- 用户指出 `/diseases/` 里 Abutilon mosaic virus 一行列出 6 个病害，怀疑数据有误。
- 核查：这些名字来自 PVDCDB，其「病害」是按寄主+症状起的名字，同一名字常挂在
  几十种病毒下（`Nicotiana benthamiana mosaic disease` 关联 35 种病毒、
  `common tobacco mosaic disease` 20 种、`Malva parviflora mosaic disease` 7 种）。
  AbMV 的这些关联行来自 Virus-Host Database / NCBI GenBank 的寄主记录
  （confidence 均为 medium），不是「AbMV 导致 6 种不同病害」；原病毒行把这些
  通名与病毒特异病名混在一起平铺，容易被误读。

**实现**
- `scripts/build_pvdcdb_diseases.py`：输出增加 `nv`（PVDCDB 声明的关联病毒总数，
  `v` 仍只保留前 4 个用于展示）；重复名与地区变体合并时取最大值。
  重新生成 `docs/data/pvdcdb_diseases.json`。
- `docs/diseases/index.html`：
  - 病毒行新增 `diseaseMeta`，记录每个病名来自 curated / record / PVDCDB 及其 `nv`。
  - 病害列排序：已复核实体与记录病名在前，PVDCDB 病毒特异病名（`nv<=2`）其次，
    寄主-症状通名（`nv>2`）最后；通名后标注 `(N)`，悬停说明
    “shared by N viruses; not specific to this virus”，超出 6 个显示 `+N`。
  - Disease 列表头 tooltip 说明三个来源与括号数字的含义。
  - `diseaseSet` 保留全部名字，关键词搜索、LIT 证据汇总逻辑不变。

**验证（2026-12-02，本地 1900×1000 + 线上 39.106.101.94，Playwright）**
- 线上 AbMV 行：`Abutilon megapotamicum / Abutilon / Abutilon pannosum / Callianthe picta /
  Callianthe sellowiana mosaic disease` 在前，`Malva parviflora mosaic disease (7) +3`；
  title 列出 `Nicotiana benthamiana (35)`、`common tobacco mosaic disease (20)`、
  `Nicotiana clevelandii (3)`。
- 搜索 `common tobacco mosaic disease` 仍命中 4 个病毒行（首行 AbMV）；排序、分页正常，
  无 console error。`Actinidia virus A` 等只有通名的行显示
  `Nicotiana occidentalis virus disease (20); golden kiwifruit virus disease (8)`。
- 与 PVDCDB 原始关系表核对：AbMV 的 9 条病名全部 confidence=medium，来源为
  Virus-Host Database（N. tabacum / N. benthamiana / N. clevelandii / M. parviflora）、
  NCBI GenBank（Abutilon / Callianthe 寄主）与病名启发式（Abutilon mosaic disease）。

## [2026-12-02] — 病害视图条移除五个视图切换标签（disease-lens v4）

**背景**
- 12-02 拆分 `/alerts/`、新增 `/regulatory/` 并改名 Control Measures 后，这五个模块
  已分属导航的不同分区（Virus Profiles / Diseases & Symptoms / Control & Regulation），
  但页面顶部仍用「视图 Views」把 Diseases / Symptom photos / Outbreak events /
  Quarantine status / Control measures 五者并列，容易被理解成同一分区。
- 同时脚本 URL 仍停在 `?v=2`，nginx 对 `/lib/` 设了 7 天缓存，12-02 之前访问过的
  浏览器还会渲染旧的 4 标签版本（Quarantine & outbreak / Control & detection）。

**实现**
- `docs/lib/disease-lens.js`：
  - 删除 TABS、「视图 Views」标题与跨页病毒检索框（含 `plant_virus_names.json` 预取）。
  - 无 `?disease=` / `?virus=` / `?symptom=` 时不再渲染任何内容；有上下文时只保留
    上下文 chip + 清除 × + 「完整档案 Dossier →」。
  - 公共 API（`canon` / `ready` / `contextInfo` / `matchNames` / `symptomTokens` /
    `url`）保持不变，各页自身的 `?virus=` 预过滤与实体匹配逻辑不受影响。
- 六个页面脚本引用改为 `/lib/disease-lens.js?v=4`：`docs/diseases/index.html`、
  `docs/diseases/dossier.html`、`docs/photos.html`、`docs/alerts/index.html`、
  `docs/regulatory/index.html`、`docs/control/index.html`。

**验证（2026-12-02，线上 39.106.101.94，Playwright）**
- `/diseases/`、`/photos/`、`/alerts/`、`/regulatory/`、`/control/` 无上下文时
  `.dl-lens` / `.dl-tab` 数量均为 0，页面文本不含「视图 Views」，无 console error。
- `/diseases/?disease=PVDB-D00006` 只渲染 chip「Disease Ageratum yellow vein ×」
  与 Dossier 深链，无标签、无检索框。
- 本地与线上 7 个文件（脚本 + 6 页面）md5 一致。

## [2026-12-02] — /features/ 记录页：RNAfold / BPfold / ScanFold 结果合并为一块展示

**背景**
- 记录详情里 ScanFold 是独立卡片；短记录（无 ScanFold）只显示“没有 ScanFold 统计，
  使用上方的 RNAfold / BPfold 结果”，但 BPfold 的 5′/3′ 平均配对并没有展示，
  RNAfold 与 BPfold 也分散在标题行、图表和复选框里，用户看不出到底有哪些结果。

**实现**
- `docs/features/index.html`：
  - 记录详情改为一块「预测结果」指标网格，按记录实际值展示：
    RNAfold MFE（全长）或 MFE 5′/3′；BPfold 窗口数、平均配对、5′/3′ 平均配对；
    structRFM 簇；ScanFold zmin、z<−2 窗口、扫描窗口、top5 覆盖、平均 ED。
    缺失值显示「— / 未覆盖」，并在同一张卡片脚注说明覆盖范围；不再出现单独的
    “没有 ScanFold 统计”卡片。
  - BPfold 概率叠加默认开启，直接画在同一张弧形图上（蓝色 = BPfold p≥0.8 支持，
    绿色 = 仅 RNAfold，浅色 = 无概率）；只有该记录有概率数据时才显示复选框。
  - ScanFold 逐窗 z 轨道 / 稳定区按钮只在有 ScanFold 数据时出现，展开内容放在同一块结果卡内。
- `tools/build_rna_figure_index.py`：`rna_record_index.json` 增加 `bp5` / `bp3`
  （来自 `rna_structure_full.json` 的 `bp_5prime` / `bp_3prime`）；页面用
  `?v=20261202c` 请求新索引。

**验证（本地 1440 px）**
- `NC_078017.1`（全长、有 BPfold 概率）：指标含 5′/3′ 平均配对；弧图默认出现
  `#1C7293`（双工具一致）弧，取消勾选后恢复仅 RNAfold。
- `AB019509.1`（全长、无概率）：复选框禁用，提示“没有 BPfold 概率”，无 pageerror。
- `NC_003840.1`（末端窗口、有 ScanFold）：一块指标里同时出现 RNAfold 5′/3′、
  BPfold 19 窗口/176.3 对/5′ 170/3′ 167、ScanFold zmin −7.61 / 413 窗口 / 26.3% top5。

## [2026-12-02] — /features/ 改为「左侧科属种树 + 右侧单个参考病毒」单层浏览

**背景**
- `/features/` 同时放了两套互相独立的全库表：ScanFold 6,639 条记录表 + 8,787 条「记录浏览」表，
  没有左侧分类树；同一个页面像两个内容拼在一起，用户无法判断该从哪张表进入。
- 页面实际需要的是：左侧科 → 属 → 种，右侧按 ref virus（accession）展示该条记录的 RNA 信息。

**实现**
- `docs/features/index.html` 重写：
  - 左侧分类树（科 → 属 → 种，ICTV 学名 + NCBI 俗名提示），每个节点显示该节点下的参考记录数；
    树内搜索支持科 / 属 / 种 / accession 前缀。
  - 右侧：物种页列出该物种全部参考记录（accession / 节段 / 长度 / 模式 / MFE / BPfold 窗口 / 簇），
    点任意一条展示该 ref virus 的弧形图、配对深度图、2D 结构图与 ScanFold 滑窗统计；
    ScanFold 逐窗 z 轨道 / 稳定区 / forna 面板按需加载（`/api/scanfold/record/{acc}`）。
  - 删除独立的 ScanFold 6,639 条全库表与 8,787 条记录浏览表；库级统计折叠到总览页的「库级统计」。
  - 删除记录头部无实际意义的「病毒页 /viruspage/」「ScanFold 在线工具」两个跳转链接。
  - 顶栏检索优先匹配完整科 / 属名，再匹配物种名，最后匹配 accession 前缀；支持
    `?acc=`、`?sp=`、`?fam=&gen=`、`?q=` 深链。
- `tools/build_rna_species_tree.py`（新增）：
  - 从 `rna_record_index.json` + `taxa/species_index.json` 解析物种并去重（ICTV 优先），
    输出 `docs/data/rna_species_tree.json`：72 / 81 科（有 RNA 记录）、214 个已定名属、
    5,116 种、8,700 条记录；9 个科在 RNA 层无记录，写入 `empty_families`；
    87 条未匹配记录单列。
  - 属数不再把每个科的「未指定属」分组算成属（旧显示 274，实际 214 个已定名属 +
    60 个未指定属分组）；页面同时显示「72 / 81 科」和 9 个无 RNA 记录科的名单。
  - 新索引请求加 `?v=20261202b` / `?v=20261202`，避免浏览器 `force-cache` 继续用
    旧索引（旧值会显示成「72 / — 科」「274 属」）。
  - 从 `scanfold_full_summary.tsv` 生成 `docs/data/scanfold_acc_index.json`（6,639 条；
    `top5` 取 `cover_frac_top5` 比例值，避免把 nt 数当百分比）。

**验证（本地 Playwright，1440 / 1024 / 390 px）**
- 1440：树 72 个科；物种页记录表、弧形图 / 配对深度图 / 2D 图、ScanFold 卡片均渲染；无 console error / pageerror。
- 深链 `?acc=NC_003840.1` 定位 `Nepovirus lycopersici`；`?q=Secoviridae` 打开科页；
  `?q=Nepovirus` 打开属页；`?q=Cucumovirus CMV` 打开物种页并自动展开首条记录。
- 390 px：单列布局，`document.scrollWidth == 390`，无横向溢出；树内选中项只滚动树容器，不顶掉页头。

## [2026-12-02] — /features/ ScanFold 详情改版：z 轨道 → 稳定区 → 全宽 forna → dot-bracket

**背景**
- `/features/` 的 ScanFold 详情把 forna（280 px）和 dot-bracket 放在 1.1 : 1 双栏里：
  左图偏小，右侧 dot-bracket 只占几行却留下大块空白，整体像“两列拼贴”，与 `/scanfold/` 的
  “z 轨道 → 稳定区 → 结构面板 → dot-bracket”阅读顺序不一致。

**实现**
- `docs/features/index.html`：
  - 详情改为单列阅读顺序：z 轨道 → 稳定区 chips → **结构面板 · forna 力导向 2D** → dot-bracket。
  - forna 高度 280 → 420 px，`initialSize` 取容器实际宽度，图随卡片铺开。
  - 新增 `#sf-struct-meta`：显示当前稳定区的 `start–end · MFE · z · ED`（从 record API 的
    `mfe[] / z[] / ed[]` 按 best window 取值），与 `/scanfold/` 的结构面板头一致。
  - dot-bracket 移到 forna 下方，全宽显示，`max-height:140px`，不再占用右栏。
  - 稳定区 chips、z 轨道、点击稳定区切换结构的行为保持不变。

**验证（2026-12-02，线上 39.106.101.94）**
- `/features/?sfacc=NC_039216.1`：forna 1114×418，dot-bracket 在 forna 下方（y 1780 > 1352），
  结构头 `1–220 · MFE -45.00 · z -10.97 · ED 12.98`，无 pageerror。

## [2026-12-02] — 在线对接新增浏览器 WASM 模式（Vina 在访客本机运行）

**背景**
- 4 核服务器上 Vina 默认吃满核心，且 uvicorn 单 worker / 单任务队列，对接时整站 API 明显卡顿。

**实现**
- `30.docking/server_deploy/app.py`：
  - `_dock` 拆出 `_prepare()`（受体/配体 → PDBQT + 对接盒）；新增 `POST /api/prep`，
    用 `asyncio.to_thread` + 2 并发信号量只做准备，返回 `job_id/box/files`。
  - `_dock` 加 `--cpu $VINA_CPU`（默认 2），给 uvicorn/nginx 留核心。
  - job 文件白名单加 `receptor.pdbqt` / `ligand.pdbqt`。
- `docs/docking/wasm/`：新页面 + TCMScience 的 AutoDock Vina 1.2.7 单线程 WASM 构建
  （`vina-1.2.7.mjs` / `vina-1.2.7.wasm`，约 0.57 MB；无 pthread / SharedArrayBuffer），
  在 Web Worker 内跑 Vina、3Dmol 显示、分数表、PDBQT/PDB 下载。
  （先评估过 Webina 1.0.5：Vina 1.1.2 + pthread，需 HTTPS + COOP/COEP，HTTP 站点不可用，故未采用。）
- `30.docking/run_page.html`：顶部加 WASM 版入口；重建 `docs/docking/index.html`。
- `nginx_docking.conf`：`/docking/wasm/` 为普通静态路径，不需要 COOP/COEP。

**验证（本地）**
- 纯 HTTP（`SharedArrayBuffer=undefined`、`crossOriginIsolated=false`）端到端跑通：
  上传 → `/api/prep` → 浏览器 Vina 1.2.7 → 3Dmol，无 pageerror。
- 原始 1xdn + ATP PDBQT，exhaustiveness=8、seed=42：WASM 单线程 93.2 s、top1 -10.139；
  服务器原生 Vina 1.2.7（4 核 VPS、cpu=2）115 s、top1 -10.16（Δ0.02），第 2/3 位也在 0.05 内。
- 页面 E2E（obabel 现做 PDBQT）：84.8 s、top1 -10.64；页面无 pageerror，3Dmol 正常。
- 服务器临时实例验证 `/api/prep`：1.2 s 返回 box + 三个文件；验证后已清理，线上服务未动。
- 未部署线上；需 scp app.py + docs/docking/wasm 后 systemctl restart。

## [2026-12-02] — Explorer Quick view 更名 Ref virus：Reference DB 参考档案 + 六模块汇总

**背景**
- Explorer 探索 full DB；每个病毒在 Reference DB 有一条参考记录。用户要求把 Quick view 改为
  **Ref virus**，只展示 Reference DB 数据，并把参考序列、Reference Proteins、Sequence Features & RNA、
  Protein Structure、ScanFold 做成汇总，类似 `/viruspage/sequence.html` 但更完整。

**实现**
- `3.virus_explorer/app.py`：
  - Tab / 面板 / 深链：`Quick view` → `Ref virus`；新增 `?tab=ref|refvirus|ref-virus` 别名。
  - 参考口径：RefSeq 优先、每 segment 取一条代表；无 RefSeq 回退 `complete_ref_info` / `Ref.Info`；
    不再展开同物种的全部参考株。
  - 数据层：`virus_omics/<slug>.genome.json`（参考 accession / CDS nt+aa / structures）、
    `virus_rna/<slug>.json`（RNAfold/BPfold）、`scanfold_full_summary.tsv`（按 accession 的窗口统计）、
    `virus_pages/index.json`（名称→slug）、`SEQ_INDEX`（参考 FASTA 序列）。
  - 页面结构：Ref 摘要（taxonomy / segment / bp + 6 个 KPI + 深链）→ Jump to 锚点 →
    Reference sequences（可展开 FASTA）→ Genome map & annotation（gbdraw + 可选 VGV）→
    Reference proteins · CDS/PEP（NT/PEP 长度、pLDDT、3D/Ref）→ RNA secondary structure →
    Protein structures（exact-ref 匹配优先）→ ScanFold RNA structure → Downloads / Resources。
  - 移除 Quick view 的文献卡与全量参考株下载；文献保留在 `/viruspage/` 全档。

**验证（2026-12-02，线上 39.106.101.94）**
- CMV：3 RefSeq segments / 8,623 bp、5 CDS、3 RNA records、3 ScanFold、1/1 3D；
  9 个模块卡，无 pageerror。
- TSWV：3 RefSeq segments / 16,634 bp、5 CDS、3 ScanFold；无 `genome_annotations` 目录时，
  map/CDS 由 `genome.json` 兜底，RNA 卡来自 `virus_rna`；无 pageerror。
- `?tab=ref` 可直接打开 Ref virus。

**布局修正（2026-12-02，PSTVd 反馈）**
- Genome map：环状/单段最大 460 px，多段 680 px，最大高度 520 px，`object-fit: contain`。
- RNA dot-bracket：`word-break: break-all` + 最大高度 180 px，避免 359 nt 单行横向溢出。
- RNA 2D SVG：改为内联交互 SVG（`assets/rna_svg_viewer.js` + `.css`）：
  - 拖拽平移、滚轮/双指缩放、−/+ 按钮、⟲/⟳ 90° 旋转、Fit 复位、全屏（⛶）、双击 Fit；
  - 用 `getCTM()` 把各元素 bbox 变换到 SVG 根坐标后裁掉空白画布；
  - 细长结构（高/宽 > 2.6）默认旋转 90° 横向展示，PSTVd 359 nt rod 可铺满卡片宽度；
  - 仍保留 “Open SVG ↗” 与默认折叠（不展开不占页面高度）。
- RNA 二级结构主视图改为 **forna 力导向 2D**（`assets/rna_forna_viewer.html`）：
  彩色碱基节点、拖拽平移/滚轮缩放、MFE/BPfold/SRFM 元信息、dot-bracket 对照；
  有 `dbn + sequence` 的 full-length 参考记录直接嵌入，RNAplot SVG 作为次级 “RNAplot SVG” 折叠项保留。
- Reference FASTA：去掉固定 70 nt 硬换行；改为单行序列 + CSS `word-break: break-all`，
  由浏览器按容器宽度铺满一行后再换行（PSTVd 359 nt 现在约 3 行，不再半宽 6 行）。
- RNA 表：MFE / MFE 5′ / MFE 3′ 三列合并为 “MFE (kcal/mol)”，full-length 显示单值、
  terminal windows 显示 `5′ … / 3′ …`，不再出现整列空白；Mode 显示为 full-length / terminal windows。
- 修复 `_ref_rna_card` 引用局部变量 `info` 导致 PSTVd 整页 “Profile failed to load” 的异常。

## [2026-12-02] — Control & Detection → Control Measures；Primer Database 卡片 → Detection Primers

**背景**
- 检测能力由 `/primers/` 承担，控制模块不应在名称上再声称 Detection。
- 首页卡片名需要与模块职责一致。

**实现**
- `/control/`：H1/title/breadcrumb/i18n-doc/footer → **Control Measures / 防控措施**；
  meta 描述改为“检测引物见独立的引物数据库”。
- 首页卡片、导航、病害 lens/dossier、`/viruspage/methods/` TOC、Help、Workflow
  → **Control Measures / 防控措施**。
- 首页/导航/Help/Workflow 的 Primer Database 卡片名 → **Detection Primers / 检测引物**；
  `global_search_index.json` 的 module 记录同步（保留旧别名“引物数据库”）。
- `/primers/` 工具页产品名保持 Plant Virus Primer Database（未重启 `primer-web`）。

**验证（2026-12-02，线上）**
- 首页卡片：Control Measures / Detection Primers；`/control/` H1/title 正确；
  `/help/primers.html` H1 Detection Primers；导航与搜索索引正确；无 JS 报错。

## [2026-12-02] — Explorer Quick view 重构：只展示 reference virus，全量数据交给 Data

**背景**
- Quick view 原来把 `genome_annotations` 里的全部参考株都铺开：CMV 16 个 accession × 5 种下载、
  20 条文献、全量蛋白表，页面高 3,554 px；表头还写 “16 accessions”，与 “reference quick view” 的定位不符。
- 用户要求 Quick view 只展示 ref virus 数据；全量信息在 Data tab，不需要在 Quick view 重复。

**实现**
- `3.virus_explorer/app.py`：
  - 新增 `complete_ref_info` / `Ref.Info` 物种索引；Quick view 优先取 **RefSeq**，没有再取参考 GenBank 记录，
    并按 segment 去重（一个 segment 只留一条代表），不再展开同物种的全部参考株。
  - 表头改为 reference 摘要：taxonomy + molecule/topology + “N RefSeq segments · X bp total” +
    每条参考 segment 的 accession badge，并提供 “All sequences in Data →” 深链。
  - VGV 浏览器改为 reference 卡片：主段用最长 track，其余 segment 给外链 chip；iframe 高度 740→680。
  - 布局改为：reference 摘要 → VGV 浏览器 → 左 Genome Map / 右 Downloads+Resources → Reference Proteins；
    去掉 Quick view 的 20 条 Related Literature（保留在 `/viruspage/` 全档）。
  - Downloads/Proteins 只保留参考 segment 的数据；下载卡改名为 “Reference Genome Downloads”。
  - 不再常驻加载 73 MB `papers.json`（Quick view 文献卡移除）。
  - 网格在 `lg` 以下自动堆叠，避免窄屏两列挤压。

**验证（2026-12-02，线上 39.106.101.94）**
- CMV：3 RefSeq segments（RNA1/2/3，8,623 bp）、3 下载、5 参考蛋白；面板高度 3,554→1,918 px。
- Plum pox virus：1 reference genome（PQ197417，9,791 bp）、1 下载、1 蛋白；1,643 px。
- Bhendi yellow vein India virus：1 RefSeq（NC_014845，2,739 bp）、1 下载、7 蛋白；1,349 px。
- 1,600/1,280 px 两列，1,024 px 自动堆叠；三个物种均无 console/pageerror。

## [2026-12-02] — Explorer Variation 布局：进化树卡片移到底部

**背景**
- 用户要求进化树放到最下面展示；此前 VGV Multiple Alignment & Phylogenetic Tree 卡片排在
  per-site base heatmap / mutation rate 图与引物设计之前。

**实现**
- `3.virus_explorer/app.py`（线上 `/opt/plant_virus_db/plant_virus_db_pipeline/virus_explorer/app.py`）：
  把 VGV 卡片从 heatmap 之前移到 `hotspot-primer-content` 之后，成为 Variation 面板最后一个卡片。

**验证（2026-12-02，线上 39.106.101.94）**
- Playwright：H5 顺序 = Per-Site Base Abundance → Mutation Rate & Hotspots →
  VGV Multiple Alignment & Phylogenetic Tree；卡片 y=1152 > 引物内容 y=1135，确认位于最下面。
- iframe 内交互树正常（30 tips、Phylotree iframe 隐藏、`#detailCard` 隐藏），无 pageerror。

## [2026-12-02] — /alerts/ 拆分：Events 与 Quarantine Status 独立成页

**背景**
- 原 `/alerts/` 用 tabs 同时承载事件流（含 SPS 通报）与 33 辖区检疫状态名录；每次进入都要先载
  16 MB 事件 JSON + 2.1 MB 法规 JSON，导航里两个名字还指向同一 URL。
- 事件（有时间戳的报告/通报）与检疫状态（现行法律名录）的主键、筛选与更新节奏不同。

**实现**
- 新增 `docs/regulatory/index.html`：独立法规页（辖区树 / 状态 / 国家筛选、KPIs、QPests 风格
  详情、33 辖区覆盖表、CSV）。
- `docs/alerts/app.js` 按 `<body data-page>` 分流数据与 DOM：events 只载 3 个事件 JSON，
  regulatory 只载 3 个法规 JSON + 镜像清单。
- `/alerts/` 只保留 Events + Sources 两个 tab；Tier 的 “Regulatory” 改名为
  “SPS notification”，与法规名录消歧。
- 旧深链 `/alerts/#regulatory`、`/alerts/#reg-coverage` 在 head 预取脚本内先跳转，
  不再下载 16 MB 事件包；`#reg-coverage` → `/regulatory/#coverage`。
- 导航、方法页、国家页、QPD、病害 dossier/索引、entity-card 的深链改指 `/regulatory/`；
  `site_pages` + sitemap + JSON-LD 增加新页面。

**验证（2026-12-02，本地）**
- Playwright：`/alerts/` 4,229 events / 600 virus-linked / 256 SPS；`/regulatory/` 1,954
  entries / 568 viruses / 33 jurisdictions；`?jur=EU` 104 行；`?disease=PVDB-D00017` 10 行；
  CSV 137 行；详情弹窗正常。
- 旧 hash 跳转不请求 `outbreak_context.json`；i18n 中英切换、Sources tab、搜索/筛选均通过；
  `node --check` + `build_site_meta.py --check` 通过。

## [2026-12-02] — AI 全页导读英文全量：4,966 篇中文 v7 摘要逐篇翻译

**背景**
- 病毒事实与证据以英文为主，但全库只有中文 v7 摘要；英文 guide 之前全部是数据模板。
- 生产 `/knowledge/query` 是 RAG 问答，会把整篇压缩成 4 节，不能当逐字翻译器。

**实现**
- `40.virus_profiles/translate_ai_summaries.py`：直连生产同款 OpenAI-compatible 端点
  （密钥只读 env），逐篇翻译 `*.zh.json`，保留 Markdown、表格、`[n]`、`[E#]`；
  `translation.source_sha256` 支持增量，`finish_reason=length` 自动二分重译。
- 服务器正向 + 反向两个批次（各 10 并发）完成 4,966 篇，输出 `*.en.json`；
  补充 `translation.qa` 的标题/引文/证据计数。
- `scripts/build_virus_ai_guide.py`：英文 section 键补 `taxonom` / `classif` / `quick`；
  未知子标题继承父节；guide `ai` 增加 `translated_from` / `translation_engine`。
- `docs/viruspage/app.js`：英文 cached guide 显示 `Translated AI guide` 徽标。

**验证（2026-12-02，本地数据层）**
- 4,966 个英文摘要；build 后 4,962 cached + 4 template（证据不足的冷门实体）。
- 英文 guide 保持 9 个 section；cached guide 的 AI 内容覆盖 9/9（抽样）。
- `pytest -q tests/test_ai_guide_sections.py` 4 passed；`node --check docs/viruspage/app.js` 通过。
- 英文为译自中文 v7，不是英文原生 RAG；密钥未写入仓库。

## [2026-12-02] — Explorer 结构改按 /reference 口径：移除 Protein Structure，Quick view 蛋白表带 pLDDT/3D/Ref

**背景**
- `/explorer/` 的 Protein Structure 标签页读 `structures_index.json`（53,240 个片段级模型），
  同一 polyprotein 被拆成几十段，且含 NCBI 查不到的 accession（如 OLJ11280.1）；
  查看器实际加载 `structures_best.json`，按 `fas` 找不到就落到该物种第一个蛋白，
  看起来就是「结构不对/根本没有」。
- `/reference/protein` 与 3D 查看器都使用 `structures_best.json`（每蛋白最优模型）。

**实现**
- `3.virus_explorer/app.py`：删除 Protein Structure 标签页、物种选择器、结构面板回调
  及 `?tab=structure` 深链（旧深链回落 Quick view）；AI 面板的 Structure 跳转按钮一并移除。
- Quick view `Proteins` 表新增 `pLDDT`、`Structure`、`Reference` 三列：
  - `pLDDT` 只按 protein accession 精确取 best 模型；`3D` 仅精确命中时出现，
    否则最多给明确标注的 `Species 3D`（不传 acc，不冒充某条蛋白）。
  - `Ref` 精确命中参考库时直达 `/reference/protein/reference/orf/<orf_id>`，
    否则退到 `/reference/protein/?species=<species>` 物种筛选页。
  - Related Resources 的 `/reference/` 入口改为带物种过滤的 `/reference/protein/`。
- `scripts/build_best_plddt.py` + `structures_best_plddt.json`：best 库里 RVPSD/AF3
  多数 plddt 为空，但模型文件 B-factor 带 pLDDT；生成 18,683 条均值缓存，
  Explorer 启动时只补空值（12,822 条）。

**验证（2026-12-02，线上）**
- `/explorer/_dash-layout` 不再含 `Protein Structure` 标签。
- `Tobamovirus rapae`：NP_046152.1 pLDDT 82.3 / NP_046153.1 93.8 / NP_046154.1 88.4，
  三条均生成精确 3D 链接与 Ref 详情链接（HTTP 200）。
- `Potyvirus rapae`：best 库无 TuMV 模型，pLDDT/3D 显示「—」，
  Ref 指向 `/reference/protein/?species=Potyvirus%20rapae`（HTTP 200），与参考库一致。

## [2026-12-02] — /photos/ Dashboard 全宽：筛选侧栏只在图库显示

**背景**
- `/photos/` 的左栏筛选只作用于 Browse Gallery（`showTab` 注释与筛选逻辑均如此），
  但 Dashboard / Submit Correction 也常驻 280px 侧栏，既占宽又对当前视图无效。

**实现**
- `docs/photos.html`：`.layout` 增加 `data-view`，`showTab()` 同步当前 tab；
  CSS `.layout[data-view="dash"] .sidebar, .layout[data-view="sub"] .sidebar{display:none}`。
- 图库（gal）与表格视图仍显示筛选侧栏，移动端 `.sidebar.open` 行为不变。

**验证（2026-12-02，线上）**
- `/photos/`：侧栏隐藏，KPI + 4 张图表全宽。
- `/photos/?tab=gal`：侧栏显示。
- `/photos/?tab=sub`：侧栏隐藏。

## [2026-12-02] — differential 收进病害看板入口，首页不再单独成卡片

**背景**
- `/differential/` 在首页 Virus Profiles 区单独占一张卡片；2026-11-25 起它的组织/症状数据
  已并入 `/diseases/`（病害看板），独立卡片与新结构重复。

**实现**
- `docs/index.html`：移除 Symptom Differential 独立卡片，Virus Profiles 区剩 5 张。
- `docs/lib/site-nav.js`：全局导航的 Symptom Differential 收进
  「Diseases & Symptoms」子菜单（Viral Diseases / Symptom Differential / Symptom Photos），
  不再作一级条目。
- `docs/diseases/index.html`：左栏 Related views 首位增加
  「Symptom differential →」，指向现有 `/differential/` 页；独立页保留。
- 备注：`/diseases/` 里仍留有未接线的 diff 模式 JS（diffHead/diffBody 面板标记缺失），
  本次不重建该内嵌面板；如需把宿主+症状表单真正嵌进看板，再单独补。

**验证（2026-12-02，线上）**
- 首页 `a.card-hit` 无 `/differential/`，Virus Profiles 卡片数 5。
- 导航 `Symptom Differential` 的父级是 `Diseases & Symptoms`，同级
  Viral Diseases / Symptom Photos。
- `/diseases/` Related views 首项 `Symptom differential → /differential/`。

## [2026-12-02] — WALRUS 接入 PlantVirusDB 全库 CDS：不再依赖上游示例 / NCBI

**背景**
- 原版 WALRUS 的示例是动物基因与公共数据库记录，不适合本站植物病毒数据。
- 平台 `ncbi_download.py` 的做法是 Entrez 下载 → `refs.fa + refs_meta.tsv`；MMPV 则用本地 PVDB `ref_info` + 参考 FASTA。本站已有更直接的全库注释层，无需联网。

**实现**
- 新增 `tools/walrus_db_export.py`：从 `Plant_Virus_Ref.fasta` + `reference_cds.tsv` + `Plant_Virus_Ref.Info.tsv` 生成静态 CDS cohort。
  - 按 genus + protein family（`family_id`）分组；缺失 genus 时回退到 family。
  - 每条 CDS 去终止密码子、过滤非 3 倍数/内部终止子；每个 species 只保留一条最长 CDS。
  - 每个 cohort 最多 24 条，按 species 均匀抽样；全库只导出用户选中的 cohort。
  - 本次导出：**888 cohorts / 142 genera / 13.2 MB FASTA**，来自 8,787 个参考基因组、22,110 条 CDS 注释。
- `docs/tools/walrus/db/`：`index.json`（genus/product/n_species/file）+ `groups/*.fa` + `README.md`。
- `docs/tools/walrus/app/index.html`：新增 **4. PlantVirusDB CDS** tab：
  - genus → CDS/蛋白家族 → Max taxa（10/16/24）三级选择；
  - 快捷 cohort：Begomovirus/Potyvirus/Tobamovirus/Cucumovirus CP；
  - `?source=plantdb` 深链自动打开该 tab；
  - 选中后只 fetch 对应 FASTA，直接进入 WALRUS Stage 0。
- `docs/tools/walrus/index.html`：加入 “PlantVirusDB CDS cohorts” 入口和功能说明。
- 新增 `docs/tools/walrus/genes/` **PlantVirusDB Gene Catalog**：888 个 gene cohort 的筛选/排序表，每行直接打开该基因的 POA / cawlign / cawlign WASM；页面顶部显示 888 cohorts / 142 genera / 7,585 sequences / 18,473 clean CDS / 8,787 genomes。
- WALRUS 深链：`?source=plantdb&cohort=<id>&align=poa|cawlign|cawlign_wasm&autorun=1` 自动选中 genus/gene/alignment 并直接载入该 cohort；catalog 按钮即走此链路。
- WALRUS landing 改为 **PlantVirusDB per-gene first**：hero、首个入口面板、四步流程（提取 CDS → 按基因家族分组 → 比对 → 每基因 Stage 0–3）；原动物/诊断示例降级为 “Generic WALRUS benchmark & diagnostic cohorts (optional)”。
- 科属拆分：`walrus_db_export.py` 的 cohort 增加 `family` / `genus` / `taxon_level` / `taxon` 字段；genus 缺失时回退 family 形成 family-level cohort，但不再把 family 写进 genus。当前 **36 families / 124 genera / 888 cohorts**。
- WALRUS 选择器改为 **Family → Genus → CDS/protein family** 三级；family 变化时重填 genus 列表，genus 支持 “All genera” 查看 family-level cohort；深链和 Quick cohorts 同步设置 family/genus。
- Gene Catalog 表格拆成 **Family / Genus** 两列，并增加 Family 过滤；family-level cohort 的 Genus 显示 `family-level`。
- Stage 1 显示 alignment provider：默认 `Alignment`；选 cawlign 时 stepper 变为 `Alignment (cawlign)` / `Alignment (cawlign WASM)`，Stage 1 顶部出现 `cawlign refmap · pre-aligned` / `cawlign WASM · pre-aligned` 徽标；generic 上传会自动回到 WALRUS POA。cawlign 仍作为 Stage 1 的 alignment provider，不单独占一个 WALRUS Stage。
- Start 页改为 **三个横向区域**：01 Source（Family → Genus → Gene / Gene Catalog）、02 cawlign Extract（未注释 genome → reference mapping → CDS）、03 WALRUS Analysis（per-gene Stage 0–3）；已注释 DB 路径明确标注可跳过 cawlign extraction。
- 新增 `docs/tools/walrus/extract/` + `tools/walrus_ref_export.py` + `docs/tools/walrus/refs/`：
  - reference layer：6,971 个有 CDS 注释的 reference accession、244 个 taxon、21,174 条 CDS；按 taxon 输出 genome FASTA + CDS JSON，共 36.8 MB。
  - 页面：family/genus/reference/CDS 选择 + query genome FASTA；cawlign `-t nucleotide` browser WASM；refmap 列坐标投影；QC（mapped/missing/nt/frame/internal stops）；输出 CDS FASTA。
  - 下游：`localStorage` handoff → WALRUS app 自动 Stage 0；已测 1 query 同源提取 348 nt CDS，WALRUS 1/1 admitted。
- 可选 cawlign 参考引导层：新增 `tools/walrus_cawlign_export.py`，用 cawlign 0.2.0 `-t codon -f refmap -s BLOSUM62 -c 1 -I` 为 888/888 cohorts 生成对齐文件（长序列作参考，参考长度对齐、相对参考的插入被移除）。
  - `docs/tools/walrus/db/aligned/` 与原 cohort 并存；UI 增加 `Alignment: WALRUS POA / cawlign refmap` 选择，cawlign 不可用时自动禁用。
  - cawlign 不是 WALRUS 内置；服务器预计算层之外，新增 **cawlign 0.2.0 Emscripten WASM**：`docs/tools/walrus/cawlign/`（js 181 KB + wasm 399 KB + data 43 KB + worker），在 Web Worker 内用内存 FASTA 运行，单线程、16 MB 栈、内存可增长。
  - UI 的 Alignment 增加 **cawlign WASM (browser)**；选中后浏览器直接抓取未比对 cohort、以最长序列为 reference 运行 cawlign，再交给 WALRUS。默认仍走 WALRUS POA。

**验证（2026-12-02，本地 127.0.0.1:8765）**
- `?source=plantdb` 自动打开 modal，142 个 genus 可选；Begomovirus CP：DB 内 1,114 species，文件 24 条，median 768 nt。
- 载入 16 taxa 后 Stage 0：**16/16 admitted，0 rejected**，median AA identity 76%，256 codons；Stage 1 1.5 s；Stage 2 2.0 s，检测 1 个 recombinant segment，MG94 ω 0.09。
- 无 pageerror / console error；WALRUS 引擎仍为 `Engine Ready`。
- cawlign 模式：Begomovirus CP 的 refmap 对齐 774 nt；WALRUS 识别为 **Pre-aligned input**，16 taxa 中 15 admitted / 1 quarantined，Stage 1 2.0 s。
- 浏览器 cawlign WASM：Begomovirus CP 24×774 nt **0.19 s**；Alphaendornavirus 3×14.9 kb **6.1 s**（原生 4.4 s）；WASM 与原生输出序列逐条一致；15 kb 输入在 16 MB 栈下通过（此前 64 KB 栈会 stack overflow）。
- Gene Catalog：本地/线上加载 888 cohorts；默认 Begomovirus 过滤显示 28 个基因；`autorun=1` POA 直接载入 Begomovirus CP 16/16 admitted；`align=cawlign_wasm` 直接载入 15/16 admitted；无 pageerror。
- 科属拆分：WALRUS modal 默认 `Geminiviridae → Begomovirus → coat protein`；Potyvirus CP preset 自动切到 `Potyviridae → Potyvirus`；Family 37 个选项（All + 36）、Geminiviridae 下 12 个 genus；Family 切换默认选该科物种数最多的 genus（Potyviridae → Potyvirus）；Gene Catalog Family/Genus 两列与 family-level 标记正常。
- Alignment provider：POA autorun 显示 `Alignment` + `WALRUS POA · de novo`；cawlign WASM autorun 显示 `Alignment (cawlign WASM)` + `cawlign WASM · pre-aligned`；无 pageerror。
- WALRUS stream modal 新增 **Append local sequences**：本地 FASTA 可与 PlantVirusDB cohort、NCBI/ENA/URL 在线结果合并后再进 Stage 0；重复 header 自动加 `_localN`。cawlign precomputed + 本地序列自动回退 WALRUS POA；cawlign WASM 直接对合并后的 cohort 做参考比对。
- 布局加宽：WALRUS 主容器从 `max-width:1060px` 改为 `min(1600px,96vw)`，宽屏下三栏/hero 充分利用空间；移动端仍保留 96vw + 原 padding。
- 去掉多余入口：`/tools/walrus/` 改为 0 秒跳转 `/tools/walrus/app/index.html`；首页 WALRUS 卡片、全站导航、Gene/Species/Extract 页的 “overview” 链接全部直达 workbench。
- UI 收口：顶栏移除重复的 Quick load / Gene catalog，只保留一个 **Data catalog**，打开 `/tools/walrus/catalog/` 三选一（cross-species / intraspecific / genome→CDS）；Start 第一栏改为 **Choose scope**（Cross-species 888 / Intraspecific 26）；中间栏改为 **Prepare (optional)**；标签区分 **Virus family** 与 **Protein family**；本地合并改为 **Merge local CDS**。首页卡片改名为 Cross-species Genes / Intraspecific Isolates。
- 正选择 scope 拆分：原 888 个 cohort 明确标注为 **cross-species gene family**（每 species 一条 CDS，用于跨物种基因家族选择扫描）；新增 `/tools/walrus/species/` **intraspecific Species Catalog**（25 cohorts / 20 species / 91 isolates，同种多 isolates，≥3 genomes），独立于跨物种目录。
- `tools/walrus_species_export.py`：从参考层按 `species + family_id` 保留同种多 isolates，输出 `db/species/` index + FASTA。
- `tools/walrus_full_species_export.py`：full DB 扩展管线，按 species + segment 选 complete genomes，cawlign nucleotide `-S linear` 映射并投影参考 CDS，QC 后写 expanded species cohort；Wheat mosaic RNA3（KT970501.1）测试 4/4 full-DB isolate 通过，输出 5 条 expanded cohort（864 nt）。
- 区分 `/tools/analyze/` 与 `/tools/evolution/`：前者改名为 **Comparative & Population Genetics (WASM)**（本地 identity/Ka/Ks/π/θ/Tajima/Fu/Fst/滑窗，NJ/RTT/Fitch 预览）；后者标注为 **Time-Calibrated Phylodynamics (TreeTime)**（数据库带日期 accessions → MAFFT + FastTree + TreeTime + mugration/迁移地图，服务器任务）。两页互加说明和跳转，不再都叫 “Evolution”。
- 首页 **Analysis Tools** 收口为 3 张工具卡：Browser Workbench (WALRUS)、Comparative & Evo (WASM)、Genome Browser (VGV)。WALRUS 的 cross-species / intraspecific / genome→CDS 三个 scope 不再各占一张首页卡，统一从 WALRUS → Data catalog 进入。`lib/site-nav.js` 的 Analysis Tools 子菜单新增 Gene Catalog 与 cawlign Extract，并把 `site-nav.js?v=9` 全站升级为 `v=10`（62 个 HTML）。
- WALRUS 视觉统一：Start、Gene Catalog、cawlign Extract 三页接入全站 `site-nav.js`/`i18n.js`；配色从上游橙/米色改为站内 `#f4f6f8` 背景、`#134e6f → #1a5276 → #0f766e` 导航渐变、`#1f6fa9` 主按钮/`#0f766e` 状态绿；WALRUS sticky 工具栏用 `--pvdb-nav-h` 动态跟随全站导航高度（桌面 67/71px、移动 56px），不再重叠。
- 三横向 + extract：Start 页 3 个 lane 渲染正常；cawlign extract 默认 `Geminiviridae → Begomovirus → AB014346.1`，同源 query 提取 351 mapped / 348 nt / 0 internal stops / pass；Send to WALRUS 新标签自动 Stage 0 `1/1 admitted`；无 pageerror。
- 种内 scope：Species Catalog 25 cohorts / 20 species / 91 isolates；Emaravirus idaeobati F000244 的 9 isolates 进入 Stage 0 **9/9 admitted**；cawlign Extract 仍可对同种 query 提取；full-DB 扩展脚本在 Wheat mosaic RNA3 上 4/4 通过，Species Catalog 中出现 5-isolate full-DB demo。
- 本地+在线合并：PlantVirusDB CP cohort 24 + 1 local 在 precomputed cawlign 请求下自动回退 POA，17 条进入 Stage 0（16 admitted / 1 quarantine）；URL 模式 24 + 1 local = 25 条；cawlign WASM 模式合并后 16 条进入 pre-aligned，无 pageerror。
- 全站风格：1440/900/500px 三档下 `#pvdb-nav` 高度 67/71/56px，WALRUS topbar top 自动等于 nav 高度；三 lane 均 3 个；无 pageerror。
- 完整回归：3 个 SNP query → extract 3/3 pass；WALRUS Stage 0→1→2→3 全跑通（5/5，Stage 3 约 0.3s/3 taxa）；删除 3 bp 的 query → QC `missing=3 / 0 CDS passed`；cawlign WASM 16 taxa Stage 0→3 全跑通（5/5，Stage 3 17.4s）；cawlign precomputed 到 Stage 2 无错误。
- 修复：cawlign nucleotide 模式的 `-I`/`-R` 参数顺序（否则 WASM 报 unknown argument）；extract 页 handler 暴露到 window；extract 页 `NL` 作用域；cawlign WASM 16 MB 栈（15 kb 输入不再 stack overflow）；nucleotide genome mapping 改用 `-S linear`（19 kb 输入 quadratic 需要 >4 GB，linear 约 5 MB）。
- 追加测试：NC_001661.1（19,572 nt）clean CDS 提取 909 mapped / 906 nt / pass；reverse-complement query 348 nt / pass；cawlign precomputed 与 cawlign WASM 16 taxa 均跑到 5/5 Stage 3，无 pageerror；远端 extractor 同样通过 19 kb linear 模式。
- 线上 39.106.101.94：`?source=plantdb` 自动打开；142 个 genus/family；Begomovirus CP 载入 16 taxa 后 Stage 0 **16/16 admitted / 0 rejected**，median AA identity 76%、256 codons；无 console/pageerror。

## [2026-12-02] — TreeTime 进化动力学补齐：时间树 + 地理迁移（对齐主平台 A1/A2）

**背景**
- 用户指出 TreeTime 是进化动力学模块，必须同时利用**时间**和**地理**信息；主平台 `phylodyn_local.py` 的 A1 用 TreeTime 定年、A2 用 TreeTime mugration + timetree 输出 `corridors.tsv` / `events_year.tsv`。
- 此前 VGV job 只输出了 clock rate/R²，且 `treetime_runner.py` 在 `branch_length_to_years()` 之前写树，实际写出的 `.nwk` 是 divergence tree（替换/位点），不是时间树。

**实现**
- `tools/treetime_runner.py`：`tt.run()` 后先写 `divergence_tree.nwk`，再 `tt.branch_length_to_years()` 写 `timetree.nwk`；summary 增加 `root_date` / `divergence_tree`。
- 新增 `tools/phylogeo_runner.py`：
  - 在 **divergence tree** 上跑 `treetime.wrappers.reconstruct_discrete_traits`（mugration 的 CTMC 单位正确）。
  - 按 clade membership 把 mugration 节点状态映射到 timetree，得到每个迁移事件的年份与 branch years。
  - 输出 `phylogeo.json`（states / corridors / events / events_per_bin / GTR）、`events_year.tsv`（Year, Origin, Destination, Method, ChildNode, BranchYears）、`corridors.tsv`、`GTR.txt`、`annotated_tree.nexus`。
  - 每个事件标记 `in_sample_range`；只把落在采样窗口内的事件画进 5 年柱。
- `tools/vgv_jobs/app.py`：
  - `states.tsv` 写 `name/region/species/host/genus`，job payload 支持 `trait`（默认 `region`）。
  - TreeTime 后跑 mugration；写 `<job_id>.phylogeo.json`；status 增加 `phylogeo` 摘要；mugration 失败只记 `phylogeo_error`，不拖垮定年 job。
  - 增加 clock sanity：`root_date` 必须在最老样本前 300 年内，否则 `clock_sane=false`、`dating_reliable=false`。
- `docs/tools/vgv/mul/index.html`：
  - TreeTime banner 增加 `root date` 与可靠性警告。
  - 新增 **Phylogeography** 卡片：trait / states / 迁移事件数（含采样窗口内数量）/ 五年柱 / Top corridors 表。
- `tools/vgv_jobs/README.md`、`docs/README.md` 同步。

**验证（2026-12-02，线上 39.106.101.94）**
- 5 条 Begomovirus（2006/2007/2008/2011/2011），FastTree + TreeTime + mugration：
  - `tree_builder=FastTree`
  - `root_date=1973.87`，`R²=0.543`，`clock_sane=true`，`dating_reliable=true`
  - `n_events=4`，`n_events_in_range=4`
  - corridors：USA→Indonesia、Indonesia→Jamaica、Jamaica→Mexico、Indonesia→South Africa
  - 5 年柱：1990–1994:1、2000–2004:1、2010–2014:2
- `mul` 页面 Phylogeography 卡片正常显示，无 console/pageerror；`.nwk` 枝长为年（如 33.7、12.2、17.4）。
- 之前 NJ 同数据 R²=0.031；FastTree 后 R²=0.543。

## [2026-12-02] — Explorer Variation 树交互化；嵌入模式隐藏 Detailed Information

**背景**
- 用户指出 Variation 里的系统树仍不能交互调整；嵌入的 VGV mul 页下方 Detailed Information 不需要。

**实现**
- 新增 `tools/tree_plot_export.py`：把任意 Newick 树转为交互树坐标 JSON
  （nodes/edges/tips，x=root-to-node 距离，axis_label=substitutions/site）。
- `tools/vgv_jobs/app.py`：非 TreeTime job 在 exporter 成功后生成 `<job_id>.tree_plot.json`；
  TreeTime job 继续用 `treetime_plot.json`。
- `docs/tools/vgv/mul/index.html`：
  - 优先读 `treetime_plot.json`；没有则读 `tree_plot.json`，隐藏 Phylotree iframe，
    使用 d3 交互树（滚轮缩放、拖拽平移、hover、点击高亮、搜索、Labels 开关）。
  - 坐标轴按 `axis_label` 显示（sampling year / substitutions/site）。
  - `?embed=1` 时隐藏 `#detailCard`（Detailed Information）。
- 共享 `treetime_viz.js` 的轴标签兼容 phylogram。
- 已为现有 `begomovirus_dna_a`、`potyvirus_genomes`、Explorer CMV job 补生成 `tree_plot.json`。

**验证（2026-12-02，线上 39.106.101.94）**
- Explorer Variation（Cucumber mosaic virus）iframe 内：
  - 交互树 57 branches / 30 tips，Phylotree iframe 隐藏
  - `#treeZoomIn` 缩放改变 branch 坐标；搜索 `AB079` 淡化 27 个标签
  - Labels 关闭 0 个标签
  - `#detailCard` 在 embed 模式下不可见
  - 无 console/pageerror

## [2026-12-02] — VGV 并入 Explorer：Quick view 内嵌 Genome Browser，Variation 内嵌 Multiple Alignment + Tree

**背景**
- 用户要求 VGV 不再作为独立工具；Quick view 直接展示 Genome Browser，Variation 承载 Multiple Alignment 比对可视化和进化树。

**实现**
- VGV 不再作为工具入口：
  - `site-nav.js` 移除 `Genome Browser (VGV)`；首页移除 VGV 卡片。
  - `/tools/vgv/`、`/tools/vgv/index.html` → 301 `/explorer/?tab=variation`；`gb/`、`mul/` 仍作为嵌入/直链保留。
- VGV embed 模式：
  - `gb/`、`mul/` 支持 `?embed=1`：隐藏 VGV header/sidebar/footer，绕过 1323px 宽度门禁，宽度固定 900px。
  - `gb.js` 修复 `jobID=` 参数后接 `&embed=1` 时被截断的问题。
- Quick view（Explorer）：
  - `_build_profile_uncached` 按 ICTV 物种匹配 VGV track（48 个物种/54 条），内嵌
    `/tools/vgv/gb/?...&embed=1` iframe（740px），含 Sequence/CDS/Protein/Pfam/GC、zoom、Save Image。
  - 无 VGV track 的物种继续显示原 gbdraw/Plotly genome map。
- Variation（Explorer）：
  - 新增 **VGV Multiple Alignment & Phylogenetic Tree** 卡片；iframe 指向
    `/explorer/vgv-job?species=<Organism>`。
  - Explorer Flask 路由 `/explorer/vgv-job`：从当前物种取 ≤30 条 GenBank 序列（≤60 kb），提交 VGV job 服务
    （MAFFT + FastTree），返回轮询页；完成后跳转
    `/tools/vgv/mul/?embed=1&jobID=...`，展示 VGV Conservation/Diversity + Phylotree。
  - job 结果按 species+accessions 缓存，避免重复提交。
- nginx：
  - 放行 `location = /explorer/vgv-job`（原先 `/explorer/*` 软 404 规则会拦截）。
  - VGV root 301 到 Explorer Variation。

**验证（2026-12-02，线上 39.106.101.94）**
- `/tools/vgv/` → `301 /explorer/?tab=variation`；首页 VGV 链接 0，Explorer 链接 1。
- Quick view（Cucumber mosaic virus）：VGV iframe 出现，src
  `/tools/vgv/gb/?spe=AM183116.1...&embed=1`；iframe 内 tracks 正常、无分辨率报错、header/sidebar 隐藏。
- Variation（Cucumber mosaic virus）：iframe → `/explorer/vgv-job?species=...` → 自动提交 job → 跳转
  `/tools/vgv/mul/?embed=1&jobID=vgv_20261202_160044_c8feea37`；Conservation/Diversity 轨道 + tree.html 正常渲染。
- Explorer 服务重启后 warm caches ready；页面无 console/pageerror。

## [2026-12-02] — Evolution Analysis 升级为顶层独立模块 `/tools/evolution/`

**背景**
- 用户指出 evolution 不应再挂载在 VGV 下，要求顶层 `/tools/evolution`。

**实现**
- 新目录 `docs/tools/evolution/`：
  - `index.html`（完整 A0/A1/A2 流程与内嵌结果）
  - `data.json`
  - `lib/`（d3 v6、topojson-client、treetime_viz.js）
  - `geo/`（countries-110m TopoJSON、region_coords.json）
- `tools/vgv_evolution_data.py` 输出改为 `docs/tools/evolution/data.json`。
- 新页面 API 改为 `/tools/evolution/api/`，结果 JSON 改为 `/tools/evolution/json/mul/`（nginx alias 到 VGV json 目录）。
- nginx：
  - `/tools/evolution/` 静态 + no-cache index；`lib|geo` 缓存 7d；
  - `/tools/evolution/api/` 反代 127.0.0.1:8072（同一 job 服务）；
  - `/tools/evolution/json/` alias 到 `docs/tools/vgv/json/`；
  - 旧 `/tools/vgv/evolution/` → 301 `/tools/evolution/`，保留 `?jobID=` 查询串。
- `site-nav.js`、首页 Analysis Tools 卡片、VGV index/sidebar、showcase、README 全部改为 `/tools/evolution/`。
- 旧路径 `docs/tools/vgv/evolution/index.html` 保留跳转页（nginx 301 优先）。

**验证（2026-12-02，线上 39.106.101.94）**
- `/tools/evolution/` 200；`/tools/evolution/api/health` 200；`/tools/evolution/json/mul/...treetime_plot.json` 200。
- 旧 `/tools/vgv/evolution/?jobID=...` → `301 /tools/evolution/?jobID=...`（查询串保留）。
- 新页 `?jobID=vgv_20261202_143641_eee087b2`：阶段卡 `5 sequences / 3,107 nt / 5/5 dated / 4 migrations`，交互树 8 branches、迁移地图 4 arcs，无 console/pageerror。
- 首页 Analysis Tools 卡片与导航入口均指向 `/tools/evolution/`。

## [2026-12-02] — Evolution Analysis 独立：结果内嵌到 evolution 页，不再跳 VGV 比对页

**背景**
- 用户指出 `/tools/vgv/evolution/` 应该是独立的完整进化分析流程，而不是提交后跳到 VGV 的 `mul/` 比对页。

**实现**
- `docs/tools/vgv/evolution/index.html`：
  - 新增 **Evolution analysis result** 区块（提交后原地展示，不跳转）：
    - A0/A1/A2 阶段卡：sequences / alignment length / dated tips / migration events
    - TreeTime banner
    - 交互式年代树（共享 TTV 渲染器）
    - 年代树 / RTT / LTT 三张图
    - Phylogeography 卡片（走廊 / 5 年事件）
    - 动态迁移地图（Play/滑杆）
    - 下载链接（timetree.nwk / treetime.json / phylogeo.json / plot.json）与“open alignment tracks”作为可选入口
  - 支持 `?jobID=<id>` 直接打开结果；提交完成后 `history.replaceState` 写入 jobID。
- 新增 `docs/tools/vgv/js/treetime_viz.js`：从 mul 页抽取 TreeTime 可视化函数，供 evolution 与 mul 共用（mul 暂保留原内联实现）。
- `docs/lib/site-nav.js`：Analysis Tools 新增独立入口 **Evolution Analysis** → `/tools/vgv/evolution/`。
- 结果页仍保留 `mul/` 链接，但不再强制跳转；`mul/` 继续提供比对轨道视图。

**验证（2026-12-02，线上 39.106.101.94）**
- 直接打开 `/tools/vgv/evolution/?jobID=vgv_20261202_143641_eee087b2`：
  - 结果区可见；阶段卡 `5 sequences / 3,107 nt / 5/5 dated / 4 migrations`
  - banner、交互式树（8 branches）、三张图、Phylogeography、迁移地图（4 arcs）全部渲染
  - 下载链接完整；无 console/pageerror
- UI 提交 5 条 Begomovirus：完成后 URL 变为 `?jobID=...`，结果区内嵌渲染，不再跳转 `mul/`。

## [2026-12-02] — 交互式年代树：zoom / pan / hover / click / search

**背景**
- 用户反馈 Phylogenetic Tree 卡片里的树不能交互，只能静态看。
- TreeTime job 已经有 `timetree_plot.json`（segments/tips），但缺少节点拓扑，无法做路径高亮。

**实现**
- `tools/treetime_runner.py`：`timetree_plot.json` 的 `tree` 增加 `nodes`（id/parent/name/x/y/is_tip）与 `edges`；tip 行增加 `node_id`。
- `docs/tools/vgv/mul/index.html`：
  - TreeTime job 自动隐藏 Phylotree iframe，改用 **d3 v6 交互式年代树**（原 Phylotree 仅用于无 `treetime_plot.json` 的普通 job）。
  - **滚轮缩放 + 拖拽平移**；`＋ / － / Reset` 按钮。
  - **hover**：accession、region、采样年、branch years。
  - **click tip**：高亮该 tip 到 root 的路径，其余分支淡化，并显示信息框。
  - **搜索框**：按 accession 过滤/淡化 tip 与标签。
  - **Labels 开关**：显隐 tip 标签。
  - tip 按 mugration 地区着色。
  - 修复 d3 v6 事件 API（`d3.event` → 回调第一个参数 `event`）。
- `docs/README.md` 同步。

**验证（2026-12-02，线上 39.106.101.94）**
- 5 tips / 8 branches；滚轮缩放与拖拽平移均改变 branch 坐标。
- 点击 tip：1 条路径高亮、7 条分支淡化，tooltip 显示 accession/region/year/branch。
- 搜索 `JN676`：4 个标签淡化，匹配项保留。
- Labels 开关：5 → 0 → 5。
- 无 console/pageerror。

## [2026-12-02] — 动态迁移地图：世界底图 + 时间滑杆 / Play 动画

**背景**
- 用户要求把 TreeTime mugration 的迁移结果画到地图上，并做动态地图（参照主平台 scattergeo 迁移弧线 + 迁移 GIF、MMPV phymapr 传播地图）。

**实现**
- 新增 `docs/tools/vgv/geo/`：
  - `countries-110m.json`（world-atlas TopoJSON，约 105 KB）
  - `topojson-client.min.js`（7 KB，本地化，无外链）
  - `region_coords.json`：54 条参考中出现的 24 个国家/地区 + 常见别名（USA / South Korea / Viet Nam 等）的近似质心
- `docs/tools/vgv/mul/index.html` 新增 **Migration map · 动态迁移地图** 卡片：
  - d3 `geoNaturalEarth1` 世界底图 + graticule
  - mugration 地区点（按 `tip_states` 计数缩放）+ 地区标签
  - 迁移事件弧线（二次贝塞尔 + 箭头；from → to）
  - 时间滑杆 + Play/Pause：按年份逐步显示事件，最近 1 年事件高亮加粗
  - 图例、未定位地区提示、坐标近似说明
- 数据直接读 `<job_id>.phylogeo.json` 的 `events` / `states` / `tip_states`，无需额外后端。

**验证（2026-12-02，线上 39.106.101.94）**
- 5 条 Begomovirus job：底图 177 个国家路径、5 个地区点、时间轴 1991–2012。
- 初始（最大年份）显示 4/4 条迁移弧线；点 Play 后从最早年重新播放，2.8 s 后 Year 1994、1 条弧线，按钮变 Pause。
- 图例：Indonesia / Jamaica / Mexico / South Africa / USA；无 console/pageerror。
- 已加入 showcase `17-migration-map.jpg`。

## [2026-12-02] — TreeTime 结果绘图：年代树 + RTT 回归 + LTT（吸收主平台 / MMPV 口径）

**背景**
- 用户指出 TreeTime 结果不能只有表格/banner，要看图；参照 `D:\桌面\植物病毒分析平台` 的 `drawTimeTree` / `pdRenderClock` / `pdRenderLtt` 与 `D:\桌面\延伸基因组\MMPV-RNA
irome_phylo_pipeline` 的 `RootToTip_regression.pdf`、`LTT.pdf`、`Phylogeny_dated.pdf`。

**实现**
- `tools/treetime_runner.py` 新增 `timetree_plot.json`：
  - **年代树**：`tt.branch_length_to_years()` 后用节点 `numdate` 生成直角树 segments + tips（x=日历年，y=叶序）。
  - **RTT**：在 `divergence_tree.nwk` 上算 root-to-tip 距离，与采样年做最小二乘，输出 points/slope/intercept/R²。
  - **LTT**：由时间树内节点/采样事件生成谱系-时间曲线，并对 log N~t 做线性拟合。
- `tools/vgv_jobs/app.py`：把 `timetree_plot.json` 复制为公开 `<job_id>.treetime_plot.json`。
- `docs/tools/vgv/mul/index.html` 新增 **TreeTime result plots** 卡片（d3 v5，无外部依赖）：
  - 直角年代树（tip 按 mugration 地区着色）
  - root-to-tip 散点 + 回归线 + R²
  - LTT 曲线（log y）+ log N~t 斜率
- `tools/phylogeo_runner.py` 输出 `tip_states`，供年代树 tip 着色。
- `docs/tools/vgv/showcase/` 增加 `16-treetime-plots.jpg` 截图与说明。

**验证（2026-12-02，线上 39.106.101.94）**
- 5 条 Begomovirus：`timetree_plot.json` 16 段、5 tips、RTT 5 点（R²=0.543）、LTT 9 点。
- 结果页三张 SVG 均渲染：年代树 24 条线段、RTT 5 个散点、LTT 曲线；无 console/pageerror。
- 年代树横轴 1975–2010，tip 颜色按地区；root 1973.9。

## [2026-12-02] — VGV 动态 job 默认改用 FastTree 2.1.11 建树

**背景**
- 用户要求默认用 FastTree 建树；主平台 A0 在未提供树时也是 FastTree。

**实现**
- 服务器：下载 FastTree.c，`gcc -O3 -finline-functions -funroll-loops -o /usr/local/bin/FastTree FastTree.c -lm`，版本 **2.1.11 SSE3**。
- `tools/vgv_jobs/vgv-jobs.service`：新增 `VGV_FASTTREE=/usr/local/bin/FastTree`、`VGV_TREE=fasttree`。
- `tools/vgv_jobs/app.py`：
  - `run_tree()` 默认执行 `FastTree -nt -gtr -nosupport -quiet`；FastTree 缺失/失败时回退 Biopython NJ，并在日志说明。
  - job status 新增 `tree_builder`（`FastTree` / `NJ`）；`/health` 返回 `fasttree`、`tree_method`、`tree_builder`。
  - TreeTime 的输入树改为 FastTree ML 树（`treetime:true`）。
- `tools/vgv_jobs/README.md`、`docs/README.md` 同步。

**验证（2026-12-02，线上 39.106.101.94）**
- `/health` → `{"fasttree":"/usr/local/bin/FastTree","tree_method":"fasttree","tree_builder":"FastTree"}`。
- 5 条 Begomovirus（2006/2007/2008/2011/2011）提交 `treetime:true`：14.4 s 完成，`tree_builder=FastTree`，`clock_rate=2.021e-2`、`R²=0.543`、`temporal_signal_ok=true`。
- 同一组数据此前用 NJ 建树时 R²=0.031（弱信号）；换成 FastTree ML 树后 R²=0.543，说明建树器会显著影响时间信号判断。
- mul 页 banner 显示 FastTree + TreeTime 的 clock rate / R² / dated tips；TreeTime 示例 job 保留为 `vgv_20261202_022913_bf0c803b`（标题 Begomovirus TreeTime demo (FastTree)），旧的 NJ TreeTime job 已清理。

## [2026-12-02] — 修正 Evolution Timeline 分组 + 接入 TreeTime 分子钟（对齐主平台 phylodyn 口径）

**背景**
- 用户指出“按属做 clade packing”不对：同一属内很多是不同种，甚至同一数据集全是同一种；主平台 `D:\桌面\植物病毒分析平台` 的 `phylodyn_local.stage_prep(trait='region')` 默认按**地区**分组，A1 用 TreeTime 定年，而不是按属。

**实现**
- `tools/vgv_evolution_data.py`：每条记录新增 `region`（`Geo_Location` 冒号前，缺省 `Unknown`），summary 增加 `regions`。
- `docs/tools/vgv/evolution/index.html`：
  - 分组维度改为 Region / Species / Host / Genus 四选一，**默认 Region**，并可按取值过滤；时间轴与五年柱状图都按当前分组。
  - 增加 `TreeTime molecular clock` 勾选；提交 payload 增加 `treetime:true` 与 `trait`。
  - TreeTime 完成后显示 clock rate / R²；R² < 0.2 时明确提示“时间信号弱，定年不可靠”。
- `tools/vgv_jobs/app.py`：
  - 读取 `docs/data/Plant_Virus_Ref.Info.tsv`；`date_to_decimal` 与主平台 `phylodyn_kit.date_to_decimal` 同口径（缺月按 7 月、缺日按 15 日、doy/365.25）。
  - `treetime:true` 时在 MAFFT + FastTree（默认；缺失回退 NJ）之后跑 `tools/treetime_runner.py`，用 `timetree.nwk` 替换建树结果；写 `<job_id>.treetime.json` 并把摘要放进 job status。
  - 仅 accession 模式支持；≥3 条有 `Collection_Date`，否则报错。
- 服务器：`/opt/miniconda3/bin/pip install phylo-treetime`（0.12.1），`systemctl restart vgv-jobs`。
- `docs/tools/vgv/mul/index.html`：TreeTime job 顶部显示 clock rate / R² / dated tips，并注明“分支长度＝年”；弱信号时显示黄色警告。
- `docs/tools/vgv/index.html`、`showcase/`、`docs/README.md`：同步为“地区/物种/寄主分组 + TreeTime”。

**验证**
- 本地 TreeTime：potyvirus 6 序列、3 个日期 → clock rate 6.106e-4、R²=1.0（小样本）。
- 线上 API：5 条 Begomovirus（2006/2007/2008/2011/2011）提交 `treetime:true` → 约 13 s 完成；`clock_rate=2.948e-3`、`R²=0.031`、`temporal_signal_ok=false`，mul 页显示弱信号警告。
- 线上 Evolution 页默认 `groupBy=region`，30 个时间点、54 行；切 Host 正常；无 console/pageerror。
- job status 不再暴露 worker 内部 `timetree` 路径。

## [2026-12-02] — VGV 全功能补齐：12 类 UniProt 蛋白轨道 + 植物病毒 Evolution Timeline

**背景**
- 用户指出 VGV 原版功能没有被完整保留：原版是 SARS 演示，但本站目标是植物病毒；需要把原版的全部轨道和演化模块按植物病毒数据接回来。

**实现**
- 新增 `tools/vgv_uniprot_features.py`：
  - 按 RefSeq protein_id 批量查询 UniProt（`xref:refseq-*`），解析 `features`；支持直接长度匹配、polyprotein 子串偏移，以及 Biopython 全局比对回退。
  - 将 UniProt aa 坐标按 CDS `start/end/strand` 换算为基因组 nt 坐标，合并进每个 `track/<acc>/prodomain.json`（保留原有 Pfam Domain）。
  - `--all` 跑完 54 条参考病毒：**549 条 UniProt feature**，36 条 track 有新增、18 条无可用 feature；分布：Other 237、Domain 182、Region 69、Chain 25、Transmembrane 23、Conflict 5、Glycosylation 4、Mutation 3、Structure 1。
- `docs/tools/vgv/gb/index.html`：轨道选择器恢复原版全部 12 类蛋白轨道（Protein Domains / Regions / Signal Peptides / Transmem. / Chains / Disulf. / Glycosy-Phosph. / Mutations / Structure / Conflicts / Repeats / Other），并新增对应 table 行。
- `docs/tools/vgv/js/gb.js`：`promulTrack()` 统计当前 accession 的 feature 数，写入轨道选项（如 `Regions (4)`）；0 条的选项自动禁用、对应行隐藏，不再显示空白轨道。
- 新增 `tools/vgv_evolution_data.py` + `docs/tools/vgv/evolution/`：VGV SARS-CoV-2 ncov 模块的植物病毒版。
  - 从 `Plant_Virus_Ref.Info.tsv` 的 `Collection_Date` 解析日期；54 条参考序列中 **30 条有日期（1974–2023）**，覆盖 6 个属。
  - 时间轴先按属分组（同日根据用户反馈修正为**地区/物种/寄主**分组，默认地区；见下一条）；5 年区间堆叠柱、时间窗筛选；勾选 ≥3 条 POST `/tools/vgv/api/submit` 生成 MAFFT + TreeTime 任务并跳转 `mul/`。
- VGV 侧栏补 `Evolution Timeline`、`Documentation`（/help/）、`Contact`（/about.html）；VGV 首页加 Evolution Timeline 入口。
- 提交/轮询容错：`/tools/vgv/api` 返回 503/HTML 时显示 Retrying 并继续，不把错误页当 JSON 解析（`evolution/` 与 `select_sequences/` 同步修复）。
- Showcase 页面同步：新增“原版全部蛋白轨道”截图和 Evolution Timeline 章节，现为 11 张截图。

**验证（2026-12-02，本地 8096 + 线上 39.106.101.94）**
- `node --check gb.js` 通过；`gb.js` 120,736 B / `.gz` 25,418 B。
- 本地 Playwright：NC_003630.1 轨道选项显示 `Protein Domains (10)`、`Regions (3)`、`Chains (5)`、`Glycosy/Phosph. (1)`、`Mutations (3)`、`Other Annot. (9)`，0 条项 disabled；可见行与选项一致，无 console/pageerror。
- Evolution 页面：30 个时间点、54 行表格、5 张统计卡；`Select filtered` 正确选中 50 条上限；无报错。
- 线上 Playwright 复验同一页面/选项/计数；`gb.js` 以 gzip 25,418 B 返回；`NC_003630.1/prodomain.json` 31 条注释（10 Domain、6 Binding site、5 Chain、3 Region、3 Mutagenesis 等）。
- 线上 Showcase 11/11 图片加载成功。

## [2026-12-02] — 移除 VGV 环状视图（按用户确认“没必要”）

**背景**
- 用户确认不需要单独的环状基因组视图，VGV 保持单一线性浏览器。

**实现**
- `docs/tools/vgv/circular/index.html` 替换为跳转页：带 `?acc=` 时读取 `track/<acc>/info.json` 的 `seq_len` 后跳到 `gb/?spe=<acc>&loc=<acc>:1..<len>&track=seq+ref+pro+prodom`，否则 900 ms 后回到 `/tools/vgv/`。
- `docs/tools/vgv/gb/index.html`：删除页头 “Circular view” 链接及其脚本。
- `docs/tools/vgv/index.html`：删除病毒列表里的 `Circular` 按钮；说明改为“环状基因组按 base 1 线性展示”。
- `docs/tools/vgv/showcase/index.html`：删除环状视图章节与页面清单条目；截图从 10 张减为 9 张。
- `docs/tools/vgv/NOTICE.md`、`docs/README.md`：同步移除环状视图说明，标注 2026-12-02 移除。

**验证**
- 全站 VGV 页面与文档不再出现 `/tools/vgv/circular/` 功能入口；仅保留 `circular/index.html` 跳转兜底。
- `docs/tools/vgv/showcase/img/06-circular-genome.jpg` 已删除；showcase 页面 9 张图片。

## [2026-12-02] — VGV 完整示例页：a–h 模块对照 + 10 张实测截图 + 原版轨道缺口说明

**背景**
- 用户对照原版 VGV 论文图（a–h：顶栏/侧栏/标题/工具栏/单基因组浏览器/多序列比对/SARS-CoV-2 演化/页脚），询问本站实现了哪些、其他图在哪里，需要完整示例展示。

**实现**
- 新增 `docs/tools/vgv/showcase/index.html`：原版 a–h 逐项对照表；线性浏览器、工具栏、轨道细节、多序列比对、系统树、环状图、比较基因组/进化动力学共 10 张 1400 px 实测截图；其中一个 1400×1000 的 VGV 线性浏览器为可交互 iframe。
- 新增 `showcase/img/`：01 线性浏览器、02 工具栏、03 轨道、04 多序列比对、05 系统树、06 环状图、07 比较基因组、08 identity 热图、10 Ka/Ks 热图、12 进化动力学（JPEG，合计约 1.0 MB）。
- 新增“原版其他轨道为什么没有全部出现”表：Sequence / CDS / Protein / Pfam / GC 已实现；Regions、Signal Peptides、Transmembrane、Chains、Disulfide、Glycosylation、Mutations、Structure、Conflicts、Repeats、Other 共 12 类 UniProt feature 未提供，但 `proTypeToId()` + `promulTrack()` 渲染器完整保留，给出 `prodomain.json` 补齐 JSON 形状与命令；TRSs、Expression、RNAs、Exon/Intron、Short Variety、Structures、Physiochemical、Phylogenic Tree 属于 SARS-CoV-2 演示/时间序列数据，当前 54 条植物病毒参考集无对应数据。
- `docs/tools/vgv/index.html` 增加 Showcase 入口；`gb/`、`mul/` 侧栏增加 “Complete Showcase” 链接；`docs/README.md` 路由表补 `/tools/vgv/showcase/`。

**验证（2026-12-02，本地 127.0.0.1:8094）**
- Playwright：页面 200、标题正确、10 张图片 `naturalWidth > 0` 且 `complete=true`、iframe 1400×1000 正常加载、无 console/pageerror。
- 截图均由本站真实页面生成：NC_038448.1（2,749 bp，9 CDS）、begomovirus DNA-A 6 序列比对（2,895 列）、/tools/analyze/ 15 taxa × 1,200 nt（identity 89.16%、Ka/Ks 0.897）。

## [2026-12-01] — VGV 完全替代 igv.js：igv 浏览器下线 + 工具栏双轴 Crosshairs / 几何缓存优化

**背景**
- 用户要求“后期重点全部优化，并全面替代 igv，让 igv 下线”。
- 上一轮 VGV 已具备 Crosshairs / Center Line / Track Labels / Save Image / Zoom 滑杆；本轮把 igv 从站内入口与 nginx 路由彻底移除，并继续压低工具栏开销。

**实现**
- `docs/tools/vgv/js/gb.js`：
  - Crosshairs 增加横向参考线，现为横竖双轴 + 顶部坐标读数；`mousemove` 用 `requestAnimationFrame` 合并，高 DPI 拖动不再每个事件都排版。
  - `trackGeom()` 缓存 `getBoundingClientRect()` 结果，仅在 `reset()` / `resize` 时失效，十字线、Center Line 不再每次鼠标移动触发强制 layout。
  - 保留并联调 Zoom 对数滑杆（25 bp ↔ 全基因组）、Track Labels（左列轨道名 + feature 名称同步隐藏）、Save Image（SVG + canvas 合成 PNG）。
- `docs/tools/vgv/gb/index.html`、`docs/tools/vgv/mul/index.html`：删除侧栏与页头 “Lightweight Viewer (igv.js)” 入口；`gb.js` 版本 `v=3 → v=4`。
- `docs/tools/vgv/index.html`：删除 igv 轻量替代面板；把“无 Pfam 坐标 / 无环状视图”的旧说明改为当前能力。
- `docs/tools/genome/index.html`：替换为跳转 `/tools/vgv/` 的兜底页（meta refresh + `location.replace`）。
- `plant-virus.conf`：删除 `/tools/genome/` 三条静态 location，改为 `location = /tools/genome` 与 `location ^~ /tools/genome/` 统一 `301 /tools/vgv/`。
- `docs/lib/site-nav.js`、`docs/README.md`：更新说明，站内唯一基因组浏览器为 VGV。

**验证（2026-12-01，本地 127.0.0.1:8093）**
- Playwright（1600×1000，`NC_038448.1`，2,749 bp）无 console/pageerror：Crosshairs 横竖线可见、读数 `NC_038448.1:715`；Center Line 可见；Track Labels 关闭后左列 `visibility:hidden`、SVG 文本 26→18→26；Zoom 滑杆拉到 82 后视图 2,749→58 bp；Save Image 下载 `VGV_NC_038448.1_1346-1403.png`（101 KB，含 Sequence/CDS/Protein/Pfam）。
- `/tools/genome/` 本地落到 `/tools/vgv/`；VGV 页面内 `a[href^="/tools/genome"]` 计数为 0。
- `gb.js` 119,816 B（`gb.js.gz` 25,124 B），`node --check` 通过。
- 线上 39.106.101.94（已部署）：`/tools/genome/`、`/tools/genome/index.html?...` 均 `301 → /tools/vgv/`；`/tools/vgv/`、`/tools/vgv/gb/`、`/tools/vgv/mul/` 全部 200；nginx 配置备份 `plant-virus.conf.bak_igv_20261201_2358` 后 reload。
- 线上 Playwright（1600×1000，2,749 bp，无代理）：无 console/pageerror；Crosshairs 横竖双线 + 读数 `NC_038448.1:771`；Center Line 可见；Zoom 滑杆 2,749→58 bp；Save Image `VGV_NC_038448.1_1346-1403.png`（101,377 B）；`/tools/genome/` 最终落到 `/tools/vgv/`；页面 igv 链接 0。
- 线上 `gb.js` 以 `Content-Encoding: gzip`、25,124 B 返回；VGV 页面与站点首页均 200。

## [2026-12-01] — VGV 流畅度优化：去掉 1.5 s/2 s 过渡 + JSON 并行预取；Pfam 名称/跳转；igv 覆盖 54 条

**背景**
- 用户反馈 VGV 线性浏览器“不流畅”、Pfam 结构域只有土黄色条带，没有名称和跳转。
- 实测本地首屏 load 170 ms，JSON 单条 3–7 ms，瓶颈不在服务器 CPU，而在 VGV 的固定过渡动画与同步 XHR。

**实现**
- `docs/tools/vgv/js/gb.js`：
  - `trandura` 1500 → 250 ms；overview 拖动 `transition: left 2s` → `0.15s`。
  - `/gb/` 首屏并行预取 `seq/refseq/proseq/prodomain.json`，写入 `JSON_CACHE`；`getJson` 命中缓存直接返回；`setTrack` 等预取完成（1.2 s 上限）再绘制，避免同步 XHR 阻塞。
  - Pfam 轨道按 `Name/ID` 生成颜色，条带内写结构域名（宽度 > 34 px），所有条带加 `<title>` 悬停提示；当结构域横跨视野左边界（25 bp 视图）时，名称固定在可视左边缘，不再被 `dstart` 推到画布外。
  - 点击结构域详情新增 `Pfam↗` 链接（InterPro `entry/pfam/PFxxxxx`），保留 NCBI Protein 链接。
  - CDS/Genes 轨道继续显示基因产物名；Protein Products 轨道改为 `protein_id · 长度 aa`（如 `YP_009506414.1 · 116 aa`），避免两条轨道看起来完全一样；蛋白详情仍保留长度、序列和 NCBI Protein 链接。
  - 平移改为整层 GPU 合成：`d3.zoom` 只在创建时绑定一次（原代码在每次 `mousemove` 里重复创建），拖动时只对 `.movablesvg/.scasvg` 设一次 `translate3d`，不再逐个 `rect/text/line` 改 `transform`；`toleft/toright` 也改为整层平移动画。903 个 SVG 元素的微基准：**12.88 ms/事件 → 0.04 ms/事件**。
  - 高密度轨道改为 canvas 位图：Sequence 和 GC Percentage 用 `<canvas>` 绘制（含 DPR 缩放、base 字母、GC bin），拖动/缩放仍走整层 GPU；CDS/Protein/Pfam 保留 SVG，因为它们需要逐 feature 点击、原生 `<title>` 和文本标签。60 bp 视图 SVG 节点从 **946 → 204**，`reset()` 重建从 **8.5–13.5 ms → 4.3–7.7 ms**。
  - 工具栏对标 igv：新增 **Crosshairs**（跨轨道竖线 + 坐标读数）、**Center Line**、**Track Labels** 开关（同时控制左侧轨道名和 feature 名称）、**Zoom** 对数滑杆（25 bp ↔ 全基因组）、**Save Image**（合成 SVG + canvas 导出当前视图 PNG）。
- `tools/vgv_export.py`：`--gff3` 额外输出 `domains.gff3`（Pfam 基因组坐标，seqid=accession）。
- `docs/tools/genome/`：igv.js 数据从 6 条扩到全部 54 条 VGV accession，新增 Pfam domains 轨道；支持 `?acc=` 深链，并与 VGV 互链；`loadDefaultGenomes: false` 关闭 igv.org 默认基因组列表（此前初始化会等待外部请求 2 s + 10 s 超时）。
- `docs/tools/vgv/gb/index.html`：页头增加 “Lightweight viewer (igv.js)” 互链。

**验证（2026-12-01，本地 127.0.0.1:8765）**
- `gb.js` 语法通过；Playwright 无 pageerror，`seq/refseq/proseq/prodomain` 各只请求一次（预取命中）。
- NC_038448.1 在 2.7 kb 视野显示 8 个结构域标签（Gemini_V2/coat/AC4_5/AL3/AL2/AL1/AL1_M/C4）与 9 个 tooltip；点击后详情含 `Pfam↗` → `PF01524` 与 NCBI Protein 两个链接。
- igv.js 54 个 pill、`annotations.gff3`/`domains.gff3` 均 200，轨道名 `PlantVirusDB CDS` / `Pfam domains`；Pfam 条带显示 `Gemini_coat`、`Gemini_BL1` 等名称。
- 线上 39.106.101.94：关闭 igv.org 默认基因组列表后，`?acc=NC_038448.1` 的 CDS/Pfam 轨道 0.38 s 就绪（此前约 7.5 s，卡在 `genomes3.json` 外部超时）；VGV 页面无任何外部主机请求。
- 工具栏：Zoom 滑杆 0→100 将 2,749 bp 视图收到 25 bp；Crosshairs 竖线 + 坐标读数（`NC_038448.1:743`）、Center Line 正常；Track Labels 关闭后左侧轨道名 `visibility:hidden`、feature 文本为空；Save Image 下载 `VGV_NC_038448.1_1-2749.png`（1,161×716，约 63 KB），CDS/Protein/Pfam/GC 全部在图中。

## [2026-12-01] — 开发者模式加页面密码；/dev/ 控制台恢复上线

**背景**
- 用户/开发者切换此前只改前端 `data-pvdb-mode`：任何访客按 `Ctrl+Shift+D`、点 USER 胶囊
  或加 `?mode=dev` 就能看到 Developer 导航组、任务中心管理入口与 `/dev/` 控制台，页面无密码。
- `/dev/` 页面已在全站导航挂链接，但线上未部署（404）。

**实现**
- `docs/lib/mode.js`：切到 dev 前弹出页面密码框；`POST /metabuli/admin/verify` 校验，
  密码即服务端 `PVDB_ADMIN_TOKEN`。通过后 token 存 sessionStorage 并置
  `pvdb_dev_unlocked=1`，两者同时存在才允许 dev。`?mode=dev` 未解锁时按 user 渲染再弹框；
  同会话刷新保持，新标签页/新会话重新输入；清空 token 自动锁回 user。
- `docs/lib/site-nav.js`：导航预置阶段同样要求会话内 token + 解锁标记，避免 dev 分组闪现。
- `9.metabuli/metabuli_api.py`：新增 `GET/POST /metabuli/admin/verify`（200 / 401 / 403）。
- `docs/dev/index.html`：门禁文案改为输入页面密码；解锁后刷新 token 状态并启动健康探测。
- `9.metabuli/metabuli_page.html`：Tasks 标签与管理行改 `.dev-only`，用户模式深链
  `?tab=tasks` 自动回落 Metabuli；线上补部署（此前该版本未发布，Tasks 标签对所有人可见）。
- 服务器：`/etc/plant_virus-db/admin.env`（root-only 600）写入 token，
  `metabuli-api.service.d/admin-token.conf` 挂 `EnvironmentFile`，重启 metabuli-api。
- 缓存修复（2026-12-02）：`/lib/mode.js` 此前命中 `/lib/` 的 `expires 7d`——仓库镜像里的
  no-cache location 从未推到线上，浏览器继续用旧脚本，表现为“切换仍无密码”。
  首页与 site-nav 的引用升到 `?v=2`（新 URL 绕过旧缓存），并把 `/lib/mode.js`
  no-cache 规则推到线上；响应头已确认 `no-cache, must-revalidate`。

**验证（2026-12-01，线上 39.106.101.94）**
- `POST /metabuli/admin/verify`：无 token 401、错误 401、正确 200。
- Playwright 全流程：新会话 USER → 点击弹密码框 → 错误密码拒绝 → 正确解锁 DEV →
  同会话刷新保持 → 新会话回到 USER → `/dev/?mode=dev` 自动弹框并解锁控制台。
- `/dev/` 由 404 恢复 200；控制台 token 状态显示 `token set`。
- `/metabuli/`：用户模式 Tasks 标签不可见、`?tab=tasks` 回落 `metabuli`；解锁后
  Tasks 标签与任务卡片正常显示。

## [2026-12-01] — 文献层：全库 species→PMID/DOI 映射 + 零文献补检 + CNKI 中文文献入口

**背景**
- `docs/data/virus_pages/` 的 4,966 个 bundle 中，2,301 个没有任何文献（papers / epmc /
  litmin 全零）；原文献层只有 PubMed / Europe PMC / GenBank 的英文记录，没有中文文献。

**实现**
- 新增 `scripts/build_literature_backfill.py`：PubMed esearch（Title/Abstract 精确短语）、
  GenBank efetch XML（`GBReference_pubmed` / DOI）、Europe PMC 批量 `TITLE_ABS`、
  PubMed esummary 元数据；全部带磁盘缓存，可断点续跑。
- `--all` 覆盖全部 4,966 个 bundle；`--apply` 只补 literature 为空的 bundle，先备份
  再原子写入，绝不覆盖已有本地文献计数。
- `40.virus_profiles/build_profiles.py` 在 `finalize()` 后读取
  `docs/data/literature_backfill/bundle_literature_patch.json`，站点重建时保留补检结果。
- 新增 `scripts/validate_literature_backfill.py`：校验 DOI 规范化、patch 目标、以及
  `--check-applied` 下“只有 patch 内 bundle 发生变化”。
- CNKI：新增 `scripts/cnki_cloak_fetch.py` / `cnki_cloak_batch.py` /
  `cnki_cloak_harvest.py` + `scripts/import_cnki_export.py`。用 CloakBrowser 可见窗口
  过滑块，走 CNKI 官方“导出文献 → EndNote”，按页抓取题录（含摘要/关键词/DOI）；
  `import_cnki_export.py` 同时支持 EndNote / RefWorks / NoteExpress / CSV / XLSX /
  CloakBrowser JSON。

**结果（2026-12-01 实测）**
- 零文献 2,301 → 首轮补回 **623 个种（27.1%）**、813 条记录；后续修复 ambiguity
  mapping（含 Tomato necrotic spot tospovirus → PMID 25465801）、`[SI]` accession 反查、
  同名双 bundle 和 CNKI 补检，累计写回 **647 个种**；最终仍为零 **1,654 个**
  （1,050 个有 accession 但 GenBank 只有 Direct Submission，604 个无 accession）。
- 全库 4,966 个种已映射：3,279+ 个种至少 1 条英文记录，`species_pmid_map.json`
  2 万余条映射行（每物种上限 50 条）；`species_pmid_map.tsv` 带 `pmids` / `dois` 列。
- 补检写回 647 个 bundle，全部有备份；首轮 `validate_literature_backfill.py
  --check-applied` 结果 `problems: 0`、`changed bundle files: 623`。
- CNKI：10 个主题词、约 440 页，去重后 **5,651 条**（DOI 2,292、摘要 5,418、
  关键词 4,379；2020 年前 4,138 条），匹配 **475 个物种**；其中 13 个原本零文献的
  bundle 已补上 `literature.cnki`。`docs/data/cnki_literature/` 为主数据层，
  `merge_cnki_into_literature.py` 给主映射加 `cnki` 块并输出
  `species_literature_combined.tsv`；`/viruspage/` 的 literature 卡片已支持 CNKI 计数和 DOI。

## [2026-12-01] — 正式部署：VGV 动态多序列 job 服务 + 全站工具上线

- **部署目标**：39.106.101.94（Alibaba Cloud，nginx + systemd）。
- 静态上线 `docs/tools/`（11 MB）：`vgv/`（54 tracks、Pfam 轨道、环状图、
  `mul/` + `select_sequences/`）、`analyze/`、`genome/`、`walrus/`；同步
  `docs/index.html`（Reference Proteins 卡片）、`docs/lib/site-nav.js`、
  `docs/README.md`、`CHANGELOG.md`、`tools/{vgv_export,vgv_msa_export,treetime_runner}.py`、
  `tools/wasm_kernels/`。
- **动态 job 服务**：`tools/vgv_jobs/app.py`，systemd `vgv-jobs`，
  监听 `127.0.0.1:8072`；`VGV_MAFFT=/opt/miniconda3/bin/mafft`，
  Biopython NJ 建树。接口：
  - `POST /tools/vgv/api/submit`（accessions 或 FASTA）→ job_id
  - `GET /tools/vgv/api/jobs/<id>` → queued/running/done/error
  - 限制：≥3 条、≤50 条、单条 ≤60 kb、FASTA ≤2 MB；2 个并发 worker；
    `limit_req zone=pvdb_submit burst=6`；3 MB body 上限。
- nginx：新增 `/tools/vgv/api/` 反代与 `/tools/vgv/json/` no-cache；
  `application/wasm` 加入 gzip；`/rdp/` 注释块删除；`nginx -t` 通过并 reload。
- 部署前备份：`docs/index.html.bak_vgv_20261201`、`docs/lib/site-nav.js.bak_*`、
  `docs/README.md.bak_*`、`CHANGELOG.md.bak_*`、
  `/etc/nginx/conf.d/plant-virus.conf.bak_vgv_20261201`。
- **线上验收**：`/tools/vgv/`、`/tools/vgv/gb/`、`/tools/vgv/circular/`、
  `/tools/vgv/select_sequences/`、`/tools/vgv/mul/`、`/tools/analyze/`、
  `/tools/genome/`、`/tools/walrus/`、`/tools/vgv/api/health` 全部 200；
  动态提交 3 条 Begomovirus → MAFFT + NJ 约 7 s 完成，job JSON 51 KB，
  `/tools/vgv/mul/?jobID=...` 200；`.gz` 静态资源返回 `Content-Encoding: gzip`。

## [2026-12-01] — 首页新增 Reference Proteins 独立卡片

- `/reference/protein/`（24.orf_annotation 参考蛋白目录，22,110 蛋白 / 8,110
  基因组 / 5,851 物种）此前只在导航三级菜单里，首页无入口。
- 在 Data Resources 组 Reference DB 之后新增独立卡片，摘要包含 42 科基线
  全覆盖、77.1% 暗物质已获证据、残基特征轨道；中英双语 data-i18n。
- `docs/README.md` 路由表补该反代路由。

## [2026-12-01] — 站点补齐「比较基因组 + 进化动力学」：Rust/WASM 浏览器工作台 `/tools/analyze/`

**背景**
- 站点已有病毒鉴定（metabuli）、注释（ORF/protein）、提交（NCBI），但比较基因组与
  进化动力学一直缺位；`/rdp/` 反代自 2026-09-17 注释掉，`/phylo/` 只有预计算树。
- 参考了两个本地实现：
  - `D:\桌面\延伸基因组\MMPV-RNA`：`popgen_analysis.py`（π/θ/Tajima/Fu's Fs/Hd/Fst/
    AMOVA/熵谱）、`utils/dnasp.py`（RSCU/ENC/Ka-Ks/SFS/Fu & Li/TsTv）、RDP5、BEAST、
    phylogeo、DnaSP 套件；
  - `D:\桌面\植物病毒分析平台`：比较基因组组（参考获取→CDS/PEP→MAFFT+trimAl→
    NJ/FastTree/RAxML-NG→SDT）与进化动力学组（A0–A5 本地链、RTT、Fitch 迁移、BEAST 导入）。

**实现**
- 扩展 `tools/wasm_kernels/src/core.rs`（零第三方 crate）：
  - 比较基因组：identity/SDT 矩阵、GC/GC3、Ts/Tv、二核苷酸 odds、RSCU、ENC、
    Ka/Ks（NG86，通路平均 + stop 路径排除 + JC 校正）。
  - 进化动力学：S、π（pairwise deletion）、θw（绝对值/每 site）、Tajima's D
    （scikit-allel 同式）、Fu's Fs（Ewens 递推）、单倍型数/Hd/k、mismatch histogram、
    折叠 SFS、Fst（按 location 分组）、Shannon 熵、滑窗 π/S/熵。
  - 口径与 MMPV `popgen_analysis._diversity_core` / `utils.dnasp.compute_ka_ks` 逐项对齐。
- 同一内核产出两个 WASM：WASI bin（202,955 B，wasmtime-py/pwasm）与 WASI cdylib
  （201,246 B，浏览器）。浏览器端 `worker.js` 只 shim 5 个 WASI import
  （random_get/environ_get/environ_sizes_get/fd_write/proc_exit），无 COOP/COEP。
- 新增 `docs/tools/analyze/`：双 Tab 工作台（比较基因组 / 进化动力学），
  含 identity 热图、分布图、RSCU 表、Ka/Ks、mismatch、SFS、滑窗曲线；
  JS 侧实现 NJ 树（p-distance）、RTT 根扫描回归、Fitch 迁移预览；
  示例数据 15 taxa × 1,200 nt（带日期/地点）。
- 未比对输入：接入 **MUSCLE 5.2 WASM**（biowasm 构建，`muscle.js` 92 KB +
  `muscle.wasm` 548 KB），页面 “Align (MUSCLE)” 按钮在浏览器内完成比对后
  直接进入现有全部分析；MAFFT 仍在服务器端（`tbfast` wasm 的 stdout 在
  Emscripten FS 中无法可靠捕获，实测最终比对不落盘，故不采用）。
- **FastTree 2.1.11 WASM**：用 clang 23.1.0 + wasm-bindgen 0.2.130 构建
  `phylo_fasttree_wasm.wasm`（295 KB），页面 “Build tree (FastTree)” 在浏览器内
  建 ML 树；新增 Newick 解析（支持 FastTree 根三叉/多叉），RTT 与 Fitch 优先使用
  FastTree 树。实测 15 × 1,200 nt：`-nt -gtr -nosupport` 约 256 ms，15 leaves。
- **TreeTime**：浏览器端提供 RTT 定年预览 + “Download RTT-dated tree”
  （枝长=年）；完整 TreeTime 由 `tools/treetime_runner.py` 在服务器/本机跑
  （phylo-treetime，输出 `timetree.nwk` + 速率/R²/卡方摘要）。示例实测：
  clock rate 0.003276、R² 0.4447、15/15 tips。
- `/rdp/` 反代整段删除（用户决定：不做服务器端重组路由，本地浏览器分析更好）；
  重组入口改为 `/tools/walrus/`（WALRUS CDS 重组扫描）。
- 新增 `/tools/genome/`：**igv.js 3.8.10（MIT）植物病毒基因组浏览器**，静态
  FASTA + GFF3，6 个演示病毒（双生病毒 DNA-A 环状、closterovirus、potyvirus、
  tobamovirus、cucumovirus RNA2、carlavirus）；圆环/多分体在页面注明线性化口径。
- 新增 `tools/vgv_export.py`：把 PlantVirusDB 的 ORF/CDS 表导出为
  (a) VGV 兼容 JSON（`info/seq/refseq/proseq/prodomain.json`）与
  (b) igv.js/JBrowse 用 FASTA + GFF3；实测 NC_038448.1（9 CDS、9 蛋白、无内部终止）。
  **VGV 仓库无 license，未复制其代码**；页面用 igv.js 做许可干净的替代。
- 新增 `/tools/vgv/`：**VGV 植物病毒基因组浏览器**（作者已授权；见
  `docs/tools/vgv/NOTICE.md`）。把 VGV 的 `gb.html`/`gb.js` 从 Spring/Thymeleaf
  后端剥成静态页，track 基路径改为 `/tools/vgv/track/`，去掉 Google Fonts、
  SARS-CoV-2/多序列模块与 UniProt 子轨道，保留 Sequence/CDS/Protein/GC；
  `tools/vgv_export.py` 生成 `info/seq/refseq/proseq/prodomain.json`；
  6 个演示病毒（含环状 DNA-A、多分体 RNA2）。实测 2.7 kb/19.3 kb 均正常，
  zoom 到 24 bp 可显示碱基，无 404/console error。`/tools/genome/` 保留为
  igv.js（MIT）轻量替代。首屏优化：VGV 的 99KB favicon.ico + 57KB favicon.png
  改为站内 favicon.svg，13 个 JS/CSS 预压缩为 .gz（共 221KB），nginx
  `gzip_static on` 直接发送；首次传输从 ~1.16MB 降到约 450KB，静态资源缓存 1h–7d。
- VGV 适配补齐（2026-12-01 第二批）：
  - **Pfam 结构域坐标**：从 `analysis/hyp_protein/B1_pfam.domtbl`（HMMER
    domtblout）解析 18,675/22,100 个参考蛋白，按 CDS 起止/链换算成基因组
    nt 坐标，写入 `prodomain.json`；VGV 新增 “Pfam Domains” 轨道
    （`prodom`），点击显示 Pfam ID / E-value / 描述 / NCBI Protein 链接。
    `tools/vgv_export.py` 新增 `--pfam-domtbl/--pfam-evalue/--scan-index`。
  - **数据规模**：54 个病毒、6 个属（Begomovirus/Potyvirus/Closterovirus/
    Carlavirus/Tobamovirus/Cucumovirus），选择页自动读 `track/index.json`。
  - **环状视图**：新增 `/tools/vgv/circular/?acc=...`，从同一 track JSON 画
    环状基因组 + 正负链 CDS 弧 + 刻度，点击弧显示坐标/属性；VGV 线性页与
    选择页均加了 Circular 入口。
  - **多序列/系统树模块恢复**：`/tools/vgv/mul/` 用 VGV 原 `alnTrack`
    （守恒度/多样性轨道）+ Phylotree；`/tools/vgv/select_sequences/` 列出
    预计算任务；`tools/vgv_msa_export.py` 把 MAFFT 比对 + FastTree Newick
    转成 VGV `seq.json`。已生成 Begomovirus DNA-A（2,895 bp）与 Potyvirus
    （11,552 bp）两个 6 序列任务。树放在 iframe 中隔离 d3 v3（Phylotree）
    与 d3 v5（VGV 浏览器），避免全局 d3 冲突。
  - 首屏继续用 `.gz` 预压缩；VGV 页面新增循环/多序列入口后仍无 404。
- 许可：MUSCLE（GPL-3.0）与 FastTree（GPL-2.0-or-later）均附完整许可文本、
  `NOTICE.md` 与对应源码（FastTree 源码包在 `docs/tools/analyze/src/`）。
- 接线：`site-nav.js` v4.25（Analysis Tools）、`plant-virus.conf` 新增
  `/tools/analyze/`（wasm MIME + gzip + 缓存）、`docs/README.md` 路由表。

**实测 / 校验**
- 15 × 1,200：wasmtime **5.4 ms**，pwasm 13,867 ms（约 2570×）；S=301、π=0.108437、
  θw=92.570884、Tajima's D=1.7998、Hd=1.0、k=130.1238，与 MMPV 完全一致；
  Ka/Ks dN=0.1148、dS=0.1280、ω=0.8968，与 MMPV `compute_ka_ks` 一致。
- 32 × 16,078：wasmtime **200.3 ms**；浏览器端到端 **0.56 s**；S=1631、π=0.01582、
  θw=404.991482、D=-1.4042，与 MMPV 完全一致。
- 浏览器（headless Chrome）：identity 热图、RSCU 表、NJ 树 SVG、RTT R²=0.6183、
  Fitch 迁移矩阵均正常渲染，无 console error。

**边界**
- 输入必须已比对；仅核酸；Ka/Ks 要求单读框 CDS；NJ/RTT/Fitch 是浏览器内快速预览，
  不等同于 ML/BEAST 推断。
- 出版级 IQ-TREE / BEAST / TreeTime / RDP5 仍在服务器端；MAFFT WASM（未比对输入）
  与 Fst/AMOVA 分组分析尚未接入。

## [2026-12-01] — WASM 分析内核：比较基因组 + 序列层进化动力学（wasmtime-py / pwasm 实测）

**需求**
- 评估能否把 `D:\桌面\植物病毒分析平台` 的「比较基因组」与「进化动力学」分析吸收到
  本站，并验证 `wasmtime-py`（原生 Wasmtime 的 Python 绑定）与 `pwasm`（纯 Python
  WASM 解释器）两条运行路径。

**结论**
- WASM 能吸收的是**纯数值内核**，不是整个平台。TreeTime / BSP / MJRM / phylogeo /
  BEAST / MAFFT / IQ-TREE 依赖 Python 迭代优化、外部二进制或 R，保持原生；
  浏览器端如需复用现成 Python 代码，Pyodide 比 Rust 重写便宜。
- `wasmtime-py` 适合做平台后端的 WASM 插件宿主（沙箱、跨平台、单二进制）；
  `pwasm` 纯 Python、无 SIMD，实测慢约 1400×，只适合小数据/零 C 扩展环境。

**实现**
- 新增 `tools/wasm_kernels/`：Rust → `wasm32-wasip1` 内核（118,787 B），无第三方 crate。
  - 比较基因组：成对 identity 矩阵（SDT 口径）、GC/GC3、Ts/Tv、二核苷酸 odds、64 密码子计数。
  - 序列层进化动力学：S、π、Watterson θw、Tajima's D、mismatch histogram。
  - `run_kernels.py`：同一 `.wasm` 分别用 wasmtime-py 与 pwasm 执行。
  - `README.md`：口径、构建、实测、可吸收/不可吸收清单、浏览器端 ABI 说明。

**实测**
- 15 seq × 1,200 nt：wasmtime **1.6 ms**；pwasm **2,249 ms**（约 1400×）。
- 32 seq × 16,078 nt：wasmtime **31.1 ms**；纯 Python identity+diversity **0.588 s**（约 19×）。
- 数值校验：identity mean/min 89.16/80.67、S=301、π=0.108437、Tajima's D=1.7998，
  与平台 `seq_identity.count_matches` 及独立公式完全一致。

**未做**
- 未改 `D:\桌面\植物病毒分析平台`（只读取其模块与样例做口径核对）。
- 未构建 `wasm32-unknown-unknown` 浏览器版；未把内核接到 `/tools/` 页面。

## [2026-12-01] — 浏览器本地分析工作台（HyPhy 3 WALRUS WASM 静态挂载）

**需求**
- 重组分析与进化树此前只能走服务器：`rdp_analysis/rdp_app.py`（MAFFT → trimAl →
  RDP5CL/Wine 或 3SEQ + IQ-TREE 分区校验）在 `/rdp/` 反代，但该 location 自
  2026-09-17 起在 nginx 里整段注释（线上不可用）；`/phylo/` 只展示预计算树。
- 目标：把「树 + 重组筛查」搬到浏览器本地执行，零服务器 CPU、序列不上传，
  未发表序列也能算。

**实现**
- 新增 `docs/tools/walrus/`：HyPhy 3 WALRUS 的本地 WASM 镜像（MIT）。
  - `app/hyphy3_walrus.wasm` 2.96 MB + glue 85 KB + `worker.js`；
    上游 `veg/hyphy-3@main:web/`，文件 SHA-256 与改动说明见 `NOTICE.md`。
  - 唯一本地改动：移除 Google Fonts 三条外链（大陆不可达），其余字节与上游一致。
  - 入口页 `docs/tools/walrus/index.html`：中英双语说明 + 适用范围（**仅单 CDS**）
    + 实测数据 + 启动按钮。
- `docs/lib/site-nav.js` v4.24：Analysis Tools 组新增
  `Browser Workbench (WASM)|浏览器本地分析` → `/tools/walrus/`。
- `plant-virus.conf`：`.wasm` 显式 `application/wasm`；`gzip_types` 增加
  `application/wasm`（2.9 MB → 约 1 MB）；`/tools/walrus/app/` 1 h 缓存、
  wasm 30 d immutable、入口 HTML no-cache。
- `docs/README.md` 路由表补 `/tools/walrus/` 一行。

**实测（headless Chrome，单线程，无 GPU）**
- 12 条双生病毒 CP CDS（276 codons）：Stage 0+1+2 共 18.1 s，JS heap 5 MB，
  检出 3 个 recombination bridge；同一输入在本地挂载与临时目录两次运行结果一致。
- 12 条双生病毒 DNA-A 全长基因组：Stage 0 读框门 12/12 拒绝（多 ORF），
  即 WALRUS 不能替代全基因组 RDP5 —— 已在入口页显著标注。

**未做**
- 未部署到 39.106.101.94（本地改动，待发布）；未恢复 `/rdp/` 反代。
- 未引入 VHIRPrimerLab（GPL-3.0，引物设计）与 SeqNexus（AGPL-3.0，编辑器）；
  两者都不含系统发育/重组分析，许可也会给站点带来源码开放义务。

## [2026-11-29] — 双模式上线：用户模式 / 开发者模式（任务中心管理收进开发者视图）

**需求**
- 同一套站点需要两种身份视图：普通用户只看公开数据与公开工具；开发者切到开发者模式后，
  才出现任务中心管理、服务健康、内部审计入口等。重点是「工具」区块与任务中心管理。

**实现**
- 新增 `docs/lib/mode.js`（v1.0）——全站模式控制器：
  - 模式来源优先级：`?mode=dev|user` > `localStorage.pvdb_mode` > 默认 `user`；
    URL 参数会写回 localStorage 并从地址栏移除（可分享深链）。
  - 顶栏注入 `USER / DEV` 胶囊；`Ctrl/Cmd + Shift + D` 切换；切换后派发
    `pvdb:modechange` 事件，页面无需刷新即可响应。
  - 页面标记约定：`.dev-only` 仅开发者模式显示，`.user-only` 仅用户模式显示。
    CSS 用 `html:not([data-pvdb-mode="dev"]) .dev-only{display:none!important}` 兜底——
    脚本未加载或 JS 失败时，内部入口也不会漏出。
  - Admin token 只存 `sessionStorage`，通过 `X-PVDB-Admin` 发送；不写 cookie/localStorage。
- `docs/lib/site-nav.js`（v4.23）：
  - 同步执行期先落 `html[data-pvdb-mode]`，避免开发者分组闪现；
  - 新增 Developer 分组（`/dev/`、任务中心、服务健康、API 目录、覆盖审计、数字口径），
    整组带 `.dev-only`，用户模式隐藏；
  - 自动加载 `/lib/mode.js`，导航右侧注入模式胶囊。
- 新增 `docs/dev/index.html`——开发者控制台：
  - 服务健康：静态站 / API 网关 / Virus-Identify 任务服务 / Docking API，
    浏览器侧 8 s 超时探测，显示延迟与失败原因；
  - 任务中心：当前任务、排队、近 1 小时历史；可加载全量档案、取消排队任务、
    清空历史、查看单任务详情；写操作自动带 admin token；
  - 用户模式显示门禁页，且不发起任何探测请求。
- `docs/index.html`：
  - 顶栏加入模式胶囊（复用 `#pvdb-lang-slot` 前的插入位）；
  - Analysis Tools 之后新增开发者专属分区（6 张卡），用户模式整段隐藏。
- `9.metabuli/metabuli_page.html`：
  - Tasks 标签改为 `.dev-only`；`?tab=tasks` 深链在用户模式自动回落到分类页；
  - 任务中心增加管理工具条（Refresh / Full history / Clear history）、
    admin token 输入、逐任务 Detail 与排队任务 Cancel；切回用户模式自动退出任务中心。
- `9.metabuli/metabuli_api.py`：
  - 新增 `_admin_gate()`：服务端必须配置 `PVDB_ADMIN_TOKEN`，请求头带
    `X-PVDB-Admin`（或 `Authorization: Bearer`）；未配置时管理端点一律 403，
    不做“本机放行”（经 nginx 反代后 remote_addr 全是 127.0.0.1）。
  - `/metabuli/tasks` 支持 `?scope=all&limit=N`（全量档案，需 admin）；
  - 新增 `POST /metabuli/tasks/<id>/cancel`（仅取消串行队列中尚未启动的任务；
    运行中的 subprocess 不支持安全强杀，返回 409，避免假“已取消”）；
  - 新增 `POST /metabuli/tasks/clear`（先同目录打 `.bak` 时间戳副本，再原子截断，
    并写一条 `history_cleared` 审计记录）；
  - 新增 `GET /metabuli/tasks/<id>/detail`（内存摘要 + 输出文件存在性/大小 + 最近事件）；
  - 历史文件追加/清空加 `HISTORY_LOCK`，worker 启动前检查 `canceled` 标记并跳过。
- `9.metabuli/metabuli-api.service`：`EnvironmentFile=-/etc/plant_virus-db/admin.env`，
  token 放 root-only env 文件，避免写进 unit。
- `plant-virus.conf`：`/lib/site-nav.js` 与 `/lib/mode.js` 单独 no-cache；
  8000+ 静态页仍引用 `site-nav.js?v=10`，无需批量改版本号即可即时生效。
- `docs/i18n.js`：`setLang()` 增加 `pvdb:langchange` 事件，模式胶囊等自绘控件跟随语言切换。

**验证（headless Chromium + Flask test client）**
- 首页 `?mode=user`：`devSection` computed display = `none`；点顶栏胶囊后
  `data-pvdb-mode=dev`、`devSection` display = `flex`、localStorage 写回 `dev`。
- 站内页 `/help/`：用户模式 Developer 分组 display = `none`；开发者模式 display = `block`。
- `/dev/`：用户模式 gate = `block`、app = `none`，且不发起服务探测；
  开发者模式 gate = `none`、app = `block`，健康探测按预期执行。
- `/metabuli/?tab=tasks`：用户模式 Tasks 标签隐藏、深链回落到分类页、不拉取任务；
  开发者模式 Tasks 标签与任务卡可见，队列行有 Cancel，点击后确实发出
  `POST /metabuli/tasks/q456/cancel`。
- Flask test client：`scope=all` 无 token → 401、错 token → 401、正确 token → 200；
  取消排队任务 → 200 且状态变 `canceled`；重复取消幂等；取消运行中任务 → 409；
  清空历史 → 200 并返回备份路径；未知任务 detail → 404。

**部署**
1. 覆盖 `docs/lib/mode.js`、`docs/lib/site-nav.js`、`docs/i18n.js`、`docs/dev/index.html`、
   `docs/index.html`、`9.metabuli/metabuli_page.html`、`9.metabuli/metabuli_api.py`、
   `9.metabuli/metabuli-api.service`、`plant-virus.conf`。
2. 服务器写 root-only token 文件：
   `install -d -m 700 /etc/plant_virus-db && printf 'PVDB_ADMIN_TOKEN=%s\n' "$(openssl rand -hex 24)" > /etc/plant_virus-db/admin.env && chmod 600 /etc/plant_virus-db/admin.env`
3. `systemctl daemon-reload && systemctl restart metabuli-api`。
4. `nginx -t && systemctl reload nginx`。
5. 打开 `https://<host>/?mode=dev` → Developer 分组 → Dev Console → 粘贴 token → 任务中心管理。

## [2026-12-01] — ScanFold 进导航+卡片；蛋白特征轨道移到 /reference/protein/tracks；/features/ 收成纯 RNA

**需求**
- `/scanfold/` 放到工具栏并加首页卡片。
- ViralMap 蛋白特征轨道不该和 RNA 放一起，应归 `/reference/protein/`。
- `/features/` 内容重新调整。

**改动 A — ScanFold 入口**
- `docs/lib/site-nav.js`：Analysis Tools 组新增 `ScanFold RNA Structure → /scanfold/`（Docking 之后）。
- `docs/index.html`：Analysis Tools 卡片区新增 ScanFold 卡（Docking 之后）。
- `docs/scanfold/index.html`：原本是裸页面（没有全站导航，进去出不来）—— 补 `<script src="/lib/site-nav.js?v=9">`、
  `/i18n.js`，并在绿色 header 里加「← RNA 二级结构层 · /features/」返回链接。

**改动 B — 蛋白特征轨道搬家**
- 新增 `docs/lib/protein-tracks.js`：把原来写在 `/features/` 里的轨道渲染器（lane 排布 + 双层轨道 + 缩放）抽成独立文件。
- 新增 `24.orf_annotation/templates/reference_tracks.html` + 路由 `@app.route("/tracks")`
  → 线上地址 **`/reference/protein/tracks`**（orfann.service，端口 8160，nginx 前缀 /reference/protein/）。
  页面：3 个试点蛋白切换 + 双层轨道图（UniProt 参考层 / ViralMap 预测层）+ ViralMap 库级分布。
- `_ref_proteins_panel.html`：在「参考库 · 22,110 条蛋白」标题下加按钮
  「残基特征轨道 · Residue feature tracks →」。
- 数据修一处误导：`vmap_library_stats.json` 的 `proteins_by_class` 只有 6 个类
  （dr/sp/tm/ng/db/fr），`ch/cy/ex/cc` 缺键，原代码 `|| 0` 会显示「38,706 处 / 0 蛋白」，
  读起来像"没有蛋白有该特征"。改为缺键时只显示「N 处」。

**改动 C — /features/ 收成纯 RNA**
- 删掉 `panel-protein`、protein tab、`renderProtein`/`renderTrack`、`COLORS`/`TYPE_ZH`、
  `sequence_features.json` 与 `vmap_library_stats.json` 的加载（页面少拉 2 个请求）。
- 标题 `RNA Structure & Sequence Features` → **`RNA Secondary Structure` / `RNA 二级结构`**；
  描述、intro 段落、`<meta description>` 同步去掉蛋白相关表述。
- 保留：检索框（俗名/ICTV/accession）、逐病毒出图、记录浏览、库级统计，共 2 个 tab。

**验证（线上 headless）**
- `/reference/protein/tracks`：3 chips、轨道 SVG 37 个 rect、10 条 ViralMap 条形、1 个缩放条、无 4xx。
- `/reference/protein/`：出现 tracks 按钮；`/reference/...` 其余路由照常 200。
- `/features/`：tab = 记录浏览 / 库级统计，h1 = `RNA Secondary Structure`，页面内无 ViralMap 字样。
- `/`：卡片序列含 `/scanfold/`（Analysis Tools，Docking 之后）；`/features/`、`/serratus/` 均在列。
- `/scanfold/`：`#pvdb-nav` 存在、无横向溢出、返回链接存在。
- md5 全部本地=线上：features `ded6a260…`、protein-tracks `0340516e…`、site-nav `e613537c…`、
  index `45b64a1c…`、app.py `c3fbf4aa…`、reference_tracks `a81eeaba…`、panel `16d17ecd…`、scanfold `85f0d868…`。
- `orfann.service` 重启后 `is-active = active`（Jinja 模板有缓存，必须重启）。
- 留底：`/opt/backups/split_backup_20261201_*.tgz`、`/opt/backups/scanfold_index_prev_*.html`。

## [2026-12-01] — 参考库 subnav 五处漏改补全（Features & RNA 只在首页有）

**需求**
- 用户点 `/reference/segmented.html` 发现 subnav 里没有 `Features & RNA`，而 `/reference/` 首页有。

**根因**
- 这个 subnav **不是共享组件，是复制粘贴的 6 份**：
  `docs/reference_index.html`、`docs/segmented.html`、`docs/nonsegmented.html`、
  `docs/submit.html`、`docs/download.html`，再加上
  `24.orf_annotation/templates/_ref_subnav.html`（`/reference/protein/` 由 orfann.service
  gunicorn 渲染，模板复用同一套外观）。
- 2026-11-30 只改了 `reference_index.html` 一份，另外 5 份照旧 → 只有首页能看到入口。

**改动**
- 6 份全部插入同一行（位置一致：Non-Segmented 之后、Proteins 之前）：
  `<a href="/features/" data-i18n="Features &amp; RNA|序列特征与 RNA">Features &amp; RNA</a>`
- `orfann.service` 重启（Jinja 模板有缓存，不重启不生效）。
- `genes/*` 的 `pvdb-subnav` 是另一套（NLR/sRNA/UPS/miRNA），未动。

**验证**
- 线上 6 个 URL 抓 `<nav class="pvdb-subnav">` 解析，全部为
  `Dashboard | Segmented | Non-Segmented | Features & RNA | Proteins | Structures | Submit | Download`：
  `/reference/`、`/reference/segmented.html`、`/reference/nonsegmented.html`、
  `/reference/protein/`、`/reference/submit.html`、`/reference/download.html`
- subnav 单行 42px，`scrollWidth == clientWidth == 1440`（不溢出；segmented 页的横向滚动来自数据表格，与导航无关）。
- md5 五个静态页 + 模板，本地 = 线上（`segmented fc66b17c…`、`nonsegmented ab7050a1…`、
  `submit 741b1c95…`、`download 00f4fe04…`、`_ref_subnav 7bd0e8c7…`）。
- 留底：`/opt/backups/refnav_backup_20261201_*.tgz`。

## [2026-12-01] — 首页卡片：Serratus 恢复、Virus Profile 挪进 Disease & Resistance

**需求**
- 用户看首页：`Serratus`卡没了；`Virus Profile` 卡“没动”。

**改动**（`docs/index.html`，只动卡片位置，内容一字未改）
- **恢复 Serratus Discovery 卡** —— 用 2026-11-30 部署前备份里的原文（1,196 B 一整行），
  放回 `Data Resources` 的**最后一位**（SRA STAT 之后，就是它原来的位置；
  之前我在卡片说明里写的“第 3 位”是错的，已更正）。
- **Virus Profile 卡从 `Data Resources` 移到 `Disease & Resistance` 第一位** ——
  与 2026-11-30 把 `/viruspage/` 加进 Disease & Resistance 菜单保持一致；
  之前只改了导航、卡片还留在 Data Resources，两处口径不一致。

**现在的顺序**
```
Data Resources        : Reference DB → Sequence Features & RNA → Protein Structure → Primer Database
                        → Virus Phylogeny → Families & Genera → SRA STAT → Serratus Discovery
Disease & Resistance  : Virus Profile → Quarantine & Outbreak → Diseases & Symptoms
                        → Symptom Differential → Control & Detection → Resistance Genes & Chem
                        → Symptom Photos → Virus–Vector–Host Relations
```

**验证**
- 本地 + 线上 headless 均读取 `section.blk` 的实际卡片 href 序列，与上面一致；无 JS 错误。
- md5 `docs/index.html` = `994e2670afd79fbb269f6049f7dca03b`（本地 = 线上）。
- 留底：`/opt/backups/index_prev_20261201_*.html`。

## [2026-11-30] — 导航收口：/viruspage/ 进 Disease & Resistance；首页补 Sequence Features & RNA 卡；参考库 subnav 前移

**需求**
- `/viruspage/` 在任何菜单里都没有入口。
- 首页卡片区没有 features 卡片（`grep -c "/features/" docs/index.html` = 0），
  要求放在“参考蛋白/蛋白结构”那张卡前面。

**改动**
- `docs/lib/site-nav.js`：Disease & Resistance 组新增第一项
  `Virus Profiles → /viruspage/`（病毒全档是以病毒为实体的入口，组内其余条目都是它的横切视图）。
- `docs/reference_index.html`：subnav 里 `Features & RNA` 从 Proteins **之后**移到**之前**，
  现序 Dashboard / Segmented / Non-Segmented / **Features & RNA** / Proteins / Structures / Submit / Download。
- `docs/index.html`：Data Resources 卡片区新增 `Sequence Features & RNA → /features/`，
  位置在 Reference DB 之后、Protein Structure 之前（首页卡片序：Virus Profile → Reference DB →
  **Sequence Features & RNA** → Protein Structure → Primer Database …），
  副标题 “8,787 records · 84,984 BPfold windows”，带 en/zh 双份 i18n。

**首页按最新版整体部署（同日 21:5x 更新）**
- 第一版走的是「线上现版本 + 只插这张卡」的保守补丁，避免替双模式改动上线。用户确认“按最新的来写”后
  改为**整份部署本地 `docs/index.html` + 新增 `docs/lib/mode.js`**（此前线上 404）。
- 因此线上首页相对上一版的实际变化共 4 处：① 新增 `.dev-only` / `.user-only` 双模式 CSS；
  ② 新增 `<script src="/lib/mode.js?v=1">`；③ 新增 Developer 分区（6 卡，用户模式隐藏）；
  ④ **移除 Serratus Discovery 卡**（`/serratus/` 仍 200 可访问，只是首页不再有入口 —— 如需恢复加回一行即可）。
- 双模式行为：`?mode=dev` 写入 localStorage 后从地址栏移除；`Ctrl/Cmd+Shift+D` 切换；
  默认 user 时 `html[data-pvdb-mode="user"]`，`#devSection` 计算样式 display:none。

**验证**
- 线上首页 `a.card-hit` 序列：`/viruspage/ → /reference/ → /features/ → /structures3d/ → …`，无 JS 错误。
- 线上 Disease & Resistance 首项 = `Virus Profiles → /viruspage/`（features 页与首页均生效）。
- 线上 `/reference/` subnav = Dashboard, Segmented, Non-Segmented, **Features & RNA**, Proteins, Structures, Submit, Download。
- 双模式实测（headless）：默认 `data-pvdb-mode=user`、`#devSection` 不可见、无 `?mode=` 残留；
  `?mode=dev` → `data-pvdb-mode=dev`、Developer 分区 6 卡可见、地址栏回落到 `/`；`/lib/mode.js` 200，无 4xx。
- md5：`site-nav.js` ad8d0333…、`reference_index.html` 0ce1a235…、`index.html` 583879ff…、`lib/mode.js` 116bf869…，
  本地 = 线上。
- 留底：`/opt/backups/nav_reference_backup_20261130_205039.tgz`、`/opt/backups/home_mode_backup_*.tgz`、
  `/opt/backups/index_prev_20261130_210336.html`。

## [2026-11-30] — 参考库落地页补上 Features & RNA 入口（并顺带上线 11-26 实体深链）

**需求**
- 用户问“features 上线了吗、要不要放到 /reference/ 或 /reference/protein/ 同级”。
  查下来线上 `/features/` 是好的，问题是 `/reference/` 落地页的 subnav 只有
  Dashboard / Segmented / Non-Segmented / Proteins / Structures / Submit / Download，
  **完全没提 Sequence Features & RNA** —— 从参考库进来的人找不到。

**结论（写下来免得下次再问）**
- `/features/` 保持 canonical。`/reference/` 在 nginx 里是
  `alias /opt/.../docs/` + `index reference_index.html`，**等于整站镜像**：
  `/reference/features/`、`/reference/photos.html`、`/reference/viruspage/app.js`
  实测全部 200 且能正常渲染。它只是同一份文件的第二个 URL，不该当 canonical
  （重复收录，且要改病毒页 3 处链接 + site-nav + sitemap）。
- `/reference/protein/` 是 **Flask 服务**（反代 127.0.0.1:8160，24.orf_annotation），
  不是目录，静态页放不进去；要“同级”只能另起 `/reference/<name>/` 前缀。

**改动**
- `docs/reference_index.html`：subnav 在 Proteins 与 Structures 之间加
  `<a href="/features/">Features & RNA</a>`（带 i18n key，8 项不换行，subnav 高 42px）。
- 同一文件里 11-26 的「实体深链」改动（`/reference/?q=病毒名` 按 Category 多数票
  `location.replace` 到分段/非分段浏览器并带 q）此前只在仓库 HEAD、线上没有，
  这次整份部署一并联带上线。

**验证**
- 部署：`docs/reference_index.html` md5 `33d0c2070b9f8985c248bdbbc8ea1350` 本地=线上；
  旧版留底 `/opt/backups/reference_index_prev_20261130_180251.html`。
- 线上点击 `Features & RNA` → `/features/`，h1 = RNA Structure & Sequence Features。
- 线上 `/reference/?q=Tomato ringspot virus` → `/reference/segmented.html?q=...`（ToRSV 为分段，判对）。
- 无 JS 错误；11 个月增量卡片正常渲染（125,533 条 / 620,835 扫描）。

## [2026-11-29] — /features/ 重做：按病毒出图、弧形图不再被裁、全部图可缩放；病毒页 RNA 模块同步

**需求**
- 用户反馈：`/features/?q=Tomato ringspot virus` 结果很乱、很多图显示不完整、没有缩放互动；
  病毒页 RNA 卡展开后只有 4 个数字，没有任何图。

**根因（三条，彼此独立）**
1. **名字解析只走一个字段**。旧页只在 `rna_2d_structures.json`（2,147 条全长记录）里按
   `species` 字符串匹配，而那两本数据的 species 是 ICTV 学名（`Nepovirus lycopersici`），
   `?q=` 传进来的是俗名。ToRSV 的 NC_003840.1 / NC_003839.2 其实有记录（5′/3′ 末端窗口），
   但一条也搜不到，页面继续显示与检索无关的蛋白轨道 + 10 个试点窗口 → 看起来“混乱”。
2. **弧形图几何是错的**。半径取 `span/2` 像素，200 nt 窗口画布宽 1,096 px ⇒ 跨全长的一对
   半径 ≈548 px，而 viewBox 高度只有 240 px ⇒ 所有长程配对冲出上边界被裁掉（截图里的
   “半圆切在顶边”）。
3. **6 张卡平铺**（ViralMap 柱状、蛋白轨道、单记录 2D、10 个试点窗口、全库统计），
   `?q=` 只影响第 4 张卡，其余照常渲染 —— 检索词与页面内容无关。

**改动**
- 新增 `tools/build_rna_figure_index.py` → 三个 Web 侧索引：
  `rna_record_index.json`（8,787 条：俗名 + ICTV 名 + 节段 + MFE 5′/3′ + BPfold/structRFM 统计，
  也是页面唯一的检索入口）、`rna_full_dbn.json`（2,147 条全长点括号）、
  `rna_window_dbn.json`（6,640 条记录的 5′/3′ 末端点括号）。
  名字交叉表来自 `docs/data/Plant_Virus_Ref.Info.tsv`（8,787 行，1:1 覆盖）。
- 新增 `docs/lib/rna-figure.js`：唯一的弧图/深度图实现。弧高 = `8+(maxH-8)·√(span/L)`，
  单调 ⇒ 嵌套弧不交叉；viewBox 高度 = `padTop+maxH+axisH`，**按构造不可能越界**。
  `docs/viruspage/` 与 `/features/` 共用，两个页面不会再各写一套而漂移。
- 新增 `docs/lib/svg-zoom.js`：无依赖 viewBox 级缩放（滚轮对准光标、拖拽平移、双击复位、
  ±/⤾ 按钮、双指捏合），文字在任意倍率都清晰；预渲染 RNAplot/VARNA 图改为内联 SVG
  再缩放（并剥离 SVG 内嵌 `<script>`——它们插入时会执行并与页面全局冲突）。
- 重写 `docs/features/index.html`：顶部一个检索框（匹配俗名 / ICTV 学名 / accession，片段即可）
  → 结果区按类群出图；下面是三个 tab（记录浏览 / 蛋白特征 / 库级统计），一次只显示一块。
  找不到记录时明确区分“库内没有这个病毒”与“这个病毒没有 RNA 层记录”，并给出出口，
  不再用无关内容填充。
- `docs/viruspage/app.js`：`rnaArcSvg`/`rnaMountainSvg` 改为调用 `RNAFigure`；末段窗口记录
  展开时惰性拉 `/data/rna_window_dbn.json` 画出真实的 5′/3′ 弧图（原来是 4 个数字 + 一句
  “>1,500 nt 所以没有图”）；展开标题按有无 dbn 分别写，不再承诺不存在的图。
- `docs/data/rna_2d_rnaplot_index.json`：剔除 58 个指向不存在文件的条目（296 → 238），
  页面 2D 图增加 RNAplot → VARNA 的降级链。

**验证（headless Chromium，本地 127.0.0.1:8777）**
- `?q=Tomato ringspot virus` → 2 条记录、4 张弧图，`clipped=0`；`?q=Pospiviroid` 13 张图 `clipped=0`。
- `?acc=NC_002030.1` 缩放进位：`viewBox 0 0 1160 396 → 353.4 120.7 453.1 154.7`（2 次 +）。
- 弧图几何单测（len 92/200/361/500/900/1500 × 4 种配对数）：最小弧顶 = 34 = padTop，恒 ≥ 0。
- 390 / 820 / 1440 px 三档无横向溢出；`中文` 切换对 h1 / 副标题 / 搜索框 placeholder 生效。
- 病毒页 `sequence.html?v=nepovirus-lycopersici` 展开 RNA 卡：2 张弧图、2 个缩放条、`clipped=0`。

**注意**
- 线上 `/data/virus_rna/` 的 JSON 数量多于本仓库（本地只有 4 个，线上含 `nepovirus-lycopersici.json` 等），
  部署必须走 `scripts/deploy_site.sh <manifest>` 逐文件覆盖，**不要整目录同步**。

## [2026-11-29] — 症状图片深链不再停在 Gallery 仪表盘（默认看板 → 直接开图库）

**需求**
- 用户反馈：从病害表 / 抽屉 / 关系页点症状缩略图，落到 `/photos/` 的
  **Dashboard**，还要再点一次 Browse Gallery 才看到照片；同类入口很多。

**改动**
- `docs/photos.html`：新增 `galleryIntent()` —— URL 只要带
  `virus|disease|symptom|q|host|sym|part|vr` 任一参数就直接 `showTab('gal')`；
  显式 `?tab=dash|gal|sub` 优先（`?tab=table` 仍按原逻辑跳 /diseases/?view=records）。
  tab 按钮改走 `showTabUrl()`，把当前视图写进 `tab` 参数；侧栏筛选 chip、搜索框
  也会把视图切到图库（筛选只作用于图库，从仪表盘点筛选不再是“按了没反应”）。
- `?host=` 兼容：侧栏宿主只列 top 30，关系页有 900+ 宿主；没有对应 chip 时退回
  搜索框（与 11-24 的旧深链行为一致），避免链接退化成“未筛选”。
- 图库空结果加提示：`0 张` 时说明图库共 3,076 张实拍、该病毒/病害可能暂无照片，并提示清除上下文。
- `/diseases/` 左栏 “Symptom photos →” 改指 `/photos/?tab=gal`（标签承诺的是照片，不是看板）。
- 覆盖的入口：病害表 Photos 列、抽屉 “Symptom photos” 卡与症状 chip、dossier 症状 chip、
  检疫页 `?q=` 三处 “View all photos”、关系页 `/photos/?host=`（数百页）、
  首页/云图 `?q=` chip、防控页 `?virus=`。
- 实测（headless）：`/photos/` → Dashboard；`?tab=gal` → 图库 3,076 张；
  `?virus=Tomato brown rugose fruit virus` → 图库 161 张；
  `?host=Aa` → 图库 20 张；`?disease=PVDB-D00031&symptom=symptom_mosaic` →
  图库 + 0 张空态提示。

## [2026-11-29] — 四页共享筛选：防控页认病害上下文、各页筛选写 URL、视图条加病毒检索

**需求**
- 确认四个视图（病害 / 症状图片 / 检疫疫情 / 防控检测）的左侧筛选本就不是同一套，
  共享的只有 URL 上的实体上下文（?disease / ?virus / ?symptom）；修掉其中两处缺口，
  并加一个跨页可用的病毒检索入口。

**改动**
- **防控页（/control/）此前只认 ?virus，?disease 被忽略**：改用
  `DiseaseLens.contextInfo().keys` 同时支持病害 / 病毒上下文，策略卡与检测清单都按
  上下文过滤，计数栏显示“已按上下文…筛选”。实测 `?disease=PVDB-D00031` →
  3/12 策略、检测 1 种；`?virus=Tomato spotted wilt virus` → 10/12、1 种。
- **四页筛选写 URL**（各自参数，默认值不写）：
  `/diseases/` q·source·family·grade·review·range·sort·dir·cf_<列>；
  `/photos/` q·host·sym·part·vr（多值 `|` 分隔，chip 加 data-k 供恢复）；
  `/alerts/` 原已实现（本次只回归确认）；`/control/` q·sort·ev·dq·df。
  同时修掉 /control/ 切到检测视图时 `replaceState` 只写 `#detection`、丢掉 query 的问题。
- **视图条新增共享病毒检索**（`docs/lib/disease-lens.js`）：输入病毒名写入 `?virus=`，
  四个页面自动跟随；补全名按需加载 `plant_virus_names.json`（4,966 条，首次聚焦才取）；
  写入时清掉各页关键词 `q`，避免两套条件叠加成 0 结果；`dossier.html` 不显示该框。
  五个引用页 `?v=1` → `?v=2`。
- **顺带修一个真实缺口**：`/diseases/` 的表 11-26 改成“一行一病毒”后，
  `?virus=` / `?disease=` / `?symptom=` 只作用于旧病害行，病毒行完全不受影响。
  本次在 `buildItems()` 里补 `ctxMatchRow()`（病毒名按 canonName 比对 VKEYMAP /
  上下文键，症状按 symptomTokens 匹配 symMap）：实测 `?virus=TSWV` → 1 行、
  `?disease=PVDB-D00031` → 1 行、`?symptom=symptom_mosaic` → 3,221 行。

## [2026-11-29] — /diseases/ 表格：修复表头、加宽、列排序/筛选、症状照片列

**需求**
- 线上 `https://plantvirusdb.top/diseases/` 页面太窄、表头整行丢失、无法按列排序/筛选；
  病毒行需要补充症状图片入口。

**改动**
- **表头根因**：`docs/diseases/index.html` 里 `<thead>` 被写成
  `<th scope="col"ead id="rowsHead">`，浏览器把动态写入的表头行当作单元格文本，
  页面因此出现一行 `VirusDiseaseHostSymptomsTissueLiterature`；改为正常的
  `<thead id="rowsHead">`。顺带修掉 LIT 句级证据面板里同样的 `<th scope="col"ead>`。
- **加宽**：`docs/lib/design-tokens.css` 在 ≥1441px 把 `.mshell` 收到 1440px；本页用
  `main.mshell{max-width:none}` 定向跳出（不动其他模块）。1920 宽实测主区
  1120 → 1591px，表格无横向溢出；≤920px 仍走原「筛选」浮动层。
- **排序 / 筛选**：表头只构建一次（列名点击排序，↑/↓ 指示），每列下方带行内筛选
  （Virus/Disease/Host/Symptoms/Tissue 为文本，Photos/Literature 为下拉），与左栏
  Family / Grade / Review / Source 叠加；Reset 一并清空。实测 symptoms=mosaic
  3,221、tissue=root 369、disease=tomato 239、有文献证据 255。
- **症状照片列**：新增 `tools/build_photo_index.py`，从 `unified_gallery.json` +
  `photos_virus_meta.json` 生成 `docs/data/photo_index.json`（含 `.gz`）：
  3,076 张照片 → 1,544 个名称别名键（ICTV 种名补 common/NCBI 异名），
  202 KB（gzip 35 KB）。表格 Photos 列显示缩略图 + 张数，点击跳
  `/photos/?virus=`；无图显示 —。当前 633 / 5,213 行有图（图库覆盖所限），
  Photos 列可直接筛出这些行；CSV 导出同步新增 Photos 列。
- **验证**：headless Chrome 实测列筛选 / 排序 / Reset / 920px 断点；
  发布后 `/data/photo_index.json` 200（gzip 35,419 B）、两张样例缩略图 200。

## [2026-11-29] — Explorer Quick view 回归序列信息 + 基因组图接 gbdraw 离线 SVG

**需求**
- Quick view 自 10-03 生产同步混入 overview/TOC/coverage/symptoms/quarantine/outbreak/
  submitters 等疾病/检疫卡片后，序列信息被埋掉；本次回归 ref 序列信息展示。
- 基因组图由 plotly 现画换成 41.genome_maps 的 gbdraw 离线 SVG（11-27 整理的规则：
  拓扑按 LOCUS 圈/线不混、节段各一张、多节段 panel 合图）。

**改动**
- `3.virus_explorer/app.py` `_build_profile_uncached`：摘除 overview/TOC/description/
  Data Coverage/symptom/disease layers/evidence/quarantine/outbreak/submission sources/
  litmin 共 11 类非序列卡片；资源链接 15→4（+引物）；tab 说明改为
  Reference-sequence quick view。
- 基因组图 gbdraw 优先：新增 `_genome_maps_lookup()`（首次调用懒加载
  docs/data/genome_maps/index.json：4,726 物种 slug 键 + 9,530 归一化名键，O(1)），
  canon（Species_ICTV）优先、NCBI 名兜底；命中渲染 /data/genome_maps/svg/ 下
  genome.svg / panel.svg（html.Img + 每节段 accession·长度·CDS·拓扑 chip + 徽章 +
  open SVG 链接）；未命中回落原 plotly 现画。
- 覆盖率（Plant_Virus_Ref.Info.tsv 全量核对）：Species_ICTV 命中 88.1%、
  canon+NCBI 组合 88.9%（有 .gb 注释的 4,726 物种内 98.4%）；未命中走 plotly 回落。
- 验证：py_compile 通过；本机真实 import app（全量数据加载）+
  build_profile 实测 PSTVd（环形 genome.svg）与 CMV（3 节段 panel.svg）渲染产物。

## [2026-11-29] — 全站检索支持启发式补全 /api/v1/suggest

**需求**
- 全站检索（REST、MCP、前端）此前只有“搜完才纠错”，缺边打字边联想。
  底层零件（virus_names.py 别名/模糊索引 + global_search_index.json 候选池）
  已齐备，补一个 suggest 端点即可支持启发式补全。

**改动**
- API 网关新增 `GET /api/v1/suggest?q=&type=&limit=`（19.api_gateway/app.py）：
  候选池与 /api/v1/search 同源（global_search_index.json，36,549 条），
  六层启发式打分：精确 100 > 别名 88 > 前缀 85 > 词首 75 > 子串 60 >
  上下文（sublabel，寄主/科等）50 > 模糊纠错 30（virus_names.close_terms，
  含数字的访问号查询不纠错）；热度（各模块计数之和封顶 50）与类型顺序做
  次级排序，混合补全菜单时每类型配额 max(2, limit//3) 防刷屏。
  首次调用建池约 140ms，之后单次 24-40ms。
- MCP server 新增 `suggest` REST 同源端点（19.api_gateway/mcp_server.py），
  供智能体边解析名称边补全。
- registry.py CUSTOM_ROUTES 登记（目录 /api/v1 与 openapi.json 自动收录），
  openapi.py 补 suggest 的 q/type/limit 参数文档；顺带把 search 描述里过期的
  "31,568 records" 更新为 36,549。
- 验证（Flask test client，本机）：
  "tomato spot" → Tomato spotted wilt virus（前缀层，病毒置顶，structure
  记录按类型配额限 2 条）；"CTV" → Citrus tristeza virus（缩写别名层）；
  "tomato spoted wilt" → Tomato spotted wilt virus（模糊纠错 via=fuzzy）；
  "poty" → Potyvirus spp. + Potyviridae；"NC_001" → 结构/蛋白 ID 命中且
  不误触发模糊纠错；"misshapen fruit" → 诚实返回空。
- 前端 Explorer 主搜索框接线（3.virus_explorer/app.py）：
  - `global-q` 输入框 `debounce=True` → `debounce=350`：打字停顿 350ms 后
    联想回调 `_suggest_local` 实时给出候选词（本地池 10,774 实体 + 12,854
    别名，来自库内 Organism/Host/Country/Family + virus_names 别名表），
    候选词为可点击 Badge（`?q=<词>&view=results` 深链，点击即检索）。
  - 提交语义与改造前一致：新增 `global-q-committed` Store 作为"已提交检索词"
    的单一触发源 —— Enter/失焦（n_submit/n_blur）经提交桥回调写入；深链
    `?q=` 与 Reset 由 parse_url_params/reset_filters 同步写入。重算 pipeline、
    chips、URL 同步、'Updating…' 四个重回调全部改听 Store，打字过程不再
    触发重算；4 处 `State("global-q","value")`（导出/趋势等）同步改为读
    Store，保持"提交后才可见"的旧口径。
  - 验证（本机起服务 8899 端口实测）：启动干净（Suggest pool ready:
    10,774 entities + 12,854 aliases）；联想回调 POST "tomato spo" →
    "Orthotospovirus tomatomaculae (aka tomato spotted wilt virus)"、"toma"
    → 8 条 Tomato * 病毒、"CTV" → Closterovirus tristezae；深链
    `?q=tomato%20spot&view=results` POST parse_url_params → Store 写入
    "tomato spot" 且 virus-filter 清空；pipeline POST 同一 q → 2,560 条
    序列 / 1 个物种（正名 Orthotospovirus tomatomaculae），搜索语义不变。
  - 失焦仍会提交检索（n_blur），与旧 debounce=True 行为一致。

**口径**
- suggest 只做实体名补全（label/别名/sublabel），不等价于全文检索；
  无命中时诚实返回空列表，不叠加全文兜底。
- suggest 不改变 /api/v1/search 行为；两者共用候选池与 virus_names 索引。

## [2026-11-28] — /genes/chem/ 重构为三类化合物；通用层并入 avMpNp 与 AVPCD

**需求**
- 用户要求不要单独出现 PVDCDB 标签（显得直接照搬他人结果），改为按
  **抗植物病毒化合物 / 通用抗病毒化合物 / 免疫诱导剂** 三类组织；
  并把 avMpNp（UFMG）与 AVPCD 的化合物补充到通用抗病毒层，检查重复。

**改动**
- 新增 `29.chemistry/build_general_antivirals.py`
  - avMpNp：官网上架 CSV `/downloads/avmpnp-db.csv`，217 条记录；
    按 RDKit 重算 InChIKey 去重为 **209** 个分子（全部有 SMILES）。
  - AVPCD：抓取 5 个疾病类别 + Others，共 **323** 条植物记录；
    官网详情页点击化合物会实时调用 PubChem PUG-REST 显示 2D/3D 结构与
    SMILES/InChI（AVPCD 自身不存 SDF/SMILES，只存 PubChem CID；锚点
    `data-cname`/`data-cid`，检索链接也带 CID）。
    清洗掉类别词/碎片名后得到 463 个候选名；植物详情页的化合物锚点
    （`data-cname`/`data-cid`）给出 **450** 个名称的 CID，按 CID 取 PubChem
    结构后得到 **418** 个唯一分子；仅 5 个碎片名无法核验，写入
    `avpcd_unresolved.tsv`。
  - 合并去重：InChIKey → PubChem CID → 标准化名称（仅无 InChIKey 时才回退名称）。
    与既有 PVDCDB 通用背景重复：avMpNp 53 条、AVPCD 115 条；
    新增 avMpNp 156 + AVPCD 303 = **459** 条。
  - 输出 `docs/data/general_antivirals.json`（**25,054** 条）、
    `general_antivirals_meta.json`、`general_antiviral_detail/NN.json`（32 分片）；
    重复审计 `29.chemistry/data/general_antiviral_overlap.tsv`。
- `docs/genes/chem/index.html` 导航从 4 个减为 **3 个主分类**：
  - 抗植物病毒化合物（原“化合物总表”；“抗病毒物质”改为其内部
    “化合物 / 证据对”子视图）；
  - 通用抗病毒化合物（原 PVDCDB tab，改为三源合并层；按来源筛选：
    通用背景 24,595 / avMpNp 209 / AVPCD 418；详情抽屉显示 avMpNp 的
    植物·病毒·靶标·结合能、AVPCD 的植物·科·疾病类别等来源记录）；
  - 免疫诱导剂（不变）。
  旧链接 `#pvdcdb`、`#antivirals` 分别兼容到通用层与证据对视图。
- API 新增 `/api/v1/chem/general-antiviral-stats`、
  `/api/v1/chem/general-antivirals`、`/api/v1/chem/general-antivirals/{id}`；
  旧 `pvdcdb-*` 路由保留兼容并在 registry 标注 legacy。

**口径**
- 通用层不是植物病毒专属证据；PVDCDB 的 70,134 条活性行仍只镜像计数，
  逐条数值/文献以原库为准。
- avMpNp / AVPCD 提供的植物、病毒、疾病、体外活性写入详情 `refs`，
  是来源记录，不等同于本库复核结论；数据版权归各来源库。
- 页面不再以 PVDCDB 命名任何标签页；PVDCDB 仅作为来源之一在数据说明与
  重复条目详情中标注。

## [2026-11-27] — 基因组圈图/线图：gbdraw 批量 SVG（4,726 物种 / 6,293 节段）

**需求**
- 用 gbdraw 给每个有 GenBank 注释的病毒画圈图/线图，拓扑不能混，节段病毒逐节段，
  导出可交换 SVG，供其他模块的基因组可视化引用。

**旧做法**
- `3.virus_explorer/app_server.py:590` 的 `_run_gbdraw_svg()` 在打开页面时临时调用，
  命令写死 `gbdraw circular`：线性病毒被硬画成圈，节段病毒只取一条记录，每次访问重跑。
  `3.virus_explorer/archive/patches/` 下的 `integrate_gbdraw.py`、`gbdraw_svg_embed.py`、
  `fix_gbdraw_*.py` 是同一思路的 5 次补丁。

**改动**
- 新增 `41.genome_maps/build_genome_maps.py`
  - 输入 `genome_annotations/` 4,726 物种目录 / 8,465 个 `.gb`；
  - 每个代表记录按自己的 `LOCUS ... circular|linear` 选择 `gbdraw circular` 或
    `gbdraw linear`，不是全部画圈；
  - 节段按 `Segment_std` 分组，RefSeq 优先；同节段多分离物按
    Category 完整度 > 有 CDS > 拓扑匹配 > RefSeq > CDS 数 > 长度 选代表；
  - 同一多节段病毒的完整节段 LOCUS 冲突时（begomovirus DNA-A/B 常见），
    按物种多数拓扑统一并标 `topology_override`；
  - 输出 SVG 内嵌 `<title>` / `<desc>`（物种、节段、拓扑、长度、CDS 数、accession），
    单独拖进 Illustrator / Inkscape 可编辑；
  - 多节段额外生成 `panel.svg`（线图原生堆叠；环形面板自动给每个圈注入节段名）。
- 新增 `41.genome_maps/lookup.py`（按物种名 / slug / accession 查图）、
  `validate_genome_maps.py`（路径、模式、catalog、孤儿文件自检）、
  `qualifier_priority.tsv`、`README.md`。
- `config.py` 增加 `GENOME_MAPS_DIR` / `GENOME_MAPS_INDEX`；`.gitignore` 忽略
  `docs/data/genome_maps/`；`tests/test_genome_maps.py` 24 个回归用例；
  `40.virus_profiles/README.md` 指向本模块。

**口径与结果**
- 输出 6,293 张单图（circular 1,510 / linear 4,783）+ 914 个多节段 panel；
  1,298 个节段病毒物种（383 个当前只拿到 1 个节段）；243 个无 CDS 物种只画骨架。
- 127 个物种存在记录级拓扑冲突（大量是 partial 片段），选中代表与 Ref.Info
  元数据 0 处冲突；10 张图按物种多数拓扑覆盖绘制，catalog 的
  `topology_override` / `metadata_topology` / `topology_match` 可逐条审计。
- 校验：7,207 个 SVG，0 missing / 0 error / 0 orphan。
- 线上 `https://plantvirusdb.top/data/genome_maps/index.json`；
  本地 `docs/data/genome_maps/`（生成物，git 忽略，脚本可重建）。

## [2026-11-27] — /genes/chem/ 补入 PVDCDB 全量分子层 24,982 条

**问题**
- 用户对照 PVDCDB 门户 `#/small-molecules?type=molecule`（24,982 条）发现本站
  `/genes/chem/` 只有几百条。核查：旧 `import_pvdcdb.py` 只导入了
  `integrated_plant_antiviral_compound_full`（1,251 条植物抗病毒化合物），
  24,595 条通用抗病毒背景分子只被当作“名称→结构”查表源，未落库；再加上
  化合物总表默认“仅有结构 + 仅化合物条目”，页面可见数只有数百。

**改动**
- 新增 `29.chemistry/import_pvdcdb_molecules.py`
  - 拉取 `integrated_molecule_antiviral_compound_full` 24,982 条
    （scope：plant_virus_direct 387 / general_antiviral_background 24,595）；
  - 结构来自 `integrated_general_antiviral_compound_full`（24,595 条列表自带
    SMILES + RDKit 描述符）与既有植物层缓存（387 条全部命中）；
  - 实测：24,920 条有 SMILES，62 条 PVDCDB 原站即为空。
- 输出：
  - `docs/data/pvdcdb_molecules.json`（2.9 MB 索引，fields 数组 + 行数组）；
  - `docs/data/pvdcdb_molecules_meta.json`（统计/字段/代码表，首屏小文件）；
  - `docs/data/pvdcdb_mol_detail/00–31.json`（32 分片，SMILES/InChIKey/CAS/
    AlogP/TPSA/HBD/HBA/RotB/QED/NP-likeness/Ro5/靶标/宿主）。
- `docs/genes/chem/index.html` 新增第 4 个标签页 **PVDCDB 分子库**
  （按需加载 2.9 MB 索引）：全库/植物直接/通用背景筛选、类型筛选、活性与结构
  开关、名称/分子式/ID/CID/ChEMBL 检索、6 种排序、分页、详情抽屉
  （结构图、InChIKey、描述符、计数、PVDCDB 原站深链、本库同名条目回链）。
  化合物总表说明里增加指向该标签页的口径提示。
- `19.api_gateway` 新增
  `/api/v1/chem/pvdcdb-stats`、`/api/v1/chem/pvdcdb-molecules`、
  `/api/v1/chem/pvdcdb-molecules/{id}`（registry + app.py），并写入 OpenAPI 描述。

**口径**
- 24,595 条 general_antiviral_background **不是植物病毒证据**，独立标签展示，
  不并入 PVDB-C 化合物总表 KPI；只有 387 条 plant_virus_direct 表示 PVDCDB
  内有植物病毒活性关联。
- 71,491 条活性行（21,949 active）仅镜像计数，逐条活性/文献仍以 PVDCDB 原站为准。
- 结构与数据版权归 PVDCDB（CCNU）。

## [2026-11-27] — /viruspage/ 接入 Genome / CDS / Structures / 全量序列 / Trends / Variation

**需求**
- 用户要求把 Explorer 里按病毒展示的 Genome、蛋白与蛋白结构、Data、Variation、
  Trends 做成 viruspage 的完整数据展示，不要求用户去 Explorer 交互；左侧边栏只做
  **当前顶部组的内容区导航**，不是把 14 个区全列出来。

**改动**
- 顶部导航从 8 组扩到 **10 组**：新增 `Genome & Proteins`（Genome / CDS & Proteins /
  Structures）和 `Sequences & Variation`（Sequences / Trends / Variation）。
- 左侧边栏改为**上下文子导航**：只显示当前组下的 2–3 个内容区；滚动进入其他组时自动切换。
  顶部组仍可点击跳到该组第一个内容区。
- 新增 `40.virus_profiles/build_omics.py`
  - 解析服务器 `genome_annotations/` 4,726 个物种目录 / 41,367 个 GFF/GB；
  - 读 `structures_index.json` 4,252 物种 / 53,240 个模型；
  - 读 `Plant_Virus_Full.Info.tsv` 213,112 条记录；
  - 输出 `docs/data/virus_omics/<slug>.genome.json`（注释、全部 CDS、全部结构、下载链接）
    和 `<slug>.sequences.json`（全部 accession + 年份/国家/宿主/片段/完整性汇总）。
  - 实测：18.9 秒，4,966 个 genome bundle、4,966 个 sequence bundle，108 MB。
- 新增 `40.virus_profiles/build_variation.py`
  - 每个病毒取最多 20–30 条同片段 complete 序列，以第一条为参考做全局比对；
  - 输出全部 variable sites（位置、ref、A/T/G/C 频率、变异率）+ hotspots；
  - 少于 2 条 complete 序列跳过；结果只读静态 JSON，页面不做交互计算。
  - 首批 `--limit 500 --max-seqs 20` 后台运行。
- `docs/viruspage/index.html`
  - 新增 6 个内容区：Genome（SVG map + accession/下载表）、CDS & Proteins（全部 CDS 表）、
    Protein Structures（全部模型 + 3D viewer 深链）、Sequence Records（全部记录，前端分页/
    过滤）、Year & Country Trends（年份/国家/宿主/片段/完整性）、Variation（全部变异位点表）。
  - 页面按 slug 懒加载 `/data/virus_omics/`、`/data/virus_variation/`，主 bundle 不变大。
  - Sequences/Variation 使用分页表；`pagedFilter`/`pagedPage` 暴露给内联事件。
  - 修复 `omics-loading` 的 flex 残留导致 genome 表横向错位；修复 `#hash` 非法选择器导致整页空白。
- `.gitignore` 增加 `docs/data/virus_omics/`、`docs/data/virus_variation/`。

**口径**
- Genome/CDS 来自本地注释文件，不重算 ORF；Structures 来自本地模型索引；Sequences 是全部
  GenBank 记录，不是抽样。Variation 只在有 ≥2 条同片段 complete 序列时才有结果。
- 页面不嵌入 Explorer iframe，也不要求用户做筛选/交互。

## [2026-11-26] — AI Summary 改为预生成静态缓存 + 批量填充

**需求**
- 用户要求 AI Summary 生成一版后直接复用，不要每次打开都调用/刷新；同时优化生成链路。

**改动**
- `3.virus_explorer/app.py`
  - 新增磁盘缓存目录 `docs/data/virus_ai_summaries/<slug>.<lang>.json`；
    原子写（tmp + `os.replace`），带 `schema` / `prompt_ver` / `data_version` / `generated`。
  - `/explorer/api/virus-summary` 新流程：先读磁盘缓存 → 命中直接返回（`cached=true, source=disk`）；
    未命中才生成并写缓存。需同时传 `slug`（防止任意路径写入，并校验 `virus_pages/<slug>.json` 存在）。
  - 公网生成限流 4 次/分钟；`127.0.0.1` 本地批量请求豁免。
  - 内存缓存与磁盘缓存共用同一套 prompt/事实注入；`refresh=1` 才覆盖。
- `docs/viruspage/index.html`
  - 页面加载先 fetch `/data/virus_ai_summaries/<slug>.<lang>.json`：有缓存直接渲染，
    状态显示 `Cached · 预生成版本`；没有缓存才显示 Generate。
  - 只有 `#ai` 深链且无缓存时才自动生成一次；语言切换读对应语言缓存；Regenerate 才覆盖。
  - 生成/缓存失败只影响 AI 区块，不影响其他分区。
- 新增 `40.virus_profiles/build_ai_summaries.py`
  - 按“分区覆盖数 + 记录总数”排序，默认 Top 200，支持 `--all` / `--only` / `--lang` /
    `--workers` / `--refresh` / `--dry-run`；已有缓存自动跳过，可断点续跑。
  - 直连 `127.0.0.1:8050`，不占公网限流；进度写 `docs/data/virus_ai_summaries/meta.json`。
- `docs/data/virus_ai_summaries/` 加入 `.gitignore`（与 `virus_pages/` 同为可再生产物）。

**验证**
- API：CTV 首次生成 15.5 s / 6 sources；再次请求命中磁盘缓存，0.22 s 返回。
- 页面：`/viruspage/?v=closterovirus-tristezae#ai` 有缓存时直接显示；
  无缓存时自动生成一次并写入静态文件。
- 首批 Top 100（中文）已全部落盘：`ok=100, failed=0`；关键病毒 CTV / TYLCV /
  CMV / PVY / TMV / PSTVd / Eggplant mottled dwarf virus 均有预生成版本。
- 余下实体首次访问时生成并落盘；全量可用 `--all` 后台跑。

## [2026-11-26] — AI Summary 迁入 /viruspage/；Explorer 收敛为 Quick view + 分析工作台

**定位**
- Explorer = 发现 / 筛选 / 比较 / 分析；Virus Profile = 单病毒完整档案 / 引用。
- Explorer 不再保留第二个「Virus Profile」长页面；只保留与筛选上下文相关的 Quick view。

**改动**
- `3.virus_explorer/app.py`
  - 新增 `GET /explorer/api/virus-summary?name=&lang=&refresh=`：复用 `_ai_summary_query`
    （DB facts 注入 + 知识库 RAG + 24 h 缓存），返回 JSON（answer / sources / route / evidence）；
    按 IP 4 次/分钟限流，`Cache-Control: no-store`。静态 viruspage 只负责渲染，不持有 LLM key。
  - 主标签 `AI Summary` 移除；`?ai=<species>` / `?tab=ai` 由 clientside callback 重定向到
    `/viruspage/?q=<species>#ai`。
  - `Profile` 标签改名 `Quick view`；标题旁新增 `Open full profile · 病毒全档 ↗`，
    根据 `profile-select` 当前物种自动拼 `/viruspage/?q=<species>`。
  - 症状卡片的 `AI summary (knowledge base) →` 改指 `/viruspage/?q=<species>#ai`。
  - AI 面板组件保留但不再有入口（`keepMounted` 隐藏），后续可单独清理；相关回调仍可用。
- `docs/viruspage/index.html`
  - 新增 `AI Summary · 智能综述` 分区（Basic 之后）：中文/English、Regenerate、Generate、
    Copy、Download .md、Continue in Knowledge RAG。
  - 新增轻量 Markdown 渲染器（标题/表格/列表/引用/粗斜体/链接/`[n]` 引文锚点），
    渲染 answer + sources；失败时显示 503/错误原因与知识库入口。
  - `?ai=` 深链落到 `#ai` 后只需点一次 Generate；服务端 24 h 缓存使重复打开很快。
- RAG 后端
  - 线上发现 `/knowledge/` 的 15002 反向隧道为半开状态（请求 120 s 无响应），本地
    `knowledge-rag.service` 处于停用；在 39 上启动本地 `knowledge-rag:5002`（约 640 MB），
    nginx `/knowledge/` 由 15002 切回 5002。
  - 实测：`/knowledge/query` 13 s 正常返回；`/explorer/api/virus-summary?name=Citrus tristeza virus`
    15.5 s 返回 12 KB、6 条来源的综述。
- 部署：`3.virus_explorer/app.py` 同时同步到线上实际运行目录
  `/opt/plant_virus_db/plant_virus_db_pipeline/virus_explorer/app.py`（systemd WorkingDirectory，
  与 `3.virus_explorer/` 是两份文件），重启 `virus-explorer` 后生效。

**口径**
- AI Summary 是知识库辅助综述，不是平台事实层；引文需回源核对。
- 生成逻辑与缓存留在 Explorer 进程；viruspage 静态页只调用 JSON API，RAG 不可用时显示离线错误。

## [2026-11-26] — /viruspage/ 病毒全档：一个病毒一页，聚合全部分层

**需求**
- 用户反馈 Diseases / Symptom photos / Quarantine & outbreak / Control & detection
  各自像一个数据库，病毒名点进去只在 Explorer 的档案 Tab 里看到局部，缺少以病毒为核心的
  详细汇总；要求按「病毒 → 病害 → 宿主 → 部位/症状 → 图片 → 各国规定 → 检疫事件 →
  防控 → 检测 → DPV/EPPO」做每病毒一页，并吸收各模块表格的可用列。

**改动**
- 新增 `40.virus_profiles/build_profiles.py`：以 `virus_directory.json` 的 4,966 个物种为
  实体骨架，合并 `virus_aliases.json` / `name_mapping.tsv` / `virus_entity_lookup.json`
  做别名归并；逐层聚合病害、宿主、媒介/传播、部位/症状、图片、法规登记 + 各国法规文件
  提及、检疫事件、防控策略/措施、PCR/qPCR/LAMP/血清学/测序、DPV、EPPO、文献计数。
  输出 `docs/data/virus_pages/{index,aliases,meta}.json` + 每病毒 `<slug>.json`
  （约 59 MB JSON，4,966 个 bundle；构建约 15 秒，全部本地文件，不联网）。
- 新增 `docs/viruspage/index.html`：检索落地页 + 左侧目录 + 14 个分区；KPI 计数、
  大表过滤、图片按来源筛选、DPV/EPPO 分节折叠、证据等级/来源链接、缺失分区清单；
  支持 `?q=`（学名/通用名/缩写/中文名）与 `?v=<slug>`，别名按需加载。
- 新增 `docs/virus/index.html`：`/virus/<name>` 兼容入口，读路径后跳到
  `/viruspage/?q=<name>`；`/virus/files/...` 仍由 Explorer 提供下载。
- `3.virus_explorer/app.py`：`/virus/<path:sub>` 由 Explorer 档案 Tab 改为 302 到
  `/viruspage/?q=<name>`。
- `deploy/nginx_full.conf`、`deploy/_new_conf_staging.conf`：新增 `/viruspage/`
  静态路由；`/virus/` 改为静态 fallback 到 `docs/virus/index.html`，`/virus/files/`
  继续 proxy 8050（不再 301 到 Explorer）。
- 首页 `docs/index.html` 顶部加「病毒全档 · Virus Profile」核心入口 banner；
  `docs/control/index.html` 的同层导航加「病毒全档 Profile」。
- 所有页面里的病毒名深链统一改为 `/viruspage/?q=...`：`alerts`、`compare`、`country`、
  `coverage`、`evidence`、`relations/explorer`、`relations/hosts`；关系库静态实体页
  生成器 `build_entity_pages.py` 同步改模板。
- 新增 `40.virus_profiles/README.md`：数据源/列口径/截断上限/构建命令/nginx 与 Flask
  部署/验证清单/已知口径。

**口径**
- KPI 与分区 badge 用截断前真实条数；bundle 只保留每个长表的前 N 行（hosts 90、
  vectors 60、symptoms 120、photos 36、regulations 300、outbreaks 60 等）。
- 检疫事件区分 `explicit`（记录明确命名该病毒）与 `text mention`（标题/摘要文本命中）；
  后者不当作官方疫情结论。
- 各国法规文件提及是名称命中证据，不是 validated legal status；每行保留 source 链接。
- 检测引物/LAMP 是 in-silico design 或 curated 条目，除非行内标注 EPPO 诊断规程。

## [2026-11-26] — /metabuli/ 全宽布局 + gz/zst 压缩输入

**需求**
- 用户反馈 `https://plantvirusdb.top/metabuli/` 页面内容被 1100px 容器限死、两侧大片空白，
  要求铺满全页；同时上传只收纯文本 FASTA，希望直接支持 `.gz` / `.zst` 等压缩文件。

**改动**
- `9.metabuli/metabuli_page.html`
  - `.main` 去掉 `max-width:1100px` 居中容器，改为 `width:100%;max-width:none;padding:16px 24px`；
    输入框高度改为 `clamp(280px,46vh,760px)`，宽屏下页面与序列框一起铺满。
  - 文件选择 `accept` 增加 `.gz/.gzip/.bgz/.bgzf/.zst/.zstd/.bz2/.xz`，下方注明服务端自动解压；
    选中文件时状态行显示文件名、大小与“compressed”提示。
- `9.metabuli/metabuli_api.py`
  - 新增上传解压层：gzip/bgzip、bzip2、xz 走标准库流式读，zstd 依次尝试
    `python-zstandard` → Python 3.14 `compression.zstd` → `zstd` CLI；按 magic bytes
    识别（后缀写错也能读），解压后仍强制 100 MB 上限（防压缩炸弹），损坏文件返回
    400 可读错误。
  - 六个提交入口统一走 `_read_upload()`：classify / cdd / blastn / blastx /
    local_blast / primer_design；`local_blast` 的 FASTA 后缀判断支持压缩扩展名。
  - 新增 413 JSON 错误处理器，框架层 100 MB 拦截不再返回 HTML。
- 线上已部署并重启 `metabuli-api`，实测（TMV 全长 6,537 bp）：
  gz → local_blast 23 hits、zst → blastn 23 hits、zst → blastx 20 hits、
  gz → CDD 6 domains、gz → primer done；`.bz2` → local_blast、`.xz` → CDD 均正常完成；
  损坏的 `.gz`/`.bz2`/`.xz` 正确返回 400。

## [2026-11-26] — /sra/（SRA STAT）接入 LOGAN 序列下载

**需求**
- SRA STAT 的 Run 明细与详情页只有 ENA / NCBI 外链；MMPV 的 `logan_download.py`
  已能直连 logan-pub S3 取预组装产物，本站 Run 也应一键下载到本机。

**改动**
- `50.sra_surveillance/sra_app.py` 新增 `/sra/logan/<acc>`：HEAD 探测
  `{acc}.contigs.fa.zst`，缺失自动回退 `{acc}.fa.zst`，302 到 logan-pub S3；
  文件由浏览器直接下载（服务端不代理流量；探测超时则乐观直连首选类型）。
  `?kind=contigs|reads` 可指定产物；无产物返回带 ENA/NCBI 兜底的 404 页。
- Run 详情页「外部资源」改为「外部资源与 LOGAN 下载」：contigs / reads 两个按钮 +
  zstd 解压提示；明细表 Run 号旁新增 ⬇ 图标（`run_cell` + 两处明细表 JS 渲染器）。
- Run 详情页补「样本与 NCBI 元数据」与「NCBI 内容」两块：
  - 元数据 = 本地落库字段（样本类型 / 宿主科属目 / 国家 / 年份 / 序列类型）
    + NCBI SRA RunInfo（物种/TaxID、Experiment、Study、BioProject、BioSample、
    文库策略、平台/机型、提交中心、spots/bases/平均读长/数据量、发布日期、原始 `.sra` 直链）；
    RunInfo 落盘缓存 30 天（`_cache/ncbi_runinfo/`），NCBI 不通时退回旧缓存/仅本地字段。
  - NCBI Traces Run Browser：`analysis` / `reads` 与 SRA Run 页均为新窗口直跳；
    本站不内嵌、不镜像 NCBI 页面。
- `/sra/methods` 补 LOGAN 口径、RunInfo 说明与接口明细；模块 README 同步。
- 线上 ECS 已部署并重启 `sra-surveillance`：`/sra/logan/SRR1378621` 实测
  302 → `logan-pub.s3.amazonaws.com/.../SRR1378621.contigs.fa.zst`，
  回源文件头为 zstd（`28 b5 2f fd`）；`/sra/run/SRR9046728` 已渲染 RunInfo
  （RNA-Seq / Illumina HiSeq 4000 / JILIN AGRICULTURAL UNIVERSITY / 3.0 GB）、
  BioProject/BioSample 链接与 NCBI Run Browser 入口，RunInfo 缓存已落盘。

## [2026-11-26] — /control/ 重做为策略优先：12 类防治卡片 + 检测直连引物库

**需求**
- 旧页是 7,649 行证据表格，用户要先懂 `method_category` 才能查；视觉与 PVDCDB 的
  12 策略卡片差距明显。要求：检测链到自家引物库，防治参考 PVDCDB。

**改动**
- 新增 `52.control_detection/build_strategies.py`：把证据行、DPV 正文、媒介库、宿主范围、
  引物/LAMP 设计聚合成 **12 类策略 / 3,048 条策略–病毒关系 / 1,284 种病毒**，
  输出 `docs/data/control_strategies.json`（1.4 MB）与 `strategy_audit.tsv`。
  - 每条关系带证据等级：`official_status` / `eppo_quote` / `dpv_text` / `vector_db` /
    `assay` / `rule`；`rule` 行写明规则（宿主 ≥10、线虫媒介），不冒充文献。
  - 土传判定收紧为“病毒本身是主语”的句子 + 线虫媒介记录，剔除了
    `Onion yellow dwarf virus` 这类被邻近病毒列表带进来的假阳性。
- 重写 `docs/control/index.html`：防治/检测双视图。
  - 防治：12 张策略卡（病毒数、占病毒库比例、主要科、最高证据等级）+ 抽屉
    （策略内搜索、证据筛选、分页、每行引物/EPPO/照片深链）。
  - 检测：8 类方法卡 + “按病毒查检测能力”5,392 种；每行直链
    `/primers/search?q=<物种>`，引物计数 PCR/qPCR **32,107** 对、LAMP **7,235** 套。
- 首页 `/` 的 Control & Detection 卡片数字与描述同步。
- 旧 `control_index_v2.json` 保留为审计底表，页面不再直接渲染。

## [2026-11-26] — /taxa 补到种级：5,517 个种页 + DPV 本地全文

**需求**
- `/taxa/` 已有科、属两层，但缺植物病毒**种级**页面；DPVweb 外部站点不稳定，
  本地已镜像 363 篇描述，种级内容应能离线阅读。

**改动**
- 新增 `scripts/build_taxa_species.py`：以本地记录物种（5,095 个去重名）∪ ICTV MSL41
  物种（2,637 种）生成 **5,517** 个 `docs/data/taxa/species/<slug>.json`。
  - 每页含分类/基因组类型/MSL41 标记、异名与缩写、本地统计、前 12 寄主与国家、
    站内入口（Virus 360 / 引物 / 照片 / 3D 结构 / 知识库）。
  - **318 个种页**嵌入 DPV 全文（19–20 个小节、2,321 条图注中可用的本地图、参考文献），
    DPV 站点不可达时仍可阅读；未收录物种明确提示并回链 DPVweb。
  - DPV 口径修正：本地镜像 **421 篇** = 404 篇种级 + 17 篇组/科/属级；404 篇中 65 篇是
    同物种旧版/重复编号；312 篇种级描述匹配到 318 个种页（少数一篇覆盖多个株系页），
    25 个旧名/拆分名（Tobacco necrosis virus、Pea enation mosaic virus 等）无当前种页，保持未匹配。
  - DPV 匹配改为**只用页名 / ICTV 双名 / NCBI 名做正名匹配**，不再用宽泛异名；
    修复了 `Potato virus A → Caulimovirus puerariae`、`Maize mosaic virus → Potyvirus tagetis`、
    `Hop latent virus → Alphacytorhabdovirus hyptisis` 等跨科/跨属误挂。逐篇
    `matched / alternate / unmatched / non_species` 见 `docs/data/taxa/dpv_coverage.tsv`。
  - 新增 `scripts/fetch_dpv_missing.py`：按 DPV 官方 `number-index` 补齐本地缺口，抓取正文、
    图注、参考文献并转成同结构 Markdown。官方 **422** 个编号中已镜像 **421** 个；
    58 篇旧版全部补齐（CMV #1、PVY #37、TMV #151 等作为 `alternates` 展示）；
    仅 **#66 Potato spindle tuber** 仍因 DPV 服务器持续 500 无法获取。
    清单见 `docs/data/taxa/dpv_official_gap.tsv`。
  - 新增 `scripts/fetch_eppo_all.py`：从 `gd.eppo.int/taxonomy` 的 Viruses and viroids
    分支递归导出 **2,151 个节点**（1,878 种 / 170 属 / 41 科 / 其他层级），
    全部抓取 datasheet HTML 到 `52.control_detection/data/eppo_all_cache/`（断点续跑，0 失败）。
  - 新增 `scripts/build_eppo_datasheets.py`：把 EPPO datasheet HTML 解析为
    `docs/data/eppo_datasheets.json`（2,151 个编码；IDENTITY / HOSTS / 分布 / BIOLOGY /
    检测鉴定 / 传播途径 / 重要性 / 检疫措施）。EPPO 接入 **1,711 个种页**
    （314 个与 DPV 重叠，1,397 个只有 EPPO）；1,606 个编码匹配成功，
    545 个为组/科/属页面、未分类病毒或病害综合体，无对应种页。
    逐编码审计见 `docs/data/taxa/eppo_coverage.tsv`。
    种页新增 `eppo` 字段与 EPPO 原文链接。
  - 新增 `scripts/fetch_eppo_extras.py`：对已落种页的 1,606 个 EPPO code 抓取
    Overview / Distribution / Host plants / Host commodities / Vectors / Categorization /
    Reporting / Photos / Documents / EPPO links（只抓 Overview 菜单里实际存在的页签）。
    有内容的 code：Overview 1,606、Distribution 227、Hosts 275、Host commodities 55、
    Vectors 315、Categorization 414、Reporting 285、Photos 115、Documents 290、EPPO links 374。
    正文写入 `docs/data/eppo_extras/<CODE>.json`，可用页签审计见
    `docs/data/taxa/eppo_sections.tsv`；EPPO 页签内按这些页签折叠展示，右侧导航同步。
  - **ICTV / NCBI 双名**：`names.ictv` / `names.ncbi` / `names.abbr` 写入每页；
    `name_mapping.tsv` 为主，`species_crosswalk.tsv` / `Plant_Virus_Ref.Info.tsv` 兜底，
    并按出现次数压过株系/分离物名（如 PVY 选 "Potato virus Y" 而不是 "Spiraea potyvirus"）。
    4,099 种有 ICTV 双名、4,321 种有 NCBI 名、2,903 种两者齐全。
  - 生成 `docs/data/taxa/species_index.json`（名称/异名/DPV/记录数，供左侧搜索），
    并把 5,517 个种级条目追加到 `by_name.json`；科/属同名条目保持科/属优先。
- `docs/taxa/index.html`：
  - 详情页顶部改为数据库分页：科/属为 **ICTV Report / ViralZone** 两页，种为 **DPV / EPPO** 两页；
    右侧导航按当前页签重建，只列当前数据库的小节；本地统计/站内入口在页签下方常驻。
    种页默认 DPV，无 DPV 时自动落到 EPPO；纯 EPPO 物种也能正常展示。
  - 新增 `#species/<slug>` 路由与种级详情页；DPV 小节、Figures、References 均为可折叠卡片；
  - 左侧树支持 **科 → 属 → 种** 逐级展开（属行小三角按需加载种），无可靠属名的俗名/历史名
    条目归入“属未指定”分组；
  - 左侧新增名称显示模式：`ICTV + NCBI` / `ICTV 优先` / `NCBI 优先`（localStorage 记忆）；
    种页、树、搜索命中、科/属物种表都按该模式显示主名 + 副名；
  - 搜索同时匹配 ICTV 名、NCBI 名、俗名、缩写（如 `PepMV`、`Potato virus Y`），
    新增“种 species”层级筛选；
  - 科/属物种表的物种名改为站内种级页，另留 ↗ 直达 Virus 360。
- `docs/taxa/README.md` 补种级数据契约与构建顺序（先 `build_taxa_kb.py`，再
  `build_taxa_species.py`）；`tests/test_taxa_species.py` 覆盖种页/DPV/索引一致性。

**验证**
- `pytest tests/test_taxa.py tests/test_taxa_species.py -q`：26 passed。
- 本地 Chromium/Edge：`#species/potexvirus-pepini` 渲染 19 个 DPV 小节 + 16 图 + 19 条参考文献；
  名称块显示 `ICTV: Potexvirus pepini / NCBI: Pepino mosaic virus / 缩写 PepMV`，
  切到 NCBI 模式后 H2 变为 `Pepino mosaic virus`；搜索 `Potato virus Y` 命中 `Potyvirus yituberosi`；
  误挂抽查：`Caulimovirus puerariae`、`Coleus blumei viroid 7`、`Beet mild curly top virus`
  均不再带 DPV；`#species/alphacytorhabdovirus-allii`（MSL41-only）与无 DPV 物种均正常；
  移动端无横向溢出；科页物种表 → 种页跳转正常，无 404 / JS 报错。

---

## [2026-11-25] — 病毒档案接入 DPVweb 详细描述（363 篇全文 + 自动整理兜底）

**需求**
- `/explorer/` 每个病毒的档案只有库内统计，缺少 DPVweb 那样成篇的物种描述。

**改动**
- 新增 `39.virus_descriptions/build_dpv_descriptions.py`：解析
  `6.knowledge_rag/databases/dpv_md/*.md` → `docs/data/dpv_descriptions.json`
  （363 条 / 6,026 小节 / 8,609 条参考文献 / 2,321 图注）。
  - 兼容标题挤在正文中间、参考文献整段挤在标题行、AMV 等多义缩写跨病毒污染别名、
    文件名带括号（`...(type_strain)_d151f01.jpg`）的图表链接。
  - 用 name_mapping + species_crosswalk 把 DPV 常用名桥到 ICTV/NCBI 名；库内 733 个物种名可命中 300 篇 DPV。
- `docs/data/dpv_images/` 由 1,279 张补到 2,797 张（从 `6.knowledge_rag/pv_rag/rag-db/dpv_database/images`
  同步），2,321 条图注中 2,312 条有本地图；其余 9 条显示占位卡并回链 DPVweb。
- `3.virus_explorer/app.py`：档案页新增 `#profile-description`「Detailed Description」卡片，
  本页导航加 Description 入口。版式重做为两栏：
  - 左侧 sticky 内容导航（Figures / 各小节 / References，锚点跳转），右侧图表与正文；
  - DPV 图表直接以双列图版展示（点开全尺寸），不再藏在折叠面板里；
  - 所有 DPV 小节默认展开，配编号标题与分隔线；参考文献独立滚动区；
  - DPV 命中：展示 DPV 编号/日期/作者、原文链接与引用行；不再并列 DPV 发表时的旧 family/genus，
    避免与页头现行分类冲突；
  - 未命中：`_synth_description` 用 GenBank 元数据、症状表、介体库、引物库、文献语料整理
    同结构说明（9 节），同样全部展开、带左侧导航，缺失维度明确写“无记录”，不做推断。

**验证**
- 本地/生产 `build_profile` 样本 29/29 通过；生产 `/explorer/?profile=...` 渲染出 DPV 卡片
  （TSWV = DPV 39，8/8 图全部加载；TMV = DPV 370，12/12 图；Abutilon = DPV 373，8/8 图）
  与自动整理卡片（Emaravirus sorbi）；左侧导航滚动后固定在 top=74px，锚点可跳转。
- `tests/test_dpv_descriptions.py` 覆盖小节切分、同行参考文献、别名归一化。

---

## [2026-11-24] — 修悬浮卡爆版：定位、重复文本、标记过多

**问题**
- `/relations/` 的 CTA 悬浮卡在页面顶部时向上溢出，压住导航栏且内容重复（上一轮"缩短"的正则只追加没替换，
  留下旧长文 + 新短文和错位的 `</span>`）。
- 标记是「?」，页面上一眼看过去到处都是。

**修复**
- 新增 `/lib/ifotip.js`：统一接管 `.ifodot` 的悬浮/聚焦，用 `position:fixed` + 视口钳制定位
  （默认在标记下方，空间不够翻到上方），`max-height:60vh` 内部滚动；鼠标移进弹层不消失，
  弹层内滚动不消失。
- 重写 `/relations/` CTA 与 `/relations/hosts/` 表头两处工具提示，清除重复内容：
  CTA 216 字符 / 132px 高（原 511 字符）；hosts 124 字符。
- 标记从「?」改为浅灰小写「i」并调小；`/network/` 与 `/relations/hosts/` 各删掉一个非必要标记：
  现在网络 1、关系 1、寄主 1，coverage / evidence / control / diseases 各 1。

**验证**
- 线上 `/relations/?bust=32`：1 个标记，悬浮卡 fixed、top=173 / bottom=305（视口 950 内），216 字符；
  `/relations/hosts/` 124 字符；`/network/` 242 字符。

---

## [2026-11-24] — 全站长说明改为「?」悬浮卡，压缩页脚/图例占位

**需求**
- 页脚两段口径说明、构建信息、图例等长文字占用大量纵向空间；应改成鼠标移上去才显示。

**改动（统一 .ifodot / .iftip 组件：hover + focus 触发，不占布局空间）**
- `/network/`：页脚由两段说明+构建行改为一行 `? 数据口径与构建信息（悬浮查看）`，内容（457 字符）进悬浮卡；
  病毒树说明也收进标题旁「?」。
- `/relations/`：CTA 的三层口径长段落（约 300 字符）收进「?」，CTA 只留一行说明。
- `/relations/hosts/`：hero 长段、HOST TREE 说明、表头「How to read」长段（756 字符）全部收进「?」；
  删除底部 legend 面板；`How to read` 文案保留在悬浮卡里。
- `/coverage/`：`How to read this matrix` + 数据口径 + 缺失语义三段落（1,202 字符）收进「?」，只留
  `口径与图例 Data notes ? · Methods · Evidence · API` 一行。
- `/evidence/`：Status / Checks / What this page is not 图例（727 字符）收进「?」。
- `/control/`：层定位 / 数据源 / 证据分级（986 字符）收进「?」。
- `/diseases/`：抽屉里的 Co-occurrence 说明（约 500 字符）收进「?」。

**注意**
- 悬浮卡放在 `<p>` 内时不能嵌套 `<p>/<div>`（浏览器会提前闭合外层），已把内部块级标签压平为 `<br>`。
- 触屏没有 hover：`?` 可 focus（tabindex=0），点一下也能展开。

**验证**
- 线上批量：7 个页面 `.ifodot` 均存在，`.panel.legend` 数量 0；页脚高度 48–81px。
- Playwright 实测 `mouse move` 到 `/relations/` 与 `/coverage/` 的「?」→ `.iftip` display:block（318 / 1,202 字符）。
- 备份：各文件 `*.bak_before_tooltip_20261124`。

---

## [2026-11-24] — /network/ 左侧病毒树拉伸到与表格等高

**需求**
- 「左侧展开些，和表格高度一致」：树的卡片只有内容高度，下面留一大块空白。

**改动**
- `aside.controls` 改为 `align-self:stretch; overflow:hidden`（不再 sticky 内容高），
  内层块 `flex:1; display:flex; flex-direction:column`；
- `.htree` 改为 `flex:1; min-height:200px; max-height:none`，树自己滚动填满剩余高度；
- ≤1150px 单列时恢复 `flex:none; max-height:330px`，避免手机上一屏全是树。

**验证**
- 1600×950 线上：左栏 641px（y=182→823），与表格底边 823 对齐；树框 521px（y=248→769），
  hint 留在框下方。双列/单列布局均正常。

---

## [2026-11-24] — 关系页表格加宽口径：病毒科/检疫/宿主科/宿主类型 + 双向详情表

**需求**
- `#graph` 表格太薄（只有病毒/宿主/序列），要补病毒类型（检疫、农业等）；
- `#graph` 点一个病毒 → 详情应是**宿主表**；`#hosts` 点一个宿主 → 详情应是**病毒表**；
- 参考 `/explorer` 的 Host Range Analysis（属级分布）。

**数据**
- 新增 `docs/relations/work/build_virus_profile_compact.py` → `docs/data/virus_profile_compact.json`（0.82 MB）：
  - virus：`f` 科、`g` 属、`nh` 植物宿主数、`ncu` 栽培宿主数、`cats` 作物类别、`q` 检疫状态
    （quarantine/regulated/rnqp）、`qj` 辖区数、`v` 是否有媒介；
  - host：`nv` 病毒数、`nq` 检疫病毒数、`ncu` 作物病毒数、`cats` 作物类别。
  - 数据源：virus_host_full + host_tree + coverage_matrix + virus_regulatory_status（1,954 条 / 33 辖区）。
  - 覆盖：4,949 病毒 / 3,260 宿主，其中 427 个病毒有检疫/管制记录。

**界面**
- `/network/` 表格（Tab 1）列：病毒 · **病毒科** · 宿主 · **宿主科** · **宿主类型（栽培/野生 + 作物类别）** ·
  **检疫徽标（QUARANTINE · 辖区数）** · 序列数；病毒/宿主名可点。
- 点病毒 → 右侧浮层：画像 chips（科/属/宿主数/栽培宿主/作物类别/检疫辖区/媒介）+ **宿主属分布条形**
  + **宿主表**（宿主/科/类型/序列）；点宿主 → 画像 + **病毒表**（病毒/科/检疫/序列）；支持 × 关闭。
- 详情面板改为浮层（absolute，356px），不再挤占表格宽度。
- `/relations/hosts/`：展开宿主 = **病毒表**（病毒/科/检疫），病毒数旁加 `Q<数量>` 检疫标记。

**验证**
- 线上 `/network/?bust=8`：表头 7 列、首行 `Pelamoviroid latenspruni | Avsunviroidae | Prunus persica |
  Rosaceae | 栽培 · Horticultural crops | QUARANTINE · 10 | 7,197`；点病毒 → 宿主属分布 8 属 + 宿主表 17 行；
  点宿主 → 病毒表 61 行、画像 `viruses 64 / quarantine 33`。
- `/relations/hosts/`：番茄展开 485 病毒表、计数旁 `Q87`。

---

## [2026-11-24] — /network/ 布局对齐 /relations/hosts/：左树 + 右列（筛选 → 卡片 → 画布）

**需求**
- 「#graph 参考 #hosts 的布局」：左边一列树，右边从顶部开始依次是筛选条、卡片、内容，
  而不是卡片/筛选横跨整页压在树上方。

**改动**
- DOM：删掉 `.topbar2` 外壳，把筛选条、KPI 卡片、NETWORK LAYOUT 移进 `.layout` 新增的
  `.maincol`（flex 列），顺序照 hosts：`filterbar → kpis → graphctl → chartcol`；
  左列 `aside.controls` 加宽到 320px（与 hosts 一致）。
- 结果：树与筛选条同一顶线（1600×950 实测都在 y=182）；右列 x=350、宽 1234；
  卡片在筛选条下（y=281），画布/表格再往下（y=351）；表格 362px 内滚，footer 837px 不重叠。
- `graphctl` 仍只在 Network/Sankey 出现（表格模式 display:none）。
- ≤1150px 时 `.layout` 仍降为单列：树 → 筛选 → 卡片 → 图表。

**验证**
- 线上 `?bust=7`：tree y=182 / filter y=182 / kpis y=281 / chart y=351，`graphctl=none`（表格模式）。
- 备份：`docs/network/index.html.bak_before_hostslayout_20261124`。

---

## [2026-11-24] — /network/ 左侧只留病毒树；图布局控件改为 Network 模式才出现

**需求**
- 「这个应该在 network 打开显示吧，左侧只保留病毒分类」：左侧栏只保留病毒分类树；
  最小连线数 / Top-N / 斥力 / 连线长度这些图参数，只在切到 Network（或 Sankey）时展示。

**改动**
- 左侧栏现在只有一个块：`VIRUS TREE 病毒树`（目 → 科 → 属 → 种）。
- 顶部 `.filterbar` 收拢为一行：检索框 + 病毒阶元 + 宿主阶元 + 「仅植物宿主」。
- 新增 `#graphctl`（NETWORK LAYOUT）：最小连线数、Top-N、斥力、连线长度；
  `setMode()` 时通过 `syncGraphCtl()` 控制显隐——表格模式 `display:none`，Network/Sankey `flex`。
- `syncControls()` 把 `#f-minw/#f-topn` 渲染到顶部槽位，原有事件绑定不变。

**验证**
- 1600×950 本地 + 线上：表格模式 `#graphctl` = none、侧栏子节点 = 1（仅病毒树）、顶部 4 张卡 +
  「仅植物宿主」；点 Network 后 `#graphctl` = flex（Min link weight / Top-N / Repulsion / Edge length），
  画布 480px。备份：`docs/network/index.html.bak_before_graphctl_20261124`。

---

## [2026-11-24] — /network/ 顶栏改造：病毒侧单树 + hosts 风格筛选条与 KPI 卡片

**需求**
- `#graph` 左侧只保留**病毒**科属树（宿主树归 `#hosts`）；顶部参照 `#hosts` 做一行筛选检索；
  再补一排统计卡片。

**改动**
- 左侧：删除病毒/宿主分段开关，固定为 `Viruses → 目 → 科 → 属 → 种`；宿主谱系树只在 `/relations/hosts/`。
- 顶部新增 `.topbar2`（max 1760，与全站一致）：
  - KPI 白卡（Tab 1：213,112 GenBank 序列 / 5,073 病毒种 / 3,156 植物宿主 / 14,559 关联对；
    Tab 2 自动换成 2,092 三元组 / 682 病毒 / 164 媒介 / 468 宿主）；
  - 筛选条：全局检索框 + 病毒阶元 + 宿主阶元下拉（从侧栏移出，ID 不变，原有绑定照旧）。
- 侧栏保留：病毒树、FILTERS（仅植物宿主、最小权重、Top-N、Tab 2 四维筛选）、LAYOUT。
- 表格改为 flex 滚动容器（`#datatable{flex:1;min-height:240px;overflow:auto}`），
  修正新顶栏挤压后表格溢出、压在 footer 上的问题；`#chart/#sankey` 的 `100vh-228px` 同步改为 `-350px`。

**验证**
- 1600×950：topbar2 1585px、卡片 4 张、表格 387px 内滚（scrollHeight 2,953）、footer 与 layout 底边都在 837px，无重叠。
- 线上提交流程：卡片/Tab 切换/树默认展开正常；`?bust=` 绕过 10 分钟 HTML 缓存后确认新版。
- 备份：`docs/network/index.html.bak_before_topbar_20261124`。

---

## [2026-11-24] — /network/ 左树支持「病毒 / 宿主」双侧切换（默认病毒侧）

**问题**
- 用户问「#graph 左侧是不是应该是病毒的科属」：病毒–宿主网络页原来左树只挂宿主谱系，
  与 #hosts 页的宿主树重复；病毒侧没有可导航的分类层级。

**修复**
- 左栏改为 `病毒 Virus / 宿主 Host` 分段切换，默认 **病毒侧**：
  `Viruses → 目 → 科 → 属 → 种`（病毒谱系 `[order, family, genus]`，与宿主 `[kingdom, order, family, genus]`
  分开取位）；宿主侧保留原 `Plantae → 目 → 科 → 属 → 种`。
- 点节点按当前侧切换 `vRank` 或 `hRank` 并聚焦（`V:` / `H:`），当前聚焦行高亮；切侧自动清空检索词。
- Tab 2（媒介–病毒–宿主）同样生效，权重为三元组数，并遵守 4D 筛选与 plantOnly。
- 修掉首版把病毒谱系当宿主谱系取位（family 被当成 order、权重归零）的错位。

**验证**
- 线上 Tab 1：`Viruses 210,567 → Martellivirales 37,584 / Patatavirales 35,845 / Geplafuvirales 31,270 / (no order) 28,874`；
  点 Martellivirales → vRank=0、`Focus: Martellivirales · 1006 linked taxa`；点 Bromoviridae → vRank=1、
  `Focus: Bromoviridae · 614 linked taxa`；切宿主侧 → `Plantae 210,567 → Solanales 45,621 …`。
- Tab 2：`Viruses 2,092 → Geplafuvirales 485 / Patatavirales 301 / Martellivirales 246 …`，切宿主侧正常。
- 备份：`docs/network/index.html.bak_before_vtree_20261124`。

---

## [2026-11-24] — /relations/hosts/ 布局加宽 + 左树默认展开根节点

**问题**
- 宽屏下页面内容固定在 1180px，两侧大片留白，表格最后一列被挤出视口（用户截图标注）。

**修复**
- `hero-in / wrap / footer` 宽度上限 1180 → **1760px**（与 `/network/`、`/relations/` 外壳一致），
  左侧树列 290 → 320px；1920 视口实测 `.wrap` 1760、表格 1346px，列不再被截。
- 两页的寄主树首次加载自动展开根节点（Plantae / All hosts），进页面即可见目级列表，
  不再只显示一行 “Plantae” 像没加载。
- `/relations/hosts/app.js?v=12`。

---

## [2026-11-24] — /relations/hosts/ 左侧也加寄主分类树（目 → 科 → 属 → 种）

**问题**
- 用户反馈「怎么没有呢」：上一版分类树只加在 `/network/`（病毒–宿主网络），而用户看的是
  `/relations/hosts/` 寄主植物树页，那里仍然是一张平表，没有左侧树。

**修复**
- `host_tree.json` 每个 host 增补 `order / family / genus / category`（来自 NCBI 谱系），
  供前端直接建树，不必再拉 `virus_host_full.json`。
- `/relations/hosts/` 改为两栏：左侧 `HOST TREE`（Plantae → 目 → 科 → 属 → 种，按链接数降序，
  带检索框）；点节点筛选右侧表并高亮，侧栏底部 chip 显示当前选择 + 「清除 ×」。
- 表格原有分面（Cultivated/Wild、作物类别、科）与病毒反查保持不变，两者可叠加。

**验证**
- 线上：树 4,444 节点，根 `Plantae 15,657`；点 Solanaceae → 151 hosts / 2,314 links、
  chip `科 Family: Solanaceae`、树内高亮；清除后回到 3,260 hosts / 15,657 links；无 JS 错误。
- 备份：`docs/relations/hosts/{index.html,app.js}.bak_before_hosttree_20261124`、
  `docs/data/host_tree.json.bak_before_hosttree_20261124`。

---

## [2026-11-24] — /network/ 左侧寄主分类树（目 → 科 → 属 → 种）

**交互**
- 左侧栏新增 **HOST TREE 寄主树**：`Plantae / All hosts → 目 → 科 → 属 → 种`（NCBI Taxonomy），
  每个节点标注该分类单元下的 accession 数（Tab 1）或三元组数（Tab 2），按权重降序；展开状态跨标签页保留。
- 树顶检索框：输入目/科/属/种任一片段即过滤并自动展开命中分支（4,3xx 节点按需重建）。
- 点节点 = 切换宿主阶元（order/family/genus/species）+ 聚焦该分类单元，与双击图节点同一条路径；
  当前聚焦行高亮，详情面板同步。
- 切换标签页时清空树检索词，避免上一页的物种名把新树滤成一行。

**说明**
- 这是**分类树**，不是分子系统发育树。本地没有植物 Newick 拓扑：`文章写作/参考文献/千种转录组`
  里只有 1KP 的 `Atlas_Fig3_matK_circular_tree.jpeg`（图片，无拓扑）和 1KP 论文 PDF（数据指向
  CyVerse/Zenodo，未下载）；`文章写作/figures/pilot_order_tree` 是**病毒**目级树，不是宿主。
  要接真·系统树，把 newick 放进 `docs/data/` 即可替换本树的层级来源。

**验证**
- 本地 Playwright：Tab 1 树 4,345 节点、根 210,567（仅植物）；点 Solanaceae → hRank=1、
  view "Focus: Solanaceae · 102 linked taxa"、树内高亮；搜索 `lycopersicum` → 逐级展开并点中
  番茄 → hRank=3、462 linked taxa。Tab 2 树根 1,828 三元组、Solanales→Solanaceae→Solanum→
  S. lycopersicum 逐级可展开。plantOnly 取消后根节点切换为 "All hosts 211,503"，重建 ~107 ms，无 JS 错误。

---

## [2026-11-24] — /relations/ 宿主层重建：每个病毒的全部宿主、每个宿主的全部病毒

**问题**
- 用户看到 `/relations/` 的病毒–宿主关系只有 682 病毒 / 470 宿主。默认落地视图 `#vector` 是文献 curated 三元组层（2,092 组），不是 full info 的 GenBank 宿主层；页面没有把三层口径讲清。
- 真正的宿主层也有四处缺口：① `host_tree.json` 是 2026-10-27 宿主范围表快照，每个宿主的 `examples` 在构建时被截断为前 5 个病毒；② `associations.json` 是 2026-10-16 快照，且 2,655 行无 `Taxid` 的 TSWV 记录被整体跳过（TSWV 在图上少了 60+ 宿主）；③ 宿主名归一后同义名重复计叶；④ `/data/litmin_supplement_host.json` 未部署，宿主页文献列全为「—」。

**修复**
- 新增 `docs/relations/work/build_virus_host_full.py`：以当前 `Plant_Virus_Full.Info.tsv`（213,112 行）重建完整宿主层——保留无 Taxid 行、host_name_bridge + NCBI names.dmp 逐条归一并取最具体匹配、按 NCBI taxonomy 标 kingdom；再与 `virus_host_range.tsv`（含文献 `infects_host` 补充）做并集，`pairs[*][3]` 标记 `g/b/x` 来源。
- 产出 `docs/data/virus_host_full.json`：5,406 病毒 / 3,395 宿主 / 15,960 对（植物 3,260 / 15,657）；同时按 associations.json 口径写出 GenBank 子集 14,559 对 / 5,073 病毒 / 3,285 宿主叶（植物 3,156），`/network/` 图与表随之更新。
- `docs/data/host_tree.json`：3,260 宿主 / 236 科 / 15,657 链接 / 4,949 病毒；每个宿主新增完整 `viruses[]`，`examples` 保留兼容；修复病毒谱系 id 与植物科 id 冲突导致番茄等宿主科/目为空的问题。
- `/relations/hosts/`：宿主行「展开全部」在限高滚动框里列出全部病毒（不再 3+5 截断）；搜索框支持反向查——输入病毒名/俗名/缩写（TSWV、ToLCNDV…，接 `virus_aliases.json`）列出命中病毒及其宿主数，点卡片即按该病毒筛宿主表。
- `/relations/` shell：chips 与视图文案改为三层口径（GenBank 宿主层 / 文献三元组 / 文献证据快照），并说明默认视图为何数字小。
- 部署缺失的 `docs/data/litmin_supplement_host.json`，宿主页 LIT-AUDIT 列恢复。

**验证**
- 树不变量：`n_hosts` = 唯一叶节点 = 3,260；`n_virus_links` = 行内计数和 = 15,657；`tests/test_relations_assertions.py`、`tests/test_no_silent_truncation.py` 30 passed。
- 本地 Playwright：番茄 485 病毒可展开（485 链接 / 260px 滚动框）；搜 `tswv` → 1 个病毒命中、117 宿主；搜 `tomato mosaic virus`（俗名）→ Tobamovirus tomatotessellati 等 3 个命中；`/network/` 显示 213,112 序列 / 5,073 病毒 / 14,559 关联。

---

## [2026-11-21] — /reference/ 月更卡片补回 2026-08..11；修复 U1 Python 3.8 注解崩溃

**问题**
- 页面停在「All 7 months completed」，月卡只剩 2026-01..07。根因三处：① 旧状态逻辑只推进 `last_sync_date`，legacy `run_v3.sh` 写入的 `months` 数组此后冻结；② 2026-11-01 cron 的 U1 在 import 阶段因 `list[dict]`（PEP 585）在 python3.8 抛 `TypeError`，退出码被 `| tee` 吞掉后脚本仍继续 merge；③ 8/9/10 月增量实际已入库，但没有任何代码追加卡片。

**修复**
- `U1_incremental_update.py`：启用 `from __future__ import annotations` 兼容生产机 python3.8；同时带入 11-12 的 `_atomic_write_csv`（绕开 Windows mmap 冲突）。
- `monthly_update.sh`：捕获 U1 的 `PIPESTATUS[0]`——失败时仍合并已成功入库行，但不写月卡、不推进 `last_sync`（窗口下轮重扫）；新增 Phase 8a-bis 病害-图层索引重建。
- 新增 `audit/backfill_incremental_status.py`：按 `since` 幂等回填 Aug / Sep / Oct / Nov(1-12) 四张卡并重算汇总。
- `docs/data/incremental_status.json`：11 张卡；Aug 942/58,503、Sep 1,405/80,493、Oct 1,537/63,517、Nov(1-12) 393/17,405；合计 125,533 序列 / 620,835 扫描 / 451 分类单元。

**验证**
- 线上 `/reference/data/incremental_status.json` 已更新；Playwright 实测 11 张卡、最新最左、汇总与 100% 进度正确、无 JS 错误。

---

## [2026-11-19] — /alerts/#regulatory 增加 QPests 风格病毒防疫详情

**交互**
- 点击法规表中的病毒名或 `Details` 打开全屏详情；左侧 `CONTENTS` 导航 + 右侧 9 个分区，支持平滑滚动、Esc/遮罩关闭、移动端横向导航。
- 分区：Basic Information / Photos / Morphological Features / Host Plants / Quarantine Status / Distribution / Genomes / Primers / Literature（按用户要求移除 Transcriptomes，DNA Barcodes 改为 Primers）。

**数据**
- Basic Information：ICTV/raw name、family/genus/order、EPPO code、match status、aliases（`virus_entity_lookup.json`）。
- Quarantine Status：该病毒在 33 个辖区中的全部法规行，含状态、年份、条款、官方来源。
- Photos：直接展示本地 gallery 的照片缩略图、caption 与来源（`/api/v1/gallery/photos`）。
- Host Plants：直接展示完整 host range 列表（`/api/v1/hosts/range`），不再只给 3 个示例。
- Literature：直接展示文献标题、作者/期刊/年份、摘要片段、PMID/DOI（`/literature/api/papers/filtered`）；主名无结果时自动尝试别名。
- Distribution / Genomes：本库 GenBank Geo_Location 与参考基因组统计。
- Primers：本地 primer catalog 的 4 种格式（PCR / qPCR / Degenerate / Tiled）计数与前 8 对（Pair_ID、Fwd/Rev、Product、Tm、Method），可切换格式。

---

## [2026-11-18 追加 3] — 27 个 NPPO 全部进入 entry-level：QPests 索引 + 官方补录

**数据层**
- 新增 `34.quarantine_registry/harvest_qpests.py`：按国家抓取 QPests `/countries/<id>/regulated-list/?category=Viruses%2FViroids`，保留 `pest / quarantine_status / phylum / class / category / year_added`，原始 TSV 落在 `data/qpests/`。
- 新增 `34.quarantine_registry/import_qpests.py`：过滤非植物病毒类群、映射 `status_group`、按辖区+病毒去重，生成 `data/statuses_qpests.tsv`；并合并 COL（ICA 184 条）、ZAF（R.110 2025，4 条）、SAU（Decision 25006670，68 条）、PAK（IPPC 2025，8 条）、KEN（1961 Order，2 条）官方补录。
- `build_registry.py` 现在同时读取 `data/statuses.tsv` 与 `data/statuses_qpests.tsv`；`jurisdictions.tsv` 27 国 coverage 从 `source-linked` 改为 `entry_level_qpests` / `entry_level_official` / `entry_level_legacy`。

**规模**
- registry：348 条 / 237 个病毒名 / 6 个 entry-level 辖区 → **1,954 条 / 568 个病毒名 / 33 个 entry-level 辖区**；匹配 1,824，raw/unmatched 130。
- 27 国分国条目：ARG 137、MEX 176、COL 184、PER 109、GBR 113、EGY 100、TUR 94、IND 86、ECU 82、THA 69、SAU 68、MAR 61、MYS 59、ISR 45、IDN 38、UKR 33、BRA 31、RUS 29、CHL 26、PHL 18、AUS 13、NZL 9、PAK 8、BGD 7、VNM 5、ZAF 4、KEN 2。

**审计与页面**
- `build_registry.py` + `audit_registry.py`：`AUDIT_OK`，0 个 source-linked 辖区、0 个缺失 source/section。
- `/alerts/#regulatory`、`/methods.html#regulatory`、`/qpd/`、`/country/` coverage 标签、README 与 QPD_COMPARISON 同步到新口径。

---

## [2026-11-18 追加 2] — LIT-AUDIT 接入 /vector/、宿主树、病害档案与基因浏览器

**补充索引**
- 新增 `scripts/build_litmin_supplement.py` → `docs/data/litmin_supplement_vector.json`、`docs/data/litmin_supplement_host.json`：把 866 条媒介边 / 600 条宿主边与 curated VH/WUR、旧 9,958 条 LIT、GenBank 宿主范围逐对比对，输出 matched / novel 与证据句。
- 媒介：321 个唯一病毒×媒介对，94 个 species 级重合、27 个 genus 级、166 个 type 级，34 个新对（相对 curated + 旧 LIT）。
- 宿主：349 个唯一病毒×宿主对，318 个已有（curated 92 / 旧 LIT 282 / 宿主范围 316，集合有重叠），31 个新对。

**页面接入**
- `/vector/`：LIT-AUDIT 作为**并列批次**接入，不覆盖 curated VH/WUR；Sources 列新增 `LIT-AUDIT·N` badge，Source 筛选新增 `LIT-AUDIT only`，详情抽屉显示 vector / match level / 证据句 / DOI；hero 显示 866 条、321 对、34 个新对。
- `/relations/hosts/`：新增 “LIT-AUDIT 文献证据” 列，按宿主显示证据条数，深链 `/litmin/?tab=host&host=<Latin>`。
- `/litmin/`：新增 `?host=` 过滤；宿主树点进来的页面自动落到 host 层。
- `/diseases/dossier.html`：新增 **Economic impact / 产量损失** 与 **Host resistance / 品种抗性** 两个 tab，按病害的因果病毒过滤 impact/resistance 声明，展示数值/品种/基因/原句/DOI，并深链回 `/litmin/`。
- `/genes/gene_browser.html`：NLR 面板新增 “Literature-mined R-gene resistance claims” 子表（**54 条有基因名**，懒加载 `/data/resistance_literature.json`，按 gene/virus/host 过滤，深链 `/litmin/?tab=resistance&gene=`）；`build_gene_browser.py` 同步该区块，重建不会丢失。

**口径**
- LIT-AUDIT 与旧 LIT、curated 三层并列，不互相覆盖；`/litmin/` 仍是四层句级钻取页。
- 病害档案的 impact/resistance 是按“该病害的因果病毒集合”过滤，同一 claim 可能出现在多个病害下。

---

## [2026-11-18 追加] — 文献挖掘入口收敛：内容下沉实体页，入口并入 Evidence

**定位调整**
- `/litmin/` 从一级数据模块改为 **Literature Evidence**（句级证据钻取页）：标题、面包屑与 Evidence hub 回链更新，导航一级项移除，Evidence 改为二级（Evidence records / Literature evidence）。
- 首页移除独立 Literature Mining 卡片；Quality & Coverage 卡片补“Literature evidence”入口与 2,045 条发布声明说明。
- `/evidence/` 顶部新增“Literature mining layers”面板：四层计数 + 逐层入口，与下方 curated evidence 明确区分。

**数字口径**
- `/litmin/` 的 KPI 改用实际发布行数，不再用 `stats.hits`：vector 866 / host 600 / impact 167 / resistance 412。
- resistance 明确标注 **1,225 抽取 → 412 发布**（331 resistant / 66 susceptible / 15 tolerance）；首页总数 2,668 改为 **2,045 发布（2,856 抽取）**；`methods.html` 同步。
- `/relations/` 媒介视图补充说明：9,958 条 AI 文献边与 litmin 866 条是不同挖掘批次，不是重复计数。

**实体页下沉**
- 新增 `scripts/build_litmin_index.py` → `docs/data/litmin_entity_index.json`（379 个病毒、2,045 条发布记录、含 supported/candidate 与来源 sha256）。
- 共享实体卡片（`lib/entity-card.js`）惰性加载该索引：显示 “N literature claims · M supported”，并提供 `/litmin/?virus=` 入口；别名命中的实体使用命中名生成深链，避免 canonical 名无记录时跳到空页。
- `/diseases/` 关联图层新增 “Literature claims” tile，按该病害的病毒集合以 `?viruses=` 过滤。
- `/genes/` 新增抗性声明入口（412 published / 1,225 extracted）。
- Explorer 实体页新增 “Literature evidence” 面板（分层计数 + 深链），并加入页内目录。

**深链**
- `/litmin/` 支持 `?virus=`（单病毒）、`?viruses=`（用 `|` 分隔的实体上下文）、`?gene=` 与 `?tab=`；筛选条可一键清除，tab 切换同步 URL。

---

## [2026-11-18] — 病毒检索并入 Reference；Explorer 顶栏化；/viruses/ 下线

**Reference（`/reference/segmented.html`、`/reference/nonsegmented.html`）**

- 新增记录级筛选栏：病毒/科/属/寄主文本搜索、Family、Genus、Regulation、Data assets、Sort、Reset；URL 同步 `?q=&family=&genus=&reg=&asset=&sort=`。
- 物种列改为可点击链接：打开共享「实体卡片」抽屉（`docs/lib/entity-card.js/.css`），显示分类、序列/完整基因组、寄主/国家、资产 chips、法规条目，并直达 Explorer 实体页、覆盖矩阵、证据、寄主树、法规注册表。
- 新增数据产物：`docs/data/virus_entity_lookup.json`（卡片，惰性加载）、`docs/data/virus_filter_index.json`（筛选索引，首屏加载）与 `docs/data/virus_entity_index.csv`（物种级清单，替代旧 `/viruses/` CSV 导出）；由 `scripts/build_virus_directory.py` 一并生成。
- 索引带源文件 sha256/mtime（`source` 字段）；新增 `scripts/check_entity_indexes.py` 校验新鲜度、行数、alias/exact 指针与 reference 物种解析率。卡片覆盖按 **plant-scope 口径**统计：4,843/4,843 = 100%；参考库中 506 条非植物范围记录（昆虫/真菌病毒、卫星 RNA 等）明确标为「无需卡片」。
- `.github/workflows/entity-index-check.yml`：push/PR 自动跑索引一致性、Python/JS 语法；另起 nginx 容器 job 安装 nginx、`nginx -t` 并实测 `/viruses/?q=` 301 保留查询串。
- 名称归一化改为去变音符号；归一化重名（hyphen 变体）不再互相覆盖，`exact` 表保留两种写法（4966 实体 / 4966 行）。
- 科/属筛选改用与实体卡片一致的 MSL41 分类，并只列出当前页面实际出现的分类；法规/资产筛选保持物种级语义（命中返回该物种全部记录），筛选栏加口径说明。
- 文本搜索最少 2 字符；索引加载失败时筛选栏显示明确警告，法规/资产筛选禁用。
- 性能：按行预计算实体索引（`currentEntityRows`），Full DB 165,970 行实测法规/资产/文本/科筛选单次 draw **46–57 ms**；慢连接（`saveData`/2g）下 0.79 MB 筛选索引推迟到首次交互加载。
- 表格内建搜索框移除（由顶栏筛选栏接管），导出仍使用原始 TSV 值，不受展示 HTML 影响。

**Explorer（`/explorer/`）**

- 340px 常驻侧栏改为顶部检索栏 + 「More filters」抽屉；控件 ID 全部保留，服务端回调无需改写。
- 新增全局搜索 `global-q`（物种/科/寄主/国家/登录号/定义；`dcc.Input(debounce=True)`，Enter/失焦触发），并入 `_apply_filters` 与导出语义；最少 2 字符，支持缩写/别名扩展到物种全集。
- 新增「All species」按钮：一键清空物种筛选，解决「默认 PSTVd + 全局搜索 = 0 条」的交互坑；状态行在 0 结果且物种筛选生效时给出提示。
- 筛选变化时状态行立即显示 `Updating…`，pipeline 完成后恢复为 `N species · M records`。
- 新增状态行（`N species · M records`）、已选筛选 chips、URL 同步（`?q=&virus=&host=&country=&family=&category=&completeness=&year_min=&year_max=&year_source=&na=`，保留 profile/tab 等其它参数）。
- 抽屉内的 MultiSelect 下拉 `comboboxProps.zIndex=2100`，避免被 Drawer 遮挡。

**Alerts（`/alerts/`）**

- 「Jurisdiction coverage / 辖区覆盖」表从 Regulatory 移到 Sources；Sources 改名为「Sources & coverage / 来源与覆盖」，与「Event source status」并列。
- Regulatory 顶部保留一行摘要：6 个 entry-level 辖区 · 27 个 source-linked，并链接到 `#sources`；`#reg-coverage` 深链也路由到 Sources。
- 表内新增中英双语定义：entry-level = 已从官方原文逐条解析；source-linked = 仅登记官方来源、尚无条目；缺失 = 尚未整理，不等于非管制。当前 33 个辖区：6 entry-level / 27 source-linked。
- 核查更正：辖区记录用的是 `official_url`（33/33 已填），`source_url` 不是该表字段；此前「source_url 全空」是查错字段。UI 在缺 URL 时改为纯文本，不再生成 `#` 空链接；`audit_registry.py` 复核 `missing_source=0`、`AUDIT_OK`。

**/viruses/ 下线**
- 首页卡片、导航菜单、`scripts/site_pages.py` 注册项移除；`docs/viruses/index.html` 改为 noindex 跳转存根；nginx 增加 `/viruses/` → `/reference/` 301，并保留 `?q=` 查询串。
- `/reference/` 首页读取 `?q=`，给出 Segmented / Non-Segmented 两条带查询词的续搜链接。
- `/data/virus_directory.json` 与 `/api/v1/viruses/directory` 保留（API 兼容）；物种级 CSV 改由 `/data/virus_entity_index.csv` 提供。

---

## [2026-11-12 追加] — 测试集基线更正：改用 `final.cluster.ref_info.tsv`，新增 893 条

**问题**：先前把「服务器旧参考库」错认为 Nov 1 的 `Plant_Virus_Ref.Info.tsv`（2026-09-27），
据此算出的「新增 182 条」并非用户所指。用户要的是相较 **`final.cluster.ref_info.tsv`** 的新增。

**三个易混文件已厘清**：

| 文件 | 位置 | 行数 | 最新 Release_Date |
|---|---|---:|---|
| `final.cluster.ref_info.tsv` | `3.final-ref-virus.db/` | **8,484** | **2025-12-18**（本次基线）|
| `Plant_Virus_Ref.Info.tsv` | `3.final-ref-virus.db/` | 9,183（Nov 1 版）| 2026-09-27 |
| `final.cluster.ref_info.tsv` | `plant_virus_db_pipeline/docs/data/` | 8,465 | 2025-12-18（md5 与上不同）|

**更正后的差集**（本仓库 8,787 行 vs 基线 8,484 行）：

| 指标 | 数量 |
|---|---:|
| 新增 accession | **893** |
| ├ 属于基线未有的物种（真新物种） | 598 条 / **471 个物种** |
| └ 基线已有同名物种的追加株 | 295 条 |
| 含完整基因组 | 448 |
| 晚于 2025-12-18 | 522 |
| 基线有、本地无 | 590（去重 585 + 清污染 13，扣除新增）|

另有 195 个「物种名新、accession 在基线内」的 ICTV 改名，不计入 893。

**产物重建并覆盖上传**（`3.final-ref-virus.db/holdout_20261112/`，6 个文件 md5 全部一致）：

| 文件 | 条数 |
|---|---:|
| `new_virus_records.tsv` | 893 |
| `new_virus_species.tsv` | 683（其中 471 新物种）|
| `new_virus.fasta` | 893 |
| `new_species_complete_records.tsv` | 192 |
| `new_species_complete.fasta` | 192（**130 个物种**）|

分段病毒新物种 90 个；有完整基因组的新物种 130 个。

## [2026-11-12 追加] — 新病毒测试集上传服务器

**位置**：`success:~/plant_virus_db/3.final-ref-virus.db/holdout_20261112/`（生产库下独立子目录，不与库文件混放）

**文件与校验**（6 个文件 md5 全部一致）：

| 文件 | 大小 | 内容 |
|---|---:|---|
| `README.md` | 3,221 B | 口径、基线说明、用法 |
| `new_virus_records.tsv` | 46,707 B | 182 条（生产库没有的记录） |
| `new_virus_species.tsv` | 13,012 B | 138 个物种条目 |
| `new_virus.fasta` | 621,201 B | 182 条序列 |
| `new_species_complete_records.tsv` | 9,230 B | 36 条（严格子集） |
| `new_species_complete.fasta` | 113,495 B | 36 条序列 |

服务器端用 `python3` 逐个复核 md5、行数与 FASTA 条目数，全部与本地一致。

**基线口径**：对比对象为生产库 `Plant_Virus_Ref.Info.tsv`（Nov 1，9,183 行，最新 2026-09-27）。
差集 182 条 = 生产库未收录的 accession，其中 74 个物种名生产库完全没有、124 条含完整基因组。

## [2026-11-12 追加] — 将 Ref.Info / Ref.FASTA 上传至服务器生产库

**目标**：`success:~/plant_virus_db/3.final-ref-virus.db/`（真正的生产库）。
说明：`~/plant_virus_db/plant_virus_db_pipeline` 是符号链接，指向 `/home/train/database/virus-db/plantvirus-db/`，
其 `docs/data` 下的 `final.cluster.ref_info.tsv` **不是**生产库，此前据此算的 holdout 基线已作废重做。

**上传前备份**（服务器端，保留 Nov 1 原版）：
- `Plant_Virus_Ref.Info.tsv.bak.20261112`（3,307,703 B，9,183 行）
- `Plant_Virus_Ref.fasta.bak.20261112`（41,154,603 B，9,183 条）

**上传并校验**：
| 文件 | 本地 md5 | 服务器 md5 | 一致 |
|---|---|---|---|
| `Plant_Virus_Ref.Info.tsv` | `6b537ca2…` | `6b537ca2…` | ✅ |
| `Plant_Virus_Ref.fasta` | `ba434ccc…` | `ba434ccc…` | ✅ |

先传 `.uploading` 临时名 → 校验 md5 → `mv` 替换，避免传输中断污染生产文件。

**服务器端最终核验**（用 `python3` 直读，规避 shell 转义）：
```
Info 唯一 accession: 8787
FASTA 条目: 8787 | 唯一: 8787
Info 有 FASTA 无: 0
FASTA 有 Info 无: 0
```

**变更实质**：9,183 行 → 8,787 行（净减 396）。构成：新增 182 条 − 去重 585 条 − 清污染 13 条。
最新 Release_Date 由 2026-09-27 变为 **2026-11-10**。

**同目录下未动的下游产物（现已相对新 Info 陈旧）**：
`final.cluster.ref_info.tsv`（Sep 28）、`final.complete_ref_info.tsv`（Jul 7）、
`blast_hit_kingdom.tsv`、`species_canonical.tsv`、`rt_direction/` 等，需按新 Info 重算才一致。

## [2026-11-12 追加] — Ref 全面审计：清 13 条人畜/媒介病毒，补出口污染过滤

**审计结论**（详见 `docs/data/REF_AUDIT_20261112.md`）：一致性通过、字段自检全 0；
基线覆盖 2,604/2,637（98.7%）、完整基因组 2,345（88.9%）；**污染已清 13 条**。

### 清出的污染（全部为本次增量新增，经「已有 taxid」分支绕过入口闸门）
Human astrovirus 1/3/8、Porcine astrovirus 2、Dabieshan tick virus、Qingdao tick uukuvirus、
Phenuiviridae sp.（蜱）、Amparafaravola / Bouar / Prek Toal phasma-like virus（按蚊/库蚊）、
Betanodavirus sp.（鱼）、Nodaviridae sp.（牛）。
明细 `docs/data/ref_contamination_removed_20261112.tsv`，Ref 8,782 → 8,787（含 18 条合法补段）。

### 机制修复
`merge_to_ref.py` 入口闸门 `plant_gate()` 只对新 taxid 生效，已有 taxid 的新记录不经检查。
新增**出口过滤**：写盘前对全部 new_rows 检查「宿主命中非植物黑名单 **且** `VMR_Family`
不在 Ref 已有植物科集合」→ 丢弃；种名含植物属名（solanum/triticum/vitis/…）者豁免。
实测又拦下 1 条（`Prek Toal phasma-like virus`／库蚊）。对账公式同步扣除被过滤条数。

### 保留的 5 条（植物病毒，宿主仅为分离来源）
`Tobamovirus sp.`(牛)、`Potexvirus sp.`(牛)、`Begomovirus gossypigeziraense`(人)、
`Triticum polonicum deltaflexivirus 1`(蜱)、`Solanum melongena bastro-like virus`(蜱)
—— 均有植物科归属或种名含植物属，判为合法。

### 终态
Ref.Info 8,787 行 × 29 列；FASTA 8,787 条，集合完全一致；Species_ICTV 空 0；
自检 Category 空 0 / 分段无标签 0 / 非分段带标签 0；merge 复跑幂等；`pytest` 17 passed。

### 残留风险（未处理）
- 929 条 `VMR_Family` 为空 = ICTV 未定科（非数据缺失：`VMR_Genus` 亦全空，抽样 grep VMR 零命中）；
  另 4 条范围外记录待定：Bee Macula-like virus（蜂）、Lecanicillium fungicola partitivirus/chrysovirus（真菌）、Alphaendornavirus vitis（内生真菌）
- 6 条 `In_strict_baseline=0` 记录，其中 `Alphaendornavirus vitis`（葡萄内生真菌病毒）建议删
- `Partitiviridae`(311)/`Endornaviridae`(52)/`Botourmiaviridae`(75) 科内植物+真菌混合，未逐条核
- 33 个零记录物种中 5 个 VMR 有 exemplar 登录号，需改 `D2_download_missing.py` 的 accession 解析

## [2026-11-12 追加] — 导出「新病毒鉴定能力」测试集（对比服务器基线）

**背景**：用户需要一个可用于评估「新病毒鉴定能力」的数据集——即当前 Ref 有、而服务器上旧参考库没有的病毒。

**基线确认**：服务器 `success`(202.119.189.246) 的 `docs/data/final.cluster.ref_info.tsv`
（8,465 行、Release_Date 最晚 **2025-12-18**，md5 `95bd6103…`）。
注意本地同名文件 md5 为 `02a2226a…`，**两者不同**，基线一律以服务器那份为准。
基线已下载到 `docs/data/ref_baseline/server_final.cluster.ref_info.tsv`。

**差集**（当前 Ref 8,782 行 vs 基线 8,465 行）：
| 指标 | 数量 |
|---|---:|
| 差集记录 | 1,841 |
| 其中属于根基线未有的物种 | 731 |
| 其中含完整基因组 | 1,092 |
| 其中 Release_Date 晚于 2025-12-18 | 534 |
| 差集物种条目 | 1,337 |
| ├ 真·新物种（ICTV 名不在基线） | 597 |
| └ 同 accession 仅改名 | 740 |

**产物**（`docs/data/holdout_20261112/`）：
- `new_virus_records.tsv`（1,841 条，含 `_new_species` / `_has_complete` / `_after_baseline` 三列判定标记）
- `new_virus_species.tsv`（1,337 行物种汇总：段集合、段数、完整数、最新日期）
- `new_virus.fasta`（1,841 条 / 12.3 MB）
- `new_species_complete_records.tsv` + `new_species_complete.fasta`（**严格子集**：新物种 + 完整基因组，258 条 / 189 物种）
- `README.md`（用法、判定口径、统计快照）

**顺带修的数据问题**：`Segment_std` 有 3 条被写成 accession（`NC_002050/51/52`，属
`Orthotospovirus tomatomaculae`），已按 `Segment` 字段（L/M/S）纠正；
并在 `lib/normalize_fields.py` 增加防线——`Segment_std` 呈 accession 样式而 `Segment` 正常时，
以 `Segment` 重建。复跑后全库 accession 样式段名归零。

## [2026-11-12 追加] — 补跑增量 2026-10-01 → 2026-11-12，Ref 更新至 2026-11-10

### 执行
1. **重下 taxdump**：`docs/data/taxonomy/taxdump.tar.gz` 是 0 字节残留（上次下载失败留下，脚本见文件存在即跳过下载），
   换成当月版本（80MB）后 Phase 0 正常：3,035,631 节点、新病毒域 taxid 293,092。
2. **U1 增量**：`--since 2026-10-01 --until 2026-11-12 --chunk-months 1`，PDAT+MDAT 去重后 78,889 条，
   五层判定命中 1,905 条植物记录（L1 已知 taxid 为主）。
3. **并入并收敛**：手工补 1,734 行到 `Full.Info` → `repair_ref_info` 补 `Category` → `merge_to_ref`（+53 新增、+8 补段、
   6 替换）→ Ref 自检 → 去重（0 条，说明新增路径已干净）→ 派生表重算。

### 修的两个新缺陷
1. **`U1_incremental_update.py` 写盘崩溃（OSError 1224）**：同进程刚用 `pl.read_csv` 以 mmap 打开
   `Full.Info`，随后 `write_csv` 回同一路径，Windows 报 `ERROR_USER_MAPPED_FILE`。
   后果是 **FASTA 已追加 1,733 条、Info 一行没写**，两者失配。新增 `_atomic_write_csv()`（写临时文件再 `os.replace`），
   两处写盘点（新记录合并、merged taxid 重映射）都改走它。
2. **字面量 `""` 当空值**：增量数据里 Segment/Segment_std 用 `""`（两个引号）表示空，
   而自检只认空字符串 → Ref 里 29 条被判「分段无标签」。已在 Ref/Full 两表规范化（96 + 1,820 处），
   并把 `merge_to_ref` 自检提示里的错误路径（打印成了 FASTA 句柄）修正为 Info 路径。

### 终态
| 指标 | 增量前 | 增量后 |
|---|---|---|
| Ref.Info 行数 | 8,721 | **8,782** |
| Ref.FASTA 条目 | 8,721 | **8,782**（与 Info 集合一致）|
| Release_Date 最晚 | 2026-09-27 | **2026-11-10** |
| 基线覆盖 | 2,345 / 259 / 33 | 2,345 / 259 / 33（不变）|
| 同段冗余 | 0 | 0 |

`incremental_status.json` 的 `last_sync_date` 由 2026-10-01 更新为 **2026-11-12**，并写入 manual_notes 说明本次为手工补跑。

### 备注
- 本次未使用 NCBI API key（限 3 req/s），78,889 条约 50 分钟；配 key 可显著提速。
- `Full.FASTA` 仍残留 1 条 `S68164`（Info 已剔除，Ref FASTA 按 Info 过滤故不受影响），可在下次全量重建时自然消失。

## [2026-11-12 追加] — 清理 585 行同段冗余 + 修 merge「替换变新增」与「属级 taxid 回流」

### 存量清理：Ref 9,288 → 8,721 行
新增 `audit/dedup_ref_redundancy.py`，口径与修改后的 `F3_metadata_dedup.py` 一致：
- **节段病毒**：按 `(Taxid, Species_ICTV, Segment_std)` 分组，每组留 1 条；
- **非节段病毒**：按 `(Taxid, Species_ICTV)` 分组，每组留 1 条；
- 组内优先级与 `merge_to_ref.rank_record` 同序（完整度 → 长度 → RefSeq → 发布日）。

删除 585 行（节段同段 218 / 非节段同 taxid 367），涉及 258 个 taxid。
最大几例：`Orthotospovirus tomatomaculae` 46、`Begomovirus manihotiscameroonense` 28、`Fijivirus boryzae` 20。

**首版实现踩的坑**：分组键只用了 `Taxid`，把「同一 taxid 挂着两个物种名」的记录当成重复删掉
（如 `ON960014.1 Banaphisatellite betamusae` 与 `ON960018.1 Banana bunchy top virus associated
alphasatellite 5` 同 taxid），一次性丢了 13 个基线物种（覆盖 2604 → 2591）。现已把
`Species_ICTV` 并入分组键，覆盖率恢复。

### 修的三个 merge 缺陷
1. **「替换」只增不删**：`:170` append 新行后，`:171-172` 又无条件保留全部旧行，被替换的那条从不移除
   → 每替换一次净增 1 行。实测「替换 25」却让 8,709 变成 8,734。改为替换时跳过旧行，保证 1 换 1。
   对账公式同步修正（替换不计入预期增量）。
2. **属级 taxid 回流**：Full 里 taxid 12234 的 `Species_NCBI`/`Species_ICTV` 都填 `Tobamovirus`，
   被当成新物种收入 → 人工剔除的 `S68164.1` 又被带回。新增闸门：物种名等于已知属名
   （取自 Ref 的 `VMR_Genus` 集合）或为空时拒收。
3. **FASTA 重建丢未带版本号的序列**（上一轮已修，本轮验证有效）：`ref_accs_base` 兜底后
   FASTA 条目与 Info 完全对齐。

### 终态
| 指标 | 值 |
|---|---|
| Ref.Info 行数 | **8,721**（9,288 − 585 + 18 补段） |
| Ref.FASTA 条目 | **8,721**，与 Info 集合完全一致 |
| 同段冗余 | **0** |
| `Species_ICTV` 为空 | **0** |
| 基线覆盖 | 有完整 **2,345** / 仅部分 **259** / 无记录 **33** = 2,637 ✓ |

merge 连跑两次均为 0 变更（幂等）；crosswalk 计数、属长汇总已同步重算；
`pytest` 17 passed, 1 skipped。

### 备份
`Plant_Virus_Ref.Info.tsv.bak.dedup.20261112_212358`（清理前 9,289 行）、
`Plant_Virus_Ref.fasta.bak.20261112`；明细 `docs/data/ref_dedup_detail.tsv`。

### 未做
- 未跑 2026-10-01 之后的增量（需 NCBI API key），内容仍截至 2026-09-27/30。

## [2026-11-12 追加] — 补全：修 32 个 taxid 的分段误判 + 修 FASTA 重建的版本号 bug

**背景**：核查「Ref 是否最全最新」时发现两类问题：(1) FASTA 与 Info 不同步；(2) 部分物种有完整基因组却进不了 Ref。

### 问题一：FASTA 重建时静默丢序列
`merge_to_ref.py` 重建 Ref.FASTA 用 `acc in ref_accs_new or acc.split(".")[0] in ref_accs_new`，
右侧仍在**版本化集合**里找无版本名（`AF028004` vs `AF028004.1`），恒为 False。
Full.FASTA 有 247 条头部不带版本号 → 每次 merge 都会丢，且只在 `Ref FASTA: N records` 里体现。
修复：另建 `ref_accs_base`（去版本号集合），判断改为 `acc in ref_accs_new or acc.split(".")[0] in ref_accs_base`。

### 问题二：32 个 taxid 的 Category 误判阻塞补全
属级判定为 `NonSegmented` 的属，其部分 taxid 在 Ref 里所有记录都被标成 `Segmented_*`（如
`Trichovirus mali` 仅 1 条 649 nt 的 `Segmented_CDS_Fragment`）。`merge_to_ref` 用
`is_segmented_rec(old_best)` 决定分支，命中节段分支后只会「补缺失段类型」，
**永远不会用完整基因组替换** → Full 里 125 条 ACLSV 完整基因组一条都进不来。

修复前先做证据约束，避免误改属级表本身有争议的属：
- 属级 `Segmentation == NonSegmented`；
- 该 taxid 在 Ref 中**全部**记录为 `Segmented_*`；
- **且** Full 中该 taxid 的 complete 记录**不带任何段标签**（证明 GenBank 自身按单分子描述）。

满足者 32 个 taxid、54 条记录：`Category` 前缀改 `NonSegmented_`，清空 `Segment`/`Segment_std`。
25 个 taxid 因 Full 中同时存在带段标签的 complete 记录（卫星/多组分歧义）**排除未改**。
明细：`docs/data/ref_segfix_detail_20261112.tsv`。

### 结果（Ref 9,182 → 9,289 行）
| 指标 | 修复前 | 修复后 |
|---|---:|---:|
| Ref.Info 行数 | 9,182 | 9,289 |
| Ref.FASTA 条目 | 9,183（含已删的 S68164） | **9,289（与 Info 集合完全一致）** |
| 基线内有完整基因组 | 2,330 种 | **2,345 种（+15）** |
| 基线内只有部分序列 | 274 种 | **259 种** |
| 完全无记录 | 33 种 | 33 种 |

`Trichovirus mali` 已收入 `NC_001409.1`（ACLSV 完整基因组），并确认已写入 FASTA。
merge 复跑幂等（Kept 6,623，Replaced/Added/TopUp 均为 0）。

### 验证
- FASTA 与 Info 的 accession 集合（去版本号）**完全一致**，无单向差集；
- 自检：Category 空 0、分段无标签 0、非分段带标签 0；
- `pytest 1.Prepare_plant_virus_pipeline/tests/` 17 passed, 1 skipped；
- crosswalk 计数、属长汇总已同步重算（`有完整 2,345 / 无完整 259 / 无记录 33`，合计 2,637 ✓）。

### 备份
`Plant_Virus_Ref.Info.tsv.bak.segfix.20261112`、`Plant_Virus_Ref.fasta.bak.20261112`、
`merge_to_ref.py`（改动前已在 `.bak.segdedup.20261112` 中留档）

### 未做
- 未跑 2026-10-01 之后的增量（需 NCBI API key 与网络），Ref 内容仍截至 2026-09-27/30。
- 现存同段冗余（约 542 行）未清理，清理策略待定。

## [2026-11-12 追加] — 修三处「同段多株」去重缺失（参考库冗余 → 比对拆分 + 长度虚高）

**背景**：追查 Ref 中 542 行同段冗余的来源，确认是流程缺少去重维度，分三层：

| 层 | 位置 | 原行为 | 后果 |
|---|---|---|---|
| 采集 | `F3_metadata_dedup.py` 策略 A | 仅 `NonSegmented_Complete` 做 `unique(subset=["Taxid"])`；其余 partial 类别原样全收 | 312 条同 taxid 冗余片段（Panicum virus 11 条 212–493 nt） |
| 合并 | `merge_to_ref.py` 新 taxid 的节段分支 | `kept_recs` 全量 append，**未按段去重** | `Orthotospovirus tomatomaculae` 一次涌入 46 条（3 段 × 十几株）、`Begomovirus manihotiscameroonense` 28 条 DNA-B |
| 定量 | `batch_virus_depth.py:561` | `Asm_Length = Length.sum()` | 长度虚高 2–29 倍 → FPKM 同倍低估；非分段多片段相加亦无意义 |

**另一处顺带修出的既有 bug**：`F3` 策略 B 先取「该 taxid 全局最佳质量等级」，再在最佳等级内按段去重 ——
若某段只有 GenBank、另一段有 RefSeq，**低质量段的记录会被整体丢弃**。夹具实测：L=RefSeq + M/S=GenBank
的三段病毒，去重后只剩 L 段。

### 修改
1. `merge_to_ref.py` 新 taxid 节段分支：按 `_seg_key()` 归一段身份，每段保留 `rank_record` 最高的一条；
   段名缺失者共用 `(unlabeled)` 键。
2. `F3_metadata_dedup.py`：
   - 策略 A 全部类别均按 `Taxid` 去重（非分段语义 = 一个 taxid 一个基因组）；
     排序为「Complete 质量优先、片段长度优先」；
   - 策略 B 改为**按 (Taxid, 段) 各自取最优**，不再先按全局 rank 过滤。
3. `batch_virus_depth.py`：`Asm_Length` 改为「同段取最长 → 按 taxid 求和」；
   分段病毒得到各段长度之和，非分段退化为单条最长（不再把片段相加）。

### 验证
- 夹具 F3：非分段 3 条 partial（212/300/493）→ 保留 1 条（493）；节段 L(RefSeq)+L(GenBank)+M+S
  → 保留 3 条（L 取 RefSeq 那条、M、S）。
- 夹具 merge：Full 4 条（L1/L2/M1/S1）→ 新增 3 条（L1+M+S），L2 被去重。
- 夹具定量：分段 taxid `Asm_Length` 25,400 → **16,550**（8900+4750+2900）；非分段 1,005 → **493**。
- 真实 Ref（9,182 行）过 F3：输出 **8,705 行**；核验「非分段仍 >1 条的 taxid = 0」「节段条数≠段数 = 0」。
- `pytest 1.Prepare_plant_virus_pipeline/tests/` 17 passed, 1 skipped；
  `pytest virome_analysis_pipeline/tests/` 3 passed。

### 未执行
- **未清理现存 Ref 的 542 行冗余**（本批修改只防新增，且下次全量重建/F3 才会重排）。
  其中 197 条 `Segmented_Complete` 为真冗余，312 条 partial 片段属「同 taxid 多片段」，清理需一并决定保留策略。
- 未重跑全量库；`merge_to_ref` 需 `Category` 列，而 `Full.Info` 无此列（月度 Phase 3.5 的 repair 会补）。

### 备份
`merge_to_ref.py.bak.segdedup.20261112`、`F3_metadata_dedup.py.bak.segdedup.20261112`、
`batch_virus_depth.py.bak.asm_len.20261112`

## [2026-11-12 追加] — 字段规范层落库：节段名属内统一 + 非节段表达 + 分子类型归一

**范围**：按用户指定，只做这三项，不触碰 Category 判定、42 科基线、属长口径、merge 闸门等。

### 发现的缺口：规范层从未生效于生产库
`run_all.sh` 的 `canonicalize_ref()` 只产出旁路文件（`7.canonical/<info>.segnorm.tsv`），
注释明写「只增列，复核后再替换正式 Info」——即 **`build_segment_canonical.py` 的结果从未回写
`Plant_Virus_Ref.Info.tsv`**。生产库里的 `Segment_std` 实际来自 F2 的 `normalize_segment_names()`
（按物种内主导风格），这就是同一属并存两套写法的原因。

### 新增 `1.Prepare_plant_virus_pipeline/lib/normalize_fields.py`
唯一实现，三项规范，只改 `Segment_std` 与 `Molecule_Type2`（29 列结构不变）：

1. **节段名按属统一**（原实现按物种/Taxid 统一）
   - 只做「core 可保全」的合并：`NUM#`→属内主导、`RNA#`↔`S#`、裸字母别名
   - **沿用 `build_segment_canonical` 的不降级原则**：`dsRNA1`→`RNA1`、`DNA-A`→`RNA-A`
     这类会丢信息的改写一律拒绝（首版实现漏了这条，误改 3 条 dsRNA#）
   - 裸字母只认已确认别名：`A→DNA-A`、`B→DNA-B`、`I→DNA-A`（I 是 begomovirus 旧写法，
     同 `merge_to_ref._seg_key` 约定；首版把 I 生成为 `DNA-I`，已纠正）
   - 跨族映射（`Orthotospovirus RNA1→L`）需要「第几段」语义，**不自动改，只报告**

2. **非节段表达**：规范 = `Category` 为 `NonSegmented_*` 且 `Segment`/`Segment_std` 均空。
   实测 4,966 条全部满足（0 违例），仅校验不修改。

3. **分子类型归一**：以 `Molecule_type` 为唯一真相重算 `Molecule_Type2`。
   原实现有两份（`U1._norm_mol_type2` 与 `V1.norm_mol`），且 Type2 会被物种内继承覆写。
   实测 Ref 中 23 条与原始值冲突（如 `ssRNA(-)` 被标 DNA）；Full 中 3,792 条需纠正
   （`ssRNA(+):DNA→RNA` 1,798、`DNA:RNA→DNA` 515 等），全部为「原始值正确、派生值错」。

### 接入流程
- `run_all.sh`：`canonicalize_ref()` 末尾追加 `normalize_fields.py --apply`，让规范真正落库
- `monthly_update.sh`：Phase 3.5 对 Full、Phase 4.5 对 Ref 各跑一次（幂等）

### 实测效果（Ref 9,182 行）
| 项目 | 条数 |
|---|---:|
| 节段名统一 | 233（`RNA#→S#` 66、裸字母补 DNA- 前缀 158、`NUM#→RNA#` 8、`NUM#→DNA#` 1）|
| 注释性标签置空（CP/RA11/含 ; 或 (） | 7 |
| 跨族/无法解析 → 待人工 | 194 |
| 非节段违例 | 0 |
| 分子类型重算 | 23 |

按属统计：Begomovirus 159、Fijivirus 48、Phytoreovirus 18、Deltapartitivirus 5、Nepovirus 3、其余各 1。
属内多风格属 **26 → 8**，剩余 8 个均为需语义判断或合法多组分：
`Orthotospovirus`(LETTER+RNA#)、`Potyvirus`(RNA#+DNA# 数据错)、`Nanovirus`/`Babuvirus`(DNA-U# 合法组分)、
`Dichorhavirus`/`Rubodvirus`/`Tobamovirus`(LETTER 待判)、`Deltapartitivirus`(dsRNA# 更具体，按不降级保留)。

### 验证
- 幂等：复跑各项均为 0
- 数据完整性：9,182 行 × 29 列不变；Category 空 0、分段无标签 0、非分段带标签 0
- 属长表重算（依赖 Segment_std）：195 属不变，仅 Begomovirus 的段数比有微调
- `pytest tests/` 17 passed, 1 skipped；`bash -n` 两个编排脚本通过

### 备份
`docs/data/Plant_Virus_Ref.Info.tsv.bak.fields.20261112_162204`

## [2026-11-12 追加] — merge_to_ref 新增「新 taxid 植物准入闸门」，阻断人畜病毒入库

**背景**：核查 Ref 是否为最新时发现——Ref 落后于 Full（内容截至 2026-09-27 vs 2026-09-30），
但**直接重跑 merge 会污染库**：实测 106 条待入记录中仅 4 条在植物基线内，其余含
SFTSV 16 条（Host=Homo sapiens，专利疫苗序列）、Heartland virus 3、Zika、Mamastrovirus、
Onega/Mukawa/Sara tick phlebovirus、Bandavirus bhanjanagarense、Betanodavirus epinepheli（鱼）、
Chlorovirus（藻）、European bat lyssavirus、Varicellovirus suidalpha1、Backyardiganvirus（噬菌体）。

**根因**：`merge_to_ref.py` 对新 taxid **没有任何宿主/分类学校验**（原文件 grep `Host|plant` 零命中），
Full 里有什么就收什么。而上游 `U1_incremental_update.py` 的 L3 判据按 **科级祖先** 匹配
`KNOWN_PLANT_VIRUS_FAMILIES`，跨界的科（Phenuiviridae、Rhabdoviridae、Partitiviridae）
会把动物/真菌成员一并放行；QC 对专利序列的过滤也未覆盖本轮新记录。

**修复**：在 `merge_to_ref.py` 的「新 taxid」入口加闸门 `plant_gate()`，判据分两级：
1. 物种在 VMR → 看 `Host source`，含 `plants`（含 `plants (S)`）才放行；
2. 不在 VMR（未分类新病毒）→ 看 GenBank `/host`：任一条命中非植物黑名单即拦；
   无命中则放行并标记 `host_unverified` 供复核。
VMR 索引同时按 `Species`（ICTV 双名）与 `Virus name(s)`（俗名，分号分隔）建键——
只按双名匹配会漏掉 `Heartland virus`（VMR 双名为 `Bandavirus heartlandense`）这类俗名，
首版实现曾因此放过 3 条 Heartland。

**边界**：闸门只作用于「新 taxid」，既有 Ref 物种行为不变，避免改变已发布数据的构成。

**验证**（隔离目录 `PVDB_DATA_DIR`，连跑验证幂等）：
- 无闸门：新增 106 条（含 16 条 SFTSV 等）→ 9,288 行
- 首版闸门（仅双名索引 + 黑名单）：新增 61 条，仍漏 3 条 Heartland + Bunyamwera/Sagiyama
- 最终版（双名+俗名索引）：**拦截 41 个非植物 taxid，放行 47 条，人畜/藻类病毒 0 条**
- 放行清单全部为植物相关：Cucumovirus CMV、Begomovirus、两个卫星、
  Grapevine-associated（7 种）、Rice Tombus-like、Soybean leaf-associated、
  Sanya/Guiyang plant-associated、Erysiphe necator（小麦白粉病相关）等
- 产物自检通过；`pytest tests/` 17 passed, 1 skipped

**未执行**：未在真实 `docs/data/` 上跑 merge（会向已发布 Ref 增加 47 条）。需人工确认后执行。

## [2026-11-12] — 修 6 项管道级缺陷：增量路径缺分类/规范层、crosswalk 计数口径、属长完整性判定

**背景**：对 `Plant_Virus_Ref.Info.tsv` 做系统性体检，查出 6 类互相独立的缺陷。逐一溯源后确认**全部由管道流程引起**，而非数据本身问题；若只修数据，下一轮增量会原样复发。本轮同时修数据与修管道。

### 根因：月度增量路径绕开了 F2 分类与规范层

`run_all.sh`（全量重建）有 `F2_classify_segmented.py`（阶段 F）与 `lib/build_segment_canonical.py`（规范层），
但 `monthly_update.sh` 的流程是 `U1_incremental_update.py → merge_to_ref.py`，**从未调用这两步**。
`U1_incremental_update.py` 全文不含 `Category` 字样，直接 append 到 `Plant_Virus_Full.Info.tsv`（21 列，本身也没有 Category 列）。
后果：增量行无 `Category` / `Segment_std`，而 `merge_to_ref.py` 只在「新记录」路径用简化两值规则兜底（`:167-169`/`:187-189`），
已存在的空值行走 `:171-172` 原样保留 → 缺陷进入 Ref 后永久滞留。

### 数据修复（`docs/data/Plant_Virus_Ref.Info.tsv`，9183 → 9182 行，29 列不变）

新增 `1.Prepare_plant_virus_pipeline/audit/repair_ref_info.py`（幂等；缺列时自动新建 Category/Segment/Segment_std）：

| 缺陷 | 修复条数 | 处理 |
|---|---:|---|
| D1 `Category` 为空 | 265 | 按 F2 优先级链重算（标题基因级 > partial genome > 完整 > CDS 词 > 其他） |
| D2 有 `Segment` 缺 `Segment_std` | 122 | 复用 `lib/build_segment_canonical.py` 的 parse_label/render（不重写规则），风格取 Taxid 内主导 |
| D3 判分段但无段标签 | 57 | 21 条从 `GenBank_Title` 补段；36 条标 `Segment=unknown` 但**保留原 Category**（改判 Segmented_unknown 会丢掉「该序列自身完整」这一事实，属信息降级） |
| D4 判非分段却带段标签 | 8 | `Category` 前缀翻为 `Segmented`，保留完整度后缀 |
| D5 `Species_ICTV` 为空 | 1 | `S68164.1`（Taxid 12234 为 Tobamovirus 属级节点）剔除 |

修复后自检全零：Category 空 265→0、真实段名缺 std 122→0、未标注分段无标签 57→0、非分段带段标签 8→0。
`Segmented_Complete` 3503 → 3512（未发生信息降级）。

### 管道修复

1. **`monthly_update.sh`**：U1 之后插入「Phase 3.5 分类/规范层回填」（对 Full 层就地补 Category/Segment_std），
   merge 之后插入「Phase 4.5 Ref 层复核 + 派生表重算」（repair 幂等复核、crosswalk 三计数列重算、属长汇总重算）。
   把缺陷拦在进入 Ref 之前，而不是事后修。
2. **`merge_to_ref.py`**：
   - 新增**产物自检**（fail loud）：发现 Category 空 / Segmented 无段标签 / NonSegmented 带段标签即 `SystemExit(3)`，
     并打印修复命令。原实现静默放过，缺陷要等人工体检才暴露。
   - `os.rename` → `os.replace`：目标 `.bak` 已存在时 Windows 抛 `FileExistsError(183)`，月度任务重跑/补跑会崩在写盘前。
     已用连续两次运行验证幂等（第二次 0 新增、自检通过）。
3. **`audit/fix_crosswalk_counts.py`（新增）**：重算 `plant_virus_taxonomy_crosswalk.tsv` 的
   `Ref_records` / `Full_records` / `Complete_records`。原 `Complete_records` 只统计 `NonSegmented_Complete`，
   整类漏掉 `Segmented_Complete` → 分段病毒物种被误判为「无完整基因组」，覆盖率报告得出 509 个假缺口。
   重算后对账闭合：**基线 2637 = 有完整 2330 + 有记录无完整 274 + 无记录 33**。
4. **`oneoff_scripts/genus_length_v3.py`**：`is_complete()` 原只看 `Nuc_Completeness` 字段，与
   `merge_to_ref.py:15-19` 已修过的同一处 NCBI 误标同源 —— `"coat protein, complete cds"` 类基因级记录被当完整基因组。
   实例：`Crinivirus` 非节段均值一度被压到 756 nt（实为 `AY422070.1` 外壳蛋白基因）。
   已对齐 `effective_completeness` 口径（标题基因级优先 + `Category.endswith('_CDS_Fragment')` 直接排除）。
   重算 32 个属变动，Crinivirus 非节段恢复为空、节段均值 8015、全基因组 16563。

### 核查后确认「不是缺陷」的（避免重复排查）

- **Pseudoviridae 排除正确**：33 种中 22 个标 `plants`，实为 Ta1 / BARE-1 / Tnt1 / Hopscotch / Opie-2 / SIRE1 / ToRTL1 等
  植物 LTR 逆转录转座子（基因组重复序列，拷贝数上千）。纳入会大量吸附宿主转录本 reads，破坏丰度语义。
  `Plant_Virus_Full.Info.tsv` 与 Ref 中 `Pseudovirus|Sirevirus|Hemivirus` 命中均为 **0**，从未采集。
- **913 条 `VMR_Family` 为空是正确表示**：这些物种名在 VMR 全库 17,554 种中零命中，属未分类病毒，不得填 `Unclassified` 之类伪值。
- **Birfovirus / Weothlivirus 非「纯植物属」**：VMR 标 `plants (S)`（environmental isolation，宿主未确证），
  且同属物种为 ssRNA phage（Atkinsviridae / Solspiviridae 是 2024 年从 Leviviridae 拆出的噬菌体科）。维持排除。
- **`plants (S)` vs `plants`**：VMR 全库 68 条 `plants (S)`。基线若用 `Host source == "plants"` 精确匹配会全排除。
- **属级纯度**（本地 212 属）：PurePlant 182 / Mixed_PlantDominant 7 / Mixed_PlantMajority 11 /
  Mixed_NonPlantDominant 11 / PureNonPlant 1。属级过滤有效：29 个混合属仅混入 3 个非植物物种
  （`Alphaendornavirus vitis` 真该删——葡萄内生**真菌**病毒；`Betacytorhabdovirus yerbamate` 与
  `Laulavirus gammaviticulum` 是 VMR 宿主标错）。属级纯度表见 `docs/data/genus_host_purity_20261112.tsv`（4,149 属）。
- 唯存疑：`Koshovirus sonchi`（Pestiviridae，宿主苦苣菜，属内 1/1 plants）。动物科里的植物宿主成员，
  需查 `BK062903` 提交信息与文献，不能按规则推断。

### 验证

- 注入缺陷测试（3 条 Category 空 + 2 条 NonSegmented 带段标签 + 2 条 Segmented 无标签）：自检正确报 3/2/2，
  repair 扫平后自检 PASS。
- Full 层（211,379 行 × 21 列）实测：新增 Category 列后全量分类，D1 211,378 / D2 227 / D3 29+31，自检全零。
- `merge_to_ref.py` 隔离目录端到端：第一次 新增 101 + 补段 3 → 9,288 行，自检通过；第二次幂等 0 变更。
- `pytest 1.Prepare_plant_virus_pipeline/tests/` → 17 passed, 1 skipped。
- 报告与明细：`docs/data/ref_info_repair_report.md`、`ref_info_repair_detail.tsv`（逐条前后值 + 依据）、
  `plant_virus_gap_recount_20261112.tsv`（274 `no_complete` + 33 `no_record`）。

### 生效范围

`1.Prepare_plant_virus_pipeline/merge_to_ref.py`、`monthly_update.sh`、
`audit/repair_ref_info.py`（新增）、`audit/fix_crosswalk_counts.py`（新增）、`oneoff_scripts/genus_length_v3.py`、
`docs/data/Plant_Virus_Ref.Info.tsv`、`plant_virus_taxonomy_crosswalk.tsv`、`genus_length_summary.tsv`。
备份：`*.bak.20261112`。服务器部署与 cron 生效未执行。

### 残留

- 5 张分类快照表（`genus_genome_summary` / `family_segmentation_summary` / `genus_master_summary` /
  `genus_molecule_summary` / `family_molecule_summary`）**无生成脚本**，全仓库仅 `19.api_gateway/registry.py` 引用。
  已核实 `SegEvidence` 计数偏旧但**分段结论零翻转**，结论可用、计数器不可当权威。
- `Family_Molecule_Summary.Conflict` 列同名异义：属级为布尔 0/1，科级为计数（有行值 103）。
- 33 个零记录物种中 5 个 VMR 明确给了登录号（`Phytoreovirus vulnustumoris` / `Blunervirus paulowniae` /
  `Tenuivirus echinochloae` / `Tymovirus theobromatis` / `Potyvirus batatamaculae`），为采集漏采，属可修；
  其余 28 个 VMR 原文写 `No entry in GenBank`。

## [2026-11-11] — 分类学层新增 5 个数据集：节段/拓扑/Baltimore/分子类型/suvtk 对比

**背景**：本轮完成植物病毒科属的节段（segmented）、基因组拓扑（linear/circular）、分子类型与 Baltimore 分类分析，并与 suvtk `genome_types.tsv`、`segmented_viruses.tsv` 逐科逐属对比（suvtk 只作旁证，以本地判定为准）。此前结果只落在 `docs/data/*.tsv`，未进入 API 网关的可查询数据集。

**新增数据集（`19.api_gateway/registry.py`，taxonomy 模块）**
- `taxonomy.segmentation` — `docs/data/segmentation_suvtk_compare.tsv`，258 行（46 科 + 212 属），本地节段状态 vs suvtk VMR-exemplar 比例；主键 `Taxon_ID`。
- `taxonomy.genus-master` — `docs/data/genus_master_summary.tsv`，212 属的节段 + 拓扑 + Baltimore + 主要分子类型 + 节段置信度/suvtk 对比；主键 `Genus`。
- `taxonomy.genus-molecule` — `docs/data/genus_molecule_summary.tsv`，212 属的分子类型/Baltimore 明细与冲突计数。
- `taxonomy.family-molecule` — `docs/data/family_molecule_summary.tsv`，46 科 + 未定科的分子类型、ICTV Genome、suvtk 预测与冲突计数。
- `taxonomy.begomovirus-components` — `docs/data/begomovirus_component_evidence.tsv`，466 个 Begomovirus 种的 VMR exemplar DNA-A/DNA-B、本地段记录与证据等级。

**口径**
- 科级节段：14 Segmented / 24 NonSegmented / 8 Mixed；Geminiviridae 仍为 Mixed（Begomovirus、Oleurovirus 节段，16 个属非节段）。
- 属级节段：54 Segmented / 158 NonSegmented；Begomovirus 按属级多分体口径记 Segmented，属内单分体物种在 `taxonomy.begomovirus-components` 中逐种说明。
- suvtk 的 `segmented_fraction` 基于 VMR exemplar accession 冒号数，系统性低估（6 科、15 属），且存在 `Ourmiavirus` 误挂 `Botourmiaviridae` 的父级错误；以本地表为准。

**追加（同日）：属级基因组长度**
- 新增 `taxonomy.genus-length` — `docs/data/genus_length_summary.tsv`，195 个有 complete 记录的属：非节段口径（whole-genome avg/median/min/max，145 属有数据）+ 节段双口径（段级平均段长 + 物种级求和全基因组 avg/min/max 与段数/物种，53 属有数据）。
- 段核心归一：RNA1/S1/DSRNA1/BBTV-R/DNA-U1 变体合并；卫星/功能命名（RNA-CP/TGB/rep）/accession 样式段名剔除；L/M/S 与 RNA1/2/3 同物种合并；数字与 DNA-* 双命名并存保留 DNA-* 套（Babuvirus musae）；Begomovirus I/1→A、DNA-U* 剔除。
- 口径示例：Potyvirus（非节段）9,816 bp；Tobamovirus 6,453；Mastrevirus 2,723；类病毒属 247–422 bp；Begomovirus 双口径（单分体 2,741 / 双分体求和 4,091）；Orthotospovirus 16,144（3 段）；Fijivirus 27,592（9.2 段）；Phytoreovirus 25,276（12 段）。
- 脚本 `oneoff_scripts/genus_length_v3.py`；报告 `docs/data/genus_length_report.md`；partial 记录与噪声记录已排除/标注。
- 与 MMPV-RNA 项目 `genus_lens_v2.tsv`（673 属，±15% 判定参考：节段属取最短完整段组 min、非节段取均值）交叉对比：192 个共同属，非节段 138 属中位比 **1.000**、节段 54 属中位比 **0.973**（MMPV=min vs 本表=mean 口径差）；20 属差异>10% 全为口径差，其中 Olpivirus/Mersevirus/Stralarivirus/Oryzavirus 等的 MMPV min 已被其自身 REPORT 标记为不完整段组污染。对比表 `docs/data/genus_length_vs_mmpv_v2.tsv`。

**验证**
- `DatasetStore` 懒构建 6 个 SQLite 缓存并查询成功：行数 258 / 212 / 212 / 47 / 466 / 195；过滤、数值排序、主键详情均通过。
- Flask test client：`/api/v1`、`/api/v1/taxonomy/segmentation`、`/api/v1/taxonomy/genus-master?segmentation=Segmented`、`/api/v1/taxonomy/segmentation/Genus:Begomovirus` 均 200；目录页已列出 5 个新端点。
- `19.api_gateway/README.md` 数据集计数更新为 65（含本次 5 个；原 48 已过期）。
- 服务器部署与 nginx 缓存刷新未执行。

**生效范围**：`19.api_gateway/registry.py`、`19.api_gateway/README.md`、`docs/data/segmentation_suvtk_compare.tsv`（新增 Taxon_ID / suvtk_Fraction_Num）、`docs/data/segmentation_suvtk_comparison.md`。详见 `docs/data/segmentation_suvtk_comparison.md`。

## [2026-11-09] — PVDCDB 症状层并入：4,831 病害、4,870 条病害–症状映射、15 个标准症状类

**背景**：用户追问 PVDCDB（dpai.ccnu.edu.cn/PVDCDB）的症状描述是否已吸收。核对 `reports/PVDCDB_ABSORPTION_20261103.md`：此前只吸收了设计，数据层明确“不复制”，病害–症状映射仍标 🟡。本次补上。

**关键发现：PVDCDB 没有症状文字描述**
- `symptom_full/*`、`integrated_symptom/*` 等症状实体接口全部 404；
- `integrated_disease_full/get_item_show` 只返回名称、图片 URL 与计数，无正文；
- 实际症状层 = **15 个标准类**（`AVD-S00002`–`S00016`）+ **4,870 条映射**，全部 `disease_name_rule_mapping`（按病名规则推断），其中 1,757 条 `unspecified`（36.08%）。
- 站点 `entity_counts` 声明 16 类，实际出现在关系中的是 15 类（`AVD-S00001` 无映射），如实记录。

**抓取（`31.disease_entities/fetch_pvdcdb.py`）**
- 4,831 病害、4,870 病害–症状、12,937 病毒–病害；必须带浏览器 UA/Referer，裸 urllib 会 403；缓存 `data/pvdcdb/raw/`。

**构建（`31.disease_entities/build_pvdcdb_symptoms.py`）**
- 15 类症状双语标签 + 与本地 76 词症状词表的对应（10 类有对应，束顶/产量损失/未指明留空）；
- 91 条精确病名匹配并入新发布层 `docs/data/disease_index_curated_v5.json`；7 条同名歧义不合并；4,733 条保持 PVDCDB-only；
- 未采用病毒名 join（581 条候选）：PVDCDB 病毒名带株系/分离物后缀，会过度关联。

**API / 页面**
- 新增 `/api/v1/pvdcdb/stats`、`/symptoms`、`/diseases`、`/diseases/{AVD-D id}`。
- `/api/v1/diseases` 读时优先级 v5 > v4 > v3 > …；`source=PVDCDB` 过滤；`q` 检索覆盖 PVDCDB 症状标签。
- `/diseases/` 抽屉新增 “PVDCDB standardized symptoms” 区块（症状 chips + 规则推断声明）。

**验证**
- 15 类/4,870 映射/91 匹配统计与源站 `entity_counts` 对账；API 4 个新端点 200；页面 JS `node --check` 通过；23 个既有测试通过。
- 服务器部署与 nginx 缓存刷新未执行。

**生效范围**：`31.disease_entities`、`docs/data/pvdcdb_symptom_index.json`、`docs/data/disease_index_curated_v5.json`、`docs/diseases/`、`19.api_gateway`。详见 `31.disease_entities/PVDCDB.md`。

## [2026-11-09] — PlantPAD 病毒病害内容并入病害层：18 个模块、1,459 张症状图、379 病害 / 512 链接

**背景**：原病害层（PVDB-D）只有“病名 + 病毒共现链接 + 出处句”，没有症状、传播、发病环境、越冬、防控、检测等内容字段。PlantPAD（贵州大学，plantpad.samlab.cn）对 46 条病毒病维护了完整正文，需要抓取并入。

**抓取（`31.disease_entities/fetch_plantpad.py`）**
- 站点为 Vue 渲染，直接调用公开 JSON API：`disease/type`、`disease/findById/{id}`、`disease/image/diseaseId/{id}`、`disease/image/{img_id}`、`config/morphologys.json`。
- 46 条病毒病记录、1,459 条图片明细（1,459 个唯一 URL）；全部落盘缓存（`data/plantpad/raw/`），支持断点续传与 `--refresh`。本次 1,552 次请求 0 失败。
- 图片可选本地镜像（`mirror_plantpad_images.py`，`10.virus_photos/data/plantpad_images/`，不入 git）；实测 1,457/1,459 成功（406 MB），2 个 URL 源站 404。COS URL 已做百分号编码，API `local_path` 仅在镜像存在时返回。

**模块化（`31.disease_entities/build_plantpad.py`）**
- 18 个模块：定义与类型、病原结构与传播、传播途径、发病期与环境、环境条件、病程发展、越冬、症状、病征、抗性、侵染机制、病原/寄主基因、检测、病害类型、化学/物理/生物/农业防治。
- HTML 去标签、引文编号与 URL 分离、JSON 数组字段展开；362 条去重引用；模块填充 42–46/46。
- 质量处理：PlantPAD 把 46 条全标为 `virus`，按正文重判为 33 virus / 6 fungus / 4 bacterium / 1 viroid / 2 unknown（11 条分歧逐条留证）；正文与病名一致性校验发现 1 条错配（271 玉米矮花叶病的正文是南瓜白粉病）、1 条正文为空。

**合并（`31.disease_entities/merge_plantpad_v4.py`）**
- 保守名称匹配（宿主词 + 通用词剥离后核心词集合完全相等且唯一）：8 条并入现有实体（Tomato yellow leaf curl、Tomato mosaic、Tobacco mosaic、Blueberry red ringspot、Wheat mosaic、Soybean mosaic、Leaf roll、Peach latent mosaic）。
- 28 条新建实体（`confidence=plantpad_record`，链接 `evidence_status=plantpad`）；9 条真菌/细菌记录放入 `plantpad_offscope`；1 条错配放入 `plantpad_quarantine`。
- 发布层 `docs/data/disease_index_curated_v4.json`：**379 病害 / 512 链接**。

**API / 页面**
- 新增 `/api/v1/plantpad`、`/api/v1/plantpad/stats`、`/api/v1/plantpad/{id}`、`/api/v1/plantpad/{id}/images`。
- `/api/v1/diseases` 读时优先级改为 v4 > v3 > v2 > curated > validated > scoped > raw；`evidence=supported` 默认纳入 `plantpad` 层；无病毒链接但有 `plantpad` 块的实体不再被默认视图丢弃。
- `/diseases/` 抽屉新增 PlantPAD 模块区（18 段正文 + 引文链接 + 图片来源/图注/记录 API），列表新增 `P n` 证据计数与 PlantPAD 来源筛选。

**验证**
- API 冒烟：4 个新端点 200；`/api/v1/diseases` 默认 356 条（22 条仅 candidate 链接的实体按原规则隐藏）、`source=plantpad` 35 条、`q=aphidtransmitted` 命中 PVY 实体。
- 页面 JS `node --check` 通过。
- 服务器级部署与 nginx 缓存刷新未执行。

**生效范围**：`31.disease_entities`、`docs/data/disease_index_curated_v4.json`、`docs/diseases/`、`19.api_gateway`。详见 `31.disease_entities/PLANTPAD.md`。

## [2026-10-30] — 全站搜索中文输入：别名索引接入中文别名（中文 → ICTV/NCBI 自动转换）

**背景**：要求全部模块支持中英文输入，中文自动转为 NCBI/ICTV 名称检索。实测 NCBI Taxonomy esearch 不索引中文（`烟草花叶病毒` 0 命中），转换必须在本地别名层完成；query.wikidata.org 在境内不稳定，故中文数据全部**构建期离线化**，运行时零外网依赖。

**数据（`docs/data/`）**
- `virus_names_zh.tsv`：中文病毒名 → ICTV 双名（`Zh_Name / English_Key / Kind / Target`）。合并了两批人工词典（104 种 + 23 属 + 12 科schema版，另有 64 行常见种/变体名追加，如 西瓜银斑驳病毒、竹花叶病毒、百合无症病毒 等），备份于 `*.bak_premerge_20261030`。
- `virus_names_zh_wikidata.tsv`：`scripts/build_virus_zh_names_wikidata.py` 从 Wikidata 按 P225 学名批量收割中文标签/别名（117 物种 + 95 变体，含繁体），WDQS 走 POST 分批（GET 长响应会被网络截断）。
- `virus_aliases.json` 重建后 12749 别名，其中中文约 287 行（stats `zh_rows`）。

**构建（`scripts/build_virus_alias_index.py`）**
- 中文段兼容两种列 schema（`zh_name/en_name/zh_alias` 与 `Zh_Name/English_Key/Target`）；每个中文名挂到其英文拼写已拥有的全部 canonical id，与英文查询解析到同一 ICTV/NCBI 对。
- 属/科级中文名（33 条）暂不挂载：索引为物种级，属→数百种的多目标展开会误导检索，留待属级语义单独设计。

**验证**
- `tests/test_virus_names.py` 新增中文用例（13 passed）：`烟草花叶病毒→Tobacco mosaic virus`、`番茄斑萎病毒→Orthotospovirus tomatomaculae` 等。
- `tests/virus_search.test.js` 新增 3 条中文断言（18 passed），前端 trigram/token 索引对中文别名同样生效。
- `expand("番茄斑萎病毒")` 同时给出 `Orthotospovirus tomatomaculae` 与 `Tomato spotted wilt virus`，SQL LIKE 两种命名体系均可命中。服务器级（各模块起服务实测）未执行。

**生效范围**：所有已接 `virus_names` 的后端（3/4/6/7/12/13/19）与已挂 `virus-search.js` 的前端（7/8/10/11/14/15/docs）自动支持中文；nginx 静态缓存 ≤1h 后全量生效。属级中文（`双生病毒科`）与 `6.knowledge_rag` 内置 `ZH_TERM_MAP` 可在后续迭代中切换到本索引。

## [2026-10-28] — Knowledge RAG：可观测检索链路 + 文献卡片 + SSE + 四工具 Agent

**背景**：用户要求检索像参考 Agent 一样展示思考过程，并把论文结果做成文献卡片，回答排版要美观；随后要求接上病毒档案、引物、结构、文献四个工具。原 `/knowledge/` 只有纯文本答案 + sources 列表，检索过程、证据强度、论文元数据都不可见。

**后端（`6.knowledge_rag/api_server.py`）**
- `/query` 与新增 `/query/stream` 统一返回 `trace[]`：`received → relevance → retrieval → hits → evidence → generate → reasoning → citations`，每步带 `label / detail / ms`；`generate` 区分同步/流式与成功/失败。
- 新增 `literature[]`：Papers 片段拆成 `title / abstract / year / journal / doi / pmid / virus / host / ref`，按 DOI/PMID/标题去重；`/search` 的 Papers 结果也带 `paper` 结构。
- `/query/stream` 用 SSE 输出 `step | delta | reasoning | done | error`；`reasoning_content` 单独走 `reasoning` 事件；生成失败/无 Key/无结果都会先存会话再返回。
- 引用校验 `citation_valid / invalid_citations` 进入响应；`trace` 里也有一条 citations 步骤。

**前端（`PAGE`）**
- 左侧检索：Papers 结果显示文献卡片（期刊/年份/病毒/宿主/DOI/PubMed/S2），摘要可展开；结果头加“AI 深度回答”按钮。
- 右侧 AI：思考过程面板（实时步骤、耗时、证据覆盖率、模型推理折叠）、Markdown 回答（标题/列表/表格/引用芯片）、文献卡片、References 折叠。
- 引用 `[N]` 可点击跳到对应文献卡片；回答完成后自动定位到消息顶部，避免只看到答案末尾。
- 桌面单栏 560px 侧栏；≤1120px 改为单列，移动端顺序为“搜索框 → AI 面板 → 结果”，避免要滑过全部结果才能提问。

**结构化工具（2026-10-28 续）**
- 按问题自动调用 API v1 网关：`search_virus_profile`（`/search?type=virus`）、`search_primers`（`/primers/catalog`）、`search_structures`（RVPSD + UniProt）、`search_literature`（`/literature/curated`，回退 `literature.papers`）。
- 实体来自 KB 命中的 DPV/ICTV 标题（跳过 `-viridae/-virinae` 科级报告）；KB 未命中时抽 `... virus` 名称或大写缩写。工具名、参数、耗时、命中数全部进入 `trace`（`tool_plan` + `tool_*`，前端用齿轮图标区分）。
- 新增 `tool_cards`：病毒档案（分类/宿主/各模块计数/深链）、引物（Pair_ID、Fwd/Rev、Tm、GC、产物、方法）、结构（模型、pLDDT、宿主）。文献仍走 `literature[]` 卡片，`[N]` 引用可跳转。
- 工具片段以 `[N]` 进入同一 prompt；`evidence.tool_fragments` 记录数量，KB weak 且工具片段 ≥2 时提升为 strong（`boosted_by_tools`），避免有引物/结构实证却拒答。
- 失败降级：首个连接失败即停止后续工具，trace 标 warn，答案继续走 KB；`PVDB_TOOLS_ENABLED=0` 可关闭，`PVDB_API_URL` 默认直连 `127.0.0.1:5010`（不走 nginx 限流），`PVDB_TOOL_TIMEOUT` 默认 3s。
- 实测 CMV：档案 13 primers / 8 structures / 166 papers；引物 119 对取 5 对（qPCR 81–136 bp）；结构 136 个 RVPSD 模型（top pLDDT 94.4）；文献 6 篇 2025–2026；trace 12 步 / 385 ms / 4 tools。

**首页全局检索（2026-10-28）**
- 保留即时匹配；结果底栏 `✦ Ask AI` 与 `Ctrl/Cmd+Enter` 改为在首页下拉内原地请求 `/knowledge/query/stream`，不再跳转。
- 无即时匹配时也保留 `✦ AI 深度回答` 入口；`Back to results` 回到即时结果，`Open in Knowledge` 打开完整页。
- 共享渲染器 `docs/lib/agent-search.{js,css}`：trace/齿轮工具步骤、Markdown 回答、档案/引物/结构卡、文献卡、References、引用跳转、复制。
- 面板打开时隐藏右下角浮动 AI 与语言按钮；点击外部/Esc 取消流式请求。
- nginx 为 `/knowledge/query` 与 `/knowledge/query/stream` 增加精确 `limit_req`（`pvdb_llm` 30 r/min），补上原先只写在注释里的限流。
- Playwright 实测桌面/移动：首页下拉内 3 工具卡 + 7 文献卡、11–12 步 trace、无横向溢出。

**部署**
- `plant-virus.conf` 的 `/knowledge/` 增加 `proxy_buffering off / proxy_cache off / HTTP/1.1`，否则 SSE 帧会被 nginx 缓冲到回答结束。
- 首页全局检索下拉底栏增加 `✦ Ask AI`，深链到 `/knowledge/?aq=<query>`（无 JS 时的回退）。
- 工具后端依赖 `api-gateway.service` (:5010)；未启动时知识库回答不受影响。

**验证**
- `6.knowledge_rag/tests`：37 passed（trace 契约、流式契约、Papers 卡片、DOI 去重、工具计划/实体抽取/片段编号/卡片合并、工具失败降级、注入 LLM 的同步与流式生成）。
- Playwright 实测桌面 1440px / 移动 390px：检索卡片、思考过程、四工具 trace、档案/引物/结构卡片、文献卡片、引用跳转、会话历史均正常。
- 真实 API 网关联调：CMV 查询返回 3 张工具卡 + 9 张文献卡（3 KB + 6 工具），工具耗时 54–132 ms。

## [2026-10-27 深夜] — 照片图库第三轮：OA 论文 PDF 通道（3,155 → 3,183 行，覆盖 528 → 554 种）

**背景**：用户要求"剩下 4,570 个缺口病毒里想办法去解决"。本轮把「检索文献 → 定位 OA PDF → 抽图 → 按图注归属」这条链打通，同时系统排除了三条不可用通道。

**新增通道（OA 论文 PDF）**
- `_probe/add_gap_aliases.py`：从 `Plant_Virus_Ref.Info.tsv` 的 `Species_NCBI / Virus name(s) / Species_Canonical` 建文献别名并去掉 GenBank 分离物后缀——ICTV 双名在文献里检不到（论文用常见名），4,570 个缺口病毒里 4,196 个拿到了别名。
- `_probe/harvest_oa_pdfs.py`：EPMC 用 `("别名1" OR "别名2") AND OPEN_ACCESS:Y` 检索 + Unpaywall 定位 OA PDF + 下载 + `--extract` 抽图抽图注；2,765 个目标产出 **180 个 PDF / 159 个病毒**，抽出 **1,687 条图候选**。
- `_probe/ingest_oa_gap.py`：图注必须点名目标病毒（整名/别名/全文缩写）**且**含症状词**且**含植物器官词，排除图表/分子图/介体图/地图；图 ≥40KB、短边 ≥250、白底率 ≤0.55、饱和度 ≥0.10、sha1 去重。入库 **28 张 / 26 个病毒**（`source="oa_pdf"`，图存 `docs/data/oa_gap_photo/`）。
- `_probe/prune_oa_gap.py`：人工复核剔除 4 张"地图/图表主体"的混装图，理由逐条留在脚本里。

**排除的通道（避免以后重走）**
- PMC / EPMC 图片直链：`bin/…` 403 或返回 HTML；正文页是 20KB 反爬页；旧 OA 打包接口 `oa.fcgi` 已 404。
- DPV 站点当前整体 500（首页与 showdpv 均 500/0 字节）。**注意：现有 1,230 张 DPV 图只来自 dpvno 4–422，423 之后从未抓过**，站点恢复后是最大的高精度增量。
- EPMC fullTextXML 可用（200，含 `<caption>` 与图 href），但图片本体仍须从 PDF 取。

**数据与口径**
- `docs/data/unified_gallery.json` 3,155 → **3,183 行 / 860 病毒**；来源计数 DPV 1,230、EPPO 925、Book 432、pdf 347、pdf_sym 124、oa_photo 45、**oa_pdf 28**、Open-i 28、PDF 13、web_photo 11。
- `scripts/build_global_index.py` 重跑：`platform_stats.symptom_photos` 3,155 → **3,183**（其余键不变）。
- `_probe/refresh_crosswalk_flags.py` 重跑：`in_photo_db` 506 → **532**。
- `20.coverage_audit/audit_coverage.py` 重放：`has_photo` 528 → **554**（10.9%）、`gap_photo` 4,570 → **4,544**。
- `docs/photos.html`（4 处）与 `docs/index.html`（2 处）的硬编码 3,155 → 3,183；`COVERAGE_REPORT.md` 的 528/4,570 → 554/4,544。
- `analysis/audit_20261027/FIXES.md` 新增 §10（四通道结论、漏斗、四轮门禁、前后对比、为什么封不住 + 三条非爬虫通道）。

**修掉的两个真 bug**
- 图库去重用 40 位 sha1 去比 12 位 `photo_id` 后缀，永远不相等 → 同批图重复写入 21 行；改为按 `sha1[:12]` 比对并按 `photo_id` 清理。
- `extract_pdf()` 写文件失败是 `except: continue`，输出目录不存在时整篇 PDF 静默返回 0 张。

**未做**
- DPV 423+ 待站点恢复；机构订阅与用户上传通道未开工；剩余 4,544 个缺口病毒在"严格图注归属"下已接近该通道上限（有论文记录的目标只有 819 个）。

## [2026-10-27 夜] — 照片图库扩到 3,155 行 / 837 病毒（覆盖 528 种）

- 图库 `docs/data/unified_gallery.json`：3,104 → **3,155 行**、801 → **837 个病毒**；覆盖审计 `has_photo` 495 → **528**（占 5,098 的 10.4%），`gap_photo` 4,603 → **4,570**。
- 通道一（本地 PDF 缺口重映射）：`21.symptom_harvest/out/pdf_all/manifest.jsonl` 15,363 张里 `is_symptom=635`，用 `Species_NCBI→Species_ICTV` 映射回 5,098 物种轴后落在"无照片"物种上的 35 病毒 / 62 张 → `_probe/ingest_pdf_gaps.py --apply` 并入 **51 张 / 34 病毒**（重叠 4 张去重）。
- 通道二（网页 `<figure>`）：复用症状语料里已抓过的页面池（4,560 病毒 / 43,513 URL），`_probe/pool_photo_urls.py` 建池 + `_probe/harvest_figures_urls.py` 抓图，**只收图注点名该病毒**的图。
- 通道三（Wikimedia Commons + en.wikipedia 条目图）：`_probe/harvest_wikimedia2.py`，用文件名/分类点名病毒作归属证据；`upload.wikimedia.org` 在本机被重置，改走 `commons.wikimedia.org/w/thumb.php?f=…&w=1200` 代理下载。
- 清洗：`_probe/ingest_web_photos.py` 三重门禁（图型 HARD 正则、介体/昆虫 VECTOR 正则、症状词 + 植物部位），只允许整名 / 去尾缀名 / ICTV 种加词做匹配键（禁用常见名末词，`dwarf` 会误配 BYDV）；并入 11 张 / 8 病毒，`source="web_photo"`。
- 质量修正：人工读图剔除柱状图/电泳图/检出法示意图 11 张（含 Capulavirus 的"发病率"柱状图）；70 张 PNG/WebP 字节与 `.jpg` 扩展名不符的图统一转成真 JPEG。
- 站内：`docs/photos.html`（4 处）与 `docs/index.html`（2 处）的 `3,104` → `3,155`；`platform_stats.symptom_photos=3155`、`site_stats` 同步。
- 结论：**对冷门病毒，严格归属原则下的照片上限已接近**——gap 中 `ref_records>=20` 仅 27 种、`>=10` 60 种；若要再上量，只能放宽到"页面级归属"，会引入错挂（本轮已举证 6 例，故未采用）。

## [2026-10-27 晚] — 分层真实检索落地 + 介体再 +9 行

- 用 DEEPSEEK_API_KEY 跑通 --stratify：437 检索（vector 100 / host 100 / detection 50 / management 30）、428 次 search、26 次 fetch，免费窗口内 0 元；search_results.tsv 394→553 行。
- 抽取：extract_assertions.py --allow-unstructured-facts → 122 条断言 / 116 条结构化事实（vector_taxon 31 / transmission 22 / assay 23 / host_taxon 40）；
reconcile_internal.py → new 113 / duplicate 3 / conflict 0。
- 落库：新增审核台账 20.coverage_audit/supplement/facts_review.tsv（50 行：accept 12 / skip 38，逐条理由）+ 生成器 _probe/make_facts_review.py；apply_facts.py --apply 落 9 行，virus_vector_host.tsv 2,083→**2,092** 行、病毒 674→**682**、介体 158→**164**、无宿主三元组 247→256；evidence_status 新增 9 条 database_only（无 DOI，EPPO 数据页）。
- 未落库（有台账）：host 40 条、detection 23 条在 out/facts_detection_pending.tsv；38 条 vector 事实因"媒介名只在引文里、vector_taxon 为空"跳过，留待下一轮抽取规则。
- 站内文案同步 2,083→2,092、674→682、158→164、247→256、1,858→1,866、889→897、1,228→1,084（=去 NA 的病毒-宿主对）。

## [2026-10-27] — 剔除非植物病毒，主分母 5,177 -> 5,098

- 新增权威清单 docs/data/nonplant_species.tsv（79 种）+ 逐条复核 analysis/audit_20261027/nonplant_review.tsv（203 条候选逐条判定 keep/rescue/exclude）。
- docs/data/species_crosswalk.tsv 5,177 -> 5,098 行；被删行原样留档 docs/data/species_crosswalk_excluded.tsv。
- scripts/build_global_index.py：物种轴与 platform_stats.species 同步剔除（5,171 -> 5,131 个 ICTV 物种；实体 5,091），全量序列计数 210,982 -> 210,886。
- 覆盖审计重放：分母 5,098，has_any_host 4,979（97.6%）、has_host_curated 4,752（93.2%）、has_vector 1,380（27.1%）、has_symptom 813（15.9%）、has_photo 495（9.7%）；gap_vector 3,718、gap_host 119、gap_photo 4,603。
- 站内文案 5,171 -> 5,131（help/index.html、help/reference.html）。

# Changelog

All notable changes to the Plant Virus Database Platform.

## [2026-10-27] — 补收成果落库主干 + 证据分级上产品（三库口径统一）

**背景**：`session-0d71e34d`（介体–宿主）、`session-02fffc13`（症状+照片）、`session-d5136b6a`（缺口检索）三个会话补收的数据此前只落在侧表，主表/审计表/产品三处口径互不一致：VIP-DB 侧表 2,071 行但产品仍是 1,375，症状表 4,324 行但门户仍写 2,975 张照片，三条 `in_*` 标志停在旧值，`platform_stats.json` 的 `vector_triplets` 实际是 merged 的归并关系数（1,774）而不是三元组行数。

**改动（按库）**：

1. **介体库 `8.plant-insect/`**
   - 侧表 696 条补收并入 `virus_vector_host.tsv`：1,375 → **2,083 行**，新增第 17 列 `eevidence_status`（legacy_unverified 1,375 / verified_fulltext 504 / verified_abstract 76 / weak 116 / database_only 12）。12 条 `database_only` 是 facts applier 新增且无 DOI 的行，已在表中可见、可按等级过滤，不再混入"已验证"。
   - `build_vector_db.py`：同一 (virus,host) 后续行的 DOI 并入 `doi_insect_all[]`/`doi_transmission_all[]`/`eevidence_statuses[]`，救回 297 条被去重键丢弃的 DOI；(virus,DOI) 对 812 → 1,008。
   - `supplement/audit_published.py`：去掉 `rows[n_old:]` 位置切片（旧逻辑在表变长后会选 708 行），改按 source_batch/manifest/set-diff 三路选行，三路都得到 696 行，与审计 json 一致。
   - 新增 `supplement/aapply_facts.py`（默认 dry-run，`--apply` 才写表）、`supplement/supplement_index.py`、`supplement/backfill_eevidence_status.py`（可重复跑）。
   - `vector_page.html`：新增 Evidence 列 + 6 类证据徽章 + 按等级过滤 + 现算图例；detail-row/空态 colspan 7→8。
   - `docs/network/network.json` 重建：`vh_triplets 2,083 / vh_viruses 674 / vh_vectors 158 / vh_hosts 468 / vh_no_host 247`；`virus_vector_merged.json` `total_viruses 1,858`、`vh_relationships 1,786`。
2. **症状库 `21.symptom_harvest/` + `docs/data/symptom_table.json`**
   - 516 条补收的 URL 全量并发复抓：verbatim 355（68.8%）/ partial 33 / unreachable 128；逐条写 `out/verified/recheck_516.jsonl`（含 match_ratio、checks、counts）。
   - `symptom_table.json` 4,324 行不变，新增 `evidence_grade`（A 89 / B 29 / C 388 / legacy 3,818）与 `verify_status`（verbatim 348 / partial 32 / unreachable 126 / none 3,818）。
   - 修正两处审计误判：① 首轮"3 抽 1 逐字不符"实为标点归一化噪声 + 审计自身 UA 被 403（换浏览器 UA 后整句逐字命中）；② `urllib.robotparser` 首条匹配即返回，把 agris 的 `Disallow: /` + `Allow: /search/*/records/` 误判为禁止，换 RFC 9309 最长匹配后 366 页中 204 个决策改变、全部为"误禁→放行"。
   - `out/verified/patch_skipped.json`：516 条 patch 有 506 落库、10 未落库（同名碰撞 4 + 空症状标签 6），逐条台账化；`stats.json`/`report.md` 由"两态恒差 10"改为可见三态。
3. **宿主库 `docs/data/host_analysis/`**
   - 确认 `virus_host_range.tsv` 是**整体错位一列**（`Host_Range` 装数字、`Num_Hosts` 装截断到 10 的列表、`Host_List` 才是完整列表），归位为 `Species Family Num_Hosts Host_List Host_Range Origin Evidence_DOI Lit_Edge_Count`。
   - `tools/apply_lit_hosts.py` 把 8,407 条 `infects_host` 文献边回写（病毒侧 6,310 命中 5,177 基座、宿主侧 5,764 解析，逐条在 `host_name_bridge.tsv`）；`tools/refresh_host_summary.py` 重算科级汇总。
   - 4,729 → **4,755 行**，宿主槽位 13,918 → **15,626**（3,713 个被截断的旧槽位恢复 + 1,708 个文献新槽位），has_any_host 5,024 → 5,040。

**口径与统计（同一脚本、同一分母 5,177 重放）**：

- `platform_stats.json` 改为现算：`vector_triplets` = `virus_vector_host.tsv` 行数（2,083），归并关系数另存 `vector_merged_relationships`（1,786）；`vector_virus_entries 1,858`、`vector_assoc_viruses 674`、`vector_routes_viruses 1,181`、`vector_lit_links 9,958`、`species 5,171`、`reference_records 9,183`、`symptom_photos 3,104`。
- `scripts/build_global_index.py`：`site_stats` 回写不再只覆盖 `core_counts()`（此前 vector_* 键永远判"无变化"）；`global_search_index.json` 重建 31,720 条。
- `docs/data/species_crosswalk.tsv` 标志重算：`in_symptom_db 350→783`、`in_photo_db 371→474`、`in_vector_db 1,304→1,342`。
- 覆盖审计（`20.coverage_audit/out/`）重放并新增植物口径列 `host_domain`/`vector_domain`/`plant_scope`：**介体 1,323→1,380、症状 352→813、照片 393→495、宿主 5,024→5,040**；gap_vector 3,854→3,797、gap_host 153→137、gap_photo 4,784→4,682。`pamirdb 4,728→4,666` 是参考库换 9,183 行后的口径位移，非数据丢失。
- `docs/` 全站数字刷新：`1,375→2,083`、`447→674`、`100→158`、`380→468`、`1,803→1,858`、`1,186→1,181`、`120→247`、`583→889`、`855→1,228`、`211,132→211,378`、`2,975→3,104`，共 60+ 处（含 `data-i18n` 中英双语属性）；改后全站旧值命中 0。

**验证**：`py_compile` 全通过；8.plant-insect 7 个 `test_*.py` + `verify_supplement.py` PASS、`qc_rows.py` FAIL 0；`/vector/` Flask test_client 200（10.3MB）且 `node --check` 通过；审计脚本 31 条离线测试全绿；`merged.json` 两次构建 SHA256 一致；宿主表"从备份单跑"与"反复重跑"SHA256 一致。

**未做**：生产部署（待批）、真实 DeepSeek 检索（无 API key，`--stratify` 方案已就绪）、非植物病毒是否从主分母剔除（待决策）。

## [2026-10-26] — Explorer 接入 Protein Structure：第 8 个标签 + 3D 查看器深链

**背景**：`/explorer/` 的 7 个面板（Profile / Data / Trends / Variation / Primers / Hosts / Vectors）此前与 `/structures3d/` 蛋白结构站完全独立——结构数据没有进入 Explorer，Explorer 也没有任何入口跳到某个物种/蛋白的 3D 模型。本次把两侧打通。

**改动**：
1. **`virus_explorer/app.py`**：
   - 启动时读取 `14.rvpsd_structures/webapp/data/structures_index.json`（线上 4,252 种 / 53,240 个模型），构建 `STRUCTURE_SPECIES` + 别名索引；路径可用 `VP_STRUCTURE_INDEX` 覆盖。
   - 物种名解析：Explorer 用 NCBI/ICTV 名（如 `Orthotospovirus tomatomaculae`），结构索引用常用名/毒株名（如 `Tomato spotted wilt virus (TSWV)`）→ 复用 `name_mapping.tsv` 的 NCBI↔ICTV↔常用名↔缩写映射 + 去括号规范化；同名多毒株条目按 `fas` 去重合并。
   - 新增第 8 个标签 `Protein Structure`（🧊）：覆盖卡片（模型数 / pLDDT 高 / 中 / 低）、蛋白表（Accession / Product / pLDDT / Host / 3D）、每行深链 `rvpsd.html?species=…&fas=…`；无模型物种给出结构门户 / 3D 浏览器 / Atlas / Foldify 入口。
   - 选择器只列确有模型的物种；默认优先左侧筛选锁定且被结构库覆盖的物种，筛选内无覆盖物种（默认筛选是 PSTVd 类病毒）时回落到 Explorer 记录数最多的覆盖物种；启动时预计算 `STRUCTURE_ORG_MODELS`，筛选联动不额外扫库。
2. **`14.rvpsd_structures/webapp/rvpsd.html`**：支持 `?species=<name>&fas=<fas>` / `?species=<name>&acc=<acc>` 深链——自动选中物种、选中蛋白并加载 Molstar；VAD 批次的 `vad_<acc>` 索引项自动映射到 `structures_vad/<acc>.pdb`；未命中时保留搜索词并提示。

**验证**：线上 `/explorer/_dash-layout` 显示 8 个标签；`structure-content` 回调返回 Citrus tristeza virus 模型表；`/structures3d/rvpsd.html?species=Cucumber mosaic virus&acc=AAA46396.1` 自动选中 CMV + 目标蛋白，Molstar 全原子加载成功；本地/线上均无回调报错。

## [2026-10-26] — 植物病毒口径收紧至"真正感染植物的病原"（48→42 科）+ VMR 引号解析 bug 修复

**最终基线**：**42 科 / 200 属 / 2,637 种**（原宽松口径 48/214/2,684）。Full 库覆盖 **42/42**、Ref 库覆盖 **42/42**——数据覆盖与名单完全吻合，KPI 满额，不再有"缺科"解释负担。

**第一轮（48→45）：分离来源不算感染**：ICTV VMR 的 `Host source` 字段中 `(S)` 后缀表示**分离来源**（从植物叶面/植物际/土壤分离到）而非被感染宿主。旧口径把 `plants (S)`、`phytobiome (S)` 也算植物，导致 3 个非植物病毒科混入：**Atkinsviridae、Solspiviridae**（Norzivirales 的 RNA 噬菌体，宿主 bacteria）、**Ambiguiviridae**（真菌相关，Erysiphe/Magnaporthe associated）。

**第二轮（45→42）：移除非病原意义的科**：逐科复核 45 科名单后确认 3 科不属于植物病原——
- **Metaviridae**（Athila/Del1/Tat4）、**Pseudoviridae**（Tnt1/Tto1/Tos17 等 22 种）：gypsy/copia 型**内源逆转录转座子**，整合在植物基因组内，无细胞外颗粒、无水平传播；ICTV 出于系统发生学纳入病毒分类，但不是感染植物的病原。
- **Pestiviridae**（仅 Koshovirus sonchi 1 种）：哺乳动物病毒科（猪瘟病毒所在科）；唯一记录 BK062903.1（Sonchus virus 1）系苦苣菜材料中检出的一条 TPA 序列，感染植物无证据。该记录**保留**在精选表中（ICTV 官方分类单元），仅不计入植物病毒科基线。
保留的灰色类群：卫星科（Tolecusatellitidae/Alphasatellitidae/Tomosaviridae/Tonesaviridae）、持久无衣壳病毒（Endornaviridae/Amalgaviridae）均属植物病原体系，ICTV 正式类群，维持收录。

**改动**：
1. `docs/phylo/build_taxonomy.py`：`PLANT_HOST_SOURCES` 收紧为 `{plants, invertebrates, plants}`；新增 `NON_PATHOGEN_PLANT_ELEMENT_FAMILIES = {Metaviridae, Pseudoviridae, Pestiviridae}` 并入科级黑名单。
2. `1.Prepare_plant_virus_pipeline/C4_clean_all_tsvs.py`：`PHAGE_FAMILIES` +Atkinsviridae/Solspiviridae，`FUNGAL_FAMILIES` +Ambiguiviridae，新增 `ENDOGENOUS_ELEMENT_FAMILIES = {Metaviridae, Pseudoviridae}` 并入 L4a（防御性；这两科本来就不会被 Viridiplantae 收录命中）。注意 **Pestiviridae 不入 C4 黑名单**——其唯一 Ref 记录有意保留。
3. **修复 build_taxonomy 隐性 bug**：`load_plant_species` 原用 `line.split('\t')` 手工切列，VMR 中含逗号的 Host source（如 `"invertebrates, plants"`）带引号存储、引号未剥除，导致该类记录**全部被静默丢弃**——Sedoreoviridae（水稻矮缩病毒所在科）、Spinareoviridae、Tospoviridae（番茄斑萎病毒所在科）曾因此漏判。改用 `csv.reader` 解析。
4. `docs/data/generate_dashboard_stats.py`：新增属级过滤（`meta.plant_genus_list`），KPI 属数与科名单同口径。
5. `U1_incremental_update.py`：新增 `NON_PLANT_FAMILY_BLACKLIST`（50 科，与 C4 联合黑名单逐科一致），`database_merge` 入库前拦截——此前增量查询按 `viruses[filter]+日期` 全量抓取、L1–L5 宿主判定无科级过滤，真菌/噬菌体/CRESS/内源元件病毒只要宿主谱系带 Viridiplantae 就会被月更误收，造成月度数据与全量重建漂移。
6. `monthly_update.sh`：新增 Phase 4.5（merge 后重跑 `generate_dashboard_stats.py`），修复月更后站点 /reference/ KPI 不刷新的缺口。
7. 站点数字统一：`docs/phylo/taxonomy_tree.json` 重跑（42 科/200 属/2,637 种），`dashboard_stats.json` 重生成（Full **42/42** 科、Ref **42/42** 科，属 198/200），`reference_index.html` kpi-note、`scripts/site_pages.py` phylo 描述、phylo 页 meta 同步为 42/200/2,637。

**Ref 46 科的由来（现已收口）**：旧宽松名单下 Ref 实际覆盖 46 科 = 48 − 缺 Metaviridae/Pseudoviridae（内源逆转录转座子科，GenBank 无独立病毒记录）；比 Full 多的 1 科是 **Pestiviridae**——唯一记录 BK062903.1（Sonchus virus 1 = *Koshovirus sonchi*），GenBank 原始记录 Family 列为空，仅精选表人工补了 VMR 归属。两轮收紧后 Full/Ref 均为 42/42。

**属级情况**：最终名单 200 属，两库覆盖 **198/200**。名单内未覆盖 2 属：**Magoulivirus**（本质为真菌病毒属，~50 种几乎全为 Botrytis/Fusarium/Magnaporthe 等真菌宿主，仅 *M. malus* 1 个植物种撑名单，其记录 MN386963 未进植物通道）与 **Betagymnorhavirus**（单种 Torreya virus 1，BK061818，ICTV 宿主标 plants 的真植物 rhabdo，TPA 记录未命中 Viridiplantae 收录通道）。**Lumovirus 已修**：精选表 MH425569 行的 VMR_Species/Family/Genus 等 6 列原为空（vmr_accession 匹配遗漏），已按 VMR 补齐（Geplanaviridae/Lumovirus），属覆盖 197→198。第一轮过滤曾剔除 11 属（3 个移除科的 8 属 + 仅凭 `plants (S)`/invertebrates 来源记录的 Epsilonourmiavirus、Rimosavirus、Somasatellite）；第二轮随名单移出 Koshovirus/Metavirus/Pseudovirus/Sirevirus 4 属。

**VMR 种级回填（同日第二轮）**：Ref 表曾 44%（3,983 条）记录 VMR_Family 为空——U1 月度增量兜底把 NCBI 组织名直接写进 Species_ICTV、未做 VMR 匹配。本轮：① 建立查找表 `docs/phylo/data/vmr_species_lookup.tsv`（17,554 种 + 别名共 35,431 键）；② 存量回填 Ref 2,966 条（256 条整段 VMR 字段 + 物种名规范化，2,710 条 taxid 继承补科）、Full 补 280 条科标签；③ **剔除 104 条非植物科记录**（Ambiguiviridae/Botourmiaviridae/Fiersviridae/Mymonaviridae/Phycodnaviridae 等黑名单科的残留）；④ U1 `database_merge` 内置 VMR 回填（入库即标注，未命中基线的非植物科直接拦截）。**发布口径变更：Ref 9,022 → 8,918 条 / 5,147 → 4,975 种 / 6,448 TaxIDs**（DATA_VERSION、NUMBERS.md、门户与 help 文案、build_global_index 注释同步）；属覆盖 198→199/200。

**KPI 口径调整（同日第三轮，用户定版）**：/reference/ 卡片去掉"Sequences 条数"，改为 **Species 6,448（去重 NCBI TaxID，不锚 ICTV 命名合并）/ Segmented species 1,929 / Non-segmented species 4,519**——节段/非节段按 TaxID 不重不漏二分，相加等于物种总数；Data Source 切换默认 **Ref DB 在前**。`generate_dashboard_stats` 新增 segmented_species/nonsegmented_species 字段（taxid 二分；记录数仍保留在 JSON 供核对）。Full 模式 Species 卡 = 6,555 TaxIDs。同轮新增双物种卡：**Species (NCBI) 6,448 / Species (ICTV) 2,240/2,637**（基线内精选库实际覆盖，全量模式 2,213/2,637）；DNA/RNA 物种卡暂不展示——1,192 个 TaxID（18%）缺 Molecule_Type2 标注（月度增量未走 E2/E3），补全后再上，避免新的"加不起来"；类病毒不单独设卡（45/45 全覆盖且均为 RNA，信息在对照表与分类树）。

**Molecule_Type2 归一化 + DNA/RNA 物种卡（同日第四轮）**：Ref/Full 表的 Molecule_Type2 混有 LOCUS 风格值（ss-RNA 569/ss-DNA 458/cRNA 276/ds-RNA 68/mRNA 42 等）与空值 421 条——归一化 Ref 1,416+421、Full 19,982+1,751，taxid 继承 3 条，按分类学事实补 2 条（PMWaV-7=Badnavirus dsDNA、Begomovirus ageravenae=ssDNA），Ref Type2 达 100% 标注。**新增 DNA/RNA 物种卡（TaxID 不重不漏二分）**：Ref DNA 2,654 + RNA 3,794 = 6,448；Full DNA 2,925 + RNA 3,630 = 6,555。U1 merge 入库即归一化（MOL_TYPE2_MAP）。

**VMR 定向补收（同日第五轮，用户定版执行）**：397 个"ICTV 有名、库里没有"的基线种核实——369 个（93%）是真植物病毒且 GenBank 有收录号（漏收根因：NCBI 宿主谱系标注缺口），28 个为文献命名无公共序列。执行：① 269 个已在库的 accession 物种名规范化（NCBI 老名 → VMR 正名）；② 50 个 Full 有行无序列的暂不入精选（等序列）；③ 247 条新序列（178 种，含 BK-TPA 202 条）从 NCBI 下载入 Ref+Full。**发布口径变更：Ref 8,918 → 9,165 条 / 4,975 → 5,154 种名 / 6,448 → 6,629 TaxIDs；ICTV 覆盖 2,240 → 2,587/2,637（98.1%）；属覆盖 199 → 200/200 满覆盖**。Full 211,132 → 211,378。全站文案同步。修复过程中 Ref/Full TSV 曾被追加脚本覆盖损坏，均已从服务器版本恢复并重放（最终 TSV↔FASTA 一致性校验通过）。

**第二轮补收（同日第六轮）**：第一轮后剩 49 种未覆盖——17 种的 accession 在 Full 表中被误标物种名（已修正 17 条并下载序列入 Ref），32 种经 NCBI esearch 核实**全世界无公开序列**（ICTV 从早年文献表型命名，如 Potyvirus daturae、Tymovirus melonis 等，属永久性分类学占位）。**发布口径变更：Ref 9,165 → 9,182 条 / 5,154 → 5,170 种名 / 6,629 → 6,631 TaxIDs；ICTV 覆盖 2,587 → 2,603/2,637（98.7%）**。剩余 34 个未覆盖 = 32 个全球无序列 + 2 个 WGS 噪声 accession，为永久性缺口。

**V1 定向补收固化（同日第七轮）**：把 VMR 定向补收写成幂等脚本 `1.Prepare_plant_virus_pipeline/V1_vmr_directed_collect.py`（基线种 × VMR 收录号 × 精选库缺失 → 批量下载入库；噪声过滤 NA/WGS；无缺失秒退），挂入 monthly_update.sh Phase 4.5——**月更自动补收，全量重建后也可手动跑一遍补回**（回答"补收记录会不会在管道里被冲掉"：月更链路 delnodes 只标记不删除、merge_to_ref 只增不删，均安全；唯全量重建会重置，故固化成本环节）。首次实跑补收 AB271783（Potyvirus ornithogali）。**发布口径变更：Ref 9,182 → 9,183 条 / 5,170 → 5,171 种名；ICTV 覆盖 2,603 → 2,604/2,637**。

**新增对照表**：`docs/data/plant_virus_taxonomy_crosswalk.tsv` —— 42 科范围全部 3,632 种（严格基线 2,637 + 同科关联 995）的 ICTV↔NCBI 逐种对照：Family/Genus/Species_ICTV、ICTV_ID、Genome、VMR_Host_source、In_strict_baseline、NCBI_Taxids/Names、Full/Ref/Complete 记录数；NCBI 侧有记录的 2,220 种。已注册 API 网关 `taxonomy.plant-crosswalk`；`taxonomy.plant-taxa` 描述计数同步为 2,837。

**备份**：`docs/phylo/taxonomy_tree.json.bak.20261026_loose48`（原 48 科）、`*.bak.20261026_strict45`（中间 45 科）、`docs/data/dashboard_stats.json.bak.20261026*`、`docs/phylo/data/plant_taxa.tsv.bak.20261026*`。

## [2026-10-26] — 媒介库（8.plant-insect）：修 5 项数据/文档/路由缺陷 + 站点口径纠错

`/relations/#vector` 背后的媒介-宿主库做了五处修复，并顺带纠正了站点长期错标的统计口径。

**① transmission_routes 全空（数据断链）**：本地 `wur_virus_full.tsv` 还是旧 7 列格式
（无 `modes`、无 `duplicated`），`build_vector_db.py` 的 `parse_routes()` 拿不到输入，
导致 merged JSON 里**全部 1,803 个病毒的 `transmission_routes` 都是 `[]`**，前端
"TransmissionMeans" 柱图与 facet 全空；同因 `refs` 退回旧 `' | '` 字符串解析，
`authors/citation/means/doi` 四字段全空。重跑 `scrape_wur.py` → `build_vector_db.py` 后：
**1,186** 个病毒有 routes、**2,927** 条 ref 带结构化 `means`。

**② Literature 标签无数据源**：`vector_host_lit.json` 与生成脚本从未入库，`lit_edges`
恒为 0，页面上 Literature 标签永远空。新增 `8.plant-insect/build_lit_edges.py`。
关键决策：线上已存在一份 **10,187 边**的产物（生成脚本未回传），规模远超本地 33,325 篇
摘要能抽出的量级——因此**以线上产物为基线、本脚本做归并增强**，而不是用弱实现覆盖强数据；
`--from-scratch` 可强制忽略基线。结果 **9,958 边**（`transmitted_by` 1,551 +
`infects_host` 8,407），覆盖 3,527 病毒 / 4,687 文献，`matched_to_curated` 从 3,658 提到
**5,952（+63%）**。

**③ README 失真**：`8.plant-insect/README.md` 声称把 "Vector or means of transmission"
拆成"媒介拉丁名 + 传播方式"（代码无此字段）；宿主数写 380（380 是剔除 NA 后的口径，
含 NA 应为 381）。已订正并补 Literature 章节。

**④ 两个入口并存**：`docs/lib/site-nav.js` 已指向 `/relations/#vector`，但
`vector_page.html` 一直缺顶层跳转脚本，`/vector/` 直接访问会落到独立旧页面。补上后
遵守三要素：`window.top===window.self`（iframe 内不跳，否则外壳套娃）、`?full=1` 旁路、
`location.replace` 不留历史记录。

**⑤ `.gitignore` 与 tracked 文件矛盾**：7 个文件里 5 个是"声明忽略却已 tracked"
（`.gitignore` 对已 tracked 文件完全无效）。**判断变更**：原打算 `git rm --cached`，
但实测这些文件合计仅 ~1 MB、而仓库 pack 已 **1.04 GiB**，删除只新增删除提交、不减少
任何体积——改为让 `.gitignore` 与实际状态一致并逐条注明保留理由。同时补了
`*.bak_pre_*` / `*.orig_vmerg_*` / `*.bak_oldfmt_*` 规则。

**下游断链修复**：`19.api_gateway/registry.py` 的 `vectors.wur` filter 未覆盖重建后新增的
`modes`（受控词表，72% 非空）与 `duplicated` 列，已补上并校验所有 filter/search 列在
TSV 表头真实存在。

**站点口径纠错**：全站多处把 **1,803** 写成 "vector records / 媒介记录"，实际它是**合并后的
病毒条目总数**；真正带媒介关系的只有 **447** 个病毒 / 1,375 三元组。
`docs/help/vector.html` 还把数据源写成 "WUR + **EPPO Global Database**"（实为 WUR + VIP-DB）。
涉及 `docs/index.html`、`docs/relations/index.html`、`docs/help/{index,relations,vector}.html`。
统计键 `vector_host_pairs=1803` 改名拆为 `vector_virus_entries` / `vector_assoc_viruses` /
`vector_triplets` / `vector_routes_viruses` / `vector_lit_links` / `vector_lit_papers`
（`docs/data/site_stats.json`、`platform_stats.json`）；`scripts/build_global_index.py`
新增 `vector_counts()` **从合并产物现算**，防止月更后数字再次脱节。

**回归**：`/vector/?full=1` 15 项断言全绿（HTTP 200、四 tab 计数非零、无 Jinja 残留、
VH 1375 / WUR 1654 / merged 1803、`data_missing=False`、跳转三要素齐备）。

## [2026-10-24b] — knowledge_rag：参考 Agentic_RAG 升级检索链路

对照 <https://github.com/Anorlx/Agentic_RAG> 的机制做了一轮知识库改造，详细差距表与
路线图见 `6.knowledge_rag/AGENTIC_RAG_UPGRADE_20261024.md`。只取机制、不搬技术栈
（继续用 Qdrant/BM25S/DeepSeek），两条系统都动。

**修掉的真实缺陷**：`pv_records` 的 payload 只有 `record_id` 没有 `doc_id`，检索器统一
按 `payload.get("doc_id", -1)` 分组 —— 后果是全部 2.9K 条结构化记录被当成同一篇文档，
候选池最多只放行 3 个记录片段，引用富化时所有记录合并成 1 条且查不到标题。改为负数
命名空间 `doc_id = -record_id`，引用分别查 `pv_documents` / `pv_records`。

**路由真正生效**：改前 `classify()` 只写响应字段，META 问题照样检索+生成，PLANNING
prompt 永不触发。现在 `/query` 与 `/query/stream` 都走 `PvRouter`：META 零检索零 LLM，
PLANNING 使用自己的 prompt，响应回传 `route` / `rewritten_query`。

**证据评分 + 有界纠错**（Agentic_RAG 核心）：新增 `evidence_grader.py`（结构化判定
relevance/answerability/missing/next_action）与 `correction.py`（至多 1 次
Step-back/HyDE 重写，重检后复评，仍不足则返回空片段 → 结构化拒答）。默认关闭，
`PV_EVIDENCE_LOOP=1` 或评测 `--evidence-loop` 开启；grader 失败时退回旧行为，不会把
服务变成拒答机器。

**指标**：新增 `recall_at_k / mrr / ndcg_at_k / route_accuracy`，`EvalCase` 支持
`relevant_doc_ids` / `expected_task_type` 标签；未标注时报告打印 “not measured”，
不把 0.0 当成绩。

**L1/L2 父子块 + auto-merging**：新增 `chunk_hierarchy()`（父块按 markdown 标题切
2400/400，子块 1500/300）、`pv_chunk_parents` 表与 `pv_chunks.parent_id`（Alembic 0002）、
父子写入与 `PvChunkParentRepository`、检索端 `_auto_merge`（同父命中 ≥2 条用父块替换，
保留最佳片段 id/score 以便引用）。默认仍为平铺；启用需
`alembic upgrade head` → `pv-ingest reset-status --yes` → `index --hierarchical` →
`bm25-rebuild`（约 2.5h + ¥20-40）。未重建时 payload 无 `parent_id`，自动跳过。

**结构化库工具路由**：新增 `structured_router.py`，在 META 与向量检索之间识别
宿主/介体/科/属精确查询并查 `pv_records`（JSON/文本列 ILIKE），结果转成标准
`RetrievedChunk` 交给同一 generator；查空自动回退 RAG。规则要求列表意图 + 明确字段
线索，`Is TYLCV transmitted by whitefly?` 这类是非问句不会被列表劫持。顺带收窄
`task_classifier` 的 META 规则——原先 `哪些病毒…` / `which viruses…` 会被误判为语料
统计问题，既让 META 模板抢答，也挡住结构化路由。

**线上系统（:5002）**：① `数据库有多少病毒`/`你是谁` 走 META 路由，用真实统计回答
（生成模型数不了语料只会编）；② 段落按 markdown 标题强制分段并携带 `Section:`，
LLM 能区分“Bemisia tabaci 传播”出自 Host Range 还是 Ecology；③ 新增证据覆盖率闸门
（<34% 视为弱证据，注入明确拒答指令并回传 `evidence`）；④ 回答加 `[N]` 引用范围校验。
实测真实语料 10,245 docs → 60,651 passages、加载 10.1s、峰值 373MB、检索 0.23s。

顺带把 6 个长期失败的过期断言对齐到当前实现（默认 `top_k`、chunk 格式、oversample
倍率、题集路径、rewriter 的 expand 跳）。测试：`pv_rag` 245 passed / 2 skipped，
`6.knowledge_rag` 24 passed。

## [2026-10-24] — Explorer：Apply 按钮改重置；审查修复 6 个隐藏缺陷

筛选控件上一版已改为即时生效，`Apply Filters & Refresh Charts` 成为冗余按钮，改为
`Reset Filters`（一次恢复全部 9 项筛选）。围绕这个改动做了一轮全面审查，查出并修掉
几个一直存在但没人报的问题。

- **国家筛选长期失效**。旧逻辑「选了病毒就跳过国家筛选」，而 Target Virus Species
  默认预选 PSTVd —— 等于默认把国家筛选废掉，用户选国家毫无反应。改为条件可组合
  （AND）。实测 PSTVd + China 从 367 条（忽略国家）变为 110 条（正确）。
- **国家筛选默认值自相矛盾**。layout 写 Top-8，但 `parse_url_params` 首载时把它覆盖成
  空，Top-8 从未生效。统一为「不筛选 = 全部国家」，删掉死变量。
- **Primer 面板没有自己的选择器**，实际由 Genome-Wide Variation 的 MSA 选择器驱动 ——
  用户在 Primer Tab 上看不到那个控件。新增 `primers-virus-select` 并接入筛选联动
  （只列引物库里确实有记录的物种）。
- **引物查询每次全表扫描** 19MB / 10 万行（服务器约 2s）。改为启动时建字节偏移索引，
  按物种 seek 读取：**2s → 0.004s**。
- **下载按钮的 gff3/gb 用 gray**，看起来像禁用（这正是用户以为点不动的部分）。
  改为五种文件类型各一色（genome 蓝 / cds 青 / protein 绿 / gff3 紫 / gb 橙）；
  同时去掉 `<a><button>` 非法嵌套，改用带样式的 `<a>`。
- **地理图底图依赖海外 CDN**（`cdn.plot.ly/world_110m.json`，实测 3.4s，国内可能被拦）。
  自托管到 `/lib/world_110m.json`（136KB）并用 `Plotly.setPlotConfig({topojsonURL:'/lib/'})`
  指过去，线上实测无任何外部请求。

顺带：Data Browser 表格加表头排序/列过滤（纯前端，不打服务器）；重置按钮用
`variant="default"`（`light+gray` 浅到像 disabled）。

部署踩坑记录：服务端 dmc 2.8 的 `Anchor` 不接受 `title`、`dcc.Link` 不接受 `rel`
（本地 dmc 2.7 宽容，本地测不出来）。改完直接在服务器上跑了一遍全部面板构建函数，
9/9 通过后才重启。

## [2026-10-23c] — Explorer 模块导航：侧栏方案撤回，改回横排 + 缩短标签

上一版把 7 个模块名搬到左侧竖排，实际使用后判定不如原横排，撤回。

**为什么竖排更差**：横排 7 个全名合计约 1136px，而右侧主面板 1440 屏只有 1018px、
1280 屏 898px，确实放不下 —— 这是当初改竖排的理由。但竖排吃掉 217px 内容宽度，
DataTable 15 列只剩 790px，必须横向滚动才能看完一行；这个代价比标签换行更影响使用。

**改法**：保留横排，标签改短名 —— `Profile / Data / Trends / Variation / Primers /
Hosts / Vectors`，总宽降到约 700px，1280 屏也放得下。完整语义保留在各面板标题里
（Spatiotemporal & Geographic Distribution、Alignment Matrix & Mutation Rate Curve、
SeqIO Processed Dataset Archive 等），信息未丢失。窄于 1200px 时允许标签换行成两行。

**顺带修掉三个真实缺陷**（竖排期间暴露出来的）：

1. TabsPanel 默认 `min-width:auto` 被宽内容撑到 1664px（容器只有 1461px），
   右侧被裁到视口外 —— 表现为 Export 按钮和表格列消失。加 `min-width:0` 后由面板
   内部滚动。
2. 竖排时 TabsList 被 `align-items:stretch` 拉到 2054px 高，标签列下方拖出一条贯穿
   整页的空竖线（改用 `align-self:flex-start`，撤回竖排后该规则一并移除）。
3. Plotly 图表的 SVG 按渲染时的容器宽度定尺寸，之后容器变窄（窗口缩放、Tab 从隐藏
   切回、栅格重排）不会自动重算，撑出横向滚动条。`responsive=True` 只监听
   `window.resize`，覆盖不到这些情况，且 `Plots.resize()` 对静态图无效 ——
   必须用 `Plotly.relayout(p, {width: p.clientWidth})`。加了 ResizeObserver +
   MutationObserver 兜底，Tab 切换时补一次。

线上验证：1600/1440/1280/1150/1024/900 六档宽度均无横向溢出，7 个标签切换正常。

## [2026-10-23b] — Reference 首页改版：删 About 区块、并入 hero、对齐全站设计系统

`docs/reference_index.html` 重排。同时补上了这次改版缺失的部署文件。

- **删除「About This Database」整块**。它的内容只有一句说明 + 7 个流水线步骤，
  却独占一整张卡片、把首屏推到 900px 以下。说明并入 hero 正文，流水线改成 hero
  底部的 `hero-flow` 行（带分隔线），信息不丢、版位省掉一块。
- **首屏给出关键数字**：hero 下加 `hero-meta`（9,022 精选参考 / 211,132 条索引记录 /
  ICTV MSL41 依据）。原页面要滚过 About 才看得到任何数字。
- **数据源切换进「Database at a Glance」面板头**，与 KPI 同屏 —— 原来它孤立地漂在
  图表区和加载提示之间，没有容器归属。
- **KPI 用 `auto-fill` 而非 `auto-fit`**：Full DB 只有 3 个指标，`auto-fit` 会把它们
  拉成三张等宽大卡横贯整行，显得空旷；`auto-fill` 保留空轨道。
- **图表**：容器改固定高度（300px / Top-20 用 470px），修复 20 条横向条形图被裁到
  只剩 7 条的问题；`#charts` 先显示再建图 —— Chart.js 在 `display:none` 父级里量到
  0 尺寸，之后不会重绘（表现为卡片有标题、画布空白）；分子类型按规范名合并
  （`ssRNA+` / `ssRNA (+)` / `ss-RNA` 归一），环图图例从 20 项重复降到 13 项。
- **配色改用设计系统 token**：原图表的橙/蓝与全站深绿主色不协调，改为 accent 色族。

### 一并补上的部署缺口

改版把样式抽到 `/lib/pvdb-ui.css`、`pvdb-module.css`、`pvdb-chrome.css`（均未入库、
服务器上不存在），且 `site-nav.js` 新版输出的 `nav#pvdb-nav` 才能命中这些样式。
服务器上三份 CSS 全缺、`site-nav.js` 是旧版 → 新页面引用不到样式会变成裸 HTML，
导航也会白字透明底。本次把 4 个文件一并上传，线上验证通过。

## [2026-10-23] — Explorer 三项修复：加载提速 11×、模块联动、下载跳转；模块导航改侧边栏

用户报告三个问题：页面加载慢、检索后各模块不关联更新、点下载按钮会跳转。逐项定位并修复。

### 1. 加载慢 → 主回调 12.7s 降到 1.1s（线上实测）

根因是内存，不是计算。`df_global` 把 21 万条序列当 Python 字符串常驻（`Sequence` 列
占 **430MB**，整表 640MB），而服务器只有 3.5GB 内存、swap 已吃掉 2.5GB —— 每次筛选
`df.copy()` 都要换页。本地实测同样的计算只需 0.2s，线上要 12.7s，差值全是页表开销。

- **序列改为按需读取**：新增 `FastaIndex`（FASTA 字节偏移索引），只保存
  `accession → (offset, length)`，需要序列时 seek 读取。索引 1.6s 建成，取 30 条 5ms。
  缓存 470MB → 85MB，常驻内存 640MB → 84.5MB，服务器可用内存 913MB → 1763MB。
- **先截断再转 dict**：`to_dict('records')` 原本对全部 14.8 万筛选行执行（2.6s），
  之后才切到 `TABLE_MAX_ROWS=5000` 扔掉。改为先 `head()` 再转换。
- **去掉整表 copy**：主回调与 `update_virus_options` 的 `df_global.copy()` 改为掩码链式过滤；
  改 `Year` 列用 `assign()` 而非原地赋值。
- **Profile 加缓存**：`build_profile` 每次重读 73MB `papers.json`（1.4s）+ 全扫 19MB
  引物表（0.8s）+ `Ref.Info.tsv`，单物种 2.5–4.8s。改为启动时一次性建索引
  （`_PAPERS_ALL` / `_PRIMER_COUNTS` / `_REF_SEG_BY_SPECIES`），结果按物种名缓存
  （上限 64 条）。冷启 0.02s，热命中 0s。

### 2. 检索后模块不联动

- 五个展示选择器（Trends / Profile / Host / Vector）原本每次都重置成「记录数最多的物种」，
  用户在上方筛了某个病毒、下面各 Tab 却显示另一个 —— 这就是"不关联"的观感。
  改为读取左侧 `virus-filter`：选了具体物种则全模块统一显示这些物种；未选才回落到最丰富。
- 筛选控件全部接入主回调作为 `Input`（原来必须手动点「Apply Filters」才生效）。
  年份滑块加 `updatemode="mouseup"`，避免拖动过程中打出几十次全量重算。

### 3. 下载按钮点击后跳转

`Genome Annotation Downloads` 的链接指向 `/virus/files/<物种>/<文件>`，而 nginx 的
`location /virus/` 把整段前缀无差别 `rewrite ... permanent` 到 `/explorer/?profile=`，
于是每个下载都变成"跳回 Explorer 首页"。新增 `location ^~ /virus/files/` 直接转发到
8050（`^~` 优先于正则 rewrite），并关掉 gzip、加 `no-store`。线上验证：200 +
`application/octet-stream` + 真实 FASTA 内容，无重定向。

### 4. 布局：模块导航从顶部横排改为左侧竖排

`dmc.Tabs(orientation="vertical", placement="left", keepMounted=True)`。`keepMounted`
让切 Tab 不再重建面板。`TabsList` 用 `flexShrink:0` 由内容撑宽 —— 写死 `minWidth`
会让长标签溢出压到右侧内容区（首版即踩此坑，截图确认后修正）。

## [2026-10-17d] — MCP server：AI 助手直连查询全站数据

`19.api_gateway/mcp_server.py`（官方 `mcp` SDK，FastMCP）——把 /api/v1/ 包装成
Model Context Protocol 服务器，Claude Desktop / ZCode / Cursor 等 AI 助手可直接查库：

- **6 个工具**：`api_catalog`（目录入口，模型第一步）、`dataset_query`（过滤/搜索/
  分页覆盖全部 47 数据集，filters 规范列名 + 列表值 OR 语义）、`get_record`、
  `fetch_document`（stats/EVE/进化树/化合物详情等文档端点）、`global_search`、
  `resolve_virus_name`（通用名 → ICTV 规范名，写在工具描述里引导模型先解析）。
- **上下文保护**：不做 85 端点全暴露；单次返回 >60k 字符截断；MCP 侧 page_size
  上限 100；工具 docstring 即模型说明书。
- **传输**：stdio（桌面客户端接入，`PVDB_API_URL` 指向任意已部署环境，默认线上）；
  `PVDB_MCP_TRANSPORT=streamable-http` 可选服务器侧托管（:5020）。
- **验证**：`mcp_test.py` 端到端（stdio 握手 → tools/list → 8 个调用用例）8/8 通过，
  含错误路径（非法数据集 id 返回可读提示）。
- 人类文档同步：help/api.html「Machine-readable」区新增 MCP 接入块。

## [2026-10-17c] — REST API v1 上线：全站数据资产统一只读 API（/api/v1/）

新增 `19.api_gateway`（gunicorn :5010，`api-gateway.service`）——把平台全部数据资产以
程序化接口开放：**47 个可查询数据集 + 30 个 JSON 文档端点 + 10 个手写端点**，覆盖
19 个模块（reference / taxonomy / hosts / primers / gallery / compounds / stats / geo /
eve / genes / associations / network / vectors / pamir / literature / phylo / structures /
proteomes / search）。

- **架构**：nginx `/api/v1/`（最长前缀，`pvdb_api` 限流 120 r/min/IP）→ Flask 网关；
  数据集首次请求时从源文件懒构建 SQLite（`cache/ds_*.db`，mtime 失效自动重建，
  os.replace 原子替换多 worker 安全），月更数据零手动维护。
- **统一约定**：`{meta:{total,page,page_size,pages}, data:[...]}` 信封 + `X-Total-Count`；
  列精确过滤（列名规范化匹配）/ `q` 模糊搜索 / 排序 / `fields`·`exclude` 裁剪 / 分页
  ≤1000；CORS `*`；文档端点 ETag/304 + `?pretty`。
- **手写端点**：`/api/v1`（自描述目录）、`openapi.json`（OpenAPI 3，可导入 Swagger/
  Postman）、`search`（31,568 条全局索引）、`compounds`(+`/{name}`)、
  `pamir/genomes/{acc}`、`structures/rvpsd|vad/species/{key}`、
  `phylo/molecular/{family}`、`literature/years/{year}`、`health`。
- **数据以全量口径为准**：PAmiR miRNA 用 80,783 全库（非 /pamirdb/ 的 134 条演示子集）、
  文献用 33,325 全库；`docs/data` 里 `Plant_Virus_Full.Info.tsv`(211,132) 为主口径。
- **人类文档**：`docs/help/api.html`（端点目录从 /api/v1 动态渲染，含 curl/Python/R
  示例与命名规范说明），help 索引加 REST API 卡片，sitemap 收录。
- **验证**：`19.api_gateway/smoke_test.py` 全端点冒烟 85/85 通过（含大表懒构建：
  211k 序列 / 322k vsiRNA / 103k 引物 / 80k miRNA / 33k 文献）；ETag 304、CORS、
  fields/exclude、详情路由逐项实测。
- 注意：多数表物种名为 ICTV 规范种名，通用名先用 `reference/names?q=` 映射；
  accession 均带版本号（`NC_001926.1`）。

## [2026-10-17b] — 全站设计质量修复：impeccable 检测 1126 → 0（对比度/字号/层级/slop 清理）

引入 [impeccable](https://github.com/pbakaus/impeccable)（项目级 v4.6.0，`.claude/` 未跟踪 + 用户级 skill 升级）
作为设计质量门，与 `check_site_quality.py`（工程规范门）互补。全站 37 页扫描出 1126 条设计反模式，
四轮脚本化修复后 **复扫 0 条**。修复脚本存档于 `oneoff_scripts/fix_design_quality_{,r2_,r3_,r4_}20261017.py`。

**低对比度（WCAG AA，334 条 → 0）**
- 文字灰阶统一加深：`#8a99a8/#9aa7b4/#7a8a99/#95a5b5/#888/#999/#777` 等 → `#5d6b7a`（浅底 ≥4.5:1）；
- 主题蓝加深：链接/渐变端/按钮底 `#2e86c1`、`#4b97ca`、`#3e83b5` → `#1f6fa9`（白字/白底均 ≥4.5:1）；
- gene_browser 色板 chips/badges/segments：按 WCAG 亮度算法自动选字色（浅底保原色配深字、
  中深底配白字、不达标则逐级加深 0.93 至达标），Set3/Dark2 色板身份保留、可读性达标；
- help 页 hero 副标题 `opacity:.85` 混合色 → 实体色（检测器按混合后颜色评估）；viewtabs 未选中页签
  `opacity:.72` → 实体 `#e6eef5`；topbar 半透明白底 chip α .14→.07（混合底 ≥4.6:1）；
- 语义色文字加深：#e67e22→#b35309、#e74c3c→#c0392b、#ef6c00→#b35309；
- 彩色阴影中性化 rgba(20,60,90,*)/rgba(10,40,70,*) → rgba(0,0,0,*)（dark-glow）。

**字号（726 条 → 0）**
- 功能文字 <11px → 11px（统计带标签 10.5px、badge 9px、domain 段 8px 等）；
- 正文 <12px → 12px（gene_browser 数据表/段落）；导航 badge、页脚引用行同步提升。

**结构与其他（66 条 → 0/豁免）**
- 标题跳级：首页/help 首页分区标签 `div.sec` → `h2.sec`（样式不变）；help 子页 h3→h2；
  gene_browser h4→h3、h5→h4（35+16 处，行内样式保留外观）；
- side-tab slop：border-left 竖条与圆角并存 → 去圆角（.tip/.note/.ps-card/.notice 等）；
- cramped：`.dom-bar` 用同色 2px border 做内缩；relations `.stage` iframe 离边 8px；
  两个全出血可视化组件（domain 架构条、iframe 舞台）按工具推荐机制 scope-out（`.impeccable/config.json`）；
- broken-image：photos.html 灯箱 `<img src="">` → 1px 透明 GIF 占位；
- bounce-easing：ai-assistant.js 打字点动画 pvaiBounce → pvaiPulse（实为脉冲非弹跳）；
- em-dash-overuse：整规则忽略（中文破折号为正常标点，检测器按英文 AI 腔设计）。

**配置与卫生**
- `.impeccable/config.json`（可提交）：ignoreRules=[em-dash-overuse]、ignoreFiles=15 个 vendor 压缩库；
  `.gitignore` 增加 `.impeccable/*` + `!.impeccable/config.json`；
- 扫描范围不含 vendor 库（bootstrap/plotly/jquery 等压缩产物无法修复，永久排除）。

**验收**：`npx impeccable detect docs` → **0 findings**；Playwright 冒烟（首页/gene_browser/help/
download/relations）无 JS 错误、版式无破坏；自家 `check_site_quality.py` 37 页 PASS。

## [2026-10-17] — 全站工程化改造：注册表驱动的 head 规范 / SEO+JSON-LD / 学术页脚 / 质量门 / 部署根清淤

37 个静态页从「手改 HTML」升级为「单一事实源 + 生成器 + 质量门」的工程化管理（详见 `docs/README.md`
「站点工程化」一节）。

**新增工具链（scripts/）**
- `site_pages.py`：37 页注册表（文件 ↔ canonical 路由映射、中英标题/描述、JSON-LD 类型）+ 站点常量；
- `build_site_meta.py`：幂等注入 `<!--#[site-meta]-->` 规范 head 块（description/canonical/OG/Twitter/
  theme-color/缺失补齐 viewport+favicon），并生成 `sitemap.xml` 与 `lib/site-version.js`；`--check` 可挂 CI；
- `check_site_quality.py`：质量门 —— head 完备性、sitemap↔注册表一致、robots Sitemap 行、site-version↔
  DATA_VERSION 一致、**全站 397 条内链解析**（含 nginx alias 路由映射）、部署根卫生、JSON 可解析、
  单页体积预算。当前 37 页 PASS / 0 warning。

**SEO / 学术元数据（此前 7/37 页有 description、0 页有 OG/canonical/JSON-LD → 现全覆盖）**
- 全站 canonical + Open Graph + Twitter Card + theme-color；首页 schema.org **WebSite + DataCatalog**
  （含 9 个数据集条目），9 个数据页 schema.org **Dataset**（许可、标识符 pvdb-2026-10-03、dateModified）；
- `sitemap.xml` 落地 35 条 URL（nginx `location = /sitemap.xml` alias 之前一直 404）；
- robots.txt 的 Sitemap 行与部署源对齐。

**学术级署名与版本可见性**
- `lib/site-nav.js` v3：页面无自有页脚时自动注入学术页脚（平台名 · 数据版本 · MIT · GitHub ·
  推荐引用格式含访问日期）；修复 `data-active`/`data-badge` 在 DOMContentLoaded 分支因
  `currentScript` 为 null 而静默失效的潜在 bug；nav 增加 `aria-label`；
- 首页页脚升级为 数据版本 v{DATA_VERSION} · MIT License · GitHub（版本由 site-version.js 供给）；
- `i18n.js` 中英浮钮补 `aria-label`。

**性能**
- 首页 echarts（约 1MB）从同步加载改为**展开访客地图时按需注入**，首屏零阻塞（Playwright 实测：
  加载时序证明懒加载生效、地图渲染正常）；
- 首页检索框补 aria-label。

**缺陷修复**
- `download.html` 残缺标记修复（游离 `</div>` + 孤儿下载按钮，某次手改遗留）；
- `phylo/molecular/index.html` 重定向存根补 viewport/favicon/robots noindex（由生成器统一供给）。

**部署根清淤（web root 不再暴露备份）**
- docs/ 下 100+ 个 `.orig_*` / `.bak_*` / `_tmp_*` / `hosted_*` 文件全部移出：
  页面/JS 备份 → `archive/website_backups_20261017/`（已 gitignore）；
- docs/data/ 下 24 个数据 `.bak`（含 395MB fasta 备份）与 4 个历史批次快照目录
  （canonical_20261003 / live_20261003 / online_20260901 / deploy_20260918，共约 2.9GB、全仓零引用）
  → `data_backups/docs_data_20261017/`（已 gitignore）；docs/association/__pycache__ 删除；
- `plant-virus.conf`：`location /` 增加 `error_page 404 /404.html`（仅静态根，API 不受影响）；
  备份拦截正则补 `\.orig_`（原只拦 `.bak`/`_bak`，`.orig_*` 一直可被下载）。

**验收**：`check_site_quality.py` 37 页 PASS；Playwright 本地冒烟（首页/访客地图懒加载/下载页/help/404/
页脚注入）无 console 错误（本地 404 均为 nginx 专属路由的预期现象）。

## [2026-10-16] — 全站数字校对：卡片/统计与实际数据全面对齐（用户反馈"卡片显示和实际数量不符"）

6 路并行只读审计 + 逐项实算修复。所有数字一律以当前数据产物为准（参考库 `Plant_Virus_Ref.Info.tsv`
9,022 行 / Full 211,132 行，2026-10-03 批次；`docs/data/NUMBERS.md` 为单一事实来源）。

**事实表与数据源（先刷源头，再改页面）**
- 重跑 `docs/data/generate_dashboard_stats.py` → `dashboard_stats.json`（ref 8,465→**9,022**、
  full 199,068→**211,132**，7 月旧快照退役）；`1.Prepare.../lib/render_numbers.py` 重出 `NUMBERS.md`。
- `docs/data/site_stats.json` 重写：12,159→**9,022**、照片 2,854→**2,975**、媒介 1,806→**1,803**、
  文献 6,525→**33,325**（master 口径）、物种 4,840→**5,147**（ICTV；NUMBERS 首次生成的 5,148 系 render_numbers 把 ragged 行 null 计入，已修并复核）。
- **重建 `docs/association/associations.json`**：`build_associations.py` 先修崩点（新批次 TSV 含
  2,655 行空/非法 Taxid，原样 `int()` 必崩 → 跳过并注释），重建后 meta=15,197 对 / 5,134 病毒种 /
  3,702 宿主 / 208,477 可映射序列（旧 14,791/199,070 为 09-21 批次）；`docs/network/network.json`
  连带重建（vh 1,375/447/100/380 不变，继承 meta 更新）。

**首页 `docs/index.html`**：hero 五格全部改实数（9,022/2,975/1,803/33,325/1,341）；八张卡片文案改口径——
参考库 9,022/5,147、照片 2,975、关系 15,197 对/211,132/1,803、引物 57,075/4,798/41,000 RECOMMENDED
（原 103,642/4,789 是 6-30 静态导出，与线上库 57,075 两套批次）、结构卡改区间口径 53,000+/4,200+
（原 53,240 出自未入 git 的 merged 索引且 AF3 文件不在仓库）、PV-miRNA 402×42→11,006 预测·799 植物·
40 病毒科（402/42 全库无出处）、文献 33,325+6,525 AI-curated、RAG 229,184→**193,277** vectors
（唯一有构建验证记录的值，见 pv_rag/README；TECHNICAL_REPORT 同步改）。

**参考库各页**：reference_index 硬编码 199K/8.5K→211K/9.0K；table.js 199K→211K；download.html
四条下载件记录数/列数/体积全改（9,022·29 列·3.1MB / 211,132·21 列·410MB·51MB）；help/reference
199,499→9,022、6,182→5,147；help/index 与 help 各分页（照片/关系/媒介/基因/文献/PV-miRNA）同步。

**关系模块**：relations/association/network 三页静态文案（211,132/15,197/5,134/3,702/1,803）——
动态统计条此后直接读重建后的 JSON，自动正确。

**EVE（docs/eve/）**：回填 `eve_landscape.json` 的 `host_families[].rna`（原全 0 → 按
`eve_dynamics.past_present` 实际值，RNA 视图排序恢复，头部 Poaceae 147/Porellaceae 136/Gentianaceae
110）；页内文案 4 处改实数（PVCV 953→952、未解析物种记录 801→1,258、top-20 位点 14,512→15,292、
参考病毒 21→19）；"63.4% soft-mask" 无法从数据复现 → 改定性表述。

**/genes/（抗性基因）**：docs 三页 837→**799** 物种（miRNA_final_stats 权威值，源目录 10-13 已改、
docs 是旧拷贝）、"12 plant + 19 virus"→**20**；`docs/genes/data/` 数据件与标签对齐——pvsirnadb
TSV 换干净版（327,012→322,214 行，去掉 4,797 重复+1 垃圾行）、7 个 sRNA 家族 TSV 按
`all_genes_classified.json` 重切（4,019/631/1,951/1,190/29/131/3,829，原 served 件是另一批数据）、
`pvsirnadb_embedded.json` 重生成（total 327,010→322,214）、all_genes_classified.json 同步源版。

**结构模块**：atlas `build_data.py` 重跑（TSV 10-15 新增 142 条 SELF 后 stats.json 一直停在 10-03：
own 1,112→**1,254**/26.1%、any 4,445→**4,587**/95.4%、真零 365→**223**、P3 304→**183**、by_src 补
SELF=142）；横幅按 genome.json 改（91.6%→**92.2%**、26,604→**26,788**、2,455→**2,271**、
986→**860** 代表簇）；修 `structures_index.tsv` 142 行 `selffold_model` 文件名缺 `ACC__ACC` 前缀
（142 个 3D 查看器链接全 404 → 全部可解析），改后重跑 build_data.py 同步 proteins.json。

**文献站**：`web/index.html` metric 条拆双口径——"Papers Indexed (master) 33,325" + 新增
"AI-Curated Entries"（=index.json 动态求和 6,525），页头 33,325 与列表 6,525 不再互斥。
另把 "AI Knowledge Assistant" 标签页四格硬编码统计（7,099/2,892/20,010/229,184，均无出处）
整块换成可验证口径：33,325 master / 6,525 AI-curated / 193,277 Qdrant vectors；
`docs/help/pamirdb.html` 的 402×42 同步改为 11,006 预测·799 植物·40 病毒科。

**README**：根 README 与 4.virus_primer/README 引物数字加双口径标注（线上库 57,075/4,798 vs
静态导出 103,642/4,789）。

**遗留（本次不改，待定方向）**：① `structures_index_merged.json`（未入 git，10-11 建）已落后 142 条
SELF，且无页面消费；② 引物线上库(57,075)与静态导出(103,642)两套批次未合一（需重跑 step3/step4）；
③ PV-miRNA 首页"3-algorithm consensus"方法表述与模块自述（自研 SW-DP）矛盾，归 METHOD_STATUS
待决；④ 文献 by_category 20 个旧标签未归一到 9 个配置类；⑤ literature web/data 年分片 14 个
陈旧文件（合计 6,575 的出处）未清理。

所有被替换的数据文件均留 `.bak_20261016` 同目录备份（nginx 对 `*_bak*` 返回 404，不会外露）。
**全仓文档过时数字清理（2026-10-16 傍晚）**：审计报告类历史文档（AUDIT_REPORT_20261003 /
AI_MODULE_DB_AUDIT_20261008 / INCREMENTAL_METRIC_AUDIT_20261007 等）按其时点记录原则不改，其余文档清点修正：

- `docs/data/DATA_VERSION`：`SPECIES_COUNT` 5173→**5147**（该键无脚本写入属手维；以 Ref.Info.tsv
  `Species_ICTV` 去重实算为准，`render_numbers.py` 的 null 计数 bug 修复后 NUMBERS.md 同值）。
- 根 `README.md` 数据量表：物种 5,173→5,147、媒介-宿主病毒 1,806→**1,803**、精选文献 7,099→**6,525**
  （注明 master 33,325）、"RAG 知识库论文 60,000+/50K chunks"→**193,277 Qdrant vectors**（有构建验证值的口径）、
  照片 925→**2,975**（925 实为 EPPO 单源；五来源 EPPO 925/DPV 1,230/Book 432/PDF 360/Open-i 28）、
  目录树 (925 张)→(2,975 张)。
- `TECHNICAL_REPORT.md`：§1.2 表（8,465→9,022、6,182→5,147、引物 57,072→83,830 去重后、文献 7,099→6,525）、
  §cluster_fasta ~8,465→9,022、§primers 57,072/4,799→83,830/4,789、§photos 四来源 925→五来源 2,975、
  §pamirdb "402×42"→11,006 预测（799 植物×40 病毒科，自研引擎）、§vector 1,806→1,803；
  export_primers_static.py 的"8,925 行"（实为字节数的旧误）删除计数。
- `docs/README.md`（线上 /README.md 直接服务）：cluster_info ~8,465→9,022。
- `docs/association/README.md` + `docs/network/README.md`：199,070/14,791/4,820/3,040 →
  **211,132（208,477 可映射）/15,197/5,134/3,702**，与重建后的 associations.json meta 同源。
- `15.uniprot_plant_virus_structures/README.md`：四路皆无 365(7.6%)→**223(4.6%)**、任一来源有结构
  4,445(92.4%)→**4,587(95.4%)**、多聚蛋白 304→**183**（10-15 增 142 条 SELF 后口径，与重建 stats.json 一致）。
- `16.fold_web/README.md`：待预测缺口 3,698→**3,556**。
- `3.virus_explorer/README.md`：papers.json 7,099→**33,325**、媒介 1,806→1,803。
- `7.literature_tracker/README.md`：精选文献总计 7,099→**6,525**（master 33,325）。
- `4.virus_primer/README.md`：快照表下补当前线上库口径行（83,830 去重 / 按类型 / 验证分布）。
- `1.Prepare_plant_virus_pipeline/README.md`：批次数字"定稿前需统一"悬案结案——发布口径 = 9,022/6,534
  （DATA_VERSION + NUMBERS.md），8,465/8,464/8,484 标注为历史批次。
- 不改的：AUDIT/METHOD_STATUS/SECURITY 等时点审计报告；`6.knowledge_rag/databases/` 语料正文；
  各 `*.bak_*/.orig_*` 备份；CHANGELOG 历史条目。

**引物库合一（2026-10-16 下午，用户拍板后执行）**：生产机仅 2核/3G 且无流水线资产 → 在本地
20核/64G 跑通全链。`makeblastdb` 建病毒库（Plant_Virus_Full.fasta 211,132 序列，LMDB 需纯 ASCII 路径）；
`step3`（修复版）对 2026-06-30 设计批次 103,642 对做 dimer+GC/Tm+病毒 BLAST 全量验证（按
(物种,Fwd,Rev) 去重 → **83,830 对**；RECOMMENDED 66,891 / USABLE 15,345 / NOT_RECOMMENDED 1,594；
植物脱靶与物种内覆盖度本次未跑——本批无 split_species FASTA，见遗留）；`step4` 建库
（taxonomy 由导出 TSV 聚合生成 species_index.tsv，genome_length 从旧线上库回填 4,786 物种）。
上传生产机换库（旧库备份 `primer_database.db.bak_premerge_20261016`），`primer-web` 重启后
`/api/stats` = 83,830/4,789/50 ✓。首页/帮助页/README 引物数字全部同步为合并后口径，
"静态导出 103,642" 双口径备注废除。



## [2026-10-12] — 全站顶部导航统一为 /pamirdb/ 设计（site-nav.js 共享组件）

此前站内并存 **4 种导航**：pamirdb 渐变版（46px，`linear-gradient(135deg,#1a3a5c,#2c6e49)`）、
docs 主站深蓝版（`#1a5276`，52px）、genes 深蓝版（`#1a3a5c`，48px）、knowledge/literature 旧版
（还带已停用的 `/virus/`、`/te/` 链接）；另有 10+ 页面（首页、结构子页、pamirdb 弦图页、foldweb 等）
**完全没有导航**。统一到 /pamirdb/ 截图同款设计：

- **新增共享组件 `docs/lib/site-nav.js`**（线上经 `/lib/site-nav.js` 分发）：注入 `#pvdb-nav`
  渐变导航，条目与 pamirdb 完全一致（Reference/Photos/Vector/TE & EVE/Genes/Primers/OneKP ‖
  Explorer/Metabuli/PV-miRNA ‖ Literature/Knowledge/Resources/Help）；CSS 全部以 `#pvdb-nav`
  作用域书写，不与页面自身 `nav{}` 规则打架；自动按 URL 高亮当前栏目（`.on`/`.active` 双兼容，
  与 `i18n.js` 的 markActive 同口径）；文案自带 `data-i18n` 双语标注；页面没引 i18n.js 时自动补载
  （顺带获得全站中英浮钮）；支持 `data-badge` / `PVDB_nav.setBadge()` 右侧徽标。
- **替换旧站点级导航（10 文件）**：photos、knowledge `api_server.py`(+pv_rag ui.py)、literature
  `api_server.py`+`web/index.html`、vector_page、step5(DEV/PROD，Bootstrap 导航退役并去掉
  `body padding-top` 补偿)、metabuli（`.bar` 即旧导航，连带样式清除）、pamirdb 旧版 index.html。
- **Reference/Genes 模块页改为「全局导航 + 浅色 `nav.pvdb-subnav` 二级条」**（12 文件）：
  reference_index/segmented/nonsegmented/submit/download、genes 三页、11.antiviral_genes 生成器
  （build_index.py / build_gene_browser.py）同步改模板，重新生成不回退。
- **保留局部 topbar/header、上方插入全局导航（16 文件）**：eve/relations/network/association/
  phylo(含 molecular)、首页、structures3d 外壳+rvpsd/lite/vad、atlas index+viewer、foldweb、
  pamirdb chord_compare/network、phylo/molecular/index.html（原漏网页面）。
- **Dash 应用**：explorer（app.py + app_server.py）、onekp 的 `index_string` 在 `<body>` 后注入同一
  `<script src="/lib/site-nav.js">`。
- **附带修正**：pamirdb 基准页 `index_new.html` 的 TE & EVE 改指 `/eve/`（省一跳 301）；photos
  灯箱与 metabuli 遮罩 z-index 提到 10010（原 200/999 会被 sticky 导航盖住）。
- **[2026-10-13 追记] 去掉 topbar 双重品牌**：全局导航已含 "Plant Virus DB"，
  relations/eve/network/association/phylo×2/structures3d 外壳共 7 处 `.topbar` 里的
  品牌 div + 分隔符删除（备份 `*.orig_topbar_20261013` / 线上 `.bak_topbar_20261013`），
  局部条只留模块副标题 + 统计芯片。
- **[2026-10-13 追记] Dash 三应用删除旧内建导航头**：explorer `app.py`(+`app_server.py`)、
  onekp `onekp_app.py` 的 `dmc.AppShellHeader`（旧深蓝导航，含已停用的 /virus/、/te/ 链接）
  在全局导航上线后被顶到 sticky 导航下面不可见，但 Mantine 的 52px header 占位保留 →
  /explorer/ 顶部出现一条空白带。删除 AppShellHeader 与 `header={"height":52}` 占位，
  原头部独有的数据徽标（species/sequences/数据版本）改为正文顶部右对齐一条。
  服务器备份 `.bak_dashhdr_20261013`，virus-explorer / onekp-dashboard 已重启。
- **[2026-10-13 追记] structures3d 外壳藏子页全局导航**：外壳以 iframe 内嵌 atlas/rvpsd
  子页，子页注入的 `#pvdb-nav` 会与外壳顶栏重复成三层条 → `muteInnerChrome()` 注入
  `#pvdb-nav{display:none!important}`（子页单独打开不受影响），备份 `.bak_topnav_20261013`。
- **[2026-10-13 追记] help/×18 + resources.html 收编进共享导航**：全站目检发现这 19 页
  此前只统一了渐变**样式**、导航**条目**仍是旧集合（缺 OneKP / TE & EVE，分组竖线错位，
  Help 被 spacer 挤到最右）→ 删除各自内联导航与 `nav{}` CSS，统一改挂
  `/lib/site-nav.js`（备份 `.bak_navitems_20261013`）。此后全站导航条目只有
  `docs/lib/site-nav.js` 一个出处。
- **[2026-10-13 追记] 全站头部体检**：40 条线上路由结构扫描（HTTP 码 / 导航计数 /
  品牌重复 / 残留旧标记）+ 20 余页浏览器目检（重复导航、空白占位带、高亮错误、
  遮挡关系），除上述 help/resources 条目旧集合外无其它问题；`/species/` 裸路径 404
  为历史行为（需带物种 ID），与本次无关。
- **[2026-10-13 追记] 首页撤掉导航**：首页是 hero + 全模块卡片的落地页，顶部导航
  冗余 → 移除注入（备份 `*.orig_homenav_20261013` / 线上 `.bak_homenav_20261013`）。
  澄清 IA：`/reference/` 并非首页别名，nginx 为其配了独立 index，服务的是
  Reference Database 仪表盘（reference_index.html，带全局导航 + 模块 subnav），
  因此撤首页导航无连带影响。现状：首页=纯落地页；其余功能页=全局导航+模块条。
- **[2026-10-13 追记] Vector 并入 /relations/ 单一入口**：`/relations/#vector`（媒介与
  文献库视图，原为 iframe 内嵌 /vector/）与独立页 `/vector/` 合并为一个入口——
  ① 全站导航 Vector 改指 `/relations/#vector`（site-nav.js + pamirdb 内联导航）；
  ② `/vector/` 顶层直接访问自动 `location.replace('/relations/#vector')`，
  `?full=1` 保留独立全屏表格，iframe 内嵌不受影响；
  ③ relations 外壳 `muteInnerChrome` 增加藏内嵌页 `.hero`（消除页中页双标题与
  1,806/1,375 双计数打架）；
  ④ 外壳 `syncNav()` 跟视图同步全局导航高亮（仅 #vector 点亮 Vector，
  其它视图清掉 i18n markActive 前缀误加的 .active），页脚文案同步改写。
  备份 `*.orig_vmerg_20261013` / 线上 `.bak_vmerg_20261013`，vector-host 已重启。
- **[2026-10-13 追记] site-nav.js 不缓存 + 全站 include 带 ?v=2**：导航单一出处化后
  原 `/lib/` 的 `expires 7d` 会让存量访客最长 7 天拿不到新导航。nginx 增加精确
  `location = /lib/site-nav.js { no-cache }`（conf 备份 `.bak_sitenav_20261013`，
  本地 plant-virus.conf 镜像同步），全站 61 处 include 统一升 `?v=2`
  （此后改导航须同步升版本号）。
- **备份**：全部改动文件旁留 `*.orig_pamirdbnav`（与既往 `.orig_navall` 惯例一致）。

**验收**：本地 `_probe/nav_test_server.py`（模拟 nginx 路径）+ 浏览器实测——首页/photos/genes/eve/
structures3d-lite/reference_index 均正确渲染两层导航且当前栏目高亮；中文切换后导航翻译正常；
help/resources 旧内联渐变导航回归无损；py 模板 10 个文件 `py_compile` 通过、site-nav.js
`node --check` 通过。

## [2026-10-08] — 后续调整 ②：`/structures3d/` 外壳「Atlas 单页化」（三标签 → 两标签）

老师反馈：「Statistics panel / Coverage atlas 保留一个不就可以了嘛？…乱的很，重新设计规划」。
诊断出的重复（全部消掉）：

1. **同一排指标卡渲染两遍** —— `atlas/index.html` 8 张 vs `atlas/stats.html` 8 张，其中 **7 张逐字相同**；
2. **外壳把子应用自己的导航做了两遍** —— 模块 15 本来就有「总览｜统计面板｜预测平台 ↗」，被 `muteInnerChrome()` 藏掉，又在外面重做；
3. **外壳 chips 与子页读数逐项重复** —— `2,603 物种·20,950 模型` 与 `rvpsd.html` 自己那行一样；`4,810/92.4%/3,698` 与 Atlas 指标卡一样；
4. **「预测管线」内容其实没删掉** —— 模块 15 总览页里就有一整块「蛋白结构预测管线（缺口 3,698 条怎么补）」；
5. 外壳多一行「描述 + 本页直达锚点」，与标签副标题重复；
6. 三标签视觉语言不统一，切换时整屏风格跳变；
7. 藏 header 时丢掉了「预测平台 ↗」入口。

**改动**：

- **模块 15 `webapp/index.html` 重写为单页**：`stats.html` 的四节（完整率甜甜圈 / 缺口分层 / 来源组合明细 / 管线台账）全部并入；
  header 由深蓝横条（与外壳顶栏撞色）改为**浅色 sticky**，页签换成**页内锚点条**
  （总览 / 来源组合 / 蛋白检索 / 病毒级覆盖 / 缺口与完整率 / 管线台账），滚动时高亮当前小节。
  指标卡由两页各 8 张合并为**唯一一份 9 张**（并集，加 `reviewed`）。
- **`15…/webapp/stats.html` 退役**：本地 → `archive/_pending_delete_20261008/stats.html`（MANIFEST 登记，
  md5 `b023a14f…`）；线上 → `_backup_20261008_structures3dhub/retired/stats.html`；URL 301 回 `atlas/`。
- **外壳 `14…/webapp/index.html`**：3 标签 → **2 标签**（结构总览 / 3D 模型浏览）；`.strip` 卡片条并进
  `nav.topbar`（深色栏上的胶囊按钮），`.head` 描述行整行删除、`acts` 并进 topbar，
  4 颗 chips 删除 —— **顶栏从三条栏收成一条**。
- **`muteInnerChrome()` 不再藏子页 `body>header`**：atlas 的 header 现在是「页名 + 页内锚点条」，
  正是需要的第二层定位；只藏子页那颗浮动语言按钮。（rvpsd 的 header 本来就不藏。）
- **旧深链兼容**：`#stats` 回落 atlas 并滚到「缺口与完整率」；新增 `#atlas/<section>` 复合形式；
  `#pipeline` 仍优雅回落。
- **nginx**：`/etc/nginx/conf.d/plant-virus.conf` 就地补丁（+`location = /structures3d/atlas/stats.html { return 301 /structures3d/atlas/; }`，
  两处注释改「两标签」），备份 `plant-virus.conf.pre_singlepage`；`nginx -t` 通过后 reload。
  镜像 `deploy/nginx_full.conf` 与线上该区段 md5 **完全一致**（`47f622b2d54fe8746fce1c737c15f349`）。

**验收**：`_probe/check_structures3d_ui.py` 重写为 57 项（2 标签 / 顶栏无 chips / atlas header 不藏 /
锚点条 6 项 / 详情面板仍在舞台内 / `#stats` 回落 / stats.html 301）。本地 staging **57/57**，线上 **57/57**。
三个上传文件本地与线上 md5 逐字节一致（外壳 `ccd0584e…`、模块 15 index `d21271c4…`、common.js `da0f5be3…`）。

**文档同步**：`docs/README.md`、`docs/help/index.html`、`docs/help/uniprot3d.html`、`docs/resources.html`、
`docs/index.html`（首页卡片「four tabs」→「two tabs」—— 上一轮摘 pipeline 时漏改，本次一并修正）、
`USER.md`、两个模块 README、`reports/SECURITY_DEPLOY_20261008.md`、`deploy/nginx_full.conf`、`deploy/_new_conf_staging.conf`。

---

## [2026-10-08] — 后续调整：从 `/structures3d/` 摘除「预测管线」标签（Batch Folding Queue）

**背景**：老师复核统一入口后判定 **Batch Folding Queue（`16.fold_web` 的 ColabFold 队列）没啥用**，
从统一入口去掉。范围按老师选定 = **只去掉入口标签**，`/foldweb/` 服务与模块 16 一律不动。

- **外壳四标签 → 三标签**（结构总览 / 统计面板 / 3D 模型浏览）：`14.rvpsd_structures/webapp/index.html`
  删掉 `VIEWS.pipeline` 与 `ORDER` 里的 `'pipeline'`，同步改 meta description、注释与页脚文案
  （"Four views, three original pages" → "Three views, two original pages"）。
  **旧深链 `#pipeline` 优雅回落**到默认视图 atlas（`VIEWS[k] ? k : DEFAULT_KEY`），不白屏。
- **`pipeline.html` 退役**：本地移入 `archive/_pending_delete_20261008/`（MANIFEST 已登记）；
  线上移入 `_backup_20261008_structures3dhub/retired/`。内容页只是 `docs/help/fold.html`
  去掉全站 `<nav>` 的副本，**原帮助页仍在，无内容损失**。
- **`/help/fold.html` 撤销 301，恢复为独立帮助页**（由 nginx `location /help/` 提供）。
  nginx 只删掉 `location = /help/fold.html { return 301 /structures3d/; }` 一条 + 改两处注释
  （行数 379→379，location 行数不变；下载线上现版 → 本地打补丁 → 出 diff → 回传 → `nginx -t` → reload）。
- **引用回改**：`docs/help/index.html` 的 Batch Folding Queue 卡改回 `href="/help/fold.html"`
  （原先指向已不存在的 `#pipeline`）；`docs/index.html` 首页卡片、`docs/resources.html`
  资源卡、`docs/help/uniprot3d.html` 正文里的「Folding pipeline 标签」表述一并去掉。
- **文档同步**：`docs/README.md`（`/structures3d/` 改「三标签」；`/help/fold.html` 由 301 行改为普通页行）、
  `USER.md`、`14.rvpsd_structures/README.md`（删 pipeline.html 行）、`deploy/nginx_full.conf` 与
  `deploy/_new_conf_staging.conf` 镜像、`reports/SECURITY_DEPLOY_20261008.md` 的注。
- **验收**：验收脚本 `_probe/check_structures3d_ui.py` 断言改为 3 标签，并新增
  「统一入口无 pipeline 按钮」「`#pipeline` 回落 atlas」「`/help/fold.html` 仍是带全站导航条的独立页」
  三条探针。上传的 6 个文件**本地 md5 == 线上 md5**。

## [2026-10-08] — 蛋白结构三页整合为 `/structures3d/` 统一入口（外壳 + 四标签）

**背景**：`/help/fold.html`（折叠队列帮助）、`/uniprot3d/webapp/`（UniProt Structure Atlas）、
`/structures3d/`（RVPSD Molstar 查看器）本是同一主题的三个分散页面。按老师决策整合为一个入口，
**原三页逻辑零改动**（外壳 + 标签页 iframe，仿 `/relations/` 的做法）。

- **新入口 `/structures3d/`**：`14.rvpsd_structures/webapp/index.html` 改为**外壳**，四标签 =
  **结构总览**（`atlas/`）/ **统计面板**（`atlas/stats.html`）/ **3D 模型浏览**（`rvpsd.html`）/
  **预测管线**（`pipeline.html`）。原 Molstar 查看器 `index.html` **改名**为 `rvpsd.html`（内容一行未改，
  md5 `395c46b4…` 与改前逐字节相同）；`pipeline.html` = `docs/help/fold.html` 去掉全站 `<nav>`（判据：
  把 NAV 加回必须逐字节还原）。`molstar.html` / `vad.html` 的内部回链 `./index.html` → `./rvpsd.html`
  （否则子页会甩回外壳）。
- **外壳两个设计点**：① 只做壳 —— 子页一行未改，外壳仅往 iframe 注入一条样式藏掉子页自己的标题栏与
  语言按钮（`body>header`、`#pvdb-lang-btn`），免得叠成「两个导航栏」；② **高度刻意定死**（`.stage{flex:1}`），
  与 `/relations/` 的「随内容撑高」相反 —— RVPSD 查看器自身 `height:100vh`（撑高会与 iframe 视口自指成
  反馈环），Atlas 的 `#detail` 是 `position:fixed`（撑高后点表格下半部的行时面板跑到屏幕外）。
- **多 iframe 保活**：只切 `visibility` 不切 `display`（WebGL canvas 后备存储会被丢），最多保留 2 个
  （当前 + 上一个）。
- **nginx**（`conf.d/plant-virus.conf`，location 66→70，行 359→379）：新增
  `location /structures3d/atlas/`（直挂模块 15 的 webapp，**最长前缀优先**）、三个
  `location /structures3d/structures_{pdb,alphafold,selffold}/`（Atlas 查看器按 `../structures_*`
  相对路径读文件，故挂一级）、`build_data.py` 与 `colabfold_input/`、`*.db|log|tmp` 屏蔽 404。
  **旧入口全部 301**：`/uniprot3d`、`/uniprot3d/`、`/uniprot3d/*`、`/help/fold.html` → `/structures3d/`。
- **既有缺陷 A/B/C 一并补上**（老师选「全上」）：
  - **A**：Atlas 查看器缺结构文件 → 补传 `proteins.json` 真正引用的 **78 个 PDB cif + 435 个 AFDB cif（398 MB）**；
    `structures_selffold/` 被 0 条蛋白引用（`sf` 字段全空），暂不提供，fold_web 入库后自动生效。
  - **B**：RVPSD 缺 `structures_fullatom_vp`/`_afdb` → 补传 **2,909 vpSAT + 260 AFDB 全原子 PDB**；
    并补传新版 `fullatom_map.json`（**25,743 条**；旧版 22,574 条不含 vp/afdb，会让新版索引 3,032 条解析不到）。
  - **C**：VAD 批次（1.25 GB）从未部署 → 补传 `structures_vad/` + `structures_vad_dimers/`。
- **入口接线**：`docs/index.html` 把 RVPSD / Atlas / 折叠队列三张卡合成一张（首页入口卡片 18→16，
  与 README 记的 16 重新一致）；`docs/help/index.html`、`docs/help/uniprot3d.html` 引用改指
  `/structures3d/#atlas`、`/structures3d/#pipeline`。
- **验收**：本地 + 线上 Playwright 各 **42/42 通过**（判据是**基线对照**「不引入新错误」而非「零错误」）；
  线上数据抽样 `structures_fullatom`/`_domains`/`_candidates`/`_vp`/`_afdb` 各 100% 200、
  `structures_pdb` 78/78、`structures_alphafold` 435/435；VAD 单体 200/200、二聚体 195/200
  （缺的 5 条落在 24 条 VAD 未提供之内，自洽）；全站回归 24/24 = 200；旧入口 301 全部正确
  （含 `/uniprot3d/structures_index.tsv`）。备份 `/opt/plant_virus_db/_backup_20261008_structures3dhub`。
- **行尾纪律**：`14.rvpsd_structures/webapp/index.html` 与 `docs/index.html` 是 CRLF，其余 LF，
  逐文件按原行尾写回并断言。
- **顺带修正（口径）**：外壳顶部 chips、首页 `docs/index.html` 卡片、资源页 `docs/resources.html`
  的 Protein Structure 卡、以及 `docs/help/uniprot3d.html` 正文，原写「**1,832** 种 / **17,918** 蛋白」，
  是 2026-09-30 RVPSD-only 的旧数；2026-10-01 三源合并（RVPSD + vpSAT + AlphaFoldDB）后索引实为
  **2,603 种 / 20,950 蛋白**（线上 `structures_index.json` 的 `count_species`/`count_proteins`），
  而查看器自身早已按数据实时显示 2,603 —— **同一个页面上自相矛盾**。本次一并改正，并把资源页卡片
  描述从「AlphaFold2 预测」改成四标签统一入口的合述。

## [2026-10-08] — 部署 AI 模块安全加固（SSRF / 服务器 key 回退 / 匿名烧 key / 限流）

**背景**：`reports/AI_MODULE_DB_AUDIT_20261008.md` 审查发现——修复代码都在仓库里，但**线上从未部署**
（本地=已修版、线上=未修版）。本次按老师三项决策上线。报告：`reports/SECURITY_DEPLOY_20261008.md`。

- **`/api/chat`（primer-web）P0-5 完整部署**：`api_url` 由服务端固定为 DeepSeek 官方地址
  （忽略客户端传入 → 防 SSRF）；**取消服务器 key 回退**（无 key 返回 401，key 必须由浏览器用户自备）；
  新增 32KB 单条消息长度守卫（413）；顺带修掉前端引用**线上不存在**的 `ai-api-url` 输入框导致的 null 抛错。
  **不做整文件覆盖**——只打 6 处最小补丁，**保留线上 `/lib/` 自建静态库**（本地安全版把 bootstrap
  换成了 jsdelivr CDN，属国内不可用回归，刻意不引入）。
- **knowledge-rag**：部署 SSRF 护栏（`_llm_url_allowed`，严格比对 hostname 而非 `startswith`）、
  输入长度上限、`httponly` 会话 cookie、搜索 `limit` int 守卫、前端 XSS 转义加固。
- **literature-tracker**：部署 `require_api_token` / base_url 白名单 / body 上限 / papers.json 缓存 /
  不回显异常堆栈。按决策 **不启用 token**（`LITERATURE_API_TOKEN` 留空 → 装饰器 no-op），
  匿名烧 key 改由 nginx 限流兜底。
- **nginx 限流**：新增 `limit_req_zone zone=pvdb_llm rate=30r/m`，对 `/knowledge/query` 与
  `/literature/api/summarize/(paper|digest)` 两个**匿名可消耗服务器 key** 的端点限流
  （`burst=10 nodelay`，429）。对照 `/knowledge/search` 未限流，证明定向不误伤。
- **明文 key 移出**：`literature-tracker.service` 里的 `Environment="LLM_API_KEY=sk-a81b04…"`
  改为 `EnvironmentFile=-/opt/plant_virus_db/literature-tracker.env`（**权限 600**）。
  **⚠ 该 key 仍需老师在 DeepSeek 控制台轮换**（本报告仅移出明文，未轮换）。
- **行尾纪律**：生产 step5/knowledge 是 LF、literature 是 CRLF，部署后**逐一复核行尾未变**。
  补丁生成器初版因 `Path.write_text()` 在 Windows 做换行翻译而写出 CRLF，已改用**字节级 I/O** 修正。
- **验证**：SSRF→400、无 key→401、超长→413、限流→429（且未限流端点不受影响）；
  零回归 `/lib/bootstrap.min.css` 200、`/primers/` jsdelivr=0、knowledge/literature 均返回真实数据、
  全站 23 个入口全部 200。三个 systemd 服务 active。生产运行时为 **Python 3.8**
  （补丁已用 `ast.parse(feature_version=(3,8))` 校验）。

## [2026-10-07] — 修正 `/reference/` 月度增量口径：并列展示「序列数」与「新分类单元数」（方案 C）

**背景**：老师质疑 `/reference/` Monthly Incremental Update 的月度数字是「新增的已知病毒」还是
「新病毒」。复核发现页面展示的 `new_plant`（120/2233/1899/807/783/455/1244）**两者都不是** ——
它是实测值按 ~6.22% 等比缩放的派生值：数学上 `new_plant == floor(new_plant_raw × k)`，
k 的唯一可行区间 `(0.0622133403, 0.0622172843)`（宽 4e-6）恰含 `7544/121256 = 0.06221548`，
逐月精确复现；`round()` 无解。全仓库与线上**均无脚本产出该字段**，JSON 也不在 git 内。
复核报告：`reports/INCREMENTAL_METRIC_AUDIT_20261007.md`。

- **数据链三方互证**（运行日志 / 逐月产物 TSV 行数 / JSON 字段完全一致）：
  `scanned` = 去重后扫描数；`new_plant_raw` = 植物病毒命中（当月新入库植物病毒**序列条数**）；
  `new_taxids` = 🆕 新发现植物病毒 TaxID（真正的「新病毒」口径）。
  逐月 TSV `incremental_updates/<ts>/incremental_plant_viruses_info.tsv` 行数 =
  1,930 / 35,902 / 30,524 / 12,984 / 12,601 / 7,319 / 19,996，逐月精确吻合。
- **按老师决策（方案 C）改展示**：卡片并列显示「新增植物病毒序列」（主数字）+「N 个新分类单元」；
  汇总改为 `121,256 new plant virus sequences · 400,917 total viruses scanned · 311 new plant virus taxa`；
  区块底加口径脚注（sequences = 窗口内新入库记录；taxa = 此前未收录的分类单元）。中英双语
  （新增运行时 `t()` 助手 + 注册 `PVDB_onLangChange` 钩子重建卡片）。
- **JSON schema 变更**（`docs/data/incremental_status.json`，基线取**线上较新副本**）：
  `new_plant_raw` → `new_plant_sequences`；删除派生字段 `new_plant` / `total_new_plant`(7544)
  与冗余 `scanned_raw`；summary 原 `new_taxids: 226` 实为 `merge_to_ref` 的 "Added" 口径
  （与逐月 🆕 不同），改名 `ref_added_taxids` 保留，另设 `total_new_taxids: 311`
  （= 逐月求和，与卡片一致）。自洽校验：Σ序列 = 121,256 ✓、Σ扫描 = 400,917 ✓、Σtaxa = 311 ✓。
- **顺带发现并记录**（未改数据）：summary 的 `total_new_plant`(7544) 与其逐月之和(7541) 本就差 3；
  `new_taxids`(226) 与逐月之和(311) 口径不同却同名 —— 本次已分开命名。
- **Verification**：`deploy/check_reference_incremental_ui.py`（Playwright，本地与线上**各跑一遍
  17/17 通过、0 JS 错误**）；双语切换实测（EN/中文标签与汇总均正确）；`/reference/` 区域 5 页全 200；
  线上 md5 与本地逐字节一致（`4f8dad9b…` / `9359c356…`）；两文件行尾保持 LF（CR=0）。
  回退源：服务器 `docs/reference_index.html.bak_20261007.incrementalmetric` +
  `docs/data/incremental_status.json.bak_20261007.incrementalmetric`
  （改动前 md5 `0368ca73…` / `0a970667…`）。

## [2026-10-07] — fold_web 有限上线 /foldweb/（Basic Auth，无 GPU 模式）+ curl 兼容修复

- **决策变更**（应用户要求，原"刻意不反代"作废）：16.fold_web 部署到 39.106.101.94，
  nginx `/foldweb/` 反代 127.0.0.1:8800 并加 Basic Auth（凭据在本地密码管理器，
  严禁入库）；ZIP 上传上限收紧 2G（服务器磁盘余量小）；systemd 服务 `foldweb.service`
  常驻。Foldify 本就是在线服务，无需部署，webapp/help 已有入口与链接。
- **无 GPU 模式**：`FOLDWEB_PREDICT_CMD` 指向 `no_gpu_predict.sh`（中文提示改走
  上传结果入库通道，实测日志可见）；上传结果入库 / Foldify 导出 / 覆盖统计可用。
  服务器入库后需重跑 `webapp/build_data.py` 刷新线上 Atlas 页面。
- **修 3 个部署期 bug**：①服务器无 `colabfold_input/` 目录致 SQLite 建库 500（补 mkdir）；
  ②`/api/job/new` 对数组 payload 500（容错为 400/收下，API 调用方常见形状）；
  ③**服务器 curl 过旧不认识 `--retry-all-errors`**（7.71.0+ 才有）致收集 5 连败且
  `-s` 吞掉报错——foldcore 去掉该参数、curl 加 `-sS -L`、rc+stderr 记入任务日志、
  空 body 也判失败重试。
- 部署校验：公网无凭据 401 / 带凭据 200；stats API 账目正确；测试任务收集→无 GPU
  提示→error 全链路实测后清理。help/fold.html 双部署说明更新。

## [2026-10-07] — 口径对齐：新建 17.genome_proteome（9,022 基因组蛋白宇宙）+ 超算批量管线跑通

**用户点破口径错位**：15 模块的 4,810 条蛋白是 UniProt 收录口径（模式毒株），与 2 号模块
9,022 条病毒基因组不是一套体系；建库输入口径实为 72,691 蛋白（2026-05 批次）。从基因组
重建蛋白宇宙（新模块 `17.genome_proteome/`）：

- **蛋白全库**：9,022 accession 经 NCBI `efetch rettype=fasta_cds_aa` 批量拉取官方注释蛋白
  **29,059 条**（覆盖 8,091 基因组；其余 ~480 条为类病毒/无注释记录，不编码蛋白——
  12 个"失败"批实为 LC/AJ/AF 等类病毒 accession，生物学正确）。
  `docs/data/Plant_Virus_proteins.faa`；脚本 `oneoff_scripts/pv_proteome/fetch_all_proteins.py`。
- **聚类去冗余**：MMseqs2 easy-cluster 50% id/cov 0.8 → **11,017 结构代表**（90% 档
  20,550 几乎不省）。产物回传 `17.genome_proteome/`。
- **五路结构对账**：RVPSD 直配 675（protein_id↔GenBank 文件名；全库实点核对 24,606 条，
  VAD 新批次对植物病毒增量为 0）；PDB/AFDB/BFVD 经 UniProt 继承（代表 vs UniProt 4,810
  序列比对 ≥90% id，仅 320 代表可映射——基因组宇宙远大于 UniProt 模式株）。**有结构代表
  969（8.8%），缺口 10,048 代表**。明细 `17.genome_proteome/coverage_report.tsv`。
- **hx 站批量管线修复跑通**：SFTP 上传的 Windows 反斜杠文件名炸弹（posixpath.basename
  对 `D:/…/json\X.json` 失效）导致 Stage2 全灭 + MSA 白算 5 小时；远端 Python 改名修复，
  worker 池 v4（领任务制+断点续跑+增量复用 MSA+triton 失败自动换 cutlass）重提，
  首条 2303aa（A0A059WRQ4）复用 MSA+推理 18.4 分钟出 cif（ranking_score 0.51，
  已回传 structures_selffold/）。提交数上限逼出 worker 架构（365 任务只占 6 名额）。
- **昆山 4090 Notebook 实测**：SSH 网关转发需容器重启才建立；mmseqs-linux-gpu（CUDA
  build）部署跑通、结果正确（166 命中），但 **CPU 格式库无 GPU 索引生成入口（createindex
  --gpu 不识别），流式搬运 IO 拖死（286aa 777s），无速度优势 → 实例关机止损**。GPU-MSA
  正路 = Modal Option A（RomeroLab 托管 1.2TB prebuilt GPU 索引，--msa-only 端点国内实测
  可达，估 $0.1-0.5/条，需国际卡）或 hx 提额。
- 10,048 缺口预算：hx 现状 1 worker ~279 天；提额 128 核（8 worker）~35 天；
  提额+Modal MSA ~15-18 天。`17.genome_proteome/README.md` 有完整预算表。
- **跨机分工架构端到端验证通过（10-07 深夜）**：4090 "GPU 慢"是共享盘 IO 假象——
  库复制本地盘后 3059aa GPU search 仅 16s；**批量模式 365 条 vs small_bfd 一次 24 分钟**
  （索引载入摊薄，vs hx CPU ~730 小时）。完整 MSA 链 `createdb→search(--gpu 1)→
  result2msa(--msa-format-mode 5=A3M, 带 AF3 过滤参数)` 在 4090 跑通（Q0PIV3：11s+6s，
  112 条 a3m）；自写组装器内嵌 `unpairedMsa` 生成 AF3 输入 JSON，回传 hx 站实测
  **data pipeline 0 次搜索、9.88 秒完成（原 135 分钟）**，推理正常出 cif。新架构确立：
  4090=MSA 工厂（批量 ~500 条/天），hx=推理工厂（1 worker ~70 条/天，提额 8 worker 后
  与 MSA 产能匹配）；4090 撤销关机建议，转正为 MSA 工厂。

## [2026-10-07] — 上线验证抓出 webapp 渲染双 bug + /uniprot3d/ 入口重构

浏览器实测（非 HTTP 200 口径）发现并修复三个问题，均已上线复核：
- **stats.html / viewer.html 数据解构 bug**：`loadJSON` 返回 Promise.all 数组，
  两页却按单对象使用（`.then(S=>` / `.then(list=>`），导致统计面板全 undefined/NaN、
  查看器永远"未知 accession"。修复为 `.then(([S])=>` / `.then(([list])=>`。
  （此前所有验证只查过端点状态码，从未真正渲染——index.html 解构正确，一直正常。）
- **nginx /uniprot3d/ 根路径服务方式重构**：原 `index webapp/index.html` 直服方式下
  浏览器地址在模块根，页面相对引用（common.js、data/*.json）解析到根路径 404，
  首页成空壳。改为入口 301 到 /uniprot3d/webapp/ + 专用 alias location；
  viewer 的 ../structures_* 相对路径由模块根 location 继续承接。
- 提醒：webapp 静态资源带 `expires 10m`，更新 HTML 后浏览器可能用缓存，
  验证需强刷或带查询参数。
- 线上复核（浏览器截图 + DOM 计数）：总览 8 卡/14 行组合条形图/检索表、统计面板
  8 卡/3 段环形图/缺口表(合计 365)/组合明细 20 行/台账 6 行，账目与索引一致。

## [2026-10-07] — /uniprot3d/ 轻量上线（39.106.101.94）

- 15 号结构站（webapp 三页 + structures_index.tsv + virus_coverage.tsv）与门户增量
  （docs/index.html 含新模块入口 + help/ 全套含 fold.html）已部署到阿里云，
  nginx conf 差量插入 uniprot3d 四个 location（模块根 alias + colabfold_input/ 与
  *.db|log|tmp 屏蔽 404）+ webapp 裸目录 301 收口到根；旧 conf 备份为
  plant-virus.conf.bak_20261007_uniprot3d。
- 线上验证：/uniprot3d/、stats.html、viewer.html、三个数据 JSON、索引 TSV 全 200；
  运行期产物 404；14 个既有模块回归全 200；门户首页出现 /uniprot3d/webapp/ 入口。
- 边界：554MB PDB + 182MB cif 结构文件未上传（用户选择轻量先上线），线上 3D 查看器
  点开具体结构会 404，补传即恢复；fold_web (16) 按设计不公网暴露（无鉴权），
  走 SSH 隧道在 GPU 服务器使用。
- deploy/nginx_full.conf（含全部 location 的配置 source of truth）与
  deploy/check_site_routes.py（docs 根相对链接线上缺口扫描器）首次入库。

## [2026-10-06] — fold_web/webapp/Foldify 全链路复验：修复 Foldify 导出 500 + 沙箱回归测试

- 沙箱端到端回归测试新增 `16.fold_web/smoke_sandbox.py`（11 项断言）：临时模块副本 +
  stub 预测器，覆盖首页/stats 账目、FASTA 上传→队列→预测→入库（SELF 落盘 + sources
  翻转）→pending 联动、Foldify 导出 ZIP 结构（manifest/README/全部 ≤600aa）；
  **不写真实 structures_index.tsv**，真实索引只读。
- 借此抓出并修复真 bug：`foldcore.py` 的 `fetch_fasta_map` 使用 `tempfile.mkstemp`
  但未 import，导致 `/api/export/foldify` 实际请求 500（此前仅文档层面"沙箱通过"）。
  修复后 11/11 全绿，导出端点实拉 UniProt 验证通过（P03562/P03567/P21935）。
- 复验确认真实数据无污染：structures_index SELF 标记 0 条（此前会话的
  P03567=BFVD,SELF 为其沙箱副本状态）；`structures_selffold/` 仅含 alphafast 管线
  真实 AF3 试跑产物（A0A059WRQ4，5 文件）。
- 15 webapp 9 端点复验 200，stats.json 账目与索引一致
  （4,810 蛋白/413 物种/own 1,112=23.1%/缺口 365/BFVD 4,366/RVPSD 910/AFDB 435/PDB 80）。

## [2026-10-04] — AF3 权重就位：免申请直链下载（973 MB → 16.fold_web/models/）+ AlphaFast 通道评估

- 核实官方仓库：DeepMind **已取消 AF3 权重的表单申请制**，改为公开直链
  `https://storage.googleapis.com/alphafold3/af3.bin.zst`，下载即受
  Model Parameters Terms of Use 约束（非商业/禁临床/权重不得转分发；学术合规）。
  AlphaFast README 的"表单申请 2–5 个工作日"说法已过时。
- 下载链路：直连需 `curl --ssl-no-revoke`（schannel 吊销检查被墙误报
  CRYPT_E_REVOCATION_OFFLINE，加参数后 206 正常取流，平均 ~620 KB/s 约 25 分钟）；
  系统代理 127.0.0.1:8081 对 https CONNECT 握手失败未采用。
- 完整性校验：1,020,545,840 字节精确匹配 + zstd 帧头 `28b52ffd` +
  Python zstandard 全量流解压 1,146,811,260 字节通过
  （sha256 前 16 位 `df8bbf2621f17dd3`）。`16.fold_web/models/` 已入 .gitignore。
- AlphaFast（RomeroLab/alphafast）评估：MMseqs2-GPU 替换 Jackhmmer（同源搜索
  68.5×、端到端 22.8×，4×H200 约 8 s/输入；Modal 基准 $0.035/输入，仅支持
  信用卡，不支持支付宝/微信）。对照缺口：365 条零覆盖蛋白实际 286–3,471 aa
  （304 条 >2,700；最长 3,471 aa 在 AF3 token 预算内可直跑，切块精修可选）；
  三路径中本机 Docker 不可行（无卡）、Modal 最贴合（全套约 $30–80）、
  超算需先确认 NVIDIA 卡型（昇腾等国产卡跑不了 MMseqs2-GPU/JAX）。
- **AF3-dialect JSON 输入包已生成**：`prepare_alphafast_input.py` 复用 FASTA
  抓取通道，产出 `alphafast_input/json/` 365 个任务（id=["A"]、seed=1、
  version=1）+ manifest.tsv + README（三种运行模式与手动回传说明），
  全量 schema/序列/长度校验通过；`json/` 目录不入库（30 秒可重生成）。

## [2026-10-02] — 15 模块宇宙收紧：去除噬藻体/绿藻病毒（6,803 → 4,810 条）

宿主口径从 Viridiplantae(33090) 收紧为**必须含陆生植物 Streptophyta(35493)**，
整体剔除 8 个绿藻病毒物种共 **1,993 条**蛋白（PBCV-NY2A 877、PBCV-1 849、
MpV-SP1 243、MpRV 11、PBCV-IL3A/PoV01/NC1A/XZ-6E 零头；与陆生组零重叠），
留档 `removed_green_alga_viruses.tsv`；同步删除其独占结构文件（39 PDB + 898 AF 模型，
约 380 MB）。重建顺序踩坑：`sifts_sweep.py` 不重建交叉引用基线，必须先跑
`uniprot_structure_fetch.py pdb` 再跑 sweep，否则 union 仍按旧清单算。

**收紧后终账（四路对账）**：4,810 条（reviewed 1,274）；PDB 实验结构 218（554 MB）、
AFDB 现役模型 435（182 MB）、RVPSD 桥接 910、BFVD 命中 4,366；**任一来源有结构
4,445（92.4%），真零 365 条**（304 条为 >2,700 aa 多聚蛋白需切分，reviewed 仅 31）；
物种级零结构 6/413。昆虫病毒经实验性植物宿主混入的个例（FHV 9 条）暂保留，
README 已注明。GCVA 补充批次（枸杞弹状病毒）不受影响。

## [2026-10-01] — 15 模块收口：SIFTS 反查 + RVPSD 对账 + BFVD 接入 + 蛋白级结构总索引 + GCVA 补充批次

`15.uniprot_plant_virus_structures` 收口为"可复算的结构可得性总账"：

- **BFVD 接入（NAR 2025, gkae1119，最大增量）**：351,242 个病毒蛋白 UniRef30 簇代表
  的 ColabFold 结构库，专补 AFDB 不含病毒。对全部 6,803 条经
  `bfvd.foldseek.com/api/{acc}` 逐条查询（`bfvd_lookup.py`），命中 **6,358（93.5%）**，
  其中 4,391 条只有 BFVD 有。四路合计 **6,437/6,803（94.6%）蛋白至少一路结构，
  真零只剩 366 条**（304 条为 >2,700 aa 多聚蛋白，需切分后折叠）；物种级零结构
  从 157 个缩到 6 个。结构文件托管 workers.dev 本机不可达（README 有说明）。
- **SIFTS 反查**：EBI SIFTS 全量映射表联表（RCSB Search API 的 UniProt 字段不开放
  批量检索，实测），3,006 条链级映射，比 UniProt 交叉引用多发现 5 个 PDB 条目
  （1FVI/21AW/8QKP/9RP8/9VJD），PDB 实验结构最终 **258/258 校验通过**（680 MB）。
- **RVPSD 对账**：经 GenBank 蛋白 ID 桥接（UniProt 公开 idmapping 对
  `to=EMBL-GenBank-DDBJ` 实测返回空，改 JSON 流直抽 ProteinId，9,122 对），
  从 14 模块 5 个 manifest 命中 910 条蛋白。
- **蛋白级总索引 `structures_index.tsv`**：6,803 条蛋白 × {PDB, AFDB, RVPSD}，
  **2,046 (30.1%) 至少一路结构**；4,757 条三路皆无，按折叠难度分层输出
  `pending_prediction.tsv`（P1 reviewed 619 / P2 unreviewed 3,779 /
  P3 多聚蛋白 304 / P4 极小 55）。
- **GCVA 补充批次**：Cytorhabdovirus sp. 'lycii'（OR489165.1，枸杞病毒）UniProt
  全无收录，模块宇宙之外单独立批 `structures_supplementary_gcva/`——本地
  AlphaFold3 的 6 个蛋白 model_0 全部并入并带 pLDDT 统计（N 80.8 / L 77.3 /
  M 37.8，符合弹状病毒生物学预期）。

## [2026-10-01] — 新增 `15.uniprot_plant_virus_structures`：UniProt 植物宿主病毒蛋白结构全量落盘

从 UniProtKB（release 2026_03）把"病毒分类 10239 ∩ 植物宿主 Viridiplantae 33090"的
6,803 条蛋白清单与其结构层全部下载落地，与 `14.rvpsd_structures`（RVPSD AF2 第三方
模型）互补——本模块是 **UniProt 官方交叉引用**指向的结构：

- **PDB 实验结构 258 个**（118 条蛋白有 PDB 交叉引用 = 253 个；另经 EBI SIFTS 全量
  联表反查补齐 UniProt 滞后漏掉的 5 个；3,006 条链级映射），mmCIF，680 MB，
  258/258 校验通过（`data_` 头 + `_atom_site.`）。
- **AFDB 现役模型 1,333 个**：对全部 6,803 条逐条探测（交叉引用仅 1,093 条，≠覆盖
  真值；漏网的 262 个靠全量探测补齐），mmCIF 解压后 334 MB，1,333/1,333 校验通过；
  其余 5,470 条确证 AFDB 无模型（多为病毒 TrEMBL，AFDB 覆盖不含）。
- **蛋白级总索引 `structures_index.tsv`**：与 14.rvpsd_structures 对账（经 GenBank
  蛋白 ID 桥接，9,122 对），三源合计 **2,046/6,803 (30.1%) 蛋白至少有一路结构**
  （PDB 122 / AFDB 1,333 / RVPSD 910），4,757 条三路皆无。
- 踩坑记录（README 第五节）：`xref:pdb` 非合法查询字段；AFDB 文件已换代到
  `model_v6.cif`（v4/.gz 全 404），且名义 `.cif` 实际回传 gzip 流；RCSB Search API
  的 UniProt 字段不可批量反查（走 SIFTS 联表）；UniProt 公开 idmapping 对
  `to=EMBL-GenBank-DDBJ` 返回空（改 JSON 流直抽 ProteinId）。
- 入库物：README、全量清单 TSV、pdb/afdb 链接表（含 SIFTS 联表、`afdb_links_all.tsv`）、
  蛋白级总索引、下载 manifest、脚本 `oneoff_scripts/uniprot_pdb_fetch/`（断点续跑）；
  结构本体约 1.0 GB 已 gitignore。

## [2026-09-30] — `/relations/` 外壳（续）：消掉 iframe 内的重复标题 + 修掉 `/vector/` 死空白

承接同日上一条「消除两个导航栏 + 四个 hash 变真子页面」。老师看过线上后反馈
**「还是出现重复」**（截图里标题出现两遍）。

### 症状与根因

**重复标题来自两层，肉眼看起来像「一条标题写了两遍」：**

| 层 | 元素 | 位置 |
|:--|:--|:--|
| 外壳 | `.strip button.vtab > span.t`（四个视图切换条） | y≈116 |
| iframe 内 | `/network/` 自带的 `body > .tabs`（vh / tvh 切换条） | y≈25 / 33 |

`/network/` 的 `.tabs` 是它**页面自身**的切换条，在外壳里与外壳的 `.strip` 功能完全重叠
→ 显示出来就是「同一个标题两遍」。实测重复数（可见 + 有高度 + `innerText` 含
"host network" 且无更深子元素也含的最内层节点）：**graph 2、tvh 2、sankey 0、vector 0**。
`/association/` 与 `/vector/` 源码里没有 `.tabs`（已核 `8.plant-insect/vector_page.html`
与线上 HTML），所以 `body>.tabs` 只命中 `/network/`。

**另一个空白来源（与上一轮那个 41px 棘轮无关）**：`.stage{min-height:min(74vh,700px)}`
在 900 高视口下是 666px，**压过**脚本设的内联 `height` —— 当 `/network/` 内容缩到 573px 时
`.stage` 仍是 666px，底部留 93px 空白。

**上一轮那个 41px 棘轮也一并修掉**：`fitFrame()` 原本量 `documentElement.scrollHeight`，
内容比 iframe 视口矮时它被钳到视口高度 → iframe 高度只涨不缩。改量 `body.scrollHeight`
（不被钳制）后，`/vector/` 底部死空白 41px → **1px**。

### 改动（`docs/relations/index.html`，23,474 B → 25,915 B，纯 LF，CRLF 保持 0）

中途 24,045 B 是「只修棘轮」那一版，已单独部署过；最终版 25,915 B。四处：

1. **藏掉 iframe 内的切换条**：注入样式再追加 `body>.tabs{display:none!important}`。
   按钮**留在 DOM 里**（`#tab-vh` 仍在）→ `/network/` 自己的脚本不被打断。
2. **`fitFrame()` 改量 `body.scrollHeight`**（棘轮修复，见上）。
3. **撤掉 `.stage` 的 min-height**：`show()` 与 `fitFrame()` 里显式
   `stage.style.minHeight = knownH ? '0' : ''`，让内联 height 真正说了算。
4. **钉住内层画布高度**：注入 `#chart{min-height:480px!important}`。藏掉 `.tabs` 后
   `/network/` 少 76px，而它的 `#chart{min-height:clamp(0,100vh-228,480)}` 在 iframe 里
   是**自指**的（`100vh` = iframe 高）→ 画布会跟着缩（实测 480→363）。这条只在外壳里生效，
   不影响独立访问 `/network/`；对 `/association/` 实测**无影响**（`#chart` 改前改后都是 816px）。

### 部署与验证

- **A/B（`ab_final.py`，同一 1440×900，静置 9s）LIVE → 候选 D**：

  | 视图 | 重复标题 | `#chart` 高 | `.stage` 空白 | `.tabs` |
  |:--|:--|:--|:--|:--|
  | sankey | 0 → 0 | 816 → 816 | 0 → 0 | absent → absent |
  | graph | **2 → 0** | 480 → 480 | 0 → 0 | flex → **none** |
  | tvh | **2 → 0** | 523 → 523 | 0 → 0 | flex → **none** |
  | vector | 0 → 0 | — | 0 → 0 | absent → absent |

  JS 错误 0 条。逐文件 scp，线上 md5 == 本地 md5 == `b491dbf9b2964ae058f8edadd5a8e9b3`。
- 备份（服务端 `docs/relations/`）：`index.html.bak_20260930c.ratchet`（`7bf17e8a…`，本轮起点）、
  `index.html.bak_20260930d.tabs`（`065cc00a…`，动 `.tabs` 之前）。
- **`docs/relations/work/check_relations_nav.py`（线上，含反向对照）：81 passed, 0 failed。**
  脚本本轮重写：`KNOWN_DEAD` 清空（41px 已不存在）；静置改 `SETTLE_MS = 7000`
  （力导向图会把外壳 400ms 轮询推迟 2–5s，3.2s 窗口曾把结论整个量反）；新增三组断言 ——
  重复标题数 == 0、`.tabs` 只剩空壳（`display:none` 且 `#tab-vh` 在）、内层 `#chart ≥ 480px`、
  `.stage` 空白 == 0。反向对照（`REL_PRE` = 原始外壳 20,692 B / `76bb5cde…`）证明改前
  nav 确实占位 43px（`/vector/` 40px）、graph/tvh 重复数确实为 2、`.tabs` 确实是 `flex`。
- **跨态判据（本轮修正过一次，如实记录）**：
  * `sankey` / `vector`：上移量 == nav 高（43 / 40），**文档高度减少也恰好等于** nav 高 —— 逐像素。
  * `graph` / `tvh`：上移量 == nav 高 + `.tabs` 的 margin-top（**55 = 43 + 12**），逐像素；
    但**文档高度差不作断言** —— `/network/` 的 `body` 是 `height:100vh` 的 flex 列，
    文档高度由 iframe 视口反推（自指），且本轮又钉了 `#chart` 高度，差值是多个信号叠加
    （实测 130，而 nav + `.tabs` 外框 = 43+76+12 = 131）。第一版我把这两个视图也写成
    「差 == nav 高」，5 条断言因此报红 —— **是判据写错，不是页面有问题**。
- **`docs/relations/work/check_subpages.py`（线上）：30 passed, 0 failed**（四个子页面
  title 互不相同、permalink 指 `#<hash>`、按钮打开 `/relations/#graph`、切语言 title 跟着变）。

### 已知未处理（如实标注）

- **页脚仍保留指向独立路由的 `<a href="/association/">` 等链接**，承载「三个源页面均未改动」
  的出处说明，未擅自删。
- **`#chart{min-height:480px!important}` 是外壳内全局规则**，不区分页面。实测对
  `/association/` 无影响（816px 未变）、`/vector/` 无 `#chart`，故未再收窄选择器；
  若日后有内层页的自然高度 < 480px，会被这条顶高。
- **上一轮列出的「`/vector/` 底部 41px 空白」已关闭**（现 1px，在 ±2 容差内）。

## [2026-09-30] — 三处导航条删除已下线的「Virus Profile」项

### 缘由

老师反馈：`/genes/gene_browser.html#nlr` 的导航条里有 `Virus Profile`，且「导航栏全都有」。
核查属实：`/virus/` 早已下线（301 → `/explorer/`，功能并入 Explorer 的「病毒档案」Tab，
见 `docs/README.md` 路由表），但该导航项仍残留在 3 个活页面的 `<nav>` 里。

枚举全站 33 个活 html（含 `<nav>` 的 32 个）后确认：站内共 **4 套导航家族**，只有 2 套含该死项。

| 文件 | 家族 | nav 项数 |
|---|---|---|
| `docs/genes/gene_browser.html` | D genes 局部 | 9 → **8** |
| `docs/photos.html` | C 全站 nav（旧版） | 15 → **14** |
| `docs/resources.html` | C 全站 nav（旧版） | 13 → **12** |

`help/*`（16 页）与参考库子站（5 页）本就是无该项的新版导航，未动。

### 改动（字节级删除，只移除那一个 `<a>`）

| 文件 | 行尾 | 删掉的字节 | 大小 |
|---|---|---|---|
| `docs/genes/gene_browser.html` | LF | `  <a href="/virus/" data-i18n="Virus Profile\|病毒档案">Virus Profile</a>\n`（整行） | 270,888 → 270,811（−77） |
| `docs/photos.html` | CRLF | 同上，含 `\r\n`（整行） | 26,372 → 26,294（−78） |
| `docs/resources.html` | LF | `<a href="/virus/" …>Virus Profile</a>`（该 nav 压成一行，只删元素） | 83,286 → 83,212（−74） |

### 验证

- **零回归判据**：`new == old.replace(REMOVED_UNIT, b"", 1)` **且** `old.count(REMOVED_UNIT) == 1`
  → 三文件全 PASS；导航项差集恰为 `{Virus Profile}`、`data-i18n` 词条各 −1、nav 内 `/virus/` 残留 **0**。
- **行尾不变式**：`gene_browser` bareLF 984 → 983（= 删掉的那一行）、`photos` CRLF 407 → 406、
  `resources` 361 → 361（删的是同行内元素，不动换行）。
- **部署前同步性证明**：三文件本地 md5 与线上**改前** md5 逐个相等
  （`aceea7ac…` / `9dfc5b26…` / `5bd786d3…`）⇒ 无既存漂移，本次推送只带来本改动。
- **线上复核**：三页 md5 = 本地改后 md5（`937b4476…` / `352c785d…` / `a4a9e0ce…`）；
  真 Chrome 无头实测导航条：8 / 14 / 12 项、**单行**、`overflowX = 0`、无空/不可见项、无 `Virus Profile`。
- 备份：本地与服务端各一份 `*.bak_20260930.navvirusprofile`（md5 均等于改动前版本，另跑 `md5sum` 核对）。

### 有意未改动 / 附带发现

1. `gene_browser.html` 第 884 行的 `href="/virus/?virus=…"`（病毒名标签，JS 模板拼的）**未动** ——
   那是内容型链接，不是导航项。**但它实际已失效**：`/virus/` 的 301 到 `/explorer/`
   **会丢掉查询串**（实测 `?virus=X` 最终落在 `http://…/explorer/`，无参数）→ 点击标签不会带出对应病毒。**待老师定**。
2. `photos.html` / `resources.html` 的 nav 属**旧版**（缺 `Relations` / `EVE` / `Phylo`），
   与 `help/*` 的新版不一致 —— 本轮只按要求删 `Virus Profile`，**导航版本对齐未做**。
3. 部署时一次 `scp` 混传了不同目录的文件，`genes/gene_browser.html` 被**拍平**落成 `docs/gene_browser.html`
   （站点根下的野文件）→ 已移入 `archive/_pending_delete_20260930/docs_misfiled_gene_browser.html`
   并登记 `MANIFEST.tsv`；线上 `/gene_browser.html` 复测 **404**。

---

## [2026-09-30] — 首页 `/relations/` 卡片介绍文字精简（可见 351 → 241 字符）

### 症状

上一轮精简 `/phylo/` 之后，Data Resources 组的 `/relations/` 卡片成了整页最长的一段介绍：
可见文字 **351 字符**、**9 行**（文字自然高度 187.2 px ÷ 行高 20.8 px），
同排 Reference DB 169 / Photos 152 / EVE 235。该行高度 **366 px**，由它决定。

### 改动（`docs/index.html`，CRLF，11,673 → 11,557 B）

只替换该卡 `<p>` 正文，标签结构与其余字段（`h3` / `.path` / `.go` / `href`）一字未动：

- **删**：`with the literature evidence behind each record`（压成 `literature-backed`）
  与末句 `&mdash; 1,375 of them carry a validated host and feed the triplet network`。
- **留**：四个视图的枚举（Sankey / 两个网络 / 表格）与三个头条数字
  （14,791 病毒–宿主对、199,070 GenBank 登录号、1,806 条媒介记录）。

改后 **6 行**、241 字符；该行高度 366 → **304 px**。

### 结果

至此 **Data Resources 与 Analysis Tools 两行的卡片高度都是 304 px**。
全站 16 张卡最长的是 `/relations/` **241** 字符（其后 `/eve/` 235、`/phylo/` 228、`/explorer/` 220），
分布已收敛到 96–241 区间，不再有单张卡把整行撑高。

### 验证

- **强形式同步性证明**：把本次替换**重放到线上原文件**（已含上一轮的 `/phylo/` 改动）上 →
  与本地改后文件**逐字节相同**（md5 `f60ddd4ef08228dbf830463e06c661d0`）⇒ 线上无既存漂移，
  并断言**上一轮的改动未被回退**。
- **行尾不变式**：CRLF 86 → 86、bare LF 0 → 0。
- 备份：服务端 `docs/index.html.bak_20260930d.relationscard`，md5 = `0f0693bb…`
  （= 本轮改动前版本，另跑 `md5sum` 核对，**不靠 `cp` 退出码**）。单文件 scp，本地/服务器/线上三方 md5 一致。
- 无头浏览器（线上）：`a.card` **16** 张、16 个卡片 `href` 全部 **200**、**0** JS 错误、**0** 个 4xx/5xx。
- 该 `<p>` 无 `data-i18n`（与全站其他卡片一致，英文单语）→ 不涉及 i18n 词条。

### 有意未改动

`docs/relations/index.html` 页面本身与 `docs/relations/work/` 下的验收脚本 —— 本轮只动门户卡片文字。

---

## [2026-09-30] — 首页 `/phylo/` 卡片介绍文字精简（可见 570 → 228 字符）

### 症状

`docs/index.html` 的 Analysis Tools 组里，指向 `/phylo/` 的卡片 `<p>` 是整页最长的一段介绍：
可见文字 **570 字符**，是同排另外三张卡（Explorer 220 / Metabuli 123 / PV-miRNA 120）的 2.6–4.8 倍，
渲染成 **15 行**（文字自然高度 312.0 px ÷ 行高 20.8 px）。CSS grid 的行高由最高的一张卡决定
→ 该行被撑到 **491 px**，另外三张卡下方各留出约 190 px 空白。

> 口径：可见字符数一律取**浏览器渲染后的 `innerText.length`**。等价的手算方式是
> 「剥掉标签 **+ 完整解实体**（`&mdash;`→`—` 各算 1 个字符）」；只替换 `&mdash;` 而漏掉
> `&ndash;` 会数偏（本条最初报的 570 恰好正确，中途一度按错误推断"更正"成 558，**已回改**）。
> 行数不要用 `Range.getClientRects()` 数 —— `<b>` 会把一个视觉行算成多段
> （实测同一个 6 行段落数出 12）；也不要用 `<p>` 的高度除以行高 ——
> `.card p{flex:1}` 会把它**拉伸填满卡片**。正确做法：临时 `el.style.flex='none'` 量文字自然高度。

### 改动（`docs/index.html`，CRLF，12,027 → 11,673 B；字符数 11,738 → 11,384，差额 289 为多字节字符）

只替换该卡 `<p>` 的正文，标签结构与其余字段（`h3` / `.path` / `.go` / `href`）一字未动：

- **删**：`grey backbone of realm/kingdom/phylum/class/order plus the 73 non-plant families…`
  以及末句 `The two use different conventions: … not the whole family.`
- **留**（口径纪律要求「分类树 ≠ 分子系统发育树」必须写明，压成两个括号）：
  `Two complementary views of plant virus evolution: the ICTV MSL41 taxonomy tree (set nesting,
  no branch lengths) and official molecular trees from ICTV Report chapters (maximum-likelihood,
  real branch lengths and support values).`

改后渲染 **6 行**，与同排其他卡一致；该行高度 491 → **304 px**。
改后长度 228 字符，在 16 张卡里排第 3（原先第 1），与中位数齐平。

### 验证

- **强形式同步性证明**：把本次替换**重放到线上原文件**上 → 与本地改后文件**逐字节相同**
  （md5 `0f0693bba3e735b38a94c6b0501c0cb6`）⇒ 线上无既存漂移，差异全部来自这一处替换。
- **行尾不变式**：CRLF 86 → 86、bare LF 0 → 0（纯行内替换，未增删行）。
- 备份：服务端 `docs/index.html.bak_20260930c.phylocard`，md5 = `36e3f326…`
  （= 改动前版本，另跑 `md5sum` 核对，**不靠 `cp` 退出码**）。单文件 scp，本地/服务器/线上三方 md5 一致。
- 无头浏览器（线上）：`a.card` **16** 张、`div.card` **0** 张（与改前一致）；16 个卡片 `href` 全部 **200**；
  **0** JS 错误、**0** 个 4xx/5xx。
- 该 `<p>` 无 `data-i18n`（与全站其他卡片一致，英文单语）→ 不涉及 i18n 词条，`docs/README.md` 无联动项。

### 有意未改动

- `docs/help/phylo.html` 里也写了「73 non-plant families」，但那是**帮助页对功能的说明**，不是这张卡的副本。
- `docs/phylo/work/patch_index_merge_phylo.py` 是 2026-09-22 建卡时的**历史补丁脚本**（内含当时的卡片原文）
  → 属快照，不动。

### 顺带实测（未改，待老师定）

按同样口径量了全部 16 张卡：`/relations/` **393** 字符仍是最长的一张（比改前的 `/phylo/` 短，但明显高于其余）。

---

## [2026-09-30] — `/relations/` 外壳：消除「两个导航栏」+ 四个 hash 变成真正的子页面

### 症状与根因

`/relations/` 是把三个独立页嵌进 iframe 的外壳。外壳自己有一条 `nav.topbar`，
而**嵌进来的每一页也各有一条导航条**（`/association/`、`/network/` 是 `nav.topbar`，
`/vector/` 是一整套带 `.top-row`/`.sub-row` 的全站导航条）→ 页面上叠出「两个导航栏」。
实测确认不是本地漂移：本地 md5 与线上一致（`76bb5cde09cc822d3a4d0c01b1bbd723`），
源码注释也写明「所有页面自身一行未改」。

同时四个视图共用同一个 `<title>`，且「来源页面 /association/」外链与「Open standalone」
按钮都把用户带离本页 —— 与「四个视图是本页的子页面」的定位不一致。

### 改动（`docs/relations/index.html`，20,692 B → 23,474 B，纯 LF，CRLF 保持 0）

1. **藏掉内嵌页的导航条与语言按钮**：`muteInnerLang` → `muteInnerChrome`，
   注入样式由 `#pvdb-lang-btn,#pvdb-i18n-btn{display:none!important}` 再追加
   `body>nav{display:none!important}`。三个源页的 `nav` 都恰好是 `body` 的直接子级
   且全页唯一（实测），故 `body>nav` 精确命中，不会碰到 `.controls`/`.detail`。
2. **四个 hash 变成子页面**：新增 `paintTitle()`，按当前视图改写 `<title>` 的
   `data-i18n` 属性**与** `document.title`（`i18n.js` 的 `apply()` 会 `textContent`
   覆盖 `<title>`，只改其一会被打回固定值）；`paintDesc()` 的「来源页面」外链改为
   **本页直达锚点** `#<view>`；`#btn-open` 由「Open standalone」改为
   「Open in new tab」，打开 `location.pathname + '#' + key` 而非独立路由。
3. **语言切换即时重绘**：把 400 ms 轮询体抽成 `repaintForLang()`，
   外壳语言按钮包装 i18n 的 DOM0 `onclick` 后**同步**调用它。

### 部署与验证

- **同步性证明（强形式）**：把上述四处编辑**重放到线上原文件**上，结果与本地改后文件
  **逐字节相同**（md5 `7bf17e8a3d842a95d375140e7756af02`）⇒ 线上无既存漂移，
  本次差异全部来自这四处编辑。
- 备份：服务端 `docs/relations/index.html.bak_20260930b.subpages`，
  其 md5 = `76bb5cde…`（= 改动前版本，另跑 md5sum 核对，不靠 `cp` 退出码）。
  逐文件 scp，线上 md5 与本地一致。
- `docs/relations/work/check_relations_nav.py`（线上，含反向对照）：**52 passed, 0 failed**。
  反向对照用改动前 HTML 证明「改之前内嵌 nav 确实可见且占位 43 px（`/vector/` 40 px）」，
  并断言文档高度/首个内容块**恰好**随 nav 高度变化。
- `docs/relations/work/check_subpages.py`（线上）：**30 passed, 0 failed**。
  四个视图 title 互不相同、permalink 指向 `#<hash>`、按钮打开 `/relations/#graph`
  且不再开 `/network/`、切语言后 title 变「病毒–宿主网络 · 病毒-媒介-宿主关系」。
- 死空白 A/B（线上，page.route 换回改动前外壳）：sankey / graph / tvh 三页 iframe 高度
  **恰好减少 43 px**、底部零空白；`/vector/` 见下。

### 已知未处理（如实标注，非本轮范围）

- **`/vector/` 视图底部留 41 px 空白（实测 4/4 稳定）**。藏掉 nav 后内容少 40 px，
  但 `fitFrame()` 量的是 `documentElement.scrollHeight` —— 内容比 iframe 视口**矮**时
  它被钳到视口高度（实测 `html.scrollHeight=1358` 而 `body.scrollHeight=1318`），
  于是 iframe 高度**只涨不缩**。反证：把 nav 强行 `display:block` 回来（navH=40），
  `docScrollH` 仍是 1358 不动 ⇒ 该值在此视图不含信息。
  这个「棘轮」是外壳**既有**性质（`/graph/` 一直有 112 px 内容被裁切，本次反而改善 43 px），
  修法是把测量换成不被钳制的值（如 `body.scrollHeight`），但会动到四个视图共用的
  高度逻辑，**未擅自改**，等老师定。
- **页脚仍保留指向独立路由的 `<a href="/association/">` 等链接**（第 167–168 行）。
  它承载的是「三个源页面均未改动」的出处说明，未擅自删。
- **外壳语言按钮的端到端切换耗时线上 1.3–3.3 s**（改动前 2.1–6.1 s，区间重叠）。
  页内分解（capture 监听 + 包装 `repaintForLang`）：点击事件真正派发到处理器后
  重绘只用 **0.2–0.5 ms** ⇒ 耗时几乎全在「浏览器派发点击事件时排在 iframe 力导向图后面」，
  外壳无法改善。第 3 条改动去掉的是「依赖 400 ms 轮询」这一层，不是主因。

## [2026-09-30] — `/eve/` Cases & QC 视图留白修复（三块 grid 统一 band）

### 症状与根因

线上 `/eve/?view=qc` 三块面板之间留白异常大。实测（1600×950，`#chart` 高 685 px，
读 ECharts `grid[i].coordinateSystem.getRect()`）：

| grid | 改前声明 | 实际 y/h | 类目数 | band = h/类目数 |
|:--|:--|:--|:--|:--|
| 0 案例 | `top: 26`(px), `h: 30%` | 26.0 / 205.5 | 2 | **102.8 px** |
| 1 phiX174 | `top: '48%'`, `h: 18%` | 328.8 / 123.3 | 8 | **15.4 px** |
| 2 类病毒 | `top: '74%'`, `h: 18%` | 506.9 / 123.3 | 2 | **61.6 px** |

块间距 **97.3 px / 54.8 px**，画布空白 **232.9 px = 34.0%**。根因是 `rQc()` 里
`grid[].top/height` 硬编码百分比**与各自类目数不匹配**（2 根柱却分到 30% 高），
且 `top` **混用 px 与 %** → 块间距随视口高度非线性变化。

对照：同页 5 个单 grid 视图空白仅 5.5–17.8%；`amp`（2 grid）同病更重 —— 缝 130.4 px、空白 38.0%（本轮未动）。

### 改动（`docs/eve/index.html` 的 `rQc()`，2 处）

```diff
     grid: [
-      { left: 150, right: 90, top: 26, height: '30%' },
-      { left: 150, right: 90, top: '48%', height: '18%' },
-      { left: 150, right: 90, top: '74%', height: '18%' }
+      { left: 150, right: 90, top: '3%', height: '14.2%' },
+      { left: 150, right: 90, top: '21.2%', height: '56.7%' },
+      { left: 150, right: 90, top: '81.9%', height: '14.2%' }
     ],
-        type: 'bar', xAxisIndex: 1, yAxisIndex: 1, barMaxWidth: 11,
+        type: 'bar', xAxisIndex: 1, yAxisIndex: 1, barMaxWidth: 20,
```

三块 `top/height` 全部改为百分比（band 48.6 / 48.5 / 48.6，块间距 27.3 / 27.4，空白 34.0% → **14.9%**）；
第二块 8 根柱在 48.6 px 的 band 里 `barMaxWidth` 11 → 20。改动脚本（幂等 + `count==1` 断言 + 行尾自证）：
`oneoff_scripts/apply_eve_qc_grid_a2.py`。

### 部署与验证

- 改前线上 md5 `adfcd1ee…` = 本地改前 → 无既存漂移；服务器备份 `docs/eve/index.html.bak_20260930.qcgrid`。
- 改后本地/线上 md5 均 `0ac28bc5bd6f9a3ad9d1a4febc0e8bae`（逐字节一致）；行尾 **LF 973 / CRLF 0** 不变（59,293 → 59,305 B）。
- 线上复测：1600×950 band 48.6/48.5/48.6、空白 14.9%；1000×820 band 39.8/39.7/39.8、空白 14.9%；两者**零 JS 错误、零 4xx**。
- **无回归**：同探针跑全部 8 个视图，其余 7 个视图 blank 逐项与改前完全相同。
- 诊断报告与对照图：`docs/eve/work/QC_LAYOUT_DIAGNOSIS_20260930.md`、`QC_LAYOUT_COMPARE_20260930.png`、
  `QC_LAYOUT_AFTER_20260930.png`、探针 `docs/eve/work/probe_qc_layout.py`。

### 已知未处理（如实标注，非本轮范围）

第二块（phiX174）**排序键与绘图口径不一致**：数组按 `phi`（绝对条数）降序取 top8，画的却是 `pct`（百分比）。
后果：`Leavenworthia_alabamica_v1.0`（1/1 = 100%）与 `Iberis_amara_v1.0`（1/2 = 50%）被挤出前 8，
而 `Pinus_taeda_v1.0`（1/4927 = 0.0%）被画进来。图例文字写的是 "share"（份额）。改按 `pct` 排又会把
`tot=1/2` 的噪声顶上来，**需要分母下限** → 属判定语义，待定方向。另：图例色块（`#c0392b` / `#16a085`）
与实际柱色（`#e67e22` / `#bdc3c7`）不一致；第一块 log 轴 10→100 与数据 19/23 不匹配，右侧 64% 横向空置。

## [2026-09-27] — 修复完整度误标链（基因级记录冒充完整基因组）+ 存量数据修复

### 根因（refinfo_analysis 复现分析中查出）

「属内长度一致性」复现 Yuan 2022 只得 90.28%（文献 98.28%），追查发现失败物种约半数
**不是完整基因组，而是基因级序列挂 complete 名下**。完整错误链三站：

1. **源头**：NCBI 上游元数据（AllNuclMetadata.csv）按 defline 关键词派生
   `Nuc_Completeness`，**"complete cds"（基因级完整）也被标成 complete**。
   实测参考集 5,263 条 complete 中 **344 条为基因级误标**（256 条 NC_ RefSeq 基因记录
   + 88 条其他），年份横跨 1993–2025；全量集同类误标 1,242 条。
   实例：`NC_038693.1 "Sikte waterborne virus ... coat protein gene, complete cds"`（1,194 nt）。
2. **F2 短路**：`Completeness_Level` 的 when 链把 `Nuc_Completeness=="complete"` 放在
   第一优先，自带的 CDS/gene 标题检测器（fallback 分支）永远轮不到执行 →
   基因记录固化成 `NonSegmented_Complete`。
3. **merge_to_ref 选错记录**：`rank_record` 只看完整度(×1000)+RefSeq(+100)+年份，
   一条 615 nt 基因 RefSeq（≈10,100 分）稳赢 6,116 nt 真完整基因组——
   实例：*Tymovirus belladonnae*（615 nt 基因入选，6,116 nt 全长在库未选）。

### 代码修复（3 处改动 + 1 个新脚本）

| 文件 | 修复 |
|:--|:--|
| `U1_incremental_update.py` | `_detect_nuc_completeness`：基因级标题（"complete cds" 及泛 `\bgene\b` 信号）返回 `""` 而非 `complete`；标题含 complete genome/sequence/segment 时除外 |
| `F2_classify_segmented.py` | `Completeness_Level` when 链：基因级/部分序列的**标题检测提到字段之前**，CDS_Fragment 检测器不再被误标字段短路 |
| `merge_to_ref.py` | ① `effective_completeness`：标题与字段冲突时以标题为准；② `rank_record` 加长度项（同级之内越长越优，压制 RefSeq/年份加成）；③ 节段判定改以 `Category`（F2 权威标记，Segmented_* 3,664 条）优先——旧逻辑只看 `Segment` 字段（4,858 条为空），节段物种被当单基因组处理；④ 节段病毒合并改**只增不删**，且只补「该 taxid 参考集尚缺的节段类型」中最优的一条干净 complete 记录（不收已有类型的新分离株与 defective 分子，防灌水）；⑤ 替换/新增记录的 VMR_*/Category 注释列从被替换旧行或同物种兄弟行继承（修复"替换即制造无注释裸行"）；⑥ 数据目录支持环境变量 `PVDB_DATA_DIR` 本机覆盖。**注意**：Windows 下二次运行需先移走旧 `.bak`（`os.rename` 不覆盖已有目标） |

### [2026-09-27] merge_to_ref 本机执行记录（修复后首跑，耗时约 1 分钟）

| 项 | 数值 |
|:--|:--|
| 参考集规模 | 8,465 → **8,500**（Kept 5,099 / Replaced 448 / SegmentTopUp 215 / 新 taxid 368） |
| 找回缺型节段 | **215 条**（DNA-B 24、DNA-A 15、RNA2 14、RNA1 12、RNA3 8…；Begomovirus 45、Fijivirus 35、Emaravirus 18 等，共 92 taxid；defective 已过滤） |
| 获得双节段 DNA-A+B 的物种 | +22（带 DNA-B 物种达 245） |
| 非节段物种换更优记录 | 448（含 *Tymovirus belladonnae*：615 nt 基因 → OR082757.1 6,116 nt complete） |
| 新增 taxid | 366 个（物种键 4,726 → 4,846） |
| 注释完整性 | Category 空行 0；VMR_Genus 非空 4,935（补段回填 201/215，余为新种待下次 F2） |
| complete 记录 | 5,348（R1 修复后 4,915 + 补段 215 + 新 taxid 218） |
| 一致性 | Ref FASTA 8,500 条 = Info 8,500 行 |
| `R1_repair_nuc_completeness.py`（新增） | 存量修复脚本：只改 `Nuc_Completeness` 一列，默认干跑，`--apply` 先备份 `.bak.20260927` 再写盘 |

### 存量数据修复（已执行 `--apply`，备份均为 `.bak.20260927`）

| 文件 | 降级 partial | 降级 fragment("") | 升级 complete | 复检残余误标 |
|:--|--:|--:|--:|--:|
| `Plant_Virus_Ref.Info.tsv` (8,465) | 49 | 303 | 4 | **0** |
| `Plant_Virus_Full.Info.tsv` (199,070) | 237 | 1,005 | 15 | **0** |
| `Plant_Virus.complete_ref_info.tsv` (5,773) | 0 | 303 | 4 | — |

逐行核对：改动**仅发生在 Nuc_Completeness 列**（Ref 356 行 / Full 1,257 行，非目标列零变动），
行数与列数不变。

### 验证记录

- `py_compile` 4 个文件全部通过。
- 单元测试（U1 判定 8 例、merge 打分 4 例含 *Tymovirus belladonnae* 反转案例、
  F2 分级链 8 例 polars 实跑）：**全部通过**。
- `refinfo_analysis/90_verify_claims.py` 退出码 0——该分析基于 2026-09-26 数据快照的
  派生文件（`out/`），修复不影响其自洽性；**重跑 01–52 号脚本将得到修复后的新数字**
  （属内一致性 <10% 预计 90.28% → ~94.5%，另见 refinfo 报告 §3.1 的 RNA/DNA 拆分）。

### 口径备忘（非 bug，需引用时注意）

G2 去冗余阈值为 **vclust ANI≥0.98 + qcov≥0.95**。物种级惯例口径
（pident≥95% & 覆盖≥90%）下参考集仍有 7.2% 近重复——外部引用"非冗余"时须注明阈值口径。

## [2026-09-23d] — 下线 `/te/`：TE 与植物病毒无关，旧路径 301 → `/eve/`

### 决定

老师原话：`临时目录删除干净，另外TE还有必要保留嘛，去除嘛。TE和我们的EVE没什么关系的`

给出的四个处置方案里，老师选：**整个 `/te/` 彻底下线**。

> 下线理由（老师给的判据，照录）：TE（转座子）与植物病毒**没有直接关系**，
> 与 `/eve/` 也不是同一分析 —— `/te/` 是 U-RVDB v32.0 的**转座子/LTR-RT/RNA 病毒组参考集合**，
> `/eve/` 是**植物基因组的全库 EVE 扫描结果**。两件事只是原先被合在一张卡片里。

### 影响面（全量枚举后才动手）

| 类别 | 数量 | 处置 |
|:--|--:|:--|
| `docs/te/` 目录 | 40 文件 / 62.27 MB | 移出服务目录归档 |
| 帮助页 `help/te_eve.html` + 图 | 3 文件（含 1 个 `.bak`） | 移出归档 |
| 孤立资源 `help/images/te_main.png` | 364,019 B | 移出归档 |
| 站内导航引用 | 17 处 | 逐处删除 |
| 门户卡片 | 1 张 | 删除（`/eve/` 卡片上一版已加） |
| `help/index.html` 整卡 | 1 张 | 删除 |
| `sitemap.xml` 条目 | 1 条 | `/te/` → `/eve/` |
| nginx `location /te/` | 1 块 | 改 301 |

**17 处引用**明细：13 个 help 页导航条（`explorer / genes / index / knowledge / literature /
metabuli / pamirdb / photos / primers / reference / resources / vector` + `help/index.html`）、
门户 `docs/index.html`、`docs/photos.html`、`docs/reference_index.html`、`docs/resources.html`。

### 1. 关键判据：**光删 nginx 块不够，目录必须真的移走**

`location /` 兜底是 `root docs/ + try_files $uri $uri/ =404`，
所以 `docs/te/index.html` **会被继续服务** —— 只删 location 会留下一个「文档里说下线了、
实际还能打开」的假下线。因此：**先移目录，再改 nginx**。

### 2. nginx：301 而非 404，且**必须同时声明 `=` 与 `/te/` 两条**

```nginx
location = /te   { return 301 /eve/; }   # 裸 /te —— 前缀块不匹配它
location /te/    { return 301 /eve/; }
```

**前缀 location `/te/` 不匹配裸 `/te`**：少了 `=` 那条，裸 `/te` 会落到 `location /` 兜底 → 404。
实测四条旧路径全部 301 到 `/eve/`：`/te`、`/te/`、`/te/index.html`、`/te/data/*.fasta`。

### 3. 部署前同步性证明：把「我的编辑」重放到线上原文件上

做法：`本地改后文件` 是否等于 `线上原文件 + 本次编辑`（逐字节）。相等即证明线上无既存漂移。

19 个文件里 **17 个 SAME**，2 个 DIFF —— 都是**既存漂移**，与 `/te/` 无关：
`docs/photos.html`、`docs/reference_index.html` 的 `/genes/` 导航行本地是 **4 空格缩进**、
线上是 **2 空格**（`git diff` 显示这两行是本会话之前那次导航改版留下的未提交改动）。
**处置：把本地归一为 2 空格**，使本次部署严格等于「只删 `/te/`」，线上零附带变化。

### 4. 部署与验收

- 服务端先归档：`docs/te/`（32 文件 / 65.51 MB）+ 4 个 help 资源 → `$R/archive/_pending_delete_20260923/te_offline_20260923/`（36 文件 / 66.21 MB），移出后 `docs/` 零残留
- 逐文件 scp **19 个文件**，先备份 `*.bak_20260923.teoffline`（19 个），再 **md5 逐个比对 → 19/19 一致**
- nginx：备份 `plant-virus.conf.bak_20260923.teoffline` → `nginx -t` 通过 → `reload` → `active`（305 → 307 行，LF 保持）
- 路由：`/te`、`/te/`、`/te/index.html`、`/te/data/*` 全 301 → `/eve/`；`/help/te_eve.html`、两张 te 图 全 404；其余页面全 200
- `deploy/check_site_routes.py`：**缺口数 = 0**（扫描 32 个 HTML / 67 个根相对 URL）
- 线上无头验收（Playwright，9 个页面）：**0 JS 错误 / 0 个 4xx / 0 个 `/te/` 链接**，门户卡片数 **15**
- `/eve/` 无回归：既有 `docs/eve/work/check_eve_ui.py` 线上跑 **0 checks failed**

### 5. 踩到的坑

1. **验收断言自己写太宽**：脚本末尾 `assert b"docs/te/" not in new` —— 新写的**注释里就含**
   `docs/te/ 已移出服务目录` 字样，于是改完的文件被判为「有残留」。**文件其实是对的，断言是错的**。
   改用精确判据 `grep "alias .*docs/te/"` 复核。
2. **`rm_lines` 假设 needle 在行尾**：门户卡片那行 needle 后面还有 `</div></a>`，
   `href="/te/" + 行尾` 匹配不到（count=0）。**那条 assert 正是靠这个立刻暴露问题** ——
   改用整行内容匹配。
3. **列宽估算错**：`TECHNICAL_REPORT.md` 拓扑图里把 `/te/ → docs/te/` 换成 `/eve/ → docs/eve/`
   我按「+4 列」补空格，实际是**两处各 +1 = +2 列**。靠显示宽度断言（东亚字符算 2 列）抓到。

### 6. 归档位置

- 本地：`archive/_pending_delete_20260923/te_offline_20260923/`（父级 `C-host_classify/archive/`）
- 服务端：`/opt/plant_virus_db/plant_virus_db_pipeline/archive/_pending_delete_20260923/te_offline_20260923/`
- 回退源：git（`docs/te/*` 17 个文件已跟踪）+ 上述两处副本 + 服务器 `docs/*.bak_20260923.teoffline` 与 `plant-virus.conf.bak_20260923.teoffline`
- MANIFEST：`archive/_pending_delete_20260923/MANIFEST.tsv` 已记 3 行（`tmp_eve_20260923/`、`te_offline_20260923/`、`help/images/te_main.png`）

---

## [2026-09-23c] — 新增 `/eve/` 植物界 EVE 全景页（8 视角全交互）

### 需求

老师原话：`补充我们的分析结果 到 https://plantvirusdb.top/te/` /
`几种视角，植物不同科属 病毒不同科 或者不同DNA RNA 类型 这样，你看看 怎么重新设计` /
`现在 https://plantvirusdb.top/te/全是静态的，怎么设计好好看看，希望你做的最好`。

先做了现状诊断，再让老师在两个方向里选，老师选定：

- **架构**：**「TE 和 EVE 内容分开，单独 EVE 网页」** → 新建 `/eve/`，`/te/` 结构不动，只在顶部加入口
- **深度**：**「全交互多视角」** → 8 个视角 + 全局联动筛选 + 导出

> 老师给的会话文件 `D:\桌面\hi-fever/sess_544a450b-….zcode-session` **全盘搜索不存在**，
> 改用 `hi-fever/CONCLUSION.md` + `PARALLEL_ANALYSIS_RESULTS.md` 作为口径依据（内容与需求完全对应）。

### 1. 数字口径：两个总数都对，页面上必须同时写

这是本次最容易出错的地方，**聚合脚本首轮就踩了**：

| 口径 | 数值 | 构成 |
|:--|--:|:--|
| `viral_supported` 位点，**原始** | **205,873** | tier1 201,782 + tier2 4,091（= `CONCLUSION.md` 的口径） |
| 其中 phiX174 建库内参污染 | **55,737**（27%） | 单基因组 `Abies_alba_v1.0` 占 55,725 |
| `viral_supported` 位点，**去污染后** | **150,136** | tier1 146,045 + tier2 4,091（= **页面展示的口径**） |

**根因**：`kingdom_loci_all_clean.tsv.gz` 里**不含 tier2**（nr 提升的 4,091 条），
只读主表会得到 146,045，且 DNA:RNA 变成 41.9:1、基因组数变成 1,396 —— 三个数字同时错。
`merge_tier2.log` 里写着权威算式 `tier1 201,782 + tier2 4,091 = 合并总量 205,873`，
据此新增 `load_tier2()` 读 `updated_tier2_log.tsv` 并入后才逐项对上。

修正后与 `CONCLUSION.md` 逐项核对通过：**150,136 位点 / 284 宿主科 / Caulimoviridae 36,781（693 基因组）/
Solanaceae 19,837 / Nyctaginaceae 11,214 / DNA:RNA 29.3:1**。

> 口径自洽校验：`40,074（可辨识病毒科）+ 93,226（Other_viral）+ 16,836（Phage）= 150,136` ✓

**页面页眉与页脚同时标注 205,873 与 150,136**，并写明差额是**被剔除的污染**而不是缺失数据 ——
读者不可能把两个数字搞混。

### 2. 8 个视角

| id | 视角 | 内容 |
|:--|:--|:--|
| `virus` | 病毒科 | 各病毒科位点数（按基因组类型着色），可下钻到宿主科 |
| `host` | 宿主科 | 284 个宿主科排名 + 植物类群演化轴（algae→eudicot）着色 |
| `dnarna` | DNA/RNA 二重性 | 环形图 + 条形图，DNA 38,751 : RNA 1,323 |
| `matrix` | 科×宿主矩阵 | 热图，可在「病毒科×宿主科」「病毒属×宿主科」两种子模式间切换 |
| `past` | 古感染对照 | 过去 vs 现在的四象限散点 |
| `amp` | 扩增动力学 | 拷贝数分布 + bitscore 阈值校准 |
| `tree` | RT 系统发育 | Pfam `RVT_1` → MAFFT/clipkit/IQ-TREE，269 叶（250 EVE + 19 参考病毒） |
| `qc` | 质控 | phiX 污染溯源 + 未映射基因组 |

全局联动：基因组类型复选框（8 类）、宿主类群复选框（9 组）、Top-N 选择器（10/15/20/30/50），
三者对 8 个视角**同时生效**；导出 PNG / CSV / Reset；URL 参数 `?view=&topn=&off=&offg=` 可分享状态。

### 3. 数据来源与聚合

分析数据**不在网站服务器上**，在**分析服务器 246**（`ssh success`）的 `~/eve_kingdom/`。
新增 `docs/eve/build_eve_data.py`（26 KB），在 246 上跑，产出 3 个 JSON 回传：

| 产物 | 大小 | 内容 |
|:--|--:|:--|
| `data/eve_landscape.json` | 68.9 KB | 总览 / 病毒科 / 宿主科 / DNA-RNA / 两个矩阵 |
| `data/eve_dynamics.json` | 184.6 KB | 古感染 / 扩增动力学 / 每基因组散点 / 稀释曲线 / 阈值 |
| `data/eve_phylo.json` | 353.9 KB | Newick 树 / 最近参考判定 / 案例 / 类病毒 / phiX 质控 |

外加 `data/_audit/*.tsv`（`virus_taxa` / `host_families` / `matrix_host_virus` / `unmapped_genomes`）
—— **每个头条数字都有可人工核对的 TSV 镜像**。

实现要点：773 MB / 2,850 万行的位点主表用**单次 awk** 抽成 205,873 行（python 从不加载全表），
结果缓存到 `~/eve_kingdom/_vs_extract.tsv`（可重跑、幂等）；病毒基因组类型是**显式表**，
不从科名推断；宿主科来自 `plantGIR` 目录结构。

### 4. 踩到的坑（可复用）

- **ECharts `setOption` 按索引覆盖 series**：DNA/RNA 视角第二次 `setOption({series:[bar]})`
  把 `series[0]` 的环形图顶掉了 → 必须**一次 `setOption` 带全部 series**。
- **category 轴自下而上**：矩阵按降序喂数据，`Other_viral` 会跑到最底 → 数组要 `.slice().reverse()`。
- **热图必须用对数色阶**：最大值 93,226 时线性色阶把其余全部压平 → 存 `Math.log10(n+1)`，
  `visualMap.formatter` 反算回真实值，tooltip 读原始 `p.data.n`。
- **i18n 动态文本不会自己更新**：`i18n.js` 用 `el.textContent = …`，页面里 `VLAB`/`GLAB`
  只在加载时求值一次 → 改成 `relabelV()`/`relabelG()` 函数，在 init 与语言按钮回调里重跑，
  并同时重建视角列表与筛选器。
- **语言切换测试必须先清 localStorage**：直接点按钮会把 `zh` 翻回 `en`，测出来是假通过。
- **`page.on('pageerror')` 不算完**：像素对比看不出「点了什么都不发生」，
  每个控件（PNG/CSV/Reset/复选框）都另加**功能探针**断言副作用（导出类用 `expect_download`）。

### 5. 验收（本地，0 失败）

```bash
python -m http.server 8899            # 在 docs/ 下起本地服务
C:/Python312/python.exe docs/eve/work/check_eve_ui.py   .tmp/   # 8 视角渲染 + 控件探针
C:/Python312/python.exe docs/eve/work/check_eve_i18n.py .tmp/   # 中英切换
```

两者均以 **`0 checks failed`** 结束，且 `pageerror` / `console.error` 归零。
另有 `work/snap_extra.py` 出子模式截图（DNA/RNA 仅可辨识科、矩阵属级、宿主 RNA、树顶），
**逐张人工肉眼确认**，不只信「已写出」。

### 6. 接站点

- 门户 `docs/index.html`：在 **Curated Data** 组、`/te/` 卡片之后新增 `/eve/` 独立卡片
  （CRLF 保持不变：97 → 98 行）。
- `/te/` 页顶部（hero 之后）加**入口横幅**指向 `/eve/`，并写明「本页是原始序列集合，
  新页是基因组尺度的分析结果」，避免读者把两页混为一谈。
- `docs/README.md`：路由表新增 `/eve/` 行；文件结构树新增 `eve/` 子树；
  门户卡片数按**实测**改为 **16**（原写 18，已陈旧 —— 实际 `<a class="card">` 13 + `<div class="card">` 2 = 15，新增后 16）。
- nginx `plant-virus.conf` 新增 `location /eve/`：**用 `root` 而非 `alias`**（与 `/phylo/molecular/` 同形，
  `try_files $uri $uri/ =404`）。原因是页面要从 `data/` 子目录取 JSON 与审计 TSV，
  而 `root` 形态是本服务器上已被 `/phylo/molecular/families/family_index.json` 验证过的写法。
  （顺带实测澄清：`alias` + `try_files` **并非**在子目录上全面失效 ——
  `/association/associations.json`、`/network/network.json` 经 `alias` 都正常返回 200 JSON；
  出问题的只是「子目录当页面用」那一类。此处仍选 `root`，因为它没有任何额外代价。）

---

## [2026-09-23b] — `/phylo/molecular/` 增加「按属着色 + 悬浮显示属」

### 需求
老师原话：`https://plantvirusdb.top/phylo/molecular/ 怎么没有属呢，科下面，物种的属在哪，怎么没`。
先做诊断并回报，老师在两个方案里选了 **「按属着色 + 悬浮显示属」**。

### 1. 诊断：不是渲染漏了，是数据源里没有

`/phylo/molecular/` 渲染的是 **ICTV 各章节的插图树**，叶标签只有登录号、基因/片段缩写、
毒株别名三类写法，**不含任何分类阶元**。逐棵查了 38 棵树、又逐个比对了 14 份 ICTV 比对文件的
序列头，写法与叶标签**完全一致** —— 上游没有多给一个字段。

> 排查中还否掉了一条"看起来很有希望"的线索：用 `\b[A-Z][a-z]{3,}\s+[a-z]{4,}\b` 在
> Geminiviridae 的比对里"找出" 28/29 个二名法，实际是**普通毒名**（`Tomato yellow leaf curl virus`
> 的 "Tomato yellow" 被当成属名）。**结论靠逐文件核对，不靠正则。**

属在全站只有两处存在：`families/` 卡片的 `Genera (MSL)`、`/phylo/`（genus 214）。

### 2. 做法：派生文件 + 只读构建脚本

新增 `docs/phylo/build_genus_map.py`（**只读** `molecular_trees.json` 与 `data/VMR_MSL41.txt`，
不触碰任何已验收产物）→ 产出 `docs/phylo/molecular/genus_map.json`。

- 来源列：`Virus name abbreviation(s)`（8,653 键）+ `Virus GENBANK accession`（23,249 键）——
  这两列**不在** `MSL41_species.tsv` 里。
- 匹配顺序：登录号（版本号剥离 + `NC116488`→`NC_001410` 补零）→ 通用毒名（长名优先）→ 缩写。
- 构建脚本自带**口径断言**（`tips=3341` / `mapped=2199`），对不上直接拒绝写出。

**⚠️ 硬规则：必须按科约束。** 缩写表是全局的，不约束就会跨科错标：

| 缩写 | 无约束错标 | 实际 |
|:--|:--|:--|
| `SCRV` | `Orbivirus`（Reoviridae） | Rhabdoviridae 的叶 |
| `MaYMV` | `Begomovirus`（Geminiviridae） | 非 Geminiviridae 的叶 |

已复核 **3,265 个属无一跨科**，所以这个过滤器不会误杀合法映射。

| 口径 | 覆盖率 |
|:--|--:|
| 不约束科 | 70.1%（数字好看但是错的） |
| **按科约束（采用）** | **65.8%（2,199 / 3,341）**，抽 20 条人工复核全对 |

### 3. 页面表现

- DISPLAY 组新增开关 **「末端按属着色 / Colour tips by genus」**（默认开）。
- 24 槽调色板 `hsl(i*15, 62%, ...)`，按属名排序取色；属数 > 24 时图例给「颜色循环」提示。
- **未映射的叶显式标灰 `#b9c4cf`**，图例单列 `not mapped` 与主要原因 —— **不猜**。
- 悬停 tooltip 增加 `genus: <属名>`；点击详情面板增加 `GENUS` 一行。
- 页脚补一行**来源声明**：属由 MSL41 映射而来，**不是 ICTV 在这棵树上的标注**。
- **降级**：`genus_map.json` 取不到时自动关开关并隐藏控件，页面与改动前逐像素一致。

### 4. 顺带修掉两个既有 bug（同一个根因）

**根因**：`boot()` 里 `state.treeId = wantTree || (best ? best.t : f0.trees[0].id)`
把**树对象**赋给了 `state.treeId`（应为 `best.t.id`）。`currentTree()` 找不到匹配 id 时
会静默回退，所以平时看不出。

**表现 1 — 属映射查表全部落空**（本次开发时撞上）：任何以 `state.treeId` 为键的查表都会 miss
（`GEN.trees[tid]` 被它打空，表现为图例空、叶全灰，而 `hasKey` 明明是 true）。
另外它让「挑一棵中等规模的树」这一意图失效。

**表现 2 — PNG 导出在默认加载下彻底失效**（既有缺陷，本次顺带修好）：
`#btnPng` 里 `a.download = state.treeId.replace(/[|]/g, '_') + '.png'`，
而 `state.treeId` 是对象 → 抛 `TypeError: state.treeId.replace is not a function`，
**点击后什么都不发生、没有任何下载**。实测触发面：

| 加载方式 | 改动前 | 改动后 |
|:--|:--|:--|
| 默认（无 `?tree=`） | ❌ 抛异常、不下载 | ✅ `Alphaflexiviridae_Fig3.png` |
| `?tree=Alphaflexiviridae\|Fig3` | ✅ 正常 | ✅ 正常 |
| `?family=Potyviridae` | ✅ 正常 | ✅ 正常 |

即**用户直接打开页面再点 PNG**（最常见路径）本来就是坏的。

已核 `best.t` 恰是 `best.f.trees[0]`，**故本修复不改变默认视图**（见 §8 的 15 状态 0 像素差）。

### 5. 验收（全部实测）

像素比对裁到画布区域（`#chart`）：

| 判据 | 结果 |
|:--|--:|
| A/A 基线 NEW vs NEW2 | **0 px** |
| 降级 NEW_NOGEN vs OLD（无 `genus_map.json`） | **0 px** |
| 生效 NEW vs OLD | 910 px（0.1032%） |
| 可逆 NEW_OFF vs OLD（关开关） | **0 px** |

补充验收 5 项全过：环形模式生效（1746 px）、Rhabdoviridae Fig4/Fig5 调色板**恰好用满 24 色**、
切语言图例刷成中文、开关反向对照 910 px、搜索高亮橙色未被属色盖掉。

线上实测（打 `https://plantvirusdb.top/phylo/molecular/`）：`genus_map.json` **200**、
默认视图 7 种叶色、图例非空、tooltip 含 `genus: Potexvirus`；服务端 JSON 逐树汇总自洽
（tips=3341 / mapped=2199）。

### 6. 已知未映射（照实呈现，未人工补标）

转座子元件名（Metaviridae / Pseudoviridae，`Gmr1`/`Osvaldo`/`Woot` 等）、
Phenuiviridae 的裸登录号、Aspiviridae 的蛋白登录号（且含非植物外群）、
以及 Konkoviridae / Benyviridae / Solemoviridae / Closteroviridae / Virgaviridae 缩写缺失。
一律标灰，数量与原因写进 `genus_map.json` 的 `unmappedReasons`。

### 7. 部署

`docs/phylo/molecular/index.html`（45,728→46,443 B）、`docs/phylo/molecular/genus_map.json`（新增，110,981 B）、
`docs/phylo/build_genus_map.py`（新增，8,898 B）。逐文件 scp + md5 比对一致；
原 `index.html` 备份为 `index.html.bak_20260923a.genuscolor`（md5 `e54771f5…`，即改动前版本）。
**nginx 无需改动** —— 现有 `location /phylo/molecular/`（`root` + `try_files`）直接托管 JSON。

### 8. 无回归验证：改动**没有碰坏任何原有功能**

本次改的是**已验收页面**，且动了 `render()`、环形树的 `conv()`、`bindUI()` 与 `boot()`，
所以只证明「新功能对」还不够 —— 必须证明**原有控件一个都没变**。

`docs/phylo/work/verify_molecular_no_regression.py` 对**每个已有功能状态**比对
「新页面（拦掉 `genus_map.json` → 自动降级成没有这个功能）」vs「改动前的 HTML」，
裁到画布必须 **0 像素差**，同时比对画布外的文本（统计 chip / 标题 / 支持度读数 / 节点详情面板）。

| 状态 | 像素差 | 状态 | 像素差 |
|:--|--:|:--|--:|
| 默认视图 | **0** | 搜索=potexvirus | **0** |
| 环形布局 | **0** | 搜索=无命中串 | **0** |
| 枝长比例=关 | **0** | 点 Fit width | **0** |
| 显示支持度=关 | **0** | 点 Reset | **0** |
| 显示末端标签=关 | **0** | 点环形再回枝长 | **0** |
| 支持度阈值=70 / 100 | **0** / **0** | 点一个末端（详情面板） | **0** |
| 切科=Potyviridae | **0** | | |
| 切树=Rhabdoviridae\|Fig4 | **0** | | |

**15 / 15 状态全部 0 像素差，chip/标题/支持度读数/详情面板文本也全部一致** ——
**渲染层面**本次改动是纯增量的，原有功能未被影响。

> **更正（我上一版写错了）**：这里原本写的是"本次改动是纯增量的"，不够准确。
> 补做的**功能探针**查出**一处有意的差异**（不是回归）：改动前 **PNG 导出**在**默认加载**
> （无 `?tree=` 参数）下**就是坏的** —— `a.download = state.treeId.replace(/[|]/g,'_')`，
> 而 `state.treeId` 当时被 `boot()` 赋成了**树对象**，`.replace` 不是函数 → 抛
> `TypeError: state.treeId.replace is not a function`，**点击后什么都不发生、没有任何下载**；
> 带 `?tree=` / `?family=` 时反而正常（那时 `state.treeId` 是字符串）。
> 本次 `boot()` 的修复**顺带修好了它**。所以准确说法是：
> **渲染不变（15/15 状态 0 像素差），另修复 1 个既有缺陷（PNG 导出）**。

⚠️ **方法论教训**：**像素对拍看不出「点了什么都不发生」。** PNG 导出这个缺陷画布
**一个像素都不变**，纯像素回归会**完全漏掉**。因此 `verify_molecular_no_regression.py`
除 15 个像素状态外，另加**功能探针**：断言控件**确实产生预期副作用**
（PNG 探针：默认加载下点击 → 必须触发下载；改动前失败、改动后成功，均已被脚本固化）。

> 用「拦掉派生数据」而不是「关掉开关」来造参照态：`#btnReset` 会把 `state.colorGenus`
> 重置为 `!!GEN`，在派生数据被拦掉时 `GEN` 为 `null` → 始终为 false，
> 不会被任何交互意外打开，比手动取消勾选更稳。

## [2026-09-23a] — 修移动端桑基图标签重叠 + 本轮新扫出的溢出缺陷，`/relations/` 一并验收

### 需求
老师原话：`移动端桑基图标签重叠 等全部修复吧`。
即把 `[2026-09-22l]` §5 里「留待老师决定」的那条已知问题落地，
再连带把「等全部」扫出来的其它缺陷一起处置。已部署并通过视觉验收。

### 1. 起因：390px 下桑基图四个标签列互相压字

`/association/` 原页把标签列的宽度按**桌面宽度**写死，容器窄下来后四列挤在一处。
两处改动：

- `sankeyGutter` / `nodeGap` 改为随容器宽度取值（宽屏照旧、窄屏收紧），
  保证四列标签各自有自己的水平走廊；
- 修 ECharts 的**尺寸盲区**：原来只在初始化时量一次高度，
  语言切换 / 窗口缩放后画布不跟着变，窄屏下画布高度比内容矮一截，
  标签被算进了错误的位置。现在渲染时同步高度、宽度交给 ResizeObserver。

实测（zrender display list 世界坐标，非目测）：

| 页面 | 视口 | 标签总数 | 可见 | 重叠对 | 被裁 |
|:--|--:|--:|--:|--:|--:|
| `/association/` 独立 | 390 | 32 | 32 | 0 | 0 |
| `/association/` 独立 | 768 | 32 | 32 | 0 | 0 |
| `/relations/` 内嵌桑基 | 390 / 768 / 1440 | 32 | 32 | 0 | 0 |

`/network/` 两个 tab 的 12 种状态同样是 `OVERLAP=0 clipped=0`。
视觉验收（12 张全页图）确认：原缺陷那页 `A_assoc_390.png` pass。

### 2. 语言按钮从画布上搬进顶栏

`i18n.js` 的 `injectToggle()` 把按钮做成左下角 `position:fixed` 的 44px 圆圈。
`/association/` 和 `/network/` 的画布都是**通栏满宽**，躲不开：
实测 390px 下它压住画布左上 44×38px，768px 下压 44×44px，
`/network/` 的图例第一项左上角也被啃掉一块（图例因此曾右让 70px）。

两页各加一个 IIFE，把按钮收进 `nav.topbar .stats`，和旁边的统计 chip 排在一起。
**直接重写 `style.cssText` 而不是加 class** —— 宽高/圆角/定位都是内联样式，样式表盖不过去；
`onclick` 是属性赋值，搬节点不丢。

有个坑：`/network/` 的 `fillStats()` 用 `innerHTML` 重建 chip，
**会把挂在同一个 `.stats` 下的按钮一起冲掉**，而 relocation 脚本只能搬现存节点、重建不出一个来。
解法是给 chip 单独一个 `<span id="statbar">` 并设 `display:contents`
（这层壳子在 flex 里透明，chip 仍按 `.stats` 的子元素排布），按钮挂在 `.stats` 本身上。

顺带清掉两处因为按钮存在才加的打补丁：
`.legendbar` 窄屏的 `padding-left:70px`（图例左边缘回到 17，与上面的 `chart-head` 对齐）、
两页 footer 的 76px 左边距（正文回到 20）。

实测 390 / 768 / 1440 三档：按钮 52×25、`position:static`、挂在 `.stats` 下、
**与画布零重叠**；中英切换正常；切 tab 后按钮不被冲掉；`pageerrors: none`。

### 3. 【本轮新发现】`/network/` 在 768–1150px 竖屏把脚注压在图上

视觉验收报出来的，本地量过确认是真的，而且**不是原来的问题**：
`body` 被钉成 `height:100vh`，`≤1150px` 时 `.layout` 变成一列
（控件在上、画布在下），控件一栏实测 604px（768 宽）/ 771px（390 宽），
画布 `min-height` 又要 480px，加起来超过 body 能给 `.layout` 的确定高度，
画布就溢出版心 —— 实测 768×1024 下 **footer 位于 y=870 而画布铺到 y=1184**，
灰色脚注整段压在图上，页面上像渲染坏了一样。
390px 看不出来是因为视口矮（844 < 910），`@media(max-height:910px)` 恰好兜住。

修法：`≤1150px` 时把 `body{height:100vh}` 换成 `height:auto;min-height:100vh`。
窄屏下侧栏本来就是 `position:static;max-height:none`，不靠 body 的确定高度，撤掉无副作用；
取舍和已有的 `@media(max-height:910px)` 一致 —— 放不下就整页滚动，不裁内容。

7 个视口 × 2 个 tab 全部实测通过（画布底边比 footer 顶边高 15px，相交元素 0 个）：

| 视口 | overFooter | 与画布相交元素 |
|:--|--:|--:|
| 390×844 | −15 px | 0 |
| 768×1024 | −15 px | 0 |
| 768×1366 | −15 px | 0 |
| 1024×1366 | −15 px | 0 |
| 1150×1200 | −15 px | 0 |
| 820×1180 | −15 px | 0 |
| 1440×900 | −15 px | 0 |

同时确认外壳没被带坏：`/relations/` 内嵌 graph / tvh 的 iframe 仍是 356×1816 / 734×1620，
没有出现「min-height 反激」式的高度暴涨。

### 4. 【验收报的第三处】`/vector/` 表格"被截断" —— 是误报，但补了滑动线索

视觉验收判 `C_hub_390_vector.png` fail：Virus Name 列在卡片右缘被切断
（`Cauliflower mosaic` 切在 `virus` 前、`Rice tungro baciliff…`）。
量过发现**没有内容丢失**：内嵌 iframe 里 `.table-wrap` 是 `scrollWidth=1066 / clientWidth=336`
的横滚容器，逐个 `<td>` 量 `scrollWidth - clientWidth` 最大为 **0**，
内页文档也没有横向溢出。全页截图拍不到裹层里的横滚内容，右缘看起来就是切断的。

真正的问题是**没有滑动线索**：移动端（`≤720px`）把滚动条藏了，
于是"右边还有"这件事在图上完全看不出来。
给 `.table-wrap` 加了一条右缘渐隐（`mask-image`）。
mask 挂在 `overflow` 容器自身上，坐标跟着容器边框走而不跟着内容滚动，
手指划动时这条渐隐钉在原位。

**这一处已上线**（老师随后明确「上线」）。`/vector/` 由 `8.plant-insect/api_server.py` 的 Flask 出，
模板在 import 时读进内存，所以要重启 gunicorn 才生效：`systemctl restart vector-host.service`。
上传前比对过线上副本 —— 服务端那份停在 **9-13**，**连 `.table-wrap` 裹层都还没有**，
也就是说上一轮做的移动端横滚改造一直没上线，这次连同渐隐一起补齐了。
`api_server.py` 本地与服务端逐字节一致，无需改 Python 侧。

线上实测 390px：`mask` 生效、裹层可横滚（1066 / 370）、**文档宽度等于视口（无横向溢出）**、
100 行数据正常渲染、`pageerror` 无。

### Files changed

| 文件 | 改动 |
|:--|:--|
| `docs/association/index.html` | 标签列宽随容器自适应 + ECharts 尺寸盲区 + 语言按钮搬进顶栏 + footer 左边距归位 |
| `docs/network/index.html` | 同上 + **`≤1150px` 撤掉 `body{height:100vh}`**（修画布压脚注）+ `#statbar`/`display:contents` 拆分 + 图例左缩进归位 |
| `8.plant-insect/vector_page.html` | 移动端表格右缘渐隐 + `.table-wrap` 裹层（**本轮补齐上线**，已重启 gunicorn） |
| `CHANGELOG.md` | 本条 |

### Verification

- `/association/` 390 / 768、`/network/` 两个 tab × 7 个视口：标签重叠 0、被裁 0、画布不压脚注
- 语言按钮三档视口：`position:static`、在 `.stats` 下、与画布零重叠、中英切换正常、切 tab 不丢
- 视觉验收 12 张全页图：原缺陷页与该页中文版均 pass；`/relations/` 四视图 pass
- 部署：`docs/network/index.html`、`docs/association/index.html` 逐文件 scp，
  线上 md5 与本地逐字节一致（`b7b071c47d00` / `7d0270140362`），备份 `.bak_20260923.net768`
- 本轮三个文件全部上线：`docs/network/index.html`（`b7b071c47d00`）、
  `docs/association/index.html`（`7d0270140362`）、
  `8.plant-insect/vector_page.html`（`afaab48a4832`，已 `systemctl restart vector-host.service`），
  备份分别为 `.bak_20260923.net768` 与 `.bak_20260923.vecfade`

## [2026-09-22n] — 把 `[2026-09-22m]` 的「未做」全部落地 + 修 `/genes/` 的 Windows 反斜杠文件名 bug

### 需求
老师原话：`再次检查，全部修复`。范围 = 上一轮列在「未做（等老师定）」里的四项，加上「再次检查」扫出来的新问题。

### 1. 【新发现·最严重】`/genes/` 有 62 个文件名字面含反斜杠 → 32 个下载链接 404

服务端 `docs/genes/` 里躺着 62 个名字带**字面反斜杠**的文件，如：

```
docs/genes/data\UPS_all_genes.tsv        # 目录分隔符被当成文件名的一部分
docs/genes/data\protein_sRNA_AGO.fasta
docs/genes/data\all_genes_classified.json
```

成因是**在 Windows 上跑生成脚本、用 `os.path.join('data', ...)` 拼出 `data\xxx` 再上传**。
Linux 把 `\` 当普通字符 → 这些文件**不在 `data/` 目录里**，而 `gene_browser.html` 的 44 个
`data/...` 引用中 **32 个 404**（其余 12 个命中 `data/` 里真有的文件）。

- 判据：`/genes/data/all_genes_classified.json` **HTTP 404**（而磁盘上确有该文件，只是叫 `data\...`）
- 影响：`/genes/`（"Plant Immune & sRNA Gene Atlas"）页面上 **46 个下载链接里 32 个点下去是 404**。
  首屏 KPI 数字不受影响（页面只在加载时取 `data/gene_data.js`），所以**光看页面看不出来** —— 得逐个 `fetch` 下载链接才发现。
- 修法：目标 `data/<base>` **不存在** → 重命名进 `data/`（**54 个**）；
  目标**已存在** → 保留 `data/` 现状（页面本就在用它），把反斜杠副本移到归档区（**8 个**）。
- **8 个重名的不动 `data/`**，因为方向不一致、且不能猜：
  - `gene_data.js`（反斜杠 2,338,504 B / `data/` 3,288,479 B）、`files_manifest.json`：`data/` 更新更大 → 保留 `data/`
  - **6 个 `sRNA_*_genes.tsv`**：两版**表头同为 8 列、行集几乎完全不相交（交集仅表头）**
    （如 `sRNA_DRB`：反斜杠 1,190 行 vs `data/` 5,000 行）。**同一 schema 的两套不同数据集，无法判定哪版对** →
    保留 `data/` 现状，反斜杠副本移入 `/opt/plant_virus_db/.archive/genes_backslash_dupes_20260922/`，**报给老师定**。
- 验收：修后 **46/46 下载链接 HTTP 200**（真浏览器在页面内逐个 `fetch`）；`genes/` 下反斜杠条目 **0**；`data/` 文件数 30 → 84。

### 2. `docs/literature/` 死副本 → 归档；`deploy_web.py` 去掉残留同步

上一轮只删了 `/antigenes/` 死链，留了「这份文件还留不留」给老师。本轮查清并归档：

- `docs/literature/` **被 nginx `location /literature/`（proxy_pass :5003）完全遮蔽**，
  仅经**历史别名** `/reference/literature/` 可达 —— 而该别名路径是**坏页面**：
  `GET /reference/literature/` → 200，但 `/reference/literature/data/1941.json` → **404**
  （服务端只同步了 22 个文件，不是 863 个）。
- 本地 `docs/literature/data/` 与 `7.literature_tracker/web/data/` **863 个文件中 862 个逐字节相同**
  （唯一差异是生成物 `stats.json`）；`index.html`/`app.js` 均为 `web/` 同名文件的旧版
  （60,779 vs 61,054 B；11,695 vs 22,555 B）→ **本地这份是完整重复，归档不丢任何独有数据**。
- `deploy_web.py:53-70` 仍在往该被遮蔽路径同步 `index.html`+`app.js`（**且漏了 `data/` 与 `styles.css`**，
  这正是坏页面的成因）→ **移除该段**，替换为说明为何移除的注释。脚本语法检查通过（2,828 → 2,869 B）。
- 归档：本地 866 文件 / 63.5 MB → `archive/_pending_delete_20260922/literature_stale_static_copy/`；
  服务端 41 文件 → `/opt/plant_virus_db/.archive/literature_static_20260922/`（**含两个字面反斜杠目录**
  `data\monthly`、`data\weekly`，一并带走）。
- 验收：`/literature/`（Flask）仍 200；`/reference/` 仍 200；全站路由扫描**缺口 0**。

### 3. nginx：备份文件拦截模式补上 `_bak` 结尾

上一轮记的「未做」项：`/lib/plotly.min.js.truncated_bak` **HTTP 200、3.3 MB 可公开下载**，
因为既有规则 `location ~* \.bak[_.]` **匹配不到 `_bak` 结尾**（没有 `.bak` 这个子串）。

- 先扫全站 28 个 bak 类文件确认扩展**不会误伤**：新模式 `(\.bak[_.]|_bak($|[_.]))` 全覆盖
- 就地改 conf + 幂等备份 + `nginx -t` 通过后 reload（+ 校验失败自动回滚）
- 验收：`/lib/plotly.min.js.truncated_bak` → **404**；`/lib/plotly.min.js`（本体）仍 **200**、未误伤

### 4. phylo 两页「切语言后 placeholder 不刷新」→ 修

`i18n.js` 现为 **v4.0**（按钮 `#pvdb-lang-btn`）；v3.0 时代是 `#pvdb-i18n-btn`。
**两版的 `PVDB_i18n.lang` 都是函数**（v3 `lang:function(){return lang;}` / v4 `lang:lang`）。

全站扫描 29 个有 i18n 耦合的页面后定位两处：

| 页面 | 病因 |
|:--|:--|
| `docs/phylo/index.html` | 只 `getElementById('pvdb-i18n-btn')`，v4.0 下**绑不上**，点击无反应 |
| `docs/phylo/molecular/index.html` | `fixPlaceholders()` 只在 `fetch` 回调里跑**一次**，切语言不重跑 |

`docs/phylo/molecular/families/index.html` 已是**正确范式**（文档级委托、两个 id 都认）→ 照它统一。
两页各加「文档级 capture 点击委托」，两个 id 都认、与按钮注入时机无关。

**反向对照（关键）**：用 `page.route` 把**改前版本**喂回浏览器 ——
改前版本 `html.lang` 从 `en` 变到 `zh-CN`（证明点击确实生效），**但 placeholder 不变**；
改后版本 placeholder 正常刷新且可逆。→ 证明这个检查确实能抓到原 bug，不是「两边都静止」的假通过。

验收：本地 + 线上各跑一遍，两页 placeholder `Family / genus / species…` ⇄ `科 / 属 / 种名…`、
`accession / species…` ⇄ `登录号 / 物种名…` 均正确切换；线上 2/2 md5 MATCH。

### 5. 镜像补齐 + 双向漂移按「内容判方向」逐文件处置

**先承认上一轮的判据错误**：上一轮凭 mtime 说「服务端更新」，不成立。本轮一律**按内容判方向**。

**5.1 补齐本地缺失（非备份）**：服务端独有 560 个 / 1,831 MB。
排除**纯备份与生成缓存** 400 个 / 1,573 MB（`data/backup_20260901` 486 MB、`data/backup_pre_tswv_20260918` 486 MB、
`data/incremental_updates/` 291 MB、`data/pdf_images/` 179 MB〔**0 页面引用**〕、
`taxonomy/taxdump.tar.gz` 75 MB〔NCBI dump 缓存〕、`data/backup_broken_align_*` 50 MB、各类 `*.bak*`），
**拉回 160 个 / 258.6 MB**（`genes/**`、`genes/data/**`、`data/` 9 个、`data/primers/`、
`phylo/work/` 49 个、`te/data/`、`data/host_analysis/`、根级 `robots.txt`/`sitemap.xml`/`favicon-aphid.svg`/`.nojekyll` 等）。
用 `tar` 流式（**不整目录 scp**）。验收：服务端独有 **560 → 400**，剩下的恰好全是排除项，「待拉取 0」。

**5.2 双向漂移逐文件处置**（34 个大小不同）：

| 方向 | 文件 | 处置 |
|:--|:--|:--|
| **本地新 → 部署** | `help/*.html` ×11（补中文译文；服务端仍是 `Core Features\|Core Features`，个别还写坏如 `APIAccess`） | 部署 |
| **本地新 → 部署** | `association/index.html`（`sankeyGutter()` 窄屏留白修复 + `chart.resize()`，本地 +50 行） | 部署 |
| **本地新 → 部署** | `phylo/build_taxonomy.py`（2026-09-22 老师口径：保留「与植物病毒同目」的非植物科）、`phylo/build_own_trees.py`（`species_key()` 修 `VMR_Species` 14.7% 填充率 bug）、`phylo/build_molecular.py`（Newick 方括号注释 `continue` 多造子树 bug）、`network/build_network.py`（缩写→属回退） | 部署 |
| **本地新 → 部署** | `phylo/work/Caulimoviridae.fa.aln`（服务端是 **0 B 空文件**，本地 2.8 MB 有内容） | 部署 |
| **服务端新 → 拉回** | `te/te_index_clean.html`、`te/te_head.html`、`te/te_index_full.html`（服务端已改 `/lib/chart.umd.min.js`，本地还在引 **CDN** —— 违反项目铁律） | 拉回 |

验收：部署 **17/17** + 拉取 **3/3** md5 MATCH；线上真浏览器 `/help/reference.html`（zh）渲染含「核心功能」、
`/association/` 有 `sankeyGutter`、`/te/` 从 `/lib/chart` 取库且 **CDN 请求 0 条**；全站路由扫描**缺口 0**。

**5.3 未动、报给老师（生成类数据，方向双向、需流水线语义）**：
`data/Plant_Virus_Full.fasta`（服务端 +65 MB）、`Plant_Virus_Ref.fasta`（+16 MB）、
`Plant_Virus_Full.Info.tsv`（服务端 210,168 行 vs 本地 199,071）、`Plant_Virus_Ref.Info.tsv`（12,160 vs 8,466）、
`.incremental_state.json`（4.28 MB vs 94 B）、`DATA_VERSION` —— **服务端新**；
`data/unified_gallery.json`（本地 2,975 条 vs 服务端 2,854）、`help/images/pamirdb_result.png`、
`.nojekyll` —— **本地新**。
（`dpv_gallery.json` 与 `eppo_gallery.json` 两侧**条目数完全相同**（1,287 / 925），只是本地压缩成 1 行、
服务端美化格式 —— **不是分歧**；`Plant_Virus.complete_ref_info.tsv` 两侧同为 5,774 行，同理。）

### Verification

- `/genes/`：46/46 下载链接 200；`genes/` 反斜杠条目 0；`data/` 30 → 84 文件
- `/literature/`：Flask 页仍 200；`/reference/` 仍 200；死副本已归档
- nginx：`truncated_bak` 404、`plotly.min.js` 200；`nginx -t` 通过后 reload
- phylo i18n：本地 + 线上各 2 页 placeholder 切换正确，**A/A 基线 + A/B 反向对照均通过**
- 镜像：服务端独有 560 → 400（余者全是排除项）；部署 17/17 + 拉取 3/3 MATCH
- 全站路由扫描：**缺口 0**（修前 0，本轮改动无回归）

### Files changed

| 文件 | 改前 | 改后 |
|:--|:--|:--|
| `docs/phylo/index.html` | 42,014 B | 42,305 B（文档级委托，两个按钮 id 都认） |
| `docs/phylo/molecular/index.html` | 36,146 B | 36,597 B（同上，加切语言重刷） |
| `docs/README.md` | 9,665 B | 9,792 B（`literature/` 树条目改为「已归档」） |
| `7.literature_tracker/web/deploy_web.py` | 2,828 B | 2,869 B（移除写向被遮蔽路径的残留同步） |
| 服务端 `docs/genes/**` | 62 个字面反斜杠文件 | 54 个移入 `data/`，8 个移入归档区 |
| 服务端 `/etc/nginx/conf.d/plant-virus.conf` | `\.bak[_.]` | `(\.bak[_.]\|_bak($\|[_.]))` |
| 本地 `docs/**` | — | 拉回 160 个服务端独有文件 + 3 个 te 页 |
| 归档 | — | `archive/_pending_delete_20260922/literature_stale_static_copy/`（866 文件 / 63.5 MB） |

## [2026-09-22m] — 本地镜像过期文件回拉同步（6 个顶层文件 + 配套）+ 删掉 `/antigenes/` 死链

### 需求
老师原话两条：
> `/antigenes/`：全项目仅 literature/index.html 一处导航链接，无应用、无 location、无服务、无文档 → 无目标可指 **修复**
> 本地镜像对服务端有 6 个顶层文件过期 **修复 旧版归档**

### 1. 先查方向：不是「本地落后」，而是**双向漂移**

上一轮我只凭 mtime 说「服务端更新」，**这个判据不成立**。这轮做了**四向对照**
（本地工作区 / `git HEAD` / `snapshots/server_work_20260911/` / 线上现版）：

| 文件 | 本地工作区 | git HEAD | 9-11 快照 | 线上现版 | 结论 |
|:--|:--|:--|:--|:--|:--|
| `i18n.js` | `f35fdb83`(v3.0) | =本地 | `7446b0b5` | `7446b0b5`(v4.0) | 线上新 |
| `download.html` | `aff298d5` | `019507bc` | =本地 | `5fa174cb` | 线上新（9-19 又改过） |
| `nonsegmented.html` | `c4c00bec` | `8bab58e7` | `90e7720c` | `5ae62eeb` | 三边都不同，线上最新 |
| `segmented.html` | `d97817dd` | `22f0722f` | `5a1b7f2b` | `7adf5bb2` | 同上 |
| `submit.html` | `e02a27f5` | `1ba96d3a` | `bdde09dd` | `51fc1325` | 同上 |
| `resources.html` | `cbcb3b38` | `1a3aa0f2` | `c772bd31` | `4c2c6d25` | 同上 |

**本地那 5 份是「`git HEAD` 之外的未提交改动」，且都停在 7-29**；线上是 9-11/9-14/9-19 的版本。
判「哪边对」不看 mtime，看**内容**：

- 线上版用**本地 `lib/*`**，本地版引 **CDN**（`cdn.datatables.net`）—— 本地版违反项目铁律「不要引 CDN」
- 线上版补了 `<link rel="icon" href="/favicon.svg">`，本地版没有
- **本地 `nonsegmented.html` 的 `data-i18n` 属性是坏的**：
  `data-i18n="Non-Segmented Viruses|非分段病毒"Non‑Segmented` —— **少了一个 `>`**，标签被撑破
- `i18n.js`：线上 **v4.0**（`{init, apply, setLang, lang}`、按钮 `#pvdb-lang-btn`、含 `markActive()`），
  本地 **v3.0**（`{init, toggle, swap, lang}`、按钮 `#pvdb-i18n-btn`）—— 与 `[2026-09-22l]` 记的「本地仍是 v3、
  严禁推送覆盖」完全吻合

**同时确认漂移是双向的**：`docs/help/*.html`（11 个）本地**更大且含中文译文**（线上仍是 `Core Features|Core Features`
未译），`association/index.html` 本地 +1,985 B —— 这些是**本地新、线上旧**，**本轮一律没动**（见 §5）。

### 2. 同步：只「拉」不「推」

方向 = **本地 ← 服务端**。逐个 `scp` 取回（**禁整目录 scp**，会把线上更新版回退——既有铁律）：

- 6 个点名文件：`i18n.js` `download.html` `nonsegmented.html` `segmented.html` `submit.html` `resources.html`
- 配套 **`favicon.svg`**（795 B）—— 同步后这 6 页都新引用了它，本地没有
- 配套 **`docs/lib/`（17 个文件）**—— `nonsegmented/segmented` 新引用 `lib/*` 共 8 个；
  且 `photos.html`/`reference_index.html`/`te/index.html` **早就在引用 `lib/chart.umd.min.js`**（既有悬空引用）。
  **排除**线上那个 `lib/plotly.min.js.truncated_bak`（3.3 MB 垃圾备份，见 §5）

本地旧版全部先备份到 `archive/_pending_delete_20260922/mirror_sync_20260922/local_old/`。

### 3. `/antigenes/`：删链接（不是造路由）

- 全项目仅 `docs/literature/index.html:122` 一处真链接（其余 grep 命中都是论文摘要里的英文单词）
- 线上真正在服务的 `/literature/` 是 **Flask 5003 发的 `7.literature_tracker/web/index.html`**，
  其 12 项导航**既无 `/antigenes/` 也无 `/miRNA/`**（新版用 `/pamirdb/`）
- `docs/literature/index.html` 是**从未被服务**的手工遗留副本（`deploy_web.py` 只同步到 `7.literature_tracker/web/`），
  其 8 项导航是三代前的设计
- 13 个 nginx conf 备份里**从未出现过** `/antigenes/`；`snapshots/server_work_20260911/` 里的
  `patch_nginx_antivirals.py` 是**另一个**路由（`/antivirals/` 植物源抗病毒化合物），与 AntiGenes 无关
- 故修法 = **删掉该行**（两侧各自就地改，不互相覆盖：本地 CRLF、服务端 LF）

### 4. 验收

- 本地镜像自洽：起本地 HTTP 服务逐个 GET，**6 页 + `favicon.svg` + 9 个 lib 全 200 且与磁盘逐字节一致，0 失败**
- 与线上逐字节：**7/7 MATCH**（6 文件 + `favicon.svg`）；`docs/lib/` **17/17 一致**
- 死链：本地 / 服务端 `docs/literature/index.html` 的 `antigenes` 计数 **0 / 0**；本地 `GET /antigenes/` → 404
- 线上无回归：`/literature/` 仍 200 且导航无 antigenes；全站引用扫描**缺口数 = 0**
- 换行符守恒：本地 `docs/literature/index.html` CR 901→900、仍 CRLF；服务端仍 CR=0（纯 LF）
- 悬空引用检查：0 条（`data-src="full"/"ref"` 是来源切换按钮的 data 属性，非资源引用）

### 5. 未做（等老师定）

1. **本地镜像还有更大范围的漂移**，本轮只处理点名的 6 个 + 配套：
   - **本地新、线上旧**（本地有未部署的改进）：`docs/help/*.html`（11 个，含中文译文）、
     `association/index.html`、`docs/index.html`（=线上，已同步）、`te/index.html`
   - **仅线上有**（本地缺）：`robots.txt`、`sitemap.xml`、`favicon-aphid.svg`、`help/resources.html`、
     `genes/**`（含 3.3 MB `gene_data.js`）、`lib/` 剩余 7 个（echarts/plotly/xlsx/bootstrap + `fonts/`）
2. **`/lib/plotly.min.js.truncated_bak` 可被公开下载**（HTTP 200、3.3 MB）。
   上一轮修 `.bak_*` 的模式**没覆盖 `_bak` 结尾**。属新发现，未动 nginx。
3. **`docs/phylo/index.html:871` 是既有线上小 bug**：只认 v3 的按钮 id `pvdb-i18n-btn`，
   而线上 i18n 是 v4.0（`pvdb-lang-btn`）→ 切语言时搜索框 placeholder 不刷新（有 `if (btn && ...)` 兜底，不报错）。
   该文件本地与线上**逐字节一致**（`f3f44dde`），所以这是线上既有行为，非本轮引入。未改。
4. `docs/literature/index.html` 整体是死副本（未被服务、且与线上 Flask 版内容不同）。
   本轮只删了死链，**没有**把它对齐到 Flask 版 —— 那要先定「这份文件到底还留不留」。

### Files changed

| 文件 | 改前 | 改后 |
|:--|:--|:--|
| `docs/i18n.js` | `f35fdb83` (3,801 B, v3.0) | `7446b0b5` (3,208 B, v4.0) |
| `docs/download.html` | `aff298d5` (11,320 B) | `5fa174cb` (11,437 B) |
| `docs/nonsegmented.html` | `c4c00bec` (10,772 B) | `5ae62eeb` (11,096 B) |
| `docs/segmented.html` | `d97817dd` (10,752 B) | `7adf5bb2` (11,074 B) |
| `docs/submit.html` | `e02a27f5` (16,754 B) | `51fc1325` (16,711 B) |
| `docs/resources.html` | `cbcb3b38` (42,788 B) | `4c2c6d25` (42,651 B) |
| `docs/favicon.svg` | 无 | `15390d25` (795 B) |
| `docs/lib/` | 无 | 17 个文件（与服务端一致） |
| `docs/literature/index.html` | 60,818 B | 60,779 B（删 `/antigenes/` 一行，CRLF 守恒） |
| 服务端 `docs/literature/index.html` | 59,833 B | 59,795 B（同上一行，LF 守恒；备份 `*.bak_20260922_antigenes`） |

## [2026-09-22l] — `/relations/` 汇总页：三个页面合成一张卡，本身一个字节不改

### 需求
「页面展示了太多的卡片，所以，我就有点想合并 `/vector/` `/vector//association/` `/network/`
内嵌呢，**不改变原来的**」——原话把三个页面嵌进一个入口，且**原页必须保持原样**。
老师随后定下两件事：① 用**视图切换器**（4 个视图）；② 外壳上**两个数都标**
（1,806 条记录 与 1,375 条三元组），因为四个视图口径不同、各有人关心。

### 0. 先定「不改变原来的」到底怎么落地

原页 `/association/`、`/network/`、`/vector/` **零改动**（唯一例外见 §3）。
汇总页 `/relations/` 是**新文件**（`docs/relations/index.html`，未纳入 git），
用 iframe 全屏嵌入原页：

| 视图 | 嵌入对象 | 内容 |
|:--|:--|:--|
| 关联流 | `/association/` | 桑基图（ECharts → canvas） |
| 病毒–宿主网络 | `/network/` | 力导向图（canvas，199,070 条序列） |
| 媒介–病毒–宿主网络 | `/network/#tvh` | 1,375 条文献验证三元组 |
| 媒介与文献库 | `/vector/` | Flask 服务端表格 |

**4 个视图而不是 3 个**：`/network/` 自带两个 Tab，直接嵌整页会让用户在外壳里
再点一次；拆成两个视图、用深链 `#tvh` 定位，外壳一次点到位。

### 1. 深链是拆 Tab 的前提，而 `/network/` 原先不支持

`/network/` 的 Tab 只能靠点击。为此做了**唯一的原页改动**（2 处、纯增量，不碰任何现有逻辑）：

- `switchTab()` 里锚点变化时 `history.replaceState`（try/catch）同步 `location.hash`
  —— 用 replaceState 不用 pushState：不堆历史记录，且嵌在 iframe 里**不能劫持外壳的返回键**
- 启动时读 `location.hash === '#tvh'` 选中对应 Tab，并监听 `hashchange`

效果：`/network/#tvh` 现在独立访问也是「媒介–病毒–宿主网络」Tab（上线实测
`tab-evh` 带 `on` 类、三个按钮齐全）。`replaceState` 的失败被静默吞掉 ——
`file://` 等场景下不炸，只是深层链接失效，可接受。

### 2. 外壳的四个关键实现点

**(a) 双槽 iframe 缓存**（当前 + 上一个）：切走再切回**保留下钻状态**
（网络图点开的节点不会丢），同时把内存按住 —— `/vector/` 一页就 ~8.3 MB。
暖帧保持 `visibility:hidden` 而**不是 `display:none`**：力图画在 canvas 上，
`display:none` 子树的 canvas 后备存储会被浏览器丢弃，切回来就是白的。

**(b) 高度不写死，跟内容走**（本轮修掉的最后一个视觉缺陷）：
外壳原先给舞台定高，**中文标签一高，桑基图就在折线处被拦腰截断**。
改为 iframe 内文档多高、舞台就多高 —— 整页滚，而不是在几百像素的框里套一层小滚动条。
安全性来自一次实测：三个源页的文档高度与 iframe 窗口高度**无关**
（窗口 684/900/1200/1600 四档下恒为 1058px），所以量一次就收敛，不会「越撑越高」。
400ms 轮询兜底换视图/切语言/改窗口，差不到 16px 不写盘，避免来回抖。
修后 en/zh 舞台均为 1058px、图表盒底 928px、`clipped: false`（zh 桌面版已有 visual-judge 通过记录）。

**(c) 语言跟随**：外壳轮询（400ms）+ 源页 i18n 各自独立，
i18n 是**服务端 v4.0**（`window.PVDB_i18n = {init, apply, setLang, lang}`，
按钮 id `pvdb-lang-btn`，默认 `en` 无浏览器语种探测）。本地仓库那份仍是 **v3，
严禁推送覆盖**（MEMORY.md 既有铁律，本轮再次确认线上为 v4.0）。

**(d) 外壳标注口径**：`#vdesc` 标 1,806 条记录（Vector–Virus–Host 三元组库）与
1,375 条三元组（文献验证子集），两者都标 —— 因为四个视图里只有媒介视图用到这组数。

### 3. 首页卡片 17 → 15

`/vector/`、`/network/`、`/association/` 三张卡 → **1 张**指向 `/relations/` 的汇总卡
（卡内 4 个子链直达各视图）。删除的卡片只动导航，不动被链接的页面本身。
顺带给 `.card h3 a`、`.card .path a` 补了 `color:inherit`（原页 CSS 在汇总卡里
把标题染成了默认蓝，与其它 14 张卡不一致）。

### 4. 上线与验收

- 服务器旧版备份 `*.bak_relations_20260922`；推送**逐文件 scp**（禁用整目录，
  否则回退线上较新版本 —— MEMORY.md 铁律）；推送前查 LF-only
- 线上 md5 与本地**逐字节一致**：`relations/index.html`、`index.html`、`network/index.html`
- `sitemap.xml` 就地补 1 条（18 → 19），`/relations/` 位于第 14 位，XML 良构、LF-only
- **回归 4 视图全过**：4 个 Tab + 深链 + 暖帧 ≤2 + 中文标签 + 首页 15 卡 +
  独立 `/network/#tvh` 激活正确；线上 HTTP 200 × 6（含 `/sitemap.xml`）
- **线上 fit 收敛实测**：graph 视图舞台 815px 连续 4 次采样稳定、`clipped: false`
- **zh 切换线上生效**：外壳与被嵌 association 页同时转中，`html_lang: "zh-CN"`

### 5. 留下的一处已知问题（**不是本轮引入，未修**）

移动端 390px 下桑基图标签列重叠。已查明是 `/association/` **原页自身属性**：
把 canvas 钉在同一宽度（322px），**独立访问与嵌入产生的墨迹逐字节相同**
（`ink_x0=20, ink_x1=171, blank_cols=170`），外壳是复现而非劣化。
修它必须改 `/association/`，与「不改变原来的」直接冲突 —— **留待老师决定**。

> **2026-09-23 已修**：老师随后明确「移动端桑基图标签重叠 等全部修复吧」，
> 本节这条已知问题连同外壳一起处置完毕，详见 `[2026-09-23a]`。

## [2026-09-22k] — nginx 路由修补：补 `location /` 兜底、清 5 类路由缺口、停用路由 301

### 需求
「**全部修复**」—— 处理上一轮明确留待老师决定的「两处 nginx 路由缺口」
（`GET /index.html` 返回发行版自带测试页、根级 `/README.md` 404）。

### 0. 先把「缺口」查全，而不是只修看到的两条

新增 `deploy/check_site_routes.py`：扫 `docs/` 下全部 **33 个 HTML** 里引用的**根相对 URL**（**72 个**），
逐个实测线上状态，按「本地有对应文件 / 无对应文件」分类。**结果比预期多**：

| 类别 | 数量 | 明细 |
|:--|:--|:--|
| 本地有文件、线上打不开 | **3** | `/download.html`、`/nonsegmented.html`、`/segmented.html`（均 404，都被 `te/te_index_full.html` 引用） |
| 无页面引用、但用户会手输 | 2 | `/index.html`（返回 452 B 发行版测试页）、`/README.md`（404） |
| 后端路由异常 | 2 | `/virus/` **502**（6 处导航引用）、`/antigenes/` 404（1 处） |

### 1. 根因：conf 里**只有 `location = /` 精确匹配，没有 `location /` 前缀块**

未显式声明的路径匹配不到任何 location → 落到 nginx **编译期默认 root** `/usr/share/nginx/html`，
而它的 `index.html` 是指向 `../../testpage/index.html` 的**符号链接**（发行版自带测试页）。
所以 `GET /index.html` 拿到的是**别人的页面**，`/download.html` 等则 404。

修法（服务器 conf 就地改，未用本地文件覆盖）：
```nginx
location / {
    root /opt/plant_virus_db/plant_virus_db_pipeline/docs;
    try_files $uri $uri/ =404;
}
```
`location /` 是最短前缀 → 所有既有 location 都比它更具体，**互不影响**（回归 29/29 通过）。

### 2. `/virus/` 的 502 **不是 bug，是有意停用**

本 CHANGELOG 早前已记：`13.virus_profile/` → `_archived_13.virus_profile/`，独立 `/virus/` 网页已停用、
功能并入 Virus Explorer 的「病毒档案」Tab，`virus-profile.service` 已停用。但 6 个页面
（`help/`、`photos.html`、`reference_index.html`、`te/` ×3）的导航仍指向它 → 502。
**修法不是启服务**（那属老师的方向决定），而是把死路由 301 到现役入口：
`location /virus/ { return 301 /explorer/; }`（同时加 `= /virus` 覆盖无斜杠写法）。

### 3. 另外两处

- `/miRNA/` → 301 `/pamirdb/`（依据：首页 PV-miRNA 卡片即指向 `/pamirdb/`，`literature/` 页导航用的是旧路径）
- `*.bak_*` 一律 404：`docs/` 下共 **22 个**备份文件（顶层 10 个），原先经 `/reference/` 的 alias
  **可直接下载** → 加 `location ~* \.bak[_.] { return 404; }`（已确认无任何页面引用 `.bak_`）

### Verification
- `nginx -t` 通过后 `systemctl reload nginx`；备份 `plant-virus.conf.bak_20260922_routefix`
  （**幂等**：已存在则跳过，不覆盖好备份）；conf 10,074 → 11,298 B，LF-only
- **修复项 10/10 PASS**：5 个根级静态文件 HTTP 200 且 md5 与服务端副本一致；2 个 301 目标正确；
  `.bak_` 经 `/` 与经 `/reference/` 两条路径都 404；未知路径 → **干净 404**（不再是测试页）
- **回归 29/29 PASS**：`/`、`/phylo/`、`/phylo/molecular/`、`/phylo/molecular/families/`、`/association/`、
  `/te/`、`/help/`、`/primers/`、`/explorer/`、`/literature/`、`/genes/`、`/photos/`、`/resources.html`、
  `/reference/`、`/i18n.js`、`/lib/*`、`/onekp/`、`/pamirdb/`、`/knowledge/`、`/metabuli/`、`/vector/` 等
  全部仍 200
- **全站引用扫描：缺口数 = 0**（修前 3）

### Files changed
| 文件 | 变化 |
|:--|:--|
| 服务器 `/etc/nginx/conf.d/plant-virus.conf` | 10,074 → 11,298 B；备份 `.bak_20260922_routefix` |
| `docs/README.md` | 路由表补 3 行 + 缺口成因说明；8,741 → 9,665 B |
| `deploy/check_site_routes.py` | **新增**（4,054 B），可复用的站点路由自检脚本 |

### 未做（等老师定）
1. **`/antigenes/`**：全项目仅 `literature/index.html` 一处导航链接，**无应用、无 nginx location、
   无 systemd 服务、无任何文档记载** → 无目标可指，故未擅自删链接也未擅自造路由。
2. **本地镜像对服务端有 6 个顶层文件过期**（本地 7 月版 vs 服务端 9 月版）：`download.html`、
   `i18n.js`（本地 v3.0 / 服务端 **v4.0**）、`nonsegmented.html`、`resources.html`、`segmented.html`、
   `submit.html`。**风险**：将来若从本地整目录部署，会把线上这几个页面**回退**。
   方向判断依据：服务端 mtime（9-11/14/19）与版本号都更新。**按「不顺手改」的规矩未动本地文件。**
3. **`deploy/nginx_full.conf`** 是 7 月 30 日的 5,182 B 旧快照（现役 conf 11,298 B），疑已无用途。
4. **`paper_dl_tmp/` 1.1 GB 未归档**：含真实基因组数据（`Balanophora_subcupularis.genome.fa` 1.17 GB），
   同级还有 `paper_dl/`、`paper_dl_packed/`、`paper_dl_stage/`，疑为仍在用的下载/打包工作区。
   （本日另外三个临时目录 `.tmp_nginx/`、`.deploy_tmp/`、`.tmp_wsl/` 已归档至
   `archive/_pending_delete_20260922/`，MANIFEST 45 → 48 行。）

## [2026-09-22j] — 画边交叉的真正原因 + 重生成分子树数据（去 563 空叶）+ 首页两张 phylo 卡合并

### 需求
1. 「`/phylo/molecular/` 怎么这么错乱，出现了交叉，**是不是 ICTV 有多个建树方法，但是你没区分**，
   因为有的用的全长，有的用的单个蛋白构建的。你好好检查下，到底咋回事」（附截图）
2. 首页 `/phylo/` 与 `/phylo/molecular/` 两张卡能否合并
3. 「**全都修复**」—— 一并含此前挂起的「重新生成 `molecular_trees.json`」

### 1. 交叉的原因：**画边的折点顺序写反了**（不是「混了不同建树方法」）

**先证伪那个假设**（它是半个对的，但不是本因）：
- ICTV 各章节确实按不同区域建树（`work/ictv_align_survey.md`：19 个科里 10 个是氨基酸比对，
  核苷酸的那些只覆盖基因组 7–54%；Potyviridae Fig3 是 3,084 aa 的多聚蛋白 ≈ 基因组的 95%）。**这半句对。**
- 但**本页一次只渲染一棵树**（`family` + `tree` 两个 `<select>`，`drawPhylogram(root, leafN, t)` 只收一个根），
  根本不存在「把不同区域的树画在一起」。
- 截图那棵树 `Alphaflexiviridae|Fig3`（`OPSR.Alphaflexi.Fig3.Replicase.aa.tree.nwk`）的 59 个叶
  **全部**是 `replicase`（`rdrp`/`coat`/`tgb` 只是长描述性叶名里的词）。**所以本因不是它。**

**真因**在 `docs/phylo/molecular/index.html` 的 `drawPhylogram()`：一条边是 3 点折线，
**折点的先后决定横线画在哪一层的 y 上**。

```js
// 旧（错）：横线画在**父节点**的 y 上
lineData.push({coords: [[n._x, n._y], [c._x, n._y], [c._x, c._y]]});
// 新（对）：竖线画在**父节点**的 x 上 —— 横线长度正好等于枝长
lineData.push({coords: [[n._x, n._y], [n._x, c._y], [c._x, c._y]]});
```

旧写法是**等距 cladogram**（所有枝长相等）的标准画法，那种图上横线都很短，看不出问题。
**本页 `state.useBL` 默认 `true`**（`<input id="useBL" checked>`），x 是**累积枝长** ——
一条长枝的横线会一路向右横扫，**穿过沿途所有无关枝条的竖线**。
附带第二个症状：兄弟边的横线都落在**同一个** `n._y` 上，**共线重叠成一条**。

**实测（38 棵树全量）**：

| 画法 | 交叉 | 共线重叠 | 受影响的树 |
|:---|---:|---:|---:|
| 旧（横线在父 y） | **1,397** | **3,351** | 35 / 38 |
| 新（竖线在父 x） | **0** | **0** | 0 / 38 |

截图那棵 `Alphaflexiviridae|Fig3`：59 叶 / 115 条边 → **45 处交叉 + 58 处重叠**。

- **两个互相独立的证据**（都指向 45，不是巧合）：
  ① `work/check_phylogram_crossings.py` —— 纯 Python 复刻 `setD/setY/setX` 的几何；
  ② `work/verify_phylogram_edges.py` —— **取浏览器里 ECharts 实际吃到的坐标**。
  二者在固定 `W=1200` 的复刻与真页面 1500 px 的实际几何下给出**同一个数**，
  因为「横段 × 竖段严格相交」的计数对 x、y 的**单调缩放不变**（仿射不变量）。
- **环形布局不受影响**：它走 ECharts 内置 `type:'tree', layout:'radial'`，几何由 ECharts 自己算。
- 验收脚本带**反向对照**：用 `page.route` 在网络层把折点**改回旧写法**，必须重新数出 >0 处交叉 ——
  否则这个检查可能是恒为 0 的空检查。实测 `reverted → 45`，证明它真能抓到这个 bug。

```
  [shipped ] Alphaflexiviridae|Fig3   edges=115   cross=0
  [shipped ] Rhabdoviridae|Fig4       edges=1153  cross=0
  [shipped ] Potyviridae|Fig3         edges=413   cross=0
  [shipped ] Pseudoviridae|Fig3       edges=624   cross=0
  [reverted] Alphaflexiviridae|Fig3   edges=115   cross=45
  发布版全部为 0 交叉 : PASS      反向对照确实能抓到 : PASS
```

### 2. 重生成 `molecular_trees.json`：去掉 563 个幻影空叶

解析器 bug 早已修好（见 `[2026-09-22d]`），但**产物一直没重生成**。本次按「先差分、再覆盖」执行：

- **叶总数 3,904 → 3,341**（差 563 = 207 + 149 + 207）。
- **只有 3/38 棵树变化**（Metaviridae / Pseudoviridae / Phenuiviridae），
  其余 **35 棵结构哈希逐字节不变**；树 ID 集合不变（仍 25 科 38 树）。
- 差分**按父节点分组看**（`work/diff_molecular_regen.py`），不只看总数：
  被删的叶**全部是无名空叶**（`{'': 207}` / `{'': 149}` / `{'': 207}`），
  非空叶一个没动（210/210、152/152、210/210）。
- **`internals` 完全没变**（208 / 150 / 208）—— 幻影叶是挂在**已存在**的内部节点上的，
  没有凭空多出内部节点。这同时解释了旧版「145 个多分叉」的来源：空叶把父节点度数顶到 ≥3。
- 派生数据 `molecular/families/family_index.json` 同步重生成（`build_family_index.py` 对源文件**只读**）。
  `crossAccessions` 37 / `accTotal` 1,863 / `placeholderTips` 58 / `fragmentTips` 1,077 **全部不变** ——
  幻影叶本来就不含登录号、占位符、片段标记。
- md5：`molecular_trees.json` `ea7908b792bdd6927bf67097f59a16f2`（272,915 B）
  → **`fe9f7367694dc1ed925623991ec1fb0c`（271,218 B）**；
  `family_index.json` `69a9b23afa9de817c468b39bee4d31b5` → **`8134e8f4845d9ad9d2d7e645a3b13b5a`**。
  **这两个文件都不在 git 里**，覆盖前把旧版存到 `docs/phylo/.tmp_regen/*.old.json` 作为回滚源。

### 3. 顺手查实：Metaviridae 与 Pseudoviridae 的树**是同一个文件**（上游问题）
`ORTD.Meta.Fig3.v9.treefile.nwk` 与 `ORTR.Pseudo.Fig3.treefile.nwk` md5 相同（`ed5a8d71…`，各 7,486 B）。
**本次向 ICTV 官网复核**：两个 URL（`…/inline-images/…` 与 `…/report_files/…`）**都返回 200、都是这同一份字节**
—— **重复出在 ICTV 上游，不是本库抓取或解析的问题**，本库是忠实镜像。
叶名是 `Ty3-1` / `CRM` / `Cereba` / `Tse3` / `Del` / `G-Rhodo` / `Beetle1` 这类 **Ty3/gypsy** 元件，
属 **Metaviridae** 特征（Ty1/copia 才是 Pseudoviridae），故更可能是 ICTV 把 Metaviridae 的图也挂到了
Pseudoviridae 章节页。**本页照实呈现，不擅自删改** —— 引用前建议向 ICTV 确认。

### 4. 首页两张 phylo 卡合并（方案 A）
- Analysis Tools 由 **7 张 → 6 张**（3+3 正好两行）。`/phylo/` 与 `/phylo/molecular/` 合成一张
  「Virus Phylogeny」，卡内放**两个显式子链接**（各带一个数字：`48 fam · 2,684 spp` / `38 trees · 3,341 seqs`）。
- 外层由 `<a class="card">` 改成 **`<div class="card">`** —— **HTML 不允许 `a` 套 `a`**，
  否则浏览器会把内层 `<a>` 拆出去。已确认站内**没有任何 JS 绑定 `.card`**（只有 hero 的 `site_stats.json`）。
- 新增 `.card .sub` 样式（药丸式链接 + `→` 用 CSS `::after`，不占 i18n 文本）。
  两个子链接的标签用 `data-i18n` 译成「分类学树 / ICTV 分子树」；
  **数字放在 `<em>` 里**，因为 i18n 是 `el.textContent = ...`，会**清掉子元素** ——
  所以 `data-i18n` 只能挂在**只含文本的 `<span>`** 上，不能挂在 `<a>` 上。
- 卡描述里原本重复了子链接已给出的数字，已删掉冗余。
- **CRLF 保住了**：`docs/index.html` 是纯 CRLF，改动用 Python 按 `\r\n` 切行、改完拼回，
  并断言 `CR == LF`。行数 101 → 100（删掉一行卡），CR 100 → **99**。
  md5 `bb89fa9beb8b0083aea1557b13624ae5`（11,902 B）→ **`a1dad428aea62e68f76a21f33c5c7e11`（12,524 B）**。

### 5. 文档同步
- `docs/README.md`：路由表与文件结构里的 `3,904 条序列` / `3,904 末端, ~267 KB` → **`3,341` / `~265 KB`**。
- `docs/phylo/README.md`：表头去掉「线上页面暂仍显示旧版 3,904」的过时括注；
  M4 第 0 条改为**已重新生成并上线**；M4 第 1 条把「可能是…也可能是…」升级为**已向官网复核**的结论。
- 历史条目（`[2026-09-22b]` / `[2026-09-22d]` / `[2026-09-22e]`）里「尚未重新生成」的表述**故意不动** —— 那是当时的事实快照。

### Verification
- **几何验收**（`work/verify_phylogram_edges.py`）：发布版 4 棵树全部 **0 交叉**，反向对照 **45 交叉** → PASS。
- **数据差分**（`work/diff_molecular_regen.py`）：变化的科 = {Metaviridae, Phenuiviridae, Pseudoviridae} = 预期，**PASS**；
  树集合无增减 **PASS**；35 棵结构哈希不变。
- **产物自洽**：`molecular_trees.json` 的 `leavesTotal` = `family_index.json` 的 `meta.leaves` = 逐科加总 = **3,341**，三者一致 PASS。
- **首页真浏览器验收**（`work/verify_index_merge.py`，15/15 PASS，1440×1000）：
  Analysis Tools 6 张卡 / 子链接恰好 2 个且 href 正确 / 两个子链接有非零尺寸且上下排布 /
  `/phylo/` 与 `/phylo/molecular/` 均 HTTP 200 / 中文态标题「病毒进化关系」+ 标签「分类学树」「ICTV 分子树」/
  分子页 chips `25 科 / 38 棵 / 3,341 序列` / 按科索引页 200 且 25 张卡 / **无 JS 报错、无 4xx**。
  - 唯一的 404 是 `/reference/data/site_stats.json` —— 该文件**由服务器端定时生成、本机没有**；
    已实测线上 **HTTP 200 / 185 B**（`"generated": "2026-09-22 05:30"`），故**不是本次改动引入的**，
    已在脚本里按已知项排除并注明。

### Files changed
| 文件 | 变化 |
|:---|:---|
| `docs/phylo/molecular/index.html` | 画边折点顺序（1 行）+ 说明注释 → md5 `c25d96c73dd30a777e5f7165c6463fb3` |
| `docs/phylo/molecular_trees.json` | 重生成，3,904 → 3,341 叶 → md5 `fe9f7367694dc1ed925623991ec1fb0c` |
| `docs/phylo/molecular/families/family_index.json` | 同步重生成 → md5 `8134e8f4845d9ad9d2d7e645a3b13b5a` |
| `docs/index.html` | 两卡合并为一张（7→6）+ `.card .sub` 样式 → md5 `a1dad428aea62e68f76a21f33c5c7e11` |
| `docs/README.md` | 两处计数 3,904 → 3,341 → md5 `a1acede1253f06e0bccc842841ef2936` |
| `docs/phylo/README.md` | 去掉过时括注、M4 第 0/1 条更新 → md5 `1f643a11fc7270b9d59419149c750882` |
| `docs/phylo/work/{check_phylogram_crossings,verify_phylogram_edges,diff_molecular_regen,patch_index_merge_phylo,verify_index_merge}.py` | 新增诊断/验收脚本 |

### 未做（等老师定）
- Metaviridae / Pseudoviridae 的**重复树**：本页照实呈现，**未删改**。是否要在页面上加注、
  或向 ICTV 报告，属口径决定。
- `build_family_index.py` 的 `ACC_RE` 仍匹配不到 `NC_018616` 这类带下划线的 RefSeq 登录号（未改，先报告）。
- 首页合并**只做了方案 A**；把两张页面真正合成一个（方案 C/D）未做 —— 两者渲染引擎与控制项完全不同，
  且「章节插图 vs 全科物种树」的口径风险更高。


## [2026-09-22i] — `/phylo/` 新增「非植物病毒」开关，默认只显示植物病毒

### 需求
「非植物病毒科支持切换显示和不显示，默认不显示。」
（补充说明：「…我们之前也展示了非植物病毒的科属，注意这些非病毒科是因为和植物病毒**同目或者同科**才展示的，
但是灰色节点显示不支持展开，现在我想补充一个开关，是否展示这些非植物病毒的科属，现在默认不展示。」）

### 先澄清一个口径（实测，不是推断）
**初版** `taxonomy_tree.json` 里 **没有 `pc == 0` 的科或属** —— `build_taxonomy.py` 的 `prune()`
对科、属两级要求 `pc > 0`，无植物种的科/属在**构建期**就被剪掉了。
所以当时页面上的灰色节点实际落在**域/界/门/纲/目**五级，共 **148** 个（深度=科时可见）：

| 层级 | 域 | 界 | 门 | 纲 | 目 | 科 | 属 | 种 |
|:---|---:|---:|---:|---:|---:|---:|---:|---:|
| `pc == 0`（初版） | 8 | 8 | 15 | 34 | 83 | **0** | **0** | 232 |
| 该层总数 | 10 | 11 | 22 | 50 | 105 | 48 | 214 | 2,916 |

而且它们**全是死端**：83 个 `pc == 0` 的目 `children` 为空（构建期在目级停止展开），
这正是「灰色节点不支持展开」的原因 —— 开关打开后依然展不开，属设计如此。

### 同日后续（口径调整）：把「与植物病毒同目」的非植物科加回数据
老师选定口径：**「只加回『与植物病毒同目』的非植物科」**。
`prune()` 的科级保留条件由「有植物病毒种」放宽为「有植物病毒种 **或** 父节点是含植物病毒的**目**」。

**为什么必须限定父节点是「目」，而不是宽松的「父节点 `pc > 0`」**：MSL41 里 **5,263 条记录没有 Order**，
`build_tree()` 会跳过缺失层级把科直接挂到最近的已知层 —— `Caudoviricetes`（**纲**）下直接挂了
91 个噬菌体科、根 `Viruses` 下直接挂了 25 个古菌噬菌体科。若按宽松口径保留，那 25 个会作为灰色科
出现在**域那一层**（根的其他子节点全是 realm），既不是「同目」，视觉上也会误导。
**实测：严格口径 +73 个科；宽松口径 +195 个。**

- **净变化 +73 个节点，全部是 `family`，0 个删除**；域/界/门/纲/目/属/种 各层 ±0。
- 73 个新科分布在 **20 个混合目**：`Ghabrivirales` 17、`Mononegavirales` 10、`Picornavirales` 8、
  `Hareavirales` 7、`Elliovirales` 5、`Hepelivirales` 4、`Durnavirales` 3，其余 13 个目各 1–2 个。
- 它们**全是灰色叶节点**（`pc == 0` 且无 `children`）—— 本库没有它们的属/种，所以**看得到、展不开**。
- **植物病毒分支逐字节不变**：新旧树 `json.dumps(tree, sort_keys=True)` 相等；
  `data/plant_taxa.tsv` 也逐字节相同（md5 `504695ef8b940cb93fc53197fc173eb9`）—— 植物判定逻辑未动。
- **默认态仍恰好 2,997 个节点**（`3,450 − 453 = 2,997`）。
- `taxonomy_tree.json`：300,764 B / md5 `9861f07be032c09dd523686eea0f8ae6`
  → **304,890 B / md5 `c1c7dae44309e3ca44f44f4e8efa1b27`**。
  该文件**不在 git 里**（`git ls-files --error-unmatch` 报 untracked），
  所以覆盖前把旧版存到 `docs/phylo/.tmp_live/taxonomy_tree.old.json` 作为回滚源。

### Changed
- **`docs/phylo/index.html`**
  - DISPLAY 区的复选框由 `Non-plant backbone`（**默认勾选**）改为 `非植物病毒 / Non-plant viruses`（**默认不勾选**）。
  - 旧版 `stripGrey()` 只裁 `rank > family` 的 `pc == 0` 节点 —— 也就是**只删掉 232 个非植物种**，
    灰色骨架（域/界/门/纲/目）**根本没被删**，所以那个勾选框看上去几乎没效果。
    现改为**把所有 `pc == 0` 节点从树上摘除**：默认 2,997 节点 / 勾选后 3,450 节点。
  - 实现方式是**就地摘除 + `STASH` 记 `{parent,index,child}`**，而不是每次渲染克隆裁剪树。
    原因：ECharts 的 tree 展开/折叠**直接改数据对象上的 `collapsed`**，传克隆树会让展开状态
    在下次 `render()` 时丢失（旧版 `stripGrey` 每次 `buildOption()` 都克隆，正是这个毛病）。
    放回时**倒序 `splice`**，索引才与摘除前一致。
  - `render()` 的 clear 判据由「只看 `layout`」扩展为「`layout` 或非植物病毒可见性」——
    该开关同样增删节点与边，属结构性变化。
  - 顶栏 `taxa shown` 改为随开关动态更新（此前只算一次，隐藏后仍显示全量节点数）。
  - `btnReset` 一并置为不勾选；`applyUrlParams` 接受 `gray=1`（显示）与 `gray=0`（不显示）。
  - **搜索非植物节点时自动勾上开关** —— 否则 `expandTo()` 在树上找不到节点，用户搜了却什么都没发生。

### Added
- `docs/phylo/work/ui_regression_layout.py` 扩展为覆盖两类结构性切换：
  新增 **C5**（点开 == 一开始就勾选）、**C6**（点关 == 默认态）、**C7**（切 5 轮不累积），
  外加 **C8 反向对照**（默认 vs 打开必须有 >1% 变化），并加入**数值判据**
  （可见 99/320 节点、全树 2,997/3,450、顶栏计数）。
  数据加回 73 个科后，`EXP_SHOWN` 同步更新为 `{'vis': 320, 'all': 3450, 'chip': '3,450'}` 并**重跑通过**。
  另外补了 `patch_showgray_default()` —— 用 `page.route` 改写 HTML 造出「一开始就勾选」的参照页，
  并**断言补丁目标存在**（找不到就报错，而不是静默返回原 HTML 让对照项变成假通过）。

### Verification（真浏览器实测）
| 检查 | 结果 |
|:---|:---|
| C1 orthogonal→Circular vs 干净径向 | 0.0000% ✓ |
| C2 radial→Rectangular vs 干净正交 | 0.0000% ✓ |
| C3 切 3 轮后停在径向 vs 干净径向 | 0.0000% ✓ |
| C4 深度 Family→Species（反向对照） | 10.24% ✓ |
| C5 点开 vs 干净显示态 | **0.0000%** ✓；数值 320 / 3,450 / 3,450 ✓ |
| C6 点关 vs 默认隐藏态 | **0.0000%** ✓；数值 99 / 2,997 / 2,997 ✓ |
| C7 开关切 5 轮后回到关闭 vs 默认 | **0.0000%** ✓ |
| C8 默认 vs 打开（反向对照） | 16.88% ✓ |
| A/A 基线（同样输入两次） | 0 个差异像素 → 渲染确定性，0.0032% 不是噪声 |
| `?gray=1` / `?gray=0` / 无参数 | 3,450 / 2,997 / 2,997 ✓ |
| 搜索 `Ligamenvirales`（非植物死端目） | 自动勾选并打开详情面板 ✓ |
| Reset 按钮 | 回到不勾选 / 2,997 ✓ |
| 中文界面 label / hint | 「非植物病毒」/ 提示已替换 ✓ |
| **加回 73 个科后整套重跑** | **8/8 PASS**，C5/C6/C7 均 0.0000% ✓ |
| **部署后线上复核**（HTTP + 真浏览器） | 服务器 md5 == 本地；默认 2,997 / 打开 3,450；开关两态 0.0000% ✓ |

> **判据陷阱（已排除）**：开关是**原生 checkbox**，点过之后带悬停高亮，会让**它自己那 15×15 像素**
> 变化（坐标 35..49 × 332..346，正好等于 `getBoundingClientRect()`），而画布**逐像素一致**。
> 用 `elementFromPoint` 反查确认后，凡涉及该开关的检查项一律**裁到画布区域**再比 ——
> 裁切后差异为**精确的 0.0000%**。

### 未做
- 非植物病毒的**属**没有加回数据（属级仍一律要求 `pc > 0`）；**混合目之外**的非植物科也没有加回。
  本次只按老师选的口径加回「与植物病毒同目」的非植物科（73 个）。
- 这 73 个科**在页面上仍是展不开的灰色叶节点** —— 本库没有它们的属/种，属数据边界、不是 bug。
- `ui_regression_layout.py` 仍未接入 CI / nginx 检查，需手动跑。

## [2026-09-22g] — `/phylo/` 切「圆形」后残留矩形树：ECharts tree 是增量更新

### 现象
在 `/phylo/` 点 Circular，画布上除了圆环树，**还叠着一棵矩形树**（长横枝 + 末端短竖线）。

### 根因（真浏览器逐层验证，非推断）
不是 CSS、不是缓存、也不是"两棵树的 DOM"（全页只有 1 个 canvas、1 个 echarts 实例、1 个 series）。
真正原因是 **ECharts 的 `tree` 视图是增量更新**：只改 `layout` 再
`setOption(..., {notMerge: true})` 时，正交布局下**已存在的边不会重建**，
而是保留旧的 orthogonal 形状（`shape` 里带 `parentPoint` / `childPoints` / `forkPosition`）。

实测证据链：
1. 切到径向后的 `displayList` 里 **247 条边中有 114 条仍是 orthogonal 形状**
   （shape key 为 `childPoints,forkPosition,orient,parentPoint`）。
2. 让页面**从不渲染正交**（改 HTML 默认高亮按钮）再对比：
   切换得到的图与"干净径向"相差 **1.0042%** 像素；从不渲染正交则 0%。
3. `zr.refresh()` / `refreshImmediately()` 强制全量重绘后差异 **0.0000%**
   → 说明不是位图残留，而是图形本身被这样画出来的。

### Fixed
- **`docs/phylo/index.html`** `render()`：检测到布局变化时先 `CHART.clear()`。
  只在布局变化时清，避免影响深度/配色等其他控件的行为。
  ```js
  var lay = document.getElementById('mRadial').classList.contains('on') ? 'radial' : 'orthogonal';
  if (LAST_LAYOUT !== null && LAST_LAYOUT !== lay) CHART.clear();
  LAST_LAYOUT = lay;
  CHART.setOption(buildOption(), { notMerge: true });
  ```

### Added
- **`docs/phylo/work/ui_regression_layout.py`**：可重跑的回归测试（自带本地服务，无浏览器时 SKIP）。
  判据不靠肉眼，而是**与"该布局单独渲染"逐像素比较**：
  C1 orthogonal→Circular、C2 radial→Rectangular、C3 反复切 3 轮后停在径向 —— 三条都必须 **0.0000%**；
  另加 **C4 反向对照**：改非布局控件（深度 Family→Species）**必须**有 >1% 变化，
  否则前三条会因为"两边都是静止画面"而假通过。

### Verification（全部实测）
| 检查 | 结果 |
|:---|:---|
| C1 orthogonal→Circular vs 干净径向 | **0.0000%** ✓ |
| C2 radial→Rectangular vs 干净正交 | **0.0000%** ✓ |
| C3 切 3 轮后停在径向 vs 干净径向 | **0.0000%** ✓ |
| C4 深度 Family→Species（反向对照） | 13.68% ✓ 有变化 |
| 回归：关/开"按科着色" | 0.35% / 0.012% ✓ |
| 全页 canvas / echarts 实例 / series 数 | 1 / 1 / 1（排除"两棵树"假设） |

### 未做
- 该页未纳入 nginx 部署流程的自动检查；`ui_regression_layout.py` 需手动跑（或接进 CI）。

## [2026-09-22h] — `/network/` 视觉验收二轮：详情面板的横条、被圆啃掉的标签、被卡片切开的控件

接上一轮的 7 张截图门（`documents:visual-judge`）。本轮门 9 张图里 3 张挂在同一个缺陷上，
另有 2 个只看代码没发现的缺陷由量具量出来。

### 现象一：详情面板里每个邻居的权重横条**一模一样长**
同一节点的「邻居与共同序列数」列表里，横条粗细毫无差别 —— 那排 `.barwrap > i` 全是
`style="width:NaN%"`。CSS 解析不了 `NaN%`，当成空串丢掉，于是 `width` 落到默认 `auto`，
而容器是定宽 52px 的，每根条都被拉满。

根因（不是样式问题，是分子分母不是同一个变量）：
`rowsHtmlOf(rows, maxNb)` 里按**参数** `maxNb` 算宽度，而唯一的调用方根本不传第二个参数。
`const mx = maxNb || Math.max(1, ...rows.map(r => r[1]))` 救了场却没人用 —— `maxNb` 为
`undefined` 时 `100 * w / undefined` 得到 `NaN`。修复后按 `mx` 算（`rows` 已按权重降序，
`mx` 即该节点的全局最大权重），量到的宽度从「全 52px」变成有区分度的
100 / 85 / 28 / 8 %（Dioscoreaceae）与 100 / 2 / 1 / 0 %（Allexivirus）。

### 现象二：标签被大圆啃成半个名字
默认视图里有个宿主名被啃成 `Clayto…`（原文 Clytostomaceae 一类）。标签高 13.5px，
一个 12px 名字的圆只要盖住 12% 就能啃掉一两个字 —— 盖圆阈值 `LBL_HUB_COVER` 原为 **0.20**，
挡不住这种。

阈值扫到 **0.10**。`coverFrac` 量的是几何重叠，与「谁画在上面」无关（圆后画啃标签、标签
后画糊住圆，两种都得拦），所以这个数同时管两个方向。判据是「改完之后有没有变少」：
用 `thcut.js` 把贪心算法在冻结的几何上按 `[0.20, 0.10, 0.05, 0.02, 0]` 五档重放（只切
`el.invisible`，不动布局，一次运行拿到五个阈值的反事实），九个状态轮次的结论是
**可见标签数、value 前 25 / 50 的带标签节点数在 0.20 与 0.10 两档完全一致，一个都没少，
而啃咬上限减半**。量具 `accept.js` 改为直接读页面常量 `LBL_HUB_COVER / LBL_HUB_R`，
两边不会再各自漂移。

### 现象三：tab2 侧栏最后那个控件被卡片底边切成两半
`documents:visual-judge` 的 g4 / g5 / g7 三张图同一条：侧栏白卡的圆角底边把
「节点标签 前 70」下拉框拦腰截断，看着像渲染坏了。实测是内容真超了：
tab1 侧栏 444px、tab2 **640px**，而 1600×960 下只给 697px、1366×768 只给 505px。

四处调整（都在 `docs/network/index.html`）：
- **标签档位移到图表页头**（PNG/CSV/重置 左边）：它决定的是「画布上出现多少名字」，
  和那几个按钮同属视图开关，本来就不该躲在筛选卡里；两个标签页都因此永远可见。
- **6 个传毒机制改两列**：全名最长 49 字符，竖排吃掉 200px 以上；两列后仍显示完整名字。
- **阶元行 / 权重+TopN / 斥力+连线长度 各改同行并排**：阶元行的标题原先单独占一行。
- **`@media(max-height:910px)` 改整页滚动**：910 是实测临界点（可给高度 ≈ 视口高 − 263，
  tab2 需 640）—— 低于它再锁一屏必然切控件，改成页面滚动则所有控件靠页滚到达。
  滚动条同时改为可见（`scrollbar-width:thin` + 自定义 thumb），矮视口下侧栏真要滚时
  读起来是「可以滚」而不是「坏了」。

### 现象四：两层下钻没有证据
`shots.py` 的 g3 只做到「双击聚焦」，面包屑只有一级，看不出层层递进。补了第二步：
点一个邻居再走一层，面包屑变成两级（本地轮次 `Potyvirus › Alstroemeriaceae`，
上线后端到端复测 `Potyvirus › Caryophyllaceae`）。

### 实测否决（这四个方向都不是路，留在记录里省得再走一遍）
- **标签挪位置**：display-list 里给 `it.x = it.x - 80` **赋值是成功的**（324.88 → 244.88），
  但量出来的矩形纹丝不动 —— `el.updateTransform()` + `zr.refreshImmediately()` 之后
  `par.getComputedTransform()` 依旧原值；直接改 `it.transform[4]` 无效；去戳 tspan 的
  `style.x/y` 会让该元素直接从 `chartLabels()` 里消失（`lr.y + 6.75 ≈ 0 / lr.height == 13.5`
  的恒等式过滤器把它当空元素剔掉）。加上此前已否决的环形摆放与 `moveOverlap:'shiftY'`
  （允许挪位后 ECharts 反而不隐藏，重叠对从 9 涨到 43），标签位置这一维是**关闭的**：
  只能在「显示/隐藏」与阈值上做文章。
- **改绘制顺序让标签压过圆**：`zr.storage.getDisplayList()` 返回的是**非活数组**，
  把 tspan 挪到末尾，下一次重绘就被还原（`after1Idx` 与 `beforeOrder` 完全相同）。
- **`window.__dbg.select`**：不存在，ECharts 也不收合成的 `zr.handler.dispatch('click')`
  （派发后 `st.sel` 仍为 null）。自动化只能用真鼠标点 `sym.transform[4]/[5]`，且每次点之前
  要等够 600ms 把 `deferClick` 的 240ms 定时器放空。

### Verification
- **8 个状态量具全过**（双标签 × 中英 × 标签 前70/全显）：A 标签互撞 **0**、
  B 盖枢纽圆 >0.10 **0**、C 出画布 **0**，无 JS 报错。各状态可见标签 14–82 个。
- **侧栏裁剪探针 6/6 视口零裁剪**（1600×960 / 1440×900 / 1366×768 / 1280×800 × 双标签）：
  判据不是「滚动高度小于客户高度」（那只会把问题挪到别的视口），而是**逐个控件判有没有被
  卡片底边切成半截**。
- **功能回归**：模式筛选 6 个勾选框（360 → 180 → 27 → 0 → 恢复 360，空选出空图提示）、
  标签档位移到页头后换档仍驱动重绘、中英切换后控件原位重画且档位不丢。
- **视觉门**：`documents:visual-judge` 5/5 通过（tab2 中文 *2 / tab2 英文 / 1366×768 整页滚动态 / tab1 中文），
  页头「节点标签 [前 70] PNG CSV 重置」两个语言都在一行且不压标题。
- **部署后端到端**：`https://plantvirusdb.top/network/` 实载，双标签 426 / 360 节点，
  双击下钻 + 点邻居走一步得到两级面包屑，无 JS 报错、无失败请求。
  `index.html` 与 `network.json` 两端 MD5 逐字节一致（`d159d982…` / `c77251e7…`），
  服务器侧留 `*.bak_pre022h_20260922`；**服务器 `docs/i18n.js` 为 v4，未动**。
- **顺手修 `docs/sitemap.xml`**（与 `/network/` 同批上线）：原来指着两个 404 的
  `/rdp/`、`/phylogeography/`，换成实际在线的 `/network/`、`/association/`、`/phylo/`，
  全表 18 条（逐条 curl 均为 200）。服务器侧先备份再改，改完 XML 可解析、`/sitemap.xml` 200（1093B），
  三条新 loc 逐条 200、两条旧 loc 确认 404（备份 `sitemap.xml.bak_20260922`）。

## [2026-09-22f] — 把「ICTV 用保守区」从 1 个科推广到 19 个科（并纠正自己写错的数）

### Added
- **`docs/phylo/work/measure_ictv_aligns.py`**: 量 ICTV 官方比对"到底用了多大区域"的只读脚本。
  逐条读 `manifest.json` 的 `kind:"align"`（42 条），输出序列数 / 列数 / 每条去间隙长度 /
  间隙率 / 类型（核苷酸 or 蛋白）/ 占该科完整基因组的比例。产物 `work/ictv_align_survey.md`
  由脚本生成（文件头写明"请勿手改，改脚本重跑"）。
- **补下 19 个 ICTV 官方比对文件**（此前因 `kind:"align"` 条目**没有 `local` 字段**而全部漏下）：
  12 个科 / 19 条，落在 `docs/phylo/ictv_raw/<Family>/`。
- **`docs/phylo/work/derive_region_coords.py`**: 从 ICTV 自己的比对**反推保守区坐标**的只读脚本，
  解决 M9 第 ① 步"本地库没有 CDS 坐标、不知道截哪一段"的卡点。
  产物 `work/region_coords_Caulimoviridae.md`。

### 关键结果：结论从"个案"升级为"普遍做法"，而且表述被修正了一次
- **10/19 是氨基酸（蛋白）比对**，9/19 是核苷酸；核苷酸那些只覆盖基因组的 **7–54%**。
- **判据可自证**：按 A/C/G/T/U 占比分类，结果**完全双峰** ——
  核苷酸一律 **100.0%**、蛋白 **17.4–27.3%**，中间零样本。所以这不是主观判断。
- 文件名直接写着区域：`Replicase.aa`、`Capsid.aa`、`RdRP`、`CP`。
- 间隙率中位 **26.6%**，而本库全长比对是 **70.4%**。
- **反例（防止把结论说过头）**：Potyviridae Fig3 是 **3,084 aa 的多聚蛋白全长** ——
  208 条里 **GDD 聚合酶催化基序 208/208 全有**、KITC（HC-Pro）64/208，
  3,084×3 = 9,252 nt ≈ 该科完整基因组中位 9,736 nt 的 **95%**。
  所以准确表述是「ICTV 比对**同源编码区**（常以氨基酸形式），不喂全长核苷酸」，
  **而不是**「只取一小段保守区」。配方要**按科分别定**。

### 关键结果 2：保守区坐标**取得到**（原以为卡住的问题）
- 方法：ICTV 比对里每条序列本就是它从全长上**截下来的那一段** →
  去间隙后在库内对应全长上做**精确子串匹配**，区间即坐标。不需要任何注释文件。

| 科 | 命中 | 区间中位 | 占全长 | 起点范围 |
|:--|--:|--:|:--|:--|
| Caulimoviridae Fig4 | **104 / 108** | 1,227 bp | **16.2%**（12.1–19.0%） | 2,728 – 7,050 |
| Virgaviridae Fig3 | **54 / 57** | 466 bp | **7.3%**（6.8–31.2%） | 90 – 6,126 |
| Geminiviridae Fig3 | 19 / 29 | 2,861 bp | **100.0%** | 1 – 1 |

- **不能全科硬编码一个坐标窗口**：Caulimoviridae 起点范围 2,728–7,050，
  都落在 ~16% 但绝对坐标差异大 → 必须**逐条推导**。
- **Geminiviridae 是反例**：ICTV 那里用的是**全长组件**（区间 100%）。
  再次说明"取哪个区域按科定，没有通用规则"。
- 已知限制：按登录号查找漏掉"ICTV 用原始 GenBank 号、本库是 RefSeq"的情形
  （Geminiviridae 9/29 未匹配，如 `X15656` vs `NC_*`）。未补物种名模糊匹配。

### Fixed — 更正我自己上一版写错的数字，以及本次新写的两个 bug
- 上一版（`[2026-09-22e]`）记的 Caulimoviridae 比对「每条 **1,194–1,227 bp**、占基因组 **15–17%**」
  **是错的**：1,227 是**中位数**，被误当成了上界，于是区间被压成"中位数上下 3%"这种不合常理的样子。
  逐条重算（108 条全部 1,674 列；去 `-`/`.` 后 **1,158–1,512**，中位 1,227；文件内无 `?`）后
  真值为 **16–21%**。已在 4 处同步更正：本文件 `[2026-09-22e]` 节、`docs/phylo/README.md`、
  `docs/phylo/work/REPRODUCE.md` §8.1、`docs/phylo/work/lenprobe_result.md`。
- **`measure_ictv_aligns.py` 第一版的类型判据是错的**：用"是否出现 `RYSW`"判核苷酸 ——
  但这些既是 IUPAC 简并码（R=A/G、Y=C/T、S=G/C、W=A/T）又是蛋白里的 Arg/Tyr/Ser/Trp，
  Caulimoviridae / Nanoviridae / Virgaviridae Fig6 被误判成 `other(RY)` 之类。
  改为"只有蛋白才有的字母（`EFILPQZJOX`）+ A/C/G/T/U 占比 ≥0.85"两步判据。
- **`derive_region_coords.py` 的未命中分类是错的**：把"名字里没有登录号"和
  "有登录号但库内没有"合并成一类，于是 `Epiphyllum_mottle-associated_virus_(MH396440)`
  这种明显带登录号的名字被报成"抽不到登录号"。改为**四类分列**（命中 / 匹配不上 /
  库内无 / 无登录号），并加 `assert` 保证四类之和 = 总数 ——
  这个 `assert` 立刻又抓出我自己漏算的一类（104+3+0≠108）。
- 删掉 `derive_region_coords.py` 里一行死代码（`lens = [seqs[h[1]] and len(...)]`）。

### Verification
- `measure_ictv_aligns.py` 可重跑，产物 md 由脚本生成 → 数字可独立复核。
- 分类判据自证：ACGT 占比双峰、零重叠（见上）。
- Potyviridae"多聚蛋白"由**基序存在性**验证（GDD 208/208），不是靠长度猜的。
- `derive_region_coords.py` 的计数由 `assert` 保证平账；三个科实跑均通过
  （104+1+3=108；54+3=57；19+9+1=29）。
- 坐标推导用的是**精确子串匹配**（ICTV 自己就是截的），因此结果不存在比对误差。
- 全部 11 个 Python 脚本通过 `ast.parse`；CHANGELOG 标题有序完整。

### 未做（等老师定）
- 23 条比对仍未下载（Rhabdoviridae 6、Benyviridae 3、Konkoviridae 2、Botourmiaviridae 2、
  Aspiviridae 2，其余 8 个科各 1）—— 与建树计划无关，按需再下。
- `derive_region_coords.py` 未加"按物种名模糊匹配"的兜底，所以非 RefSeq 登录号的条目会漏。
- 仍**未重新生成**线上 `docs/phylo/molecular_trees.json`（解析修复已在源码里，产物仍含 563 个幽灵叶）。

## [2026-09-22e] — 自建树试点跑通：管线对了，但**输入区域选错了**

### Added
- **`docs/phylo/check_tree.py`**: 自建树体检工具（只读，退出码 0/1）—— 结构统计（含负枝长告警）+
  **属的单系性**（可证伪判据）+ 与 ICTV 已发表树对拍（按登录号取交集比非平凡枝）。
  两道护栏：只对**有属名**的叶判单系性；映射率 <50% 时明确声明"本条不作判据"。
- `docs/phylo/work/Caulimoviridae.trim.{treefile,contree,splits.nex,svg,png}` + `wsl_trim_build.log`：
  第一棵跑通的自建树及其渲染图。
- `docs/phylo/ictv_raw/Caulimoviridae/ORTD.Caulimo.Fig4.v9_align.txt`（185,517 字节）：
  ICTV 该科树的**背后比对**。当初漏下 —— `manifest.json` 里比对条目**没有 `local` 字段**。

### 实测：全链路跑通（WSL Ubuntu-24.04 / 20 核 / 31 GB）

| 步骤 | 结果 |
|:---|:---|
| MAFFT `--auto --thread 20` | rc=0，峰值 RSS **12.4 GB**，墙钟 **10:55**，比对 26,163 列 / **70.4% 间隙** |
| `trimal -gappyout` / `-automated1` | 5,231 列 / 8.8% 间隙；3,955 列 / 7.6% 间隙 |
| IQ-TREE `-m MFP -B 1000 --seed 42 -T 20` | 最佳模型 **GTR+F+R8**；总墙钟 **40m14s**，CPU 13h07m |
| 最终树 | BEST SCORE −317610.720，总枝长 50.439，105 taxa / 369 splits，支持度 102/103 有值（23 个 <95） |
| `check_tree.py` | 属单系性 **5/7 = 71.4%**，退出码 0 |

### 关键更正：ICTV 用保守区，我们用全长（**推翻上一版的"内存墙"归因**）
- ICTV Fig4 的比对：**108 条 / 1,674 列 / 每条去间隙 1,158–1,512 bp（中位 1,227）/ 间隙率 26.6%**，
  只占全长基因组 **16–21%**（定位在全长第 ~5,500–6,700 bp，与 ORF3 的 RT/RNaseH 区相符）。
  本试点用的是 6,450–9,872 bp 全长 → 26,163 列 / 70.4% 间隙。
  > **勘误（2026-09-22 当晚复核）**：本节初稿把每条长度写成「1,194–1,227 bp」、占比写成「15–17%」，
  > 是**错的** —— 1,227 是**中位数**，被误当成了上界。逐条重算后真值如上（最短 1,158、最长 1,512）。
  > 用 `work/measure_ictv_aligns.py` 可复核。
- **推广到 19 个科（同批实测）**：ICTV 的比对**根本不是全长基因组** ——
  **10/19 是氨基酸（蛋白）比对**，9/19 是核苷酸；核苷酸的那些覆盖基因组的 **7–54%**。
  文件名本身就写着区域：`Replicase.aa`、`Capsid.aa`、`RdRP`、`CP`。
  间隙率中位 **26.6%**，而本库全长比对是 **70.4%** —— 这是"硬把不同区域拼在一起"的典型症状。
  详见 `work/ictv_align_survey.md`。
- **可证伪的判据**：两棵树共有的 12 条叶里 8 条是 Badnavirus ——
  在 **ICTV Fig4 里是干净的单系枝（8 条，零混入）**，在**本树里不是单系（最小包含枝 = 全部 12 条）**。
  两棵树在同一命题上直接冲突，ICTV 那棵与分类一致。
- 根因定位到本树的根是**三叉**：`DQ822073.1_Badnavirus_etadioscoreae` 单独落在最基部
  （+ 101 叶大枝 + 3 条 `dioscoreae` 类），使 Badnavirus 成为多系。
- **换成 1.2 kb 后内存墙消失**（105 条各截到 1,200 bp 实测）：
  2 线程 **269 MB / 26 s**、20 线程 **965 MB / 12.5 s** —— 对比全长的 2.93 GB / 12.4 GB。
  **那台 2 核 3.5 GB 的服务器完全跑得动；"必须换机器"是输入选错造成的假象。**

### Fixed
- `docs/phylo/README.md` M4：按修复后的解析口径重算全部数字（详见 `[2026-09-22d]`）——
  叶总数 3,904 → **3,341**、严格二分叉 33/38 → **36/38**、占位符占比 1.5% → **1.74%**、
  「4 棵树没有支持度」更正为「3 棵有但被丢了 + Secoviridae 真的没有」、
  「1,863 占 48%」→ **55.8%**（分子不变，分母更正）。
- `docs/phylo/README.md`：`render_tree_svg.py` 的几何校验原写
  「竖枝 27 + 横枝 55 = 82 = 56 − 1」—— **82 ≠ 55，恒等式是错的**。
  正确的三条：叶圆点数 = 叶数、竖枝数 = 内部节点数、横枝数 = 节点总数 − 1。
- `docs/phylo/work/REPRODUCE.md`：补第 8 节（输入区域选错的决定性证据），
  并修订第 3 节参数、第 6 节路径、第 7 节复现命令与验收基线。

### 数据核查
- `build_family_index.py` 的 `ACC_RE = [A-Z]{2,3}[0-9]{5,6}` 要求字母后**直接**跟数字，
  **匹配不到 `NC_018616` 这类带下划线的 RefSeq 登录号** —— 该页的登录号计数天然偏低。
  （未修改，先报告。）
- 线上产物 `docs/phylo/molecular_trees.json` **仍未重新生成**，仍是含 563 个空叶的旧版。

### Verification
- `check_tree.py` 自检：`--tree X --ref X` → 非平凡枝 Jaccard **100.0%**。
- 健壮性：38 棵 ICTV 树 × {无 manifest, 有 manifest} 共 76 次调用，**全部退出码 0，零崩溃**。
- `render_tree_svg.py` 回归：改完 `split_parts` 后重跑 Geminiviridae Fig3，
  leaves 29 / internals 27 / maxDegree 3 / blMax 0.639139 / supportN 26 —— **5/5 与记录值一致**。
- 新树几何自洽：叶圆点 105 = 叶数；竖枝 103 = 内部节点数；横枝 207 = 208 − 1；
  红色支持度标签 23 = 支持度 <95 的节点数。
- 视觉确认：无头 Chrome 截图 `work/Caulimoviridae.trim.png`（238 KB），
  肉眼可见 Caulimovirus 单系成枝、支持度标签位置正确。

### 未做（等老师定）
- 建树范围（哪些科 / 长度窗口 / 修剪口径）、保守区的取法、线上 JSON 是否重新生成。



## [2026-09-22d] — Newick 解析双 bug（线上 3 个科的树被污染）

### Added
- **`docs/phylo/check_tree.py`**: 自建树体检工具（只读）。详细说明见本日 `[2026-09-22e]` 条目。

### Fixed
- **`docs/phylo/build_molecular.py` 方括号注释会凭空多造一个空叶**（**线上数据已受影响**）。
  `_subtree()` 的子节点循环里遇到 `[` 是 `_skip_comment(); continue`，而 `_read_length()`
  读到 `[` 就停，于是 `continue` 回到循环开头等于**又解析了一个子树**；此刻光标停在 `,` 上，
  `_read_label()` 读出空串 → 多出一个无名、无枝长的空叶。ICTV 有 3 个科的树把支持度写在
  方括号里（`):0.11091[1000],`），空叶数恰好等于 `[` 个数：

  | 科 | 文件 | `[` 数 | 线上叶数 | 正确叶数 |
  |:---|---:|---:|---:|---:|
  | Metaviridae | `ORTD.Meta.Fig3.v9.treefile.nwk` | 207 | 417 | **210** |
  | Pseudoviridae | `ORTR.Pseudo.Fig3.treefile.nwk` | 207 | 417 | **210** |
  | Phenuiviridae | `ONSR.Phenui.Fig3_.v5_treefile.txt` | 149 | 301 | **152** |

  最小复现：`((A:1,B:2):0.5[1000],C:3):0.2[999];` 旧代码 → 叶 `['A','B','','C']`，修后 `['A','B','C']`。
  修复：跳完注释后**重新判断分隔符**（`,` / `)`），不再造子节点。
- **`docs/phylo/render_tree_svg.py` 把纯数字的叶名当成支持度吞掉**。
  `split_parts()` 对叶也做数值判定，而 ICTV 树里存在纯数字叶名（Metaviridae/Pseudoviridae
  的 `297`、`17.6`、`1731`、`412`，Potyviridae 的 `0.16690164`，共 4+4+1 条），
  被判成支持度后 `name=None`。改为 `split_parts(parts, is_leaf)`：叶的标签一律整串当名字。
  （`build_molecular.py` 无此问题 —— 它只对内部节点调 `split_name_support`。）

### 数据核查（差分，未覆盖线上产物）
- 修复后把 `molecular_trees.json` 重新生成到临时路径做逐科差分：
  **只有 3/38 棵树变化，其余 35 棵结构哈希逐字节不变**；叶总数 **3904 → 3341**
  （差 563 = 207+149+207）；树 ID 集合不变，仍 25 科 38 树。
- **`docs/phylo/molecular_trees.json` 尚未重新生成** —— 线上仍是带缺陷的旧版。
  重新生成会改变已验收页面，按项目约定**等老师确认**。

### Verification
- **双解析器全量对拍**：`build_molecular.parse_newick` vs `render_tree_svg.parse_newick`，
  38 棵 ICTV 树逐棵比「叶集合 + 内部节点数 + 最大度」→ 修复后 **38/38 完全一致**，
  空叶名 **0**。修复前该对拍直接抛 `TypeError: '<' not supported between NoneType and str`。
- 自对拍：`check_tree.py --tree X --ref X` → 非平凡枝 Jaccard **100.0%**（对拍逻辑自洽）。
- 护栏实测：拿只有 12/108 叶有属名的 ICTV 图去测，脚本正确声明「只有 11% 的叶有属名，
  单系率不具代表性 —— 本条不作判据」，退出码 0（第一版误报 `Badnavirus 不单系`，加剪枝后修正）。



### Added
- **`docs/network/`**: 互作网络图谱交互页，两个标签页共用一套力导向图交互
  - **病毒–宿主**：全部植物病毒 ↔ 植物宿主，199,070 条 GenBank accession 聚合为 14,791 个「病毒种 × 宿主叶」关联对（4,820 病毒种 × 3,040 宿主叶），复用 `../association/associations.json`
  - **媒介–病毒–宿主**：1,375 条 VIP-DB 实验验证三元组（447 病毒 × 100 媒介 × 380 宿主、6 类传毒方式、281 个 DOI），媒介作为第二类节点入图，病毒–媒介边可展开显示传毒方式标签
  - **宏观/微观两层视角**：阶元阶梯（病毒/宿主/媒介各自 目→科→属→种）+ Top-N 合并看整体；**双击任意节点下钻到它的自我网络**，点邻居沿网络再走一步，顶部 `🦠 virusA → 🌿 hostB → …` 路径条逐级回退；聚焦态下节点大小改为「占本品类比例」
  - 权重阈值滑块、仅植物宿主开关、媒介传毒方式勾选、别名搜索（缩写 TSWV/CMV… + ICTV 学名，命中直达并高亮）、PNG（2.5×）/TSV 导出、斥力/连线长度实时调节、fit 按包围盒反算缩放并自动收尾、中英双语（复用 i18n.js）。纯静态 + 本地 ECharts，无 CDN 依赖
- **`docs/network/build_network.py`**: 数据构建脚本 — `virus_vector_host.tsv`（VIP-DB 三元组，宿主经 `data/external/taxdump` 解析谱系）+ `associations.json` 聚合，输出 `network.json`（0.64 MB）
- **`docs/network/README.md`**：数据口径（两个口径都不是宿主范围的权威判定）、交互设计、重建与部署说明
- nginx 路由 `/network/`（plant-virus.conf）；`docs/index.html` Analysis Tools 新增入口卡片（17 → 18 张）；`docs/README.md` 路由表与文件结构同步

### Fixed（上线前本地实测，5 个视口 × 20 状态）
- **整页比视口高出一条滚动条、页脚被顶出屏幕**：`body` 用 `min-height:100vh` 只给「至少这么高」，侧栏 `max-height:100%` 拿不到确定高度就不生效，侧栏 816px 的内容把 `.layout` 整行撑开。改为 `height:100vh` 的纵向弹性列 + `min-height:0` 链，画布由 flex 决定高度（实测 1680×1000 / 1600×700 / 1440×620 / 1366×640 / 1280×560 五档 `documentElement.scrollHeight == clientHeight`）
- **矮视口下画布压住页脚**：`#chart{min-height:480px}` 写死，窗口矮时画布被顶着不缩，底部 27px 盖在页脚上还顶出滚动（实测 1440×620 / 1366×640）。改为 `min-height:clamp(0px, calc(100vh - 228px), 480px)`，画布下限跟着剩余高度走
- **搜索下拉被侧栏滚动容器切掉**：下拉留在 `aside.controls`（`overflow-y:auto`）里，视口越矮切得越多——1440×620 下 24 条结果少了 38px，末条点不着。改为 `position:fixed` + 按输入框视口坐标定位，并监听 `scroll`(捕获段)/`resize` 跟随
- **标签互相压字**：密集核心区标签重叠不可读。`labelLayout.hideOverlap` 之外给节点标签加白色描边（`textBorderColor/textBorderWidth`）+ 与节点的 6px 间距。**实测否决 `moveOverlap:'shiftY'`**：允许挪位后 ECharts 就不隐藏了，只错开一点点，重叠对从 9 涨到 43
- **`Q_repulsion` 状态图被推出画布**：斥力滑到 300 时包围盒反算的 zoom 被 `scaleLimit.min=0.2` 夹断，半径又没按 zoom 换算。下限放到 0.01，闭合解改用像素半径

### Verification
- 20 个状态（双标签 × 阶元 × 聚焦 × 走一步 × 面包屑回退 × 详情面板 × 边点击 × 搜索跳转 × 筛选 × 中英切换 × 拖动滑块）全量回归：节点墨水不出画布边缘、面板无内容溢出、无 JS 报错
- 标签重叠用 zrender `tspan` 世界坐标量化：默认阶元 0 对重叠，仅「标签全显」物种级 opt-in 状态有 9 对（已由描边兜底）
- 视觉验收：7 张截图（中文默认态 / 聚焦+详情 / 三元组网络 / 媒介聚焦 / 搜索下拉展开 / 英文态 / 1440×620 矮视口下拉）送 `documents:visual-judge` 门，中文态由 `localStorage` 预置 + 落盘前断言 `PVDB_i18n.lang()==='zh'` 保证，杜绝「名字叫 zh 实际是英文」的错误标注

## [2026-09-22b] — 自建树可行性实测：内存 OOM、物种键 bug、覆盖度结论更正

### Added
- **`docs/phylo/render_tree_svg.py`**: 把 Newick 渲成独立 SVG（x = 累积枝长，y = 叶 DFS 序，画布按叶数自动加高），加 `--manifest` 时按 `VMR_Genus` 着色并出图例。用于**不经浏览器**检查自建树。已用 ICTV 的 `Geminiviridae/OSD.Gem.Fig3.v3.treefile.txt` 做三重校验（见 README M9）
- **`docs/phylo/work/REPRODUCE.md`**: 自建树试点的**可复现记录** —— 输入选择（含 MD5 基线）、工具链、固定参数（`--seed 42`）、四次失败的完整数据、长度标度实验、三条可选路径、复现命令
- **`docs/phylo/work/render_check_Geminiviridae_Fig3.{svg,png}`**: 渲染器的校验产物（PNG 由无头 Chrome 截图，用于目视核对）
- **README M9 新增「建议建树清单」**: 17 个 ≥50% 覆盖的科（合计 1,212 条 / 7.6 M字符），含建议条数、覆盖度、比对规模、建法（单分体直接建 / 拆组分）
- **README M9 新增「那在哪里算？本机 WSL 就够」**: 服务器 2 核 / 3.5 GB vs 本机 WSL 20 核 / 31 GB 的实测对照
- **`docs/phylo/work/` 下的服务器脚本**（均为试验用，非交付物）：`run_pilot{,2,3,4}.sh`、`ceiling.sh`、`control.sh`、`lenscale.sh` 及各轮日志


### Fixed
- **`build_own_trees.py` 物种键 bug（严重）**：`--derep-species` 原先用 `VMR_Species` 作去重键，而该列全库仅 **14.7%（850/5773）** 有值 —— 85% 的行键都是空串，**整科会被塌成 1 条序列**。改为 `species_key()`，按 `VMR_Species → Species_ICTV → Species_NCBI → 登录号` 回退；`--audit` 的「物种」列、manifest 的 `species` 列、导出统计一并改用该键
- **`build_own_trees.py` 打印的建树命令**：原为 `mafft --auto`（实测会被 OOM killer 杀，见下），先改为 `--retree 2 --maxiterate 0 --6merpair` + `ulimit -v 2200000`；**同轮实测又推翻了护栏这一步**（`ulimit -v` 限虚拟地址空间，在 RSS 仅 1.70 GB 时误杀），最终版已**去掉护栏**，并改为提示「在大内存机器上执行」
- **`render_tree_svg.py` 两个崩溃**：① 嵌套函数 `read_tokens()` / `sub()` 未声明 `nonlocal i` → `UnboundLocalError`；② `Node.__slots__` 缺 `d` / `y` → 布局阶段 `AttributeError`

### 数据核查（实测，未修改任何源文件）
- **更正 README M9 的覆盖度结论（上一版写错了）**：上一版用 `VMR_Species` 数物种，得出「Caulimoviridae 14 物种 / MSL 109」「Geminiviridae 120 / 560」，并据此判定「本地库建不出全科物种树」。**错在选错了列** —— `VMR_Species` 填充率仅 14.7%，而 `Species_ICTV` / `Species_NCBI` 是 100%。按后者重算：

  | 科 | MSL41 物种 | 本库 | 覆盖 |
  |:---|---:|---:|---:|
  | Pospiviroidae | 40 | 39 | 98% |
  | Caulimoviridae | 109 | 105 | 96% |
  | Fimoviridae | 33 | 31 | 94% |
  | Bromoviridae | 52 | 49 | 94% |
  | Alphaflexiviridae | 73 | 67 | 92% |
  | Betaflexiviridae | 159 | 144 | 91% |
  | Solemoviridae | 148 | 128 | 86% |
  | Tolecusatellitidae | 133 | 111 | 83% |
  | Potyviridae | 264 | 207 | 78% |
  | Geminiviridae | 560 | 197 | **35%** |
  | Rhabdoviridae | 615 | 90 | **15%** |

  **新结论**：本地库对**多数植物病毒科已接近物种完整**（10 个科 ≥80%、17 个科 ≥50%），可直接建「近全科物种树」；只有 Rhabdoviridae / Geminiviridae / Phenuiviridae / Secoviridae 等少数大科缺口大 —— GPI 的 520 条 Geminiviridae 正对应此缺口
- **`VMR_Species` 与 `Species_ICTV` 不是同一命名空间**：850 个非空 `VMR_Species` 中只有 **62.1%（528）** 与 `Species_ICTV` 相同，其余 37.9% 的 `Species_ICTV` 装的是 NCBI 常用名（如 `LC625373.1` 的 `VMR_Species='Caulimovirus tessellodahliae'`，而 `Species_ICTV='Dahlia common mosaic virus'`）。`species_key()` 全库去重得 3,505，比单用 `Species_ICTV` 的 3,521 少 16（即合并掉 16 个重复物种）—— **计数可信用，但不可当权威物种名录**
- **服务器内存是硬约束：全长基因组比对在这台机器上跑不过去（四次尝试全部失败）**
  输入固定为 `work/Caulimoviridae.fa`（105 条 × 6,450..9,872 bp，共 812 kb）：

  | # | 配置 | 结果 | 峰值 RSS | 墙钟 |
  |:--|:---|:---|---:|---:|
  | 1 | `--auto`（→ L-INS-i） | 内核 OOM 杀 `disttbfast`，`.aln` 留 0 字节 | 2.92 GB | ~6 min |
  | 2 | 配置 3 + `ulimit -v 2200000` | MAFFT 自报 `Allocation error( 21210 int vec )` | 1.70 GB | 4:31 |
  | 3 | `--retree 2 --maxiterate 0 --6merpair` | 内核 OOM 杀 `disttbfast` | **2.93 GB** | 8:29 |
  | 4 | 配置 3 + `--parttree --partsize 30` | 参数被**静默忽略**，与 #3 同样被杀 | 2.93 GB | — |

  内核日志（#3）：`Killed process 2933508 (disttbfast) total-vm:3735580kB, anon-rss:2931724kB`
  / `constraint=CONSTRAINT_NONE,...,global_oom`。第 4 条的证据是 `--parttree` 下
  `disttbfast` 的调用参数与不加时**逐字相同**。
- **三个被实测推翻的想当然**：① ~~`--6merpair`/FFT-NS-2 能降内存~~ —— **不降**（2.93 vs 2.92 GB）；
  ② ~~`ulimit -v` 是合适的内存护栏~~ —— **不是**，它限**虚拟地址空间**，多线程 glibc 预留大量
  未触碰空间，#2 在 **RSS 仅 1.70 GB** 时报错，连 85 KB 的向量都申请不到，是**被护栏误杀**；
  ③ ~~`systemd-run -p MemoryMax=` 可兜底~~ —— **本机不生效**（systemd 239 / cgroup v1，
  实测 `MemoryMax=300M` 下成功分配 600 MB）。**本机没有可用的内存硬限。**
- **根因是序列长度，不是条数**（固定 N=11，只改截取长度）：

  | 长度 | 峰值 RSS | 墙钟 |
  |---:|---:|---:|
  | 1,000 bp | **39 MB** | <1 s |
  | 2,500 bp | 102 MB | 4 s |
  | 5,000 bp | 265 MB | 34 s |
  | 7,786 bp（全长） | — | **>10 min 未完成** |

  长度 2× → 内存 2.6×、时间 8.5×。**内存墙是「每条 7.8 kb 太长」，不是「105 条太多」**
  —— 截到 1 kb 时只要 39 MB，差 75 倍。
- **本机 WSL 可以算**（实测）：WSL `Ubuntu-24.04` 有 **20 核 / 31 GB 可用内存**
  （服务器 2 核 / 3.5 GB，**内存 9×、核数 10×**），`/mnt/d/桌面/C-host_classify/plant_virus_db_pipeline`
  直接可见。项目 `pixi.toml` 的 `target.linux-64.dependencies` **已含 `mafft = ">=7.520"`**，
  WSL 内装 pixi 即可复用。**注意 bioconda 的 `mafft` 不支持 win-64**，Windows 侧无法 `pixi add`。
- **三次 OOM 的受害者都是 `disttbfast`**（oom_score 最高），线上站点三次都活着；
  自建的常驻内存看门狗（5 秒采样 / 2.4 GB 阈值）**没来得及触发**。
  **站点存活是运气不是设计** —— 全局 OOM 的受害者由 oom_score 决定。


### Verification
- `render_tree_svg.py` 三重校验：① 与 `build_molecular.py` 对拍 **5/5 指标相同**（leaves 29 / internals 27 / maxDegree 3 / blMax 0.639139 / supportN 26）；② 几何自洽 —— 竖枝 27 + 横枝 55 = **82 = 节点数 56 − 1**，零越界、零非有限坐标；③ 语义自洽 —— 26 个支持度中 6 个 <95，SVG 里红色标签**正好 6 个**
- `build_own_trees.py --audit` 物种列修复前后：Geminiviridae **43 → 197**、Betaflexiviridae 20 → **144**、Solemoviridae 68 → **128**、Tolecusatellitidae 17 → **111**、Rhabdoviridae 34 → **90**、Fimoviridae 6 → **29**
- `--derep-species` 回归：Geminiviridae 修复前塌成 **1 条**，修复后 **541 条 / 541 物种**（含全部 complete、未按组分筛）；Caulimoviridae 104、Potyviridae 213
- Caulimoviridae 的 105 条去重为 104 已逐条查清：`LC625373.1` 与 `NC_018616.1` 是**同一物种的两个分离物**（Dahlia common mosaic virus），合并正确
- 线上站点在计算期间保持可用：`/` 200 / 0.007 s
- **渲染器目视核对**：用无头 Chrome 把校验 SVG 截成 PNG（`work/render_check_Geminiviridae_Fig3.png`），肉眼确认 29 个叶、枝长按比例、红色支持度标签 6 个（54/87/39/68/90/67），与数值统计一致
- **站点在全部试验期间保持可用**；重负载后回归 5 条路由全部 200，且字节数与 09-22 验收时**逐字节一致**：`/` 11,205 B、`/phylo/` 36,523 B、`/phylo/molecular/` 35,613 B、`/phylo/molecular/families/` 20,148 B、`family_index.json` 111,152 B；nginx 3 进程、gunicorn 13 进程均存活
- 服务器上所有试验进程已清理，`pgrep -af "[m]afft|[d]isttbfast|[d]vtditr"` 无残留

## [2026-09-22] — 分子树按科索引页 + 口径标注 + 占位符计数更正

### Added
- **`docs/phylo/molecular/families/`**: 分子树的**按科索引画廊**。25 张卡片，每张含树数 / 叶数（附「叶÷物种」比值）/ 严格二分叉 / 支持度覆盖 / 最大枝长 / MSL 属数 / 基因组类型、**拓扑缩略图**、数据质量标记，点卡片带深链落到查看器。支持按叶数 / 物种数 / 叶÷物种 / 跨科数 / 科名排序，科名筛选，「只看含跨科序列」「只看无支持度」两个过滤器。中英双语，零 CDN
- **`docs/phylo/build_family_index.py`**: 由 `molecular_trees.json` 生成派生数据 `families/family_index.json`（111 KB）。**只读**已验证产物，**不改动** `molecular_trees.json`。内含每棵树降采样后的 sparkline（拓扑深度布局，path 合计 ~90 KB，叶数 >48 时把小分支塌缩成竖笔）
- **`/phylo/molecular/` 页首口径标注**：新增醒目提示条，说明这些树是章节插图（Fig1–Fig6）、叶集合不等于该科物种表、可能含跨科外群；DATASET 面板加「All families →」入口，页首提示条加「See the per-family index →」

### 数据核查（实测，未修改任何源文件）
- **更正上一版写错的占位符计数**：上一版记「**32/3,904（0.8%）**，分布在 Kitaviridae 13 / Botourmiaviridae 10 / Secoviridae 9」**是错的**。该占位符有**三种写法**，当时只匹配了带空格那一种，把 Potyviridae 的 25 个和 Bromoviridae 的 1 个**全部漏掉**。正确总数是 **58/3,904（1.5%）**：
  | 写法 | 数量 | 分布 |
  |:---|:---|:---|
  | `ACCESSION_NOT_ON_SPREADSHEET`（下划线） | 26 | Potyviridae 25、Bromoviridae 1 |
  | `ACCESSION NOT ON SPREADSHEET`（空格） | 31 | Kitaviridae 12、Botourmiaviridae 10、Secoviridae 9 |
  | `ACCESSION FORMAT NOT RECOGNISED` | 1 | Kitaviridae 1 |

  复核正则见 `build_family_index.py` 的 `PLACEHOLDER_RE`
- **这批树是「章节插图」，不是「全科物种树」**（本次新发现，之前 README 未记）：文件名 `FigN` 就是章节正文的图号（Fig3 ×15、Fig4 ×13、Fig5 ×3、Fig2 ×3、Fig6 ×2、Fig1 ×1、无编号 ×1）；叶集合既不等于该科物种表、也不限于该科。**1,863 个可识别登录号中有 37 个跨科出现**（下界，登录号命中率仅 48%）
  - `Geminiviridae` 560 物种 / 树上仅 **29** 叶；`Closteroviridae` 88/52
  - `Rhabdoviridae` 1,077 叶**全部**是 688 / 1,612 / 1,207 bp 的**片段**，非全长基因组
  - `Virgaviridae` Fig6 含 CMV（Cucumovirus）与 BMV（Bromovirus）—— 二者均属 **Bromoviridae**，此处作外群
  - `Alphaflexiviridae` Fig3 的叶是 `replicase` 基因区；`Aspiviridae` Fig3 的叶是**蛋白**登录号
  - 故「科的标签」含义是**「哪一章发表了这张图」**，不是「叶都属于这个科」
- 索引页把这四类问题做成卡片标记（均已实测）：无支持度 4 科、占位符叶名 5 科、含跨科序列 8 科、片段非全长 1 科（Rhabdoviridae）

### Verification
- 6 个上传文件 **MD5 本地/服务器逐字节一致**（`molecular/index.html`、`families/index.html`、`family_index.json`、`build_family_index.py`、`phylo/README.md`、`docs/README.md`）
- 线上路由全部 200：`/phylo/molecular/families/` 20,148 B、`.../family_index.json` 111,152 B、`/phylo/molecular/` 35,613 B、`/phylo/` 36,523 B、`/` 11,205 B
- **nginx 无需改动**：父级 `/phylo/molecular/` 用的是 `root` 而非 `alias`，子目录天然被它匹配（`try_files $uri $uri/` → 子目录 `index.html`），这正是 09-21 把分子树页从 `alias` 改成 `root` 的附带好处
- 无头 Chrome 实测线上页：渲染出 **25 张卡片、38 个 Fig 按钮、25 条缩略图 path，无重复科**
- 深链实测：`/phylo/molecular/?family=Konkoviridae&tree=Konkoviridae%7CFig4` → 图表标题为 `Konkoviridae|Fig4 · Figure 4`，参数解析正确
- 部署前备份：`docs/phylo/molecular/index.html.bak_famidx_20260922`（33,133 B，旧版）

## [2026-09-21c] — ICTV 官方分子系统发育树页（/phylo/molecular/）

### Added
- **`docs/phylo/molecular/`**: 展示 **ICTV Report 各科章节官方发布的**最大似然系统发育树交互页。**25 个植物病毒科 / 38 棵树 / 3,904 条末端序列**。枝长树（phylogram，按累积枝长定位）+ 环形双布局、支持度阈值过滤（低支持度分支合并为 `[N sequences]`）、支持度按置信度着色、末端搜索高亮、节点详情（含最小包含分支）、PNG 导出、中英双语、URL 参数分享（`?family=&tree=&mode=&sup=&q=`）。纯静态 + 本地 ECharts
- **`docs/phylo/fetch_ictv_trees.py`**: 抓取各科 `resources` 页并下载树/比对文件。`--discover` 写 `ictv_raw/manifest.json`，`--download` 下载（`--with-alignments` 连比对一起），`--summary` 打印覆盖概况
- **`docs/phylo/build_molecular.py`**: 标准库 Newick 解析器 + 统计，输出 `molecular_trees.json`（~267 KB / 38 棵树）
- **`docs/phylo/ictv_raw/`**: 38 个原始 Newick 文件 + manifest（39 文件 / 308 KB），保留来源与可复现性
- nginx 路由 `/phylo/molecular/`；`/phylo/` 顶栏与 portal 首页各新增入口

### Fixed
- **nginx `alias` + `try_files` 路径拼接坑**：`/phylo/` 用的是 `alias`，若分子树子页沿用同一块，`try_files` 会按 `alias+uri` 拼路径，导致 `/phylo/molecular/` 被兜底到 `/phylo/index.html`（分类树页）。**改为单独声明 `location /phylo/molecular/` 并用 `root`**
- **Newick 解析器支持「类群名与支持度连写」**：ICTV 有文件写成 `)'Tymovirales'0.9980:0.43`（标准 Newick 只允许一个标签），原先解析中断。改为连续读取多个 token 再拆分名字/支持度，`Virgaviridae Fig6` 由此可解析（38/38 全部成功）
- **文件链接正则覆盖三种写法**：相对路径、绝对 URL、**带前导空格**（`href=" /sites/..."`）。原正则只匹配相对路径，漏掉 Caulimoviridae/Secoviridae/Tospoviridae/Fimoviridae，树文件数 33→38
- 环形视图：末端名过长时 ECharts 会为标签留空间把树压小，改为仅在末端 ≤ 20 时默认显示标签；`series-tree.zoom` 是绕左上角缩放会推出画面，已弃用

### 数据核查（实测，未修改任何源文件）
- **两个科发布了同一个树文件**：`Metaviridae/ORTD.Meta.Fig3.v9.treefile.nwk` 与 `Pseudoviridae/ORTR.Pseudo.Fig3.treefile.nwk` **MD5 完全相同**（`ed5a8d71f1dc0adeb6480185348e3e7a`，均 7,486 B / 417 末端 / 145 多分叉）。可能是 ICTV 有意合并分析，也可能是发布失误，引用前建议确认
- **末端名含占位符**：本条原记「32/3,904（0.8%），分布在 Kitaviridae(13)、Botourmiaviridae(10)、Secoviridae(9)」，**已在 [2026-09-22] 条目中更正为 58/3,904（1.5%）** —— 当时只匹配了该占位符带空格的一种写法，漏掉 `ACCESSION_NOT_ON_SPREADSHEET`（下划线，26 个）与 `ACCESSION FORMAT NOT RECOGNISED`（1 个）
- **4 棵树无任何支持度标注**：Metaviridae、Pseudoviridae、Phenuiviridae、Secoviridae
- 12 个科（`Alphasatellitidae`/`Tombusviridae`/`Tymoviridae` 等）ICTV 尚未发布在线章节，`/resources` 返回 404 —— 属官方未覆盖，非抓取失败
- **另有 11 个科有在线章节但章节里没挂 Resources 页**（`Amalgaviridae`/`Betaflexiviridae`/`Orthototiviridae`/`Spinareoviridae` 等）：章节页 200、`/resources` 404、且章节页内无任何资源页链接。合计 23 个科无树
- **38 这个数字经过完整性核查**：`report_files/` 禁止列目录（404），抽查 5 个资源页用宽松正则比对全部 `/sites/default/files/` 引用，**未捕获 0 个**。有资源页的 25 个科 **100% 都有树**（无「有页面无树」的科）
- **38 棵树中 33 棵严格二分叉** —— 与分类学树（186/376 节点多分叉）形成对照，可用于说明「分类树 vs 系统发育树」的口径差异

### Verification
- 线上四个路由 + 门户全部 HTTP 200；`/phylo/molecular/` 返回 33,133 B 与本地分子页字节数一致，确认未被兜底到分类树页
- 4 个上传文件 MD5 本地/服务器逐字节比对一致；`nginx -t` 通过后 reload
- 本地与线上各做无头浏览器渲染实测（含 578 末端的 Rhabdoviridae 大树、环形模式、Virgaviridae/Closteroviridae 抽样）
- 部署前备份：`plant-virus.conf.bak_mol_20260921`、`docs/index.html.bak_mol_20260921`、`docs/phylo/index.html.bak_mol_20260921`

## [2026-09-21b] — 植物病毒进化关系页（/phylo/）

### Added
- **`docs/phylo/`**: 基于 ICTV MSL41 v1 的植物病毒分类学进化关系树交互页。48 科 / 214 属 / 2,684 种，叠加在全部病毒（427 科 / 17,554 种）的灰色骨架上。矩形/圆形双布局、目→科→属→种可折叠展开、按科着色（48 色黄金角分配）、别名搜索、谱系面包屑、PNG 导出、中英双语、URL 参数分享（`?layout=&depth=&gray=&q=`）。纯静态 + 本地 ECharts，无 CDN 依赖
- **`docs/phylo/export_msl41.py`**: 用标准库 `zipfile`+`ElementTree` 流式解析 ICTV 官方 .xlsx（本机无 openpyxl/pandas），导出 17,554 条 species 到 `data/MSL41_species.tsv`
- **`docs/phylo/build_taxonomy.py`**: 建树脚本。**ICTV MSL 无宿主列**，植物病毒判定改由 ICTV VMR 的 `Host source` 种级标注完成 + 科级黑名单（沿用 `C4_clean_all_tsvs.py`）。输出 `taxonomy_tree.json`（3,377 节点 / 293 KB）
- nginx 路由 `/phylo/`（plant-virus.conf）；portal 首页 Analysis Tools 新增入口卡片

### Fixed / 数据核查
- **弃用属级黑名单**：`C4_clean_all_tsvs.py` 的 `FUNGAL_GENERA` 等属级名单是「序列文件归类」规则，非「非植物病毒」判定。误用会误杀 `Fusagravirus`(PMeV)、`Totivirus`、`Magoulivirus`/`Penoulivirus`、`Ourmiavirus`，使植物病毒科 48→45
- **`Pestiviridae` 保留判定**：科内仅 `Koshovirus sonchi` 标 plants，查证 `Koshovirus` 确为植物感染病毒属（GKaV/carrot），故保留而非剔除
- **发现 `docs/data/Plant_Virus_Ref.Info.tsv` 误纳 2 个非植物病毒科**：`Anicreviridae`（vertebrates/invertebrates）与 `Vilyaviridae`（vertebrates/protists），共 36 个种，VMR 宿主标注中均无 plants。**本次未改动该文件**，留待后续单独清理

### Verification
- 两条独立路径交叉验证植物病毒科集合：VMR 宿主判定 vs RefSeq `VMR_Family`，交集 46/48，4 个差异科已逐条核查（见 `docs/phylo/README.md` §4）
- 2,684 个植物病毒种 **100% 命中 MSL41**；父子关系在 JSON 层逐一验证
- 本地无头浏览器渲染实测 + 部署后线上端到端实测；上传文件 MD5 逐字节比对一致

## [2026-09-21] — 宿主-病毒关联分析页（/association/）

### Added
- **`docs/association/`**: 病毒目科属种 × 植物(宿主)目科属种关联分析交互页，双层桑基图点击层层下钻（目→科→属→种），面包屑回退、双向视角（病毒→宿主 / 宿主→病毒）、Top-N 聚合、别名搜索（TSWV/CMV 等，懒加载 /reference/data/name_mapping.tsv）、节点/连线详情面板、PNG/CSV 导出、中英双语（复用 i18n.js）。纯静态 + 本地 ECharts，无 CDN 依赖
- **`docs/association/build_associations.py`**: 数据构建脚本 — 199,070 条 accession 的病毒 Taxid 与宿主文本经 `data/external/taxdump` (NCBI Taxonomy, ICTV 同步) 解析为双层谱系，聚合为 14,791 个种级关联对 (4,820 病毒种 × 3,040 宿主叶, 宿主解析率 99.5%)，输出 associations.json (~1.3 MB)
- nginx 路由 `/association/`（plant-virus.conf）；portal 首页 Analysis Tools 新增入口卡片

## [2026-07-24] — Knowledge RAG 500 修复 + i18n v3 全站部署

### Fixed
- **Knowledge RAG /query 500 错误**: `_enrich_citations` 中 `CitationOut.authors` 期望 `list[str]` 但 DB 返回分号分隔 `str`; 新增 `_parse_authors()` 兼容两种类型
- **Knowledge RAG 重启失败**: 未 `cd /opt` 导致 pydantic-settings 找不到 `.env.local`; USER.md 已更新重启命令
- **i18n 切换按钮无效**: 9 个页面 (reference/photos/literature/te/explorer/submit/download/segmented/nonsegmented) 有 i18n.js 但无 `data-i18n` 属性, 已补全标题翻译

### Changed
- **i18n v3 轻量版**: 旧版文本节点匹配方案替换为 `data-i18n` 属性方案, 覆盖 23 个页面的导航/标题/卡片 UI 文本
- 全站 HTML 中译英完成 (26 个文件)
- portal 首页新增 Help & Documentation 和 Supplementary Resources 入口卡片

### Added
- `docs/resources.html`: 14 分类 100+ 公共数据库与工具资源整理页
- nginx 路由: `/resources.html`, `/help/`

## [2026-07-23b] — README 全面更新 + 数据量同步

### Changed
- **根 README.md**: 修正引物总量 57,072 → 103,642; 新增服务端口映射表; 补充 Metabuli Primer/GenBank 功能描述; 统一 12 模块技术栈说明
- **7.literature_tracker README**: 新增 Mermaid 架构图 + CI 自动化流程图; 补充 7 类检索策略/AI 摘要 8 字段/文件结构全览; 从 ~30 行扩展到 ~200 行
- **8.plant-insect README**: 新增 Mermaid 架构图 + 合并管线流程图; 补充三维 facet 检索详情; Web 三标签页可视化说明; 从 ~60 行扩展到 ~150 行
- **9.metabuli README**: 更新四大→五大分析标签 (新增 Primer + GenBank 基因可视化); 补充引物设计工作流 Mermaid 图; 添加 2026-07-23 修复记录; 完善 VSC 表 Analyze 列四件套说明
- **11.antiviral_genes README**: 全中文化 + 新增 Mermaid 架构图; 补充处理管线流程图; 从 ~120 行英文化扩展到 ~220 行中文版
- **12.pamirdb README**: 新增 Mermaid 架构图 + 三算法共识分级说明; 补充预测管线/Sankey-Chord-Heatmap 可视化; 从 ~100 行扩展到 ~170 行
- **docs README**: 新增路由覆盖表; 补充 TE FASTA 文件清单/i18n 版本号; 完善缓存策略说明

### Fixed
- 根 README 引物对数量: 57,072 → 103,642 (同步 primer 模块最新统计)
- 根 README RAG 论文数: 193,000+ → 60,000+ (修正为向量化全文数)
- 根 README 在线服务表: 补充 Metabuli Primer 设计/GenBank 可视化功能
- 根 README Metabuli 分析标签数: 四 → 五 (新增 Primer 设计)

## [2026-07-23] — Metabuli 增强: Primer 设计 + GenBank 基因可视化 + 错误修复

### Added
- **Primer 设计标签页**: 对分类出的病毒 contig 一键设计 PCR/qPCR 引物 (Primer3 + varVAMP 保守区策略)
- **GenBank 基因结构可视化**: `/metabuli/genbank/<accession>` API 端点，从 NCBI 自动拉取并缓存 GenBank 注释
- 引物结果页基因组位置 SVG 叠加 CDS/gene/mat_peptide/UTR 轨道
- VSC 表 Analyze 列新增 Primer 按钮 (CDD/BLASTN/BLASTX/Primer 四件套)
- NCBI→ICTV 物种名转换: Primer 用 NCBI taxon 查物种索引, VSC 显示 ICTV 物种名
- 引物结果链接到 `/primers/` 引物数据库详情页

### Fixed
- **i18n.js 语法错误**: 删除 `'的': ''s'` 导致的 `Unexpected identifier 's'`
- **metabuli_page.html JS 语法**: `5\'\''->3\'\''` 转义断裂 → 改用 `&#39;→3&#39;` HTML entity
- **Primer Score 全零**: `round(penalty, 2)` 精度不足 → `round(penalty, 4)`
- **Primer Results 不显示**: `primer_status` 端点无 results → `renderPrimer` 自动 fetch `/primer_results`
- **服务器磁盘满 (100%)**: 清理 3.4G i18n 备份 + 240MB db tar.gz，导致 nginx POST 500
- i18n.js 引用添加 `?v=3` 缓存破坏参数

### Changed
- `9.metabuli/metabuli_page.html`: Analyze 列宽度 180→240px, i18n.js 版本号
- `9.metabuli/metabuli_api.py`: 新增 GenBank 特征解析 (`_fetch_gb`, `_extract_features`)
- `4.virus_primer/step2_design_primers.py`: Penalty 精度 2→4 位小数
- `docs/i18n.js`: 删除无效翻译条目

## [2026-07-20] — 项目审计修复 + 模块文档全面更新 + Module 13 归档

### Archived
- **`13.virus_profile/` → `_archived_13.virus_profile/`**: 独立 `/virus/` 网页已停用，功能融入 `3.virus_explorer`「病毒档案」Tab。systemd 服务 `virus-profile.service` 已停用

### Changed
- **6 个模块 README 全面更新** (新增 17 个 Mermaid 图表): `4.virus_primer` (1.2→10.5KB), `13.virus_profile` (1.5→7.4KB), `3.virus_explorer` (2.1→8.1KB), `9.metabuli` (2.2→9.5KB), `5.host_classify` (3.6→7.2KB), `10.virus_photos` (2.9→9.3KB)
- `README.md`, `TECHNICAL_REPORT.md`, `USER.md` 同步更新: 模块数 13→12, 删除 `/virus/` 路由引用, Explorer 描述含病毒档案

### Fixed
- 修复模块重复编号: `8.virus_profile` → `13.virus_profile`（与 `8.plant-insect` 冲突）
- `.gitignore` 新增: pubmed_records (8.25 GB), rag-db (2 GB), PDF/DOCX 源文件, archive/backup 目录
- 清理 `12.pamirdb/README.md` 中不存在的 index 变体引用
- 统一 nginx 配置: `3.virus_explorer/nginx.conf` 标记为 DEPRECATED，主配置为 `plant-virus.conf`

### Added
- systemd `.service` 文件: `virus-explorer`, `literature-tracker`, `vector-host`, `metabuli-api`
- `LICENSE` (MIT)
- `CHANGELOG.md`
- `SOUL.md` 项目原则定义

### Changed
- `1.Prepare_plant_virus_pipeline/` audit/fix 脚本移至 `audit/` 子目录
- 大文件加入 `.gitignore`: `8.plant-insect/*.tsv`, `8.plant-insect/*.xlsx`, `8.plant-insect/Fig*.png`

## [_v2 / _PROD 文件说明]

项目中存在以 `_v2` 或 `_PROD` 后缀命名的文件，含义如下：
- `_v2`: 第二版重写的脚本（`europepmc_v2.py`, `app_v2.bak` 等），`_v2` 为当前使用版本
- `_PROD`: 生产环境专用版本（`step5_web_server_PROD.py`），区别于开发/测试版本

## [本地/服务器路径差异]

本地仓库: `D:\桌面\C-host_classify\plant_virus_db_pipeline`
服务器: `/opt/plant_virus_db/plant_virus_db_pipeline`

个别服务代码位置不同（详见 `USER.md`），如：
- Primers 服务: 服务器 `/opt/plant_virus_db/primer_design_server/`，非本地 `4.virus_primer/`
- Knowledge RAG: 服务器 `/opt/src/plant_virus_rag/`，非本地 `6.knowledge_rag/`

### [2026-09-27·追加] 节段标签归并（refinfo common.norm_seg/resolve_segments + merge_to_ref._seg_key 同步扩展）

据 refinfo_analysis 离群物种追查，节段命名存在系统性别名/变体/重复登记：

- **别名映射**：ACOMPONENT/BCOMPONENT→DNA-A/B（Begomovirus）、RNAREP/RNATGB/RNACP→RNA1/2/3
  （Pomovirus 提交惯例）、BBTVR→DNA-R（Babuvirus）、SATELLITE*/SAT*→卫星单列；
- **变体后缀**：RNA3A/B→RNA3（Emaravirus）、DNAC1/C2→DNA-C、DNAR1-R4→DNA-R（Nanovirus；
  DNA-U1/U2/U4 为不同组分，保留）；
- **跨名重复合并**：同物种内代表序列 ≥80% k-mer Jaccard 判为同一分子重复登记
  （实例：Dichorhavirus clerodendri 的 DNA-L=RNA1=6,524 nt 同序、BBTV 的 DNA-A=DNA-R=BBTVR）；
  同物种不同组分（Nanovirus DNA-C vs DNA-U1 同长不同序）不受影响；
- **纠正**：此前"Dichorhavirus 6 个 2 段物种应补到 4 段"的判断有误——实查 8 种全部为
  RNA1+RNA2 二分基因组，clerodendri 的 4 段系同节段重复登记，归并后无需补收；
- **可疑记录复核**：*B. zetainflatheobromae*（NC_038379.1, 13.2 kb）序列真实但宿主记录为
  河北小麦，物种指定存疑（CSSToA 文献 ~7.4 kb），保留并标注；Olive virus A（21,087 nt MAG）
  经文献证实为真实大小（~21,057 nt），无需处理。

效果（refinfo_analysis ⑥ 分段·节段齐全）：81.73% → **87.47%**；节段数对齐子集 95.45%。
遗留：Babuvirus musae（BBTV 多分离株组件混收，19 段）需人工按分离株整理。

### [2026-09-27·追加2] 删除 Babuvirus musae 异隔离株组件 13 条（作者指令）

musae（BBTV）在参考集中混收了多个地理隔离株的组件（DNA-A/B/U/3-6、RNA1-6；与正典
NC_003473-79 序列同一性仅 53–92%），无分离株字段无法自动归组。已删除 13 条
（备份 `.bak.20260927_musae`），保留正典 6 组分 + 2 条卫星。参考集 8,500 → **8,487**；
musae 归位 6 段，Babuvirus 属内一致率 0% → 100%。

### [2026-09-28] 修复 Deltasatellite solani 记录替换错误（merge_to_ref 长优先规则副作用）

离群审计发现：`Deltasatellite solani` 在参考集中的记录为 AB113651.1（1,354 nt，
"Tomato leaf curl virus satellite DNA"，betasatellite 尺寸），系 merge_to_ref 的
`rank_record`「同完整度取更长」规则替换所致；而 ICTV VMR_MSL41 该物种范例为 U74627
（RefSeq NC_002743.1，682 nt，"tomato leaf curl deltasatellite"）。该属 13 个物种
正常范围 662–739 nt。

处置：`Plant_Virus_Ref.Info.tsv` 与 `Plant_Virus_Ref.fasta` 以 NC_002743.1 替换 AB113651.1
（备份 `.bak.20260928_fix`）。参考集条数不变（8,484）。

附带发现（非本次操作，需确认来源）：相对 `Plant_Virus_Ref.Info.tsv.bak.20260927_musae`
（8,500 条），另有 3 条记录在此前已被移除：
`NC_038379.1`（Badnavirus zetainflatheobromae，河北小麦存疑记录）、
`NC_040365.1`（Tentweb spider associated circular virus，蛛类关联）、
`KY487991.1`（Uncultured virus clone CG97，未培养环境克隆）。
若非人工主动清理，请核对。

## [2026-10-03] — 新增 `16.fold_web`：ColabFold 批量预测 Web 平台（收集→预测→整理→入库 + 手动上传）

承接 15 模块的 3,698 条待预测缺口，把 ColabFold 批量预测做成自服务网页：

- **自动链路**：粘贴/一键填入 pending accession → UniProt 自动拉序列 → colabfold_batch
  子进程预测 → rank_001 + mean pLDDT 校验 → 落盘 `structures_selffold/`，
  `structures_index.tsv` sources += SELF，覆盖率面板实时刷新。
- **手动链路**：上传 FASTA 直接建预测任务；上传 ColabFold 结果 ZIP 直接入库。
- **部署**：pip 装 `colabfold[alphafold]`（≥1.6.3）+ flask，GPU 服务器一条命令起服务；
  本机（无 GPU）已用 stub 预测器完成沙箱全链路冒烟（收集 2/2、入库、pending 联动、
  ZIP 路径全通过）。
- 边界：304 条 >2,700 aa 多聚蛋白需先切分（清单在 15/colabfold_input）；
  应用无鉴权，公网部署需套 nginx + 认证。

## [2026-10-03] — 15 模块新增 webapp：总览 + 统计面板 + 检索 + 3Dmol 查看器

静态自包含站（`15.uniprot_plant_virus_structures/webapp/`，模块根目录起服务）：
- `index.html` 总览 dashboard：8 指标卡、来源组合条形图、蛋白检索（accession/物种/entry，
  点行弹详情 + UniProt/RCSB/AFDB 外链 + 3D 入口）、413 毒株覆盖表；
- `stats.html` 统计面板：物种完整率环形图（100/158/155）、来源组合 14 行明细与单源命中、
  待预测缺口分层（365 真零 = 304 多聚蛋白 + 61 常规）、管线台账；
- `viewer.html` 3Dmol 查看器：PDB/AFDB/自建三类来源切换，预测模型按 pLDDT 四段着色；
- 数据层 `build_data.py` 由 structures_index/virus_coverage 幂等生成
  stats/proteins/virus_coverage 三个 JSON（0.9MB 蛋白索引，无外部 CDN 依赖，3Dmol 本地化）。

## [2026-10-03] — Foldify 外部预测通道接入（16.fold_web + 15 webapp）

- 16.fold_web 新增 `/api/export/foldify`：待预测清单中 ≤600 aa 蛋白按 100 条/块打包
  ZIP（manifest + 使用说明），供 Foldify（免费在线 AF3/AF2/ColabFold/OmegaFold/ESMFold）
  人工提交；结果经「上传结果入库」回流 structures_index。
- 15 webapp 蛋白详情面板加 Foldify 直达链接。
- 定位：人工小批量补漏与多模型交叉验证；批量主体仍为本地 ColabFold
  （Foldify 无公开 API、并发 5、≤600aa，不做自动化批量提交）。
  远期可选：MIT 源码自建 Foldify（K8s GPU 集群）补 AF3/OmegaFold/ESMFold 后端。
