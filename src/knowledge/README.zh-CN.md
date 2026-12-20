<p align="right"><a href="README.md">English</a> · <strong>简体中文</strong></p>

# knowledge — 知识库构建

| 子模块 | 原目录 | 职责 |
| :--- | :--- | :--- |
| `rag/` | 6.knowledge_rag | 文献知识检索与 RAG 问答（关键词引擎 + 全栈 RAG：Qdrant/Embedding/Rerank） |
| `literature_tracker/` | 7.literature_tracker | 多源文献抓取、AI 结构化摘要与每日报告 |
| `symptom_harvest/` | 21.symptom_harvest | 症状照片与症状描述扩增采集 |
| `disease_entities/` | 31.disease_entities | 病害实体与证据层（PVDB-D） |
| `quarantine_registry/` | 34.quarantine_registry | 植物病毒检疫法规注册表与寄主树 |
| `sirna_antiviral/` | 37.sirna_antiviral | siRNA/RNAi 抗病毒关联层 |
| `virus_descriptions/` | 39.virus_descriptions | DPVweb 全文接入 |
| `virus_profiles/` | 40.virus_profiles | 病毒全档五模块聚合 |
| `literature_gapfill/` | 47.literature_gapfill | 文献补缺管线（抓取全文、抽取症状/宿主/媒介候选） |
| `outbreak_context/` | 51.outbreak_context | 疫情上下文采集（官方报告/警报/信号分层） |

知识库数据位于 `data/site/`、`data/modules/{rag,literature_tracker,symptom_harvest,disease_entities,quarantine_registry,sirna_antiviral,literature_gapfill,outbreak_context}/`。

[返回项目首页](../../README.zh-CN.md) · [维护说明](../../docs/MAINTENANCE.zh-CN.md)
