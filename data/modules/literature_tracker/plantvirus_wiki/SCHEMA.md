# PlantVirusWiki Schema（LLM 维护约定 v0.1）

本文件是 wiki 的"宪法"：任何 LLM 会话（人或 Agent）在 ingest/query/lint 前必读。
设计模式来自 nashsu/llm_wiki（Karpathy llm-wiki.md 模式的领域实例化）。

## 三层架构

1. **raw sources（不可变）**：管线产物，LLM 只读不写
   - `ref_lit_batch/out2/ref_virus_literature.tsv`（病毒×论文，含摘要）
   - `ref_lit_batch/out2/ref_virus_lit_summary.tsv`（每病毒计数）
   - `litmin` 句级抽取（33,325 篇）
   - `docs/data/species_aliases.tsv`、`virus_names_zh.tsv`（名称规范）
   - PVDB 靶标层、host_classify 宿主文献
2. **wiki（LLM 全权维护）**：本目录 `wiki/`
3. **schema（本文件）**：人机共治，随用随改

## 目录约定

| 目录 | 页面类型 | frontmatter type | 内容 |
|---|---|---|---|
| `wiki/viruses/` | 病毒物种页 | `virus` | 一个 NCBI/ICTV 物种一页 |
| `wiki/hosts/` | 宿主页 | `host` | 一个宿主物种一页（拉丁名做 slug） |
| `wiki/concepts/` | 概念页 | `concept` | 传播方式、基因组型、检测技术、病理机制等 |
| `wiki/sources/` | 文献摘要页 | `source` | 重点论文单独成页（非全部，仅高被引/综述/争议文献） |
| `wiki/index.md` | 索引 | - | LLM 每次 ingest 后更新；查询时先读这里 |
| `wiki/log.md` | 日志 | - | 追加式：`## [YYYY-MM-DD] ingest \| 对象` |
| `wiki/purpose.md` | 目标 | - | wiki 的定位说明 |

**命名**：病毒页 slug 用物种名 kebab-case（`Tobacco mosaic virus` → `Tobacco-mosaic-virus.md`）；
宿主页用拉丁名（`Nicotiana-tabacum.md`）；中文常用名写进 frontmatter `zh_name`，不进文件名。

## Frontmatter 规范（解析器严格，逐条遵守）

```yaml
---
type: virus | host | concept | source
title: Tobacco mosaic virus        # 含冒号须加引号
zh_name: 烟草花叶病毒
created: 2026-11-05
updated: 2026-11-05
tags: [tobamovirus, ssRNA, type-species]
taxid: 12242                       # virus 页必填；host 页填 NCBITaxon
ictv_species: Tobamovirus tabaci   # 2023+ ICTV 学名（与 NCBI 名可不同）
family: Virgaviridae
genus: Tobamovirus
related: [Tobamovirus-tabaci, cross-protection]   # 裸 slug 数组，无 [[]]/.md/wiki/
sources: [32445865, 35730962]      # 支撑本页的 PMID 列表（virus 页可为空数组+正文引用）
n_papers: 7129                     # 从 ref_virus_lit_summary.tsv 同步
n_papers_with_abstract: 4477
---
```

规则：
- 首行必须恰为 `---`；不用代码围栏包 frontmatter
- `[[wikilink]]` 只出现在正文；frontmatter 一律裸 slug
- 每条声明在正文用 `[PMID xxxxx]` 内联引用；页尾不设参考文献长表（看 sources 字段与 tsv）
- 数字字段与 `ref_virus_lit_summary.tsv` 同步时标注数据日期

## 病毒页（type: virus）正文模板

```markdown
# <物种名>（<中文名>）

**一句话**：<家族/属、基因组型、宿主范围、经济重要性>。

## 分类
NCBI/ICTV 名称差异、分类变动史（[PMID ...]）。

## 宿主与症状
- 宿主列表（链接到 hosts/ 页）
- 症状描述，宿主×症状对应，**文献冲突时并列记载并各自给 PMID**（禁止仲裁取一）

## 流行与传播
介体、地理分布、发生记录。

## 检测与防治
检测方法、抗病基因/交叉保护等（链接 concepts/）。

## 文献概览
n_papers / 带摘要数 / 年代分布（数据日期），高被引与综述指向 sources/ 页。

## 开放问题
LLM ingest 时发现的矛盾、缺口、值得检索的新问题。
```

## Ingest 工作流（两步链式，抄自 llm_wiki）

**Step 1 分析**（对每个新文献/数据批次，不写 wiki）：
1. Key Entities：病毒/宿主/介体/技术 + 是否已在 wiki（对照 index 查重）
2. 声明归属：**每条宿主/症状/防治声明标注其主体病毒，禁止跨病毒串写**
3. Connections：与既有页面加强/冲突/扩展？
4. Contradictions：宿主范围/症状/分类的文献冲突并列记载（不仲裁）
5. Recommendations：建议建/更新哪些页

**Step 2 生成**：按模板产 FILE 块；更新 `index.md`；追加 `log.md`；
frontmatter `sources` 填 PMID；每次只处理一个来源，可批量但逐源提交。

## Query 与 Lint

- **Query**：先读 `index.md` 定位 → 读页 → 带引用回答；有价值的回答回填成
  `concepts/` 或 `comparisons/` 页
- **Lint**（周期健康检查）：孤页、断链、与 litmin 台账冲突的记载、
  tsv 计数与页内数字漂移、值得补检索的缺口

## 数据流水线对接

| wiki 内容 | 数据来源 | 更新方式 |
|---|---|---|
| `n_papers` 等计数 | `ref_lit_batch/out2/ref_virus_lit_summary.tsv` | 月度管线跑完手动/脚本同步 |
| 文献列表 | `ref_lit_batch/out2/ref_virus_literature.tsv` | 同上 |
| 宿主证据 | `1.Prepare.../data/host_literature*.json` | 同上 |
| 名称规范 | `docs/data/species_aliases.tsv` | 跟随 docs 更新 |
| 句级事实 | litmin 抽取表 | 审计轮后同步 |
