# ACVirus vs 现有实现：同批 50 个植物病毒基因组

## 结论

| 指标 | ACVirus v1.4 | 现有实现（5 折留出） |
| --- | --- | --- |
| 科 top-1 | **50/50 (100%)** | 49/50 (98%) |
| 属 top-1（严格，无属真值算错） | **47/50 (94%)** | 41/50 (82%) |
| 属 top-1（仅 47 个有属真值的基因组） | **47/47 (100%)** | 41/47 (87.2%) |
| 科判出率 | 50/50 | 50/50 |
| 属判出率 | 47/50（其余 3 个真值本身无属） | 50/50 |
| 科一致 | 49/50 | — |
| 属一致 | 41/50 | — |

置信度分布：科 ACVirus 50×High-confidence，我们 high 36 / medium 10 / low 4；属 ACVirus 47×High-confidence（3 个空），我们 high 16 / medium 9 / low 24 / below_threshold 1。

## 关键前提（必读）

ACVirus 的参考库就是这 50 条的来源库，**query 基因组在库内**：49/50 的最佳命中是自身，覆盖度全部 ≥99.45%。因此 ACVirus 的 100% 科准确率主要由自匹配贡献，不等价于"新病毒"场景的表现。
作为参考，把自身命中排除、取最佳非自身近邻后，ACVirus 仍是科 50/50、属 46/47（仅 NC_076430.1 判成 Betanucleorhabdovirus）——说明它的库标签与检索在本批近重复样本上确实可靠，但真正的留出评估仍需单独做。
我们的数字来自 5 折留出（query 在其 fold 的参考集中被移除），口径更严格。

## 差异案例

- 科：ACVirus 对 / 我们错 **1**；ACVirus 错 / 我们对 **0**；双方都错 **0**。
- 属（47 个有真值）：ACVirus 对 / 我们错 **6**；ACVirus 错 / 我们对 **0**；双方都错 **0**。
- 另有 3 例真值属为空（GU145317.1、MW328739.1、PV022023.1）：ACVirus 输出空属，我们各给了一个属（无法判对错）。

典型例子：

1. **LC863184.1**（真值 Benyviridae / Benyvirus）：ACVirus 正确（High）；我们判成 Virgaviridae / Pomovirus（family medium、genus below_threshold）。这是唯一一个科级错误。
2. **NC_076430.1**（真值 Rhabdoviridae / Nucleorhabdovirus）：ACVirus 正确（High）；我们判 Betanucleorhabdovirus，且属置信度为 **high**——高置信错判，说明我们的置信度校准偏乐观。
3. **MK673513.1**（真值 Geminiviridae / Cobecusvirus）：ACVirus 正确（High）；我们判 Turncurtovirus，置信度 low——属级近邻混淆，但置信度至少标出了不确定性。

## 口径与产物

- 样本：seed=42 从 `D:/tmp/acvirus_db/all_virus.fna` 随机抽 50 条，全部能在 `analysis/acvirus_plant/db/eval_calls.tsv` 找到（0 条跳过）。
- ACVirus 运行：`cli.py classify --contigs D:/tmp/acvirus_db/test_contigs.fna --data_path D:/tmp/acvirus_db/db --out D:/tmp/acvirus_db/test_out -t 16`，50 条耗时 **14 秒**（含 prodigal、DIAMOND、自比对、建网与置信度打分）。
- 逐条结果：`27.acvirus_plant/results/acvirus_vs_ours.tsv`。
- 真值来源：`eval_calls.tsv` 的 `true_family` / `true_genus`；我们侧的 family/genus/confidence 直接取该文件。
