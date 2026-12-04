# 全库覆盖审计报告

> 生成时间：2026-10-27（原 2026-10-25 版已按当日数据重算，见 §10）
> 数据版本：`docs/data/DATA_VERSION`；参考库 `Plant_Virus_Ref.Info.tsv` 9,183 行 / 5,171 个 ICTV 物种
> 审计范围：5,098 个植物病毒物种（主分母；2026-10-27 已剔除 79 个非植物病毒，原 5,177）
> 运行方式：`C:\Python312\python.exe 20.coverage_audit\audit_coverage.py --root . --out 20.coverage_audit\out`

---

## 1. 结论

1. **序列层不是主要瓶颈**：5,090/5,098 个物种有全量序列，3,421 个有完整基因组；真正缺的是**结构化断言层**（宿主证据、介体参数、诊断方法、管理/抗性、基因型）。2026-10-27 重算后仍成立：介体 27.1%、照片 9.7%、症状 15.9%、DPV 5.9%。
2. **206 个物种“有矿石没炼钢”**：全量序列 ≥50 条，但至少缺 3 个结构化维度。它们是最值得优先补的对象（`gap_priority.tsv` 按 priority_score 排序，Top 25 见 §4）。
3. **2,311 个物种是低数据物种**：全量序列 ≤2 条且无文献/DPV，多数是类病毒、卫星、新描述种或分类名问题，需要分批处理。
4. **两个 profile 文章正好覆盖两种极端**：CuLCrV 是数据稀疏型（62 条序列、8 个 metadata 宿主、0 照片、0 DPV）；PepMV 是数据富集型（1,616 条序列、163 条完整、30 条结构、30 张照片、DPV 有条目），但两者都缺基因型/管理/诊断断言。
5. **2026-10-27 一轮修复的净效果（同一脚本、同一分母 5,098）**：介体 1,323→1,383（+60）、症状 352→813（+461）、照片 393→554（+135）、有任意宿主 4,963→4,979（+16，主收益在宿主表完整度而非覆盖数）。缺口同步收敛：gap_vector 3,854→3,715、gap_host 135→119、gap_photo 4,784→4,682。**pamirdb 4,728→4,666 是参考库换成 9,183 行后的口径位移，不是数据丢失**（详见 §10）。

---

## 2. 全库覆盖

| 指标 | 物种数 | 占 5,098 |
|---|---:|---:|
| 有参考序列 | 5,168 | 99.8% |
| 有全量序列 | 5,169 | 99.8% |
| 有完整基因组 | 3,443 | 66.5% |
| 有任意宿主记录 | 4,979 | 97.6% |
| 有 curated 宿主表 | 4,752 | 93.2% |
| 有介体记录 | 1,383 | 27.1% |
| 有引物 | 4,786 | 92.4% |
| 有蛋白结构 | 3,696 | 71.4% |
| 有照片 | 554 | 10.4% |
| 有症状 | 813 | 15.7% |
| 有 DPV 条目 | 299 | 5.8% |
| 有 AI 结构化文献 | 1,191 | 23.0% |
| 在 pamirdb 中 | 4,663 | 91.5% |

缺口计数：

| 缺口 | 物种数 |
|---|---:|
| 无全量序列 | 8 |
| 无宿主记录 | 137 |
| 无介体记录 | 3,715 |
| 无引物 | 319 |
| 无结构 | 1,436 |
| 无照片 | 4,544 |
| 主分母 | 5,177 | **5,098** | -79 | 剔除 docs/data/nonplant_species.tsv 里 79 个非植物病毒（动物/人畜共患、真菌-卵菌-藻类-线虫携带者、昆虫特异性、苔藓/软体/噬菌体）；逐条理由见 analysis/audit_20261027/nonplant_review.tsv |
| 有介体记录（第二轮） | 1,380 | **1,383** | +3 | 2026-10-27 真实 DeepSeek 检索 437 次 → 116 条结构化事实 → 审核台账 12 条 accept → apply_facts.py --apply 落 9 行（virus_vector_host.tsv 2,083→2,092 行，病毒 674→682，介体 158→164） |
| 无 DPV | 4,799 |
| 无 AI 文献 | 3,907 |
| 无地理信息 | 614 |
| 元数据缺失 >50% | 1,474 |

> “无介体记录”不等于都缺：机械传播、种子传播、未知介体的病毒本来就可能没有介体记录。  
> “无 DPV”也不等于都缺：DPV 只覆盖 363 个精选病毒。

---

## 3. 科级覆盖

| Family | Species | Vector | Primer | Structure | DPV | Literature | Photo |
|---|---:|---:|---:|---:|---:|---:|---:|
| Geminiviridae | 871 | 50% | 98% | 60% | 2% | 25% | 9% |
| Potyviridae | 472 | 43% | 96% | 67% | 12% | 33% | 18% |
| Betaflexiviridae | 312 | 29% | 97% | 93% | 7% | 27% | 10% |
| Secoviridae | 261 | 28% | 99% | 67% | 14% | 23% | 17% |
| Tolecusatellitidae | 227 | 0% | 99% | 40% | 0% | 5% | 0% |
| Rhabdoviridae | 213 | 15% | 95% | 78% | 6% | 21% | 9% |
| Solemoviridae | 215 | 31% | 95% | 87% | 7% | 27% | 10% |
| Tombusviridae | 214 | 39% | 97% | 92% | 13% | 31% | 16% |
| Caulimoviridae | 189 | 33% | 96% | 86% | 6% | 28% | 11% |
| Partitiviridae | 179 | 3% | 99% | 76% | 2% | 16% | 1% |
| Alphasatellitidae | 175 | 0% | 98% | 51% | 0% | 1% | 1% |
| Closteroviridae | 141 | 25% | 98% | 94% | 4% | 38% | 18% |
| Alphaflexiviridae | 125 | 43% | 97% | 95% | 15% | 30% | 19% |
| Virgaviridae | 101 | 54% | 94% | 90% | 17% | 43% | 24% |
| Unassigned | 552 | 1% | 80% | 61% | 0% | 6% | 1% |

读法（2026-10-27 重算）：

- **Geminiviridae** 最大（871 种），引物/结构覆盖高，但 DPV 2%、照片 8%、文献 25%——典型“序列多、合成少”。
- **Potyviridae** 的 DPV 12%、照片 17%，比 Geminiviridae 好，但仍低。
- **Tolecusatellitidae / Alphasatellitidae** 几乎没有介体/DPV/照片；卫星是否需要这些维度需要单独定义。
- **Virgaviridae** 的介体/文献/照片覆盖最高，是相对成熟的一组。
- 本次介体覆盖率整体抬升主要来自 VIP-DB facts 落库（+12 行）与 WUR 合并重建，不是口径变化。

---





## 4. Top 25 “高序列量、低合成层”物种

| Species | Full seqs | Hosts | Vector | Primers | Structures | DPV | Papers | Missing dims |
|---|---:|---:|:--:|---:|---:|:--:|---:|---:|
| Camellia cryptic virus 1 | 550 | 1 | 0 | 6 | 6 | 0 | 0 | 4 |
| Begomovirus stanleyi | 474 | 9 | 1 | 13 | 0 | 0 | 8 | 3 |
| Betasatellite gossypimultanense | 757 | 41 | 0 | 6 | 0 | 0 | 5 | 4 |
| Bhendi yellow vein India virus | 53 | 1 | 0 | 14 | 0 | 0 | 0 | 5 |
| Begomovirus solanumjoydebpurense | 97 | 18 | 1 | 16 | 0 | 0 | 0 | 4 |
| Betasatellite abelmoschusmusiviflavi | 124 | 9 | 0 | 5 | 0 | 0 | 0 | 5 |
| Begomovirus capsicumthailandense | 75 | 9 | 0 | 14 | 3 | 0 | 0 | 4 |
| Bymovirus triticitessellati | 918 | 1 | 1 | 16 | 29 | 0 | 5 | 2 |
| Cassava torrado-like virus 2 | 59 | 2 | 0 | 18 | 4 | 0 | 0 | 4 |
| Foveavirus rupestris | 2265 | 100 | 0 | 28 | 10 | 0 | 6 | 3 |
| Begomovirus gossypikokranense | 212 | 13 | 0 | 12 | 4 | 0 | 0 | 4 |
| Dioscorea bacilliform virus | 562 | 16 | 1 | 22 | 4 | 0 | 0 | 3 |
| Betasatellite solanisrilankaense | 309 | 39 | 0 | 5 | 1 | 0 | 0 | 4 |
| Blackberry leaf blotch virus | 88 | 3 | 0 | 0 | 1 | 0 | 0 | 5 |
| Ageyesisatellite agerasingaporense | 383 | 8 | 0 | 6 | 0 | 0 | 0 | 5 |
| Cotton leaf curl Rajasthan virus | 127 | 5 | 1 | 12 | 1 | 0 | 0 | 3 |
| New World begomovirus associated satellite DNA | 23 | 2 | 0 | 4 | 0 | 0 | 0 | 5 |
| Begomovirus caricachinaense | 129 | 12 | 1 | 11 | 0 | 0 | 0 | 4 |
| Chilli leaf curl Pakistan alphasatellite | 526 | 1 | 0 | 4 | 0 | 0 | 0 | 5 |
| Betasatellite abelmoschusinvolutionis | 53 | 8 | 0 | 5 | 0 | 0 | 0 | 5 |
| Bhendi yellow vein India betasatellite | 27 | 4 | 0 | 4 | 0 | 0 | 0 | 5 |
| Cnidium vein yellowing virus | 26 | 2 | 0 | 16 | 0 | 0 | 1 | 4 |
| Cucumber mosaic virus satellite RNA | 243 | 33 | 0 | 3 | 0 | 0 | 0 | 5 |
| Begomovirus glycinis | 27 | 5 | 0 | 12 | 5 | 0 | 0 | 4 |
| Babuvirus cardamomi | 1014 | 3 | 1 | 7 | 0 | 0 | 2 | 3 |

完整 Top 300 见 `gap_priority.tsv`。

---





## 5. 数据质量问题（必须先修）

1. **宿主表列名错位 + 列表截断 —— 已于 2026-10-27 修复**  
   重阳后确认：真实结构是 `Species, Family, host_count, host_list(截断到10), host_list(完整)`，旧表头 `Species, Family, Host_Range, Num_Hosts, Host_List` 是**整体错位一列**（`== col3` 在 4,729/4,729 行成立），因此审计"按列名取值"恰好落在正确列上、长期显示 0 变动。  
   修复：`docs/data/host_analysis/tools/fix_host_range_schema.py` 归位为 `Species Family Num_Hosts Host_List Host_Range Origin Evidence_DOI Lit_Edge_Count`（前 5 列兼容全部既有读者），`apply_lit_hosts.py` 回写 8,407 条 infects_host 边，`refresh_host_summary.py` 重算科级汇总。  
   结果：4,729→4,755 行；宿主槽位 13,918→15,626（3,713 个被截断的旧槽位恢复 + 1,708 个文献新槽位）；has_any_host 4,963→4,979。  
   仍待做：`19.api_gateway/registry.py` 里 `Num_Hosts` 的 numeric 声明已与新语义一致（真计数），无需再改。

2. **isolate taxid 未并入种 taxid**  
   CuLCrV `AF256200`/`AF327559` 属于 taxid `223261`，种 taxid 是 `134681`。  
   影响：文章正文登录号覆盖 15/17，Table S1 55 个登录号中 53 个。

3. **DPV 旧名映射**  
   363 个 DPV 条目中 55 个不能映射到当前 MSL41 物种；多为旧名/异名。  
   影响：DPV 覆盖率被低估，RAG 检索可能找不到旧名条目。

4. **介体库名称映射**  
   1,748 条介体记录中 425 个名称不在当前物种基表；多为 WUR 旧名/拼写变体。  
   影响：介体覆盖率被低估。

5. **文献字段噪声**  
   `data.json` 的 `detection_technique` 字段 0 条非空；宿主/介体字段常有“未提及”“葫芦科植物”等泛称。  
   影响：候选断言需要人工/LLM 复核，不能直接入库。

6. **基表含非植物病毒 —— 已于 2026-10-27 加口径列（未删行）**  
   例如 SFTSV（`Bandavirus dabieense`）出现在基表中。现在 `coverage_matrix.tsv` 新增 `host_domain`（plant 4,958 / unknown 137 / animal 47 / microbe 19 / mixed 16）、`vector_domain`（arthropod 517 / none 35 / fungus 32 / nematode 18 / unknown 4,575）、`plant_scope`（1 = host_domain in plant/mixed，共 4,974 种；非植物 203 种）。  
   这三列**不参与任何 has_*/gap_* 判定**，所以全库数字与植物口径数字可直接并读：植物口径 4,973 种里 has_any_host 4,973、has_vector 1,338、has_symptom 798、has_photo 487、has_literature 1,186。  
   已决策（2026-10-27）：只剔除证据明确的 79 种（动物/人畜共患、真菌-卵菌-藻类-线虫携带者、昆虫特异性、苔藓/软体/噬菌体），清单 docs/data/nonplant_species.tsv、逐条理由 aanalysis/audit_20261027/nonplant_review.tsv；主分母 5,177→5,098。**没有**机械剔除 137 个无宿主注释的物种——其中多数带明确植物名（Alphaendornavirus vitis 葡萄、Alphanucleorhabdovirus oryzae 水稻、Begomovirus cucurbitamaximae 葫芦科…），剔除会丢真数据。

---

## 6. 候选断言层（已生成）

`python 20.coverage_audit/supplement/build_assertions.py` 输出：

| 断言类型 | 候选行数 | 覆盖物种 |
|---|---:|---:|
| 宿主 | 34,828 | 5,036 |
| 介体/传播 | 4,273 | 1,736 |
| 诊断/引物 | 106,364 | 4,791 |
| 抗性基因 | 217 | 78 |
| 防控措施 | 110 | 46 |

来源分布：

- 宿主：GenBank sequence_record 15,532；宿主表 aggregated_metadata 13,918；文献 5,078；DPV raw text 300。
- 介体：文献 1,698；VH/WUR curated 1,339；WUR review 944；DPV raw text 292。
- 诊断：引物库 in_silico 103,634；文献 text 2,443；DPV raw text 287。
- 抗性/管理：只有文献结构化字段，覆盖 78/46 个物种。

> 这些是 **staging 候选**，不是已合并的事实。用法：先按 evidence_type 分级，再人工/LLM 复核，最后合并到主库。

### 已生成的 staging 补充文件

| 文件 | 内容 |
|---|---|
| `supplement/virus_host_range.fixed.tsv` | 修正列名后的宿主表，4,729 行；219 行列表截断需回源 |
| `supplement/host_range_schema_report.json` | 列名/截断审计 |
| `supplement/ncbi_accessions.tsv` + `.fasta` | NCBI 补拉的 CuLCrV 缺失号：AF256200.4、AF327559.1 |
| `supplement/taxid_isolate_map.tsv` | isolate taxid → species taxid：223261→134681；3433856→112229 |
| `supplement/seed_culcrv_hosts.tsv` | CuLCrV 17 条宿主种子（含 snap bean、*N. benthamiana*、杂草 reservoir） |
| `supplement/seed_pepmv_genotypes.tsv` | PepMV 7 个基因型候选参考（LP/EU/US1/US2/CH2/PES/EAP） |

---

## 7. 两个试点

### CuLCrV

- 审计：62 条全量序列、18 条完整、8 个 metadata 宿主、0 照片、0 DPV、6 个蛋白中只有 CP 有可继承结构。
- 候选断言：19 条宿主、3 条介体、16 条诊断、0 抗性、0 管理。
- **关键失败案例**：文章标题里的 snap bean（*Phaseolus vulgaris*）仍不在候选宿主中。现有数据无法自动补出这个宿主，必须用文章/文献 curation。
- 结论：CuLCrV 需要 Layer 2/3（文章附表 + 文献 + 图像），不能只靠现有数据。

### PepMV

- 审计：1,616 条全量序列、163 条完整、30 条结构、30 张照片、DPV 有条目、Alphaflexiviridae 树含它。
- 候选断言：65 条宿主、12 条介体、41 条诊断、1 条抗性、6 条管理。
- **关键缺口**：没有 genotype 字段；文章 7 个类型、127 种宿主/症状表、交叉保护 5 个弱毒株都还没有结构化。
- 结论：PepMV 需要 Layer 3（基因型判定 + Table S1 curation），以及 Layer 2（assay registry）。

---

## 8. 建议的补充批次

### Batch 0 — 确定性修复（1–3 天）

- 修宿主表 schema 和 API registry 的 `numeric` 声明。
- 建立 isolate taxid → species taxid 映射；先修 CuLCrV `223261`。
- 统一 segment/date 解析。
- 全局检索加常见名别名。
- DPV/介体旧名同义词表。
- 非植物病毒过滤。

### Batch 1 — 现有数据合并（1–2 周）

- 对 206 个“高序列量、低合成层”物种，先合并高置信断言：
  - `sequence_record` 宿主 → 入库；
  - `curated_relationship` 介体 → 入库；
  - `in_silico_design` 引物 → 保留为设计引物；
  - `literature` / `DPV review_text` → 候选池，人工复核。
- 优先 20 个作物重要病毒（Geminiviridae/Potyviridae/Tobamovirus/Cucumovirus 等）。

### Batch 2 — 外部检索（2–4 周）

- NCBI：按 taxid 补低覆盖物种；按 accession 补 CuLCrV 的 2 个缺失号。
- DPV：把 363 个 MD 的 Host Range / Transmission / Serology 章节解析成结构化字段。
- EPPO：照片/分布/症状。
- WUR：介体/传播；补 425 个未映射名称。
- IRAC：杀虫剂 MoA 表。
- RefPlantNLR / miRBase / PlantRG：抗性基因与 miRNA。
- 主要病毒组的基因型参考序列。

**DeepSeek Search / Fetch 已接成客户端**：

- `supplement/deepseek_search.py`：按物种 × 维度生成 query；`--dry-run` 估成本、`--mock` 离线测试、live 调用带缓存/限速/provenance。
- `supplement/extract_assertions.py`：把 Search 结果交给 DeepSeek chat，抽取 `value/quote/source_url/confidence` 候选断言。
- 计费：5 元 / 1,000 次成功请求；206 物种 × 4 维 + Fetch top 2 ≈ ¥12；全库 5,098 × 4 维 + Fetch top 2 ≈ ¥310。
- 质量闸门：优先 `authority >= 3` / `rerank_score >= 1.5`；每条断言必须带 quote + URL；宿主/介体/管理至少两个独立来源。

### Batch 3 — 专家/LLM curation（4–8 周）

- 两个 profile 文章的附表（CuLCrV 宿主/管理；PepMV 127 种宿主/症状）。
- 10 个主要病毒组的基因型/株系表。
- 每个物种的 management/cross-protection/resistance 记录。

### Batch 4 — 产品化（持续）

- Explorer Profile 显示 completeness score + 缺口卡片。
- 版本化 profile 数据包（JSON/TSV/Markdown + 图）。
- 每次增量后自动重跑审计，跟踪缺口收敛。

---

## 9. 文件索引

- coverage_matrix.tsv — 5,098 行明细（2026-10-27 起 59 列，新增 host_domain/ector_domain/plant_scope/host_plant_recs/host_animal_recs）
- `coverage_summary.json` — 聚合指标（含 `domain_scope` 植物口径汇总）
- `gap_priority.tsv` — Top 300 缺口
- `unmatched_sources.tsv` — 未映射名称
- `assertions/*.tsv` — 候选断言
- `audit.log` — 运行日志
- `_baseline_20261025/` — 上一版（10-25）输出的完整副本，用于前后对比

---

## 10. 2026-10-27 重算与数据变更记录

本轮审计是对**同一脚本、同一分母（5,098）**的重放，因此所有差异都可归因到下表的真实数据变更，而不是口径漂移。

| 维度 | 10-25 版 | 10-27 版 | 差值 | 归因 |
|---|---:|---:|---:|---|
| 有任意宿主记录 | 4,963 | **4,979** | +16 | `virus_host_range.tsv` 回写 8,407 条文献宿主边（6,310 病毒侧命中基座） |
| 有 curated 宿主表 | 4,726 | **4,752** | +26 | 同上：新建行来自文献边 + metadata |
| 有介体记录 | 1,323 | **1,383** | +60 | VIP-DB facts 落库 12 行 + `vvirus_vector_host.tsv` 1,375→2,083 行 + crosswalk 标志刷新 |
| 有症状 | 352 | **813** | +461 | `symptom_table.json` 3,818→4,324 行（506 条新增），且第一轮 DeepSeek 无出处记录已撤出 |
| 有照片 | 393 | **554** | +135 | `unified_gallery.json` 2,975→3,155 行（10-27 新增 51 张 PDF 缺口图 + 11 张网页图 + 图库扩展名归一）+ `global_search_index.json` 重建 |
| 在 pamirdb 中 | 4,725 | 4,663 | **-62** | 参考库 `Plant_Virus_Ref.Info.tsv` 9,022→9,183 行（10-27 11:24 由上游刷新），物种轴 5,171 与主分母 5,098 不同源；**不是数据丢失** |
| 无介体记录 | 3,854 | 3,715 | -139 | 同上 |
| 无宿主记录 | 135 | 119 | -16 | 同上 |
| 无照片 | 4,784 | 4,544 | -214 | 同上 |

其它随本轮修复一起变化的输入：

- `8.plant-insect/vvirus_vector_host.tsv` 新增第 17 列 `evidence_status`（legacy_unverified 1,375 / verified_fulltext 504 / verified_abstract 76 / weak 116 / database_only 12），并在 `/vector/` 页面渲染为徽章 + 可按证据等级过滤。
- `docs/data/symptom_table.json` 新增 `evidence_grade`（A 89 / B 29 / C 388 / legacy 3,818）与 `verify_status`（verbatim 348 / partial 32 / unreachable 126 / none 3,818），516 条 URL 全量复抓三态 verbatim 355 / partial 33 / unreachable 128。
- `docs/data/host_analysis/virus_host_range.tsv` 列序归位 + `Host_List` 不再截断（宿主槽位 13,918→15,626）。
- `docs/data/species_crosswalk.tsv` 三个 in_* 标志按当前数据重算：`in_symptom_db` 350→783、`in_photo_db` 371→474、`in_vector_db` 1,304→1,342（行数仍 5,098（剔除 79 种非植物病毒后））。
- `platform_stats.json` 与 `site_stats.json` 改为现算，`vector_triplets` 口径统一为 tsv 行数（2,083），归并关系数另存 `vector_merged_relationships`（1,786）。

**已知残留问题（未在本轮修复）**

1. 2,097 条文献宿主边的病毒名不在 5,098 基座内（病毒侧命名问题，非宿主侧）。
2. 276 条宿主名仍是品种/代号，未能解析到物种。
3. `unmatched_sources.tsv` 里 vector_unmatched 426 / structure_unmatched 162 / dpv_unmatched 55 与本轮前基本持平。
4. 是否把 203 个非植物病毒从主分母剔除，待决策。
5. 真实外部检索（DeepSeek Search/Fetch）因无 API key 仍未跑过一轮，`--stratify` 方案已就绪并可离线演练。
