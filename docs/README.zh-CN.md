<p align="right"><a href="README.md">English</a> · <strong>简体中文</strong></p>

# PVDP 说明文档

本目录集中存放项目级说明文档。网站页面与帮助文档仍在 `src/web/site/`（其中 `src/web/site/help/` 为用户/开发者指南）；这里放仓库架构、模块索引、迁移记录与各专题报告。

| 文档 | 内容 |
| :--- | :--- |
| [ARCHITECTURE.md](ARCHITECTURE.md) | 五层目录结构、分层边界、运行时路径约定与部署变更 |
| [MODULE_MAP.md](MODULE_MAP.md) | 52 个原编号模块 → 新路径/分层对照表 |
| [MIGRATION_2026-12-19.md](MIGRATION_2026-12-19.md) | 2026-12-19 结构重组记录、兼容链接与验证结果 |
| [TECHNICAL_REPORT.md](TECHNICAL_REPORT.md) | 平台技术报告（历史版本，模块路径以本目录文档为准） |
| [SCRIPTS_OVERVIEW.md](SCRIPTS_OVERVIEW.md) | 全仓脚本总览（历史版本） |
| [PVDP_Methods_20261210.md](PVDP_Methods_20261210.md) / [.pdf](PVDP_Methods_20261210.pdf) | 方法与数据口径说明 |
| [DATA_SOURCES_20261212.md](DATA_SOURCES_20261212.md) | 数据来源清单 |
| [REF_ANNOTATION.md](REF_ANNOTATION.md) | 参考序列注释说明 |
| [SITE_README.md](SITE_README.md) | 静态站点（`src/web/site/`）路由与文件结构说明 |
| [SOUL.md](SOUL.md) / [USER.md](USER.md) | 项目原则与运行环境记录 |
| `reports/` | 审计、评估、部署与评审报告 |
| `content/` | 站点内容叠加层素材 |

## 目录

```text
docs/
├── README.md                     # 本文件
├── ARCHITECTURE.md               # 架构说明
├── MODULE_MAP.md                 # 模块迁移对照
├── MIGRATION_2026-12-19.md       # 重组记录
├── TECHNICAL_REPORT.md
├── SCRIPTS_OVERVIEW.md
├── PVDP_Methods_20261210.{md,pdf,docx}
├── DATA_SOURCES_20261212.md
├── REF_ANNOTATION.md
├── SERVER_HEALTHCHECK_20261116.md
├── SITE_README.md
├── SOUL.md / USER.md
├── reports/
└── content/
```

[返回项目首页](../README.zh-CN.md) · [维护说明](../docs/MAINTENANCE.zh-CN.md)
