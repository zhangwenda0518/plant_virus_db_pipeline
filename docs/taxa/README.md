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

**主干 = ICTV MSL41 植物病毒分类**（`docs/phylo/data/plant_taxa.tsv`）：

- **42 科 / 200 属 / 2,637 种**；页面默认只显示这一层
- 本地快照另有 43 个科条目和 12 个属不在 MSL41 主干内，放在“本地扩展”筛选项下：
  - 科：85 个条目 = 42 MSL41 + 22 个非 MSL41 正式科 + 20 个 `unclassified X` provisional 组 + 1 个 `Unassigned`（552 个未归科物种）
  - 属：212 个 = 200 MSL41 + 12 个本地独有属（其中 `Betagymnorhavirus` 只在 MSL41 名单里，本地 0 条记录）
- 本地快照物种总数与 `20.coverage_audit/out/coverage_matrix.tsv` 一致：5,098
- ICTV：**62/85** 个条目有可解析章节（正式科 62/64；Ambiguiviridae、Ourmiaviridae 上游无 chapter）；属级约 **116/212**（在线 genus 页 + 本地 ICTV 语料 `6.knowledge_rag/databases/ictv_md` 回退）
- ViralZone：**39 个科条目 / 124 个属条目**（含 provisional 继承）
- 属级 ICTV 页面缺失时，页面标注 **family fallback**，内容仍以科级报告 + ViralZone + 本地统计呈现

## 站点接入

- 导航：Data Resources → **Families & Genera**（`/taxa/`）
- 深链：`/taxa/#family/Geminiviridae`、`/taxa/#genus/Begomovirus`；也支持 `?taxon=Geminiviridae`
- Reference 分类树：科/属行尾的 `↗` 直接打开对应知识页
- 实体卡片：物种卡片新增“科知识页 / 属知识页”按钮
- 物种表：每行链接到 `/virus360/?q=<name>`，可继续看 12 维物种聚合

## 注意

- ICTV 文本是**结构化摘录**，不是逐字全文；完整内容请点页面中的 “ICTV 原文”。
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
