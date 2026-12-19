# src/knowledge/disease_entities — 疾病实体层盘点（SCOUT）

日期：2026-11-03
范围：只读盘点仓库内已有素材；所有数字为本次实测，不是估计值。

> **扩展轮（同日）**：病害层已从初轮的 **185 名 / 580 链接** 扩到
> **469 名 / 10,830 链接**（confident 401 / needs_review 68）。
> 初轮的 185 名结论保留为历史基线；当前产物以 **§8 扩展轮** 为准。

---

## 0. 结论摘要

| 判断 | 结果 |
|---|---|
| DPV 是否可直接抽病害名 | 部分可以，但产量低：363 个 md 中只有 **70 个**唯一病害名能通过"名称判定" |
| symptom_table 是否含病害名 | **不含**。只有症状词（中英），没有 disease 字段 |
| quarantine jsonl 是否可用 | **不可用**。`reason` 字段自述"句子来自搜索摘要，无法逐字回源核对" |
| antivirals 证据句可抽取率 | **2%**（50 条含 "disease" 的证据句里，只有 1 条是真正的植物病害名） |
| 两条 spec 路径合计 | **70 个病害名 / 101 条病毒-病害链接** |
| 加补充文献语料后 | **185 个病害名 / 580 条链接** |
| 对 ≥300 名的验收线 | **未达到**（原因见 §5，不是脚本漏抽） |

---

## 1. 素材实测

### 1.1 `src/knowledge/rag/databases/dpv_md/`

- 文件数：**363** 个 `.md`，每病毒一个文件。
- 标题格式：每个文件恰好 1 个一级标题 `# <Virus name>`（363/363），例如
  `# Abutilon mosaic virus`、`# Tomato yellow leaf curl virus-Israel`。
- 元数据行：`##### Family: Geminiviridae`、`##### Genus: Begomovirus`、
  `##### Species: <name> | Acronym: <acronym>`、`### DPV NO: 373 April 2000`。
- 二级/三级章节（`### ` 计数，前 12）：

  | 章节 | 文件数 | 占比 |
  |---|---|---|
  | Geographical Distribution | 357 | 98.3% |
  | Figures | 349 | 96.1% |
  | Transmission by Vectors | 348 | 95.9% |
  | Relationships | 348 | 95.9% |
  | Introduction | 346 | 95.3% |
  | Relations with Cells and Tissues | 346 | 95.3% |
  | Host Range and Symptomatology | 340 | 93.7% |
  | **Main Diseases** | **338** | **93.1%** |
  | Properties of Particles | 334 | 92.0% |
  | Purification | 332 | 91.5% |
  | Notes | 309 | 85.1% |
  | Ecology and Control | 54 | 14.9% |

- **没有独立的 "Disease" 数据字段**。"### Main Diseases" 下是英文散文，通常以
  "Causes a severe mosaic disease of cassava…" 开头——这是**症状描述**，不是病害名。
  例如 `Abutilon_mosaic_virus.md` 的 Main Diseases 全文是
  "Causes mosaic (variegation) in leaves of malvaceous plants…"，没有任何
  "X disease" 名称。
- 全库 `disease` 词出现 **1,990** 次；但其中 363 次是目录里的 "Main Diseases"，
  另有大量参考文献书名（*Tropical Diseases of Legumes*、*Compendium of Tobacco
  Diseases*）。去掉 References 章节后，`… disease` 形式的候选只有 **447 处**。
- 447 处经名称判定后保留 **122 处**，去重 **70 个**病害名。
- 典型噪声（必须过滤）：
  - 目录/正文 "main disease(s)"：690 次；
  - "the disease"、"this disease"、"a similar disease"；
  - "Causes a severe mosaic disease"（描述句）；
  - 参考文献书名（"Plant Virus Diseases"、"Citrus Diseases and their Control"）；
  - 品种名（"Butcher's Disease Resister" 是马铃薯品种）；
  - 病毒名（"Fiji disease virus"、"Groundnut rosette virus disease"）。

### 1.2 `data/site/symptom_table.json`

- **实际 4,390 行**，不是任务说明里的 3,818。仓库里另有
  `symptom_table.base3818.json`，3,818 是旧基线；当前文件已扩到 4,390。
- 字段（12 个）：
  `source, entry, virus, host_cn, host_latin, family, symptoms, parts,
  symptoms_std, parts_std, evidence_grade, verify_status`
- 内容：3,818 行级别的"病毒 × 寄主 × 症状"记录；`symptoms` 是中英混排的症状词
  （"花叶; 斑驳; 黄斑"），`symptoms_std` 是规范化的中英症状词
  （"花叶 mosaic; 斑驳 mottle; 黄斑"）。
- **没有任何病害名字段**。本层只把它当"病毒名词典"用（1,511 个不同 virus 值），
  不从症状反推病名——这是任务红线，也是数据事实。

### 1.3 `src/knowledge/symptom_harvest/out/verified/quarantine_deepseek.jsonl`

- **4,012 行**，字段：`virus, symptom_text, symptoms_zh, n_sentences, reason`。
- 与任务描述一致（4,012 行 `{virus, symptom_text, ...}`）。
- `reason` 全部为："句子来自搜索摘要（snippet/summary），无法逐字回源核对"。
  → 该文件可以作为症状层的补充，但**不能作为病害名的出处**，故未纳入抽取。

### 1.4 `data/site/eppo_gallery.json`

- **925 行**，字段：
  `code, virus, virus_latin, virus_ictv, photo_id, thumb, full, caption,
  photographer, hosts, hosts_latin, hosts_cn, symptoms, parts, page`
- `caption` 大多为空；**15 条** caption 含 "disease"，且都是带病毒名的照片说明，例如：
  - "Reddening of the leaves … after infection with **little cherry disease**"
  - "Symptoms of **apple chat fruit disease**"
  - "External and internal symptoms of **potato tuber ringspot disease**"
- 可用作独立小源（`EPPO_gallery`），每条带 `photo_id`，可回溯。

### 1.5 `data/site/antivirals.json`

- 顶层结构：`generated / stats / compounds`（不是 `viruses[]`）。
  `stats: {compounds: 1670, viruses: 407, pairs: 2055, papers: 1230}`。
- `compounds[]` 每项：`name, n_viruses, n_pairs, n_papers, viruses[]`；
  `viruses[]` 每项：`virus, n, evidence, doi, pmid, years`。
- `evidence` 是**截断的短句/短语**（通常 10–60 词），不是完整摘要。
- 2,055 条 virus-evidence 记录中，**仅 50 条（2.4%）含 "disease"**。

#### 50 条含 "disease" 的证据句：人工分类

逐条看过（见 `build_diseases.py` 运行日志可复现），分类如下：

| 类别 | 条数 | 例子 |
|---|---:|---|
| 真正的植物病害名 | **1** | "…against **Sharka disease** caused by the plum pox virus" |
| 边缘可用（通用但常见） | 1 | "…can fight against **tobacco mosaic disease**" |
| 动物病害（非植物） | 9 | "suppressed the growth of **Newcastle disease**"（Newcastle disease virus） |
| 泛化描述 | 28 | disease severity / disease index / disease incidence / disease resistance |
| 其他泛化/缩写 | 11 | "PRSV disease"、"CMV disease"、"PMV/SPMV necrotic disease"（描述性） |

**可抽取率 = 1/50 = 2%**（宽口径 2/50 = 4%）。

原因：`evidence` 记录的是"化合物对病毒有效"的证据，句子主语是化合物/病毒，
病害名即使出现也多是 "disease severity/index" 这种不可命名的表述；真正写成
"X disease" 的只有 Sharka 和 tobacco mosaic 两条。

### 1.6 补充文献语料（本次为达到链接量而启用，默认开，可关）

| 文件 | 规模 | 有 DOI/PMID | 病害名密度 |
|---|---|---|---|
| `src/knowledge/literature_tracker/pubmed_records/pv_texts/*.json` | 1,113 篇，946 篇含 disease | 有 doi + doc_id | 中 |
| `src/knowledge/literature_tracker/pubmed_records/pmc_fulltext/*.txt` | 956 篇，761 篇含 disease | 文件名即 PMCID | 中 |
| `src/knowledge/literature_tracker/data/papers.json` | 33,325 篇，14,961 篇含 disease | 有 pmid + doi（32,677 条有 doi） | 中（含人类病毒噪音） |

---

## 2. 抽取设计（`build_diseases.py`）

### 2.1 两条 spec 路径

**A. DPV 路径**
- 输入：`dpv_md/*.md` 全文（剔除 References 章节）+ `dpv_gallery.json` caption。
- 病毒：文件 H1 标题（每文件一个病毒）。
- 正则：`(?<![A-Za-z0-9])([A-Za-z][\w'’\-]*(?:\s+[\w'’\-]+){0,5})\s+disease\b`。
- 链接粒度：文件级（`match: "document"`），每条带 `ref`（md 文件名）和原文句子。

**B. 文献路径（antivirals）**
- 输入：`compounds[].viruses[].evidence`。
- 病毒：同一行的 `virus`；`doi`/`pmid` 原样保留。
- 链接粒度：句级（`match: "sentence"`）。

### 2.2 补充路径（`literature_pvtext`，`--no-supplement` 可关）

- 输入：`pv_texts`、`pmc_fulltext`、`papers.json`。
- 句级：句子中同时出现病名 + 植物病毒名（同一句）。
- 文档级：`papers.json` 摘要中若出现 1–3 个植物病毒名，允许跨句关联
  （`match: "document"`）；>3 个病毒名的综述直接跳过，避免乱配。
- 病毒词典只取 DPV 标题 + symptom_table 的 virus 值，并剔除
  "and potato virus"、"Potyviridae family" 这类解析残渣。

### 2.3 名称判定（核心防编造规则）

候选必须**逐字出现在原文**，再满足以下全部条件才收：

1. 长度 1–5 词，无 the/of/for/and 等功能词，无形容词/动词；
2. 无数字、无 2–6 位全大写缩写（CMV、PRSV、NBS-LRR 均拒）；
3. 不含 virus / viroid / satellite / pathogen / strain / isolate 等词；
4. 不含人类/动物病害词（coronavirus、Newcastle、bluetongue 等）；
5. 不含真菌/细菌/线虫病原词（Fusarium、powdery、bacterial 等）；
6. 不能全是寄主名（"potato"、"bean"）、也不能全是寄主+器官（"rose leaf"）；
7. **必须至少满足一项**：含症状/病理词（mosaic、streak、leafroll、canker…）、
   含病害专名（sharka、tungro、rhizomania、cadang-cadang…）、
   或整体是首字母大写的专名（且排除句首大写造成的假专名）；
8. 单名短语必须属于病害专名表（"blight"、"wilt"、"smut" 这类裸症状词一律拒）。

> 这套规则的目标是**宁可少收，不可错收**。每一条链接都保留原文 snippet，
> 任意一条都可以人工回查。

### 2.4 归一化与 ID

- 合并键：小写 + 连字符/下划线/斜杠转空格 + 去标点 + 折叠空白；
  `yellow-vein` 与 `yellow vein` 合并，`Leafroll` 与 `Leaf roll` 不合并（语义不同）。
- 展示名：取出现次数最多的 surface form，首字母大写，保留原有内部大小写
  （`Fiji disease` 不会变成 `fiji disease`）。
- `disease_id`：按合并键字典序排序后 `PVDB-D00001…`，稳定可复现。
- 输出：`data/site/disease_index.json` + `src/knowledge/disease_entities/data/` 副本，
  均为临时文件 + `os.replace` 原子写。

---

## 3. 实测结果

### 3.1 全量（默认，含补充语料）

```
diseases            : 185
virus-disease links : 580
unique viruses      : 243
by_source           : DPV 88 | EPPO_gallery 11 | literature 2 | literature_pvtext 479
unique names/source : DPV 65 | EPPO_gallery 5 | literature 2 | literature_pvtext 132
documents_scanned   : DPV_md 363 | DPV_gallery 27 | EPPO_gallery 15 | antivirals 50
                      pv_texts 946 | pmc_fulltext 761 | papers 14961
raw mentions        : DPV 120 | EPPO_gallery 11 | literature 2 | literature_pvtext 603
```

### 3.2 仅两条 spec 路径（`--no-supplement`）

```
diseases            : 70
virus-disease links : 101
```

补充语料贡献了 115 个新病名、479 条链接；它解决的是"链接量"和"召回"，
但每条仍带出处（DOI/PMID/文件名 + 原句）。

### 3.3 与验收线对比

| 指标 | 目标 | 实测 | 结论 |
|---|---:|---:|---|
| 去重病害名 | ≥300 | **185** | 未达标（见 §5） |
| 病毒-病害链接 | ≥500 | **580** | 达标 |
| 编译检查 | 通过 | `py_compile` 通过 | 达标 |

---

## 4. 样本（可直接回查）

| ID | 病害名 | 病毒 | 来源 | 出处 | 原文片段 |
|---|---|---|---|---|---|
| PVDB-D00010 | Apple scar skin | Apple scar skin viroid | DPV | Apple_scar_skin_viroid.md | "…results in a high incidence of apple scar skin disease" |
| PVDB-D00015 | Banana bunchy top | banana bunchy top virus | literature_pvtext | 10.3389/fpls.2024.1467331 | "Banana bunchy top disease is caused by…" |
| PVDB-D00041 | Cassava vein mosaic | Cassava vein mosaic virus | DPV | Cassava_vein_mosaic_virus.md | "Cassava vein mosaic disease was first described by…" |
| PVDB-D00130 | Rice tungro | Rice tungro bacilliform virus / spherical virus / tungro virus | DPV | 3 个 md | "Rice tungro disease was first described by…" |
| PVDB-D00135 | Sharka | Plum pox virus | literature | 10.3389/fpls.2021.726881 | "…against Sharka disease caused by the plum pox virus" |

（`Sharka` 共 20 条链接；`Rice tungro` 19 条。）

---

## 5. 为什么没到 300 个名字（数据限制，不是脚本漏抽）

1. **DPV 不以"病害名"组织内容。** 363 个文件里 `disease` 出现 1,990 次，但
   去掉目录和参考文献后，`X disease` 形式只有 447 处；其中大多数是
   "causes a severe mosaic disease" 这类描述，能判为名称的只有 122 处、70 个名。
   DPV 的 Main Diseases 段落本身是症状散文，没有可枚举的病害名列表。
2. **antivirals 证据句太短。** 2,055 条里只有 50 条含 "disease"，人工看完只有
   1 条真名（Sharka）。它的设计目的是"化合物-病毒"证据，不是"病毒-病害"。
3. **symptom_table / quarantine 没有病名字段。** 前者只有症状词，后者自述来源
   不可逐字回源；按"绝不从症状反推"的红线，二者都不能用于病名。
4. **补充文献语料的名字高度重复。** 946 篇 pv_texts + 761 篇 PMC + 14,961 篇摘要
   一共只贡献 132 个新名；再放宽只能引入 "enhanced disease"、"significant
   disease"、"NBS-LRR disease" 这类垃圾实体，违背"诚实优先"。

**结论：185 是这批素材在"逐字有出处 + 名称判定"约束下的实际上限附近的值。**
要上到 300+，需要引入外部病害名词表（PVDCDB 的 4,831 名、EPPO/ICTV 病害表）
做词典匹配，而不是从现有文本里继续抽。这属于下一步的数据采购/字典工程，
不是本脚本能靠调参解决的。

---

## 6. 已知噪音与使用注意

1. **`match: "document"` 不等于因果。** 它表示"病名与该病毒出现在同一文件/同一篇
   文献"，不是"该病毒导致该病害"。`match: "sentence"` 才是同句共现。
   消费方应把 `document` 当候选、把 `sentence` 当较强证据；`snippet` 必须展示。
2. **DPV 文件级链接有交叉引用噪声。** 例如 *Maize rough dwarf virus* 的
   Introduction 提到 "aster yellows disease"（共感染语境），会被记为
   Aster yellows → MRDV。已用"同句出现其他病毒名则跳过"降低此类噪声，但无法清零。
3. **个别泛化名仍在。** `Big vein`、`Bushy top`、`White tail`、`Top working`
   等边界实体建议在入库前人工过一遍 top 100。
4. **同名异写未完全合并。** `Grapevine leaf roll` / `Grapevine leafroll`、
   `Potato Leaf Roll` / `Potato leafroll`、`Passion fruit woodiness` /
   `Passionfruit woodiness` 仍为独立条目（连字符/空格规则不合并复合词）。
   这是有意的保守策略：合并错比不合并更难回滚。

---

## 7. 复现

```bash
# 全量（默认，含补充文献）
C:/Python312/python.exe -I src/knowledge/disease_entities/build_diseases.py

# 只看 stats，不写文件
C:/Python312/python.exe -I src/knowledge/disease_entities/build_diseases.py --report

# 仅两条 spec 路径（DPV + antivirals）
C:/Python312/python.exe -I src/knowledge/disease_entities/build_diseases.py --no-supplement

# 编译检查
C:/Python312/python.exe -m py_compile src/knowledge/disease_entities/build_diseases.py
```

产物：
- `data/site/disease_index.json`（主产物）
- `src/knowledge/disease_entities/data/disease_index.json`（副本，字节一致）

---

## 8. 扩展轮（2026-11-03，DPV 深扫 + 文献全库）

### 8.1 结果对比

| 指标 | 初轮（历史基线） | 扩展轮（当前产物） | 变化 |
|---|---:|---:|---|
| 去重病害名 | 185 | **469** | +284 |
| 病毒-病害链接 | 580 | **10,830** | +10,250 |
| DPV 来源链接 | 88 | 47 | -41（见 8.2） |
| literature_pvtext 链接 | 479 | **10,773** | +10,294 |
| EPPO_gallery 链接 | 11 | 8 | -3 |
| literature（antivirals）链接 | 2 | 2 | 0 |
| EPPO（disease_eppo.json）链接 | — | 0 | 6 个名，0 条病毒链接 |
| confident / needs_review | — | **401 / 68** | — |
| 文献扫描量 | 946 pv_texts | **33,325 篇** | 全库 |

> 名与链接都达到验收线（≥400 名 / ≥1,200 链接）。DPV 链接数下降不是漏抽：
> 扩展轮不再把“Relationships / Notes / 图注”里对其他病毒的交叉引用
> 硬挂到当前页病毒上；这些命中保留为 **name-only 实体**（`viruses: []`，
> `needs_review`），因此 DPV 唯一名仍是 57，而链接从 88 降到 47。
> 这是准确性优先的取舍，逐条可在 `first_seen` / `snippet` 回查。

### 8.2 DPV 深扫（363 md，纯本地）

- 实际扫描 **346** 个 md；17 个标题是 `Closterovirus group`、`Potyvirus group`
  这类属/组/科页面，不是单一病毒，跳过（否则会把整页的交叉引用挂到属名上）。
- 每个 md 按 `###` 章节切开，**`### Main Diseases` 全文逐句解析**，不再只取
  第一次 `X disease`。`stats.dpv_main_diseases_hits = 20`。
- 命名式从 1 种扩到 3 种：
  - `X disease`（主形式，仍是绝大多数）；
  - `X yellows`（beet yellows、lettuce necrotic yellows、malva yellows…）；
  - `infectious X`（infectious chlorosis、infectious variegation…）。
- 解析器改为**整块名词短语**（chunk），在功能词 / 动词 / virus / infection /
  symptom 处断开，再裁掉前置形容词。这样 `Tomato yellow leaf curl disease`
  得到 `Tomato yellow leaf curl`，不会截成 `Tomato yellow`。
- 继续排除：目录词（main disease / the disease）、*斜体*内的书名与拉丁寄主名、
  品种名（Butcher's Disease Resister）、`X disease virus` 后缀、人类/动物病害、
  真菌/细菌/线虫/植原体病害、病毒属/科词。
- 交叉验证：同一名在 **≥2 个独立 md** 或 **≥2 次命中** → `confident`；
  单 md 单次 → `needs_review`，不丢弃。
- 链接规则收紧：只有 `Main Diseases` 或“本页病毒在句中/主题章节”才建链接；
  `Relationships`、`Notes`、`Figures` 中未点名本页病毒的句子只建 name-only 实体。
- **DPV 自身唯一名 57 个**。初轮 65 个里包含 `aster yellows`（植原体）、
  `leaf curl`、`ringspot` 等泛化/非病毒名；扩展轮的黑名单把它们剔除了。
  DPV 的 `Main Diseases` 本质上是症状散文，不是可枚举的病名表（见 §5），
  57 是“逐字有出处 + 名称判定 + 非病毒黑名单”下的实测值。

### 8.3 文献语料扩到全库

- 输入换成 `src/knowledge/literature_tracker/data/papers.json`：**33,325 篇** title+abstract
  （77 MB，一次 `json.load`）。旧 946 篇 `pv_texts` 路径不再使用。
- 同句/同摘要必须同时出现“病名式”与“已知植物病毒名”：
  - `match: "sentence"`：病名与病毒在同一句；
  - `match: "document"`：同一摘要，且摘要只点名 **1 个**植物病毒
    （2 个及以上时只允许句级链接，避免综述把每个病名挂到每个病毒）。
- 病毒匹配器按 `src/tools/chemistry/harvest_compound_papers.py` 的思路重写：
  first-token 桶 + 词边界短语正则，避免 4,600 条正则逐句全表扫描。
  词表 4,601 个拼写：DPV H1 + symptom_table + `Plant_Virus_Ref.Info.tsv`
  的 Species_NCBI / Species_ICTV / Species_Canonical / Virus name(s)。
  另用 `data/site/virus_aliases.json` 的 **1,345 个无歧义缩写**，
  并屏蔽 HSV/NDV/CMV/RSV 等人类/兽医缩写。
- 裸症状名（不带 disease/yellows 的 `tomato yellow leaf curl`、
  `cassava brown streak`）只在满足以下任一条件时收：
  1. 同一归一化名在语料里也以 `X disease` / `X yellows` 出现过；
  2. 已是 DPV / EPPO / gallery 的已知名；
  3. 在 **≥2 篇独立文献**里出现。
  单篇、未验证的裸名直接丢弃（`bare_unvalidated` 535 次）。
- 每篇保留 `doi` / `pmid`；每条链接 `snippet ≤ 200` 字符。

### 8.4 新黑名单与拦截计数

在初轮黑名单上新增：

- **泛化短语**：the disease / main disease(s) / viral disease / disease
  symptoms / disease resistance / disease management / disease control /
  disease triangle / disease severity / disease index …；
- **裸症状**：mosaic / mottle / ringspot / leaf curl / yellow mosaic /
  yellow vein / golden mosaic / spotted wilt / red ringspot / bushy stunt …；
- **非病毒病害短语**：citrus greening / huanglongbing / citrus canker /
  late blight / sheath blight / stalk rot / root rot / powdery mildew /
  aster yellows / white tail …；
- **人类/动物**：human / patient / coronavirus / Newcastle / prawn / fish …；
- **病毒分类词**：potyvirus / begomovirus / crinivirus / dichorhaviruses /
  bunyavirus …（含复数形式）；
- **研究/句子残片**：mechanisms / underlying / influence / controlling /
  multiple / modified / engineered / chimeric / constitutive / anti- /
  aphid-vectored / rod-shaped / pararetrovirus …；
- **结构规则**：含 resistance / management / control / triangle 直接丢；
  `X disease virus` 后缀丢；*斜体*书名丢；一 token 名必须是
  sharka/tungro/rhizomania/… 级别的专名。

实测拦截：

```
blacklist_blocked_total           : 6,193
top5 reasons                      : generic_phrase 1,644 | all_generic 1,329 |
                                    bare_without_host 1,091 |
                                    bare_unvalidated 535 | single_generic 472
top5 blocked phrases (candidate)  : mosaic 471 | main 361 | stunting 212 |
                                    necrosis 198 | chlorosis 131
```

### 8.5 归并、EPPO 与 ID

- 归一化：lower → 连字符/下划线/斜杠转空格 → 去标点 → 折叠空白；
  末尾 `disease(s)` 去掉后作为合并键。`yellow-vein` 与 `yellow vein` 合并；
  `seed-borne` 与 `seedborne` 这类复合词仍分开（有意的保守策略）。
- 三源按合并键归并：DPV / EPPO_gallery / literature_pvtext / literature。
- `data/site/disease_eppo.json` 本次**存在**（另一个代理产出）：6 条病害、
  0 条 virus_links。按 `disease_name` 归一后并入，`source='EPPO'`，
  病名末尾 `disease` 去掉以与 DPV/文献合并，条目带 `eppo_code` / `eppo_url`。
  `stats.eppo_merge = "merged:6"`。若文件不存在，脚本会写
  `skipped_file_absent` 并继续（本次未触发）。
- `disease_id` 仍按合并键字典序分配 `PVDB-D00001…`。
  **ID 只在单次构建内稳定**：语料或黑名单变化都会重排，消费方不要跨构建持久化 ID。

### 8.6 置信标记

- `confident`：EPPO / EPPO_gallery；或 DPV ≥2 个 md / ≥2 次命中；
  或 ≥2 篇独立文献；或 DPV + 文献跨源互证。
- `needs_review`：单篇文献单次命中、单 md 单次命中、或只有 name-only
  实体（`viruses: []`，例如 DPV 交叉引用里的 `Alomea`、`Cristacortis`）。
- 当前 **401 confident / 68 needs_review**。`needs_review` 不是垃圾：
  它们有逐字出处句，只是独立证据不足。

### 8.7 5 条样本（本次运行打印）

| ID | 病害名 | 置信 | 病毒 | 来源 | 出处 |
|---|---|---|---|---|---|
| PVDB-D00001 | Abutilon mosaic | confident | Abutilon mosaic virus | literature_pvtext | 10.1007/s00705-003-0235-1 |
| PVDB-D00119 | Citrus Leprosis | confident | Citrus leprosis virus | literature_pvtext | 10.1094/PHYTO-02-17-0042-R |
| PVDB-D00238 | Okra enation leaf curl | confident | Ageratum yellow vein China virus | literature_pvtext | 10.1002/arch.21984 |
| PVDB-D00351 | Squash mosaic | confident | Cucumber green mottle mosaic virus | literature_pvtext | 10.1094/PDIS-09-13-0996-PDN |
| PVDB-D00010 | Alomea | needs_review | （name-only） | DPV | Rubus_yellow_net_virus.md / “‘Alomea’ disease of Colocasia” |

### 8.8 复现

```bash
# 全量（DPV + gallery + antivirals + papers.json + EPPO）
C:/Python312/python.exe -I src/knowledge/disease_entities/build_diseases.py

# 只看 stats，不写文件
C:/Python312/python.exe -I src/knowledge/disease_entities/build_diseases.py --report

# 不跑 papers.json（DPV/gallery/antivirals/EPPO 仍跑）
C:/Python312/python.exe -I src/knowledge/disease_entities/build_diseases.py --no-supplement

# 编译检查
C:/Python312/python.exe -m py_compile src/knowledge/disease_entities/build_diseases.py
```

产物：
- `data/site/disease_index.json`
- `src/knowledge/disease_entities/data/disease_index.json`（字节一致副本）

### 8.9 已知限制（扩展轮仍成立）

1. **`match: "document"` 不是因果。** 它只表示“同一文件/摘要共现”；
   `match: "sentence"` 才是同句共现。消费方应把 `document` 当候选。
2. **DPV Main Diseases 仍是症状散文。** 57 个 DPV 名里相当一部分是
   “X disease” 的整块短语；DPV 没有结构化 disease 字段。
3. **DPV 交叉引用保留为 name-only。** `Alomea`、`Cristacortis` 这类
   出现在别的病毒页面里的病名，`viruses: []` + `needs_review`，
   不硬挂当前页病毒。
4. **同名异写仍有。** `Papaya ring spot` / `Papaya ringspot`、
   `Passion fruit woodiness` / `Passionfruit woodiness`、
   `Pea seed-borne mosaic` / `Pea seedborne mosaic` 仍是独立条目。
5. **缩写匹配有残余风险。** 已屏蔽人类/兽医缩写，并用“无歧义 + 目标唯一”
   门控；但 `CMV` 这类同名缩写被整体排除，可能少收一些黄瓜花叶病文献。
6. **ID 不跨构建稳定。** 见 8.5。
