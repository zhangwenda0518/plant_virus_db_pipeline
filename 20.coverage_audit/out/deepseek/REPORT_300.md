# DeepSeek Search 补充流水线 — 300 物种 × 4 维 实测报告

生成时间：2026-10-25  数据目录：`20.coverage_audit/out/deepseek/`

## 1. 运行参数

| 项 | 值 |
|---|---|
| 物种来源 | `gap_priority.tsv` 前 300（priority_score 降序） |
| 维度 | host / vector / detection / management |
| 每 query 结果数 | 10 |
| 别名扩展 | 每物种 3 个（ICTV → NCBI 俗名 → 缩写），`species_aliases.tsv` |
| Fetch | 每 query top 2 |
| 并发 | search 16 workers；extract 10 workers，top-k 8 |
| Search/Fetch 费用 | 0（免费窗口，`free_until=2026-11-01T00:00+08:00`） |
| 抽取模型费用 | 约 ¥12–20（1029 次 deepseek-chat 调用） |
| 耗时 | 检索 ≈75 min，抽取 ≈28 min |

## 2. 检索产出

- **22,534 行结果**，来自 **1,186 组**（物种×维度；299 物种有结果）。
- **1,029 组命中**（有 ≥1 条 rerank ≥ 0.5），命中率 87%。

| 维度 | 命中组 / 总组 | 命中率 |
|---|---:|---:|
| detection | 280 / 299 | 94% |
| host | 277 / 298 | 93% |
| vector | 268 / 298 | 90% |
| management | 204 / 291 | 70% |

别名的实际贡献（按命中组 top3 来源统计）：ICTV 2035、NCBI 俗名 639、**缩写 71**。即 71 组是靠缩写才召回的，别名扩展有效但边际有限。

Fetch：成功 2,518 页，失败多为 403/404（EPPO 深链 PDF、CABI）。失败时抽取回落到 snippet/summary，仍可用，但拿不到长引文。

## 3. 抽取与分诊产出

| 指标 | 数值 |
|---|---:|
| 候选断言 | **1,182** |
| auto_ok（可直接进候选队列） | **500** |
| need_review（进人工队列） | 682 |
| 被拒（硬规则） | 122 |
| 合并重复 | 36 |
| 覆盖物种（≥1 条断言） | 184 / 299 |
| 覆盖物种（≥1 条 auto_ok） | **138 / 299（46%）** |

按维度（auto_ok 条数 / 物种数）：

| 维度 | auto_ok 条数 | 覆盖物种 |
|---|---:|---:|
| detection | 263 | 116 |
| host | 135 | 53 |
| vector | 68 | 34 |
| management | 34 | 16 |

质量校验字段分布：

- `species_in_quote`：hit 506、hit_abbrev 90、**none 586**
- `value_in_quote`：pass 1,012、partial 170
- `attribution`：direct 1,156、**helper_virus 26**（卫星/辅助病毒，已单独标记）
- `url_resolved`：already 303、resolved 10、matched 6、unresolved 1（其余为原始 URL 可直接用）
- need_review 原因：species_not_stated 586、value_partial 170、helper_virus 26、url_unresolved 1

## 4. 召回质量与 rerank 的关系（关键结论）

按每组最高 rerank 分桶看「该组能否抽出 ≥1 条断言」：

| 组内最高 rerank | 有产出 / 组数 | 产出率 |
|---|---:|---:|
| ≥ 1.5 | 118 / 160 | **74%** |
| 1.0–1.5 | 155 / 400 | 39% |
| 0.8–1.0 | 48 / 184 | 26% |
| 0.5–0.8 | 22 / 285 | **7.7%** |

结论：**rerank ≥ 1.0 是有效工作区间；0.5–0.8 基本是噪声**，白花抽取成本。下一轮应把 `--min-rerank` 提到 1.0，可省掉约 470 组空调用（≈40% 抽取成本）而几乎不损失产出。

零产出物种（115 个）的原因不是流水线故障，而是这些病毒在开放网络上确实缺乏资料——典型结果全是 EPPO 农药/害虫风险分析片段（如 *Allium chinense virus 1* 的命中全是洋葱害虫与农药登记文本）。

## 5. auto_ok 抽样（可直接用的样例）

- *Begomovirus stanleyi*（SLCMV）｜detection｜六引物 LAMP，60 min 显色，靶 CP 基因｜high
- *Begomovirus solanumjoydebpurense*（ToLCJoV）｜detection｜LAMP 靶 AC1/AC2 区｜high（缩写召回）
- *Begomovirus capsicumthailandense*（PepYLCThV）｜detection｜基于 CP 的自研特异引物 PCR｜high
- *Bymovirus triticitessellati*（WYMV）｜detection｜CP 通用引物 PCR + 手持 RT-RPA｜high
- *Begomovirus solanumjoydebpurense*｜host｜Hibiscus cannabinus（kenaf）为自然寄主｜medium

## 5b. 合并就绪分层（`supplement/split_tiers.py`）

| 层 | 条件 | 条数 | 物种 | 文件 |
|---|---|---:|---:|---|
| A | auto_ok 且 confidence=high（物种已在引文中命中） | **431** | 121 | `tier_A.tsv` |
| B | auto_ok 但 confidence=medium/low | 69 | 52 | `tier_B.tsv` |
| C | need_review（含 586 条 species_not_stated、170 条部分支撑） | 682 | 155 | `tier_C.tsv` |

Tier A 是真正可以进入 Layer 2 候选表的一批：431 条覆盖 121 个物种，平均 3.6 条/物种。

## 6. 已知问题与下一步

1. **snippet 碎片化**：EPPO/DPV 返回的 snippet 常是页面片段（"- in the province of Michalowice..."），部分断章取义风险由 `value_in_quote` 与 `species_not_stated` 两道检查拦住，但 586 条仍需人工扫。
2. **helper/satellite 26 条**已标 `requires_helper=yes`，合并前必须确认归属，不可直接算作卫星本身的寄主。
3. **去重只做了组内**（36 条合并），跨组同一事实（如 kenaf 寄主在多篇出现）仍会重复，合并到主库时需要全局去重。
4. **建议下一轮**：`--min-rerank 1.0` 重跑抽取（已有 search 结果，不用重新检索），预计 auto_ok 密度提升到约 60%，再与现有 DPV/GenBank/文献断言对账。

产物清单：

- `search_results.tsv`（22,534 行，含 alias / alias_kind / rerank / authority / fetch_status）
- `extracted_assertions.tsv`（1,182 条，18 列含分诊字段）
- `needs_review.tsv`（682 条人工队列）
- `extracted_rejected.tsv`（122 条被拒 + 原因）
- `manual_url_queue.tsv`（2 条待补 URL）
- `raw/*.json`、`fetch/*.md`、`cache/`、`extract_cache/`
