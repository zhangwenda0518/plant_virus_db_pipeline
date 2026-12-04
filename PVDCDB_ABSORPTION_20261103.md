# PVDCDB 吸收增强记录（2026-11-03）

> 对象：PlantVirDisConDB（PVDCDB，https://dpai.ccnu.edu.cn/PVDCDB，NAR 2026，DOI `10.1093/nar/gkag1094`）
> 原则：吸收“数据模型 / 证据分级 / 化学层 / 防控层 / 交互”的设计，不复制其数据；本平台已有数据优先，缺口用公开源补。

## 1. 本次已落地

| # | 内容 | 文件 | 验收 |
|---|---|---|---|
| 1 | 化合物 PubChem 化学字段补全（CID/InChIKey/SMILES/分子式/MW/XLogP/TPSA/HBD/HBA/RotB） | `29.chemistry/enrich_pubchem.py`、`docs/data/compound_chem.json` | 见 §5 实测计数 |
| 2 | 显式活性抽取（EC50/IC50/EC90/IC90/抑制率） | `29.chemistry/build_activity.py`、`docs/data/compound_activity.json` | 13 行 seed，11 行 plant scope，全部 `unverified` |
| 3 | 化合物主索引（合并文献层 + 化学层 + 活性层，分配 `PVDB-C` ID） | `29.chemistry/build_index.py`、`docs/data/compound_index.json` | 1,670 化合物，2,055 病毒关联，407 病毒 |
| 4 | 化学模块页面 `/chem/`（**三 tab**：化合物/免疫诱导剂/文献共现；搜索过滤排序分页详情抽屉 2D 结构相似性搜索） | `docs/chem/index.html` | Playwright 实测三 tab 均可开、抽屉正常、无 console error |
| 5 | 化学 REST API | `19.api_gateway/app.py`、`19.api_gateway/registry.py` | `/api/v1/chem/stats`、`/api/v1/chem/compounds`、`/api/v1/chem/compounds/{id}`、`/api/v1/chem/similar`、`/api/v1/chem/targets`、`/api/v1/chem/targets/{id}` |
| 5b | Morgan 指纹 + Tanimoto 相似性搜索 | `29.chemistry/build_fingerprints.py`、`docs/data/compound_fp.json` | Morgan r=2/2048；385 指纹；`/chem/` 页面入口；API 实测 Ribavirin → 自身 1.000 |
| 5c | 靶标层 PVDB-T | `29.chemistry/build_targets.py`、`docs/data/target_index.json` | 53,239 实体 / 53,079 带结构；UniProt+RVPSD 三优先级对齐 |
| 5d | 防控/检测 seed | `30.control_detection/`、`docs/data/control_index.json` | 7,188 条三档证据；12 类词汇；5/12 类覆盖 |
| 5e | 疾病实体草案 | `31.disease_entities/`、`docs/data/disease_index.json` | 185 名 / 580 链接，PVDB-D 稳定 ID |
| 6 | 门户入口卡片 | `docs/index.html` | “Antiviral Chemistry / 抗病毒化合物”卡片 → `/chem/` |
| 7 | 模块说明 | `29.chemistry/README.md` | 数据流、字段、口径、待办 |

### 已落地的口径

- 活性行**只**来自“端点 + 数值 + 单位”明确同句的证据；不补全、不推断、不跨句。
- 全部标记 `evidence_class=literature_snippet`、`verification=unverified`；页面与 API 都保留“非田间药效”提示。
- `virus_scope=plant` 只表示病毒名在 `Plant_Virus_Full.Info.tsv` 的物种名中出现，不代表宿主验证或田间试验。
- `PVDB-C` 是本次新增的化合物实体 ID；病毒/宿主/病害/靶标的统一 ID 在 P1 落地。

---

## 2. 逐模块比较与吸收状态

图例：✅ 已落地　🟡 部分落地/已有基础　⬜ 待落地

| 模块 | PVDCDB 的做法 | 本平台现状 | 本次吸收/增强动作 | 状态 |
|---|---|---|---|---|
| 病毒实体 | `AVD-V` 稳定 ID；概览、分类、宿主/病害/序列/结构/防控计数一页打通 | 物种页/Explorer 已有，但无跨模块统一 ID | 先保留现有 accession/物种键；P1 引入 `PVDB-V` 与关联计数 | 🟡 |
| 宿主 | `AVD-H`；宿主分类标签（作物/生态）+ 关联病毒/病害 | 3,702 宿主叶节点、宿主范围分析 | 复用现有宿主表；P1 增加作物/生态标签 | 🟡 |
| 病害 | `AVD-D`；4,831 病害名 + 12,937 病毒–病害 + 4,870 病害–症状 | 3,818 条病毒–宿主症状记录，疾病名未实体化 | P1 建 `disease` 实体与关系表 | ⬜ |
| 症状 | 16 类标准症状 + 病害–症状关系 | 已有症状词表与 3,183 张图 | 保持；P1 补 disease–symptom 映射 | 🟡 |
| 传播/媒介 | 14 类媒介 + 1,301 病毒–媒介 | 164 种媒介、2,092 三元组、7 种传播方式 | 已强于 PVDCDB；补“传播方式”标准标签即可 | ✅ |
| 防控/检测 | 12 类方法 + 2,156 病毒–防控 + 455 条 EPPO 方法 | 仅疫情上下文链接，无结构化方法 | P1 建 `control` 模块（EPPO PM 7/3/9） | ⬜ |
| 小分子 | 1,251 植物化合物 + 24,595 通用化合物；25,318 有 SMILES；活性/靶标/相似性 | 1,670 化合物、2,055 文献关联、407 病毒；无化学字段 | **本次：PubChem 化学字段 + 活性 seed + 索引 + 页面 + API** | ✅ |
| 靶标 | 4,962 结构靶标 + 210 通用靶标 + 38,480 化合物–靶标 | 53,240 结构模型、4,810 UniProt 蛋白；无药物靶标关系 | P0：UniProt/PDB 映射为 `PVDB-T`；P1：ChEMBL/BindingDB 化合物–靶标 | 🟡 |
| 结构 | 4,962 条（AFDB 4,668 + PDB 294），实验/预测分层 | 53,240 模型 / 4,252 物种；已有来源标签 | 保持；在靶标层复用来源标签 | ✅ |
| 活性预测 | 6 模型投票 + 适用域；15 病毒；非校准概率 | 无 QSAR | **主动放弃（2026-11-04 用户决定）**：定位差异——我们不做化合物活性排序器；1,010 活性行保留为可溯源数据层 | ⛔ |
| 相似性搜索 | RDKit Morgan r=2/2048 Tanimoto | 无 | **本次：预计算指纹 + `/api/v1/chem/similar` + 页面入口** | ✅ |
| 统计 | 68,156 实体目录行 + 证据范围计数 | 有 stats 页与 `/api/v1/stats/platform` | 新增 `/api/v1/chem/stats` | ✅ |
| 方法学/标签 | Entity Labels + Help + 计数口径 | `methods.html` 已有 scope/coverage/evidence | P1 增补“实体 ID 与化学证据分级”小节 | 🟡 |
| API | 开放 JSON，无正式文档 | REST v1 + OpenAPI + MCP | 新增 `/api/v1/chem/*` 并登记 CUSTOM_ROUTES | ✅ |
| 批量下载 | 无（实体 CSV 链接 404） | 有下载页/清单 | 保持；化学层数据文件可直接下载 | ✅ |
| 用户贡献 | 登录/注册/Contribute | 无 | P2：贡献/纠错表单 + 审核状态 | ⬜ |

---

## 3. 待落地：按优先级

### P0（下一步 2–4 周）

**P0-1 ChEMBL ID 映射**
- 用 `inchikey` 查 ChEMBL：`/chembl/api/data/molecule?molecule_structures__standard_inchi_key=...`
- 补 `chembl_id`，为靶标/活性导入提供主键。
- 验收：PubChem 已映射化合物中 ≥60% 拿到 ChEMBL ID。

**P0-2 活性全文化**
- 当前 13 条只是 seed。对 1,230 篇来源论文做正文/表格抽取（PDF/HTML），字段：
  `compound, virus, host, assay_type, endpoint, value, unit, method, treatment, doi, pmid, table/figure, sentence`。
- 区分 `measured` / `literature_claim` / `model_output`。
- 验收：≥1,000 条结构化活性；≥300 个病毒；每条有 DOI/PMID + 原文定位。

**P0-3 靶标实体**
- 从 `15.uniprot_plant_virus_structures/webapp/data/` 取 UniProt/PDB，从 `14.rvpsd_structures` 取模型，建 `target` 表：
  `target_id(PVDB-T), uniprot, pdb, protein_name, virus_id, structure_source, model_path`。
- 验收：≥200 个靶标；每个靶标至少一个结构来源。

### P1（1–2 个月）

**P1-1 统一实体 ID + 关系 API**
- 新增 `PVDB-V/H/D/X/C/T`；关系表：
  `virus_host, virus_disease, virus_vector, virus_control, virus_compound, compound_target, disease_symptom`。
- 暴露 `/api/v1/entities/{id}`、`/api/v1/relations?from=&type=`。
- 验收：核心表 100% 有稳定 ID；实体页可跨模块跳转。

**P1-2 疾病实体**
- 从 DPV/EPPO/文献抽 4,831 级病害名，复用现有症状词表；建 `virus_disease`、`disease_symptom`。
- 验收：≥3,000 病害名；≥8,000 病毒–病害关系。

**P1-3 防控/检测**
- 解析 EPPO PM 7（诊断）、PM 3/PM 9（检疫/认证）；12 类标签：
  检疫、认证、检验、诊断协议、PCR/RT-PCR、ELISA、血清学、目视检查、取样、测序、媒介控制、途径风险控制。
- 表：`virus_control(virus_id, method_category, method_label, action_text, source, url, confidence)`。
- 验收：≥1,000 条方法记录，覆盖 ≥500 病毒。

### P2（一个季度）

**P2-1 QSAR 基线**
- 先复刻 PVDCDB：15 病毒面板、6 个经典模型、Morgan r=2/2048 + 理化描述符、5 折 CV。
- 输出 ROC-AUC/MCC、阈值、margin、投票比例、适用域（最大 Tanimoto）。
- 标签：`active_consensus`（≥4/6）、`borderline_candidate`（3/6）、`inactive_or_low_priority`（<3）。
- 明确非校准概率、非田间药效。

**P2-2 相似性搜索（已完成）**
- 已用 RDKit 预计算 Morgan 指纹（2048 bit）并落盘 `docs/data/compound_fp.json`。
- `/api/v1/chem/similar` 按 Tanimoto 排序返回化合物/相似度/属性；`/chem/` 顶部提供入口。
- 待优化：查询侧缓存、Top-K 预筛、阈值默认值与结果解释。

**P2-3 贡献/纠错**
- 表单字段：实体 ID、字段、当前值、建议值、证据（DOI/URL/原文）、提交者、复核状态。
- 验收：提交可追溯；复核前后值留痕。

---

## 4. 与 PVDCDB 的关键差异（保持）

| 维度 | PVDCDB | 本平台 |
|---|---|---|
| 定位 | 病毒记录为轴的关系型知识库 | 序列/结构/工具为轴的组学基础设施 |
| 序列 | 38,272 accessions；1,482 病毒有序列（29.6%） | 211,051 条记录；覆盖 ICTV 植物宿主严格口径 2,782 种中的 2,414 种（86.8%），另有 2,932 个 MSL41 外工作名标签 |
| 结构 | 4,962 条记录；1,367 病毒 | 53,240 模型 / 4,252 物种 |
| 化合物 | 1,251 植物 + 24,595 通用；化学字段完整 | 1,670 文献化合物；**本次起有 PubChem 字段** |
| 活性 | 4,592 条植物直接 + 70,134 背景 | 76 行 seed（68 plant）+ 1,022 句待抽审计 |
| 靶标 | 4,962 + 210 + 38,480 关系 | **53,239 靶标实体**（化合物–靶标关系仍缺，P1） |
| 防控 | 12 类 + 2,156 + EPPO 455 | 无（P1-3） |
| 引物/EVE/基因/进化 | 无 | 有 |
| 预测 | 6 模型/15 病毒 | 无（P2-1） |

**结论**：本次把“化学字段”这一最大短板补上了第一层；活性与靶标仍是下一阶段的主战场。不要用 13 条 seed 对外宣称“活性数据库”，也不要用 1,670 个化合物对比 PVDCDB 的 25,380 个（后者含 24,595 个通用背景）。

---

## 5. 实测计数（2026-11-03 六代理并行后收尾）

以 `docs/data/compound_index.json` / `target_index.json` / `disease_index.json` / `control_index.json` 的 stats 为准：

| 指标 | 当前值 |
|---|---|
| 条目总数 | **1,697**（1,670 curated + 27 诱导剂导入 PVDB-C01671–01697，entry_kind 标注） |
| PubChem 映射 | **392**（curated 385 + 诱导剂导入 7）；Morgan 指纹同步 392 |
| ChEMBL 映射 | **267** |
| 有 SMILES | 385 |
| Morgan 指纹 | 385（docs/data/compound_fp.json） |
| 化合物–病毒关联 | 2,055 |
| 覆盖病毒 | 407 |
| 显式活性（seed+全文化） | **1,010 行**（seed 76 + 全文/摘要 934；plant 961 / direct 728），295 化合物 / 49 病毒 |
| 活性未抽取审计 | 1,022 句（no_endpoint 483 / other 449 / unit_only 72 / ambiguous 17） |
| not_found 分类 | 1,285（code_name 313 / non_compound 908 / rescueable 64） |
| 靶标实体 PVDB-T | **53,239**（UniProt 4,810 + RVPSD-only 48,429；with_structure 53,079） |
| 靶标结构来源 | PDB 80 / AFDB 435 / BFVD 4,366 / RVPSD 50,707 / SELF 142 |
| 化合物–靶标关系 | **5,655**（ChEMBL 导入；植物病毒靶标关系 260；0 挂接 PVDB-T 为数据事实） |
| 病害实体 PVDB-D | 469 文献候选 + **254 EPPO 官方名** / 459 curated 链接 → **459 curated 链接 / 351 病害**（+248 条 EPPO datasheet 官方俗名，PVDB-D00457–00466…）（supported 层人工复核 88.9%；candidate 28.5%；10,466 rejected） |
| 防控/检测记录 | **7,649 条，12/12 类全覆盖**（EPPO datasheet 123 code 全抓：+461 条补齐 quarantine/certification/inspection/diagnostic/sampling/visual/pathway 7 空类；official_status 121 / datasheet_quote 340） |

### 并行子代理交付（2026-11-03）

| 代理 | 交付 | 验收 |
|---|---|---|
| A | `enrich_chembl.py` + chembl 接线 build_index | 267/366 候选映射；CHEMBL152(cidofovir) 等样本正确 |
| B | `build_targets.py` → PVDB-T 53,239 | with_structure 53,079；对齐审计三优先级（rv 文件名 839 / acc 313 / 物种+长度 1,090）；11 条缩写碰撞假阳性被护栏拦截 |
| C | `build_activity.py` 重写 | 13→76 行，基线 13/13 无回归；unit 归一（µ/μ/u）；修复 TuMV 误判 μM 的词边界 bug；schema 扩展 activity_type/value_low/high/match_rule |
| D | `enrich_pubchem.py` 深层变体 + `--retry-not-found` | +19 救回（BTH→acibenzolar-S-methyl 等 61 条别名）；4 条 PubChem 碰撞回滚 + BLOCKED_QUERIES |
| E | `30.control_detection/` SCOUT + build_control | 7,188 条三档证据记录；7 类为 0 是数据事实而非缺口掩饰；给出 PM 7→PM 3/9 抓取顺序 |
| F | `31.disease_entities/` SCOUT + build_diseases | 185 名/580 链接；如实报告 185<300 的原因（DPV 无结构化 disease 字段）；match 字段区分 sentence/document 共现 |
| G | `32.immunity_inducers/build_inducers.py` + `docs/data/inducer_index.json` | 99 行混乱 Excel → **50 诱导剂实体 / 79 记录**；误译修正（巨细胞病毒→CMV）；22 实体挂接化合物层；23 有 PubChem（新增 7 CID）；15 条 needs_review |
| Y | `30.control_detection/harvest_eppo_datasheets.py` + `docs/data/control_eppo_datasheet.json` | 123 code datasheet 全抓（0 失败）：550 条记录补齐 7 空类；quarantine 201/pathway 170/certification 65/inspection 52/visual 29/sampling 23/diagnostic 10；official_status 125 + sentence_quote 425 |
| Z | `30.control_detection/merge_control.py` + `docs/data/control_index_v2.json` + `/control/` 页面 + `/api/v1/control/*` | 合并 7,188→**7,649**（去重 +461）；**12/12 类全覆盖**；API 三端点 + 页面 Playwright 实测 console error 0 |
| H | `29.chemistry/harvest_compound_papers.py` + `docs/data/compound_literature.json` | 全语料 **33,325 篇**去重扫描：**1,199 matched / 986 新对 / 336 摘要活性**；修掉 HSV/NDV/PRRSV 缩写污染（动物语境护栏） |
| I | `29.chemistry/build_compound_target.py` + `docs/data/compound_target.json` | 255 ChEMBL 分子 × 12.5 万活动行 → **5,655 病毒靶标关系**（植物病毒 260：TMV 256/PVX 2）；**0 挂接 PVDB-T 是数据事实**（115 靶标 organism-level、45 个 accession 全为人/动物病毒） |
| J | `29.chemistry/build_activity_fulltext.py` + build_index 合并补丁 | 1,195 篇来源论文（本地全文 740/EPMC 59/摘要 396）→ **+934 行**，库层活性合计 **1,010**（plant 961，direct 728）；拒用会引入对照药误挂的放宽规则 |

复现：

```bash
python 29.chemistry/enrich_pubchem.py --workers 4          # 主抓取（断点续跑）
python 29.chemistry/enrich_pubchem.py --retry-not-found    # 纠错重试
python 29.chemistry/enrich_chembl.py --workers 3           # ChEMBL 映射
python 29.chemistry/build_activity.py
python 29.chemistry/build_targets.py
python 29.chemistry/build_index.py
python 29.chemistry/build_fingerprints.py
python 30.control_detection/build_control.py
python 31.disease_entities/build_diseases.py
curl http://127.0.0.1:5010/api/v1/chem/stats
```

---

## 6. 变更文件清单

```
29.chemistry/README.md
29.chemistry/enrich_pubchem.py
29.chemistry/build_activity.py
29.chemistry/build_index.py
29.chemistry/data/compound_chem.json
29.chemistry/data/compound_activity.json
29.chemistry/data/compound_activity_review.tsv
29.chemistry/data/compound_index.json
29.chemistry/data/compound_index.tsv
docs/data/compound_chem.json
docs/data/compound_activity.json
docs/data/compound_index.json
docs/chem/index.html
docs/index.html                     (+ Antiviral Chemistry 卡片)
19.api_gateway/app.py               (+ /api/v1/chem/*)
19.api_gateway/registry.py          (+ CUSTOM_ROUTES)
PVDCDB_ABSORPTION_20261103.md       (本文件)
```
