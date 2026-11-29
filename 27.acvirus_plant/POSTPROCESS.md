# 在 ACVirus 结果上接植物病毒专用层

`postprocess_plant.py` 不修改 ACVirus 主流程，只读它的输出做二次判定。

## 输入

| 来源 | 文件 | 用途 |
|---|---|---|
| ACVirus classify | `final_result_with_confidence.tsv` | 科/属/种 + 三档置信度 |
| ACVirus classify | `diamond_result.tsv` | query ORF → 参考 ORF 的 identity/覆盖度 |
| ACVirus 库 | `all_virus.faa` / `taxa.txt` | 参考 ORF → 种/属/科 |
| 我们的层 | `analysis/acvirus_plant/db/species_cutoffs.tsv` | 196 属的种界（identity） |
| 我们的层 | `analysis/acvirus_plant/db/taxon_hmm_cutoffs.tsv` + `taxon_hmm/*.hmm` | 属特异 motif HMM |

## 判定逻辑

1. **种级**：取该基因组在被判属内的最佳参考种 identity，与 `species_cutoffs` 比：
   - `≥ 种界` → `known_species`
   - `种界 > identity ≥ 属级下限` → `candidate_new_species`
   - `< 属级下限` → `candidate_new_genus`
   属级下限按种界置信度分档：high/medium→35%、low→55%、兜底→70%。
2. **与 ACVirus 种名交叉检查**：ACVirus 给了种名但 identity 低于种界 → 标
   `acvirus_species_below_demarcation`；给了种名但属级都发散 → `acvirus_species_but_genus_divergent`。
3. **HMM 证据**：用被判属的 motif HMM 搜该 contig 的全部蛋白：
   - `pass` 分数 ≥ 切点；`below` 有命中但低于切点；`no_hit` 该标记蛋白不存在（不是负证据）。

## 输出列

`plant_enriched.tsv`：
`contig, acvirus_family, family_confidence, acvirus_genus, genus_confidence, acvirus_species,
species_confidence, best_species, best_species_identity, species_cut, species_cut_confidence,
species_cut_source, species_verdict, species_flag, hmm_score, hmm_cutoff, hmm_support`

## 50 条 ACVirus 输出的冒烟结果

| 项 | 数量 |
|---|---|
| 总数 | 50 |
| known_species | 47 |
| candidate_new_genus | 3（真值本身无属） |
| HMM pass / below / no_hit | 6 / 8 / 20 |

> 这 50 条都在 ACVirus 参考库内，`known_species` 是预期结果（自匹配 100%）。
> 真正的检验要在公平留出库上跑（见 `results/FAIR_COMPARISON.md`）。

## 限制

1. HMM 是「属 × 主导蛋白」建的，一个基因组若不带该标记蛋白，只能记 `no_hit`，不是负证据。
2. ACVirus 本身已经输出 Species（来自 taxa 的种名），我们的增量是**种界校验**与**新种标记**，不是重新做种分配。
3. 种界对 119 个属是科级/全局兜底值（每属只有 1 条参考序列），这些属的新种判定只能当提示。
