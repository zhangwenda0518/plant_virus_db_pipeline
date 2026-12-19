# 覆盖审计口径修正报告（2026-11-18）

本报告对应子任务 A1：修正 `/coverage/` 缺口统计口径并重生成站点数据。
冻结快照 `20.coverage_audit/out/audit_20261118/` 未做任何修改，仅作对照基线。

## 1. 结论

三处口径问题已拆分为新列，旧列全部保留原义：

| 维度 | 旧口径问题 | 新口径 |
|---|---|---|
| 介体 | `has_vector=1` 只表示「病毒-介体合并库里有该物种条目」，空占位条目也算有介体，导致缺口被低估 | `vector_status` 三态：`vector_taxon`（vectors 或 relationships 非空）/ `placeholder`（有条目但两者都空）/ `absent`（不在合并库）；`has_vector_taxon` 只认第一种 |
| 结构 | 类病毒（Pospiviroidae/Avsunviroidae）与卫星病毒（Tolecusatellitidae/Alphasatellitidae）没有蛋白结构可比，却被计入结构缺口 | `structure_applicable=0` 的 454 个物种不再计入 `gap_structure_applicable` |
| 症状 | `has_symptom` 只看 `docs/data/symptom_table.json` 的策展条目或 crosswalk 标记 | 新增 `symptom_candidate`（A2 质检通过的主候选）与 `symptom_candidate_needs_review`（待复核候选）；主候选要求 `evidence_ok=true`，待复核单独计数，两者不合并 |

## 2. 修改文件与新增列

### 2.1 `20.coverage_audit/audit_coverage.py`

- 介体映射顺序扩展为：`ictv_name` → `canonical_name` → `taxid` → `matched_names`。
- 合并库同一物种对应多条记录时改为聚合（旧实现是后写覆盖，空记录会把带介体的记录冲掉）；`n_vector_rel` / `n_vector_hosts` 由「最后一条」改为「各条目最大值」。
- 新增 `matched_names` 回退后多映射 1 个物种（1,919 → 1,920），未匹配条目 1,806 → 1,792。
- 症状候选映射：优先读 A2 质检后的 `docs/data/symptom_supplement.json`（1,125 行，全部映射成功），再读 `docs/data/symptom_supplement_needs_review.json`（2,341 行，全部映射成功）；`ictv` 失配时回退 `virus` 名。原始 `21.symptom_harvest` patch 只在主候选文件缺失时作为 fallback。
- 两份文件映射后有 1 个物种重叠（`Betasatellite ludwigiasecundi`，主候选走俗名、待复核走 ICTV 名），该物种同时带主候选与待复核标记。
- 所有输出（`coverage_matrix.tsv`、`coverage_summary.json`、`gap_priority.tsv`、`unmatched_sources.tsv`、`audit.log`）改为「同目录临时文件 + `os.replace`」原子写入。

新增矩阵列（追加在末尾，共 10 列，59 → 69 列）：

| 列 | 类型 | 定义 |
|---|---|---|
| `vector_status` | 文本 | `vector_taxon` / `placeholder` / `absent` |
| `has_vector_taxon` | 0/1 | `vector_status=vector_taxon` |
| `gap_vector_taxon` | 0/1 | 没有真实介体分类单元（`placeholder` 或 `absent`） |
| `structure_applicable` | 0/1 | 上述四个科记 0，其余记 1；`family` 为空时回退 DPV 条目的 family |
| `gap_structure_applicable` | 0/1 | `gap_structure=1` 且 `structure_applicable=1` |
| `symptom_candidate` | 0/1 | A2 主候选文件 `docs/data/symptom_supplement.json` 中至少一条 high/medium、`symptoms` 非空、`evidence_ok=true` |
| `symptom_candidate_confidence` | 文本 | 主候选记录的最高置信度（high/medium），空=无主候选 |
| `symptom_candidate_n` | 整数 | 主候选记录 `n_sentences` 之和（有 evidence 数组时按数组长度） |
| `symptom_candidate_needs_review` | 0/1 | A2 待复核文件 `docs/data/symptom_supplement_needs_review.json` 中该物种有 medium、`evidence_ok=false` 的候选 |
| `symptom_candidate_needs_review_n` | 整数 | 待复核候选记录 `n_sentences` 之和 |

`coverage_summary.json` 新增：

- `semantics`：旧列/新列定义、读法、作用范围（新列不参与 `missing_dims` / `priority_score`）。
- `gap_counts_v2`：`gap_vector_taxon`、`gap_structure_applicable`、`gap_symptom_candidate`、`no_symptom_candidate`。
- `vector_status_counts`、`structure_applicable_species`、`symptom_candidate_counts`（主候选/待复核计数、句子数、数据来源）。

### 2.2 `scripts/build_insight_pages.py`

- `COVERAGE_FIELDS` / `INT_FIELDS` 加入 8 个新列；输入 TSV 缺列时按 0/空填充，旧 TSV 仍可构建。
- 生成 `docs/data/coverage_summary.json` 时保留原有全部键，新增 `semantics`、`gap_counts_v2`、`vector_status_counts`、`coverage_definition_v2`。
- 旧 TSV 兼容路径不会伪造新口径计数：`gap_counts_v2` 会带 `legacy_tsv: true` 和说明，`vector_status_counts` 记为 `unknown`。
- 未改动前端 HTML/JS；`docs/coverage/app.js` 只读旧字段，新字段被忽略，不影响现有页面渲染。

## 3. 旧/新口径计数对比（5,098 物种）

对照基线为冻结快照 `out/audit_20261118/`；「旧 live」为修改前 `docs/data` 正在使用的 2026-10-27 输出。

### 3.1 介体

| 指标 | 旧 live（10-27） | 冻结快照（11-18） | 本次 canonical | 说明 |
|---|---:|---:|---:|---|
| `has_vector` | 1,383 | 1,919 | 1,920 | 原义：合并库有条目（含占位）。旧 live 偏低是合并库 10-31 更新所致；+1 来自 `matched_names` |
| `gap_vector` | 3,715 | 3,179 | 3,178 | = `vector_status=absent` |
| `vector_status=vector_taxon` | — | — | 744 | 真有介体分类单元 |
| `vector_status=placeholder` | — | — | 1,176 | 有条目但 vectors/relationships 都空 |
| `vector_status=absent` | — | — | 3,178 | 不在合并库 |
| `has_vector_taxon` | — | — | 744 | |
| `gap_vector_taxon` | — | — | **4,354** | 修正后的介体缺口（旧 `gap_vector` 口径低估 1,176） |

### 3.2 结构

| 指标 | 冻结快照 | 本次 canonical | 说明 |
|---|---:|---:|---|
| `gap_structure` | 1,436 | 1,436 | 原义不变 |
| `structure_applicable=1` | — | 4,644 | |
| `structure_applicable=0` | — | 454 | Pospiviroidae 47 + Avsunviroidae 5 + Tolecusatellitidae 227 + Alphasatellitidae 175 |
| `gap_structure_applicable` | — | **1,161** | 从 1,436 中剔除 275 个不适用物种的结构缺口 |

### 3.3 症状

| 指标 | 旧 live（10-27） | 冻结快照（11-18） | 本次 canonical | 说明 |
|---|---:|---:|---:|---|
| `has_symptom` | 813 | 892 | 892 | 原义：策展表/crosswalk |
| `symptom_candidate`（A2 主候选） | — | — | **1,125** | high 1,124 / medium 1；`evidence_ok` 全为 true |
| `symptom_candidate_n` 合计 | — | — | 7,946 句 | |
| `symptom_candidate_needs_review` | — | — | **2,341** | 全部 medium、`evidence_ok=false` |
| `symptom_candidate_needs_review_n` 合计 | — | — | 16,720 句 | |
| `gap_symptom_candidate` | — | — | **1,125** | `has_symptom=0` 且主候选=1：有质检通过的候选、但还没有策展文案；植物口径 1,105 |
| `no_symptom_candidate` | — | — | 1,633 | 主候选与待复核候选都没有；植物口径 1,591（其中 892 另有策展症状，741 真的什么都没有） |

主候选 1,125 与待复核 2,341 基本互斥，仅 1 个物种重叠（`Betasatellite ludwigiasecundi` 同时命中两份文件），并集 3,465；
`no_symptom_candidate` 1,633 = 5,098 − 3,465。
`has_symptom` 与主候选 2×2：两者都有 0；仅主候选 1,125（= `gap_symptom_candidate`）；仅策展 892；都没有 3,081。
`gap_symptom_candidate` 是「可用 A2 主候选补策展文案」的优先队列；`no_symptom_candidate` 是「主候选和待复核都没有」的无数据集合。
892 个策展物种全部没有主候选，因此不能把 892、1,125、2,341 相加当作总覆盖；三套来源应分列展示。

### 3.4 产物规模

- `20.coverage_audit/out/coverage_matrix.tsv`：5,098 行 × 69 列。
- `docs/data/coverage_matrix.json`：5,098 行；`COVERAGE_FIELDS` 本次未扩展，仍含前 8 个新字段，新增的 2 个 `symptom_candidate_needs_review*` 列只出现在 canonical TSV（按本轮范围未改 `build_insight_pages.py`）。
- `docs/data/coverage_summary.json`：原有键全部保留，`matrix_rows=5098`、`has_vector=1920`、`gap_counts_v2.gap_vector_taxon=4354`、`gap_counts_v2.gap_structure_applicable=1161`、`gap_counts_v2.gap_symptom_candidate=1125`、`gap_counts_v2.no_symptom_candidate=1633`。
- `docs/data/evidence.json`：131 条证据记录，可由 `JSON.parse` 正常解析。

## 4. 复现命令

```bash
# 0) 备份（本次已生成，重复执行会覆盖同名 .bak_20261118）
#    20.coverage_audit/out/{coverage_matrix.tsv,coverage_summary.json,gap_priority.tsv,unmatched_sources.tsv,audit.log}
#    docs/data/{coverage_matrix.json,coverage_summary.json,evidence.json}

# 1) 重跑审计（canonical 输出目录）
python -I 20.coverage_audit/audit_coverage.py --out 20.coverage_audit/out

# 2) 重建前端 JSON
python -I scripts/build_insight_pages.py

# 3) 校验
python -I -c "import json;r=json.load(open('docs/data/coverage_matrix.json',encoding='utf-8'));print(len(r), r[0]['vector_status'], r[0]['symptom_candidate'])"
python -I -c "import json;s=json.load(open('docs/data/coverage_summary.json',encoding='utf-8'));print(s['gap_counts'], s['gap_counts_v2'])"
```

Windows 控制台先设 `PYTHONIOENCODING=utf-8`。本次未 commit、未 push、未部署。

## 5. 验证记录

- 矩阵 5,098 行；`has_vector` 与 `vector_status` 交叉校验无矛盾：
  `has_vector=0` 全部是 `absent`（3,178），`has_vector=1` 只出现在 `placeholder`（1,176）与 `vector_taxon`（744）。
- `gap_vector`（3,178）= `absent` 数量；`gap_vector_taxon`（4,354）= `placeholder + absent`。
- `gap_structure`（1,436）− 不适用物种中的结构缺口（275）= `gap_structure_applicable`（1,161）。
- 症状分层校验：主候选 1,125（high 1,124 / medium 1，`evidence_ok` 全 true）、待复核 2,341（全 medium、`evidence_ok=false`）；
  两份文件映射后仅 1 个物种重叠，并集 3,465。
- 症状 2×2 交叉表：`gap_symptom_candidate`（1,125）= 仅主候选单元格（`has_symptom=0 & symptom_candidate=1`）；
  `no_symptom_candidate`（1,633）= 主候选与待复核都为 0（其中 892 有策展症状、741 完全没有）。
- 四个不适用科计数 47/5/227/175，全部来自 `family` 字段，无空 family 命中。
- 旧 TSV 兼容性：用修改前备份的 `coverage_matrix.tsv` 跑 `build_coverage()`，5,098 行正常构建，新列为 0/空，`gap_counts_v2` 标记 `legacy_tsv=true`。
- `docs/data/symptom_table.json`、`out/audit_20261118/`、`out/deepseek/` 的 mtime 与内容均未变化。

## 6. 已知限制

1. **`matched_names` 回退**：只在 `ictv_name` / `canonical_name` / `taxid` 都失配时启用，仍可能因同名异物误配；本次因此多匹配 1 个物种，影响面很小，但新增物种的介体证据需人工抽检。
2. **placeholder 定义偏保守**：判据严格按 `vectors` 或 `relationships` 是否非空。合并库中有 479 条（映射到 263 个物种）只有 `vector_categories`（如 aphid/whitefly）而无具名介体，本口径仍记为 `placeholder`；若后续把「类目」也算覆盖，需要另立列。
3. **结构适用性只按 family**：12 个名称含 viroid、60 个名称含 satellite 的物种 family 为空，当前仍记为 `structure_applicable=1`，会略微高估结构缺口。建议后续用 VMR 分类补齐 family。
4. **症状候选分两层**：主候选已过 A2 质检（`evidence_ok=true`），但仍是抓取候选而非人工复核；`symptom_candidate_n` 是 `n_sentences` 句子数，不等于症状条数。待复核 2,341 条全部 `evidence_ok=false`，不得与主候选合并对外计数；其中 1 个物种同时命中两份文件。
5. **优先级未重算**：新列不参与 `missing_dims` / `priority_score`，`gap_priority.tsv` 的排序与旧版可比，但也意味着旧排序仍按旧口径惩罚类病毒的结构缺口。
6. **旧 TSV 回退值是边界**：若用缺少新列的 TSV 构建页面，`gap_counts_v2` 只是旧列推导的下界/上界（`legacy_tsv=true`），不能当正式数字使用。
7. **未部署**：`docs/data/*.json` 只更新到工作区，线上 `/coverage/` 仍是旧数据，需另行确认发布。
