# Plant Virus Database Platform

> 植物病毒多组学数据库平台 — 12 个功能模块 + 1 个归档模块，部署于阿里云 ECS

**Live**: http://39.106.101.94/

## 目录结构

```
plant_virus_db_pipeline/
├── 1.Prepare_plant_virus_pipeline/   # 七大阶段数据流水线 (A-G: 下载/清洗/聚类/分类)
├── 2.Build_plant_virus_db/           # 17 种下游分类器统一建库工具
├── 3.virus_explorer/                 # Dash 交互式数据浏览器 (/explorer/)
├── 4.virus_primer/                   # 引物设计五阶段流水线 + Web 服务 (/primers/)
├── 5.host_classify/                  # 病毒宿主分类与跨物种分析 (9 步分析)
├── 6.knowledge_rag/                  # AI 知识库 RAG 问答 (DeepSeek + Qdrant) (/knowledge/)
├── 7.literature_tracker/             # PubMed 文献自动追踪 + AI 摘要 + 每日报告 (/literature/)
├── 8.plant-insect/                   # 病毒-媒介-宿主关系库 (VH + WUR 整合) (/vector/)
├── 9.metabuli/                       # 宏基因组分类器 Web + 引物设计 + GenBank 可视化 (/metabuli/)
├── 10.virus_photos/                  # 多源病毒症状照片图库 (3,183 条) (/photos/)
├── 11.antiviral_genes/               # 植物免疫基因图谱 (NLR/sRNA/UPS/miRNA) (/genes/)
├── 12.pamirdb/                       # 植物抗病毒 miRNA 预测（自研 SW-DP + 启发式复核）(/pamirdb/)
├── 13.onekp_virus/                   # 1KP 转录组病毒 Dashboard (/onekp/)
├── 14-22/                            # 结构/折叠/蛋白组/建模/API/覆盖审计/症状扩增/评测
├── 23.outbreak_context/              # 疫情上下文：EPPO/IPPC/NAPPO/EFSA + ProMED/ePing/国家门户链接层
├── 34.quarantine_registry/           # 病毒检疫法规 + 寄主树 + MaxEnt 预检：EU/China/Japan/US/Canada/Korea
├── 37.sirna_antiviral/               # siRNA×植物病毒关联层：文献边 + PVsiRNAdb 序列层 + 通路边（离线模块）
├── 29.chemistry/                     # 抗病毒化合物化学层：PubChem 字段 + 活性 seed + Morgan 指纹 (/chem/)
├── archive/                          # [归档] 历史一次性脚本 + 单病毒详情页 (git 忽略)
├── docs/                             # Nginx 静态站 (/ /reference/ /eve/ /photos/ /genes/ /pamirdb/)
│   ├── index.html                    #   统一门户首页 → /
│   ├── reference_index.html          #   参考数据库首页 → /reference/
│   ├── photos.html                   #   症状图库 → /photos/
│   ├── table.js / i18n.js            #   公用 JS
│   ├── data/                         #   参考序列 FASTA/TSV + 图片
│   ├── literature/                   #   文献追踪静态文件
│   ├── primers/                      #   引物 JSON 数据 (7,193 物种)
│   └── eve/                          #   植物界 EVE 全景 → /eve/
├── config.py                         # 统一项目配置 (PIPELINE_OUTPUTS / PRIMER_OUTPUTS / HOST_OUTPUTS)
├── pixi.toml                         # 跨平台包管理 (conda-forge + PyPI)
├── run_all.sh                        # [已废弃] 2026-07-07 过期副本；流水线入口请用
│                                     #   1.Prepare_plant_virus_pipeline/run_all.sh
└── requirements.txt                  # Python 依赖
```

## 在线服务（核心入口）

| 路由 | 服务 | 技术栈 | 说明 |
|---|---|---|---|
| `/` | **统一门户** | 静态 HTML | 模块入口卡片 + 全局检索 |
| `/reference/` | **参考数据库** | 静态 HTML/JS | 非冗余参考基因组下载/浏览/提交 (6 子页)；Segmented/Non-Segmented 两页内置病毒检索、科/属/法规/资产筛选与实体卡片（跳 Explorer/覆盖/证据/寄主） |
| `/explorer/` | **数据浏览器 / 实体页** | Dash + Plotly | 时空演变/全基因组变异/媒介传播网络/病毒档案/内嵌 AI 助手；顶部检索栏 + More filters 抽屉；`/virus/<name>` 为物种实体页入口 |
| `/coverage/` | **数据覆盖矩阵** | 静态 HTML/JS | 5,098 条目（4,966 植物范围）× 10 维度缺口矩阵，含优先级与实体页/证据页深链 |
| `/compare/` | **覆盖比较** | 静态 HTML/JS | 科×维度热图 + 任意两组 A/B 对比 + 缺口 Top 物种 |
| `/alerts/` | **疫情上下文 + 病毒法规** | 静态 HTML/JS | 官方报告/警报/信号 + 病毒检疫状态（EU/China/Japan/US/Canada/Korea 官方法规 + 27 NPPO 名录，1954 条）；来源状态与月度时间线；不做风险评分 |
| `/qpd/` | **QPD 对照层** | 静态 HTML/JS | 808 个 QPD Viruses/Viroids taxa、231 国来源索引、84 国有法规文件；方法学与原文入口；不合并 QPD 状态 |
| `/viruses/` | **病毒目录（已并入 Reference）** | 301 | 旧入口 301 → `/reference/`；检索/筛选/实体卡片见 `/reference/segmented.html` 与 `/reference/nonsegmented.html` |
| `/country/` | **国家视图** | 静态 HTML/JS | 单国病毒检疫状态 + 本库报告病毒 + 近期疫情报告（三栏），附 33 辖区覆盖矩阵与 CSV；`?iso3=CHN` 深链 |
| `/hosts/` | **寄主植物树** | 静态 HTML/JS | 3,290 寄主 / 226 科 / 15,197 host–virus 关联；Cultivated/Wild + 作物类别 |
| `/evidence/` | **证据库（Beta）** | 静态 HTML/JS | 131 条来源可溯源候选证据，保留原文引句、自动检查、复核状态与审计标记 |
| `/methods.html` | **方法与局限** | 静态 HTML | 数据来源、流水线/版本、覆盖口径、证据本体、局限与引用 |
| `/primers/` | **引物数据库** | Flask | 83,830 对去重引物 / 4,789 物种 / 50 科（103,642 设计去重后，2026-10-16 全库验证合库上线）, REST API, 在线设计, AI 问答 |
| `/vector/` | **媒介-宿主库** | Flask | VH + WUR 三维传播 facet 检索, Sankey/Heatmap/Chord 可视化 |
| `/eve/` | **植物界 EVE 全景** | 静态 HTML | 1,527 基因组 / 284 宿主科, 150,136 个去污染 EVE 位点, 8 视角交互 |
| `/metabuli/` | **宏基因组分类** | Flask | contig 分类 (8 级)/Krona/Sankey/引物设计/GenBank 基因可视化/CDD/BLAST 验证 |
| `/photos/` | **症状图库** | 静态 HTML/JS | EPPO/DPV/Book/PDF 四来源, Gallery/Dashboard/Table 三视图 |
| `/chem/` | **抗病毒化合物** | 静态 HTML/JS | 1,670 化合物 / 407 病毒; PubChem CID/SMILES/理化字段, 显式活性 seed, Morgan/Tanimoto 相似性搜索 |
| `/genes/` | **基因图谱** | 静态 HTML/JS | NLR (415)/sRNA (11,780)/UPS (3,996)/miRNA (83,166) 四标签 |
| `/pamirdb/` | **PV-miRNA** | Python HTTP | miRNA 靶标预测: 自研 Smith-Waterman 引擎 + 本地启发式复核层（不调用外部工具，14,314 条核心高置信 / 218,466 条全量；2026-11-17 方向修复重跑） |
| `/literature/` | **文献追踪** | Flask | PubMed 自动追踪/手动 4 源检索/AI 摘要/趋势分析 |
| `/knowledge/` | **知识库 RAG** | FastAPI + Qdrant | 60K+ 论文全文 + DPV + viroidDB, DeepSeek V4 Pro 驱动 |

## 数据来源

- NCBI GenBank 全量病毒序列 (~277 GB AllNucleotide)
- ICTV VMR MSL41 病毒分类学权威
- KEGG Virus-Host DB 文献溯源的病毒-宿主关联
- WUR Plant Virus Transmission Database (library.wur.nl)
- U-RVDB v32.0 植物转座子/内源性病毒数据库 (TE 模块 2026-09-23 已下线)
- NCBI PubMed / bioRxiv / Crossref / OpenAlex 文献
- DPV (Descriptions of Plant Viruses) + viroidDB
- EPPO Global Database 病害症状照片
- RefPlantNLR 实验验证免疫受体 (415)
- miRBase + PlantRG + PVsiRNAdb

## 数据量

> 下列数字与 `docs/data/DATA_VERSION` 保持一致；如有出入，**以 `docs/data/DATA_VERSION` 为准**
>（该文件由流水线维护，是唯一的数字来源；本表改为不与其冲突的口径）。

| 类别 | 数值 | 说明 |
|:-----|:----:|:-----|
| 参考基因组 (非冗余) | 8,787 | Plant_Virus_Ref.Info.tsv = Ref.fasta（集合一致，2026-11-12 审计终态）|
| 物种口径 | 见说明 | ICTV MSL41 共 17,554 种，宿主含植物 2,782 种（严格口径）。本库**参考层** 8,787 条：Species_ICTV 标签去重 **5,232** 个，其中 **2,616** 个为 MSL41 正式物种（**2,612** 植物宿主，覆盖严格口径的 **93.9%**）；**全量层** 213,112 条：标签去重 **5,406** 个（2,435 MSL41 正式种 / 2,415 植物宿主，覆盖 86.8%）。SPECIES_COUNT=5,232 为参考层标签数，勿称"ICTV 物种"。
| 有媒介-宿主关系的病毒 | 1,803 | VH + WUR 整合（447 VH + 1,356 WUR-only） |
| 病毒-媒介-宿主三元组 | 2,092 | 实验验证 + 文献追踪 |
| WUR 病毒传播记录 | 1,654 | 全渠道传播模式 |
| 本地基因组注释物种 | 4,726 | GenBank .gb 文件 |
| 引物对总数 | 83,830（RECOMMENDED 66,891 / USABLE 15,345 / NOT_RECOMMENDED 1,594） | 103,642 设计去重后合库，覆盖 4,789 物种 / 50 科 |
| 精选文献 | 6,525 | AI 精选（master 全库 33,325）；PubMed + bioRxiv + Crossref + OpenAlex |
| RAG 知识库向量 | 193,277 | Qdrant vectors（DPV/ICTV/ViroidDB 全文分块, 2026-07 构建验证值） |
| 病毒症状照片 | 3,183 | 多源图库（EPPO/DPV/专著/文献 PDF/Open-i + 症状回填标签），见 unified_gallery.json |
| 化合物条目 | **1,697** | 1,670 文献 curated + 27 免疫诱导剂导入（小分子/多糖/蛋白激发子/微生物，entry_kind 标注，PVDB-C01671–01697）；411 病毒 / 2,084 关联；PubChem 392、ChEMBL 267、显式活性 **1,041 行**（76 curated + 965 全文，含 32 百分比区间；另有 449 条定性主张独立层）；`/chem/` 三 tab（化合物/诱导剂/文献共现） |
| 蛋白靶标实体 | 53,239 | PVDB-T：UniProt 图谱 + RVPSD 模型合并（PDB 80 / AFDB 435 / BFVD 4,366 / RVPSD 50,707 / 自折叠 142），4,457 病毒 |
| 化合物–靶标关系 | 5,655 | ChEMBL 导入（病毒靶标 160；植物病毒靶标关系 260：TMV 256 / PVX 2 等；115 个 organism-level 靶标无蛋白组件，如实标注） |
| 病害实体（curated） | **379 病害 / 512 链接** | PVDB-D：469 个候选病名来自 DPV/EPPO/文献，共 10,830 条候选链接；复核 211 条（88.9% 支持层）+ EPPO datasheet 官方俗名并入 248 条 + PlantPAD 46 条（8 并入 / 28 新建）+ PVDCDB 91 条精确病名症状块。页面 `/diseases/` 默认只显示 curated/supported/plantpad |
| PlantPAD 病害模块 | 46 记录 / 18 模块 | `plantpad.samlab.cn` 公开 JSON API 抓取：定义、传播、发病环境、越冬、症状、病征、抗性、侵染机制、病原/寄主基因、检测、化学/物理/生物/农业防治；HTML 已清洗、引文分离。11 条非病毒记录与 1 条正文错配记录单独隔离。`/api/v1/plantpad` |
| PVDCDB 症状层 | 4,831 病害 / 4,870 映射 | `dpai.ccnu.edu.cn/PVDCDB` 公开 JSON API：15 个标准症状类 + 4,870 条病害–症状映射（100% `disease_name_rule_mapping`，非观察；36.08% unspecified）。91 条精确病名并入 v5；无症状正文（源站没有）。`/api/v1/pvdcdb` |
| 防控/检测记录 | **7,649** | **12/12 类全覆盖**：EPPO datasheet 补齐 7 个空类（quarantine 154 / pathway 128 / certification 65 / inspection 52 / visual 29 / sampling 23 / diagnostic 10），official_status 121 + datasheet_quote 340；引物设计层 5,900 仍是最强资产；`/control/` |
| 免疫诱导剂 | 50 实体 / 79 记录 | 由 99 行免疫诱导剂 Excel 清洗合并（误译修正、剂量/抑制率/机制标签结构化）；22 个挂接化合物层 |
| 化合物×病毒文献共现 | 1,199 篇 | 全语料 33,325 篇扫描；986 个新 compound×virus 对、336 条摘要级活性命中；动物病毒缩写污染已修 |
| 文献挖掘·媒介传播 | **866 边**（706 supported） | 33,325 篇句级抽取 transmission_stated 857 / detection_only 9；自审计 90%（人工逐句 40 条）； transmission≠detection 分层 |
| 文献挖掘·宿主关联 | **600 边**（自然/实验/检测三级） | 33,325 篇句级抽取 natural 334 / experimental 106 / detection 160 量级；自审计 82.5%（贴近线，多宿主列表句为主要误差源）|
| 文献挖掘·产量损失 | **165 声明** | 百分比 64 / 货币 3 / 定性 100；81 病毒 31 作物；自审计 92.5%；新层（PVDCDB 无） |
| 文献挖掘·品种抗性 | **412 声明**（抗 331 / 感 66 / 耐 15） | 100 病毒 41 宿主；Sw-5/Tm-1/Ty2/Rx/N 等基因名原样保留；自审计 90%；方向搞反自动拒绝 |
| TE 转座子 | 10,537 | LTR 反转录转座子 (U-RVDB v32.0)【模块 2026-09-23 已下线】 |
| EVE 位点 | 150,136 | 植物界 EVE 全库 (1,527 基因组 / 284 宿主科, phiX174 去污染后) |
| NLR 免疫受体 | 415 | RefPlantNLR, 73 物种 |
| sRNA 通路基因 | 11,780 | AGO/DCL/RDR/DRB/SGS3/HEN1 |
| UPS 泛素系统基因 | 3,996 | E1/E2/E3/F-box/BTB/Cullin/Proteasome |
| miRNA 序列 | 83,166 | miRBase + PlantRG + NCBI |
| vsiRNA 记录 | 322,214 | PVsiRNAdb, 12 种植物 |
| Metabuli 分类数据库 | 910 MB | k-mer 植物病毒参考 |
| 17 种下游工具库 | 15.95 GB | 23 分钟全量构建 |

## 技术栈

| 层级 | 技术 |
|:-----|:-----|
| 后端框架 | Flask (多模块), Dash (explorer), FastAPI (knowledge RAG) |
| 数据库 | SQLite (primers), Qdrant (RAG) |
| 前端 | Bootstrap 5, Chart.js, Plotly, Jinja2, DataTables |
| 流水线 | Python + Shell (run_all.sh) |
| 包管理 | pixi (conda-forge + PyPI) |
| 反向代理 | Nginx |
| 服务管理 | systemd |
| AI 模型 | DeepSeek V4 Pro (RAG) / DeepSeek V4 Flash (文献摘要) |
| 生物信息工具 | BLAST, Diamond, MMseqs2, Kraken2, Metabuli, MAFFT, VSEARCH, Primer3, varVAMP, Olivar 等 |

## 部署

阿里云 ECS 39.106.101.94 (北京), Nginx 反向代理 + systemd 服务, Python 3.10-3.12。

详见各模块 README、`config.py`、`TECHNICAL_REPORT.md` 和 `USER.md`。QPD 部署/更新架构的借鉴与不借鉴清单：`deploy/QPD_DEPLOYMENT_LESSONS.md`。

### 服务端口映射

| 端口 | 服务 | systemd 单元 |
|:----:|:-----|:-----|
| 80 | Nginx 反向代理 | nginx.service |
| 5000 | 引物 Web | primer-web.service |
| 5002 | 知识库 RAG | nohup uvicorn (非 systemd) |
| 5003 | 文献追踪 | literature-tracker.service |
| 5004 | Metabuli 分类 | metabuli-api.service |
| 5005 | 媒介-宿主 | vector-host.service |
| 5006 | [已停用] 病毒档案 | virus-profile.service (inactive) |
| 5010 | REST API v1（全站数据开放） | api-gateway.service |
| 8000 | PAmiRDB | pamirdb.service |
| 8050 | Virus Explorer | virus-explorer.service |

## 最近更新

### 2026-11-23 — 审查修复：数字口径统一 + canonical 回填 + 安全加固

- **数字质量门**：`scripts/sync_numbers.py` 扫描范围扩至 README/TECH_REPORT/docs/README；
  DATA_VERSION / platform_stats / site-version 与 NUMBERS.md 已对齐（17 项全 PASS）
- **canonical 回填**：Ref 层 166 行空缺规范名按管线三级规则回填（5,029 → 5,115 个规范名），
  global_search_index / virus_directory / alias index / dashboard 已重建
- **安全**：ORF 策展写接口加 ORFANN_ADMIN_TOKEN 门；literature LLM 接口改 fail-closed；
  primer species 路径穿越封堵；metabuli/PAmiRDB 请求体上限与回环绑定
- **管线**：monthly_update.sh 失败退出码 + merge 失败门控；U1 对 NCBI <ERROR> 响应不再当 0 条；
  根 run_all.sh 改为转发入口

### 2026-07-23 — Metabuli Primer 设计 + GenBank 基因可视化

- **Primer 设计标签页**: 对分类出的病毒 contig 一键设计 PCR/qPCR 引物 (Primer3 + varVAMP 保守区策略)
- **GenBank 基因结构可视化**: `/metabuli/genbank/<accession>` API，NCBI 自动拉取 + 缓存注释
- 引物结果页基因组位置 SVG 叠加 CDS/gene/mat_peptide/UTR 轨道
- **Analyze 列四件套**: CDD / BLASTN / BLASTX / Primer 一键跳转
- NCBI→ICTV 物种名自动转换

### 2026-07-20 — 项目审计 + 模块 13 归档

- `13.virus_profile` 归档为 `_archived_13.virus_profile`，功能融入 explorer「病毒档案」Tab
- 6 个模块 README 全面更新，新增 17 个 Mermaid 图表
- 修复模块编号冲突、`.gitignore` 大文件排除、systemd service 文件补齐

详见 [`CHANGELOG.md`](CHANGELOG.md)。
