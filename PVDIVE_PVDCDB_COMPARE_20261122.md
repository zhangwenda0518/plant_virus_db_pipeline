# PVDive × PVDCDB × 本平台：三方比较与可借鉴项

- 日期：2026-11-22
- 对象：
  - **PVDive** — Plant Virus Diversity Database，DSMZ，NAR 2026，`doi:10.1093/nar/gkag1085`（PMID 43031549）
  - **PVDCDB** — PlantVirDisConDB，华中师大，NAR 2026，`doi:10.1093/nar/gkag1094`（PMID 42969056）
  - 本平台 — 序列/结构/工具为轴的植物病毒组学基础设施
- 证据基础：
  - PVDive：2026-11-15 落盘的 REST API 全量（`data/external/pvdive/{viruses,isolates,host-plants}.json`，API v1.1.0，dataset 2026-09-30，CC BY 4.0）+ NAR 摘要/参考文献；**2026-11-22 复查官网全站 503（维护中）**，未取到实时 UI
  - PVDCDB：线上 SPA（`dpai.ccnu.edu.cn/PVDCDB`）bundle 实测 + NAR 摘要/参考文献 + 本库 2026-11-03 吸收记录
  - 本平台：`docs/data/NUMBERS.md`（2026-11-16）、`docs/data/Plant_Virus_Full.Info.tsv`（213,112 行）实测

---

## 0. 一句话结论

三者不是同一物种的竞争，而是**三种记录单元**：

| 平台 | 记录单元 | 本质 | 规模 | 最不可替代的东西 |
|---|---|---|---|---|
| **PVDive** | **分离物 / 样本**（DSMZ 保藏实物） | 生物资源中心的凭证目录 | 832 isolates / 2,832 viruses / 267 hosts / 1,141 accessions | **凭证链**：保藏号→采样事件→传承史→病毒组成→序列→合规 |
| **PVDCDB** | **病毒记录**（AVD-V 为轴） | 关系型知识库 + 抗病毒发现 | ~5,000 viruses / 38,000 accessions / 4,800 diseases / 25,000 molecules | **跨域关系图**：host/disease/symptom/structure/compound/target/control 一页打通 |
| **本平台** | **序列 / 结构 / 物种** | 组学基础设施 + 工具集 | 213,112 序列 / 5,232 Ref 物种 / 53,240 结构 / 60+ API | **广度与可计算性**：序列、结构、miRNA、引物、进化、知识库、MCP |

**结论：PVDive 借“凭证与精度”，PVDCDB 借“关系与实体页”，我们守住“广度与工具”。** 不要用 832 去对标 213,112，也不要用 25,000 化合物去对标 1,697——记录单元不同，规模数字不可直接比。

---

## 1. 定位与取舍矩阵

| 维度 | PVDive | PVDCDB | 本平台 | 谁更强 |
|---|---|---|---|---|
| 记录单元 | 保藏分离物 | curated 病毒记录 | GenBank accession / 物种 | 各有轴 |
| 物种覆盖 | 2,832 | ~5,000 | 5,232 Ref 物种；ICTV 植物宿主严格口径 2,414/2,782（86.8%） | **我们** |
| 序列量 | 1,141 accession | 38,272 accession | **213,112** | **我们** |
| 分离物级元数据 | **832 条，字段最深** | 无 | 无实体层（仅 accessions 的散字段） | **PVDive** |
| 寄主分类骨架 | **WFO + ChecklistBank + EPPO code** | 1,900 hosts（自有标签） | 4,033 自由文本 → 3,396 canonical host，**100% NCBI taxid**（30 个同名异物已审计）；无 WFO/EPPO code（2026-12-09 补全） | 各有轴 |
| 病害/表型 | 弱（以寄主/分离物为主） | **4,831 病害 + 15 类症状** | 351 病害 / 459 链接 + 76 症状词表 + PlantPAD 18 模块 | **PVDCDB** |
| 化合物/靶标 | 无 | **25,000 分子 / 38,480 化合物-靶标** | 1,697 化合物（1,670 curated + 27 诱导剂）/ 53,239 靶标 / 5,655 关系 | **PVDCDB**（分子侧） |
| 结构 | 无 | 4,962（AFDB 4,668 + PDB 294） | **53,240 模型 / 4,252 物种** | **我们** |
| 防控/检测 | 无 | 12 类 / 2,156 + EPPO 455 | 7,649 条 / 12 类全覆盖 | **我们** |
| 预测 | 无 | 6 模型/15 病毒 + 适用域警告 | 明确不做 QSAR；miRNA 预测有置信分层 | 口径各自成立 |
| 批量下载 | 无 | **无（实体 CSV 链接 404）** | 有下载页/清单 | **我们** |
| API | REST，字段级 provenance，稳定 slug | JSON，无正式文档 | OpenAPI + 60+ 端点 + MCP | **我们**（工程）/ PVDive（数据契约） |
| 可引用快照 | dataset 2026-09-30 + NAR DOI | July 2026 reporting date + NAR DOI | `DATA_VERSION=2026-11-12`，**无 DOI/归档** | **两者** |
| 可用性风险 | **2026-11-22 整站 503** | 在线 | 静态站点 + API 双轨 | **我们** |

---

## 2. PVDive 的数据模型：7 个值得直接抄的设计

### 2.1 字段级 provenance（最被低估）

PVDive 的每个标识符都不是裸值，而是自带来源块：

```json
"wfoPlantList": {
  "ids": ["wfo-4000000069"],
  "dataSource": {
    "name": "World Flora Online Plant List 2026-06",
    "version": "2026-06 01",
    "url": "https://wfoplantlist.org/2026-06",
    "accessedVia": "ChecklistBank",
    "dateAccessed": "2026-09-21"
  }
}
```

我们目前是“整表一个 source”或“整层一个 meta.data_source”。一旦跨源合并（VMR + NCBI + EPPO + WFO），就无法回答“这个 ID 来自哪一版、什么时候取的”。

**借法**：新层一律 `{value, source:{name,version,url,accessed_via,retrieved_at}}`；老层至少补 `source_version` + `retrieved_at` 两列。API 输出保持同构。

### 2.2 日期精度模型（直接解决我们的脏日期）

PVDive 的 `samplingDate` 是四元组：

```json
{"dateFullText":"in/before 1987","datePartialISO":"1987","datePrecision":"year","datePrefix":"in/before"}
```

832 条中 precision 分布：`day 326 / month 229 / year 275 / 缺失 2`。它从不把“1987 年某天”伪造成 `1987-01-01`。

我们的 `Collection_Date` 填充率 70.5%，但全是自由文本（如 `1987`、`Mar-2019`、`2005-06`）。直接 `pd.to_datetime` 会制造假精度。

**借法**：统一为 `date_full_text / date_iso / date_precision(day|month|year|range|unknown) / date_prefix / date_suffix`；解析失败保留原文并标 `unknown`，不猜。

### 2.3 分离物组成模型（viralContent）

```json
"mixedInfection": false,
"viralContent": [
  {"virusName":"Potyvirus plumpoxi","cloneCount":1,"certaintyStatus":"confirmed"}
]
```

832 条中：785 条单一病毒、40 条 2 种、6 条 3 种、1 条 4 种；`confirmed 883 / possible 4`；`mixedInfection=true` 31 条。

这解决了“一个样本里到底有几种病毒、每种几个克隆、确认到什么程度”的表达问题。我们的库现在是“一条 accession = 一个物种”，混合感染信息散落在 title/isolate_source 里。

**借法**：`PVDB-I` 下挂 `viral_content[]`，字段 `virus_id, clone_count, certainty_status(confirmed|possible|candidate)`；混合感染单独布尔位。

### 2.4 传承史与旧 designation

- `sampleHistory`: `"DSMZ < H.J. Van Oosten"`（780/832）
- `previousDesignation`: `"PPV-NAT"`（380/832）

这是“这个材料从谁那里来、以前叫什么”的链。我们对旧名只有 `virusNames` 级别的物种同义词，没有**样本级**旧名/转手记录。

**借法**：`sample_history` 自由文本 + `previous_designations[]`；不与物种旧名混用。

### 2.5 合规与法律元数据

`nagoyaInfo` 832/832 指向 DSMZ 目录页。植物病毒材料跨境流动受 Nagoya/ABS 约束，这是检疫与执法场景的硬需求。

**借法**：`abs_nagoya_url` / `material_transfer_conditions` 字段；没有就留空，不推断。

### 2.6 寄主分类骨架

267 个寄主全部带：

- `taxonomy.lineage[]`（kingdom→genus，逐级 rank）
- `wfoPlantList.ids[]`
- `eppo` code
- `dataSource`（WFO 2026-06，经 ChecklistBank 取）

我们 4,033 个 host 字符串，85.9% 形态像双名，但没有 taxon ID。后果：不能按科/属聚合、不能跨库 join、不能做“某科植物易感病毒”的统计。

**借法**：批量解析到 WFO/ChecklistBank；存 `accepted_name, wfo_id, lineage[], match_type(exact|synonym|fuzzy|unresolved)`；未解析的显式列出，不静默丢弃。

### 2.7 稳定 slug + 嵌套 JSON

`https://pvdive.dsmz.de/isolates/pv-0001`、`/viruses/african-eggplant-associated-virus`、`/hosts/abutilon-sp` 都是人类可读、可长期引用的 slug；API 记录里直接带 `pvdiveUrl`。

我们目前是 accession/物种名做键，页面 URL 不稳定（中文名、空格、特殊字符）。

**借法**：`PVDB-I/V/H` 铸造后固定 slug，`/i/{id}`、`/v/{id}`、`/h/{id}` 301 到模块页；API 每条记录返回自身 permalink。

---

## 3. PVDCDB 的可借鉴项（已吸收 vs 仍缺）

已落地（详见 `PVDCDB_ABSORPTION_20261103.md`）：化学字段、活性分级、靶标实体、相似性搜索、防控 12 类、病害实体、症状层、统一口径。

仍值得补的 4 件：

| # | PVDCDB 做法 | 我们的现状 | 建议 |
|---|---|---|---|
| 1 | **一个实体页聚合所有关系**（AVD-V 页直接看到 host/disease/sequence/structure/compound/control 计数与链接） | `/relations/` 只做 vector-host；`/explorer/` 是序列视角；跨模块跳转靠人找 | `GET /api/v1/entities/{id}` + `/entity/{id}` 聚合页；PVDB-V/H/I 优先 |
| 2 | **每条记录带 evidence class**（direct plant assay vs background；experimental vs predicted structure） | 化学/结构/防控已分层；序列/分离物层没有 | 新层强制 `evidence_class`；API 过滤参数暴露 |
| 3 | **预测结果带适用域警告，不暗示田间有效** | 不做 QSAR（已决定）；miRNA 有 HIGH/MEDIUM/LOW | 把“预测≠实验≠田间”做成统一 badge 组件，所有预测层复用 |
| 4 | **明确 reporting date 的可引用快照** | 有 `DATA_VERSION` 与引用格式，无 DOI/归档 | 季度快照推 Zenodo，拿 DOI；页脚 cite block；API 返回 `X-Data-Version` |

**不要抄的**：PVDCDB 没有批量下载（实体 CSV 404）、没有登录/贡献闭环、预测模块容易被误读为药效排序。我们保留下载与开放 API，是差异化。

---

## 4. 我们的差异化：不要为了“像它们”而丢掉的

1. **序列/结构规模**：213,112 条序列、53,240 个结构模型——两个库加起来也不在一个量级。
2. **工具链**：BLAST/比对、引物设计、miRNA 靶标、RNA 结构、系统发育、ORF 注释、知识库 RAG、MCP——PVDive/PVDCDB 都没有。
3. **防控/检疫层**：7,649 条、12 类全覆盖，比 PVDCDB 的 2,156+455 更厚；这是国内应用场景的护城河。
4. **可下载 + 可编程**：OpenAPI + MCP + 静态文件，PVDCDB 明确没有批量下载。
5. **多源证据分层**：literature mining 的 supported/candidate、结构来源 PDB/AFDB/BFVD/RVPSD——比两家的二值标签更细。

---

## 5. 落地路线（按投入产出排序）

### P0（1–2 周，全部可在现有数据上做）

**P0-1 分离物实体层 `PVDB-I`（最高优先级）**

已有可行性实测（`2.Build_plant_virus_db/prototype_isolate_groups.py`，只读，输出 `out/isolate_prototype/`）：

| 指标 | 实测 |
|---|---|
| 输入序列记录 | 213,112 |
| 标题含 isolate/strain token | 170,846（80.2%） |
| 候选分组（物种 + token） | 127,861 |
| 多 accession 组 | **19,014**，覆盖 **61,999** 条记录 |
| 多 accession 且多片段组 | **7,050**（可直接构成“分离物基因组”） |
| 单一寄主组 | 17,581 |
| 多国家组（同 token 跨国家，需碰撞护栏） | 2,029 |
| 标题含 `PV-####` 保藏号 | 1,635 条 / 937 个 PV 号 |
| **与 PVDive 832 个分离物的 PV 号交集** | **765（92.0%）** |

结论：**不需要等新数据**，现有 TSV 就能铸出约 1.9 万个分离物实体，其中 7,050 个带多片段基因组；PVDive 的 832 个保藏物里 765 个已有现成 join key。

落地物：
- `2.Build_plant_virus_db/build_isolate_index.py`（由原型转正）
- `docs/data/isolate_index.json` + `.tsv`
- `GET /api/v1/isolates`、`/api/v1/isolates/{id}`
- 关键护栏：
  - 同 token 跨物种不合并；跨国家组标 `collision_suspect=true` 进人工复核
  - **token 分类**：未加固的正则 top token 是 `dsmz`（227 组 / 1,218 条）——标题是 `isolate DSMZ PV-0001`，只抓到 `dsmz` 会丢 PV 号；原型已支持复合 token（`DSMZ PV-\d+`、`NPPO-NL`）并对 `plant/isolate/strain/...` 做 stoplist（398 条）
  - 地名 token（`china/india/lucknow`）保留但标 `token_class=geo`，不与菌株代码混算
  - `evidence_level=sequence_derived`（**不是**培养物凭证）

验收：≥15,000 个实体；100% 带 `accessions[]/species/host/geo/date_raw`；随机 200 组人工复核合并精度 ≥95%；跨物种误合 0。

**P0-2 寄主分类骨架**

- 4,033 个 host 串 → WFO Plant List（经 ChecklistBank）优先，NCBI Taxonomy 兜底
- 字段：`host_raw, accepted_name, wfo_id, ncbi_taxid, lineage[], match_type, source_version, retrieved_at`
- 验收：≥85% 解析；未解析清单单独输出；同物异名合并留痕

**P0-3 日期精度规范化**

- 对 150,288 条有 `Collection_Date` 的记录做四元组解析
- 验收：100% 保留原文；≥90% 得到 `date_iso + precision`；解析失败标 `unknown`，不猜

**P0-4 新层 provenance 契约**

- 给 P0-1/2/3 的所有输出加 `{value, source, retrieved_at}` 或列级 `source_version`
- 验收：新层 100% 字段可回答“从哪来、哪一版、何时取”

### P1（1–2 个月）

| 项 | 内容 | 验收 |
|---|---|---|
| P1-1 统一实体解析 | `PVDB-V/H/I` + `/api/v1/entities/{id}` + `/entity/{id}` 聚合页 | PVDB-* 覆盖率 100%；跨模块跳转可用 |
| P1-2 材料可得性 | 对 ≥500 物种挂 DSMZ/EVAg/EPPO-Q-bank/ATCC 链接与保藏号；**PVDive 832 个中 765 个已有 PV 号 join key，剩余 67 个人工补** | 每条含 `material_available, repository, accession, url` |
| P1-3 可引用快照 | 季度快照 → Zenodo DOI；页脚 cite block；`X-Data-Version` | 每次发布有 DOI；引用格式自动生成 |
| P1-4 数字代理入口 | `llms.txt`、`/.well-known/dataset.json`、schema.org/Dataset、实体 permalink | 三个入口 200；OpenAPI/MCP 在 llms.txt 可发现 |

### P2（一个季度）

- 分离物页序列浏览器（多片段切换 + CDS/结构域轨道）
- PVDive 151 张 gallery 图并入 `unified_gallery.json`（source=PVDive-DSMZ，CC BY 4.0 标注；见 2026-11-15 报告）
- 株系/基因型命名层（PVY 株系这类问题，PVDive 用 `previousDesignation` + 文献，我们可用文献挖掘补）
- 与 PVDive/PVDCDB 的互操作：`sameAs` 链接（wfoId、EPPO code、NCBI taxid、DSMZ PV 号），不复制数据

---

## 6. 口径与风险（必须写进方法页）

1. **分离物 ≠ 保藏物**：我们的 `PVDB-I` 是**序列派生分组**，不是 DSMZ 那种有实物、有传承史、有 Nagoya 链接的认证材料。所有页面必须标 `evidence_level=sequence_derived`，不得暗示“可索取材料”。
2. **PVDive 只有 832 条**：它的价值在字段深度，不在覆盖。不要用“我们有 19,014 组”去对比“它有 832 条”——单位不同。
3. **PVDCDB 的 25,000 化合物含 24,595 个通用背景**，植物直接活性只有 4,592 条；对外比较时必须拆开说。
4. **PVDive 站点 503**：说明单点托管风险真实存在；我们的静态站点 + API 双轨是对的，另建议对 PVDive 数据做本地缓存（已有 2026-09-30 快照），并在页面标注“上游维护中，数据版本 2026-09-30”。
5. **许可**：PVDive CC BY 4.0，可用但必须署名 `doi:10.1093/nar/gkag1085`；PVDCDB 数据使用需按其条款，我们只吸收设计与公开可核对的字段，不整库复制。

---

## 7. 附：`PVDB-I` 记录草案

```json
{
  "isolate_id": "PVDB-I000001",
  "evidence_level": "sequence_derived",
  "species_ictv": "Potyvirus plumpoxi",
  "isolate_token": "nat",
  "previous_designations": ["PPV-NAT"],
  "host": {
    "raw": "Prunus persica",
    "accepted_name": "Prunus persica",
    "wfo_id": "wfo-0001014321",
    "lineage": [{"rank": "family", "name": "Rosaceae"}, {"rank": "genus", "name": "Prunus"}],
    "match_type": "exact",
    "source": {"name": "World Flora Online Plant List", "version": "2026-06", "retrieved_at": "2026-11-22"}
  },
  "sampling": {
    "geo_raw": "China: Beijing",
    "country": "China",
    "date_full_text": "in/before 1987",
    "date_iso": "1987",
    "date_precision": "year",
    "date_prefix": "in/before"
  },
  "viral_content": [
    {"virus": "Potyvirus plumpoxi", "clone_count": 1, "certainty_status": "confirmed"}
  ],
  "mixed_infection": false,
  "accessions": [
    {"accession": "MT613316", "segment": "genomic RNA", "length": 9740, "source": "GenBank"}
  ],
  "sequences_available": true,
  "material_available": false,
  "collision_suspect": false,
  "permalink": "/i/PVDB-I000001"
}
```

---

## 8. 复现

```bash
# PVDive 快照字段统计（已有数据，只读）
python - <<'PY'
import json,collections
iso=json.load(open('data/external/pvdive/isolates.json',encoding='utf-8'))
print(len(iso), collections.Counter(i['metadata']['mixedInfection'] for i in iso))
PY

# 分离物分组可行性原型（只读，输出 out/isolate_prototype/）
python -I 2.Build_plant_virus_db/prototype_isolate_groups.py
cat out/isolate_prototype/summary.json
```

## 9. 本次新增文件

```
PVDIVE_PVDCDB_COMPARE_20261122.md                      （本文件）
2.Build_plant_virus_db/prototype_isolate_groups.py     （只读原型）
out/isolate_prototype/summary.json
out/isolate_prototype/candidate_isolates.tsv           （19,014 个多 accession 候选组）
```

> 原型不写 canonical 数据、不铸 ID、不改任何现有表；确认口径后再转正为 `build_isolate_index.py`。
