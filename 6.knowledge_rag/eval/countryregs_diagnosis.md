# CountryRegs 证据完整度诊断（workstream D）

日期：2026-11-23　｜　基线配置：`cap2_k9_e0_l0`（当前生产：`cap3_k12_e1_l1`）
数据：`eval/evidence_sweep_594.jsonl`、`eval/gold_spans_594.jsonl`、`eval/eval_dataset_v1_clean.jsonl`、
`databases/country_regs_md/`（358 份 md，与 yun280 逐字节一致，md5 全等）、
`/tmp/kb_sag2.sqlite` 的 `passages` 表全量导出（130 454 段，其中 CountryRegs 4 260 段）。

## 0. 结论

1. **不是解析丢文本**（A 类 = 0）。112 个缺失跨度里，**101 个（90.2%）在 KB 段落里存在**，
   其中 **92 个就在该题 anchor 文档自己的段落里**。`_split_passages_with_sections` 没有丢表格。
2. **60% 主要是指标口径问题**。缺失跨度里 **75/112（67%）是标识符**（文号 `216`、国家码 `ALB`/`SPS`、
   电话/地址数字、命名人年份 `1843`），其中 **55/75 逐字出现在 anchor 文档标题里**——
   它们来自金标答案对自己文号的引用，不是"需要检索的证据"。其余 37 个内容跨度里还有 **11 个是
   答案模板片段/正则伪影**（源文档根本没有，如 `Examine and detain`、`15 h`）。
   按内容跨度计 CountryRegs 满覆盖 **86.3%（126/146）**；把 11 个伪影也修掉是 **90.4%（132/146）**。
3. **真正的检索缺口只有 26 个内容跨度 / 14 道题**。它们落在"表格行被压成无标题长段"的段落上：
   段落里只有物种名/数值，几乎不含任何查询词（排名分布见 §3.3）；而 CountryRegs 被
   `hybrid.py` 的结构化通道 **按设计排除**（`STRUCT_SOURCES = {"DPV", "ICTV"}`，`hybrid.py:149`），
   所以 cap/top-k/expand 调整对它们几乎无效（cap3 只多恢复 5/112 个跨度，+0.7pp）。
4. 已交付的安全修复：`eval/score_evidence_by_span_kind.py`（离线、只读、不动生产），
   把"全跨度覆盖"和"内容跨度覆盖"分开报告；实测 CountryRegs 60.3% → **86.3%**（内容口径）。

## 1. 基线复现

`python eval/score_evidence.py --sweep eval/evidence_sweep_594.jsonl --spans eval/gold_spans_594.jsonl`

| cfg | 源 | 可评分题 | mean_cov | full |
|---|---|---|---|---|
| cap2_k9_e0_l0 | CountryRegs | 146 | 0.81 | **0.603** |
| cap3_k12_e1_l1 | CountryRegs | 146 | 0.82 | **0.610** |
| cap2_k9_e0_l0 | DPV | 105 | 0.77 | 0.638 |
| cap3_k12_e1_l1 | DPV | 105 | 0.90 | 0.810 |
| cap2_k9_e0_l0 | ICTV | 110 | 0.83 | 0.727 |
| cap3_k12_e1_l1 | ICTV | 110 | 0.96 | 0.918 |
| cap2_k9_e0_l0 | Papers | 109 | 0.91 | 0.798 |
| cap3_k12_e1_l1 | Papers | 109 | 0.91 | 0.798 |

183 道 CountryRegs 题里 146 道能抽出跨度（另 37 道抽不出跨度，本口径不计）。
基线缺失：**58 道题、112 个跨度**。cap3 只恢复了其中 **5 个**。

## 2. 缺失跨度分类

判定口径（逐级放宽，见 §2.2）：
- **A PARSE-LOSS**：raw 文档里有，但 4 260 个 KB 段落里没有；
- **B RETRIEVAL-MISS**：KB 段落里有，但不在该题 top-9；
  - `B-anchor`：就在该题 anchor 文档自己的段落里；
  - `B-other`：只在别的文档里（同名异写/泛化 token/别的国家文件）。
- **C NOT-IN-KB**：KB 和 raw 文档都没有（全是答案模板片段、停用词或正则伪影）。

| 类别 | 跨度数 | 占 112 | 涉及问题 | 说明 |
|---|---|---|---|---|
| A PARSE-LOSS | **0** | 0% | 0 | 唯一候选 `nor` 是停用词伪影，已归 C |
| B-anchor | **92** | 82.1% | 50 | 91 例 token 连续命中 + 1 例 PDF 字间距（`C ucumis sativus`） |
| B-other | **9** | 8.0% | 8 | CountryRegs 7、ICTV 2；多为缩写/异名（`IPPC`、`Xanthomonas malvacearum`） |
| C NOT-IN-KB | **11** | 9.8% | 10 | 8 个答案模板片段、1 个停用词、2 个抽取器伪影（`15 h`、`where the box for`） |
| **B 合计** | **101** | **90.2%** | **54 / 58** | |

问题级：58 道不完整题里，50 道含 B-anchor，8 道含 B-other，10 道含 C；
**38 道只缺标识符，14 道有真实内容缺口，4 道只缺答案模板伪影，2 道是标识符+伪影**。

### 2.1 例证

- **伊朗 A2 名录（`6PHHCi2-5iLo`）**：anchor 段落 `rowid=128552` 以
  `Danthonia calycina Rehb / Diodia teres Walt / …` 开头，中段才是
  `A2: list of Internal Plant Quarantine Pests I.R.Iran / Insects & other arthropods: / Saissetia oleae (Olivier, 1791)`。
  该段 BM25 排名 **7/130454**、文档内排名 2，文档本身也在 top-9（以头部段出现），
  但最终 9 条里没有它 → 5 个跨度（含 2 个物种名）全丢。
- **哥斯达黎加 CRI/210（`3HI99nZodi_Y`）**：anchor 文档 `G/SPS/N/CRI/210` 已在 top-9（输出 rank 2），
  但寄主清单段 BM25 排名 39，未入 top-9 → `Cucurbita pepo / Citrullus lanatus / Cucumis melo /
  Cucurbita maxima / Cucurbita moschata` 5 个物种名丢失；`Cucumis sativus` 在 raw 文本里写作
  `C ucumis sativus`（PDF 字间距），是唯一一个"格式级"丢失。
- **卢森堡记录总数（`IjGYrnH2_obf`）**：`Total: 593 records`，BM25 排名 741，文档在 top-9，段落不在。
- **标识符类**：`ALB/216` 题的 `216`、`SPS`、`ALB` 全部逐字出现在 anchor 文档**标题**里
  （`Albania  G SPS N ALB 216`），金标答案写"the regulation (G/SPS/N/ALB/216)"，
  跨度抽取把引用变成了"事实"。75 个标识符跨度里 55 个属于这种情况。
- **C 类**：`is checked, and the standard is identified as`、`Examine and detain`、
  `2. **Laboratory analysis option:**`、`Bacteriosis of grapes (Pierce's disease`、`nor`、`15 h`
  ——答案是描述表单/勾选项时的措辞或抽取器伪影，源文档里根本没有。
  其中 `15 h` 是 `build_gold_spans.py` 的 `RE_QTY` 缺尾词边界，把 `regulation 15 have`
  切成了"数量 15 h"（建议加 `\b`）。
- **B-other**：`IPPC` 只出现在无关国家文件里；anchor 文档写的是全称
  "International Plant Protection Convention"，缩写形态与源文不一致。

### 2.2 严格 vs 宽松匹配（112 个跨度）

| 匹配层级 | KB 任意段落 | anchor 文档自身 |
|---|---|---|
| 原始子串（区分大小写） | 98（87.5%） | 88（78.6%） |
| NFKC + 小写 + 空白压缩 + 管道符→空格 | 99（88.4%） | 90（80.4%） |
| 去掉全部空白（抓 PDF 字间距） | 99（88.4%） | 91（81.2%） |
| 检索器 token 连续（`[a-z0-9]{2,}`−停用词） | **103（92.0%）** | **94（83.9%）** |
| token 子集（即评测口径，anchor 段落内） | — | 94（83.9%） |

结论：**归一化不是解释项**。严格子串就已经命中 98/112；放宽只多 5 个。
表格分隔符在 CountryRegs 里几乎不存在（0 份文档有 markdown 管道表，3 份有 `<table>` 内联 HTML），
所以"表格被 pipe 破坏"的假设不成立。

（上表 103/94 含 2 个"token 连续但 metric token 不连续"的假命中——`15 h`、`where the box for`，
它们已按更严的 metric token 口径归入 C，所以分类表里是 101/92。）

## 3. 根因

### 3.1 解析层：表格没丢，被"去上下文化"

`build_country_regs_corpus.py` 用 `read_text()` 把 PDF/DOCX/HTML 抽成纯文本，
每个单元格变成独立段落（单元格之间是空行）。`_split_passages_with_sections` 再按空行合并到 ~1100 字符，
于是 **一个段落 = 十几行物种名/数值，且不带任何类目标题**。例如伊朗段落的开头是
`Danthonia calycina Rehb …`，读者（和 BM25）都看不出它属于 "A2 / Insects"。
文本在、结构没了——这就是"看起来像解析丢失、其实是检索不到"的原因。

`_split_passages_with_sections` 的 section 机制对 CountryRegs 无效：**358 份文档中 357 份只有一个
section 值（就是文档标题）**，4 260 个段落只对应 364 个不同 section。**没有文内小节可 boost。**

`KB_DOC_MAX_CHARS=60000` 截断只影响 38 份超长文档的尾部（且 md 生成时已截到 60 000），
没有任何缺失跨度落在这段尾部。

### 3.2 检索层：CountryRegs 被结构化通道按设计排除

`hybrid.py:149`：`STRUCT_SOURCES = {"DPV", "ICTV"}`。
`apply_doc_cap`、`_expand_struct_impl`、`_struct_lookup` 全部只对这两个源生效，
注释里明确写了 "a higher cap there … was measured to hurt"。
这正好解释了三源的分化：同一轮 cap3/e1/l1 改动，DPV +17.2pp、ICTV +19.1pp，CountryRegs **+0.7pp**。
CountryRegs 的 `section` 又恒等于文档标题，所以"section-name boost"在本源上**没有作用对象**。

### 3.3 融合层：BM25 强命中被 RRF 压掉（与 3.2 叠加）

重建 BM25（同 tokenizer/公式，对 fused top-9 的 40 题抽样，平均重合 0.48，量级可信）后，
92 个 B-anchor 跨度的目标段落排名：

| 目标段落的 BM25 排名 | 内容跨度（20） | 标识符跨度（72） |
|---|---|---|
| ≤9 | **6** | **13** |
| 10–50 | 5 | 4 |
| 51–200 | 2 | 13 |
| 201–1000 | 5 | 32 |
| >1000 | 1 | 1 |
| 无 BM25 得分（段落不含任何查询词） | 1 | 9 |

- **19 个跨度（6 内容 + 13 标识符）的段落 BM25 排名 ≤9，却不在 fused top-9** → 决定权在融合/截断阶段，不在 BM25。
- 92 个 anchor 跨度中 **80 个（87%）所在文档已经在 top-9 里**（62 标识符 + 18 内容）：
  文档选对了，段落没选对。
- 文档内排名：内容跨度 **16/19** 在文档的前 3 段（第 2 段 ×9、第 3 段 ×7），另有 1 个第 5、2 个第 7，
  被同文档更高分的头部段/首段挤掉；per-doc cap=2 只能容纳两段。
- sweep 的 `info.legs` 显示池子 67 = BM25 50 + dense 25 − 重合 8：单边命中在 RRF 里天然吃亏
  （`0.5/(60+rank)` 低于双边命中的 `0.5/(60+r1)+0.5/(60+r2)`）。CountryRegs 的表格行在 dense 侧的命中率
  本地无法复算，但这正是"BM25 单边强、dense 无名次"的典型场景。

### 3.4 指标层：67% 的缺失跨度是标识符

| 跨度形态 | 数量 | 占比 |
|---|---|---|
| 纯数字（文号、年份、电话/邮编、`593 records` 的 593） | 38 | 33.9% |
| 短大写代码（`SPS`/`ALB`/`NIC`/`IPPC`/`APLPV`…） | 37 | 33.0% |
| 内容（拉丁学名、病害名、短语） | 37 | 33.0% |

- 75 个标识符里 **55 个逐字出现在 anchor 文档标题（= 文号）**：检索到它们只会命中文档头，
  不会命中答案；不检索到也不影响回答。
- 按内容跨度重算：**满覆盖 126/146 = 86.3%**；再把 11 个 C 类伪影修掉是 **132/146 = 90.4%**。
- 58 道不完整题里 **38 道只缺标识符**；**14 道有真实内容缺口**；4 道只缺伪影，2 道是标识符+伪影。

用新增的 `eval/score_evidence_by_span_kind.py` 跑同一份 sweep：

| cfg | 源 | full_all | full_content |
|---|---|---|---|
| cap2_k9_e0_l0 | CountryRegs | 0.603 | **0.863** |
| cap3_k12_e1_l1 | CountryRegs | 0.610 | **0.863** |
| cap2_k9_e0_l0 | Papers | 0.798 | 0.817 |
| cap2_k9_e0_l0 | DPV | 0.638 | 0.705 |
| cap2_k9_e0_l0 | ICTV | 0.727 | 0.782 |
| cap3_k12_e1_l1 | DPV | 0.810 | 0.829 |
| cap3_k12_e1_l1 | ICTV | 0.918 | 0.945 |

**在 cap2 基线口径下，CountryRegs 的内容覆盖（86.3%）高于其余三源**；它的 60% 是标识符口径造成的。
（cap3 下 ICTV 内容覆盖 94.5%、DPV 82.9%，CountryRegs 仍为 86.3%——即 CountryRegs 的增益不来自结构化通道。）

## 4. 修复方案与实测收益

### 4.1 已实现：分离标识符的内容口径（安全、离线）

新文件 **`eval/score_evidence_by_span_kind.py`**（不 import 生产模块、不写文件、不碰 KB/服务）：

```bash
python eval/score_evidence_by_span_kind.py \
  --sweep eval/evidence_sweep_594.jsonl --spans eval/gold_spans_594.jsonl
```

输出 `full_all`（与 `score_evidence.py` 一致）和 `full_content`（忽略纯数字/短代码跨度）。
**实测：CountryRegs 0.603 → 0.863**，其余源同步给出对照，避免用"剔跨度"掩盖真实缺口。

### 4.2 建议（未实现，避免动生产）：CountryRegs 结构化扩展

在真实 cap2 top-9 上做后验模拟（对每条 CountryRegs 命中追加同文档的 1 段，≤1600 字符预算，
与 `_expand_struct_impl` 同预算）：

| 方案 | full | 覆盖到的缺失跨度（/112） | content_full |
|---|---|---|---|
| 基线（不扩展） | 88/146（60.3%） | 0 | 126 |
| 追加**文档顺序下一段**（近似 DPV/ICTV 现用的邻段扩展） | 91/146（+3） | 11 | 129 |
| 追加**同文档 BM25 最高且未入上下文的段** | **95/146（+7，65.1%）** | **23** | 128 |

- 收益主要来自标识符（23 个里 16 个），真实内容只 +2 题；属于"小改善、低风险"。
- 落地方式：在 `hybrid.py` 复制一份 `_expand_struct_impl` 支持 CountryRegs（`KNOWLEDGE_CR_EXPAND`，默认 0），
  或把 `CountryRegs` 加进一个**独立的** `STRUCT_EXPAND_SOURCES`；不要改 `STRUCT_SOURCES`（会连带 cap bonus）。

**不要做的三种"修复"**：

1. **给每个段落前置文档标题/国家名**：BM25-only A/B 里 headline 从 56.2% 涨到 69.9%（+20 题），
   但 `content_full` **一点没变**（仍 126）——涨幅是把标题里的文号/国家码注入了每个段落
   （标识符跨度覆盖 63.6%→79.9%）。只前置国家名时净收益仅 +3 个跨度。这是刷指标，不是修检索。
2. **section-name boost**：CountryRegs 每篇只有一个 section，没有可加成的文内小节（§3.1）。
3. **只调 cap/top_k**：cap3（12 段、cap 3）只多恢复 5/112（+0.7pp），DPV/ICTV 则 +17/+19pp——
   容量不是瓶颈，通道归属才是。

### 4.3 评测修复（建议交给 workstream C）

按收益排序：

1. **丢弃"文档标题里就有的标识符"跨度**（55 个）：文号/国家码不是证据。
2. **丢弃只作文号/电话/地址组成部分的纯数字跨度**（如 `216`、`112`、`884`）；语义数量（`Total: 593 records`）保留。
3. **丢弃答案模板片段**（约 8 个）与切片伪影（`nor`、`15 h`、`where the box for`）：
   `is checked, …`、`Examine and detain`、`2. **Laboratory analysis option:**`、
   `Bacteriosis of grapes (Pierce's disease` —— 要求跨度必须在源文档中出现过才保留。
4. **修 `build_gold_spans.py` 的 `RE_QTY`**：单位后面缺 `\b`，把 `regulation 15 have` 抽成 `15 h`。
5. 保留真实内容跨度（26 个：20 个 anchor 内 + 6 个别文档/异名）。

预期：112 → **26 个真实缺失（覆盖 14 道题）**；CountryRegs headline 变成 **132/146 = 90.4%**，
若同时上 4.2 是 **134/146 = 91.8%**，与其他源可比，不再需要为这个数字做检索侧的冒险改动。

## 5. 复现与限制

复现要点（分析脚本在临时工作目录，未提交；逻辑即本文口径）：

1. 缺失跨度：`evidence_sweep_594.jsonl` 的 `cap2_k9_e0_l0` 行，按 `score_evidence.py` 的 tokenizer
   （`[^a-z0-9]+` 切分）判定"任一 frag 含全部 token"；
2. KB 侧：`/tmp/kb_sag2.sqlite` 的 `passages` 全量导出（130 454 段），分别做原始子串 / 归一 / 去空白 / token 连续 / token 子集匹配；
3. raw 侧：`databases/country_regs_md/*.md`（与 yun280 的 358 份文件 md5 全等）；
4. anchor 文档：`eval_dataset_v1_clean.jsonl` 的 `anchors[].title`（CountryRegs 条目）；
5. BM25 排名：用 `retriever.py` 的 tokenizer、`k1=1.5/b=0.75`、idf 公式在导出段落上重建；
   与 fused top-9 抽样重合 0.48（median 0.56），排名量级可信、个位数精度不可信；
6. 扩展 A/B：直接取 sweep 里的真实 9 条 frag，按同文档追加一段后重算指标。

限制：
- 本地没有 bge-m3 dense 索引，**dense 腿的排名无法复算**；"RRF 压掉 BM25 强命中"是
  "BM25≤9 但不在 top-9"的观测 + RRF 公式推断，不是逐条复现。
- `_expand_struct_impl` 的 1600 字符预算会让部分追加被截断（伊朗案例就是这样没被救回），
  4.2 的收益是预算内下界。
- 全程只读：未重建索引、未重启服务、未改 TOP_K/PER_DOC/任何环境变量、未 git commit。
