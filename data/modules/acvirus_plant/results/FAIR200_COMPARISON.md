# 公平留出 200 条：剔除测试种后重建 ACVirus 库

对象：从 `analysis/acvirus_plant/db/eval_calls.tsv` 有真值的 7,162 条植物病毒基因组中，按科分层随机抽取的 **200 条**（seed 20261103，每科最多 10 条、至少 1 条）。做法与 50 条版本一致：把 200 条所属的整个种（含同种其他株系与近重复株）从参考库剔除，重建 ACVirus 库后 classify，再与真值和我们自己的 5 折留出实现对比。

## 方法

1. **抽样**：universe = eval_calls 中有 `true_family` 且序列存在于 `D:/tmp/acvirus_db/all_virus.fna` 的基因组（7,162 条，37 科）。先给每科 1 个名额，剩余名额按 `n_f / q_f` 比例分配（Sainte-Laguë），每科封顶 10 条；科内用 `random.Random(20261103)` 抽样。最终 200 条、37 科、174 条有属真值。
2. **剔除集合** = 种匹配 ∪ 近重复：
   - **种匹配**：`taxa.txt` 的 `Species` 归一化后（去 `[isolate]`、`(variant)`、`- Strain` 等后缀）与任一测试种相同；同时记录只按字面值匹配的规模。
   - **近重复**：在全库 classify 的蛋白比对结果（`diamond_result.tsv`）里，与某测试基因组 identity ≥ 95% 且满足 50 条版本 `build_fair2.py` 的覆盖判据（覆盖阈值 0.80）的库基因组，排除测试基因组自身。
3. **重建**：`cli.py create_db --dbtaxa taxa_fair200.txt --dbfna all_virus_fair200.fna --dbpath D:/tmp/acvirus_db_fair200/db -t 16`；随后对 200 条做 `classify`。
4. **指标**：科/属 top-1 分两种分母——**all**（全部 200 条，无真值/未判出算错）与 **called**（只统计结果非空且非 `unassigned/below_threshold` 的条目）；判出率 = 结果非空比例。真值取 `eval_calls.tsv` 的 `true_family` / `true_genus`。

## 抽样与剔除规模

| 项 | 值 |
| --- | --- |
| 抽样 | 200 条（37 科；174 条有属真值） |
| 涉及种（Species 字面值 / 归一化组） | 197 / 193 |
| 仅按字面值删 | 555 个基因组 |
| 按归一化种删 | 751 个基因组 |
| 近重复命中（含已被种匹配删除的） | 242 个基因组 |
| 近重复额外删（新增） | 174 个基因组 |
| **合计剔除** | **925 个基因组** |
| 公平库剩余 | **6384 / 7309 个基因组（87.3%）** |
| 科 | 39 → 37 |
| 属 | 223 → 217 |
| 消失的科 | Metaxyviridae、Sedoreoviridae |
| 消失的属 | Amesuviridae/Temfrudevirus、Geplanaviridae/Stupevirus、Metaxyviridae/Cofodevirus、Sedoreoviridae/Phytoreovirus、Solemoviridae/Polemovirus、Tombusviridae/Tralespevirus |
| 测试基因组是否全部剔除 | 是（200/200；种匹配 200，仅近重复 0） |

> 与 50 条版本不同：200 条覆盖了更多稀有科，`Metaxyviridae`（全库 3 条，同一个种）与 `Sedoreoviridae`（全库 39 条，仅 Rice gall dwarf virus / Rice dwarf virus 两个种）被整科剔除，因此这两个科在公平库中没有任何参考基因组；这是分层抽样纳入小科的直接后果，不是流水线错误。

## 重建与 classify

| 项 | 值 |
| --- | --- |
| `create_db` | 成功（exit 0），2026-11-02 09:24–09:41，约 **17 分钟**（16 线程） |
| 公平库 `database_network.tsv` | 205,360 行（含表头；约 20.5 万条边） |
| `taxon_min_coverage.csv` | 4,793 行（含表头，4,792 条分类单元记录） |
| `classify` 200 条 | 25 秒（16 线程），`final_result_with_confidence.tsv` 193 条结果（7 条无任何命中） |

## 总表（200 条）

| 指标 | ACVirus（公平库） | 现有实现（5 折留出） |
| --- | --- | --- |
| 科 top-1（all） | **188/200 (94.0%)** | 192/200 (96.0%) |
| 科 top-1（called） | **188/193 (97.4%)** | 192/197 (97.5%) |
| 属 top-1（all） | **151/200 (75.5%)** | 151/200 (75.5%) |
| 属 top-1（called） | **151/179 (84.4%)** | 151/195 (77.4%) |
| 属 top-1（仅 174 条有属真值） | **151/174 (86.8%)** | 151/174 (86.8%) |
| 科判出率 | 193/200 (96.5%) | 197/200 (98.5%) |
| 属判出率 | 179/200 (89.5%) | 195/200 (97.5%) |

**双方独对 / 都错**

| 情形 | 科 | 属 |
| --- | --- | --- |
| 双方都对 | 186 | 139 |
| ACVirus 对、我们错 | 2 | 12 |
| 我们对、ACVirus 错 | 6 | 12 |
| 双方都错 | 6 | 11 |
| 不一致合计 | 8 | 24 |

> 属级「双方都对 / 独对 / 都错」以 174 条有属真值的条目为分母；其余 26 条真值本身无属，不计入属级对错。科级分母为 200。

**置信度分布与校准**

| ACVirus 科置信度 | 判对/总数 |
| --- | --- |
| High-confidence | 188/192 |
| Low-confidence | 0/1 |
| (empty) | 0/7 |

| 我们 科置信度 | 判对/总数 |
| --- | --- |
| medium | 25/26 |
| low | 34/35 |
| high | 133/135 |
| below_threshold | 0/1 |
| unassigned | 0/3 |

| ACVirus 属置信度 | 判对/总数 |
| --- | --- |
| High-confidence | 145/166 |
| (empty) | 0/21 |
| Low-confidence | 6/13 |

| 我们 属置信度 | 判对/总数 |
| --- | --- |
| low | 49/83 |
| medium | 28/30 |
| high | 73/78 |
| below_threshold | 1/4 |
| unassigned | 0/5 |

## 按科准确率（全部 37 科）

| 科 | 抽样数 | 有属真值 | ACVirus 科 | 我们 科 | ACVirus 属 | 我们 属 | 科双方都错 | 属双方都错 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Betaflexiviridae | 10 | 8 | 10/10 | 10/10 | 8/8 | 6/8 | 0 | 0 |
| Geminiviridae | 10 | 10 | 10/10 | 10/10 | 10/10 | 10/10 | 0 | 0 |
| Partitiviridae | 10 | 2 | 10/10 | 10/10 | 1/2 | 2/2 | 0 | 0 |
| Potyviridae | 10 | 10 | 10/10 | 10/10 | 8/10 | 9/10 | 0 | 1 |
| Rhabdoviridae | 10 | 10 | 10/10 | 10/10 | 8/10 | 9/10 | 0 | 0 |
| Secoviridae | 10 | 10 | 10/10 | 10/10 | 10/10 | 10/10 | 0 | 0 |
| Tolecusatellitidae | 10 | 10 | 10/10 | 10/10 | 8/10 | 10/10 | 0 | 0 |
| Caulimoviridae | 9 | 8 | 9/9 | 9/9 | 8/8 | 7/8 | 0 | 0 |
| Fimoviridae | 9 | 9 | 8/9 | 8/9 | 8/9 | 8/9 | 1 | 1 |
| Solemoviridae | 9 | 9 | 9/9 | 9/9 | 8/9 | 7/9 | 0 | 1 |
| Tombusviridae | 9 | 7 | 7/9 | 9/9 | 6/7 | 6/7 | 0 | 1 |
| Tospoviridae | 9 | 9 | 9/9 | 9/9 | 9/9 | 9/9 | 0 | 0 |
| Alphasatellitidae | 8 | 5 | 8/8 | 8/8 | 3/5 | 2/5 | 0 | 0 |
| Bromoviridae | 8 | 8 | 8/8 | 8/8 | 8/8 | 7/8 | 0 | 0 |
| Closteroviridae | 7 | 7 | 6/7 | 7/7 | 6/7 | 7/7 | 0 | 0 |
| Alphaflexiviridae | 6 | 4 | 5/6 | 5/6 | 3/4 | 3/4 | 1 | 1 |
| Phenuiviridae | 6 | 5 | 6/6 | 6/6 | 5/5 | 3/5 | 0 | 0 |
| Virgaviridae | 6 | 4 | 5/6 | 6/6 | 4/4 | 3/4 | 0 | 0 |
| Nanoviridae | 5 | 5 | 5/5 | 5/5 | 5/5 | 5/5 | 0 | 0 |
| Spinareoviridae | 5 | 5 | 5/5 | 5/5 | 5/5 | 5/5 | 0 | 0 |
| Amalgaviridae | 4 | 4 | 4/4 | 4/4 | 3/4 | 4/4 | 0 | 0 |
| Botourmiaviridae | 4 | 1 | 4/4 | 4/4 | 1/1 | 1/1 | 0 | 0 |
| Kitaviridae | 4 | 4 | 4/4 | 4/4 | 4/4 | 4/4 | 0 | 0 |
| Tymoviridae | 4 | 3 | 4/4 | 4/4 | 3/3 | 3/3 | 0 | 0 |
| Aspiviridae | 2 | 2 | 2/2 | 2/2 | 1/2 | 1/2 | 0 | 1 |
| Endornaviridae | 2 | 1 | 2/2 | 1/2 | 1/1 | 1/1 | 0 | 0 |
| Konkoviridae | 2 | 2 | 2/2 | 2/2 | 2/2 | 2/2 | 0 | 0 |
| Orthototiviridae | 2 | 2 | 2/2 | 2/2 | 2/2 | 2/2 | 0 | 0 |
| Sedoreoviridae | 2 | 2 | 0/2 | 1/2 | 0/2 | 1/2 | 1 | 1 |
| Amesuviridae | 1 | 1 | 0/1 | 0/1 | 0/1 | 0/1 | 1 | 1 |
| Benyviridae | 1 | 1 | 1/1 | 1/1 | 1/1 | 1/1 | 0 | 0 |
| Fusagraviridae | 1 | 1 | 0/1 | 1/1 | 0/1 | 1/1 | 0 | 0 |
| Geplanaviridae | 1 | 1 | 1/1 | 0/1 | 0/1 | 0/1 | 0 | 1 |
| Mayoviridae | 1 | 1 | 1/1 | 1/1 | 1/1 | 1/1 | 0 | 0 |
| Metaxyviridae | 1 | 1 | 0/1 | 0/1 | 0/1 | 0/1 | 1 | 1 |
| Tomosaviridae | 1 | 1 | 0/1 | 0/1 | 0/1 | 0/1 | 1 | 1 |
| Tonesaviridae | 1 | 1 | 1/1 | 1/1 | 1/1 | 1/1 | 0 | 0 |

**属 top-1 最好 5 科（n ≥ 5）**

| 科 | n | ACVirus 属 top-1 |
| --- | --- | --- |
| Betaflexiviridae | 10 | 8/8 (100.0%) |
| Geminiviridae | 10 | 10/10 (100.0%) |
| Secoviridae | 10 | 10/10 (100.0%) |
| Caulimoviridae | 9 | 8/8 (100.0%) |
| Tospoviridae | 9 | 9/9 (100.0%) |

**属 top-1 最差 5 科（n ≥ 5）**

| 科 | n | ACVirus 属 top-1 |
| --- | --- | --- |
| Partitiviridae | 10 | 1/2 (50.0%) |
| Alphasatellitidae | 8 | 3/5 (60.0%) |
| Alphaflexiviridae | 6 | 3/4 (75.0%) |
| Potyviridae | 10 | 8/10 (80.0%) |
| Rhabdoviridae | 10 | 8/10 (80.0%) |

## 典型不一致案例

| 层级 | genome | 真值（科/属） | ACVirus（科/属，置信度） | 我们（科/属，置信度） | 最佳库命中（identity/覆盖） |
| --- | --- | --- | --- | --- | --- |
| 科级 | MN891814.1 | Geplanaviridae / Stupevirus | Geplanaviridae / Lumovirus（High-confidence / Low-confidence） | Geminiviridae / Begomovirus（low / below_threshold） | MH425569.1（38.8% / 19.27%） |
| 科级 | MT040193.1 | Endornaviridae / — | Endornaviridae / Alphaendornavirus（High-confidence / High-confidence） | — / —（unassigned / unassigned） | NC_016648.1（27.8% / 35.50%） |
| 科级 | EF203674.1 | Closteroviridae / Ampelovirus | — / —（— / —） | Closteroviridae / Ampelovirus（low / low） | — |
| 科级 | JF437879.1 | Tombusviridae / — | — / —（— / —） | Tombusviridae / Pelarspovirus（high / medium） | — |
| 属级 | BK010826.1 | Rhabdoviridae / Betanucleorhabdovirus | Rhabdoviridae / Nucleorhabdovirus（High-confidence / High-confidence） | Rhabdoviridae / Betanucleorhabdovirus（high / low） | MH323437.1（63.6% / 51.73%） |
| 属级 | BK062292.1 | Amalgaviridae / Amalgavirus | Amalgaviridae / —（High-confidence / —） | Amalgaviridae / Amalgavirus（high / high） | MG833407.1（58.6% / 43.85%） |
| 属级 | BK068698.1 | Solemoviridae / Enamovirus | Solemoviridae / Enamovirus（High-confidence / High-confidence） | Solemoviridae / Polerovirus（medium / low） | BK068703.1（56.5% / 24.27%） |
| 属级 | EF614158.1 | Tolecusatellitidae / Betasatellite | Tolecusatellitidae / Begomovirus（High-confidence / High-confidence） | Tolecusatellitidae / Betasatellite（low / low） | NC_028875.1（93.3% / 93.28%） |
| 属级 | EU090956.1 | Caulimoviridae / Caulimovirus | Caulimoviridae / Caulimovirus（High-confidence / High-confidence） | Caulimoviridae / Badnavirus（low / low） | NC_004036.1（81.5% / 78.34%） |
| 属级 | GQ374450.1 | Alphasatellitidae / Colecusatellite | Alphasatellitidae / —（High-confidence / —） | Alphasatellitidae / Colecusatellite（low / low） | NC_020502.1（89.2% / 89.52%） |

案例选择口径：优先科/属不一致中 ACVirus 独对与 `我们` 独对的条目，不足 10 条时用双方都错的条目补足。

## 自匹配与近邻检查

- 200 条测试基因组在公平库中的条数：**0**（`self_in_fair_db=yes` 计数）。
- 最佳命中（`network.tsv` 覆盖度最高者）等于自身或另一条测试基因组的条数：**0 / 200**。
- 最佳命中 identity：最高 **97.9%**，最低覆盖度 **9.80%**。
- 最佳命中 identity ≥ 95% 的条数：**2 / 200**。逐条核对：
  - `HG793000.1` → `FM164938.1`（97.9% / 97.9%）：测试种 *Mirabilis leaf curl India virus*，命中种 *Tomato leaf curl Pakistan virus*（且库标签属为 Betasatellite），**不同种**；
  - `OQ168370.1` → `DQ116877.1`（96.5% / 89.6%）：测试种 *Croton yellow vein virus*，命中种 *Chili leaf curl Pakistan virus*，**不同种**。
  - 两条都是 Geminiviridae/Begomovirus 内近缘种，不是同种残留；其余 198 条最佳命中 identity < 95%。

## 与 50 条版本的差异

| 指标 | 50 条版本 | 200 条版本 |
| --- | --- | --- |
| 抽样 | 50 条（49 个归一化种） | 200 条（193 个归一化种，37 科分层） |
| 剔除 | 373（-5.1%） | 925（-12.7%） |
| 公平库 | 6,936 | 6384 |
| 消失的科 | 无 | Metaxyviridae、Sedoreoviridae |
| 科 top-1（all） | 50/50 (100.0%) | 188/200 (94.0%) |
| 属 top-1（有属真值） | 42/47 (89.4%) | 151/174 (86.8%) |
| 属判出率 | 46/50 (92.0%) | 179/200 (89.5%) |

**难度差异（自建侧口径更松）**：`eval_calls.tsv` 是 5 折留出，只移除同 fold 的基因组，未移除同种其他株系。对 200 条逐条统计：

- 全库中与测试基因组同归一化种的**其他**基因组：中位数 1、均值 3.35，104/200 条至少有 1 条；
- 在 5 折口径下仍会留在参考库的同种基因组（不同 fold）：38/200 条至少 1 条，均值 1.18；
- 全库中 ≥95% identity 的近邻：66/200 条至少 1 条；5 折口径下仍会留下近邻的：44/200 条。

也就是说，ACVirus 侧被强制做「种级 + 近重复」盲测，而自建侧的 5 折仍保留了一部分同种株系与 ≥95% 近邻；两组数字只能看相对高低，不能当作同一难度的绝对准确率。

## 限制

1. 公平库比原库小 12.7%（7309 → 6384），近邻密度下降；ACVirus 的网络投票整体变难。
2. 两个科（Metaxyviridae、Sedoreoviridae）被整科剔除，相关测试条目在科级只能靠跨科近邻，天然吃亏。
3. 真值就是 `taxa.txt` 的标签，与 ACVirus 建库同源，两者共享标签错误；ACVirus 的「错」有时是命中了另一条记录的标签。
4. 我们侧是 5 折留出，口径比本报告的种级/近重复级留出更宽松（见上节量化）；两组不是同一难度。
5. ACVirus 的 `Coverage(%)` 是「当前库 + DIAMOND top-N 报出」下算出的量，库变稀疏后同一对序列的覆盖度会明显变大，因此覆盖度与置信度不能跨库比较。
6. 近重复阈值（identity ≥95%、覆盖判据 0.80）沿用 50 条版本的实现；更严会连近缘种一起删、库更小，更松会残留同种株系。
7. 分层抽样对小科给了 1–2 个名额，单科准确率的置信区间很宽；按科表只作描述，不做显著性检验。
8. 近重复检测依赖全库 classify 的 DIAMOND 报出（每个蛋白只保留 top-N 命中），与 50 条版本同一实现；未报出的更远同种记录由种名归一化层兜底，因此仍可能有极少数同种株系残留在公平库中（本轮最佳命中最高 97.9%，未发现 ≥95% 的同种残留）。

## 产物

- 抽样：`D:/tmp/acvirus_fair200_work/sample200.tsv`、`sample_summary.json`、`test_contigs.fna`
- 公平库输入：`D:/tmp/acvirus_db_fair200/taxa_fair200.txt`、`all_virus_fair200.fna`
- 剔除清单：`D:/tmp/acvirus_db_fair200/removed_genomes.tsv`
- 建库报告：`D:/tmp/acvirus_db_fair200/fair_build_report.json`
- DB：`D:/tmp/acvirus_db_fair200/db/`；classify：`D:/tmp/acvirus_db_fair200/test_out/`
- 逐条对比：`27.acvirus_plant/results/fair200_vs_ours.tsv`
- 汇总 JSON：`D:/tmp/acvirus_db_fair200/fair200_summary.json`
- 日志：`D:/tmp/acvirus_db_fair200/create_db_fair200.log`、`classify_fair200.log`
