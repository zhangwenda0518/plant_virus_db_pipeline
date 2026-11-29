# Ref.Info 缺陷修复报告

- 输入：`Plant_Virus_Ref.Info.tsv`
- 行数：8782 → 8782（剔除 0 条属级记录）

| 缺陷 | 修复条数 |
|---|---:|
| D1 Category 为空 → 重算 | 0 |
| D2 有 Segment 缺 Segment_std → 规范 | 38 |
| D3 分段无标签 → 标题补段 | 0 |
| D3 分段无标签 → 标注 Segment=unknown（保留原完整性分类） | 29 |
| D4 非分段带段标签 → 翻为 Segmented | 0 |
| D5 属级记录 → 剔除 | 0 |

