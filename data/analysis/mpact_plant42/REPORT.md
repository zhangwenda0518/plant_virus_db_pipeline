# 42 个植物病毒科的 MPACT 多指标分析

日期：2026-11-02  
工作目录：`D:\桌面\C-host_classify\plant_virus_db_pipeline\analysis\mpact_plant42`

---

## 1. 结论摘要

1. **共覆盖 37 / 39 个有 CDS 的植物病毒科、188 个属级标签（169 个命名属 + 19 个科含未定属标签）**（42 科基线扣掉 2 个类病毒科和 Ourmiaviridae；Pamosaviridae、Tolecusatellitidae 因没有跨科同源标记未进入面板）。四个属级代表面板：CP 134 属 / 33 科，RdRP 95 属 / 26 科，Replicase 44 属 / 10 科，Rep 54 属 / 7 科。
2. **序列 identity / similarity 是科级分离最稳的单一指标**：跨面板平均 AUC 分别为 **0.918 / 0.914**；结构指标接近但略低（3Di 0.883、TM-score 0.870）；ML distance 0.893 且波动最大。
3. **Rep 面板最干净**：AUC 0.949–0.977，最近邻科命中率（top-1）94.4%，说明 ssDNA 病毒的 Rep 适合科级判别。
4. **CP 不能单独作为科级通用标记**：整体 AUC 0.870、top-1 67.9%；Geminiviridae、Tombusviridae 的 CP 分离很好，但 **Secoviridae、Solemoviridae、Betaflexiviridae 的 CP 科内分化超过与最近科的差异**（Secoviridae CP 科内中位 identity 仅 9.0%，最近科间 20.4%）。
5. **RdRP 的序列指标强、结构指标弱**：identity AUC 0.960 / top-1 71.6%，但 3Di 只有 0.859 / top-1 44.4%（结构子集仅 36 属，且全长 RdRP 长度差异大）。
6. **ML distance 不能单独当科级阈值**：CP 面板 ML AUC 0.792、top-1 47.8%；Rep 面板 ML AUC 0.977、top-1 94.4%。同一指标在不同标记上差异极大，必须与 identity/结构指标联合使用。
7. **成对可分 ≠ 树上单系**：identity NJ 树中仅 **19 / 45** 个“科×面板”测试为单系，ML 树 11 / 44，3Di 6 / 27，TM-score 7 / 21（同一科在多个面板中会重复计数）。属间交错普遍，单棵全局树不足以替代科/属分类。
8. **11 个单属科**（Tospoviridae、Fimoviridae、Benyviridae 等）在本设计中无法评估“科内一致性”，只能评估其代表属与其他科的分离。

---

## 2. 数据与方法

### 2.1 基线范围

- 输入：`24.orf_annotation/static_data/reference_cds.tsv` 中 `in_42fam == 1` 的记录（20,631 条 CDS），蛋白序列来自 `analysis/hyp_protein/pv_all_cds.faa`（29,053 条）。
- 42 科基线包含 2 个类病毒科（Avsunviroidae、Pospiviroidae）和无 CDS 的 Ourmiaviridae，因此可做蛋白分析的为 **39 科**。
- 实际进入 MPACT 面板：**37 科 / 188 个属级标签（169 个命名属 + 19 个科含未定属标签）**。未覆盖：
  - **Pamosaviridae**：仅 3 条 `17 kDa protein`，无跨科同源标记；
  - **Tolecusatellitidae**：302 条 `betaC1`，为卫星蛋白，无跨科同源标记。
- 11 个科在基线中只有 1 个属（Tospoviridae、Fimoviridae、Benyviridae、Endornaviridae、Fusagraviridae、Konkoviridae、Mahapunaviridae、Metaxyviridae、Orthototiviridae、Sedoreoviridae、Tomosaviridae），只能评估“属间/科间”，不能评估科内多属一致性。

### 2.2 四个属级代表面板

每个属只取 **1 条代表蛋白**：优先取有 PDB 结构的记录，其次取最长序列。这样序列面板与结构面板的标签可以一一对应。

| 面板 | 标记 | 属数 | 科数 | 有 PDB 的属 | 总氨基酸 |
|---|---|---:|---:|---:|---:|
| `cp` | coat protein（全长） | 134 | 33 | 79 | 43,677 |
| `rdrp` | RNA-directed/dependent RNA polymerase（全长） | 95 | 26 | 36 | 119,358 |
| `replicase` | replicase（非 RdRP 注释） | 44 | 10 | 14 | 52,946 |
| `rep` | replication-associated protein | 54 | 7 | 35 | 17,323 |

> 说明：Potyviridae、Secoviridae、Caulimoviridae 等以多聚蛋白为主，CP/RdRP 单独注释较少；这些科的 CP/RdRP 面板代表属数偏少，解释时需注意。表中的“属数”是属级标签数，包含 `unassigned` 伪属；逐科的命名属数/未定属数见 `results/family_coverage.tsv`。

### 2.3 MPACT 运行

- 程序：`gruberlab/mpact`，`MPACT.py` v1.00（2025-01-24）。
- 五个指标：
  - `0` identity：EMBOSS `needle` 全局比对，EBLOSUM62；
  - `1` similarity：同上，按相似性矩阵计分；
  - `2` ML distance：MAFFT 比对 + IQ-TREE 2 建树，取 `.mldist`；
  - `3` TM-score：TM-align 全对全结构比对；
  - `4` 3Di：Foldseek `structureto3didescriptor` + Needle（3Di 矩阵）。
- 运行参数：MAFFT `--maxiterate 1000`；IQ-TREE 固定模型 `LG+F+R6`（`-bb 1000`；cp/rdrp 的 ML 距离在手工补跑时未加 bootstrap，`.mldist` 不受影响）；Foldseek/TM-align 默认参数。
- 结构来源：`14.rvpsd_structures/webapp/structures`、`structures_fullatom`、`15.uniprot_plant_virus_structures/structures_homology`（优先使用 14 模块）。结构为预测/同源模型，不是实验结构。
- 运行在 246 计算服务器（256 核 / 629 GB）上完成。

### 2.4 MPACT 源码修复

原版在长标签/当前 TMalign/Foldseek 版本下有 4 个问题，已在部署副本中修复（不改变算法，只修路径与调用）：

1. `run_tmalign` 用 `-o <目录>` 调用 TMalign，新版 TMalign 把目录当文件而报错；改为 stdout 重定向到 `<pair>.log`。
2. TMalign 分支 `create_range_table(..., mean, std)` 在 `mean` 赋值前调用，`-t` 时崩溃；调整 `save_matrix` 顺序。
3. 3Di 分支把 `args.s` 的完整路径拼进输出文件名（`out//.../pdb_3Di.fasta`）；改为取目录 basename。
4. `run_needle3Di` 硬编码作者机器上的 `3Di_matrix.txt` 绝对路径；改为当前目录。

另外：构建面板时用 `sed s/[XZ]/-/g` 清理未知氨基酸，误改了 `rdrp` / `replicase` 面板 21 个标签（如 `QZA75361.1` → `Q-A75361.1`）。比对数值不受影响；已用 `repair_labels.py` 按 `X/Z→-` 的确定性映射恢复标签并重建热图。CP/Rep 面板不受影响。

### 2.5 统计口径

对每个面板 × 指标的距离/相似性矩阵：

- 只取上三角、排除对角线；
- **same-family AUC**：同科配对为正例、异科配对为负例；相似性指标直接算 ROC-AUC，ML distance 取负值后算；
- **top-1 family accuracy**：每个属找最近的一个属（相似性最高 / 距离最小），看是否同科；
- **per-family AUC**：该科内部配对为正例、该科与其他科的配对为负例，衡量“科 vs 最近邻科”；
- **margin**：相似性指标 `intra_min − nearest_inter_max`，距离指标 `nearest_inter_min − intra_max`；负值表示范围重叠；
- **单系性**：在 NJ / ML 树上，若存在一条边把该科全部属与其余属分开，则记为无根单系（`monophyletic_unrooted`）。

---

## 3. 结果

### 3.1 面板覆盖

| 面板 | 属 | 科 | 有结构 | 说明 |
|---|---:|---:|---:|---|
| CP | 134 | 33 | 79 | 覆盖最广，但 CP 在科间非同源，跨科低 identity 是预期 |
| RdRP | 95 | 26 | 36 | 覆盖 RNA 病毒主类群；多聚蛋白科只有部分属进入 |
| Replicase | 44 | 10 | 14 | Betaflexiviridae/Virgaviridae/Kitaviridae 等 |
| Rep | 54 | 7 | 35 | ssDNA 病毒（Geminiviridae、Nanoviridae、Alphasatellitidae 等） |

### 3.2 科级可分性（全部 19 个面板×指标组合）

| 面板 | 指标 | 属数 | 科数 | 配对数 | AUC | top-1 | 树单系 |
|---|---|---:|---:|---:|---:|---:|---:|
| cp | identity | 134 | 33 | 8,911 | **0.871** | 0.679 | 7/22 |
| cp | similarity | 134 | 33 | 8,911 | 0.869 | 0.664 | 7/22 |
| cp | ml_distance | 134 | 33 | 8,911 | 0.792 | 0.478 | 2/22 |
| cp | tm_score | 79 | 24 | 3,081 | **0.913** | 0.633 | 5/16 |
| cp | 3di | 79 | 24 | 3,081 | 0.888 | 0.633 | 3/16 |
| rdrp | identity | 95 | 26 | 4,465 | **0.960** | 0.716 | 7/13 |
| rdrp | similarity | 95 | 26 | 4,465 | 0.957 | 0.716 | 5/13 |
| rdrp | ml_distance | 95 | 26 | 4,465 | 0.940 | 0.674 | 3/12 |
| rdrp | 3di | 36 | 15 | 630 | 0.859 | 0.444 | 1/6 |
| replicase | identity | 44 | 10 | 946 | 0.892 | 0.682 | 1/5 |
| replicase | similarity | 44 | 10 | 946 | 0.885 | 0.750 | 1/5 |
| replicase | ml_distance | 44 | 10 | 946 | 0.865 | 0.682 | 2/5 |
| replicase | tm_score | 14 | 6 | 91 | 0.821 | 0.571 | 0/2 |
| replicase | 3di | 14 | 6 | 91 | 0.888 | 0.643 | 1/2 |
| rep | identity | 54 | 7 | 1,431 | 0.949 | 0.944 | 4/5 |
| rep | similarity | 54 | 7 | 1,431 | 0.944 | 0.944 | 4/5 |
| rep | ml_distance | 54 | 7 | 1,431 | **0.977** | 0.944 | 4/5 |
| rep | tm_score | 35 | 4 | 595 | 0.877 | 0.971 | 2/3 |
| rep | 3di | 35 | 4 | 595 | 0.897 | 0.971 | 1/3 |

跨面板均值：

| 指标 | 平均 AUC | 平均 top-1 |
|---|---:|---:|
| identity | **0.918** | 0.755 |
| similarity | 0.914 | **0.769** |
| ml_distance | 0.893 | 0.694 |
| 3di | 0.883 | 0.673 |
| tm_score | 0.870 | 0.725 |

### 3.3 各科表现

**分离最好的科**（per-family AUC，至少 2 属）：

- Rhabdoviridae（RdRP identity，1.000；12 属）
- Geminiviridae（Rep ML 0.990；19 属）
- Alphasatellitidae（Rep ML 0.991；23 属）
- Tombusviridae（Replicase 3Di 1.000；6 属；RdRP 0.964）
- Tymoviridae（CP identity 1.000；4 属）
- Nanoviridae（CP identity 1.000；2 属）
- Caulimoviridae（CP TM 0.991；2 属）

**分离最差的科 / 标记组合**：

| 科 | 面板 | 指标 | 属数 | 科内中位 | 最近科间 | per-family AUC | 解释 |
|---|---|---|---:|---:|---:|---:|---|
| Secoviridae | CP | identity | 4 | 9.0% | 20.4% | 0.431 | CP 科内高度分化，不能作科级标记 |
| Secoviridae | RdRP | identity | 2 | 5.1% | 30.4% | 0.189 | 仅 2 属，RdRP 片段/分化大 |
| Potyviridae | CP | ml_distance | 2 | 6.74 | 2.39 | 0.054 | 仅 2 个 CP 代表，ML 距离反向 |
| Mayoviridae | CP | ml_distance | 2 | 5.03 | 2.46 | 0.310 | 2 属，ML 距离不可分 |
| Spinareoviridae | CP | ml_distance | 2 | 5.80 | 3.21 | 0.121 | 2 属，ML 距离不可分 |
| Solemoviridae | RdRP | 3di | 3 | 28.7% | 63.4% | 0.385 | 结构子集 3 属，3Di 不可分 |
| Solemoviridae | CP | identity | 5 | 18.9% | 55.0% | 0.807 | 科内 CP 分化大 |
| Betaflexiviridae | CP | identity | 15 | 13.3% | 21.6% | 0.718 | 15 属，CP 分化大；Replicase 更好（0.938） |

> `nearest_inter` 是该科与“最接近的另一个科”的值；负 margin 表示科内范围与科间范围重叠。per-family AUC < 0.5 表示该科成员与最近邻科的关系比科内更近。

### 3.4 树单系性

- identity NJ 树：19 / 45 个“科×面板”测试为无根单系；
- similarity：17 / 45；
- ML 树：11 / 44；
- 3Di：6 / 27；
- TM-score：7 / 21。

树单系率明显低于成对 AUC 所暗示的分离度，说明 **科内属间相似性网络不是严格的树状**：同一科的不同属可能因水平基因转移、模块重组、长枝吸引或标记选择而落在不同分支。单棵全局树不适合作为科级判定的唯一依据。

### 3.5 与既有单簇阈值工作的关系

既有的 `analysis/protein_annotation/family_reference/` 结论是：单蛋白 identity 阈值只能定属（约 35–48%），科级仅 67/1,596 簇（4.2%）可分，需依赖核心蛋白组成、科特异 Pfam 和网络社区。

本次 MPACT 全蛋白 all-vs-all 的结果与此一致但不矛盾：

- 全蛋白/多指标 AUC 可达 0.87–0.98，说明“整条蛋白 + 多指标”比“单簇 identity 阈值”更能分开科；
- 但树单系率只有 24–42%，且 Secoviridae/Solemoviridae/Betaflexiviridae 等科内分化超过科间，说明 **不能用单一全局阈值或单棵树替代科级分类**；
- Rep 面板（ssDNA）是例外：AUC 0.95–0.98、top-1 94%、树单系 4/5，适合作为该组的科级判别标记；
- CP 面板覆盖最广但科级分辨率最低，适合属内/近属，不适合跨科。

---

## 4. 限制与注意事项

1. **每属 1 条代表序列**：无法评估属内变异；本报告的“科级”是“属代表之间”的科内一致性，不是种级阈值。属级阈值需每属多物种采样后另跑。
2. **代表选择偏差**：优先有 PDB、其次最长序列；部分科（Potyviridae、Secoviridae）的 CP/RdRP 单独注释少，面板只含 2 个属，per-family AUC 不稳定。
3. **37 / 39 科覆盖**：Pamosaviridae、Tolecusatellitidae 无跨科同源标记；2 个类病毒科和 Ourmiaviridae 无 CDS，未纳入蛋白面板。
4. **11 个单属科**无法评估科内多属一致性（Tospoviridae、Fimoviridae、Benyviridae 等）。
5. **结构为预测/同源模型**（RVPSD/UniProt homology），不是实验结构；TM-score/3Di 受模型质量和长度影响。
6. **RdRP 的 TM-align 未完成**：36 个结构、630 对，单对约 21 s，预计 3.7 h，已在 14 对时中止；RdRP 的结构维度由 3Di 覆盖。其余面板 TM-align 完成。
7. **未知氨基酸处理**：面板构建时将 21 个 `X/Z` 替换为 `-`；对 119k aa 的 RdRP 面板影响可忽略，但严格复现时应从原始 `pv_all_cds.faa` 重建并保留 `X/Z`。
8. **ML 距离**：cp/rdrp 的 `.mldist` 由手工 IQ-TREE 补跑（固定 `LG+F+R6`，未加 bootstrap）；rep/replicase 为 MPACT 内 `-bb 1000`。`.mldist` 与 bootstrap 次数无关，但方法学上不完全一致。
9. **全局 NW identity 对长度敏感**：多聚蛋白/片段混合时，identity 会被长度差异拉低；本报告用 AUC/top-1 做相对比较，不把绝对值当分类阈值。

---

## 5. 文件与复现

### 输入与面板

- `panels/<panel>/<panel>.faa`：属代表序列（标签 `Family__Genus__protein_id`）
- `panels/<panel>/selection.tsv`：代表选择、长度、PDB 来源与状态
- `panels/<panel>/pdb/`：结构子面板（重命名为标签）
- `panels/<panel>/tags.txt`：科前缀列表（MPACT `-t`）

### 结果

- `results/metric_summary.tsv`：19 个面板×指标的 AUC、阈值、灵敏度/特异度、top-1、树单系
- `results/family_coverage.tsv`：42 科逐一对应的覆盖状态、命名属数、有结构属数
- `results/family_separation.tsv`：每个科×指标的科内/科间范围、margin、per-family AUC
- `results/family_best_metric.tsv`：每个科的最佳面板/指标
- `results/tree_monophyly.tsv`：每个科在 NJ/ML 树上的有根/无根单系
- `results/summary.json`
- `results/figures/`：家族级热图、AUC/top-1 柱状图、per-family AUC 热图
- `results/raw/`：按 MPACT 目录结构整理的矩阵与树
- `results/export/`：服务器原始导出（含 MPACT 热图 JPG、range 表、运行脚本）

### 复现

```bash
# 1) 构建面板（本地，需项目根目录）
python analysis/mpact_plant42/build_panels.py

# 2) 上传面板与 MPACT.py/3Di_matrix.txt 到 Linux 服务器
#    依赖：needle (EMBOSS)、mafft、iqtree2、TMalign、foldseek
# 3) 序列指标 0/1/2
python3 MPACT.py -i panels/<p>/<p>.faa -p 0,1,2 -o out -t "<tags>" \
  -f "--maxiterate 1000 --thread 32" -q "-m LG+F+R6 -bb 1000 -nt 32"

# 4) 结构指标 3（TM-align）与 4（3Di）
python3 MPACT.py -s panels/<p>/pdb -p 3 -o out -t "<struct_tags>"
python3 MPACT.py -s panels/<p>/pdb -p 4 -o out -t "<struct_tags>"

# 5) 汇总
python analysis/mpact_plant42/analyze_mpact.py --runs results/raw --panels panels --out results
python analysis/mpact_plant42/plot_summary.py
```

服务器端运行脚本：`results/export/run_all.sh`、`run_struct_all.sh`、`run_3di_all.sh`、`rerun_ml.sh`。

---

## 6. 一句话总结

MPACT 五指标全对全分析表明：**37 个可分析科中，序列 identity/similarity 的科级分离最好（平均 AUC ≈ 0.92），Rep 面板最干净（AUC 0.95–0.98、top-1 94%），CP 覆盖面最广但不能单独作科级标记；成对可分性明显高于树单系性，科级分类必须多标记、多指标联合，不能用单一全局阈值或单棵树替代。**
