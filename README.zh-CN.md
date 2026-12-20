<p align="right"><a href="README.md">English</a> · <strong>简体中文</strong></p>

[![PVDP · 植物病毒数据库平台](publication/pvdp-release/banner.zh-CN.svg)](https://plantvirusdb.top/)

**[进入平台](https://plantvirusdb.top/)** &nbsp;·&nbsp; [查看完整示例](https://plantvirusdb.top/examples/) &nbsp;·&nbsp; [使用指南](https://plantvirusdb.top/help/) &nbsp;·&nbsp; [开发者文档](https://plantvirusdb.top/help/api.html)

[![代码许可：MIT](https://img.shields.io/badge/%E4%BB%A3%E7%A0%81-MIT-007D73)](LICENSE) [![平台软件发行版](https://img.shields.io/badge/%E8%BD%AF%E4%BB%B6-2026.12.20-0A7E8C)](https://github.com/zhangwenda0518/plant_virus_db_pipeline/releases/tag/pvdp-software-2026.12.20) [![文档发行版](https://img.shields.io/badge/%E6%96%87%E6%A1%A3-2026.12.19.1-17466B)](https://github.com/zhangwenda0518/plant_virus_db_pipeline/releases/tag/pvdp-docs-2026.12.19.1)

**PVDP（植物病毒数据库平台）** 整合植物病毒序列、分类、文献与病害记录。你可以从病毒档案核对名称和标识符、查阅原始文献，也可以直接打开已完成的报告，无需提交数据。

[![PVDP 网站预览](publication/pvdp-release/site-preview.zh-CN.png)](https://plantvirusdb.top/)

<sub>英文站点桌面预览，截图中的统计值以拍摄时为准。</sub>

## 在线入口

| 我想做什么 | 从哪里开始 |
| :--- | :--- |
| 按名称查找病毒，核对名称与标识符 | [病毒档案](https://plantvirusdb.top/viruspage/) |
| 比较不同数据集的收录范围 | [数据浏览](https://plantvirusdb.top/explore/) · [数据规模与统计口径](publication/pvdp-release/COUNTS.zh-CN.md) |
| 查看适合自己数据的在线工具 | [分析工作台](https://plantvirusdb.top/analyze/) |
| 向智能体提问，核查回答引用的来源 | [智能体工作区](https://plantvirusdb.top/agent/) · [隐私与数据处理](https://plantvirusdb.top/help/agent-privacy.html) |
| 查找可下载的文件和资源说明 | [数据下载](https://plantvirusdb.top/download.html) |

**试试引文核查。** [示例中的两个链接](https://plantvirusdb.top/help/saved-result.html)指向两篇不同的文献，还是同一篇论文？

<details>
<summary><strong>记录、来源和报告之间的关系</strong></summary>

![公共数据库、分类资料与文献汇入病毒档案，用户可通过网页、报告和程序接口查阅记录并追溯来源。](publication/pvdp-release/readme-overview.zh-CN.svg)

</details>

## 访问接口

| 接口 | 适用场景 |
| :--- | :--- |
| [REST API](https://plantvirusdb.top/api/v1/) | 在脚本或应用中查阅数据目录。接口定义见 [OpenAPI 说明](https://plantvirusdb.top/api/v1/openapi.json)。 |
| [MCP 与智能体技能包](https://plantvirusdb.top/help/api.html#clients) | 获取公开客户端、使用说明和校验值。已核验的公开版 MCP 列出 13 个工具，开发分支中的新增工具不一定包含在下载包内。 |
| 本地技能包 | 见本仓库 [skills/](skills/) 目录，包含检索、证据核验与工作流说明。 |

## 仓库目录结构

| 层级 | 目录 | 内容 |
| :--- | :--- | :--- |
| 1. 序列数据库 | [src/db_builder/](src/db_builder/README.zh-CN.md) | 来源记录、分类和更新历史 |
| 2. 知识库 | [src/knowledge/](src/knowledge/README.zh-CN.md) | 文献、病害记录及支持证据 |
| 3. 分析工具 | [src/tools/](src/tools/README.zh-CN.md) | 各工具模块及其说明 |
| 4. 网站与服务 | [src/web/](src/web/README.zh-CN.md) | 门户、接口、后台服务与部署文件 |
| 5. 数据集 | [data/](data/README.zh-CN.md) | 仓库收录的资源与本地数据链接 |

[文档索引](docs/README.zh-CN.md) · [架构说明](docs/ARCHITECTURE.md) · [模块映射](docs/MODULE_MAP.md)

<details>
<summary><strong>1. 序列数据库 · src/db_builder/</strong></summary>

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

</details>

<details>
<summary><strong>2. 知识库 · src/knowledge/</strong></summary>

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

</details>

<details>
<summary><strong>3. 分析工具 · src/tools/</strong></summary>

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

</details>

<details>
<summary><strong>4. 网站与服务 · src/web/</strong></summary>

| 子目录 | 原位置 | 职责 |
| :--- | :--- | :--- |
| [site/](src/web/site/) | `docs/` | 静态站点：门户、参考数据库、Explore、病毒档案、帮助文档、工具页与静态资源 |
| [api_gateway/](src/web/api_gateway/) | 19 | 全站统一只读 REST API（`/api/v1/`）与 Agent Runtime |
| [explore_hub/](src/web/explore_hub/) | 46 | 按维度探索枢纽（`/explore/`） |
| [tools/](src/web/tools/) | 根 `tools/` | 站点后端作业服务（`vgv_jobs`、`analyze_jobs` 等）及构建/国际化工具 |
| [metrics/](src/web/metrics/) | 根 `metrics/` | 平台指标账本（`metrics.json` 生成器） |
| [deploy/](src/web/deploy/) | 根 `deploy/` + nginx 配置 | nginx/systemd 配置、站点路由、构建与部署脚本 |

</details>

<details>
<summary><strong>5. 数据集 · data/</strong></summary>

源码不包含全部大规模数据集。本地路径见[数据层说明](data/README.zh-CN.md)与[链接清单](data/link_manifest.json)。

</details>

<details>
<summary><strong>参考文档与历史报告</strong></summary>

| 文档 | 内容 |
| :--- | :--- |
| [docs/README.zh-CN.md](docs/README.zh-CN.md) | 文档总索引 |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | 五层架构、分层边界、运行时路径与部署变更 |
| [docs/MODULE_MAP.md](docs/MODULE_MAP.md) | 52 个原编号模块 + 辅助目录 → 新路径对照 |
| [docs/MIGRATION_2026-12-19.md](docs/MIGRATION_2026-12-19.md) | 2026-12-19 结构重组记录与回滚说明 |
| [docs/TECHNICAL_REPORT.md](docs/TECHNICAL_REPORT.md) | 平台技术报告（历史版本） |
| [docs/PVDP_Methods_20261210.md](docs/PVDP_Methods_20261210.md) | 数据与方法口径说明 |
| [docs/DATA_SOURCES_20261212.md](docs/DATA_SOURCES_20261212.md) | 数据来源清单 |
| [docs/REF_ANNOTATION.md](docs/REF_ANNOTATION.md) | 参考序列注释说明 |
| [docs/SITE_README.md](docs/SITE_README.md) | 静态站点路由与文件结构说明 |
| [docs/reports/](docs/reports/) | 审计、评估、部署与评审报告 |

</details>

## 开发环境

本仓库并非完整的服务器镜像。本地检查结果取决于已安装的依赖和可用的数据集。

<details>
<summary><strong>环境依赖与本地检查</strong></summary>

### 环境依赖

- 推荐环境：Linux / Windows，Python 3.10–3.12，Git
- 依赖清单：[requirements.txt](requirements.txt) · 测试配置：[pyproject.toml](pyproject.toml)
- 跨平台环境：[pixi.toml](pixi.toml) + [pixi.lock](pixi.lock)（`pixi install`）
- 网站与服务依赖：Flask、Dash、FastAPI、SQLite、Qdrant；分析工具另需 BLAST、MAFFT、FastTree、mmseqs2、ViennaRNA/gbdraw 等（各模块 README 与脚本内注明）

### 本地初始化与自检

```bash
# 1. 克隆后创建数据层本地链接
python scripts/setup_data_links.py
python scripts/setup_data_links.py --status

# 2. 检查统一配置与核心数据路径
python config.py

# 3. 运行顶层回归测试
python -m pytest tests -q

# 4. 站点质量检查（需要完整站点数据）
python scripts/check_site_quality.py
```

</details>

[贡献指南](CONTRIBUTING.zh-CN.md) · [维护说明](docs/MAINTENANCE.zh-CN.md) · [配置文件](config.py) · [脚本索引](docs/SCRIPTS_OVERVIEW.md)

## 数据口径与版本

**在线网站、软件和各数据集分别更新。** 引用统计数字时，请记录数据集名称、计数单位、版本或访问日期，以及对应的软件标签或提交号。[平台软件发行版](https://github.com/zhangwenda0518/plant_virus_db_pipeline/releases/tag/pvdp-software-2026.12.20) 提供对应标签的软件源码归档；[文档发行版](https://github.com/zhangwenda0518/plant_virus_db_pipeline/releases/tag/pvdp-docs-2026.12.19) 仅包含文档。两者都不是已发布的固定数据库版本。引用归档包中的数字前，请先核对[统计勘误](publication/pvdp-release/COUNTS.zh-CN.md)。

- 本地站点数据版本：`data/site/DATA_VERSION`（由流水线维护）
- 公开统计与定义：`publication/pvdp-release/COUNTS.zh-CN.md`
- 数据来源：`docs/DATA_SOURCES_20261212.md`
- 变更记录：[CHANGELOG.md](CHANGELOG.md) · [网站更新](https://plantvirusdb.top/help/releases.html) · [GitHub 发行记录](https://github.com/zhangwenda0518/plant_virus_db_pipeline/releases)

## 引用与使用许可

引用软件时请使用[标准引用文件](CITATION.cff)，引用网站时请参考[平台引用说明](https://plantvirusdb.top/citation.html)。使用外部数据时，还需单独引用原始提供方。

PVDP 原创代码采用 [MIT 许可证](LICENSE)。第三方数据、照片、文献和模型不自动适用该许可，具体请查阅[资源使用说明](publication/pvdp-release/RIGHTS.zh-CN.md)和[数据许可政策](https://plantvirusdb.top/license.html)。
