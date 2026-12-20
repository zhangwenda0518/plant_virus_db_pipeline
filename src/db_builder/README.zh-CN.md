<p align="right"><a href="README.md">English</a> · <strong>简体中文</strong></p>

# db_builder — 植物序列数据库构建

| 子模块 | 原目录 | 职责 |
| :--- | :--- | :--- |
| `prepare/` | 1.Prepare_plant_virus_pipeline | A–G 七阶段主干流水线：下载、清洗、宿主分类、序列提取、聚类去冗余、评估 |
| `build_databases/` | 2.Build_plant_virus_db | 将参考序列构建为 18 种下游软件本地库（metabuli/blast 等） |
| `host_classify/` | 5.host_classify | 病毒宿主分类、跨界分析与网络交付 |
| `genome_proteome/` | 17.genome_proteome | 基因组-蛋白宇宙与结构覆盖总账 |
| `protein_annotation/` | 23.protein_annotation | 蛋白功能/结构域注释与 Protein Cards |
| `orf_annotation/` | 24.orf_annotation | ORF 预测与蛋白注释（orfann） |
| `ncbi_submission/` | 28.ncbi_submission | NCBI GenBank 提交包构建（ncbisub） |
| `sequence_features/` | 35.sequence_features | 残基级统一序列特征层 |

统一配置见仓库根 `config.py`；数据见 `data/site/`、`data/genome_annotations/` 与 `data/modules/<name>/`。

[返回项目首页](../../README.zh-CN.md) · [维护说明](../../docs/MAINTENANCE.zh-CN.md)
