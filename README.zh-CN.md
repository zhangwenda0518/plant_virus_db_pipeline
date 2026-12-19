<p align="right"><a href="README.md">English</a> · <strong>简体中文</strong></p>

# PVDP · 植物病毒数据库平台

PVDP 将植物病毒记录、分类信息、研究文献和病害资料汇集到同一份病毒档案中。你可以按名称查找病毒、浏览不同数据集，也可以在线分析自己的数据。阅读报告时，可以区分**本次提交数据的计算结果**与**已有研究报道的观察结果**。

**[进入平台](https://plantvirusdb.top/)** &nbsp;·&nbsp; [查看完整示例](https://plantvirusdb.top/examples/) &nbsp;·&nbsp; [使用指南](https://plantvirusdb.top/help/) &nbsp;·&nbsp; [开发者文档](https://plantvirusdb.top/help/api.html)

![公共数据库、分类资料与文献汇入病毒档案，用户可通过网页、报告和程序接口查阅记录并追溯来源。](publication/pvdp-release/readme-overview.zh-CN.svg)

## 按需求查找入口

| 我想做什么 | 从哪里开始 |
| :--- | :--- |
| 按名称查找病毒，核对名称与标识符 | [病毒档案](https://plantvirusdb.top/viruspage/) |
| 比较不同数据集的收录范围 | [数据浏览](https://plantvirusdb.top/explore/) · [数据规模与统计口径](publication/pvdp-release/COUNTS.md) |
| 查看适合自己数据的在线工具 | [分析工作台](https://plantvirusdb.top/analyze/) |
| 向智能体提问，核查回答引用的来源 | [智能体工作区](https://plantvirusdb.top/agent/) · [隐私与数据处理](https://plantvirusdb.top/help/agent-privacy.html) |
| 查找可下载的文件和资源说明 | [数据下载](https://plantvirusdb.top/download.html) |

**第一次使用？** 可以直接打开[已完成的分析报告](https://plantvirusdb.top/examples/)，无需新建任务。如果只想了解如何核对证据，可先看[引文核查示例](https://plantvirusdb.top/help/saved-result.html)，判断两个来源链接是否指向不同的论文。

## 选择访问方式

| 接口 | 适用场景 |
| :--- | :--- |
| [REST API](https://plantvirusdb.top/api/v1/) | 在脚本或应用中查阅数据目录。接口定义见 [OpenAPI 说明](https://plantvirusdb.top/api/v1/openapi.json)。 |
| [MCP 与智能体技能包](https://plantvirusdb.top/help/api.html#clients) | 获取公开客户端、使用说明和校验值。已核验的公开版 MCP 列出 13 个工具，开发分支中的新增工具不一定包含在下载包内。 |

## 版本与复现

**在线网站、软件和各数据集分别更新。** 引用统计数字时，请记录数据集名称、计数单位、版本或访问日期，以及对应的软件标签或提交号。[文档发行版](https://github.com/zhangwenda0518/plant_virus_db_pipeline/releases/tag/pvdp-docs-2026.12.19) 不包含冻结数据库，也不等同于完整的服务器软件。引用归档包中的数字前，请先核对[统计勘误](publication/pvdp-release/COUNTS.md)。

[网站更新](https://plantvirusdb.top/help/releases.html) · [发行记录](https://github.com/zhangwenda0518/plant_virus_db_pipeline/releases) · [项目变更日志](CHANGELOG.md)

<details>
<summary><strong>仓库结构与部署范围</strong></summary>

- **源码（`src/`）：** 分为四层 —— [src/db_builder/](src/db_builder/)（植物序列数据库构建）、[src/knowledge/](src/knowledge/)（知识库构建）、[src/tools/](src/tools/)（分析工具）、[src/web/](src/web/)（网站搭建：静态站 `src/web/site/`、REST API 网关、探索枢纽与部署配置）。
- **数据层（`data/`）：** 参考数据集、站点运行数据（`data/site/`）、基因组注释、结构、文献及各模块数据，详见 [data/README.md](data/README.md)。
- **说明文档（`docs/`）：** 平台架构、模块索引、迁移说明与技术报告，详见 [docs/README.md](docs/README.md)。
- **依赖：** [Python 依赖清单](requirements.txt)、[Pixi 环境配置](pixi.toml) 和[版本锁定文件](pixi.lock) 描述软件依赖，不是完整部署包。
- **运行环境：** 在线服务使用 Linux、Python 3.10–3.12、Flask、Dash、FastAPI、SQLite 和 Qdrant。Nginx 负责 HTTPS，systemd 管理服务。自行部署还需准备数据、服务配置、凭据和相应的第三方授权。
- **出版材料：** [公开文档目录](publication/pvdp-release/) 提供引用、统计及许可说明。开发目录中的数据不等同于经过审核的正式快照。

[查阅旧版模块目录、部署记录与历史更新](https://github.com/zhangwenda0518/plant_virus_db_pipeline/blob/5efb747cd32b4bcd6c96f0c55401a3f407549a47/README.md#L36)。仅供追溯，以当前文档为准。

</details>

## 引用与使用许可

引用软件时请使用[标准引用文件](CITATION.cff)，引用网站时请参考[平台引用说明](https://plantvirusdb.top/citation.html)。使用外部数据时，还需单独引用原始提供方。

PVDP 原创代码采用 [MIT 许可证](LICENSE)。第三方数据、照片、文献和模型不自动适用该许可，具体请查阅[资源使用说明](publication/pvdp-release/RIGHTS.md)和[数据许可政策](https://plantvirusdb.top/license.html)。
