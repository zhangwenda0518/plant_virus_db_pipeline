# 植物病毒–介体–宿主补收审计（session 0d71e34d）

- 审计对象：`8.plant-insect/` 下 vector-host 补收成果（phase1 检索 + phase2 抽取，合并进 `virus_vector_host.tsv`）
- 审计时间：2026-10-27 00:46–01:00（Asia/Shanghai）
- 方式：只读。所有数字由 `C:\Python312\python.exe` 直接读文件重算，未修改任何数据/脚本/git 状态；临时脚本放在 `_probe/`
- 结论一句话：**数据是真的补上了，规模和复核口径都站得住；但产品侧（静态站、网络数据、线上服务）三层全部停在补收前，且新增行有 87% 缺传播方式、38 个病毒的全部记录只有 weak 校验。**

---

## 1 结论摘要

| # | 结论 | 关键数字 |
|---|---|---|
| 1 | 补收是纯追加，未破坏存量 | +696 行，0 行丢失；1,375 → 2,071 |
| 2 | 关系增量 | virus–vector 对 583 → 878（**+295, +50.6%**）；覆盖病毒 447 → 667（**+220**）；介体 100 → 155（+55） |
| 3 | 复核可复现且口径严 | 696/696 DOI 可解析；媒介=病毒 0；证据不在原文 0；**580/696 (83%) 独立确认**，116 行仅 weak |
| 4 | 合并 JSON 与 tsv 记录级一致 | TaxID 三重键集合**完全相等**（1,748 = 1,748）；但 297 行 DOI 被去重键吞掉 |
| 5 | 产品未更新（最严重） | 静态站 8 个文件、`network.json`、线上 `/vector/` 全部仍显示 **1,375 / 447 / 100** |
| 6 | 覆盖仍是杯水 | 4,084 目标池只有 **191 个 TaxID (4.7%)** 有介体记录，3,647 个仍为 0 |

---

## 2 增量规模

### 2.1 三个版本的全量表

| 指标 | `.bak_before_supplement`（7 月基线） | `.bak_2058rows`（中间态） | 当前 `virus_vector_host.tsv` |
|---|---|---|---|
| 数据行数 | 1,375 | 2,058 | **2,071** |
| 列数 | 15 | 15 | 15（未加列） |
| distinct 病毒（Virus Name） | 447 | 670 | **667** |
| distinct 介体（Vector） | 100 | 140 | **155** |
| distinct 宿主（Virus Host 非空） | 381 | 474 | **469** |
| distinct 病毒科（非空） | 31 | 35 | 35 |
| 病毒–介体对 `(Virus Name, Vector)` | 583 | 860 | **878** |
| 病毒–介体–宿主三元组 | 1,375 | 1,728 | **1,748** |
| 带病毒–介体 DOI 行 | 1,375 (100%) | 2,058 (100%) | **2,071 (100%)** |
| 带传播方式 DOI 行 | 1,375 (100%) | 1,452 (70.6%) | **1,463 (70.6%)** |
| 文件大小 | 575,324 B | 592,159 B | 779,425 B |

（来源：`8.plant-insect/virus_vector_host.tsv`、`.bak_before_supplement`、`.bak_2058rows`；算法：`csv.DictReader` 全量读入，`len()` 计行，`set(col)` 计 distinct，DOI 按列非空计）

### 2.2 新增行数：按行内容 set 差集，不是只看行数

- 整行（15 字段 tuple）集合差集：`only_cur = 696`，`only_base = 0` → **纯追加，1,375 + 696 = 2,071 精确成立**。
- 反向验证：当前 tsv 前 1,375 行与 7 月基线逐行逐字段完全相同（0 处差异）。
- 病毒–介体对集合差集：新增 **295 对**，删除 0 对（583 → 878，+50.6%）。
- 新增行贡献的病毒：447 → 667，净 **+220**（新名 220 个，无一来自基线）。
- 新增行贡献的介体：100 → 155，净 **+55**。

（来源同上；算法：`set(tuple(row.values()))` 差集 + `set((Virus Name, Vector))` 差集）

### 2.3 「多了多少条关系、覆盖多少病毒」的正式口径

> **补收新增 696 条 virus–vector–host 记录（DOI 支持），新增 295 个此前无记录的 virus–vector 配对，把有介体记录的病毒从 447 种扩到 667 种（+49.2%），介体从 100 种扩到 155 种（+55%）。**

### 2.4 `.bak_2058rows` 不能当基线，只能当中间态

- 当前 vs `.bak_2058rows`：only_cur = **106**，only_base = **93**；净 +13 行（683 → 696）。
- 那 93 条消失的行**全部来自 10-26 当天下午的中间态**，**没有一条**来自 7 月基线（与 2.2 一致）。
- 说明 22:44 那次 `reextract3` 是**重抽**而非追加：把 683 行里的 93 行换成了 106 行。因此判断"补收做了多少"只能用 `.bak_before_supplement`。
- 后果：`.bak_2058rows` 时代的统计（683 行）与当前 tsv 不再对应，任何引用 683 的文案都应作废。

### 2.5 新增行的质量缺口（在增量层面就能看到）

- 新增 696 行中带**传播方式 DOI** 的仅 **88 行（12.6%）**，608 行（87.4%）传播方式为空——基线 1,375 行是 100% 带传播方式 DOI 的。补收把"传播方式"这条轴的口径显著稀释了。
- 新增 696 行中宿主为空的 **115 行（16.5%）**；distinct 宿主 381 → 469（+88），但中间态 2,058 行那版曾是 474，说明重抽时替换掉了几条带独特宿主的旧行（无净损失，只是不同组合）。
- 新增行只补了"病毒 + 介体 + DOI"三元，host/mode 大多留空：这是"允许不完整但不得错误"口径的直接体现，但也意味着**这批数据不能用于宿主范围统计**。

---

## 3 复核口径与结果

### 3.1 最终态判定：`audit_final3.log` + `audit_published.json`（2026-10-26 22:57:23）

`8.plant-insect/supplement/` 下 7 份日志按修改时间排成一条发育链：

| 日志 | 时间 | 行数 | weak | fulltext / abstract | 独立确认 | 判定 |
|---|---|---|---|---|---|---|
| `audit_full.log` | 17:00:36 | 529 | 176 | — | 早期版 | ❌ 15 条"证据不在原文"、2 条"无卡"，buggy |
| `audit_full2.log` | 18:21:48 | 529 | 91 | — | — | ❌ 1 条不在原文 |
| `audit_full3.log` | 19:21:08 | 529 | 90 | 335 / 104 | 439/529 (83%) | ⚠️ 已干净，但只跑 529 行 |
| `audit_final.log` | 22:03:45 | 683 | 133 | 485 / 65 | 550/683 (81%) | ❌ 对应 2,058 行中间 tsv |
| `audit_guild.log` | 22:29:00 | 712 | 106 | 509 / 97 | 606/712 (85%) | ❌ `audit_guild.log` 是 712 行那版（对应 2,087 行 tsv） |
| `audit_final2.log` | 22:43:22 | 704 | — | — | — | ❌ **跑到 550/704 被杀，没有 RESULT 段**，不可用 |
| **`audit_final3.log`** | **22:57:23** | **696** | **116** | **504 / 76** | **580/696 (83%)** | ✅ **最终态** |

- `audit_published.json` 的 mtime 与 `audit_final3.log` **同一秒（22:57:23）**，且 `checked=696` 与日志 `rows=696` 一致 → 二者是同一次运行的产物。
- 当前 tsv 的补收行数恰为 **696**（2,071 − 1,375），与 696 严格对应。

### 3.2 为什么是 683 / 704 / 696 / 712 四个数

`audit_published.py` 不按"新旧标记"取行，而是**按位置切片**：`added = rows[n_old:]`，其中 `n_old = 1375`（基线行数硬编码）。所以

> **日志里的 N ≡ 当时 tsv 的总行数 − 1,375**

逐条对上：

| 日志 N | 当时的 tsv 总行数 | 证据 |
|---|---|---|
| 683 | 2,058 | 恰好等于 `.bak_2058rows` 的行数 ✔ |
| 704 | 2,079 | 22:43 的中间态（`audit_final2.log` 未跑完） |
| 712 | 2,087 | 22:29 的中间态 |
| **696** | **2,071** | **= 当前 tsv** ✔ |

也就是说 22:00–22:44 之间 tsv 被反复重抽了 4 次（2,058 → 2,079 → 2,087 → 2,071），每抽一次就跑一次审计，**只有 696 这一版对应当前文件**。683/704/712 都属于"当时对当时的 tsv 是对的、但对现在不对"。这也解释了 `.bak_20261026_*` 备份链里 `vh_viruses` 的非单调（649 → 676 → 670 → 670 → 672 → 671 → 667）。

### 3.3 复核口径（`audit_published.py` 的实际逻辑，逐条复述）

对 696 行逐行做 6 关：

1. **DOI 存在性**：从 DOI 列清洗后请求 Crossref/doi.org，能解析才算过。
2. **媒介不是病毒**：用 `Vector TaxID` 查 NCBI taxonomy，若其 lineage 根不是 Viruses 才过（防"介体列填了病毒"）。
3. **证据卡存在**：按 `(virus, doi)` 找 phase1 抓的源卡；无卡记 `no_card`。
4. **证据句在原文**：有 PMCID → EuropePMC 全文（归一化标点/破折号后子串匹配）；无 PMCID → PubMed 摘要（≥200 字符视为可读）。
5. **句子必须点名目标病毒**（`has_name`，含缩写、区分大小写整词，通用名不得命中更长病毒名）。
6. **句子必须点名该介体**（`vector_terms`：科/属映射到 guild 词，如 Aphididae → "aphids"）。

判定：**任一句同时满足 4+5+6 → `verified`**；三态落库：

- `verified_fulltext` / `verified_abstract` 计入"独立确认"
- `weak`（只有弱证据）不计入确认，但**不删行**：`no PMCID 且无带介体证据句` / `无摘要可读` / `有 PMCID 但全文抓不到(<200字符)` / `无任何句子点名该介体`
- `lost_evidence`（句不在原文）、`bad_binding`（媒介=病毒）、`no_card` —— 这三类**一票否决**

### 3.4 最终数字（696 行，逐项为 0 的也列出）

```
=== RESULT (rows=696) ===
DOI ok                    : 696
DOI not found             : 0
DOI unreachable           : 0
vector taxid is a virus   : 0
evidence lost (not in text): 0
evidence lost (abstract)  : 0
bad card binding          : 0
no source card            : 0
weak check only           : 116
verified in full text     : 504
verified in abstract      : 76
=> independently confirmed: 580 / 696 (83%)
```

- 504 + 76 + 116 = 696，**没有未归类的行**。
- 两种"硬错误"（DOI 不可解析、媒介是病毒）均为 **0**；"证据句不在原文"也为 **0** —— 对比 `audit_full.log` 的 15 条，说明 17:00→22:57 修掉了这类问题（主要是 DOI→PMCID 映射与证据卡绑定）。
- 116 条 weak 的构成（来源 `audit_published.json.weak`，按 reason 分组）：

| weak 原因 | 行数 | 含义 |
|---|---|---|
| `no abstract retrievable` | 87 | 无 PMCID，PubMed 也取不到可读摘要 |
| `full text unavailable for PMCxxxx` | 19（12 个不同 PMCID） | 有号但 EuropePMC 拿不到 ≥200 字符正文 |
| `no PMCID and no vector-bearing evidence` | 8 | 既无全文，证据句里也没有介体词 |
| `no evidence sentence names this vector` | 2 | 有全文但没有任何句子点名该介体 |

→ 116 条里 **114 条是"资料拿不到"，只有 2 条是"资料在但句子没点介体"**。也就是说 weak 主要是**取文失败**，不是**推理错误**。这个区分很重要：weak ≠ 错。

---

## 4 JSON / 页面一致性

### 4.1 `virus_vector_merged.json`：记录级同步，但 DOI 有损

- 文件 mtime **2026-10-26 22:45:27**，晚于 tsv 的 22:44:42 → 是 tsv 定稿后重建的。
- `stats`：`total_viruses=1852`、`vh_viruses=667`、`vh_relationships=1774`、`wur_records=1654`、`source_both=440`、`source_vh_only=227`、`source_wur_only=1185`、`family_conflicts=27`。
  - `vh_viruses=667` 与 tsv 的 distinct 病毒数一致 ✔
  - `total_viruses` 从基线的 1,803 涨到 1,852：**这 +49 不全是补收带来的**，还叠加了同日 `wur_virus_full.tsv` 的格式重写（4,919,261 B → 1,412,842 B，`eval` 格式改 TSV），WUR 侧记录数 1,654 未变但病毒名归并变了。对外解释"总数变化"时必须把这两件事分开。
- **集合校验（我独立重算，不采信 json 自称）**：用 `(virus taxid, vector taxid, host taxid)` 做键，
  - tsv 侧 1,748 个三元组，merged 侧 1,748 个三元组，**`only_tsv=0, only_merged=0`，集合完全相等** ✔
  - merged 有 1,774 条 relationship，比 1,748 多 26 条——同一三元组的不同 `transmission_mode` 各占一条，属正常。
- **已知信息损失**：`8.plant-insect/build_vector_db.py:136-142` 的去重键是 `(vector, host, mode)`，**不含 DOI**，所以同一 (virus, vector, host) 的多篇文献只保留第一条的 `doi_insect`。
  - 实测：**297 行（涉及 75 种病毒）**在 merged 里找不到自己的 DOI（tsv 有、json 无）。
  - 例：`Sugarcane mosaic virus` / `Aphididae` / `10.1007/s00705-022-05572-x` 被同键的另一条覆盖。
  - 这是"信息损失"而非"关系错误"：关系本身在，只是溯源只剩一条。建议合并时保留 `doi_insect_all[]`。

### 4.2 `vector_host_lit.json`：重建了，但内容与补收无关

- mtime 22:45:28；`stats.total_edges=9958`、`viruses=3527`、`targets=3702`、`papers=4687`、`matched_to_curated=6113`。
- 与全部 6 个 `.bak_20261026_*` 快照逐项比对：**9938/9958/3527/6113 从 21:17 起就没再变过**，当前文件与 `.bak_20261026_2246` 只差 2 字节（时间戳）。
- 原因：`build_lit_edges.py` 只把 vh tsv 当**名录**（known_vectors / known_hosts / curated 名单），文献边来自独立语料。所以补收 696 行**没有给文献边库增加任何一条边**，只让 `known` 标记跟着变了。
- 另一个数：`total_edges=9958` 比 `stats.baseline.edges=10187` **少 229 条**。这个缺口在 10-26 早上重建时（`bak_20261026_2110`）就已存在，**不是本次补收造成的**，但对外若声称"9,958 条文献关系"需注意它低于自身记录的基线 10,187。

### 4.3 最终版是哪个时间戳

- **最终版 = 当前在用的两个文件本身**（22:45:27 / 22:45:28），不是任何 `.bak`。
- 备份链（`vh_viruses` 演进，可据此判断谁旧谁新）：
  `447`（10-03）→ `447`（`bak_before_supplement`，10-26 00:32）→ `649`（2110）→ `676`（2116）→ `670`（2151）→ `670`（2217）→ `672`（2232）→ `671`（2246）→ **`667`（当前）**
- 注意备份文件名的后缀时间比 mtime 快约 12 分钟（如 `.bak_20261026_2246` 的 mtime 是 22:33），文件名不可当 mtime 用；判断新旧一律看 mtime。

### 4.4 页面：数据补了，产品三层都没动（本审计最严重的发现）

| 层 | 位置 | 实际展示 | 与 tsv (2,071 / 667 / 155) 比 |
|---|---|---|---|
| 模板（动态） | `8.plant-insect/vector_page.html` | 无硬编码数字，全用 Jinja `{{total}} {{viruses}} {{vectors}} {{hosts}}` | ✅ 一致（`api_server.py:74-76` 现算 tsv） |
| 本地渲染 | `8.plant-insect/api_server.py` | 若本地起服务会显示 2,071 / 667 / 155 / 469 / 35 个科 | ✅ 一致 |
| **静态站** | `docs/index.html`、`docs/resources.html`、`docs/help/index.html`、`docs/help/relations.html`、`docs/help/resources.html`、`docs/help/vector.html`、`docs/network/index.html`、`docs/relations/index.html` | **"1,375 validated vector triplets" / "447 viruses" / "100 vectors"** | ❌ **差 696 条 / 220 病毒 / 55 介体** |
| **网络数据** | `docs/network/network.json` → `vh` 数组 | **1,375 条** | ❌ 少 696 |
| **线上服务** | `http://39.106.101.94/vector/?full=1`（2026-10-27 00:52 实测 GET） | **"1375 records… 447 viruses… 100 vectors"** | ❌ 部署侧仍是旧数据 |

- 静态站共 **8 个文件**命中 `1,375`，且都是面向用户的宣传/帮助文案（含 `583 条病毒-昆虫传播、855 条病毒-植物、1,375 个三元组` 这种具体到个位的表述）。
- `docs/relations/index.html` 本身是个 iframe 壳，其 "vector" 视图指向 `/vector/`；壳上的 chip 写死 `1,375 validated triplets`，iframe 内容动态——所以**用户看到的是"壳上旧数字 + 内嵌页旧数据"**，两处都错。
- 线上实测证明：**补收从未部署**。这不是"忘了改文案"，是"数据没上线"。

---

## 5 外部可核抽样（n=5）

抽样方式：`random.seed(20261027)` 从 696 条新增行中抽 5 条**带 DOI** 的，逐条 `GET https://api.crossref.org/works/<doi>`，并对照 `8.plant-insect/supplement/supplement_evidence.tsv` 的 `Evidence Sentence` 检查是否同时点名 virus 与 vector。

| # | 病毒 | 介体 | DOI | Crossref | 标题（截断） | 证据句点名 virus/vector |
|---|---|---|---|---|---|---|
| 1 | Milk vetch dwarf virus | Aphis craccivora | `10.3390/v17091213` | **200** | Construction and Segmental Reconstitution of Full-Length Infectious Clones of Milk Vetch Dwarf Virus | ✅ / ✅ |
| 2 | Sugarcane streak mosaic virus | Eriophyidae | `10.1155/2015/569131` | **200** | A One-Step Real-Time RT-PCR Assay for the Detection and Quantitation of Sugarcane Streak Mosaic Virus | ⚠️ / ✅ |
| 3 | Blueberry scorch virus | Aphididae | `10.1603/0046-225x(2008)37[472:paspho]2.0.co;2` | **200** | Primary and Secondary Parasitoids (Hymenoptera) of Aphids (Hemiptera: Aphididae) on Blueberry… | ✅ / ✅ |
| 4 | Rice stripe mosaic virus | Leafhopper | `10.3389/fmicb.2016.02140` | **200** | Rice Stripe Mosaic Virus, a Novel Cytorhabdovirus Infecting Rice via Leafhopper Transmission | ✅（缩写 RSMV）/ ✅ |
| 5 | Blackcurrant reversion virus | Eriophyidae | `10.3390/plants11131635` | **200** | An Effective Method of Ribes spp. Inoculation with Blackcurrant Reversion Virus under In Vitro… | ✅ / ✅ |

- **DOI 5/5 真实存在（HTTP 200）**，与审计自身 `doi_ok=696` 一致。
- 字面点名：3/5 直接写出病毒全名；2/5 用缩写（RSMV、SCSMV），属审计 `has_name` 的缩写口径，**不算缺陷**（但说明"字面可核"这件事对缩写行依赖别名表，人工复核时要看别名表是否覆盖）。
- **1/5 存在语义跨步（值得标注）**：第 2 条 `Sugarcane streak mosaic virus + Eriophyidae` 的证据句主体是 **Triticum mosaic virus** 由 eriophyid mite 传播，SCSMV 只作为"近缘"出现。这是"由近缘种推断"而非"原文直接陈述"。关系很可能对（SCSMV 确为螨传），但**证据链跨了一步**——按"不得错误"口径，这类行应降级为 weak 或人工复核。
- 未做：第 5 条只验证了 DOI 存在与标题含病毒名，未逐字核对证据句在原文位置（时间预算内采信审计的全文字符串匹配）。

---

## 6 残留缺口

### 6.1 对 4,084 目标池的覆盖率

- 目标池 = `8.plant-insect/supplement/targets_priority.json`（**4,084** 个物种名），对应 `universe_project.tsv` 过滤后的 4,084 行。
- **必须用 TaxID join，不能用名字**：4,084 行只有 3,838 个不同 TaxID（246 行同名/TaxID 重复）；而 tsv 的 667 个病毒名里只有 **25 个**能在 `universe_project.tsv` 字面命中（去掉 `[isolate]` 标签后仍是 25），另有 641 个名根本不在池内——因为池用 ICTV 正名（`Emaravirus fici`），tsv 用俗名（`Fig mosaic virus`）。**用名字 join 会得出"覆盖率 0.6%"的错误结论。**
- TaxID join 结果：

| 指标 | 补收前 | 补收后 |
|---|---|---|
| 池内不同 TaxID 有 ≥1 条介体记录 | **6**（0.1%） | **191 / 3,838 = 5.0%**（占 4,084 行为 4.7%） |
| 对应池内行数 | 6 | **199** 行 |
| 仍为 0 条记录的不同 TaxID | 3,832 | **3,647** |
| 仍为 0 的池内行数 | 4,078 | **3,885** |

- **命中率 4.7%**：即使用最宽松口径，4,084 个目标里仍有 **3,647 个病毒一个介体记录都没有**。这一轮是"把 0.1% 抬到 5%"，不是"补齐"。

### 6.2 weak 行的暴露面

- weak 行 **116 条 / 78 种病毒**；这 78 种病毒**全部**是补收新增的（基线里一个都没有）。
- 其中 **38 种病毒的全部补收行都只有 weak 校验**（例：`Agropyron mosaic virus`、`Ethiopian pepper mottle virus`、`Citrus leprosis virus nuclear type`、`Broad bean wilt virus 1`、`Cherry mottle leaf virus`、`Melon necrotic spot virus`）。
- 这 38 种是"允许不完整但不得错误"口径下**最需要标注的**：它们的关系断言目前只有"DOI 对、媒介不是病毒"两层保障，没有"原文点名"这一层。
- 好消息：weak 里只有 2 条是"全文在但句子不点介体"，其余 114 条是取文失败；且 78 种病毒在池内（按 TaxID）有 65 个，属于优先补检索的对象。

### 6.3 其他缺口

1. **传播方式轴几乎没补**：新增 696 行里 608 行（87.4%）`Virus Transmission Mode` 为空。产品若做"传播方式"筛选/统计，新增数据全部落空。
2. **宿主轴补得少**：新增行 115 行（16.5%）无宿主；且 merged json 把 host 归一到属级（`Rhynchosia`、`Brassica`），与 tsv 的种级名不可直接比对——两处口径需统一说明。
3. **账本没刷新**：`universe_project.tsv`（mtime 2026-10-26 00:52，早于 22:44 合并）里的 `coverage` / `n_relationships` 仍是补收前口径（`n_relationships>0` 计 416 个，`real_rel` 416 个），与当前 191 个 TaxID 的实况**对不上**。任何依赖该账本的下游统计都会偏。
4. **名称卫生**（影响 join 与展示）：
   - 8 个病毒名首字母小写共 10 行（`american hop latent virus`、`blackberry leaf mottle-associated virus`、`constricta yellow dwarf virus`、`kudzu chlorotic ring blotch virus`、`maize Iranian mosaic virus`、`maize striate mosaic virus`、`rice transitory yellowing virus`、`wheat closterovirus 1`），其中 3 个在基线里就有；
   - 1 个带 `[India:Sonipat EL14:2006]` isolate 标签的名；
   - 介体二名法不统一：`Trialeurodes abutilonea`(13) vs `Trialeurodes abutiloneus`(1)、`Bemisia cf. tabaci MEAM1`(3)、裸 `Thrips`(9)；
   - 非昆虫介体 6 个分类单元共 **93 行**（`Polymyxa betae/graminis`、`Spongospora subterranea`、`Olpidium brassicae/bornovanus/virulentus`）——模块名是 `plant-insect`、字段是 `Vector Order`，这 93 行放在这里是语义错位（虽符合"传播介体"的一般含义）。

---

## 7 建议（按"马上能做 / 收益最大"排序）

1. **立刻部署 + 刷新数字（1 小时内）**：把 2,071 行 tsv + 两个 json 同步到线上并重启 `api_server`，同时把 8 个 docs 文件里的 `1,375/447/100` 改为 `2,071/667/155`、重建 `docs/network/network.json` 的 `vh` 数组（1,375 → 2,071）。**当前状态是"数据已对、产品在说谎"，这是唯一会造成对外错误陈述的问题。**
2. **给 weak 一个可见状态（半天）**：在 tsv 加一列 `evidence_status`（`verified_fulltext` / `verified_abstract` / `weak`），或至少在页面加"其中 116 条为弱证据、38 种病毒仅有弱证据"的披露。不做这件事，等于把 83% 确认率当成 100% 对外呈现。
3. **救回 297 条 DOI（1 小时）**：`build_vector_db.py:136-142` 的去重键加 `doi`，或输出 `doi_insect_all[]`。这是纯信息保留，不影响已有关系。
4. **下轮补收带 host/mode（1–2 天）**：当前 87% 新增行无传播方式、16.5% 无宿主，导致这批数据只能支撑"谁传谁"，支撑不了"怎么传/传谁"。抽取提示词里显式要求 mode/host 字段即可，成本很低。
5. **刷新账本 + 名称卫生（半天）**：重算 `universe_project.tsv` 的 `coverage`/`n_relationships`；收口 `Trialeurodes` 拼写、裸 `Thrips`、小写病毒名、isolate 标签；对 93 行非虫介体在 `vector_category` 里标注（不要删，符合广义传播介体口径）。

---

## 附：本次审计无法确认/未做的事项

- 未逐条重跑 696 行的 DOI 校验（采信审计 + 独立抽 5 条）；未抓取每篇论文全文核对证据句位置（采信审计的全文字符串匹配）。
- 未评估"关系本身在生物学上是否正确"（需领域专家），只核"可溯源、不违反硬约束"。
- `wur_virus_full.tsv` 的格式重写（4.9 MB → 1.4 MB）只观察到结果，未审计其过程；`total_viruses` 1803 → 1852 的拆分（补收 vs WUR 归并）为估算。
