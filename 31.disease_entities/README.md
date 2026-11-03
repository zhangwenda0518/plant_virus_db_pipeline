# 31.disease_entities — 病害实体与证据层

目标：把“病毒—宿主—病害”里的**病害**做成独立实体（PVDB-D），与症状词表分开，并保证每条病毒—病害链接都有出处句与证据等级。

## 管线（按顺序）

| 步骤 | 脚本 | 产出 | 说明 |
|---|---|---|---|
| 1. 抽取 | `build_diseases.py` | `docs/data/disease_index.json` | DPV 346 个 md + EPPO 图注 + 33,325 篇文献摘要；469 名 / 10,830 候选链接 |
| 2. ICTV 名称权威 + 植物范围 | `apply_ictv_scope.py` | `docs/data/disease_index_scoped.json` | VMR MSL41 名称/别名 → ictv_species/family/genus；植物范围标记；13.2% 名称未解析（保留不猜） |
| 3. EPPO 官方病害 | `build_eppo_diseases.py` | `docs/data/disease_eppo.json` | EPPO 只有 **6** 个官方病害实体（TYLCD0 不存在，实测 404），病毒链接 0；负结果如实保留 |
| 4. 精度门控 | `build_diseases_validated.py` | `docs/data/disease_index_validated.json` | G1–G7：病名独立于病毒名、多病毒最近邻、分句/否定语境、名称有效性、来源纪律、植物范围；171 supported / 193 candidate / 10,466 rejected |
| 5. 逐条复核 | `curate_disease_links.py` | `docs/data/disease_index_curated.json` | 364 条 supported+candidate **全部人工级复核**：supported 152/171=true（88.9%），candidate 55/193=true（28.5%），最终 **207 链接 / 111 病害 / 117 病毒** |
| 6. 覆盖率审计 | `build_disease_coverage.py` | `docs/data/disease_coverage.json`、`DISEASE_GAP.md` | ICTV 植物宿主物种 2,782，其中 628 有病害名（22.6%）；按科/属排名与优先补种清单 |
| 7. 独立审计 | `audit_disease_links.py` | `docs/data/disease_audit.json`、`AUDIT.md` | 150 条分层抽样：门控前严格精度 **11.3%**（这是重建的直接原因） |
| 8. 复核审计 | `curate_disease_links.py` | `docs/data/disease_curation_audit.json`、`data/disease_curation_log.tsv` | 364 条逐条 verdict/理由，可复现 |
| 9. 候选救援 | `rescue_candidates.py` | `docs/data/disease_candidate_rescue.json` | 138 条未入选 candidate 逐条二轮复核：11 rescued / 69 keep_weak / 58 keep_wrong；其中仅 1 条通过 VMR 名称核对并入（其余 10 条为重复对或残缺标签） |
| 10. 缺口补种 | `gapfill_diseases.py` | `docs/data/disease_gapfill.json`、`GAPFILL.md` | Top30 缺口物种定向检索：4 命中（3 confident / 1 needs_review）；confident 的 3 条并入 |
| 11. 合并 | `merge_curated_v2.py` | `docs/data/disease_index_curated_v2.json` | 207 base + 4 = **211 链接 / 114 病害 / 121 病毒**；ID 稳定，重复对跳过 |

## 当前发布口径

- **页面/API 默认**：`disease_index_curated_v2.json`（211 链接 / 114 病害 / 121 病毒）。
- **证据等级**：`curated`（人工复核通过）> `supported`（规则门控）> `candidate`（弱证据）> `rejected`（拒绝，仅审计视图可见）。
- **不发布**：10,466 条 rejected 链接；未进入 curated 的候选病名/链接不在默认视图出现。
- **二轮增量**：4 条（Radish leaf curl×CYVMV、Yellow leaf×Areca palm velarivirus 1、Avocado sunblotch×ASBVd、Cotton leaf curl×CLCuKoV），每条都有显式因果句。
- **审计透明度**：`/api/v1/diseases/stats` 返回 `audit`（150 条抽样，11.3%）与 `curation_audit`（364 条复核，88.9%）。

## 已知局限

1. 病害名不是 ICTV/EPPO 的官方字段，命名依赖 DPV 正文与文献句式，覆盖率天然偏低；
2. EPPO 官方病害实体极少（6 个），不能作为病害层主源；
3. ICTV MSL41 宿主含植物物种 2,782（严格口径）；平台 5,366 个 Species_ICTV 标签中仅 2,434 个为 MSL41 正式物种——分母不同不可混比，覆盖率 22.6% 是下界；
4. 文献层 33,325 篇中真实“病毒—病害因果”句密度低，门控后 supported 仅 171 条；二轮救援 138 条只新增 1 条可并入（candidate 池基本榨干），Top30 补种仅 3 条 confident；
5. 所有链接仍建议引用时回看原文，页面与 API 均保留“共现不等于因果”声明。

## 复现

```bash
python 31.disease_entities/build_diseases.py
python 31.disease_entities/apply_ictv_scope.py
python 31.disease_entities/build_eppo_diseases.py
python 31.disease_entities/build_diseases_validated.py
python 31.disease_entities/curate_disease_links.py
python 31.disease_entities/build_disease_coverage.py
python 31.disease_entities/audit_disease_links.py
```
