# P0–P2 并行执行编排（2026-11-18）

基线快照：`src/tools/coverage_audit/out/audit_20261118/`（5,098 物种，植物口径 4,966）。
所有子任务以该快照为准，不得修改其他子任务的输出目录。

## 共享输入

| 输入 | 路径 |
|---|---|
| 审计矩阵 | `src/tools/coverage_audit/out/audit_20261118/coverage_matrix.tsv` |
| 缺口队列 | `src/tools/coverage_audit/out/audit_20261118/gap_fill/` |
| 症状全量 harvest | `src/knowledge/symptom_harvest/out/sym_merged/symptom_table_patch.json` |
| 照片候选池 | `src/knowledge/symptom_harvest/batch/photo_urls.json` |
| 介体合并库 | `src/tools/plant_insect/virus_vector_merged.json` |
| DPV 正文 | `src/knowledge/rag/databases/dpv_md/*.md` |

## 任务与文件所有权

| 任务 | 负责输出 | 禁止改动 |
|---|---|---|
| A1 审计口径 + 站点数据 | `src/tools/coverage_audit/audit_coverage.py`、`scripts/build_insight_pages.py`、`src/tools/coverage_audit/out/*`（先备份）、`data/site/coverage_*.json`、`data/site/evidence*.json` | 其他任务目录 |
| A2 症状 staging | `data/site/symptom_supplement.json`（新）、`src/tools/coverage_audit/out/supplement/symptom_*`、`src/knowledge/symptom_harvest/apply_symptom_supplement.py`（新） | `data/site/symptom_table.json`（默认只 dry-run） |
| A3 照片 harvest | `src/knowledge/symptom_harvest/harvest_photo_pool.py`（新）、`out/photo_pool/*`、`data/site/photo_supplement.json`（新） | `data/site/global_search_index.json`、gallery |
| A4 EPMC 索引 | `src/tools/coverage_audit/supplement/epmc_index.py`（新）、`out/external/epmc/*` | 主库、data/site |
| A5 EPPO + 介体 backlog | `src/tools/coverage_audit/supplement/eppo_backlog.py`（新）、`out/external/eppo/*`、`out/external/vector/*` | 主库、其他 out 目录 |
| A6 结构 54 | `src/tools/coverage_audit/supplement/structure_backlog.py`（新）、`out/external/structure/*` | 主结构索引 |
| A7 DeepSeek P2 | `src/tools/coverage_audit/supplement/deepseek_p2.py`（新，从 deepseek_search.py 复制并改 OUT）、`out/deepseek_p2/*` | 现有 deepseek/ 目录 |

## 通用规则

1. 所有新增记录必须带 `source_url` + `quote`/`caption` + 抓取时间；没有证据的行不入队。
2. 只写 staging，不直接改主库；需要改主库时先备份、原子替换、默认 dry-run。
3. 网络请求限速：普通站点 ≤2 QPS，EPMC ≤5 QPS，DeepSeek 按脚本默认；失败要重试 1 次后记录，不静默吞掉。
4. 中文路径用 UTF-8；Windows 下用 `python -I` 运行独立脚本，避免本地同名模块污染。
5. 不 commit、不 push、不改 `.gitignore`。
6. 报告必须给出：实际命令、输入行数、输出行数、失败数、抽检结果、未完成项。
