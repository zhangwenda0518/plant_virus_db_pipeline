# Coverage Audit 修复报告 — 2026-12-11

对应上一轮九项缺口诊断（A 覆盖率 / B 缺维峰值 / C 缺口计数 / D 介体三态 / E 置信度 /
F 缺失原因 / G 序列深度 / H 宿主深度 / I 名称损耗）的全部 10 项执行结果。

结论先行：**能修的 6 项已修完并验证，2 项属指标定义问题已给出替代口径，2 项是源上限
与生物学事实需要策展裁定而非工程修复。**

所有改动都是 append-only 或新增输出文件，`missing_dims`、`priority_score`、
旧 `gap_*` 列的判定式全程未动，历史数字可比。

---

## 一、修复清单与实测收益

| 项 | 判定 | 交付物 | 实测变化 |
|---|---|---|---|
| ① 名称损耗 | **已修** | `audit_coverage.py` 新增 `resolve_alias` + `alias_fallback_hits.tsv` | 非逐字命中 76 条；五个来源未匹配数共降 61 |
| ② DPV 分母 | **已修** | `summary.dpv_entries` + `taxon_level_titles` | 421 文件拆成 404 种级 + 17 分类元级 |
| ③ not_characterised | **查证非 bug** | 代码注释留实测记录 + `vector_resolution` 诊断列 | 三源字面 unknown 各 0 条 |
| ④ 介体空占位 | **已修（候选）** | `supplement/backfill_wur_vectors.py` | 白名单确认 125 物种可回补，别名建议 43 条 |
| ⑤ 宿主深度 | **已修（候选）** | `supplement/parse_dpv_sections.py` | 1,618 条宿主候选覆盖 286 物种 |
| ⑥ 照片 | **管线就绪** | 沿用 `src/knowledge/literature_gapfill`，license 三层已通 | 待规模评估（见四） |
| ⑦ 序列深度 | **已分流** | 诊断口径见下 | 2,449 → 实际需补约 786 |
| ⑧ 缺维峰值 | **改指标** | `core_completeness` / `curation_density` 双指数 | 见二 |
| ⑨ 缺口计数 | **已分层** | `summary.gap_reparability` 11 项 | 见三 |
| ⑩ 传播方式 | **已修（候选）** | 同 ⑤，`transmission_candidates.tsv` | 全局否定 45 物种 + 带推测 4 + 特定否定 5 |

---

## 二、B 项：缺 4 维峰值不是缺口，是指标被绑架

实测 1,607 个缺 4 维物种里，**1,422 个（88.5%）缺的是完全相同的一组**
`{photo, dpv, literature, vector}`，且 `gap_dpv` 在这批里的出现率是 **100%**。

`missing_dims` 是把八维直接求和，四个高度相关的低覆盖维度重复计数，导致它实际测的是
「这个物种有没有被策展过」，而不是缺口数量。

替代口径（已写入矩阵末尾两列）：

- `core_completeness`（0-4）= 全量序列 + 完整基因组 + 宿主 + 结构
- `curation_density`（0-4）= DPV + 照片 + 本地文献 + 真实介体分类单元

实测分布：

```
core_completeness   0:4   1:21   2:584   3:1656   4:2833
curation_density    0:3461 1:876  2:398   3:213    4:150
```

读法完全变了：**生物学完整性主体在 3-4 分（4,489/5,098），真正空白的是策展层
（3,461 个物种策展密度为 0）**。原来「人人缺四维」的图是这四个低覆盖维度的求和假象。

---

## 三、C/⑨ 项：同一个 gap 数字背后是三种东西

`summary.gap_reparability` 把 11 个缺口分成五类：

| kind | 含义 | 成员 |
|---|---|---|
| `source_capped` | 源上限，永远补不到 0 | `gap_dpv` |
| `tracker_scoped` | 只反映本地 tracker 收录 | `gap_literature` |
| `collectable` | 可采集 | `gap_seq` `gap_host` `gap_primer` `gap_geo` `gap_meta` |
| `collectable_with_licence` | 可采集但受版权约束 | `gap_photo` |
| `mixed` / `partly_candidate_covered` | 需先分类 | `gap_vector_taxon` `gap_symptom` |

`gap_literature` 尤其要拆开看：`has_epmc` 已 2,655、`epmc_zero_hits` 2,443。
3,898 个「无文献」物种里，很大一部分只是本地 6,525 篇 tracker 没收录，不代表学界没研究。

---

## 四、各项证据细节

### ① 名称回退：76 条非逐字命中，并抓出一个真错配

回退顺序严格是 `逐字 → 「·」拆分 → 剥分离株/地名后缀`，每次非逐字命中逐条写进
`out/alias_fallback_hits.tsv`，可人工复核。

来源未匹配数变化：

```
dpv            54 → 37      structures     199 → 183
vector      1,787 → 1,769   literature   1,826 → 1,803
global_search 258 → 246
```

覆盖变化：`has_structure` 3,662→3,669、`has_vector` 1,920→1,921、`has_literature` 1,193→1,200。

**抓到的真问题**：`BYDV-Ker-I` 剥后缀得到 `BYDV`，命中
`name_mapping.tsv` 里 `BYDV → Crinivirus flavibetae`（Bean yellow disorder virus）。
BYDV 是二义缩写（Barley yellow dwarf virus 也是它）。已加约束：**回退目标必须是完整
病毒名，不能是纯缩写**，该记录退回未匹配。

同时报告出 **84 个缩写撞车**（`summary.alias_acronym_conflicts`），只报告不自动改：
哪个物种拥有该缩写是策展决定。

`full_taxid` 的 297 个未匹配 taxid **不是工程问题**：已从 `Plant_Virus_Ref.Info.tsv`
补入 17 个 taxid 映射（6,478→6,495），剩余 297 个确实不在基表任何一列。

### ② DPV 分母：421 不是 421 个物种

DPV 的 markdown 里有属级/科级/群级描述（`Bromovirus group`、`Potyviridae family`、
`Tospovirus genus` 等），它们的 `##### Species:` 字段本来就空，标题在 `# ...`。

判定用文件名与标题，**不能用「Species 字段为空」**，因为 `Cacao necrosis virus` 与
`Rice transitory yellowing` 两个真种级条目也留空。

结果：`404 种级 + 17 分类元级`。对外报 DPV 覆盖率应用 **300/404 = 74.3%**，
不是 300/421。剩余 37 个种级未映射是旧名/异名（`Cacao necrosis virus`、
`Cassava American latent virus` 等），需同义词表才能解。

### ③ not_characterised = 0 是设计如此，不是漏检

实测三个结构化源，字面 unknown 的数量：

```
data/site/host_analysis/virus_host_range.tsv   0 行
src/tools/plant_insect/virus_vector_merged.json        0 张卡片
data/site/symptom_table.json                   0 条
```

要让这个取值产生数量，必须先去 DPV / EPPO 取回「明确未表征」的原文表述。

**但发现一处真遗漏**：介体库里写的是 `Aphids (unspecified)`（58 次）、
`Whiteflies (unspecified)`（50 次）、`Thrips (unspecified)`（13 次）。这不是 unknown
（给了类群），而是低分辨率，旧代码仍按物种级记。

新增 `vector_resolution` 诊断列（不改旧列）：

```
none 4,329   unspecified 22   family 76   species 671
```

即 770 个「有真实介体分类单元」的物种里，**98 个（12.7%）只有科级或未细化信息**。

### ④ 介体空占位：WUR 数据一直没被提升

`src/tools/plant_insect/build_vector_db.py:414` 的 `vectors` 只来自 curated relationships，
`:438` 为空时回退文献边。**`wur.vector_label` 与 `wur.refs[].means` 从未参与**，于是：

```
canonical_name: "(Indian) Mesta yellow vein mosaic virus"
vectors: []                            ← 审计看到「空占位」
wur.vector_label: "Whitefly"
wur.refs[0].means: "Bemisia tabaci"    ← 物种级，一直没用
```

实测 2,642 张卡片双空，其中 **1,102 张带 wur 块**。回捞结果：

```
候选行 2,347    可落物种 354
已知介体名白名单 417
白名单确认阳性 125 物种   待人工 158 物种   别名建议 43 条
极性 positive 1,940 / negative 415
```

精度三道闸是踩坑后加的：第一版把 `Seed borne`、`Sap transmissible`
（传播方式）和 `Nicotiana clevelandii`（保存寄主）都当成了介体。

别名建议全是真拼写变体：`Aphis gossipii→gossypii`、`Rhopasiphum padi→rhopalosiphum padi`、
`Laodelphax stratelus→striatellus`、`Xiphenema americanum→xiphinema americanum`。

### ⑤ / ⑩ DPV 章节

章节结构干净：`host range and symptomatology` 398 篇、`transmission by vectors` 406 篇、
`transmission through seed` 386 篇。DPV 条目描述的是该病毒本人，故按 direct 处理。

产出（`out/supplement/dpv_sections/`）：

```
host_candidates.tsv          1,618 行 / 286 物种
transmission_candidates.tsv  1,371 行
介体：肯定 236 / 全局否定 45 / 带推测否定 4 / 特定否定 5
种子：否定 43 / 无信息 15
机械传播线索 22
```

极性分层是关键，不能合并：

- `negative`：`No vector is known` / `No vectors described`，**可直接支撑
  `vector_domain=none`**。这是把 4,466 个 unknown 拆开的唯一硬证据源。
- `negative_with_hint`：否定但同段有推测（`No vector identified ... suggesting a
  soil-inhabiting fungal vector`）。`Pomovirus viciae` 就属此类，平坦标成无介体会丢掉
  真菌线索。
- `negative_specific`：`was not transmitted by *Myzus persicae*`，只否定该介体，
  同段常紧跟「线虫介体被怀疑」。当全局否定会错判 11 个物种。
- `experimental`：同段有否定语境或人工接种，不作为自然介体。
- `mechanical` 单独记：机械传播的病毒本来就不该有介体记录。

### ⑦ 序列深度：2,449 里真正该补的约 786

```
序列 1-2 条物种        2,449
  已有完整基因组       1,255   ← 一条完整基因组就够了，不是缺口
  类病毒/卫星           196   ← 本来就只有 1-2 条
  有文献或 DPV          212   ← 有其他证据来源
实际需补              约 786
```

`gap_seq` 的 8 个里，**2 个是基表脏名可直接修**：
`Maize streak virus - [Nigeria]`（带地名后缀）、`Begomovirus abelsmoschusomanense`（拼写）。
其余 6 个是新分类单元，NCBI 暂未收录。

`n_unknown_segment` 累计 165,673 条记录（占全量 77.7%），但对单分体病毒为空是正常的。
真正可疑的是整体缺失：`Iberian hop mosaic virus` 119/119、`Yam necrosis-associated virus`
123/123、`Sweet potato badnavirus A` 50/50。**这个指标必须先按基因组结构分层才有意义。**

### ⑥ 照片：管线就绪，受许可约束

`src/knowledge/literature_gapfill/probe_literature.py` 已输出三层 license：
PMC 全文 `open`、Crossref 检出 CC 的 `cc`、其余留空（需逐篇核查）。

技术可抓 ≠ 可入图库。Frontiers/MDPI/PLOS 的 CC-BY 可复用需署名，Elsevier/Wiley
多数不可。这条已写在 `src/knowledge/literature_gapfill/README.md`。

---

## 五、需要大王裁定的五件事

1. **双指数是否替换论文图里的 `missing_dims`**。这会改掉那张 3×3 的语义。旧列保留，
   可以两张图并存，但论文只能主张一个。
2. **`vector_resolution` 的 98 个（76 科级 + 22 未细化）是否降 `vector_scope`**。
   现在是 `species`，实际不够物种级精度。
3. **84 个缩写撞车的归属**，至少 `BYDV` 二义（Barley yellow dwarf virus vs
   Bean yellow disorder virus）需要指定一个。
4. **WUR 回捞的 125 物种是否 apply 进 `vectors`**。建议先人工看 158 个待人工项，
   本报告只出候选。
5. **DPV 的 1,618 条宿主候选入哪个列**。绝不能混进 `n_hosts_curated`，
   metadata 与 curated 是两套口径。

---

## 六、复现

```bash
# 审计（含本次全部修复）
python src/tools/coverage_audit/audit_coverage.py

# DPV 章节解析（依赖上面的 coverage_matrix.tsv 取 dpv_file 映射）
python src/tools/coverage_audit/supplement/parse_dpv_sections.py

# WUR 介体回捞
python src/tools/coverage_audit/supplement/backfill_wur_vectors.py
```
产出位置：

```
src/tools/coverage_audit/out/coverage_matrix.tsv              89 → 92 列（+vector_resolution,
                                                        +core_completeness, +curation_density）
src/tools/coverage_audit/out/coverage_summary.json            新增 dpv_entries / vector_resolution_counts /
                                                        core+curation 分布 / gap_reparability /
                                                        alias_fallback / alias_acronym_conflicts
src/tools/coverage_audit/out/alias_fallback_hits.tsv          非逐字命中逐条留痕
src/tools/coverage_audit/out/unmatched_sources.tsv            改为按名称聚合、去掉 300 行截断
src/tools/coverage_audit/out/supplement/dpv_sections/         DPV 宿主与传播候选
src/tools/coverage_audit/out/supplement/wur_backfill/         WUR 介体回捞候选
```

备份：`src/tools/coverage_audit/audit_coverage.py.bak_firstfix_20261211`

---

## 七、追加：基表脏名清洗（2026-12-11 傍晚）

上节之外又处理了一项根源性问题：`species_crosswalk.tsv` 的 `ictv_name` 里
**有 42 条是分离株/地名/宿主标签冒充的物种**。

同一株 alphasatellite 在三种棉花上被记成了三个物种：

```
Gossypium mustelinum symptomless alphasatellite [Gossypium lobatum]
Gossypium mustelinum symptomless alphasatellite [Gossypium gossypioides]
Gossypium mustelinum symptomless alphasatellite [Gossypium latifolium]
```

### 为什么必须在基表层修

`audit_coverage.py` 的 `add_alias()` 会把每个 `ictv_name` 注册成自己的别名，
查询旧名时永远先命中旧名本身。在 alias 层加映射无法覆盖，归并只能发生在基表。

### 三类处理与结果

| 动作 | 数量 | 说明 |
|---|---:|---|
| merge | 20 | 目标物种已存在，taxid/ncbi_names/标记并过去，删旧条目 |
| merge_after_rename | 1 | 两个暂定种改名后撞名（Vallota speciosa potyvirus）|
| rename | 21 | ICTV 尚未正式命名的暂定种，只剥标签，**仍留在分母里** |

**物种总数 5,098 → 5,077（-21）。**

合并正确性核对（ref_records 应相加）：

```
Colecusatellite gossypiumdarwinii   ref 3 → 5   （+2 条记录）
Gosmusatellite gossypiummustelini   ref 1 → 4   （+3 条记录的 3 个宿主变体）
Mastrevirus storeyi                 ref 10 → 11
Begomovirus capsiahmedbadense       ref 1 → 3
```

矩阵里带 `[ ]` 或 `" - "` 的物种：37 → **0**。

### 踩过的两个坑

1. **`re.I` 会让 `[A-Z]` 形同虚设。** 第一版想用 `(?i)` + `(?:virus)-(?:\[|[A-Z])`
   一并把 `virus-India` 这种紧连地名也拓进来，结果 `virus-like`、`virus-associated`、
   `viroid-like` 全部命中，85 条合法名（含 `Barley yellow dwarf virus-BEL` 这种株系后缀）
   被当成脏名。紧连地名改为显式清单，宁可漏不可错。
2. **链式目标会悬空。** `A → B` 而 `B` 自身又要改成 `C` 时，A 会指向一个最终基表里
   不存在的名字。`resolve_chain()` 沿转换关系走到不动点，`strip_to_fixpoint()`
   处理剥一次仍带 `-India` 的二次脏名。

### 改了哪些文件

```
data/site/species_crosswalk.tsv          5,098 → 5,077 行
  + merged_from 列（记录被并入的旧名）
  + name_note 列（rename 的原名）
data/site/Plant_Virus_Full.Info.tsv      Species_ICTV/Species_Canonical 共 60 个字段
data/site/Plant_Virus_Ref.Info.tsv       共 88 个字段
```

备份：`*.bak_basename_20261211_160559`（三个文件均有）。
复现：`python scripts/normalize_species_basename.py`（默认 dry-run，`--apply --sync-tables` 才写）。

### 覆盖率变化（分母变了，旧百分比全部失效）

| 指标 | 改前 | 改后 |
|---|---:|---:|
| species_total | 5,098 | **5,077** |
| has_ref_sequence | 5,089 | 5,068 |
| has_full_sequence | 5,090 | 5,070 |
| has_complete_genome | 3,476 | 3,461 |
| has_any_host | 4,979 | 4,960 |
| has_structure | 3,669 | 3,666 |
| has_vector | 1,921 | 1,922 |

下降量都在合并/改名范围内，无记录丢失：`matched_species` 从 5,090 → 5,070
正好是 -20，即被合并的 20 个物种的记录全部归入了目标。

### 仍未处理

21 个 rename 的暂定种（如 `Cucurbita pepo begomovirus`、`TYLCAxV-Sic2`）
仍留在物种基表与分母里。把它们移出分母会让覆盖率整体上升，
但这是口径决定，不在脚本范围。清单见 `analysis/basename_normalize/plan.tsv`。

---

## 八、追加：序列表对齐与两层口径（2026-12-11 晚）

### 8.1 又清的 11 条

`scripts/reconcile_species_references.py`：

| 类型 | 数量 | 说明 |
|---|---:|---|
| 基表非双名归并 | 5 | Dahlia common mosaic virus → Caulimovirus tessellodahliae 等 |
| 序列表孤儿归并 | 5 条记录 | East African cassava mosaic virus-[Uganda1] → Begomovirus manihotisafricaense |
| 序列表剔除 | 2 条记录 | Brevicoryne brassicae virus - UK（专利 CAR-T 序列污染）|
| 归并后同步 | 38 条 | Full 33 + Ref 5 |

物种 5,077 → **5,072**。

### 8.2 剔除理由实例

`Brevicoryne brassicae virus - UK`（QP747006.1, taxid 436447）的 GenBank_Title 是
"CIRCULAR RNA ENCODING CHIMERIC ANTIGEN RECEPTORS TARGETING BCMA"，
一条专利 CAR-T 序列，Accession 是专利号格式，Host 为空。这类靠规则判不了，
只能进显式清单。

### 8.3 ICTV 命名状态分层（不删数据）

ICTV 名单本身不完整：NCBI 里有大量已测序但尚未被 ICTV 收录的病毒。
这些记录不能删（它们是真实病毒），但也不该混进「ICTV 物种数」里报。
所以改成加一列，而不是删条目。

矩阵新增 `ictv_status` 列：

| 状态 | 数量 | 构成 | 例子 |
|---|---:|---|---|
| `official` | **2,215** | 严格双名 2,082 + 缩写双名 133 | `Begomovirus coheni`、`Cucumovirus CMV` |
| `pending` | **2,857** | 属级 sp. 20 + 分离株码 57 + 描述性名 2,780 | `Begomovirus sp.`、`Abutilon yellow mosaic virus` |

`Cucumovirus CMV`、`Bromovirus BMV`、`Alfamovirus AMV` 这类必须归 official：
ICTV 对长期使用的缩写保留了种加词。用严格正则（只认小写种加词）会把这 133 条
错判成待定名，删掉就是误删。

两层的覆盖差异极大（`summary.layer_metrics`）：

| 维度 | ICTV official 2,215 | pending 2,857 |
|---|---:|---:|
| 有参考序列 | 99.95% | 99.72% |
| 有全量序列 | 99.68% | **100.00%** |
| 有完整基因组 | **92.14%** | 49.53% |
| 有宿主 | 96.98% | **98.25%** |
| 有介体分类单元 | 31.87% | 2.24% |
| 有引物 | 98.96% | 89.11% |
| 有蛋白结构 | 82.84% | 64.02% |
| 有照片 | 24.88% | 3.12% |
| 有症状 | 28.44% | 9.10% |
| 有 DPV 条目 | 12.87% | 0.53% |
| 有本地文献 | 42.44% | 9.10% |
| EPMC 有命中 | **77.20%** | 32.52% |

pending 层 100% 有全量序列、98.25% 有宿主，这正好证明它们是真实病毒，
只是 ICTV 还没命名，不是脏数据。它们缺的是策展层（介体 2.24%、照片 3.12%）。

**对外报「ICTV 物种覆盖率」请用 official 层作分母。**

### 8.4 Full.Info 不是纯 ICTV 键

`Plant_Virus_Full.Info.tsv` 的 `Species_ICTV` 里混着 NCBI 俗名：
`Cucumber mosaic virus`（基表叫 `Cucumovirus CMV`）、`Begomovirus diclipterae`
（基表未收录）。实测：

- `Species_ICTV` 空值 0，带分离株标签 0（已清完）
- 但 725 条记录的 `Species_ICTV` 不在基表
- 这 725 条里 32 条靠 taxid 能救回，**693 条真正丢失**（293 个物种名）

693 条的大头是非植物病毒，本就不该计入：SFTSV 45、Zika 25、Human astrovirus 20、
Bat astrovirus 8、Brown dog tick phlebovirus 10、Apis mellifera 相关病毒 13。
但少数植物病毒也被漏了：`Cotton leaf curl AlBego betasatellite` 10 条、
`Brassica campestris chrysovirus 1` 8 条、`Ilarvirus sp.` 6 条。

### 8.5 后续分析的规范做法

1. 统一用 `Species_ICTV` 作聚合键（审计矩阵就是这么做的）
2. 报 ICTV 物种覆盖率用 `ictv_status='official'` 层（2,215）作分母
3. 报库的资产规模用全部层（5,072），并注明其中 2,857 条是 ICTV 待收录
4. 分析前先过植物口径（`plant_scope=1`），否则 Zika / SFTSV / 蜱蜻病毒会混进来
5. 保留分离株级记录：系统发育、地理分布、时间序列都必须靠 Accession 粒度
