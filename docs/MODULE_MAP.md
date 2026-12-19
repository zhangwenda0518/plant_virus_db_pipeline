# 模块迁移对照表（旧 → 新）

> 2026-12-19 重组：`src/<layer>/<module>`。运行时数据在 `data/`，说明文档在 `docs/`。

| 新路径 | 原路径 | 分层 | 说明 |
| :--- | :--- | :--- | :--- |
| `src/db_builder/prepare` | `1.Prepare_plant_virus_pipeline` | 数据库构建 | 植物病毒基因组数据库构建流程（A–G 七阶段） |
| `src/db_builder/build_databases` | `2.Build_plant_virus_db` | 数据库构建 | 将参考序列构建为多种下游软件本地库 |
| `src/db_builder/host_classify` | `5.host_classify` | 数据库构建 | 病毒宿主分类与跨界分析 |
| `src/db_builder/genome_proteome` | `17.genome_proteome` | 数据库构建 | 基因组蛋白宇宙与结构覆盖总账 |
| `src/db_builder/protein_annotation` | `23.protein_annotation` | 数据库构建 | 蛋白功能与结构域注释 |
| `src/db_builder/orf_annotation` | `24.orf_annotation` | 数据库构建 | ORF 预测与蛋白注释（orfann） |
| `src/db_builder/ncbi_submission` | `28.ncbi_submission` | 数据库构建 | NCBI GenBank 提交包构建（ncbisub） |
| `src/db_builder/sequence_features` | `35.sequence_features` | 数据库构建 | 统一残基级序列特征层 |
| `src/knowledge/rag` | `6.knowledge_rag` | 知识库构建 | 植物病毒知识检索与 RAG 问答 |
| `src/knowledge/literature_tracker` | `7.literature_tracker` | 知识库构建 | 文献自动追踪、AI 摘要与每日报告 |
| `src/knowledge/symptom_harvest` | `21.symptom_harvest` | 知识库构建 | 症状照片与症状描述扩增 |
| `src/knowledge/disease_entities` | `31.disease_entities` | 知识库构建 | 病害实体与证据层（PVDB-D） |
| `src/knowledge/quarantine_registry` | `34.quarantine_registry` | 知识库构建 | 植物病毒检疫法规注册表 |
| `src/knowledge/sirna_antiviral` | `37.sirna_antiviral` | 知识库构建 | siRNA × 植物病毒关联层 |
| `src/knowledge/virus_descriptions` | `39.virus_descriptions` | 知识库构建 | DPVweb 病毒描述全文接入 |
| `src/knowledge/virus_profiles` | `40.virus_profiles` | 知识库构建 | 病毒全档五模块聚合 |
| `src/knowledge/literature_gapfill` | `47.literature_gapfill` | 知识库构建 | 文献补缺管线 |
| `src/knowledge/outbreak_context` | `51.outbreak_context` | 知识库构建 | 疫情上下文采集层 |
| `src/tools/virus_explorer` | `3.virus_explorer` | 分析工具 | Dash 交互式数据浏览器 |
| `src/tools/virus_primer` | `4.virus_primer` | 分析工具 | 诊断引物设计流水线与数据库 |
| `src/tools/plant_insect` | `8.plant-insect` | 分析工具 | 病毒-媒介-宿主关系库 |
| `src/tools/identify` | `9.identify` | 分析工具 | 宏基因组分类器 Identify |
| `src/tools/virus_photos` | `10.virus_photos` | 分析工具 | 症状图库与采集管线 |
| `src/tools/antiviral_genes` | `11.antiviral_genes` | 分析工具 | 抗病毒基因图谱 |
| `src/tools/pamirdb` | `12.pamirdb` | 分析工具 | PV-miRNA 靶点预测工作台 |
| `src/tools/onekp_virus` | `13.onekp_virus` | 分析工具 | 1KP 转录组病毒 Dashboard |
| `src/tools/rvpsd_structures` | `14.rvpsd_structures` | 分析工具 | RVPSD 蛋白 3D 结构查看器 |
| `src/tools/uniprot_structures` | `15.uniprot_plant_virus_structures` | 分析工具 | UniProt 代表基因组结构对账 Atlas |
| `src/tools/fold_web` | `16.fold_web` | 分析工具 | ColabFold 批量预测平台 |
| `src/tools/homology_modeling` | `18.homology_modeling` | 分析工具 | Modeller 同源建模批量流水线 |
| `src/tools/coverage_audit` | `20.coverage_audit` | 分析工具 | 全库覆盖审计与补充分层 |
| `src/tools/agent_benchmark` | `22.agent_benchmark` | 分析工具 | Agent 评测集与运行器 |
| `src/tools/lucaprot` | `25.lucaprot` | 分析工具 | LucaProt RdRP 判别 |
| `src/tools/serratus_explorer` | `26.serratus_explorer` | 分析工具 | Serratus SRA 植物病毒探索器 |
| `src/tools/acvirus_plant` | `27.acvirus_plant` | 分析工具 | ACVirus 植物病毒参考库对照实现 |
| `src/tools/chemistry` | `29.chemistry` | 分析工具 | 化学与活性层 |
| `src/tools/docking` | `30.docking` | 分析工具 | 化合物 × 病毒蛋白分子对接 |
| `src/tools/immunity_inducers` | `32.immunity_inducers` | 分析工具 | 免疫诱导剂结构化层 |
| `src/tools/mirna_targets` | `33.mirna_targets` | 分析工具 | miRNA 靶标与宿主链 |
| `src/tools/rna_structure` | `36.rna_structure` | 分析工具 | RNA 二级结构层 |
| `src/tools/symptom_differential` | `38.symptom_differential` | 分析工具 | 宿主+症状→候选病毒鉴别 |
| `src/tools/genome_maps` | `41.genome_maps` | 分析工具 | 基因组圈图/线图（SVG） |
| `src/tools/wasm_consensus` | `42.wasm_consensus` | 分析工具 | 浏览器内共识序列生成（WASM） |
| `src/tools/sdt_wasm` | `43.sdt_wasm` | 分析工具 | SDT 序列分界工具（WASM/JS） |
| `src/tools/phylo_synteny` | `44.phylo_synteny` | 分析工具 | 进化树与基因组共线性查看器 |
| `src/tools/taxablast` | `45.taxablast` | 分析工具 | ICTV TaxaBLAST 接入 |
| `src/tools/virus_globe` | `48.virus_globe` | 分析工具 | 植物病毒 k-mer 组成谱 3D 星图 |
| `src/tools/marker_phylo` | `49.marker_phylo` | 分析工具 | Marker 基因系统发育 |
| `src/tools/sra_surveillance` | `50.sra_surveillance` | 分析工具 | SRA 植物病毒监测 |
| `src/tools/control_detection` | `52.control_detection` | 分析工具 | 防治与检测层 |
| `src/tools/dsrnamax` | `dsRNAmax/` | 分析工具 | dsRNA 设计与脱靶分析 |
| `src/web/api_gateway` | `19.api_gateway` | 网站搭建 | 全站统一只读 REST API（/api/v1/）与 Agent Runtime |
| `src/web/explore_hub` | `46.explore_hub` | 网站搭建 | 按维度探索枢纽（/explore/） |
| `src/web/site` | `docs/` | 网站搭建 | 静态站点（门户、参考库、Explore、档案、帮助、工具页） |
| `src/web/tools` | `tools/（根目录）` | 网站搭建 | 站点后端作业服务与构建/国际化工具 |
| `src/web/metrics` | `metrics/（根目录）` | 网站搭建 | 平台指标账本（metrics.json 生成） |
| `src/web/deploy` | `deploy/ + plant-virus*.conf` | 网站搭建 | nginx/systemd 配置与部署脚本 |

## 其他顶层目录迁移

| 原路径 | 新路径 | 说明 |
| :--- | :--- | :--- |
| `docs/data/` | `data/site/` | 站点运行数据（nginx `/data/` alias 目标） |
| `genome_annotations/` | `data/genome_annotations/` | GenBank 注释 |
| `imports/` | `data/imports/` | 导入数据（CNKI 等） |
| `out/` | `data/out/` | 顶层构建输出 |
| `pvdp_overviews/` | `data/pvdp_overviews/` | 概览插图 |
| `analysis/` | `data/analysis/` | 分析工作区输出 |
| `reports/` | `docs/reports/` | 报告文档 |
| `content/` | `docs/content/` | 站点内容叠加层 |
| `SOUL.md` `USER.md` `TECHNICAL_REPORT.md` `SCRIPTS_OVERVIEW.md` | `docs/` | 说明文档 |
| `archive/`、`oneoff_scripts/` | `_local/archive/`（本地，不入库） | 历史归档 |
| `dsRNAmax/` | `src/tools/dsrnamax/` | dsRNA 工具 |
| `plant-virus.conf`、`plant-virus.norm.conf` | `src/web/deploy/` | nginx 配置源镜像 |
| 各模块内 `data/`、`out/`、`results/`、`databases/`、`papers/` 等 | `data/modules/<模块名>/` | 模块数据，本地由链接兼容 |
