# 全库覆盖审计报告

> 生成时间：2026-10-25  
> 数据版本：`2026-10-03`（`docs/data/DATA_VERSION`）  
> 审计范围：5,177 个物种  
> 运行方式：`python 20.coverage_audit/audit_coverage.py`

---

## 1. 结论

1. **序列层不是主要瓶颈**：5,169/5,177 个物种有全量序列，3,443 个有完整基因组；真正缺的是**结构化断言层**（宿主证据、介体参数、诊断方法、管理/抗性、基因型）。
2. **206 个物种“有矿石没炼钢”**：全量序列 ≥50 条，但至少缺 3 个结构化维度。它们是最值得优先补的对象。
3. **2,311 个物种是低数据物种**：全量序列 ≤2 条且无文献/DPV，多数是类病毒、卫星、新描述种或分类名问题，需要分批处理。
4. **两个 profile 文章正好覆盖两种极端**：CuLCrV 是数据稀疏型（62 条序列、8 个 metadata 宿主、0 照片、0 DPV）；PepMV 是数据富集型（1,616 条序列、163 条完整、30 条结构、30 张照片、DPV 有条目），但两者都缺基因型/管理/诊断断言。

---

## 2. 全库覆盖

| 指标 | 物种数 | 占 5,177 |
|---|---:|---:|
| 有参考序列 | 5,168 | 99.8% |
| 有全量序列 | 5,169 | 99.8% |
| 有完整基因组 | 3,443 | 66.5% |
| 有任意宿主记录 | 5,024 | 97.0% |
| 有介体记录 | 1,323 | 25.6% |
| 有引物 | 4,786 | 92.4% |
| 有蛋白结构 | 3,696 | 71.4% |
| 有照片 | 393 | 7.6% |
| 有症状 | 352 | 6.8% |
| 有 DPV 条目 | 299 | 5.8% |
| 有 AI 结构化文献 | 1,191 | 23.0% |
| 在 pamirdb 中 | 4,728 | 91.3% |

缺口计数：

| 缺口 | 物种数 |
|---|---:|
| 无全量序列 | 8 |
| 无宿主记录 | 153 |
| 无介体记录 | 3,854 |
| 无引物 | 391 |
| 无结构 | 1,481 |
| 无照片 | 4,784 |
| 无 DPV | 4,878 |
| 无 AI 文献 | 3,986 |
| 无地理信息 | 633 |
| 元数据缺失 >50% | 1,474 |

> “无介体记录”不等于都缺：机械传播、种子传播、未知介体的病毒本来就可能没有介体记录。  
> “无 DPV”也不等于都缺：DPV 只覆盖 363 个精选病毒。

---

## 3. 科级覆盖

| Family | Species | Vector | Primer | Structure | DPV | Literature | Photo |
|---|---:|---:|---:|---:|---:|---:|---:|
| Geminiviridae | 869 | 48% | 98% | 60% | 2% | 25% | 4% |
| Unassigned | 628 | 1% | 74% | 60% | 0% | 6% | 0% |
| Potyviridae | 471 | 40% | 96% | 68% | 12% | 33% | 14% |
| Betaflexiviridae | 311 | 29% | 97% | 93% | 7% | 27% | 8% |
| Secoviridae | 259 | 28% | 99% | 67% | 14% | 23% | 16% |
| Tolecusatellitidae | 226 | 0% | 100% | 40% | 0% | 5% | 0% |
| Rhabdoviridae | 213 | 12% | 95% | 78% | 6% | 20% | 7% |
| Solemoviridae | 213 | 29% | 95% | 87% | 7% | 28% | 8% |
| Tombusviridae | 213 | 38% | 97% | 92% | 13% | 31% | 13% |
| Caulimoviridae | 189 | 30% | 96% | 86% | 6% | 28% | 9% |
| Partitiviridae | 177 | 3% | 99% | 76% | 2% | 16% | 0% |
| Alphasatellitidae | 172 | 0% | 100% | 52% | 0% | 1% | 0% |
| Closteroviridae | 138 | 25% | 98% | 95% | 4% | 39% | 12% |
| Alphaflexiviridae | 125 | 42% | 97% | 95% | 15% | 30% | 17% |
| Virgaviridae | 100 | 54% | 95% | 90% | 17% | 43% | 21% |

读法：
- **Geminiviridae** 最大（869 种），引物/结构覆盖高，但 DPV 2%、照片 4%、文献 25%——典型“序列多、合成少”。
- **Potyviridae** 的 DPV 12%、照片 14%，比 Geminiviridae 好，但仍低。
- **Tolecusatellitidae / Alphasatellitidae** 几乎没有介体/DPV/照片；卫星是否需要这些维度需要单独定义。
- **Virgaviridae** 的介体/文献/照片覆盖最高，是相对成熟的一组。

---

## 4. Top 25 “高序列量、低合成层”物种

筛选条件：`n_full >= 50` 且缺失 ≥3 个维度（宿主、介体、引物、结构、照片、DPV、文献、地理）。

| Species | Full seqs | Hosts | Vector | Primers | Structures | DPV | Papers | Missing dims |
|---|---:|---:|:--:|---:|---:|:--:|---:|---:|
| Foveavirus rupestris | 2265 | 100 | 0 | 28 | 10 | 0 | 6 | 3 |
| Babuvirus cardamomi | 1014 | 3 | 1 | 7 | 0 | 0 | 2 | 3 |
| Betasatellite gossypimultanense | 757 | 41 | 0 | 6 | 0 | 0 | 5 | 4 |
| Bamboo mosaic virus satellite RNA | 622 | 38 | 0 | 5 | 1 | 0 | 0 | 4 |
| Pelamoviroid maculachrysanthemi | 583 | 3 | 0 | 3 | 0 | 0 | 2 | 4 |
| Dioscorea bacilliform virus | 562 | 16 | 1 | 22 | 4 | 0 | 0 | 3 |
| Camellia cryptic virus 1 | 550 | 1 | 0 | 6 | 6 | 0 | 0 | 4 |
| Chilli leaf curl Pakistan alphasatellite | 526 | 1 | 0 | 4 | 0 | 0 | 0 | 5 |
| Apscaviroid alphaflavivitis | 522 | 7 | 0 | 2 | 0 | 0 | 5 | 4 |
| Begomovirus stanleyi | 474 | 9 | 1 | 13 | 0 | 0 | 8 | 3 |
| Begomovirus capsicummusivi | 396 | 22 | 1 | 118 | 0 | 0 | 5 | 3 |
| Velarivirus arecae | 396 | 2 | 0 | 45 | 33 | 0 | 2 | 3 |
| Ageyesisatellite agerasingaporense | 383 | 8 | 0 | 6 | 0 | 0 | 0 | 5 |
| Ampelovirus tetravitis | 359 | 3 | 0 | 44 | 9 | 0 | 3 | 3 |
| Allexivirus deltallii | 326 | 8 | 1 | 26 | 58 | 0 | 0 | 3 |
| Begomovirus solanumpalampurense | 313 | 43 | 1 | 14 | 0 | 0 | 2 | 3 |
| Betasatellite solanisrilankaense | 309 | 39 | 0 | 5 | 1 | 0 | 0 | 4 |
| Rubodvirus prosserense | 297 | 5 | 0 | 3 | 17 | 0 | 1 | 3 |
| Apscaviroid nanocitri | 290 | 22 | 0 | 3 | 0 | 0 | 2 | 4 |
| Begomovirus citrulli | 287 | 30 | 1 | 14 | 0 | 0 | 4 | 3 |
| Blueberry virus L | 287 | 2 | 0 | 18 | 11 | 0 | 1 | 3 |
| Begomovirus solanumaustraliaense | 278 | 47 | 0 | 12 | 1 | 0 | 2 | 3 |
| Begomovirus abelmoschusenation | 254 | 14 | 1 | 13 | 0 | 0 | 4 | 3 |
| Colecusatellite gossypimultanense | 252 | 18 | 0 | 6 | 0 | 0 | 1 | 4 |
| Cotton leaf curl virus | 251 | 10 | 1 | 13 | 0 | 0 | 7 | 3 |

完整 Top 300 见 `gap_priority.tsv`。

---

## 5. 数据质量问题（必须先修）

1. **宿主表列名错位 + 列表截断**  
   `virus_host_range.tsv` 的真实结构是 `Species, Family, host_count, host_list, host_list`；  
   但表头写成 `Species, Family, Host_Range, Num_Hosts, Host_List`，且 `19.api_gateway/registry.py` 把 `Num_Hosts` 声明为 numeric。  
   更严重的是：**宿主列表只保留前 10 个**，数量列是真实总数。全库 219 行 declared ≠ parsed（如 `Ageratum yellow vein China virus` 声明 20、列表 10）。  
   影响：API 过滤/排序错误；按列表做宿主统计会系统性低估；审计第一版把 curated host 全部算成 0。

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

6. **基表含非植物病毒**  
   例如 SFTSV（`Bandavirus dabieense`）出现在基表中；补充前应加植物病毒白名单/非植物剔除。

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
- 计费：5 元 / 1,000 次成功请求；206 物种 × 4 维 + Fetch top 2 ≈ ¥12；全库 5,177 × 4 维 + Fetch top 2 ≈ ¥310。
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

- `coverage_matrix.tsv` — 5,177 行明细
- `coverage_summary.json` — 聚合指标
- `gap_priority.tsv` — Top 300 缺口
- `unmatched_sources.tsv` — 未映射名称
- `assertions/*.tsv` — 候选断言
- `audit.log` — 运行日志
