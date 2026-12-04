# 植物病毒属平均基因组长度（节段 / 非节段分口径）

- 生成日期：2026-11-11
- 数据源：`docs/data/Plant_Virus_Ref.Info.tsv`（9,183 条参考序列）；195 个有 complete 记录的属（212 属中 17 属无 complete 记录）
- 脚本：`oneoff_scripts/genus_length_v3.py`
- 输出：`docs/data/genus_length_summary.tsv`；API 数据集 `taxonomy.genus-length`

## 口径

**非节段属**：`NonSegmented_*` 且 complete 的记录，`Length` 即全基因组。
- n=2,826 条，145 属有数据。

**节段属**（两条口径都给）：
- **段级**：每条 complete Segmented_* 记录即一个 segment；给出平均/中位/最小/最大段长。
- **基因组级**：按物种 × 段核心名分组，每组取最大长度作为该段代表（同物种同段多分离物取 max，避免重复计数），求和为该物种估计全基因组长度；属内物种取平均/中位/最小/最大。
- n=3,134 条段记录，53 属有物种级求和。

**段核心归一规则**（求和口径专用，`oneoff_scripts/genus_length_v3.py` 的 seg_core）：
- 剔除：accession 样式段名（NC_002050.1、L14460）、注释性段名（含 `;`/`(`）、PATHOGROUP/CP/HSP70、裸 RNA、功能命名（RNA-CP/TGB/rep）、卫星段名（Betasatellite/Alphasatellite/DNA-beta/alpha 等）；
- 归一：`RNA3a` 变体后缀并入数字核心；`RNA1`/`S1`/`DSRNA1` 并到数字核心 N1..N；`DNA-U1`/`DNA U1`/`DNA-U1*` 并到 DNAU1；BBTV-R → DNA-R；Begomovirus 的 I/1→A、2→B、DNA-U* 剔除（非 ICTV 基因组组分）；
- 物种内合并：L/M/S 与 RNA1/2/3 并存时 L→N1/M→N2/S→N3；**数字命名与 DNA-* 命名并存时保留 DNA-\* 套**（如 Babuvirus musae 的 RNA1-6 + DNA-R/M/C/S/N/U 是同一基因组两套命名）；
- Cofodevirus DNA-R 无段标签，按标题 `alphasatellite R` 补 DNAR；DNA-S.1/S.2 并为 DNAS（ICTV 三分体）。

**排除**：partial 记录（`_Partial_taxid`/`_Other_Partial`/`_CDS_Fragment`）不参与任何长度统计；属级 NonSegmented 属的 Seg_* 统计置空（Seg_Seqs 保留作噪声计数，Potyvirus noise:5 records 等）。

## 结果总览

| 口径 | 属数 | 说明 |
|---|---:|---|
| 非节段（有 complete 数据） | 145 | 类病毒属 247–366 bp，普通非节段属 2.6–17.8 kb |
| 节段（有物种级求和） | 53 | 基因组均值 3.2–27.6 kb，段数/物种 1.5–12 |

### 非节段属 top（按平均长度）

| 属 | 科 | 平均 | 范围 | n |
|---|---|---:|---|---:|
| Bluvavirus | Closteroviridae | 17,798 | 17,798 | 1 |
| Olivavirus | Closteroviridae | 17,740 | 16,516–19,035 | 4 |
| Velarivirus | Closteroviridae | 17,091 | 16,404–17,664 | 9 |
| Closterovirus | Closteroviridae | 15,699 | 5,979–19,333 | 27 |
| Ampelovirus | Closteroviridae | 15655 | 12,971–21,087 | 28 |
| Alphaendornavirus | Endornaviridae | 14,429 | 12,154–17,635 | 17 |

> 非节段最短的是类病毒属：Avsunviroid 247 / Cocadviroid 260 / Coleviroid 294 / Hostuviroid 305 / Apscaviroid 333 / Elaviroid 335 / Pospiviroid 366 / Pelamoviroid 422 bp。

### 节段属 top（按物种级全基因组平均）

| 属 | 科 | 全基因组平均 | 范围 | 段数/物种 | n |
|---|---|---:|---|---:|---:|
| Fijivirus | Spinareoviridae | 27,592 | 21,212–29,339 | 9.2 | 5 |
| Oryzavirus | Spinareoviridae | 25,786 | 1 种 | 10.0 | 1 |
| Phytoreovirus | Sedoreoviridae | 25,276 | 24,839–25,713 | 12.0 | 2 |
| Mechlorovirus | Phenuiviridae | 19,674 | 19,269–20079 | 8.0 | 2 |
| Tenuivirus | Phenuiviridae | 17,041 | 7,637–25,142 | 4.3 | 9 |
| Crinivirus | Closteroviridae | 16,563 | 15,311–17,630 | 2.1 | 15 |
| Orthotospovirus | Tospoviridae | 16,144 | 3,006–17,331 | 2.9 | 36 |
| Higrevirus | Kitaviridae | 15,020 | 14,702–15,339 | 3.0 | 2 |
| Blunervirus | Kitaviridae | 14,599 | 14,153–15,084 | 4.0 | 4 |
| Dichorhavirus | Rhabdoviridae | 13,461 | 12,497–18,734 | 2.1 | 8 |

### 双口径属

- **Begomovirus**：非节段口径（单分体物种）2,741 bp；节段口径（双分体物种全基因组）**4,091 bp**（2,566–8,104），段数 1.5（1–3，含少量双分体+额外组件的物种）。单分体/双分体并存是属级均值 4,091 偏高的原因；物种级拆分见 `begomovirus_component_evidence.tsv`。
- **Tobravirus**（节段属）有 1 条 NonSegmented_Complete 记录（6,813 bp），NonSeg 列保留。
- **Potyvirus**（非节段属）的 5 条 Segmented 记录为噪声（BCMV pathogroup/误标 DNA-B），Seg_* 统计置空并标 `noise:5 records`。

## 段数口径说明

`Seg_SegmentsPerSpecies_*` 是**本地收录的 distinct 段核心数**，不是 ICTV 真实段数：
- 采样缺失会低估（Ilarvirus 2.8、Babuvirus 4.7、Fijivirus min 6 段物种仅收录部分段）；
- 归一规则处理了大部分跨风格重复；Babuvirus musae 的 RNA1-6 + DNA-R/M/C/S/N/U 双命名已按"保留 DNA-\* 套"处理为 6 段；
- Pomovirus solani 的功能命名段（RNA-CP/TGB/rep）无法对齐编号段，剔除后该物种按 3 段计（真实 5 段）。

## 输出与查询

- `docs/data/genus_length_summary.tsv` — 195 属 × 27 列（两口径统计 + 噪声标记）
- API：`GET /api/v1/taxonomy/genus-length?segmentation=Segmented&sort=seg_genome_avg_len&order=desc`
- 脚本：`oneoff_scripts/genus_length_v3.py`（月更后重跑即可刷新）
