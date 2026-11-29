# 植物病毒蛋白结构资产盘点（2026-11-18）

> 口径提醒：本项目同时存在 **记录数 / 唯一 accession / 唯一序列 / 50% 聚类代表 / 蛋白家族** 五种计数，
> 本表每处都标注用的是哪一种，避免再把“331 条记录”当成“331 个蛋白”。

## 0. 一句话

- 本地结构资产约 **22.5 GB**；服务器瘦身后约 **6.3 GB**（磁盘 6.6 GB 可用）。
- UniProt B 线：**4,621 / 4,810 = 96.1%** 有至少一个结构；189 条零覆盖全是 >2,000 aa 多聚蛋白。
- 基因组 A 线：29,044 条 CDS 中 **24,663（84.9%）** 有模型；去重成 **11,017 个唯一蛋白**（50% 聚类代表）后 **8,204（74.5%）** 有结构，**2,813 个还缺**。
- 页面最优索引：**3,831 物种 / 23,118 个蛋白家族组**，服务器只保留 21,867 个最优模型文件（同一蛋白多来源/多毒株已删）。

## 1. 本地模型库存（按来源）

| 来源 | 目录 | 文件数 | 大小 | 覆盖/说明 |
|---|---|---:|---:|---|
| PDB 实验结构 | `15.../structures_pdb` | 219 | 554 MB | 80 个蛋白有 PDB 交叉引用；218 个 cif |
| AlphaFold DB | `15.../structures_alphafold` | 436 | 182 MB | 435 个蛋白有 AFDB 模型 |
| BFVD（同源） | 无本地文件 | — | — | 4,366 个蛋白有 BFVD 簇代表（仅索引/引用） |
| RVPSD AF2 全长 | `14.../structures_fullatom` | 14,846 | 4.0 GB | 14,843 个 PDB + 清单 |
| RVPSD 候选补量 | `14.../structures_fullatom_candidates` | 4,482 | 1.6 GB | 4,481 个 PDB |
| RVPSD 结构域切片 | `14.../structures_fullatom_domains` | 3,251 | 599 MB | 3,250 个 PDB（CDD/foldseek 切片） |
| RVPSD vpSAT | `14.../structures_fullatom_vp` | 2,910 | 414 MB | 2,909 个 ESMFold 全原子 PDB |
| RVPSD AFDB 补充 | `14.../structures_fullatom_afdb` | 260 | 110 MB | 260 个 PDB |
| RVPSD CA-trace | `14.../structures` | 17,918 | 614 MB | 13,475 全长 + 4,443 切片/衍生 |
| VAD 单体 | `14.../structures_vad` | 2,034 | 455 MB | 2,033 个单体（含 265 个 RVPSD 对照） |
| VAD 二聚体 | `14.../structures_vad_dimers` | 2,010 | 795 MB | 2,009 个二聚体 |
| AF3 hx（超算） | `15.../structures_selffold` | 10,370 | 8.8 GB | 3,395 个 cif + confidences/ranking json/csv；3,394 条预测 |
| Modeller 同源 | `15.../structures_homology` | 33,128 | 2.7 GB | 16,564 个 pdb + 16,564 个 dope；成功 16,564/16,573（99.95%） |
| ESMFold2 | `15.../structures_esmfold2` | 4,117 | 647 MB | 4,116 个 pdb + results.tsv |
| ESMFold2 第二批（已停） | `15.../structures_esmfold2_batch2` | 255 | 31 MB | 253 个 ok（≤400 aa 缺失蛋白，已停） |
| AF3 权重 | `16.fold_web/models` | 1 | 1,020.5 MB | `af3.bin.zst`（解压约 1.07 GB） |

**本地合计约 22.5 GB**（14 模块约 8.6 GB + 15 模块约 12.9 GB + AF3 权重约 1.0 GB）。

### 预生成但未跑/未入库的输入

| 输入 | 数量 | 状态 |
|---|---:|---|
| `alphafast_input/json/` | 365 个 AF3-dialect JSON | 已生成，未跑（AF3/AlphaFast 通道） |
| `colabfold_input/batch_normal/` | 3,394 个 FASTA | 已生成；未见独立 ColabFold 结果（selffold 实为 AF3 hx 输出） |
| `colabfold_input/fold_manifest.tsv` | 3,698 行 | 待预测清单（含 BFVD-only） |
| `docs/data/missing_reps.faa` | 2,813 条 | 当前真正缺结构的唯一蛋白（50% reps） |

## 2. 索引与台账（哪个文件是什么口径）

| 文件 | 行数/规模 | 口径与用途 |
|---|---:|---|
| `15.../structures_index.tsv` | 9,618 | **4,810 UniProt + 4,808 基因组 CDS**；每蛋白一行，来源字段见下 |
| `14.../webapp/data/structures_index.json` | 4,252 物种 / 53,240 条 | 原始合并索引（RVPSD/VAD/AF3/ESMFold2/Modeller/AFDB/PDB），**未去重** |
| `14.../webapp/data/structures_best.json` | 3,831 物种 / 23,118 组 / 50,172 候选 | 每物种×蛋白家族 1 个最优；含 variants（本地版） |
| `14.../webapp/data/virus_sequence_audit.tsv` | 3,831 物种 | 50,170 记录 / 46,570 唯一 accession / 39,345 唯一序列 / 23,333 个 90% 簇（3,818 物种已算，13 个大种未算） |
| `14.../webapp/data/species_coverage.tsv` | 4,526 行 | 物种级 CDS 覆盖（含 UNMAPPED） |
| `14.../webapp/data/best_selection_audit.tsv` | 23,118 行 | 每组候选数、最优来源、pLDDT、是否全长 |
| `14.../webapp/data/best_dropped_species.tsv` | 267 行 | 因本地缺 AF3 文件未进 best 的物种 |
| `17.genome_proteome/coverage_audit_full.tsv` | 11,017 reps | A 线 50% 聚类代表台账：homolog 979 / own 3,313 / both 126 / covered 4,166（ESMFold2 之前） |
| `docs/data/ref_no_cds_taxids.tsv` | 898 taxid | ref 中无 CDS 的 taxid，含 NCBI 探测结果与 verdict |
| `docs/data/ref_missing_cds_probe.tsv` | 1,229 基因组 | 逐个 NCBI `efetch fasta_cds_aa` 探测：750 有 CDS / 479 无 |
| `docs/data/ref_complete_missing_cds.tsv` | 488 基因组 | complete 但当前蛋白 FASTA 缺 CDS 的清单 |

### `15.../structures_index.tsv` 来源展开

| 来源 | 蛋白数 |
|---|---:|
| BFVD（同源簇代表） | 4,366 |
| ESMFold2 | 4,116（其中 1,517 同时有 Modeller） |
| Modeller 同源 | 2,209（692 仅 Modeller + 1,517 与 ESMFold2 重叠） |
| RVPSD AF2 | 910 |
| AFDB | 435 |
| PDB 实验 | 80 |
| AF3（AF Server） | 120 |
| SELF（AF3 hx/自建） | 145 |
| **无任何来源** | **189** |

### `14.../structures_best.json` 最优来源

| 最优来源 | 蛋白组数 |
|---|---:|
| RVPSD | 10,209 |
| AF3 | 4,085 |
| Modeller | 3,437 |
| ESMFold2 | 3,181 |
| VAD | 1,926 |
| AFDB | 203 |
| PDB | 77 |
| **合计** | **23,118**（698 组只有结构域切片，标为 partial） |

## 3. 覆盖现状

### B 线：UniProt 4,810

| 状态 | 数量 | 占比 |
|---|---:|---:|
| 自身结构（PDB/AFDB/RVPSD/SELF） | 1,257 | 26.1% |
| 任一结构（含 BFVD） | **4,621** | **96.1%** |
| 零覆盖 | **189** | 3.9% |

189 条全部 >2,000 aa（2,094–3,471，中位 3,164），31 条 reviewed，51 个种；TuMV 90、TSWV 15、GFLV 11、BaYMV 11。

### A 线：基因组 CDS

| 口径 | 总数 | 有结构 | 缺 |
|---|---:|---:|---:|
| 全部 CDS | 29,044 | 24,663（84.9%） | 4,381 |
| **唯一蛋白（50% reps）** | **11,017** | **8,204（74.5%）** | **2,813（25.5%）** |

2,813 个缺口的长度分布：

| 长度 | 数量 | 可用通道 |
|---|---:|---|
| ≤400 aa | 1,543 | ESM Atlas（免费 API） |
| 401–770 aa | 486 | ESMFold2/GPU 服务（ESM Atlas 上限 400） |
| 771–1,000 aa | 164 | AF3/ColabFold |
| >1,000 aa | 620 | AF3/ColabFold/Modeller |

### 蛋白注释（GenBank 产物名，29,044 个唯一 CDS）

| 注释 | CDS 数 | 占比 | 其中缺结构 |
|---|---:|---:|---:|
| 具体功能名（named） | 24,537 | 84.5% | 3,885 |
| putative / probable | 1,286 | 4.4% | 274 |
| hypothetical | 3,137 | 10.8% | 215 |
| uncharacterized | 19 | 0.1% | 0 |
| 无产物名 | 65 | 0.2% | 7 |
| **合计** | **29,044** | 100% | **4,381** |

唯一蛋白（50% reps）口径的 2,813 个缺口：named 2,377、putative 233、hypothetical 200、无名称 3。
**缺结构的主体是有功能名的蛋白（3,885 / 4,381）**，不是 hypothetical 垃圾。

### 物种/taxid

| 口径 | 总数 | 有 ≥1 结构 | 零结构 | 备注 |
|---|---:|---:|---:|---|
| ref taxid | 6,698 | 5,052 | 748 | 5,800 个 taxid 有 CDS；898 个无 CDS |
| canonical species（有 CDS） | 4,507 | 3,854 | 653 | 5,085 个 canonical 中约 4,507 在 FASTA 有蛋白，其余约 578 无可用 CDS（归一化物种键口径） |

### ref CDS 缺口（898 个无 CDS taxid）

| 类别 | taxid | NCBI 有 CDS（可补抓） | 无 CDS |
|---|---:|---:|---:|
| complete | 270 | 223 | 47（其中 7 个 <1 kb 疑似误标） |
| partial/other | 372 | 227 | 145 |
| satellite | 162 | 34 | 128 |
| viroid | 94 | 0 | 94 |
| **合计** | **898** | **484** | **414** |

→ 可补抓 **484 taxid / 750 基因组 / 2,397 条 CDS**；补完后 protein FASTA 和 11,017/2,813 都会变。

## 4. 服务与页面

| 页面/服务 | 数据 | 状态 |
|---|---|---|
| `14` rvpsd.html（线上） | 3,831 物种 / 23,118 蛋白 | 已部署 best JSON（无 variants）；11 类来源最优 URL 全部 200；Foveavirus mali 8 蛋白 |
| `14` vad.html | 328 物种 / 2,033 单体 + 2,009 二聚体 | 正常；`vad_index.json` |
| `15` atlas（webapp） | 4,810 UniProt | **数据仍是 2026-10-16**（own 1,254 / any 4,587 / none 223）；当前应为 any 4,621 / none 189；viewer 只支持 PDB/AFDB/SELF/RVPSD 路径，未接 ESMFold2/HOMOLOGY/AF3 |
| `16` fold_web | ColabFold 平台 | 本机无 GPU；AF3 权重就位；队列 `fold_jobs.db` 为空；线上仅限 Basic Auth 的有限功能 |
| `26` mpact panels | cp / rdrp / rep / replicase | 134 / 95 / 54 / 44 条选择，使用 `structures_homology` + RVPSD |
| `30` docking | receptor lookup | 从 `15.../structures_index.tsv` 查 PDB→UniProt |
| `23` protein_annotation | 结构入口 | 读 `15.../structures_index.tsv` |

## 5. 已知数据质量问题 / 待处理

1. **`15` 索引 HOMOLOGY 2,209 条指向的文件不存在**（`structures_homology` 里 0 个匹配）；磁盘上 16,564 个 Modeller 模型对应另一批 ID，完全没进 `15` 索引。
2. **AF3 3,057 条记录本地没有文件**；服务器 `structures_af3` 有 10,151 个 `.cif.gz`（944 MB），未纳入当前 best 索引；267 个物种因此被 best 索引丢弃。
3. **`15` webapp 数据过期**（10-16）：own/any/none 仍是 1,254/4,587/223；`build_data.py` 的 `rv` 键重复（reviewed 被 rvpsd_model 覆盖）；viewer 未适配新目录。
4. **家族级 vs CDS 级**：页面 23,118 是“物种×蛋白家族”数；按唯一序列是 39,345，按 90% 簇是 23,333（3,818 物种）。Foveavirus mali 分别是 8 / 317 / 113。
5. **698 个组只有结构域切片**，尚未做“最优部位拼接”。
6. **31 条 AF3-only B 线记录的 `_fold.zip` 本地缺失**。
7. **非植物污染**：Paenilisteria weihenstephanensis（细菌，3,167 CDS / 2,022 best 蛋白）、Chlorovirus/ranavirus/varicellovirus 等仍在索引中。
8. **`15` 索引 4,808 条 pipeline 行**（ESMFOLD2/HOMOLOGY）与 4,810 条 UniProt 行混在一起，覆盖面板按空 organism 会多出一个物种键。

## 6. 磁盘与归档

| 项 | 大小/数量 |
|---|---|
| 本地结构资产 | 约 22.5 GB |
| 服务器结构资产（瘦身后） | 约 6.3 GB；磁盘 6.6 GB 可用（86%） |
| 服务器删除（2026-11-18） | 58,476 个文件 / 6.71 GB |
| 服务器保留最优模型 | 21,867 个文件 |
| 本地归档 `_archive/structures_variants_20261118` | 5.3 GB 逻辑大小（硬链接）+ manifest + keep/delete 清单 |
| 本地归档 `_archive/structures_homology_orphans_20261118` | 837 MB + 192 MB tar（2,012 个孤儿 Modeller 模型） |

服务器瘦身细节见 `deploy/STRUCTURES_PRUNE_20261118.md`。

## 7. 建议优先级

1. **补 CDS 缺口**：484 taxid / 750 基因组 / 2,397 条 CDS，补进 `Plant_Virus_proteins.faa` 后重算 A 线总数与唯一蛋白数。
2. **继续缺失预测**：先跑完 ≤400 aa 的 1,543 条（当前 batch2 已出 253 条，剩余 1,290）；401–770 的 486 条需要 ESMFold2/GPU 服务；≥771 的 784 条走 AF3/ColabFold/Modeller。
3. **重建 `15` atlas**：修 HOMOLOGY 幽灵行、接 Modeller/ESMFold2/AF3、更新 stats/viewer，消除 223→189 的过期读数。
4. **把服务器 `structures_af3` 纳入选优**：解压/索引 10,151 个 AF3 模型，恢复 267 个被丢弃物种，再删除非最优。
5. **合并切片**：698 个 partial 组用同种全长模板做“最优部位拼接”。
6. **范围过滤**：把细菌/藻类/动物病毒从“植物病毒”页面摘出或单独分组。
