<p align="right"><a href="README.md">English</a> · <strong>简体中文</strong></p>

# src — 代码层

四层职责划分：

| 目录 | 职责 | 对应原模块 |
| :--- | :--- | :--- |
| [`db_builder/`](db_builder/README.zh-CN.md) | 植物序列数据库构建：数据准备、下游库构建、宿主分类、基因组蛋白组、蛋白/ORF 注释、NCBI 提交、序列特征 | 1, 2, 5, 17, 23, 24, 28, 35 |
| [`knowledge/`](knowledge/README.zh-CN.md) | 知识库构建：RAG、文献追踪/补缺、症状采集、病害实体、检疫法规、siRNA、病毒描述/档案、疫情上下文 | 6, 7, 21, 31, 34, 37, 39, 40, 47, 51 |
| [`tools/`](tools/README.zh-CN.md) | 分析工具：探索器、引物、媒介宿主、鉴定、图库、基因、miRNA、结构、折叠、对接、系统发育等 | 3, 4, 8-16, 18, 20, 22, 25-27, 29, 30, 32, 33, 36, 38, 41-45, 48-50, 52 |
| [`web/`](web/README.zh-CN.md) | 网站搭建：静态站点 `site/`、REST API 网关、探索枢纽、站点后端服务 `tools/`、指标 `metrics/`、部署 `deploy/` | docs, 19, 46, tools, metrics, deploy |

约定：

- 数据统一放仓库根 `data/`（见 [../data/README.md](../data/README.zh-CN.md)），本目录不放数据文件（仅保留少量小型测试夹具）。
- 模块内旧数据路径通过 `data/link_manifest.json` + `scripts/setup_data_links.py` 兼容。
- 各模块 README 保留在模块目录内；总览见 [../docs/MODULE_MAP.md](../docs/MODULE_MAP.md)。

[返回项目首页](../README.zh-CN.md) · [维护说明](../docs/MAINTENANCE.zh-CN.md)
