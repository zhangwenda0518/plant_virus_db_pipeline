# 症状补收（session-02fffc13）落地审计 — 2026-10-27

审计范围：`21.symptom_harvest/` 第二轮"可核对重建"的磁盘实际状态，只读核验，未修改任何数据/脚本/git。
数据基线：`docs/data/symptom_table.base3818.json`（3,818 行）、`docs/data/unified_gallery.before_pdf_sym.json`（2,975 行）、`docs/data/species_crosswalk.tsv`（5,177 行）、`21.symptom_harvest/batch/all_uncovered.json`（4,688 个待补病毒）。
临时探针脚本在 `_probe/a1…a8*.py`（只读，可复跑）。

---

## 1. 结论摘要

| # | 结论 | 实测数字 | 与 README 自述 |
|---|---|---|---|
| 1 | 4,012 条 DeepSeek snippet 记录**确实已全部撤库** | 当前表 0 条 `deepseek_search`；基线 3,818 行 1 行不缺；quarantine 4,012 行 | 一致（最关键一条成立）|
| 2 | 表行数 | 3,818 → **4,324**（+506） | 一致 |
| 3 | 撤销前的状态 | `before_verified.json` = **7,830 行 / 4,012 条 deepseek** | 一致 |
| 4 | 去重后病毒数 | 899 → **1,405**（raw）/ 897 → 1,403（去空值）| **不一致**：README 写 1,023 → 1,529（两态恒差 +124，口径不同或数字非磁盘推导）|
| 5 | 可核对重建 | **516 病毒 / 749 句**，tier 306/87/90/30/3（C_web_ctx/A_pdf/C_web_page/B_web_high/A_epmc）| 完全一致 |
| 6 | patch 是否全量 apply | 否：`patch.json` 516 行，表内只落 **506 行（98.1%）**，缺 10 | README 未披露 |
| 7 | 照片 | 2,975 → **3,104 行**、693 → **801 病毒**（大小写归一 800）| 行数/病毒数一致（不区分大小写）|
| 8 | 门户 | 页面运行时读 JSON（正确）；`platform_stats.json` 仍 2,975、`dashboard_stats.json` 无症状字段、SEO 文案硬编码 2,975 | 未同步 |
| 9 | 外部抽样 | 5 抽 3 可抓（2×403）：1/3 完全逐字、2/3 仅前半逐字 | — |
| 10 | 缺口 | 4,688 中 **4,172（89.0%）仍无可核对症状**；其中 396/516 已得者也只有页面级上下文证据 | — |

---

## 2. 表状态与撤库核验

### 2.1 表行数 / 病毒数

| 文件 | 行数 | distinct `virus`（原样）| 去空白+去空串 |
|---|---|---|---|
| `docs/data/symptom_table.base3818.json` | 3,818 | 899 | 897（2 行 virus 为空）|
| `docs/data/symptom_table.json`（当前）| **4,324** | **1,405** | 1,403 |

算法：`json.load` 后 `len(rows)`；`len({r["virus"] for r in rows})`。净增 506 行 = 净增 506 个新病毒名（一病毒一行，无重复）。

UPDATE 对账：`4,324 − 3,818 = 506`；`before_verified` 7,830 − 撤库 4,012 = 3,818，+506 verified 行 = 4,324 ✔（三段账互相对平）。

**README 的 1,023 → 1,529 无法从磁盘复现**：两个状态都比实测高 124（1,023−899、1,529−1,405），差值恒定，说明该指标的"病毒"不是 `symptom_table.json` 的 `virus` 字符串去重，而是某种别名展开/物种归并口径（例如经 `name_mapping.tsv` 映射到 crosswalk 物种）。建议下游引用 **899 → 1,405**，或明确标注"别名展开物种数"，否则读者按表无法复算。

### 2.2 来源分布（撤库证据，最关键）

当前表 `source` 计数（`collections.Counter`）：

| source | 行数 |
|---|---|
| DPV | 1,584 |
| EPPO | 1,549 |
| **verified_evidence** | **506** |
| PDF | 355 |
| Book | 183 |
| Open-i | 41 |
| PDF-20/21/22/23/24/25/26/28/29 | 22/12/13/9/6/6/10/24/4（合计 106）|
| **合计** | **4,324** |

- `deepseek_search`：**0 行**（基线 3,818 行的全部 14 种 source 仍在，逐个 source 值比对无新增可疑值，只有 `verified_evidence` 是新增值）。
- 基线行完整性：以 `(virus, source, entry, symptoms, host_latin)` 为多重集比对，**基线 3,818 行 0 行缺失**（`a2_table.py`）。
- 字段级残留扫描：对 `virus/source/symptoms/symptoms_std/parts_std/host_latin/family` 正则扫 `deepseek|snippet|summary|search` → **0 命中**；`caption` 45 条命中均为误报（如 "Research Institute"、"Dwight search"），非 provenance 字段。
- 撤销前状态确证：`docs/data/symptom_table.before_verified.json` = **7,830 行**，其中 `deepseek_search` = **4,012 行**，与 README「3,818 → 7,830、入表 4,012 条」逐字对上。
- 注意：`docs/data/symptom_table.json.bak` 是**更早的中间态**（8,259 行 / 4,441 条 deepseek），已被 finalize 的清洗去重取代，**不能**当作撤库前快照引用（若引用会误判"撤了 4,441、留了 429"）。

### 2.3 quarantine 文件

`21.symptom_harvest/out/verified/quarantine_deepseek.jsonl`：**4,012 行，4,012 个不同病毒，每病毒 1 行**（不是 4,012 句）。
字段：`virus / symptom_text / symptoms_zh / n_sentences / reason`（`reason` = "句子来自搜索摘要（snippet/summary），无法逐字回源核对"）。**无 `source` 字段**（早期"4,012 条"若被理解为 4,012 句则口径错，实为 4,012 个病毒各一条聚合文本）。
结论：**撤库真实发生且彻底**（表内 0 残留、基线 0 缺行、隔离区 4,012 行可对账）。

### 2.4 patch 与 stats 是否已 apply —— 未全量

- `out/verified/patch.json`：**516 行 / 516 病毒**，全部 `source=verified_evidence`，带 `grade / n_sentences / evidence[]`。
- 表内 `source=verified_evidence`：**506 行 / 506 病毒**。
- 精确比对 `(virus, source, entry, symptoms)`：**10 行 patch 未落库**：
  - 名称大小写碰撞（4，表内已有同名行，合并脚本按名去重跳过）：`tomato leaf curl virus`(Book)、`barley yellow dwarf virus`(DPV)、`Bhendi yellow vein mosaic virus`(EPPO×7)、`Tobacco bushy top virus`(Book)；
  - 无中文症状标签（6，症状字段为空被过滤）：`Wheat mosaic virus`、`Soil-borne virus 2`、`Peanut stunt virus satellite RNA`、`Reed chlorotic stripe virus`、`Clitoria yellow mottle virus`、`Watercress white vein virus`。
- 6 个空标签里 `Wheat mosaic virus`、`Soil-borne virus 2`、`Peanut stunt virus satellite RNA` 本身不是有效 ICTV 物种（卫星 RNA / 旧名 / 非命名实体），属 batch 脏行，过滤是对的；但 `out/verified/stats.json`（516）与 `report.md`（516）仍按 patch 口径发布，与表内 506 差 **10（−1.9%）**，属台账不一致。
- `stats.json` 与磁盘一致的部分：`batch_total 4688 / viruses_with_evidence 516 / coverage_pct 11.0 / sentences 749 / median 1 / with_symptom_tags 510`，`by_grade` 五档总数 = 516 ✔。

---

## 3. 可核对重建的落地量

口径 A（README 口径，可复算）：分母 = `21.symptom_harvest/batch/all_uncovered.json` 的 4,688 个"既无照片又无症状"病毒；分子 = `out/verified/verified.jsonl` 中拿到 ≥1 条可核对句子的病毒。
口径 B（全库 5,177）：需经 `name_mapping.tsv` 别名展开，本审计未做，仅给下界（见 §7）。

### 3.1 verified.jsonl 实测

`21.symptom_harvest/out/verified/verified.jsonl`：**516 行 / 516 病毒**（病毒键为 `common` 与 `ictv`，**没有 `virus` 字段**，用 `r["virus"]` 统计会得到 "1 个病毒" 的假结果 —— 下游脚本注意）。

| 指标 | 实测 | README |
|---|---|---|
| 病毒数 | 516 | 516 |
| 句子数（`symptom_sentences` 求和）| **749** | 749 |
| 每病毒句数分布 | 1句 351、2句 119、3句 31、4句 10、5句 3、6句 2 | 中位 1 ✔ |
| 0 句记录 | 0 | — |
| tier（`grade`，一病毒一档）| C_web_ctx **306** / C_web_page **90** / A_pdf **87** / B_web_high **30** / A_epmc **3** = 516 | 完全一致 |

逐 tier 病毒数即上表（README 列的是 306/87/90/30/3，顺序不同但数值全对）。

### 3.2 证据强度（README 未强调的风险）

- 句子里**点名该病毒**的硬证据（B_web_high + A_pdf + A_epmc = 30+87+3 = **120，23.3%**）；
- 靠同页/邻域上下文归属的软证据（C_web_ctx + C_web_page = 306+90 = **396，76.7%**）。
- 即"749 句可逐字回源"成立，但**"这 3/4 的句子在讲这个病毒"仍属推断**，与用户最初质疑的"归属不可信"是同一类问题，只是从"文本不可核"降级为"归属靠上下文"。

---

## 4. 抽样外部核对（n=5）

方法：从 `verified.jsonl` 按站点分层取 5 条（science direct / agris.fao.org / ndrs.org.uk / PLOS / APS），`urllib` 带浏览器 UA 抓 URL，正文去标签+去空白+小写归一后做逐字包含判断；失败记为"未核"。

| 病毒 | tier | 站点 | HTTP | 逐字命中 | 最长连续逐字词串 |
|---|---|---|---|---|---|
| Cotton leaf curl Rajasthan virus | C_web_page | agris.fao.org | 200 | **是** | 全句 |
| Bhendi yellow vein India betasatellite virus | C_web_ctx | ndrs.org.uk | 200 | 否 | 13/24 词 |
| Mulberry vein banding virus | C_web_ctx | journals.plos.org | 200 | 否 | 17/28 词 |
| East African cassava mosaic Cameroon virus | C_web_ctx | sciencedirect.com | **403** | 未核 | — |
| Wheat mosaic virus | C_web_page | apsnet.org | **403** | 未核 | — |

- 可抓 3 条中 **1 条完全逐字**（agris，且页面内也出现病毒名），**2 条仅前半逐字**：PLOS 那条的分叉点在图号 `( Fig 1A-1C )`（页面写作 `Figure 1A–1C`），属归一化噪声；NDRS 那条在第 13 个词后与当前页面不一致（疑页面改版/脚注插入），无法判定为页面原文。
- 403 两条为站点反爬（非数据问题），如实记"未核"。
- 抽样结论：证据链"URL + 原句"结构成立，但**逐字率在可抓样本里是 1/3**，与 README 宣称的"能逐字回到原文"存在落差；`review.html` 的 60 条人工抽检也没把"部分逐字"单独标出。

---

## 5. 照片

| 文件 | 行数 | distinct virus（原样 / 小写归一）|
|---|---|---|
| `unified_gallery.before_pdf_sym.json`（基线）| 2,975 | 693 / 693 |
| `unified_gallery.before_oa.json` | 3,059 | 759 |
| `unified_gallery.json`（当前）| **3,104** | **801 / 800** |

增量拆分（按 `source` 统计，与 README 完全对上）：`pdf_sym` **84 行 / 66 病毒**、`oa_photo` **45 行 / 41 病毒**；`693 + 66 + 41 = 800` ✔。
与基线比：行数 +129（+4.3%），病毒数 +107（+15.4%）。

照片覆盖率口径两说：
- 以图库自身病毒名去重：**801 / 5,177 = 15.5%**（上限口径，图库名含拉丁名/同义名）；
- 以 crosswalk `ictv_name`+`ncbi_names` 精确名连接：**450 / 5,177 = 8.7%**（下限口径，表内多为俗名，连接不全）。
真实值落在 8.7%–15.5%，README 未给比值，建议对外统一注明"图库 distinct 病毒 801，占物种库约 15%"并标注名连接口径。

---

## 6. 门户统计一致性

| 载体 | 症状/照片数字 | 是否等于实测 | 证据 |
|---|---|---|---|
| `docs/photos.html` 运行时 | `fetch('data/unified_gallery.json?v=10')` → `rows.length + ' photos'`；`fetch('data/symptom_table.json?v=8')` → `rows.length + ' rows'` | **是**（3,104 / 4,324，动态）| `docs/photos.html:337-338, 294, 409` |
| `docs/photos.html` 静态 SEO/JSON-LD | "**2,975** DOI-linked photos"（4 处：meta description、og、twitter、JSON-LD）| **否**，差 −129 | `docs/photos.html:62,66,70,80` |
| `docs/index.html` 首页卡片 | 文案 "2,975 c…"；KPI chip 用 `data-ps="symptom_photos"` 读 platform_stats | **否**，差 −129 | `docs/index.html:149,215,227` |
| `docs/data/platform_stats.json` | `symptom_photos: 2975`，`generated: 2026-10-26T03:52:53Z` | **否**：生成于补收（12:45）之前 9 小时，整体过期 | 文件本体 |
| `docs/data/site_stats.json` | `symptom_photos: 2975`，`generated: 2026-10-26 03:52` | **否**，同上 | 文件本体 |
| `docs/data/dashboard_stats.json` | 全文无 `symptom`/`photo`/gallery 键（只有序列/物种/宿主/家族统计）| **缺字段**（不是错值，是没接）| 生成于 2026-10-26T21:37:39 |

另外 `species_crosswalk.tsv` 的 `in_symptom_db`/`in_photo_db` 仍是 **350 / 371**（= 补收前的旧值），未随本轮重建刷新；任何用该 flag 计算覆盖率的报表都会低估（实测表内病毒 1,405、图库 801）。

---

## 7. 残留缺口与 top 优先补收名单

口径：分母取 `21.symptom_harvest/batch/all_uncovered.json` 的 4,688（这是"既无照片又无症状"的清洗后病毒集，含 `score`=crosswalk `ref_records`、`rank`）；分子为 `verified.jsonl` 的 516（按 `common`/`ictv` 小写归一匹配 batch 的 `common`）。

- 已得可核对症状：**516 / 4,688 = 11.0%**
- 仍缺：**4,172（89.0%）**，其中 README 记录"两轮 0 句"245 个。
- 全库视角（5,177）：crosswalk 名连接下 751 个物种能对上表内某行（14.5%），因表内是俗名、crosswalk 是 ICTV 双名，此数为**下界**；真实覆盖率介于 751（14.5%）与 1,405（27.1%）之间。

按 `ref_records`（= batch `score`）降序 top 15（完整 top 50 见附录 `_probe/gap_top50.json`）：

| # | 俗名 | ICTV | ref_records |
|---|---|---|---|
| 1 | wheat yellow mosaic virus | Bymovirus triticitessellati | **916** |
| 2 | tomato mottle leaf curl virus | Begomovirus solanumvariatuminvolutionis | 103 |
| 3 | Potato yellowing virus | Potato yellowing virus | 101 |
| 4 | rice stripe necrosis virus | Benyvirus oryzae | 74 |
| 5 | Hippeastrum chlorotic ringspot virus | Orthotospovirus hippeflavi | 67 |
| 6 | Cassava torrado-like virus 2 | Cassava torrado-like virus 2 | 57 |
| 7 | Bhendi yellow vein India virus | Bhendi yellow vein India virus | 51 |
| 8 | Dioscorea bacilliform virus Gn44Dr | Dioscorea bacilliform virus | 51 |
| 9 | Medicago sativa deltapartitivirus 1 | Medicago sativa deltapartitivirus 1 | 37 |
| 10 | Corchorus golden mosaic virus | Begomovirus corchori | 30 |

top50 的 `ref_records` 合计 **2,035**，占 4,688 个病毒 `ref_records` 总量（10,144）的 **20.1%**，即"补完 top50 可拿到文献证据的五分之一"，性价比最高的靶区；第 50 名门槛已降到 8 条记录。
特别提示：第 1 名 `wheat yellow mosaic virus`（916 条记录）一株占全库 9.0%，是重灾区且属高值作物，应单独立项；`Severe fever with thrombocytopenia syndrome virus`（rank 12，27 条）是**蜱传人兽共患病毒误入植物病毒库**，batch 层应先剔除这类脏行，否则补收会再次产出"页面提到但物种不对"的记录。

---

## 8. 建议（按性价比排序）

1. **修 patch 台账**：`patch.json` 516 行只落 506 行（4 行同名去重 + 6 行无中文症状标签），应给掉队的 10 行加 `skip_reason`，并把 `out/verified/stats.json`/`report.md` 的"516 病毒"改述为"516 有证据 / 506 入库"，表行数写成"3,818 → 4,324（+506）"。否则报表数字与表永远差 10。
2. **刷新门户 stale 数字（一键脚本级）**：重跑 `platform_stats`/`site_stats` 生成器（当前值停在 10-26 03:52）；把 `photos.html`/`index.html` 里 5 处硬编码 "2,975" 换成 3,104 或改为运行时注入；`dashboard_stats.json` 增加 `symptom_rows` / `symptom_viruses` / `photo_rows` / `photo_viruses` 四个字段，避免以后靠文案对齐。
3. **刷新 crosswalk 的 `in_symptom_db` / `in_photo_db`**（现 350 / 371，实际 1,405 / 801 量级），否则所有基于该 flag 的缺口统计、首页 KPI、下游优先级都会系统性低估。
4. **证据分级提到门面**：对外把"749 句可逐字回源"改述为"120 条句内点名（B/A 级）+ 396 条同页上下文（C 级）"；库内给 C 级加 `needs_review` 标记，并在 UI 上用不同颜色区分，避免用户再次按"症状不可信"整体推翻。
5. **抽样逐字率复核**：对 516 条全量做一次 HEAD+抓取（约 500 次，可 8 并发半小时），把"完全逐字 / 部分逐字 / 打不开"三态写进 `verified.jsonl`，作为对外可核验率的真实分子。当前 n=3 的可抓样本只有 1/3 完全逐字，这个数字比 11.0% 覆盖率更影响可信度。
6. **补收排序改为 score 优先 + 脏行剔除**：先把 4,172 按 `score` 降序跑 top 200（覆盖 20% 文献证据），同时在 batch 生成阶段剔除 `Soil-borne virus*`、`*satellite RNA`、`Severe fever with thrombocytopenia syndrome virus` 等非植物病毒实体。

---

## 附录

- 关键证据文件：`docs/data/symptom_table.json`、`docs/data/symptom_table.base3818.json`、`docs/data/symptom_table.before_verified.json`（7,830/4,012）、`21.symptom_harvest/out/verified/{verified.jsonl, patch.json, stats.json, quarantine_deepseek.jsonl, report.md}`、`21.symptom_harvest/batch/all_uncovered.json`、`docs/data/unified_gallery.json`、`docs/data/{platform_stats,site_stats,dashboard_stats}.json`、`docs/photos.html`、`docs/index.html`、`docs/data/species_crosswalk.tsv`。
- top 50 缺口名单（`ictv_name/ref_records/ref_complete/in_photo_db`）：`_probe/gap_top50.json`。
- 探针脚本（只读）：`_probe/a1_struct.py`（JSON 结构）、`a2_table.py`（表/来源/patch）、`a3_verified.py`（隔离区/verified/patch 缺口）、`a4_before_cw.py`（撤销前快照/crosswalk）、`a5_gallery.py`（图库）、`a6_sample.py`（外部抽样）、`a7_gap.py`/`a8_gap2.py`（缺口名单/复核）。
