# /coverage/ 缺口诊断与补充方案（2026-11-18）

## 0. 一句话结论

页面上那 4,000 多条“缺失”不是同一种东西：**症状、照片、介体是真缺口且有现成数据可补；DPV 和“完整基因组”基本不可补，应该改口径；文献缺口主要是“没被 tracker 收录”，不是“没有论文”。** 优先顺序：症状 > 照片 > 介体 > 地理/结构；DPV 不再作为全员指标。

本次核查做了三件事：

1. 拉取线上 `/coverage/` 与 `/api/v1/coverage/matrix`，确认线上快照仍是 **2026-10-27** 的审计结果。
2. 用当前仓库数据重跑 `audit_coverage.py`（2026-11-18），得到新矩阵。
3. 把现有可补数据源（症状 harvest、照片候选池、介体合并库、DPV 正文）压成可执行队列，输出在 `src/tools/coverage_audit/out/audit_20261118/gap_fill/`。

---

## 1. 线上快照 vs 当前数据

线上页面数据来自 `data/site/coverage_matrix.json`（文件时间 2026-10-29，生成时间 2026-10-27）。仓库里的序列/介体/症状数据在此之后有更新，所以页面数字已经落后。

重跑后（全库 5,098；植物口径 4,966）：

| 指标 | 线上（10-27） | 当前（11-18） | 变化 |
|---|---:|---:|---:|
| has_vector | 1,383 | 1,919 | **+536** |
| has_symptom | 813 | 892 | +79 |
| has_photo | 554 | 554 | 0 |
| has_structure | 3,662 | 3,662 | 0 |
| has_dpv | 299 | 300 | +1 |
| has_literature | 1,191 | 1,193 | +2 |
| gap_vector | 3,715 | 3,179 | -536 |
| gap_literature | 3,907 | 3,905 | -2 |
| gap_geo | 614 | 613 | -1 |

**结论：第一步不是去外部找数据，而是把当前审计重新生成并部署 `/coverage/`。** 仅介体一项就会少 536 个“缺失”。

复现：

```bash
python src/tools/coverage_audit/audit_coverage.py
python scripts/build_insight_pages.py
# 再按现有发布流程部署 src/web/site/
```

本次把新审计单独放在 `src/tools/coverage_audit/out/audit_20261118/`，没有覆盖旧的 `out/` 基线。

---

## 2. 十个维度逐项判定

以植物口径 4,966 个物种为准（全库 5,098）：

| 维度 | 页面缺口 | 真实情况 | 可补性 | 主要来源 | 预期 |
|---|---:|---|---|---|---|
| 序列 | 8 | 多是分类名/旧名/类病毒问题 | 低 | 别名表 | +0–8 |
| 完整基因组 | 1,628 无 complete | 1,520 个只有 1–10 条序列；抽测 11 个高序列量物种，NCBI 也没有 complete | **基本不可补** | — | +0 |
| 宿主 | 119（植物口径 **0**） | 缺的全是非植物/未知口径物种 | 无需补 | — | 0 |
| 介体 | 3,088（页面 3,715） | 731 有真实介体；1,147 是“进了介体库但 vectors/relationships 为空”的占位；3,088 完全不在库；修正后缺口 4,235 | 中高 | EPPO / WUR / 文献 | +300–400 |
| 引物 | 276 | 已有 103,642 对；剩余可设计 | 中 | primer3 | +200–276（设计引物，非验证 assay） |
| 结构 | 1,373 | 52 类病毒 + 386 卫星 = **438 按定义无结构**；真实缺口 1,111 | 中 | AF3/AlphaFold | 高价值 54 个优先 |
| 照片 | 4,420 | **4,420 个物种已有候选页面，共 26,496 条 URL；4,077 个有权威站点 URL** | **高** | 已检索照片池 | +1,000–2,000 |
| 症状 | 4,090 | **已 harvest 出 3,508 个缺口候选；质检后主队列 1,125（high 1,124 / medium 1），待复核 2,341 medium** | **最高** | 已有 DeepSeek harvest | 主队列合库后 ~1,980；复核队列通过后 ~4,251 |
| DPV | 4,672 | 全世界 DPV 只有 363 条，已映射 300 条 | **不可全员覆盖** | DPV | 最多 +21 |
| 文献 | 3,779 | 6,525 篇是 tracker 收录量；全量核查后 **1,515/3,905（38.8%）缺口物种 Europe PMC 有命中**，2,390 真 0 命中 | 口径问题 | Europe PMC | 新增 `n_epmc` 字段，而不是硬补 3,779 |
| 地理 | 538 | DPV 可补 11；EPPO 分布页可补更多 | 中 | EPPO / DPV | +200–300 |
| 元数据 | 1,340 | 序列记录缺 host/geo/date，不是物种内容缺口 | 低 | GenBank/BioSample | 不优先 |

### 2.1 介体：页面把“占位”算成了“有”

`audit_coverage.py:512` 只要病毒名能映射，就写入 `vectors[sp]`；`audit_coverage.py:690` 用 `not ve` 判缺口。结果是：**1,147 个植物口径物种在合并库里只有 LIT 宿主边、没有任何 vector，却被算成“有介体”。**

真实拆分（植物口径，canonical 2026-11-18）：

- 有真实介体：**731**
- 占位（库里有条目、无 vector）：**1,147**
  - 类病毒：36 → 标 `not_applicable_viroid`
  - 卫星：11 → 标 `not_applicable_satellite_helper_dependent`
  - 真菌/植物相关科：56 → 先复核传播方式
  - 其余：**1,043** → 需要 EPPO/WUR/文献检索
  - 新增映射：1（`matched_names` 回退）
- 完全不在库：**3,088**

**真实介体缺口 = 1,147 + 3,088 = 4,235，不是页面上的 3,088。**

### 2.2 DPV：4,672 个“缺”是伪缺口

DPV 是精选数据库，全库只有 363 条，当前映射 300 条。把 DPV 当作 5,098 个物种的覆盖指标，永远会有 4,700+ 个“缺失”。建议：

- 保留 `has_dpv` 作为“精选词条”指标；
- 新增 `has_eppo_datasheet`，用 EPPO 数据页做覆盖面更广的替代指标；
- 页面上把 DPV 列改为“DPV（精选）”，不再计入全员缺口总数。

### 2.3 结构：438 个按定义不可能有

- 类病毒（Pospiviroidae / Avsunviroidae）52 个：没有蛋白结构；
- 卫星（Tolecusatellitidae / Alphasatellitidae）386 个：多数依赖辅助病毒，没有独立结构条目。

真实可补结构缺口约 **1,111**，其中高价值物种（`n_full>=50` 且缺 ≥3 维）**54 个**。全库口径为 454 个不适用、1,161 个可补缺口。

### 2.4 症状：数据已经 harvest 出来，但没进库

`src/knowledge/symptom_harvest` 全量跑完：4,688 个病毒里 **4,441 个拿到症状句**，产出 4,688 行 `symptom_table_patch.json`（confidence: high 1,487 / medium 2,649 / low 305）。但当前 `data/site/symptom_table.json` 只有 4,390 行、1,511 个病毒名，审计只认到 892 个物种。

缺口物种经 A2 质检后分成三层：

| 层 | 缺口物种数（全库 / 植物） | 说明 |
|---|---:|---|
| 主队列 high | 1,124 / 1,104 | 病毒名 keyphrase 必须出现在 quote、source_title 或 URL slug；`evidence_ok=true` |
| 主队列 medium | 1 / 1 | 极少数 keyphrase 命中但被标 medium |
| 待复核 medium | 2,341 / 2,271 | 只有名称实词命中，`evidence_ok=false`，放在 `symptom_supplement_needs_review.json`，不进主补丁 |
| low | 268 | 不建议入队 |

主队列 `data/site/symptom_supplement.json` 共 1,125 行，全部带 `source_url`，1,122 行有 `source_title`；A2 的 dry-run 显示合库会新增 1,111 行（14 个 `(virus, ictv)` 已存在）。high 层独立抽检 25 条，keyphrase 命中 23/25（92%），A2 自报 96.4%。**这是投入产出比最高的一项：不花钱、不联网，只需要把已生成的证据按层级合入。**

### 2.5 照片：不是找不到，是没跑完

`src/knowledge/symptom_harvest/batch/photo_urls.json` 已有：

- 4,560 个物种、27,334 条候选页面 URL；
- 其中 4,420 个是当前无照片的物种；
- 4,077 个至少有一条权威站点 URL（APS、ScienceDirect、PMC、Springer、Wiley、Frontiers、MDPI、EPPO 等）。

实测（A3，2026-11-18，Top 100）：98 个物种、365 次页面请求，只有 **6 个物种 / 9 张图**通过图注+质量闸门；页面命中率 **1.4%**，物种命中率 **6.1%**。失败原因：robots 87、caption_reject 68、HTTP 403 68、no_figures 46、timeout 17。主要出版社（Wiley/Elsevier/Springer）大量 403 或 robots 限制，候选 URL 很多是摘要页/PDF/书目页，图注同时点名病毒和症状的比例很低。

因此不再按“Top 500 线性放大”估算。A10 已实测新通道（Europe PMC OA + Wikimedia，Top 148）：**9 个物种 / 11 条记录 / 8 个唯一文件，全部 CC BY 4.0**；Wikimedia 对这批长尾物种 0 命中，Europe PMC OA 是唯一稳定通道。结论：照片总覆盖从 546 → 约 561，照片缺口不可能靠现有公开图补到 5,000；不要放宽图注/质量闸门。

### 2.6 口径修正点（代码位置）

- `src/tools/coverage_audit/audit_coverage.py:512`：只要物种名能映射就写 `vectors[sp]`，不检查 `vectors/relationships` 是否为空。
- `src/tools/coverage_audit/audit_coverage.py:690`：`gap_vector = 1 if not ve else 0`，把占位条目算成“有介体”。
- `src/tools/coverage_audit/audit_coverage.py:686`：`has_symptom` 只看 `in_symptom_db` / `symptom_count`，没有读入 `src/knowledge/symptom_harvest` 的 high/medium 候选。
- `src/tools/coverage_audit/audit_coverage.py:692`：`gap_structure` 没有排除类病毒/卫星。
- `src/tools/coverage_audit/audit_coverage.py:694`：`gap_dpv` 把 363 条 DPV 当成全员指标。
- `scripts/build_insight_pages.py:52-57`：前端维度定义与上面一一对应，改口径时要同步。

### 2.7 文献：是 tracker 覆盖问题

全量 5,098 个物种用 Europe PMC 精确名查询：

- 全库 2,655 个（52.1%）有命中；
- `gap_literature=1` 的 3,905 个中，1,515 个（38.8%）实际有命中，2,390 个真 0 命中；
- 高价值队列 135/148（91.2%）有命中；
- 例如 *Tomato yellow mosaic virus* 105 篇、*Sunflower leaf curl virus* 14 篇、*Soybean chlorotic mottle virus* 62 篇。

所以不要把 3,779 全当“没有文献”，但也不能说“80% 都有”——高价值物种命中率高，长尾物种仍大量 0 命中。已新增 `n_epmc` / `top_pmid` 字段，页面同时显示“tracked（6,525 篇结构化）”和“indexed（Europe PMC 命中）”。

---

## 3. 补充路线图

### P0 — 今天可做（零外部成本，只写 staging）

1. **重生成并部署 `/coverage/`**：先消除 536 个假缺口。
2. **症状 high 层入 staging**：1,148 个物种，带 `source_url + quote`，状态标 `candidate`；抽 100 条验收后再合库。
3. **症状 medium 层**：2,277 个物种，先做 200 条抽检，precision ≥80% 再入 `candidate`。
4. **介体口径修正**：
   - 把 `has_vector` 改成“存在 vector taxon/relationship”；
   - 1,146 个占位按 `next_action` 分流；
   - 类病毒/卫星标 `not_applicable`；
   - 已 reconcile 的 10 条 facts（`out/facts_applied.tsv`）和 DPV 明确“无介体”的 39 条先落库。
5. **照片 Top 100（已完成实测）**：+6 个物种 / 9 张图；Top 500 预计仅 +15–35 个物种，不再作为主攻方向。
6. **DPV 21 条候选**：按 `gap_fill/dpv_candidates.tsv` 补 host/vector/symptom/geo。

### P1 — 本周（外部 API，低成本）

1. **EPPO 数据页（已实测）**：Top 200 backlog 映射 167 个 code（83.5%），抓 252 页，得 1,626 条事实（geo 947 / host 575 / symptom 75 / vector 29）；22 个物种拿到真实介体。EPPO 只覆盖受管制害虫，不要按 5,000 全覆盖规划。
2. **Europe PMC（已全量）**：5,098 个物种完成，2,655 个有命中（52.1%），高价值 135/148（91.2%）；已接入 `n_epmc` / `has_epmc`。
3. **照片换通道**：停止对 4,420 个候选页线性放量；改用 Wikimedia Commons、PMC OA 全文图、PDF 图形渲染、EPPO 已有 123 taxon，并保留 `caption + source_url + license`。
4. **结构**：AlphaFold DB 实测仅 2/32 有模型；ESMFold 已按用户要求停止；结构缺口保留，等有 GPU 环境再走 AF3/ColabFold。
5. **介体 1,043 个 backlog**：Top 200 已做，22 个拿到 EPPO 介体；剩余 843 个按同样方法分批，但预期收益递减。
6. **完整基因组**：只对 1,520 个“≤10 条序列”的物种做 NCBI 批量计数；抽测的 11 个高序列量物种 NCBI 也没有 complete，不要在这项上投入太多。

### P2 — 2–4 周（LLM/人工）

1. **148 个高价值物种（已完成）**：1,052 次搜索、1,217 行结果、662 条断言、631 条结构化事实（genotype 541 / detection 102 / vector 17 / management 2）；125 个物种覆盖；成本约 ¥10。management 产出极低，不要为凑数硬跑。
2. **Top 50 人工 curation**：症状/宿主/介体至少两个独立来源才升 `high`。
3. **10 个主要病毒属的基因型/株系表**：Begomovirus、Potyvirus、Tobamovirus、Cucumovirus、Tospovirus、Closterovirus、Sobemovirus、Potexvirus、Carlavirus、Nepovirus。

### P3 — 口径治理（与内容同步）

- 每个维度增加状态：`present` / `candidate` / `not_applicable` / `unknown`；
- 拆分：`vector_record` vs `vector_taxon`；`dpv` vs `eppo_datasheet`；`structure`（排除类病毒/卫星）；`lit_tracked` vs `lit_indexed`；
- `/methods.html` 写清“missing = 当前快照未找到，不等于不存在”；
- 页面的 KPI 不再把 DPV 和照片当全员缺口。

---

## 4. 预期结果（保守）

| 维度 | 当前（植物口径） | P0 后 | P1 后 |
|---|---:|---:|---:|
| 症状（合库后） | 876 | 1,980（主队列） | 4,251（主队列+复核队列） |
| 照片（入图库后） | 546 | 552（+6，实测） | 561–581（Top 500 外推） |
| 介体（真实 taxon） | 731 | 740–760 | 753–800（EPPO 实测 +22/200） |
| 结构 | 3,593 | 3,593 | 3,595（AFDB +2；ESMFold 已停止） |
| 地理 | 4,428 | 4,439（DPV） | 4,450–4,470（EPPO 分布实测） |
| 文献（tracked） | 1,187 | 1,187 | 1,187（未改 tracker） |
| 文献（indexed） | 未展示 | 2,655（52.1%） | 2,655（全量已跑） |
| EPPO 事实 | 0 | 1,626 条 / 53 物种 | 1,626 条 / 53 物种 |
| DPV | 294 | 294 | 294（另加 EPPO 维度） |
| 宿主 | 4,966 | 4,966 | 4,966 |
| 完整基因组 | 3,338 | 3,338 | 3,338（抽测无新增） |

---

## 5. 已生成的文件

新审计（不覆盖旧基线）：

- `src/tools/coverage_audit/out/audit_20261118/coverage_matrix.tsv`
- `src/tools/coverage_audit/out/audit_20261118/coverage_summary.json`

缺口队列：

| 文件 | 行数 | 用途 |
|---|---:|---|
| `out/audit_20261118/gap_fill/symptom_candidates.tsv` | 3,515 | high/medium 症状候选，带 URL/quote |
| `out/audit_20261118/gap_fill/photo_candidates.tsv` | 4,420 | 候选图片页，按权威 URL 数排序 |
| `out/audit_20261118/gap_fill/vector_backlog.tsv` | 1,146 | 审计误算“有介体”的占位，带 next_action |
| `out/audit_20261118/gap_fill/vector_candidates.tsv` | 1 | 审计真正漏计的真实介体 |
| `out/audit_20261118/gap_fill/dpv_candidates.tsv` | 21 | DPV 正文可补的 host/vector/symptom/geo |
| `out/audit_20261118/gap_fill/high_value_queue.tsv` | 148 | n_full≥50 且缺≥3 维的优先物种 |
| `out/audit_20261118/gap_fill/summary.json` | — | 计数与口径说明 |

生成脚本：

```bash
python src/tools/coverage_audit/supplement/build_gap_queue.py \
  --audit src/tools/coverage_audit/out/audit_20261118
```

---

## 6. 验收标准

- **症状**：high 层随机 100 条，能点开 `source_url` 并看到 quote 指名的病毒；precision ≥90%。medium 层 ≥80%。
- **照片**：每张图有 `caption` 点名病毒 + 症状词；人工 24 张抽检，真症状照片 ≥80%。
- **介体**：只允许真实 vector taxon 入 `has_vector`；占位不得计入；`not_applicable` 必须有分类学理由（类病毒/卫星）。
- **地理**：EPPO/DPV 来源必须保留国家列表原文 URL。
- **页面**：`missing` 与 `not_applicable` 分开展示；DPV/照片不再计入全员缺口 KPI。

---

## 7. 不建议做的事

1. **不要把 DPV 补到 5,000**：全世界只有 363 条，做不到。
2. **不要为“完整基因组”批量拉 NCBI**：抽测 11 个高序列量物种，NCBI 也是 0 条 complete；1,520 个物种只有 1–10 条序列，绝大多数确实没有完整基因组。
3. **不要用“PubMed 有命中”直接填 `has_literature`**：那会把“结构化文献”口径冲掉；应新增 `n_epmc` 并列展示。
4. **不要把 low-confidence 症状直接入库**：先留在 `symptom_candidates`，抽检后再升级。
5. **不要把照片候选 URL 当已授权图片**：必须走图注 + 质量 + 版权闸门。
