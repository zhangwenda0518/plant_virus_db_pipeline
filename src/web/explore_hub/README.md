# src/web/explore_hub — 按维度探索植物病毒库

`/explore/` 按主题浏览植物病毒数据库。首页给出同一快照的整体概览，11 个维度页分别承载国家 / 地区、时间、宿主、分子类型、节段结构、症状、科属、媒介、传播方式、防控与检疫。单个病毒的完整档案由 `/viruspage/` 与 `/taxa/` 承载。

**`/explorer/` 已退役（2026-12-06）**：旧的左侧筛选与 `Data / Trends / Variation / Primers / Hosts / Vectors` 标签不再提供；`/explorer/` 301 到 `/explore/`，旧的 `?profile=` / `?ai=` / `?virus=` 深链 302 到 `/viruspage/`，多病毒深链回到 `/explore/`。

## 产物与加载边界

| 路径 | 作用 |
|:--|:--|
| `src/web/explore_hub/build_index.py` | 汇总全库维度，写出完整索引、维度切片和首页摘要 |
| `src/web/explore_hub/snapshot-history.json` | 人工核对并登记的历史**总览数字**种子；不是历史数据库 |
| `src/web/explore_hub/dimension.template.html` | 11 个维度页的源模板（放在模块目录，不暴露到 `/explore/`） |
| `data/site/explore/explore_index.json` | 完整索引，供兼容回退和离线复核；首页不下载此文件 |
| `data/site/explore/explore_hub.json` | 首页摘要（约 5 KB）：总数、年度序列、覆盖率分子、宿主展示上限、快照记录、主题元数据 |
| `data/site/explore/explore_dim_<key>.json` | 单维度切片：本维度的行、合计及导航所需行数；维度页只加载自己的一份 |
| `src/web/site/explore/index.html` / `hub.js` | 首页：指标、年度记录与覆盖率图、中英文主题搜索、分组、网格 / 列表、收藏与最近浏览 |
| `src/web/site/explore/app.js` | 各维度共享的表格、筛选、URL 状态、Plotly 和轻量 SVG 渲染 |
| `src/web/site/explore/research.js` | 快照 / 覆盖度 / 版本报告、引用、分享、表格与带元数据的 ZIP |
| `src/web/site/explore/figures.js` | 全图统一工具：数据表、全屏、PNG / SVG / PDF、复制图注 |
| `src/web/site/explore/workspace.css` / `style.css` | 紧凑布局、移动端、焦点与科研图表工具栏样式 |
| `src/web/site/explore/vendor/jspdf.umd.min.js` | 已随仓库分发的 jsPDF 4.2.1；仅在请求 PDF 时懒加载，无 CDN |

11 个维度页共用 `app.js`、`research.js`、`figures.js` 与同一套公共控件；**不要把模板整文件覆盖到所有子目录**。国家页（地图快照和表格快照独立）、症状页（额外挂载 differential）、各页脚本与文字不同。修改共享标记时，应逐个同步并保留页面特有部分；`tests/test_explore_workspace.py` 会检查 12 个页面与模板的控件契约。

## 构建

只从现有索引刷新摘要（不重算完整数据，不触碰 `explore_index.json` 与维度切片）：

```powershell
python -X utf8 src/web/explore_hub/build_index.py --hub-only
```

完整重建（读取原始 TSV / JSON，耗时并改写全部索引）：

```powershell
python -X utf8 src/web/explore_hub/build_index.py
```

脚本读取：`data/site/virus_directory.json`（目录、科属、管控等）、`data/site/Plant_Virus_Full.Info.tsv`（GenBank 记录）、`data/site/host_analysis/virus_host_range.tsv` 与 `host_taxonomy.tsv`（宿主及层级）、`data/site/symptom_differential.json`、`data/site/control_strategies.json`、`src/tools/plant_insect/virus_vector_merged.json`（媒介 / 传播）、`data/site/country_names.json`（ISO-3）。构建时只读取已有数据；分类版本声明与 ICTV 严格基线取自 `plant_virus_taxonomy_crosswalk.tsv`（`In_strict_baseline`）及 `download_manifest.json` 的 `data_version.sources.ictv`（仅接受明确的 `MSLxx`，缺失时不猜）。

`src/web/site/data` 是指向 `data/site` 的目录联接；不要为刷新摘要而重建整个站点数据。

## 口径与透明性

- **统一分母**：GenBank 派生维度只保留 `virus_directory` 的规范物种；不在目录内的名称不进入这些维度的统计。`records` 是保留的 GenBank 记录数；不同主题的“病毒 / 物种 / 关联”含义不同，跨主题求和会重复计数。
- **时间**：取 `Collection_Date` 中首个 4 位年份；缺失或不可解析时回退 `Release_Date`。只有 `1900 ≤ year ≤ 构建快照的 UTC 年度` 才有效；超过上限的数值不会另选其他日期。按年 / 十年 / 五年聚合，末年可能不完整。**“库内首次记录物种数”（`Species first recorded`）**是该快照中一个物种最早的有效记录年份，不是发现日期、当年新测序数或全球首次出现。每个物种至多计一次，所以首次记录总数不超过有日期的物种数。零表示未收录记录，不代表不存在。
- **表内第三列（各地区 / 时间段）**：时间表的国家数是该时段有有效地理标签的**标签个数**，可跨国家标签重复；不是表中的病毒数。这是标注为 “Location labels / 地理标签数” 的计数，可能大于全局 ISO-3 映射数。
- **覆盖率**：首页“元数据覆盖率”和覆盖报告都以同一快照的全部 GenBank 记录为分母。`year` 为有效年份，`molecule` 为分子类型注释，`location` 为可归并的地理标签，`iso3` 为其子集；`已计入 + 未计入 = 全部记录`。未计入包含缺失、无效或未映射等情形。各行可重叠，不能相加；覆盖率不是数据质量评分。报告还列出**有最早有效记录年份的物种数**，单位是物种，不是记录。
- **国家 / 地区**：`Geo_Location` 去子区后聚合（`China: Hainan` → `China`）；一行是地理标签，`value` 是去重病毒数，`value2` 是记录数，`value3` 是受管控关联数。没有 ISO-3 的标签仍留在表和 CSV 中，地图只画可映射部分。记录多少不等于流行率或地理分布强度。若地图与表格来自不同构建，报告和图注分别标注两个日期；CSV / 筛选针对表格而非地图选择。
- **宿主**：每个层级（种 / 属 / 科 / 目）按排序后展示，**每个层级最多 500 个条目**（`HOST_DISPLAY_LIMIT`）；`totals.hosts` 是目录中有宿主关联的物种数。界面、KPI、图注和 ZIP 元数据都标明展示上限；搜索、表格与导出只覆盖当前层级的展示子集。高层级每行 `value2` 是该分组关联的宿主物种数，`value` 是病毒关联数，不能把不同层级的行相加。交叉热图取记录总数靠前的宿主科与病毒科，并截取前 12 × 12，不随表格筛选变化。
- **分子类型 / 结构**：分子类型按 GenBank 注释；未注释时可用目录回退显示，回退不会增加“已注释记录”的覆盖分子数。节段结构识别稳定出现的 `RNA1 / DNA-A / L / M / S` 等标签，单物种内需达到 `max(10, 0.5%)`；本索引把没有节段标签的记录归入非节段，这是索引约定，不是实验验证。
- **分类**：目录科 / 属标签包含未分类名称，与严格 ICTV 基线是两个口径。首页 KPI 用严格基线的科 / 属数；主题卡片列目录科 / 属标签数；分类页同时显示两者，绝不能混为同一分母，也不能把科数与属数相加。旧快照没有 `taxonomy_release` 时只显示 “ICTV”，新快照才会在取得明确声明时标出 `MSLxx`。
- **症状 / 媒介 / 传播 / 防控**：均为已有整理数据的描述性计数。症状证据关联不是去重论文数、诊断或因果；媒介类群及传播途径可重叠；防控类别可重叠，关系总数不是去重物种数。
- **检疫**：包含检疫、RNQP 和其他官方管控状态。一行一个受管制物种，`value` 是列出该病毒的辖区数，`value2` 是状态数，`value3` 是最近记录年份（可能为空）；标签只是展示前几个状态，按状态筛选会使用完整状态集合。数字不是法律判定。
- **显示上限**：分布条形图展示当前排序下前 22 项，旭日图按类别保留前若干组和每组前若干叶（其余合并为 Other）；表、CSV 和 ZIP 不受图形展示截断，除非底层索引本来只存展示子集（宿主）。图注会写明实际范围与统计单位。饼图百分比分母是当前可见类别之和，图例隐藏类别会改变分母。
- **两类快照**：如国家页的地图与表格日期不同，不能把地图图层和表格数字视为同一次构建。覆盖报告只把 `generated_at`、记录总数、物种总数均匹配的切片拼在同一份报告里；不匹配时保留导航并提示，不混算。

## 交互、引用与可复现导出

- **主题导航**：首页按“分类与基因组 / 时间与地理 / 生物学知识 / 管控与监管”分组，并支持收藏、最近浏览。搜索索引同时包含中英文标题、描述、别名与主题关键词，所以中文界面也能搜英文词，英文界面也能搜中文；支持 `?q=年份&group=records&view=list&range=all`。网格 / 列表偏好和收藏 / 最近记录保存在 `localStorage` 的 `pvdp.explore.*`；收藏不会修改公开数据。分享链接**不包含**收藏 / 最近浏览分组，导出会注明这一点。
- **URL 状态**：维度页记录 `?q=&sort=&rank=&granularity=&status=&family=&level=&page=`，首页记录 `q / group / view / range`；刷新可恢复。`embed` 只控制嵌入，不出现在分享链接。`snapshot` 是告知 / 引用用的版本提示：若以后用旧链接打开新快照，会明确提示当前数据版本，而不是假称还原旧数字。分类 / 状态 / 层级 / 时间粒度的非法参数会回到有效值或安全默认值。
- **Cite this view**：给出纯文本引用、BibTeX、RIS，包含视图标题、数据快照 UTC 与访问日期；链接只恢复筛选条件，**要保留当次准确计数须一起保存 ZIP 数据包**。没有为平台编造 DOI。BibTeX 标题中的特殊字符会转义。
- **Data & methods / 快照徽章**：同一个模态报告提供计数规则、四个覆盖率分子 / 分母、各主题来源、Top 500 等展示限制、版本历史与变化说明；可下载 `*-coverage.json`。来源说明集中维护在 `research.js` 的 `sourceNotes`。
- **版本历史**：`explore_hub.json` 的 `history` 按 `generated_at` 去重、保留最近 30 条，由 `build_index.py` 从现有摘要 / 新索引和 `snapshot-history.json` 合并。相同快照重复 `--hub-only` 字节级幂等；新 `generated_at` 才追加。括号中的差值是目录快照总数差，不是生物学趋势。历史只保留汇总数字；**不会保存旧版明细表，也不支持在浏览器查询历史快照**。`snapshot-history.json` 中带 `source` / `observed_on` 的条目是核对已发布总览的种子，界面单列“已发布总览”和核对日期。
- **兼容旧摘要**：已发布旧 hub 若没有 `overview`，前端仅加载时间 / 国家 / 分子类型的**同快照**切片来绘概览，且校验 `generated_at` 与 totals；不下载完整索引凑图；任一不匹配就不显示概览，导航仍可用。不要把该回退当作跨版本拼表。
- **图表工具栏**：首页轻量 SVG、Plotly 维度图和既有国家画布地图使用同一套全屏查看、查看数据表、导出与复制图注。全屏使用原生 `dialog`，保留焦点并在 Escape 后复原。Plotly 导出 PNG（2×） / SVG / PDF；国家画布只能 PNG / PDF 并明确说明无 SVG；PDF 首次导出才加载本地 jsPDF，包含标题、图注、快照时间、可点击的当前视图链接，并从浏览器字体栅格化中文以保留字形（PDF 图体是图像，不是可编辑矢量）。SVG 导出仅保留静态图形，不包含交互层；PNG / SVG 本身不嵌入完整图注，应配合“复制图注”或 PDF 使用。数据表模态中的 CSV 属于该图的数据范围（维度图通常为当前筛选全表，不截为图形前 22 项）；矩阵 / 热图是全快照，不随表格筛选变化，国家地图选择也不等于表格筛选。
- **表格 / ZIP 导出**：CSV / TSV 带 UTF-8 BOM 与电子表格公式注入防护；纯文本列沿用原有链接 / 示例信息；维度表导出全部分页的已筛选行，而非仅当前页或图形截断后的行。`Data + metadata (.zip)` 是离线未压缩存储的 UTF-8 文本包：`data.csv`、`metadata.json`、`citation.bib`、`citation.ris`、`README.txt`；首页另含未筛选的 `annual.csv` 与 `coverage.csv`。`metadata.json` 记录 schema、快照、标题、口径、`sources`（按主题映射的来源说明）、筛选条件、实际单位列名、视图状态、导出时间、语言以及宿主上限等；覆盖报告另有 `generated_at / totals / record_coverage / species_with_dated_records / sources / history`。主 CSV 与 ZIP 的列名使用稳定的英文列名（不随 EN / ZH 界面切换，含 `tags / examples / href` 等表列），`metadata.json` 另给出中文口径；图形数据表里的“Download CSV”使用当前界面语言的展示列名。ZIP 元数据中的视图状态使用稳定键。下载完全在浏览器内生成，不上传选择内容；本地静态预览没有生产 API，分享和引用链接指向当前所打开的站点。

## 针对性验证

```powershell
python -m pytest tests/test_explore_workspace.py -q --disable-warnings
$env:NODE_PATH = npm root -g
node --test --test-reporter=spec tests/explore_workspace.test.js
```

Python 测试核对年份上限 / 回退 / 时段边界、摘要与口径、幂等版本日志、严格分类回退以及 12 页 / 模板的公共可访问控件。Node 测试在 jsdom 中运行真实前端脚本，覆盖双语主题搜索与别名、切换视图、收藏、覆盖报告、旧版同快照回退与不匹配提示、URL 恢复、空结果导出和带元数据导出。样式、真实下载与 PDF 字形另需浏览器验收；全局 `tests/test_search_input_guard.py` 和 `src/web/tools/test_i18n_pages.js` 属于全站工具，可能被本模块之外的页面 / 路径迁移影响，不能用它们代替这里的针对性检查。
