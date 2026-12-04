# 新病毒鉴定能力测试集（holdout 20261112）

用于评估「在旧参考库上构建的检测流程，能否发现库里没有的新病毒」。

## 基线：服务器 `final.cluster.ref_info.tsv`

`success:~/plant_virus_db/3.final-ref-virus.db/final.cluster.ref_info.tsv`
—— **8,484 行 × 27 列，Sep 28 构建，Release_Date 最晚 2025-12-18**
（本地副本 `docs/data/ref_baseline/server_final_ref_20250928.tsv`，md5 `98b9972d…`）

### 三个容易混淆的「服务器库」

| 文件 | 位置 | 行数 | 最新 Release_Date |
|---|---|---:|---|
| `final.cluster.ref_info.tsv` | `3.final-ref-virus.db/` | 8,484 | 2025-12-18 ← **本测试集基线** |
| `Plant_Virus_Ref.Info.tsv` | `3.final-ref-virus.db/` | 9,183（Nov 1 版） | 2026-09-27 |
| `final.cluster.ref_info.tsv` | `plant_virus_db_pipeline/docs/data/` | 8,465 | 2025-12-18 |

> `plant_virus_db_pipeline` 在服务器上是符号链接，指向 `/home/train/database/virus-db/plantvirus-db/`，
> 其 `docs/data` 下那份与 `3.final-ref-virus.db/` 的**不是同一个文件**（md5 不同）。

## 差集（本仓库 Ref 8,787 行 vs 基线 8,484 行）

| 指标 | 数量 |
|---|---:|
| 本地有、基线无的 accession | **893** |
| ├ 属于基线未有的物种（真新物种） | 598 条 / **471 个物种** |
| └ 基线已有同名物种的追加株 | 295 条 |
| 其中含完整基因组 | 448 |
| 其中 Release_Date 晚于 2025-12-18 | 522 |
| 基线有、本地无的 accession | 590（去重 + 清污染所致） |

> 另有 195 个「物种名是新的、但 accession 在基线里」的改名情况（ICTV 双名调整），
> 不在本测试集的 893 条内 —— 它们不是新病毒，只是标签变了。

## 文件

| 文件 | 内容 | 条数 |
|---|---|---:|
| `new_virus_records.tsv` | 基线没有的全部记录，含三个判定标记 | 893 |
| `new_virus_species.tsv` | 物种汇总（段集合、段数、完整数、最新日期） | 683（其中 471 新物种） |
| `new_virus.fasta` | 上表序列 | 893 |
| `new_species_complete_records.tsv` | **严格子集**：新物种 + 完整基因组 | 192 / **130 物种** |
| `new_species_complete.fasta` | 严格子集序列 | 192 |

分段病毒新物种 90 个；有完整基因组的新物种 130 个。

## 判定标记

- `_new_species=Y`：物种名在基线里完全不存在 —— 真正的「没见过」
- `_has_complete=Y`：该记录本身是完整基因组或完整段
- `_after_baseline=Y`：Release_Date 晚于 2025-12-18

## 怎么用

**测「能不能发现」**：用基线（8,484 条）建索引，从 `new_species_complete.fasta`（192 条 / 130 物种）
挑序列模拟 reads，看能否报出且不错分到近缘种。

**测分段装配**：`new_virus_species.tsv` 里 `N_segments >= 2` 的物种，
按 `Segment_Set` 分别模拟各段 reads，检验段完整性判定与段名归一。

**测近缘新种区分**：筛 `_new_species=Y` 且 `Genus` 与基线已有属重叠者。

## 注意

- 若你的「旧库」指的是 Nov 1 的 `Plant_Virus_Ref.Info.tsv`（2026-09-27），
  那新增只有 182 条 / 74 物种 —— 两者场景不同，别混用。
- 序列取自 `docs/data/Plant_Virus_Ref.fasta`（与 Ref.Info 的 accession 集合完全一致）。
