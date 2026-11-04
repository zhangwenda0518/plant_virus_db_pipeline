# 29.chemistry — 化学与活性层

吸收 PVDCDB 的“小分子—靶标—活性”设计，把本平台已有的 **1,670 个文献化合物 + 27 个免疫诱导剂导入**（合计 **1,697 条目**，entry_kind 区分 chemical / immunity_inducer）从“名称 + 病毒 + 证据句”升级为可检索、可过滤、可 API 访问的化学实体。

## 数据流

```
docs/data/antivirals.json                 1,670 个化合物、2,055 条化合物–病毒文献关联
        │
        ├─ enrich_pubchem.py ──────────►  docs/data/compound_chem.json
        │     PubChem PUG-REST              CID / InChIKey / SMILES / formula /
        │                                   MW / XLogP / TPSA / HBD / HBA / RotB
        │
        ├─ build_activity.py ──────────►  docs/data/compound_activity.json
        │     仅抽取“端点 + 数值 + 单位”    EC50 / IC50 / EC90 / IC90 / 抑制率
        │     明确成对的证据句              标记 literature_snippet / unverified
        │
        └─ build_index.py ─────────────►  docs/data/compound_index.json
              合并、分配 PVDB-C 稳定 ID      供 /chem/ 页面与 /api/v1/chem/* 使用
                    │
                    └─ build_fingerprints.py ► docs/data/compound_fp.json
                          Morgan r=2 / 2048 bit  供 /api/v1/chem/similar 检索
```

## 运行

```bash
python 29.chemistry/enrich_pubchem.py --workers 4   # 可断点续跑
python 29.chemistry/build_activity.py
python 29.chemistry/build_index.py
python 29.chemistry/build_fingerprints.py
```

`enrich_pubchem.py` 的缓存就是 `compound_chem.json` 本身；中断后重跑会跳过 `status=ok/not_found` 的条目，只补 `pending/error`。

## 输出字段

| 字段 | 来源 | 说明 |
|---|---|---|
| `compound_id` | 本模块 | `PVDB-C00001`，按名称排序后稳定分配 |
| `pubchem_cid` | PubChem | 名称精确匹配或规范化匹配 |
| `inchikey` / `smiles` / `formula` | PubChem | 2D 结构、分子式 |
| `mw` / `xlogp` / `tpsa` / `hbd` / `hba` / `rotb` | PubChem | 理化描述符 |
| `chem_status` | 本模块 | `ok` / `not_found` / `error` / `pending` |
| `n_viruses` / `n_pairs` / `n_papers` | antivirals.json | 文献层计数 |
| `viruses[]` | antivirals.json | 病毒、证据句、DOI、PMID、年份 |
| `activities[]` | compound_activity.json | 显式活性行，含 endpoint/value/unit |

## 口径（必须保留）

- `activities` 是从**证据句**中抽取的，不是从论文表格/补充材料核对的实测值；全部标记 `evidence_class=literature_snippet`、`verification=unverified`。
- 只有同时出现“端点 + 数值 + 单位”（抑制率允许只有 `%`）才会生成一行；宁可少，不可编。
- `virus_scope=plant` 仅表示病毒名出现在 `Plant_Virus_Full.Info.tsv` 的物种名中；不是宿主/田间验证。
- 这些值不能当作田间药效、登记信息或实验验证；页面和 API 都保留这句话。

## API

```
GET /api/v1/chem/stats
GET /api/v1/chem/compounds?q=&virus=&has_smiles=1&has_activity=1&mapped=1&page=1&page_size=50
GET /api/v1/chem/compounds/PVDB-C00001
GET /api/v1/chem/compounds/Ribavirin
POST /api/v1/chem/similar   {"smiles":"...", "top":20, "threshold":0.25}
GET /api/v1/chem/targets?q=&kind=&source=&virus=&page=1&page_size=50
GET /api/v1/chem/targets/PVDB-T02129     # 或 UniProt accession
GET /api/v1/chem/inducers?q=&type=&virus=&page=1&page_size=100
GET /api/v1/chem/inducers/PVDB-I00002
GET /api/v1/chem/literature?q=&compound=&virus=&year=&has_activity=1&page=1&page_size=20
```

## 页面

`/chem/` 三个 tab：
1. **Compounds · 化合物**：搜索、病毒过滤、PubChem 映射/活性开关、排序、分页、详情抽屉（2D 结构、理化卡片、SMILES、病毒证据、1,010 活性行）；顶部可展开 Morgan/Tanimoto 相似性搜索（`/api/v1/chem/similar`）。
2. **Immunity Inducers · 免疫诱导剂**：79 条诱导剂×病毒记录（50 实体），类型/病毒/复核过滤，剂量、抑制率、机制标签、化合物层挂接（点击 PVDB-C 直接打开化合物抽屉）。
3. **Literature · 文献共现**：1,199 篇匹配论文（33,325 篇语料），标题/化合物/病毒/活性过滤，详情抽屉含化合物 chips（可点开化合物）、活性命中句、证据句。

## 免疫诱导剂层（32.immunity_inducers）

`docs/data/inducer_index.json`：把 `D:\桌面\免疫诱导剂\病毒类免疫诱导剂整理.xlsx`（99 行混乱表）清洗为 **50 个诱导剂实体 / 79 条诱导剂×病毒记录**：
- 去零宽字符/装饰符，中英名拆分（name_zh/name_latin），7 类类型词表；
- 病毒名规范化含误译修正（**巨细胞病毒→Cucumber mosaic virus**，TCDVd/PSTVd/CEVd 标 viroid，青枯病标 bacterium 单独排除）；
- 同（诱导剂, 病毒）多行合并，剂量/施用方式/抑制率/机制标签结构化（SA/JA/ET/ROS/NO/PR 基因/防御酶等 12+ 标签）；
- 22 个诱导剂实体直接挂接已有化合物行；**其余 27 个实体由 build_index.py 导入主表**（entry_kind=immunity_inducer，含小分子、多糖、蛋白激发子、微生物；编号 PVDB-C01671–01697，不扰动现有编号），主表 1,670 → **1,697**；导入后诱导剂层 78/79 条记录回链 PVDB-C；
- 29 个诱导剂实体带 PubChem 字段（新增 7 个 CID：壬二酸、壳寡糖、氯化胆碱、海带多糖、MgSO4、海藻糖、ZnO）；
- 全部抑制率来自文献句子，非实测表；15 条 needs_review 保留人工复核。

## 化合物文献共现层

`docs/data/compound_literature.json`：对文献追踪全语料（年度文件 ∪ data.json ∪ 主库 papers.json ∪ trend_milestones，去重后 **33,325 篇**、32,971 有摘要）的化合物×病毒×活性共现抽取：
- **1,199 篇匹配论文**（≥1 化合物 AND ≥1 病毒）、**986 个新 compound×virus 对**（原 curated 层 1,628 对之外）、336 条摘要级活性命中；
- 化合物名过滤（1,670→1,117）挡掉 Protein/Viruses 类误命中；动物病毒缩写污染已修（HSV/NDV/PRRSV 黑名单 + 动物语境护栏）；
- 主库独有文献仅 +184 matched 是数据分布（4,875 篇提化合物，其中仅 193 篇同时点名已知植物病毒）。

## 化合物–靶标关系层（ChEMBL 导入）

`docs/data/compound_target.json`：255 个 ChEMBL 分子 × 12.5 万原始活动行 → 清洗后 97,398 行：
- **5,655 条病毒靶标关系**（organism 含 virus/viroid），其中**植物病毒靶标关系 260 条**（TMV 256 / PVX 2 / Chlorella virus 1 / Rice stripe virus 1）；
- 病毒靶标 160 个：**115 个是 organism-level（整病毒）靶标、无蛋白组件**（ChEMBL 对 TMV/PVX/PVY 只有整病毒靶标）；45 个有 UniProt accession 的靶标全部是人/动物病毒（HIV/SARS-CoV-2/流感/HCV…），与 PVDB-T 交集为 0；
- **诚实结论：`化合物 → PVDB-T → 结构` 闭环在 ChEMBL 现有数据下无法闭合**——ChEMBL 没有任何植物病毒蛋白级靶标。打通只能靠物种级兜底（TMV 整病毒→22 个 TMV PVDB-T 蛋白），属"硬凑"，未做；
- API：`/api/v1/chem/compound-targets?organism_scope=plant`（实测 260 条）。

## 活性层（seed + 全文化）

- seed：`compound_activity.json`，76 行（curated 证据句）；
- 全文/摘要：`compound_activity_fulltext.json`，**934 行**（1,195 篇来源论文：本地全文 740 / EPMC 全文 59 / 仅摘要 396），plant 893，direct 归因 728；
- 数据库层合计 **1,010 行**（compound_index.stats.activity_rows），覆盖 295 化合物 / 49 病毒；
- 全部 `verification=unverified`；对照药误挂（如 ribavirin 值记到目标化合物）是残余噪声，review TSV 供人工核对。

## 待办

1. ~~ChEMBL ID 映射~~（267）
2. **活性复核与扩展**：1,010 行已达标但需人工复核（对照药误挂风险）；剩余 396 篇摘要-only 论文可试 Sci-Hub/出版社 API 补全文。
3. **化合物–靶标闭环的替代路径**：ChEMBL 无植物病毒蛋白靶标 → 改走 BindingDB / 文献挖（RdRp/CP/MP/HC-Pro 抑制数据在论文表格里）。
4. 疾病实体：外部病害名词表（EPPO/ICTV）扩展当前 185 名。
5. 防控/检测：EPPO PM 7/3/9 抓取补 7 个空类。

6. **QSAR 活性预测：主动放弃**（2026-11-04 决定）——不做化合物活性排序器；本模块定位为可溯源数据层，Morgan 指纹仅用于相似性检索，不训练预测模型。
