# src/knowledge/literature_gapfill — 文献补缺管线

用病毒名检索文献 → 抓取开放全文 → 抽取症状、症状照片、宿主、媒介，产出**待人工核验**的补缺记录。
目标不是自动写库，而是把 `coverage_matrix.json` 里的缺口（photo 4,464、symptom 3,068、vector 占位 1,151）变成可裁决的候选清单。

## 三段链路

| 阶段 | 脚本 | 作用 |
|---|---|---|
| 1 检索 | `probe_literature.py` | 以 ICTV 名 + `ncbi_names` 别名查 PubMed / PMC / Crossref，判断有没有文献、有没有开放全文 |
| 2 抓取 | `paper-fetch`（外部 CLI） | 按 DOI 抓官方 HTML/XML 全文，可选归档正文图片 |
| 3 抽取 | `extract_gapfill.py` | 从 body.md 抽症状句、症状图注、宿主、媒介，并标注证据等级 |

外部依赖：`paper-fetch`（已装在本机 Python 3.12，源码在 `D:\桌面\C-host_classify\tools\paper-fetch-skill`，
skill 副本已放进 `C:\Users\17711\.hanako\skills\paper-fetch-skill`）。

## 用法

```bash
# 1) 探测某几个物种，或按缺口类型批量挑
python probe_literature.py --names "Goji trirhavirus 1" "Betacytorhabdovirus lycii" --out probe_pilot.tsv
python probe_literature.py --gap photo --limit 20 --out probe_photo.tsv

# 2) 抓全文（archive 预设，带正文图片）
paper-fetch fetch --preset archive --query "10.3389/fmicb.2023.1294616" \
    --output-dir ./papers --asset-profile body

# 3) 抽取
python extract_gapfill.py --body papers/<某篇>.md --virus "Goji cytorhabdovirus A" --abbr GCVA \
    --out extraction_gcva.json
```

## PDF 路线：extract-paper-images + pdf_figure_link

当出版社只给 PDF（Elsevier、Wiley、部分学会刊），paper-fetch 拿不到 `images.json` 位置索引。
这时用外部 skill `extract-paper-images`（已装到 `C:\Users\17711\.hanako\skills\extract-paper-images`）
把插图导出，再用 `pdf_figure_link.py` 把它和图注绑定。

```bash
# 一步完成：调用提图 + 布局级关联 + 重命名
python pdf_figure_link.py --pdf paper.pdf --auto-extract --rename \
    --images-dir ./figures_out --out linked.json
```

**为什么用布局而不是全文正则**：论文正文里 “Figure 1A” 会作为交叉引用出现几十次，按字符串截取
400 字符拿到的是正文而不是图注。`pdf_figure_link.py` 复现提图脚本自身的枚举顺序
（page → `get_images(full=True)` → 同样的尺寸/字节过滤），把每个 xref 解析成页面上的 rect，
再取 rect 下方紧邻的**第一个**文本块作为图注。只取第一块很关键：合并后续块会把图注下面的
正文拉进来，症状词表就会误命中。

**实测**：

| PDF | 结果 |
|---|---|
| Frontiers GCVA（9 页） | 5 张图，Figure 1 判为症状图（“Plants showing symptoms of GCVA infection”），Figure 2–5 判为非症状（基因组结构/同源性/系统发育/LAMP） |
| Elsevier RIP 综述 | Fig. 1/2/3 正确关联（图注格式 “Fig. 1.”）；首页两张图形摘要/Logo 无图注，属预期 |

已知不足：提取脚本的 `index.md` 把路径写成 `images/xxx`，实物落在输出根目录，两者不一致；
本脚本兼容两种位置，但直接按 `index.md` 找文件会 404。

## 检索口径（2026-12-11 定稿）

查询一律是**带引号的短语**，不做模糊匹配：

```bash
python probe_literature.py --gap photo --limit 20            # 默认 Title/Abstract
python probe_literature.py --gap photo --field all            # 全文召回（需 warninglist 兜底）
```

两档的区别只在检索字段，短语本身都是精确的：

| 模式 | 查询式 | 优点 | 代价 |
|---|---|---|---|
| `--field ta`（默认） | `"<alias>"[Title/Abstract]` | 字段限定后 PubMed 不会拆词，**永不退化** | 漏掉只在正文提到的文献 |
| `--field all` | `"<alias>"` | 全文召回 | 依赖 `warninglist` 兜底 |

**为什么需要 `warninglist` 兜底**：PubMed 对不在短语索引里的词组不会返回 0，而是拆成单词重排。
实测：

```
"Begomovirus capsicumthailandense"
  count=2369
  querytranslation="begomovirus"[MeSH Terms] OR "begomovirus"[All Fields] ...
  warninglist.quotedphrasesnotfound=["Begomovirus capsicumthailandense"]
```

即整属都被算成命中。`phrase_dropped()` 直接读 API 的这个字段，一旦短语被丢弃就记 `hits=0, kind=N`，
不取 `esummary`。效果：Bymovirus triticitessellati 3,475 → 0，capsicumthailandense 2,369 → 1。

命中结果分三级，只分类不删：

| 级 | 含义 | 用法 |
|---|---|---|
| `S` | 标题里出现**完整短语** | 最强的物种级证据 |
| `O` | 短语只在摘要里出现（仅短语检索源） | 仍是该病毒的文献，但标题没点明 |
| `G` | 标题只命中属名 | 属级线索，需人工判断 |
| `N` | 短语被 PubMed 丢弃 | 计数归零，不当命中 |

**两个来源必须分开判**：PubMed/PMC 是短语检索，命中即保证标题或摘要含短语，标题不含时仍算
`O`；Crossref 的 `query.bibliographic` 是模糊检索，命中什么也不能保证，标题不含短语必须丢（`strict=True`）。
早期版本把 Crossref 的不匹配也归于 `O`，导致 `Hevea brasiliensis amalgavirus 1` 凭空得到 18 篇
“文献”，标题全是 “Rubber tree (Hevea brasiliensis)”。扣除后随机样本的零命中物种从 0 个升到 5 个。

## 产出率实测（2026-12-11）

| 样本 | 物种 | 标题含短语 S | 仅摘要 O | PMC 开放全文 | 平均 S/物种 |
|---|---|---|---|---|---|
| `--sample top`（按序列数取前 20） | 20 | 70% | 5% | 75% | 7.1 |
| `--sample random --seed 42` | 40 | 37% | 9% | 31% | 1.2 |

`top` 是高估：选出了记录最厚的缺口物种。做规模估算只能用 `random`。按随机样本推算，
4,464 个缺照片物种里约 1,250 个能拿到开放全文，合计约 1,900 篇（含 O 级），串行单篇 20–60 秒
即 10–32 小时，四路并发约 3–8 小时。

词级判定（看标题里含哪几个词）试过两个方向都不行：`cryptic` 会把所有 cryptic virus 都判成
Camellia cryptic virus 1，而滤掉宿主与症状词后 `wheat yellow mosaic virus` 又变得无词可用、命中清零。
所以改成整串短语匹配。代价是 ICTV 名与论文用名不一致时（如 GCVA 的标题写
“Cytorhabdovirus associated with goji berry”），目标论文会落到 `O` 而不是 `S`。

## 证据分级（最重要的一条）

植物病毒论文常把两件事写在一起：属级规律（“Cytorhabdoviruses have been reported to be
transmitted by aphids”）与该病毒的实测（“This virus was transmitted by X”）。把两者混进数据库，
就是错误媒介记录的来源。所以 `extract_gapfill.py` 给每条媒介记录标 `level`：

- `direct`：句子同时点名本病毒（或缩写）与传播行为 → 仍需人工读原文确认
- `genus`：句子主语是属或科，**不是**本病毒 → 只能当线索
- `uncertain`：出现媒介词但没有传播动词 → 多为背景描述

宿主同理：`host_candidates` 只是把斜体双名按出现频次排序，附 `same_sentence_as_virus` 提示。
病毒宿主常与病毒名不在同一句，机器判断不了，必须人看。

## 试点结果（已跑通）

目标物种 `Betacytorhabdovirus lycii`（别名 Goji cytorhabdovirus A）：

- 检索：PubMed 1、PMC 2、Crossref 命中 Frontiers 2023 综述性研究
- 抓取：`10.3389/fmicb.2023.1294616`，Frontiers XML 路线，overall=complete，7,660 tokens，
  发现 13 个图件、5 张正文图落地（webp）
- 抽取：18 条症状句、1 张症状图（Figure 1，含 1A/1B 病株与 1C 健康对照）、
  宿主候选首位 `Lycium barbarum`（6 次）、媒介正确分出 1 条属级 + 5 条不确定

样例产物见 `extraction_gcva.json`。

## 已知限制

1. **检索层已修三个 bug**（本次）：
   - `esummary` 返回值是 `result` 内部对象，调用处又取了一次 `.get("result")`，导致 PubMed/PMC 的标题
     一直是空串、过滤永远失败。这是**原有 bug**，不是本次改动引入的。
   - PubMed 对不存在的 ICTV 名会在内部降级为匹配属名，三个不同的 Begomovirus 都返回 2,369 篇。
     现在每条命中都要过 `title_kind()`，标题里没带特征词的一律丢弃，并新增 `raw_hits` 列保留原始计数。
   - 特征词表要把宿主与症状词（tomato / pepper / yellow / leaf curl …）排除，否则上游别名混入的
     其他物种名（如 capsicumthailandense 的别名含 "Tomato yellow leaf curl Thailand virus"）会把
     无关论文全判成物种级。
2. **抓取层**：`paper-fetch` 不绕过付费墙。Springer 直连 HTML 会撞 Cloudflare，走 PDF 回退。
   当前 ready 的 provider 为 crossref / springer / ieee / copernicus / plos / frontiers / mdpi
   （mdpi 走 `browser_html`，已实测 overall=complete）；Wiley、Elsevier 仍需凭据或机构登录。
3. **版权**：CC-BY（Frontiers、MDPI、PLOS）图片可复用但要署名；Elsevier/Wiley 多数不可。
   抓下来的图能不能进数据库图库，必须逐篇看 license，不能因为技术抓得到就当可用。
4. **规模**：单篇抓取约 20–60 秒。probe 一层可批量，抓取层要控并发（同 provider 建议 ≤8，
   含浏览器路线 1 篇/次）。上千物种必须分批跑，且先做小样本产出率评估。

## 抓取层（2026-12-11 实现并实测）

四个脚本串成一条链，每步都能独立重跑：

| 脚本 | 作用 |
|---|---|
| `fetch_gapfill.py` | 按 `inventory.jsonl` 的 OA 清单逐篇调 `paper-fetch`，把 body.md 交给抽取器，结果逐行追加到 `fetch_results.jsonl` |
| `extract_gapfill.py` | 从 body.md 判读症状图、抽症状句、宿主候选、媒介陈述 |
| `enrich_license.py` | 用 Crossref + Unpaywall 查每篇的真实复用许可，缓存到 `license_cache.json` |
| `export_review.py` | 生成人审材料：`review/review.tsv`、`review/index.html`、`review/assets/` |
| `summarize_fetch.py` | 汇总每篇图数、症状图比例、许可分布 |

### 症状图判读规则（三次迭代后定型）

1. 先抹掉病毒名再判。`Bamboo mosaic virus`、`wheat yellow mosaic virus` 这类名字本身含症状词，
   不抹掉会把每张图都判成症状图。抹的方式是删物种名 + 正则去 `<词> mosaic/streak/mottle … virus` 结构。
2. 具体症状词（mosaic / chlorosis / necrosis / mottle / stunt / curl …）命中才算强证据；
   只有 `symptom` 泛词时，必须同时出现 healthy / mock / inoculated 对照才算弱证据。
3. 示意图信号（schematic / model of / pathway / biosynthesis / alignment / blot / expression profile /
   growth curve …）分两档处理：症状词 + 无示意图信号 = `high`；症状词 + 有示意图信号 = `mixed`
   （复合图，一张图里既有 Y2H 又有病叶照片，交人看）；只有泛词 + 对照 = `weak`。

### 实测产出率（全量 2,365 篇，含失败重试）

| 指标 | 数值 |
|---|---|
| 有开放全文待抓 | 2,365 篇 / 917 物种 |
| 第一轮拿到正文 | 1,166 篇（49.3%） |
| **重试后拿到正文** | **1,491 篇（63.0%）** |
| 重试救回 | 325 篇（35.6% 成功率） |
| 候选症状图 | 752 张（351 high / 228 mixed / 173 weak） |
| 覆盖物种 | 341 个（占有 OA 论文的 917 个之 37%） |
| 单篇耗时 | 成功约 36 秒，失败约 90–150 秒 |

### 并发是最大的坑

第一轮 4 路并发按物种轮转分片，结果同一家出版社同时收到 4 个请求：MDPI 一半成功一半超时，
PLOS 只 26.7%，BMC 全灭。单独跑一篇 MDPI 只需 79 秒就成功，说明不是网站不放行，是自己并发压死。

重试改成按出版社分片、大组切 2 片、总并发 6，结果 MDPI 救回 204 篇、PLOS 救回 65 篇，
超时从 374 篇降到 97 篇。**结论：同一出版社同时最多 2 个请求。**

真正打不开的是 ASM、OUP 和 BMC 一部分，那批需要走 Unpaywall 的 PMC 副本。

### 这条路的能力边界

4,448 个缺照片物种中，917 个有开放论文，其中只有 341 个真产出候选图。剩下的不是抓取失败，
是论文类型决定的：测序报告、新种描述（如 Allexivirus 十几个种）正文里根本没有症状照片。
3,531 个物种连开放论文都没有。**文献补图对全库缺口的覆盖率上限约 2.4%**，要继续必须换路径：
DPV 描述条目、GenBank 附带描述、旧期刊扫描 PDF。

## 建议的下一步

1. 人工审 `review/index.html`（592 张待看，357 张未判）
2. 审完后按通过的样本入库，选图规则：一个物种留 1–2 张
3. 对 576 个有论文但无候选的物种，转 DPV / GenBank 路径

