<p align="right"><a href="README.md">English</a> · <strong>简体中文</strong></p>

# web — 网站搭建

| 子目录 | 原位置 | 职责 |
| :--- | :--- | :--- |
| `site/` | docs/ | 静态站点：门户首页、参考数据库、Explore、病毒档案、帮助文档、工具页 |
| `api_gateway/` | 19.api_gateway | 全站统一只读 REST API（`/api/v1/`）与 Agent Runtime |
| `explore_hub/` | 46.explore_hub | 按维度探索枢纽（`/explore/`） |
| `tools/` | 根 tools/ | 站点后端作业服务（vgv_jobs、analyze_jobs）、站点构建脚本与 i18n 工具 |
| `metrics/` | 根 metrics/ | 平台指标账本与 `data/site/metrics.json` 生成器 |
| `deploy/` | 根 deploy/ + nginx 配置 | nginx/systemd 配置、站点路由与部署脚本 |

- 站点运行数据在 `data/site/`（nginx `/data/` alias 目标；`config.py` 的 `DATA_DIR`）。
- 本地兼容链接 `site/data -> ../../../data/site` 由 `scripts/setup_data_links.py` 维护。
- 部署路径：`/opt/plant_virus_db/plant_virus_db_pipeline/src/web/site` 与 `.../data/site`。

[返回项目首页](../../README.zh-CN.md) · [维护说明](../../docs/MAINTENANCE.zh-CN.md)
