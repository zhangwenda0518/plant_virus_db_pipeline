# siRNA × virus layer (attached section)

`data/site/mirna_target_index.json` 的 `sirna_virus` 块 —— 把
`src/knowledge/sirna_antiviral/` 的三层关联（文献边 + PVsiRNAdb 序列层 + sRNA 通路边）
挂到 miRNA 索引里，供 `src/web/site/mirna/index.html` 第 4 个 tab 使用。

生成脚本：`src/tools/mirna_targets/build_mirna_targets.py` 的 `attach_sirna_virus()`
（读 `src/knowledge/sirna_antiviral/out/sirna_virus_index.json`，纯本地、仅标准库、原子写）。

## 为什么挂在 miRNA 页而不是新开页面

siRNA 与 miRNA 共用 sRNA 通路（DCL/AGO/RDR），用户问的也常是同一个病毒；
新开站点会造成两套病毒名、两套计数。因此**只加一个 tab**，并明确标注二者不是一回事：

| | 本层 | miRNA 层 |
|---|---|---|
| 分子 | 病毒衍生 / 外源供给的 siRNA | 寄主编码的 miRNA |
| 证据 | 文献句子（拟南芥式实验 + 测序） | 计算预测（PAmiRDB v7） |
| 判定 | 有没有做沉默/抗性实验 | 有没有种子配对 |

页面 intro 与 API `meta.not` 都写了这一点，避免把 sRNA 层误当成靶标预测。

## 数据结构

```json
{"schema": "pvdb.sirna_virus/1",
 "generated": "...",
 "ladder": [{"level": "L0", "code": "...", "n": 2696}, ...],
 "stats": {"core_edges": 464, "vsirna_records": 322214, ...},
 "axes":  [{"axis": "VSR_counter_defence", "label_zh": "VSR 反防御", "n": 270}, ...],
 "tiers": [{"tier": "experimental_intervention", "n": 88}, ...],
 "caveats": ["...", "..."],
 "viruses": [{"virus_species": "Cucumovirus CMV", "virus_common": "cucumber mosaic virus",
              "n_edges": 165, "usable_edges": 58, "n_papers": 165,
              "tiers": {...}, "axes": {...}, "hosts": [...], "n_hosts": 25,
              "vsirna_records": 47, "vsirna_pmids": 1,
              "pathway_genes": ["AGO1", ...], "top_quote": {...}}]}
```

- 每条 `viruses[]` 是一个 ICTV 物种，`virus_species` 为唯一键（页面的 hash 深链用它）。
- `usable_*` = 可引用边（句子级 + 高置信 + 非 mention）；未加前缀的 `n_edges` 是全部召回边。
- `vsirna_records` 是该病毒的 read 级记录数；`stats.vsirna_records`（322,214）是
  PVsiRNAdb 原始行数，`stats.vsirna_assignments`（322,536）是拆复合标签后的物种赋值数，
  两者不等属正常。

## 复现顺序

```bash
cd src/knowledge/sirna_antiviral && python build_web_dataset.py
cd ../src/tools/mirna_targets && python build_mirna_targets.py
```

`data/site/mirna_target_index.json` 与 `src/tools/mirna_targets/data/mirna_target_index.json`
逐字节一致；本模块只做搬运与挂载，不改写 37 的任何数值。
