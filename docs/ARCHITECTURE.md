# PVDP 仓库架构

> 2026-12-19 结构重组后的权威目录说明。
> 目标：**代码层与数据层彻底分离**，源码按四项职责分层，文档独立。

## 1. 顶层结构

```text
plant_virus_db_pipeline/
├── src/                    # 代码层（只放源码、配置、模板与少量测试夹具）
│   ├── db_builder/         # 1. 植物序列数据库构建
│   ├── knowledge/          # 2. 知识库构建
│   ├── tools/              # 3. 分析工具
│   └── web/                # 4. 网站搭建
│       ├── site/           #    静态站点（原 docs/）
│       ├── api_gateway/    #    统一 REST API /v1（原 19）
│       ├── explore_hub/    #    按维度探索枢纽（原 46）
│       ├── tools/          #    站点后端服务与构建脚本（原根目录 tools/）
│       ├── metrics/        #    平台指标账本（原根目录 metrics/）
│       └── deploy/         #    nginx / systemd / 部署脚本（原 deploy/ 与 *.conf）
├── data/                   # 5. 数据层（只放数据与数据清单）
│   ├── site/               #    站点运行数据（原 docs/data/）
│   ├── modules/<name>/     #    原各模块内的数据目录（按模块名归档）
│   ├── genome_annotations/ #    GenBank 注释（原顶层 genome_annotations/）
│   ├── raw/ external/ taxa/ viralzone/ benchmarks/ virus_evidence/
│   ├── imports/ out/ analysis/ pvdp_overviews/
│   ├── overrides.json virion_specs.json
│   ├── link_manifest.json  #    模块内数据路径 → data/ 的链接清单
│   └── README.md
├── docs/                   # 说明文档（架构 / 模块索引 / 迁移 / 报告 / 方法）
├── scripts/                # 仓库级构建、部署、校验脚本
├── tests/                  # 顶层回归测试
├── skills/                 # Agent Skills 包
├── publication/            # 论文与发布材料
├── config.py               # 统一路径/数据配置（PROJECT_ROOT 锚定仓库根）
├── virus_names.py          # 共享病毒名称解析
├── pixi.toml / pixi.lock / pyproject.toml / requirements.txt
├── README.md / README.zh-CN.md / CHANGELOG.md / CITATION.cff / LICENSE
└── .github/ .githooks/
```

### 分层边界

| 层 | 位置 | 放什么 | 不放什么 |
| :--- | :--- | :--- | :--- |
| 1 数据库构建 | `src/db_builder/` | 清洗、聚类、宿主分类、注释、提交包脚本 | 数据文件、运行输出 |
| 2 知识库构建 | `src/knowledge/` | RAG、文献追踪/补缺、病害/检疫/症状等构建脚本与小型 Web 服务 | 语料、向量库、PDF、导出 JSON |
| 3 分析工具 | `src/tools/` | 各分析工具/可视化模块源码与模板 | 结构文件、图库、模型权重、缓存 |
| 4 网站搭建 | `src/web/` | 静态站页面/JS/CSS、API 网关、探索枢纽、站点后端服务、部署配置 | 站点数据（`data/site/`） |
| 5 数据层 | `data/` | 参考序列/元数据、站点 JSON、结构、注释、语料、各模块数据集 | 可执行源码（历史数据快照中的脚本除外） |
| 文档 | `docs/` | 架构、模块索引、迁移、技术报告 | 站点 HTML |

## 2. 分层与模块对照

完整的 52 个原编号模块 → 新路径对照见 [MODULE_MAP.md](MODULE_MAP.md)。摘要：

- **`src/db_builder/`**：`prepare`（原 1）、`build_databases`（原 2）、`host_classify`（原 5）、`genome_proteome`（原 17）、`protein_annotation`（原 23）、`orf_annotation`（原 24）、`ncbi_submission`（原 28）、`sequence_features`（原 35）。
- **`src/knowledge/`**：`rag`（原 6）、`literature_tracker`（原 7）、`symptom_harvest`（原 21）、`disease_entities`（原 31）、`quarantine_registry`（原 34）、`sirna_antiviral`（原 37）、`virus_descriptions`（原 39）、`virus_profiles`（原 40）、`literature_gapfill`（原 47）、`outbreak_context`（原 51）。
- **`src/tools/`**：`virus_explorer`（原 3）、`virus_primer`（原 4）、`plant_insect`（原 8）、`identify`（原 9）、`virus_photos`（原 10）、`antiviral_genes`（原 11）、`pamirdb`（原 12）、`onekp_virus`（原 13）、`rvpsd_structures`（原 14）、`uniprot_structures`（原 15）、`fold_web`（原 16）、`homology_modeling`（原 18）、`coverage_audit`（原 20）、`agent_benchmark`（原 22）、`lucaprot`（原 25）、`serratus_explorer`（原 26）、`acvirus_plant`（原 27）、`chemistry`（原 29）、`docking`（原 30）、`immunity_inducers`（原 32）、`mirna_targets`（原 33）、`rna_structure`（原 36）、`symptom_differential`（原 38）、`genome_maps`（原 41）、`wasm_consensus`（原 42）、`sdt_wasm`（原 43）、`phylo_synteny`（原 44）、`taxablast`（原 45）、`virus_globe`（原 48）、`marker_phylo`（原 49）、`sra_surveillance`（原 50）、`control_detection`（原 52）、`dsrnamax`（原 `dsRNAmax/`）。
- **`src/web/`**：`site`（原 `docs/` 静态站）、`api_gateway`（原 19）、`explore_hub`（原 46）、`tools`（原根目录 `tools/`）、`metrics`（原根目录 `metrics/`）、`deploy`（原 `deploy/` 与 nginx 配置）。

## 3. 数据层约定

1. **唯一数据根：`data/`**。新增数据集放到 `data/` 下对应类别目录；不要再把数据写进 `src/`。
2. **站点运行数据在 `data/site/`**：原 `docs/data/` 整体迁移。nginx 中 `/data/`、`/reference/data/`、`/photos/data/` 都 alias 到该目录；`config.py` 的 `DATA_DIR` 默认值为 `PROJECT_ROOT/data/site`。
3. **模块数据在 `data/modules/<模块名>/`**：保留原模块内相对结构（如 `data/modules/rag/databases`、`data/modules/rvpsd_structures/webapp/structures`）。
4. **兼容链接（本地）**：为不破坏既有模块内相对路径，`data/link_manifest.json` 记录了 95 条链接（模块内旧数据路径 → `data/`）。本机 Windows 使用 NTFS junction；Linux/macOS 克隆后执行：

   ```bash
   python scripts/setup_data_links.py          # 创建缺失链接
   python scripts/setup_data_links.py --status # 检查
   python scripts/setup_data_links.py --remove # 仅移除这些链接
   ```

   链接本身全部加入 `.gitignore`，不进入版本库；GitHub 上只看到 `data/` 的真实数据。
5. **入库策略**：`.gitignore` 用 `/data/*` 忽略未跟踪的批量数据；原已入库的精选数据（经 `git add -f`）继续跟踪；新增 `data/README.md` 与 `data/link_manifest.json` 为显式例外。
6. **历史归档**：`_local/`（本机备份/迁移脚本/回滚清单）与 `archive`、`oneoff_scripts` 不进入版本库。原 `oneoff_scripts/` 与 `archive/` 已移至 `_local/archive/`。

## 4. 运行时路径约定

- Python 入口统一以 `config.py` 的 `PROJECT_ROOT`（仓库根）或模块内 `__file__` 相对路径解析；所有原模块 `__file__` 祖先层级表达式已按新增两层目录（`src/<category>/<module>`）修正。
- 服务器部署根：`/opt/plant_virus_db/plant_virus_db_pipeline/`。
  - 静态站根：`/opt/plant_virus_db/plant_virus_db_pipeline/src/web/site`
  - 站点数据：`/opt/plant_virus_db/plant_virus_db_pipeline/data/site`（nginx `/data/` alias）
  - 模块服务：systemd 单元中的 `WorkingDirectory`/`ExecStart` 已指向 `src/...` 新路径；部署前需同步。
- 本地与服务器不一致的服务路径（如 primer 服务、RAG 服务的历史部署目录）仍按 `docs/USER.md` 记录执行。
- `src/web/deploy/plant-virus.conf`、`plant-virus.norm.conf` 为 nginx 配置源镜像；线上路径已同步更新。

## 5. 自检

```bash
python config.py                               # 数据路径存在性
python scripts/setup_data_links.py --status    # 数据链接
python -m pytest tests -q                      # 顶层回归测试
python scripts/check_site_quality.py           # 站点质量门（需站点数据完整）
```
