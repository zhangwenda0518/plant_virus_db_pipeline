# 植物病毒蛋白结构资产总览（2026-11-20）

> 本文是 2026-11-20 的快照，重点补充两件事：
> 1. 在线对接页“有的有病毒名、有的只有编号”的原因与修复；
> 2. 把本地资产、服务器上线资产、两套覆盖口径放在一张表里对齐。
>
> 更细的逐目录盘点、归档与服务器瘦身记录见
> [`PROTEIN_STRUCTURE_INVENTORY_20261118.md`](PROTEIN_STRUCTURE_INVENTORY_20261118.md)。

## 0. 一句话结论

- 本地结构资产约 **22.5 GB**；服务器按“每物种×蛋白家族只留 1 个最优”瘦身后约 **6.3 GB**。
- **UniProt B 线 4,810 条**：**4,621 条（96.1%）** 至少有一种结构；**189 条零覆盖**，全部 >2,000 aa 的多聚蛋白。
- **基因组 A 线 29,044 条 CDS**：**24,663 条（84.9%）** 有模型；去重为 **11,017 个唯一蛋白**后 **8,204 个（74.5%）** 有结构，**2,813 个仍缺**。
- 在线对接页的 3,717 条受体 = **77 PDB + 203 AFDB + 3,437 Modeller**；修复前只有 **240 条（6.5%）** 显示病毒名，现已 **3,717/3,717 全部带名**。
- 但对接目录里 **1,406 条（37.8%）是 Chlorovirus（绿藻病毒）**，不属于陆生植物病毒口径；且目录尚未纳入 RVPSD/AF3/ESMFold2/VAD/SELF 的最优模型。

## 1. 两套口径先分清

| 口径 | 宇宙 | 计数单位 | 当前数 |
|---|---|---|---:|
| **B 线：UniProt** | 病毒宿主必须含陆生植物（taxid 35493） | UniProt 蛋白记录 | **4,810** |
| **A 线：基因组 CDS** | 参考基因组/毒株的 CDS | CDS 记录 | **29,044** |
| A 线去重 | 50% 聚类代表 | 唯一蛋白 | **11,017** |
| 页面/选优 | 物种 × 蛋白家族 | 蛋白组 | **23,118**（3,831 物种） |

> 同一条病毒蛋白可能在 B 线以 UniProt 记录出现、在 A 线以多个毒株 CDS 出现；
> “4,810”“29,044”“11,017”“23,118”不能直接相加或互相替换。

## 2. 本地库存（按来源）

| 来源 | 目录 | 文件/模型数 | 大小 | 说明 |
|---|---|---:|---:|---|
| PDB 实验结构 | `15.../structures_pdb` | **218** 个 mmCIF | 554 MB | 218 个唯一 PDB ID；80 个 UniProt 蛋白有 PDB 交叉引用 |
| AlphaFold DB | `15.../structures_alphafold` | **435** 个 mmCIF | 182 MB | 435 个 UniProt 蛋白 |
| BFVD（同源簇代表） | 无本地坐标 | 4,366 条索引 | — | 仅索引/引用，文件需从 BFVD 获取 |
| RVPSD AF2 全长 | `14.../structures_fullatom` | **14,843** 个 PDB | 4.0 GB | 第三方 AF2 模型，含 pLDDT |
| RVPSD 候选补量 | `14.../structures_fullatom_candidates` | 4,481 | 1.6 GB | 补覆盖 |
| RVPSD 结构域切片 | `14.../structures_fullatom_domains` | 3,250 | 599 MB | CDD/foldseek 切片 |
| RVPSD vpSAT | `14.../structures_fullatom_vp` | 2,909 | 414 MB | ESMFold 全原子 |
| RVPSD AFDB 补充 | `14.../structures_fullatom_afdb` | 260 | 110 MB | — |
| RVPSD CA-trace | `14.../structures` | 17,918 | 614 MB | 13,475 全长 + 4,443 切片/衍生 |
| VAD 单体 | `14.../structures_vad` | **2,033** | 455 MB | 含 265 个 RVPSD 对照 |
| VAD 二聚体 | `14.../structures_vad_dimers` | 2,009 | 795 MB | 独立二聚体展示 |
| AF3 hx（自建） | `15.../structures_selffold` | 3,395 cif / 3,394 条预测 | 8.8 GB | confidences/ranking json/csv |
| Modeller 同源 | `15.../structures_homology` | **16,564** pdb + 16,564 dope | 2.7 GB | 成功率 16,564/16,573（99.95%） |
| ESMFold2 | `15.../structures_esmfold2` | **4,116** pdb | 647 MB | 第一批 |
| ESMFold2 第二批 | `15.../structures_esmfold2_batch2` | 253 pdb | 31 MB | 已停 |
| AF3 权重 | `16.fold_web/models` | 1 个 `af3.bin.zst` | 1.0 GB | 解压约 1.07 GB |

**本地合计约 22.5 GB。**

> 30.docking 的受体目录只扫描 `structures_pdb`、`structures_alphafold`、
> `structures_homology` 三个目录；RVPSD、VAD、AF3、ESMFold2、SELF 都没进对接页。

## 3. 服务器上线库存（最优模型）

2026-11-18 按“每病毒种 × 蛋白家族只留 1 个最优”瘦身后：

| 指标 | 数值 |
|---|---:|
| 物种 | **3,831** |
| 蛋白组（物种×蛋白家族） | **23,118** |
| 唯一最优模型文件 | **21,867** |
| 来源记录（含变体） | 53,240 |
| 仅结构域切片、无全长 | 698 组 |
| 因本地缺 AF3 文件被丢弃的物种 | 267 |
| 被丢弃的 AF3 记录 | 3,057 |

各目录保留数：

| 目录 | 文件数 |
|---|---:|
| `14.../structures_fullatom` | 6,937 |
| `14.../structures_fullatom_candidates` | 89 |
| `14.../structures_fullatom_domains` | 443 |
| `14.../structures_fullatom_vp` | 2,565 |
| `14.../structures_fullatom_afdb` | 175 |
| `14.../structures_vad` | 1,926 |
| `15.../structures_esmfold2` | 3,181 |
| `15.../structures_selffold` | 2,834（`.cif.gz`） |
| `15.../structures_homology` | 6,874（3,437 pdb + 3,437 dope） |
| `15.../structures_alphafold` | 203 |
| `15.../structures_pdb` | 77 |

## 4. 覆盖现状

### 4.1 B 线：UniProt 4,810

| 状态 | 数量 | 占比 |
|---|---:|---:|
| 任一结构（含 BFVD/同源） | **4,621** | **96.1%** |
| 自身结构（PDB/AFDB/RVPSD/SELF） | 1,257 | 26.1% |
| 自身结构 + AF3 | 1,288 | 26.8% |
| **零覆盖** | **189** | **3.9%** |

分来源覆盖（同一蛋白可多源）：

| 来源 | 蛋白数 |
|---|---:|
| PDB 实验 | 80 |
| AFDB | 435 |
| RVPSD | 910 |
| BFVD（同源簇代表） | 4,366 |
| SELF（AF3 hx） | 145 |
| AF3（AF Server） | 120 |

189 条零覆盖的构成：

- 全部 >2,000 aa：长度 2,094–3,471，中位 **3,164**；
- 31 条 reviewed，158 条 unreviewed；
- 主要物种：TuMV 90、TSWV 15、GFLV 11、BaYMV 11、MStV 7、PVA 6；
- 都是整链折叠不可行的多聚蛋白，需要先做结构域切分。

### 4.2 A 线：基因组 CDS

| 口径 | 总数 | 有结构 | 缺 |
|---|---:|---:|---:|
| 全部 CDS | 29,044 | 24,663（84.9%） | 4,381 |
| **唯一蛋白（50% reps）** | **11,017** | **8,204（74.5%）** | **2,813（25.5%）** |

2,813 个缺口的长度分布：

| 长度 | 数量 | 可用通道 |
|---|---:|---|
| ≤400 aa | 1,543 | ESM Atlas（免费 API） |
| 401–770 aa | 486 | ESMFold2/GPU 服务 |
| 771–1,000 aa | 164 | AF3/ColabFold |
| >1,000 aa | 620 | AF3/ColabFold/Modeller |

按注释类型（唯一蛋白口径）：named 2,377、putative 233、hypothetical 200、无名称 3。
**缺口主体是有功能名的蛋白，不是 hypothetical 垃圾。**

### 4.3 物种级

| 口径 | 总数 | ≥1 结构 | 零结构 |
|---|---:|---:|---:|
| ref taxid | 6,698 | 5,052 | 748 |
| canonical species（有 CDS） | 4,507 | 3,854 | 653 |

## 5. 在线对接页的 3,717 条受体

### 5.1 组成

| 来源 | 条数 | 占比 | 说明 |
|---|---:|---:|---|
| PDB 实验 | 77 | 2.1% | 实验解析结构 |
| AFDB | 203 | 5.5% | AlphaFold DB 现役模型 |
| Modeller 同源 | **3,437** | **92.5%** | 基因组 A 线最优同源模型 |
| **合计** | **3,717** | 100% | 912 个物种名称 |

物种级：

| 指标 | 数值 |
|---|---:|
| 有 PDB 的物种 | 56 |
| 有 AFDB 的物种 | 81 |
| 有 Modeller 的物种 | 821 |
| 只有 Modeller 的物种 | 801 |
| 只有 AFDB 的物种 | 43 |
| 只有 PDB 的物种 | 25 |

### 5.2 为什么之前有的有名字、有的只有编号

修复前的线上 API 统计：

| 来源 | 总数 | 有病毒名 | 裸编号 | 原因 |
|---|---:|---:|---:|---|
| AFDB | 203 | 203 | 0 | accession 单值，匹配正常 |
| PDB | 77 | 37 | **40** | `pdb_ids` 是分号分隔，服务端却按逗号切分 |
| Modeller | 3,437 | **0** | **3,437** | 文件名解析错误 + 这批 A 线模型不在 UniProt 索引里 |
| **合计** | **3,717** | **240（6.5%）** | **3,477（93.5%）** | — |

截图里的 `1A34 / 1AUY / 1BMV / 1CWP / 1E57 / 1EI7 / 1F15 / 1JS9 / 1L2M / 1LVB`
全部属于 PDB 的 40 条“假裸编号”：它们在 `structures_index.tsv` 里都有
`organism/entry`，只是多个 PDB ID 用 `;` 分隔（如 `2HWT;6H8O`），
`app.py` 用 `.split(',')` 切不开，导致整串 `2HWT;6H8O` 当成一个 ID 去匹配文件。

Modeller 的 3,437 条则是另一类问题：

- 文件名是 `AB000842.1_prot_BAA24790.1_1.pdb`，服务端用 `.split('_1.')` 取 ID，
  得到的是整段 `AB000842.1_prot_BAA24790.1`，不是蛋白 ID；
- 这批模型来自基因组 A 线（每个物种×蛋白家族的最优 Modeller 模型），
  不在 UniProt B 线的 4,810 条索引里，所以按 `protein_ids` 也查不到。

### 5.3 已做的修复（2026-11-20，已上线）

1. **分隔符**：`pdb_ids` / `protein_ids` 改为 `re.split(r'[;,]', ...)`。
2. **统一标签源**：从 `14.../webapp/data/structures_best.json` 建
   `文件名 → (病毒种, 产物名)` 映射；该文件覆盖服务器上全部 21,867 个最优模型，
   对 77 PDB + 203 AFDB + 3,437 Modeller **命中率 100%**。
3. **同源模型 ID**：用 `_prot_([^_]+)_\d+` 提取 GenBank 蛋白 ID 作显示 ID，
   内部 `id` 用完整文件名保证唯一，下载时用原始文件名。
4. **前端**：列表第一行显示病毒种，第二行显示 `编号 · 产物名`；
   搜索也支持产物名（如 `polymerase`、`coat protein`）。
5. **3Dmol 本地化**：脚本从 `https://3dmol.org/build/3Dmol-min.js` 改为站内
   `/lib/3dmol/3Dmol-min.js`，避免网络受限时 3D 视图报 `$3Dmol is not defined`。

线上验证：

```text
1A34  -> Satellite tobacco mosaic virus · 1A34 · COAT_STMV
1A6C  -> Tobacco ringspot virus · 1A6C · CAPSD_TRSV
BAA24790.1 -> Sweet potato vein mosaic virus · BAA24790.1 · polyprotein
```

无头浏览器实测：3,717 条全部有病毒名；选 PDB 受体落盘 `1A34.cif`，
选同源模型落盘 `AB000842.1_prot_BAA24790.1_1.pdb`，无 JS 报错。

### 5.4 仍然存在的问题

1. **非植物污染**：9 个 Chlorovirus 物种贡献 **1,406 条（37.8%）**，
   另有约 60 条人/昆虫/命名不一致的记录。Chlorovirus 是绿藻病毒，
   不属于本库“陆生植物宿主”口径。
2. **对接目录没有纳入最优模型全量**：服务器上还有 RVPSD 6,937、AF3 10,151、
   ESMFold2 3,181、VAD 1,926、SELF 2,834 个最优文件，对接页只扫了 3 个目录。
3. **同一蛋白多来源未去重**：3,717 条是“文件条数”，不是 3,717 个唯一蛋白；
   按 `物种 × 产物` 去重后约 2,466 组。
4. **本地 16,564 个 Modeller 模型只有 68.3% 能通过基因组表补出物种名**，
   剩余 5,251 个是未匹配的 GenBank/RefSeq 记录（含非植物、旧版本、命名差异）；
   但服务器上的 3,437 个最优模型 100% 在 `structures_best.json` 里有标签。

## 6. 数据质量问题清单（按影响排序）

1. **对接页物种范围**：先过滤 Chlorovirus/人病毒等非植物记录，否则“植物病毒对接”
   会被 1,400 多条绿藻病毒模型淹没。
2. **对接页来源覆盖不全**：应把 `structures_best.json` 作为唯一选优入口，
   按 `url` 暴露 RVPSD/AF3/ESMFold2/VAD/SELF，而不是只 glob 三个目录。
3. **15 索引与磁盘脱节**：索引 2,209 条 HOMOLOGY 记录没有文件映射；
   磁盘 16,564 个 Modeller 模型是另一批 ID，只有 85 个能按 `protein_ids` 匹配。
4. **15 webapp 数据仍是 2026-10-16**：own/any/none 还是 1,254/4,587/223，
   当前应为 1,257/4,621/189；viewer 未接 ESMFold2/HOMOLOGY/AF3。
5. **AF3 文件缺口**：3,057 条 AF3 记录本地无文件；服务器 `structures_af3` 的
   10,151 个 `.cif.gz` 未纳入 best 索引，导致 267 个物种被丢弃。
6. **189 条 B 线零覆盖**全是 >2,000 aa 多聚蛋白，需要结构域切分后再预测。
7. **2,813 个 A 线唯一蛋白仍缺结构**；缺口主体是有功能名的蛋白。
8. **698 组只有结构域切片**，尚未做“最优部位拼接”。
9. **非植物污染**：A 线索引里还有 Chlorovirus、Paenilisteria（细菌）等，
   页面口径需要显式过滤或分组。

## 7. 建议优先级

1. **对接页物种过滤**：按宿主/分类学白名单剔除 Chlorovirus 等非陆生植物病毒；
   预计从 3,717 条降到约 2,300 条。
2. **对接页接 best 全量**：用 `structures_best.json` 的 `url` 作为受体来源，
   一次纳入 RVPSD/AF3/ESMFold2/VAD/SELF，按 `物种×产物` 去重。
3. **重建 15 索引**：修 HOMOLOGY 幽灵行，补 Modeller/ESMFold2/AF3 文件映射，
   更新 webapp 统计与 viewer。
4. **补 A 线缺口**：484 taxid / 750 基因组 / 2,397 条 CDS；先跑 ≤400 aa 的 1,543 条。
5. **处理 189 条多聚蛋白**：按结构域切分后分别预测/对接。
6. **把服务器 AF3 纳入选优**：解压/索引 10,151 个 AF3 模型，恢复 267 个被丢弃物种。

## 8. 相关文件

| 文件 | 用途 |
|---|---|
| `15.../structures_index.tsv` | 蛋白级结构总索引（9,618 行：4,810 UniProt + 4,808 基因组） |
| `14.../webapp/data/structures_index.json` | 原始合并索引（4,252 物种 / 53,240 条，未去重） |
| `14.../webapp/data/structures_best.json` | 最优索引（3,831 物种 / 23,118 组 / 50,172 候选） |
| `14.../webapp/data/best_selection_audit.tsv` | 每组候选数、最优来源、pLDDT、是否全长 |
| `17.genome_proteome/coverage_audit_full.tsv` | A 线 50% 聚类代表台账 |
| `docs/data/Plant_Virus_proteins.faa` | A 线蛋白序列与 `[protein=...]` 产物名 |
| `docs/data/Plant_Virus_Info.full.tsv` | 基因组 accession → 物种/宿主/分类 |
| `docs/PROTEIN_STRUCTURE_INVENTORY_20261118.md` | 11-18 逐目录详细盘点与归档记录 |
| `30.docking/server_deploy/app.py` | 对接服务；`_build_receptor_catalog` 负责受体目录 |
