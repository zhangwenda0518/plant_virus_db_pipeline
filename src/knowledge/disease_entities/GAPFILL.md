# 病害覆盖率缺口定向补种（Top30 物种）

生成时间：2026-11-03T08:48:37Z　｜　脚本：`src/knowledge/disease_entities/gapfill_diseases.py`　｜　数据：`data/site/disease_gapfill.json`

## 1. 结论摘要

| 指标 | 数值 |
|---|---:|
| 目标物种 | 30 |
| 命中物种（≥1 条候选链接） | **4** |
| 未命中物种 | 26 |
| 候选链接 | **4** |
| confident（显式因果） | **3** |
| needs_review（关联/共现/标题） | 1 |
| 涉及病名（去重） | 3 |
| 新增病名（不在已发布层） | **2** |
| 与已发布层重复而跳过的链接 | 0 |

来源分布：DPV 0, papers_pvtext 4。语料：papers 33,325 篇中 101 篇含任一目标变体；DPV md 363 个文件中 3 个页面对应目标病毒；pv_texts 516 条。

## 2. 方法（可复核）

1. **检索变体**：ICTV 物种名、VMR `Virus name(s)` 全部、去 strain 后缀名、缩写（≥3 字符，含去 strain 形式）。词边界、大小写不敏感。
2. **歧义变体剔除**：同一变体若同时是另一 ICTV 物种的名称/缩写，则不用于建链。例如 `barley yellow dwarf virus` 属于 6 个 Luteovirus 物种，DPV 的 BYDV 页也写明其分离物已拆分为 6 个病毒；`tomato leaf curl virus` 与 2 个同属物种重名。这些变体只在报告里列出（`ambiguous_variants`），不产生链接。
3. **病名抽取**：先把句中所有病毒 mention 遮成 `#`，再用 `<name> + disease|yellows|mosaic|ringspot|leaf curl|stunt|necrosis|mottle|chlorosis|streak|dwarf|...` 命名式抽取；病名不可能落在病毒名内部。随后复用 `build_diseases.name_ok` 的黑名单（裸症状词、host-only、动词/功能词、病毒分类名、缩写、宿主 3 个以上等），另加 AUDIT.md §4.5 的泛化词表。仅 `yellow leaf`（槟榔黄叶病）与 `avocado sunblotch`（鳄梨日灼病）两个公认病名通过显式白名单绕过“无特异性”判定，其余仍按黑名单拒绝。
4. **置信判定**：`confident` 要求因果词（caused by / causes / causal agent / induced by / results in / responsible for / incited by）位于病名与病毒 mention **之间**，同一分句、间隔 ≤160 字符、中间无其他病毒名/否定/转折词；`associated with`、同句共现、论文标题一律 `needs_review`。含否定词的配对直接丢弃。
5. **去重**：同一 (物种, 病名) 只保留证据最强的一条（confident > DPV > 有 DOI）；与 `disease_index_curated.json` 完全重复的链接跳过。

## 3. 逐物种结果

| # | 物种 | 科 | 唯一/歧义变体 | 含病毒句 | 链接 | confident | 病名 | 状态 |
|---:|---|---|---:|---:|---:|---:|---|---|
| 1 | *Betasatellite gossypimultanense* | Tolecusatellitidae | 3/0 | 32 | 1 | 0 | Cotton leaf curl | 命中 |
| 2 | *Velarivirus arecae* | Closteroviridae | 3/0 | 5 | 1 | 1 | Yellow leaf | 命中 |
| 3 | *Pomovirus solani* | Virgaviridae | 3/0 | 98 | 0 | 0 | — | 未命中（no_named_disease_phrase(blacklist)） |
| 4 | *Begomovirus capsicumindonesiaense* | Geminiviridae | 3/0 | 14 | 0 | 0 | — | 未命中（no_named_disease_phrase(name_inside_virus)） |
| 5 | *Vitivirus betavitis* | Betaflexiviridae | 3/0 | 12 | 0 | 0 | — | 未命中（no_named_disease_phrase(name_inside_virus)） |
| 6 | *Ageyesisatellite agerasingaporense* | Alphasatellitidae | 3/0 | 0 | 0 | 0 | — | 未命中（satellite_or_endornavirus_expected_zero） |
| 7 | *Allexivirus deltallii* | Alphaflexiviridae | 3/0 | 5 | 0 | 0 | — | 未命中（no_named_disease_phrase(name_inside_virus)） |
| 8 | *Begomovirus solanumpalampurense* | Geminiviridae | 3/0 | 22 | 0 | 0 | — | 未命中（no_named_disease_phrase(name_inside_virus)） |
| 9 | *Alphaendornavirus capsici* | Endornaviridae | 3/0 | 18 | 0 | 0 | — | 未命中（satellite_or_endornavirus_expected_zero） |
| 10 | *Begomovirus cucurbitachinaense* | Geminiviridae | 9/0 | 12 | 0 | 0 | — | 未命中（no_named_disease_phrase(name_inside_virus)） |
| 11 | *Luteovirus pashordei* | Tombusviridae | 3/1 | 1 | 0 | 0 | — | 未命中（no_named_disease_phrase(name_inside_virus)） |
| 12 | *Emaravirus sorbi* | Fimoviridae | 3/0 | 27 | 0 | 0 | — | 未命中（no_named_disease_phrase(generic_phrase)） |
| 13 | *Begomovirus solanumaustraliaense* | Geminiviridae | 5/2 | 0 | 0 | 0 | — | 未命中（no_unambiguous_corpus_mention） |
| 14 | *Crinivirus flavisolani* | Closteroviridae | 3/0 | 0 | 0 | 0 | — | 未命中（no_corpus_mention） |
| 15 | *Betasatellite solanisrilankaense* | Tolecusatellitidae | 3/0 | 0 | 0 | 0 | — | 未命中（satellite_or_endornavirus_expected_zero） |
| 16 | *Rubodvirus prosserense* | Phenuiviridae | 3/0 | 0 | 0 | 0 | — | 未命中（no_corpus_mention） |
| 17 | *Nepovirus nigranuli* | Secoviridae | 2/1 | 7 | 0 | 0 | — | 未命中（no_named_disease_phrase(name_inside_virus)） |
| 18 | *Begomovirus euphorbiamusiviflavi* | Geminiviridae | 5/0 | 5 | 0 | 0 | — | 未命中（no_named_disease_phrase(name_inside_virus)） |
| 19 | *Avsunviroid albamaculaperseae* | Avsunviroidae | 3/0 | 37 | 1 | 1 | Avocado sunblotch | 命中 |
| 20 | *Colecusatellite gossypimultanense* | Alphasatellitidae | 3/0 | 3 | 0 | 0 | — | 未命中（satellite_or_endornavirus_expected_zero） |
| 21 | *Trichovirus necroacini* | Betaflexiviridae | 3/0 | 3 | 0 | 0 | — | 未命中（no_disease_name_pattern） |
| 22 | *Begomovirus gossypikokranense* | Geminiviridae | 13/0 | 15 | 1 | 1 | Cotton leaf curl | 命中 |
| 23 | *Olivavirus flavioleae* | Closteroviridae | 3/0 | 7 | 0 | 0 | — | 未命中（no_named_disease_phrase(name_inside_virus)） |
| 24 | *Emaravirus actinidiae* | Fimoviridae | 3/0 | 5 | 0 | 0 | — | 未命中（no_disease_name_pattern） |
| 25 | *Allexivirus ecsallii* | Alphaflexiviridae | 3/0 | 5 | 0 | 0 | — | 未命中（no_disease_name_pattern） |
| 26 | *Allexivirus betallii* | Alphaflexiviridae | 3/0 | 3 | 0 | 0 | — | 未命中（no_disease_name_pattern） |
| 27 | *Vitivirus epsilonvitis* | Betaflexiviridae | 3/0 | 7 | 0 | 0 | — | 未命中（no_named_disease_phrase(name_inside_virus)） |
| 28 | *Betasatellite capsi* | Tolecusatellitidae | 3/0 | 2 | 0 | 0 | — | 未命中（satellite_or_endornavirus_expected_zero） |
| 29 | *Emaravirus parkinsoniae* | Fimoviridae | 3/0 | 2 | 0 | 0 | — | 未命中（no_named_disease_phrase(name_inside_virus)） |
| 30 | *Marafivirus syrahense* | Tymoviridae | 3/0 | 4 | 0 | 0 | — | 未命中（no_named_disease_phrase(name_inside_virus)） |

## 4. 新增病名清单

**不在已发布层（`disease_index_curated.json`）中的病名：**

| 病名 | 物种 | 置信 | 来源 |
|---|---|---|---|
| Yellow leaf | *Velarivirus arecae* | confident | papers_pvtext |
| Avocado sunblotch | *Avsunviroid albamaculaperseae* | confident | papers_pvtext |

**已发布层已存在、本次只是补挂到新物种：**

- Cotton leaf curl → *Betasatellite gossypimultanense*（needs_review）
- Cotton leaf curl → *Begomovirus gossypikokranense*（confident）

## 5. 未命中原因分类

| 原因 | 物种数 |
|---|---:|
| `no_named_disease_phrase(name_inside_virus)` | 12 |
| `satellite_or_endornavirus_expected_zero` | 5 |
| `no_disease_name_pattern` | 4 |
| `no_corpus_mention` | 2 |
| `no_named_disease_phrase(blacklist)` | 1 |
| `no_named_disease_phrase(generic_phrase)` | 1 |
| `no_unambiguous_corpus_mention` | 1 |

原因含义：`satellite_or_endornavirus_expected_zero` = 卫星/内源病毒，文献通常只给辅助病毒命名，预期无独立病名；`variant_ambiguous` = 所有变体都与同属/其他物种重名；`no_unambiguous_corpus_mention` = 该物种存在歧义变体，但唯一变体在语料中未出现（歧义变体按“不猜”原则不做物种级归属）；`no_corpus_mention` = 该物种的变体都没有出现（且没有歧义变体）；`no_disease_name_pattern` = 有病毒句但句中没有病名结尾词（只写症状或检测）；`no_named_disease_phrase(...)` = 有命名式但被拒（括号内为最主要拒绝原因，如 `name_inside_virus` = 病名只出现在别的病毒名内部）；`cooccurrence_rejected` = 抽到病名但与病毒 mention 之间被其他病毒名/否定/距离隔断。

## 6. 局限

1. **DPV 只覆盖 363 个 md 文件（约 346 个唯一病毒描述）**，且 DPV 的 “Main Diseases” 多写症状而非病名；Top30 里只有 3 个页面对应目标病毒（PMTV / TBRV / ASBVd；BYDV 页因 `barley yellow dwarf virus` 与 5 个同属物种重名而按歧义剔除），严格按“同句含病毒名”规则后 DPV 贡献为 0。
2. **文献只有标题+摘要**（33,325 篇），真实“病毒—病害因果句”密度低；摘要里常只写症状或缩写，因此召回是下界，不是覆盖率估计。
3. **缩写歧义**：3–4 字母缩写在摘要里可能指基因/别的病毒；已用全库缩写索引剔除同属重名，剩余仍需人工回看原文。
4. **卫星/内源病毒**（Betasatellite / Ageyesisatellite / Colecusatellite / Alphaendornavirus）多数没有独立病害名，命中 0 属于预期，不应据此认为漏抽。
5. **卫星命名更替**：VMR MSL41 已把 alphasatellite 改为 colecusatellite / ageyesisatellite 等，文献仍大量使用旧名（如 cotton leaf curl Multan alphasatellite）；旧名不在 VMR 名称列，只有缩写（CLCuMuA）能命中，因此卫星物种的召回被进一步压低。
6. **needs_review 不等于错**：同句共现是候选而非结论；对外引用前需回看原文，页面/API 仍应保留“共现不等于因果”声明。

## 7. 复现

```bash
C:/Python312/python.exe src/knowledge/disease_entities/gapfill_diseases.py
C:/Python312/python.exe src/knowledge/disease_entities/gapfill_diseases.py --report
C:/Python312/python.exe -m py_compile src/knowledge/disease_entities/gapfill_diseases.py
```
