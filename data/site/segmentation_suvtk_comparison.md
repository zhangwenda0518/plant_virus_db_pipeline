# suvtk segmented_viruses.tsv 与本地节段表的对比

- 生成日期：2026-11-11
- suvtk 文件：`segmented_viruses.tsv`（commit aa4e9a7）
- 本地表：`genus_genome_summary.tsv` / `family_segmentation_summary.tsv`（以本地为准）
- suvtk 口径：ICTV VMR **exemplar isolate** 行；`Virus GENBANK accession` 中冒号数 >1 记为 segmented；`segmented_fraction = segmented / total`；只输出至少有 1 个 segmented 种的分类单元

## 1. 科级对比（46 科）

| 对比结果 | 科数 | 说明 |
|---|---:|---|
| 一致（无节段） | 23 | suvtk 无该科行，本地为非节段 |
| 一致（100%） | 8 | 全科 Segmented，suvtk 比例 100% |
| 一致（Mixed） | 7 | 本地 Mixed，suvtk 0<比例<100% |
| 部分一致（suvtk 低估） | 6 | 本地 Segmented，suvtk 比例 <100% |
| 冲突（误挂 Ourmiavirus） | 1 | Botourmiaviridae |
| suvtk 未收录（误挂） | 1 | Ourmiaviridae |

### 需要关注的科

- **Bromoviridae**：本地 Segmented；suvtk 38/52 = 73.1%；部分一致(suvtk低估)。
- **Partitiviridae**：本地 Segmented；suvtk 42/45 = 93.3%；部分一致(suvtk低估)。
- **Spinareoviridae**：本地 Segmented；suvtk 38/40 = 95.0%；部分一致(suvtk低估)。
- **Aspiviridae**：本地 Segmented；suvtk 5/8 = 62.5%；部分一致(suvtk低估)。
- **Tospoviridae**：本地 Segmented；suvtk 24/28 = 85.7%；部分一致(suvtk低估)。
- **Sedoreoviridae**：本地 Segmented；suvtk 36/44 = 81.8%；部分一致(suvtk低估)。
- **Botourmiaviridae**：本地 NonSegmented；suvtk 3/159 = 1.9%；冲突(误挂Ourmiavirus)。suvtk 1.9%来自Ourmiavirus被误挂在Botourmiaviridae下；以本表NonSegmented为准
- **Ourmiaviridae**：本地 Mixed；suvtk 无本科行（Ourmiavirus 被误挂到 Botourmiaviridae）；以本表 Mixed 为准。

## 2. 属级对比（212 属）

| 对比结果 | 属数 | 说明 |
|---|---:|---|
| 一致（无节段） | 158 | suvtk 无该属行，本地为非节段 |
| 一致（100%） | 35 | 本地 Segmented，suvtk 100% |
| 部分一致（suvtk 低估） | 15 | 本地 Segmented，suvtk 比例 <100% |
| suvtk 未收录 | 4 | 本地 Segmented，suvtk 无行 |

重点属：
- **Alphapartitivirus**（Partitiviridae）：本地 Segmented；suvtk 13/14 = 92.9%；部分一致(suvtk低估)
- **Begomovirus**（Geminiviridae）：本地 Segmented；suvtk 178/464 = 38.4%；部分一致(suvtk低估: 178/464=38.4%)
- **Betapartitivirus**（Partitiviridae）：本地 Segmented；suvtk 16/17 = 94.1%；部分一致(suvtk低估)
- **Comovirus**（Secoviridae）：本地 Segmented；suvtk 13/14 = 92.9%；部分一致(suvtk低估)
- **Crinivirus**（Closteroviridae）：本地 Segmented；suvtk 13/14 = 92.9%；部分一致(suvtk低估)
- **Deltapartitivirus**（Partitiviridae）：本地 Segmented；suvtk 4/5 = 80.0%；部分一致(suvtk低估)
- **Dichorhavirus**（Rhabdoviridae）：本地 Segmented；suvtk 5/6 = 83.3%；部分一致(suvtk低估)
- **Fabavirus**（Secoviridae）：本地 Segmented；suvtk 10/13 = 76.9%；部分一致(suvtk低估)
- **Ilarvirus**（Bromoviridae）：本地 Segmented；suvtk 22/36 = 61.1%；部分一致(suvtk低估)
- **Mersevirus**（Secoviridae）：本地 Segmented；suvtk / = ；suvtk未收录
- **Miraophiovirus**（Aspiviridae）：本地 Segmented；suvtk / = ；suvtk未收录
- **Nepovirus**（Secoviridae）：本地 Segmented；suvtk 39/47 = 83.0%；部分一致(suvtk低估)
- **Oleurovirus**（Geminiviridae）：本地 Segmented；suvtk / = ；suvtk未收录
- **Ophiovirus**（Aspiviridae）：本地 Segmented；suvtk 5/8 = 62.5%；部分一致(suvtk低估)
- **Orthotospovirus**（Tospoviridae）：本地 Segmented；suvtk 24/28 = 85.7%；部分一致(suvtk低估)
- **Sadwavirus**（Secoviridae）：本地 Segmented；suvtk 8/13 = 61.5%；部分一致(suvtk低估)
- **Torradovirus**（Secoviridae）：本地 Segmented；suvtk 9/12 = 75.0%；部分一致(suvtk低估)
- **Trirhavirus**（Rhabdoviridae）：本地 Segmented；suvtk / = ；suvtk未收录
- **Varicosavirus**（Rhabdoviridae）：本地 Segmented；suvtk 2/43 = 4.7%；部分一致(suvtk低估)

## 3. suvtk 中同科但本地未收录的属

共 30 个，全部为动物/真菌/原生生物/土壤宿主，**不并入植物病毒属表**：

- Cryspovirus（Partitiviridae）：宿主 protists:2；suvtk 1/1 = 100.0%
- Gammapartitivirus（Partitiviridae）：宿主 fungi:10；suvtk 8/8 = 100.0%
- Bandavirus（Phenuiviridae）：宿主 invertebrates, vertebrates:7; invertebrates:1; vertebrates:1；suvtk 9/9 = 100.0%
- Beidivirus（Phenuiviridae）：宿主 invertebrates:4；suvtk 1/1 = 100.0%
- Bocivirus（Phenuiviridae）：宿主 fungi:5; invertebrates:1; protists:1；suvtk 4/4 = 100.0%
- Citricivirus（Phenuiviridae）：宿主 invertebrates:1；suvtk 1/1 = 100.0%
- Entovirus（Phenuiviridae）：宿主 soil (S):4; fungi:1；suvtk 1/1 = 100.0%
- Goukovirus（Phenuiviridae）：宿主 invertebrates:11；suvtk 5/5 = 100.0%
- Horwuvirus（Phenuiviridae）：宿主 invertebrates:3；suvtk 3/3 = 100.0%
- Hudivirus（Phenuiviridae）：宿主 invertebrates:1；suvtk 1/1 = 100.0%
- Hudovirus（Phenuiviridae）：宿主 invertebrates:3；suvtk 1/1 = 100.0%
- Ixovirus（Phenuiviridae）：宿主 invertebrates:8；suvtk 3/3 = 100.0%
- Lentinuvirus（Phenuiviridae）：宿主 fungi:4；suvtk 1/1 = 100.0%
- Mobuvirus（Phenuiviridae）：宿主 invertebrates:14；suvtk 4/4 = 100.0%
- Phasivirus（Phenuiviridae）：宿主 invertebrates:10；suvtk 7/7 = 100.0%
- Phlebovirus（Phenuiviridae）：宿主 invertebrates, vertebrates:75; invertebrates:11; vertebrates:2；suvtk 67/67 = 100.0%
- Pidchovirus（Phenuiviridae）：宿主 invertebrates:2；suvtk 2/2 = 100.0%
- Tanzavirus（Phenuiviridae）：宿主 vertebrates:1；suvtk 1/1 = 100.0%
- Uukuvirus（Phenuiviridae）：宿主 invertebrates, vertebrates:19; invertebrates:15；suvtk 18/18 = 100.0%
- Wenrivirus（Phenuiviridae）：宿主 invertebrates:2；suvtk 1/1 = 100.0%
- Mimoreovirus（Sedoreoviridae）：宿主 protists:1；suvtk 1/1 = 100.0%
- Orbivirus（Sedoreoviridae）：宿主 invertebrates, vertebrates:19; vertebrates:2; invertebrates:1；suvtk 20/21 = 95.2%
- Rotavirus（Sedoreoviridae）：宿主 vertebrates:11；suvtk 9/11 = 81.8%
- Seadornavirus（Sedoreoviridae）：宿主 invertebrates, vertebrates:4; invertebrates:3；suvtk 3/3 = 100.0%
- Aquareovirus（Spinareoviridae）：宿主 vertebrates:9；suvtk 5/5 = 100.0%
- Coltivirus（Spinareoviridae）：宿主 invertebrates, vertebrates:3; vertebrates:2；suvtk 5/5 = 100.0%
- Cypovirus（Spinareoviridae）：宿主 invertebrates:21；suvtk 7/7 = 100.0%
- Dinovernavirus（Spinareoviridae）：宿主 invertebrates:2；suvtk 1/1 = 100.0%
- Mycoreovirus（Spinareoviridae）：宿主 fungi:3；suvtk 2/3 = 66.7%
- Orthoreovirus（Spinareoviridae）：宿主 vertebrates:20; invertebrates:1；suvtk 10/10 = 100.0%

## 4. 结论与口径

1. **以本地为准**：所有重叠分类单元保留本地 `Segmentation` / `Family_Segmentation`；suvtk 只作为支持/旁证列。
2. suvtk 的 `segmented` 取决于 VMR exemplar 的 accession 冒号数；双分体物种若 exemplar 只列 DNA-A，会被算作非节段，因此对 Segmented 科/属普遍**低估**（6 科、15 属）。
3. suvtk **不输出 0 节段的分类单元**；某科/属不在表中只能说明“没有多 accession 的 exemplar”，不能单独证明非节段。
4. suvtk 存在父级错挂：`Ourmiavirus` 被挂在 `Botourmiaviridae`，导致 Botourmiaviridae 出现 1.9% 假阳性、Ourmiaviridae 缺失；本地表已按当前 VMR/ICTV 修正。
5. Begomovirus：suvtk 178/464 = 38.4%，因为属内存在单分体物种；按属级口径本地仍记 Segmented（多分体）。

## 5. 输出文件

- `docs/data/segmentation_suvtk_compare.tsv` — 46 科 + 212 属的逐条对比
- `docs/data/suvtk_supplement_nonplant_genera.tsv` — 30 个同科非植物属（补充参考，不并入主表）
- `docs/data/genus_genome_summary.tsv` — 已增加 suvtk_total/segmented/fraction/majority/status/compare 列
- `docs/data/family_segmentation_summary.tsv` — 已增加同样的 suvtk 列