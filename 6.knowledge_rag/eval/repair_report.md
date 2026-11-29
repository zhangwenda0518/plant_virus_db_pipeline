# 594 题评测集修复报告

生成：`6.knowledge_rag/eval/repair_eval_set.py`（`python -I -X utf8 repair_eval_set.py --kb <kb_sag2.sqlite> --retriever-root <6.knowledge_rag>`）  
KB 快照：`kb_sag2.sqlite`，130,454 条 passages；本次只读。（任务描述写 131,975 条；sqlite 实测 130,454 条 / 189MB。131,975 是 BM25 retriever 从 `databases/` 等源文档切出的 passage 数，见 6.3。）  
原文件未改动；输出为 `eval_dataset_v1_repaired.jsonl` / `repaired_ids.json` / 本报告。

## 0. 结论摘要

| 指标 | 数值 |
|---|---:|
| 原评测集 | 594 |
| R1a 一般/综述（keep=true） | 8 |
| R1b 歧义具体事实（keep=false） | 12 |
| R1 合计 | 20 |
| R2 内容缺口（双库检查后） | 4 |
| R2 词面零证据 / 实际因 R2 删除 | 1 / 0 |
| R3 首锚点误导 | 300 |
| R4 多实体歧义 | 164 |
| 删除（keep=false） | 12（全部来自 R1b；R2 删除 0） |
| 修复后 clean set | 582 |
| clean set 正确率（correctness=2，等权） | 425/582 = 0.7302 |
| 原 594 题正确率 | 432/594 = 0.7273 |

> R1a 保留、R1b 删除；删除题目只改变**测量口径**，不改变系统能力。详见第 6 节。

## 1. 判定口径（可复现的确定性启发式）

### 1.1 归一化

- NFKC；千分位合并（`2,802` / `2 802` → `2802`）；字母数字边界切分（`42kbp` → `42 kbp`）；小写；token = `[a-z0-9]+`。
- 非拉丁文字单独统计，不参与拉丁词匹配（见 6.4 跨语言护栏）。
- STOP = 英文功能词；DOMAIN = 植物病毒学通用词；UNIT = 数字事实比对时忽略的单位词。
- `distinctive(t)`：长度 ≥4 且不属于 STOP/DOMAIN。

### 1.2 实体表（R1/R4 用）

- 唯一标题：DPV（病毒名）、ICTV（科/属/目等）、ViroidDB（类病毒名）；Papers 中形如实体名（含 virus/viroid/viridae/virales/satellite、≤10 词、无句读）的标题。
- ICTV/DPV 正文中的 `Family/Genus/Species/Order/Class/Phylum/Kingdom/Realm:` 字段。
- DPV 正文 `Acronym:` 字符串（去通用缩写）。
- 正文补全：带 taxon 后缀且 KB 中出现的提问词；KB 中出现的全大写缩写；taxon 词根比较（`togaviruses` ↔ `Togaviridae`）。
- 规模：1657 个名称、763 个词根、332 个 DPV 缩写。

### 1.3 规则

**R1 前置条件**：问题与**任一** anchor 标题无 distinctive token 交集，且问题中没有任何 KB 实体名/缩写。
- 作用域护栏：当且仅当所有 anchor 都是 CountryRegs 时不适用 R1（其标题是通报编号，标题词测试无区分力）。不加护栏的字面 R1 计数为 77。

**R1a 一般/综述（keep=true）**：R1 成立，但 gold answer 是概念性的——没有任何 strong entity-bound span（拉丁双名/命名 taxon/登录号/株系/非年份数字/非通用缩写）唯一映射到某个 anchor 文档；**或**问题是 “what roles / what effects / why is X important” 风格且 anchors 全是 Papers。这类题按主题检索即可回答。

**R1b 歧义具体事实（keep=false）**：R1 成立，且至少一个 strong entity-bound span 唯一映射到某个 anchor 文档，所有唯一映射的 strong span 指向同一个文档。问题问的是该条目的具体事实（宿主症状、基因组大小、登录号、滴度、蛋白），但没点名实体，检索器无法知道指哪一条。
- strong span 的类型：非年份数字/登录号/株系（`6 to 20 days`, `2048`, `HHSN272201800013C`）、拉丁双名/命名 taxon（`Chenopodium quinoa`, `genus *Argas*`）、KB 已知病毒/类病毒名、非通用大写缩写（`NIAID`, `TGB1`）。
- 4 位年份（1900–2030）视为文献引用，不算 entity-bound（`2048` 这类滴度仍算数字）；`RNAi`/`RNAs`/`CP`/`TGB` 等分子机制缩写也不算。

**R2 内容缺口（双库）**：某条 gold span 的 content token 集合既不能在同一条 `kb_sag2.sqlite` passage 中同时出现，也不能在 BM25 retriever 的任一源文档中出现，才算缺失。
- `zero KB evidence` = 所有可判定 span 在两库都缺失。
- keep=false 仅当 R2 零证据且 anchor 段落以拉丁文字为主；非拉丁段落（俄语 CountryRegs）只标记不删除。

**R3 首锚点误导**：anchors[0] 与问题无 distinctive token 交集，但其余某个 anchor 有。仅标记，keep=true。

**R4 多实体歧义（可选）**：≥3 个不同 anchor 标题且问题无实体名/缩写。仅标记，keep=true。

### 1.4 E2E 分层与拒答判定

- 用 `e2e_rag_v1_fusion_prod_594.jsonl` 的 `correctness`（0/1/2）。
- 显式拒答：答案去掉 markdown 标题/加粗后，以 `the retrieved fragments do not` / `no fragment` / `relevant information was not found` / `not found in the database` 开头。
- 分层结果：correct=432，partial=42，wrong（非拒答）=92，wrong-refusal=28。与既有口径“92 错答 + 42 部分 + 28 错拒答”一致。

## 2. 计数（按规则、按来源）

来源取 anchors[0].source。

| 规则 | 合计 | CountryRegs | DPV | ICTV | Papers |
|---|---:|---:|---:|---:|---:|
| R1a | 8 | 0 | 3 | 0 | 5 |
| R1b | 12 | 0 | 7 | 5 | 0 |
| R2 | 4 | 4 | 0 | 0 | 0 |
| R3 | 300 | 73 | 86 | 53 | 88 |
| R4 | 164 | 123 | 14 | 5 | 22 |
| 删除 | 12 | 0 | 7 | 5 | 0 |

规则可重叠；下表为互斥归因（按 R1a/R1b→R2→R3→R4 优先）：

| 归因 | 题数 |
|---|---:|
| R1a | 8 |
| R1b | 12 |
| R2 | 4 |
| R3 | 297 |
| R4 | 79 |
| 无标记 | 194 |

## 3. 例子（每条规则 4–6 个）

### R1a 一般/综述（保留）

- `DidA4FLzIar5`（Papers，E2E=2）：What beneficial effects can some plant RNA viruses confer on their hosts under certain conditions?
  - strong spans=无；唯一映射文档=无。
- `9Bf3rfR4Yuqu`（Papers，E2E=2）：What roles have plant viruses been engineered to perform in vaccine development and cancer treatment?
  - strong spans=无；唯一映射文档=无。
- `u42T8YOBFBkF`（Papers，E2E=2）：What is the core antiviral mechanism that plants rely on to defend against abiotic and biotic stresses?
  - strong spans=无；唯一映射文档=无。
- `FNxIcQklrkjd`（Papers，E2E=1）：What potential biosafety concerns are associated with conventional strategies that involve inserting viral genes into the plant genome?
  - strong spans=无；唯一映射文档=无。
- `28S2bcR5hJcw`（Papers，E2E=2）：What growing concern is associated with the increased globalization of agriculture regarding plant viruses, and what areas of advancing knowledge are 
  - strong spans=无；唯一映射文档=无。
- `75yDWbupPahI`（DPV，E2E=2）：What happens to the infectivity of particles of the type strain in soybean sap after heating for 10 min at 55° to 60°C?
  - strong spans=无；唯一映射文档=无。

> R1a 也包含少数具体问题，但其 gold span 只有文献年份等非 entity-bound 证据（如 `75yDWbupPahI`），按保守原则保留而非误删。

### R1b 歧义具体事实（删除）

- `-Q44y2yxVPhL`（DPV，E2E=0）：What diagnostic symptoms does Chenopodium quinoa exhibit after infection, and how long do they take to appear?
  - entity-bound span=`6 to 20 days`（number）唯一映射到 `('DPV', 'Lilac ring mottle virus')`；问题未点名该文档。
- `EQ27EwuENS-1`（DPV，E2E=0）：Which plant species is recommended as a propagation and assay host, and why is no local lesion host available?
  - entity-bound span=`Chenopodium quinoa`（binomial）唯一映射到 `('DPV', 'Lilac ring mottle virus')`；问题未点名该文档。
- `A_UCMyft_muP`（DPV，E2E=0）：What antisera titres were obtained in precipitin tube tests after immunizing rabbits over a 3-week period?
  - entity-bound span=`2048`（number）唯一映射到 `('DPV', 'Pelargonium flower break virus')`；问题未点名该文档。
- `_z1eZA-xmv-C`（DPV，E2E=1）：What serological and microscopic techniques have been used to study antisera against the virus, and what titres were observed in rabbits?
  - entity-bound span=`100,000`（number）唯一映射到 `('DPV', 'Maize chlorotic dwarf virus')`；问题未点名该文档。
- `Hqtvor4961ex`（ICTV，E2E=2）：What contract supported the work described in the disclaimer, and which organizations were involved as contractors and subcontractors?
  - entity-bound span=`NIAID`（acronym）唯一映射到 `('ICTV', 'Qinviridae')`；问题未点名该文档。
- `U-MKjDhlf1qF`（DPV，E2E=2）：What sizes of virus particles are found in purified preparations versus in cells of infected plants and insects?
  - entity-bound span=`75–80 nm`（number）唯一映射到 `('DPV', 'Rice black streaked dwarf virus')`；问题未点名该文档。

### R2 内容缺口（双库都缺失）

- `fuYutFC0i18x`（CountryRegs，E2E=0）：Which quarantine pest causes Pierce's disease of grapevines according to the list of quarantine pests of the Eurasian Economic Union?
  - 双库缺失 span：["Bacteriosis of grapes (Pierce's disease"]；仅 BM25 源文档有：[]；可判定 span 数=1；词面零证据=True；因跨语言保留=True。
- `EIQUfcm3Sjm7`（CountryRegs，E2E=2）：What action may an Inspector take regarding nursery stock to ensure it is free from diseases and pests?
  - 双库缺失 span：['Examine and detain']；仅 BM25 源文档有：[]；可判定 span 数=2；词面零证据=False；因跨语言保留=False。
- `-5MWh0LeD3-c`（CountryRegs，E2E=2）：Which international standard is referenced as relevant to the notified food additive measures?
  - 双库缺失 span：['is checked, and the standard is identified as']；仅 BM25 源文档有：[]；可判定 span 数=5；词面零证据=False；因跨语言保留=False。
- `K_-uEUnmvNyL`（CountryRegs，E2E=2）：Which specific regions or countries are likely to be affected by Japan's emergency measures concerning Tomato mottle mosaic virus?
  - 双库缺失 span：['is checked and **India** is listed (rather than']；仅 BM25 源文档有：[]；可判定 span 数=6；词面零证据=False；因跨语言保留=False。

### R3 首锚点误导

- `3EhYx4A-CCXY`（CountryRegs，E2E=0）：What items are included in the list of IPP resources and tools presented at the Caribbean IPP workshop?
  - anchors[0]=`Virgin Islands US  CFR-2010-title7-vol5-sec318-60` 与问题无交集；真正相关的是 `Grenada  1132904430361 Caribbean IPP workshop report Appendices`。
- `6PHHCi2-5iLo`（CountryRegs，E2E=0）：Which pest species are included in the A2 list of Internal Plant Quarantine Pests of Iran under the category of insects and other arthropods
  - anchors[0]=`Armenia  G SPS N ARM 62` 与问题无交集；真正相关的是 `Iran  Islamic republic of Iran Gocw80L`。
- `96ptcD4tnNLU`（CountryRegs，E2E=0）：What food safety objective does Bangladesh's proposed regulation pursue, and which international standard does it reference?
  - anchors[0]=`Egypt  G SPS N EGY 181` 与问题无交集；真正相关的是 `Bangladesh  G SPS N BGD 3`。
- `Bcx7pcBjgPs9`（CountryRegs，E2E=0）：According to the Kazakhstan notification, which trading partners are likely to be affected by the proposed measure?
  - anchors[0]=`Ecuador  G SPS N ECU 399` 与问题无交集；真正相关的是 `Kazakhstan  G SPS N KAZ 77`。
- `LktGkf5aen0Q`（CountryRegs，E2E=0）：Which phytoplasma species are listed as regulated pests in Egypt's document?
  - anchors[0]=`Paraguay  G SPS N PRY 34` 与问题无交集；真正相关的是 `Egypt  EgyptPathogens  Bacteria - Fungus - Virus - Nematodes -phytoplasma`。
- `PX-gvqOnKwp8`（CountryRegs，E2E=0）：Which international standard does Morocco's regulation reference, and does the proposed regulation conform to it?
  - anchors[0]=`Georgia  G SPS N GEO 34` 与问题无交集；真正相关的是 `Morocco  G SPS N MAR 112`。

### R4 多实体歧义

- `3HI99nZodi_Y`（CountryRegs，E2E=0）：What phytosanitary measure does Costa Rica establish under notification G/SPS/N/CRI/210, and which plant species does it cover?
  - 3 个不同 anchor 标题，问题中无实体名/缩写。
- `3NBc-HpLBtZU`（CountryRegs，E2E=0）：What is the stated objective and rationale for Georgia's proposed regulation defining health certificate models for animal by-products?
  - 3 个不同 anchor 标题，问题中无实体名/缩写。
- `6PHHCi2-5iLo`（CountryRegs，E2E=0）：Which pest species are included in the A2 list of Internal Plant Quarantine Pests of Iran under the category of insects and other arthropods?
  - 3 个不同 anchor 标题，问题中无实体名/缩写。
- `8aboK08S9yQz`（CountryRegs，E2E=0）：What action does Tonga's Division take when exports do not comply with Plant Quarantine Regulations and importing country requirements?
  - 3 个不同 anchor 标题，问题中无实体名/缩写。
- `96ptcD4tnNLU`（CountryRegs，E2E=0）：What food safety objective does Bangladesh's proposed regulation pursue, and which international standard does it reference?
  - 3 个不同 anchor 标题，问题中无实体名/缩写。
- `ANJFF7kpJb5q`（CountryRegs，E2E=0）：Which organisms are listed as quarantine pests in Morocco in 2018 that belong to the category Viruses and viroids?
  - 3 个不同 anchor 标题，问题中无实体名/缩写。

## 4. 与 E2E 错误的重叠

| 分层 | n | 任一标记 | R1a | R1b | R2 | R3 | R4 | 任一 R1b/R2 | 任一 R1a/R1b/R2/R3 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| wrong | 92 | 57 | 0 | 3 | 1 | 39 | 24 | 4 | 42 |
| partial | 42 | 32 | 1 | 2 | 0 | 26 | 8 | 2 | 29 |
| wrong_refusal | 28 | 19 | 0 | 0 | 0 | 13 | 8 | 0 | 13 |
| correct | 432 | 292 | 7 | 7 | 3 | 222 | 124 | 10 | 237 |

- R1a（保留）：correct 7/432、partial 1/42、wrong 0/92、wrong-refusal 0/28。
- R1b（删除）：correct 7/432、partial 2/42、wrong 3/92、wrong-refusal 0/28。
- R1b/R2（真正可删除的评测缺陷）在错答层命中 4/92 = 4.3%，在部分层 2/42 = 4.8%，在错拒答层 0/28 = 0.0%，在正确层 10/432 = 2.3%。
- 若计入 R3 弱信号，任一 R1a/R1b/R2/R3 在错答层命中 42/92 = 45.7%，正确层 237/432 = 54.9%；R3 并不富集错误。

| 规则 | wrong | partial | wrong-refusal | correct |
|---|---:|---:|---:|---:|
| R1a | 0/92 = 0.0% | 1/42 = 2.4% | 0/28 = 0.0% | 7/432 = 1.6% |
| R1b | 3/92 = 3.3% | 2/42 = 4.8% | 0/28 = 0.0% | 7/432 = 1.6% |
| R2 | 1/92 = 1.1% | 0/42 = 0.0% | 0/28 = 0.0% | 3/432 = 0.7% |
| R3 | 39/92 = 42.4% | 26/42 = 61.9% | 13/28 = 46.4% | 222/432 = 51.4% |
| R4 | 24/92 = 26.1% | 8/42 = 19.0% | 8/28 = 28.6% | 124/432 = 28.7% |

- 结论：R1a 在正确层占比高（保留正确）；R1b 在错误层有明显富集（删除），但绝对量小；R3/R4 的命中率在错误层不高于正确层。**评测缺陷解释不了 92 错答 + 42 部分 + 28 错拒答的主体**，主体是检索/上下文装配/生成侧的系统错误。

## 5. 修复后 clean set 的正确率

- clean set：582 题；correctness=2：425；正确率 **0.7302**（原 594 题为 0.7273）。
- 被删除 12 题（全部 R1b）中 correctness=2 的有 7 题；partial 2；wrong 3。
- 正确率按题等权，不按来源加权。

## 6. 解释与限制

### 6.1 删除 R1b/R2 是测量决定，不是系统改进

R1b 删除的是“具体事实无实体”的题；R2 标记的是“按当前 KB 无法用 gold span 核实答案”的题。把它们移出分母只改变**测量口径**，不说明检索或生成变好了；任何“修复后正确率提升”的表述都必须同时报告删除题数和删除原因。
本题集实际 R2 命中 4 题（correct 3、partial 0、wrong 1），其中词面零证据 1 题；因该题事实以俄语存在于 KB（见 6.4），实际因 R2 删除 0 题。
**因此本集没有因“KB 内容缺失”而必须删除的题**；R2 只是把少数题标为“双库词面证据不全”，供人工复核。若未来版本真的删除了 R2 零证据题，那是测量口径决定（这些题按当前 KB 不可答），不是系统质量提升。
若把 4 题全部删除，正确率会从 0.7273 变为 0.7271——变化来自分母和 3 道原本答对的题，与系统能力无关。

### 6.2 Pyrstoviridae 反例：失败在检索/上下文侧，不是 KB 缺口

任务描述里“Pyrstoviridae 的种名只存在于 ICTV 表格”在本 KB 快照中不成立：`Hatrivirus caudatum` 就在 rowid 10933（ICTV Pyrstoviridae Summary）的正文表格里，偏移 443；`42 kbp` 在偏移 603。
因此 `CUnVGRH0opx0`（species name）、`ZU28xLXSN3oT`（morphology）等题不被 R2 标记——它们的事实存在。这些题的答案是“未在片段中找到”，属于**检索/上下文装配/生成侧失败，不是 KB 内容缺口**，也不是评测题缺陷。

### 6.3 R2 已在两个 passage store 上检查

- `kb_sag2.sqlite` 是 dense leg 的 passage store（130,454 条）；BM25 retriever 从 `databases/`、`7.literature_tracker/` 等源文档另行切出 131,975 条 passage。两者不是同一个 store。
- 本报告的 R2 先查 sqlite；sqlite 缺失的 span 再查 BM25 源文档（本次索引 50501 个文档）。只有**两库都缺失**才算 R2。
- 双库检查把 R2 从 7 条（仅 sqlite 缺失）降到 4 条；有 3 条 span 只在 BM25 源文档中存在（如 `Official testing requirement`、`is checked ... option for`），不是内容缺口。
- 125 题没有可判定的 gold span（`gold_spans_594.jsonl` 为空或全是停用词/单位词），R2 无法评估；其中被 R1a/R1b 命中的按 R1 处理，其余保留。
- R2 是词面证据测试：同义改写、跨语言、单位换算（350 kbp vs 350,000 bp）都可能造成假缺失。当前实现已合并千分位、切分数字字母、忽略单位词；严格全 token 时 R2 为 12 题，多出的 5 题是 `nt`/`nucleotides` 单位写法差异。

### 6.4 跨语言护栏

CountryRegs 含大量俄语原文（如 EAEU 清单）。`fuYutFC0i18x` 的 gold span 是英文翻译 “Bacteriosis of grapes (Pierce's disease”，KB 里对应的是 rowid 126460 的 “Бактериоз винограда (болезнь Пирса)”。
纯拉丁词面匹配会把这种题误判为内容缺口；因此当 anchor 段落非拉丁字母占比 ≥20% 时，R2 只标记、不删除。

### 6.5 R1a/R1b 的精度与代价

- R1a 8 题（keep=true）：其中 7 题 E2E 正确、1 题 partial、0 题 wrong。这批是“what roles / what effects / 机制/生物安全”类综述题，或 gold span 只有文献年份等非 entity-bound 证据的保守保留题；按主题检索可答。
- R1b 12 题（keep=false）：其中 7 题 E2E 正确、2 题 partial、3 题 wrong。即使部分题 E2E 正确，它们仍是“具体事实但无实体”的歧义题；正确性来自上下文碰巧包含目标条目，不代表题面可唯一检索。
- keep=false 从上一版的 20 题降到 12 题（-40%）：8 道一般/综述/无 entity-bound span 的题改为 R1a 保留。
- 不加 CountryRegs 护栏时字面 R1 为 77 题，其中大量是可用产品/法规词定位的正确题；护栏避免把它们误删。
- R1b 仅依赖 gold span 与 anchor 的唯一映射；若某题的具体事实没有被 gold span 捕获（如只有文献年份），会落到 R1a 保留（保守）。

### 6.6 R3 是弱信号

R3 命中 300 题（50.5%），且正确层命中率不低于错误层；它只说明首锚点与问题词面无关，不能单独作为删除依据。保留 keep=true，供检索诊断使用。
