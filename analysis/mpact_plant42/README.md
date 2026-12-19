# analysis/mpact_plant42 — 42 个植物病毒科的 MPACT 多指标分析

本目录用 [gruberlab/mpact](https://github.com/gruberlab/mpact) 对植物病毒 42 科基线做属级代表面板的五指标全对全比较（identity、similarity、ML distance、TM-score、3Di）。

- **主报告**：[REPORT.md](REPORT.md)
- **逐面板统计**：`results/metric_summary.tsv`
- **42 科覆盖对照**：`results/family_coverage.tsv`
- **逐科统计**：`results/family_separation.tsv`、`results/family_best_metric.tsv`
- **树单系性**：`results/tree_monophyly.tsv`
- **图**：`results/figures/`
- **原始矩阵/树**：`results/raw/`
- **服务器原始导出（含 MPACT 热图、range 表、运行脚本）**：`results/export/`

## 1. 范围

- 基线：`24.orf_annotation/static_data/reference_cds.tsv` 中 `in_42fam == 1`（20,631 CDS）。
- 42 科中 39 科有 CDS；本分析覆盖 **37 科 / 188 个属级标签（169 个命名属 + 19 个科含未定属标签）**。
- 未覆盖：
  - Pamosaviridae（3 条 17 kDa protein，无跨科同源标记）
  - Tolecusatellitidae（302 条 betaC1 卫星蛋白，无跨科同源标记）
  - 2 个类病毒科、Ourmiaviridae（无 CDS）

## 2. 面板

每个属取 1 条代表蛋白（优先有 PDB，其次最长）：

| 面板 | 标记 | 属 | 科 | 有 PDB |
|---|---|---:|---:|---:|
| `cp` | coat protein | 134 | 33 | 79 |
| `rdrp` | RNA-directed/dependent RNA polymerase | 95 | 26 | 36 |
| `replicase` | replicase（非 RdRP 注释） | 44 | 10 | 14 |
| `rep` | replication-associated protein | 54 | 7 | 35 |

面板文件：

```
panels/<panel>/<panel>.faa        # 序列，标签 Family__Genus__protein_id
panels/<panel>/selection.tsv      # 代表、长度、PDB 来源/状态
panels/<panel>/pdb/               # 结构子面板（重命名为标签）
panels/<panel>/tags.txt           # 科前缀，供 MPACT -t
```

## 3. 方法

- MPACT 五指标：`0` identity、`1` similarity、`2` ML distance、`3` TM-score、`4` 3Di。
- sequence：EMBOSS needle 全局比对；MAFFT `--maxiterate 1000`；IQ-TREE 2 固定 `LG+F+R6`（`-bb 1000`）。
- structure：TM-align 全对全；Foldseek `structureto3didescriptor` + Needle（3Di 矩阵）。
- 统计：
  - same-family AUC（同科 vs 异科配对）；
  - top-1 family accuracy（最近邻是否同科）；
  - per-family AUC（该科 vs 最近邻科）；
  - NJ/ML 树的无根单系（存在一条边把该科全部属与其余属分开）。

## 4. 关键结果

| 指标 | 平均 AUC | 平均 top-1 |
|---|---:|---:|
| identity | **0.918** | 0.755 |
| similarity | 0.914 | **0.769** |
| ml_distance | 0.893 | 0.694 |
| 3di | 0.883 | 0.673 |
| tm_score | 0.870 | 0.725 |

- Rep 面板最干净：AUC 0.949–0.977，top-1 94.4%。
- CP 覆盖最广但科级分辨率最低（AUC 0.870，top-1 67.9%）；Secoviridae/Solemoviridae/Betaflexiviridae 的 CP 科内分化超过科间。
- RdRP identity AUC 0.960 / top-1 71.6%；3Di 仅 0.859 / 44.4%。
- ML distance 在 CP 面板仅 0.792 / 47.8%，不能单独当科级阈值。
- 树单系率：identity 19/45、similarity 17/45、ML 11/44、3Di 6/27、TM 7/21。

详见 [REPORT.md](REPORT.md)。

## 5. 目录

```
analysis/mpact_plant42/
├── REPORT.md                  # 主报告
├── README.md                  # 本文件
├── build_panels.py            # 从 reference_cds + pv_all_cds + PDB 构建面板
├── analyze_mpact.py           # 解析矩阵，AUC/阈值/top-1/单系性
├── plot_summary.py            # 家族级热图、AUC/top-1 柱状图
├── repair_labels.py           # 修复 X/Z→- 误伤的标签（rdrp/replicase）
├── panels/                    # 四个面板
├── results/
│   ├── metric_summary.tsv
│   ├── family_coverage.tsv
│   ├── family_separation.tsv
│   ├── family_best_metric.tsv
│   ├── tree_monophyly.tsv
│   ├── summary.json
│   ├── figures/
│   ├── raw/                   # MPACT 矩阵 + 树（按 runs 目录结构）
│   └── export/                # 服务器导出：矩阵、树、ranges、MPACT 热图、脚本
└── mpact_src/                 # 修复后的 MPACT.py + 3Di_matrix.txt + 补丁说明
```

## 6. 复现

依赖：Linux + EMBOSS `needle`、MAFFT、IQ-TREE 2、TM-align、Foldseek、Python 3.10（Biopython/pandas/seaborn）。

```bash
# 构建面板
python analysis/mpact_plant42/build_panels.py

# 服务器上（示例：cp 面板）
python3 MPACT.py -i panels/cp/cp.faa -p 0,1,2 -o out -t "$(cat panels/cp/tags.txt)" \
  -f "--maxiterate 1000 --thread 32" -q "-m LG+F+R6 -bb 1000 -nt 32"
python3 MPACT.py -s panels/cp/pdb -p 3 -o out -t "<有结构的科>"
python3 MPACT.py -s panels/cp/pdb -p 4 -o out -t "<有结构的科>"

# 汇总
python analysis/mpact_plant42/analyze_mpact.py --runs results/raw --panels panels --out results
python analysis/mpact_plant42/plot_summary.py
```

服务器端完整脚本见 `results/export/run_all.sh`、`run_struct_all.sh`、`run_3di_all.sh`、`rerun_ml.sh`。

## 7. 重要限制

1. **每属 1 条代表**：不能评估属内变异；本报告的“科级”是属代表之间的科内一致性。
2. **37/39 科**：Pamosaviridae、Tolecusatellitidae 无跨科同源标记；类病毒/Ourmiaviridae 无 CDS。
3. **11 个单属科**（Tospoviridae、Fimoviridae 等）无法评估科内多属一致性。
4. **结构为预测/同源模型**（RVPSD/UniProt），不是实验结构。
5. **RdRP TM-align 未完成**（36 结构、630 对、约 3.7 h）；RdRP 结构维度用 3Di 覆盖。
6. **ML 距离**：cp/rdrp 为手工补跑（固定模型、无 bootstrap）；rep/replicase 为 `-bb 1000`。`.mldist` 本身与 bootstrap 无关。
7. 面板构建时将 21 个 `X/Z` 替换为 `-`；影响可忽略，严格复现应从原始 FASTA 重建。
8. MPACT 原版有 4 个路径/调用 bug，已修复；见 `mpact_src/README.md`。
