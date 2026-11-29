# Europe PMC 文献缺口核查报告

- 生成时间：2026-11-18T07:06:12Z
- 数据源：Europe PMC REST /search (resultType=lite, pageSize=3)
- 口径：`n_epmc` 为独立索引字段，**未**写入 `has_literature`；`hit_count` 是查询式的 Europe PMC `hitCount`（题录检索，非全文精读）。
- 覆盖物种：5098

## 1. 总体命中

| 指标 | 数值 |
| --- | --- |
| 纳入统计物种 | 5098 |
| 有命中 | 2655（52.1%） |
| 真实 0 命中 | 2443 |
| 查询失败 | 0 |

## 2. 文献缺口（gap_literature=1）核查

审计标记为缺文献的物种共 **3905** 个，其中 **1515** 个（38.8%）在 Europe PMC 实际有命中，**2390** 个确实 0 命中。

- 植物口径（plant_scope=1 且 gap_literature=1）：3779 个，有命中 1473 个。
- 高价值队列：148 个，有命中 135 个（91.2%），0 命中 13 个。
- 交叉校验：审计中 `gap_literature=0` 的 1193 个物种里，1140 个（95.6%）在 Europe PMC 有命中——说明查询链路有效，0 命中集中在本来就冷门的物种。

## 3. 高价值物种 Top 20（按命中数排序）

| # | 物种 | Family | 优先级 | hit_count | 查询式 | top PMID |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | Begomovirus solanumaustraliaense | Geminiviridae | 125 | 142 | `Tomato leaf curl virus` | 42232924 |
| 2 | Begomovirus stanleyi | Geminiviridae | 204 | 62 | `Sri Lankan cassava mosaic virus` | 41366868 |
| 3 | Allexivirus alphallii | Alphaflexiviridae | 93 | 56 | `Garlic virus A` | 42069825 |
| 4 | Begomovirus capsicummusivi | Geminiviridae | 126 | 35 | `Pepper golden mosaic virus` | AGR:IND609239621 |
| 5 | Cucumber mosaic virus satellite RNA | Unassigned | 139 | 35 | `Cucumber mosaic virus satellite RNA` | PPR:PPR1305936 |
| 6 | Begomovirus abelmoschusenation | Geminiviridae | 116 | 30 | `Okra enation leaf curl virus` | 42662091 |
| 7 | Pelamoviroid maculachrysanthemi | Avsunviroidae | 105 | 30 | `Chrysanthemum chlorotic mottle viroid` | 36436691 |
| 8 | Begomovirus tuberosi | Geminiviridae | 122 | 29 | `Potato yellow mosaic virus` | AGR:IND609464880 |
| 9 | Betasatellite solanisrilankaense | Tolecusatellitidae | 152 | 24 | `Tomato leaf curl betasatellite` | AGR:IND609282830 |
| 10 | Begomovirus caricachinaense | Geminiviridae | 145 | 23 | `Papaya leaf curl China virus` | 39397308 |
| 11 | Elaviroid latensmelongenae | Avsunviroidae | 85 | 23 | `Eggplant latent viroid` | 39407314 |
| 12 | Potyvirus batatalatentis | Potyviridae | 84 | 22 | `Sweet potato latent virus` | 33312101 |
| 13 | Potyvirus helichloromaculae | Potyviridae | 78 | 22 | `Sunflower chlorotic mottle virus` | AGR:IND609246719 |
| 14 | Potyvirus ornithogalitessellati | Potyviridae | 82 | 20 | `Ornithogalum mosaic virus` | PPR:PPR953477 |
| 15 | Apscaviroid betaflavivitis | Pospiviroidae | 93 | 18 | `Grapevine yellow speckle viroid 2` | AGR:IND609516273 |
| 16 | Begomovirus solanumjoydebpurense | Geminiviridae | 176 | 18 | `Tomato leaf curl Joydebpur virus` | 42970160 |
| 17 | Crinivirus rubi | Closteroviridae | 96 | 18 | `Blackberry yellow vein-associated virus` | 39490589 |
| 18 | Tobacco leaf curl virus | Geminiviridae | 77 | 18 | `Tobacco leaf curl virus` | 21549772 |
| 19 | Begomovirus solanumbangalorense | Geminiviridae | 90 | 17 | `Tomato leaf curl Bangalore virus` | 41379240 |
| 20 | Begomovirus solanumflavuskanchanaburiense | Geminiviridae | 105 | 17 | `Tomato yellow leaf curl Kanchanaburi virus` | 40767482 |

## 4. 命中查询式分布（仅 status=ok）

| query_kind | 物种数 |
| --- | --- |
| ncbi_name_1_title_abs | 1463 |
| ictv_title_abs | 1034 |
| keyword_title_abs | 134 |
| ncbi_name_2_title_abs | 24 |

> 0 命中行的 `query_kind` 记录的是最后一个尝试式（共 2443 行），不代表命中。

## 5. 命中数分布

| hit_count | 物种数 |
| --- | --- |
| 0 | 2443 |
| 1 | 1073 |
| 2-5 | 902 |
| 6-20 | 435 |
| 21-100 | 196 |
| 101+ | 49 |

## 6. 真实 0 命中示例（前 30）

| 物种 | Family | plant_scope | 最后查询式 |
| --- | --- | --- | --- |
| Camellia cryptic virus 1 | Partitiviridae | 1 | `Camellia cryptic virus` |
| New World begomovirus associated satellite DNA | Unassigned | 1 | `New World begomovirus associated satellite DNA` |
| Chilli leaf curl Pakistan alphasatellite | Alphasatellitidae | 1 | `Chilli leaf curl Pakistan alphasatellite` |
| Bhendi yellow vein India betasatellite | Tolecusatellitidae | 1 | `Bhendi yellow vein India betasatellite` |
| Phenuiviridae sp. | None | 1 | `Phenuiviridae sp.` |
| Cuscuta virus 1 | Rhabdoviridae | 1 | `Cuscuta virus` |
| Phlox pilosa virus 1 | Rhabdoviridae | 1 | `Phlox pilosa virus` |
| Solanum betaceum torradovirus 1 | Unassigned | 1 | `Solanum betaceum torradovirus` |
| Cluster bean alphaendornavirus 1 | Endornaviridae | 0 | `Cluster bean alphaendornavirus` |
| Viola verecunda virus 1 | Rhabdoviridae | 1 | `Viola verecunda virus` |
| Mertensia leaf curl virus | Tymoviridae | 1 | `Mertensia leaf curl` |
| Alphaendornavirus oryzae | Endornaviridae | 1 | `Alphaendornavirus oryzae` |
| Allium chinense virus 1 | Rhabdoviridae | 1 | `Allium chinense virus` |
| Persicaria minor virus 1 | Rhabdoviridae | 1 | `Persicaria minor virus` |
| Alphaendornavirus rupifigonis | Endornaviridae | 1 | `Alphaendornavirus rupifigonis` |
| Common ivy rhabdovirus | Rhabdoviridae | 1 | `Common ivy rhabdovirus` |
| Suaeda salsa virus 1 | Rhabdoviridae | 1 | `Suaeda salsa virus` |
| Canadian violet rhabdovirus | Rhabdoviridae | 1 | `Canadian violet rhabdovirus` |
| Hovenia acerba mottle-associated virus | Unassigned | 1 | `Hovenia acerba mottle-associated` |
| Jujube closterovirus 1 | Closteroviridae | 1 | `Jujube closterovirus` |
| Solanum ophiovirus 2 | Aspiviridae | 1 | `Solanum ophiovirus` |
| Alphaendornavirus basellae | Endornaviridae | 1 | `Alphaendornavirus basellae` |
| Okra enation leaf curl betasatellite | Tolecusatellitidae | 1 | `Okra enation leaf curl betasatellite` |
| Logan nepovirus | Secoviridae | 1 | `Logan nepovirus` |
| Colecusatellite solanumpakistanense | Alphasatellitidae | 1 | `Tomato leaf curl Pakistan defective alphasatellite` |
| Alphaendornavirus psophocarpi | Endornaviridae | 1 | `Alphaendornavirus psophocarpi` |
| Opuntia virus 2-DBG_56 | Geminiviridae | 1 | `Opuntia virus 2-DBG_56` |
| Canadian violet rhabdovirus 2 | Rhabdoviridae | 1 | `Canadian violet rhabdovirus` |
| Orthotospovirus hippeflavi | Tospoviridae | 1 | `Orthotospovirus hippeflavi` |
| Emaravirus camelliae | Fimoviridae | 1 | `Emaravirus camelliae` |

## 7. 方法

1. 名称优先级：ICTV 名 → `ncbi_names` 前 2 个（去 strain/isolate 方括号后缀）→ 去 `virus` 尾缀关键词。
2. 字段梯度（默认 `--query-mode precise`）：`TITLE_ABS:"<name>"` → 别名 `TITLE_ABS` → `TITLE:"<name>"` → 关键词 `TITLE_ABS`；每物种最多 3 次查询，命中即停，0 命中不兜底裸引号。
3. 全局 ≤5 QPS、10 worker、30 s 超时、HTTP 429/5xx 最多重试 3 次（不针对 0 命中重试）。
4. 原始响应落盘 `cache/<sha1>.json`，`--resume` 直接复用。

> **为什么默认用 TITLE_ABS 而不是裸引号查询**：Europe PMC 自由文本的引号查询是分词级匹配。实测 `"Oryza sativa alphaendornavirus"` 返回 37 条但 `TITLE_ABS` 为 0；`"Camellia cryptic virus 1"` 返回 19 条，top hit 是一篇 Kaposi 肉瘤论文。裸引号会系统性高估命中，故默认先用标题+摘要的精确名查询；如需严格复现文档梯度，用 `--query-mode spec`。

> 注意：`hit_count` 仍是题录级计数，未做物种名消歧；下游展示建议同时给出 `top_title` 供人工判断。
