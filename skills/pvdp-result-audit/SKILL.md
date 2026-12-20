---
name: pvdp-result-audit
description: 核对 PVDP 查询、图表、统计报告与下载文件。Check result counts, provenance, citations and artifact status.
keywords: 结果核验,核对结果,统计口径,计数口径,核对行数,预览行数,导出不全,数据溯源,结果去重,文献去重,图表核验,图表误读,任务状态,下载文件核验,结果可信度,result audit,verify counts,check row counts,partial results,chart audit,verify export,task status,check provenance,deduplicate citations
---

按提问语言回答。先说结论，再列依据、范围和未核实项。只检查与问题有关的条目。
Answer in the user's language. Lead with the verdict, evidence, scope and unresolved checks. Use only relevant checks.

- **口径 / Counts** — 标明数据集、工具、快照或检索时间及筛选条件。区分命中总数、返回行、载入预览和筛选后行数；分组数不是记录数。Distinguish species, isolates, papers and records. Never extrapolate from a limited preview or treat unknown totals as zero.
- **去重 / Deduplication** — 按稳定记录 ID 去重，不随意合并同名实体。Normalize DOI case and prefixes, then use PMID where available. Flag conflicting identifiers and possible preprint versions. Report before/after counts only for inspected rows. A matched ID does not verify a paper's conclusions.
- **图表 / Charts** — 核对单位、分母、缺失值、重复类别、计数与求和、截断坐标轴和数据范围。Recompute reported totals from available rows when possible. Label partial results and distinguish missing values from measured zeros.
- **交付 / Artifacts** — 列出任务 ID 和最近一次已知状态。Queued or running is not completed. Distinguish a generated artifact from a preview, a download link and a verified download. Cite only actual tool-returned links or visible file cards. 未检查文件内容时，不声称已验证行数、完整性或校验值。
