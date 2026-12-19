# Log

## [2026-11-05] ingest | PlantVirusWiki v0.1 骨架初始化
- 数据底座：ref_lit_batch 2026-11-05 批次（6,636 病毒 / 353,252 病毒×论文 / 摘要覆盖 90.6%）
- 首个示例页：[[Tobacco-mosaic-virus]]（用真实检索数据填充）

## [2026-11-05] ingest | 批量骨架页生成
- build_skeleton.py：生成 6,635 个骨架页，保留既有实页 1 个（Tobacco-mosaic-virus），index.md 重建
- 修复两处 slug 冲突：同名不同 taxid 加 taxid 后缀；Windows 大小写不敏感撞名（如 Pecan/pecan）同样加后缀

## [2026-11-05] lint | 数据收敛确认
- ref_lit_batch 审计3 归零（0/6,636 不一致），终版 83,658 行（污染记录已在审计轮剔除重跑）
- 骨架页计数与 summary.tsv 对账通过（CMV 4,355 等已随修正版刷新）
