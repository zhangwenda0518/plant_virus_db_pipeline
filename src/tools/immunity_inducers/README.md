# src/tools/immunity_inducers — 植物病毒免疫诱导剂结构化层

把手工整理的《病毒类免疫诱导剂整理.xlsx》清洗、规范化、去重并挂接平台化合物层，
输出可供检索 / 统计 / 审计的 `inducer_index.json`。

- 源文件：`D:/桌面/免疫诱导剂/病毒类免疫诱导剂整理.xlsx`
- Sheet：`Sheet1`；数据行 2–100（99 行，表头 1 行）
- 源文件 SHA-256：`6978e957b5e0647c5b9649e3756c16a1b5af79b57ec42e73883cdee2a53bf973`
- 生成时间（UTC）：`2026-11-03T03:54:19Z`
- 记录口径：源表一行 = 一篇文献 / 报告的一条汇总，**不是一次实测**；合并后一条记录 =
  一个（诱导剂实体 × canonical 病毒）组合。

## 1. 文件

| 文件 | 说明 |
|---|---|
| `build_inducers.py` | 构建脚本（清洗、规范化、合并、挂接、PubChem、写文件） |
| `data/inducer_index.json` | 本模块副本，与 `data/site/inducer_index.json` 字节一致 |
| `data/inducer_review.tsv` | 审计表（79 条合并记录，10 列） |
| `data/pubchem_cache.json` | PubChem PUG-REST 名称查询缓存（可复现；`--refresh-pubchem` 可绕过） |
| `../../data/site/inducer_index.json` | 平台数据层正式输出 |

## 2. 统计

| 指标 | 数值 |
|---|---|
| inducers | 50 |
| records | 79 |
| source_rows_total | 99 |
| with_compound_link | 49 |
| with_pubchem | 32 |
| with_efficacy | 26 |
| with_mechanism_tags | 60 |
| viruses | 35 |
| viroids | 3 |
| nonviral_targets | 1 |
| needs_review | 15 |
| needs_review_inducers | 9 |
| compound_linked_inducers | 22 |
| pubchem_cid_inducers | 23 |
| pubchem_new_cids | 7 |
| pubchem_not_found | 7 |
| pubchem_skipped | 14 |
| records_multi_source | 14 |
| distinct_crops | 24 |
| unknown_inducer_rows | 0 |
| excluded_terms | 干旱（drought stress, 非生物胁迫） |
| records_by_type | saccharide=31, fatty_acid=1, protein_elicitor=10, hormone=3, microbe=5, secondary_metabolite=7, other=22 |

## 3. 源表与清洗

源表 7 列：`免疫诱导剂类型 / 免疫诱导剂 / 作物 / 病毒病种类 / 使用方式 / 效果 / 机制`。

清洗规则：

1. 去除零宽字符 `\u200b`、`\u200c`、`\u200d`、`\u2060`、`\ufeff`。
2. 去除装饰符 `※ * ＊ # ☆ ★`；`*******重要文章` 归一为 `重要文章` 参与路由，但不进入名称。
3. 换行 / 全角空格 / 制表符压平为单个空格；全角括号、`µ`、`％`、`·L⁻¹` 等做 NFKC / 单位归一。
4. 中英混写名称按行拆为中文名 + 英文名（如 `海带多糖\nLaminarin` →
   `name_zh=海带多糖`、`name_latin=laminarin`）。
5. 未在人工实体表中出现的名称不丢弃：生成 `auto:*` 实体并标 `needs_review`。
   本次构建 `unknown_inducer_rows = 0`。

## 4. 诱导剂实体（50 个）

`inducer_id = PVDB-I00001…`，按 canonical 名（`name_latin` 优先，否则 `name_zh`）
排序后稳定分配。每条记录都带 `type / type_zh / name_zh / name_latin / synonyms`。

| ID | 中文名 | 拉丁名/规范名 | type | compound_id | PubChem CID |
|---|---|---|---|---|---|
| PVDB-I00001 | 7-羟基苋菜酚 | — | secondary_metabolite | — | — |
| PVDB-I00002 | 苯并噻二唑 | acibenzolar-S-methyl | hormone | PVDB-C00142 | 86412 |
| PVDB-I00003 | 臭椿酮 | ailanthone | secondary_metabolite | PVDB-C00173 | 72965 |
| PVDB-I00004 | 壬二酸 | azelaic acid | other | — | 2266 |
| PVDB-I00005 | 解淀粉芽孢杆菌 | Bacillus amyloliquefaciens | microbe | PVDB-C00282 | — |
| PVDB-I00006 | 贝莱斯芽孢杆菌HN-2 | Bacillus velezensis HN-2 | microbe | PVDB-C00304 | — |
| PVDB-I00007 | 小檗碱 | berberine | secondary_metabolite | PVDB-C00326 | 2353 |
| PVDB-I00008 | 油菜素内酯 | brassinosteroids | hormone | PVDB-C00346 | 13039058 |
| PVDB-I00009 | 卡拉胶 | carrageenan | saccharide | — | — |
| PVDB-I00010 | 几丁质 | chitin | saccharide | — | — |
| PVDB-I00011 | 壳寡糖 | chitooligosaccharide | saccharide | — | 90265172 |
| PVDB-I00012 | 壳聚糖 | chitosan | saccharide | PVDB-C00421 | — |
| PVDB-I00013 | 壳聚糖-咖啡酸 | chitosan-caffeic acid | saccharide | — | — |
| PVDB-I00014 | 二氧化氯 | chlorine dioxide | other | PVDB-C00431 | 24870 |
| PVDB-I00015 | 氯化胆碱 | choline chloride | other | — | 6209 |
| PVDB-I00016 | 铜 | copper | other | PVDB-C00575 | 23978 |
| PVDB-I00017 | 凝胶多糖 | curdlan | saccharide | — | — |
| PVDB-I00018 | 废弃烟叶多糖 | discarded tobacco leaf polysaccharide | saccharide | — | — |
| PVDB-I00019 | 灵芝多糖 | Ganoderma lucidum polysaccharide | saccharide | — | — |
| PVDB-I00020 | 谷胱甘肽 | glutathione | other | PVDB-C00830 | 124886 |
| PVDB-I00021 | 糖蛋白GP-1 | glycoprotein GP-1 | protein_elicitor | PVDB-C00835 | — |
| PVDB-I00022 | Hpa1蛋白 | Hpa1 | protein_elicitor | PVDB-C00886 | — |
| PVDB-I00023 | HpaXm蛋白 | HpaXm | protein_elicitor | — | — |
| PVDB-I00024 | Hrip1蛋白 | Hrip1 | protein_elicitor | PVDB-C00891 | — |
| PVDB-I00025 | 海带多糖 | laminarin | saccharide | — | 439306 |
| PVDB-I00026 | 镁 | magnesium sulfate | other | — | 24083 |
| PVDB-I00027 | 褪黑素 | melatonin | other | PVDB-C01001 | 896 |
| PVDB-I00028 | 宁南霉素 | ningnanmycin | secondary_metabolite | PVDB-C01134 | 44588235 |
| PVDB-I00029 | 一氧化氮 | nitric oxide | other | PVDB-C01135 | 145068 |
| PVDB-I00030 | 油酸 | oleic acid | fatty_acid | PVDB-C01157 | 445639 |
| PVDB-I00031 | 多粘类芽孢杆菌SZYM | Paenibacillus polymyxa SZYM | microbe | — | — |
| PVDB-I00032 | PeaT1蛋白 | PeaT1 | protein_elicitor | — | — |
| PVDB-I00033 | PevD1蛋白 | PevD1 | protein_elicitor | — | — |
| PVDB-I00034 | 商陆粗提物 | Phytolacca crude extract | other | — | — |
| PVDB-I00035 | 印度梨形孢菌 | Piriformospora indica | microbe | — | — |
| PVDB-I00036 | PopW蛋白 | PopW | protein_elicitor | — | — |
| PVDB-I00037 | 吴茱萸次碱 | rutaecarpine | secondary_metabolite | PVDB-C01379 | 65752 |
| PVDB-I00038 | 硅 | silicon | other | PVDB-C01428 | 5461123 |
| PVDB-I00039 | 硫酸化岩藻聚糖寡糖 | sulfated fucan oligosaccharides | saccharide | — | — |
| PVDB-I00040 | 硫酸化香菇多糖 | sulfated lentinan | saccharide | — | — |
| PVDB-I00041 | 硫胺素 | thiamine | other | PVDB-C01532 | 1130 |
| PVDB-I00042 | 转popW基因 | transgenic popW expression | protein_elicitor | — | — |
| PVDB-I00043 | 海藻糖 | trehalose | saccharide | — | 7427 |
| PVDB-I00044 | 哈茨木霉 | Trichoderma harzianum | microbe | — | — |
| PVDB-I00045 | 葡萄糖酸锌 | zinc gluconate | other | PVDB-C01648 | 443445 |
| PVDB-I00046 | 纳米氧化锌 | zinc oxide nanoparticles | other | — | 3007857 |
| PVDB-I00047 | ZNC | — | secondary_metabolite | — | — |
| PVDB-I00048 | β-氨基丁酸 | β-aminobutyric acid | other | PVDB-C01664 | 10932 |
| PVDB-I00049 | 凡尼磺胺 | — | other | — | — |
| PVDB-I00050 | 毒福灵 | — | secondary_metabolite | — | — |

类型词表（7 类，保留源表中文标签 `type_zh`）：

| code | 中文标签 |
|---|---|
| saccharide | 糖类 |
| fatty_acid | 不饱和脂肪酸类 |
| protein_elicitor | 蛋白类 |
| hormone | 激素类 |
| microbe | 微生物类 |
| secondary_metabolite | 次生代谢产物 |
| other | 其他 |

已知类型重标：`二氧化氯` 与 `商陆粗提物` 的 `type` 归为 `other`（源表标签仍保留在
`type_zh=次生代谢产物`，见记录 `type_note`）；BTH 保留源表 `激素类`，但注明是合成
SAR 激活剂 / 水杨酸功能类似物。

## 5. 合并规则

- 合并键：`(inducer entity, canonical_virus)`。
- 同一键的多行合并为一条记录；`crops / applications / doses / efficacy_pct /
  mechanism_tags / effect_text / mechanism_text` 聚合为数组并按内容去重。
- `source_rows` 保留原 xlsx 行号（Excel 1-based，表头为第 1 行），可逐条回查。
- 本次有 14 条记录来自多行合并；合并最多的是
  `壳聚糖 × Cucumber mosaic virus (CMV)`（8 行：14, 24, 29, 30, 31, 38, 39, 43）。
- 一行列出多个病毒时，该行的作物 / 使用方式 / 剂量 / 效果会同时进入每个病毒记录；
  `efficacy_pct` 已做句级病毒归因（见 §9），但剂量 / 作物仍是行级（见 §15）。

## 6. 病毒名规范化

### 6.1 方法

- 显式 `VIRUS_TABLE`（36 个目标：32 个 virus + 3 个 viroid + 1 个 bacterium），
  不用模糊匹配。
- 解析顺序：括号内缩写 / 英文名 → 中文前缀 → 整串 → `病毒病毒` 去重 → 中文前缀 +
  英文名（无括号）拆分。
- 输出 `canonical_virus`（英文 species 名 + 缩写）、`virus_species`、`virus_abbr`、
  `virus_zh`、`virus_kind`、`virus_raw`、`virus_corrections`。
- 采用传统英文 species 名（如 `Tobacco mosaic virus (TMV)`），不采用 2023 年后
  ICTV 双名（如 `Tobamovirus tabaci`），以便与源表和平台检索习惯一致。

### 6.2 误译 / 规范化决策

| 源表写法 | canonical | 决策 |
|---|---|---|
| 巨细胞病毒 | Cucumber mosaic virus (CMV) | **误译修正**：CMV = cucumber mosaic virus，不是人巨细胞病毒 HCMV |
| 番茄褪绿矮缩类病毒（TCDVd） | Tomato chlorotic dwarf viroid (TCDVd) | TCDVd 是类病毒（viroid），不是病毒 |
| 马铃薯纺锤块茎类病毒（PSTV） | Potato spindle tuber viroid (PSTVd) | 源表缩写 PSTV 校正为 PSTVd；viroid |
| 柑橘外皮短缩类病毒（CEVd） | Citrus exocortis viroid (CEVd) | viroid；中文归一为「柑橘裂皮类病毒」 |
| 柑橘外皮坏死类病毒（Citrus Exocortis Viroid, CEVd） | Citrus exocortis viroid (CEVd) | 同一 viroid 的第二种中文写法，已合并 |
| 苜蓿花叶病毒病毒 (AMV) | Alfalfa mosaic virus (AMV) | 源表重复「病毒」二字，已去重 |
| 土豆X病毒（PVX） | Potato virus X (PVX) | 中文俗名归一 |
| CMV（裸缩写） | Cucumber mosaic virus (CMV) | 裸缩写按显式表解析 |
| PVS（裸缩写） | Potato virus S (PVS) | 裸缩写按显式表解析 |
| 黄瓜花叶病毒 Cucumber mosaic virus | Cucumber mosaic virus (CMV) | 无括号的中英连写，按中文前缀 + 英文名拆分 |
| 青枯病 | Ralstonia solanacearum (bacterial wilt) | **非病毒**：细菌病害，`virus_kind=bacterium`，保留并标 `needs_review` |
| 干旱（行 12 与 PVY 并列） | — | **非生物胁迫**，不作为病毒目标；记录在 `excluded_terms` |

### 6.3 canonical 目标清单（35 个 virus/viroid + 1 个非病毒）

| canonical_virus | 缩写 | 中文 | kind | 记录数 |
|---|---|---|---|---|
| Ralstonia solanacearum (bacterial wilt) | — | 青枯病 | bacterium | 1 |
| Citrus exocortis viroid (CEVd) | CEVd | 柑橘裂皮类病毒 | viroid | 1 |
| Potato spindle tuber viroid (PSTVd) | PSTVd | 马铃薯纺锤块茎类病毒 | viroid | 1 |
| Tomato chlorotic dwarf viroid (TCDVd) | TCDVd | 番茄褪绿矮缩类病毒 | viroid | 1 |
| Alfalfa mosaic virus (AMV) | AMV | 苜蓿花叶病毒 | virus | 2 |
| Apple stem grooving virus (ASGV) | ASGV | 苹果茎沟病毒 | virus | 1 |
| Banana bract mosaic virus (BBrMV) | BBrMV | 香蕉苞片花叶病毒 | virus | 1 |
| Bean golden mosaic virus (BGMV) | BGMV | 菜豆金花叶病毒 | virus | 1 |
| Bean mild mosaic virus (BMMV) | BMMV | 菜豆轻花叶病毒 | virus | 1 |
| Beet curly top Iran virus (BCTIV) | BCTIV | 甜菜卷顶伊朗病毒 | virus | 1 |
| Cauliflower mosaic virus (CaMV) | CaMV | 花椰菜花叶病毒 | virus | 1 |
| Cucumber green mottle mosaic virus (CGMMV) | CGMMV | 黄瓜绿斑驳花叶病毒 | virus | 1 |
| Cucumber mosaic virus (CMV) | CMV | 黄瓜花叶病毒 | virus | 2 |
| Figwort mosaic virus (FMV) | FMV | 玄参花叶病毒 | virus | 1 |
| Maize chlorotic mottle virus (MCMV) | MCMV | 玉米褪绿斑驳病毒 | virus | 1 |
| Papaya ringspot virus (PRSV) | PRSV | 木瓜环斑病毒 | virus | 1 |
| Peanut stunt virus (PSV) | PSV | 花生矮化病毒 | virus | 1 |
| Pepper golden mosaic virus (PepGMV) | PepGMV | 辣椒金色花叶病毒 | virus | 1 |
| Pepper huasteco yellow vein virus (PHYVV) | PHYVV | 辣椒黄脉病毒 | virus | 1 |
| Pepper mild mottle virus (PMMoV) | PMMoV | 辣椒轻斑驳病毒 | virus | 2 |
| Potato virus S (PVS) | PVS | 马铃薯S病毒 | virus | 1 |
| Potato virus X (PVX) | PVX | 马铃薯X病毒 | virus | 2 |
| Potato virus Y (PVY) | PVY | 马铃薯Y病毒 | virus | 7 |
| Radish mosaic virus (RaMV) | RaMV | 萝卜花叶病毒 | virus | 1 |
| Rice stripe virus (RSV) | RSV | 水稻条纹病毒 | virus | 3 |
| Sorghum mosaic virus (SrMV) | SrMV | 高粱花叶病毒 | virus | 1 |
| Squash mosaic virus (SqMV) | SqMV | 南瓜花叶病毒 | virus | 1 |
| Tobacco mosaic virus (TMV) | TMV | 烟草花叶病毒 | virus | 25 |
| Tobacco necrosis virus (TNV) | TNV | 烟草坏死病毒 | virus | 1 |
| Tomato brown rugose fruit virus (ToBRFV) | ToBRFV | 番茄褐色皱纹果病毒 | virus | 1 |
| Tomato leaf curl virus (ToLCV) | ToLCV | 番茄卷叶病毒 | virus | 1 |
| Tomato mosaic virus (ToMV) | ToMV | 番茄花叶病毒 | virus | 1 |
| Tomato spotted wilt virus (TSWV) | TSWV | 番茄斑萎病毒 | virus | 4 |
| Tomato yellow leaf curl virus (TYLCV) | TYLCV | 番茄黄化曲叶病毒 | virus | 5 |
| Turnip mosaic virus (TuMV) | TuMV | 芜菁花叶病毒 | virus | 1 |
| Zucchini yellow mosaic virus (ZYMV) | ZYMV | 西葫芦黄花叶病毒 | virus | 1 |

`viruses` 统计只计 virus + viroid（35），`nonviral_targets=1`
为青枯病。本次没有 `virus_kind=unknown` 的记录。

## 7. 作物规范化

- 支持 `、，, / ／` 与 `和` 分隔；括号别名取前缀（`芸苔属（芜菁）` → `芸苔属`）。
- 输出 `crops: [{zh, latin}]`，并保留 `crops_raw`。
- 源表空白作物：6 行（23, 24, 25, 28, 29, 35）；其中 3 条合并记录完全没有作物
  （壳聚糖 × RaMV / ToLCV / TuMV），已标 `needs_review`。

| 中文名 | 拉丁名 | 记录数 |
|---|---|---|
| 半夏 | Pinellia ternata | 1 |
| 南瓜 | Cucurbita spp. | 1 |
| 心叶烟 | Nicotiana glutinosa | 2 |
| 拟南芥 | Arabidopsis thaliana | 1 |
| 曼陀罗 | Datura stramonium | 2 |
| 本氏烟 | Nicotiana benthamiana | 3 |
| 水稻 | Oryza sativa | 3 |
| 烟草 | Nicotiana tabacum | 36 |
| 玉米 | Zea mays | 1 |
| 甘蔗 | Saccharum officinarum | 1 |
| 番木瓜 | Carica papaya | 1 |
| 番茄 | Solanum lycopersicum | 17 |
| 粘质烟草 | Nicotiana glutinosa | 3 |
| 芸苔属（芜菁） | Brassica rapa | 1 |
| 苹果 | Malus domestica | 2 |
| 茄子 | Solanum melongena | 1 |
| 菜豆 | Phaseolus vulgaris | 5 |
| 藜麦 | Chenopodium quinoa | 2 |
| 西番莲 | Passiflora edulis | 2 |
| 豌豆 | Pisum sativum | 2 |
| 辣椒 | Capsicum annuum | 4 |
| 香蕉 | Musa spp. | 1 |
| 马铃薯 | Solanum tuberosum | 5 |
| 黄瓜 | Cucumis sativus | 1 |

说明：`心叶烟` 与 `粘质烟草` 都归一到 *Nicotiana glutinosa*，但保留源表两个中文标签；
`南瓜` 用 *Cucurbita spp.*、`香蕉` 用 *Musa spp.*，避免在属内过度指定种。

## 8. 使用方式（application）

词表（24 项）：

| code | 中文 |
|---|---|
| foliar_spray | 叶面喷施/喷洒 |
| root_drench | 灌根/根部施用 |
| seed_soaking | 浸种/种子处理 |
| transgenic | 转基因 |
| genetic_manipulation | 基因操作(VIGS/过表达/沉默) |
| medium_amendment | 培养基添加 |
| injection | 注射 |
| infiltration | 浸润/渗透 |
| soil_application | 土壤施用 |
| virion_inactivation | 钝化/灭活处理 |
| inoculum_mixing | 与接种物混合 |
| protective_pretreatment | 接种前保护性处理 |
| curative_posttreatment | 接种后治疗性处理 |
| combined_treatment | 联合/复配使用 |
| culture_filtrate | 培养滤液 |
| cell_suspension | 菌悬液 |
| protein_extract | 蛋白提取物 |
| root_colonization | 根系定植 |
| microbial_strain | 菌株处理 |
| field_trial | 田间试验 |
| exogenous_application | 外源施加 |
| purification | 分离纯化 |
| unspecified | 未明确 |
| other | 其他/未归类 |

规则：`使用方式` 列做正则匹配，可多选。空白或只有剂量（如 `10 mL`、`剂量依赖性`）
记为 `unspecified`，不硬猜方法。`接种前` / `接种后` 分别记
`protective_pretreatment` / `curative_posttreatment`；`钝化` / `灭活` 记
`virion_inactivation`。

## 9. 剂量与效果量化

### 9.1 剂量

- 来源：`使用方式` + `效果` 两列。
- 单位：`μg/mL、mg/mL、ng/mL、mg/L、g/L、mmol/L、μmol/L、mM、μM、nM、ppm、%、g/桶、倍液、mL、μL`。
- 保留区间：`100-150 ng/mL`、`0.5–2.0 mM`、`15-45 g/桶` 输出为
  `{value, value_max, unit}`，不拆成两个点。
- 防误抽：`IC50/EC50/LC50` 不作为施用量；`减少至31.77%` 视为残留水平而非剂量；
  配制说明里的溶剂体积（`溶于 40 mL…`）跳过；`LY1306` 这类菌株 / 品系编号不解析为
  `1306 mM`；效果列里的 `%` 仅在同句出现 `CHT / 溶液 / 浓度 / 制剂 / 纳米 / mg/mL…`
  时保留。
- 仍有 22 条记录没有剂量（原文只写“未明确”“活体保护 / 钝化试验”等），
  保留空数组。

### 9.2 效果百分比（efficacy_pct）

- 只从 `效果` 列抽取；关键词包括 `抑制率 / 防效 / 防治效果 / 防治率 / 保护效果 /
  保护活性 / 治疗活性 / 抗性 / 发病率 / 病情指数 / 病斑 / 脱毒率 / 减少 / 降低 /
  下降 / 消除 / ↑ / ↓ / 高达`。
- 区间两端都保留：`20-50%` → 20 与 50；`75–100％` → 75 与 100；
  `43.2%-65.8%` → 43.2 与 65.8。
- 句级病毒归因：同一行有多个病毒时，若某句明确提到某个病毒（缩写 / 中文 / 英文），
  该句百分比只进入该病毒记录；未提及时按上一个提及的病毒延续；多个病毒同句则共享。
  这条规则修正了 `TMV+ASGV` 行中 `ASGV脱毒率95%` 误入 TMV 记录的问题。
- **声明：`efficacy_pct` 是文献句子中引用的百分比，不是本平台实测 / 复核值；
  同一记录可能来自不同实验条件（浓度、接种方式、品种），不能直接横向比较。**

本次 26 条记录含至少一个 `efficacy_pct`；`efficacy_detail` 保留
`pct / kind / target / quote`，可回查原句。

## 10. 机制标签（mechanism_tags）

词表（13 项，记录数）：

| code | 中文 | 英文 | 记录数 |
|---|---|---|---|
| SA_signaling | SA 信号 | salicylic acid signaling | 24 |
| JA_signaling | JA 信号 | jasmonic acid signaling | 8 |
| ET_signaling | ET 信号 | ethylene signaling | 5 |
| ROS_H2O2 | ROS/H2O2 | reactive oxygen species / hydrogen peroxide | 25 |
| NO | NO | nitric oxide | 8 |
| PR_genes | PR 基因 | pathogenesis-related genes | 24 |
| defense_enzymes | 防御酶 | SOD/CAT/POD/PAL/PPO and related enzymes | 24 |
| callose_deposition | 胼胝质沉积 | callose deposition | 2 |
| stomatal_closure | 气孔关闭 | stomatal closure | 1 |
| HR | HR | hypersensitive response | 4 |
| RNA_silencing | RNA 沉默 | RNA silencing | 3 |
| direct_virion_inactivation | 直接灭活病毒粒体 | direct virion inactivation | 1 |
| other | 其他 | other / untagged mechanism | 14 |

- 只从 `机制` 列匹配，不把 `效果` 列里的机制词（如“钝化病毒”）算进来。
- 否定 / 方向处理：`SA信号通路独立` 不打 SA；`H₂O₂无显著变化` 不打 ROS；
  `PR1a基因未被诱导` 不打 PR；`PDF1.2基因未上调` 不打 JA；`气孔导度增加` 不算
  `stomatal_closure`（只有 `气孔关闭 / 气孔开度降低 / 气孔导度降低` 才算）。
- 词表外的机制（BR、Ca²⁺、MAPK、苯丙烷代谢、木质素等）不单列标签；若整段没有任何
  命中标签则记 `other`，否则只保留 `mechanism_text` 原文。
- 空白 `机制` 列的记录 `mechanism_tags=[]`（本次 19 条）。

## 11. 化合物层挂接

### 11.1 规则

数据源：`data/site/compound_index.json`（PVDB-C / name / pref_name / pubchem_cid /
chembl_id）+ `src/tools/chemistry/enrich_pubchem.py` 的 `NAME_ALIASES`。

1. 名称归一：NFKC → casefold → 压缩空白 → 去首尾标点。
2. 候选顺序：`name_latin` → `name_zh` → `synonyms`。
3. 只在归一后**完全相等**时挂接；`NAME_ALIASES` 仅作为 alias → canonical 的桥。
4. 不做模糊匹配、不做结构推断、不为了凑数手工回填。
5. 歧义缩写排除：`COS`（化合物层里是 carbonyl sulfide, CID 10039，不是壳寡糖）、
   `DTP`（无法确认是否同一多糖）、`ZNC`（代号身份未定）均不用于挂接。
6. 挂接成功填 `compound_id / pubchem_cid / chembl_id / compound_match`；失败留 `null`。

本次 22 个诱导剂、49 条记录挂接到化合物层：

| ID | 中文名 | 拉丁名 | compound_id | PubChem CID | ChEMBL | 匹配字段 |
|---|---|---|---|---|---|---|
| PVDB-I00002 | 苯并噻二唑 | acibenzolar-S-methyl | PVDB-C00142 | 86412 | CHEMBL425055 | name_latin:acibenzolar-S-methyl |
| PVDB-I00003 | 臭椿酮 | ailanthone | PVDB-C00173 | 72965 | CHEMBL161015 | name_latin:ailanthone |
| PVDB-I00005 | 解淀粉芽孢杆菌 | Bacillus amyloliquefaciens | PVDB-C00282 | — | — | name_latin:Bacillus amyloliquefaciens |
| PVDB-I00006 | 贝莱斯芽孢杆菌HN-2 | Bacillus velezensis HN-2 | PVDB-C00304 | — | — | name_latin:Bacillus velezensis HN-2 |
| PVDB-I00007 | 小檗碱 | berberine | PVDB-C00326 | 2353 | CHEMBL295124 | name_latin:berberine |
| PVDB-I00008 | 油菜素内酯 | brassinosteroids | PVDB-C00346 | 13039058 | CHEMBL1801925 | name_latin:brassinosteroids |
| PVDB-I00012 | 壳聚糖 | chitosan | PVDB-C00421 | — | — | name_latin:chitosan |
| PVDB-I00014 | 二氧化氯 | chlorine dioxide | PVDB-C00431 | 24870 | — | name_latin:chlorine dioxide |
| PVDB-I00016 | 铜 | copper | PVDB-C00575 | 23978 | — | name_latin:copper |
| PVDB-I00020 | 谷胱甘肽 | glutathione | PVDB-C00830 | 124886 | CHEMBL1543 | name_latin:glutathione |
| PVDB-I00021 | 糖蛋白GP-1 | glycoprotein GP-1 | PVDB-C00835 | — | — | name_latin:glycoprotein GP-1 |
| PVDB-I00022 | Hpa1蛋白 | Hpa1 | PVDB-C00886 | — | — | name_latin:Hpa1 |
| PVDB-I00024 | Hrip1蛋白 | Hrip1 | PVDB-C00891 | — | — | name_latin:Hrip1 |
| PVDB-I00027 | 褪黑素 | melatonin | PVDB-C01001 | 896 | CHEMBL45 | name_latin:melatonin |
| PVDB-I00028 | 宁南霉素 | ningnanmycin | PVDB-C01134 | 44588235 | CHEMBL458302 | name_latin:ningnanmycin |
| PVDB-I00029 | 一氧化氮 | nitric oxide | PVDB-C01135 | 145068 | CHEMBL1200689 | name_latin:nitric oxide |
| PVDB-I00030 | 油酸 | oleic acid | PVDB-C01157 | 445639 | CHEMBL8659 | name_latin:oleic acid |
| PVDB-I00037 | 吴茱萸次碱 | rutaecarpine | PVDB-C01379 | 65752 | CHEMBL85139 | name_latin:rutaecarpine |
| PVDB-I00038 | 硅 | silicon | PVDB-C01428 | 5461123 | — | name_latin:silicon |
| PVDB-I00041 | 硫胺素 | thiamine | PVDB-C01532 | 1130 | CHEMBL1547 | name_latin:thiamine |
| PVDB-I00045 | 葡萄糖酸锌 | zinc gluconate | PVDB-C01648 | 443445 | CHEMBL3833377 | name_latin:zinc gluconate |
| PVDB-I00048 | β-氨基丁酸 | β-aminobutyric acid | PVDB-C01664 | 10932 | — | name_latin:β-aminobutyric acid |

### 11.2 PubChem 补全（仅未挂接实体）

- 只对 `compound_index` 未收录、且不是微生物 / 蛋白、且有可靠英文名的实体查询；
  速率 ≤ 4 req/s（0.25 s 间隔），404 记 `not_found`，网络错误重试 3 次。
- 结果写入记录的 `pubchem` 块（`cid / formula / mw / smiles / inchikey / query / note`），
  同时写 `data/pubchem_cache.json`。
- 本次新增 7 个 CID：

| ID | 中文名 | 查询名 | CID | formula | MW | 备注 |
|---|---|---|---|---|---|---|
| PVDB-I00004 | 壬二酸 | azelaic acid | 2266 | C9H16O4 | 188.22 | — |
| PVDB-I00011 | 壳寡糖 | chitooligosaccharide | 90265172 | C12H24N2O8 | 324.33 | PubChem 记录是多糖/寡糖的可检索代表结构（常为片段或重复单元），不等同于原文样品的聚合度 |
| PVDB-I00015 | 氯化胆碱 | choline chloride | 6209 | C5H14ClNO | 139.62 | — |
| PVDB-I00025 | 海带多糖 | laminarin | 439306 | C18H32O16 | 504.4 | PubChem 记录是多糖/寡糖的可检索代表结构（常为片段或重复单元），不等同于原文样品的聚合度 |
| PVDB-I00026 | 镁 | magnesium sulfate | 24083 | MgO4S | 120.37 | 源表写「镁」，化学式按 MgSO4 归一为 magnesium sulfate |
| PVDB-I00043 | 海藻糖 | trehalose | 7427 | C12H22O11 | 342.3 | — |
| PVDB-I00046 | 纳米氧化锌 | zinc oxide | 3007857 | OZn | 81.4 | 源表为纳米氧化锌（ZnO NPs）；PubChem 记录为 bulk ZnO，不代表纳米制剂的尺寸/表面性质 |

未找到（7）：卡拉胶, 几丁质, 壳聚糖-咖啡酸, 凝胶多糖, 灵芝多糖, 硫酸化岩藻聚糖寡糖, 硫酸化香菇多糖。
跳过（14）：无可靠名称——7-羟基苋菜酚、废弃烟叶多糖、商陆粗提物、ZNC、毒福灵、凡尼磺胺；
蛋白——HpaXm、PeaT1、PevD1、PopW、转popW基因；微生物——多粘类芽孢杆菌SZYM、
印度梨形孢菌、哈茨木霉。每条的 `pubchem_lookup.reason` 均给出跳过原因。

说明：多糖 / 寡糖的 PubChem 命中常是片段或重复单元（`pubchem.note` 已标注），
不等同于原文样品；ZnO 为 bulk 记录，不代表纳米制剂；Mg 按 MgSO₄ 归一。

## 12. 需要人工复核（needs_review）

判定条件：实体名未定 / 身份冲突、作物列为空、非病毒目标、源表一行合写多个实体、
病毒名未识别。共 **15 条记录 / 9 个诱导剂**：

| ID | 诱导剂 | canonical_virus | source_rows | 原因 |
|---|---|---|---|---|
| PVDB-I00001 | 7-羟基苋菜酚 | Tomato yellow leaf curl virus (TYLCV) | 73 | 「7-羟基苋菜酚」无可靠英文名/结构，未做 PubChem 查询，名称保持原文 |
| PVDB-I00012 | 壳聚糖 | Cucumber mosaic virus (CMV) | 14, 24, 29, 30, 31, 38, 39, 43 | 源表作物列为空（行 24, 29） |
| PVDB-I00012 | 壳聚糖 | Potato virus X (PVX) | 23, 26 | 源表作物列为空（行 23） |
| PVDB-I00012 | 壳聚糖 | Radish mosaic virus (RaMV) | 35 | 源表作物列为空（行 35） |
| PVDB-I00012 | 壳聚糖 | Tobacco mosaic virus (TMV) | 13, 23, 27, 32, 33 | 源表作物列为空（行 23） |
| PVDB-I00012 | 壳聚糖 | Tobacco necrosis virus (TNV) | 16, 28, 39 | 源表作物列为空（行 28） |
| PVDB-I00012 | 壳聚糖 | Tomato leaf curl virus (ToLCV) | 25 | 源表作物列为空（行 25） |
| PVDB-I00012 | 壳聚糖 | Turnip mosaic virus (TuMV) | 35 | 源表作物列为空（行 35） |
| PVDB-I00015 | 氯化胆碱 | Tomato yellow leaf curl virus (TYLCV) | 82 | 源表缩写 CCC 通常指 chlorocholine chloride（矮壮素），与中文名「氯化胆碱」不一致；按中文名归一为 choline chloride |
| PVDB-I00028 | 宁南霉素 | Tomato spotted wilt virus (TSWV) | 77 | 源表行 77 将宁南霉素/商陆粗提物合写，已拆分为两个实体 |
| PVDB-I00034 | 商陆粗提物 | Tomato spotted wilt virus (TSWV) | 77 | 源表行 77 将宁南霉素/商陆粗提物合写，已拆分为两个实体 |
| PVDB-I00042 | 转popW基因 | Ralstonia solanacearum (bacterial wilt) | 58 | 「青枯病」为细菌病害（Ralstonia solanacearum），非病毒；保留并标记 |
| PVDB-I00047 | ZNC | Potato virus X (PVX) | 79 | 「ZNC」为文献中的化合物代号，上下文不足以确定化学身份，未做 PubChem 查询 |
| PVDB-I00049 | 凡尼磺胺 | Potato virus Y (PVY) | 88 | 「凡尼磺胺」为未核实中文名；vanisulfane 仅为音近候选，未据此挂接 |
| PVDB-I00050 | 毒福灵 | Tomato yellow leaf curl virus (TYLCV) | 75 | 「毒福灵」为未核实商品名/俗名；未与 dufulin（毒氟磷）等同，避免误挂 |

## 13. 输出结构

顶层键：

```
generated, source_file, source_sheet, source_sha256, stats, vocabulary, notes, inducers
```

`inducers` 数组的每条记录字段：

```
inducer_id, type, type_zh, name_zh, name_latin, name_canonical, synonyms,
canonical_virus, virus_species, virus_abbr, virus_zh, virus_kind,
virus_raw, virus_corrections, crops, crops_raw, applications, application_text,
doses, efficacy_pct, efficacy_detail, mechanism_tags, mechanism_text, effect_text,
source_rows, excluded_terms, compound_id, compound_match, pubchem_cid, chembl_id,
pubchem, pubchem_lookup, type_note, chemistry_note, needs_review, review_reasons
```

审计表 `data/inducer_review.tsv` 列：

```
inducer_id  name_zh  name_latin  canonical_virus  crop  dose  efficacy_pct
mechanism_tags  source_rows  needs_review
```

## 14. 复现

```bash
python src/tools/immunity_inducers/build_inducers.py
python src/tools/immunity_inducers/build_inducers.py --offline          # 不访问 PubChem，只用缓存
python src/tools/immunity_inducers/build_inducers.py --refresh-pubchem  # 忽略缓存重查
python -m py_compile src/tools/immunity_inducers/build_inducers.py
```

源文件路径可用 `--src` 覆盖；默认路径写死在脚本常量 `DEFAULT_SRC`。
写入使用临时文件 + `os.replace` 原子替换。

## 15. 已知限制

1. 源表一行是一篇文献 / 报告的汇总，不是一次实测；没有 DOI / PMID 列，无法在记录级
   给出文献引用，只能通过 `source_rows` 回查工作簿。
2. 多病毒行的作物 / 剂量 / 使用方式仍是行级共享。例：褪黑素行 94 同时列 TMV 与 ASGV，
   `10-20 μM（苹果）` 会进入 TMV 记录的 doses，尽管它对应 ASGV / 苹果；`crops` 也会
   把苹果带进 TMV 记录。效果百分比已做句级归因，但剂量 / 作物未做。
3. 剂量 / 浓度是正则抽取，不是实验设计表；同一记录可能混合多个浓度梯度、不同接种
   方式，不能当作单一推荐剂量。
4. `efficacy_pct` 为文献句子中的百分比，未复测；不同论文的基数 / 统计方式不同，
   不能直接排序比较。
5. 机制标签是关键词正则，不等于完整机制注释；BR、Ca²⁺、MAPK、苯丙烷 / 木质素等
   未单列标签，可能只出现在 `mechanism_text` 或 `other`。
6. 采用传统英文 species 名，不是最新 ICTV 双名；缩写保留源表习惯。
7. PubChem 只按名称查询；多糖常返回片段 / 重复单元，蛋白 / 微生物不查；命中不代表
   活性或同一聚合度。
8. 化合物挂接只做精确名称匹配；同义名未穷举，未命中就留空，不硬凑。
9. 源表有 3 条合并记录完全没有作物（壳聚糖 × RaMV / ToLCV / TuMV），已标复核。
10. 类型 `type` 是 7 类粗分；`type_zh` 保留源表原标签，个别重标见 §4。
11. 源表把壳聚糖衍生物 / 纳米制剂（CQAS NPs、CHT-葡聚糖 NP、CHT-Ag NP）也写在
    「壳聚糖」名下；本层按源表名称合并，未拆分为独立实体。
12. 行 14 名称写「壳聚糖」，但使用方式 / 效果均写「壳寡糖」；本层按源表名称保留在
    壳聚糖记录，未改判为壳寡糖，需人工回看原文。
13. 行 77 原始将宁南霉素与商陆粗提物合写；拆分为两个实体后，`1000倍液` 剂量和共享
    效果文本仍同时出现在两条记录中，需人工按原文再分。
