# src/web/explore_hub — 按维度探索植物病毒库

把「探索」从**一个病毒的多个模块**改成**按维度组织的多个子页面**：国家、时间段、宿主、分子类型、节段结构、症状、科属、媒介、传播方式、管控方式。单病毒完整内容由 `/viruspage/` 与 `/taxa/` 承载。

**`/explorer/` 已退役（2026-12-06）**：原来的左侧筛选和 `Data / Trends / Variation / Primers / Hosts / Vectors` 标签不再提供；`/explorer/` 301 到 `/explore/`，旧的 `?profile=` / `?ai=` / `?virus=` 深链 302 到 `/viruspage/`，多病毒深链回到 `/explore/`。

## 产物

| 路径 | 作用 |
|:--|:--|
| `build_index.py` | 汇总全库维度计数，输出 `data/site/explore/explore_index.json` 与 `explore_hub.json` |
| `data/site/explore/explore_index.json` | 页面数据（约 0.7 MB；11 个维度 + 管控/检疫附表），各维度页按需加载 |
| `data/site/explore/explore_hub.json` | `/explore/` 枢纽专用摘要（约 4 KB：合计数 + 各维度标题 / 简介 / 前 3 个标签），枢纽页不再下载完整索引 |
| `data/site/explore/explore_dim_<key>.json` | 单维度切片（4 KB–600 KB）：本维度数据 + 合计数 + 其余维度的行数（导航用），维度页只加载自己这一份 |
| `src/web/site/explore/index.html` | `/explore/` 维度枢纽 |
| `src/web/site/explore/countries/index.html` | `/explore/countries/` 国家总览（ISO-3 choropleth + 表） |
| `src/web/site/explore/time/index.html` | `/explore/time/` 时间段总览（按年 / 十年 / 五年，记录量 + 新出现病毒） |
| `src/web/site/explore/hosts/index.html` | 宿主总览 |
| `src/web/site/explore/genome/index.html` | 分子类型总览 |
| `src/web/site/explore/structure/index.html` | 节段 / 非节段总览 |
| `src/web/site/explore/symptoms/index.html` | 症状总览 |
| `src/web/site/explore/taxonomy/index.html` | 科 / 属总览 |
| `src/web/site/explore/vectors/index.html` | 媒介总览 |
| `src/web/site/explore/transmission/index.html` | 传播方式总览 |
| `src/web/site/explore/control/index.html` | 管控方式 + 检疫状态总览 |
| `src/web/site/explore/quarantine/index.html` | 检疫病毒总览（按辖区数排序，含状态与辖区下钻） |
| `src/web/site/explore/app.js` / `style.css` | 共享渲染逻辑（原生 JS + 本地 Plotly，无 CDN） |
| `src/web/explore_hub/dimension.template.html` | 11 个维度页的源模板（放在模块目录，不暴露到 `/explore/`） |

11 个维度页共用同一份 HTML 模板（`dimension.template.html` 的副本）与 `app.js`；路径名决定渲染哪个维度。修改维度页时改模板后重新复制到 11 个子目录。

## 构建

```bash
python src/web/explore_hub/build_index.py
```

脚本读取：

- `data/site/virus_directory.json`：物种、科属、分子类型回退、管控状态、优先级
- `data/site/Plant_Virus_Full.Info.tsv`：国家（`Geo_Location`）、分子类型、节段标签、记录数
- `data/site/host_analysis/virus_host_range.tsv`：宿主
- `data/site/symptom_differential.json`：症状证据
- `data/site/control_strategies.json`：防控策略
- `src/tools/plant_insect/virus_vector_merged.json`：媒介与传播方式
- `data/site/country_names.json`：国家名 ↔ ISO-3

## 口径说明

- **口径统一**：GenBank 派生维度（国家、时间、分子类型、节段结构）只保留 `virus_directory` 的规范物种；目录外的卫星 / 非植物 / 未收录名称在构建时丢弃（当前版本丢弃 1,425 条记录、467 个名称），避免“新出现病毒数 > 库内物种数”。
- **国家**：GenBank `Geo_Location` 去子区（`China: Hainan` → `China`）后按国家聚合；“病毒数”是去重物种数，“记录”是 accession 数。202 个国家/地区有记录，其中 184 个有 ISO-3 可上地图。
- **时间段**：优先 `Collection_Date` 的 4 位年份，缺失回退 `Release_Date`；1900 以下丢弃。按年 / 十年 / 五年三种聚合；`New viruses` 是该时段内“全库首次出现”的物种数（按物种最早年份计），不是当年新测序数。
- **宿主**：`virus_host_range.tsv` 的 `Host_List` 拆分为宿主种；一个宿主可关联多个病毒。
- **分子类型**：优先 GenBank `Molecule_type`；缺记录时回退 `virus_directory.genome`。`DNA` / `RNA` 保留为 unspecified 类，不强行猜测。
- **节段结构**：只认 `RNA1/DNA-A/L/M/S` 这类反复出现的节段标签；单个物种内出现次数 ≥ `max(10, 0.5%)` 才计入，避免 TMV 因一条 `RNA3` 记录被误判为节段病毒。无标签记录按非节段计。
- **症状**：来自 `symptom_differential.json` 的 51 个标签；`Symptom–record links` 是「症状-证据记录」关联数，不是去重记录数。
- **媒介 / 传播**：来自 `virus_vector_merged.json`；只有能映射到植物病毒目录的病毒才计入。传播方式可重叠（一个病毒可同时是媒介传播和种子传播）。
- **管控**：12 类策略来自 `control_strategies.json`；检疫状态与辖区来自 `virus_directory` 的 `reg_statuses` / `reg_jurisdictions`。
- **检疫病毒**：一行一个受管制物种；`Jurisdictions` 是列出该病毒的辖区数，`Statuses` 是 quarantine / RNQP / regulated 等状态标签，`Top jurisdictions` 为辖区 ISO-3（可跳到 `/country/?iso3=`）。共 426 个物种。
- **宿主层级**：物种由 `virus_host_range.tsv` 提供；属 / 科 / 目由 `host_analysis/host_taxonomy.tsv` 的 `Genus / Family / Order` 聚合（缺分类的归 `Unknown`）。高层级的 `value2` 是该分类下有记录的宿主物种数。
- **时间 × 科属热图**：按物种在库内的最早年份归入十年桶，统计各科新出现病毒数；显示前 15 个科，其余归 `Other families`。
- **交叉矩阵**：宿主科 × 病毒科、媒介目 × 传播方式、辖区 × 检疫状态，单元格都是去重病毒数；检疫矩阵取受管制病毒数前 15 的辖区。
- **检疫覆盖度**：`Latest year` 来自 `reg_latest_year`（317/426 有值）；单一辖区物种标 `Single jurisdiction`（163/426）；文献 / 照片 / 疫情 / 证据徽章来自 `virus_directory` 的 `n_papers / n_photos / n_outbreaks / n_evidence`，为 0 时不显示。

## 交互与可分享状态

- 筛选写入 URL：`?q=&sort=&rank=&granularity=&status=&family=&level=`，刷新或分享链接可复原视图。
- 状态与科属标签是可点击芯片：检疫页按状态筛选，科属页按属名搜索；科详情里的 “Show N genera” 可直接下钻到该科的属。
- 宿主页支持物种 / 属 / 科 / 目四级切换；时间页附十年 × 病毒科的新出现热图。
- 宿主、媒介、检疫页各有一张交叉矩阵，用于看两类实体之间的共现结构。

所有这些计数都是**描述性统计**，不是诊断结论或法律判定；跨维度求和会重复计数。
