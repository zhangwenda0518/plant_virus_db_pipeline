# Plantwise 图片归档说明（2026-12-07）

`plantwise_harvest/images/` 已清理为**只含线上植物病毒症状图 524 张**。

- 原有：5,452 个文件
- 保留：**524**（= `plantwise_virus_images.jsonl` 402 + `plantwise_disease_images.jsonl` 122）
- 归档：**4,928** 个文件 → `E:\网站备份\20261207_plantwise_nonvirus\`
- 校验：逐文件复制后 MD5 + 大小比对，再删源；**0 错误**
- 清单：`E:\网站备份\20261207_plantwise_nonvirus\manifest.jsonl`（4,928 行）
- 说明：`E:\网站备份\20261207_plantwise_nonvirus\README.md`

分类去向：

| 分类 | 数量 |
|---|---:|
| `nonvirus_pdf` 害虫/真菌/细菌/线虫等 | 627 |
| `no_virus_label` 标题/图注无法归属病毒 | 1,929 |
| `small_or_lowres` <200px 或 <15KB | 2,094 |
| `page_scan` 10.5555 整页扫描 | 208 |
| `plant_virus_review` 待人工确认 | 23 |
| `animal_nonplant` 动物/非植物宿主 | 6 |
| `orphan` JSONL 无记录 | 41 |

注意：`plantwise_images.jsonl` 仍是历史采集日志，被移动记录的 `image` 路径已不在
`images/` 下；线上建库只读 `plantwise_virus_images.jsonl` 和
`plantwise_disease_images.jsonl`，这 524 张未动。`external_images/`（97 条/18 文件）
是未并入的外部资料图，本次未移动。
