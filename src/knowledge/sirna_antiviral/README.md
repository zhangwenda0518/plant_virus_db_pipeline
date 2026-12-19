# 37. siRNA × 植物病毒 关联层

把「siRNA / RNAi 抗植物病毒」的文献证据，与平台自己的病毒物种表、以及 PVsiRNAdb 的
vsiRNA 序列记录，做**三层可溯源关联**：

| 层 | 关联对象 | 产物 |
|---|---|---|
| 文本层 | 论文 ↔ 病毒物种（ICTV） | `data/sirna_literature.tsv`、`data/sirna_virus_edges.tsv` |
| 序列层 | 病毒 ↔ 寄主 ↔ 组织 ↔ vsiRNA 序列 | `data/vsirna_by_virus*.tsv` |
| 通路层 | 病毒 ↔ RNAi 通路基因 / VSR 蛋白 | `data/sirna_pathway_edges.tsv` |

所有数字均由脚本从输入现算，没有手填或推测值；每条关联都带 `evidence_quote`（原文句子）
和 `matched_name`（实际命中的词形），可逐条回查。

## 快速复现

```bash
cd src/knowledge/sirna_antiviral
python harvest_literature.py     # Europe PMC + 本地语料 → data/raw/
python build_edges.py            # 文献边 + 通路边       → data/, out/summary.json
python build_vsirna_layer.py     # 序列层 + PMID 交叉     → data/, out/summary_vsirna.json
python curate_core.py            # 精选核心集 + 抽检表    → out/sirna_core_edges.tsv 等
python build_web_dataset.py      # 展示数据 → out/ + data/site/sirna_virus_index.json
```

展示层另需重建一次 miRNA 索引（把 `sirna_virus` 块挂进页面数据）：

```bash
cd ../src/tools/mirna_targets && python build_mirna_targets.py
```

运行环境：Python 3.10+，仅标准库；联网步骤只有 `harvest_literature.py`（Europe PMC REST）。

## 1. 语料

- **Europe PMC**：14 条布尔查询，覆盖五个轴向 —— A 天然 vsiRNA/小 RNA 测序与 DCL/AGO/RDR；
  B VSR（HC-Pro、P19、2b、P0…）；C 转基因 hpRNA/amiRNA/siRNA；D SIGS/外源 dsRNA/纳米载体；
  E 综述与 sRNA-seq survey。`resultType=core`，cursorMark 翻页，**每条查询上限 1,200 条**。
  抓取 9,640 条唯一记录（`data/raw/harvest_meta.json` 有逐条查询与命中数）。
- **本地语料**：`src/knowledge/literature_tracker/data/papers.json`（33,325 篇），按 siRNA 词 + 植物词过滤，
  保留 2,429 篇。
- 合并去重后 **11,177 篇**（`data/raw/corpus_merged_20261116.jsonl`）。

> 只有题录 + 摘要，没有全文。摘要里没写到的信息一律不推断。

## 2. 病毒词表与消歧

词表不用外部黑名单，直接取平台权威数据：

- `data/site/Plant_Virus_Ref.Info.tsv` — 5,232 个 ICTV 物种名（family/genus）
- `data/site/VMR_MSL41.txt` — ICTV VMR 的病毒常用名与缩写（exemplar 行优先）
- `data/site/species_aliases.tsv` — NCBI 同义名

匹配规则（`build_edges.py`）：

1. **小写 2–8 token 滑窗，最长匹配优先**。先试长名，再退到短名，避免
   "zucchini yellow mosaic virus" 被 "yellow mosaic virus" 这种占位名截胡。
2. **通用后缀保护**：只是别人名字后缀、且不是 VMR curated 名的短名（≤4 token，
   被 ≥3 个名字共享后缀）不进入索引 —— 这条规则直接删掉了 GenBank-only 占位种
   "Yellow mosaic virus"（曾污染 56 篇）。
3. **缩写按上下文消歧**：同句 genus → 文内 genus → 寄主线索 → 人工 PREFERRED 表；
   仍无解则**丢弃并计数**（`data/abbrev_resolution.json`）。典型冲突：CMV 同时是
   *Cucumovirus* CMV（黄瓜花叶病毒）与 *Caulimovirus tessellobrassicae*（花椰菜花叶病毒）
   的 VMR 缩写，靠 `virus_common` 区分。
4. **拼写变体**：去大小写/连字符/空格的 squash 索引兜底，
   如 "Prunus necrotic ring spot virus" → *Prunus necrotic ringspot virus*。

最终索引：物种 5,232 / 唯一名 8,619 / 歧义名 52 / 缩写 2,751 / 缩写冲突 73。

## 3. 边与证据分级

- **边** = 一篇论文 × 一个病毒物种（`data/sirna_virus_edges.tsv`，2,696 条 / 1,684 篇 / 613 物种）。
- **五轴**（`axis`，按优先级取一个）：`VSR_counter_defence` → `engineered_siRNA` →
  `exogenous_dsRNA_SIGS` → `natural_vsiRNA_biogenesis` → `general_RNAi`。
- **证据层级**（`evidence_tier`，论文级）：`experimental_intervention` > `mechanistic` >
  `profiling` > `review` > `mention`。
- **置信度**（`confidence`）：`high` = 命中病毒全名/常用名；`medium` = 仅缩写且论文非 mention；
  `low` = 仅缩写且只是提及。
- **引文范围**（`evidence_scope`）：`sentence` = 该句同时出现病毒名与 RNAi/沉默术语
  （1,241 条）；`paper` = 句子只沾到病毒、证据在论文其他位置。
  **`evidence_scope=paper` 的边不能单独当结论用。**

每条边另带 `matched_name`（命中的词形）、`abbrev_resolution`（缩写消歧路径），
`evidence_quote` 为空的情况已消除（0 条）。

## 4. 序列层（PVsiRNAdb）

输入 `src/tools/antiviral_genes/data/pvsirnadb_vsirna.tsv`（322,214 条 vsiRNA 记录）。脚本把
`Virus_Name` 解析到同一套 ICTV 物种，再做三种聚合：

- `data/vsirna_by_virus_host_tissue.tsv` — 病毒 × 寄主 × 组织的记录数、去重序列数、长度分位数
- `data/vsirna_by_virus.tsv` — 每病毒的记录/唯一序列/寄主/PMID 与主组织
- `data/vsirna_paper_links.tsv` — **PMID 交叉表**：哪些论文同时有序列证据与文本边
  （`dual_evidence` 17 篇、`sequence_only` 3 篇）

规模与偏斜必须一起看：322,214 条记录全部解析成功（20 个物种），但记录是**测序 read 级**、
不是独立实验 —— 单篇 PMID 28979249（小麦黄花叶病毒，根 154,507 / 叶 61,511 条）就占
216,018 条（67%），全部 20 个 PMID 里只有 17 篇能与文献边交叉。因此「序列层」是
**深度样本**而不是病毒覆盖度证据，也不能把 read 数当研究数。

## 5. 精选核心集

`out/sirna_core_edges.tsv`（464 条 / 379 篇 / 160 物种）的纳入规则：

1. `evidence_scope = sentence`（引文句内同时有病毒与 RNAi 术语）
2. `evidence_tier ∈ {experimental_intervention, mechanistic, profiling}`
3. `confidence = high`

分布：VSR 212 / 天然 vsiRNA 172 / 工程化 54 / SIGS 26；
experimental 84 / mechanistic 297 / profiling 83。
`out/core_by_virus.tsv` 给出每病毒的核心边数、独立 PMID 数与涉及模态。
`out/audit_sample.tsv` 是按固定种子（42）抽的 40 条，带自动检查列
（`quote_has_sirna_term` 38/40、`quote_has_effect_term` 32/40）与空白的
`manual_verdict` / `manual_note` 供人工复核。

Top 病毒（核心边数）：黄瓜花叶病毒 58、马铃薯 X 病毒 17、水稻条纹病毒 16、
芜菁花叶病毒 15、芜菁皱缩病毒 12、番茄斑萎病毒 12、番茄黄化曲叶病毒 10、
马铃薯 Y 病毒 9、烟草花叶病毒 9。

## 6. 计数总表

| 指标 | 值 |
|---|---|
| 合并语料 | 11,177 篇 |
| 通过 siRNA+植物+病毒三重过滤 | 1,684 篇 |
| 病毒–论文边 | 2,696 |
| 物种数 / 寄主数 | 613 / 45（159 篇寄主未定，标 `unspecified`） |
| 句级证据边 | 1,241（46%） |
| 高/中/低置信边 | 2,474 / 81 / 141 |
| 通路边（病毒×通路基因） | 540 条 / 106 病毒 / 15 个基因 |
| PVsiRNAdb 记录 / 唯一序列 | 322,214 / 282,549 |
| 序列×文本双证据 PMID | 17 |

## 7. 已知局限

1. **召回有天花板**：14 条查询中 12 条撞到 1,200 条上限，Europe PMC 侧只是"够用样本"，
   不是全部文献；本地语料 33,325 篇是自有追踪集，覆盖面取决于它。
2. **只用摘要**：`evidence_tier` / 模态来自标题+摘要；构造细节（发卡长度、靶区、
   接种方式）无法从摘要取得，边是"论文级"而非"构建体级"。
3. **`evidence_tier` / `axis` 是论文级**：同一论文的多条边共享一个 tier 与一个 axis
   （按优先级取），个别边的引文句未必包含该模态（如一篇同时做 hpRNA 与 dsRNA 喷雾的论文，
   所有边都记为 `engineered_siRNA`）。需要边级结论时只看 `evidence_scope=sentence`。
   `siRNA_modality` 为空表示论文只刻画 VSR 活性（如 GFP 沉默抑制试验），没有具体 siRNA 制剂。
4. **缩写歧义**：CMV 类冲突按上下文/PREFERRED 解，仍有 73 组冲突被记录；
   解析不了的缩写直接丢弃，不猜。
5. **PMID 交叉仅 20 篇有序列**：序列层与文本层的时间跨度、期刊范围不同，
   `dual_evidence` 少不代表关联弱，而是 PVsiRNAdb 本身只有 20 个来源。
6. **寄主字段**来自摘要中的 45 个作物/模式植物词表，159 篇无法判定 → `unspecified`；
   不做物种级宿主预测。
7. **年份**取题录 `firstPublicationDate`，含在线优先/预印年份（个别记录标到 2027）。
8. **未做**：全文抓取、蛋白序列/结构证据、VSR 与 vsiRNA 的定量关系、miRNA 层融合
   （后者见 `src/tools/mirna_targets/`）。

## 8. 文件清单

```
src/knowledge/sirna_antiviral/
├── README.md
├── harvest_literature.py        # Europe PMC + 本地语料 → data/raw/
├── build_edges.py               # 词表/消歧/边/通路边 → data/, out/summary.json
├── build_vsirna_layer.py        # PVsiRNAdb 聚合 + PMID 交叉 → data/, out/summary_vsirna.json
├── curate_core.py               # 精选集 + 抽检表 → out/
├── build_web_dataset.py         # 展示数据 → out/sirna_virus_index.json + data/site/
├── data/
│   ├── raw/                     # europepmc_20261116.jsonl, corpus_merged_20261116.jsonl, harvest_meta.json
│   ├── sirna_literature.tsv     # 1,684 篇（tier/axis/病毒/寄主/模态/引文）
│   ├── sirna_virus_edges.tsv    # 2,696 条边（含 evidence_scope/matched_name）
│   ├── sirna_pathway_edges.tsv  # 病毒 × RNAi 通路基因
│   ├── vsirna_by_virus.tsv
│   ├── vsirna_by_virus_host_tissue.tsv
│   ├── vsirna_paper_links.tsv
│   └── abbrev_resolution.json   # 缩写/名称冲突与消歧计数
└── out/
    ├── summary.json             # 文献边总览
    ├── summary_vsirna.json      # 序列层总览
    ├── summary_core.json        # 核心集纳入规则与分布
    ├── sirna_by_virus.tsv       # 全量按病毒汇总
    ├── core_by_virus.tsv        # 核心集按病毒汇总
    ├── sirna_virus_index.json   # 展示层数据集（613 病毒；页面用）
    └── audit_sample.tsv         # 40 条人工抽检表
```

## 9. 展示层：miRNA 数据库页面 + API

关联结果挂在现有 miRNA 数据库页 (`src/web/site/mirna/index.html`) 的第 4 个 tab
「siRNA×virus · 文献关联」，不另起站点。

**数据流**

```
src/knowledge/sirna_antiviral/out/sirna_virus_index.json      ← build_web_dataset.py
  → src/tools/mirna_targets/build_mirna_targets.py 的 attach_sirna_virus()
  → data/site/mirna_target_index.json 的 sirna_virus 块
  → src/web/site/mirna/index.html 直接读该 JSON（file:// 与静态服务均可）
```

`build_web_dataset.py` 只做投影与截断：`evidence_quote` 截到 320 字符并标
`truncated`，`hosts[]` 最多 8 个（全量在 `n_hosts`），其余字段原样透传。

**「能用的有多少」对应页面上的可用性阶梯**

| 层 | 含义 | 值 |
|---|---|---|
| L0 | 文献边（召回层，含论文级证据） | 2,696 |
| L1 | 句子级证据（`evidence_scope=sentence`） | 1,241 |
| L2 | 可单独引用的核心集（L1 ∧ 高置信 ∧ 非 mention） | 464 |
| L3 | 双证据（核心集边 + 该病毒有实测 vsiRNA） | 133（17 个病毒） |
| L4 | 有 sRNA 通路基因可解释（DCL/AGO/RDR） | 345（106 个病毒） |

页面 KPI 默认显示 L2（464 边 / 379 篇 / 160 物种），表格 `Usable / edges`
列为「可引用边 / 全部边」，例如 CMV 58/165。

**API**

`GET /api/v1/mirna/sirna-virus`（`src/web/api_gateway/app.py`）

| 参数 | 取值 |
|---|---|
| `q` | 病毒名/科/属/寄主/通路基因子串 |
| `family` / `genus` | 精确匹配（不区分大小写） |
| `axis` | `VSR_counter_defence`、`engineered_siRNA`、`exogenous_dsRNA_SIGS`、`natural_vsiRNA_biogenesis`、`general_RNAi` |
| `tier` | `experimental_intervention`、`mechanistic`、`profiling`、`mention`、`review` |
| `host` | 寄主子串 |
| `dual` | `true` 只看有实测 vsiRNA 的病毒 |
| `core` | 默认 `true`（按可引用边计数）；`false` 按召回边计数，返回 613 行 |
| `sort` | `usable`（默认）、`papers`、`vsirna`、`name` |
| `virus` | 精确物种名，取单条详情 |
| `page` / `page_size` | 默认 1 / 50，上限 500 |

`meta` 里带 `stats`（含 `core_edges`、`vsirna_records`、`vsirna_assignments`）、
`ladder`、`axes`、`tiers`、`caveats`，并声明 `not: not a miRNA target prediction`。
非法 `axis`/`tier` 返回 400 并列出合法取值。

## 10. 引用与口径

- 病毒名/缩写以 ICTV VMR MSL41 为准，物种表为 `data/site/Plant_Virus_Ref.Info.tsv`。
- 平台数据版本见 `data/site/DATA_VERSION`（VERSION=2026-11-16）。
- 文献检索日期 2026-11-16；Europe PMC 查询式全文见 `data/raw/harvest_meta.json`。
- 序列来源：PVsiRNAdb（经 `src/tools/antiviral_genes/scrape_pvsirnadb.py` 落库），
  本模块只做聚合与交叉，不改写原始记录。
