# 植物病毒病害层覆盖率审计（ICTV 物种口径）

生成时间：2026-12-16T09:42:38Z　｜　脚本：`src/knowledge/disease_entities/build_disease_coverage.py`　｜　数据：`data/site/disease_coverage.json`

## 1. 结论摘要

| 指标 | 数值 |
|---|---:|
| 植物病毒物种全集（MSL41 + VMR Host source 含 plants） | **2,782** |
| 已有病害名的物种 | **628** |
| 尚无病害名的物种 | **2,154** |
| 物种覆盖率 | **22.57%** |
| 病害实体数（disease_index） | 469 |
| 已映射到本口径物种的病毒–病害链接 | 9,831 |
| 链接总数（含未匹配/非植物） | 10,830 |

名称解析（链接数）：scoped 9,397，fallback_exact 428，fallback_unmatched 997，fallback_ambiguous 2，fallback_variant 6。

## 2. 口径（可复核）

- 物种全集：MSL41 的 17,554 个物种中，VMR `Host source` 含 plants（含 `invertebrates, plants`、`plants (S)`）的 2,782 个。
- 补集检查：crosswalk `In_strict_baseline=1` 的 2,637 个物种全部落在上述集合内；因本快照没有缺失 Host source 的物种，补集实际新增 0 个。
- 敏感性口径（非本文分母）：把 `Plant_Virus_Full/Ref.Info` 使用过的物种标签并进来共 5,741 个；其中多数是 NCBI 旧名/非 ICTV 物种，故不作主口径。任务书提到的 5,181 / 5,342 量级最接近 Ref.Info（5,216）与 Full.Info（5,453）的标签数，与 ICTV 植物宿主集（2,782）不可混用。
- 病害名来源：`data/site/disease_index_scoped.json`（469 病害 / 10,830 链接）；优先使用其中的 `ictv_species`/`virus_scope` 字段，仅有 ictv_species 为空时才回退到本地别名表。
- 别名表只取权威列：MSL41 物种名、VMR `Virus name(s)`、crosswalk `NCBI_Names`、Ref.Info `Virus name(s)`；不做模糊匹配。

## 3. 科级缺口 Top 20（按物种数降序）

| 科 | 物种数 | 有病害名 | 覆盖率 | 缺口数 | 记录数最高的缺口物种（前 2） |
|---|---:|---:|---:|---:|---|
| Geminiviridae | 558 | 104 | 18.6% | 454 | Begomovirus solanumpalampurense、Begomovirus cucurbitachinaense |
| Potyviridae | 264 | 104 | 39.4% | 160 | Potyvirus croci、Potyvirus narcissuslineae |
| Rhabdoviridae | 257 | 28 | 10.9% | 229 | Varicosavirus lactucae、Alphanucleorhabdovirus physostegiae |
| Secoviridae | 214 | 38 | 17.8% | 176 | Nepovirus nigranuli、Fabavirus pruni |
| Betaflexiviridae | 159 | 38 | 23.9% | 121 | Vitivirus betavitis、Trichovirus necroacini |
| Solemoviridae | 147 | 38 | 25.9% | 109 | Polerovirus SPV、Polerovirus WYDVGPV |
| Tolecusatellitidae | 133 | 0 | 0.0% | 133 | Betasatellite gossypimultanense、Betasatellite solanisrilankaense |
| Caulimoviridae | 109 | 23 | 21.1% | 86 | Badnavirus fici、Badnavirus maculapiperis |
| Tombusviridae | 96 | 43 | 44.8% | 53 | Luteovirus pashordei、Luteovirus nucipersicae |
| Alphasatellitidae | 91 | 0 | 0.0% | 91 | Ageyesisatellite agerasingaporense、Colecusatellite gossypimultanense |
| Closteroviridae | 88 | 24 | 27.3% | 64 | Velarivirus arecae、Olivavirus flavioleae |
| Alphaflexiviridae | 69 | 27 | 39.1% | 42 | Allexivirus deltallii、Allexivirus ecsallii |
| Virgaviridae | 59 | 31 | 52.5% | 28 | Pomovirus solani、Tobamovirus youcai |
| Bromoviridae | 52 | 24 | 46.1% | 28 | Ilarvirus SnIV1、Ilarvirus CVV |
| Fiersviridae | 43 | 0 | 0.0% | 43 | Chahsmivirus dinebrihabitans、Decadevirus dinebrihabitans |
| Tymoviridae | 43 | 13 | 30.2% | 30 | Marafivirus syrahense、Marafivirus asteroides |
| Pospiviroidae | 40 | 18 | 45.0% | 22 | Apscaviroid betaflavivitis、Pospiviroid parvicapsici |
| Tospoviridae | 36 | 21 | 58.3% | 15 | Orthotospovirus arachiflavi、Orthotospovirus capsicimaculaflavi |
| Genomoviridae | 35 | 0 | 0.0% | 35 | Gemycircularvirus aspar1、Gemycircularvirus bromas1 |
| Fimoviridae | 33 | 7 | 21.2% | 26 | Emaravirus sorbi、Emaravirus actinidiae |

## 4. 建议优先补的 30 个物种

判据：GenBank 记录数 × 无病害名 × 已有数据代理（primer/photo 存在性，symptom 作 0.25 权重）。`score = records × (1 + 0.5·primer + 0.5·photo + 0.25·symptom)`；不引入任何外部经济重要性判断。

注意：列表中可能出现卫星（Betasatellite/Ageyesisatellite）或内源病毒（Alphaendornavirus），它们的病害名通常依附于辅助病毒或并不存在独立病害名，建议人工复核命名归属后再补录。

| # | 物种 | 科 | 记录数 | primer | photo | 得分 |
|---:|---|---|---:|:---:|:---:|---:|
| 1 | *Betasatellite gossypimultanense* | Tolecusatellitidae | 797 | yes | yes | 1793.2 |
| 2 | *Pomovirus solani* | Virgaviridae | 395 | yes | yes | 888.8 |
| 3 | *Velarivirus arecae* | Closteroviridae | 396 | yes | yes | 792.0 |
| 4 | *Vitivirus betavitis* | Betaflexiviridae | 386 | yes | yes | 772.0 |
| 5 | *Begomovirus solanumpalampurense* | Geminiviridae | 318 | yes | yes | 715.5 |
| 6 | *Begomovirus cucurbitachinaense* | Geminiviridae | 297 | yes | yes | 668.2 |
| 7 | *Emaravirus sorbi* | Fimoviridae | 280 | yes | yes | 630.0 |
| 8 | *Begomovirus solanumaustraliaense* | Geminiviridae | 278 | yes | yes | 625.5 |
| 9 | *Begomovirus capsicumindonesiaense* | Geminiviridae | 277 | yes | yes | 623.2 |
| 10 | *Betasatellite solanisrilankaense* | Tolecusatellitidae | 308 | yes | yes | 616.0 |
| 11 | *Ageyesisatellite agerasingaporense* | Alphasatellitidae | 384 | yes | no | 576.0 |
| 12 | *Allexivirus deltallii* | Alphaflexiviridae | 326 | yes | no | 570.5 |
| 13 | *Alphaendornavirus capsici* | Endornaviridae | 365 | yes | no | 547.5 |
| 14 | *Crinivirus flavisolani* | Closteroviridae | 235 | yes | yes | 528.8 |
| 15 | *Colecusatellite gossypimultanense* | Alphasatellitidae | 252 | yes | yes | 504.0 |
| 16 | *Luteovirus pashordei* | Tombusviridae | 251 | yes | yes | 502.0 |
| 17 | *Olivavirus flavioleae* | Closteroviridae | 246 | yes | yes | 492.0 |
| 18 | *Emaravirus actinidiae* | Fimoviridae | 202 | yes | yes | 454.5 |
| 19 | *Rubodvirus prosserense* | Phenuiviridae | 297 | yes | no | 445.5 |
| 20 | *Avsunviroid albamaculaperseae* | Avsunviroidae | 192 | yes | yes | 432.0 |
| 21 | *Nepovirus nigranuli* | Secoviridae | 192 | yes | yes | 432.0 |
| 22 | *Begomovirus euphorbiamusiviflavi* | Geminiviridae | 271 | yes | no | 406.5 |
| 23 | *Trichovirus necroacini* | Betaflexiviridae | 215 | yes | no | 376.2 |
| 24 | *Begomovirus gossypikokranense* | Geminiviridae | 213 | yes | no | 372.8 |
| 25 | *Colecusatellite gossypiumdarwinii* | Alphasatellitidae | 181 | yes | yes | 362.0 |
| 26 | *Allexivirus ecsallii* | Alphaflexiviridae | 235 | yes | no | 352.5 |
| 27 | *Betasatellite solanibangladeshense* | Tolecusatellitidae | 171 | yes | yes | 342.0 |
| 28 | *Allexivirus betallii* | Alphaflexiviridae | 222 | yes | no | 333.0 |
| 29 | *Vitivirus epsilonvitis* | Betaflexiviridae | 164 | yes | yes | 328.0 |
| 30 | *Betasatellite capsi* | Tolecusatellitidae | 217 | yes | no | 325.5 |

`missing_species` 字段按记录数降序输出前 2,000 条；另有 154 个缺口物种未逐条列出（计数已计入 stats）。

## 5. 已有病害名物种的科分布与异常

| 科 | 有病害名物种数 | 占全部已覆盖物种 |
|---|---:|---:|
| Geminiviridae | 104 | 16.6% |
| Potyviridae | 104 | 16.6% |
| Tombusviridae | 43 | 6.8% |
| Solemoviridae | 38 | 6.1% |
| Betaflexiviridae | 38 | 6.1% |
| Secoviridae | 38 | 6.1% |
| Virgaviridae | 31 | 4.9% |
| Rhabdoviridae | 28 | 4.5% |
| Alphaflexiviridae | 27 | 4.3% |
| Closteroviridae | 24 | 3.8% |
| Bromoviridae | 24 | 3.8% |
| Caulimoviridae | 23 | 3.7% |

**零覆盖科（物种数 ≥ 10）**：Tolecusatellitidae（133 种，ssDNA,ssDNA(+/-),ssDNA(-)）；Alphasatellitidae（91 种，ssDNA,ssDNA(+),ssDNA(+/-)）；Fiersviridae（43 种，ssRNA(+)）；Genomoviridae（35 种，ssDNA(+/-)）；Pseudoviridae（22 种，ssRNA-RT）；Endornaviridae（17 种，ssRNA(+)）。

这些 0% 科不是同一类问题：Tolecusatellitidae / Alphasatellitidae 是卫星实体，文献通常只给辅助病毒命名；Endornaviridae / Pseudoviridae 是内源或持久性复制元件；Fiersviridae 是噬菌体科（VMR 把部分物种标为 `plants (S)`）。因此这些科的 0% 主要反映命名习惯与类群性质，不能直接解读为“未研究的植物病原”。

## 6. 方法学与局限

1. **病害名语料有偏**：disease_index 以 DPV 摘要与本地文献句为主（10,773/10,830 条来自文献），覆盖偏向研究热点（Geminiviridae、Potyviridae），冷门科的低覆盖率部分是语料问题。
2. **旧名/聚合名不强行归一**：仍有 999 条链接未能唯一映射（未命中权威别名表或别名歧义，如 `Banana streak virus`、`Citrus leprosis virus` 这类物种复合体/旧名）。按“不猜”原则不强行归属，因此物种覆盖率是**下界**。
3. **宿主口径会漏物种**：VMR `Host source` 为 `unknown (S)`/`invertebrates` 的物种即使实际侵染植物也不进分母；本快照 17,554 个 MSL41 物种中只有 2,782 个标注 plants，故 headline 覆盖率只代表“有植物宿主证据的 ICTV 物种”。反向噪声同样存在：Fiersviridae（43 种）是噬菌体科，却因 `plants (S)` 标注进入分母。
4. **primer/photo 来自 coverage_matrix 的名称精确连接**：557 个物种不在该矩阵中，其 has_primer/has_photo 记为 null，优先分只用可用字段，不会把“未知”当作“没有”。
5. **数据库口径 vs ICTV 口径**：Full/Ref.Info 的物种标签合计 5,734 个，含大量 NCBI 旧名；若按数据库标签统计，覆盖率会因分母膨胀而进一步下降，两种口径不可直接比较。

未匹配名称示例：`Actinidia yellowing virus 2`、`Ageratum yellow vein China virus`、`Alfalfa ringspot-associated virus`、`Aphis glycines virus 1`、`Apple geminivirus`、`Aristotelia chilensis virus 1`、`as sugarcane mosaic virus`、`Asclepias asymptomatic virus`、`Banana streak virus`、`Barley yellow dwarf virus`

