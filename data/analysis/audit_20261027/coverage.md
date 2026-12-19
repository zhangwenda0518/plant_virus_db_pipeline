# 20.coverage_audit 补收影响与产物落地审计（2026-10-27）

审计范围：5,177 物种 10 项覆盖重算、DeepSeek v2 补收产物（out/deepseek）落库状态、待消化库存、PIPELINE_V2_REPORT 第六节 4 个上游问题现状、缺口分布与分层抽样方案、分母口径风险。
方法：先读 `20.coverage_audit/audit_coverage.py`（726 行）确认每项指标的输入文件与判定式，再用同一脚本在同一 root 上重算到 `_probe/coverage_rerun/`，逐项与 `20.coverage_audit/out/coverage_summary.json`（基线）比对；facts 侧靠表统计 + 全仓代码检索 + git log 判定；未调用任何 DeepSeek API、未修改任何数据/脚本。

复算命令（本次实际执行）：

```
C:\Python312\python.exe 20.coverage_audit\audit_coverage.py --root . --out _probe\coverage_rerun
```

产物：`_probe/coverage_rerun/coverage_summary.json`（2026-10-27T00:47:54）、`coverage_matrix.tsv`、`gap_priority.tsv`、`audit.log`。
说明：**`20.coverage_audit/out/` 仍是 2026-10-25 15:50 的基线**，本轮没有刷新 `out/`；下文的"当前"值一律指 10-27 重算结果。

---

## 1 结论摘要

1. **本轮补收真实见效的只有 2 项：介体 1,323→1,374（+51）、症状 352→813（+461）**；其余 8 项 0 变动。宿主、照片 0 变动不是"没补到"，而是**补到的数据没有写回审计读取的那张表**。
2. **27 条 new 结构化事实 0 条落库**（结论：未落库）。`apply_supplement.py` 处理的是另一批 CuLCrV/PepMV 种子（host 10 / genotype 7 / seq 2 / taxid 2），且明写"没有写入生产数据"；全仓**没有任何代码读取 `facts_reconciled.tsv`** 去写主表。
3. **待消化库存 82 条断言 / 70 条待人工 / 6 条被拒 / 12 条 tier-A 未证**；`manual_url_queue.tsv` 是空表（0 行）。
4. **4 个上游问题：3 个未修、1 个部分修**（详见 §5）。非植物病毒（Zika、Heartland）仍在 5,177 物种基座内；检索仍按 DIM_PRIORITY 固定顺序而非分层抽样（394 行中 vector 353 行）；结构化门禁仍挡掉 52 条断言；fetch 只有 direct GET 回落，无官方 API。
5. **对外口径风险已经发生**：`out/` 里存的覆盖率比真实值低（介体少 51、症状少 461）；同时 4,688 / 4,084 / 300 / 5,177 四个分母混用，若不标注分母，覆盖率可相差 2–3 个百分点以上。
6. 成本窗口：Search/Fetch 在 2026-11-01 00:00 前免费（今天 10-27），按 5 元/1,000 次计，本轮建议的抽样方案在窗口内 **0 元**、窗口外 **≈21 元**。

---

## 2 覆盖重算对比表

口径全部来自 `20.coverage_audit/audit_coverage.py`；分母统一 **5,177**（`docs/data/species_crosswalk.tsv` 去重后的 `ictv_name`，见 `audit_coverage.py:115-147`，日志 `[base] species=5177`）。

| 维度 | 判定式（代码位置） | 输入文件（mtime） | 基线 10-25 | 当前 10-27 | 差值 | 是否因本轮补收改善 |
|---|---|---|---|---|---|---|
| 参考序列 `has_ref_sequence` | `ref_records>0`（`:143`） | `species_crosswalk.tsv` / `Plant_Virus_Ref.Info.tsv` | 5,168 | 5,168 | 0 | 否（10-26 的 VMR 补收已计入，剩余 9 种为永久无序列） |
| 完整基因组 `has_complete_genome` | `n_complete>0`（`:257`） | `Plant_Virus_Full.Info.tsv`（211,378 行） | 3,443 | 3,443 | 0 | 否 |
| 全量序列 `has_full_sequence`（附） | `n_full>0` | 同上 | 5,169 | 5,169 | 0 | 否 |
| 任意宿主 `has_any_host` | `n_hosts_metadata>0 or n_hosts_curated>0`（`:494-516`） | `docs/data/host_analysis/virus_host_range.tsv`（**2026-06-30**） | 5,024 | 5,024 | 0 | **否——补到的 8,407 条 host 边没写回该表** |
| 介体 `has_vector` | `vectors` 非空（`:334-358`） | `8.plant-insect/virus_vector_merged.json`（**2026-10-26 22:45**） | 1,323 | **1,374** | **+51** | **是**（日志 `[vector] mapped=1374 unmatched=426`） |
| 引物 `has_primer` | `primers_count>0`（`:330`） | `docs/data/primers/primer_reference.tsv` | 4,786 | 4,786 | 0 | 否 |
| 结构 `has_structure` | `structure_proteins>0`（`:383`） | `15.uniprot_plant_virus_structures/.../structures_index_merged.json` | 3,696 | 3,696 | 0 | 否 |
| 照片 `has_photo` | `in_photo_db` 或 `photos_count>0`（`:509-511`） | `docs/data/global_search_index.json`（**2026-10-17，陈旧**） | 393 | 393 | 0 | **否——索引未重建；照片补收只有 54 张 pilot** |
| 症状 `has_symptom` | `in_symptom_db` 或 `symptom_count>0`（`:512`） | `docs/data/symptom_table.json`（**2026-10-26 12:45**） | 352 | **813** | **+461** | **是**（可核对版 516 病毒/749 句） |
| DPV `has_dpv` | `dpv` 非空（`:486`） | `docs/data/dpv*` | 299 | 299 | 0 | 否 |
| AI 结构化文献 `has_literature` | `n_papers>0`（`:502`） | `7.literature_tracker/web/data/data.json`（6,525 篇） | 1,191 | 1,191 | 0 | 否（v2 的 30 条事实未入库） |
| （附）PamirDB `in_pamirdb` | accession→species 映射（`:432-446`） | `12.pamirdb/.../viruses_full.json`（6,942 基因组） | 4,728 | 4,666 | **−62** | 否；10-26 Ref/Full 补收（git `6cce466a`/`a42dc21f`）改变了 accession→species 映射 |

数据源：基线 `20.coverage_audit/out/coverage_summary.json`（`generated_at 2026-10-25T15:50:59`）；当前 `_probe/coverage_rerun/coverage_summary.json`（`generated_at 2026-10-27T00:47:54`）。两文件除上述 3 项外完全一致，说明重算无口径漂移。

### 2.1 缺口重算（当前口径，分母 5,177）

| 缺口列 | 物种数 | 基线对照 |
|---|---|---|
| `gap_seq` | 8 | 8 |
| `gap_host` | 153 | 153 |
| `gap_vector` | **3,803** | 3,854（out/ 旧矩阵） |
| `gap_primer` | 391 | 391 |
| `gap_structure` | 1,481 | 1,481 |
| `gap_photo` | 4,784 | 4,784 |
| `gap_dpv` | 4,878 | 4,878 |
| `gap_literature` | 3,986 | 3,986 |
| `gap_geo` | 633 | 633 |
| `gap_meta` | 1,474 | 1,474 |

`missing_dims` 分布（当前）：0 缺陷 165 种 / 1 项 164 / 2 项 427 / 3 项 828 / 4 项 1,788 / 5 项 1,423 / 6 项 314 / 7 项 37 / 8 项 31。

### 2.2 三项"补了但没算进去"的量化

- **宿主**：`8.plant-insect/vector_host_lit.json`（2026-10-26 22:45）有 9,958 条边，其中 `infects_host` 8,407 条、覆盖 3,527 个病毒名；映射到 5,177 基座后只有 **17 个物种当前无宿主**（其余物种早已有宿主）。即：回写不会明显提高 `has_any_host`（5,024），但会大幅丰富 `Host_List` 内容；且 `virus_host_range.tsv` 存在**列名错位 + Host_List 截断前 10 个**（代码注释 `audit_coverage.py:306-308`，另有 `supplement/fix_host_range_schema.py` 专修此问题），回写前必须先修生成器。
- **症状**：搜索侧曾"补到" 4,441/4,688 种（`21.symptom_harvest/out/sym_merged/stats.json`，4,012 条进表），但 27% 来自搜索摘要、不可逐字核对，**整批撤出并隔离**（`out/verified/report.md`、`quarantine_deepseek.jsonl`），最终只保留 **516 种/749 句可核对证据**（A_pdf 87、A_epmc 3、B_web_high 30、C_web_ctx 306、C_web_page 90）。`symptom_table.json` 从 7,830 行降到 4,324 行、1,403 个病毒名，映射到基座得 813（352 旧 + 461 新）。
- **照片**：`out/verified/report.md` 记录了站点级可行性（PLOS/Frontiers/ScienceDirect CDN 可通，PMC/EuropePMC/APS/Wiley 403），但只落地 54 张 pilot；而审计读的是 2026-10-17 的 `global_search_index.json`，因此 393 未动。

---

## 3 facts 落库状态

### 3.1 对账分布

`20.coverage_audit/out/deepseek/facts_reconciled.tsv`（30 行，2026-10-25 23:04）：

| recon_status | 条数 | 其中 vector | detection |
|---|---|---|---|
| new | **27** | 17 | 10 |
| duplicate | 3 | 3 | 0 |
| conflict | 0 | 0 | 0 |
| 合计 | 30 | 20 | 10 |

涉及 15 个物种；1 个物种在内库无任何证据（`recon_summary.json`: `species_with_no_internal=1`）。

### 3.2 apply_supplement.py 的真实契约（与本批 30 条无关）

`20.coverage_audit/supplement/apply_supplement.py` 文件头声明：

- 输入：`out/supplement/seed_culcrv_hosts.tsv`、`seed_pepmv_genotypes.tsv`、`ncbi_accessions.tsv`、`taxid_isolate_map.tsv`
- 输出：`out/merge_patch/{host_additions,genotype_additions,sequence_additions,taxid_map}.tsv`、`MERGE_INSTRUCTIONS.md`、`patch_summary.json`
- 生成物明写："这些补丁 **没有** 写入生产数据；请先复核，再按顺序合并"

`out/merge_patch/patch_summary.json` 实际数字：`host_additions 10 / genotype_additions 7 / sequence_additions 2 / sequence_already_present 1 / taxid_map 2`——这是 CuLCrV 宿主 + PepMV 基因型的种子批次，**与 DeepSeek 的 27 条事实无关**，且它自己也没有合并进主库。

### 3.3 是否已落库：未落库（0/27）

证据链：

1. **无消费者**：全仓检索 `facts_reconciled` / `facts_structured`，命中仅 4 处——`extract_assertions.py:920`（写 `facts_structured.tsv`）、`reconcile_internal.py:16/37/39`（读 `facts_structured`、写 `facts_reconciled`）。没有任何脚本把 `facts_reconciled.tsv` 写进 `virus_host_range.tsv`、`8.plant-insect/*`、`primers/*` 或 `symptom_table.json`。
2. **主表未被改动**：`docs/data/host_analysis/virus_host_range.tsv` mtime 仍是 **2026-06-30**；`8.plant-insect/virus_vector_merged.json` 虽在 10-26 22:45 更新，但其 stats 来自 VH/WUR 合并（`vh_viruses 667 / vh_relationships 1774 / wur_records 1654`），不含 v2 的 17 条 vector 事实。
3. **git log**：10-25 23:04 之后到 10-26 的 6 个提交（`fd4a8b0d`、`5d804d4d`、`9748ec76`、`ef8e1f7f`、`a42dc21f`、`6cce466a`）主题全是 VMR/Ref/Full 序列补收，无一提及 facts/介体/检测入库。
4. 覆盖重算侧佐证：若 17 条 vector + 10 条 detection 真的入库，`has_vector` 至少应多出若干物种、`has_primer` 应变化；实测引物 4,786 与基线完全一致，介体增量 +51 也可全部由 merged.json 的 VH 合并解释。

**工作量估算**（落库 27 条）：

- 前置修复：`virus_host_range.tsv` 列错位 + Host_List 截断（`fix_host_range_schema.py`，0.5 天；否则宿主类事实无处落）。
- vector 17 条：写回 `8.plant-insect` 关系表 → 重生成 `virus_vector_merged.json`（需 `virus_ictv` 映射与去重）→ 重跑 audit，约 0.3 天。
- detection 10 条：目前检测类事实没有独立主表（审计只数 `primer_reference.tsv`），需先定表结构（或并入 primers 的 `Type` 维度），约 0.5 天。
- 回归 + 报告更新：0.2 天。合计 **≈1.5 人日**；若只做 vector 部分，**≈0.5 人日**。

---

## 4 待办库存（"补收成果还没消化"的部分）

| 文件（`20.coverage_audit/out/deepseek/` 与 `out/assertions/`） | 条数 | 内容 / 被拒原因分布 |
|---|---|---|
| `extracted_assertions.tsv` | **82** | vector 63、detection 19；`review_status`：need_review 70 / auto_ok 12 |
| └ `review_reasons` | — | `no_structured_vector` 43、`species_not_stated` 35、`value_partial` 15、`weak_detection` 5（一条可多因） |
| `needs_review.tsv` | **70** | vector 59、detection 11 |
| `facts_structured.tsv` | **30** | vector 20、detection 10（82−30=52 条未进结构化） |
| `facts_reconciled.tsv` | **30** | new 27 / duplicate 3 / conflict 0 |
| `extracted_rejected.tsv` | **6** | `not_a_diagnostic_assay` 4、`value_not_in_quote` 2 |
| `tier_A_unverified.tsv` | **12** | host 10、detection 2（A 级证据但未逐字核实） |
| `manual_url_queue.tsv` | **0** | 只有表头，空队列 |
| `out/assertions/assertion_summary.json` | 断言池 | host 34,828 行/5,036 种；vector 4,273/1,736；detection 106,364/4,791；resistance 217/78；management 110/46 |
| `out/assertions/assertions_*.tsv` | 行数 | host 34,828、vector 4,273、detection 106,364、resistance 217、management 110（与 summary.json 逐项一致，无口径漂移） |

解读：真正"待消化"的是 **82 条断言 → 30 条事实 → 27 条 new**，其中 70 条被标 need_review 的主要原因不是内容错，而是**没给出结构化拉丁名**（43 条）与**摘要里没直接点名物种**（35 条）——这与 §5 问题 3 同源。

---

## 5 PIPELINE_V2_REPORT 第六节 4 个上游问题现状

报告原文位置：`20.coverage_audit/out/deepseek/PIPELINE_V2_REPORT.md`（第六节"这一轮暴露的 4 个上游问题"）。

### 问题 1：库里有非植物病毒 —— **未修**

- 证据 1：`20.coverage_audit/out/coverage_matrix.tsv` 的 `ictv_name` 集合（5,177）**包含** `Zika virus`、`Heartland virus`（逐名匹配命中）。
- 证据 2：`docs/data/Plant_Virus_Full.Info.tsv`（211,378 行）中 `Zika` 25 行、`Heartland` 3 行、`SFTS` 4 行。
- 证据 3：`audit_coverage.py:115-147` 的物种基座直接取 `species_crosswalk.tsv` 全量，**没有任何植物/虫媒范围过滤**；报告建议的"在 coverage audit 里先清洗一遍"未实现。
- 影响仍在：30 条事实里 12 条（40%）是 Zika/SFTSV/Heartland 的动物病毒检测法（报告第四节亦承认）。

### 问题 2：缺口维度被 priority 压偏 —— **未修**

- 代码仍在：`supplement/deepseek_search.py:434` `DIM_PRIORITY = ["vector","host","detection","management","genotype","taxonomy"]`，`:481-483` `dims_here = [d for d in DIM_PRIORITY if d in wanted]` 再 `[: args.max_dims]` 截断——这是**优先级截断**，不是分层抽样。
- 实测偏斜：`run_gap300.log` `[jobs] species=300 dimensions=3 searches=443`；`search_results.tsv` 394 行的维度分布 **vector 353 / detection 40 / host 1**；`run_summary.json` `dim_jobs` vector 283 / detection 17 / host 9（309 jobs，0.8 门禁轮）。
- 结论：`--max-dims` 只提供"每物种限几维"，没有按缺口类型配额抽样的能力。

### 问题 3：结构化门禁会丢断言 —— **未修**

- 代码仍在：`supplement/extract_assertions.py:745-750`——`host` 无 `taxon` 置 `struct_check=missing_taxon`，`vector` 无 `vector_taxon` 置 `missing_vector`；`:868-871` 把这些写入 `review_reasons`（`no_structured_taxon` / `no_structured_vector`），`facts_structured` 仍只收结构化完整的。
- 实测：82 条断言中 `struct_check=missing_vector` **43 条**，`pass` 39 条；`facts_structured` 30 条（82−30=52 条未进对账，与报告"52 条因没给出光秃学名"一致）。
- 报告建议的"结构化为空也放行、只打 need_review"未落地。

### 问题 4：抓取成功率偏低 —— **部分修**

- 已具备回落机制：`deepseek_search.py:409-410` `--direct-fallback`；`:619-630` DeepSeek Fetch 失败后 `direct_fetch(url)`，正文 >200 字才收，并写 `known_failures` 跳过表（`:347-370`、`:602-605`）。
- 实测效果（`search_results.tsv` 394 行）：`fetch_status` 空 164（**根本没尝试取正文**）、cached 92、`ok_direct` 43、`ok` 7、失败/跳过 27；`fetch_engine`：cache 92、pdf 25、direct 18、deepseek 7、none 27。
- 即：真正拿到正文的约 142 行（cached 92 + ok 43 + ok 7），**295 行仍靠 snippet/summary**（报告结论未变）。`fetch_top` 只取前 2 条结果，是"没尝试"的主因之一；报告建议的 EPPO/CABI 官方 API **未接**。

| 问题 | 结论 | 关键证据 |
|---|---|---|
| 1 非植物病毒 | 未修 | `coverage_matrix.tsv` 含 Zika/Heartland；`audit_coverage.py:115-147` 无过滤 |
| 2 维度偏斜 | 未修 | `deepseek_search.py:434,481-483`；394 行中 vector 353 |
| 3 结构化门禁 | 未修 | `extract_assertions.py:745-750,868-871`；missing_vector 43/82 |
| 4 抓取回落 | 部分修 | `deepseek_search.py:409-410,619-630`；ok_direct 43，仍 295 行无正文 |

---

## 6 缺口分布与分层抽样方案

### 6.1 缺口分布（当前，分母 5,177）

| dimension（对应 gap 列） | 缺口物种数 | 说明 |
|---|---|---|
| host（`gap_host`） | **153** | 既无 GenBank 宿主也无 curated 宿主 |
| detection（`gap_primer`） | **391** | 无任何引物/检测记录 |
| management（`gap_literature` 近似） | **3,986** | 无 AI 结构化文献；管理类事实只能从文献抽 |
| vector（`gap_vector`） | 3,803 | 最大缺口，但本轮已回收 +51 |
| structure（`gap_structure`） | 1,481 | |
| photo（`gap_photo`） | 4,784 | 受索引陈旧与站点反爬双重制约 |
| dpv（`gap_dpv`） | 4,878 | |

`gap_priority.tsv` 只有 **top 300**（`audit_coverage.py` 写盘时截断，日志 `[write] gap_priority.tsv (top 300)`），其内部缺口构成：photo 287、dpv 296、vector 225、literature 191、structure 128、meta 72、geo 28、primer 22、host 5。
→ **host 层只有 5 个物种进入 top300**，这正是"想补 host 必须分层"的直接证据：按 priority 排序时 host 永远进不了队列。

### 6.2 分层抽样方案（host / detection / management）

分层规则：按维度分层，层内按 `priority_score` 四分位系统抽样（种子固定 20261027，可复现）；每层每物种 3 个别名（ICTV 双名 + NCBI 俗名 + 缩写），`--count 10 --fetch-top 2`。

| 层 | 层内物种数 | 抽样 n | 检索次数 | Fetch 上限 | 备注 |
|---|---|---|---|---|---|
| host（全量，不抽样） | 153 | 153 | 459 | 918 | 层小、缺口最干净，性价比最高 |
| detection | 391 | 120（四分位各 30） | 360 | 720 | 优先 `priority_score` 高且 `n_papers>0` |
| management | 3,986 | 200（按 family 5 组×40） | 600 | 1,200 | 用 `gap_literature` 且已有 AI 文献的物种做对照分层 |
| 合计 | — | 473 | **1,419** | ≤2,838 | 总调用 **≤4,257** |

成本（5 元/1,000 次，来源 `deepseek_search.py` `PRICE_PER_1K`、`run_summary.json` `cost_estimate_rmb` 公式 `(search+fetch)*PRICE_PER_1K/1000`）：

- **免费窗口内（< 2026-11-01 00:00，今天 2026-10-27）：0 元**，`billable_requests=0`。
- 窗口外：4,257 × 5 / 1000 ≈ **21.3 元**（上限值；实际 fetch 常低于上限，估 12–18 元）。
- 若只做 host+detection 两层：1,632 次调用 → 免费期 0 元 / 窗口外 ≈8.2 元。

预期产出（按本轮实测产率校准：443 检索 → 394 行 → 82 断言 → 30 事实，即 1 检索 ≈0.068 条事实）：1,419 检索 ≈ **95 条事实**（向量层本轮产率更高，host/detection 层可能偏低，给出区间 60–110 条）。

---

## 7 分母口径风险（直接影响对外"覆盖率"）

| 分母 | 数值 | 定义与来源 | 适用 | 风险 |
|---|---|---|---|---|
| 物种基座 | **5,177** | `docs/data/species_crosswalk.tsv` 去重 `ictv_name`；`audit_coverage.py:115-147` | 本报告所有覆盖率的分母 | 含非植物病毒（Zika/Heartland），作为"植物病毒库"对外口径偏大 |
| 症状待补名单 | **4,688** | `21.symptom_harvest/finalize.py:276`（name_mapping 换俗名并清洗地名/分离物后）；`README.md:70,105`（`build_batch.py` → `batch/all_uncovered.json`） | 只用于症状补收的任务量 | **是"缺口集合"不是总体**：用它当分母会把症状覆盖率从 15.7% 抬到 17.3% |
| 介体/宿主可挖目标 | **4,084** | `8.plant-insect/supplement/README_supplement.md:37-38`：`universe_project.tsv`（5,423 种）再剔除类病毒、卫星等；`progress.py:17 TOTAL=4084` | 仅 `8.plant-insect` 补收批次 | 与 5,177 不同源、不同过滤，两者覆盖率不可互比 |
| 补收全集 | 5,423/5,424 行 | `8.plant-insect/supplement/universe_project.tsv`（5,424 行含表头）；生成脚本 `build_universe_project.py:205-210` | 中间产物 | 常被误引为"库物种数" |
| gap 榜单 | **300** | `gap_priority.tsv` 写盘截断（audit 日志 `(top 300)`） | 只用于挑 top 物种 | 不是"缺口总量"；缺口总量见 §6.1（host 153、vector 3,803…） |
| 断言/事实 | 82 / 30 / 70 | `extracted_assertions` / `facts_structured` / `needs_review` | 补收质量口径 | "82 条断言"≠"82 条可用事实"，对外应报 27 条 new |

同一批数据在不同分母下的覆盖率（示例）：

| 指标 | 5,177 分母 | 4,688 分母 | 说明 |
|---|---|---|---|
| 症状 | 813 → **15.7%** | 813 → 17.3%；可核对口径 516 → **11.0%** | 报告对外宜用 516/4,688 并注明"可核对证据" |
| 照片 | 393 → **7.6%** | 393 → 8.4% | |
| 介体 | 1,374 → **26.5%** | — | 4,084 分母下不可直接换算（该集合已剔除类病毒/卫星） |
| 任意宿主 | 5,024 → **97.1%** | 4,688 会算出 >100% | 反证 4,688 不能当总体分母 |

另有一处**时间口径**风险：`20.coverage_audit/out/` 仍是 10-25 15:50 的基线（介体 1,323、症状 352），而网页/报告若引用 out/ 就会比真实值低 51 和 461。已存在"同一指标两个数"的状态，必须刷新 out/ 或停用旧数字。

---

## 8 建议（按优先级）

1. **刷新 `20.coverage_audit/out/`**（10 分钟）：现在 out/ 与真实值差 51（介体）和 461（症状），是最容易造成对外口径错误的点。重算命令与本次一致，只需把 `--out` 指回 `20.coverage_audit/out`。
2. **给 27 条 facts 写最小 applier**（≈0.5 人日）：先做 vector 17 条（写回 `8.plant-insect` 关系表 → 重生成 merged.json → 重跑 audit），detection 10 条等 primers 表结构定了再做。当前"补收→对账→无人接"是整条链路最大的断点。
3. **立刻用免费窗口跑分层抽样**（今天到 11-01，成本 0）：host 153 全量 + detection 120 + management 200 = 1,419 次检索，预计 60–110 条事实；先补 `deepseek_search.py` 一个 `--stratify` 参数（按维度配额，替代 `DIM_PRIORITY` 截断）。
4. **修 `virus_host_range.tsv` 列错位 + Host_List 截断**，再把 8,407 条 host 边回写；否则宿主补收永远进不了 `has_any_host`（虽然当前只有 17 个物种能提升覆盖率，但 Host_List 完整性是产品质量问题）。
5. **重建 `global_search_index.json`**（10-17 陈旧）并把 54 张 pilot 照片并入，否则照片补收对覆盖率永远是 0。
6. **清洗非植物病毒基座**（Zika/Heartland/SFTSV）：先加 `host_domain`/`vector_domain` 字段并在审计里输出"植物/虫媒"口径，再决定是否从 5,177 中剔除。这一条不修，30 条事实里 40% 的动物病毒检测法会继续稀释补收产出。
7. **统一分母声明**：所有对外覆盖率固定写明分母（建议主口径 5,177，另附"植物/虫媒口径"），并在报告里显式区分 4,688（症状任务量）、4,084（介体补收目标）、300（gap 榜单）——这三个数都已在不同文档里被当过分母。

---

附：本次审计可复现的最小命令集

```
C:\Python312\python.exe 20.coverage_audit\audit_coverage.py --root . --out _probe\coverage_rerun
# facts/库存：csv 统计 20.coverage_audit\out\deepseek\*.tsv
# 上游问题：读 20.coverage_audit\supplement\{deepseek_search,extract_assertions}.py 对应行号
```
