# 生产 RAG 全量 594 题端到端评测报告（Workstream A）

- 评测日期：2026-11-23
- 被测服务：`http://39.106.101.94/knowledge/query`（Nginx → yun280 SSH 反向隧道 → Flask :5002），全程只读，未重启、未改配置
- 线上检索配置（已部署，本次未改动）：`KNOWLEDGE_TOP_K=12`、`PER_DOC=2`、`STRUCT_CAP_BONUS=1`（DPV/ICTV 上限 3）、`STRUCT_EXPAND=1`、`STRUCT_LOOKUP=1`、`FRAG_CHARS=1600`、`EVIDENCE_MODE=hard`
- 数据集：`eval/eval_dataset_v1_clean.jsonl`，n=594
- 新结果：`eval/e2e_rag_v1_full594_prod.jsonl` + `eval/e2e_rag_summary_full594_prod.json`（594/594，`n_errors=0`，无重复 id，运行约 36 分钟）
- 对照基线：`eval/e2e_rag_v1_fusion_prod_594.jsonl`（同 594 题，旧配置 k12/cap2，无 struct 扩展）

## 1. 结论摘要

1. **总体显著提升**：correctness==2 从 432/594（72.7%）升至 474/594（79.8%），**+7.1 pp**，配对 bootstrap 95% CI **[+4.0, +10.3] pp**，McNemar 精确检验 **p = 1.73×10⁻⁵**。improved 68 题 / regressed 26 题。
2. **增益集中在结构化数据源**：ICTV +18.1 pp（p=1.29×10⁻⁵）、DPV +11.8 pp（p=0.0026）均显著；CountryRegs +3.3 pp（p=0.327）与 Papers −3.6 pp（p=0.18）**均不显著**，Papers 的负点估计不能解读为退步。
3. **答案层面的金标证据覆盖同步上升**：470 道有 gold span 的题目上，span 覆盖率 0.764 → 0.810（**+4.67 pp**，95% CI [+2.11, +7.19]），全 span 覆盖 63.0% → 69.4%（McNemar p = 7.65×10⁻⁴）。
4. **延迟未变差**：p50 11.09 s → 10.68 s，p90 15.49 s → 14.22 s，最大 21.1 s，无 >60 s 请求。
5. **可归因范围有限**：标题级 anchor 命中率基本持平（95.8% → 95.3%），引用广度持平（11.09 → 10.73 个标题），因此提升**不是**来自"多召回了一个新文档"，而更可能来自结构化章节扩展带来的章节级上下文；该解释与本次新数据内部的相关性一致（section 命中时 correct 86.0% vs 未命中 50.0%），但因旧基线未记录 section 字段与源文本，**无法在本轮做因果隔离**。

## 2. 方法

- **逐题闭环**：对 594 题逐条 POST 生产接口，记录答案、引用源（含 900 字符摘录）、延迟；再由 `deepseek-chat`（temperature 0）对 `correctness ∈ {0,1,2}`、`grounded ∈ {0,1}`、`hallucination ∈ {0,1}` 打分。
- **配对口径**：新旧结果按 `id` 内连接，实际配对 **594/594**。以 `correctness==2` 为成功判据，统计 `both_correct / improved / regressed / both_wrong`。
- **显著性**：discordant 对做双边精确 McNemar（等价于 b/c 的精确二项检验，b=improved，c=regressed）；差值置信区间用配对 bootstrap（10,000 次重采样，seed=20261123）。分来源检验做了 4 次，未做多重比较校正，报告原始 p 值。
- **证据覆盖**：复用 `eval/gold_spans_594.jsonl` 与 `eval/score_evidence.py` 的 token 归一化（NFKC → 小写 → 非字母数字转空格）判定；一个 span 的全部 token 出现在答案 token 集合中即记为覆盖。另附更严格的顺序子串口径作交叉验证。
- **复现**：
  ```bash
  python -I -X utf8 6.knowledge_rag/eval_e2e_rag.py \
    --questions 6.knowledge_rag/eval/eval_dataset_v1_clean.jsonl \
    --out full594_prod --workers 4
  python -I -X utf8 6.knowledge_rag/eval/full594_analyze.py
  ```

## 3. 总体结果（配对 n=594）

| 指标 | 旧配置 (k12/cap2) | 新配置 (top12/cap2+1/expand) | 变化 |
|---|---|---|---|
| correctness == 2 | 432（72.7%） | 474（79.8%） | **+7.1 pp** |
| correctness == 1（部分） | 42（7.1%） | 34（5.7%） | −1.3 pp |
| correctness == 0（错/拒答） | 120（20.2%） | 86（14.5%） | −5.7 pp |
| grounded == 1 | 90.2% | 96.3% | 见 §7 不可比说明 |
| hallucination == 1 | 7.1% | 3.2% | 见 §7 不可比说明 |
| 显式拒答条数 | 3 | **0** | −3 |
| anchor 标题命中引用 | 95.8% | 95.3% | −0.5 pp |
| anchor 章节命中 | 旧 run 未记录 | 56.6%（全 594 口径）/ **74.0%**（有 section 的 454 题口径） | — |
| 延迟 p50 / p90 | 11,093 / 15,489 ms | 10,677 / 14,220 ms | −416 / −1,269 ms |
| 延迟均值 | 11,477 ms | 10,838 ms | −639 ms |
| 服务端 citation_valid | 100.0% | 99.83%（1 条例外） | — |

**配对转移**（correctness==2 视角）：

| both_correct | improved（旧<2→新=2） | regressed（旧=2→新<2） | both_wrong | McNemar 精确 p | Δ 95% CI |
|---|---|---|---|---|---|
| 406 | **68** | **26** | 94 | **1.73×10⁻⁵** | [+4.0, +10.3] pp |

## 4. 分来源结果

题目按 `eval_dataset_v1_clean.jsonl` 中 anchors 的 source 归组（每题只属一个来源）：CountryRegs 183、DPV 127、ICTV 144、Papers 140。

| 来源 | n | 旧 correct | 新 correct | Δ pp | Δ 95% CI | improved | regressed | McNemar p | 显著性 |
|---|---|---|---|---|---|---|---|---|---|
| CountryRegs | 183 | 71.0% | 74.3% | +3.3 | [−2.2, +8.7] | 16 | 10 | 0.327 | 不显著 |
| DPV | 127 | 61.4% | 73.2% | +11.8 | [+4.7, +18.9] | 19 | 4 | 0.0026 | 显著 |
| ICTV | 144 | 64.6% | 82.6% | +18.1 | [+10.4, +25.7] | 31 | 5 | 1.29×10⁻⁵ | 显著 |
| Papers | 140 | 93.6% | 90.0% | −3.6 | [−7.9, +0.7] | 2 | 7 | 0.180 | 不显著 |

| 来源 | anchor 标题命中 | anchor 章节命中 | 延迟 p50 | grounded（新） | hallucination（新） | 显式拒答（新） |
|---|---|---|---|---|---|---|
| CountryRegs | 93.4% | 92.9%（n=183） | 10,020 ms | 94.0% | 5.5% | 0 |
| DPV | 96.9% | 55.1%（n=127） | 11,809 ms | 96.1% | 3.1% | 0 |
| ICTV | 97.2% | 66.7%（n=144） | 9,050 ms | 97.9% | 1.4% | 0 |
| Papers | 94.3% | n/a（anchor 无 section） | 11,689 ms | 97.9% | 2.1% | 0 |

要点：

- **ICTV 是最大赢家**：+18.1 pp，31 升 5 降；DPV +11.8 pp，19 升 4 降。两者都是 `STRUCT_CAP_BONUS=1` + `STRUCT_EXPAND=1` 直接作用的条目型数据。
- **CountryRegs 方向为正但噪声大**：16 升 10 降相互抵消，p=0.327，不能宣称改善。
- **Papers 点估计为负但不显著**：7 降 2 升，p=0.18，CI 上限 +0.7 pp。逐条核对 7 条回归的 judge 理由：3 条以未覆盖金标关键要点为主（`W3AEjCLtWvOo`、`kX_QEFpBTjPE`、`Y9s72psO7KLV`），3 条因新增额外内容或给出不同结论而偏离（`9Bf3rfR4Yuqu`、`4H3NxjDkR568`、`xI6pM_Cm5vl6`），1 条与金标事实相反（`R0AmkXn8jiY0`，否认 >90% M RNA 相似性证据）；并非检索整体失效。
- 26 条 regressed 中 **16 条仍命中了 anchor 标题**、6 条仍命中 anchor 章节、**0 条变成拒答**，说明回归主要是答案组织/判定口径波动，而非检索失效。

## 5. 金标证据覆盖（新答案）

样本：`gold_spans_594.jsonl` 中 spans 非空的 470 题（其余 124 题无 gold span：CountryRegs 37、DPV 22、ICTV 34、Papers 31，故本节 n=470，非 594）。

| 口径 | 旧答案 | 新答案 | 配对差值 | 显著性 |
|---|---|---|---|---|
| 平均 span 覆盖率（token 集合） | 0.764 | **0.810** | +4.67 pp，95% CI [+2.11, +7.19] | 显著 |
| 全 span 完全覆盖比例 | 63.0% | **69.4%** | 53 升 / 23 降 | McNemar p = 7.65×10⁻⁴ |
| 平均覆盖率（顺序子串，更严格） | 0.725 | 0.773 | +4.8 pp | — |
| 全 span 子串全覆 | 58.5% | 63.8% | — | — |

| 来源 | n | 均值覆盖 | 全覆 | 子串均值 | 子串全覆 |
|---|---|---|---|---|---|
| CountryRegs | 146 | 0.848 | 74.7% | 0.822 | 69.2% |
| DPV | 105 | 0.652 | 50.5% | 0.607 | 46.7% |
| ICTV | 110 | 0.864 | 78.2% | 0.826 | 71.8% |
| Papers | 109 | 0.857 | 71.6% | 0.813 | 65.1% |

指标有效性自检（同一批 470 题，新答案分层）：

| 分层 | n | 均值覆盖 | 全覆 |
|---|---|---|---|
| 新答案 correct==2 | 376 | 0.917 | 82.7% |
| 新答案 correct<2 | 94 | 0.383 | 16.0% |

- 覆盖与 correctness 强相关（0.917 vs 0.383），说明该指标有判别力，不是噪声。
- **DPV 覆盖偏低是度量伪影为主**：DPV 的 gold span 常含单位/写法差异，如 `6 hours` 对答案 `6 h`、`500 nm` 对 `800 nm`，token 集合无法等价；抽查 5 个 DPV 最低覆盖样本中 3 个被判 correctness=2。因此 DPV 的 0.652 应视为下界，实际事实覆盖高于该值。
- 旧答案同口径参考值：均值 0.764、全覆 63.0%（子串 0.725 / 58.5%）。该差值是在同一批 470 个 id 上对新旧答案做同一种字符串匹配得到的**合法配对比较**（不涉及 LLM judge）；其唯一解释限制是旧答案由旧检索配置产生，因此该差值度量的是"两套配置产出的答案"的差异，正是本节要回答的问题。

## 6. 拒答、答案形态与异常

- **显式拒答：新 0 条 / 旧 3 条**。旧的 3 条均以 "Relevant information was not found" 开头（`Xp2j0D-Jowx4`、`hMqlLYw2ki70`、`E7g2MsQXmEIv`），其中前两条新答案已转为 correct==2；第三条 `E7g2MsQXmEIv` 仍为 0 分，属片段未覆盖该事实（金标为 BaYMV P1 的 HC-ProLP 命名提案），新答案明确说明缺口而非拒答。
- 新答案中 **103 条** 含 "Missing from fragments" 显式证据缺口标注（旧 116 条）。另有 37 条答案在正文中出现 "no fragment"、10 条出现 "the retrieved fragments do not"，**均为缺口说明或引用文本，不是开头拒答**。
- 答案均长 3,948 字符（旧 3,880），平均引用 10.73 个源；答案 <50 字符 0 条、<200 字符 0 条、零引用源 1 条。
- **路由异常（既有问题，非本轮回归）**：`3DS6t3_JjSNM`（"When was the family Anaerodiviridae established…"）被路由到 `meta`，返回知识库统计而非答案，0 引用源、correctness=0；旧基线同题同样为 `meta`/0。路由分布 `{kb: 593, meta: 1}`，新旧一致。
- **citation_valid 唯一例外**：`wLsZmNhsbcyk`（阿根廷 ToBRFV 检疫要求）`citation_valid=false`，但有 12 个源且 correctness=2，属引用编号校验问题，不影响答案正确性。
- **无超时/错误**：error 0、>60 s 0 条、最大延迟 21.1 s；运行全程未中断，未触发 `--resume`，一次性写满 594 行。

## 7. 可比性与统计口径警示（务必与数字一起读）

1. **grounded / hallucination 不与旧 run 直接可比**。新 run 的 judge 提示词中 `CITED SOURCE EXCERPTS` 有真实摘录（每源 900 字符 × 4），而旧 run 的 `sources` 只有标题、摘录为空，旧 judge 实际上是在"无证据"条件下判 grounded。因此 90.2% → 96.3% 与 7.1% → 3.2% 只能作为同向旁证，**不能当作效应量**。**correctness 是 gold vs answer 的对比，不受该差异影响，是本报告的主判据。**
2. **judge 是单次 LLM 判定，无人工复核、无重复测量**。绝对正确率含未量化的标注噪声；配对设计只能消除题目难度差异，不能消除 judge 噪声，通常会使检出的差异偏保守。
3. **分来源做了 4 次检验、未校正**。CountryRegs（p=0.327）与 Papers（p=0.18）应明确读作"**不显著**"：前者不能宣称改善，后者不能宣称退步。
4. **anchor 章节命中率的分母**：Papers 的 anchor 没有 section 字段，结构上不可能命中，故全 594 口径 56.6% 被系统性拉低；有意义的读数是 454 题口径的 **74.0%**。
5. **金标覆盖只覆盖 470/594 题**（79.1%），且 DPV 子集受单位/写法差异影响偏低估，见 §5。
6. **延迟为客户端的服务端 `elapsed_ms`**（缺失时回退客户端计时）；新旧同一采集方式，可比，但绝对值受隧道与并发影响。

## 8. 归因分析（本轮能说与不能说的）

- 标题级 anchor 命中 95.8% → 95.3%（8 题恢复 / 11 题丢失），引用广度 11.09 → 10.73 个标题，**anchor 文档在引用中的占比新旧均为 0.12**。因此提升**不能**用"召回了更多/更准的文档标题"解释。
- 68 条 improved 中有 **62 条在旧答案里就已命中 anchor 标题**；即新配置是在"文档已找对"的前提下把答案做得更全。
- 新数据内部：454 道有 section 的题中，**anchor 章节命中时 correct 86.0%（336 题），未命中时 50.0%（118 题）**；improved 中 63.6% 命中章节，regressed 中仅 31.6%。这与 `STRUCT_EXPAND=1` 把 anchor 文档的相邻/目标章节带入上下文、再由 `EVIDENCE_MODE=hard` 约束作答的机制一致。
- 但旧基线没有保存 section 字段与源文本，**无法做"章节命中"的配对对照**，所以上述是机制一致性证据，不是因果证明。若要隔离，需要对同一批题跑一次"关闭 STRUCT_EXPAND"的消融（本轮未做，且受"不改生产配置"约束）。

## 9. 产物清单

| 文件 | 说明 |
|---|---|
| `eval/e2e_rag_v1_full594_prod.jsonl` | 594 条逐题原始结果（答案、引用源含 900 字摘录、judge 标签、延迟） |
| `eval/e2e_rag_summary_full594_prod.json` | runner 自带汇总（n=594, n_errors=0） |
| `eval/full594_prod.log` | 运行日志 |
| `eval/full594_stats.json` | 配对统计全量输出（总体/分来源/覆盖/异常/全部转移明细） |
| `eval/full594_analysis.md` | 由脚本生成的中文表格块 |
| `eval/full594_analyze.py` | 复算脚本（只读既有产物，不触碰生产） |
| `eval/full594_report.md` | 本报告 |
