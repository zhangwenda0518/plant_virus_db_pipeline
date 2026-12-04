# 文献增补管线（virus–vector–host–transmission mode）

本目录把「学术文献里的传播关系」抽取成与 `../virus_vector_host.tsv` **同构的 15 列记录**，
只收同行评议文献（Europe PMC 全文 + Crossref 校验 DOI），并严格遵守一条原则：

> **允许不完整，不允许错误。** 判不准的字段宁可留空，判不准的行宁可丢弃。

## 结果（2026-10-26）

| 指标 | 增补前 | 增补后 |
|---|---|---|
| 关系行 | 1,375 | **2,071**（+696） |
| 病毒 | 447 | **667**（+220） |
| 媒介 | 100 | **155**（+55） |
| 媒介科 | 16 | **23** |
| 媒介目 | 6（全为昆虫） | **10**（新增 Trombidiformes / Plasmodiophorida / Dorylaimida / Olpidiales） |
| 有宿主植物的行 | 1,375（100%） | 1,956（94.4%；其中 120 行是旧数据的 `NA`，真实宿主 1,836 行） |
| 病毒–宿主对 | 941 | **1,170**（新增 229 对） |

新增的结构性缺口恰好是原来完全没有的几类介体：**瘿螨 Eriophyidae 81、黏菌
Plasmodiophoridae 77、线虫 Longidoridae 52、油壶菌 Olpidiaceae 23、扁平螨 Tenuipalpidae 18、
角蝉 Membracidae 8、叶螨 Tetranychidae 2**（Membracidae / Tenuipalpidae / Tetranychidae /
Psyllidae 在原表中为 0）。

### 宿主植物列

新增行的 `Virus Host` / `Host TaxID` 按**与既有 1,375 行相同的口径**填写：取自项目自有参考库
`docs/data/Plant_Virus_Ref.Info.tsv` 的 `Host` 列（经 `docs/data/name_mapping.tsv` 把文献名
映射到 ICTV 双名后连接），每个宿主一行（旧表也是这个形状）。696 行中 581 行拿到宿主
（171/220 个病毒），其余 115 行在该库中没有宿主记录，留空。
既有的 120 行 `Virus Host = NA` 属旧数据的历史值，未改动。

## 数据来源与候选池

- 候选物种取自**项目自有植物病毒参考库**（`docs/data/Plant_Virus_Ref.Info.tsv`、
  `species_crosswalk.tsv`、`species_aliases.tsv`、`name_mapping.tsv`），经
  `build_universe_project.py` 合成 `universe_project.tsv`（5,423 种），再用
  `run_supplement.load_targets()` 过滤出 **4,084 个可挖目标**（剔除类病毒、卫星、
  不靠介体传播的科、非植物病毒）。
- 检索：Europe PMC，**三路排序取并集**（相关度 / `CITED desc` / `P_PDATE_D asc`），
  实测三路零重叠：相关度给最近的高相关全文，CITED 给 1980–2000 年代的传播生物学经典，
  日期升序给 1960–90 年代的早期介体描述。每物种最多 30 篇。
- 检索式**只用病毒名**（含文献俗名与缩写，缩写必须与全名同现）。加媒介词反而使
  on-topic 率从 20/20 掉到 1–4/20，因为 Europe PMC 会优先返回「顺带提到媒介」的跨主题论文。
- 预印本一律剔除（`10.1101/`、`10.21203/`、`10.20944/preprints` 等）。
- 分类学：NCBI E-utilities（`Lineage` 由 `lineage_list` 去掉首位 `Viruses` 后 `; ` 连接，
  与既有行逐字一致；TaxID 全部取 NCBI 权威值）。

## 「不会写错」的判定链（`vipmine.py`）

1. **句子必须点名目标病毒**（`has_name`，缩写区分大小写整词；通用名不得命中更长的病毒名，
   如目标 `Yellow mosaic virus` 不会被 `Wheat yellow mosaic virus` 触发）。
2. **从句必须含方向性传播关系**（`TRANSMIT_REL`：`transmitted by`、`vector of`、
   `transmitted in a … manner` 等）。仅罗列病毒名的系统发育/ELISA/检测清单句不予采纳。
3. **否定句排除**（`not`、`failed to`、`no evidence` …）。
4. **括号归属**：句中括号若属于另一个病毒（`…rice stripe virus (RSV, transmitted by …)`），
   不把该关系算到目标病毒头上。
5. **定语式归属**（`aphid-transmitted X virus`）只在紧跟目标病毒名、且未被否定时采纳。
6. **跨病毒隔离**：并列从句中的另一病毒、`while/whereas/where` 转折句不继承媒介。
7. **传播方式只认 6 个既有取值**；线虫句一律不判（线虫的 "non-persistent" 是 retention 语境，
   套进昆虫词汇表必错）；种子/植株"持久"不算传播方式；同一病毒多篇文献判出不同方式时全部留空。
8. **同病毒多条记录冲突**：`(病毒, 媒介 TaxID, DOI)` 去重；同一病毒出现互相矛盾的传播方式则清空。
9. **推测句不算记录**（`SPECULATIVE_VECTOR`）：`we predict that a treehopper could be the vector`、
   `implying that tetranychids could also be vectors`、`is the likely vector of X`、
   `remains to be confirmed` 这类措辞即使能解析出干净的分类单元也不收 —— 假设不等于传播记录。
10. **研究目的句也不算记录**（`OBJECTIVE_SENT`）：`The objectives of this study are to identify
    potential insect vectors of KoMV … aphid transmission of KoMV` 同时含 `vectors of` 与 `aphid`，
    但它陈述的是研究计划，不收。
11. **病毒名自带媒介词不投票**（`_name_strip`）：`Cowpea aphid-borne mosaic virus` 名字里的 `aphid`，
    在扫描 guild 前先从从句里剥掉本病毒自己的名字；否则任何点名该病毒的句子（包括纯机械接种
    实验）都会产出 Aphididae 行。物种双名扫描仍用原文，剥名字不会藏掉真媒介。
12. **媒介属必须登记在 `GENUS_GUILD`**：`clause_bind` 只接受该表内的属，否则整句媒介会被**静默丢弃**。
    实测初版 103 个受信属里只登记了 24 个，`Sogatella furcifera`、`Sitobion avenae`、
    `Bactericera cockerelli`、`Perkinsiella saccharicida`、`Colomerus vitis` 全被吞掉；
    `test_guilds.py` 现在强制「每个属都有 guild、每个 guild 都有科与关键词」。

## 装配（`assemble.py`）

- 行身份 `(Virus Name, Vector TaxID, DOI, Host TaxID)`；`Vector Genus` 为空表示「科级证据」
  （原文只说 "aphids"，没有点名物种）。
- **病毒名必须是种级**：解析到属/科等更高阶元的卡片直接丢弃（例如只有 "Enamovirus" 的卡）。
- **`Lineage` 必须含分类阶元**：NCBI 里 lineage 仅为 `unclassified viruses` 的孤条条目不收。
- **三个螨科互不代签**：原文只说 "mites" 时，`flat mite / false spider / Brevipalpus / Tenuipalpus`
  归 Tenuipalpidae，`spider mite / Tetranychus` 归 Tetranychidae，`eriophyid / gall mite / curl mite /
  Aceria / Colomerus …` 归 Eriophyidae；三者都没有就不收（`false spider mite` 不得被 "spider mite"
  抢走，否则柑橘麻风病毒会落到叶螨科）。
- **guild → 科**的完整映射：aphid/Aphididae、whitefly/Aleyrodidae、thrips/Thripidae、
  leafhopper/Cicadellidae、planthopper/Delphacidae、treehopper/Membracidae、psyllid/Psyllidae、
  triozid/Triozidae、mealybug/Pseudococcidae、beetle/Chrysomelidae、coccinellid/Coccinellidae、
  scarab/Scarabaeidae、mite/Eriophyidae、tenuipalpid/Tenuipalpidae、tetranychid/Tetranychidae、
  nematode/Longidoridae、fungus/Olpidiaceae、synchytrium/Synchytriaceae、physoderma/Physodermataceae。
  科名必须能在 NCBI 解析出 taxid，否则该行被拒（不留空科名）。
- `Virus Host` / `Host TaxID`：按上面「宿主植物列」的口径从项目自有参考库取；一个宿主一行，
  取不到就留空（不从病毒名推断宿主）。
- 无 DOI/PMID/PMCID 的卡整卡丢弃：无法溯源的行等同于编造。
- 每行在 `supplement_evidence.tsv` 留**它自己的证据句**（不是卡片第一句），便于逐行复核。

## 校验（三层，全部离线可重跑）

| 脚本 | 作用 | 最近结果 |
|---|---|---|
| `test_mode.py` | 传播方式识别 33 例 | 33/33 |
| `test_bind.py` | 绑定/隔离 19 例（含表达载体、GLRaV 粉蚧、em dash、双病毒） | 19/19 |
| `test_guards.py` | 长名、括号、否定、同位语 11 例 | ALL PASS |
| `test_recall.py` | 真陈述必须仍能绑定 10 例 | ALL PASS |
| `test_guilds.py` | 103 个媒介属都必须有 guild、每个 guild 都必须有科与关键词、两份 `GUILD_FAMILY` 一致 | ALL PASS |
| `test_speculative.py` | 推测句 / 研究目的句 / 病毒名自带媒介词不得成行，三个螨科互不代签 9 例 | ALL PASS |
| `qc_rows.py` | 15 列结构、必填空缺、行身份重复、家族与 Lineage 一致、mode 词表 | FAIL 0 |
| `verify_supplement.py` | 每行的证据句必须含传播关系并点名该媒介 | 696/696 PASS |
| `audit_published.py` | 独立复核：DOI 可解析、媒介 TaxID 不是病毒、证据句仍在原文、该句同时含病毒名与媒介名 | 696 行：DOI 696/696、NOT FOUND 0、媒介是病毒 0、证据句不在原文 0、无源卡 0，**独立确认 580/696（83%）**（全文本 504 + 摘要 76）；116 行无 PMCID 且摘要取不到，只能弱校验 |

## 复跑方法

```powershell
cd 8.plant-insect\supplement
python build_universe_project.py            # 物种全集（只在参考库更新后需要）
python run_supplement.py --phase1 --shard 0 --nshards 24 --per-query 100
python run_supplement.py --phase2 --shard 0 --nshards 24 --max-papers 24
python assemble.py                          # -> supplement_rows.tsv + supplement_evidence.tsv
python qc_rows.py; python verify_supplement.py
python reset_and_merge.py                   # 回滚到基线再幂等合并（先自动快照）
cd ..; python build_vector_db.py; python build_lit_edges.py
```

只改了抽取规则、想用已缓存的全文重抽全部卡片时，跑 `reextract3.ps1`（归档旧卡 → 4 个
`_p2only.py` worker → `assemble.py`，全量约 1 分钟，因为 `cache/ft_*.json` 里已有全文与负全文）。

`pipeline.py --nshards 24 --shard-start S --shard-end S+6` 可并行跑一个分片区间。

## 已知边界

- 传播方式召回偏低（696 行中 608 行留空）：多数论文只在正文描述实验，不复述"非持久/持久"，
  按规则不猜。
- 科级证据（`Vector Genus` 空）不点名物种，是原文粒度所限，不是缺字段。
- 约 30 个物种的卡片因媒介名无法解析而未能入库（`rejects.jsonl` 里 `vector taxid unresolved`），
  含拼写变体（`Spongospora subterranean`）、同物异名（`Aceria tritici`）与泛称（`nematode`）。
- 句子里只给类群词、不点名属的介体（"mites"、"thrips"、"nematodes"）中，螨类按三科关键词判定，
  线虫类群级一律不入库（无法区分 Longidoridae / Trichodoridae，宁缺不错）。
- 尚未覆盖的小众介体：粉蚧以外的蚧类、叶蝉科以外的蜡蝉总科、部分蓟马属。
