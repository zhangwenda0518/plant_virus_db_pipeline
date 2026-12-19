# 39. Virus Descriptions — DPVweb 全文接入

给 `src/tools/virus_explorer` 的病毒档案页提供“Detailed Description / 详细介绍”数据层：

- **DPV 已收录的物种**：展示 DPVweb 原文（全部小节默认展开），左侧 sticky 内容导航，
  顶部直接展示 DPV 图表（双列，可点开全尺寸），附 DPV 编号、作者、日期、参考文献与原文链接。
- **DPV 未收录的物种**：由 `app.py::_synth_description` 在同一位置自动整理
  同结构说明（概述 / 主要病害与症状 / 地理分布 / 宿主 / 传播 / 基因组 /
  检测 / 分类关系 / 文献），同样全部展开并带左侧导航；只使用本库已有字段，
  缺失维度明确写“无记录”。

## 数据来源

| 来源 | 路径 | 说明 |
|:--|:--|:--|
| DPV 全文 | `src/knowledge/rag/databases/dpv_md/*.md` | 363 篇 DPVweb 描述的本地镜像 |
| DPV 图片 | `data/site/dpv_images/` | 2,797 张，经 `/photos/data/dpv_images/` 提供；2,321 条图注中 2,312 条有本地图 |
| 图片原始库 | `src/knowledge/rag/pv_rag/rag-db/dpv_database/images/` | 完整 DPV 图库，构建时用 `exists` 标记是否已镜像 |
| 名称桥接 | `data/site/name_mapping.tsv`、`data/site/species_crosswalk.tsv` | DPV 常用名 → ICTV / NCBI / 缩写 |

## 构建

```bash
python src/knowledge/virus_descriptions/build_dpv_descriptions.py
```

产物：`data/site/dpv_descriptions.json`（约 5.3 MB，363 条，6,000+ 小节）。

解析要点：

- `###` 小节可能在正文中间（源 markdown 丢过换行），按标题词表切分，
  不依赖行首。
- 参考文献可能整段挤在标题同一行，先剥离标题前缀再按编号切分。
- 图片文件名可能自带括号（`Tobacco_mosaic_virus_(type_strain)_d151f01.jpg`），
  正则匹配到扩展名为止，不能被文件名里的右括号截断。
- 别名只桥接“像物种名”的字符串（含空格、长度 ≥ 6），避免 AMV/BCMV
  这类多义缩写把别的病毒的 ICTV 名挂到本条目上。

## 与 Explorer 的衔接

`src/tools/virus_explorer/app.py` 启动时加载 JSON，建立：

- `_DPV_EXACT`：物种名 / 缩写 → 条目（精确优先）
- `_DPV_ALIAS`：异名、ICTV 名、常见名、中文名 → 条目

档案页 `#profile-description` 卡片先查 DPV，未命中再走自动整理。
覆盖情况：库内约 730 个物种名（含毒株）可命中 300 篇 DPV 描述；
其余 5,000+ 物种显示自动整理的版本。

## 版权与引用

DPV 描述版权归 Association of Applied Biologists / 原作者所有。页面按
“研究用途 + 署名 + 原文链接”展示；引用时应使用原文作者、DPV 编号与
`https://www.dpvweb.net/dpv/showdpv/?dpvno=<编号>`。
