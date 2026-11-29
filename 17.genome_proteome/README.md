# 17. genome_proteome — 基因组蛋白宇宙（9,022 基因组的结构覆盖总账）

> 口径对齐产物：此前 15 模块的 4,810 条蛋白是 **UniProt 收录口径**（模式毒株为主），
> 与 2 号模块的 **9,022 条病毒基因组** 不是一套体系。本模块从基因组出发重建蛋白宇宙，
> 回答"给 9,022 条基因组的全部蛋白建结构库，还差多少"。

## 生成链路（2026-10-06/07）

```
9,022 条基因组 (docs/data/Plant_Virus_Ref.fasta, header=NCBI accession)
  → NCBI efetch rettype=fasta_cds_aa 批量拉取官方注释蛋白（226 批×40，断点续传）
    → 29,059 条蛋白（覆盖 8,091 基因组；其余 ~480 条为类病毒/无注释记录，不编码蛋白）
      → MMseqs2 easy-cluster 50% id / cov 0.8
        → 11,017 个结构代表（90% 档 20,550 几乎不省，弃用）
```

- 蛋白全库（本地）：`docs/data/Plant_Virus_proteins.faa`（16.9MB）
- 聚类产物（hx 站生成后回传）：`cluster50_rep_seq.fasta` / `cluster50_cluster.tsv`（90% 档同前缀）

## 五路结构对账（11,017 代表）

| 路 | 方式 | 命中 |
|---|---|---|
| RVPSD（14 模块，24,606 条） | protein_id ↔ GenBank 文件名直配 | **675** |
| PDB / AFDB / BFVD | 代表 vs UniProt 4,810 序列比对（≥90% id, cov 0.8，仅 320 代表可映射）继承 | 10 / 132 / 152 |
| **有结构代表** | | **969（8.8%）** |
| **结构缺口** | | **10,048 代表（91.2%）** |

明细：`coverage_report.tsv`；比对：`rep_vs_uniprot.m8`；代表清单：`reps50_with_pid.tsv`。

说明：
- 代表的 header 即 NCBI protein_id（如 `NC_004324.3_prot_NP_861410.1_4`），与 RVPSD（GenBank
  体系）天然可对账；BFVD API 仅收 UniProt accession，故只能经 UniProt 同源继承。
- 簇成员不需要单独预测：代表结构可对簇成员同源建模覆盖。

## 算力实测（2026-10-06/07，预算依据）

| 环节 | 平台 | 实测 |
|---|---|---|
| MSA search（2303aa vs small_bfd 2,200 万库） | hx 站 mmseqs CPU 16 核 | ~20 min/条（4 库） |
| MSA search（同库） | 昆山 4090 mmseqs-linux-gpu | **无优势**：CPU 格式库流式搬运 IO 拖死（10-13 min/单库），无 GPU 索引生成入口，24GB 装不下完整索引 → 实例关机止损 |
| 推理（2303aa，BW 卡 triton） | hx 站 AF3 容器 | 16.5 min/条 |

GPU-MSA 的正确路径：Modal Option A（RomeroLab 托管 1.2TB prebuilt GPU 索引，`--msa-only`
估 $0.1-0.5/条；端点国内实测可达，需 Modal 账号+国际卡）或 hx 站提额。

## 批量预算（10,048 缺口代表）

| 方案 | 全流程耗时 | 成本 |
|---|---|---|
| hx 站现状（16 核=1 worker） | ~279 天 | 免费 |
| hx 站提额 128 核（8 worker） | **~35 天** | 免费 |
| hx 提额 + Modal MSA（推理仍 hx） | ~15-18 天（推理成瓶颈） | MSA 几百刀 |
| 8×4090 租卡 | ~2-4 周（若 GPU-MSA 索引问题解决） | ~¥2000 |

## 与 15 模块的关系

15 模块（UniProt 4,810）是本模块的**子集近似**：11,017 代表中仅 320 个与 UniProt 植物病毒
蛋白 ≥90% 同源。15 号模块的四路对账与 webapp 保留（UniProt 口径展示），全库口径以本模块为准。
