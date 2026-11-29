# 照片换通道 v2 报告（Wikimedia Commons + Europe PMC OA）

- 生成时间：2026-11-18 17:02:58
- 队列：`D:\桌面\C-host_classify\plant_virus_db_pipeline\20.coverage_audit\out\gap_fill_20261118\high_value_queue.tsv`，limit=148，offset=0
- 照片候选池：4420 个无照片物种；本次队列中 127 个在候选池内
- 质量闸门：≥40KB、可解码、最短边 ≥300、饱和度均值 ≥0.15；每物种最多 2 张；全局并发 3，单站点 ≤1 QPS
- 许可证策略：CC0/PD/CC BY/CC BY-SA/CC BY-NC/GFDL/OGL 入库；ND 与许可证缺失不入库
- 图片目录：`21.symptom_harvest/out/photo_v2/img`；总字节 1.6 MB

## 1. 命中总览

| 指标 | 数值 |
|---|---:|
| 处理物种数 | 148 |
| 实际检索物种数 | 146 |
| 非物种占位跳过 | 2 |
| 有图物种数 | 9 |
| 图片记录数 | 11 |
| 唯一图片文件数 | 8 |
| Wikimedia 图片 | 0 |
| Europe PMC 图片 | 11 |
| Wikimedia 命中物种 | 0 |
| Europe PMC 命中物种 | 9 |
| 双通道都有图的物种 | 0 |

### Top 20 smoke（协调者指定的先导批次；原任务 Top 50 已包含在全量 148 内）

| 指标 | 数值 |
|---|---:|
| smoke 物种数 | 20 |
| smoke 有图物种 | 2 |
| smoke 图片数 | 2 |
| smoke Wikimedia | 0 图 / 0 物种 |
| smoke Europe PMC | 2 图 / 2 物种 |

## 2. 与现有照片口径对账

- 现有植物口径有照片物种（coverage_matrix：plant_scope=1 且 has_photo=1）：**546**
- 植物口径总物种：4966
- 本次新增物种（不在上述 546 内）：**9**
- 本次新增图片：**11 条记录 / 8 个唯一文件**（同一图跨物种共享时不重复占磁盘）
- 其中也不在 `unified_gallery.json` 的物种：9

新增物种清单（前 40）：

| 物种 | 图片数 | 通道 |
|---|---:|---|
| Badnavirus tessellocitri | 1 | europepmc_oa |
| Begomovirus stanleyi | 1 | europepmc_oa |
| Betasatellite ageraflavinvolutionis | 1 | europepmc_oa |
| Betasatellite gossypimultanense | 1 | europepmc_oa |
| Deltasatellite ipomoeaprimi | 2 | europepmc_oa |
| Dioscorea bacilliform virus | 1 | europepmc_oa |
| Grapevine-associated cogu-like Idaho virus | 1 | europepmc_oa |
| Sweet potato leaf curl deltasatellite | 2 | europepmc_oa |
| Vitivirus gammavitis | 1 | europepmc_oa |

## 3. 许可证分布

| license | 图片数 |
|---|---:|
| CC BY 4.0 | 11 |

## 4. 失败原因

| 通道/原因 | 次数 |
|---|---:|
| europepmc.name_miss | 1708 |
| europepmc.article_name_miss | 805 |
| wikimedia.name_miss | 410 |
| wikimedia.no_hits | 353 |
| europepmc.no_gated_fig | 346 |
| europepmc.symptom_or_part_miss | 179 |
| europepmc.license_reject | 122 |
| europepmc.no_oa_hits | 68 |
| wikimedia.bad_mime | 27 |
| europepmc.no_figures | 14 |
| wikimedia.http_429 | 12 |
| europepmc.hard_negative | 7 |
| europepmc.symptom_miss | 3 |
| europepmc.duplicate_sha1 | 3 |
| europepmc.too_small_bytes | 2 |
| europepmc.min_side_lt_300 | 2 |
| europepmc.license_unknown | 2 |
| europepmc.low_saturation | 1 |
| europepmc.part_miss | 1 |
| wikimedia.download_http_429 | 1 |
| europepmc.chart_like_layout | 1 |
| europepmc.low_color_richness | 1 |
| wikimedia.symptom_or_part_miss | 1 |

说明：`name_miss` 表示图注未点名目标病毒或明确异名；`symptom_or_part_miss` 表示缺少症状词/寄主部位词；`hard_negative:*` 表示图注命中分子实验/图表词；`license_reject`/`license_unknown` 表示许可证缺失或 ND；`too_small_bytes`/`min_side_lt_300`/`low_saturation`/`low_color_richness`/`chart_like_layout`/`undecodable` 为质量闸门；`http_403`/`http_404` 为站点拒绝，未重试、未绕过。

## 5. 抽检（合格池 8 张唯一图；任务要求 12 张，未用低质图凑数）

本次严格闸门后合格池只有 8 个唯一文件（11 条记录，其中 3 条为同一图跨物种共享）。全部唯一图已人工看过，均确认为植株症状照；共享记录指向同一文件，图注分别点名了第二个物种。

拼图：[contact_sheet_12.jpg](contact_sheet_12.jpg)

| # | 物种 | 通道 | 图片 | 图注（截断） | license | 尺寸 | 饱和度 |
|---:|---|---|---|---|---|---:|---:|
| 1 | Begomovirus stanleyi | europepmc_oa | `pmc_PMC12029932_begomovirus_stanleyi_4b07840d3c61.jpg` | Phenotype of SLCMV−infected cassava plants following treatment with SA at 1 and 2 weeks post−treatment. Red ar | CC BY 4.0 | 788x495 | 0.215 |
| 2 | Dioscorea bacilliform virus | europepmc_oa | `pmc_PMC9963457_dioscorea_bacilliform_virus_d57eb8c07668.jpg` | Symptoms caused by badnaviruses on different hosts: ( A ) banana streak virus on banana, ( B ) piper yellow mo | CC BY 4.0 | 780x751 | 0.455 |
| 3 | Betasatellite gossypimultanense | europepmc_oa | `pmc_PMC12193804_betasatellite_gossypimultanense_6660e6a717e4.jpg` | Impact of different betasatellites on symptom development in ToLCNDV-inoculated N. benthamiana plants. Plants  | CC BY 4.0 | 733x335 | 0.396 |
| 4 | Grapevine-associated cogu-like Idaho virus | europepmc_oa | `pmc_PMC12474454_grapevine_associated_cogu_like_idaho_virus_b48ac9347800.jpg` | A 38-year-old ‘Chardonnay’ vine (in the first year of sampling in 2018) exhibiting decline symptoms and found  | CC BY 4.0 | 716x989 | 0.512 |
| 5 | Deltasatellite ipomoeaprimi | europepmc_oa | `pmc_PMC8150397_deltasatellite_ipomoeaprimi_9bf990f55d31.jpg` | Symptoms caused by ( A ) tomato leaf curl New Delhi virus (ToLCNDV), ( B ) Sida golden yellow vein virus (SiGY | CC BY 4.0 | 683x1291 | 0.315 |
| 6 | Deltasatellite ipomoeaprimi | europepmc_oa | `pmc_PMC8150397_deltasatellite_ipomoeaprimi_ee2597d10a7f.jpg` | Symptoms caused by tomato leaf curl New Delhi virus (ToLCNDV) alone or in combination with sweet potato leaf c | CC BY 4.0 | 782x591 | 0.238 |
| 7 | Sweet potato leaf curl deltasatellite | europepmc_oa | `pmc_PMC8150397_deltasatellite_ipomoeaprimi_9bf990f55d31.jpg` | Symptoms caused by ( A ) tomato leaf curl New Delhi virus (ToLCNDV), ( B ) Sida golden yellow vein virus (SiGY | CC BY 4.0 | 683x1291 | 0.315 |
| 8 | Sweet potato leaf curl deltasatellite | europepmc_oa | `pmc_PMC8150397_deltasatellite_ipomoeaprimi_ee2597d10a7f.jpg` | Symptoms caused by tomato leaf curl New Delhi virus (ToLCNDV) alone or in combination with sweet potato leaf c | CC BY 4.0 | 782x591 | 0.238 |
| 9 | Betasatellite ageraflavinvolutionis | europepmc_oa | `pmc_PMC4353908_betasatellite_ageraflavinvolutionis_cfa3b0cca32f.jpg` | Symptoms of plants infected with AEV and AYLCB clones obtained from isolate ACL. Ageratum conyzoides plants in | CC BY 4.0 | 795x833 | 0.522 |
| 10 | Badnavirus tessellocitri | europepmc_oa | `pmc_PMC9963457_dioscorea_bacilliform_virus_d57eb8c07668.jpg` | Symptoms caused by badnaviruses on different hosts: ( A ) banana streak virus on banana, ( B ) piper yellow mo | CC BY 4.0 | 780x751 | 0.455 |
| 11 | Vitivirus gammavitis | europepmc_oa | `pmc_PMC9787950_vitivirus_gammavitis_1170b378f864.jpg` | Different symptoms of infection with GVG and GLRaV3 observed on leaves of indicators Kober 5BB, LN33, Chardonn | CC BY 4.0 | 762x430 | 0.246 |

### 5.1 Wikimedia 通道阳性对照

Top 148 队列 Wikimedia 命中 0，原因是这些高价值物种在 Commons 上没有「图注点名病毒全名/明确异名 + 症状词」的位图（搜索结果大量是论文 PDF、政府公报、模式图）。为确认通道实现本身可用，另用 `Tomato brown rugose fruit virus` 做阳性对照：

- `File:DOI.10.5772.F2.png`，CC BY 3.0，768x396，饱和度 0.441；图注：Tomato brown rugose fruit virus (ToBRFV)-infected tomato (Solanum lycopersicum) plants. (a, d) Brown rugose symptoms developed on fruits. (b, c) yellow spots on fruits. (a, e–g) Mo
- 文件与元数据：`../photo_v2_probe_wikimedia/probe_manifest.json`（不计入 Top 148 补充库）。

结论：Wikimedia 通道可出图；队列 0 命中是目标物种的 Commons 覆盖问题，不是接口/解析失败。下载端偶发 `upload.wikimedia.org` 429，已按站点限速并重试，403/404 不重试、不绕过。

## 6. 口径说明

- `photo_supplement_v2.json` 是独立补充文件，未合并 `unified_gallery.json`，也未改动 `photo_supplement.json`、`global_search_index`、`photos.html`。
- Europe PMC 图片字节实际来自 `/{PMCID}/images` 端点（base64）；`europepmc.org/articles/.../bin/...` 直链当前返回 403，未绕过。
- Wikimedia 图片通过 `Special:FilePath?width=1024` 取缩略图；`upload.wikimedia.org` 原图直链会 429/400，未使用。
- 除任务要求的四项质量闸门外，另加图像护栏：颜色丰富度 `<500` 判为图表，`白底占比 ≥0.45 且颜色丰富度 <900` 判为条形图/热图；本次因此剔除了 Badnavirus fici 的 2 张统计图。
- 所有记录均为 `candidate`，图注、来源页、许可证已落 manifest，供人工复核。
