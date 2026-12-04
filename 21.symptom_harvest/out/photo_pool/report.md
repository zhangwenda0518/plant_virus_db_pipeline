# photo_pool 抓取报告

- 生成时间：2026-11-18 14:28:30
- 运行参数：`{"limit": 100, "shard": "0/1", "resume": true, "max_seconds": 900, "max_images": 2000, "report": false, "no_report": true}`
- 候选池：`batch/photo_urls.json`；审计：`20.coverage_audit/out/audit_20261118/coverage_matrix.tsv`
- 抓取口径：每物种 ≤6 条 URL，每物种 ≤2 图，≥40KB，robots + 每站 ≤1 QPS，全局 ≤3 并发
- 证据状态：全部为 `candidate`（未人工复核、未并入主图库）

## 数字

| 项 | 值 |
|---|---|
| 处理物种数（本批） | 98 |
| 页面请求数 | 365 |
| 页面成功数 | 5 |
| 累计命中物种（含此前试跑） | 6 |
| 本批新命中物种 | 5 |
| 累计物种命中率 | 6.1% |
| 图片数（清洗后） | 9 |
| 页面命中率 | 1.4% |
| 图片总大小 | 3.2 MB |
| 去重后物种数 | 6 |
| 植物口径现有照片物种 | 546 |
| 新增物种（相对现有照片） | 6 |
| 新增后植物口径物种合计 | 552 |

## 按站点分布

| 站点 | 图片数 |
|---|---|
| bsppjournals.onlinelibrary.wiley.com | 3 |
| gd.eppo.int | 2 |
| badegewaesser.ages.at | 2 |
| www.hortidaily.com | 1 |
| www.frontiersin.org | 1 |

## 失败原因 Top

| 原因 | 次数 |
|---|---|
| robots | 87 |
| caption_reject | 68 |
| http_403 | 68 |
| no_figures | 46 |
| error | 40 |
| timeout | 17 |
| not_html | 15 |
| http_404 | 7 |
| host_skip | 5 |
| too_small | 2 |
| http_202 | 2 |
| http_401 | 2 |
| http_500 | 1 |

- 去重后页面尝试：365

## 抽检（全部 9 张）

1. **Bhendi yellow vein India virus**
   - 文件：`21.symptom_harvest/out/photo_pool/img/pp_bhendi_yellow_vein_india_v_dbf6077665.jpg`（1024x1365，215KB，sha1=4120ff542ff24769）
   - 站点：gd.eppo.int
   - 图注：Bhendi yellow vein mosaic virus symptoms Courtesy: Thirunarayanan P
   - 来源页：https://gd.eppo.int/taxon/BYVMV0/photos
   - 摄影/许可：Thirunarayanan P / All Rights Reserved
   - 许可说明：页面级版权/许可文本，非逐图授权；使用前需按来源页核实
   - 复核提示：EPPO 图库，页面标注 All Rights Reserved，使用需按 EPPO 条款联系摄影者
2. **Bhendi yellow vein India virus**
   - 文件：`21.symptom_harvest/out/photo_pool/img/pp_bhendi_yellow_vein_india_v_2de33dd919.jpg`（1024x1365，169KB，sha1=521992b44abbea96）
   - 站点：gd.eppo.int
   - 图注：Symptoms of Bhendi yellow vein mosaic virus Courtesy: Parthasarathy Seethapathy
   - 来源页：https://gd.eppo.int/taxon/BYVMV0/photos
   - 摄影/许可：Parthasarathy Seethapathy / All Rights Reserved
   - 许可说明：页面级版权/许可文本，非逐图授权；使用前需按来源页核实
   - 复核提示：EPPO 图库，页面标注 All Rights Reserved，使用需按 EPPO 条款联系摄影者
3. **pea necrotic yellow dwarf virus**
   - 文件：`21.symptom_harvest/out/photo_pool/img/pp_pea_necrotic_yellow_dwarf__e3398a72cb.jpg`（470x625，266KB，sha1=30e11a0a77241a56）
   - 站点：badegewaesser.ages.at
   - 图注：Im Vordergrund eine mit dem Pea necrotic yellow dwarf virus (PNYDV) infizierte Winterackererbse, im Hintergrund gesunde Erbsenpflanzen
   - 来源页：https://www.ages.at/pflanze/pflanzengesundheit/schaderreger-von-a-bis-z/pea-necrotic-yellow-dwarf-virus-nanovirus
   - 摄影/许可：— / © 2026 Österreichische Agentur für Gesundheit und Ernährungssicherheit G
   - 许可说明：页面级版权/许可文本，非逐图授权；使用前需按来源页核实
   - 复核提示：德语图注，无显式英文症状词；症状词来自病毒名（necrotic/yellow），但图是感染株/健康株田间对比，需人工复核
4. **pea necrotic yellow dwarf virus**
   - 文件：`21.symptom_harvest/out/photo_pool/img/pp_pea_necrotic_yellow_dwarf__4ccc2b3c82.jpg`（470x625，212KB，sha1=43124920b5f78a0f）
   - 站点：badegewaesser.ages.at
   - 图注：Im Vordergrund eine mit dem Pea necrotic yellow dwarf virus (PNYDV) infizierte Ackerbohne, im Hintergrund gesunde Pflanzen
   - 来源页：https://www.ages.at/pflanze/pflanzengesundheit/schaderreger-von-a-bis-z/pea-necrotic-yellow-dwarf-virus-nanovirus
   - 摄影/许可：— / © 2026 Österreichische Agentur für Gesundheit und Ernährungssicherheit G
   - 许可说明：页面级版权/许可文本，非逐图授权；使用前需按来源页核实
   - 复核提示：德语图注，无显式英文症状词；症状词来自病毒名（necrotic/yellow），但图是感染株/健康株田间对比，需人工复核
5. **sophora yellow stunt virus**
   - 文件：`21.symptom_harvest/out/photo_pool/img/pp_sophora_yellow_stunt_virus_2d6af9a8c0.jpg`（2071x642，505KB，sha1=03bf0ad6c4b1e129）
   - 站点：bsppjournals.onlinelibrary.wiley.com
   - 图注：FIGURE 1 Open in figure viewer PowerPoint Symptoms in aromatic herbs and medicinal plants naturally infected with sophora yellow stunt virus (SYSV) and symptoms of agroinoculated plants. (a) Chlorotic spots, upward leaf curling and leave thickening in parsley (isolate 123J); (b) top yellowing, dwarf
   - 来源页：https://bsppjournals.onlinelibrary.wiley.com/doi/10.1111/ppa.13740
   - 摄影/许可：Maryam Esmaeili / © 2026 British Society for Plant Pathology © 2026 British Society for Pl
   - 许可说明：页面级版权/许可文本，非逐图授权；使用前需按来源页核实
   - 复核提示：出版方多面板图（A–D），非单张田间照，需人工复核
6. **parsley severe stunt associated virus**
   - 文件：`21.symptom_harvest/out/photo_pool/img/pp_parsley_severe_stunt_assoc_2f53fc8dae.jpg`（600x450，146KB，sha1=b2a6e53118d266bb）
   - 站点：www.hortidaily.com
   - 图注：Figure 1: Nanovirus-infected parsley (sample 40Ba) showing stunting and general yellowing collected from a farm in the Kerman province of Iran.
   - 来源页：https://www.hortidaily.com/article/9197091/first-report-of-parsley-severe-stunt-associated-virus-in-iran/#1
   - 摄影/许可：— / —
   - 复核提示：新闻站转载图，许可未标注，需人工复核
7. **jujube yellow mottle-associated virus**
   - 文件：`21.symptom_harvest/out/photo_pool/img/pp_jujube_yellow_mottle_assoc_764674d163.webp`（1000x1812，1190KB，sha1=954fbab6712f2ebb）
   - 站点：www.frontiersin.org
   - 图注：Symptoms of jujube infected with jujube yellow mottled-associated virus (JYMaV), on leaves (B,C) , fruit spurs (E,F) , mature and young fruits (H,I) , comparing with healthy leaf (A) , fruit spur (D) , and mature fruit (G) .
   - 来源页：https://www.frontiersin.org/journals/microbiology/articles/10.3389/fmicb.2019.01417/full#1
   - 摄影/许可：Yang, Caixia / © 2019 Yang, Zhang, Han, Fu, Di Serio and Cao
   - 许可说明：页面级版权/许可文本，非逐图授权；使用前需按来源页核实
   - 复核提示：多面板图（A–I），需人工复核
8. **Actinidia chlorotic ringspot-associated virus**
   - 文件：`21.symptom_harvest/out/photo_pool/img/pp_actinidia_chlorotic_ringsp_41bcfcf653.jpg`（1000x876，221KB，sha1=86d698b6e5913130）
   - 站点：bsppjournals.onlinelibrary.wiley.com
   - 图注：Figure 1 Open in figure viewer PowerPoint Symptoms on leaves of Actinidia chinensis and Nicotiana benthamiana infected by Actinidia chlorotic ringspot-associated virus (AcCRaV). Ringspots (A), vein yellowing (B) and chlorotic spots (C) on leaves of the kiwifruit plant used for deep sequencing of a c
   - 来源页：https://bsppjournals.onlinelibrary.wiley.com/doi/full/10.1111/mpp.12421
   - 摄影/许可：Yazhou Zheng / © 2026 British Society for Plant Pathology © 2026 British Society for Pl
   - 许可说明：页面级版权/许可文本，非逐图授权；使用前需按来源页核实
   - 复核提示：多面板图（A–I），需人工复核
9. **Actinidia chlorotic ringspot-associated virus**
   - 文件：`21.symptom_harvest/out/photo_pool/img/pp_actinidia_chlorotic_ringsp_ee5bf77c1a.png`（500x438，358KB，sha1=26d749f6d2e749b1）
   - 站点：bsppjournals.onlinelibrary.wiley.com
   - 图注：Figure 1 Open in figure viewer PowerPoint Symptoms on leaves of Actinidia chinensis and Nicotiana benthamiana infected by Actinidia chlorotic ringspot-associated virus (AcCRaV). Ringspots (A), vein yellowing (B) and chlorotic spots (C) on leaves of the kiwifruit plant used for deep sequencing of a c
   - 来源页：https://bsppjournals.onlinelibrary.wiley.com/doi/full/10.1111/mpp.12421
   - 摄影/许可：Yazhou Zheng / © 2026 British Society for Plant Pathology © 2026 British Society for Pl
   - 许可说明：页面级版权/许可文本，非逐图授权；使用前需按来源页核实
   - 复核提示：多面板图（A–I），需人工复核

联系表：`D:/桌面/C-host_classify/plant_virus_db_pipeline/21.symptom_harvest/out/photo_pool/contact_sheet.jpg`

## 照片通道天花板判断

按本批 Top 100（ref_records 降序）实测：
- 物种命中率 6.1%（6/98），页面命中率 1.4%（5/365 次页面尝试）；
- 主要损耗是结构性的：robots=87, caption_reject=68, http_403=68, no_figures=46, error=40, timeout=17。
- robots/403 属于站点条款与反爬拦截（未绕过）；no_figures/not_html 说明候选 URL 大量是摘要页、PDF、书目记录；caption_reject 说明图注没有同时点名病毒与症状。
- 结论：**该候选池对“顶级高文献量物种”的照片通道上限约 5–8% 物种命中**，继续扩到 Top 500 预计只能再拿 15–35 个物种（且 Top 段更偏付费墙期刊，命中率可能更低）；全池 4,299 个 gap 物种的理论上限也不宜按线性外推，乐观估计 150–300 个物种。
- 要提高天花板，需要换通道（EPPO/Wikimedia/推广站图库、OA 全文 PMC、PDF 渲染），而不是放宽图注/质量闸门。

## 未完成 / 限制

- 按任务中途约束，只执行 Top 100；Top 500 与 1,000 未执行（时间/产出比不划算）。
- 原始 manifest 15 条，清洗为 9 张 / 6 物种：每物种 ≤2、sha1 去重，并剔除 1 张 PLOS 组培筛选图（图注里的 mosaic 来自病毒名，不是症状描述）。
- 脚本已改为“先剥离病毒名词再匹配症状词”，避免 mosaic/necrotic/stunt 病毒名自带症状词造成假阳性；此前已下载的 7 张保留，其中德语图注的豌豆图依赖病毒名词，已标注 `caption_gate_note` 待人工复核。
- 部分站点 robots 禁止（sciencedirect / www.apsnet.org / researchgate 等）或 403，未绕过。
- 图注/摄影/许可为页面文本抽取，可能为空；所有条目仍需人工复核后才能进主图库。
- 候选页面本身不是图片授权，manifest 保留了来源页与图注。
