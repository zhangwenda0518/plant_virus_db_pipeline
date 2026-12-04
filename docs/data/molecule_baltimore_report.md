# 植物病毒科属分子类型与 Baltimore 分类分析

- 生成日期：2026-11-11
- 数据源：`docs/data/Plant_Virus_Ref.Info.tsv`（9,183 条参考序列；46 个有科级注释的科，另有 913 条未定科记录）
- 判定：`Molecule_type` 规范化 → Baltimore I–VII；`RNA`/`DNA`/`unknown`/`ssRNA`/空值不计入共识，按科级 ICTV 描述补；`cRNA` 仅在 Rhabdoviridae/Fimoviridae 归 V
- 权威依据：本地 ICTV 科级报告（33 科有 Genome 行）+ VMR 40.1 高级分类；suvtk/ViralZone 仅作交叉核对

## 1. 总览

| Baltimore | 类型 | 科 | 属 | 种 | 序列 |
|---|---|---:|---:|---:|---:|
| I | dsDNA | 0 | 0 | 0 | 0 |
| II | ssDNA | 8 | 50 | 1272 | 2891 |
| III | dsRNA | 7 | 10 | 360 | 722 |
| IV | ssRNA(+) | 22 | 111 | 2138 | 3086 |
| V | ssRNA(-)/ambisense | 6 | 22 | 504 | 1227 |
| VI | ssRNA-RT | 0 | 0 | 0 | 0 |
| VII | dsDNA-RT | 1 | 11 | 186 | 266 |
| viroid | 类病毒（未纳入 Baltimore） | 2 | 8 | 48 | 78 |
| 合计 | — | 46 | 212 | 4508 | 8270 |

> 注：9,183 条总记录中 913 条无科级注释，未纳入上表；另有 1,306 条记录分子类型为 `RNA`/`DNA`/`unknown`/`ssRNA`/空值等未定类型，不参与数据共识，但不影响科级判定。

## 2. 各 Baltimore 类的科属构成

### II — ssDNA（8 科 / 50 属 / 2891 序列）（含 Tolecusatellitidae、Alphasatellitidae 两个卫星科）

- **Geminiviridae**：18 属、857 种、2144 条；2.5–5.2 kb of single-stranded, circular DNA, mono- or bipartite
- **Tolecusatellitidae**：2 属、226 种、377 条；ssDNA, circular
- **Alphasatellitidae**：19 属、162 种、218 条；ssDNA, circular
- **Nanoviridae**：2 属、16 种、137 条；Multipartite, circular single-stranded DNA, comprising 6 (each 1.0–1.1 kb; *Babuvirus*) or
- **Geplanaviridae**：5 属、7 种、8 条；ssDNA, circular
- **Metaxyviridae**：1 属、1 种、4 条；Circular ssDNA(+), multipartite (Figure 2 *Metaxyviridae*)
- **Amesuviridae**：2 属、2 种、2 条；ssDNA, circular, 3–5 ORFs, 3.4 kb
- **Mahapunaviridae**：1 属、1 种、1 条；ssDNA, circular

### III — dsRNA（7 科 / 10 属 / 722 序列）

- **Partitiviridae**：3 属、172 种、340 条；3–4.8 kbp of bisegmented dsRNA
- **Spinareoviridae**：2 属、11 种、159 条；Approximately 18–29 kbp of segmented (9–12) linear dsRNA, with. segments ranging from 0.7–
- **Amalgaviridae**：1 属、96 种、98 条；dsRNA, monopartite, approx. 3.5 kbp (Figure 1 *Amalgaviridae*)
- **Endornaviridae**：1 属、51 种、53 条；Monocistronic single-stranded positive-sense RNA of 9.7–17.6 kb
- **Sedoreoviridae**：1 属、2 种、39 条；Approximately 18–29 kbp of segmented (9–12) linear dsRNA, with. segments ranging from 0.7–
- **Orthototiviridae**：1 属、26 种、31 条；Single dsRNA of 3.9–5.6 kb, uncapped (Figure 2 *Orthototiviridae*)
- **Fusagraviridae**：1 属、2 种、2 条；dsRNA

### IV — ssRNA(+)（22 科 / 111 属 / 3086 序列）

- **Potyviridae**：13 属、475 种、635 条；8.2–11.5 kb of positive-sense, single-stranded, usually monopartite RNA (bipartite in genu
- **Secoviridae**：10 属、260 种、485 条；9 to 13.7 kb of positive-sense, mono- or bipartite RNA
- **Betaflexiviridae**：15 属、310 种、381 条；ssRNA(+), 1 linear segment, 6.4–9.5 kb, polyadenylated, probably capped (Figure 2 *Betafle
- **Tombusviridae**：19 属、209 种、242 条；ssRNA(+)
- **Solemoviridae**：4 属、206 种、235 条；4–6 kb positive–sense, non-segmented RNA, with 5′-terminal VPg, no poly(A) tail
- **Bromoviridae**：6 属、76 种、221 条；Three segments of linear positive-sense single-stranded RNA, comprising about 8 kb in tota
- **Closteroviridae**：7 属、132 种、189 条；13–19.3 kb of positive-sense, mono-, bi- or tripartite RNA
- **Virgaviridae**：7 属、102 种、183 条；Approximately 6.3 to 13 kb of positive-sense RNA; non-segmented in members of the genus *T
- **Alphaflexiviridae**：4 属、124 种、142 条；Single molecule of linear ss, positive sense RNA of about 5.5–9.0 kb
- **Kitaviridae**：3 属、37 种、107 条；2–5 segments of positive-sense, single-stranded RNA comprising 11 to 16 kb in total
- **Tymoviridae**：3 属、89 种、106 条；ssRNA(+)
- **Botourmiaviridae**：2 属、73 种、79 条；Positive-sense RNA; monopartite (*Botoulivirus*, *Betabotoulivirus, Magoulivirus*, *Sclero
- **Benyviridae**：1 属、11 种、27 条；At least two segments of polyadenylated positive-sense RNA (approximately 7 and 4.6 kb). U
- **Mayoviridae**：2 属、11 种、22 条；ssRNA(+), bi-segmented not polyadenylated (Figure 2 *Mayoviridae*)
- **Ourmiaviridae**：2 属、5 种、12 条；ssRNA(+), tripartite
- **Tonesaviridae**：2 属、5 种、6 条；ssRNA(+) of 1.2 kb (Figure 1 *Tonesaviridae*)
- **Solspiviridae**：4 属、4 种、4 条；ssRNA(+)
- **Ambiguiviridae**：2 属、3 种、3 条；ssRNA(+)
- **Atkinsviridae**：2 属、2 种、2 条；ssRNA(+)
- **Tomosaviridae**：1 属、2 种、2 条；ssRNA(+) of 1.1 kb (Figure 1 *Tomosaviridae*)
- **Pamosaviridae**：1 属、1 种、2 条；ssRNA(+), 0.8 kb (Figure 1 *Pamosaviridae*)
- **Pestiviridae**：1 属、1 种、1 条；ssRNA(+)

### V — ssRNA(-)/ambisense（6 科 / 22 属 / 1227 序列）

- **Rhabdoviridae**：12 属、337 种、484 条；Negative-sense, single-stranded RNA of 9.8–16.1 kb (unsegmented, bi-segmented or tri-segme
- **Fimoviridae**：1 属、44 种、254 条；Four to ten segments of negative-sense ssRNA (12.3–18.5 kb in total)
- **Tospoviridae**：1 属、46 种、227 条；ssRNA(-), ambisense, 3 segments
- **Phenuiviridae**：5 属、36 种、138 条；8.1–25.1 kb in total, comprising 2–8 segments of negative-sense or ambisense RNA, of 0.8–9
- **Aspiviridae**：2 属、30 种、91 条；11.3–12.5 kb of negative-sense, segmented RNA (3 or 4 segments)
- **Konkoviridae**：1 属、11 种、33 条；ssRNA(-), 4 linear segments, 10.2–10.3 kb with pan-handle termini (Figure 2 *Konkoviridae)

### VII — dsDNA-RT（1 科 / 11 属 / 266 序列）

- **Caulimoviridae**：11 属、186 种、266 条；Non-covalently closed circular dsDNA of 7.1–9.8 kbp with discontinuities in both strands

### viroid — 类病毒（未纳入 Baltimore）（2 科 / 8 属 / 78 序列）

- **Pospiviroidae**：5 属、43 种、72 条；Single-stranded, circular RNA of about 250–430 nt adopting rod-like, quasi rod-like or bra
- **Avsunviroidae**：3 属、5 种、6 条；Single-stranded, circular RNA of about 250–430 nt adopting rod-like, quasi rod-like or bra

## 3. 科级明细表

| 科 | Baltimore | 属 | 种 | 序列 | 主要分子类型 | 数据共识 | 备注 |
|---|---|---:|---:|---:|---|---|---|
| Geminiviridae | II | 18 | 857 | 2144 | ssDNA(+/-) | II | 1条异类记录 |
| Tolecusatellitidae | II | 2 | 226 | 377 | ssDNA | II | 一致 |
| Alphasatellitidae | II | 19 | 162 | 218 | ssDNA | II | 一致 |
| Nanoviridae | II | 2 | 16 | 137 | ssDNA(+) | II | 一致 |
| Geplanaviridae | II | 5 | 7 | 8 | ssDNA | II | 一致 |
| Metaxyviridae | II | 1 | 1 | 4 | ssDNA(+) | II | 一致 |
| Amesuviridae | II | 2 | 2 | 2 | ssDNA | II | 一致 |
| Mahapunaviridae | II | 1 | 1 | 1 | ssDNA | II | 一致 |
| Partitiviridae | III | 3 | 172 | 340 | dsRNA | III | 一致 |
| Spinareoviridae | III | 2 | 11 | 159 | dsRNA | III | 一致 |
| Amalgaviridae | III | 1 | 96 | 98 | dsRNA | III | 一致 |
| Endornaviridae | III | 1 | 51 | 53 | dsRNA | III | 正式归III(dsRNA)，但ICTV描述为ssRNA(+)且无衣壳，分类口径有争议 |
| Sedoreoviridae | III | 1 | 2 | 39 | dsRNA | III | 一致 |
| Orthototiviridae | III | 1 | 26 | 31 | dsRNA | III | 一致 |
| Fusagraviridae | III | 1 | 2 | 2 | dsRNA | III | 一致 |
| Potyviridae | IV | 13 | 475 | 635 | ssRNA(+) | IV | 一致 |
| Secoviridae | IV | 10 | 260 | 485 | ssRNA(+) | IV | 一致 |
| Betaflexiviridae | IV | 15 | 310 | 381 | ssRNA(+) | IV | 一致 |
| Tombusviridae | IV | 19 | 209 | 242 | ssRNA(+) | IV | 1条异类记录 |
| Solemoviridae | IV | 4 | 206 | 235 | ssRNA(+) | IV | 一致 |
| Bromoviridae | IV | 6 | 76 | 221 | ssRNA(+) | IV | 一致 |
| Closteroviridae | IV | 7 | 132 | 189 | ssRNA(+) | IV | 一致 |
| Virgaviridae | IV | 7 | 102 | 183 | ssRNA(+) | IV | 1条异类记录 |
| Alphaflexiviridae | IV | 4 | 124 | 142 | ssRNA(+) | IV | 1条异类记录 |
| Kitaviridae | IV | 3 | 37 | 107 | ssRNA(+) | IV | 一致 |
| Tymoviridae | IV | 3 | 89 | 106 | ssRNA(+) | IV | 一致 |
| Botourmiaviridae | IV | 2 | 73 | 79 | ssRNA(+) | IV | 一致 |
| Benyviridae | IV | 1 | 11 | 27 | ssRNA(+) | IV | 一致 |
| Mayoviridae | IV | 2 | 11 | 22 | ssRNA(+) | IV | 一致 |
| Ourmiaviridae | IV | 2 | 5 | 12 | ssRNA(+) | IV | 一致 |
| Tonesaviridae | IV | 2 | 5 | 6 | ssRNA(+) | IV | 一致 |
| Solspiviridae | IV | 4 | 4 | 4 | RNA | ? | 数据记录均为RNA/未定类型，按ICTV归IV |
| Ambiguiviridae | IV | 2 | 3 | 3 | ssRNA(+) | IV | 一致 |
| Atkinsviridae | IV | 2 | 2 | 2 | RNA | ? | 数据记录均为RNA/未定类型，按ICTV归IV |
| Tomosaviridae | IV | 1 | 2 | 2 | ssRNA(+) | IV | 一致 |
| Pamosaviridae | IV | 1 | 1 | 2 | ssRNA(+) | IV | 一致 |
| Pestiviridae | IV | 1 | 1 | 1 | ssRNA(+) | IV | 一致 |
| Rhabdoviridae | V | 12 | 337 | 484 | ssRNA(-) | V | 1条异类记录 |
| Fimoviridae | V | 1 | 44 | 254 | ssRNA(-) | V | 一致 |
| Tospoviridae | V | 1 | 46 | 227 | ssRNA(+/-) | V | 一致 |
| Phenuiviridae | V | 5 | 36 | 138 | ssRNA(-) | V | 一致 |
| Aspiviridae | V | 2 | 30 | 91 | ssRNA(-) | V | 一致 |
| Konkoviridae | V | 1 | 11 | 33 | RNA | ? | 数据记录均为RNA/未定类型，按ICTV归V |
| Caulimoviridae | VII | 11 | 186 | 266 | dsDNA-RT | VII | 一致 |
| Pospiviroidae | viroid | 5 | 43 | 72 | ssRNA | ? | 类病毒，不套用Baltimore |
| Avsunviroidae | viroid | 3 | 5 | 6 | ssRNA | ? | 类病毒，不套用Baltimore |

## 4. 属级结果

| Baltimore | 属数 |
|---|---:|
| II | 50 |
| III | 10 |
| IV | 111 |
| V | 22 |
| VII | 11 |
| viroid | 8 |
| 合计 | 212 |

- 194 个属由数据共识直接判定；9 个属仅有未定类型记录，按科级继承；8 个属为类病毒；1 个属平票（Opunvirus）按科级取 II。
- 属级异类记录仅 2 处：Opunvirus（1 条 IV + 1 条 II）、Varicosavirus（85 条 V + 1 条 IV）。
- 9 个科级继承属：Barchevirus、Birfovirus（Atkinsviridae，IV）；Olpivirus（Konkoviridae，V）；Mechlorovirus、Rubodvirus（Phenuiviridae，V）；Wehlfuvirus、Weothlivirus、Whahdcavirus、Witirovirus（Solspiviridae，IV）。
- 8 个类病毒属：Avsunviroid、Elaviroid、Pelamoviroid、Apscaviroid、Cocadviroid、Coleviroid、Hostuviroid、Pospiviroid。

## 5. 数据质量与口径

- 43 个科的数据共识与权威 Baltimore 类一致；Solspiviridae、Atkinsviridae、Konkoviridae 仅有未定类型记录（RNA），按科级 ICTV 补 IV/V；**无科级矛盾**。
- 仅 5 个科各有 1 条异类记录：Geminiviridae（1 条 ssRNA(+)）、Rhabdoviridae（1 条 ssRNA(+)）、Tombusviridae（1 条 dsRNA）、Virgaviridae（1 条 dsRNA）、Alphaflexiviridae（1 条 dsRNA）。均为 MAG/注释噪声。
- 未定类型记录 1,306 条：RNA 860、DNA 189、unknown 128、ssRNA 89、cRNA（非 Rhabdo/Fimo）23、空值 10、ss-RNA 7；另有 mRNA 3 条归 IV、ds-RNA 6 条归 III。
- **Endornaviridae 口径争议**：正式归 Baltimore III（dsRNA），但 ICTV 描述为无衣壳的 ssRNA(+) 基因组，VMR 标 `ssRNA(+)`；本表按正式分类记 III。
- 全局还有 12 条 dsDNA（I）和 4 条 ssRNA-RT（VI）记录，均落在“未定科”桶（MAG/内源 pararetrovirus），未归入任何植物病毒科。
- 本分析只处理“分子类型/Baltimore”，不涉及基因组拓扑（线状/环状）和节段数；后两者见 `genus_genome_summary.tsv`。

## 6. 与 suvtk / ViPR / Expasy 的对照

- suvtk `genome_types.tsv` 共 143 行，是**高级分类单元（realm/kingdom/phylum 为主，夹杂少量科/属/种）的预测表**，不是完整的科级 Baltimore 映射。
- 46 个植物病毒科中只有 3 个出现在 suvtk：Caulimoviridae→`dsDNA`（粗粒度，实际为 dsDNA-RT/VII）、Pospiviroidae→`ssRNA`（类病毒）、Tospoviridae→`ssRNA(-)`（V，吻合）。
- ViPR/Expasy（ViralZone）的可用信息是“科 → Baltimore 类”的网页；Takkoona/virus_class 的 scraper 只抓科名/基因组数量，不产出可直接使用的科级映射。
- 因此本表以 ICTV 科级描述为准，suvtk/ViralZone 只作旁证；若需要，可再加一列 ViralZone 抓取结果做逐科对照。

## 7. 输出文件

- `docs/data/family_molecule_summary.tsv` — 46 科 + 未定科，含原始分子类型计数、Baltimore 计数、ICTV Genome、suvtk 预测、冲突/歧义计数
- `docs/data/genus_molecule_summary.tsv` — 212 属，含分子类型、Baltimore、数据共识/科级继承、冲突标记
- `docs/data/genus_master_summary.tsv` — 属级总表：节段状态 + 拓扑 + Baltimore + 分子类型
- `docs/data/genus_genome_summary.tsv` — 节段/拓扑汇总（上一轮）