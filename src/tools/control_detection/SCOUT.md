# 防控/检测层（control & detection）本地素材盘点

> 盘点日期：2026-11-03
> 模块：`src/tools/control_detection/`（本轮只读其他目录，写入仅限本目录）
> 对标：PVDCDB 的 12 类方法标签 + 455 条 EPPO 方法记录（NAR 2026，DOI `10.1093/nar/gkag1094`）
> 原则：**本地有什么建什么；没有的写成缺口，不用推断、关键词联想或模板句补数**。

---

## 0. 结论先行

| 问题 | 结论 |
|---|---|
| 能建病毒–EPPO code 种子表吗？ | **能**。`data/site/eppo_gallery.json` 有 925 条照片记录、**123 个唯一 EPPO code**；与 `src/tools/virus_photos/eppo_virus_photos.tsv` 的 code 集合完全一致（123 = 123）。 |
| 能给种子表补检疫/警报状态吗？ | **部分能**。`data/site/outbreak_context.json` 有 1,633 条疫情事件，其中 144 条带 `virus_ictv_name`；用 ICTV 名精确匹配到 **28 个 EPPO code、109 条事件**。只有 1 个 code 命中的是 `event_type=quarantine`，其余是报告/警报/根除等事件——**事件 ≠ 检疫法规状态**，只能写进 `status_notes` 并注明来源事件类型。 |
| 有本地方法记录（可映射 12 类）吗？ | **有，但只在 4 类上站得住**。7,188 条记录分三档：**4,779 条设计层**（PCR 引物设计，非湿实验）、**440 条引用直接支持**（DPV 正文/标题里能看到方法词）、**1,969 条上游关键词未核验**（`quote_supports_method=false`，单独计数、不进"已验证"口径）。其余 7 类本地为 **0 条**。 |
| 能凑出 455 条 EPPO 方法记录吗？ | **不能，也不应凑**。本地没有任何 EPPO PM 7/PM 3/PM 9 正文或 datasheet 方法段；`src/web/site/alerts/` 只是疫情浏览器前端，不含方法文本。要 455 条必须抓 EPPO。 |
| 本轮交付能做到什么？ | 123 条 EPPO 种子 + 有据可查的方法记录（按证据等级分层）+ 12 类词表（含每类覆盖数与 `coverage_level`），缺口在 JSON 里显式标 `gap`。 |

---

## 1. 逐文件盘点（真实 schema，均为实测）

### 1.1 `data/site/eppo_gallery.json` — EPPO 照片库

| 项 | 实测值 |
|---|---|
| 结构 | JSON 数组 |
| 行数 | **925** |
| 唯一 `code` | **123** |
| 字段 | `code`, `virus`, `virus_latin`, `virus_ictv`, `photo_id`, `thumb`, `full`, `caption`, `photographer`, `hosts`, `hosts_latin`, `hosts_cn`, `symptoms`, `parts`, `page` |

字段非空率（925 行）：

| 字段 | 非空 | 说明 |
|---|---|---|
| `code` | 925/925 | EPPO code（如 `AMV000`、`TOBRFV`） |
| `virus` | 925/925 | 多为 ICTV 双名（如 `Begomovirus dolichoris`），123 个 code 中 **102 个**为该形式 |
| `virus_latin` | 925/925 | 英文通用名（`Dolichos yellow mosaic virus`）或 EPPO 旧写法 |
| `virus_ictv` | 925/925 | 与 `virus` 同值 |
| `photo_id`/`thumb`/`full` | 925/925 | 照片 ID 与 EPPO CDN 链接 |
| `caption` | 887/925 | 照片说明 |
| `photographer` | 917/925 | 摄影者/机构 |
| `hosts` / `hosts_latin` / `hosts_cn` | 679/925 | 宿主列表 |
| `symptoms` | 325/925 | 症状标签 |
| `parts` | 546/925 | 拍摄部位 |
| `page` | 925/925 | **`https://gd.eppo.int/taxon/{code}/photos`**（照片子页，不是 datasheet） |

**对 12 类的支撑**：仅支撑 `inspection` 的**弱旁证**（照片 = 田间/实验室症状影像），**不构成检验程序**。不能据此生成任何方法记录。
**可用作**：病毒 ↔ EPPO code 的唯一权威映射（本地）。

**缺口**：
- `page` 指向 `/photos`，不是 `/datasheet`；datasheet 里的 "Phytosanitary measures / Detection and inspection" 段落本地**没有**。
- 21 个 code 的 `virus` 不是 ICTV 双名形式（见 §1.2 末），按字符串匹配会漏；本模块按 code 建种子表，不依赖名称形态。

---

### 1.2 `src/tools/virus_photos/eppo_virus_photos.tsv` — 照片清单（画廊的表格镜像）

| 项 | 实测值 |
|---|---|
| 结构 | TSV，表头 1 行 |
| 行数 | **925** |
| 字段 | `eppo_code`, `virus_name`, `photo_id`, `thumb_url`, `full_url`, `caption`, `photographer`, `photo_page` |
| code 集合 | **123 个，与 `eppo_gallery.json` 完全一致** |

**对 12 类的支撑**：与 1.1 相同（无方法语义）。
**用途**：交叉校验 code 集合；本轮用它与 gallery 做集合一致性断言。

`eppo_gallery.json` 中 21 个非 ICTV 双名形式的 code（seed 表仍保留，因为它们确为 EPPO 收录的植物病原）：

```
APCF00 Apple chat fruit agent        AFL000 Apple flat limb agent
AFCVD0 Apple fruit crinkle viroid    ARW000 Apple rubbery wood agent
PBCVD0 Apscaviroid pustulapyri       ASBVD0 Avsunviroid albamaculaperseae
BLCV00 Beet leaf curl virus          CSB000 Citrus blight agent
CILV00 Citrus leprosis disease       CCCVD0 Cocadviroid cadangi
CBCVD0 Cocadviroid rimocitri         LRNA00 Lettuce ring necrosis agent
TASVD0 Pospiviroid apicimpeditum     TCDVD0 Pospiviroid chloronani
CEVD00 Pospiviroid exocortiscitri    PSTVD0 Pospiviroid fusituberis
CSVD00 Pospiviroid impedichrysanthemi CLVD00 Pospiviroid latenscolumneae
PCFVD0 Pospiviroid parvicapsici      PVYNTN Potato virus Y tuber necrosis strain
RLCV00 Raspberry leaf curl virus
```

> 说明：类病毒（viroid）的 ICTV 名也是 "属 + 种加词"（如 `Pospiviroid exocortiscitri`），上面的判断只是正则 `^[A-Z][a-z]+virus ` 的产物，不代表分类地位；`Apple ... agent` / `Citrus blight agent` 是 EPPO 的未定病原条目。种子表统一按 EPPO code 收录，不按分类地位筛选。

---

### 1.3 `src/web/site/alerts/` — 疫情上下文**前端**（不是数据目录）

| 文件 | 内容 |
|---|---|
| `index.html` | 静态页面，标题 "Outbreak context layer"，说明口径："official pest reports (IPPC/NAPPO), curated alerts (EPPO), EFSA horizon scanning, fast signals (ProMED) and regulatory notices"。 |
| `app.js` | 浏览器端脚本，运行时 `fetch('/data/outbreak_context.json' | '/data/outbreak_sources.json' | '/data/outbreak_summary.json')`。 |

**关键事实**：`src/web/site/alerts/` **本身不含任何方法记录**，只是 `/data/outbreak_*.json` 的展示层。真正的数据在 `data/site/outbreak_context.json`（见 1.4）。
**对 12 类的支撑**：0。页面里的 "regulatory notice ≠ outbreak" 提示只能作为口径参考。
**缺口**：无 PM 7/PM 3/PM 9 正文，无检疫法规清单（A1/A2 或 EU 实施条例附件）。

---

### 1.4 `data/site/outbreak_context.json` — 疫情事件（本轮唯一的"状态"来源）

| 项 | 实测值 |
|---|---|
| 结构 | JSON 数组 |
| 行数 | **1,633** |
| 字段 | `event_id`, `source_id`, `source_name`, `tier`, `access`, `title`, `summary`, `pest_name_raw`, `virus_ictv_name`, `host_name_raw`, `country_raw`, `country_iso3`, `category`, `event_type`, `status`, `official`, `date`, `date_published`, `date_reported`, `date_observed`, `source_url`, `lang`, `revision`, `first_seen_at`, `last_seen_at`, `cluster_key`, `homepage`, `license_note` |

非空率要点：

| 字段 | 非空 | 说明 |
|---|---|---|
| `virus_ictv_name` | **144/1633** | ICTV 双名；其余事件是害虫/真菌/线虫，或未给学名 |
| `host_name_raw` | **0/1633** | 全空，不能做宿主关联 |
| `country_iso3` | 1,075/1633 | 国家 |
| `status` | 1,633/1633 | `unknown` 1,612 / `confirmed` 19 / `suspected` 2 |
| `event_type` | 1,633/1633 | `report` 673、`first_report` 426、`official_report` 265、`alert` 103、`quarantine` 64、`outbreak` 36、`eradication` 33、`interception` 11、`regulation` 10、`horizon_scan` 5、`emerging_alert` 4、`new_host` 3 |
| `tier` | 1,633/1633 | `official_alert` 1,364 / `official_report` 269 |
| `source_id` | 1,633/1633 | `eppo_reporting` 1,314、`eppo_alert` 45、`ippc` 261、`nappo` 8、`efsa` 5 |

与 EPPO code 的可连接性（实测）：

- 用 `virus_ictv_name` 精确匹配种子表 `virus`（小写）：**109 条事件 → 28 个 code**。
- 用 `pest_name_raw` 精确匹配 `virus_latin`：仅 12 条。
- 28 个 code 的事件类型分布：`first_report` 45、`report` 29、`official_report` 20、`eradication` 7、`alert` 4、`quarantine` 1、`regulation` 1、`interception` 1、`outbreak` 1。

**对 12 类的支撑**：

| 标签 | 能否支撑 | 依据 |
|---|---|---|
| quarantine | **弱**（1 条事件） | `event_type=quarantine` 且能匹配到病毒的只有 1 条。事件表示"某地报告了检疫性有害生物"，**不是检疫措施本身**。 |
| pathway risk control | 无 | 无途径、贸易量、风险等级字段。 |
| inspection | 无 | 无查验记录字段。 |
| 其余 9 类 | 无 | 事件元数据不含方法。 |

**结论**：只用于 `status_notes`（"该 code 在本地疫情事件里出现过什么类型的事件"），**不生成方法记录**。

---

### 1.5 `src/knowledge/symptom_harvest/out/verified/quarantine_deepseek.jsonl` — 症状，不是防控

| 项 | 实测值 |
|---|---|
| 结构 | JSONL |
| 行数 | **4,012** |
| 字段 | `virus`(4012/4012), `symptom_text`(4012/4012), `symptoms_zh`(**0/4012，全 null**), `n_sentences`(4012/4012), `reason`(4012/4012) |
| 唯一 `virus` | 4,012（一行一个病毒名，英文通用名形式） |
| `reason` 取值 | 例如 `句子来自搜索摘要（snippet/summary），无法逐字回源核对`——这是**质检等级说明**，不是检疫标记 |

**对 12 类的支撑**：0。文件名含 "quarantine"，但字段里**没有任何 quarantine/alert/status 字段**；`reason` 是证据可追溯性说明，不能当检疫状态。
**可复用**：4,012 个病毒名可作为"方法层缺口清单"的分母（本地方法记录覆盖了多少个病毒）。
**缺口**：无方法、无宿主、无国家、无状态。

> 诚实提示：把这份文件当"检疫病毒名单"会犯两类错误——(a) 把 `reason` 误读为检疫理由；(b) 把 4,012 个名字当成已核实的检疫名单。本模块两者都不做。

---

### 1.6 `data/site/symptom_table.json` — 症状–宿主表

| 项 | 实测值 |
|---|---|
| 结构 | JSON 数组 |
| 行数 | **4,390**（任务描述里的 3,818 是 `evidence_grade=legacy` 的子集，见下） |
| 字段 | `source`, `entry`, `virus`, `virus_raw`, `ictv`, `genus`, `family`, `host_cn`, `host_latin`, `symptoms`, `symptoms_std`, `parts`, `parts_std`, `evidence_grade`, `verify_status`, `grade`, `evidence`, `caption`, `n_sentences`, `ref_records` |
| `source` 分布 | DPV 1,650 / EPPO 1,549 / verified_evidence 506 / PDF 355 / Book 183 / Open-i 41 / PDF-2x 其余 |
| `evidence_grade` | legacy 3,818 / C 388 / A 155 / B 29 |
| `verify_status` | 空 3,818 / verbatim 348 / unreachable 126 / dpv_datasheet 66 / partial 32 |
| 唯一 `virus` | 1,510 |

**对 12 类的支撑**：**0**。症状描述不是诊断方法，也不是目视检查程序；`source=EPPO` 的 1,549 行是 EPPO datasheet 的**症状段**，不含 "Detection and inspection" 段。
**可复用**：1,510 个病毒名；`ictv` 字段仅 550 行非空，其中与 123 个 EPPO code 精确匹配的只有 **3** 个——不能当主连接键。

---

### 1.7 `data/site/antivirals.json` — 化合物–病毒文献层

| 项 | 实测值 |
|---|---|
| 结构 | JSON 对象 |
| 顶层键 | `generated`, `stats`, `compounds` |
| `stats` | `{compounds: 1670, viruses: 407, pairs: 2055, papers: 1230}` |
| `compounds[]` | `{name, n_viruses, n_pairs, n_papers, viruses:[{virus, n, evidence, doi, pmid, years}]}` |

**对 12 类的支撑**：0。这是**抗病毒化合物**（药物/诱抗剂）文献，不是检疫/检测方法；与 12 类标签无交集（PVDCDB 的化学层是独立模块，本平台已在 `src/tools/chemistry`）。
**可复用**：407 个病毒名，用于缺口统计（其中与 EPPO 通用名精确匹配 15 个、与 ICTV 名匹配 1 个）。

---

### 1.8 【额外发现】`src/tools/coverage_audit/out/assertions/assertions_detection.tsv` — 本地唯一的检测方法证据

> 不在任务给的 6 个素材里，但它是本地**唯一**带方法语义的数据，且与"检测"直接相关，因此纳入盘点；用法严格按证据等级分层。

| 项 | 实测值 |
|---|---|
| 结构 | TSV（含跨行字段，须用 csv 模块） |
| 行数 | **106,364** |
| 字段 | `species`, `method`, `target`, `evidence_type`, `source`, `reference`, `detail` |
| `evidence_type` 分布 | `in_silico_design` **103,634** / `literature_text` **2,443** / `review_text` **287** |
| `source` 分布 | `primer_reference.tsv` 103,634 / `literature_tracker` 2,443 / `DPV` 287 |
| `method` 分布 | TILED 68,920、PCR 18,096、qPCR 14,177、DEGENERATE 2,615、RT-PCR 900、ELISA 519、HTS 399、空 287、hybridization 143、biological indexing 75、dot blot 46、multiplex PCR 42、microarray 36、RPA 30、immunocapture 30、LAMP 25、lateral flow 12、CRISPR detection 8、digital PCR 4 |
| 唯一 `species` | **4,791** |
| 与 123 个 EPPO code 的精确匹配 | **113 个 code**（按 `species` = `eppo_gallery.virus` 小写精确匹配）；缺 10 个（见下） |

三类证据的真实含义（**必须区分，否则会夸大**）：

1. `in_silico_design`（103,634 行）：来自 `data/site/primers/primer_reference.tsv`（103,642 条引物，4,789 物种）的**引物设计输出**。`method` 是设计类型（TILED/PCR/qPCR/DEGENERATE）。
   - 能证明："有人为这个病毒设计过 PCR/qPCR 引物"；
   - **不能**证明："该引物经过湿实验验证"或"存在正式诊断协议"。
2. `literature_text`（2,443 行）：`method` 是从文献标题/摘要抽到的**关键词命中**，`detail` 通常就是论文标题。抽查可见错配（例如标题讲 CRISPR 抗性，`method=ELISA`）。只能作 `keyword_match` 等级。
3. `review_text`（287 行）：DPV（Descriptions of Plant Viruses）**正文段落**，`method` 全为空，但文本里确实写 "antisera / precipitin / ELISA / PCR" 等。可作 `review_text` 等级（比关键词强，仍不是协议）。

未匹配到 EPPO code 的 10 个 code：

```
AFL000, APCF00, ARW000, BLCV00, CILV00, CSB000, LRNA00, PVYNTN, RLCV00, SUMV00
```

（多为未定病原条目或 EPPO 旧名/株系名，检测断言里没有同名 ICTV 记录；不强行用模糊匹配补，避免错配。）

**12 类映射可行性（实测行数）**：

| 原始 method / 证据 | 可映射类别 | 原始行数 | 映射依据 |
|---|---|---|---|
| PCR, qPCR, RT-PCR, multiplex PCR, digital PCR, TILED, DEGENERATE | PCR/RT-PCR | 103,634 + 1,120（文本） + 4（DPV） = **104,758** | 方法名直接对应 |
| ELISA | ELISA | 519 + 75 = **594** | 方法名直接对应 |
| immunocapture + DPV 文本中的 antisera/precipitin/serolog | 血清学 | 30 + 269 = **299** | 抗体/抗血清语义 |
| HTS + DPV 文本中的 sequenc | 测序 | 399 + 1 = **400** | 方法名直接对应 |
| hybridization, dot blot, microarray, RPA, LAMP, CRISPR detection, lateral flow, biological indexing | **不映射** | **375** | 不在 12 类里；biological indexing 是**指示植物接种**，不等于目视检查；RPA/LAMP/CRISPR/侧流是等温/CRISPR/免疫层析，不硬塞进 PCR 或 ELISA |

---

### 1.9 【额外发现】`src/tools/coverage_audit/out/assertions/assertions_management.tsv` — 管理策略片段

| 项 | 实测值 |
|---|---|
| 结构 | TSV |
| 行数 | **110** |
| 字段 | `species`, `strategy`, `detail`, `evidence_type`, `source`, `reference` |
| `strategy` | 中文**片段**，多为从句或名词短语（如 `实现对TMV的防控`、`未提及具体防控策略`、`MAPK通路`） |
| `source` | 全部 `literature_tracker`，`evidence_type=literature` |

**对 12 类的支撑**：只有 **2 行**能用严格规则（控制动词 + 媒介靶标）判为媒介控制：

```
Tobamovirus fructirugosum | 通过土壤熏蒸剂DMDS抑制根结线虫（Meloidogyne incognita） | PMID 41877982
Ampelovirus trivitis      | 媒介昆虫粉蚧的生物防治                                | PMID 38461030
```

其余 108 行是诱导抗性、信号通路、生物刺激素、`未提及具体防控策略` 等，**不属于 12 类**，不映射。
**缺口**：无结构化的 "method_category / action / target / dose / timing" 字段。

---

### 1.10 【额外发现】`src/tools/coverage_audit/out/assertions/assertions_vector.tsv` — 传播/媒介关系

| 项 | 实测值 |
|---|---|
| 行数 | **4,273** |
| 字段 | `species`, `vector`, `host`, `transmission_mode`, `evidence_type`, `source`, `reference`, `detail` |
| 非空 | `vector` 3,037；`host` 1,339；`transmission_mode` 1,339 |
| `evidence_type` | literature 1,698 / curated_relationship 1,339 / review_record 944 / review_text 292 |

**对 12 类的支撑**：**0 条方法**。"传播方式"是流行病学属性（非持久性/持久性/半持久性），不是"媒介控制措施"。**不映射到 vector control**，避免把"蚜虫传播"写成"蚜虫防治"。

---

### 1.11 【额外发现】`data/site/name_mapping.tsv` — 名称桥（有限）

| 项 | 实测值 |
|---|---|
| 行数 | 49,408 |
| 字段 | `Lookup_Key`, `ICTV_Name`, `Common_Name`, `Abbreviation` |
| 性质 | 全病毒界（含噬菌体）名称表，不是植物病毒专用 |

**桥接能力实测**：
- `symptom_table.json` 的 1,510 个病毒名 → **203 个**能经 `Common_Name → ICTV_Name` 找到 123 个 EPPO code 之一；
- `quarantine_deepseek.jsonl` 的 4,012 个名字 → 仅 **1 个**（`BYVMV0`）。

**结论**：可作缺口统计的辅助桥，但**不足以**把 4,012 个名称批量映射到 EPPO code；不用于生成主表。

---

## 2. 12 类标签 × 本地证据矩阵（实测）

| # | 标签（key） | 中文 | 本地可映射原始行数 | 产出记录数（实测） | 证据等级 | 判定 |
|---|---|---|---|---|---|---|
| 1 | `quarantine` | 检疫 | 1（事件） | **0** | 事件元数据，非方法 | 缺（只有 status_notes） |
| 2 | `certification` | 认证 | 0 | **0** | — | 缺 |
| 3 | `inspection` | 检验 | 0 | **0** | — | 缺 |
| 4 | `diagnostic_protocol` | 诊断协议 | 0 | **0** | — | 缺（无 PM 7） |
| 5 | `pcr_rt_pcr` | PCR/RT-PCR | 104,758 | **5,900**（4,779 设计 + 70 引用支持 + 1,051 未核验关键词） | design_only / keyword / review | **可建（设计层为主）** |
| 6 | `elisa` | ELISA | 594 | **594**（88 引用支持 + 506 未核验关键词） | keyword / review | **可建，但仅 88 条可核** |
| 7 | `serology` | 血清学 | 299 | **292**（270 引用支持 + 22 未核验） | keyword / review | **可建** |
| 8 | `visual_inspection` | 目视检查 | 0 | **0** | — | 缺（症状描述 ≠ 检查程序） |
| 9 | `sampling` | 取样 | 0 | **0** | — | 缺 |
| 10 | `sequencing` | 测序 | 400 | **400**（10 引用支持 + 390 未核验关键词） | keyword / review | **可建，但仅 10 条可核** |
| 11 | `vector_control` | 媒介控制 | 2 | **2**（2 引用支持） | 文献片段 | 极弱，保留但标 `fragment` |
| 12 | `pathway_risk_control` | 途径风险控制 | 0 | **0** | — | 缺 |

**记录分档**（`records_design_only` / `records_quote_supported` / `records_unverified_keyword`，三者相加 = `records`）：

| 档位 | 含义 | 条数 |
|---|---|---|
| `records_design_only` | 引物/探针**设计输出**，有序列但无湿实验 | 4,779 |
| `records_quote_supported` | 记录所引用的本地文本里**能看到方法词**（DPV 正文、标题命中） | 440 |
| `records_unverified_keyword` | 上游把方法标成 ELISA/RT-PCR 等，但本模块展示的标题里**看不到方法词** | 1,969 |

**覆盖结论**：12 类中 **4 类有实质本地证据**（PCR/RT-PCR、ELISA、血清学、测序），1 类极弱（媒介控制 2 条），**7 类为 0**。合计 **7,188 条记录**，涉及 4,791 个病毒名，其中 948 条能挂到 113 个 EPPO code。若只看"引用直接支持"档，仅 **440 条**——这是本地检测证据的真实厚度。
与 PVDCDB 的 455 条 EPPO 方法记录相比，本轮**不宣称**达到其方法层规模；本轮交付的是"可验证的种子 + 明确的缺口清单"。

---

## 3. 明确不做的事（防止编造）

1. **不把 EPPO code 的存在当作检疫状态**。EPPO Global Database 收录的 taxa 包含非检疫性有害生物；本地没有 A1/A2 名单或 EU 法规附件，不能推断。
2. **不把 `quarantine_deepseek.jsonl` 当检疫名单**。它的字段只有症状与质检理由。
3. **不把症状描述当"目视检查"**。目视检查是检查程序（查什么部位、抽样量、阈值），本地没有。
4. **不把 `biological indexing`（75 行）归入目视检查或诊断协议**。它是指示植物接种试验，12 类里没有对应项。
5. **不把 `hybridization/dot blot/microarray/RPA/LAMP/CRISPR/侧流` 硬塞进 PCR 或 ELISA**。它们是另外的方法学家族；如要纳入，应先扩展词表（本轮保持 PVDCDB 的 12 类不变）。
6. **不把 `transmission_mode` 当媒介控制**。
7. **不用模糊匹配补 10 个未命中的 EPPO code**。宁可空着。
8. **不伪造 EPPO PM 文档编号对应的具体病毒**。PM 7/xx 与 taxon 的对应关系需要抓取后逐条核对。

---

## 4. 建议抓取源（下一阶段，本轮不发起请求）

### 4.1 优先级 P0：EPPO 诊断协议（补 `diagnostic_protocol` + `pcr_rt_pcr`/`elisa`/`serology` 的**协议级**证据）

| 源 | URL 形态 | 目标字段 | 对应标签 |
|---|---|---|---|
| EPPO PM 7 系列（Diagnostic protocols） | `https://gd.eppo.int/standards/PM7/` 及每份 `PM 7/xx` 的 PDF | 协议编号、标题、适用 pest、检测方法（PCR/RT-PCR/ELISA/血清学/测序/取样）、发布/修订日期 | 4,5,6,7,9,10 |
| EPPO GD datasheet 页 | `https://gd.eppo.int/taxon/{CODE}/datasheet` | "Detection and inspection"、"Phytosanitary measures" 段落 | 3,4,8,9,12 |
| EPPO GD 分布/监管页 | `https://gd.eppo.int/taxon/{CODE}/regulation`（若存在）、`/distribution` | 检疫地位、管制国家/区域 | 1,2,12 |

### 4.2 优先级 P1：检疫/认证/检验/途径

| 源 | URL 形态 | 目标字段 | 对应标签 |
|---|---|---|---|
| EPPO PM 3 系列（Phytosanitary procedures） | `https://gd.eppo.int/standards/PM3/` | 检验/取样/认证程序、适用 commodity | 2,3,9,12 |
| EPPO PM 9 系列（National regulatory control systems） | `https://gd.eppo.int/standards/PM9/` | 官方控制措施、根除/抑制方案 | 1,11,12 |
| EPPO PM 4 系列（Certification schemes for planting material） | `https://gd.eppo.int/standards/PM4/` | 认证方案、健康种苗生产 | 2 |
| EPPO PM 5 系列（Pest Risk Analysis） | `https://gd.eppo.int/standards/PM5/` | 途径/入境风险要素 | 12 |
| EPPO A1/A2 或 "Pests recommended for regulation" 清单 | `https://gd.eppo.int/standards/` 下相关页 | pest ↔ 管制状态 | 1 |

### 4.3 优先级 P2：媒介控制与取样

| 源 | 目标 | 对应标签 |
|---|---|---|
| EPPO PM 10（Phytosanitary treatments） | 处理措施（熏蒸/热处理等），可支撑"媒介控制/途径处理" | 11,12 |
| EPPO datasheet 的 "Epidemiology / Transmission" 段 | 媒介种类与传播方式，作为媒介控制**上下文**（仍需另找控制措施文本） | 11 |
| 各国 NPPO 监测/取样手册（如 USDA-APHIS PPQ 手册、EFSA 监测指南） | 取样方案、抽样量、检测流程 | 9,3 |

### 4.4 抓取与入库约定（建议写进下一轮脚本）

- **协议级**记录必须带：`protocol_id`（如 `PM 7/xx`）、`url`、`retrieved_at`、`verbatim_quote`（方法句原文）、`lang`。
- **一条记录一个方法句**；同一协议覆盖多个 pest 时按 pest 拆行。
- **不抓 gd.eppo.int 之外**的二手转载页作为主证据；二手页只能作 `mirror` 标记。
- 抓取前先确认 robots/条款与请求频率；本轮**不发起任何请求**。

---

## 5. 本轮（src/tools/control_detection）交付口径

| 产物 | 内容 | 诚实边界 |
|---|---|---|
| `data/site/control_index.json` | `generated`, `sources`, `vocabulary`(12 类，含 `records`/`viruses`/`coverage_level`), `stats`, `taxa`(123 条 EPPO 种子), `records`(方法记录) | 每条记录带 `evidence_class` / `confidence` / `evidence_note`；`in_silico_design` 明确标 `design_only` |
| `src/tools/control_detection/data/control_index.json` | 同上副本（29 模块同款） | — |
| `src/tools/control_detection/build_control.py` | 可复现构建脚本，只读上游、只写本模块与 `data/site/control_index.json` | 无网络请求；原子写 |

**stats 必含**：`viruses_with_eppo_code`、`rows`。**vocabulary 必含** 12 类，供前端展示"本层覆盖的方法类别"。

### 5.1 实测产出（2026-11-03 构建）

```json
{
  "viruses_with_eppo_code": 123,
  "rows": 7188,
  "records_with_eppo_code": 948,
  "records_without_eppo_code": 6240,
  "records_design_only": 4779,
  "records_quote_supported": 440,
  "literature_keyword_records": 2065,
  "literature_keyword_quote_supports_method": 96,
  "literature_keyword_quote_unsupported": 1969,
  "viruses_in_records": 4791,
  "viruses_in_records_with_eppo_code": 113,
  "categories_covered": 5,
  "categories_total": 12,
  "detection_rows_scanned": 106364,
  "detection_rows_mapped": 106048,
  "detection_rows_unmapped": 375,
  "detection_rows_skipped_empty_detail": 3,
  "management_rows_scanned": 110,
  "management_rows_mapped": 2,
  "taxa_with_status_notes": 28
}
```

种子表字段（`taxa[]`）：`virus`（EPPO 的 ICTV 写法）、`virus_common`（EPPO `virus_latin`）、`eppo_code`、`eppo_url`（`https://gd.eppo.int/taxon/{code}`）、`photos`（本地照片数）、`status_notes`（仅 28 个有本地事件的 code 带此字段）。
记录字段（`records[]`）：`record_id`(PVDB-M+6 位)、`virus`、`eppo_code`、`method_category`、`method_label`、`action_text`、`evidence_class`、`confidence`、`n_evidence`、`reference`、`url`、`quote_supports_method`(true/false/null)、`evidence_note`。
`vocabulary[]` 每类带 `records`、`records_design_only`、`records_quote_supported`、`records_unverified_keyword`、`viruses`、`coverage_level`、`evidence_classes`。

- 文档版（`data/site/control_index.json`）压缩输出 ≈ 4.5 MB；模块版（`src/tools/control_detection/data/control_index.json`）缩进输出 ≈ 5.1 MB；两者内容完全一致。
- 两次构建除 `generated` 外哈希一致（确定性）。
- 无网络请求；写入为临时文件 + `os.replace` 原子替换。

---

## 6. 一句话交接

本地能支撑的是"123 个 EPPO code 的病毒种子 + 4 类检测方法的证据分层记录 + 疫情事件状态注记"；
**7 类防控/检测方法在本地没有真实记录**，必须靠 EPPO PM 7/3/9/4/5 抓取补齐，不能靠推断填表。


## 10. EPPO datasheet 抽取轮（2026-11-03）

`harvest_eppo_datasheets.py` 抓取全部 123 个 code 的 datasheet（缓存 `data/datasheet_cache/`），从正文结构段抽取 550 条记录补齐 7 个空类：
- quarantine 201 / pathway_risk_control 170 / certification 65 / inspection 52 / visual_inspection 29 / sampling 23 / diagnostic_protocol 10；
- 82 个病毒获得管理/检测证据；official_status 125（A1/A2/Alert/Quarantine/RNQP 官方状态）+ sentence_quote 425（正文原句）；
- 合并去重后 461 条进 `control_index_v2.json`（dedupe key: virus+category+text80）。
详见 `DATASHEET_HARVEST.md`。
