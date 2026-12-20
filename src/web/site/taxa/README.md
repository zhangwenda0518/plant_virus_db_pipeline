# 植物病毒科属种知识库（/taxa/）

这一层提供**科（family）、属（genus）与种（species）**三级知识页。
科属页顶部是 **ICTV Report / ViralZone 两个页签**；种页是 **DPV / EPPO 两个页签**。
每个页签各自保留右侧导航，只列当前数据库的小节；本地统计与站内入口在页签下方常驻。
DPV/EPPO 全文来自本地镜像，外部站点不可达时仍可阅读。
每个页面把六类来源并排放在一起：

| 来源 | 内容 | 许可 |
|---|---|---|
| **ICTV Report** | 科/属 Summary 表、Virion、Genome organization and replication、Biology、Host range、Transmission、Genus/Species demarcation、Relationships | CC BY 4.0 |
| **ViralZone** | 粒体/基因组示意图、形态与复制描述、宿主/生态/互作、UniProt 蛋白分组 | CC BY 4.0 |
| **DPVweb（本地镜像）** | 种级描述全文、图注、参考文献；镜像 421 篇，覆盖 318 个种级页 | 引用原作者/DPV 编号 |
| **EPPO Global Database（本地镜像）** | 种级 datasheet：IDENTITY / HOSTS / 分布 / BIOLOGY / 检测鉴定 / 传播途径 / 重要性 / 植物检疫措施 | 引用 EPPO |
| **本地快照** | 物种数、序列记录、完整基因组、寄主/国家（去重）、介体、引物、结构、照片、症状、DPV 条数、文献、法规、疫情 | 本站数据 |
| **RAG 知识库** | 每个科/属/种一个 `/knowledge/?q=<name>` 检索入口 | 检索入口 |

## 构建

```bash
# 1) 科属层（ICTV 页面有缓存，重跑只补缺失）
python scripts/build_taxa_kb.py --all

# 2) EPPO 全量 datasheet + 其他页签（taxonomy 树 → 本地缓存 → JSON）
python scripts/fetch_eppo_all.py
python scripts/build_eppo_datasheets.py --cache-dir 52.control_detection/data/eppo_all_cache
python scripts/fetch_eppo_extras.py

# 3) 种级层（读取 family/*.json + DPV 镜像 + EPPO 缓存 + MSL41 物种表）
python scripts/build_taxa_species.py

# 忽略缓存重抓 ICTV
python scripts/build_taxa_kb.py --all --refresh

# 只跑本地聚合（不联网，冒烟测试）
python scripts/build_taxa_kb.py --all --no-ictv

# 校验
python -m pytest tests/test_taxa.py tests/test_taxa_species.py -q
```

`build_taxa_species.py` 必须在 `build_taxa_kb.py` 与 `build_eppo_datasheets.py` 之后运行：
它把种级条目追加进 `by_name.json`，并把种级页规模写进 `index.json` 的 `meta`。
原始 ICTV HTML 缓存在 `data/taxa/cache/`（gitignored），EPPO HTML 缓存在
`52.control_detection/data/eppo_all_cache/`（2,151 个节点，断点续跑）。

## 产物

```
docs/data/taxa/
  index.json              目录（搜索/筛选/计数），约 300 条 + 种级页 meta
  by_name.json            规范化名称 → {rank, slug}（科/属 + 种）
  family/<slug>.json      科页（ICTV + ViralZone + 本地统计 + 物种表 + 属列表）
  genus/<slug>.json       属页（同上；ICTV 属页缺失时标注 family fallback）
  species/<slug>.json     种页（DPV + EPPO 全文 + 本地统计 + 寄主/国家 + 站内入口）
  species_index.json      种级搜索索引（名称/异名/DPV/EPPO/MSL41/记录数）
docs/data/eppo_datasheets.json   EPPO datasheet 正文（2,151 个病毒/类病毒节点）
docs/data/eppo_extras/<CODE>.json EPPO 其他页签（Overview / Distribution / Hosts / Vectors / Categorization / Reporting / Photos / Documents / EPPO links）
docs/data/taxa/eppo_sections.tsv 每个 EPPO code 实际有哪些页签（审计）
```

单个 taxon JSON 的主要字段：

- `lineage`：realm → kingdom → phylum → class → order → family → genus
- `genome_group`：ICTV “Chapters by Genome”分组（dsDNA / ssDNA / dsRNA / +ssRNA / -ssRNA / RT / Subviral）
- `provisional` / `base_family`：`unclassified X` 组继承 `X` 的 ICTV/ViralZone 内容
- `counts`：物种、记录、完整基因组、RefSeq、寄主/国家去重、介体、引物、结构、照片、症状、DPV、文献、证据、法规、疫情
- `top_hosts` / `top_countries`：按物种-寄主对和国别记录聚合的前 12
- `species`：该科/属全部物种，含记录/完整/寄主/宿主来源/国家/引物/结构/DPV/症状
- `ictv.sections`：已清洗的 HTML 片段（无 script/img/iframe/事件属性）
- `viralzone`：裁剪后的 factsheet（图片路径指向 `/data/viralzone/images/`）
- `knowledge`：RAG 检索链接与 DPV 物种数

单个种级 JSON 的主要字段：

- `family` / `genus` / `lineage` / `genome_group` / `msl41`：分类与 MSL41 标记
- `host_source`：宿主分类来源，`ictv` = ICTV VMR MSL41 Host source，`ncbi` = NCBI/GenBank 记录元数据，`other` = 人工整理/文献/宿主未定
- `names`：`ictv` / `ncbi` / `abbr` 双名对照，`ictv_all` / `ncbi_all` 为检索候选；
  名称来源 `name_mapping.tsv` 为主，`species_crosswalk.tsv` / `Plant_Virus_Ref.Info.tsv` 兜底
- `synonyms`：俗名、缩写、历史名（用于展示与检索，不含归一化键）
- `counts`：序列记录、完整基因组、寄主/国家、引物、结构、照片、文献、介体、法规、疫情、证据
- `top_hosts` / `top_countries`：该物种前 12 寄主（含记录数）与国家（ISO3 + 记录数）
- `dpv`：DPV 本地全文（`dpv_no` / `date` / `authors` / `acronym` / `sections` / `figures` / `references`）；
  未收录时为 `null`
- `eppo`：EPPO datasheet（`code` / `name` / `taxonomic_position` / `other_names` / `sections` / `url`）；
  未收录时为 `null`
- `links`：Virus 360、引物、照片、结构、知识库、DPV 原文、EPPO 原文
- `sources`：DPV / EPPO / ICTV MSL41 / 本地快照署名

## 覆盖与口径

**种级集合 = 本地记录物种 ∪ ICTV MSL41 物种**：

- 本地记录层去重后 **5,058 种**（科页物种表）；MSL41 **2,645 种**；其中 420 种只有 MSL41 分类、无本地记录。
- 合计 **5,478 个种级页**：5,046 种有本地序列记录，3,280 种能确定属名。
- **317 个种级页**带 DPV 全文。本地镜像共 **421 篇**（`scripts/fetch_dpv_missing.py` 补齐旧版）：
  - **404 篇**是种级描述，其中 **65 篇**是同物种的旧版/重复编号（另有 337 个唯一 DPV 物种名）；
  - **17 篇**是组/科/属级页面（15 个 `* group`、Potyviridae family、Tospovirus genus），不挂到种页；
  - 312 篇种级描述匹配到 318 个种页（少数一篇覆盖多个株系页），其余旧版作为 `alternates` 展示；
  - 25 个旧名/拆分名（如 Tobacco necrosis virus、Pea enation mosaic virus）没有当前种页，保持未匹配，
    逐篇 `matched / alternate / unmatched / non_species` 见
    [`dpv_coverage.tsv`](../../../../data/site/taxa/dpv_coverage.tsv)。
  - DPV 官方编号共 **422** 个；本地已镜像 **421**，仅缺 **#66 Potato spindle tuber**（DPV 页面持续 500，
    未采到全文）。逐条缺口见 [`dpv_official_gap.tsv`](../../../../data/site/taxa/dpv_official_gap.tsv)。
- **EPPO**：从 `gd.eppo.int/taxonomy` 的 Viruses and viroids 分支完整抓取 **2,151 个节点**
  （1,878 种 / 170 属 / 41 科 / 其他分类层级），结构化后覆盖 **1,709 个种页**；
  1,605 个编码成功落到种页，546 个为组/科/属页面、未分类病毒或病害综合体，没有对应种页。
  逐编码 `matched / unmatched` 见 [`eppo_coverage.tsv`](../../../../data/site/taxa/eppo_coverage.tsv)。
- **EPPO 其他页签**：对 1,606 个已落种页的 code 抓取 Overview、Distribution、Host plants、
  Host commodities、Vectors、Categorization、Reporting、Photos、Documents、EPPO links。
  实际有内容的 code 数：Overview 1,606 / Distribution 227 / Host plants 275 / Host commodities 55 /
  Vectors 315 / Categorization 414 / Reporting 285 / Photos 115 / Documents 290 / EPPO links 374。
  逐 code 可用页签见 [`eppo_sections.tsv`](../../../../data/site/taxa/eppo_sections.tsv)，正文在
  `docs/data/eppo_extras/<CODE>.json`。种页顶部为 **DPV / EPPO** 两个页签，EPPO 页签内再按
  Overview/Hosts/... 折叠展示，右侧导航同步。
- 名称：**4,085** 种有 ICTV 双名、**4,314** 种有 NCBI 常用名、**2,921** 种两者齐全；
  页面左下可切换 `ICTV + NCBI` / `ICTV 优先` / `NCBI 优先`（localStorage 记忆），
  搜索、左侧树、科/属物种表同时匹配两种名称与缩写。
- 4 条本地记录直接用科/属名当“物种名”（Partitiviridae、Phenuiviridae、Tobamovirus、Tombusvirus），
  种级页保留但 `by_name.json` 仍指向真正的科/属条目。

**主干 = 本地 plant virus info**（`scripts/plant_scope.py`，`docs/data/species_crosswalk.tsv`）：

- **100 个科条目 / 265 个属 / 5,478 个物种页**（265 = 264 个本地有记录属 + Betagymnorhavirus，仅 MSL41）
- 100 个科条目 = 80 个正式科 + 19 个 `unclassified X` 标签 + 1 个 `Unassigned` 桶
- `Unassigned` 共 **163 种**
- 属：264 个本地属；本地物种里有属名的种按 `plant_scope` 的 `Family|Genus` 归属
- **默认视图 = 全部科属种（100 科 / 265 属 / 5,478 种）**；ICTV MSL41 子集（44 科 / 201 属 / 2,645 种）可在 scope 下拉中单独查看
- ICTV：**73/100** 个条目有可解析章节；属级 **196/265**（在线 genus 页 + 本地 ICTV 语料 `6.knowledge_rag/databases/ictv_md` 回退）
- **ICTV Report 本身只发布部分科的章节**（2026-11 实测约 195 章）：42 个 MSL41 植物病毒科里有 7 个查不到章节——
  Tombusviridae、Ourmiaviridae、Alphasatellitidae、Tolecusatellitidae、Fusagraviridae、Geplanaviridae、Mahapunaviridae
  （`/report/chapter/<slug>/<slug>` 返回 404，`ictv_md` 语料里也没有）。这不等于 ICTV 分类中没有该科：
  7 科在 MSL41 VMR 中均有效；Tombusviridae 仅存 9th Report（2011）历史页。页面据此显示“ICTV Report 无章节”，
  并给出 ICTV Taxonomy Browser / Chapters by Genome 入口，不再写成语义含糊的“ICTV 无”。
- ViralZone：**39 个科 / 191 个属**（124 个自有属页 + 67 个科级 fallback）；其余 24 个属无 VZ factsheet
- 属级 ICTV 页面缺失时，页面标注 **family fallback**，并直接嵌入科级报告与图（37 个属）；属级 VZ 缺失时同样嵌入科级 factsheet（67 个属）
- 每个科/属实际使用的来源页、VZ ID、own/fallback 状态见 `docs/data/taxa/source_crosswalk.tsv`

### 36 个额外科的宿主审计

80 个正式科里只有一部分是当前植物病毒基线科（含 Flaviviridae 的 7 个植物相关种、Discoviridae 的 Orthodiscovirus oryzae 种级例外）；其余为本地记录及 ACVirus 重分类补充的科：

- 12 个非植物科：Fiersviridae（噬菌体）、Peribunyaviridae、Pestiviridae、Togaviridae、Deltaflexiviridae、Gammaflexiviridae（真菌）、Genomoviridae、Iridoviridae（鱼）、Nodaviridae（昆虫/鱼）、Phypoliviridae（藻）、Polymycoviridae/Pseudototiviridae（真菌）
- 1 个含植物的 Chrysoviridae
- 5 个 ICTV 无章节、宿主范围未定：Ambiguiviridae、Atkinsviridae、Duinviridae、Kanorauviridae、Solspiviridae

这 19 科共 55 个种，逐种宿主审计：

| 判定 | 种数 | 说明 |
|---|---:|---|
| 非植物宿主 | 12 | 只有真菌/鱼/鸟/藻宿主记录 |
| 非植物科（有植物记录） | 24 | 植物记录来自介体/样本/宏基因组，科本身不是植物病毒 |
| 含植物科 | 1 | strawberry chrysovirus（Chrysoviridae） |
| 宿主未定 | 18 | 5 个无 ICTV 章节的科，仅植物记录 |

明细：`docs/data/taxa/extra_family_host_audit.tsv`；汇总：`extra_family_host_audit_summary.json`。
因此严格口径的植物病毒科应以当前 ICTV 植物病毒基线为准，80 个正式科不能整体称为“植物病毒科”。

### 宿主分类来源（host_source）

`coverage_matrix.tsv`、`docs/data/coverage_matrix.json`、`virus_directory.json`、`/taxa/` 种页与种级索引统一使用三值标记：

| 值 | 含义 | 判定 |
|---|---|---|
| `ictv` | ICTV VMR MSL41 的 Host source 字段 | 物种名/别名匹配到 VMR MSL41 物种 |
| `ncbi` | NCBI 最新更新（ICTV VMR 尚未同步）/ GenBank 记录元数据 | 未匹配 VMR，但本地 Full Info 有宿主记录 |
| `other` | 人工整理、文献补充或宿主未定 | 其余（含仅本地 curated 的物种） |

当前 5,058 种：`ncbi` 2,573、`ictv` 2,435、`other` 50（其中 plant_scope 内 `ictv` 2,363、`ncbi` 2,562、`other` 3）。
`/taxa/` 种页的 Overview 与「主要寄主」、科/属页的宿主来源汇总、Coverage 表格和实体卡片均显示该标记。

## 站点接入

- 导航：Data Resources → **Families & Genera**（`/taxa/`）
- 深链：`/taxa/#family/Geminiviridae`、`/taxa/#genus/Begomovirus`；也支持 `?taxon=Geminiviridae`
- Reference 分类树：科/属行尾的 `↗` 直接打开对应知识页
- 实体卡片：物种卡片新增“科知识页 / 属知识页”按钮
- 物种表：每行链接到 `/virus360/?q=<name>`，可继续看 12 维物种聚合

## 注意

- ICTV 文本是**结构化摘录**，不是逐字全文；完整内容请点页面中的 “ICTV 原文”。
- ICTV 图按图注所属 section 插回对应章节（Virion / Genome organization / Relationships 等），右侧 TOC 的图条目也嵌套在该章节下，不再单独堆成一坨。
- ICTV 图：图注为 ICTV/CC BY 的图镜像为无损 WebP（`docs/data/taxa/ictv_images/`）；
  图注写明 “reproduced with permission” 的第三方图**不镜像**，只保留图注与外链。
- 图查看器：ViralZone SVG 会内联后缩放（真正的矢量放大），ICTV WebP/PNG 用 CSS
  transform 缩放；支持滚轮、拖动、双击复位和 +/− 按钮。
- ICTV 图：**254 张已镜像**为 WebP（`docs/data/taxa/ictv_images/`）；
  图注写明 “reproduced with permission” 的第三方图不镜像（页面保留图注 + 外链）。
- 不镜像 ICTV 图中的第三方版权素材；ViralZone 图片来自已经镜像的
  `/data/viralzone/images/`。
- DPV 描述版权归原作者/出版方，站点只统计条数并提供 RAG 检索，不转载正文。
- 本地统计是“本地记录数”，缺失表示未策展，不代表自然界不存在。
