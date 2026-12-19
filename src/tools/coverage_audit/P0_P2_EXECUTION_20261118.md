# P0–P2 并行执行结果（2026-11-18）

> 目标：把 `/coverage/` 的“缺失”从一张清单变成可合并的数据。
> 原则：只写 staging，不直接改主库；所有记录带 `source_url + quote/title`；无法补的如实标记。

## 0. 总览

| 任务 | 状态 | 结果 |
|---|---|---|
| A1 审计口径 + 站点数据 | ✅ | 5,098 × 69 列；介体/结构/症状三套新口径；`data/site` 已重建 |
| A2 症状 staging | ✅ | 主队列 1,125（high 1,124）；待复核 2,341；dry-run 合库 +1,111 |
| A3 照片 harvest | ✅（Top 100） | 6 个物种 / 9 张图；通道命中率 6.1%，建议换通道 |
| A4 Europe PMC | ✅ | 5,098 个完成；2,655 有命中（52.1%），高价值 135/148（91.2%） |
| A5 EPPO + 介体 backlog | ✅ | 167/200 code；1,626 条事实；22 个物种得到真实介体；441 个 WUR 别名候选 |
| A6 结构 54 | ✅（有缺口） | 32 个可补；29 有 UniProt；仅 2 个有 AlphaFold 模型 |
| A7 DeepSeek P2 | ✅ | 662 条断言 / 631 条结构化事实；125 个物种；成本约 ¥10 |
| DPV 正文 | ✅ | 21 条事实 + 1 条“明确无介体”证据 |

---

## 1. A1：审计口径修正

产物：

- `src/tools/coverage_audit/out/coverage_matrix.tsv`：5,098 × 69
- `src/tools/coverage_audit/out/coverage_summary.json`
- `data/site/coverage_matrix.json` / `coverage_summary.json` / `evidence.json`
- 报告：`src/tools/coverage_audit/out/AUDIT_SEMANTICS_20261118.md`

### 1.1 介体

| 指标 | 全库 | 植物口径 |
|---|---:|---:|
| `vector_status=vector_taxon` | 744 | 731 |
| `vector_status=placeholder` | 1,176 | 1,147 |
| `vector_status=absent` | 3,178 | 3,088 |
| `gap_vector_taxon` | **4,354** | **4,235** |

旧 `has_vector=1` 会把 1,176 个空占位算成“有介体”；新列 `has_vector_taxon` 只认真实介体。

### 1.2 结构

| 指标 | 全库 | 植物口径 |
|---|---:|---:|
| `structure_applicable=1` | 4,644 | 4,528 |
| `structure_applicable=0` | 454 | 438 |
| `gap_structure_applicable` | **1,161** | **1,111** |

不适用的 454 = Pospiviroidae 47 + Avsunviroidae 5 + Tolecusatellitidae 227 + Alphasatellitidae 175。

### 1.3 症状

| 指标 | 全库 | 植物口径 |
|---|---:|---:|
| `symptom_candidate`（A2 主队列） | 1,125 | 1,105 |
| `symptom_candidate_needs_review` | 2,341 | 2,271 |
| `gap_symptom_candidate` | 1,125 | 1,105 |
| `no_symptom_candidate` | 1,633 | 1,591 |

`has_symptom`（策展）仍为 892；主候选与策展是两套来源，不能相加。

---

## 2. A2：症状 staging

产物：

- `data/site/symptom_supplement.json`：1,125 行（high 1,124 / medium 1）
- `data/site/symptom_supplement_needs_review.json`：2,341 行（medium，`evidence_ok=false`）
- `src/tools/coverage_audit/out/supplement/symptom_supplement.tsv`
- `src/tools/coverage_audit/out/supplement/symptom_sample_review.md`
- `src/knowledge/symptom_harvest/apply_symptom_supplement.py`（默认 dry-run）

质量闸门：

- `evidence_ok` = 病毒名 keyphrase 出现在 `quote`、`source_title` 或 URL slug；
- high 必须通过；42 条 high 未通过被剔除；
- medium 未通过的不进主队列，进 `needs_review`；
- 排除 `asymptomatic / no symptoms / symptomless` 句（latent 标签除外）；
- 主队列全部有 `source_url`；1,122/1,125 有 `source_title`；
- A2 自报 high 通过率 96.4%；独立抽检 25 条，keyphrase 命中 23/25（92%）。

合并预演：

- `python src/knowledge/symptom_harvest/apply_symptom_supplement.py` → dry-run；
- 预计新增 **1,111** 行，跳过 14 个已存在 `(virus, ictv)`；
- 备份名：`data/site/symptom_table.json.bak_supplement_20261118`；
- **尚未执行 `--apply`**，主表未改。

---

## 3. A3：照片 harvest

产物：

- `src/knowledge/symptom_harvest/harvest_photo_pool.py`
- `src/knowledge/symptom_harvest/out/photo_pool/photo_manifest.jsonl`（12 行）
- `src/knowledge/symptom_harvest/out/photo_pool/img/`（12 张）
- `data/site/photo_supplement.json`（候选图，未合并 gallery）
- `report.md` / `contact_sheet.jpg`

实测（Top 100）：

| 指标 | 数值 |
|---|---:|
| 处理物种 | 98 |
| 命中物种 | 6（6.1%） |
| 通过闸门图片 | 9（12 张下载，3 张清理/复核） |
| 页面请求 | 365 |
| 页面命中率 | 1.4% |

失败原因：robots 87、caption_reject 68、HTTP 403 68、no_figures 46、timeout 17、not_html 15。

**结论：照片候选池不是“没跑完”，而是通道本身低产。** Top 500 预计仅 +15–35 个物种；全量乐观 +150–300。建议换 Wikimedia Commons、PMC OA 全文图、PDF 图形渲染、EPPO 已有 123 taxon；不要放宽图注/质量闸门。

---

## 4. A4：Europe PMC 索引

产物：

- `src/tools/coverage_audit/supplement/epmc_index.py`
- `src/tools/coverage_audit/out/external/epmc/epmc_index.tsv`（5,098 行）
- `epmc_summary.json` / `epmc_gap_report.md`

全量结果：

| 指标 | 数值 |
|---|---:|
| 完成物种 | 5,098 / 5,098 |
| 有命中 | 2,655（52.1%） |
| 真实 0 命中 | 2,443 |
| 错误 | 0 |
| 高价值队列有命中 | 135 / 148（91.2%） |
| gap_literature 物种有命中 | 1,515（38.8%；植物口径 1,473） |

查询口径：`TITLE_ABS` 精确名优先，避免裸引号查询的假阳性；`epmc_index.tsv` 已接入审计，新增 `n_epmc` / `has_epmc` / `epmc_top_pmid` / `epmc_top_doi`，**不覆盖** `has_literature`。页面新增 “With EPMC” KPI。

---

## 5. A5：EPPO 映射 + 介体 backlog

产物：

- `src/tools/coverage_audit/supplement/eppo_backlog.py`
- `src/tools/coverage_audit/out/external/eppo/eppo_codes.tsv`（200 个物种，167 映射）
- `eppo_facts.tsv`（1,626 条，全部带 quote+URL）
- `report.md` / `summary.json`
- `src/tools/coverage_audit/out/external/vector/wur_alias_candidates.tsv`（441 个未匹配名，1,323 行候选）
- `src/tools/coverage_audit/out/external/vector/vector_supplement.tsv`（29 条 EPPO vector 事实）

结果：

| 指标 | 数值 |
|---|---:|
| EPPO code 映射 | 167 / 200（83.5%） |
| 抓取页面 | 252（datasheet 167 / distribution 27 / hosts 36 / vectors 22） |
| 事实总数 | 1,626 |
| geo / host / symptom / vector | 947 / 575 / 75 / 29 |
| 得到真实介体的物种 | 22 |
| 唯一介体 taxon | 10（Bemisia tabaci、Myzus persicae、Olpidium virulentus 等） |
| 身份校验 | 166/167 通过；1 个 EPPO 拼写别名正确映射 |

未映射的 33 个里包含 2 个物种复合体（Sugarcane bacilliform virus、Dioscorea bacilliform virus），EPPO 只有组分病毒条目。

---

## 6. A6：结构缺口

产物：

- `src/tools/coverage_audit/supplement/structure_backlog.py`
- `src/tools/coverage_audit/out/external/structure/structure_supplement.tsv`
- `models/`（2 个 PDB）
- `report.md` / `skipped_species.tsv` / `species_status.tsv`

结果：

| 指标 | 数值 |
|---|---:|
| 高价值缺口队列 | 54 |
| 类病毒/卫星跳过 | 22 |
| 可补物种 | 32 |
| 有 UniProt | 29（91%） |
| 有 AlphaFold DB 模型 | **2（6%）** |
| 无模型 | 30（27 有 UniProt 但无 AFDB；3 无 UniProt） |

结论：AlphaFold DB 对植物病毒蛋白覆盖极低（连 TMV CP、PYMV 的 Swiss-Prot 条目也 404）。不建议继续扫 AFDB；ESMFold 已按用户要求停止；结构缺口保留，等有 GPU 再用 AF3/ColabFold。已下载 2 个模型：`A0A8F5DVJ3`（RdRp，pLDDT 79.3）、`Q80IW9`（NSP，pLDDT 60.0）。

---

## 7. A7：DeepSeek 高价值补全

产物：

- `src/tools/coverage_audit/supplement/deepseek_p2.py`
- `src/tools/coverage_audit/supplement/extract_assertions_p2.py`
- `src/tools/coverage_audit/out/deepseek_p2/extracted_assertions.tsv`（662）
- `facts_structured.tsv`（631）
- `needs_review.tsv`（260）、`extracted_rejected.tsv`（38）
- `report.md` / `run_summary.json`

结果：

| 指标 | 数值 |
|---|---:|
| 物种 | 148（125 个有断言） |
| Search / Fetch | 1,052 / 410 |
| 结果行 | 1,217 |
| 断言 | 662（auto_ok 402 / need_review 260 / rejected 38） |
| 结构化事实 | 631 |
| genotype / detection / vector / management | 541 / 102 / 17 / 2 |
| quote + URL | 100% |
| 物种名在 quote 中（含缩写） | 69.8% |
| 成本 | search+fetch ¥7.33；含 chat 约 ¥10–11 |

修正：`fact_type_of()` 曾把 541 条 genotype 落到默认分支标成 management；已修正并重生成。

---

## 8. DPV 正文

产物：

- `src/tools/coverage_audit/supplement/build_dpv_facts.py`
- `src/tools/coverage_audit/out/supplement/dpv_facts.tsv`（21）
- `dpv_no_vector.tsv`（1）
- `dpv_summary.json`

| 维度 | 条数 |
|---|---:|
| geo | 11 |
| host | 6 |
| vector | 2 |
| symptom | 2 |

DPV 只覆盖 363 条，且能映射的 300 条大多已有这些维度；DPV 不适合作为全员缺口指标。

---

## 9. 已接入页面的部分

- `data/site/coverage_matrix.json`：5,098 行，58 个精简字段；含 `vector_status`、`has_vector_taxon`、`gap_vector_taxon`、`structure_applicable`、`gap_structure_applicable`、`symptom_candidate*`、`symptom_candidate_needs_review*`、`n_epmc`、`has_epmc`。
- `data/site/coverage_summary.json`：保留旧键，新增 `gap_counts_v2`、`semantics`、`symptom_candidate_counts`。
- `src/web/site/coverage/app.js`：
  - 介体 KPI/filter 优先用 `has_vector_taxon`；
  - gap bar 优先用 `gap_counts_v2`（`gap_vector_taxon` / `gap_structure_applicable`）；
  - 新增 “Symptom candidate / Symptom needs review” KPI；
  - `node --check` 通过。
- `data/site/evidence.json`：793 条（原 131 + P2 662）；P2 的 `auto_ok` 标 `extracted`，`need_review` 标 `needs_review`。
- `scripts/build_insight_pages.py`：读取 `out/deepseek_p2/extracted_assertions.tsv`；新增两个 needs_review 字段。
- `src/tools/coverage_audit/supplement/verify_supplements.py`：统一验收脚本；当前 8 项 ok，photo/EMC 待最终文件。

---

## 10. 已完成 / 后续可选

已完成：

1. **ECS 发布**：`/coverage/`、`symptom_table.json`、coverage/evidence 数据已上线；API gateway 已重启。
2. **症状主表**：主队列 +1,111、复核 +97，共 5,598 行；`has_symptom=2,030`。
3. **2,341 条 medium 复核**：99 accepted / 2,242 rejected；97 条已合并。
4. **照片新通道**：Top 148 出 9 物种 / 11 条 / 8 唯一图，全部 CC BY 4.0；已部署 web JSON+图片。
5. **P2 260 条复核**：54 accepted / 206 rejected。
6. **EPMC**：5,098 全量，`n_epmc/has_epmc` 已接入页面与 API。

后续可选（未做，不影响当前页面）：

- 把 54 条 P2 accepted 并入 `evidence.json` / 主事实表（目前只在 `facts_structured_reviewed.tsv`）。
- 把 photo v2 的 9 个物种合并进 gallery（目前独立 `photo_supplement_v2_web.json`）。
- 把 A5 的 1,626 条 EPPO 事实、A7 的 631 条事实接入主库（目前 staging）。
- 结构：ESMFold 已停止；等 GPU 环境走 AF3/ColabFold；AFDB 只补了 2 个模型。
- 介体 backlog 还剩 843 个（Top 200 已完成，22 个拿到 EPPO 介体）。

---

## 11. 1–6 落地记录（2026-11-18 晚）

| # | 任务 | 状态 | 结果 |
|---|---|---|---|
| 1 | ECS 发布 | ✅ 已上线并验证 | `/coverage/` 200；线上 `symptom_table=5,598` 行、`has_symptom=2,030`、`has_epmc=2,655`；API 已重启，`/api/v1/coverage/matrix` 返回 58 字段；备份 `/opt/.../_backup/20261118_coverage_final/` |
| 2 | 症状主表合并 | ✅ | 主队列 +1,111 行；复核 +97 行；`symptom_table.json` 5,501 → **5,598**；`has_symptom` 892 → **2,030**（植物口径 1,995） |
| 3 | 2,341 条 medium 复核 | ✅ | accepted **99** / rejected **2,242**（accept 4.23%）；已合并 97 行；备份 `.bak_reviewed_20261118` |
| 4 | 照片新通道 | ✅ | Top 148：**9 个物种 / 11 条记录 / 8 个唯一文件**，全部 CC BY 4.0；已部署 `photo_supplement_v2_web.json` + 图片，未合并 gallery |
| 5 | 30 个 ESMFold | ⏹ 已停止（用户要求） | 已选 27 个蛋白、下载 3 个模型；仅 staging，未接入主索引，不再继续 |
| 6 | P2 260 条复核 | ✅ | accepted **54** / rejected **206**；`facts_structured_reviewed.tsv` 636 行 |

说明：

- 第 1 项发布的是“症状主表合并前”的页面快照；第 2、3 项落库后需再同步一次 `data/site/symptom_table.json`、`coverage_matrix.json`、`coverage_summary.json`、`symptom_supplement*.json`。
- 第 3 项 accept 率低是预期：medium 队列按构造 `evidence_ok=false`，模型要求“title/quote/URL 必须出现病毒名”后只剩 99 条。
- 第 6 项拒绝主因 `species_not_in_quote=163`；54 条 accepted 已写入 `facts_structured_reviewed.tsv`，未覆盖原 files。


---

## 12. 照片 v2（Europe PMC OA + Wikimedia）

产物：

- `src/knowledge/symptom_harvest/harvest_photo_v2.py`
- `src/knowledge/symptom_harvest/out/photo_v2/photo_manifest.jsonl`（11 条）
- `src/knowledge/symptom_harvest/out/photo_v2/img/`（8 个唯一文件，1.56MB）
- `data/site/photo_supplement_v2.json`（本地路径版）
- `data/site/photo_supplement_v2_web.json`（web 路径版，已部署）
- `data/site/photo_v2/`（8 张图，已部署）
- `report.md` / `contact_sheet_12.jpg`

结果：

| 指标 | 数值 |
|---|---:|
| 队列物种 | 148 |
| 处理 | 148（2 个非物种名跳过） |
| 有图物种 | 9 |
| 图片记录 | 11 |
| 唯一图片文件 | 8（1.56MB） |
| 许可 | 全部 CC BY 4.0 |
| Wikimedia 命中 | 0（Top 148 无“图注点名+症状”的位图；阳性对照 TB RVFV 1 张，未计入） |
| Europe PMC 命中 | 11 条 / 9 物种 |

新增物种：Badnavirus tessellocitri、Begomovirus stanleyi、Betasatellite ageraflavinvolutionis、Betasatellite gossypimultanense、Deltasatellite ipomoeaprimi、Dioscorea bacilliform virus、Grapevine-associated cogu-like Idaho virus、Sweet potato leaf curl deltasatellite、Vitivirus gammavitis。

失败主因：Europe PMC 名称未在题录/摘要（1,708）、文章名未命中（805）、Wikimedia 名称未命中（410）、无合规图注（346）、症状/部位词缺失（179）、许可拒绝（122）。结论：Europe PMC OA 是这批数据里唯一能稳定出图的通道；Wikimedia 对长尾植物病毒基本无图。
