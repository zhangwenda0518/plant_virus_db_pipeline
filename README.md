# PVDP | Plant Virus Database Platform

[Open PVDP](https://plantvirusdb.top/) · [View a completed report](https://plantvirusdb.top/examples/) · [Read the guide](https://plantvirusdb.top/help/) · [Developer documentation](https://plantvirusdb.top/help/api.html) · [中文说明](#中文说明)

PVDP brings plant virus records, literature and disease information together in a browser. Researchers can explore a virus profile or submit their own data for analysis. A report distinguishes calculations on the submitted record from observations drawn from earlier studies. A published association, for example, does not establish that it applies to a new sample.

![PVDP overview: data sources, unified records, reports and access options](publication/pvdp-release/overview.svg)

## Explore a result before submitting data

The [completed example](https://plantvirusdb.top/examples/) opens without a new job. Compare the reported results with the linked sources. Two links to the same publication are not two independent observations. For a shorter example of checking citations, see the [saved report](https://plantvirusdb.top/help/saved-result.html).

## What is released?

| Resource | Scope |
| --- | --- |
| [Live website](https://plantvirusdb.top/) | Updated independently of Git tags. See [site updates](https://plantvirusdb.top/help/releases.html) and [privacy information](https://plantvirusdb.top/help/agent-privacy.html). |
| [Public clients](https://plantvirusdb.top/help/api.html#clients) | The verified public MCP bundle lists 13 tools. The development tree is not the distribution. Check the downloaded edition rather than inferring availability from source files. |
| [Documentation release](https://github.com/zhangwenda0518/plant_virus_db_pipeline/releases/tag/pvdp-docs-2026.12.19) | Overview, citation, reuse notes and documentation. Not a database snapshot or a complete server distribution. |
| [Collection sizes and evidence](publication/pvdp-release/COUNTS.md) | Historical counts with dates and units. Collections update separately. Do not sum them or cite them as one frozen edition. |

## Environment and deployment scope

The hosted interface requires a current browser with JavaScript enabled. The development repository contains several services, not a single installable application. The maintained environment uses Linux, Python 3.10–3.12, Flask, Dash and FastAPI, with SQLite and Qdrant for different services. Nginx terminates HTTPS and systemd manages services. A local installation requires separate datasets, service configuration, credentials and any applicable third-party licences. These are not supplied by the documentation package. Do not publish local secrets, account records or job files.

## Citation and reuse

See [CITATION.cff](CITATION.cff) for the software citation. Identify the release or commit and cite the data edition and original providers separately. The [MIT licence](LICENSE) covers original code, not all third-party data, images or models. See [reuse terms](publication/pvdp-release/RIGHTS.md) and the [change log](CHANGELOG.md).

## 中文说明

[访问平台](https://plantvirusdb.top/) · [查看已完成的公开示例](https://plantvirusdb.top/examples/) · [数据规模与统计口径](publication/pvdp-release/COUNTS.md)

以下是开发目录与历史维护说明，不代表全部模块均已公开，也不代表同一批次的数据快照。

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
├── 9.identify/                       # 植物病毒宏基因组分类器 Identify + 引物设计 + GenBank 可视化 (/identify/)
├── 10.virus_photos/                  # 多源病毒症状照片图库 (7,122 条) (/photos/)
├── 11.antiviral_genes/               # 植物免疫基因图谱 (NLR/sRNA/UPS/miRNA) (/genes/)
├── 12.pamirdb/                       # 植物抗病毒 miRNA 预测（自研 SW-DP + 启发式复核）(/pamirdb/)
├── 13.onekp_virus/                   # 1KP 转录组病毒 Dashboard (/onekp/)
├── 14-22/                            # 结构/折叠/蛋白组/建模/API/覆盖审计/症状扩增/评测
├── 51.outbreak_context/              # 疫情上下文：EPPO/IPPC/NAPPO/EFSA + ProMED/ePing/国家门户链接层
├── 34.quarantine_registry/           # 病毒检疫法规 + 寄主树 + MaxEnt 预检：EU/China/Japan/US/Canada/Korea
├── 37.sirna_antiviral/               # siRNA×植物病毒关联层：文献边 + PVsiRNAdb 序列层 + 通路边（离线模块）
├── 29.chemistry/                     # 抗病毒化合物化学层：PubChem 字段 + 活性 seed + Morgan 指纹 (/chem/)
├── 42.wasm_consensus/                # 植物病毒共识序列（ViralWasm-Consensus fork；reads/contigs → 分段 consensus）(/tools/wasm-consensus/)
├── 43.sdt_wasm/                      # 序列分界 SDT + BioAider 兼容 codon nt/aa 同一性（浏览器 wasm/JS）(/tools/sdt/)
├── 44.phylo_synteny/                 # Archaeopteryx.js 进化树 + 基因组轨道/共线性叠加 (/tools/phylo/)
├── 45.taxablast/                     # ICTV TaxaBLAST 接入 (/taxablast/)
├── 46.explore_hub/                   # 按维度探索枢纽 (/explore/)
├── 47.literature_gapfill/            # 文献补缺管线（本地抓取语料不入库）
├── 48.virus_globe/                   # 植物病毒 k-mer 组成谱 3D 星图
├── 49.marker_phylo/                  # Marker 基因系统发育 (/tools/phylo-marker/)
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
| `/i/` | **分离物实体层 (PVDB-I)** | 静态 HTML + REST | 11,845 个可引用实体（12,008 含 163 待复核）/ 33,636 条 accession；`/i/PVDB-I…/` 实体页、`/i/sitemap.xml`、`/api/v1/isolates`；按物种+编号分组，ID 为内容哈希、跨月稳定 |
| `/reference/` | **参考数据库** | 静态 HTML/JS | 非冗余参考基因组下载/浏览/提交 (6 子页)；Segmented/Non-Segmented 两页内置病毒检索、科/属/法规/资产筛选与实体卡片（跳 Explorer/覆盖/证据/寄主） |
| `/explorer/` | **数据浏览器 / 实体页** | Dash + Plotly | 时空演变/全基因组变异/媒介传播网络/病毒档案/内嵌 AI 助手；顶部检索栏 + More filters 抽屉；`/virus/<name>` 为物种实体页入口 |
| `/coverage/` | **数据覆盖矩阵** | 静态 HTML/JS | 5,098 条目（4,966 植物范围）× 10 维度缺口矩阵，含优先级与实体页/证据页深链 |
| `/compare/` | **覆盖比较** | 静态 HTML/JS | 科×维度热图 + 任意两组 A/B 对比 + 缺口 Top 物种 |
| `/alerts/` | **疫情上下文 + 病毒法规** | 静态 HTML/JS | 官方报告/警报/信号 + 病毒检疫状态（EU/China/Japan/US/Canada/Korea 官方法规 + 27 NPPO 名录，1954 条）；来源状态与月度时间线；不做风险评分 |
| `/qpd/` | **QPD 对照层** | 静态 HTML/JS | 808 个 QPD Viruses/Viroids taxa、231 国来源索引、84 国有法规文件；方法学与原文入口；不合并 QPD 状态 |
| `/viruses/` | **病毒目录（已并入 Reference）** | 301 | 旧入口 301 → `/reference/`；检索/筛选/实体卡片见 `/reference/segmented.html` 与 `/reference/nonsegmented.html` |
| `/country/` | **国家视图** | 静态 HTML/JS | 单国病毒检疫状态 + 本库报告病毒 + 近期疫情报告（三栏），附 33 辖区覆盖矩阵与 CSV；`?iso3=CHN` 深链 |
| `/hosts/` | **寄主植物树** | 静态 HTML/JS | 3,260 寄主 / 226 科 / 15,657 host–virus 关联；Cultivated/Wild + 作物类别 |
| `/evidence/` | **证据库（Beta）** | 静态 HTML/JS | 131 条来源可溯源候选证据，保留原文引句、自动检查、复核状态与审计标记 |
| `/methods.html` | **方法与局限** | 静态 HTML | 数据来源、流水线/版本、覆盖口径、证据本体、局限与引用 |
| `/primers/` | **引物数据库** | Flask | 83,830 对去重引物 / 4,789 物种 / 50 科（103,642 设计去重后，2026-10-16 全库验证合库上线）, REST API, 在线设计, AI 问答 |
| `/vector/` | **媒介-宿主库** | Flask | VH + WUR 三维传播 facet 检索, Sankey/Heatmap/Chord 可视化 |
| `/eve/` | **植物界 EVE 全景** | 静态 HTML | 1,527 基因组 / 284 宿主科, 150,136 个去污染 EVE 位点, 8 视角交互 |
| `/metabuli/` | **宏基因组分类** | Flask | contig 分类 (8 级)/Krona/Sankey/引物设计/GenBank 基因可视化/CDD/BLAST 验证 |
| `/tools/wasm-consensus/` | **共识序列生成** | 静态 HTML + WASM | reads/contigs → 分段共识序列；支持跨物种多病毒组合；4,980 物种 / 7,634 条参考面板按物种懒加载，浏览器本地运行、数据不上传 |
| `/tools/phylo/` | **进化树 + 共线性** | 静态 HTML + Archaeopteryx.js | 输入序列 + 科属随机参考 → MUSCLE wasm → gap trim → NJ 树；也可上传 Newick + overlay JSON 看基因组轨道/同源连线 |
| `/tools/sdt/` | **序列分界 / nt+aa 同一性** | 静态 HTML + WASM/JS | SDT 两两 identity（MUSCLE wasm）、Pre-aligned、BioAider 兼容 codon nt/aa 矩阵；阈值聚类、UPGMA 树、CSV/SVG 导出 |
| `/tools/evolution/` | **病毒进化 / 比对资产** | Flask + 静态 HTML/JS | 选株 → MAFFT/FastTree → 变异/树/TreeTime；job 持久化 aligned FASTA + metadata + reference，输出 reference-based 突变表、保守窗口、bundle ZIP，并可一键接 SDT / WALRUS |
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

[公共站点](https://plantvirusdb.top/), Nginx 反向代理 + systemd 服务, Python 3.10-3.12。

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
| 5010 | REST API v1 + MCP server + agent skills（全站数据开放） | api-gateway.service |
| 8000 | PAmiRDB | pamirdb.service |
| 8050 | Virus Explorer | virus-explorer.service |

## 最近更新

### 2026-12-09 — PVDB-I 分离物实体层上线

- **建库**：`2.Build_plant_virus_db/build_isolate_index.py` 从 `Plant_Virus_Full.Info.tsv` 铸出 12,008 个
  实体（物种 + 分离物/株系编号，≥2 条 accession），其中 11,845 个 active、163 个 review；
  输出 `docs/data/isolate_index.tsv`、`isolate_accessions.tsv`、`isolate_registry.json`、`isolate_meta.json`
- **ID**：`PVDB-I` + sha1-base32 内容哈希，重建幂等（同快照重跑 `new_ids=0`）；注册表 append-only，
  消失的组标 `retired` 而不回收 ID
- **页面**：`scripts/build_isolate_pages.py` 生成 `docs/i/<id>/`、`/i/` 着陆页与 `/i/sitemap.xml`（15 秒）
- **API**：`/api/v1/isolates`、`/api/v1/isolates/{id}`、`/api/v1/isolates/{id}/accessions`，
  并注册 `isolate.entities` / `isolate.accessions` 数据集（OpenAPI 自动收录）
- **口径护栏**：国家名/ISO3、机构码（DSMZ/NPPO/ATCC）、通用词、样本标签、跨 ≥5 物种的通用编号、
  多国冲突组均不进 active；证据级别固定 `sequence_derived`，页面明确“非保藏凭证、不暗示可索取材料”
- **复核**：`scripts/sample_isolate_review.py` 输出 200 组随机样本与 163 组复核队列
  （`out/isolate_review/`），人工判定 `keep|split|merge|drop` 后计算精度

### 2026-11-23 — 审查修复：数字口径统一 + canonical 回填 + 安全加固

- **数字质量门**：`scripts/sync_numbers.py` 扫描范围扩至 README/TECH_REPORT/docs/README；
  DATA_VERSION / platform_stats / site-version 与 NUMBERS.md 已对齐（17 项全 PASS）
- **canonical 回填**：Ref 层 166 行空缺规范名按管线三级规则回填（5,029 → 5,107 个规范名），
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
