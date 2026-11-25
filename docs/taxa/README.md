# 植物病毒科属知识库（/taxa/）

站内长期只有**物种**页与分类树；这一层补上**科（family）与属（genus）**的知识页。
每个科/属页面把四类来源并排放在一起：

| 来源 | 内容 | 许可 |
|---|---|---|
| **ICTV Report** | 科/属 Summary 表、Virion、Genome organization and replication、Biology、Host range、Transmission、Genus/Species demarcation、Relationships | CC BY 4.0 |
| **ViralZone** | 粒体/基因组示意图、形态与复制描述、宿主/生态/互作、UniProt 蛋白分组 | CC BY 4.0 |
| **本地快照** | 物种数、序列记录、完整基因组、寄主/国家（去重）、介体、引物、结构、照片、症状、DPV 条数、文献、法规、疫情 | 本站数据 |
| **RAG 知识库** | 每个科/属一个 `/knowledge/?q=<name>` 检索入口；DPV 只统计物种数，不转载正文 | 检索入口 |

## 构建

```bash
# 全量（ICTV 页面有缓存，重跑只补缺失）
python scripts/build_taxa_kb.py --all

# 忽略缓存重抓
python scripts/build_taxa_kb.py --all --refresh

# 只跑本地聚合（不联网，冒烟测试）
python scripts/build_taxa_kb.py --all --no-ictv

# 校验
python -m pytest tests/test_taxa.py -q
```

原始 ICTV HTML 缓存在 `data/taxa/cache/`（gitignored）。

## 产物

```
docs/data/taxa/
  index.json              目录（搜索/筛选/计数），约 300 条
  by_name.json            规范化名称 → {rank, slug}
  family/<slug>.json      科页（ICTV + ViralZone + 本地统计 + 物种表 + 属列表）
  genus/<slug>.json       属页（同上；ICTV 属页缺失时标注 family fallback）
```

单个 taxon JSON 的主要字段：

- `lineage`：realm → kingdom → phylum → class → order → family → genus
- `genome_group`：ICTV “Chapters by Genome”分组（dsDNA / ssDNA / dsRNA / +ssRNA / -ssRNA / RT / Subviral）
- `provisional` / `base_family`：`unclassified X` 组继承 `X` 的 ICTV/ViralZone 内容
- `counts`：物种、记录、完整基因组、RefSeq、寄主/国家去重、介体、引物、结构、照片、症状、DPV、文献、证据、法规、疫情
- `top_hosts` / `top_countries`：按物种-寄主对和国别记录聚合的前 12
- `species`：该科/属全部物种，含记录/完整/寄主/国家/引物/结构/DPV/症状
- `ictv.sections`：已清洗的 HTML 片段（无 script/img/iframe/事件属性）
- `viralzone`：裁剪后的 factsheet（图片路径指向 `/data/viralzone/images/`）
- `knowledge`：RAG 检索链接与 DPV 物种数

## 覆盖与口径

**主干 = 本地 plant virus info**（`scripts/plant_scope.py`，`docs/data/species_crosswalk.tsv`）：

- **81 个科条目 / 215 个属 / 5,098 个物种**（215 = 214 个本地有记录属 + Betagymnorhavirus，仅 MSL41）
- 81 个科条目 = 61 个正式科 + 19 个 `unclassified X` 标签 + 1 个 `Unassigned` 桶
- `Unassigned` 共 **561 种** = 559 个 `taxonomy_missing` 物种 + 2 个 `Family=None` 记录
- 属：214 个；本地物种里有属名的种按 `plant_scope` 的 `Family|Genus` 归属
- **默认视图 = ICTV MSL41（42 科 / 200 属 / 2,637 种）**；本地 81 个科条目 / 214 属 / 5,098 种通过“全部/仅本地扩展”查看
- ICTV：**58/81** 个条目有可解析章节；属级 **117/214**（在线 genus 页 + 本地 ICTV 语料 `6.knowledge_rag/databases/ictv_md` 回退）
- ViralZone：**39 个科 / 191 个属**（124 个自有属页 + 67 个科级 fallback）；其余 24 个属无 VZ factsheet
- 属级 ICTV 页面缺失时，页面标注 **family fallback**，并直接嵌入科级报告与图（37 个属）；属级 VZ 缺失时同样嵌入科级 factsheet（67 个属）
- 每个科/属实际使用的来源页、VZ ID、own/fallback 状态见 `docs/data/taxa/source_crosswalk.tsv`

### 19 个额外科的宿主审计

61 个正式科里只有 42 个是 MSL41 植物病毒科；另外 19 个是本地记录里出现的科：

- 13 个非植物科：Fiersviridae（噬菌体）、Flaviviridae、Peribunyaviridae、Pestiviridae、Togaviridae、Deltaflexiviridae、Gammaflexiviridae（真菌）、Genomoviridae、Iridoviridae（鱼）、Nodaviridae（昆虫/鱼）、Phypoliviridae（藻）、Polymycoviridae/Pseudototiviridae（真菌）
- 1 个含植物的 Chrysoviridae
- 5 个 ICTV 无章节、宿主范围未定：Ambiguiviridae、Atkinsviridae、Duinviridae、Kanorauviridae、Solspiviridae

这 19 科共 55 个种，逐种宿主审计：

| 判定 | 种数 | 说明 |
|---|---:|---|
| 非植物宿主 | 12 | 只有真菌/鱼/鸟/藻宿主记录 |
| 非植物科（有植物记录） | 24 | 植物记录来自介体/样本/宏基因组，科本身不是植物病毒 |
| 含植物科 | 1 | strawberry chrysovirus（Chrysoviridae） |
| 宿主未定 | 18 | 5 个无 ICTV 章节的科，仅植物记录 |

明细：`docs/data/taxa/extra_family_host_audit.tsv`；汇总：`extra_family_host_audit_summary.json`。
因此严格口径的植物病毒科应以 **42 个 MSL41 科** 为准，61 个正式科不能整体称为“植物病毒科”。

## 站点接入

- 导航：Data Resources → **Families & Genera**（`/taxa/`）
- 深链：`/taxa/#family/Geminiviridae`、`/taxa/#genus/Begomovirus`；也支持 `?taxon=Geminiviridae`
- Reference 分类树：科/属行尾的 `↗` 直接打开对应知识页
- 实体卡片：物种卡片新增“科知识页 / 属知识页”按钮
- 物种表：每行链接到 `/virus360/?q=<name>`，可继续看 12 维物种聚合

## 注意

- ICTV 文本是**结构化摘录**，不是逐字全文；完整内容请点页面中的 “ICTV 原文”。
- ICTV 图按图注所属 section 插回对应章节（Virion / Genome organization / Relationships 等），右侧 TOC 的图条目也嵌套在该章节下，不再单独堆成一坨。
- ICTV 图：图注为 ICTV/CC BY 的图镜像为无损 WebP（`docs/data/taxa/ictv_images/`）；
  图注写明 “reproduced with permission” 的第三方图**不镜像**，只保留图注与外链。
- 图查看器：ViralZone SVG 会内联后缩放（真正的矢量放大），ICTV WebP/PNG 用 CSS
  transform 缩放；支持滚轮、拖动、双击复位和 +/− 按钮。
- ICTV 图：**254 张已镜像**为 WebP（`docs/data/taxa/ictv_images/`）；
  图注写明 “reproduced with permission” 的第三方图不镜像（页面保留图注 + 外链）。
- 不镜像 ICTV 图中的第三方版权素材；ViralZone 图片来自已经镜像的
  `/data/viralzone/images/`。
- DPV 描述版权归原作者/出版方，站点只统计条数并提供 RAG 检索，不转载正文。
- 本地统计是“本地记录数”，缺失表示未策展，不代表自然界不存在。
