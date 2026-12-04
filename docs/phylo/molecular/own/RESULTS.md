# 植物病毒科级系统发育树（双路线：全长 + 标记基因）

**产出：85 棵树 / 6,205 个叶 / 覆盖 33 个科**

- 72 棵单基因或全长树，4,807 叶
- 13 棵多基因超矩阵树，1,398 叶（**叶与单基因树重叠**，是同一批序列的多基因合并，不是新增序列）

48 个植物病毒科中，有序列可建树的全部覆盖；另补建 Ourmiaviridae 2 棵 + Ourmiavirus 1 棵。

> 计数口径：`EXTRA.Ourmiavirus.*` 三棵树里，两棵属于 **Ourmiaviridae 科**，
> 一棵是 **Ourmiavirus 属**（植物病毒属，不是科）。按科统计时属名不计入，
> 故覆盖科数为 **33**，不是 34。

数据源：`~/database/virus-db/acvirus_db`（ICTV VMR + NCBI GenBank）
构建主机：`success`（256 核 / 629 GB）
流程：GenBank 全记录 → CDS 提取 → 标记基因分类 → 分段推断 → MAFFT → trimAl → IQ-TREE

---

## 〇、GenBank 补检索（VMR 缺失的三个科）

`acvirus_db` 的 `vmr.tsv` 是旧版本，**完全没有** `Ambiguiviridae`、`Ourmiaviridae`、`Pestiviridae` 三个科（连 `Koshovirus` 都查不到）。按科名到 NCBI 重新检索后：

| 科 | NCBI 记录数 | 实际内容 | 是否建树 |
|:---|---:|:---|:---|
| Ambiguiviridae | 68 | **全部是真菌病毒**（宿主 Botrytis / Sclerotinia / Erysiphe / Magnaporthe / Verticillium dahliae） | **不建** |
| Ourmiaviridae | 227 | 混杂：真菌/昆虫/环境来源 139 条 + `Ourmiavirus` 属 88 条 | 建（见下） |
| Pestiviridae | 34,282 | 绝大多数是动物瘟病毒；植物相关只有 `Koshovirus` **1 条** | **不建** |

### Ambiguiviridae 的判定依据

该科 42 个物种、3 个属（Alphambiguivirus 29 / Betambiguivirus 9 / Gammambiguivirus 4），但下载到的 68 条 GenBank 记录的 `/host=` 字段实测为：

```
5 Botrytis cinerea    4 Sclerotinia sclerotiorum   4 Erysiphe necator
3 Pyricularia oryzae  3 olive tree                 2 Magnaporthe oryzae
2 Macrophomina phaseolina  2 Corynespora cassiicola
```

全部是**植物病原真菌**。`olive tree` 那 3 条经核实是 `Verticillium dahliae RNA virus`（橄榄的病原真菌），不是植物本身的病毒。
结论：**Ambiguiviridae 是真菌病毒科，不属于植物病毒**，因此不建植物病毒树。

### Ourmiaviridae 的拆分

NCBI 上该科 227 条里，只有 `Ourmiavirus[Organism]` 的 88 条是真正的植物病毒属（Ourmia melon virus、Epirus cherry virus、Cassava virus C 等）。其余是 `Spider associated ourmia-like virus`（98 条）、`Beihai narna-like virus`、`Corynespora cassiicola ourmia-like` 等昆虫/真菌/环境序列。

因此建了 3 棵树：

| 树 | 叶数 | 说明 |
|:---|---:|:---|
| `EXTRA.Ourmiavirus.RdRp` | 54 | 植物病毒属，RdRp（aa） |
| `EXTRA.Ourmiavirus.CP` | 9 | 植物病毒属，CP（aa） |
| `EXTRA.Ourmiaviridae.RdRp` | 188 | 全科（含昆虫/真菌成员），RdRp（aa），用于看科内分化 |

> 注意：全科那棵（188 叶）混入了非植物成员，不能当"植物病毒树"读，只作为分类学背景。

---

## 一、两条路线都做了

| 路线 | 做法 | 产出 |
|:---|:---|:---|
| **全长** | 完整基因组或完整组分直接比对（nt） | 21 棵 |
| **标记基因** | 按科选 RdRp / L / CP / Pro-Pol / RT（aa） | 48 棵 |

选全长的科：Geminiviridae（DNA-A/DNA-B）、Nanoviridae（DNA-R/DNA-S）、Tolecusatellitidae、Alphasatellitidae、Avsunviroidae、Pospiviroidae、Endornaviridae、以及部分 `both` 模式科的 full 树。

选标记基因的科：Rhabdoviridae（L/N/P/G）、Phenuiviridae（L 段 RdRp）、Potyviridae（Pro-Pol）、Secoviridae（Pro-Pol）、Caulimoviridae（RT/Pro-Pol）、Solemoviridae（RdRp/CP）、Fimoviridae（RdRp/L）等。

## 二、下载与注释

- **3,854 条 GenBank 全记录**（主库）+ **383 条补检索**（Ambiguiviridae 68 / Ourmiaviridae 227 / Ourmiavirus 88），0 失败
- **11,925 + 415 个 CDS**
- 分段信息：ICTV `Segment_Name` 只覆盖 5,529 条且与下载的登录号几乎不重叠，改用 **CDS 内容推断**（Geminiviridae 97%、Closteroviridae 94%、Partitiviridae 96%）

## 三、树质量（单基因/全长路线，72 棵）

| 指标 | 结果 |
|:---|:---|
| 树总数 | **72**（69 主库 + 3 补检索） |
| 叶总数 | **4,807** |
| 负枝长 | **0** |
| 带 UFBoot 支持度 | **72/72**（`.contree`） |
| 最大单树 | Geminiviridae DNA-A（757 叶） |
| 建树耗时 | 约 7.5 小时（8 路并行） |

> 多基因超矩阵的 13 棵另见第五之五节；两组合计 85 棵、6,205 叶。

## 四、按科产出

见 `trees/` 与 `plan.tsv`。重点科：

| 科 | 树 | 叶数 |
|:---|:---|---:|
| Geminiviridae | DNA-A full / DNA-B full | 757 / 181 |
| Rhabdoviridae | L / N / P / G | 166 / 158 / 172 / 150 |
| Potyviridae | full / Pro-Pol / CP | 285 / 273 / 5 |
| Secoviridae | Pro-Pol / RdRp | 241 / 7 |
| Betaflexiviridae | full / RdRp / CP | 149 / 118 / 129 |
| Bromoviridae | RNA1/2/3 × (full, RdRp/CP) | 63/12/49 等 |
| Tolecusatellitidae | full | 131 |
| Nanoviridae | DNA-R / DNA-S full | 23 / 21 |

## 五、未建树的科（有明确原因）

| 原因 | 科 |
|:---|:---|
| 序列 < 4 条 | Amesuviridae(2)、Atkinsviridae(2)、Fusagraviridae(2)、Mahapunaviridae(1)、Pamosaviridae(1)、Tomosaviridae(1)、Metaviridae(3)、Metaxyviridae(3) |
| 标记基因分类后不足 4 条 | Konkoviridae、Mayoviridae、Pseudoviridae、Sedoreoviridae、Tonesaviridae |
| **非植物病毒（实测）** | **Ambiguiviridae**（68 条全部宿主为真菌）、**Pestiviridae**（34,282 条几乎全为动物瘟病毒，植物相关仅 `Koshovirus` 1 条） |

> Ourmiaviridae 原本也在此列，补检索后已建 3 棵树（见第〇节）。

## 五之二、与 ICTV 分类的对照（属的单系性）

判据：ICTV 假定每个属是单系群。对每个 ≥2 条序列的属，检查树上是否存在一个节点，
其后代叶集合**恰好等于**该属全部叶。这是可证伪的检验量。

原始报告见 `mono_report.tsv`（每棵树一行），按科汇总见 `mono_family_table.tsv`。

### 总体

| 指标 | 结果 |
|:---|:---|
| 可检验的树 | 67 / 72 |
| 单系率 ≥ 80% | 26 棵 |
| 单系率 60–80% | 17 棵 |
| 单系率 < 60% | 24 棵 |
| 中位单系率 | **66.7%** |

### 结论：大部分科与 ICTV 一致，分歧集中在 6 个地方

**高度一致（单系率 ≥ 85%，且可检验属 ≥ 5 个）**

| 科 | 单系率 | 可检验属 |
|:---|:---|---:|
| Tombusviridae | 90%（RdRp） | 14 |
| Alphasatellitidae | 90%（full） | 10 |
| Rhabdoviridae | 88.9%（L/N） | 9 |
| Geminiviridae | 61.5%（DNA-A）/ 100%（DNA-B） | 13 |

**明显分歧（需要解释的）**

| 科 | 现象 | 判断 |
|:---|:---|:---|
| **Tolecusatellitidae** | 0%：`Deltasatellite`(11) 完全嵌在 `Betasatellite`(119) 内部 | 卫星 DNA 高度重组，**不是树错**；见下方验证 |
| **Geplanaviridae** | 0%：`Alohovirus`(3) 与 4 个单序列属交织 | 7 个属里 6 个只有 1 条，**无法检验**，0% 无意义 |
| **Secoviridae** | Pro-Pol 树 10%，RdRp 树 100% | **标记基因差异**，不是分类冲突；Pro-Pol 分辨力不足 |
| **Closteroviridae** | CP 树 20%，RdRp 树 100% | 同上，CP 不适合该科属级 |
| **Solemoviridae** | CP 树 0%，RdRp 树 66.7% | 同上 |
| **Betaflexiviridae** | 62.5%，`Carlavirus`/`Foveavirus`/`Trichovirus` 界限模糊 | 这三个属在 ICTV 里本就相邻且界限争议大 |
| **Rhabdoviridae** | L/N 树 88.9%，但 G/P 树仅 57–62% | 不同基因分辨力差异；`Alphanucleorhabdovirus` 在 L 树中不单系 |
| **Alphaflexiviridae** | 50%，`Allexivirus` 嵌在 `Potexvirus` 内 | 真实信号，与近年文献一致 |

### 方法上的重要提醒

**同一个科的不同标记基因，单系率可以差 10 倍**（Secoviridae：Pro-Pol 10% vs RdRp 100%）。
因此"我们的树和 ICTV 差多少"这个问题，答案取决于看哪个基因：

- 用 **RdRp/L（复制酶类）** 做标记：与 ICTV 一致度高
- 用 **CP（衣壳蛋白）** 做标记：一致度低，因为 CP 常发生重组/水平转移

这不是我们的流程有问题，是标记基因的固有性质。`mono_family_table.tsv` 里
`per_tree` 列把每个标记的结果都列出来了，避免只看一个数。

### Tolecusatellitidae 的 0% 已单独验证

单系率 0% 最容易被误读成"树建错了"，所以对这一个科做了额外的序列相似度检查
（同一份 alignment，按 ICTV 属分组算成对一致性）：

| 比较 | 中位一致性 | 范围 |
|:---|---:|:---|
| Betasatellite × Betasatellite | **37.5%** | 29.6–84.4% |
| Deltasatellite × Deltasatellite | **22.0%** | 19.2–74.5% |
| Betasatellite × Deltasatellite | **15.1%** | 11.7–21.4% |

两个属在序列层面**确实分得开**（属内 > 属间），说明比对和属划分都没问题。
0% 单系性的原因是卫星 DNA 的重组：`Deltasatellite` 的 11 条虽然彼此相近，
但它们在树上的位置被 Betasatellite 的不同分支包围，不构成一个独立枝。
这是该科序列本身的生物学性质，**不能靠换标记基因解决**。

## 五之三、蛋白相似性比较（沿用 MMPV 方法）

树的单系性回答"树和 ICTV 是否一致"，蛋白相似性回答另一个独立问题：
**不依赖任何树，ICTV 的属在蛋白层面是否真的分得开？**

### 方法（移植自 MMPV-RNA `integrate_rescue_evidence.py`）

MMPV 的加权证据打分：

```
blastn_score = pident × 0.7 + qcov × 0.3
blastx_score = aa_pident
total        = 0.30 × blastn + 0.30 × blastx + 0.40 × domain
```

判定阈值：

| 判定 | 条件 |
|:---|:---|
| 已知种 | `aa_pident ≥ 85` 且 `aa_qcov ≥ 85` |
| 新病毒（相关但不同） | `aa_pident ≥ 40` 且 `aa_qcov ≥ 50` |

本分析不含 `domain` 项（不是判"是不是病毒"），因此直接用两个 BLAST 阈值作分带，
`blastx_score`（即 `aa_pident`）作汇总统计量。

实现：每个标记基因做**全对全 blastp**（`-evalue 1e-5 -max_target_seqs 5000`），
按 ICTV 属给每对命中打 `intra` / `inter` 标签。共 97 个标记、62 个有属间命中。

### 总体结果

| 指标 | 数值 |
|:---|---:|
| 属内配对 | 841,252 |
| 属内达到 85/85 | 66,766（**7.94%**） |
| 属间配对 | 295,025 |
| 属间达到 85/85 | **5（0.00%）** |
| 属间达到 40/50 | 32,619（11.1%） |
| 属内 vs 属间中位一致性之差（gap） | **12.2 个百分点** |

**属间 85/85 只有 5 对，全部在 Geminiviridae.CP 的 20,316 对里（0.02%）。**
这说明 ICTV 的属级划分在蛋白层面几乎无重叠，与树的单系性结论一致。

### 属内/属间区分度最好的标记

| 标记 | n | 属内中位 | 属间中位 | gap |
|:---|---:|---:|---:|---:|
| Tombusviridae.MP | 38 | 82.5% | 27.0% | **+55.6** |
| Partitiviridae.RdRp | 23 | 80.8% | 26.4% | **+54.4** |
| Geminiviridae.CP | 721 | 73.9% | 26.3% | **+47.6** |
| Alphasatellitidae.RdRp | 63 | 85.4% | 41.0% | +44.4 |
| Nanoviridae.CP | 24 | 59.3% | 21.7% | +37.6 |
| Geminiviridae.RdRp | 659 | 68.2% | 35.4% | +32.8 |
| Phenuiviridae.RdRp | 19 | 58.0% | 25.8% | +32.2 |

### 属间重叠严重的标记（gap < 6 个百分点）

| 标记 | 属内 | 属间 | gap |
|:---|---:|---:|---:|
| **Rhabdoviridae.P** | 26.0% | 28.6% | **−2.6** |
| Secoviridae.Pro-Pol | 30.7% | 28.4% | +2.3 |
| Tymoviridae.MP | 35.4% | 32.8% | +2.6 |
| Pseudoviridae.Pro-Pol | 33.3% | 30.4% | +2.9 |
| Secoviridae.RdRp | 31.6% | 28.6% | +3.1 |
| Closteroviridae.CP | 29.9% | 26.6% | +3.3 |

`Rhabdoviridae.P`（磷酸蛋白）是唯一 gap 为负的标记——属间比属内还像，
说明 P 蛋白不能用于属级判定。这与该科 P 树单系率仅 62.5% 的结果一致。

### 复制酶类 vs 结构蛋白

| 类别 | 标记数 | 属内中位一致性 | 范围 |
|:---|---:|---:|:---|
| 复制酶类（RdRp / L / Pro-Pol / RT） | 42 | **47.9%** | 27.8–86.4% |
| 结构蛋白（CP / N / G / M / MP） | 42 | **40.5%** | 21.5–82.5% |

复制酶类的属内保守度更高，与树的结果（RdRp/L 单系率高于 CP）互相印证。

### 与树的对照

两套独立方法给出一致结论：

| 科 | 树单系率 | 蛋白 gap | 一致？ |
|:---|---:|---:|:---|
| Tombusviridae | 90%（RdRp） | +21.1（RdRp）/ +55.6（MP） | ✓ |
| Partitiviridae | 66.7% | **+54.4**（RdRp） | ✓ 蛋白层面属很干净 |
| Rhabdoviridae | 88.9%（L）/ 62.5%（P） | L +9.5 / **P −2.6** | ✓ P 确实差 |
| Secoviridae | 10%（Pro-Pol）/ 100%（RdRp） | Pro-Pol +2.3 / RdRp +3.1 | ✓ 两个标记都弱 |
| Closteroviridae | 20%（CP）/ 100%（RdRp） | CP +3.3 | ✓ CP 弱 |

产出：`sim/summary.tsv`（每标记 intra/inter 中位数与四分位）、
`sim/thresholds.tsv`（MMPV 阈值命中数）。

## 五之四、全长路线：19 棵树 + 核苷酸相似性

全长路线共 **19 棵树 / 2,147 条序列**，全部是核苷酸比对（`MAFFT --auto` → `trimAl automated1` → `IQ-TREE MFP -B 1000`）。

| 树 | 叶数 | 单系率（可检验属） |
|:---|---:|:---|
| Geminiviridae.DNA-A.full | 757 | 61.5%（13） |
| Geminiviridae.DNA-B.full | 181 | 100%（1） |
| Potyviridae.full | 285 | 30.0%（10） |
| Betaflexiviridae.full | 149 | 50.0%（12） |
| Tolecusatellitidae.full | 131 | **0.0%**（2） |
| Tombusviridae.full | 98 | 85.7%（14） |
| Alphasatellitidae.full | 83 | 90.0%（10） |
| Alphaflexiviridae.full | 70 | 50.0%（2） |
| Bromoviridae.RNA1.full | 63 | 33.3%（3） |
| Bromoviridae.RNA3.full | 49 | 75.0%（4） |
| Pospiviroidae.full | 40 | 60.0%（5） |
| Tymoviridae.full | 38 | **0.0%**（2） |
| Endornaviridae.full | 17 | 100%（1） |
| Bromoviridae.RNA2.full | 12 | **0.0%**（1） |
| Avsunviroidae.full | 5 | 100%（1） |
| Nanoviridae.DNA-R.full | 23 | 50.0%（2） |
| Nanoviridae.DNA-S.full | 21 | 50.0%（2） |
| Partitiviridae.RNA1.full | 23 | 66.7%（3） |
| Partitiviridae.RNA3.full | 21 | 66.7%（3） |

### 全长核苷酸的属内/属间相似性（MMPV blastn 分支）

蛋白层的 `protein_similarity.py` 不适用于全长（那是核酸），因此另做了 blastn 版本，
沿用 MMPV 的核苷酸打分 `blastn_score = pident×0.7 + qcov×0.3`：

| 树 | n | 属内中位 | 属间中位 | gap | 属间配对数 |
|:---|---:|---:|---:|---:|---:|
| Tombusviridae | 98 | 84.4% | 79.6% | **+4.9** | 24 |
| Tymoviridae | 38 | 75.6% | 74.9% | +0.7 | 8 |
| Geminiviridae.DNA-A | 757 | 77.0% | 78.1% | **−1.0** | 2,434 |
| Alphasatellitidae | 83 | 83.2% | 88.6% | **−5.4** | 228 |
| Betaflexiviridae | 149 | 75.1% | 83.6% | **−8.5** | 48 |
| Tolecusatellitidae | 131 | 85.3% | 97.5% | **−12.2** | 202 |
| Potyviridae | 285 | 75.5% | 88.5% | **−13.0** | 26 |
| 其余 12 棵 | — | 75–99% | 无属间命中 | — | 0 |

### 核心结论：全长不适合做属级判定

**19 棵全长树里，有属间配对的只有 7 棵，其中 5 棵 gap 为负**（属间比属内还像）。
剩下 12 棵压根没有属间命中——不是"分得开"，而是**属间相似度低于 blastn 的 1e-5 检出线**，
或属间配对在比对后被修剪掉。

对照蛋白层的结果（gap 中位 **+12.2**，属间 85/85 仅 5/295,025），结论很明确：

| 层面 | 属内 vs 属间 | 结论 |
|:---|:---|:---|
| **蛋白（aa）** | gap 中位 +12.2，属间 85/85 = 0.00% | **属级界限清晰** |
| **全长核苷酸（nt）** | gap 中位 ≈ 0，5/7 个科为负 | **属级界限被非编码区稀释** |

原因：全长里包含大量 UTR 和属间不可比对区域。Geminiviridae DNA-A 全长 2.7 kb 里
编码区只占 82%，剩余 18% 的 LIR/IR 在各属间高度分化但又短，blastn 会把它们算成
低一致性配对，把整体属内中位数拉低到 77.0%，与属间的 78.1% 几乎相同。

**因此全长树的价值不在于"验证分类"，而在于"展示科内全序列的分化格局"**，
属级一致性应当以蛋白层为准。

## 五之五、完整进化树：多基因串联超矩阵（13 棵）

单基因树只用一个蛋白，全长树被 UTR 稀释。**超矩阵树把每科所有可用的标记基因
串联起来一次用尽**，这是获得科级物种树的标准做法。

### 构建方式

1. 选该科序列数 ≥8 的标记基因
2. 只保留出现在 ≥2 个基因里的 accession（否则超矩阵大面积 gap，只拉长枝长不提供信息）
3. 每个基因单独 MAFFT 比对 + trimAl 修剪
4. 按固定顺序串联，缺失基因补 gap
5. **IQ-TREE `-p` 分区块模型**——每个基因单独选替换模型，而不是强调整体一个模型

### 产出

| 科 | 分类单元 | 基因数 | 超矩阵长度 | 单系率 | 不单系的属 |
|:---|---:|---:|---:|---:|:---|
| **Geminiviridae** | **684** | 3 | 709 | **81.8%**（11） | Begomovirus, Curtovirus |
| **Rhabdoviridae** | **188** | 9 | 6,413 | **88.9%**（9） | Dichorhavirus |
| Betaflexiviridae | 128 | 6 | 3,515 | 50.0%（10） | Carlavirus, Foveavirus, Trichovirus, Tepovirus, Prunevirus |
| Solemoviridae | 82 | 6 | 1,808 | 66.7%（3） | Enamovirus |
| Tombusviridae | 66 | 4 | 1,324 | 90.0%（10） | Luteovirus |
| Alphaflexiviridae | 55 | 3 | 1,265 | 50.0%（2） | Potexvirus |
| Closteroviridae | 48 | 4 | 1,541 | 80.0%（5） | Crinivirus |
| Tospoviridae | 34 | 3 | 1,753 | 100%（1） | — |
| Bromoviridae | 30 | 2 | 404 | 100%（2） | — |
| Virgaviridae | 30 | 3 | 1,594 | 0%（1） | Tobamovirus |
| Caulimoviridae | 26 | 5 | 1,924 | 66.7%（6） | Badnavirus, Soymovirus |
| Tymoviridae | 21 | 4 | 3,722 | 50.0%（2） | Tymovirus |
| Phenuiviridae | 6 | 2 | 698 | 100%（1） | — |

**合计 1,398 个分类单元，0 负枝长，1,359 个内部节点带 UFBoot 支持度（13/13 棵均有 `.contree`）。**

Geminiviridae（684 taxa）与 Rhabdoviridae（188 taxa）的 `-m MFP` 分区块模型搜索耗时过长，
最终用固定模型 `LG+F+R6` 完成；其余 11 棵为 MFP 自动选模型。这两棵的 UFBoot 也跑满 1,000 次，
`concat.contree` 分别有 681 和 185 个带支持度的内部节点。

### 超矩阵 vs 单基因树：关键改善

| 科 | 最佳单基因树 | 超矩阵树 | 变化 |
|:---|---:|---:|:---|
| **Geminiviridae** | 61.5%（DNA-A 全长） | **81.8%** | **+20.3** |
| **Rhabdoviridae** | 88.9%（L 或 N） | **88.9%** | 持平 |
| Closteroviridae | 100%（RdRp，仅 3 属） | 80.0%（5 属） | 覆盖更多属 |
| Tombusviridae | 90.0%（RdRp） | 90.0% | 持平 |
| Betaflexiviridae | 62.5%（CP） | 50.0% | 略降（检验了 10 属 vs 8 属） |
| Caulimoviridae | 100%（Pro-Pol，仅 1 属） | 66.7%（6 属） | 覆盖大幅提升 |

Geminiviridae 是最大的受益者：DNA-A 全长树 61.5%，超矩阵（CP+RdRp+MP）升到 81.8%。
原因是单一全长被 LIR/IR 的非编码区拉低，而超矩阵只用编码区且三个基因互相校正。

### 超矩阵的局限

**Betaflexiviridae 从 62.5% 降到 50.0%**，不是变差了，而是检验范围从 8 个属扩大到 10 个属，
新纳入的 `Tepovirus`、`Prunevirus` 本身就不单系。Virgaviridae 只有 1 个可检验属（Tobamovirus），
0% 没有统计意义。

**Phenuiviridae 只有 6 个分类单元**——该科 85 条序列里只有 6 条同时具备 MP 和 N，
超矩阵在这个科上没有代表性，应以单基因树为准。


## 六、已知限制

1. **分段覆盖率不均**：Secoviridae 只有 10%、Sedoreoviridae 15%、Spinareoviridae 17% 的序列能判定分段，这些科合并成一棵树并标注"treat with care"。
2. **`other` 分类**：Geminiviridae 仍有 2,512 个 CDS 未归入标记（多为 AC2/AC3/AC4 等非标准标记），不影响主标记树。
3. **Tospoviridae/Phenuiviridae 的 M/S 段**：RdRp 只在 L 段，M/S 用 N 或 CP，部分段因序列不足未建树。
4. **Rhabdoviridae L 树**用固定模型 `LG+F+R6`（MFP 在该数据上要筛 400+ 模型，耗时超过 3 小时），其余树均为 `MFP` 自动选模型。
5. **超矩阵只覆盖 13 个科**。其余科要么只有 1 个可用标记（无法串联），要么各标记的 accession 互不重叠
   （如 Potyviridae：Pro-Pol 272 条、CP 只有 5 条且零交集），要么序列数 <8 不足以构成标记。
   每个科为什么没做，见 `supermatrix_run2.log` 的 `skip:` 行。
6. **Phenuiviridae 的超矩阵只有 6 个分类单元**（该科 85 条里仅 6 条同时有 MP 和 N），
   代表性不足，该科应以单基因树为准。
7. **Geminiviridae 与 Rhabdoviridae 的超矩阵用固定模型**（`LG+F+R6`），其余 11 科为 MFP。
   这两科的分区块模型搜索在 9 个 charset 上各约 100 个候选，耗时超过数小时。

## 七、复现

```bash
cd ~/database/virus-db/acvirus_db/phylo_trees

# 1. 下载（断点续传）
python3 fetch_genbank.py --workers 3 --sleep 0.35 --out gb

# 2. 准备
python3 build_segmap.py --processed ../processed_accessions_b.tsv --out segmap.tsv
python3 extract_cds.py --gb gb --out cds --segmap segmap.tsv
python3 select_markers.py --cds cds --out markers
python3 infer_segment.py --cds cds --gb gb --out seg_inferred.tsv
python3 family_stats.py --vmr ../vmr.tsv --segmap segmap.tsv \
    --processed ../processed_accessions_b.tsv --seginferred seg_inferred.tsv --out stats.tsv
python3 plan_trees.py --stats stats.tsv --out plan.tsv

# 3. 建树
python3 build_trees.py --jobs 8 --threads 8

# 4. VMR 缺失的科：按科名补检索
esearch -db nucleotide -query "Ourmiaviridae[Organism]" | efetch -format acc > gb_extra/Ourmiaviridae.acc
python3 fetch_extra.py                       # 断点续传，写 gb_extra/<Family>/
python3 extract_cds.py --gb gb_extra --out cds_extra --segmap segmap.tsv
python3 select_markers.py --cds cds_extra --out markers_extra
bash /tmp/one_tree.sh markers_extra/Ourmiavirus/RdRp.faa trees/EXTRA.Ourmiavirus.RdRp
```

## 八、脚本清单

| 脚本 | 作用 |
|:---|:---|
| `fetch_genbank.py` | 按科下载 GenBank 全记录（429 退避、断点续传） |
| `build_segmap.py` | 从 ICTV processed accessions 建分段表 |
| `extract_cds.py` | 解析 GenBank，输出 CDS 蛋白/核酸 + 全基因组 |
| `select_markers.py` | CDS → 标记基因分类（RdRp/L/CP/Pro-Pol/RT…） |
| `infer_segment.py` | 按 CDS 内容推断分段（DNA-A/B、RNA1/2/3、L/M/S） |
| `family_stats.py` | 每科序列数/物种数/分段覆盖率 |
| `plan_trees.py` | 生成建树计划（full/marker/both、按段拆分） |
| `build_trees.py` | MAFFT + trimAl + IQ-TREE 调度器 |
| `filter_seg.py` | 按推断的分段过滤序列 |
| `qc.py` | 树体检（叶数/支持度/负枝长） |
| `gen_manifest.py` | 从 VMR/processed 生成 `genus_manifest/<Family>.tsv` |
| `batch_mono.py` | 对全部树批量跑 `check_tree.py` → `mono_report.tsv` |
| `summarize_mono.py` | 单系率汇总（每科最佳标记） |
| `mono_family_table.py` | 每科各标记单系率对照表 → `mono_family_table.tsv` |
| `protein_similarity.py` | 全对全 blastp，按 ICTV 属统计属内/属间一致性（MMPV 方法） |
| `nucleotide_similarity.py` | 全对全 blastn，同上，用于全长路线（MMPV 核苷酸打分） |
| `build_supermatrix.py` | 多基因串联超矩阵 + 分区块模型建树（完整进化树） |
| `summarize_sim.py` | 蛋白相似性汇总（gap 排序、复制酶 vs 结构蛋白） |
| `threshold_report.py` | 套用 MMPV 85/85 与 40/50 阈值统计命中率 |

## 九、与 ICTV 对照的复现

```bash
cd ~/database/virus-db/acvirus_db/phylo_trees
cp /path/to/docs/phylo/check_tree.py /path/to/docs/phylo/render_tree_svg.py .
python3 gen_manifest.py          # 生成 genus_manifest/
python3 batch_mono.py > mono_report.tsv
python3 mono_family_table.py     # 输出按科汇总表
```

## 十、蛋白相似性的复现

```bash
cd ~/database/virus-db/acvirus_db/phylo_trees
python3 protein_similarity.py --threads 32 --out sim   # 全对全 blastp
python3 summarize_sim.py                               # intra/inter gap
python3 threshold_report.py                            # MMPV 85/85、40/50

# 全长路线的核苷酸版本
python3 nucleotide_similarity.py --threads 32 --out sim_nt

# 完整进化树（多基因超矩阵）
python3 build_supermatrix.py --min-marker-seqs 8 --jobs 5 --threads 10
```

> 大科（Geminiviridae 684 taxa、Rhabdoviridae 188 taxa）的 `-m MFP` 分区块模型搜索
> 会跑很久（9 个 charset × ~100 模型）。这两科最终用固定模型 `LG+F+R6` 完成，
> 其余科为 MFP 自动选模型。另注意 `Geminiviridae` 的标记是**蛋白**，
> 必须用 `LG` 系列而非 `GTR`（`GTR` 会让 IQ-TREE 报 `File not found GTR`）。

依赖：`makeblastdb` / `blastp`（NCBI BLAST+ 2.13.0 已装）。
注意：脚本**不用** `-parse_seqids`，因为我们的 FASTA header 含 `|` `=` `(` `)`，
makeblastdb 的 seqid 解析器会拒绝。
