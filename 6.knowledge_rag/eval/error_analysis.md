# RAG 评测统计显著性与错误分析

生成时间：2026-11-22 17:05　｜　脚本：`6.knowledge_rag/analyze_significance.py`　｜　重采样：10,000 次，seed=20261122，95% 百分位区间　｜　k=10

命中判定：检索结果中出现任一 anchor 的 `(source, title, section)` 三元组（`-` 归一为空串）即算命中；指标按题计算，配对键为题目 id。

## 1. 配对 bootstrap 显著性（10,000 次重采样，95% CI）

Δ 定义为「系统 B − 系统 A」。p 值为双边、零假设 Δ=0 的百分位 bootstrap p；二值指标另附精确 McNemar 检验，连续指标（MRR）另附 Wilcoxon 符号秩检验。

| 对比 | 指标 | n | A | B | Δ | 95% CI | bootstrap p | 精确/补充检验 p |
|---|---|---:|---:|---:|---:|---|---:|---:|
| bm25_raw → bm25+rerank | Recall@10 | 596 | 0.8473 | 0.9060 | 0.0587 | [0.0352, 0.0839] | 0.0002 | <0.0001 (McNemar) |
| bm25_raw → bm25+rerank | MRR | 596 | 0.7382 | 0.7788 | 0.0406 | [0.0136, 0.0685] | 0.0056 | 0.0058 (Wilcoxon) |
| bm25_raw → bm25+union+rerank | Recall@10 | 596 | 0.8473 | 0.9010 | 0.0537 | [0.0302, 0.0789] | 0.0002 | <0.0001 (McNemar) |
| bm25_raw → bm25+union+rerank | MRR | 596 | 0.7382 | 0.7741 | 0.0360 | [0.0081, 0.0637] | 0.0104 | 0.0160 (Wilcoxon) |
| 多跳 bm25 → sag2_quota | all-hops recall@10 | 68 | 0.1324 | 0.5000 | 0.3676 | [0.2206, 0.5147] | 0.0002 | <0.0001 (McNemar) |

McNemar 不一致对（baseline 独有命中 / 新系统独有命中）：bm25→rerank = 10/45，bm25→union = 14/46，多跳 bm25→sag2_quota = 5/30。

多跳提升并不均匀：country_dpv 的 all-hops recall 从 0.1091 升至 0.5818（n=55），但 resistance_dpv 从 0.3000 降至 0.2000（n=10），compound_dpv 两者均为 0（n=3）。因此“多跳显著提升”应限定为由 country_dpv 子集驱动。

Holm 校正（7 个主要检验）：e2e_full_mcnemar p_holm<0.0001；retrieval_recall_bm25_vs_rerank p_holm=0.0012；retrieval_recall_bm25_vs_union p_holm=0.0012；multihop_all_hops_bm25_vs_sag2 p_holm=0.0012；retrieval_mrr_bm25_vs_rerank p_holm=0.0168；retrieval_mrr_bm25_vs_union p_holm=0.0208；e2e_common_mcnemar p_holm=0.1250。校正后结论不变。

## 2. 端到端（correctness >= 2 二值化）

### 2.1 120 道共同题的配对 McNemar 精确检验

| n | 基线正确率 | hybrid 正确率 | Δ | both correct | 基线独有 | hybrid 独有 | both wrong | McNemar p |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 120 | 0.9500 | 0.9833 | 0.0333 | 114 | 0 | 4 | 2 | 0.1250 |

> 该子集基线正确率已达 0.9500，显著高于基线全集（0.7054，n=594）；hybrid 相对基线的净提升仅 4 题，McNemar 不显著（p=0.1250）。因此这 120 题不能用来声称端到端提升，只能作为同题配对的一致性检查。
> 注：当基线独有对为 0 时，配对的百分位 bootstrap 区间会给出不包括 0 的区间（本数据为 [0.0083, 0.0667]），这是稀疏不一致对下的反保守现象；本文的推断结论以精确 McNemar 为准，该区间仅作描述。

### 2.2 各系统正确率、grounded 率、幻觉率（bootstrap 95% CI）

| 系统 | n | 正确率 | bootstrap 95% CI | Wilson 95% CI | grounded 率 | bootstrap 95% CI | 幻觉率 | bootstrap 95% CI |
|---|---:|---:|---|---|---:|---|---:|---|
| 基线（全集） | 594 | 0.7054 | [0.6684, 0.7407] | [0.6675, 0.7406] | 0.8232 | [0.7912, 0.8535] | 0.0438 | [0.0286, 0.0606] |
| hybrid（120 题子集） | 120 | 0.9833 | [0.9583, 1.0000] | [0.9413, 0.9954] | 1.0000 | [1.0000, 1.0000] | 0.0000 | [0.0000, 0.0000] |
| hybrid（全集） | 594 | 0.8367 | [0.8064, 0.8653] | [0.8048, 0.8642] | 0.9495 | [0.9310, 0.9663] | 0.0438 | [0.0286, 0.0606] |

全集对比已自动纳入：`e2e_rag_v1_hybrid_full_594.jsonl`（594 行）。正确率 0.8367，grounded 0.9495，幻觉率 0.0438；与基线的配对 McNemar p<0.0001（n=594）。

注：n=120 且全部 grounded=1 时，百分位 bootstrap 在边界退化为 [1.0000, 1.0000]，故同时给出 Wilson 区间。

### 2.3 120 题子集构成与选择偏倚

| 来源 | 基线 n | 基线正确率 | hybrid 120 n | 该来源覆盖率 | hybrid 120 正确率 |
|---|---:|---:|---:|---:|---:|
| CountryRegs | 183 | 0.5191 | 0 | 0.0000 | — |
| DPV | 127 | 0.7244 | 0 | 0.0000 | — |
| ICTV | 144 | 0.6944 | 0 | 0.0000 | — |
| Papers | 140 | 0.9429 | 120 | 0.8571 | 0.9833 |

> hybrid 的 120 题**全部来自 Papers**（覆盖 Papers 基线题的 0.8571），DPV / ICTV / CountryRegs 均为 0。Papers 是基线正确率最高的来源（0.9429），而 CountryRegs 仅 0.5191。因此这 120 题是“最容易”的子集：基线在其中的正确率（0.9500）几乎等于 Papers 全类的正确率（0.9429），远高于基线全集（0.7054）。端到端提升的结论必须等 594 题全集文件补齐后再下，当前子集不能外推。

## 3. bm25+rerank 未召回题错误分析（k=10）

### 3.1 总览

- 题目数：596；命中：540；未召回：56；Recall@10 = 0.9060（bm25_raw 为 0.8473）。
- 说明：按已保存的 details 逐题重算为 **56** 个未召回题；任务描述中的 55 与重算差 1，本文以重算值 56 为准。

### 3.2 按锚点来源（以 `anchors[0].source` 归组）

| 来源 | n | 命中 | 未召回 | Recall@10 | 占全部未召回比例 |
|---|---:|---:|---:|---:|---:|
| CountryRegs | 184 | 148 | 36 | 0.8043 | 0.6429 |
| DPV | 128 | 116 | 12 | 0.9062 | 0.2143 |
| ICTV | 144 | 138 | 6 | 0.9583 | 0.1071 |
| Papers | 140 | 138 | 2 | 0.9857 | 0.0357 |

来源间召回率差异：χ²=37.4164，df=3，p<0.0001。

### 3.3 章节级未命中 vs 文档级已命中

- 未召回题中，正确文档（source+title）已出现在 top-10 的：10 / 56（0.1786）。
- 未召回题中，top-10 内有 ≥3 个同文档 chunk 的：14；top-10 全为同一文档的：3；top-10 平均不同文档数：8.2143。
- 解释：bm25+rerank 配置未施加同文档配额（BM25 基线有 doc cap），单文档多 chunk 会挤占名额；另有部分失败是 gold 的 section 粒度与 chunk 切分不一致。

### 3.4 问题长度与召回

| 词数区间 | n | 命中 | Recall@10 |
|---|---:|---:|---:|
| 1-10 | 41 | 37 | 0.9024 |
| 11-15 | 179 | 157 | 0.8771 |
| 16-20 | 246 | 223 | 0.9065 |
| 21-30 | 129 | 122 | 0.9457 |
| 31-999 | 1 | 1 | 1.0000 |

命中题平均词数 17.2481，未命中题 16.0000；point-biserial r=0.0795，p=0.0524，n=596。未出现“问题越长越难”的趋势：21–30 词区间召回最高（0.9457），31+ 仅 1 题；相关性弱且处于显著边缘。

### 3.5 问题类型粗分

多标签口径（“含”即计入，允许重叠）：

| 类型 | n | 命中 | 未召回 | Recall@10 | Fisher 精确检验 vs 其余 |
|---|---:|---:|---:|---:|---:|
| abbreviation | 116 | 113 | 3 | 0.9741 | p=0.0039 |
| binomial | 35 | 33 | 2 | 0.9429 | p=0.7628 |
| country | 123 | 102 | 21 | 0.8293 | p=0.0026 |

互斥口径（优先级：国家名 > 拉丁双名 > 全大写缩写 > 其余）：

| 类型 | n | 命中 | Recall@10 |
|---|---:|---:|---:|
| country | 123 | 102 | 0.8293 |
| binomial | 29 | 27 | 0.9310 |
| abbreviation | 93 | 92 | 0.9892 |
| other | 351 | 319 | 0.9088 |

规则：缩写=2–10 位全大写词（忽略斜杠分隔的法规编号）；拉丁双名=首字母大写属名+小写种加词且词尾符合拉丁词缀、排除英文停用词；国家名=190 国列表+别名。多标签题共 28 道。

### 3.6 八个典型失败案例

排名为 gold 三元组在对应 top-10 中最早出现的位次；`>10` 表示未进入 top-10，括注表示某个 gold 文档的其它章节已在 top-10、但目标 section 未命中。案例按失败机制分层选取：4 个重排损伤 + 4 个两次均未召回，覆盖 CountryRegs / ICTV / DPV / Papers 四类来源。

**案例 1（`ICEpNcXu4uAx`，CountryRegs，重排损伤）**

- 问题：What additional declaration must accompany the phytosanitary certificate for seeds under China's notification G/SPS/N/CHN/1223 regarding ToBRFV?
- 锚点：[CountryRegs] Costa Rica  G SPS N CRI 210 § Costa Rica — G/SPS/N/CRI/210；[CountryRegs] Paraguay  G SPS N PRY 38 § Paraguay — G/SPS/N/PRY/38；[CountryRegs] China  G SPS N CHN 1223 § China — G/SPS/N/CHN/1223
- BM25 排名：5　｜　bm25+rerank 排名：>10
- 失败原因假设：同一通知的 Add.1/Add.2 补充件与正件高度同质，重排器把补充件排在正件之前，top-10 被同族变体占满而正件跌出；同时 gold 锚点混入了 Costa Rica、Paraguay 等无关文档，属标注噪声。

**案例 2（`FduJRv9G3dXG`，CountryRegs，重排损伤）**

- 问题：Which pest is described as a major vector of hoja blanca virus in the Papua New Guinea list?
- 锚点：[CountryRegs] Papua New Guinea  Papua New Guinea ZDpBFe9 § Papua New Guinea — Papua_New_Guinea_ZDpBFe9.docx；[CountryRegs] Russian Federation  Russia Hqd6YSv § Russian Federation — Russia_Hqd6YSv.pdf；[CountryRegs] Armenia  List of Regulated Pests § Armenia — List_of_Regulated_Pests.pdf
- BM25 排名：1　｜　bm25+rerank 排名：>10
- 失败原因假设：查询同时包含实体（hoja blanca virus）与地理约束（Papua New Guinea），重排器被病毒主题吸引，把 8/10 个名额给了 DPV/Papers 的病毒页面，唯一包含国家名录的文档（BM25 第 1 名）被挤出，属地理约束丢失。

**案例 3（`ZU28xLXSN3oT`，ICTV，重排损伤）**

- 问题：What is the morphology of the Pyrstoviridae virion?
- 锚点：[ICTV] Pyrstoviridae (Interim Report) § Summary
- BM25 排名：1　｜　bm25+rerank 排名：>10
- 失败原因假设：BM25 第 1、2 名就是正确的 Pyrstoviridae Summary，但重排器被通用的 "morphology of virion" 模板匹配带偏，用常见科的 Morphology 章节替换了稀有科名文档，说明重排器对低频实体名缺乏权重。

**案例 4（`ueG6NzaPjw9d`，ICTV，两次均未召回）**

- 问题：What protein coats the dsRNAs of viruses in the family Polymycoviridae and what are its characteristics?
- 锚点：[ICTV] Caliciviridae § Summary；[ICTV] Adenoviridae § Derivation of names；[ICTV] Polymycoviridae § Proteins；[ICTV] Potyviridae § Derivation of names
- BM25 排名：>10（同文档其他章节在 top-10）　｜　bm25+rerank 排名：>10（同文档其他章节在 top-10）
- 失败原因假设：重排后 top-10 全部是 Polymycoviridae 的不同章节，却恰好没有 gold 要求的 Proteins 节：重排配置未做同文档配额（doc cap），单文档挤占全部名额，造成"文档命中、章节未命中"。

**案例 5（`gul5E2nan8sd`，DPV，重排损伤）**

- 问题：What is the natural host range of Satsuma dwarf virus, and to how many plant families can it be transmitted mechanically?
- 锚点：[DPV] Potyviridae family § Genome Properties；[DPV] Saguaro cactus virus § Figures；[DPV] Satsuma dwarf virus § Host Range and Symptomatology
- BM25 排名：1　｜　bm25+rerank 排名：>10
- 失败原因假设：BM25 第 1 名即正确的 Satsuma dwarf virus 宿主范围章节；查询是包含两个子问题的长句，重排器将其泛化成 "host range" 模板，丢失主体病毒名，被 Apple mosaic 等同类章节挤出。

**案例 6（`YJZ3VydthuuD`，DPV，两次均未召回）**

- 问题：Which nematode species is associated with the type strain of Arabis mosaic virus?
- 锚点：[DPV] Nepovirus group § Members；[DPV] Cereal chlorotic mottle virus § Host Range and Symptomatology；[DPV] Clitoria yellow vein virus § Purification；[DPV] Tobacco mosaic virus § Strains
- BM25 排名：>10（同文档其他章节在 top-10）　｜　bm25+rerank 排名：>10
- 失败原因假设：gold 指向 Nepovirus group 的 Members 节（属级分类证据），而查询实体 Arabis mosaic virus 使 BM25 与重排都集中在 ArMV 自身页面，跨文档的属级证据无法召回；锚点集合还混入 3 篇无关文档。

**案例 7（`os68Shjg5Y0D`，CountryRegs，两次均未召回）**

- 问题：Which pests are listed as quarantine pests absent from Argentina under the ACARINA category?
- 锚点：[CountryRegs] Malaysia  Malaysia zEu4l6U § Malaysia — Malaysia_zEu4l6U.pdf；[CountryRegs] Argentina  LISTADO DE PLAGAS REGLAMENTADAS PARA ARGENTINA § Argentina — LISTADO_DE_PLAGAS_REGLAMENTADAS_PARA_ARGENTINA.pdf；[CountryRegs] Panama  G SPS N PAN 106 § Panama — G/SPS/N/PAN/106
- BM25 排名：>10　｜　bm25+rerank 排名：>10
- 失败原因假设：目标文档标题与正文为西班牙语（LISTADO DE PLAGAS...），与英文模板查询存在词面/语种错配；各国名录模板又高度同质，仅靠国家名无法区分，BM25 与重排都退化为随机国家列表。

**案例 8（`v03KXemJBMck`，Papers，两次均未召回）**

- 问题：How does RNA silencing function as an antiviral defense in plants, and what counter-strategy do many plant viruses employ against it?
- 锚点：[Papers] Identification of PVY-N on potato and tobacco in Tehran and Mazandaran provinces. § （空）；[Papers] The structures of a naturally empty cowpea mosaic virus particle and its genome-containing counterpart by cryo-electron microscopy. § （空）；[Papers] Complete genome sequence of a tentative new caulimovirus from the medicinal plant Atractylodes macrocephala. § （空）；[Papers] RNA silencing in plants--defense and counterdefense. § （空）
- BM25 排名：>10　｜　bm25+rerank 排名：>10
- 失败原因假设：检索到的 10 篇均为 RNA silencing 主题的正确综述，但 gold 的 4 个锚点中 3 篇与问题无关且遗漏了最相关综述，说明该题的失败主要来自锚点标注噪声，而非检索能力不足。

### 3.7 结论与改进方向

1. **CountryRegs 是主要短板**：占未召回题的 0.6429，该类召回率 0.8043，显著低于其他来源（χ² p<0.0001）。各国名录/通报模板高度同质，国家名与文档编号是唯一区分信号，BM25 与 cross-encoder 都容易退化为模板匹配。
2. **重排需要同文档配额**：14 个未召回题的 top-10 含 ≥3 个同文档 chunk，3 个题 top-10 全部来自同一文档。对 bm25+rerank 施加与 bm25_raw 相同的 doc cap（每文档≤2）可直接消除这一类失败。
3. **章节级锚点与 chunk 切分不一致**：10 个未召回题的正确文档已在 top-10，仅缺目标 section。建议论文同时报告 section 级与 document 级召回，或按 section 对齐 chunk。
4. **锚点噪声不可忽视**：多锚点题（最多 7 个）中常见与问题无关的来源（如 CountryRegs 题混入 Ireland/Paraguay 文档，Papers 题混入无关论文）。案例 8 的检索结果语义上正确但不在 gold 中，说明部分“失败”是标注问题。建议按“至少一个锚点命中”主报，同时报告全锚点命中率作为敏感性分析。
5. **长度不是解释变量**：point-biserial r=0.0795（p=0.0524，边缘），未命中题平均词数反而略低（16.0000 vs 17.2481），不应把失败归因于问题过长。

## 附：论文可直接引用的显著性结论

bm25+rerank 相对 bm25_raw 的 Recall@10 提升 0.0587（95% CI [0.0352, 0.0839]，bootstrap p=0.0002，McNemar p<0.0001）显著；MRR 提升 0.0406（95% CI [0.0136, 0.0685]，p=0.0056）显著；bm25+union+rerank 的 Recall@10 提升 0.0537（95% CI [0.0302, 0.0789]，p=0.0002）显著；多跳 all-hops recall 提升 0.3676（95% CI [0.2206, 0.5147]，p=0.0002）显著；端到端 120 道共同题上 correctness≥2 的 McNemar 精确检验不显著（基线 0.9500 → hybrid 0.9833，Δ=0.0333，不一致对 0/4，p=0.1250）；全集 594 题配对 McNemar p<0.0001（n=594），显著。Holm 校正后上述显著结论保持不变。
