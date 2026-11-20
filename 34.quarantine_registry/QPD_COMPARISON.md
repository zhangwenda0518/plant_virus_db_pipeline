# QPD 对照：我们缺什么、补什么、不追什么

对照对象：QPD（Quarantine Pest Database, NAR 2026, https://qpests.insect-genome.com）。
**QPests 作为 27 个 NPPO 的条目索引；6 个核心辖区仍逐条来自官方法律/项目原文；索引与原文不一致时以官方文件为准。**

## 1. 规模对照

| 维度 | QPD | 我们的 virus regulatory registry |
|---|---|---|
| 范围 | 9,849 个检疫害虫 taxon，含 808 个 Viruses/Viroids | 1,954 条法规条目，568 个病毒/类病毒 |
| 国家/地区 | 231 个国家/地区（首页 2026-11-17；论文/旧版常写 232） | 33 个辖区注册；33 个 entry-level（6 个核心 + 27 个 NPPO）；32 个国家有条目级数据 |
| 病毒法规条目 | 未给出病毒条目级总数；病毒分类 808 | 1,954 条，全部带 source_url/section；27 国 QPests 行带法规文件或索引 URL |
| 寄主 | 7,666 种寄主植物 + 分类树 | 1,785/1,954 条有寄主计数（来自本库 host range） |
| 分布 | EPPO + GBIF，国家/州级 | 1,765/1,954 条有本库 GenBank 报告国家计数；另有 94 国“报告病毒”Top 40 |
| 基因组/转录组 | 2,057 / 4,877（全品类；病毒子集 **223 基因组 / 125 转录组**） | 8,787 非冗余参考基因组、64,060 条完整 GenBank 记录；单位不同，不能直接相减 |
| DNA barcode | 1,311,846（全品类；病毒为 **0**） | 不建设；病毒 barcode 不适用 |
| 形态/照片 | 4 条病毒形态、19,364 张害虫照片 | 不建设；我们已有症状照片/病毒实体页 |
| 空间模型 | 21,747 张 MaxEnt 适生图（4,350 害虫；病毒仅 13 张分布图） | 已做 30 病毒优先级 + 依赖预检；当前 blocked，不伪造模型 |
| 页面 | Pest / Country / Host plant / Tools | `/alerts/#regulatory`、`/country/`（33 辖区矩阵）、`/hosts/`、`/viruses/`（4,966 实体目录）、`/virus/<name>`（At a glance + 页内导航 + 深度 tabs） |

**口径提醒（重要）**：QPD 的 **808** 是“检疫害虫库中的 Viruses/Viroids taxa”；我们的 **568** 是法规 registry 的唯一病毒/类病毒名，**4,966** 是 `/viruses/` 的植物范围实体目录（含未分类工作名/NCBI 名，不是“全球已命名病毒总数”）。三者不是同一集合，不能直接说谁多谁少。真正可比的是：**法规病毒 taxa 568 vs 808**（QPD 国家覆盖更广），以及**基因组记录 223 vs 8,787 非冗余参考基因组/64,060 完整记录**（单位不同，需按“记录/实体/参考基因组”分别看）。

**QPests 808 的构成（2026-11-18 复核）**：795 条 viral + 13 条非病毒混入；viral 中 790 条植物病毒/类病毒 + 5 条动物/昆虫病毒（Bombyx mori cypovirus 1、Kashmir bee virus、Sacbrood virus、Sheeppox virus、Infectious flacherie virus）。按 canonical 去重后为 **606 个植物病毒 taxa**。本库物种目录匹配 **711/808**（702 exact + 9 alias；739 条能解析到 canonical），**79 个植物病毒 taxa 无本地实体**（41 个种/株系 + 38 个属）。法规 registry 与 606 个植物病毒 canonical 的交集为 **465**，即 **141 个 QPests 植物病毒 taxa 不在 33 个辖区名单中**——这是“QPests 全球 taxa”与“33 辖区法规 registry”的口径差异，不是漏抓。

## 2. QPD 强、我们弱的地方

1. **国家覆盖**：QPD 231 国（首页）/论文常写 232；我们 33 个辖区全部 entry-level（6 个核心 + 27 个 NPPO），32 个国家有条目级数据。QPD 的 231 国覆盖仍更广。
2. **寄主植物**：QPD 有 7,666 寄主 + 分类树；我们已建 3,290 寄主 / 226 科的树（NCBI taxdump + 本库 host range），规模仍小于 QPD。
3. **形态/照片**：QPD 有形态描述与害虫照片；病毒场景不适用，但“症状照片”我们已有。
4. **Barcode/组学入口**：QPD 有 BLAST 与 NCBI/BOLD 链接；我们选择链到本库更深的数据。
5. **空间适生区**：QPD 有 MaxEnt；我们暂缺，但 QPD 病毒子集只有 13 张，优先级低。

## 3. 我们强、QPD 弱的地方

1. **法规条文的 provenance**：6 个核心辖区逐条来自官方法律/项目原文；27 个 NPPO 每条保留 QPests 索引 URL、原始 status、year 与法规文件；QPD 页面本身不提供同等字段级 provenance。
2. **病毒深度**：9,183 参考基因组、211k 序列、83k 引物、结构/基因/EVE；QPD 病毒子集 223 基因组、54 转录组。
3. **证据层**：131 条 quote-level evidence + 自动检查；QPD 没有等价证据审计。
4. **覆盖矩阵**：5,098 物种 × 10 维度；QPD 没有同等颗粒度的“缺口”视图。
5. **API**：OpenAPI + 40+ 数据集；QPD 以页面为主，API 面很薄。
6. **数据边界**：我们明确“缺失 ≠ 非管制”“法规 ≠ 疫情”；QPests 只用于 27 国索引，原文/官方补录优先。

## 4. 这次补了什么

- 法规条目加 **family / genus / order**（MSL41 对齐）；
- 加 **host_count / host_examples**（本库 host range）；
- 加 **report_country_count / report_countries_top / report_total**（本库 GenBank Geo_Location，非 QPD）；
- 加 **freshness**（fresh ≤2y / regular ≤5y / stable >5y / unknown）；
- 新增 `virus_country_reported.json`：94 国“本库报告病毒 Top 40”，用于 `/country/` 的 “Reported in our sequence data”；
- `/alerts/#regulatory` 表格显示 family、hosts、countries、freshness；
- 国家页增加“本库序列记录”区块与 KPI，并改为 **管制 / 报告 / 通知三栏**；
- 新增 `/qpd/` QPD benchmark 层：808 个 QPD Viruses/Viroids taxa、231 国来源索引、84 国有法规文件、147 国 N/A；QPD 状态不合并进官方法规 registry；
- 新增 `/hosts/` 寄主植物树：3,290 hosts / 226 families / 15,150 host–virus links，Cultivated/Wild + 四类作物；
- 新增 **27 个 NPPO entry-level 层**：`harvest_qpests.py` 抓取 QPests `Viruses/Viroids` 分类（1,340 条），`import_qpests.py` 过滤非植物病毒、映射状态、去重，并与 COL/ZAF/SAU/PAK/KEN 官方补录合并（1,606 条）；注册表从 348 条 / 237 名 / 6 辖区提升到 1,954 条 / 568 名 / 33 辖区；
- 新增 `maxent_pilot.py`：30 个优先病毒 + 依赖/数据预检；当前 `MAXENT_PILOT_BLOCKED`，不伪造模型；
- China 2021 年第 413 号公告（ToBRFV、MDMV）与 2024 年第 845 号公告（CLVd、HPWMoV、PCFVd、TCDVd、ToLCNDV）已逐条纳入；
- `/country/` 新增 33 辖区覆盖矩阵（own entries / reported / events / coverage / last checked），可筛选与 CSV 导出；
- `/hosts/` 新增 Top host families 与 `?q=` 可分享检索深链；病毒实体页加入 Host tree 入口。

## 5. 下一步（按优先级）

1. ~~扩 entry-level 国家~~：27 个 NPPO 已全部 entry-level（QPests 索引 + 官方补录）；韩国仍为 APQA 禁止病原名单 partial（2 条），后续可补管理/RNQP 名单。
2. ~~植物寄主分类树~~：已完成 `/hosts/`（NCBI taxdump + host_name_bridge + 作物规则）；后续可细化作物规则与野生判定。
3. ~~国家页三栏~~：已完成 `/country/` 的管制 / 本库报告 / 通知三栏。
4. **MaxEnt 试点**：已完成优先病毒选择与预检；下一步补 occurrence 坐标 + 气候栅格 + `elapid`/`rasterio`/`geopandas` 后再跑模型。
5. **不追**：全品类 9,849、1.3M barcode、害虫形态/照片；这些与植物病毒定位不匹配。

## 6. 数据边界

- QPD 的数字来自其论文/站点；QPests 仅作为 27 个 NPPO 的条目索引，核心 6 国仍用官方法律/项目原文。
- 我们 1,954 条中 1,824 条匹配到本库病毒名；130 条 raw/unmatched 保留（组名、旧名、未收录种名）。
- 缺失条目表示“尚未整理”，不是“非管制”。
