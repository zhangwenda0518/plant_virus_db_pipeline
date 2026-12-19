# task-4 修复记录：数据补到了，这次真的落库了

执行者：teammate `vector-fix`｜日期：2026-10-27｜工作目录 `D:\桌面\C-host_classify\plant_virus_db_pipeline`
环境：`C:\Python312\python.exe`，每条命令前 `$env:PYTHONIOENCODING='utf-8'`
审计依据：`analysis/audit_20261027/vector.md`（202 行）、`analysis/audit_20261027/SUMMARY.md`

硬约束遵守情况：未改 `docs/data/` 下任何文件（`build_network.py` 只读 `docs/data/Plant_Virus_Ref.Info.tsv`）；
未执行任何 git 命令；未删除任何既有行（live 表是纯追加，见 §6）；每步改动前都做了 `.bak_<用途>_20261027` 备份。

---

## 0. 总览

| # | 项目 | before | after | 状态 |
|---|------|--------|-------|------|
| 1 | facts 落库（vector 维度） | 表里 0 条 coverage facts | +12 行（17 条 new 中 12 条成立） | 完成 |
| 2 | `evidence_status` 列 | 15 列，无证据分级 | 17 列，2,083 行全部有分级 | 完成 |
| 3 | DOI 救回 | 297 行的 DOI 在合并时被整行丢弃 | 0 行丢失，+297 个关系级 DOI | 完成 |
| 4 | `audit_published.py` 切片 | `rows[1375:]`（今天等于 708 行） | 按身份选中 696 行 | 完成 |

校验脚本：`verify_supplement.py` PASS、`qc_rows.py` FAIL 0 / WARN 2（exit 0）、`supplement/test_*.py` 7 个全 PASS。

---

## 1. facts 落库

来源 `20.coverage_audit/out/deepseek/facts_reconciled.tsv`（30 行 = vector 20 + detection 10）。
vector 的 20 行里 17 条 `recon_status=new`、3 条已是 duplicate；detection 10 条全部 new。
新脚本 `20.coverage_audit/supplement/apply_facts.py`（默认 dry-run，`--apply` 才写，`--no-taxonomy` 纯离线），
逐行决策写在 `20.coverage_audit/supplement/facts_review.tsv`，**脚本不做任何猜测**：review 缺一行就 exit。

### 1.1 落库 12 条

| facts 行 | 病毒 | 介体 | 依据 |
|---|---|---|---|
| 1/2/3 | Potato yellowing virus | Aulacorthum solani / Myzus persicae / Neomyzus circumflexus | EPPO PYV000 "Potential vector" |
| 4 | Potato yellowing virus | Myzus persicae | PYV000 datasheet "transmitted semi-persistently" → mode `Non-Circulative, Semi-Persistent Transmission` |
| 9 | Ugandan cassava brown streak virus | Bemisia tabaci | EPPO UCBSV0 "Known vector" |
| 10 | Hippeastrum chlorotic spot virus | Taeniothrips eucharii | EPPO PRA "HCRV is transmitted by …" |
| 11 | Okra yellow mosaic Mexico virus | Bemisia tabaci | EPPO BEMITA "Known vector" |
| 13 | Tomato yellow leaf curl Malaga virus | Bemisia tabaci | EPPO PRA "exclusively transmitted by … B. tabaci" |
| 14 | Watermelon crinkle leaf-associated virus 1 | Aphis gossypii | EPPO WCLAV1 "Potential vector" |
| 17 | Beet curly top virus | Neoaliturus opacipennis | EPPO BCTV00 "Known vector" |
| 19 | Tomato leaf curl Sinaloa virus | Bemisia tabaci | EPPO datasheet "Transmitted by B. tabaci" |
| 22 | Potato rugose stunting virus | Russelliana solanicola | EPPO POTRSV "Potential vector" |

名称修正是有据的，不是随手改名：第 17 行的 `species` 写的是 "Beet severe curly top virus"，但那行的 quote
和 source_url（BCTV00）都是 Beet curly top virus，live 表用的也是这个名字；第 10 行 `species` 写 HCRV，
NCBI 对 taxid 2736661 的学名是 *Hippeastrum chlorotic spot virus*，`name_mapping.tsv` 把 ringspot/spot
两种写法都归到 ICTV `Orthotospovirus hippeflavi`，据此按 NCBI 名落库。

### 1.2 排除 8 条（`out/facts_vector_excluded.tsv` 有完整理由）

- **12**：与 live 重复。RGDV × *Recilia dorsalis* 已在表里（DOI 10.1016/j.virusres.2017.11.012），而该行
  `species` 被错误再归类成 "Recilia dorsalis oryzavirus"，`species_stated` 才是 Rice gall dwarf virus。
- **23/24**：否定断言。"The viroid is **not** transmitted by *Myzus persicae* or *Bemisia tabaci*"（TASVd）
  —— 否定不是传播关系，绝不能当成一条 vector 边。
- **25/26**：超范围。Zika virus × *Aedes aegypti/albopictus*，脊椎动物病毒 + 非植物介体。
- **15/16/18**：reconciler 已判 duplicate（BCTV/Curtovirus betae × *Circulifer tenellus*，其现代名即
  *Neoaliturus tenellus*，live 已有；Potyvirus trompetae × *Myzus persicae*，live 已有）。

### 1.3 去重键与来源标记

去重键按任务要求是 `(Virus Name, Vector, DOI)`；这批 facts **全部没有 DOI**，键退化为
`(Virus Name, Vector, Virus Transmission Mode)`。这个退化是刻意的：否则第 4 条（PYV 经 *M. persicae* 半持久传播）
会被第 2 条（同组合、"potential vector"、无 mode）判成重复丢掉，而那正是更强的那条断言。

新行打 `source_batch = coverage_facts_20261025`、`evidence_status = database_only`（来自 EPPO/WUR 数据库记录，
不是句子级复核，所以不给 verified_*）。限定词（Potential/Known vector）、source_url、quote 全部保留在
`out/facts_applied.tsv` —— live 表没有自由文本列，而把 EPPO URL 塞进 DOI 列会被下一次 `doi_check` 当坏 DOI 删行。

### 1.4 before/after

| 指标 | before | after |
|---|---|---|
| live 行数 | 2,071 | 2,083（+12） |
| distinct Virus Name | 667 | 674（+7） |
| distinct Vector | 155 | 158（+3） |
| 新行空 Virus TaxID / Vector TaxID | — | 0 / 0 |
| 新行空 DOI | — | 12 |
| 新行空 Virus Host | — | 12 |

taxonomy 全部走 NCBI（`vipmine.tax_search` → 精确同名才采用，否则留空不猜），类群与 live 现有行的口径一致
（已用 taxid 10986 Rice gall dwarf virus 逐字段验过 `Lineage == '; '.join(lineage_list[1:])`）。

---

## 2. `evidence_status` 列

- 备份：`8.plant-insect/virus_vector_host.tsv.bak_evidence_status_20261027`（779,425 B）、
  `8.plant-insect/supplement/supplement_rows.tsv.bak_evidence_status_20261027`（205,728 B）。
- 共享模块 `8.plant-insect/supplement/supplement_index.py`（表结构常量、行哈希、manifest、审计卡片索引），
  applier `8.plant-insect/supplement/backfill_evidence_status.py`（默认 dry-run，`--apply` 才写，可重跑）。
- 判定：supplement 行按 `supplement_rows.tsv` 的 15 列内容哈希认定；`audit_published.json` 的 weak 按
  (virus, doi) 多重集消费；其余 supplement 行按卡片有无 PMCID 分 `verified_fulltext` / `verified_abstract`；
  1,375 行基线标 `legacy_unverified`；facts 行保持 `database_only`。

| evidence_status | 行数 | 对 audit_published.json |
|---|---|---|
| legacy_unverified | 1,375 | —（基线） |
| verified_fulltext | 504 | OK 504 |
| verified_abstract | 76 | OK 76 |
| weak | 116 | OK 116 |
| database_only | 12 | —（facts 批次） |

列数 15 → 17（`evidence_status`, `source_batch`），后续每一步都重跑了 `build_vector_db.py` 与
`docs/network/build_network.py`：`network.json` 的 `vh` 2,071→2,083、`v2` 667→674、`ve` 155→158、
`h2` 468 不变、`dois` 725 不变。合并 JSON 见 §3.3。

---

## 3. DOI 救回

### 3.1 病灶

`8.plant-insect/build_vector_db.py` 的 `load_vh()` 用 `(vector, host, mode)` 做去重，命中就 `continue`
整行丢弃 —— 而同一关系被多篇文献支撑时，后续行的 DOI 就永久消失了。实测：2,083 行里 297 行被丢，涉及 75 个病毒。

### 3.2 改法

去重不再等于丢弃：关系的首条仍是主值（`doi_insect` / `doi_transmission` 语义不变，下游零改），
新增 `doi_insect_all[]`、`doi_transmission_all[]`、`evidence_statuses[]`，命中重复时把新行的 DOI/状态并入。
每个病毒对象另加 `evidence_statuses` 汇总。全部是**新增字段**，`api_server.py` / `build_lit_edges.py` /
`build_network.py` 按字段名读取，无需改动（已核对这三者的读法，见 §6 的消费者检查）。

### 3.3 before/after（`virus_vector_merged.json`）

| 指标 | before | after |
|---|---|---|
| 被丢弃行的 DOI 找回 | 0 | **297 / 297（0 丢失）** |
| 关系级额外 DOI 条目 | 0 | 297 |
| 携带 >1 DOI 的关系 | 0 | 125 |
| distinct (virus, DOI) 对 | 812 | 1,008 |
| 至少 2 个 DOI 的病毒 | 103 | 141 |
| `vh_relationships` | 1,774 | 1,786（+12 facts 关系） |
| `total_viruses` | 1,852 | 1,858 |
| `vh_viruses` | 667 | 674 |
| `source_both` / `vh_only` / `wur_only` | 440 / 227 / 1,185 | 441 / 233 / 1,184 |
| `family_conflicts` | 27 | 27 |
| `fuzzy_review_suggestions` | 104 | 105 |
| 文件大小 | 3.01 MB | 3.38 MB |

75 个病毒里只有 73 个的「病毒级 DOI 集合」变大：Brome mosaic virus 与 Hop mosaic virus 丢的那条 DOI
本来就从同病毒的另一个关系里进过集合，所以集合不变，但**关系级**的 DOI 已经补回（引用展示按关系走）。
两次构建 SHA256 完全一致（确定性）。

---

## 4. `audit_published.py` 切片修复

### 4.1 病灶

```python
n_old = <bak_before_supplement 的行数>      # 曾经硬编码 1375
added = rows[n_old:]                        # 位置切片
```

任何别的批次一追加，切片就错位：今天 `2,083 - 1,375 = 708`，会把 12 条 facts 行也当成"待复核的补充行"
送进 Crossref/EPMC 检查，然后全部落进 `no_card`。历史上 683 / 704 / 696 / 712 四个口径就是同一处漂移的不同快照。

### 4.2 改法

改为按**身份**选行：`supplement_index.select_supplement()`（`source_batch` 标记 ∪ `supplement_manifest.tsv`
行哈希 ∪ 对基线的内容集合差），三条证据互相交叉校验并打印分歧；不再有硬编码数字，也不再依赖行位置。
另加两个开关：`--list`（只打印选中集与证据分级分布，不联网）和 `--all`（额外复核 1,375 行 legacy，
默认关闭 —— 它们早于句子级抽取，多数没有可复核的 evidence 句）。`audit_published.json` 里新增 `selection`
段记录本次是哪种模式、选了多少行、三条证据各命中多少。

### 4.3 before/after

| 口径 | before（位置切片） | after（身份选择） |
|---|---|---|
| 选中行数 | 708（含 12 条 facts 行） | **696** |
| marker / manifest / set-diff | — | 696 / 696 / 696，无分歧 |
| 联网复核 | 会误报 12 行 no_card | 不误报 |

验证（不联网）：`python audit_published.py --list` →
`live 2083 rows / baseline backup 1375 rows / published set 696 rows`、
`selection by marker 696 / by manifest 696 / by content set-diff 696`、
`published set by evidence_status: verified_abstract=76, verified_fulltext=504, weak=116`。

---

## 5. 改动清单

新增：
- `8.plant-insect/supplement/supplement_index.py`（共享表结构/哈希/manifest/卡片索引）
- `8.plant-insect/supplement/backfill_evidence_status.py`（evidence_status 回填）
- `20.coverage_audit/supplement/apply_facts.py`（facts 落库）
- `20.coverage_audit/supplement/facts_review.tsv`（17 条 new vector 的逐条决策与理由）
- `analysis/audit_20261027/cmp_network.py`、`analysis/audit_20261027/cmp_json.py`（before/after 对账小工具）

修改：
- `8.plant-insect/virus_vector_host.tsv`（追加 12 行 + 2 列）
- `8.plant-insect/build_vector_db.py`（去重合并 DOI/证据状态，新增 `doi_insect_all` 等字段）
- `8.plant-insect/supplement/audit_published.py`（身份选行，去掉位置切片；`--list` / `--all`）
- `8.plant-insect/supplement/supplement_rows.tsv`、`supplement_manifest.tsv`（加 2 列 / 696 行 manifest）
- 产物：`8.plant-insect/virus_vector_merged.json`、`docs/network/network.json`

备份（`.bak_*_20261027`）：
`8.plant-insect/virus_vector_host.tsv.bak_evidence_status_20261027`、
`8.plant-insect/virus_vector_host.tsv.bak_facts_20261027`、
`8.plant-insect/supplement/supplement_rows.tsv.bak_evidence_status_20261027`、
`8.plant-insect/build_vector_db.py.bak_doi_20261027`、
`8.plant-insect/virus_vector_merged.json.bak_doi_20261027`、
`docs/network/network.json.bak_network_20261027`。

---

## 6. 验收

| 检查 | 结果 |
|---|---|
| `8.plant-insect/supplement/verify_supplement.py` | PASS（rows 696 / evidence 696） |
| `8.plant-insect/supplement/qc_rows.py` | FAIL 0 / WARN 2，exit 0 |
| `8.plant-insect/supplement/test_*.py`（7 个） | 全部 PASS（exit 0） |
| `build_vector_db.py` 重跑 | exit 0，两次 SHA256 一致 |
| `docs/network/build_network.py` 重跑 | exit 0，`vh_triplets` 2,083 |
| live 表 append-only | `live.startswith(bak_facts)` = True（未删未改任何既有行） |
| 编码/换行 | 无 BOM、无 CRLF（`\n`） |
| 15 列前缀 | live / `supplement_rows.tsv` / 基线备份三表前 15 列完全相同 |
| 消费者 | `api_server.py`、`build_lit_edges.py`、`docs/network/build_network.py` 均按列名读，新列追加在末尾、JSON 只增字段 |

新节点在 `network.json` 全部解出类群（抽查）：Taeniothrips eucharii `Thysanoptera/Thripidae`、
Neoaliturus opacipennis `Hemiptera/Cicadellidae`、Russelliana solanicola `Hemiptera/Psyllidae`、
Potato yellowing virus `Martellivirales/Bromoviridae/Ilarvirus`。

---

## 7. 没做 / 风险

1. **`database_only` 是新增的第 5 种证据状态**。任务只约定了 verified_fulltext / verified_abstract / weak
   三种（加 legacy_unverified 基线）。我不愿把"EPPO 数据库里写着"冒充成句子级复核，所以单独造了这个值。
   如果前端或报表对证据词表做严格枚举，需要把 `database_only` 加进去，否则会漏显这 12 行。
2. **12 条 facts 行带来新的空值类别**：live 表原本 0 行空 DOI，现在 12 行空 DOI（0.6%）、12 行空 host。
   下游都做了空值处理（`build_network.py` 空 DOI 不进 DOI 索引、空 host 只留 virus-vector 边），
   但若有人把"空 DOI 行数=0"当数据质量断言，这个数字会破。
3. **5 条 "Potential vector" 的限定词只活在 `out/facts_applied.tsv`**。live 表没有自由文本列，所以读 TSV 的
   消费者看到的是「PYV—Aulacorthum solani 有关系」，看不到"潜在"。这是本批最实质的过度陈述风险，已在
   报告与 footprint 里写明；要彻底解决得给表加一列 qualifier，超出 task-4 范围。
4. **facts 的 detection 10 条没有落库**，按任务要求只输出 `20.coverage_audit/out/facts_detection_pending.tsv`。
5. **`audit_published.py` 没有整批联网重跑**。696 行要打 Crossref/EPMC，容易触发限流并污染缓存；本次只验证了
   选行逻辑（`--list`）与既有 `audit_published.json` 的一致性（504/76/116 三者对上）。真正的整批复核建议在网络
   空闲时单独跑一次 `python audit_published.py`。
6. **`fuzzy_review_suggestions` 104→105**、`source_wur_only` 1,185→1,184：新病毒名与 WUR 的模糊匹配集合变了 1 条，
   属预期（新病毒入池），但 `vector_merge_review.tsv` 多了一条待人工确认，需要人看一眼。
7. **`docs/data/` 未改动**（约束），`network.json` 重新生成时只是读取 `docs/data/Plant_Virus_Ref.Info.tsv`。
