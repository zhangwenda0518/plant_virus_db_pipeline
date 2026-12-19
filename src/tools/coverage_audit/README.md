# 20. Coverage Audit — 全库覆盖审计与补充分层

> 对 5,058 个植物病毒物种逐项检查：序列、完整基因组、地理、宿主、介体、引物、结构、照片、症状、DPV、文献、miRNA 基因组。
> 本模块只读现有数据，生成审计矩阵和候选断言，不直接改主库。

## 1. 快速运行

```bash
# 一键重建（审计 → 应用人工修正 → 生成前端数据）
bash scripts/rebuild_coverage.sh

# 分步执行（调试用）
# 全库审计（约 1–2 分钟）
python src/tools/coverage_audit/audit_coverage.py

# 应用人工修正层（data/overrides.json；空文件时零改动）
# 必须在审计之后、生成前端数据之前跑，否则修正不会进入页面
python scripts/apply_overrides.py --apply

# 生成 /coverage/ 与 /evidence/ 前端数据
python scripts/build_insight_pages.py

# 从现有数据抽取候选断言（约 1–2 分钟）
python src/tools/coverage_audit/supplement/build_assertions.py
```

输出目录：`src/tools/coverage_audit/out/`

| 文件 | 内容 |
|---|---|
| `coverage_matrix.tsv` | 5,058 行 × 94 列，每个物种的覆盖明细（含 12 列缺失语义 v3、`host_source` 宿主分类来源） |
| `coverage_summary.json` | 全库聚合、缺口分布、来源映射率 |
| `gap_priority.tsv` | 按优先级排序的 Top 300 缺口物种 |
| `unmatched_sources.tsv` | 未能映射到物种的来源名称（用于改进别名） |
| `audit.log` | 运行日志 |
| `assertions/assertions_host.tsv` | 宿主候选断言（GenBank / 宿主表 / 文献 / DPV） |
| `assertions/assertions_vector.tsv` | 介体/传播候选断言（VH/WUR / 文献 / DPV） |
| `assertions/assertions_detection.tsv` | 诊断/引物候选断言（引物库 / 文献 / DPV） |
| `assertions/assertions_resistance.tsv` | 抗性基因候选 |
| `assertions/assertions_management.tsv` | 防控措施候选 |
| `assertions/assertion_summary.json` | 候选断言统计 |

## 1.1 前端页面数据（/coverage/ 与 /evidence/）

```bash
python scripts/build_insight_pages.py
```

从上面的审计输出生成前端数据，不修改主库：

| 输出 | 内容 |
|---|---|
| `data/site/coverage_matrix.json` | 5,058 条目 × 10 维度的精简矩阵（含 `dims_present`、`priority_score`、候选证据计数、`host_source`） |
| `data/site/coverage_summary.json` | 聚合缺口、维度定义、快照时间 |
| `data/site/evidence.json` | 统一后的候选证据记录（保留 quote、source_url、自动检查、review flags） |
| `data/site/evidence_summary.json` | 状态/维度/置信度计数 |

对应页面：`/coverage/`（覆盖矩阵）、`/evidence/`（证据 Beta）、`/methods.html`（口径与局限）。
证据页是 **beta**：记录由 LLM 抽取 + 规则检查，不等于独立验证；`needs_review` / `excluded`
记录保留在审计链路中，不静默丢弃。

## 1.2 人工修正层（data/overrides.json）

审计是自动判定，允许人工复核后覆盖。修正存 `data/overrides.json`，按 ICTV 种名（或可解析别名）作键，
每条记录 `value / confidence / absence_kind / was / why / by / at`；`was` 保存修正前矩阵值，
便于上游数据变化时发现 stale。

```bash
# 只校验 + 统计，不写文件（默认）
python scripts/apply_overrides.py --dry-run

# 写回矩阵；先自动备份 coverage_matrix.tsv.bak_overrides_<时间戳>
python scripts/apply_overrides.py --apply

# 月更后检查：分类改名导致键失联、上游已修复导致 stale
python scripts/check_orphans.py --strict
```

- 只有植物病毒种能作键；非植物/无法解析的名字直接报错。
- `monthly_update.sh` 末尾已有 Phase 4.6 孤儿检查；`apply` 由本模块的重建流程调用。
- 修正不会改主库和原始来源，只改审计矩阵的行尾 `override_*` 列。

## 2. 数据源

| 维度 | 本地数据源 |
|---|---|
| 物种基表/别名 | `data/site/species_crosswalk.tsv`、`data/site/name_mapping.tsv` |
| 参考/全量序列 | `data/site/Plant_Virus_Ref.Info.tsv`、`Plant_Virus_Full.Info.tsv` |
| 宿主 | `data/site/host_analysis/virus_host_range.tsv` + 全量序列 Host 字段 |
| 介体 | `src/tools/plant_insect/virus_vector_merged.json` |
| 引物 | `data/site/primers/primer_reference.tsv` |
| 结构 | `src/tools/uniprot_structures/webapp/data/structures_index_merged.json` |
| DPV | `src/knowledge/rag/databases/dpv_md/*.md` |
| 文献 | `src/knowledge/literature_tracker/web/data/data.json`（6,525 篇 AI 结构化文献） |
| miRNA 基因组 | `src/tools/pamirdb/data/virus_genomes/viruses_full.json` |
| 照片/论文计数 | `data/site/global_search_index.json` |
| 症状 | `data/site/symptom_table.json` |

## 3. 当前覆盖（2026-10-25 实测）

> ⚠️ **本节数字是 2026-10-25 旧快照。** 2026-12-11 重跑后的口径变更与最新数字见
> 第 8 节与 `FIX_REPORT_20261211.md`。关键差异：DPV 覆盖率的分母不是 421 而是 404

| 指标 | 物种数 |
|---|---:|
| 物种基表 | 5,177 |
| 有参考序列 | 5,168 |
| 有全量序列 | 5,169 |
| 有完整基因组 | 3,443 |
| 有任意宿主记录 | 5,024 |
| 有介体记录 | 1,323 |
| 有引物 | 4,786 |
| 有蛋白结构 | 3,696 |
| 有照片 | 393 |
| 有症状 | 352 |
| 有 DPV 条目 | 299 |
| 有 AI 文献记录 | 1,191 |
| 在 pamirdb 基因组中 | 4,728 |

缺口计数：

| 缺口 | 物种数 | 说明 |
|---|---:|---|
| 无全量序列 | 8 | 极少；主要是分类名/旧名问题 |
| 无宿主 | 153 | 多为类病毒/卫星/旧名 |
| 无介体记录 | 3,854 | **不等于都缺**：机械传播/未知介体的病毒本来就可能没有 |
| 无引物 | 391 | |
| 无结构 | 1,481 | |
| 无照片 | 4,784 | |
| 无 DPV | 4,878 | DPV 只覆盖 363 个精选病毒，不能要求全覆盖 |
| 无文献记录 | 3,986 | 只统计 6,525 篇 AI 结构化文献，不是全 PubMed |
| 无地理信息 | 633 | |
| 元数据缺失 >50% | 1,474 | 宿主/地理/日期至少一项 |

两个关键分层：

- **高序列量但合成层空白**（`n_full >= 50` 且缺失 ≥3 个维度）：**206 个物种**。这些是最值得优先补的“有矿石没炼钢”对象。
- **低数据物种**（`n_full <= 2` 且无文献、无 DPV）：**2,311 个物种**。多数是类病毒/卫星/新描述种，需要按分类单元分批处理。

## 4. 关键数据质量问题

1. **`virus_host_range.tsv` 列名错位 + 宿主列表截断**  
   当前表头是 `Species, Family, Host_Range, Num_Hosts, Host_List`，但实际数据是：
   `Species, Family, 数量, 宿主列表, 宿主列表`。  
   即 `Host_Range` 才是数字，`Num_Hosts` 列里是字符串。  
   更严重的是：**宿主列表只保留前 10 个**，但数量列是真实总数。  
   例如 `Ageratum yellow vein China virus` 声明 20 个宿主，列表只有 10 个；全库 219 行出现 declared ≠ parsed。  
   `src/web/api_gateway/registry.py` 还把 `Num_Hosts` 声明为 `numeric`，会导致 API 排序/过滤错误。

2. **taxid isolate → species 映射缺失**  
   CuLCrV 的 `AF256200`/`AF327559` 属于 isolate-level taxid `223261`，没有并入种 taxid `134681`，导致文章正文覆盖率只有 15/17。

3. **DPV 名称映射**  
   363 个 DPV 条目中只有 299 个能映射到当前 MSL41 物种；55 个是旧名/异名，需要同义词表或标记为 obsolete。

4. **介体库映射**  
   `virus_vector_merged.json` 有 1,748 条记录，1,323 个物种能映射；425 个名称不在当前物种基表，主要是 WUR 旧名/拼写变体。

5. **文献抽取值噪声**  
   `data.json` 的 `detection_technique` 字段 0 条非空；宿主/介体字段常有“未提及”“葫芦科植物”等中文泛称。候选断言只能作为线索，不能直接入库。

6. **基表含少量非植物病毒**  
   例如 `Severe fever with thrombocytopenia syndrome virus`（SFTSV）出现在基表中。补充前应先做植物病毒白名单/非植物剔除。

7. **家族标签不完整**  
   仍有 628 个物种没有 family；其中一部分是类病毒、卫星或旧分类单元，需要单独处理。

## 5. 补充分层（推荐执行顺序）

### Layer 0 — 确定性修复（1–3 天）

- 修 `virus_host_range.tsv` 列名/生成脚本，统一为 `host_count` + `host_list`。
- 建立 isolate taxid → species taxid 的同义映射；先修 CuLCrV `223261`。
- 统一 segment 标签（A/B/DNA-A/DNA-B/DNA A/DNA B）和 `Collection_Date` 解析（如 `06-J`）。
- 全局检索加入常见名别名（`Pepino mosaic virus` ↔ `Potexvirus pepini`）。
- DPV/介体库的旧名同义词表；非植物病毒白名单过滤。

### Layer 1 — 现有数据 → 候选断言（1–2 周）

已由 `supplement/build_assertions.py` 生成：

| 断言类型 | 候选行数 | 覆盖物种 |
|---|---:|---:|
| 宿主 | 34,828 | 5,036 |
| 介体/传播 | 4,273 | 1,736 |
| 诊断/引物 | 106,364 | 4,791 |
| 抗性基因 | 217 | 78 |
| 防控措施 | 110 | 46 |

下一步是**去重、分级、合并**：
- `sequence_record` / `aggregated_metadata`：可直接入库为“序列相关宿主”。
- `literature` / `DPV review_text`：需要人工/LLM 复核，标为候选。
- `in_silico_design`：保留为“设计引物”，不要标成“已验证 assay”。

### Layer 1b — 已生成的 staging 文件

| 文件 | 内容 |
|---|---|
| `out/supplement/virus_host_range.fixed.tsv` | 修正列名后的宿主表（`species, family, host_count, host_list`），4,729 行；219 行列表被截断，需回源补全 |
| `out/supplement/host_range_schema_report.json` | 列名/截断审计报告 |
| `out/supplement/ncbi_accessions.tsv` | 从 NCBI 补拉的 CuLCrV 缺失登录号（AF256200.4、AF327559.1） |
| `out/supplement/ncbi_accessions.fasta` | 对应序列 |
| `out/supplement/taxid_isolate_map.tsv` | isolate taxid → species taxid 映射（223261→134681；3433856→112229） |
| `out/supplement/seed_culcrv_hosts.tsv` | 从 CuLCrV profile 文章整理的 17 条宿主种子（含 snap bean、*N. benthamiana*、杂草 reservoir） |
| `out/supplement/seed_pepmv_genotypes.tsv` | PepMV 7 个基因型的候选参考（LP/EU/US1/US2/CH2/PES/EAP） |

### Layer 2 — 外部检索（2–4 周）

- **NCBI**：按 taxid 补齐低覆盖物种的全量序列；按 accession 补 CuLCrV 的 2 个缺失登录号。
- **DPV**：把 363 个 MD 的 Host Range / Transmission / Serology 章节解析成结构化字段（当前只存了 raw text）。
- **EPPO**：照片、分布、症状；补 4,784 个无照片物种中的高价值对象。
- **WUR**：介体/传播记录；补 425 个未映射名称。
- **IRAC**：杀虫剂作用机制表（CuLCrV Table S2 的 8 类）。
- **RefPlantNLR / miRBase / PlantRG**：抗性基因与 miRNA。
- **GenBank/文献**：主要病毒组的基因型参考序列。

### Layer 2b — DeepSeek Search / Fetch（已接好客户端）

官方提供两个独立 JSON API（不是模型内置工具）：

| API | Endpoint | 用途 |
|---|---|---|
| Search | `POST https://api.deepseek.com/v1/tools/search` | 按 query 搜索网页，返回 title/url/snippet/summary/date/authority/rerank_score |
| Fetch | `POST https://api.deepseek.com/v1/tools/fetch` | 抓取单页，返回 Markdown 正文 |

关键参数：
- Search：`query`（1–128 字符）、`count`（1–50，默认 10）、`need_content`、`ori_question`、`localization`。
- 搜索语法：`site:`、`-site:`、`-`、`"..."`、`lang:`、`after:`、`before:`。
- 计费：Search/Fetch 各 5 元 / 1,000 次成功请求；无结果/失败不计费。
- 限速：Search 100 QPS、Fetch 25 QPS（账号级）。
- Fetch 受目标站点可用性和访问策略影响；403/404 不应重试。

本模块脚本：

| 脚本 | 作用 |
|---|---|
| `supplement/deepseek_search.py` | 按物种 × 维度生成 query；dry-run 估成本；mock 离线测试；live 调用带缓存/限速/provenance |
| `supplement/extract_assertions.py` | 把 Search 结果按组交给 DeepSeek chat，抽取结构化候选断言（value/quote/source_url/confidence） |

查询模板（按维度）：

| 维度 | 模板 |
|---|---|
| host | `"<common name>" host range site:eppo.int OR site:dpvweb.net OR site:cabidigitallibrary.org lang:en` |
| vector | `"<common name>" vector transmission site:eppo.int OR site:wur.nl OR site:cabidigitallibrary.org lang:en` |
| detection | `"<common name>" detection PCR qPCR LAMP RPA site:pubmed.ncbi.nlm.nih.gov OR site:eppo.int` |
| management | `"<common name>" management resistance cultivar site:eppo.int OR site:cabidigitallibrary.org` |
| genotype | `"<common name>" genotype strain sequence site:ncbi.nlm.nih.gov OR site:pubmed.ncbi.nlm.nih.gov` |

成本估算：

| 范围 | 查询数 | 约成本 |
|---|---:|---:|
| 206 个高价值物种 × 4 维 | 824 Search + 1,648 Fetch（top 2） | ≈ ¥12 |
| 5,177 物种 × 4 维 | 20,708 Search + 41,416 Fetch | ≈ ¥310 |
| 5,177 物种 × 6 维（含 genotype/taxonomy） | 31,062 Search + 62,124 Fetch | ≈ ¥466 |

质量闸门：
- 只信 `authority >= 3` 或 `rerank_score >= 1.5` 的结果，优先 `site:` 限定的 EPPO/DPV/CABI/PubMed/NCBI/ICTV。
- 每条断言必须带 `quote + source_url`；宿主/介体/管理至少两个独立来源才升为 `high`。
- Search/Fetch 只负责“找证据”；`extract_assertions.py` 只产出 candidate；最终合并前必须人工/LLM 复核。
- 只保存 snippet/summary/URL 和内部 fetch 文本，不对外重发全文；遵守目标站点条款。

已测试：
- `--dry-run`：CuLCrV/PepMV 8 条查询，长度控制在 128 字符内。
- `--mock`：Search → TSV → extraction → candidate TSV 全链路通过。
- 真实调用需要 `DEEPSEEK_API_KEY`；当前环境未配置。

### Layer 3 — 专家/LLM  curation（4–8 周）

优先处理：
- 206 个“高序列量但合成层空白”物种中的前 50 个。
- 两个 profile 文章的附表：CuLCrV 宿主/管理表、PepMV 127 种宿主/症状表。
- 10 个主要病毒组（Begomovirus、Potyvirus、Tobamovirus、Cucumovirus、Tospovirus、Closterovirus、Sobemovirus、Potexvirus、Carlavirus、Nepovirus）的基因型/株系表。
- 每个物种的 management/cross-protection/resistance 记录。

### Layer 4 — 产品化（持续）

- 把审计结果接入 Explorer Profile：显示 completeness score + 缺口卡片。
- 生成版本化 profile 数据包（JSON/TSV/Markdown + 图），可引用。
- 每次流水线增量后自动重跑审计，跟踪缺口收敛。

## 6. 口径与限制

- **“无介体记录”不等于缺口**：机械传播、种子传播、未知介体的病毒本来就可能没有介体记录。需要先有传播方式分类，再做缺口判断。
- **“无 DPV”不等于缺口**：DPV 只覆盖 363 个精选病毒；对高价值作物病毒是 KB 缺口，对类病毒/卫星不一定。
- **文献覆盖只代表 6,525 篇 AI 结构化文献**，不是全 PubMed；`n_papers=0` 只说明“当前追踪器没收录”。
- **宿主 metadata 是“被测序分离物的宿主”**，不是文献报道的完整宿主范围；CuLCrV 的 snap bean 缺失就是典型例子。
- **审计基表包含少量非植物病毒/旧分类名**，合并前需要白名单过滤。

## 7. 与两个 profile 文章的关系

- **CuLCrV**：审计显示 62 条序列、18 条完整、8 个 metadata 宿主、0 照片、0 DPV、1/6 结构有覆盖；文章约 24 个宿主，且标题里的 snap bean 不在我们的宿主表中。→ 需要 Layer 2/3 补宿主与图像。
- **PepMV**：1,616 条序列、163 条完整、30 条结构、30 张照片、DPV 有条目；但无 genotype 字段、宿主 10 vs 127、无 assay/management。→ 需要 Layer 3 做基因型与宿主矩阵。

这两篇文章定义了同一产品的两种模式：**数据稀疏物种做汇编/补缺，数据富集物种做计算/断言化**。

---

## 8. 2026-12-11 修复与口径变更

完整证据与数字见 `FIX_REPORT_20261211.md`。本节只记变更与可引用口径。

### 8.1 新增脚本

| 脚本 | 作用 | 输出 |
|---|---|---|
| `supplement/parse_dpv_sections.py` | 解析 DPV 的 Host Range / Transmission 章节 | `out/supplement/dpv_sections/` |
| `supplement/backfill_wur_vectors.py` | 从 merged json 的 `wur` 块回捞从未被提升的介体证据 | `out/supplement/wur_backfill/` |

两者都只产出候选，不写主库、不改 `coverage_matrix.tsv`。

### 8.2 矩阵新增三列（追加在末尾，旧列不动）

| 列 | 含义 |
|---|---|
| `host_source` | 宿主分类来源：`ictv` = VMR MSL41 Host source，`ncbi` = GenBank 记录元数据，`other` = 人工整理/文献/宿主未定 |
| `vector_resolution` | 介体记录分辨率：`species` / `family` / `unspecified` / `none` |
| `core_completeness` | 0-4：全量序列 + 完整基因组 + 宿主 + 结构 |
| `curation_density` | 0-4：DPV + 照片 + 本地文献 + 真实介体分类单元 |

`missing_dims` / `priority_score` 判定式未变，历史数字可比。

### 8.3 对外报数必须改的三处口径

1. **DPV 覆盖率用 300/404，不是 300/421。** 421 个 markdown 里有 17 个是属/科/群级
   描述（Bromovirus group、Potyviridae family 等），不该当物种计入分母。
   见 `summary.dpv_entries`。
2. **介体缺口用 `gap_vector_taxon`（4,328），不用 `has_vector`。** 后者会把空占位算成覆盖。
3. **`gap_literature` 不等于学界没研究。** 它只反映本地 6,525 篇 tracker；
   真实文献存在看 `has_epmc` / `n_epmc`。缺口可修性分层见 `summary.gap_reparability`。

### 8.4 名称解析新增回退层

`resolve_alias()` 顺序：逐字 → 「·」拆分 → 剥分离株/地名后缀。
两道约束：

- **剥后缀的回退目标必须是完整病毒名**，不能是纯缩写。`BYDV-Ker-I` 剥成 `BYDV` 会撞上
  `name_mapping.tsv` 里 `BYDV → Crinivirus flavibetae` 的二义缩写。
- **每次非逐字命中写进 `out/alias_fallback_hits.tsv`**，可逐条核对是否映射到错误物种。

`summary.alias_acronym_conflicts` 报告 84 个缩写撞车（同一缩写被多个物种声明），
只报告不自动修。

### 8.5 已知未修

| 项 | 原因 |
|---|---|
| DPV 剩余 37 个种级未映射 | 旧名/异名（Cacao necrosis virus 等），需同义词表 |
| `full_unmatched_taxids` 297 个 | 确不在基表任何一列，需 NCBI taxid 外查 |
| `not_characterised` 各维恒为 0 | 三源字面 unknown 实测各 0 条，是预留语义而非漏检 |
| `n_unknown_segment` 165,673 条 | 单分体病毒为空属正常，该指标需先按基因组结构分层 |
| 基表 2 个脏名 | `Maize streak virus - [Nigeria]`、`Begomovirus abelsmoschusomanense` |
