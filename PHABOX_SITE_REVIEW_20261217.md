# PhaBOX 站点全面拆解与 PVDB 可借鉴清单

> 调研对象：https://phage.ee.cityu.edu.hk/phabox （City University of Hong Kong, Yanni Sun 课题组；PhaBOX2，NAR 2026）
> 调研日期：2026-12-17
> 说明：以下页面观察均来自当日实际抓取的公开页面（Home / Tutorial / Wiki / Implementation / Pipeline / Result / Statistics / Download / Citation / About us / Contact / Wechat / Example 及页面内联 JS）。引用的统计数字为页面当日显示值。

---

## 0. 执行摘要

PhaBOX 不是一个"数据库站"，而是一个**面向宏基因组病毒 contig 的提交式分析 Web server**。它真正值得借鉴的不是数据量或算法，而是以下六件事：

1. **任务导向的信息架构**：左侧栏只保留 8 个一级项（Home / Pipeline / Result / Statistics / Download / Citation / Community / About），Home 下才是 Introduction / Tutorial / Wiki / Implementation。用户从"看介绍 → 学用法 → 提交 → 查结果"是一条直线。
2. **单页四步提交向导**：STEP 1 输入序列（文本框 + 上传 + 示例文件 + 清空 + 可选蛋白）→ STEP 2 选程序（9 个程序带动态说明）→ STEP 3 参数（按程序动态显隐、标签自带默认值与范围）→ STEP 4 提交（可选邮箱通知）。表单元素 `name` 全部显式暴露，POST 到 `/upload?tool=PhaBOX`。
3. **参数与文档的"可解释"治理**：每个参数标签直接写 `default` 和 `range`，并配 help 图标；Wiki 有完整的 General options / 分任务参数表，还说明"当前参数按 ICTV 2024 优化，改动前请理解其含义"；高级选项会提示耗时增加。Wiki 另有 **Output Formats**：每个任务的结果目录树、TSV 列名与示例行、Cytoscape 导入步骤、pygenomeviz 代码片段。
4. **异步任务体验**：首页顶部常驻 "For large-scale data, you can also try the local version" 横幅；提交后跳 Result 页显示 job ID 与进度条；Result 页可以按 JobID 搜索 + 查看当前队列（对 job ID 做部分打码）；可勾选邮箱通知；教程给出粗略耗时（"350MB 约 30 分钟"）与排队提示。
5. **学术站务闭环**：Introduction 有 News / Quick Start / Local version / License；Implementation 解释算法与服务器架构；Download 按数据集/数据库分类，带下载量与对应论文引用；Citation 分主文、各子程序、第三方工具三层；About us 有团队、社区（Discord / 微信群二维码）、支持渠道与同组其他工具导流；Contact 有地址、邮箱与留言表单。
6. **轻量架构**：客户端 Bootstrap + jQuery + JS 模板（NiceAdmin 系），后端 Flask；提交进入线程池队列、子线程异步执行、SQLite 记录/更新任务状态；可视化用 BlasterJS（比对）、pViz（蛋白）、R（Plotly 拓扑图）。静态表单与耗时计算解耦，便于横向加 worker。

**对 PVDB 的核心判断**：我们的内容广度（45+ 模块、参考库、覆盖审计、证据库、检疫、多语言、可追溯记录）远超 PhaBOX，不需要也不应该把自己缩成一个表单。我们要借的是**"把复杂平台收束成一条清晰用户旅程"的外壳能力**——统一分析入口 + 统一 Job 体系 + 参数单一事实源 + 结果/输出格式文档化 + 示例输出页 + 统计/下载/引用/社区站务。同时用我们已有的**证据状态、版本、记录溯源**去做出 PhaBOX 没有的差异化。

**建议优先级**：P0 做 Analyze 四步向导（先接现有工具）、顶部按 JobID/实体检索 + 统一 Result 页、参数 schema 与 tooltip、真实示例输出页与输出格式文档；P1 做 `/statistics/`、下载中心卡片化、Citation 组件化、Help 四段重构；P2 做 Implementation 架构图、浮动 Help 助手（限定工具文档范围）、植物病毒版 `end_to_end` 串接链与本地/离线对齐。

---

## 1. 站点地图与逐页盘点

### 1.1 导航结构（固定 header + 可折叠 sidebar）

- **顶部 header（fixed-top）**：左 logo `/static/pic/phabox.png`，中间 `Search by JobID` 搜索框（`form method="POST" action="/search"`），侧栏折叠按钮。
- **侧栏 sidebar-nav**（自上而下）：
  - **Home**（可展开）：Introduction `/`、Tutorial `/tutorial`、Wiki `/wiki`、Implementation `/implement`
  - **Pipeline** `/phabox`
  - **Result** `/result-search`
  - **Statistics** `/statistics`
  - **Download** `/download`
  - **Citation** `/citation`
  - **Community**（可展开）：Discord（外链 `https://discord.gg/MuzS4A4Q84`）、WeChat `/wechat`
  - **About us** `/aboutus`
  - **Contact** `/contact`
- **顶部通栏提示**：每页顶部都有 `For large-scale data, you can also try the local version: https://github.com/KennthShang/PhaBOX`。
- **页脚**：`© Copyright City University of Hong Kong, 2022. All Rights Reserved` + cookie 横幅（localStorage 记忆 `cookieConsent.cityu`）。
- **内页面包屑**：`Home > Pipeline` / `Home > Statistics` 等（NiceAdmin 风格 `pagetitle` 区块）。
- **其他可达路由**：`/example`（直接返回 FASTA 示例文本，例 `>example_0` 序列）、`/search`（POST）、`/upload?tool=PhaBOX`（POST multipart）、`/chat`（POST JSON，PhaGPT）、`/local_download?file=<文件名>`（数据集下载）、`/wechat`（微信群二维码图）。

### 1.2 逐页职责与内容要点

| 路由 | 页面 | 内容要点 | 可借鉴点 |
|---|---|---|---|
| `/` | **Introduction** | ⌛️ News：「PhaBOX 升级 2.0，更快」；列出 2.0 组件（Generalized for all kinds of viruses / Virus identification / Taxonomy / Host / Lifestyle / Contamination & provirus / vOTU grouping / Marker-gene tree / Protein annotation / 数据库更新到 ICTV 2024）；🚀 Quick Start 指向 Tutorial 与 EXAMPLE；💻 Local version（GitHub）；📘 License（Academic Free License v3.0） | 首页只讲"是什么 + 新在哪 + 怎么开始 + 去哪拿代码"；News 用短列表；清晰区分网站版与本地版 |
| `/tutorial` | **Tutorial** | 一个完整小数据集走查：Prepare a submission → STEP 1 输入（下载 `example_contigs.fa`，390 条序列；可直接用 prodigal 预测蛋白加速）→ STEP 2 选程序（9 个 `--task` 的说明）→ STEP 3 参数（`--len`/`--reject`/`--aai`/`--share`/`--pcov`/`--ccov`/`--ccoverage` 的默认值、范围、含义）→ Ready to go（记下 Job ID；可选邮箱；排队与耗时说明，350MB≈30 分钟；队列 job ID 打码保护隐私；大数据建议本地版）→ Visualize and download（结果页四大可视化块；Contig Result 的 visualize 按钮查看蛋白注释；Download Results 栏；`uncertain_sequences_for_contamination_task.fa` 用于污染任务；低置信/非病毒预测不进入下游 taxonomy/host/lifestyle 任务） | 教程即"用户可以照着跑一遍"的完整脚本；给出耗时预期与降级/本地路径；明确**置信度门控**和不确定序列的去向 |
| `/wiki` | **Wiki（参数参考 + 输出格式）** | 两部分：**Parameter Options**（Table of Contents：General options、Special options、Virus identification、Taxonomy classification、Host prediction、Lifestyle Prediction、Protein Annotation、Contamination、vOTU grouping、Phylogenetic tree；每个参数写默认值/范围/解释；General 有 `--task` 九种取值、`--contigs`、`--proteins`、`--len`）；**Output Formats**（各任务输出目录树 + TSV 列名 + 示例行 + 下游用法：Cytoscape 导入、pygenomeviz 代码） | 参数文档与 Web 表单字段一一对应；输出格式文档化到"目录树 + 列名 + 示例行 + 导入教程"；高级参数显式标注 `(local version only)` 和耗时代价 |
| `/implement` | **Implementation** | 三大部分：数据收集与整理（蛋白簇数据库构建：Prodigal 基因预测 → all-vs-all DIAMOND BLASTP E<1e-3 → 蛋白相似网络 → MCL 聚类、去 <2 蛋白的簇）；特征编码（protein cluster sentences、protein cluster sharing network）；模型（PhaMer NLP Transformer、PhaGCN 半监督知识图谱 GCN、PhaTYP BERT 掩码语言模型+微调+100bp–10,000bp 片段增强、CHERRY 多模态图编码-解码链接预测+负采样、PhaVIP Vision Transformer + chaos game representation 蛋白图像分类）；**Webserver construction**：客户端 JS/CSS/jQuery/Bootstrap + BlasterJS/pViz/Plotly(R)；服务端 Flask + 队列系统 + 可调大小 Python 线程池 + 子线程异步执行 + SQLite 记录/更新任务信息与状态；前后端解耦、可扩展 | 把"方法学 + 系统架构"放在同一页并配图；清楚写出前后端解耦与队列/SQLite 设计；组件论文引用完整 |
| `/phabox` | **Pipeline（提交页）** | 4 个 STEP 卡片。STEP 1：`dna-text` 文本域 + `dna-file` 上传（≤200MB/文件，FASTA 格式带说明 tooltip，限制单文件）+ "Download the example file" + "Clear sequence"；勾选 `check_protein` 后展开可选蛋白文本域/上传。STEP 2：`program` 下拉 9 项（end_to_end 默认 / phamer / phagcn / phatyp / cherry / phavip / contamination / votu / tree），每项有 title 与切换时更新的描述块。STEP 3：参数区按 `displayConfigs` 表**动态显示当前程序相关参数**：len=3000、reject=10、aai=75、share=15、pcov=80、cov=50、cpident=90、ccov=90、mode ANI/AAI、ani-votu=95、tcov-votu=85、aai-votu/share-votu/pcov-votu、mpident=25、mcov=50、markers 五个 checkbox（terl/portal/endolysin/holin/head，默认 terl+portal）。STEP 4：`check_email` 开关展开邮箱；Submit 按钮。右下角悬浮 **PhaGPT** 聊天按钮（fixed 60px 圆钮）。 | 4 步卡片、进度感强；参数按任务动态显隐，避免让用户面对无关字段；标签含 default/range；示例文件、清空、可选蛋白、上传限制提示、提交按钮 spinner 禁用都是低成本高体验细节；悬浮帮助入口不占页面 |
| `/result-search` | **Result** | `Please enter your jobID to search for result` 表单；`Current jobs` 表格（#、job ID（部分打码）、Tool、Status） | 以 JobID 为中心的轻量取结果入口；公共队列做隐私打码；不要求登录 |
| `/statistics` | **Statistics** | 多张 PureCounter 数字卡：Total User、End to end、PhaMer、PhaGCN、PhaTYP、CHERRY、PhaVIP、Contamination、vOTU、Tree（当日显示：Total User 38,051；End to end 21,653；PhaGCN 5,454；PhaTYP 5,003；PhaMer 2,100；CHERRY 1,611；PhaVIP 1,144；Contamination 420；Tree 398；vOTU 268）；ApexCharts 7 天面积图（2026-12-11 ~ 2026-12-17，按 PhaBOX/PhaTYP/PhaGCN 等系列）；`Usage Reports (Top 3) / Past 7 days`；`Audience Geo Location Heatmap`（页面挂 mapmyvisitors 脚本） | 用"累计任务数 + 近 7 天曲线 + 地域热图"制造活跃度与可信度；数字按程序分列；注意其地理热图用第三方脚本，我们应改为自托管聚合或隐私说明 |
| `/download` | **Download** | Stand-alone Version（GitHub，本地版不生成可视化文件但保留 intermediate 输出）；Viral Dataset 各数据集卡（名称、说明、下载次数、对应论文 DOI）；Virus-host Database；Protein Annotation Database（PVPs/non-PVPs/non-PVP keywords/数据集按相似度）；Protein cluster database；Other useful resources（CRISPRs/tRNAs）；文件通过 `/local_download?file=...` 下载 | 数据集"卡片化"：每个条目有**描述 + 下载计数 + 来源论文/DOI + 明确文件类型**；训练/测试数据与数据库也开放下载以支撑可复现和引用；本地版说明清楚能力边界 |
| `/citation` | **Citation** | PhaBOX2（NAR 2026, `gkag382`）与 PhaBOX1（Bioinformatics Advances 2023, `vbad101`）分列 APA 格式；每个子程序论文单独列出（PhaMer/PhaGCN/CHERRY/PhaTYP）；Other citations 分"直接加载的方法"（Diamond、prodigal-gv、mafft、FastTree）与"受启发的方法"（vOTU、Contamination、Protein annotation 各自原始文献） | 引用页分层：主文 → 模块 → 第三方依赖/启发；方便用户按使用范围正确引用；也可反过来作为组件归属声明 |
| `/aboutus` | **About us** | 团队（Head of PhaBOX program Jiayu SHANG、Cheng PENG、Supervisor Yanni SUN）；社区加入（Discord、WeChat）；支持渠道（Contact 页、GitHub issues、GitHub discussions、email）并建议提问时提供**数据类型/大小、CPU 核数、内存、操作系统**；"Yanni's Group" 其他工具列表（VirStrain、RVHaplo、HaploDMF、PhaGenus、ViralM、VirBot、SegVir、RdRpBin、PLASMe、HOTSPOT、StrainScan、SourceID-NMF、RTTAP，每项带 Paper/Code 链接） | 团队页 + 支持模板（先问环境信息）；同组工具矩阵互相导流；GitHub issues/discussions 作为公开支持渠道 |
| `/contact` | **Contact** | 地址（Prof. Yanni SUN, Department of Electrical Engineering, City University of Hong Kong）、邮箱 `phage.cityu@gmail.com`、留言表单；页脚致谢支持单位 | 联系页写明单位/角色/邮箱/表单；对机构支持致谢 |
| `/wechat` | **WeChat** | 微信群二维码图片 `/static/pic/wechat.jpg` | 轻量社群入口独立成页，避免首页堆二维码 |
| `/example` | **Example** | 直接返回 `>example_0` 等 FASTA 示例序列纯文本 | 示例数据用固定 URL 可直接 wget/浏览器查看，教程里能引用 |

### 1.3 页面脚本里值得注意的实现细节

- 程序切换：`program-select` 的 `change` 事件做两件事——隐藏所有 `.program-desc` 再显示 `<value>-desc`；同时按 `displayConfigs`（`end_to_end` / `phamer` / `phagcn` / `phatyp` / `phavip` / `cherry` / `contamination` / `votu` / `tree` 各一套 block/none/flex 配置）逐行控制 `.rowlen`、`.rowreject`、`.rowaai`、`.rowshare`、`.rowpcov`、`.rowmincov`、`.rowpident`、`.rowcov`、`.rowdraw`、`.group-votu`、`.tree` 等的显示。
- 提交按钮点击后立即 `disabled=true` 并替换为 Bootstrap spinner `Loading...`，然后 `form.submit()`。
- 邮箱开关 `SwitchEmail` 控制 `input_email` 容器显隐；蛋白开关 `SwitchProtein` 同理。
- PhaGPT 聊天：悬浮圆钮 → 弹窗；输入 `maxlength=500` 带 `0 / 500` 计数；用户/机器人消息用 `marked.parse()` 渲染 markdown；`fetch('/chat', {method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify({message})})`，读取 `data.response`，异常显示 `Error: Could not connect to server.`；初始消息说明支持 **Program explanation / Parameter explanation**。
- 统计数字用 `data-purecounter-start/end/duration` 的 PureCounter 插件做滚动动画；图表用 ApexCharts；表格/样式依赖 Bootstrap、Bootstrap Icons、Boxicons、Remixicon、Quill、simple-datatables；结果是 NiceAdmin 风格 template + 自定义 `style.css`。
- 表单校验主要靠 HTML 属性（`type=file`、`type=email`、`maxlength`），未见复杂客户端校验；输入是 multipart POST，无前端 API JSON 层。

---

## 2. 流程（用户旅程）拆解

### 2.1 PhaBOX 端到端用户旅程

```
访问 /（Introduction）
  ├─ 看 News / Quick Start / Local version
  ├─ 点 Tutorial（/tutorial）照着 example_contigs.fa 走一遍
  └─ 点 Pipeline（/phabox）或 "START ANALYSIS"
        STEP 1  粘贴 FASTA 或上传文件（≤200MB；可选上传蛋白 FASTA）
                [Download the example file] [Clear sequence]
        STEP 2  选择程序（默认 end_to_end；9 选 1）
                选择后显示该程序的一句话描述
        STEP 3  参数区仅显示与该程序相关的字段
                标签 = 名称 + default/range + ⓘ 提示；高级参数有警告/耗时说明
        STEP 4  提交（可选填邮箱接收通知）
                按钮 spinner → POST /upload?tool=PhaBOX
        跳转 Result 页
                → 显示 job ID + 进度条
                → Current jobs 表格（打码 JobID / Tool / Status）
                → 任务 pending 时说明排队原因
        完成后：
          - 通过顶部 "Search by JobID" 或 /result-search 找回
          - 点击 visualize：
              end_to_end 四个可视化块：
                Virus identification / Lifestyle prediction / Taxonomy classification / Host prediction
              Contig Result 里的 visualize → 该序列蛋白注释（可点蛋白看详情）
          - Download Results 栏下载全部结果
          - 输出格式见 Wiki → Output Formats（目录树 / 列名 / 示例行）
        end_to_end 串联逻辑：
          - 非病毒或低置信度预测不进入后续 taxonomy / host / lifestyle
          - 不确定序列导出为 uncertain_sequences_for_contamination_task.fa，供单独跑 contamination 任务做质控
```

### 2.2 值得抄的流程设计点

| 设计点 | PhaBOX 做法 | 为什么有效 | PVDB 可落地方式 |
|---|---|---|---|
| 任务参数自解释 | 标签内嵌 `default` 与 `range`，另配帮助图标；Wiki 表格同源 | 用户不翻文档也敢改参数；减少误用 | 建 `analysis_tools.json` schema（type/range/default/help/advanced/耗时提示），Web 表单、Wiki 表、API 文档、CLI help 全从一份 schema 生成 |
| 程序选择即过滤参数 | `displayConfigs` 按程序显隐整行 | 避免 9 个程序的 20+ 参数混在一起 | 在 Analyze 页把"输入类型/任务"作为一级选择；参数面板由 schema 条件渲染；高级参数折叠进"Advanced"并警告 |
| 置信度门控与不确定输出 | 低置信/非病毒不进入下游；不确定序列单独导出供 contamination 任务 | 防止错误传播；给出下一步动作而不是静默丢弃 | 我们的串联流程也应显式输出 `uncertain/` 文件与原因码，并在结果页用证据/置信状态标签区分（正好呼应 PVDB 的 evidence 定位） |
| 队列透明 + 隐私 | 结果页显示当前任务队列，但 JobID 部分打码；用户凭完整 ID 取结果 | 降低"卡住了"焦虑，又避免他人凭 ID 偷看结果 | Task Center / Result 页展示匿名化队列（工具、状态、排队数/耗时），自己的 job 用完整 ID / 可分享链接查看；无需登录即可取结果 |
| 耗时预期与本地降级 | 教程写"350MB ≈ 30 分钟"；顶部常驻本地版提示 | 管理预期，降低客服量 | 每个工具标注示例数据规模与典型耗时；顶部/工具页给"大数据/敏感数据请用本地/WASM 工具或 API"提示，链接到 `/tools/wasm-consensus/`、`/help/api.html` 等 |
| 邮箱通知 | 可选开关，展开邮箱输入框 | 长任务不用守着页面 | Task Center 调度器加可选 email 回调（注意隐私与频率限制）；或至少"结果链接可收藏/分享" |
| 示例输出页 | Home/教程都链接 EXAMPLE；结果支持 visualize + Download Results | 新用户能在提交前看到产出长什么样 | 每个分析工具页固定放"查看示例结果 / 示例数据"按钮；建 `/examples/` 集合页（真实运行产物 + 结果解读 + 下载） |
| 结果可视化块 | end_to_end 一屏四块摘要 + Contig 级蛋白注释下钻 | 摘要先给结论，细节可下钻 | Analyze 结果页按"识别/分类/注释/关联/证据"卡片摘要；点击行/序列下钻到 Explorer/实体页/蛋白轨道等已有页面 |
| 本地版与网络版能力边界 | Download 页明确：本地版不生成可视化文件，但保留中间文件和网络文件 | 不夸大本地版体验 | 若提供本地/容器/CLI，明确哪些产出（可视化、交互）仅在 Web，哪些可离线复现 |

---

## 3. 框架与架构拆解

### 3.1 技术栈与运行架构（据 Implementation 页 + 页面源码）

```
客户端（浏览器）
  HTML 模板（Flask/Jinja 服务端渲染）
  CSS：Bootstrap + Bootstrap Icons + Boxicons + Remixicon + Quill + simple-datatables + style.css
  JS ：jQuery + Bootstrap bundle + marked.js + PureCounter + ApexCharts + 自定义内联脚本
  可视化：BlasterJS（序列比对）、pViz（蛋白序列查看器）、Plotly in R（拓扑图）
        │  multipart POST /upload?tool=PhaBOX；POST /search；JSON POST /chat
        ▼
服务端（Flask）
  表单处理 / 用户输入落地
  任务入队：queueing system + Python 线程池（大小可配）
  子线程异步执行预测任务
  SQLite：保存并更新 job 信息与状态
  结果文件 + 可视化中间产物（供前端与下载）
        │
        ▼
PhaBOX2 本地包（GitHub）
  phamer | phagcn | phatyp | cherry | phavip | contamination | votu | tree
  依赖：prodigal-gv、DIAMOND BLASTP、MCL、MAFFT、FastTree、同源/CRISPR/tRNA 库
  数据库：ICTV 2024 更新（v2.2 对 NCBI Taxonomy 更新）
  交付：Bioconda 生成的 Docker 容器（Quay）；数据库 `phabox_db_v2_2.zip`
```

要点：
- **前后端解耦**：客户端只负责提交与展示，服务端处理耗时任务；Implementation 原话是"decoupling the client web interface that requires prompt response speed and the server backend that handles time-consuming jobs"。
- **异步队列 + 小状态库**：线程池 + 子线程执行 + SQLite 状态；项目描述称架构"可扩展以增加新的计算设施"。
- **单一工具多任务模式**：同一提交页通过 `--task` 切换 9 个程序；`end_to_end` 默认把 phamer/phagcn/phatyp/cherry/phavip 一次跑完（注意 Wiki special options 写 end_to_end 会一起跑 phavip；教程描述为四个程序 + 注释）。
- **本地版与 Web 共用一套程序**：本地 CLI 参数与网页字段同名同语义（`--len`、`--reject`、`--aai`、`--share`、`--pcov`、`--cov`、`--cpident`、`--ccov`、`--mode`、`--ani`、`--tcov`、`--marker`、`--mcov`、`--mpident`、`--msa`、`--tree` 等），只有 `--draw/--blast/--sensitive/--msa/--tree` 等标注 local only。
- **输出结构约定**：所有结果落在 `final_prediction/`；每个任务有 `*_prediction.tsv` + `*_supplementary/`（`all_predicted_contigs.fa`、`all_predicted_protein.fa`、`alignment_results.tab`、`gene_annotation.tsv`、`*_network_edges.tsv`、`*_network_nodes.tsv` 等）；`end_to_end` 额外生成 `final_prediction_summary.tsv`。
- **可视化资产**：网络 edges/nodes 可直接进 Cytoscape；结果与中间比对可供 BlasterJS 展示；蛋白注释结果可由 pViz 查看；预测 TSV 列名稳定（Accession/Length/Pred/Proportion/PhaMerScore/PhaMerConfidence、Lineage/PhaGCNScore/Genus/GenusCluster、Host/CHERRYScore/Method、TYPE/PhaTYPScore 等）。
- **依赖与致谢**：Diamond、prodigal-gv、mafft、FastTree 直接调用；vOTU 聚类参考 Nayfach 2021、污染检测参考 CheckV 2021 / PHASTER 2016、蛋白注释参考 CAT/BAT 2019。

### 3.2 PhaBOX 的算法/数据资产（可作为内容参考）

- **蛋白簇数据库**：Prodigal 预测 ORF → 全对全 DIAMOND BLASTP（E<1e-3）→ 蛋白相似网络 → MCL 聚类 → 去除 <2 蛋白簇；特征为"蛋白簇句子"与"共享网络"。
- **子程序**：PhaMer（Transformer 识别病毒 contig）、PhaGCN（半监督 GCN 分类到属及 lineage）、PhaTYP（BERT  lifestyles：virulent/temperate）、CHERRY（多模态图 + 链接预测预测宿主 taxon，CRISPR/序列相似/蛋白组织/k-mer）、PhaVIP（Vision Transformer 对蛋白做 PVP/non-PVP 与多类注释：major capsid、major tail、portal 等）、Contamination/provirus、vOTU（ANI 或 AAI 聚类）、Marker 基因树（terl/portal/head/holin/endolysin，MAFFT + FastTree）。
- **可复现数据下载**：RefVirus.csv、ALLVirusGenome.fasta、lifestyle_annotation.xlsx、RefVirus_host.csv、VHM_PAIR_TAX.xls、pvp.fa、non_pvp.fa、non_pvp_keywords.txt、dataset_by_similarity.zip、ALLVirusGene.csv、ALLVirusGene.faa、marker_stats.tsv、proteins_cluster.csv、CRISPRs.fa.zip、tRNAs.fa.zip，并逐项列出下载次数与论文 DOI。
- **免责/边界声明**：Wiki 对高级参数提醒"make sure you understand 100% what they are"；教程说明低置信度不进入下游；本地版不生成可视化文件。

---

## 4. 布局与 UI 模式拆解

### 4.1 版式骨架（NiceAdmin 风格）

```
┌────────────────────────── fixed-top header ──────────────────────────┐
│ [logo]                    [ Search by JobID 🔍 ]           [☰]       │
├───────────────┬──────────────────────────────────────────────────────┤
│ sidebar       │  pagetitle: <h1>Pipeline</h1>                        │
│ (collapsible) │  breadcrumb: Home > Pipeline                         │
│               │  ┌─ card ─────────────────────────────────────────┐  │
│ Home ▾        │  │ STEP 1 - Enter your input sequences            │  │
│  Introduction │  │  textarea / file input / example / clear        │  │
│  Tutorial     │  └────────────────────────────────────────────────┘  │
│  Wiki         │  ┌─ card ─────────────────────────────────────────┐  │
│  Implementation│ │ STEP 2 - Select your program  [dropdown]        │  │
│ Pipeline      │  └────────────────────────────────────────────────┘  │
│ Result        │  ┌─ card ─────────────────────────────────────────┐  │
│ Statistics    │  │ STEP 3 - Set your parameters                   │  │
│ Download      │  │  row: col-4 label+ⓘ | col-11 input             │  │
│ Citation      │  └────────────────────────────────────────────────┘  │
│ Community ▾   │  ┌─ card ─────────────────────────────────────────┐  │
│  Discord      │  │ STEP 4 - Submit your job                      │  │
│  WeChat       │  │  email toggle + Submit                         │  │
│ About us      │  └────────────────────────────────────────────────┘  │
│ Contact       │                                                      │
│               │  [🤖 PhaGPT floating button bottom-right]           │
└───────────────┴──────────────────────────────────────────────────────┘
footer: © CityU 2022 · cookie banner
top banner: "For large-scale data, you can also try the local version: github.com/KennthShang/PhaBOX"
```

### 4.2 布局/交互模式清单（可直接做成 PVDB 组件）

| 模式 | 具体做法 | PVDB 现状/可借用点 |
|---|---|---|
| 两级信息架构 | 8 个一级导航；Home 内再分 Introduction/Tutorial/Wiki/Implementation | 我们首页 8 大组 45+ 卡片信息密度高；可保留门户，但为分析工具提供统一侧栏运维壳 + 顶部一级任务入口（Analyze / Data / Tools / Docs / Submit / About） |
| 面包屑 + 页标题 | 每页 `Home > X` + `<h1>` | 工具/帮助页统一面包屑，便于用户定位与帮助回链 |
| 顶部全局搜索框 | 固定 header 中常驻，按 JobID 搜索 | 我们的顶栏可做统一搜索：JobID / PVDB ID / 物种 / accession 分流；并支持 `?jobID=` 深链 |
| 分步卡片表单 | 每步独立 `.card`，标题 STEP 1-4；字段行 `col-4` 标签 + `col-11` 输入 | 分析入口改造成向导组件；支持"上一步/下一步"、局部校验 |
| 动态参数显隐 | `displayConfigs`：程序→每行 block/none | 由工具 schema 的 `programs` 字段生成；不要手写 9×N 映射表 |
| 参数标签内嵌帮助 | 标签含 `default`、`range`，另配 ⓘ 弹层 | 统一参数组件 `<ParamField/>`-style 静态 JS：label + default + range + help popover |
| 选择程序即换说明 | 每个程序一个 `*-desc` div，切换只显示当前 | schema 里的 `description` 字段直接驱动，避免 DOM 复制 |
| 示例数据一键加载 | "Download the example file" 链接 + 教程 wget 命令 | 每个工具提供 `/examples/<tool>/input.fasta`；按钮「加载示例」直接填入文本框，减少摩擦 |
| 清空/重置 | Clear sequence / 恢复默认参数（后者 PhaBOX 未做，可加分） | 输入清空 + "恢复默认参数" |
| 可选输入折叠 | 开关勾选后才显示蛋白输入/邮箱输入 | 高级选项用 toggle 折叠，默认隐藏 |
| 上传限制友好提示 | "limit 200MB per file · FASTA" + tooltip 解释 FASTA 格式 | 所有上传处写明大小上限/格式/隐私（WASM 工具强调"数据不上传"） |
| 提交状态反馈 | 点击后按钮 disabled + spinner `Loading...` | 统一按钮 loading 组件，防重复提交 |
| 结果页摘要块 | end_to_end 四个可视化块 + Contig 级下钻 | 结果页做"摘要卡片 + 可展开表格 + 下钻链接（Explorer/实体页/证据页）" |
| 队列与进度 | 进度条 + Current jobs 表（打码 ID）+ pending 文案 | Task Center 对外公开"匿名队列视图"；提交后自动跳转结果页并显示 jobID |
| 常驻本地版横幅 | 每页顶部提示大文件/本地版 | 我们顶部细条可提示「大数据/敏感数据请用本地 WASM 工具或 API」并链到 `/help/api.html`、`/tools/wasm-consensus/` |
| 统计仪表盘 | PureCounter 数字卡 + ApexCharts 面积图 + 地域热图 | `/statistics/` 用自托管聚合（nginx 日志 + 任务库），分为「数据规模（Numbers Ledger）」与「服务使用（任务/用户）」两层，避免第三方追踪脚本 |
| 数据下载卡 | 区块标题 + 说明 + 每项 `[名称]` 链接 + 下载次数 + 论文 DOI | 下载中心改为数据集卡片：版本/日期/格式/大小/许可/引用/校验和/下载量 |
| 引用页分层 | 主文 APA + 各组件论文 + 直接加载/受启发工具 | Citation 页增加 BibTeX 复制、按模块引用、第三方致谢、数据版本引用说明 |
| 团队/社区/支持 | About us 团队、Discord/WeChat、支持时提供环境信息；Contact 表单 | 增加支持模板（问题类型 + 记录 ID + 数据规模 + 环境）；GitHub Issues 入口；群二维码独立页 |
| 悬浮聊天助手 | PhaGPT 圆钮 + 弹窗 + markdown + 500 字 + 仅支持程序/参数解释 | 在工具页提供"本页帮助助手"（仅检索该工具文档/参数/输出格式，回链帮助页；与全站 `/knowledge/` 分开，避免越权承诺） |

### 4.3 视觉与响应式细节

- 侧栏可折叠（`toggle-sidebar-btn`），移动端收起；卡片采用 Bootstrap grid（`col-xl-10`、`col-sm-12`、`col-4`/`col-11`）。
- 参数行用 4/11 栅格形成"窄标签 + 宽输入"，视觉对齐；输入统一 `form-control`。
- 按钮主色 `#4154f1`、图标色 `#2eca6a`、强调 `#ff771d`；聊天按钮 `#487DB2`。
- 表单控件默认值直接写到 `value`，减少 placeholder 丢失。
- 页面存在冗余（如多套图标库、cookie 横幅脚本每页重复），我们不必照搬。

---

## 5. PhaBOX 模块与 PVDB 现有能力的对应关系

> 目的：看清"哪些可以直接映射为分析入口/工作流"，避免把 PhaBOX 的 phage-only 概念硬套到植物病毒。

| PhaBOX 程序/内容 | 功能 | PVDB 对应资产（据 README / docs/README） | 可借鉴动作 |
|---|---|---|---|
| **PhaMer** | 病毒 contig 识别 | `/metabuli/`（contig 分类 8 级）、`/taxablast/`、`/serratus/`、SRA 监测 | 在 Analyze 向导的"识别"任务下聚合入口，输出统一表格（ID、长度、判定、置信、方法） |
| **PhaGCN** | 分类学分类（lineage/genus） | `/taxa/`、`/explorer/`、ICTV MSL41 分类树、`/tools/sdt/` | 分类结果卡展示 lineage 级路径 + 置信；与实体页互链 |
| **PhaTYP** | 噬菌体生活方式 | 植物病毒无 lytic/lysogenic 同义；可映射为**传播方式/生活史特征**（媒介持久性、种传等，`/relations/`、寄主-媒介库） | 不硬抄；改为植物病毒语境字段（传播途径、媒介、寄主范围）并标注数据来源/证据状态 |
| **CHERRY** | 宿主预测 | `/relations/`（病毒-宿主-媒介三维）、`/hosts/`（寄主树）、`/vector/` | 结果中的"宿主/媒介"卡片显示关联证据与来源；明确区分预测 vs 数据库记录（可结合证据库置信/复核状态） |
| **PhaVIP** | 蛋白注释（PVP/non-PVP、多类） | `/orfann/`、`/reference/protein/`、结构页、基因组地图 `/genome_maps/` | 蛋白注释卡 + 基因组轨道下钻；补"方法/数据库版本"列 |
| **Contamination** | 污染/前噬菌体检测 | 无直接同名模块；`/eve/`（植物内源病毒元件 EVE）是相关概念 | 可在植物病毒 contig 工作流加"质控/嵌合/污染"步骤；与 EVE 层语义区分清楚 |
| **vOTU grouping** | ANI/AAI 聚簇 | `/tools/sdt/`（两两 identity、阈值聚类、UPGMA 树）、`/tools/phylo/` | 做"批量序列 → 聚类 + 代表序列 + 分组表"的批量模式；输出 edges/nodes 供可视化 |
| **Tree** | Marker 基因树 | `/tools/phylo/`（MUSCLE wasm + NJ）、`/tools/evolution/`（MAFFT+FastTree+TreeTime）、`/phylo/` | 在向导里把"建树"作为可选后续步骤；展示 marker/基因覆盖统计与建树参数 |
| **Protein cluster DB / 特征** | 蛋白簇 + 网络 | `/reference/protein/`、protein annotation 模块、`/structures3d/` | 输出格式文档中给"簇/网络文件 + Cytoscape 导入步骤"式下游指导 |
| **PhaGPT** | 悬浮聊天助手 | `/knowledge/`（RAG 60K+ 论文 + DPV + viroidDB，DeepSeek V4 Pro）、`6.knowledge_rag`、证据库 | 做"工具页上下文帮助"：只检索本页文档/参数/输出格式并给帮助页链接；保留证据/来源展示，不夸大模型能力 |
| **Tutorial/Wiki/Implementation** | 文档体系 | `/help/`（含 tutorial-zh、api、examples 等）、`/methods.html`、`PVDP_Methods_*.md`、`docs/coverage/`、`/numbers.html` | 重构 Help 为四段：Tutorial / Parameter Wiki / Output Formats / Implementation；双语文档保持优势 |
| **Statistics** | 使用统计 | `/numbers.html`（Numbers Ledger）、coverage audit、compare | 新增 `/statistics/`：数据规模 + 任务量 + 近 7 天 + 地域（聚合匿名）；清晰区分口径 |
| **Download** | 数据/数据库下载 | `/download.html`、`docs/downloads/`、`/reference/` 下载、`/api/v1` | 卡片化 + 版本/许可/引用/校验和/下载计数；区分训练/基准数据集与参考库 |
| **Citation** | 引用 | `/citation.html`、`/license.html` | 主文 + 模块 + 第三方依赖 + 数据版本；提供 BibTeX/RIS |
| **About/Contact/Community** | 团队、社群、支持 | 首页页脚邮箱 `implad@implad.ac.cn`、GitHub 链接 | 增加团队页/支持模板/GitHub Issues/社群入口 |

---

## 6. 推荐落地方案（按优先级）

### P0：先把"任务外壳"做出来

#### P0-1 统一「Analyze / 分析工作台」四步向导页（`/analyze/`）

定位：不替代现有各工具页面，而是给植物病毒用户一个 PhaBOX 式清晰入口，底层调用我们已有模块与 API。

```
┌ 顶部全局栏：logo | [搜索 JobID / PVDB ID / 物种 / accession] | EN/中文 ┐
├ 面包屑：Home > Analyze                                            ┤
│ 顶部细条：大数据或敏感数据？使用本地 WASM 工具或 API → [了解]     │
│                                                                    │
│ ┌ STEP 1 · 输入序列 ───────────────────────────────────────────┐  │
│ │ [textarea FASTA]  或  [上传文件 ≤200MB · FASTA]              │  │
│ │ [下载示例文件] [加载示例到输入框] [清空]                     │  │
│ │ ☐ 已有蛋白序列（可选）→ 展开 [textarea/上传]                  │  │
│ └──────────────────────────────────────────────────────────────┘  │
│ ┌ STEP 2 · 选择任务/流程 ──────────────────────────────────────┐  │
│ │ ○ 全流程（推荐）  ○ 识别  ○ 分类  ○ 注释  ○ 聚类  ○ 建树   │  │
│ │ 右侧显示当前选择说明 + 预计耗时（示例规模）                 │  │
│ └──────────────────────────────────────────────────────────────┘  │
│ ┌ STEP 3 · 设置参数 ───────────────────────────────────────────┐  │
│ │ 仅显示当前任务相关参数；每行 label + ⓘ(default/range/help)   │  │
│ │ [高级参数 ▸]（默认折叠，展开带"改动前请理解含义"提示）        │  │
│ │ [恢复默认参数]                                               │  │
│ └──────────────────────────────────────────────────────────────┘  │
│ ┌ STEP 4 · 提交任务 ───────────────────────────────────────────┐  │
│ │ ☐ 任务完成后邮件通知 → [email]    [提交任务]（spinner 防重）  │  │
│ └──────────────────────────────────────────────────────────────┘  │
│ ▸ 当前队列（匿名）：# | JobID(打码) | 工具 | 状态 | 已等待      │
└────────────────────────────────────────────────────────────────────┘
```

落地要点（建议文件/位置，按仓库现状归类，具体命名可调整）：
- 新静态页 `docs/analyze/index.html` + `docs/analyze/app.js`（复用 `docs/i18n.js` 与现有样式），或接入现有门户样式。
- **工具注册表单一事实源**：`docs/data/analysis_tools.json`（或 `docs/assets/tool_schema.json`），每条工具定义：`id`、名称(zh/en)、描述、输入类型、可接的后端 API、参数列表、程序/模式矩阵、默认值/范围/帮助、`advanced`、预计耗时、示例输入 URL、示例输出 URL、帮助文档锚点、相关实体/模块链接。
- 向导根据 schema 渲染：STEP 2 选择驱动 STEP 3 参数显隐；同一 schema 同时生成 Wiki 参数表和 API 文档（见 P0-3）。
- 前端提交适配现有后端：先接已有 REST/fetch 接口（`19.api_gateway` / 各模块），对仅支持 multipart 表单的旧工具可用薄适配层/网关转发；不要先重写后端。
- 全流程模式先做成**编排层**：按顺序调用识别→分类→注释→关联等已有任务，聚合 `summary.tsv`，每步进度独立显示；低置信结果不进入下游、单独落 `uncertain/` 并给原因码（借 PhaBOX 的置信门控思想）。
- STEP 1 的"加载示例"用 fetch 本地示例 FASTA 并填入 textarea，减少用户找文件的成本。

#### P0-2 全局 JobID 检索 + 统一 Result 页

- 顶部搜索框支持 `jobID`（若命中任务直接跳结果页），并保留实体/物种/accession 搜索入口（可沿用现有全局检索）。
- 新/改结果页（可挂在 `/task-center/` 下或独立 `/result/?jobID=...`）：
  - 提交后自动跳转：显示 JobID、工具、进度条、排队位置、预计等待、参数摘要（可展开）、输入摘要（hash + 条数/长度）。
  - 完成后：结果摘要卡（按任务）、可视化下钻（重定向/嵌入 Explorer、实体页、蛋白轨道、进化树、SDT 等）、`下载全部结果（zip）`、`输出格式说明`链接、`引用本结果所用版本`信息。
  - 对外匿名队列：JobID 部分打码（如首尾保留）、只展示工具/状态/等待时间；`?jobID=` 可分享/收藏。
- 统一任务元数据 schema（跨 metabuli / primers / evolution / vgv / 新 Analyze）：`job_id, tool, tool_version, db_version, status, progress, params, input_sha256, created_at, finished_at, email(optional), result_manifest`。存储可沿用现有各服务/集中登记表；API 输出一致。
- 若已有 `/task-center/` 与 `19.api_gateway`，优先把新字段/端点挂进去，不另起炉灶。

#### P0-3 参数单一事实源（schema 驱动）与 Help 参数 wiki

- 用一份 JSON/YAML 工具 schema 生成：
  1. Analyze 向导的参数控件（含 default/range/help/advanced/耗时提示）；
  2. Help 的 **Parameter Wiki** 表（General + 分工具，与网页字段同源，杜绝两处漂移）；
  3. API 文档/CLI help 的参数说明（若模块有 CLI、Docker 或本地脚本）；
  4. 输出格式文档里的参数默认值引用。
- 校验：type/range/required、错误信息中文化；"恢复默认"按钮。
- 高级参数提示：明确写出影响（例如"更敏感但更慢""改变阈值会降低/提高召回"），借 PhaBOX "改动前请理解其含义"的谨慎风格。

#### P0-4 真实示例输出页 + Output Formats 文档

- 新建 `/examples/`（或 `docs/examples/index.html`）：选 1–2 个代表性真实运行（例如一条植物病毒序列依次跑识别/分类/注释/SDT/建树），展示：
  - 输入示例下载（固定 URL，可直接 `curl/wget`）；
  - 结果摘要页截图/嵌入 + 各结果的字段解释；
  - 完整结果包 zip 下载；
  - "用这些结果复现图表/导入下游"的小教程：Cytoscape 导入 edges/nodes、pygenomeviz/iTOL 建图、R/Python 读取 TSV 的代码片段（学 PhaBOX Wiki 的输出格式章）。
- 每个分析工具页固定放按钮：`示例输入` / `示例输出` / `输出格式说明`。
- 输出格式文档结构建议（每种任务）：
  ```
  final_outputs/
  ├── summary.tsv                # 每序列一行，列：...
  ├── <task>_prediction.tsv      # 列：ID, Length, Predicted, Score, Confidence...
  ├── supplementary/
  │   ├── all_contigs.fa
  │   ├── predicted_proteins.faa
  │   ├── alignment_results.tab
  │   ├── gene_annotation.tsv
  │   └── network_edges.tsv / network_nodes.tsv
  └── manifest.json              # 工具版本、数据库版本、参数、校验和、生成时间
  ```
  并在文档中给出每列含义与示例行（PhaBOX Wiki 的做法非常值得照搬）。

### P1：站务与体验补强

#### P1-1 `/statistics/` 使用统计页

- 两个分区，口径分开：
  - **数据规模**：直接引用 Numbers Ledger 口径（与 `/numbers.html` 一致，避免冲突），只做摘要卡+链接。
  - **服务使用**：累计提交任务数（按工具分列）、近 7 天提交曲线（按工具系列）、完成率/平均耗时（可选）、匿名地域聚合。
- 实现：从任务库定时聚合生成静态 JSON（cron 导出到 `docs/data/usage_stats.json`），页面用轻量图表库渲染，避免每个请求打 DB；**不用第三方地图追踪脚本**（PhaBOX 用 mapmyvisitors；我们可用 IP 粗粒度国家聚合，或直接省略地理图改为"覆盖国家/用户数"，并在隐私页说明）。
- 数字卡加"截至日期"，避免误解为实时。

#### P1-2 下载中心卡片化（`docs/download.html` / `docs/downloads/`）

- 每张数据集卡字段：名称(中/英)、一句话描述、类别（参考序列 / 参考蛋白 / 结构 / 宿主-媒介 / 检疫 / 基准测试集 / 预计算中间产物）、版本或日期、格式与大小、条数（与数据版本一致）、许可、引用（论文/DOI）、下载按钮、SHA-256（可选小字）、下载计数（静态/定时统计）。
- 分类导航 + 顶部"数据版本 / 最近更新"摘要；训练/基准数据单列（参考 PhaBOX 把训练测试数据、蛋白簇库单独开放且给论文）。
- 与 `/reference/` 的下载页/提交页保持链接一致。

#### P1-3 Citation 页组件化（`docs/citation.html`）

- 三层结构：
  1. **主文**（当前 PVDB 稿件/预印本/正式引用，按期刊格式 + BibTeX/RIS 复制按钮）；
  2. **按模块引用**（哪些数据/工具来自哪些论文或数据库——可引用现有 README 的模块来源与致谢）；
  3. **第三方工具/数据致谢**（MUSCLE? MAFFT? FastTree? WASM 项目 ViralWasm-Consensus、Archaeopteryx.js、WALRUS/HyPhy、DeepSeek 等，以及数据源 NCBI/ICTV/KEGG/WUR/EPPO/DPV 等）。
- 明确 "若使用了 X 模块，建议同时引用 Y"；对数据版本给"引用时请注明数据版本/访问日期"。

#### P1-4 Help 体系重构（Tutorial / Parameter Wiki / Output Formats / Implementation）

- 在现有 `/help/`（index、tutorial-zh、api、examples 等）基础上加四个清晰入口（可保留原页面不搬家，用顶部 tab/目录）：
  - **Tutorial / Quick Start**：一个 5–10 分钟走查，每步带实际按钮名、示例文件下载、期望看到的输出与耗时；英/中双语。参考 PhaBOX 教程结构：Prepare → Step 1..4 → Ready to go → Visualize & download。
  - **Parameter Wiki**：自动从 schema 生成，与表单同源。
  - **Output Formats**：每个任务目录树 + 列名 + 示例行 + 下游导入指南。
  - **Implementation**：方法学（已有 methods 页）+ 系统架构图（见 P2-1）。
- 工具页右上/标题下方加"帮助"链接，锚点直达本工具参数表与输出格式（避免 PhaBOX 帮助与工具页分离的问题）。
- 首页/Introduction 区补：News 短列表（最近更新/数据版本更新/新工具上线）、Quick Start 三按钮（看教程 / 提交任务 / 示例输出）——参考 PhaBOX `/`。

### P2：平台级增强

#### P2-1 Implementation / 架构页（`docs/implementation.html` 或并入 `/methods.html`）

- 一页两栏/两段：
  1. **数据流水线（已有，抽取摘要 + 图）**：A–G 阶段、17 分类器、参考库构建、覆盖审计、证据状态；链接到 TECHNICAL_REPORT / PVDP_Methods / 数据版本。
  2. **Web 服务架构图**：浏览器 → nginx（静态 docs + 路由/反代）→ API Gateway（`19.api_gateway`）→ 任务队列/线程池/worker → SQLite/任务状态库 + 结果存储 → 各 Flask/FastAPI/Dash 模块；标注 WASM 本地执行路径（数据不上传）与离线任务。说明异步解耦与可扩展性（学 PhaBOX 的表述方式但有自己真实图）。
- 附模块表：模块名、输入、输出、依赖、论文/版本。

#### P2-2 工具页上下文 Help 助手（轻量，范围受控）

- 学 PhaGPT 悬浮按钮：右下角 fixed 圆钮，弹窗 450×500 左右、输入 500 字上限带计数、`marked`/安全 markdown 渲染、初始欢迎语写明能力范围（"本页工具的程序说明/参数解释/输出格式/示例"）。
- 后端：只检索该工具的 schema + Help 文档/FAQ 片段（可走 `6.knowledge_rag` 但用工具文档为过滤语料），回答带帮助页/参数锚点链接；明确是文档助手，不输出分析结论；保持 PVDB 的证据/来源风格。
- 与全站 `/knowledge/` 区分入口；中英文跟随页面语言。

#### P2-3 植物病毒版 `end_to_end` 一站式分析链（战略级）

借 PhaBOX "一次提交串起多个子程序 + 四个可视化块 + 不确定文件" 的形态，做出**植物病毒自己的全流程**，这是最有差异化也最像 NAR web server 主张的功能：

1. 输入：用户上传的植物病毒 contig/序列（FASTA）或 accession 列表；
2. 自动串接：
   - 质控/污染/嵌合检查（可先做轻量版：长度/ORF/宿主直系同源/核糖体污染标志；对应 PhaBOX contamination 的角色）；
   - 鉴定与分类（taxablast/metabuli/参考面板 → ICTV 分类路径 + 置信度）；
   - 注释与基因组地图（orfann → 蛋白功能/结构域/基因组图）；
   - 宿主/媒介与传播关联（relations/vector/hosts：数据库记录 + 证据来源，明确"数据库记录"与"计算预测"区分）；
   - 症状与图片（diseases/photos 匹配）；
   - 检疫/法规与疫情（regulatory/alerts/country，标明辖区与版本）；
   - 检测与分型（primers 设计/匹配、SDT 同一性、系统发育树）；
   - 文献与证据（literature/knowledge/evidence 来源链接，附证据状态）。
3. 输出：`summary.tsv`（每序列一行：ID/长度/分类/宿主/媒介/症状/检疫状态/最相近参考/置信/证据链接）+ 分块可视化（识别分类、注释轨道、宿主-媒介网络、检测/进化）+ `uncertain/` 单独落盘（低置信原因码，引导下一步工具）+ 完整结果包 + 自动版本 manifest。
4. 关键区别（写进 Methods/About，防止被审稿人问"和 PhaBOX 有何不同"）：**数据库记录、计算结果、文献证据三者分开标注**；每条结论带来源与版本；PhaBOX 是 phage contig 分类流水线，我们的是植物病毒"序列 → 知识 → 诊断/法规 → 证据"的可追溯审阅流水线。

#### P2-4 本地/离线与 API 对齐

- 若已有 WASM 工具（consensus、SDT、phylo、walrus）与 API gateway：在 Analyze 页每个工具旁标注「浏览器本地运行」或「服务器运行」；顶部横幅链接"大文件/敏感数据：本地工具或 API"。
- 若后续提供 CLI/容器批量模式：与 Web 使用同一 schema 参数名，文档给出"Web 侧参数 ↔ CLI 参数"对应表；说明离线模式不生成哪些交互可视化、保留哪些中间产物（学 PhaBOX Download 页的诚实边界）。
- `/help/api.html` 与 `/api/v1` 文档补充 job 生命周期示例（提交→轮询→下载），并列出 curl/Python 代码片段（参考 PhaBOX 教程的 wget 可复现风格）。

---

## 7. 可直接复用的交互/文案细节清单（Checklist）

### 7.1 UI 组件 checklist

- [ ] 顶部固定 header + 左 logo + 中/右全局搜索（JobID/实体/物种）+ 语言切换（保留 i18n）。
- [ ] 工具页统一面包屑 + `<h1>` 页标题 + 右侧"帮助/参数/示例输出"三链接。
- [ ] 四步卡片向导（STEP 1 输入 / STEP 2 任务 / STEP 3 参数 / STEP 4 提交）。
- [ ] FASTA 文本框 + 文件上传并列，上传提示"≤200MB · FASTA / 文本，格式说明 ⓘ"。
- [ ] 「加载示例」按钮（填示例 FASTA 到输入框）+「下载示例文件」+「清空」。
- [ ] 可选输入切换（如已有蛋白序列、邮箱）默认折叠。
- [ ] 程序/任务下拉或卡片：选中后右侧/下方说明更新，带预计耗时与默认推荐标识。
- [ ] 参数行：标签含 `默认: x`、`范围: a–b` + ⓘ popover；高级参数折叠 + 警示；「恢复默认」。
- [ ] 提交按钮 loading spinner + disabled；提交后自动跳转结果页。
- [ ] 结果页：JobID 展示（可复制）、进度条、排队状态、参数摘要、下载全部、查看示例/输出格式。
- [ ] 匿名队列表：JobID 部分打码、工具、状态、等待时间。
- [ ] 顶栏细横幅："大数据/敏感数据请用本地 WASM 工具或 API →"。
- [ ] 右下角上下文 Help 助手（工具页可用，限工具文档范围，含 500 字计数）。
- [ ] 页脚：许可、引用、隐私、联系方式、备案信息（保留现有）。

### 7.2 文案 Checklist（中英双语可直接采用）

- 顶部横幅（en）：`For large-scale or sensitive data, use the local WASM tools or the API. [Learn more]`
  中文：`大数据或敏感数据？可使用浏览器本地工具或 API。 [了解]`
- 参数提示（en）：`Default: 75 · Range: 0–100. {说明}`
- 高级参数警示（en）：`Defaults are optimized for {版本}. Change only if you understand the effect on sensitivity and runtime.`
  中文：`默认值基于 {版本} 优化；改动会改变灵敏度与耗时，请确认理解其含义。`
- 排队提示（en）：`Your job is pending because other jobs are running. A {规模} file typically takes about {时间}. You can keep your Job ID or use email notification.`
- 结果说明（en）：`Low-confidence or non-target predictions are excluded from downstream steps and saved separately in uncertain/ for follow-up QC.`
  中文：`低置信度/非目标结果不进入下游步骤，另存于 uncertain/ 供后续质控。`
- 数据边界（en，学 PhaBOX Download 页）：`The local version does not generate interactive visualizations; intermediate files and network outputs are still provided.`
- 支持模板（en，学 About us）：`When requesting support, please include: input type and size, number of sequences, browser/OS (for web) or CPU/RAM (for local), tool name and version, Job ID, and the exact error message.`
- 引用数据（en）：`Please cite both the platform publication and the module/data source used, and state the data version/access date.`

---

## 8. 不建议照搬 / 需要改进的点

1. **不要把 PVDB 变成"只有一个表单"的网站**。PhaBOX 的逻辑成立是因为其核心产出是 phage contig 预测；PVDB 的核心是植物病毒数据 + 证据审阅 + 多模块，必须保留门户与数据层，把四步向导作为"分析入口的一个 Hub"。
2. **不要让参数文档与网页表单两处维护**。PhaBOX 的表单默认值、Wiki 参数表、教程文字已出现多处重复；我们用 schema 生成四处（表单/Wiki/API/CLI），并加自动一致性检查。
3. **不要引入第三方追踪式地理热图**。PhaBOX 用 mapmyvisitors 脚本；PVDB 如要做地域统计应服务端聚合脱敏并在隐私页说明，或直接不做地图。
4. **不复制其视觉模板的过时/冗余部分**（多套图标库、每页重复 cookie 脚本）。学的是布局模式与交互，不是 NiceAdmin 外观；保持 PVDB 现有品牌与信息密度优化方向。
5. **不夸大本地版/预测能力**。PhaBOX 明确"本地版无可视化文件"；我们同样要写清哪些工具本地可用、哪些仍依赖服务器、预测 vs 数据库记录 vs 文献证据如何区分。
6. **许可与归属保持自洽**：PhaBOX 站点写 Academic Free License v3.0、GitHub 仓库为 GPL-3.0（以仓库为准）；我们保持现有 MIT（代码）/ CC BY 4.0（数据）声明，引用页逐项注明第三方许可/来源。
7. **无登录取结果要防枚举**：PhaBOX 队列对 JobID 打码；我们统一 JobID 应使用足够熵的不可猜测 ID（或可选访问 token）+ 结果页不返回输入序列原文给匿名访问者。

---

## 9. 建议实施顺序（1 页速览）

| 阶段 | 交付物 | 主要落点（建议） | 验收标准（可检查） |
|---|---|---|---|
| **P0-1** | `/analyze/` 四步向导（先接 2–3 个现有工具 + 一个示例任务） | `docs/analyze/index.html`、`docs/analyze/app.js`、`docs/data/analysis_tools.json` | 能从加载示例 → 选任务 → 改参数 → 提交 → 跳结果页看到进度与下载；参数随任务切换显隐正确 |
| **P0-2** | 全局 JobID 搜索 + 统一 Result 页 + 匿名队列 | 门户 header、Result 页、现有 Task Center / API gateway | 输入 JobID 能直达结果；提交后自动跳转并显示 JobID/进度；队列 JobID 打码 |
| **P0-3** | 工具 schema 单一事实源 + 参数 Wiki 生成 | `analysis_tools.json` → Help 参数表、Analyze 表单 | 改一处 schema，表单/Wiki/文档三处同步变化；每参数有 default/range/help |
| **P0-4** | `/examples/` 示例输出页 + Output Formats 文档 | `docs/examples/`、`docs/help/` | 每个工具页都有"示例输入/示例输出/输出格式"三链接且可打开；结果包有 manifest/校验和/列说明 |
| **P1-1** | `/statistics/` 使用统计 + 数据规模摘要 | `docs/statistics/`、定时聚合脚本 | 数字有"截至日期"；不使用第三方追踪；与 Numbers Ledger 口径一致 |
| **P1-2** | 下载中心卡片化（版本/引用/计数/校验和） | `docs/download.html`、`docs/downloads/` | 每个数据项有描述/版本/许可/引用/下载计数；可一键复制引用 |
| **P1-3** | Citation 三层结构 + BibTeX/RIS | `docs/citation.html` | 主文/模块/第三方工具三层齐全，可复制引用 |
| **P1-4** | Help 四段重构（Tutorial/Param Wiki/Output Formats/Implementation 入口） | `docs/help/` | 新用户 10 分钟内按教程完成一次示例并看到输出 |
| **P2-1** | Implementation/架构图页 | `docs/methods.html` 或新页 | 含数据流水线 + Web 架构 + 模块表，图与文字与线上一致 |
| **P2-2** | 工具页上下文 Help 助手 | 工具页悬浮组件 + 后端检索 | 仅回答本页文档/参数/输出格式并附帮助链接；明确非分析结论 |
| **P2-3** | 植物病毒版 `end_to_end` 串接链 | Analyze 编排层 + 各模块 API | 一次提交输出 `summary.tsv` + 分块可视化 + `uncertain/` + 证据/版本标注 |
| **P2-4** | 本地/离线与 API 对齐 | `/help/api.html`、WASM 工具页、schema CLI 映射 | 每条任务可查"Web 参数 ↔ CLI/API 参数"；大数据提示可点击到本地工具/API |

---

## 10. 一句话收尾

PhaBOX 给 PVDB 的最大启发不是某个页面元素，而是：**用一条极简、可解释、可恢复的用户旅程，把背后复杂的计算包装成用户敢用、会用、能引用的服务。** PVDB 已有远更丰富的数据、证据与模块；把 `/analyze/` 四步向导、JobID 统一、schema 参数治理、示例输出与输出格式文档这四件事做好，就能把"45+ 模块"从目录页变成一条有 NAR 辨识度的分析工作流。
