<p align="right"><a href="README.md">English</a> · <strong>简体中文</strong></p>

# PVDP · 植物病毒数据库平台

PVDP（Plant Virus Database Platform）面向植物病毒学研究，整合**参考序列数据库、分类学、文献知识库、病害/检疫/疫情信息与在线分析工具**。平台将原始数据构建、知识抽取、分析工具与网站服务解耦为清晰的五层结构：

1. `src/db_builder/` — 植物序列数据库构建源码
2. `src/knowledge/` — 知识库构建源码
3. `src/tools/` — 分析工具源码
4. `src/web/` — 网站搭建源码
5. `data/` — 数据层

说明文档集中在 `docs/`。PVDP 原创代码采用 MIT 许可（第三方数据、图片、文献与模型除外，详见[资源使用说明](publication/pvdp-release/RIGHTS.md)）。

**[进入平台](https://plantvirusdb.top/)** &nbsp;·&nbsp; [查看完整示例](https://plantvirusdb.top/examples/) &nbsp;·&nbsp; [使用指南](https://plantvirusdb.top/help/) &nbsp;·&nbsp; [开发者文档](https://plantvirusdb.top/help/api.html)

![公共数据库、分类资料与文献汇入病毒档案，用户可通过网页、报告和程序接口查阅记录并追溯来源。](publication/pvdp-release/readme-overview.zh-CN.svg)

## 在线入口

| 我想做什么 | 从哪里开始 |
| :--- | :--- |
| 按名称查找病毒，核对名称与标识符 | [病毒档案](https://plantvirusdb.top/viruspage/) |
| 比较不同数据集的收录范围 | [数据浏览](https://plantvirusdb.top/explore/) · [数据规模与统计口径](publication/pvdp-release/COUNTS.md) |
| 查看适合自己数据的在线工具 | [分析工作台](https://plantvirusdb.top/analyze/) |
| 向智能体提问，核查回答引用的来源 | [智能体工作区](https://plantvirusdb.top/agent/) · [隐私与数据处理](https://plantvirusdb.top/help/agent-privacy.html) |
| 查找可下载的文件和资源说明 | [数据下载](https://plantvirusdb.top/download.html) |

**第一次使用？** 可以直接打开[已完成的分析报告](https://plantvirusdb.top/examples/)，无需新建任务。如果只想了解如何核对证据，可先看[引文核查示例](https://plantvirusdb.top/help/saved-result.html)，判断两个来源链接是否指向不同的论文。

## 访问接口

| 接口 | 适用场景 |
| :--- | :--- |
| [REST API](https://plantvirusdb.top/api/v1/) | 在脚本或应用中查阅数据目录。接口定义见 [OpenAPI 说明](https://plantvirusdb.top/api/v1/openapi.json)。 |
| [MCP 与智能体技能包](https://plantvirusdb.top/help/api.html#clients) | 获取公开客户端、使用说明和校验值。已核验的公开版 MCP 列出 13 个工具，开发分支中的新增工具不一定包含在下载包内。 |
| 本地技能包 | 见本仓库 [skills/](skills/) 目录，包含检索、证据核验与工作流说明。 |

---

## 仓库目录结构

```text
plant_virus_db_pipeline/
├── src/                         # 代码层（只放源码、模板、配置）
│   ├── db_builder/              # 1. 植物序列数据库构建
│   ├── knowledge/               # 2. 知识库构建
│   ├── tools/                   # 3. 分析工具
│   └── web/                     # 4. 网站搭建
│       ├── site/                #    静态站点（门户/参考库/Explore/档案/帮助）
│       ├── api_gateway/         #    统一 REST API（/api/v1/）与 Agent Runtime
│       ├── explore_hub/         #    按维度探索枢纽（/explore/）
│       ├── tools/               #    站点后端作业服务、构建与国际化脚本
│       ├── metrics/             #    平台指标账本与 metrics.json 生成器
│       └── deploy/              #    nginx / systemd / 部署脚本
├── data/                        # 5. 数据层（只放数据、数据清单与本地链接配置）
│   ├── site/                    #    站点运行数据（原 docs/data/）
│   ├── modules/                 #    各模块数据（按模块名归档）
│   ├── genome_annotations/      #    GenBank 注释
│   ├── raw/ external/ taxa/ viralzone/ benchmarks/ virus_evidence/
│   ├── imports/ out/ analysis/ pvdp_overviews/
│   ├── overrides.json virion_specs.json
│   ├── link_manifest.json       #    模块内旧数据路径 → data/ 链接清单
│   └── README.md
├── docs/                        # 说明文档（架构、模块索引、迁移、报告、方法）
├── scripts/                     # 仓库级构建、部署、校验脚本
├── tests/                       # 顶层回归测试
├── skills/                      # Agent Skills 包
├── publication/                 # 论文、发布与评审材料
├── config.py                    # 统一路径与数据配置
├── virus_names.py               # 共享病毒名称解析
├── pixi.toml / pixi.lock / pyproject.toml / requirements.txt
├── CHANGELOG.md / CITATION.cff / LICENSE
└── .github/ .githooks/
```

更详细的架构说明见 [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)，旧编号模块到新路径的完整对照见 [docs/MODULE_MAP.md](docs/MODULE_MAP.md)。

### 1. 植物序列数据库构建源码 — `src/db_builder/`

| 子模块 | 原编号 | 职责 |
| :--- | :--- | :--- |
| [prepare/](src/db_builder/prepare/) | 1 | A–G 七阶段主干流水线：NCBI/ICTV/KEGG 数据下载、清洗、宿主分类、序列提取、聚类去冗余与评估；支持增量更新 |
| [build_databases/](src/db_builder/build_databases/) | 2 | 将参考序列构建为 18 种下游软件本地数据库（metabuli、BLAST 等） |
| [host_classify/](src/db_builder/host_classify/) | 5 | 病毒宿主分类、跨界共享分析、宿主概率表与网络图交付 |
| [genome_proteome/](src/db_builder/genome_proteome/) | 17 | 基因组-蛋白宇宙与结构覆盖总账 |
| [protein_annotation/](src/db_builder/protein_annotation/) | 23 | 蛋白功能与结构域注释、Protein Cards |
| [orf_annotation/](src/db_builder/orf_annotation/) | 24 | ORF 预测与蛋白注释（orfann），含 Web API |
| [ncbi_submission/](src/db_builder/ncbi_submission/) | 28 | NCBI GenBank 提交包构建（ncbisub） |
| [sequence_features/](src/db_builder/sequence_features/) | 35 | 统一残基级序列特征层 |

### 2. 知识库构建源码 — `src/knowledge/`

| 子模块 | 原编号 | 职责 |
| :--- | :--- | :--- |
| [rag/](src/knowledge/rag/) | 6 | 植物病毒知识检索与 RAG 问答（关键词引擎 + Qdrant/Embedding/Rerank 全栈管线） |
| [literature_tracker/](src/knowledge/literature_tracker/) | 7 | 多源文献抓取、AI 结构化摘要与每日报告（Flask Web） |
| [symptom_harvest/](src/knowledge/symptom_harvest/) | 21 | 症状照片与症状描述扩增采集 |
| [disease_entities/](src/knowledge/disease_entities/) | 31 | 病害实体与证据层（PVDB-D） |
| [quarantine_registry/](src/knowledge/quarantine_registry/) | 34 | 植物病毒检疫法规注册表、寄主树与 MaxEnt 预检 |
| [sirna_antiviral/](src/knowledge/sirna_antiviral/) | 37 | siRNA/RNAi 抗病毒文献与序列关联层 |
| [virus_descriptions/](src/knowledge/virus_descriptions/) | 39 | DPVweb 病毒描述全文接入 |
| [virus_profiles/](src/knowledge/virus_profiles/) | 40 | 病毒全档五模块聚合（档案/病害/症状/照片/防控等） |
| [literature_gapfill/](src/knowledge/literature_gapfill/) | 47 | 文献补缺管线（全文抓取与症状/宿主/媒介候选抽取） |
| [outbreak_context/](src/knowledge/outbreak_context/) | 51 | 疫情上下文采集层（官方报告/警报/信号分层） |

### 3. 分析工具源码 — `src/tools/`

| 子模块 | 原编号 | 职责 |
| :--- | :--- | :--- |
| [virus_explorer/](src/tools/virus_explorer/) | 3 | Dash 交互式数据浏览器（时空演变、变异、传播网络、病毒档案） |
| [virus_primer/](src/tools/virus_primer/) | 4 | 诊断引物五阶段流水线、LAMP 设计与 Web 服务 |
| [plant_insect/](src/tools/plant_insect/) | 8 | 病毒-媒介-宿主关系库（VH + WUR 整合） |
| [identify/](src/tools/identify/) | 9 | 宏基因组 contig 分类器 Identify |
| [virus_photos/](src/tools/virus_photos/) | 10 | 多源症状图库与采集管线 |
| [antiviral_genes/](src/tools/antiviral_genes/) | 11 | 抗病毒基因图谱（NLR/sRNA/UPS/miRNA） |
| [pamirdb/](src/tools/pamirdb/) | 12 | PV-miRNA 靶标预测工作台 |
| [onekp_virus/](src/tools/onekp_virus/) | 13 | 1KP 植物转录组病毒 Dashboard |
| [rvpsd_structures/](src/tools/rvpsd_structures/) | 14 | RVPSD 植物病毒蛋白 3D 结构查看器 |
| [uniprot_structures/](src/tools/uniprot_structures/) | 15 | UniProt/代表基因组结构对账 Atlas |
| [fold_web/](src/tools/fold_web/) | 16 | ColabFold 批量结构预测平台 |
| [homology_modeling/](src/tools/homology_modeling/) | 18 | Modeller 同源建模批量流水线 |
| [coverage_audit/](src/tools/coverage_audit/) | 20 | 全库覆盖审计与补充分层 |
| [agent_benchmark/](src/tools/agent_benchmark/) | 22 | Agent 评测集与运行器 |
| [lucaprot/](src/tools/lucaprot/) | 25 | LucaProt RdRP 判别 |
| [serratus_explorer/](src/tools/serratus_explorer/) | 26 | Serratus SRA 植物病毒探索器 |
| [acvirus_plant/](src/tools/acvirus_plant/) | 27 | ACVirus 植物病毒参考库对照实现 |
| [chemistry/](src/tools/chemistry/) | 29 | 抗病毒化合物化学与活性层 |
| [docking/](src/tools/docking/) | 30 | 化合物 × 病毒蛋白分子对接与结构预测 API |
| [immunity_inducers/](src/tools/immunity_inducers/) | 32 | 植物免疫诱导剂结构化层 |
| [mirna_targets/](src/tools/mirna_targets/) | 33 | miRNA 靶标与宿主链 |
| [rna_structure/](src/tools/rna_structure/) | 36 | RNA 二级结构层（热力学/深度学习共识） |
| [symptom_differential/](src/tools/symptom_differential/) | 38 | 宿主 + 症状 → 候选植物病毒鉴别 |
| [genome_maps/](src/tools/genome_maps/) | 41 | 基因组圈图/线图（gbdraw → SVG） |
| [wasm_consensus/](src/tools/wasm_consensus/) | 42 | 浏览器内共识序列生成（WASM） |
| [sdt_wasm/](src/tools/sdt_wasm/) | 43 | SDT 序列分界与同一性工具（WASM/JS） |
| [phylo_synteny/](src/tools/phylo_synteny/) | 44 | 进化树 + 基因组轨道/共线性查看器 |
| [taxablast/](src/tools/taxablast/) | 45 | ICTV TaxaBLAST 接入 |
| [virus_globe/](src/tools/virus_globe/) | 48 | 植物病毒 k-mer 组成谱 3D 星图 |
| [marker_phylo/](src/tools/marker_phylo/) | 49 | Marker 基因系统发育 |
| [sra_surveillance/](src/tools/sra_surveillance/) | 50 | SRA 植物病毒监测 |
| [control_detection/](src/tools/control_detection/) | 52 | 防治与检测层 |
| [dsrnamax/](src/tools/dsrnamax/) | — | dsRNA 设计与脱靶分析 |

### 4. 网站搭建源码 — `src/web/`

| 子目录 | 原位置 | 职责 |
| :--- | :--- | :--- |
| [site/](src/web/site/) | `docs/` | 静态站点：门户、参考数据库、Explore、病毒档案、帮助文档、工具页与静态资源 |
| [api_gateway/](src/web/api_gateway/) | 19 | 全站统一只读 REST API（`/api/v1/`）与 Agent Runtime |
| [explore_hub/](src/web/explore_hub/) | 46 | 按维度探索枢纽（`/explore/`） |
| [tools/](src/web/tools/) | 根 `tools/` | 站点后端作业服务（`vgv_jobs`、`analyze_jobs` 等）及构建/国际化工具 |
| [metrics/](src/web/metrics/) | 根 `metrics/` | 平台指标账本（`metrics.json` 生成器） |
| [deploy/](src/web/deploy/) | 根 `deploy/` + nginx 配置 | nginx/systemd 配置、站点路由、构建与部署脚本 |

站点当前主要路由（生产域名 `https://plantvirusdb.top/`）：

- `/` 门户首页；`/viruspage/` 病毒档案；`/explore/` 按维度探索；`/analyze/` 分析工作台；`/agent/` 智能体工作区
- `/reference/` 参考数据库；`/full/` 全量数据库；`/download.html` 数据下载；`/submit.html` 数据提交
- `/api/v1/` REST API；`/help/` 用户与开发者文档
- 工具与专题：`/primers/`、`/vector/`、`/identify/`、`/structures3d/`、`/foldweb/`、`/docking/`、`/taxablast/`、`/orfann/`、`/sra/`、`/serratus/`、`/knowledge/`、`/literature/`、`/pamirdb/`、`/photos/`、`/genes/`、`/chem/`、`/globe/`、`/tools/walrus/`、`/tools/wasm-consensus/`、`/tools/evolution/`、`/tools/phylo/`、`/tools/sdt/` 等（完整列表见 [docs/SITE_README.md](docs/SITE_README.md) 与 [src/web/deploy/plant-virus.conf](src/web/deploy/plant-virus.conf)）。

### 5. 数据层 — `data/`

```text
data/
├── README.md                 # 数据层说明
├── link_manifest.json        # 95 条模块内旧数据路径 → data/ 的本地链接清单
├── site/                     # 站点运行数据（原 docs/data/，nginx /data/ 别名目标）
├── modules/<name>/           # 各模块原数据目录（data/ stage/ out/ results/ databases/ papers/ structures*/
├── genome_annotations/       # 8,465 个 GenBank 注释文件
├── raw/ external/ taxa/ viralzone/ benchmarks/ virus_evidence/
├── imports/ out/ analysis/ pvdp_overviews/
├── overrides.json            # 人工修正层（必须入库）
└── virion_specs.json         # 病毒形态策展层（必须入库）
```

- 代码通过 `data/link_manifest.json` 与本机链接访问模块内原相对数据路径。克隆后执行一次：

  ```bash
  python scripts/setup_data_links.py          # Windows: NTFS junction；Linux/macOS: 相对符号链接
  python scripts/setup_data_links.py --status # 检查全部链接
  ```

- 链接路径均被 `.gitignore` 忽略，GitHub 仓库只保留 `data/` 实体数据；未跟踪的批量数据（语料、缓存、权重等）不入库，原本已跟踪的精选数据继续保留。
- 站点数据目录由 `config.py` 的 `DATA_DIR` 指向：默认 `PROJECT_ROOT/data/site`，可用环境变量 `PVDB_DATA_DIR` 覆盖。

### 说明文档 — `docs/`

| 文档 | 内容 |
| :--- | :--- |
| [docs/README.md](docs/README.md) | 文档总索引 |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | 五层架构、分层边界、运行时路径与部署变更 |
| [docs/MODULE_MAP.md](docs/MODULE_MAP.md) | 52 个原编号模块 + 辅助目录 → 新路径对照 |
| [docs/MIGRATION_2026-12-19.md](docs/MIGRATION_2026-12-19.md) | 2026-12-19 结构重组记录与回滚说明 |
| [docs/TECHNICAL_REPORT.md](docs/TECHNICAL_REPORT.md) | 平台技术报告（历史版本） |
| [docs/PVDP_Methods_20261210.md](docs/PVDP_Methods_20261210.md) | 数据与方法口径说明 |
| [docs/DATA_SOURCES_20261212.md](docs/DATA_SOURCES_20261212.md) | 数据来源清单 |
| [docs/REF_ANNOTATION.md](docs/REF_ANNOTATION.md) | 参考序列注释说明 |
| [docs/SITE_README.md](docs/SITE_README.md) | 静态站点路由与文件结构说明 |
| [docs/reports/](docs/reports/) | 审计、评估、部署与评审报告 |

---

## 快速开始

### 环境依赖

- 推荐环境：Linux / Windows，Python 3.10–3.12，Git
- 依赖清单：[requirements.txt](requirements.txt)、[pyproject.toml](pyproject.toml)
- 跨平台环境：[pixi.toml](pixi.toml) + [pixi.lock](pixi.lock)（`pixi install`）
- Web/服务依赖：Flask、Dash、FastAPI、SQLite、Qdrant；分析工具另需 BLAST、MAFFT、FastTree、mmseqs2、ViennaRNA/gbdraw 等（各模块 README 与脚本内注明）

### 本地初始化与自检

```bash
# 1. 克隆后创建数据层本地链接
python scripts/setup_data_links.py
python scripts/setup_data_links.py --status

# 2. 检查统一配置与核心数据路径
python config.py

# 3. 运行顶层回归测试
python -m pytest tests -q

# 4. 站点质量门（需要完整站点数据）
python scripts/check_site_quality.py
```

### 常用入口

```bash
# 植物序列数据库主干流水线（A–G 阶段，参数见 --help）
bash src/db_builder/prepare/run_all.sh --help

# 增量更新
bash src/db_builder/prepare/H0_run_incremental.sh --help

# 下游数据库统一构建
python src/db_builder/build_databases/build_virus_db.py --help

# 指标账本重建（输出 data/site/metrics.json）
PYTHONPATH=src/web python -m metrics.compute
PYTHONPATH=src/web python -m metrics.compute --check

# 站点元信息与质量检查
python scripts/build_site_meta.py
python scripts/check_site_quality.py
```

各模块的详细运行方式请阅读对应子目录内的 `README.md`；顶层说明见 [docs/SCRIPTS_OVERVIEW.md](docs/SCRIPTS_OVERVIEW.md)。

### 部署（生产环境参考）

- 服务器部署根：`/opt/plant_virus_db/plant_virus_db_pipeline/`
- 静态站点根：`src/web/site/`；站点数据：`data/site/`（nginx `/data/`、`/reference/data/`、`/photos/data/` 别名）
- nginx 配置源文件：[src/web/deploy/plant-virus.conf](src/web/deploy/plant-virus.conf)、[plant-virus.norm.conf](src/web/deploy/plant-virus.norm.conf)（另有 `nginx_full.conf`、`_new_conf_staging.conf` 历史配置）
- systemd 单元：位于各模块目录（如 `src/tools/virus_explorer/virus-explorer.service`、`src/web/api_gateway/api-gateway.service`、`src/web/tools/vgv_jobs/vgv-jobs.service` 等）；`WorkingDirectory`/`ExecStart` 已指向新路径
- 部署脚本：`src/web/deploy/` 与 `scripts/`（如 `scripts/deploy_metrics.sh`、`scripts/deploy_site.sh`）
- 服务器上本地独有的数据目录请移至 `data/modules/<模块名>/` 并通过 `scripts/setup_data_links.py` 建立链接后再启动服务

## 路径与配置约定

- 统一入口：[config.py](config.py)
  - `PROJECT_ROOT`：仓库根（由 `config.py` 所在位置确定）
  - `DATA_DIR` 默认 `PROJECT_ROOT/data/site`，可用环境变量 `PVDB_DATA_DIR` 覆盖
  - `PIPELINE_OUTPUTS` / `PRIMER_OUTPUTS` / `HOST_OUTPUTS` / `PROTEIN_ANN_OUTPUTS` 等路径均可通过 `PVDB_<KEY>` 环境变量覆盖
- 模块内代码使用 `__file__` 相对路径或 `config.py` 常量；重组时已统一修正跨层路径深度。
- 新数据请放入 `data/` 对应子目录，不要写入 `src/`；单文件超过 100 MB 不建议直接提交，改用发布包或下载脚本。

## 数据口径与版本

**在线网站、软件和各数据集分别更新。** 引用统计数字时，请记录数据集名称、计数单位、版本或访问日期，以及对应的软件标签或提交号。[文档发行版](https://github.com/zhangwenda0518/plant_virus_db_pipeline/releases/tag/pvdp-docs-2026.12.19) 不包含冻结数据库，也不等同于完整的服务器软件。引用归档包中的数字前，请先核对[统计勘误](publication/pvdp-release/COUNTS.md)。

- 数据版本唯一口径：`data/site/DATA_VERSION`（由流水线维护）
- 公开统计与定义：`publication/pvdp-release/COUNTS.md`
- 数据来源：`docs/DATA_SOURCES_20261212.md`
- 变更记录：[CHANGELOG.md](CHANGELOG.md) · [网站更新](https://plantvirusdb.top/help/releases.html) · [GitHub releases](https://github.com/zhangwenda0518/plant_virus_db_pipeline/releases)

## 开发与贡献规范

1. **分层边界**：`src/` 只放代码；`data/` 只放数据；`docs/` 放说明文档；不要在 `src/` 下直接写数据文件。
2. **新增模块**：放入 `src/<layer>/<module>/`，在该层 `README.md` 与 [docs/MODULE_MAP.md](docs/MODULE_MAP.md) 登记，并补充模块内 README。
3. **数据访问**：新代码优先通过 `config.py` 或 `data/link_manifest.json` 约定访问数据；新增数据目录时同步更新链接清单并运行 `python scripts/setup_data_links.py`。
4. **测试**：改动涉及站点、配置或共享路径时运行 `python -m pytest tests -q` 与 `python scripts/check_site_quality.py`。
5. **大文件**：不要把 >100 MB 单文件或批量抓取语料直接提交（GitHub 单文件硬限 100 MB）；使用下载/重建脚本或归档包。
6. **结构重组历史**：2026-12-19 将 52 个编号模块迁移至五层结构，迁移映射与回滚见 [docs/MODULE_MAP.md](docs/MODULE_MAP.md) 与 [docs/MIGRATION_2026-12-19.md](docs/MIGRATION_2026-12-19.md)。

## 引用与使用许可

引用软件时请使用[标准引用文件](CITATION.cff)，引用网站时请参考[平台引用说明](https://plantvirusdb.top/citation.html)。使用外部数据时，还需单独引用原始提供方。

PVDP 原创代码采用 [MIT 许可证](LICENSE)。第三方数据、照片、文献和模型不自动适用该许可，具体请查阅[资源使用说明](publication/pvdp-release/RIGHTS.md)和[数据许可政策](https://plantvirusdb.top/license.html)。
